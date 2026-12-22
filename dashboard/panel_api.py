"""Panel shell: login/session views, status, branding, notify and game admin routes."""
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

# ----------------- PANEL BRAND LOGO ----------------- #
# A custom panel logo is an admin-uploaded PNG/JPEG/WebP stored under a fixed
# name in dashboard/data (or KUNETSKA_BRAND_LOGO_DIR / KUNETSKA_DATA_DIR).
# It replaces the stock SVG in the sidebar and on the login screen. SVG and
# arbitrary files are rejected; bytes are validated, never served from the
# uploaded filename.
_BRAND_LOGO_MAX_BYTES = 2 * 1024 * 1024
_BRAND_LOGO_SPECS = {
    '.png': ('png', 'image/png'),
    '.jpg': ('jpg', 'image/jpeg'),
    '.jpeg': ('jpg', 'image/jpeg'),
    '.webp': ('webp', 'image/webp'),
}
_BRAND_LOGO_NAMES = (
    ('png', 'brand_logo.png', 'image/png'),
    ('jpg', 'brand_logo.jpg', 'image/jpeg'),
    ('webp', 'brand_logo.webp', 'image/webp'),
)


def _brand_logo_dir():
    return (os.environ.get('KUNETSKA_BRAND_LOGO_DIR')
            or os.environ.get('KUNETSKA_DATA_DIR')
            or os.path.join(_dep._DASHBOARD_DIR, 'data'))


def _brand_logo_ext_spec(filename):
    base = _dep.safe_clean_filename(filename or '')
    _, ext = os.path.splitext(base)
    return _BRAND_LOGO_SPECS.get(ext.lower())


def _brand_logo_bytes_format(data):
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'png'
    if data.startswith(b'\xff\xd8\xff'):
        return 'jpg'
    if len(data) >= 12 and data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'webp'
    return None


def _brand_logo_png_dimensions(data):
    if not data.startswith(b'\x89PNG\r\n\x1a\n') or len(data) < 33:
        return None
    pos = 8
    first = True
    saw_idat = False
    saw_iend = False
    dims = None
    while pos + 12 <= len(data):
        length = int.from_bytes(data[pos:pos + 4], 'big')
        ctype = data[pos + 4:pos + 8]
        end = pos + 12 + length
        if end > len(data):
            return None
        chunk = data[pos + 8:pos + 8 + length]
        if first:
            if ctype != b'IHDR' or length != 13:
                return None
            width = int.from_bytes(chunk[0:4], 'big')
            height = int.from_bytes(chunk[4:8], 'big')
            if not (0 < width <= 32768 and 0 < height <= 32768):
                return None
            dims = (width, height)
            first = False
        elif ctype == b'IDAT':
            saw_idat = True
        elif ctype == b'IEND':
            if length != 0:
                return None
            saw_iend = True
            break
        pos = end
    if not (dims and saw_idat and saw_iend):
        return None
    return dims


def _brand_logo_jpeg_dimensions(data):
    if not data.startswith(b'\xff\xd8') or b'\xff\xd9' not in data[2:]:
        return None
    if b'\xff\xda' not in data:
        return None
    pos = 2
    dims = None
    sof_markers = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                   0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
    while pos < len(data):
        if data[pos] != 0xFF:
            pos += 1
            continue
        while pos < len(data) and data[pos] == 0xFF:
            pos += 1
        if pos >= len(data):
            break
        marker = data[pos]
        pos += 1
        if marker in (0xD8, 0xD9, 0x01) or 0xD0 <= marker <= 0xD7:
            continue
        if pos + 2 > len(data):
            return None
        seg_len = int.from_bytes(data[pos:pos + 2], 'big')
        if seg_len < 2 or pos + seg_len > len(data):
            return None
        if marker in sof_markers:
            if seg_len < 7:
                return None
            height = int.from_bytes(data[pos + 3:pos + 5], 'big')
            width = int.from_bytes(data[pos + 5:pos + 7], 'big')
            if not (0 < width <= 32768 and 0 < height <= 32768):
                return None
            dims = (width, height)
        if marker == 0xDA:
            break
        pos += seg_len
    return dims


