"""Client mods, server plugins, image previews and mod update routes."""
import os
import re
import sys
import json
import math
import time
import hashlib
import secrets
import threading
import subprocess
import shutil
import zipfile
import tempfile
from datetime import datetime, timedelta
from email.utils import formatdate
from urllib.parse import urlparse, urlencode
from flask import (Flask, render_template, request, jsonify, send_from_directory,
                   Response, session, redirect, url_for)


class _RouteRegistry:
    """Collect @app.route rules at import time; register() binds them to Flask."""

    def __init__(self):
        self.rules = []

    def route(self, rule, **options):
        def decorator(view):
            self.rules.append((rule, options, view))
            return view
        return decorator

    def get(self, rule, **options):
        return self.route(rule, methods=['GET'], **options)


app = _RouteRegistry()
_dep = None

MOD_PREVIEW_MAX_BYTES = 4 * 1024 * 1024
MAP_PREVIEW_MAX_BYTES = 8 * 1024 * 1024
STOCK_PREVIEW_MAX_BYTES = 16 * 1024 * 1024
PREVIEW_CACHE_CONTROL = 'private, max-age=86400, immutable'
_PREVIEW_IMAGE_EXTS = ('.jpg', '.jpeg', '.png')
_PREVIEW_CT_EXT = {'image/jpeg': 'jpg', 'image/png': 'png'}

_MOD_PREVIEW_INDEX = {'signature': None, 'data': None}
_MAP_PREVIEW_INDEX = {'signature': None, 'data': None}
_PREVIEW_INDEX_LOCK = threading.RLock()

try:
    os.makedirs(PREVIEW_CACHE_DIR, exist_ok=True)
    # Keep generated preview images out of git without editing the repo-level
    # .gitignore (the cache is disposable and can grow large).
    _preview_gitignore = os.path.join(PREVIEW_CACHE_DIR, '.gitignore')
    if not os.path.exists(_preview_gitignore):
        with open(_preview_gitignore, 'w', encoding='utf-8') as ignore_file:
            ignore_file.write('*\n')
except Exception:
    pass


def _sniff_image(head):
    """Detect JPEG/PNG from magic bytes; extensions are not trusted."""
    if head[:3] == b'\xff\xd8\xff':
        return 'image/jpeg'
    if head[:8] == b'\x89PNG\r\n\x1a\n':
        return 'image/png'
    return None


def _is_safe_zip_member(name):
    if not name or '\\' in name:
        return False
    if name.startswith('/') or re.match(r'^[A-Za-z]:', name):
        return False
    parts = name.split('/')
    if any(part in ('', '.', '..') for part in parts):
        return False
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
        return False
    return True


def _is_plain_zip_name(name):
    """Only an exact, plain *.zip basename may reach a mod directory."""
    if not isinstance(name, str):
        return False
    name = name.strip()
    if not name or len(name) > 255:
        return False
    if name != os.path.basename(name):
        return False
    if '/' in name or '\\' in name or '..' in name or '\x00' in name:
        return False
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
        return False
    return name.lower().endswith('.zip')


def _is_safe_level_key(key):
    if not isinstance(key, str):
        return False
    key = key.strip()
    if not key or len(key) > 128 or key in ('.', '..') or '..' in key:
        return False
    return re.fullmatch(r'[A-Za-z0-9_.\-]+', key) is not None


def _preview_url(path, **params):
    """Build a relative preview URL without needing a Flask request context."""
    query = urlencode({key: value for key, value in params.items()
                       if value is not None})
    return path + ('?' + query if query else '')


def _preview_digest(file_path, mtime_ns, size, member):
    """Stable cache key: sha1(zip|mtime_ns|size|member)."""
    digest = hashlib.sha1()
    for part in (os.path.abspath(file_path), str(mtime_ns), str(size), member):
        digest.update(part.encode('utf-8', 'replace'))
        digest.update(b'\x00')
    return digest.hexdigest()


def _pick_valid_member(zf, infos_by_lower, candidate_names, max_bytes):
    """Return the first candidate that is small enough and a real JPEG/PNG."""
    seen = set()
    for name in candidate_names:
        low = name.lower()
        if low in seen:
            continue
        seen.add(low)
        info = infos_by_lower.get(low)
        if info is None or info.is_dir():
            continue
        if info.file_size <= 0 or info.file_size > max_bytes:
            continue
        try:
            with zf.open(info, 'r') as member_file:
                head = member_file.read(8)
        except Exception:
            continue
        content_type = _sniff_image(head)
        if content_type is None:
            continue
        return {
            'member': info.filename,
            'ct': content_type,
            'size': info.file_size,
        }
    return None


def _mod_preview_candidates(names, zip_stem):
    stem = (zip_stem or '').lower()
    thumbs = []
    icons = []
    vehicles = []
    for name in names:
        if not _is_safe_zip_member(name):
            continue
        low = name.lower()
        parts = name.split('/')
        if len(parts) >= 3 and parts[0].lower() == 'mod_info':
            mod_id = parts[1]
            id_rank = 0 if mod_id.lower() == stem else 1
            if len(parts) >= 4 and parts[2].lower() == 'thumbs' \
                    and low.endswith(_PREVIEW_IMAGE_EXTS):
                base = os.path.splitext(parts[-1])[0].lower()
                name_rank = 0 if base == mod_id.lower() else 1
                thumbs.append((id_rank * 2 + name_rank, low, name))
            elif len(parts) == 3 and parts[2].lower() in ('icon.jpg', 'icon.jpeg', 'icon.png'):
                ext_rank = 0 if parts[2].lower() == 'icon.jpg' else 1
                icons.append((id_rank * 2 + ext_rank, low, name))
        elif len(parts) == 3 and parts[0].lower() == 'vehicles' \
                and low.endswith(_PREVIEW_IMAGE_EXTS):
            if parts[1].lower() == 'common':
                continue
            vehicles.append((0, low, name))
    thumbs.sort(key=lambda item: item[:2])
    icons.sort(key=lambda item: item[:2])
    vehicles.sort(key=lambda item: item[:2])
    return ([item[2] for item in thumbs],
            [item[2] for item in icons],
            [item[2] for item in vehicles])


def _build_mod_preview_record(zip_path, zip_stem):
    with zipfile.ZipFile(zip_path, 'r') as zf:
        infos = [info for info in zf.infolist() if not info.is_dir()]
        infos_by_lower = {}
        for info in infos:
            if _is_safe_zip_member(info.filename):
                infos_by_lower.setdefault(info.filename.lower(), info)
        thumbs, icons, vehicles = _mod_preview_candidates(
            [info.filename for info in infos], zip_stem)
        # auto/thumb: screenshots first, then the small icon, then a car render.
        auto = _pick_valid_member(
            zf, infos_by_lower, thumbs + icons + vehicles, MOD_PREVIEW_MAX_BYTES)
        icon = None
        if icons:
            icon = _pick_valid_member(
                zf, infos_by_lower, icons + thumbs + vehicles, MOD_PREVIEW_MAX_BYTES)
        return {'auto': auto, 'thumb': auto, 'icon': icon or auto,
                'mod_info': _dep.mod_versions.extract_info(zf)}


def _build_mod_preview_index():
    index = {}
    for directory in (_dep.MODS_DIR, _dep.DISABLED_MODS_DIR):
        try:
            names = sorted(os.listdir(directory))
        except OSError:
            continue
        for name in names:
            if not name.lower().endswith('.zip'):
                continue
            if name == 'BeamMP.zip':
                continue
            zip_path = os.path.join(directory, name)
            try:
                if not os.path.isfile(zip_path):
                    continue
                st = os.stat(zip_path)
            except OSError:
                continue
            try:
                record = _build_mod_preview_record(
                    zip_path, os.path.splitext(name)[0])
            except Exception:
                record = {'auto': None, 'thumb': None, 'icon': None,
                          'mod_info': {'version': '', 'author': '', 'title': ''}}
            record['mtime_ns'] = st.st_mtime_ns
            record['size'] = st.st_size
            record['mtime'] = st.st_mtime
            index[(directory, name)] = record
    return index


