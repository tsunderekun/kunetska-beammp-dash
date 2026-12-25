"""Track library cache helpers and /api/events/tracks routes."""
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

# ----------------- TRACK LIBRARY (CACHE OF GENERATED TRACKS) ----------------- #
_TRACK_DB_LOCK = threading.RLock()
_TRACK_PUBLISH_LOCK = threading.RLock()
_TRACK_PUBLISH_SIGNATURE = None
_TRACK_MAP_ID_CACHE = {}
_TRACK_MAP_ID_LOCK = threading.Lock()
_TRACK_WATCH_ENABLED = True
_TRACK_SETTINGS_CACHE = {'signature': None, 'value': None}
_TRACK_WATCH_CONTEXT_CACHE = {'signature': None, 'ctx': None}
_TRACK_RUNTIME_FALLBACK = None
_TRACK_RUNTIME_FALLBACK_LOCK = threading.Lock()


def _track_db_path():
    try:
        return _dep._p0_backend_module.database_path()
    except Exception:
        dashboard_dir = os.path.dirname(os.path.abspath(__file__))
        return os.environ.get('KUNETSKA_DB_PATH',
                              os.path.join(dashboard_dir, 'data', 'kunetska.db'))


def _track_runtime_dir():
    runtime = getattr(_dep, 'EVENTS_RUNTIME_DIR', None)
    if runtime:
        return runtime
    # C1: never fall back to a predictable shared /tmp path.  Use one private
    # 0700 temp directory per process instead (unknown name to other users).
    global _TRACK_RUNTIME_FALLBACK
    with _TRACK_RUNTIME_FALLBACK_LOCK:
        cached = _TRACK_RUNTIME_FALLBACK
        if cached and os.path.isdir(cached):
            return cached
        try:
            path = tempfile.mkdtemp(prefix='ke_track_runtime_')
            os.chmod(path, 0o700)
        except OSError:
            path = os.path.join(tempfile.gettempdir(),
                                'ke_track_runtime_' + secrets.token_hex(12))
            try:
                os.makedirs(path, mode=0o700, exist_ok=True)
            except OSError:
                pass
        _TRACK_RUNTIME_FALLBACK = path
        return path


def _track_settings_signature():
    path = _dep.EVENTS_POOL_CFG_PATH
    try:
        st = os.stat(path)
    except OSError:
        return (os.path.abspath(path), None, None, None)
    return (os.path.abspath(path), st.st_mtime_ns, st.st_size,
            getattr(st, 'st_ctime_ns', 0))


def _track_settings_from_file():
    """Read track settings from pool_config.json without a full vehicle scan."""
    mode = _dep.EVENTS_TRACKS_MODE_DEFAULT
    max_tracks = _dep.EVENTS_TRACKS_MAX_DEFAULT
    dedupe = _dep.EVENTS_TRACKS_DEDUPE_DEFAULT
    try:
        with open(_dep.EVENTS_POOL_CFG_PATH, 'r', encoding='utf-8') as handle:
            raw = json.load(handle)
    except Exception:
        raw = None
    if isinstance(raw, dict):
        if 'tracks_mode' in raw:
            mode = _dep._sanitize_tracks_mode(raw.get('tracks_mode'))
        if 'tracks_max' in raw:
            max_tracks = _dep._sanitize_tracks_max(raw.get('tracks_max'))
        if 'tracks_dedupe' in raw:
            dedupe = _dep._sanitize_tracks_dedupe(raw.get('tracks_dedupe'))
    return {'tracks_mode': mode, 'tracks_max': max_tracks,
            'tracks_dedupe': dedupe}


def _track_settings():
    """Track settings cached by pool_config.json mtime/size (watcher hot path)."""
    signature = _track_settings_signature()
    cached = _TRACK_SETTINGS_CACHE
    if cached.get('signature') == signature and cached.get('value') is not None:
        return dict(cached['value'])
    value = _track_settings_from_file()
    _TRACK_SETTINGS_CACHE['signature'] = signature
    _TRACK_SETTINGS_CACHE['value'] = dict(value)
    return value