def _brand_logo_webp_dimensions(data):
    if len(data) < 30 or data[:4] != b'RIFF' or data[8:12] != b'WEBP':
        return None
    riff_size = int.from_bytes(data[4:8], 'little')
    if riff_size < 12 or 8 + riff_size > len(data):
        return None
    chunk = data[12:16]
    chunk_size = int.from_bytes(data[16:20], 'little')
    if 20 + chunk_size > len(data):
        return None
    if chunk == b'VP8 ':
        if chunk_size < 10 or data[23:26] != b'\x9d\x01\x2a':
            return None
        width = int.from_bytes(data[26:28], 'little') & 0x3FFF
        height = int.from_bytes(data[28:30], 'little') & 0x3FFF
    elif chunk == b'VP8L':
        if chunk_size < 5 or data[20] != 0x2F:
            return None
        bits = int.from_bytes(data[21:25], 'little')
        width = (bits & 0x3FFF) + 1
        height = ((bits >> 14) & 0x3FFF) + 1
    elif chunk == b'VP8X':
        if chunk_size < 10:
            return None
        width = 1 + int.from_bytes(data[24:27], 'little')
        height = 1 + int.from_bytes(data[27:30], 'little')
    else:
        return None
    if not (0 < width <= 32768 and 0 < height <= 32768):
        return None
    return (width, height)


def _brand_logo_dimensions(data, fmt):
    if fmt == 'png':
        return _brand_logo_png_dimensions(data)
    if fmt == 'jpg':
        return _brand_logo_jpeg_dimensions(data)
    if fmt == 'webp':
        return _brand_logo_webp_dimensions(data)
    return None


def _brand_logo_candidates():
    directory = _brand_logo_dir()
    return [(fmt, os.path.join(directory, name), mimetype)
            for fmt, name, mimetype in _BRAND_LOGO_NAMES]


def _brand_logo_meta():
    best = None
    for fmt, path, mimetype in _brand_logo_candidates():
        try:
            if not os.path.isfile(path):
                continue
            stat = os.stat(path)
            with open(path, 'rb') as handle:
                data = handle.read(_BRAND_LOGO_MAX_BYTES + 1)
        except OSError:
            continue
        if not data or len(data) > _BRAND_LOGO_MAX_BYTES:
            continue
        version = hashlib.sha256(data).hexdigest()[:16]
        if best is None or stat.st_mtime_ns > best[0]:
            best = (stat.st_mtime_ns, {
                'format': fmt, 'path': path, 'mimetype': mimetype, 'version': version,
            })
    return best[1] if best else None


def _brand_logo_url():
    meta = _brand_logo_meta()
    if not meta:
        return ''
    return url_for('brand_logo', v=meta['version'])


def _remove_brand_logo_files(keep=None):
    keep_abs = os.path.abspath(keep) if keep else None
    removed = 0
    for _, path, _ in _brand_logo_candidates():
        if keep_abs and os.path.abspath(path) == keep_abs:
            continue
        try:
            if os.path.isfile(path) or os.path.islink(path):
                os.remove(path)
                removed += 1
        except OSError:
            _dep.app.logger.warning('Could not remove old brand logo %s', path, exc_info=True)
    return removed


def _brand_logo_audit(action, detail):
    try:
        _dep.audit_action(_dep._current_username(), action, detail)
    except Exception:
        _dep.app.logger.exception('brand logo audit failed')


@app.route('/branding/logo', methods=['GET'])
def brand_logo():
    meta = _brand_logo_meta()
    if not meta:
        return jsonify({'error': 'No custom logo'}), 404
    try:
        response = send_from_directory(
            _brand_logo_dir(), os.path.basename(meta['path']),
            mimetype=meta['mimetype'], conditional=True, etag=True, max_age=0)
    except Exception:
        return jsonify({'error': 'No custom logo'}), 404
    if request.args.get('v') == meta['version']:
        response.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
    else:
        response.headers['Cache-Control'] = 'no-cache'
    response.headers['Content-Disposition'] = 'inline'
    return response