def _get_mod_preview_index():
    signature = _dep._mod_files_signature()
    cached = _MOD_PREVIEW_INDEX
    if cached['data'] is not None and cached['signature'] == signature:
        return cached['data']
    with _PREVIEW_INDEX_LOCK:
        cached = _MOD_PREVIEW_INDEX
        if cached['data'] is not None and cached['signature'] == signature:
            return cached['data']
        data = _build_mod_preview_index()
        _MOD_PREVIEW_INDEX['signature'] = signature
        _MOD_PREVIEW_INDEX['data'] = data
        return data


def _find_map_preview_member(zf, infos_by_lower, info_member, max_bytes):
    """Find *preview*.jpg|png under a level, preferring the level root."""
    prefix = info_member.rsplit('/', 1)[0] + '/'
    prefix_low = prefix.lower()
    candidates = []
    for info in infos_by_lower.values():
        name = info.filename
        low = name.lower()
        if not low.startswith(prefix_low) or not low.endswith(_PREVIEW_IMAGE_EXTS):
            continue
        rel = name[len(prefix):]
        base = rel.rsplit('/', 1)[-1].lower()
        if 'preview' not in base:
            continue
        ext_rank = 0 if base.endswith(('.jpg', '.jpeg')) else 1
        candidates.append(((rel.count('/'), ext_rank, low), name))
    candidates.sort(key=lambda item: item[0])
    return _pick_valid_member(
        zf, infos_by_lower, [item[1] for item in candidates], max_bytes)


def _build_map_preview_index():
    entries = []
    for directory in (_dep.MODS_DIR, _dep.DISABLED_MODS_DIR):
        try:
            names = sorted(os.listdir(directory))
        except OSError:
            continue
        for zip_name in names:
            if not zip_name.lower().endswith('.zip'):
                continue
            zip_path = os.path.join(directory, zip_name)
            try:
                if not os.path.isfile(zip_path):
                    continue
                st = os.stat(zip_path)
                with zipfile.ZipFile(zip_path, 'r') as zf:
                    infos = [info for info in zf.infolist()
                             if not info.is_dir() and _is_safe_zip_member(info.filename)]
                    infos_by_lower = {}
                    for info in infos:
                        infos_by_lower.setdefault(info.filename.lower(), info)
                    seen = set()
                    for info in infos:
                        parts = info.filename.split('/')
                        if len(parts) != 3:
                            continue
                        if parts[0].lower() != 'levels' or parts[2].lower() != 'info.json':
                            continue
                        level_key = parts[1]
                        if not level_key or level_key.lower() in seen:
                            continue
                        seen.add(level_key.lower())
                        preview = _find_map_preview_member(
                            zf, infos_by_lower, info.filename, MAP_PREVIEW_MAX_BYTES)
                        entries.append({
                            'directory': directory,
                            'zip': zip_name,
                            'level_key': level_key,
                            'member_path': info.filename,
                            'preview': preview,
                            'mtime_ns': st.st_mtime_ns,
                            'size': st.st_size,
                            'mtime': st.st_mtime,
                        })
            except Exception:
                continue
    return entries


def _get_map_preview_index():
    signature = _dep._mod_files_signature()
    cached = _MAP_PREVIEW_INDEX
    if cached['data'] is not None and cached['signature'] == signature:
        return cached['data']
    with _PREVIEW_INDEX_LOCK:
        cached = _MAP_PREVIEW_INDEX
        if cached['data'] is not None and cached['signature'] == signature:
            return cached['data']
        data = _build_map_preview_index()
        _MAP_PREVIEW_INDEX['signature'] = signature
        _MAP_PREVIEW_INDEX['data'] = data
        return data


def _find_map_index_entry(level_key, directory=None, zip_name=None):
    target = level_key.lower()
    for entry in _get_map_preview_index():
        if entry['level_key'].lower() != target:
            continue
        if directory is not None \
                and os.path.normcase(entry['directory']) != os.path.normcase(directory):
            continue
        if zip_name is not None and entry['zip'] != zip_name:
            continue
        if entry.get('preview'):
            return entry
    return None


def _level_key_from_path(path):
    parts = (path or '').strip('/').split('/')
    if len(parts) >= 3 and parts[0].lower() == 'levels':
        return parts[1]
    return ''


def _stock_map_preview_path(level_key):
    key = (level_key or '').strip()
    if not _is_safe_level_key(key):
        return None
    for base in (key, key.lower()):
        for ext in ('.jpg', '.jpeg', '.png'):
            candidate = os.path.join(_dep.MAP_PREVIEW_STATIC_DIR, base + ext)
            if os.path.isfile(candidate):
                return candidate
    try:
        for name in os.listdir(_dep.MAP_PREVIEW_STATIC_DIR):
            base, ext = os.path.splitext(name)
            if ext.lower() in _PREVIEW_IMAGE_EXTS and base.lower() == key.lower():
                candidate = os.path.join(_dep.MAP_PREVIEW_STATIC_DIR, name)
                if os.path.isfile(candidate):
                    return candidate
    except OSError:
        pass
    return None


def _etag_matches(header, etag):
    if not header:
        return False
    for token in header.split(','):
        token = token.strip()
        if token == '*':
            return True
        if token.startswith('W/'):
            token = token[2:].strip()
        if token == etag:
            return True
    return False


def _image_response(data, content_type, etag, last_modified):
    etag_header = '"%s"' % etag
    headers = {
        'ETag': etag_header,
        'Last-Modified': formatdate(last_modified, usegmt=True),
        'Cache-Control': PREVIEW_CACHE_CONTROL,
    }
    if _etag_matches(request.headers.get('If-None-Match'), etag_header):
        return Response(status=304, headers=headers)
    return Response(data, mimetype=content_type, headers=headers)


def _read_limited(path, max_bytes):
    try:
        st = os.stat(path)
        if st.st_size <= 0 or st.st_size > max_bytes:
            return None, None
        with open(path, 'rb') as image_file:
            data = image_file.read(max_bytes + 1)
    except OSError:
        return None, None
    if not data or len(data) > max_bytes:
        return None, None
    content_type = _sniff_image(data[:8])
    if content_type is None:
        return None, None
    return data, content_type


def _serve_static_preview(path):
    data, content_type = _read_limited(path, STOCK_PREVIEW_MAX_BYTES)
    if data is None:
        return None
    st = os.stat(path)
    digest = _preview_digest(path, st.st_mtime_ns, st.st_size, 'static')
    return _image_response(data, content_type, digest, st.st_mtime)


def _read_zip_preview(zip_path, member, max_bytes):
    try:
        with zipfile.ZipFile(zip_path, 'r') as zf:
            info = zf.getinfo(member)
            if info.is_dir() or info.file_size <= 0 or info.file_size > max_bytes:
                return None, None
            with zf.open(info, 'r') as member_file:
                data = member_file.read(max_bytes + 1)
    except Exception:
        return None, None
    if not data or len(data) > max_bytes:
        return None, None
    content_type = _sniff_image(data[:8])
    if content_type is None:
        return None, None
    return data, content_type


