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
try:
    import tomllib
except ModuleNotFoundError:
    # Python 3.10 has no tomllib; use the vendored tomli package.
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'vendor'))
    import tomli as tomllib
from datetime import datetime, timedelta
from email.utils import formatdate
from urllib.parse import urlparse, urlencode
from flask import Flask, render_template, request, jsonify, send_from_directory, Response, session, redirect, url_for
from werkzeug.exceptions import HTTPException, NotFound

try:
    from . import mod_versions
except ImportError:
    import mod_versions

try:
    from . import prometheus
except ImportError:
    import prometheus

try:
    from . import track_library
    from . import p0_backend as _p0_backend_module
except ImportError:
    import track_library
    import p0_backend as _p0_backend_module

try:
    import PAM  # Debian/Ubuntu python3-pam (PyPAM)
except Exception:
    PAM = None
try:
    import pam as _pam  # optional python-pam fallback
except Exception:
    _pam = None
def safe_clean_filename(name):
    if not name:
        return ''
    name = str(name).strip()
    name = os.path.basename(name.replace('\\', '/'))
    if '..' in name or '/' in name or '\\' in name:
        return ''
    name = re.sub(r'[\x00-\x1f\x7f]', '', name)
    return name

secure_filename = safe_clean_filename

# Mod archives that ship with the server/plugins.  They can be listed and
# downloaded, but never toggled, deleted, restored or overwritten through the
# dashboard.
PROTECTED_MOD_FILES = frozenset({
    'beammp.zip', 'kunetskaevents.zip', 'kunetskamusic.zip',
    'kunetskawinterstock.zip',
})

_TRUE_STRINGS = frozenset({'1', 'true', 'on', 'yes'})


def _validate_mod_name(name, allow_protected=False, allow_path=False):
    """Return a safe ``*.zip`` basename or ``None``.

    ``secure_filename`` may return '' or '.' for hostile input, so the result
    is checked again here.  Only a plain basename with a .zip suffix is ever
    accepted, and the server's own archives are protected by default.
    ``allow_path`` is only for multipart uploads, where some clients send a
    fake directory prefix; the sanitised basename is still used.
    """
    if not isinstance(name, str):
        return None
    raw = name.strip()
    if not allow_path and ('/' in raw or '\\' in raw or '..' in raw):
        return None
    clean = secure_filename(name)
    if not clean or clean in ('.', '..'):
        return None
    if not clean.lower().endswith('.zip'):
        return None
    if clean.lower() in PROTECTED_MOD_FILES and not allow_protected:
        return None
    return clean


def _existing_mod_source(name):
    """Absolute path of an existing client mod (active first, then disabled)."""
    for directory in (MODS_DIR, DISABLED_MODS_DIR):
        path = os.path.join(directory, name)
        if os.path.isfile(path):
            return path
    return None