@app.route('/api/branding/logo', methods=['POST'])
def api_brand_logo_upload():
    denied = _dep.admin_required()
    if denied:
        return denied
    content_length = request.content_length
    if content_length is not None and content_length > _BRAND_LOGO_MAX_BYTES + 64 * 1024:
        return jsonify({'success': False, 'error': 'File is too large (max 2 MB)',
                        'code': 'too_large'}), 413
    if 'file' not in request.files:
        return jsonify({'success': False, 'error': 'No file part',
                        'code': 'missing_file'}), 400
    file = request.files.get('file')
    if not file or not (file.filename or '').strip():
        return jsonify({'success': False, 'error': 'No file selected',
                        'code': 'missing_file'}), 400
    spec = _brand_logo_ext_spec(file.filename)
    if not spec:
        return jsonify({'success': False, 'error': 'PNG, JPEG or WebP is required',
                        'code': 'unsupported_type'}), 415
    expected_fmt = spec[0]
    chunks = bytearray()
    try:
        while True:
            chunk = file.stream.read(64 * 1024)
            if not chunk:
                break
            chunks.extend(chunk)
            if len(chunks) > _BRAND_LOGO_MAX_BYTES:
                return jsonify({'success': False, 'error': 'File is too large (max 2 MB)',
                                'code': 'too_large'}), 413
    except OSError:
        return jsonify({'success': False, 'error': 'Invalid image file',
                        'code': 'invalid_image'}), 400
    data = bytes(chunks)
    if not data:
        return jsonify({'success': False, 'error': 'Invalid image file',
                        'code': 'invalid_image'}), 400
    actual_fmt = _brand_logo_bytes_format(data)
    if actual_fmt is None:
        return jsonify({'success': False, 'error': 'PNG, JPEG or WebP is required',
                        'code': 'unsupported_type'}), 415
    if actual_fmt != expected_fmt:
        return jsonify({'success': False, 'error': 'File contents do not match the extension',
                        'code': 'extension_mismatch'}), 415
    if _brand_logo_dimensions(data, actual_fmt) is None:
        return jsonify({'success': False, 'error': 'Invalid image file',
                        'code': 'invalid_image'}), 400

    directory = _brand_logo_dir()
    try:
        os.makedirs(directory, exist_ok=True)
        if shutil.disk_usage(directory).free < len(data) + 64 * 1024:
            return jsonify({'success': False, 'error': 'Not enough disk space',
                            'code': 'storage_error'}), 507
    except OSError:
        return jsonify({'success': False, 'error': 'Could not store the logo',
                        'code': 'storage_error'}), 507
    name = next(name for fmt, name, _ in _BRAND_LOGO_NAMES if fmt == actual_fmt)
    target = os.path.join(directory, name)
    tmp = os.path.join(directory, '.tmp-brand-logo-%s' % secrets.token_hex(6))
    try:
        with open(tmp, 'wb') as handle:
            handle.write(data)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        os.replace(tmp, target)
        try:
            os.chmod(target, 0o644)
        except OSError:
            pass
    except OSError:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        _dep.app.logger.exception('Brand logo save failed')
        return jsonify({'success': False, 'error': 'Could not store the logo',
                        'code': 'storage_error'}), 507
    _remove_brand_logo_files(keep=target)
    meta = _brand_logo_meta()
    logo_url = url_for('brand_logo', v=meta['version']) if meta else ''
    version = meta['version'] if meta else ''
    _brand_logo_audit('branding.logo_upload', {'format': actual_fmt, 'size': len(data)})
    return jsonify({'success': True, 'custom': True, 'logo_url': logo_url,
                    'version': version, 'format': actual_fmt, 'size': len(data)})


@app.route('/api/branding/logo/reset', methods=['POST'])
@app.route('/api/branding/logo', methods=['DELETE'])
def api_brand_logo_reset():
    denied = _dep.admin_required()
    if denied:
        return denied
    removed = _remove_brand_logo_files()
    _brand_logo_audit('branding.logo_reset', {'removed': removed})
    return jsonify({'success': True, 'custom': False, 'removed': removed, 'logo_url': ''})