def _serve_zip_preview(zip_path, record, chosen, max_bytes):
    if not chosen or not chosen.get('member'):
        return None
    member = chosen['member']
    mtime_ns = int(record.get('mtime_ns') or 0)
    size = int(record.get('size') or 0)
    digest = _preview_digest(zip_path, mtime_ns, size, member)
    cache_path = os.path.join(
        _dep.PREVIEW_CACHE_DIR, digest + '.' + _PREVIEW_CT_EXT.get(chosen.get('ct'), 'jpg'))

    data = None
    content_type = None
    if os.path.isfile(cache_path):
        try:
            with open(cache_path, 'rb') as cached_file:
                data = cached_file.read(max_bytes + 1)
            if not data or len(data) > max_bytes:
                data = None
            else:
                content_type = _sniff_image(data[:8])
                if content_type is None:
                    data = None
        except OSError:
            data = None

    if data is None:
        data, content_type = _read_zip_preview(zip_path, member, max_bytes)
        if data is None:
            return None
        tmp_path = None
        try:
            os.makedirs(_dep.PREVIEW_CACHE_DIR, exist_ok=True)
            cache_path = os.path.join(
                _dep.PREVIEW_CACHE_DIR, digest + '.' + _PREVIEW_CT_EXT[content_type])
            tmp_path = os.path.join(
                _dep.PREVIEW_CACHE_DIR, '.tmp-%s-%s' % (digest, secrets.token_hex(6)))
            with open(tmp_path, 'wb') as tmp_file:
                tmp_file.write(data)
            os.replace(tmp_path, cache_path)
        except Exception:
            try:
                if tmp_path and os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except Exception:
                pass

    last_modified = (mtime_ns / 1000000000.0) if mtime_ns else time.time()
    return _image_response(data, content_type or 'image/jpeg', digest, last_modified)


def _stock_map_item(map_def):
    item = dict(map_def)
    level_key = _level_key_from_path(item.get('path', ''))
    preview_path = _stock_map_preview_path(level_key)
    if preview_path:
        try:
            mtime = int(os.stat(preview_path).st_mtime)
        except OSError:
            mtime = 0
        item['has_preview'] = True
        item['preview_url'] = _preview_url(
            '/api/maps/preview', key=level_key, v=mtime)
    else:
        item['has_preview'] = False
        item['preview_url'] = ''
    return item


# ----------------- ROUTES ----------------- #

def _safe_next(target):
    """Only allow a local absolute path with exactly one leading slash."""
    if not isinstance(target, str) or not target:
        return url_for('index')
    if not target.startswith('/') or target.startswith('//'):
        return url_for('index')
    if '\\' in target:
        return url_for('index')
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in target):
        return url_for('index')
    try:
        if urlparse(target).netloc:
            return url_for('index')
    except Exception:
        return url_for('index')
    return target

# ----------------- CLIENT MODS & BULK ACTIONS ----------------- #

def list_mods_in_dir(directory, is_enabled=True, preview_index=None):
    items = []
    if os.path.exists(directory):
        for f in sorted(os.listdir(directory)):
            if f.endswith('.zip') and f != 'BeamMP.zip':
                p = os.path.join(directory, f)
                st = os.stat(p)
                record = (preview_index or {}).get((directory, f)) or {}
                info = dict(record.get('mod_info') or _dep.mod_versions.read_zip_info(p))
                has_preview = bool(record.get('auto'))
                item = {
                    'name': f,
                    **info,
                    'size': st.st_size,
                    'size_str': _dep.format_size(st.st_size),
                    'mtime': datetime.fromtimestamp(st.st_mtime).strftime('%Y-%m-%d %H:%M'),
                    'mtime_ts': st.st_mtime,
                    'enabled': is_enabled,
                    'protected': f.lower() in _dep.PROTECTED_MOD_FILES,
                    'has_preview': has_preview,
                    'preview_url': _preview_url(
                        '/api/mods/preview', file=f, v=int(st.st_mtime)
                    ) if has_preview else ''
                }
                if f.lower() == 'kunetskaevents.zip':
                    server_bundle = _dep.mod_versions.bundle_version(_dep.SERVER_MODS_DIR)
                    item['bundle_version'] = server_bundle
                    item['version_mismatch'] = _dep.mod_versions.version_mismatch(
                        info.get('version', ''), server_bundle)
                items.append(item)
    return items


@app.route('/api/mods')
def api_mods():
    try:
        preview_index = _get_mod_preview_index()
    except Exception:
        _dep.app.logger.exception('mod preview index failed')
        preview_index = {}
    active_mods = list_mods_in_dir(
        _dep.MODS_DIR, is_enabled=True, preview_index=preview_index)
    disabled_mods = list_mods_in_dir(
        _dep.DISABLED_MODS_DIR, is_enabled=False, preview_index=preview_index)
    
    backups = []
    total_backup_bytes = 0
    if os.path.exists(_dep.BACKUP_DIR):
        for f in sorted(os.listdir(_dep.BACKUP_DIR)):
            if f.endswith('.zip'):
                p = os.path.join(_dep.BACKUP_DIR, f)
                st = os.stat(p)
                total_backup_bytes += st.st_size
                backups.append({
                    'name': f,
                    'size': st.st_size,
                    'size_str': _dep.format_size(st.st_size),
                    'mtime': datetime.fromtimestamp(st.st_mtime).strftime('%Y-%m-%d %H:%M'),
                    'mtime_ts': st.st_mtime,
                    'protected': f.lower() in _dep.PROTECTED_MOD_FILES
                })

    return jsonify({
        'active_mods': active_mods,
        'disabled_mods': disabled_mods,
        'all_mods': active_mods + disabled_mods,
        'backups': backups,
        'count_active': len(active_mods),
        'count_disabled': len(disabled_mods),
        'count_total': len(active_mods) + len(disabled_mods),
        'backup_count': len(backups),
        'backup_total_size': _dep.format_size(total_backup_bytes)
    })


@app.route('/api/mods/preview')
def api_mods_preview():
    zip_name = (request.args.get('file') or '').strip()
    variant = (request.args.get('variant') or 'auto').strip().lower()
    if variant not in ('auto', 'icon', 'thumb'):
        variant = 'auto'
    if not _is_plain_zip_name(zip_name):
        return jsonify({'error': 'no preview'}), 404

    directory = None
    for candidate_dir in (_dep.MODS_DIR, _dep.DISABLED_MODS_DIR):
        try:
            if zip_name in os.listdir(candidate_dir):
                directory = candidate_dir
                break
        except OSError:
            continue
    if directory is None:
        return jsonify({'error': 'no preview'}), 404

    try:
        record = _get_mod_preview_index().get((directory, zip_name))
    except Exception:
        _dep.app.logger.exception('mod preview index failed')
        record = None
    if not record:
        return jsonify({'error': 'no preview'}), 404
    chosen = record.get(variant) or record.get('auto')
    if not chosen:
        return jsonify({'error': 'no preview'}), 404

    try:
        response = _serve_zip_preview(
            os.path.join(directory, zip_name), record, chosen,
            MOD_PREVIEW_MAX_BYTES)
    except Exception:
        _dep.app.logger.exception('mod preview read failed')
        response = None
    if response is None:
        return jsonify({'error': 'no preview'}), 404
    return response