def _as_bool(value, default=False):
    """Strict boolean: only True/1/'1'/'true'/'on'/'yes' are truthy."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        if value == 1:
            return True
        if value == 0:
            return False
        return default
    if isinstance(value, str):
        return value.strip().lower() in _TRUE_STRINGS
    return default


def _safe_int(value, default, lo=None, hi=None):
    """Clamp an arbitrary JSON value to an int, or fall back to ``default``."""
    if isinstance(value, bool):
        return default
    try:
        number = int(float(value))
    except (TypeError, ValueError, OverflowError):
        return default
    if lo is not None:
        number = max(lo, number)
    if hi is not None:
        number = min(hi, number)
    return number


def _safe_choice(value, default, allowed):
    return value if isinstance(value, str) and value in allowed else default


def _atomic_write_text(path, text):
    """Write ``text`` to ``path`` via a temp file + os.replace (no torn files)."""
    directory = os.path.dirname(path) or '.'
    os.makedirs(directory, exist_ok=True)
    tmp = os.path.join(directory, '.tmp-%s-%s' % (os.path.basename(path), secrets.token_hex(6)))
    try:
        with open(tmp, 'w', encoding='utf-8') as handle:
            handle.write(text)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        os.replace(tmp, path)
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass


def _atomic_write_json(path, data):
    _atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2))


def _request_json_dict():
    """Return ``(dict, None)`` or ``(None, (response, status))``.

    Endpoints that assume a JSON object must not 500 when a list/string body
    arrives; answer 400 instead.
    """
    data = request.get_json(silent=True)
    if data is None:
        return {}, None
    if not isinstance(data, dict):
        return None, (jsonify({'error': 'Invalid JSON body'}), 400)
    return data, None


app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 2 * 1024 * 1024 * 1024  # 2 GB max upload

# ---------------------------------------------------------------------------
# Authentication: Linux PAM (the dashboard is LAN-only, but still needs a gate)
# ---------------------------------------------------------------------------
DASHBOARD_PAM_SERVICE = os.environ.get('DASHBOARD_PAM_SERVICE', 'login')
DASHBOARD_ALLOWED_USERS = {
    u.strip() for u in os.environ.get('DASHBOARD_ALLOWED_USERS', 'ladmin').split(',') if u.strip()
}


def _load_secret_key():
    env_secret = os.environ.get('DASHBOARD_SECRET')
    if env_secret:
        return env_secret
    path = os.environ.get('DASHBOARD_SECRET_FILE', os.path.join(os.path.dirname(os.path.abspath(__file__)), '.dashboard_secret'))
    try:
        if os.path.exists(path):
            with open(path, 'r', encoding='utf-8') as f:
                value = f.read().strip()
            if value:
                return value
        value = secrets.token_hex(32)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(value)
        try:
            os.chmod(path, 0o600)
        except Exception:
            pass
        return value
    except Exception:
        # Last resort: per-process key. Sessions die on restart, but never run unauthenticated.
        return secrets.token_hex(32)


app.secret_key = _load_secret_key()
app.config.update(
    SESSION_COOKIE_NAME='beammp_dashboard_session',
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    # TLS is terminated by an external proxy; the panel runs plain HTTP on a LAN by default.
    SESSION_COOKIE_SECURE=os.environ.get('DASHBOARD_TLS') == '1',
    PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
)

_login_failures = {}
LOGIN_MAX_FAILURES = 5
LOGIN_WINDOW_SECONDS = 300
LOGIN_LOCK_SECONDS = 60

# X-Forwarded-For is only honoured when the direct peer is a configured proxy.
DASHBOARD_TRUSTED_PROXIES = {
    ip.strip() for ip in os.environ.get('DASHBOARD_TRUSTED_PROXIES', '').split(',') if ip.strip()
}


def _client_ip():
    remote = request.remote_addr or '?'
    if remote in DASHBOARD_TRUSTED_PROXIES:
        forwarded = request.headers.get('X-Forwarded-For', '')
        first = forwarded.split(',')[0].strip()
        if first:
            return first
    return remote


def _login_lock_remaining(ip):
    rec = _login_failures.get(ip)
    if not rec:
        return 0
    now = time.time()
    if now > rec.get('until', 0):
        _login_failures.pop(ip, None)
        return 0
    return max(0, int(rec.get('until', 0) - now))


def _record_login_failure(ip):
    now = time.time()
    rec = _login_failures.get(ip)
    if not rec or now - rec.get('window_start', 0) > LOGIN_WINDOW_SECONDS:
        rec = {'count': 0, 'window_start': now, 'until': 0}
    rec['count'] += 1
    if rec['count'] >= LOGIN_MAX_FAILURES:
        rec['until'] = now + LOGIN_LOCK_SECONDS
        rec['count'] = 0
        rec['window_start'] = now
    _login_failures[ip] = rec


def _pam_authenticate(username, password):
    if not username or not password:
        return False
    if PAM is not None:
        def _conv(auth, query_list, user_data):
            answers = []
            for query, qtype in query_list:
                if qtype == PAM.PAM_PROMPT_ECHO_ON:
                    answers.append((username, 0))
                elif qtype == PAM.PAM_PROMPT_ECHO_OFF:
                    answers.append((password, 0))
                else:
                    answers.append(('', 0))
            return answers
        try:
            auth = PAM.pam()
            auth.start(DASHBOARD_PAM_SERVICE)
            auth.set_item(PAM.PAM_USER, username)
            auth.set_item(PAM.PAM_CONV, _conv)
            auth.authenticate()
            auth.acct_mgmt()
            return True
        except Exception:
            return False
    if _pam is not None:
        try:
            return bool(_pam.authenticate(username, password, service=DASHBOARD_PAM_SERVICE))
        except Exception:
            return False
    return False


@app.before_request
def dashboard_guard():
    # Missing API routes (for example a disabled optional module) answer 404
    # even for anonymous clients instead of turning into 401.
    if request.path.startswith('/api/') and isinstance(request.routing_exception, NotFound):
        return None
    # CSRF: reject cross-origin browser mutations. Auth is still required below.
    if request.method in ('POST', 'PUT', 'PATCH', 'DELETE'):
        origin = request.headers.get('Origin')
        if origin:
            try:
                if urlparse(origin).netloc != request.host:
                    if request.path.startswith('/api/p0/'):
                        return jsonify({'success': False, 'error': 'Cross-origin request rejected',
                                        'code': 'cross_origin', 'details': {}}), 403
                    if request.path.startswith('/api/'):
                        return jsonify({'success': False, 'error': 'Cross-origin request rejected',
                                        'code': 'cross_origin'}), 403
                    return jsonify({'error': 'Cross-origin request rejected'}), 403
            except Exception:
                if request.path.startswith('/api/p0/'):
                    return jsonify({'success': False, 'error': 'Bad Origin',
                                    'code': 'cross_origin', 'details': {}}), 403
                if request.path.startswith('/api/'):
                    return jsonify({'success': False, 'error': 'Bad Origin', 'code': 'cross_origin'}), 403
                return jsonify({'error': 'Bad Origin'}), 403

    if request.endpoint in ('login', 'static', 'brand_logo'):
        return None
    if request.path.startswith('/static/'):
        return None
    # Prometheus scrapes without a session. The payload is aggregates only:
    # no player names, IPs, chat, race ids or webhook URLs.
    if request.path == '/metrics':
        return None
    username = session.get('user')
    if username and ((session.get('auth_type') == 'local' and not local_user_enabled(username)) or
                     (session.get('auth_type') != 'local' and local_user_exists(username))):
        session.clear()
        username = None
    if username:
        if (request.method in ('POST', 'PUT', 'PATCH', 'DELETE')
                and request.endpoint != 'logout'
                and not request.path.startswith('/api/p0/')):
            if not role_at_least(user_role(username), 'operator'):
                message = 'Operator or admin role required'
                if request.path.startswith('/api/'):
                    return jsonify({'success': False, 'error': message, 'code': 'forbidden'}), 403
                return message, 403
        return None
    if request.path.startswith('/api/'):
        if request.path.startswith('/api/p0/'):
            return jsonify({'success': False, 'error': 'Unauthorized',
                            'code': 'unauthorized', 'details': {}}), 401
        return jsonify({'success': False, 'error': 'Unauthorized', 'code': 'unauthorized',
                        'login': url_for('login')}), 401
    return redirect(url_for('login', next=request.full_path if request.query_string else request.path))


# Image previews set their own long-lived, immutable Cache-Control.  They still
# require a session (the /api/* guard above runs first), but they must not be
# downgraded to no-store here.
_CACHEABLE_PREVIEW_ENDPOINTS = frozenset({'api_mods_preview', 'api_maps_preview'})


@app.after_request
def dashboard_security_headers(resp):
    resp.headers.setdefault('X-Frame-Options', 'DENY')
    resp.headers.setdefault('X-Content-Type-Options', 'nosniff')
    resp.headers.setdefault('Referrer-Policy', 'same-origin')
    if request.path.startswith('/api/') or request.path in ('/login', '/logout'):
        # Successful preview images keep their own immutable Cache-Control;
        # preview errors (404/500) must not be cached heuristically.
        cacheable = (request.endpoint in _CACHEABLE_PREVIEW_ENDPOINTS
                     and resp.status_code < 400)
        if not cacheable:
            resp.headers['Cache-Control'] = 'no-store'
    return resp


@app.errorhandler(Exception)
def dashboard_error_handler(exc):
    """Never return an HTML traceback to API clients.

    Expected HTTP errors keep their status code; for API paths they are
    rendered as JSON.  Unexpected exceptions are logged server-side and
    answered with a generic message so no internals or secrets leak.
    """
    if isinstance(exc, HTTPException):
        code = exc.code or 500
        if request.path.startswith('/api/'):
            if request.path.startswith('/api/p0/'):
                return jsonify({'success': False, 'error': exc.description or exc.name or 'HTTP error',
                                'code': 'http_error', 'details': {}}), code
            return jsonify({'success': False, 'error': exc.description or exc.name or 'HTTP error',
                            'code': 'http_error'}), code
        return exc
    try:
        app.logger.exception('Unhandled exception on %s %s', request.method, request.path)
    except Exception:
        pass
    if request.path.startswith('/api/p0/'):
        return jsonify({'success': False, 'error': 'Internal server error', 'code': 'internal_error', 'details': {}}), 500
    if request.path.startswith('/api/'):
        return jsonify({'success': False, 'error': 'Internal server error', 'code': 'internal_error'}), 500
    return jsonify({'error': 'Internal server error'}), 500

BEAMMP_DIR = os.environ.get('BEAMMP_DIR', os.path.expanduser('~/beammp'))
BEAMMP_SERVICE = os.environ.get('BEAMMP_SERVICE', 'beammp')
BEAMMP_CONTROL = os.environ.get('BEAMMP_CONTROL', 'systemd')
BEAMMP_SCREEN = os.environ.get('BEAMMP_SCREEN', 'beammp')
DASHBOARD_HOST = os.environ.get('DASHBOARD_HOST', '0.0.0.0')
DASHBOARD_PORT = int(os.environ.get('DASHBOARD_PORT', '8080'))
DASHBOARD_THREADS = max(2, int(os.environ.get('DASHBOARD_THREADS', '8')))
MODS_DIR = os.path.join(BEAMMP_DIR, 'Resources/Client')
DISABLED_MODS_DIR = os.path.join(BEAMMP_DIR, 'Resources/Client_Disabled')
SERVER_MODS_DIR = os.path.join(BEAMMP_DIR, 'Resources/Server')
DISABLED_SERVER_MODS_DIR = os.path.join(BEAMMP_DIR, 'Resources/Server_Disabled')
BACKUP_DIR = os.path.join(BEAMMP_DIR, 'mods_backup_old')
CONFIG_PATH = os.path.join(BEAMMP_DIR, 'ServerConfig.toml')
LOG_PATH = os.path.join(BEAMMP_DIR, 'Server.log')

for _ke_dir in [BACKUP_DIR, MODS_DIR, DISABLED_MODS_DIR, SERVER_MODS_DIR, DISABLED_SERVER_MODS_DIR]:
    os.makedirs(_ke_dir, exist_ok=True)

# ----------------- IMAGE PREVIEWS (MODS & MAPS) ----------------- #
_DASHBOARD_DIR = os.path.dirname(os.path.abspath(__file__))
PREVIEW_CACHE_DIR = os.path.join(_DASHBOARD_DIR, 'cache', 'previews')
MAP_PREVIEW_STATIC_DIR = os.path.join(_DASHBOARD_DIR, 'static', 'map-previews')


# ================= KUNETSKA EVENTS (KUNETSKA RACE / ROULETTE) =================
EVENTS_DIR = os.path.join(SERVER_MODS_DIR, 'KunetskaEvents')
def _events_runtime_dir():
    path = os.path.join(EVENTS_DIR, 'runtime')
    try:
        os.makedirs(path, mode=0o700, exist_ok=True)
        os.chmod(path, 0o700)
        return path
    except OSError as exc:
        app.logger.warning('Private KunetskaEvents runtime unavailable; using /tmp: %s', exc)
        return None


EVENTS_RUNTIME_DIR = _events_runtime_dir()
def _events_runtime_path(name, legacy):
    return os.path.join(EVENTS_RUNTIME_DIR, name) if EVENTS_RUNTIME_DIR else '/tmp/kunetska_' + legacy


EVENTS_POOL_CFG_PATH = os.path.join(EVENTS_DIR, 'pool_config.json')
EVENTS_ACTIVE_POOL_PATH = os.path.join(EVENTS_DIR, 'active_pool.txt')
EVENTS_STATE_PATH = _events_runtime_path('state.json', 'events_state.json')
EVENTS_CMD_PATH = _events_runtime_path('cmd.txt', 'events_cmd.txt')
EVENTS_PLAYERS_PATH = _events_runtime_path('players.json', 'players.json')
EVENTS_NDJSON = os.environ.get('KUNETSKA_EVENTS_NDJSON', _events_runtime_path('events.ndjson', 'events.ndjson'))
os.makedirs(EVENTS_DIR, exist_ok=True)


EVENTS_SETTINGS_PATH = os.path.join(EVENTS_DIR, 'settings.txt')



TELEMETRY_STATS_PATH = _events_runtime_path('telemetry_stats.json', 'telemetry_stats.json')


# P0 storage, RBAC and maintenance APIs. Registration is isolated so existing
# dashboard routes and response shapes remain unchanged.
try:
    from .p0_backend import (register_p0_routes, user_role, role_at_least,
                              local_authenticate, local_user_enabled, local_user_exists,
                              create_auto_backup, backups_directory)
except ImportError:
    from p0_backend import (register_p0_routes, user_role, role_at_least,
                             local_authenticate, local_user_enabled, local_user_exists,
                             create_auto_backup, backups_directory)


def current_role():
    """Role of the signed-in user."""
    return user_role(session.get('user'))


def role_allows(minimum):
    """True when the signed-in user holds at least `minimum`."""
    return role_at_least(current_role(), minimum)


def admin_required():
    """Return a 403 response when the signed-in user is not an admin."""
    if role_allows('admin'):
        return None
    return jsonify({'success': False, 'error': 'Admin role required',
                    'code': 'admin_required'}), 403


_DASHBOARD_ALLOWED_USERS_ORDERED = [
    item.strip() for item in os.environ.get('DASHBOARD_ALLOWED_USERS', 'ladmin').split(',') if item.strip()
]
try:
    from .notify import Notifier, event_payload
except ImportError:
    from notify import Notifier, event_payload

notifier = Notifier(os.environ.get('KUNETSKA_NOTIFY_PATH', os.path.join(_DASHBOARD_DIR, 'data', 'notify.json')),
                    server={'name': 'Kunetska', 'version': mod_versions.bundle_version(SERVER_MODS_DIR) or 'dev'})


# Domain routes and helpers live in separate modules; tests and p0/notify/audio
# keep importing them from dashboard.app, so re-export every public name here.
try:
    from . import panel_api as _panel_api
    from . import server_control as _server_control
    from . import mods_api as _mods_api
    from . import events_api as _events_api
    from . import track_api as _track_api
    from . import map_vote as _map_vote
except ImportError:
    import panel_api as _panel_api
    import server_control as _server_control
    import mods_api as _mods_api
    import events_api as _events_api
    import track_api as _track_api
    import map_vote as _map_vote

_KE_DOMAIN_MODULES = (_panel_api, _server_control, _mods_api, _events_api,
                      _track_api, _map_vote)
_deps = sys.modules.get(__name__) or sys.modules.get('dashboard.app')
for _domain in _KE_DOMAIN_MODULES:
    _domain.register(app, _deps)
for _domain in _KE_DOMAIN_MODULES:
    for _name in dir(_domain):
        if _name.startswith('__') or _name in ('_dep', 'd', 'app', '_RouteRegistry'):
            continue
        if not hasattr(sys.modules[__name__], _name):
            globals()[_name] = getattr(_domain, _name)

def _notify_watch():
    events_path = EVENTS_NDJSON
    previous = None
    identity = None
    offset = None
    races = {}
    joins, leaves = [], []
    digest_since = None
    online, maximum = 0, '?'
    while True:
        try:
            settings = notifier._load()
            players, _, fresh = _read_players_file()
            if fresh:
                current = {p['id']: p for p in players}
                online = len(current)
                maximum = parse_toml_simple(CONFIG_PATH).get('MaxPlayers', '?')
                if previous is not None:
                    for event, ids, source, buffer in (
                            ('player.join', current.keys() - previous.keys(), current, joins),
                            ('player.leave', previous.keys() - current.keys(), previous, leaves)):
                        if not settings['enabled'] or not settings['events'].get(event):
                            continue
                        for pid in ids:
                            player = dict(source[pid], online=online, max=maximum)
                            if settings['player_digest_seconds'] == 0:
                                notifier.emit(event, player)
                            else:
                                buffer.append(player)
                                if digest_since is None:
                                    digest_since = time.monotonic()
                previous = current
            if digest_since is not None and time.monotonic() - digest_since >= settings['player_digest_seconds']:
                selected_joins = joins if settings['events'].get('player.join') else []
                selected_leaves = leaves if settings['events'].get('player.leave') else []
                if selected_joins or selected_leaves:
                    notifier.emit('player.digest', {'joins': selected_joins, 'leaves': selected_leaves,
                                                    'online': online, 'max': maximum,
                                                    'window_seconds': settings['player_digest_seconds']})
                joins, leaves, digest_since = [], [], None
            stat = os.stat(events_path)
            current_identity = (stat.st_dev, stat.st_ino)
            if identity is None:
                identity, offset = current_identity, stat.st_size
            else:
                if identity != current_identity or stat.st_size < offset:
                    identity, offset = current_identity, 0
                with open(events_path, 'rb') as source:
                    source.seek(offset)
                    while True:
                        line = source.readline(1024 * 1024)
                        if not line or not line.endswith(b'\n'):
                            break
                        offset = source.tell()
                        try:
                            item = json.loads(line)
                            kind = item.get('type') or item.get('event')
                            payload = event_payload(item)
                            if kind == 'race_start':
                                race_id = payload.get('race_id')
                                races[race_id] = {key: payload.get(key) for key in ('track', 'format', 'participants', 'car', 'stage')}
                                # A heat_final heat is a qualifier, not an event
                                # result; only the final is worth a notification.
                                if payload.get('stage') != 'heat':
                                    notifier.emit('race.start', dict(payload, race_id=race_id))
                            elif kind == 'race_end':
                                race_id = payload.get('race_id')
                                info = races.pop(race_id, {})
                                if info.get('stage') != 'heat':
                                    notifier.emit('race.finish', dict(info, race_id=race_id,
                                                                      reason=payload.get('reason'), results=payload.get('results', [])))
                            elif kind in ('contact', 'reset', 'dq', 'cut', 'drag', 'incident'):
                                incident = dict(payload)
                                race = races.get(incident.get('race_id')) or {}
                                if race.get('format'):
                                    incident['race_format'] = race['format']
                                if race.get('track'):
                                    incident['race_track'] = race['track']
                                notifier.emit('incident', incident)
                        except (ValueError, AttributeError):
                            continue
        except (OSError, ValueError):
            pass
        time.sleep(5)


threading.Thread(target=_notify_watch, daemon=True, name='notify-watcher').start()
register_p0_routes(app, BEAMMP_DIR, EVENTS_SETTINGS_PATH, run_beammp_service,
                    _DASHBOARD_ALLOWED_USERS_ORDERED,
                    apply_race_preset_config=apply_race_preset_config,
                    crash_log_path=LOG_PATH,
                    process_state=get_server_process,
                    snapshots_dir=os.environ.get(
                        'KUNETSKA_CRASH_SNAPSHOTS_DIR',
                        os.path.join(_DASHBOARD_DIR, 'data', 'crash_snapshots')),
                    start_event_action=start_race_event_action,
                    send_events_cmd=send_events_cmd,
                    events_state_path=EVENTS_STATE_PATH,
                    events_path=EVENTS_NDJSON,
                    restart_scheduler=_scheduled_restart_snapshot,
                    announce_event=announce_calendar_event, notify_emit=notifier.emit,
                    online_count=_fresh_online_count)

try:
    from .moderation import register_moderation_routes
    from .p0_backend import audit_action
except ImportError:
    from moderation import register_moderation_routes
    from p0_backend import audit_action

register_moderation_routes(app, os.path.join(EVENTS_DIR, 'moderation.json'),
                           lambda: _read_players_file(include_identifiers=True), lambda: user_role(session.get('user')),
                           lambda line: send_events_cmd(line), audit_action, emit=notifier.emit)


_start_map_vote_watcher()

AUDIO_MODULE_ENABLED = False
try:
    from . import audio_module as _audio_module
except ImportError:
    try:
        import audio_module as _audio_module
    except ImportError:
        _audio_module = None
        app.logger.warning('Audio module unavailable; music API is disabled')

if _audio_module is not None:
    if _audio_module.audio_module_enabled():
        _audio_module.register_audio_module(
            app,
            dashboard_dir=_DASHBOARD_DIR,
            mods_dir=MODS_DIR,
            role_allows=lambda minimum: role_allows(minimum),
            begin_interactive_restart=lambda reason: _begin_interactive_restart(reason),
            cancel_server_restart=lambda token=None: cancel_server_restart(token),
            as_bool=_as_bool)
        AUDIO_MODULE_ENABLED = True
    else:
        app.logger.info('Audio module disabled by %s', _audio_module.ENV_FLAG)


try:
    from .metrics import MetricsStore
except ImportError:
    from metrics import MetricsStore

metrics_store = MetricsStore(os.path.join(_DASHBOARD_DIR, 'data', 'metrics.db'))


@app.get('/api/p0/metrics')
def api_metrics():
    raw = request.args.get('minutes', '30')
    try:
        if not re.fullmatch(r'[0-9]+', raw):
            raise ValueError('Invalid minutes')
        result = metrics_store.read(int(raw))
    except ValueError:
        return jsonify(success=False, error='minutes must be an integer from 5 to 1440',
                       code='invalid_minutes', details={}), 400
    result['cores'] = os.cpu_count() or 1
    return jsonify(success=True, **result)


def _metrics_sampler():
    while True:
        try:
            metrics_store.add(**_status_metrics())
        except Exception:
            try:
                app.logger.exception('Metrics sample failed')
            except Exception:
                pass
        time.sleep(10)


_metrics_thread_lock = threading.Lock()
_metrics_thread = None


def _start_metrics_sampler():
    global _metrics_thread
    with _metrics_thread_lock:
        if _metrics_thread is None or not _metrics_thread.is_alive():
            _metrics_thread = threading.Thread(target=_metrics_sampler, daemon=True, name='metrics-sampler')
            _metrics_thread.start()


_start_metrics_sampler()


if __name__ == '__main__':
    try:
        from waitress import serve
    except ImportError:
        serve = None
    if serve is not None:
        serve(app, host=DASHBOARD_HOST, port=DASHBOARD_PORT, threads=DASHBOARD_THREADS)
    else:
        app.run(host=DASHBOARD_HOST, port=DASHBOARD_PORT, debug=False, threaded=True)