@app.route('/login', methods=['GET', 'POST'])
def login():
    if session.get('user'):
        return redirect(url_for('index'))

    error = None
    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        password = request.form.get('password') or ''
        ip = _dep._client_ip()
        locked = _dep._login_lock_remaining(ip)

        if locked:
            error = f'Слишком много попыток. Повторите через {locked} сек.'
        else:
            local = _dep.local_authenticate(username, password)
            authenticated = local if local is not None else (
                username in _dep.DASHBOARD_ALLOWED_USERS and _dep._pam_authenticate(username, password))
            if authenticated:
                session.clear()
                session['user'] = username
                session['auth_type'] = 'local' if local is not None else 'pam'
                session.permanent = True
                _dep._login_failures.pop(ip, None)
                return redirect(_dep._safe_next(request.args.get('next') or request.form.get('next')))
            _dep._record_login_failure(ip)
            error = 'Неверный логин или пароль.'

        if error:
            time.sleep(0.35)

    return render_template('login.html', error=error, brand_logo_url=_brand_logo_url())


@app.route('/logout', methods=['POST'])
def logout():
    session.clear()
    return redirect(url_for('login'))


@app.route('/')
def index():
    return render_template('index.html', current_user=session.get('user', ''),
                           current_role=_dep.current_role(),
                           brand_logo_url=_brand_logo_url(),
                           audio_module_enabled=_dep.AUDIO_MODULE_ENABLED)

def _status_race_snapshot():
    """Compact, read-only view of the KunetskaEvents state for /api/status.

    Mirrors the file used by /api/events/status, but never raises: a missing,
    unreadable or malformed state file degrades to an idle snapshot so the
    global status endpoint always answers.
    """
    snapshot = {
        'phase': 'idle',
        'mode': 'race',
        'elapsed': 0,
        'countdown': 0,
        'ready_count': 0,
        'ready_total': 0,
        'ready_deadline': 0,
        'ready_required': 0,
        'participants_count': 0,
        'finish': None,
        'car_name': '',
    }
    try:
        state = _dep._read_events_state()
    except Exception:
        state = {}
    if not isinstance(state, dict):
        return snapshot

    phase = state.get('phase')
    if isinstance(phase, str) and phase:
        snapshot['phase'] = phase
    mode = state.get('mode')
    if isinstance(mode, str) and mode:
        snapshot['mode'] = mode
    car_name = state.get('car_name')
    if isinstance(car_name, str):
        snapshot['car_name'] = car_name

    for key in ('elapsed', 'countdown', 'ready_count', 'ready_total',
                'ready_deadline', 'ready_required'):
        try:
            snapshot[key] = int(state.get(key) or 0)
        except (TypeError, ValueError):
            snapshot[key] = 0

    participants = state.get('participants')
    if isinstance(participants, (list, tuple, dict)):
        snapshot['participants_count'] = len(participants)

    finish = state.get('finish')
    snapshot['finish'] = finish if isinstance(finish, dict) else None
    return snapshot


def _feature_availability():
    """Which event features are available."""
    events_server = os.path.isfile(os.path.join(_dep.SERVER_MODS_DIR, 'KunetskaEvents', 'main.lua'))
    events_client = os.path.isfile(os.path.join(_dep.MODS_DIR, 'KunetskaEvents.zip'))
    events_state = bool(_dep._read_events_state())
    events_available = bool((events_server and events_client) or events_state)
    return {
        'events': bool(events_server and events_client),
        'time': events_available,
    }


def _status_metrics():
    proc = _dep.get_server_process()
    if not proc['running']:
        return {'cpu': 0, 'mem_mb': 0, 'players': 0}
    players, _ = _dep._player_count()
    return {'cpu': proc['cpu'], 'mem_mb': proc['memory_mb'], 'players': players}