@app.route('/api/mods/batch-action', methods=['POST'])
def api_mods_batch_action():
    denied = _dep.admin_required()
    if denied:
        return denied
    data, error = _dep._request_json_dict()
    if error:
        return error
    action = data.get('action') # 'enable', 'disable', 'delete', 'backup'
    filenames = data.get('filenames', [])
    restart = _dep._as_bool(data.get('restart', True), True)

    if action not in ('enable', 'disable', 'delete', 'backup'):
        return jsonify({'error': 'Invalid action'}), 400
    if not isinstance(filenames, list) or len(filenames) == 0:
        return jsonify({'error': 'Action and filenames required'}), 400

    targets = []
    for raw_name in filenames:
        fname = _dep._validate_mod_name(raw_name)
        if not fname:
            return jsonify({'error': f'Invalid mod filename: {raw_name!r}'}), 400
        targets.append(fname)

    # Reserve the countdown before touching files so a busy slot changes nothing.
    scheduled = None
    if restart:
        scheduled, conflict = _dep._begin_interactive_restart('mods')
        if conflict:
            return conflict

    processed = 0
    try:
        for fname in targets:
            src_active = os.path.join(_dep.MODS_DIR, fname)
            src_disabled = os.path.join(_dep.DISABLED_MODS_DIR, fname)
            src_backup = os.path.join(_dep.BACKUP_DIR, fname)

            if action == 'disable':
                if os.path.isfile(src_active):
                    shutil.move(src_active, os.path.join(_dep.DISABLED_MODS_DIR, fname))
                    processed += 1
            elif action == 'enable':
                if os.path.isfile(src_disabled):
                    shutil.move(src_disabled, os.path.join(_dep.MODS_DIR, fname))
                    processed += 1
                elif os.path.isfile(src_backup):
                    shutil.copy2(src_backup, os.path.join(_dep.MODS_DIR, fname))
                    processed += 1
            elif action == 'delete':
                target_location = data.get('location', 'client')
                if target_location == 'backup':
                    if os.path.isfile(src_backup):
                        os.remove(src_backup)
                        processed += 1
                else:
                    for path in (src_active, src_disabled):
                        if os.path.isfile(path):
                            os.remove(path)
                            processed += 1
            elif action == 'backup':
                # Move to backup
                src = src_active if os.path.isfile(src_active) else (
                    src_disabled if os.path.isfile(src_disabled) else None)
                if src:
                    shutil.move(src, os.path.join(_dep.BACKUP_DIR, fname))
                    processed += 1
    except Exception:
        if scheduled:
            _dep.cancel_server_restart(scheduled.get('token'))
        raise

    if scheduled and processed == 0:
        # Nothing changed, so there is nothing to restart for.
        _dep.cancel_server_restart(scheduled.get('token'))
        scheduled = None

    try:
        _dep.audit_action(session.get('user'), 'mods.batch', {
            'action': action, 'files': targets, 'processed': processed, 'restart': restart})
    except Exception:
        _dep.app.logger.exception('mods batch audit failed')

    return jsonify({'success': True, 'processed': processed, 'action': action,
                    'restart': scheduled})

@app.route('/api/mods/toggle', methods=['POST'])
def api_mods_toggle():
    denied = _dep.admin_required()
    if denied:
        return denied
    data, error = _dep._request_json_dict()
    if error:
        return error
    fname = _dep._validate_mod_name(data.get('filename', ''))
    target_state = data.get('enable') # True = enable, False = disable
    restart = _dep._as_bool(data.get('restart', True), True)

    if not fname or target_state is None:
        return jsonify({'error': 'Invalid arguments'}), 400
    target_state = _dep._as_bool(target_state)

    src_active = os.path.join(_dep.MODS_DIR, fname)
    src_disabled = os.path.join(_dep.DISABLED_MODS_DIR, fname)
    if not os.path.isfile(src_active) and not os.path.isfile(src_disabled):
        return jsonify({'error': 'File not found'}), 404

    scheduled = None
    if restart:
        scheduled, conflict = _dep._begin_interactive_restart('mods')
        if conflict:
            return conflict
    try:
        if target_state: # wants enabled
            if os.path.isfile(src_disabled):
                shutil.move(src_disabled, src_active)
        else: # wants disabled
            if os.path.isfile(src_active):
                shutil.move(src_active, src_disabled)
    except Exception:
        if scheduled:
            _dep.cancel_server_restart(scheduled.get('token'))
        raise

    return jsonify({'success': True, 'filename': fname, 'enabled': target_state,
                    'restart': scheduled})

@app.route('/api/mods/sync-diff', methods=['POST'])
def api_mods_sync_diff():
    data, error = _dep._request_json_dict()
    if error:
        return error
    client_files = data.get('files', [])
    if not isinstance(client_files, list):
        return jsonify({'error': 'files must be a list'}), 400
    
    server_mods = {}
    for d in [_dep.MODS_DIR, _dep.DISABLED_MODS_DIR]:
        if os.path.exists(d):
            for f in os.listdir(d):
                if f.endswith('.zip'):
                    p = os.path.join(d, f)
                    st = os.stat(p)
                    server_mods[f] = {'size': st.st_size, 'mtime': st.st_mtime}
    
    to_upload = []
    already_synced = []
    
    for cf in client_files:
        if not isinstance(cf, dict):
            continue
        name = os.path.basename(str(cf.get('name', '')))
        if not name.endswith('.zip') or name == 'BeamMP.zip':
            continue
        c_size = _dep._safe_int(cf.get('size'), 0, 0)
        try:
            c_mtime = float(cf.get('mtime', 0))
        except (TypeError, ValueError, OverflowError):
            c_mtime = 0.0
        if not math.isfinite(c_mtime):
            c_mtime = 0.0
        
        if name not in server_mods:
            to_upload.append({
                'name': name,
                'size': c_size,
                'size_str': _dep.format_size(c_size),
                'status': 'new',
                'status_label': 'Новый мод'
            })
        else:
            s = server_mods[name]
            if s['size'] != c_size or (c_mtime and c_mtime > s['mtime'] + 2):
                to_upload.append({
                    'name': name,
                    'size': c_size,
                    'size_str': _dep.format_size(c_size),
                    'status': 'update',
                    'status_label': 'Обновление'
                })
            else:
                already_synced.append({
                    'name': name,
                    'size': c_size,
                    'size_str': _dep.format_size(c_size)
                })
    
    disk_free = shutil.disk_usage(_dep.BEAMMP_DIR).free
    return jsonify({
        'to_upload': to_upload,
        'already_synced': already_synced,
        'to_upload_bytes': sum(x['size'] for x in to_upload),
        'to_upload_size_str': _dep.format_size(sum(x['size'] for x in to_upload)),
        'disk_free_bytes': disk_free,
        'disk_free_str': _dep.format_size(disk_free)
    })

@app.route('/api/mods/upload', methods=['POST'])
def api_mods_upload():
    denied = _dep.admin_required()
    if denied:
        return denied
    if 'file' not in request.files:
        return jsonify({'error': 'No file part'}), 400
    file = request.files['file']
    if not file or file.filename == '':
        return jsonify({'error': 'No selected file'}), 400
    fname = _dep._validate_mod_name(file.filename, allow_path=True)
    if not fname:
        return jsonify({'error': 'Only .zip mod files allowed (server archives are protected)'}), 400
    dest_path = os.path.join(_dep.MODS_DIR, fname)
    content_length = request.content_length
    if content_length is not None:
        try:
            free_space = shutil.disk_usage(_dep.MODS_DIR).free
        except OSError:
            free_space = None
        if free_space is not None and free_space < content_length + 64 * 1024 * 1024:
            return jsonify({'error': 'Недостаточно места на диске для загрузки мода'}), 507
    restart = _dep._as_bool(request.form.get('restart'), False)
    scheduled = None
    if restart:
        scheduled, conflict = _dep._begin_interactive_restart('mods')
        if conflict:
            return conflict
    try:
        if os.path.exists(dest_path):
            shutil.copy2(dest_path, os.path.join(_dep.BACKUP_DIR, fname))
        file.save(dest_path)
    except Exception:
        if scheduled:
            _dep.cancel_server_restart(scheduled.get('token'))
        raise
    try:
        _dep.audit_action(session.get('user'), 'mods.upload', {
            'filename': fname, 'size': os.path.getsize(dest_path)})
    except Exception:
        _dep.app.logger.exception('mods upload audit failed')
    return jsonify({'success': True, 'filename': fname, 'restart': scheduled})