def _track_file_sha256(path):
    try:
        st = os.stat(path)
    except OSError:
        return ''
    mtime_ns = getattr(st, 'st_mtime_ns', int(st.st_mtime * 1000000000))
    key = (os.path.abspath(path), st.st_size, mtime_ns)
    with _TRACK_MAP_ID_LOCK:
        cached = _TRACK_MAP_ID_CACHE.get(key)
    if cached:
        return cached
    digest = hashlib.sha256()
    try:
        with open(path, 'rb') as handle:
            for chunk in iter(lambda: handle.read(262144), b''):
                digest.update(chunk)
    except OSError:
        return ''
    value = digest.hexdigest()
    with _TRACK_MAP_ID_LOCK:
        if len(_TRACK_MAP_ID_CACHE) > 256:
            _TRACK_MAP_ID_CACHE.clear()
        _TRACK_MAP_ID_CACHE[key] = value
    return value


def _track_zip_has_levels(path):
    """True when a client zip carries map/level files (cached by stat)."""
    try:
        st = os.stat(path)
    except OSError:
        return False
    mtime_ns = getattr(st, 'st_mtime_ns', int(st.st_mtime * 1000000000))
    key = ('levels', os.path.abspath(path), st.st_size, mtime_ns)
    with _TRACK_MAP_ID_LOCK:
        cached = _TRACK_MAP_ID_CACHE.get(key)
    if cached is not None:
        return bool(cached)
    value = False
    try:
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                if name.lower().startswith('levels/'):
                    value = True
                    break
    except Exception:
        value = False
    with _TRACK_MAP_ID_LOCK:
        if len(_TRACK_MAP_ID_CACHE) > 512:
            _TRACK_MAP_ID_CACHE.clear()
        _TRACK_MAP_ID_CACHE[key] = value
    return value


def _track_map_sig():
    """Fingerprint of active map-affecting client mods (levels/ in the zip).

    Client HUD, UI, vehicle, music and winter config zips do not change roads or
    maps, so updating KunetskaEvents.zip or a car mod must not hide the whole
    track library. A mod that ships levels/ still changes the signature and
    isolates old routes on that map.
    """
    entries = []
    try:
        names = sorted(os.listdir(_dep.MODS_DIR))
    except OSError:
        names = []
    for name in names:
        if not name.lower().endswith('.zip'):
            continue
        # Our own client archives are updated on every release; their files
        # never add levels/ and must not invalidate cached routes.
        if name.lower().startswith('kunetska'):
            continue
        path = os.path.join(_dep.MODS_DIR, name)
        if not _track_zip_has_levels(path):
            continue
        try:
            st = os.stat(path)
        except OSError:
            continue
        mtime_ns = getattr(st, 'st_mtime_ns', int(st.st_mtime * 1000000000))
        entries.append('%s:%d:%d' % (name, st.st_size, mtime_ns))
    if not entries:
        entries = ['<none>']
    return hashlib.sha256(
        ('ke-mapmods-v1\0' + '\n'.join(entries)).encode('utf-8')).hexdigest()[:16]


def _track_map_fp(map_path, mod_maps=None):
    map_path = str(map_path or '').strip()
    if not map_path:
        return ''
    stock_paths = {item.get('path') for item in _dep.STOCK_MAPS}
    if map_path in stock_paths:
        source = 'stock\0'
    else:
        zip_name = ''
        candidates = mod_maps
        if candidates is None:
            try:
                candidates = _dep.scan_mod_maps()
            except Exception:
                candidates = []
        for entry in candidates or []:
            if not isinstance(entry, dict) or entry.get('path') != map_path:
                continue
            zip_name = entry.get('mod_file') or ''
            break
        if zip_name:
            digest = _track_file_sha256(os.path.join(_dep.MODS_DIR, zip_name))
            source = 'mod\0' + digest
        else:
            source = 'unknown\0'
    return hashlib.sha256(
        ('ke-map-v1\0' + map_path + '\0' + source).encode('utf-8')).hexdigest()[:16]