@app.route('/api/status')
def api_status():
    proc = _dep.get_server_process()
    time_state = _dep.get_time_state()
    config = _dep.parse_toml_simple(_dep.CONFIG_PATH)
    disk = _dep.get_disk_info()
    player_total, players_source = _dep._player_count()
    
    active_mods_count = len([f for f in os.listdir(_dep.MODS_DIR) if f.endswith('.zip') and f != 'BeamMP.zip']) if os.path.exists(_dep.MODS_DIR) else 0
    disabled_mods_count = len([f for f in os.listdir(_dep.DISABLED_MODS_DIR) if f.endswith('.zip') and f != 'BeamMP.zip']) if os.path.exists(_dep.DISABLED_MODS_DIR) else 0
    
    active_server_mods = len([f for f in os.listdir(_dep.SERVER_MODS_DIR) if os.path.isdir(os.path.join(_dep.SERVER_MODS_DIR, f)) and not f.startswith('.')]) if os.path.exists(_dep.SERVER_MODS_DIR) else 0
    disabled_server_mods = len([f for f in os.listdir(_dep.DISABLED_SERVER_MODS_DIR) if os.path.isdir(os.path.join(_dep.DISABLED_SERVER_MODS_DIR, f)) and not f.startswith('.')]) if os.path.exists(_dep.DISABLED_SERVER_MODS_DIR) else 0

    return jsonify({
        'online': proc['running'],
        'pid': proc['pid'],
        'cpu': proc['cpu'],
        'cpu_cores': os.cpu_count() or 1,
        'memory_mb': proc['memory_mb'],
        'uptime': proc['uptime'],
        'time': time_state.get('time', ''),
        'time_available': bool(time_state.get('available')),
        'time_frozen': bool(time_state.get('time_frozen')),
        'time_day_length': int(time_state.get('time_day_length') or _dep.TIME_DAY_LENGTH_DEFAULT),
        'time_source': time_state.get('source', 'kunetska'),
        'raw_time': time_state.get('raw_time', 0),
        'frozen': time_state.get('time_frozen', False),
        'players': player_total,
        'players_source': players_source,
        'server_name': config.get('Name', 'BeamMP Server'),
        'map': config.get('Map', '/levels/gridmap_v2/info.json'),
        'port': config.get('Port', '30814'),
        'max_players': config.get('MaxPlayers', '10'),
        'disk': disk,
        'active_mods_count': active_mods_count,
        'disabled_mods_count': disabled_mods_count,
        'active_server_mods': active_server_mods,
        'disabled_server_mods': disabled_server_mods,
        'race': _status_race_snapshot(),
        'features': _feature_availability(),
        'updated_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'updated_at_ts': int(time.time()),
        'status_source': 'dashboard'
    })

@app.route('/metrics')
def prometheus_metrics():
    """Minimal Prometheus scrape endpoint; no external stack required."""
    proc = _dep.get_server_process()
    cores = os.cpu_count() or 1
    time_state = _dep.get_time_state()
    config = _dep.parse_toml_simple(_dep.CONFIG_PATH)
    disk = _dep.get_disk_info()
    player_total, _players_source = _dep._player_count()
    race = _status_race_snapshot()
    health = _dep.notifier.status()
    cpu = proc.get('cpu') or 0
    last_success = health.get('last_success')
    last_success_epoch = None
    if isinstance(last_success, str):
        try:
            last_success_epoch = datetime.fromisoformat(last_success.replace('Z', '+00:00')).timestamp()
        except ValueError:
            last_success_epoch = None
    snapshot = {
        'up': True,
        'build': {
            'version': _dep.mod_versions.bundle_version(_dep.SERVER_MODS_DIR) or 'dev',
            'python': '%d.%d.%d' % sys.version_info[:3],
        },
        'server': {
            'running': proc.get('running', False),
            'cpu': proc.get('cpu'),
            'cpu_normalized': round(cpu / cores, 1),
            'cores': cores,
            'memory_mb': proc.get('memory_mb'),
            'uptime_seconds': proc.get('uptime_seconds'),
            'players': player_total,
            'max_players': config.get('MaxPlayers', 10),
        },
        'time': {
            'module': time_state.get('module_enabled', True),
            'available': time_state.get('available', False),
            'frozen': time_state.get('time_frozen', False),
            'day_length_seconds': time_state.get('time_day_length'),
        },
        'race': {
            'active': race.get('phase') not in (None, '', 'idle'),
            'elapsed_seconds': race.get('elapsed', 0),
        },
        'modules': _dep.prometheus.module_flags(
            os.path.join(_dep.SERVER_MODS_DIR, 'KunetskaEvents', 'modules.runtime'),
            os.path.join(_dep.SERVER_MODS_DIR, 'KunetskaEvents', 'modules.json')),
        'notifications': {
            'enabled': bool(_dep.notifier.settings().get('enabled')),
            'queue': health.get('queue_size', 0),
            'spooled': health.get('spooled', 0),
            'sent': health.get('sent', 0),
            'failed': health.get('failed', 0),
            'last_success_epoch': last_success_epoch,
        },
        'disk': {
            'used_percent': disk.get('percent'),
            'free_bytes': disk.get('free'),
            'total_bytes': disk.get('total'),
        },
    }
    return Response(_dep.prometheus.render(snapshot), content_type=_dep.prometheus.CONTENT_TYPE)