@app.route('/api/mods/delete', methods=['POST'])
def api_mods_delete():
    denied = _dep.admin_required()
    if denied:
        return denied
    data, error = _dep._request_json_dict()
    if error:
        return error
    fname = _dep._validate_mod_name(data.get('filename', ''))
    if not fname:
        return jsonify({'error': 'Invalid mod filename'}), 400
    src = _dep._existing_mod_source(fname)
    if src and os.path.isfile(src):
        scheduled = None
        if _dep._as_bool(data.get('restart'), False):
            scheduled, conflict = _dep._begin_interactive_restart('mods')
            if conflict:
                return conflict
        try:
            shutil.move(src, os.path.join(_dep.BACKUP_DIR, fname))
        except Exception:
            if scheduled:
                _dep.cancel_server_restart(scheduled.get('token'))
            raise
        try:
            _dep.audit_action(session.get('user'), 'mods.delete', {'filename': fname})
        except Exception:
            _dep.app.logger.exception('mods delete audit failed')
        return jsonify({'success': True, 'restart': scheduled})
    return jsonify({'error': 'File not found'}), 404

@app.route('/api/mods/delete-permanent', methods=['POST'])
def api_mods_delete_permanent():
    denied = _dep.admin_required()
    if denied:
        return denied
    data, error = _dep._request_json_dict()
    if error:
        return error
    fname = _dep._validate_mod_name(data.get('filename', ''))
    location = data.get('location')  # 'backup' or 'client'

    if not fname:
        return jsonify({'error': 'Invalid mod filename'}), 400

    if location == 'backup':
        dirs_to_check = [_dep.BACKUP_DIR]
    elif location == 'client':
        dirs_to_check = [_dep.MODS_DIR, _dep.DISABLED_MODS_DIR]
    else:
        # If unspecified, prioritize active/disabled client mods so backups are never deleted accidentally
        dirs_to_check = [_dep.MODS_DIR, _dep.DISABLED_MODS_DIR]
        if not any(os.path.isfile(os.path.join(d, fname)) for d in dirs_to_check):
            dirs_to_check = [_dep.BACKUP_DIR]

    existing = [os.path.join(d, fname) for d in dirs_to_check
                if os.path.isfile(os.path.join(d, fname))]
    if not existing:
        return jsonify({'error': 'File not found'}), 404

    scheduled = None
    if _dep._as_bool(data.get('restart'), False) and location != 'backup':
        scheduled, conflict = _dep._begin_interactive_restart('mods')
        if conflict:
            return conflict
    try:
        for path in existing:
            os.remove(path)
    except Exception:
        if scheduled:
            _dep.cancel_server_restart(scheduled.get('token'))
        raise
    try:
        _dep.audit_action(session.get('user'), 'mods.delete_permanent', {
            'filename': fname, 'location': location or 'client'})
    except Exception:
        _dep.app.logger.exception('mods delete permanent audit failed')
    return jsonify({'success': True, 'deleted_from': location or 'client',
                    'restart': scheduled})

@app.route('/api/mods/backup/delete', methods=['POST'])
def api_mods_backup_delete():
    denied = _dep.admin_required()
    if denied:
        return denied
    data, error = _dep._request_json_dict()
    if error:
        return error
    fname = _dep._validate_mod_name(data.get('filename', ''))
    if not fname:
        return jsonify({'error': 'Invalid mod filename'}), 400
    src = os.path.join(_dep.BACKUP_DIR, fname)
    if os.path.isfile(src):
        os.remove(src)
        return jsonify({'success': True})
    return jsonify({'error': 'Backup not found'}), 404

@app.route('/api/mods/backup/purge', methods=['POST'])
def api_mods_backup_purge():
    denied = _dep.admin_required()
    if denied:
        return denied
    data, error = _dep._request_json_dict()
    if error:
        return error
    if data.get('confirm') != 'purge':
        return jsonify({'error': 'Confirmation required: send {"confirm": "purge"}'}), 400
    count = 0
    skipped_protected = 0
    if os.path.exists(_dep.BACKUP_DIR):
        for f in os.listdir(_dep.BACKUP_DIR):
            if not f.endswith('.zip'):
                continue
            if f.lower() in _dep.PROTECTED_MOD_FILES:
                skipped_protected += 1
                continue
            try:
                os.remove(os.path.join(_dep.BACKUP_DIR, f))
                count += 1
            except Exception:
                pass
    try:
        _dep.audit_action(session.get('user'), 'mods.purge', {'deleted_count': count})
    except Exception:
        _dep.app.logger.exception('mods purge audit failed')
    return jsonify({'success': True, 'deleted_count': count, 'skipped_protected': skipped_protected})

@app.route('/api/mods/restore', methods=['POST'])
def api_mods_restore():
    denied = _dep.admin_required()
    if denied:
        return denied
    data, error = _dep._request_json_dict()
    if error:
        return error
    fname = _dep._validate_mod_name(data.get('filename', ''))
    if not fname:
        return jsonify({'error': 'Invalid mod filename'}), 400
    src = os.path.join(_dep.BACKUP_DIR, fname)
    if not os.path.isfile(src):
        src = os.path.join(_dep.DISABLED_MODS_DIR, fname)
    if os.path.isfile(src):
        scheduled = None
        if _dep._as_bool(data.get('restart'), False):
            scheduled, conflict = _dep._begin_interactive_restart('mods')
            if conflict:
                return conflict
        try:
            shutil.copy2(src, os.path.join(_dep.MODS_DIR, fname))
        except Exception:
            if scheduled:
                _dep.cancel_server_restart(scheduled.get('token'))
            raise
        return jsonify({'success': True, 'restart': scheduled})
    return jsonify({'error': 'Backup not found'}), 404

@app.route('/api/mods/cleanup-manifest')
def api_mods_cleanup_manifest():
    server_name = _dep.server_display_name()

    active_mods_dict = {}
    if os.path.exists(_dep.MODS_DIR):
        for f in sorted(os.listdir(_dep.MODS_DIR)):
            if f.endswith('.zip'):
                p = os.path.join(_dep.MODS_DIR, f)
                base = f[:-4]
                h = _dep.get_file_sha256_short(p)
                active_mods_dict[base] = h

    return jsonify({
        'server_name': server_name,
        'count': len(active_mods_dict),
        'mods': active_mods_dict
    })

def _ps_escape_string(value):
    """Escape a value for a double-quoted PowerShell string literal."""
    text = re.sub(r'[\r\n\t]+', ' ', str(value or ''))
    return (text.replace('`', '``')
                .replace('"', '`"')
                .replace('$', '`$'))


def _bat_safe_title(value):
    """Strip cmd.exe metacharacters/newlines from a `title` argument."""
    text = re.sub(r'[\r\n\t|&<>^%"]+', ' ', str(value or ''))
    return text.strip()[:80] or 'BeamMP'