def _track_map_name(map_path, options=None):
    map_path = str(map_path or '').strip()
    if not map_path:
        return ''
    for item in options or []:
        if isinstance(item, dict) and item.get('path') == map_path:
            return _dep._map_option_field(item.get('name') or map_path)
    for item in _dep.STOCK_MAPS:
        if item.get('path') == map_path:
            return _dep._map_option_field(item.get('name') or map_path)
    if map_path.endswith('/info.json') and map_path.count('/') >= 2:
        fallback = map_path.rsplit('/', 2)[-2]
    else:
        fallback = os.path.basename(map_path)
    return _dep._map_option_field(fallback or map_path)


def _track_current_map_context(map_path=None, map_name=None, mod_maps=None,
                               options=None):
    if map_path is None:
        map_path = _dep._events_current_map_path()
    map_path = str(map_path or '').strip()
    name = map_name if map_name is not None else _track_map_name(map_path, options)
    map_fp = _track_map_fp(map_path, mod_maps) if map_path else ''
    return {
        'map_path': map_path,
        'map_fp': map_fp,
        'map_sig': _track_map_sig(),
        'algo': _dep.track_library.TRACK_ALGO_VERSION,
        'name': name,
    }


def _track_publish_context(force=False, context=None, runtime_dir=None,
                           db_path=None, settings=None):
    """Publish current_map.txt and rebuild the runtime track projection."""
    runtime = runtime_dir or _track_runtime_dir()
    ctx = context or _dep._track_current_map_context()
    if not (ctx.get('map_path') or '').strip():
        ctx = {'map_path': '', 'map_fp': '', 'map_sig': '', 'algo': '',
               'name': ''}
    global _TRACK_PUBLISH_SIGNATURE
    with _TRACK_PUBLISH_LOCK:
        try:
            cfg = settings if isinstance(settings, dict) else _track_settings()
            tracks_max = _dep._sanitize_tracks_max(
                cfg.get('tracks_max', _dep.EVENTS_TRACKS_MAX_DEFAULT))
            tracks_mode = _dep._sanitize_tracks_mode(
                cfg.get('tracks_mode', _dep.EVENTS_TRACKS_MODE_DEFAULT))
            signature = (
                os.path.abspath(runtime),
                ctx.get('map_path') or '',
                ctx.get('map_fp') or '',
                ctx.get('map_sig') or '',
                ctx.get('algo') or '',
                tracks_max,
                tracks_mode,
            )
            if not force and _TRACK_PUBLISH_SIGNATURE == signature:
                current_map_file = os.path.join(runtime, 'current_map.txt')
                index_file = os.path.join(runtime, 'tracks_index.txt')
                rating_file = os.path.join(runtime, 'tracks_rating.txt')
                if (os.path.isfile(current_map_file) and os.path.isfile(index_file)
                        and os.path.isfile(rating_file)):
                    return False
            algo = ctx.get('algo') or ''
            _dep.track_library.write_current_map(
                runtime, ctx.get('map_path') or '', ctx.get('map_fp') or '',
                ctx.get('map_sig') or '', algo, ctx.get('name') or '')
            _dep.track_library.build_runtime_projection(
                db_path or _dep._track_db_path(), runtime,
                map_path=ctx.get('map_path') or '',
                map_fp=ctx.get('map_fp') or '',
                map_sig=ctx.get('map_sig') or '',
                algo=algo,
                tracks_max=tracks_max,
                tracks_mode=tracks_mode)
            _TRACK_PUBLISH_SIGNATURE = signature
            return True
        except Exception:
            _TRACK_PUBLISH_SIGNATURE = None
            try:
                _dep.app.logger.warning('track runtime projection failed', exc_info=True)
            except Exception:
                pass
            return False