try:
    from . import game_admins
except ImportError:
    import game_admins

_game_admins_lock = threading.Lock()


@app.route('/api/p0/game-admins', methods=['GET', 'POST'])
@app.route('/api/p0/game-admins/<admin_id>', methods=['DELETE'])
def api_game_admins(admin_id=None):
    if not _dep.role_allows('admin'):
        return jsonify(success=False, error='Admin role required', code='forbidden'), 403
    path = os.path.join(_dep.SERVER_MODS_DIR, 'KunetskaEvents', 'admins.txt')
    if request.method != 'GET':
        try:
            data = request.get_json(silent=True) if request.method == 'POST' else None
            admin_id = game_admins.normalize_id(data.get('id') if isinstance(data, dict) else admin_id)
        except ValueError as exc:
            return jsonify(success=False, error=str(exc), code='invalid_id'), 400
        with _game_admins_lock:
            if not os.path.isdir(os.path.dirname(path)):
                return jsonify(success=False, error='KunetskaEvents is not installed', code='mod_missing'), 409
            ids = game_admins.read_ids(path)
            if request.method == 'POST':
                if admin_id not in ids:
                    if len(ids) >= 100:
                        return jsonify(success=False, error='Maximum 100 IDs', code='limit_reached'), 409
                    ids.append(admin_id)
                    game_admins.write_ids(path, ids)
                _dep.audit_action(session.get('user'), 'game_admins.add', {'id': admin_id})
            else:
                if admin_id not in ids:
                    return jsonify(success=False, error='ID not found', code='not_found'), 404
                ids.remove(admin_id)
                game_admins.write_ids(path, ids)
                _dep.audit_action(session.get('user'), 'game_admins.remove', {'id': admin_id})
    else:
        ids = game_admins.read_ids(path)
    players, _, fresh = _dep._read_players_file(include_identifiers=True)
    names = {str(p.get('beammp', '')): p['name'] for p in players} if fresh else {}
    return jsonify(success=True, admins=[{'id': value, 'name': names.get(value, '')} for value in ids], configured=bool(ids))


@app.route('/api/notify/settings', methods=['GET', 'POST'])
@app.route('/api/notify/status', methods=['GET'])
@app.route('/api/notify/test', methods=['POST'])
def api_notify():
    if not _dep.role_allows('admin'):
        return jsonify(success=False, error='Admin role required', code='forbidden'), 403
    if request.path.endswith('/status'):
        return jsonify(success=True, **_dep.notifier.status())
    if request.path.endswith('/test'):
        result = _dep.notifier.test()
        _dep.audit_action(session.get('user'), 'notify.test', {'success': result['success'], 'results': result['results']})
        result['status'] = _dep.notifier.status()
        return jsonify(result)
    if request.method == 'GET':
        return jsonify(success=True, settings=_dep.notifier.settings(), status=_dep.notifier.status())
    data = request.get_json(silent=True)
    try:
        settings = _dep.notifier.save(data)
    except (ValueError, TypeError) as exc:
        return jsonify(success=False, error=str(exc), code='invalid_settings'), 400
    _dep.audit_action(session.get('user'), 'notify.settings', {'updated': True})
    return jsonify(success=True, settings=settings, status=_dep.notifier.status())


def register(flask_app, deps):
    global _dep
    _dep = deps
    for rule, options, view in app.rules:
        flask_app.add_url_rule(rule, endpoint=view.__name__, view_func=view, **options)