@app.route('/api/mods/cleanup-script')
def api_mods_cleanup_script():
    fmt = request.args.get('format', 'bat')

    server_name = _dep.server_display_name()

    active_mods_dict = {}
    if os.path.exists(_dep.MODS_DIR):
        for f in sorted(os.listdir(_dep.MODS_DIR)):
            if f.endswith('.zip'):
                p = os.path.join(_dep.MODS_DIR, f)
                base = f[:-4]
                h = _dep.get_file_sha256_short(p)
                active_mods_dict[base] = h

    # Single-quoted PowerShell string: only ' needs doubling.  Control chars
    # are dropped so a hostile mod name cannot break out of the literal.
    mods_json = json.dumps(active_mods_dict, ensure_ascii=False)
    mods_json = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', mods_json)
    mods_json = mods_json.replace("'", "''")
    manifest_url = _ps_escape_string(
        request.host_url.rstrip('/') + '/api/mods/cleanup-manifest')
    server_name_ps = _ps_escape_string(server_name)

    ps_code = f'''$serverName = "{server_name_ps}"
$manifestUrl = "{manifest_url}"
$modsJson = '{mods_json}'
$serverMods = $modsJson | ConvertFrom-Json

try {{
    $liveManifest = Invoke-RestMethod -Uri $manifestUrl -TimeoutSec 3 -ErrorAction Stop
    if ($liveManifest -and $liveManifest.mods) {{
        $serverMods = $liveManifest.mods
        $liveCount = $serverMods.psobject.properties.name.Count
        Write-Host "[СИНХРОНИЗАЦИЯ] Получен актуальный список модов с сервера ($liveCount шт.)" -ForegroundColor Green
    }}
}} catch {{
    Write-Host "[ОФФЛАЙН] Не удалось связаться с сервером, используется встроенный список" -ForegroundColor Yellow
}}

$serverBaseSet = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)
$serverHashes = @{{}}

foreach ($p in $serverMods.psobject.properties) {{
    $null = $serverBaseSet.Add($p.Name)
    if ($p.Value) {{
        $serverHashes[$p.Name.ToLower()] = $p.Value.ToString().ToLower()
    }}
}}

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "   $serverName - ОЧИСТКА УСТАРЕВШИХ МОДОВ КЛИЕНТА" -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "Актуальных модов сервера: $($serverBaseSet.Count)" -ForegroundColor Gray
Write-Host ""

# Автоматический поиск папки кэша модов лаунчера
$candidatePaths = @(
    (Join-Path $env:APPDATA 'BeamMP-Launcher\\Resources'),
    (Join-Path $env:LOCALAPPDATA 'BeamMP-Launcher\\Resources'),
    (Join-Path $env:USERPROFILE 'Desktop\\BeamMP-Launcher\\Resources'),
    (Join-Path $env:USERPROFILE 'Downloads\\BeamMP-Launcher\\Resources'),
    'C:\\BeamMP-Launcher\\Resources',
    'D:\\BeamMP-Launcher\\Resources',
    'E:\\BeamMP-Launcher\\Resources'
)

if ($env:SCRIPT_FILE) {{
    $scriptDir = Split-Path $env:SCRIPT_FILE -Parent
    $candidatePaths += (Join-Path $scriptDir 'Resources')
    $candidatePaths += $scriptDir
}}

$target = $null
foreach ($p in $candidatePaths) {{
    if ($p -and (Test-Path $p)) {{
        if ((Split-Path $p -Leaf) -eq 'Resources') {{
            $target = $p
            break
        }}
        $resSub = Join-Path $p 'Resources'
        if (Test-Path $resSub) {{
            $target = $resSub
            break
        }}
    }}
}}

if (-not $target -or -not (Test-Path $target)) {{
    Write-Host "[!] Папка кэша BeamMP не найдена автоматически." -ForegroundColor Yellow
    Write-Host "    Обычно она находится в: AppData\\Roaming\\BeamMP-Launcher\\Resources," -ForegroundColor Gray
    Write-Host "    либо в папке, куда установлен/распакован BeamMP-Launcher." -ForegroundColor Gray
    Write-Host ""
    Write-Host "👉 Перетащите папку Resources сюда мышкой (Drag-and-Drop) или вставьте путь вручную:" -ForegroundColor Cyan
    $userPath = Read-Host "Путь"
    $userPath = $userPath.Trim('\"', \"'\", ' ')
    if ($userPath -and (Test-Path $userPath)) {{
        if (Test-Path (Join-Path $userPath 'Resources')) {{
            $target = Join-Path $userPath 'Resources'
        }} else {{
            $target = $userPath
        }}
    }}
}}

if (-not $target -or -not (Test-Path $target)) {{
    Write-Host "[ОШИБКА] Папка с модами не указана или не существует. Завершение работы." -ForegroundColor Red
    return
}}

Write-Host "Папка поиска: $target" -ForegroundColor Green
Write-Host ""

$allFiles = Get-ChildItem -Path $target -Filter *.zip -File -ErrorAction SilentlyContinue
if (-not $allFiles -or $allFiles.Count -eq 0) {{
    Write-Host "[OK] В папке кэша нет .zip файлов. Чистить нечего." -ForegroundColor Green
    return
}}

$regex = [regex]'^(.*?)(?:-([0-9a-fA-F]{{8}}))?\\.zip$'
$toKeep = @()
$toDelete = @()

foreach ($f in $allFiles) {{
    $m = $regex.Match($f.Name)
    if ($m.Success) {{
        $base = $m.Groups[1].Value.Trim()
        $hash = $m.Groups[2].Value.Trim().ToLower()
        
        if (-not $serverBaseSet.Contains($base)) {{
            $toDelete += [pscustomobject]@{{
                Item = $f
                Name = $f.Name
                Base = $base
                Size = $f.Length
                Reason = "Мод удален с сервера"
            }}
        }} elseif ($hash -and $serverHashes.ContainsKey($base.ToLower()) -and $serverHashes[$base.ToLower()] -and ($serverHashes[$base.ToLower()] -ne $hash)) {{
            $toDelete += [pscustomobject]@{{
                Item = $f
                Name = $f.Name
                Base = $base
                Size = $f.Length
                Reason = "Устаревшая версия (на сервере: $($serverHashes[$base.ToLower()]))"
            }}
        }} else {{
            $toKeep += $f
        }}
    }} else {{
        $toKeep += $f
    }}
}}

Write-Host "Всего файлов в кэше клиента: $($allFiles.Count)" -ForegroundColor White
Write-Host "Актуальных модов сервера:    $($toKeep.Count)" -ForegroundColor Green

if ($toDelete.Count -eq 0) {{
    Write-Host ""
    Write-Host "[ОТЛИЧНО] Все моды в кэше актуальны! Лишних или старых версий не найдено." -ForegroundColor Green
    return
}}

$totalBytes = ($toDelete | Measure-Object -Property Size -Sum).Sum
$mb = [math]::Round($totalBytes / 1MB, 2)
$gb = [math]::Round($totalBytes / 1GB, 2)
$sizeStr = if ($gb -ge 1) {{ "$gb ГБ" }} else {{ "$mb МБ" }}

Write-Host ""
Write-Host "Найдено кандидатов на удаление: $($toDelete.Count) (освободится $sizeStr)" -ForegroundColor Yellow
Write-Host "----------------------------------------------------------------------" -ForegroundColor DarkGray
foreach ($item in $toDelete) {{
    $itemMb = [math]::Round($item.Size / 1MB, 1)
    Write-Host " [X УДАЛИТЬ] $($item.Name) ($itemMb МБ) -> $($item.Reason)" -ForegroundColor Red
}}
Write-Host "----------------------------------------------------------------------" -ForegroundColor DarkGray
Write-Host ""

$confirm = Read-Host "Удалить эти $($toDelete.Count) файлов и освободить $sizeStr? (Y/N, Enter = Y)"
if ($confirm -eq '' -or $confirm -match '^(y|yes|д|да)$') {{
    $deletedCount = 0
    $freedBytes = 0
    foreach ($item in $toDelete) {{
        try {{
            Remove-Item -Path $item.Item.FullName -Force -ErrorAction Stop
            $deletedCount++
            $freedBytes += $item.Size
        }} catch {{
            Write-Host "[ОШИБКА] Не удалось удалить $($item.Name): $_" -ForegroundColor Red
        }}
    }}
    $freedMb = [math]::Round($freedBytes / 1MB, 2)
    Write-Host ""
    Write-Host "[УСПЕХ] Удалено файлов: $deletedCount. Освобождено места: $freedMb МБ!" -ForegroundColor Green
}} else {{
    Write-Host "[ОТМЕНА] Удаление отменено пользователем." -ForegroundColor Cyan
}}
'''

    if fmt == 'ps1':
        return Response(
            ps_code,
            mimetype='text/plain; charset=utf-8',
            headers={'Content-Disposition': 'attachment; filename=clean_beammp_mods.ps1'}
        )

    import base64
    b64 = base64.b64encode(ps_code.encode('utf-16le')).decode('ascii')

    bat_code = f"""@echo off
chcp 65001 >nul
title {_bat_safe_title(server_name)} - Очистка кэша модов
powershell -NoProfile -ExecutionPolicy Bypass -EncodedCommand {b64}
pause
exit /b %errorlevel%
"""

    return Response(
        bat_code,
        mimetype='application/x-bat; charset=utf-8',
        headers={'Content-Disposition': 'attachment; filename=clean_beammp_mods.bat'}
    )