def _track_publish_for_map_options(current_path, current_name, options=None,
                                   mod_maps=None):
    if not current_path:
        return _track_publish_context(
            context={'map_path': '', 'map_fp': '', 'map_sig': _track_map_sig(),
                     'algo': _dep.track_library.TRACK_ALGO_VERSION, 'name': ''})
    context = _dep._track_current_map_context(
        map_path=current_path, map_name=current_name or '',
        mod_maps=mod_maps, options=options)
    return _track_publish_context(context=context)


def _track_watch_context():
    """Map context for the 1 s watcher, recomputed only when its inputs change."""
    map_path = _dep._events_current_map_path()
    map_sig = _track_map_sig()
    signature = (
        map_path, map_sig,
        os.path.abspath(getattr(_dep, 'MODS_DIR', '') or ''),
        os.path.abspath(getattr(_dep, 'CONFIG_PATH', '') or ''),
    )
    cached = _TRACK_WATCH_CONTEXT_CACHE
    if cached.get('signature') == signature and cached.get('ctx') is not None:
        return dict(cached['ctx'])
    ctx = _dep._track_current_map_context(map_path=map_path)
    _TRACK_WATCH_CONTEXT_CACHE['signature'] = signature
    _TRACK_WATCH_CONTEXT_CACHE['ctx'] = dict(ctx)
    return dict(ctx)


def _track_watch_tick(runtime_dir=None, db_path=None):
    """Ingest pending/used files and refresh the projection if the map moved."""
    runtime = runtime_dir or _track_runtime_dir()
    db_path = db_path or _dep._track_db_path()
    cfg = _track_settings()
    summary = _dep.track_library.ingest_pending_tracks(
        db_path, runtime, dedupe=True,
        mode=cfg.get('tracks_mode', _dep.EVENTS_TRACKS_MODE_DEFAULT))
    used = _dep.track_library.consume_track_used(db_path, runtime)
    summary['used'] = used
    votes = _dep.track_library.consume_track_votes(db_path, runtime)
    summary['votes'] = votes
    context = _track_watch_context()
    published = False
    if summary.get('added') or summary.get('duplicates') or used or votes:
        published = _track_publish_context(
            force=True, context=context, runtime_dir=runtime,
            db_path=db_path, settings=cfg)
    if _track_publish_context(
            context=context, runtime_dir=runtime, db_path=db_path,
            settings=cfg):
        published = True
    summary['published'] = published
    return summary


# ----------------- TRACK LIBRARY API ----------------- #
def _track_audit(action, detail):
    try:
        _dep.audit_action(session.get('user', ''), action, detail)
    except Exception:
        try:
            _dep.app.logger.warning('track audit failed: %s', action, exc_info=True)
        except Exception:
            pass


def _track_operator_denied():
    if _dep.role_allows('operator'):
        return None
    return jsonify({'success': False, 'error': 'Operator or admin role required'}), 403


def _track_admin_denied():
    if _dep.role_allows('admin'):
        return None
    return jsonify({'success': False, 'error': 'Admin role required'}), 403