@app.route('/api/mods/download/<filename>')
def api_mods_download(filename):
    fname = _dep._validate_mod_name(filename, allow_protected=True)
    if not fname:
        return jsonify({'error': 'Invalid mod filename'}), 400
    if os.path.isfile(os.path.join(_dep.MODS_DIR, fname)):
        return send_from_directory(_dep.MODS_DIR, fname, as_attachment=True)
    if os.path.isfile(os.path.join(_dep.DISABLED_MODS_DIR, fname)):
        return send_from_directory(_dep.DISABLED_MODS_DIR, fname, as_attachment=True)
    return jsonify({'error': 'File not found'}), 404

# ----------------- SERVER PLUGINS MANAGEMENT ----------------- #

def get_plugin_info(plugin_dir, is_enabled=True):
    name = os.path.basename(plugin_dir)
    files = []
    total_sz = 0
    desc = ""
    has_config = False
    
    if os.path.isdir(plugin_dir):
        for root, dirs, fnames in os.walk(plugin_dir):
            for fn in fnames:
                fp = os.path.join(root, fn)
                rel = os.path.relpath(fp, plugin_dir).replace('\\', '/')
                sz = os.path.getsize(fp)
                total_sz += sz
                files.append(rel)
                if fn == 'config.lua':
                    has_config = True
                if (fn == 'main.lua' or fn.endswith('.lua')) and not desc:
                    try:
                        with open(fp, 'r', encoding='utf-8', errors='ignore') as mf:
                            lines = [mf.readline() for _ in range(10)]
                            for l in lines:
                                l = l.strip()
                                if l.startswith('--') and len(l) > 3 and not l.startswith('-- Note'):
                                    desc = l.lstrip('- ').strip()
                                    break
                    except Exception:
                        pass
    return {
        'name': name,
        'enabled': is_enabled,
        'size': total_sz,
        'size_str': _dep.format_size(total_sz),
        'files': sorted(files),
        'has_config': has_config,
        'desc': desc or 'Серверный плагин Lua'
    }

def get_safe_plugin_file_path(plugin_name, relative_path):
    plugin_name = _dep.safe_clean_filename(plugin_name)
    if not plugin_name:
        return None
    
    base = os.path.join(_dep.SERVER_MODS_DIR, plugin_name)
    if not os.path.isdir(base):
        base = os.path.join(_dep.DISABLED_SERVER_MODS_DIR, plugin_name)
    if not os.path.isdir(base):
        return None

    rel = str(relative_path).replace('\\', '/').strip()
    norm = os.path.normpath(rel)
    if norm.startswith('..') or norm.startswith('/') or os.path.isabs(norm):
        return None
        
    full_path = os.path.abspath(os.path.join(base, norm))
    if not full_path.startswith(os.path.abspath(base)):
        return None
    return full_path

def extract_server_plugin_zip(zip_path, default_name, allow_protected=False):
    with zipfile.ZipFile(zip_path, 'r') as zf:
        namelist = [n for n in zf.namelist() if not n.endswith('/') and not n.startswith('__MACOSX')]
        if not namelist:
            return default_name

        lua_files = [f for f in namelist if f.endswith('.lua')]
        plugin_name = default_name
        prefix_to_strip = ''

        if lua_files:
            first_lua = lua_files[0]
            parts = first_lua.replace('\\', '/').split('/')
            if len(parts) > 1:
                parent_dir = '/'.join(parts[:-1])
                if all(f.replace('\\', '/').startswith(parent_dir + '/') for f in namelist if not f.endswith('/')):
                    prefix_to_strip = parent_dir + '/'
                    plugin_name = parts[-2]

        plugin_name = _dep.safe_clean_filename(plugin_name) or _dep.safe_clean_filename(default_name)
        if plugin_name.lower() == 'kunetskaevents' and not allow_protected:
            raise ValueError('KunetskaEvents is protected')
        dest_dir = os.path.join(_dep.SERVER_MODS_DIR, plugin_name)

        members = [m for m in zf.infolist() if not m.is_dir() and not m.filename.startswith('__MACOSX')]
        if len(members) > 2000:
            raise ValueError('Archive contains too many files')
        total_size = sum(m.file_size for m in members)
        if total_size > 200 * 1024 * 1024:
            raise ValueError('Archive expands beyond the 200 MiB safety limit')
        try:
            free_bytes = shutil.disk_usage(_dep.SERVER_MODS_DIR).free
        except OSError:
            free_bytes = shutil.disk_usage(os.path.dirname(_dep.SERVER_MODS_DIR)).free
        if free_bytes < total_size * 2:
            raise ValueError('Not enough disk space to extract the archive')

        os.makedirs(dest_dir, exist_ok=True)

        for member in zf.infolist():
            if member.is_dir() or member.filename.startswith('__MACOSX'):
                continue
            filename = member.filename.replace('\\', '/')
            if prefix_to_strip and filename.startswith(prefix_to_strip):
                rel_path = filename[len(prefix_to_strip):]
            else:
                rel_path = filename

            rel_path = os.path.normpath(rel_path)
            if rel_path.startswith('..') or os.path.isabs(rel_path) or rel_path == '.':
                continue

            dest_file = os.path.join(dest_dir, rel_path)
            os.makedirs(os.path.dirname(dest_file), exist_ok=True)
            with zf.open(member) as src_f, open(dest_file, 'wb') as dst_f:
                shutil.copyfileobj(src_f, dst_f)

        try:
            top_files = os.listdir(dest_dir)
            has_main = 'main.lua' in top_files or 'init.lua' in top_files
            lua_top = [f for f in top_files if f.endswith('.lua')]
            if not has_main and len(lua_top) == 1:
                shutil.copy2(os.path.join(dest_dir, lua_top[0]), os.path.join(dest_dir, 'main.lua'))
        except Exception:
            pass

        return plugin_name

@app.route('/api/server-plugins')
def api_server_plugins():
    # Server plugin inventory and file management are admin-only.
    denied = _dep.admin_required()
    if denied:
        return denied
    plugins = []
    if os.path.exists(_dep.SERVER_MODS_DIR):
        for d in sorted(os.listdir(_dep.SERVER_MODS_DIR)):
            p = os.path.join(_dep.SERVER_MODS_DIR, d)
            if os.path.isdir(p) and not d.startswith('.'):
                plugins.append(get_plugin_info(p, is_enabled=True))
    if os.path.exists(_dep.DISABLED_SERVER_MODS_DIR):
        for d in sorted(os.listdir(_dep.DISABLED_SERVER_MODS_DIR)):
            p = os.path.join(_dep.DISABLED_SERVER_MODS_DIR, d)
            if os.path.isdir(p) and not d.startswith('.'):
                plugins.append(get_plugin_info(p, is_enabled=False))
    return jsonify({
        'plugins': plugins,
        'count': len(plugins)
    })