@app.route('/api/events/tracks', methods=['GET'])
def api_events_tracks():
    db_path = _dep._track_db_path()
    try:
        _dep.track_library.ensure_schema(db_path)
    except Exception:
        _dep.app.logger.exception('track schema failed')
        return jsonify({'success': False, 'error': 'Track library unavailable'}), 500
    current = _dep._track_current_map_context()
    map_arg = (request.args.get('map') or 'current').strip()
    filters = {}
    selected_map = None
    if map_arg in ('', 'current'):
        selected_map = current['map_path']
        filters.update(
            map_path=current['map_path'], map_fp=current['map_fp'],
            map_sig=current['map_sig'], algo_version=current['algo'])
    elif map_arg != 'all':
        if not _dep._is_safe_map_path(map_arg):
            return jsonify({'success': False, 'error': 'Invalid map path'}), 400
        selected_map = map_arg
        filters['map_path'] = map_arg
    format_arg = (request.args.get('format') or '').strip().lower()
    if format_arg:
        if format_arg not in _dep.track_library.TRACK_FORMATS:
            return jsonify({'success': False, 'error': 'Invalid format'}), 400
        filters['formats'] = [format_arg]
    surface_arg = (request.args.get('surface') or '').strip().lower()
    if surface_arg:
        if surface_arg not in _dep.track_library.TRACK_SURFACES:
            return jsonify({'success': False, 'error': 'Invalid surface'}), 400
        filters['surface'] = surface_arg
    for key in ('enabled', 'favorite'):
        raw = request.args.get(key)
        if raw is not None and raw != '':
            filters[key] = _dep._as_bool(raw, False)
    limit = _dep._safe_int(request.args.get('limit'), 500, 1, 2000)
    tracks = _dep.track_library.list_tracks(db_path, limit=limit, **filters)
    cfg = _track_settings()
    tracks_max = _dep._sanitize_tracks_max(cfg['tracks_max'])
    selected = _dep.track_library.select_projection_rows(tracks, tracks_max)
    active_ids = {int(track['id']) for track in selected}
    groups = _dep.track_library.group_tracks(tracks, active_ids, tracks_max)
    for track in tracks:
        track_id = int(track.get('id') or 0)
        track['active'] = track_id in active_ids
        track['hidden_by_limit'] = track_id not in active_ids
        track['bucket'] = _dep.track_library.track_bucket_key(
            track.get('format'), track.get('surface'))
    pending = 0
    try:
        pending_dir = os.path.join(_track_runtime_dir(), 'track_pending')
        if os.path.isdir(pending_dir):
            pending = sum(1 for name in os.listdir(pending_dir)
                          if name.endswith('.trk'))
    except OSError:
        pending = 0
    stats = {
        'total': len(tracks),
        'active': len(active_ids),
        'hidden': max(0, len(tracks) - len(active_ids)),
        'enabled': sum(1 for track in tracks if track.get('enabled')),
        'disabled': sum(1 for track in tracks if not track.get('enabled')),
        'favorite': sum(1 for track in tracks if track.get('favorite')),
        'duplicates': sum(int(track.get('dup_count') or 0) for track in tracks),
        'pending': pending,
    }
    return jsonify({
        'success': True,
        'map_path': current['map_path'],
        'map_fp': current['map_fp'],
        'map_sig': current['map_sig'],
        'algo': current['algo'],
        'selected_map': selected_map,
        'mode': cfg['tracks_mode'],
        'max': tracks_max,
        'dedupe': True,
        'tracks': tracks,
        'groups': groups,
        'stats': stats,
        'pending': pending,
    })


@app.route('/api/events/tracks/<int:track_id>', methods=['GET'])
def api_events_track_detail(track_id):
    try:
        track = _dep.track_library.get_track(_dep._track_db_path(), track_id, full=True)
    except Exception:
        _dep.app.logger.exception('track lookup failed')
        return jsonify({'success': False, 'error': 'Track library unavailable'}), 500
    if not track:
        return jsonify({'success': False, 'error': 'Track not found'}), 404
    payload = _dep.track_library.track_to_public(track)
    payload['route'] = [[round(float(v), 2) for v in point]
                        for point in track.get('route') or []]
    payload['checkpoints'] = [[int(cp[0])] + [round(float(v), 2) for v in cp[1:]]
                              for cp in track.get('checkpoints') or []]
    return jsonify({'success': True, 'track': payload})