@app.route('/api/server-plugins/toggle', methods=['POST'])
def api_server_plugins_toggle():
    denied = _dep.admin_required()
    if denied:
        return denied
    data, error = _dep._request_json_dict()
    if error:
        return error
    name = _dep.safe_clean_filename(data.get('name', ''))
    target_state = data.get('enable') # True = enable, False = disable
    restart = _dep._as_bool(data.get('restart', True), True)

    if not name or target_state is None:
        return jsonify({'error': 'Invalid arguments'}), 400
    target_state = _dep._as_bool(target_state)
    if name.lower() == 'kunetskaevents' and not target_state:
        return jsonify({'error': 'KunetskaEvents защищён от отключения'}), 403

    src_active = os.path.join(_dep.SERVER_MODS_DIR, name)
    src_disabled = os.path.join(_dep.DISABLED_SERVER_MODS_DIR, name)

    scheduled = None
    if restart:
        scheduled, conflict = _dep._begin_interactive_restart('plugins')
        if conflict:
            return conflict
    try:
        if target_state:
            if os.path.exists(src_disabled):
                shutil.move(src_disabled, src_active)
        else:
            if os.path.exists(src_active):
                shutil.move(src_active, src_disabled)
    except Exception:
        if scheduled:
            _dep.cancel_server_restart(scheduled.get('token'))
        raise

    return jsonify({'success': True, 'name': name, 'enabled': target_state,
                    'restart': scheduled})

@app.route('/api/server-plugins/batch', methods=['POST'])
def api_server_plugins_batch():
    denied = _dep.admin_required()
    if denied:
        return denied
    data, error = _dep._request_json_dict()
    if error:
        return error
    action = data.get('action') # 'enable', 'disable', 'delete'
    names = data.get('names', [])
    restart = _dep._as_bool(data.get('restart', True), True)
    
    if not action or not isinstance(names, list):
        return jsonify({'error': 'Invalid parameters'}), 400
    if action in ('disable', 'delete') and any(_dep.safe_clean_filename(n).lower() == 'kunetskaevents' for n in names):
        return jsonify({'error': 'KunetskaEvents защищён от отключения и удаления'}), 403

    scheduled = None
    if restart:
        scheduled, conflict = _dep._begin_interactive_restart('plugins')
        if conflict:
            return conflict

    processed = 0
    try:
        for name in names:
            name = _dep.safe_clean_filename(name)
            if not name:
                continue
            src_active = os.path.join(_dep.SERVER_MODS_DIR, name)
            src_disabled = os.path.join(_dep.DISABLED_SERVER_MODS_DIR, name)

            if action == 'disable':
                if os.path.exists(src_active):
                    shutil.move(src_active, src_disabled)
                    processed += 1
            elif action == 'enable':
                if os.path.exists(src_disabled):
                    shutil.move(src_disabled, src_active)
                    processed += 1
            elif action == 'delete':
                p = src_active if os.path.exists(src_active) else (src_disabled if os.path.exists(src_disabled) else None)
                if p:
                    shutil.rmtree(p)
                    processed += 1
    except Exception:
        if scheduled:
            _dep.cancel_server_restart(scheduled.get('token'))
        raise

    if scheduled and processed == 0:
        _dep.cancel_server_restart(scheduled.get('token'))
        scheduled = None

    return jsonify({'success': True, 'processed': processed, 'restart': scheduled})

@app.route('/api/server-plugins/file', methods=['GET', 'POST'])
def api_server_plugins_file():
    # Plugin sources are server code: admin-only for reading and writing.
    denied = _dep.admin_required()
    if denied:
        return denied
    if request.method == 'GET':
        plugin = request.args.get('plugin', '')
        filename = request.args.get('file', 'config.lua')
        
        target = get_safe_plugin_file_path(plugin, filename)
        if not target or not os.path.exists(target):
            return jsonify({'error': f'Файл не найден ({plugin}/{filename})', 'content': ''}), 404
        
        try:
            with open(target, 'r', encoding='utf-8', errors='replace') as f:
                content = f.read()
            return jsonify({'content': content, 'plugin': plugin, 'file': filename, 'size': len(content)})
        except Exception as e:
            return jsonify({'error': str(e), 'content': ''}), 500
    else:
        data, error = _dep._request_json_dict()
        if error:
            return error
        plugin = data.get('plugin', '')
        filename = data.get('file', 'config.lua')
        content = data.get('content', '')
        if not isinstance(content, str):
            return jsonify({'error': 'content должен быть строкой'}), 400
        if len(content) > 512 * 1024:
            return jsonify({'error': 'Файл плагина слишком большой'}), 400
        restart = _dep._as_bool(data.get('restart', True), True)

        target = get_safe_plugin_file_path(plugin, filename)
        if not target:
            return jsonify({'error': 'Недопустимый путь к файлу'}), 400

        scheduled = None
        if restart:
            scheduled, conflict = _dep._begin_interactive_restart('plugins')
            if conflict:
                return conflict
        try:
            _dep._atomic_write_text(target, content)
        except OSError as e:
            if scheduled:
                _dep.cancel_server_restart(scheduled.get('token'))
            return jsonify({'error': str(e)}), 500
        return jsonify({'success': True, 'restart': scheduled})

@app.route('/api/server-plugins/upload', methods=['POST'])
def api_server_plugins_upload():
    denied = _dep.admin_required()
    if denied:
        return denied
    if 'file' not in request.files:
        return jsonify({'error': 'No file part'}), 400
    file = request.files['file']
    fname = _dep.safe_clean_filename(file.filename)
    if not fname:
        return jsonify({'error': 'Invalid file'}), 400

    restart = request.form.get('restart') == 'true'
    scheduled = None
    if fname.endswith('.zip'):
        p_name = os.path.splitext(fname)[0]
        if restart:
            scheduled, conflict = _dep._begin_interactive_restart('plugins')
            if conflict:
                return conflict
        # mkstemp keeps the archive path unpredictable; the file is removed in finally.
        tmp_fd, tmp_zip = tempfile.mkstemp(suffix='.zip')
        os.close(tmp_fd)
        try:
            file.save(tmp_zip)
            p_name = extract_server_plugin_zip(
                tmp_zip, p_name, allow_protected=True)
        except ValueError as exc:
            if scheduled:
                _dep.cancel_server_restart(scheduled.get('token'))
            return jsonify({'error': str(exc)}), 400
        except Exception:
            if scheduled:
                _dep.cancel_server_restart(scheduled.get('token'))
            raise
        finally:
            if os.path.exists(tmp_zip):
                os.remove(tmp_zip)
    elif fname.endswith('.lua'):
        p_name = os.path.splitext(fname)[0]
        if restart:
            scheduled, conflict = _dep._begin_interactive_restart('plugins')
            if conflict:
                return conflict
        try:
            dest_dir = os.path.join(_dep.SERVER_MODS_DIR, p_name)
            os.makedirs(dest_dir, exist_ok=True)
            file.save(os.path.join(dest_dir, 'main.lua'))
        except Exception:
            if scheduled:
                _dep.cancel_server_restart(scheduled.get('token'))
            raise
    else:
        return jsonify({'error': 'Only .zip or .lua files allowed'}), 400

    return jsonify({'success': True, 'name': p_name, 'restart': scheduled})


@app.route('/api/mods/updates')
def api_mods_updates():
    if not _dep.role_allows('operator'):
        return jsonify({'success': False, 'error': 'Operator or admin role required'}), 403
    return jsonify(_dep.mod_versions.check_updates(
        _dep.mod_versions.bundle_version(_dep.SERVER_MODS_DIR),
        os.path.join(_dep._DASHBOARD_DIR, 'data', 'mod_updates.json'),
        refresh=request.args.get('refresh') == '1', proxy=_dep.notifier.proxy()))


def register(flask_app, deps):
    global _dep
    _dep = deps
    for rule, options, view in app.rules:
        flask_app.add_url_rule(rule, endpoint=view.__name__, view_func=view, **options)