@app.route('/api/events/tracks/<int:track_id>/run', methods=['POST'])
def api_events_track_run(track_id):
    denied = _track_operator_denied()
    if denied:
        return denied
    try:
        db_path = _dep._track_db_path()
        current = _dep.track_library.get_track(db_path, track_id)
    except Exception:
        _dep.app.logger.exception('track lookup failed')
        return jsonify({'success': False, 'error': 'Track library unavailable'}), 500
    if not current:
        return jsonify({'success': False, 'error': 'Track not found'}), 404
    if not current.get('enabled'):
        return jsonify({'success': False, 'error': 'Track is disabled',
                        'code': 'track_disabled'}), 409
    ctx = _dep._track_current_map_context()
    if (current.get('map_path') != (ctx.get('map_path') or '')
            or current.get('map_fp') != (ctx.get('map_fp') or '')
            or current.get('map_sig') != (ctx.get('map_sig') or '')
            or current.get('algo_version') != (ctx.get('algo') or '')):
        return jsonify({'success': False,
                        'error': 'Track belongs to another map context',
                        'code': 'track_foreign_context'}), 409
    fmt = str(current.get('format') or '').lower()
    if fmt not in _dep.track_library.TRACK_FORMATS:
        return jsonify({'success': False, 'error': 'Unsupported track format',
                        'code': 'track_unsupported_format'}), 409
    try:
        rows = _dep.track_library.list_tracks(
            db_path,
            map_path=ctx.get('map_path') or '',
            map_fp=ctx.get('map_fp') or '',
            map_sig=ctx.get('map_sig') or '',
            algo_version=ctx.get('algo') or '',
            limit=2000)
        cfg = _track_settings()
        selected = _dep.track_library.select_projection_rows(
            rows, _dep._sanitize_tracks_max(cfg.get('tracks_max')))
        active_ids = {int(track['id']) for track in selected}
    except Exception:
        _dep.app.logger.exception('track projection check failed')
        return jsonify({'success': False, 'error': 'Track library unavailable'}), 500
    if track_id not in active_ids:
        return jsonify({'success': False, 'error': 'Track is hidden by the limit',
                        'code': 'track_hidden_by_limit'}), 409
    _track_publish_context(force=True)
    trk_path = os.path.join(_track_runtime_dir(), 'tracks', f'{track_id}.trk')
    if not os.path.isfile(trk_path):
        return jsonify({'success': False, 'error': 'Track projection is unavailable',
                        'code': 'track_projection_missing'}), 409
    try:
        cfg, mod_vehicles = _dep.load_events_pool_config()
        _dep.write_active_pool_file(cfg, mod_vehicles)
    except Exception:
        _dep.app.logger.exception('Failed to prepare active pool for track run')
        return jsonify({'success': False, 'error': 'Failed to prepare race pool'}), 500
    rep = '1' if cfg.get('allow_repair') else '0'
    rad = _dep._safe_int(cfg.get('finish_radius'), 15, 1, 1000)
    command = f"START_TRACK|{track_id}|{rep}|{rad}|1"
    response = _dep._queue_events_command(command, track=current)
    status = (response[1] if isinstance(response, tuple) and len(response) > 1
              else getattr(response, 'status_code', 200))
    if status == 200:
        _track_audit('tracks.run', {
            'id': track_id,
            'format': fmt,
            'surface': current.get('surface') or '',
            'map_path': current.get('map_path') or '',
            'name': current.get('name') or '',
            'command': command,
        })
    return response


@app.route('/api/events/tracks/<int:track_id>/favorite', methods=['POST'])
def api_events_track_favorite(track_id):
    denied = _track_operator_denied()
    if denied:
        return denied
    data, error = _dep._request_json_dict()
    if error:
        return error
    db_path = _dep._track_db_path()
    current = _dep.track_library.get_track(db_path, track_id)
    if not current:
        return jsonify({'success': False, 'error': 'Track not found'}), 404
    if 'favorite' in data:
        favorite = _dep._as_bool(data.get('favorite'), not current['favorite'])
    else:
        favorite = not current['favorite']
    updated = _dep.track_library.set_track_flags(db_path, track_id, favorite=favorite)
    if not updated:
        return jsonify({'success': False, 'error': 'Track not found'}), 404
    _track_audit('tracks.favorite', {'id': track_id, 'favorite': favorite})
    _track_publish_context(force=True)
    return jsonify({'success': True, 'track': updated})


@app.route('/api/events/tracks/<int:track_id>/enabled', methods=['POST'])
def api_events_track_enabled(track_id):
    denied = _track_operator_denied()
    if denied:
        return denied
    data, error = _dep._request_json_dict()
    if error:
        return error
    db_path = _dep._track_db_path()
    current = _dep.track_library.get_track(db_path, track_id)
    if not current:
        return jsonify({'success': False, 'error': 'Track not found'}), 404
    if 'enabled' in data:
        enabled = _dep._as_bool(data.get('enabled'), not current['enabled'])
    else:
        enabled = not current['enabled']
    updated = _dep.track_library.set_track_flags(db_path, track_id, enabled=enabled)
    if not updated:
        return jsonify({'success': False, 'error': 'Track not found'}), 404
    _track_audit('tracks.enabled', {'id': track_id, 'enabled': enabled})
    _track_publish_context(force=True)
    return jsonify({'success': True, 'track': updated})


@app.route('/api/events/tracks/<int:track_id>', methods=['DELETE'])
def api_events_track_delete(track_id):
    denied = _track_operator_denied()
    if denied:
        return denied
    try:
        removed = _dep.track_library.delete_track(_dep._track_db_path(), track_id)
    except Exception:
        _dep.app.logger.exception('track delete failed')
        return jsonify({'success': False, 'error': 'Track library unavailable'}), 500
    if not removed:
        return jsonify({'success': False, 'error': 'Track not found'}), 404
    _track_audit('tracks.delete', {
        'id': track_id,
        'map_path': removed.get('map_path') or '',
        'format': removed.get('format') or '',
    })
    _track_publish_context(force=True)
    return jsonify({'success': True, 'id': track_id})


@app.route('/api/events/tracks/ingest', methods=['POST'])
def api_events_tracks_ingest():
    denied = _track_operator_denied()
    if denied:
        return denied
    try:
        summary = _track_watch_tick()
    except Exception:
        _dep.app.logger.exception('track ingest failed')
        return jsonify({'success': False, 'error': 'Track ingest failed'}), 500
    _track_audit('tracks.ingest', {
        'added': summary.get('added', 0),
        'duplicates': summary.get('duplicates', 0),
        'rejected': summary.get('rejected', 0),
        'ignored': summary.get('ignored', 0),
        'used': summary.get('used', 0),
        'votes': summary.get('votes', 0),
    })
    return jsonify({'success': True, **summary})


@app.route('/api/events/tracks/purge', methods=['POST'])
def api_events_tracks_purge():
    denied = _track_admin_denied()
    if denied:
        return denied
    data, error = _dep._request_json_dict()
    if error:
        return error
    raw_scope = data.get('scope')
    raw_map = data.get('map')
    if raw_scope == 'all' or raw_map == 'all':
        map_path = None
    else:
        if isinstance(raw_map, str) and raw_map.strip() and raw_map.strip() != 'current':
            if not _dep._is_safe_map_path(raw_map):
                return jsonify({'success': False, 'error': 'Invalid map path'}), 400
            map_path = raw_map.strip()
        elif raw_scope in (None, '', 'map', 'current'):
            map_path = _dep._events_current_map_path()
        else:
            return jsonify({'success': False, 'error': 'Invalid scope'}), 400
    try:
        deleted = _dep.track_library.purge_tracks(_dep._track_db_path(), map_path)
    except Exception:
        _dep.app.logger.exception('track purge failed')
        return jsonify({'success': False, 'error': 'Track library unavailable'}), 500
    _track_audit('tracks.purge', {
        'scope': 'all' if map_path is None else 'map',
        'map_path': map_path or '',
        'deleted': deleted,
    })
    _track_publish_context(force=True)
    return jsonify({'success': True, 'deleted': deleted})


def register(flask_app, deps):
    global _dep
    _dep = deps
    for rule, options, view in app.rules:
        flask_app.add_url_rule(rule, endpoint=view.__name__, view_func=view, **options)
