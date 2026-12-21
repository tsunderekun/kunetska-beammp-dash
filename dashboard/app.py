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
from werkzeug.exceptions import HTTPException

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
    # CSRF: reject cross-origin browser mutations. Auth is still required below.
    if request.method in ('POST', 'PUT', 'PATCH', 'DELETE'):
        origin = request.headers.get('Origin')
        if origin:
            try:
                if urlparse(origin).netloc != request.host:
                    if request.path.startswith(('/api/audio/', '/api/moderation', '/api/players', '/api/notify/')):
                        return jsonify({'success': False, 'error': 'Cross-origin request rejected', 'code': 'cross_origin'}), 403
                    if request.path.startswith('/api/p0/'):
                        return jsonify({'success': False, 'error': 'Cross-origin request rejected',
                                        'code': 'cross_origin', 'details': {}}), 403
                    return jsonify({'error': 'Cross-origin request rejected'}), 403
            except Exception:
                if request.path.startswith(('/api/audio/', '/api/moderation', '/api/players', '/api/notify/')):
                    return jsonify({'success': False, 'error': 'Bad Origin', 'code': 'cross_origin'}), 403
                if request.path.startswith('/api/p0/'):
                    return jsonify({'success': False, 'error': 'Bad Origin',
                                    'code': 'cross_origin', 'details': {}}), 403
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
                if request.path.startswith(('/api/audio/', '/api/moderation', '/api/players', '/api/notify/')):
                    return jsonify({'success': False, 'error': message, 'code': 'forbidden'}), 403
                if request.path.startswith('/api/'):
                    return jsonify({'success': False, 'error': message}), 403
                return message, 403
        return None
    if request.path.startswith('/api/'):
        if request.path.startswith(('/api/audio/', '/api/moderation', '/api/players', '/api/notify/')):
            return jsonify({'success': False, 'error': 'Unauthorized', 'code': 'unauthorized'}), 401
        if request.path.startswith('/api/p0/'):
            return jsonify({'success': False, 'error': 'Unauthorized',
                            'code': 'unauthorized', 'details': {}}), 401
        return jsonify({'error': 'Unauthorized', 'login': url_for('login')}), 401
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
            if request.path.startswith(('/api/audio/', '/api/notify/')):
                return jsonify({'success': False, 'error': exc.description or exc.name, 'code': 'http_error'}), code
            if request.path.startswith('/api/p0/'):
                return jsonify({'success': False, 'error': exc.description or exc.name or 'HTTP error',
                                'code': 'http_error', 'details': {}}), code
            return jsonify({'error': exc.description or exc.name or 'HTTP error'}), code
        return exc
    try:
        app.logger.exception('Unhandled exception on %s %s', request.method, request.path)
    except Exception:
        pass
    if request.path.startswith(('/api/audio/', '/api/notify/')):
        return jsonify({'success': False, 'error': 'Internal server error', 'code': 'internal_error'}), 500
    if request.path.startswith('/api/p0/'):
        return jsonify({'success': False, 'error': 'Internal server error', 'code': 'internal_error', 'details': {}}), 500
    return jsonify({'error': 'Internal server error'}), 500

BEAMMP_DIR = os.environ.get('BEAMMP_DIR', os.path.expanduser('~/beammp'))
BEAMMP_SERVICE = os.environ.get('BEAMMP_SERVICE', 'beammp')
BEAMMP_CONTROL = os.environ.get('BEAMMP_CONTROL', 'systemd')
BEAMMP_SCREEN = os.environ.get('BEAMMP_SCREEN', 'beammp')
DASHBOARD_HOST = os.environ.get('DASHBOARD_HOST', '0.0.0.0')
DASHBOARD_PORT = int(os.environ.get('DASHBOARD_PORT', '8080'))
DASHBOARD_THREADS = max(2, int(os.environ.get('DASHBOARD_THREADS', '8')))

_SERVER_PROCESS_CACHE = {'ts': 0.0, 'data': None}
_SERVER_PROCESS_LOCK = threading.Lock()
SERVER_PROCESS_CACHE_TTL = 1.5


def invalidate_server_process_cache():
    global _SERVER_PROCESS_CACHE
    _SERVER_PROCESS_CACHE = {'ts': 0.0, 'data': None}


def run_beammp_service(action, check=False):
    if action not in ('start', 'stop', 'restart'):
        raise ValueError('Invalid service action')
    if BEAMMP_CONTROL == 'supervisor':
        cmd = ['supervisorctl', '-c', '/etc/supervisor/conf.d/beammp.conf', action, 'beammp']
    else:
        cmd = ['systemctl', action, BEAMMP_SERVICE] if hasattr(os, 'geteuid') and os.geteuid() == 0 else ['sudo', '-n', 'systemctl', action, BEAMMP_SERVICE]
    try:
        return subprocess.run(cmd, check=check)
    finally:
        # The process table changed (or may have); do not serve a stale poll.
        invalidate_server_process_cache()


# ---------------------------------------------------------------------------
# Delayed restart: one countdown at a time, owned by this dashboard process.
#
# The state is intentionally in memory.  Restarting the dashboard therefore
# drops the countdown instead of firing a stale restart after a panel restart.
# ---------------------------------------------------------------------------
RESTART_COUNTDOWN_SECONDS = 30
_RESTART_LOCK = threading.Lock()
_RESTART_JOB = None  # {'token','deadline','reason','created','firing'}
_RESTART_TIMER = None
# Kept separately so a failed fire is visible after the slot is released.
_RESTART_LAST_FAILURE = None


class RestartScheduled(RuntimeError):
    """Another countdown already owns the single restart slot."""

    def __init__(self, snapshot):
        super().__init__('Restart already scheduled')
        self.snapshot = snapshot


class RestartAnnounceError(RuntimeError):
    """The in-game warning could not be delivered, so the countdown was dropped."""


class RestartCancelled(RuntimeError):
    """The countdown was cancelled while the warning was being sent."""


def _restart_job_snapshot(job=None):
    job = _RESTART_JOB if job is None else job
    if not job:
        return None
    remaining = max(0, int(math.ceil(job['deadline'] - time.time())))
    firing = bool(job.get('firing'))
    return {
        'active': remaining > 0 or firing,
        'firing': firing,
        'reason': job.get('reason') or 'restart',
        'seconds_left': remaining,
        'seconds_total': RESTART_COUNTDOWN_SECONDS,
        'deadline': int(job['deadline']),
        'token': job.get('token'),
        'failed': bool(job.get('failed')),
        'error': job.get('error') or '',
    }


def restart_countdown_state():
    with _RESTART_LOCK:
        return _restart_job_snapshot()


def restart_last_error():
    with _RESTART_LOCK:
        return dict(_RESTART_LAST_FAILURE) if _RESTART_LAST_FAILURE else None


def _restart_countdown_message(reason, players):
    labels = {
        'restart': 'перезапуск',
        'map': 'смена карты',
        'config': 'новая конфигурация',
        'mods': 'обновление модов',
        'plugins': 'обновление плагинов',
        'scheduled': 'плановый перезапуск',
    }
    label = labels.get(reason, reason or 'перезапуск')
    count = RESTART_COUNTDOWN_SECONDS
    try:
        english = _events_language_from_settings() == 'en'
    except Exception:
        english = False
    if english:
        labels = {
            'restart': 'restart',
            'map': 'map change',
            'config': 'new configuration',
            'mods': 'mod update',
            'plugins': 'plugin update',
            'scheduled': 'scheduled restart',
        }
        label = labels.get(reason, reason or 'restart')
        if players == 0:
            return f'Server: {label} in {count}s.'
        tail = f' Players: {players}.' if isinstance(players, int) else ''
        return f'Server: {label} in {count}s. Cancel in the dashboard.{tail}'
    if players == 0:
        # Nobody reads the chat when the server is empty; keep it short anyway.
        return f'Сервер: {label} через {count} с.'
    tail = f' Игроков: {players}.' if isinstance(players, int) else ''
    return (f'Сервер: {label} через {count} с. '
            f'Отмена — в панели.{tail}')


def _restart_fire(token):
    global _RESTART_JOB, _RESTART_TIMER, _RESTART_LAST_FAILURE
    with _RESTART_LOCK:
        job = _RESTART_JOB
        if not job or job.get('token') != token:
            return
        # Keep the slot reserved while systemctl runs: a second restart cannot
        # be queued in the gap between "countdown done" and "service restarted".
        job['firing'] = True
        reason = job.get('reason') or 'restart'
        _RESTART_TIMER = None
    app.logger.info('Delayed server restart fired (reason=%s)', reason)
    try:
        try:
            run_beammp_service('restart', check=True)
        except Exception as exc:
            app.logger.exception('Delayed server restart failed')
            with _RESTART_LOCK:
                _RESTART_LAST_FAILURE = {
                    'token': token,
                    'reason': reason,
                    'error': str(exc)[:300] or exc.__class__.__name__,
                    'at': int(time.time()),
                }
            # The module marker stays pending: the new configuration is not
            # live yet, and the operator can retry from the panel.
            return
        # Everything below only runs after the service command succeeded.
        try:
            players, _, fresh = _read_players_file()
            notifier.emit('server.restart', {
                'action': 'restart',
                'players': len(players) if fresh else None,
                'delayed': True,
                'reason': reason,
            })
        except Exception:
            pass
        try:
            try:
                from .p0_backend import clear_modules_pending_restart
            except ImportError:
                from p0_backend import clear_modules_pending_restart
            clear_modules_pending_restart()
        except Exception:
            pass
        with _RESTART_LOCK:
            _RESTART_LAST_FAILURE = None
    finally:
        # Release the slot even on failure so the operator can retry.
        with _RESTART_LOCK:
            if _RESTART_JOB is not None and _RESTART_JOB.get('token') == token:
                _RESTART_JOB = None


def _reserve_restart_slot(reason):
    """Reserve the single countdown slot. Returns ``(token, snapshot)``."""
    global _RESTART_JOB, _RESTART_LAST_FAILURE
    with _RESTART_LOCK:
        if _RESTART_JOB is not None:
            return None, _restart_job_snapshot()
        now = time.time()
        token = secrets.token_hex(8)
        _RESTART_JOB = {
            'token': token,
            'deadline': now + RESTART_COUNTDOWN_SECONDS,
            'reason': reason or 'restart',
            'created': now,
        }
        _RESTART_LAST_FAILURE = None
        return token, _restart_job_snapshot()


def _cancel_restart_token(token):
    """Drop a reserved job without touching a job that is already firing."""
    global _RESTART_JOB, _RESTART_TIMER
    with _RESTART_LOCK:
        job = _RESTART_JOB
        if job is None or job.get('token') != token or job.get('firing'):
            return False
        _RESTART_JOB = None
        timer = _RESTART_TIMER
        _RESTART_TIMER = None
    if timer is not None:
        timer.cancel()
    return True


def _current_username():
    """Signed-in user or an empty string outside a request context."""
    try:
        return session.get('user', '') or ''
    except Exception:
        return ''


def _audit_restart_event(action, detail):
    """Write an audit row; auditing must never break a restart."""
    try:
        audit_action(_current_username(), action, detail)
    except Exception:
        pass


def _notify_backup_event(payload):
    """Push a backup event to the notifier; a broken webhook is not fatal."""
    try:
        notifier.emit('backup', payload)
    except Exception:
        pass


def _auto_backup_dir():
    """Directory that stores the dashboard backups."""
    return backups_directory(_DASHBOARD_DIR)


def _auto_backup_before_restart(reason):
    """Snapshot the server before a panel-initiated restart.

    The restart never depends on the backup: a full disk or a missing file
    must not block the operator.  A failure is logged, audited and sent to
    the notifier, and the restart continues.
    """
    try:
        result = create_auto_backup(BEAMMP_DIR, _auto_backup_dir(), reason)
    except Exception as exc:
        message = str(exc)[:300] or exc.__class__.__name__
        app.logger.warning('Automatic pre-restart backup failed (reason=%s): %s', reason, message)
        _audit_restart_event('backup.auto_failed', {'reason': reason, 'error': message})
        _notify_backup_event({'ok': False, 'auto': True, 'error': message})
        return None
    app.logger.info('Automatic pre-restart backup created: %s (reason=%s)',
                    result.get('name'), reason)
    _audit_restart_event('backup.auto_created', {'name': result.get('name'),
                                                 'reason': reason,
                                                 'size': result.get('size')})
    _notify_backup_event(dict(result, ok=True, auto=True))
    return result


def schedule_server_restart(reason='restart'):
    """Reserve the single countdown slot and warn the in-game chat.

    Returns the snapshot (including the task token).  Raises
    :class:`RestartScheduled` when another countdown owns the slot,
    :class:`RestartAnnounceError` when the chat warning could not be delivered,
    and :class:`RestartCancelled` when the countdown was cancelled while the
    warning was in flight.  Callers write files after the slot is reserved and
    pass the token to :func:`cancel_server_restart` if the write fails.
    """
    global _RESTART_JOB, _RESTART_TIMER
    # The backup runs before the slot is reserved: it must not eat into the
    # warning time the players get.  A countdown that is already running is
    # left alone, that request will not change anything on disk.
    if restart_countdown_state() is None:
        _auto_backup_before_restart(reason)
    token, snapshot = _reserve_restart_slot(reason)
    if token is None:
        raise RestartScheduled(snapshot)

    players = None
    try:
        _players, _updated, fresh = _read_players_file()
        players = len(_players) if fresh else None
    except Exception:
        players = None

    # A stopped server has nobody to warn; a running one must receive the
    # warning or the countdown is cancelled with a visible error.
    running = False
    try:
        running = bool(get_server_process().get('running'))
    except Exception:
        running = False
    if running:
        try:
            sent = bool(send_screen_command(
                'say ' + _restart_countdown_message(reason, players)))
        except Exception:
            app.logger.exception('Failed to announce delayed restart in chat')
            sent = False
        if not sent:
            _cancel_restart_token(token)
            raise RestartAnnounceError(
                'Не удалось отправить предупреждение о перезапуске в игровой чат')

    timer = None
    with _RESTART_LOCK:
        job = _RESTART_JOB
        if not job or job.get('token') != token:
            # The cancel button won the race while the warning was sending.
            raise RestartCancelled('Отсчёт отменён во время отправки предупреждения')
        # Start from the same deadline the API reports, so a slow announcement
        # shortens the remaining wait instead of adding extra seconds.
        delay = max(0.0, job['deadline'] - time.time())
        timer = threading.Timer(delay, _restart_fire, args=(token,))
        timer.daemon = True
        _RESTART_TIMER = timer
        snapshot = _restart_job_snapshot(job)
    timer.start()
    return snapshot


def cancel_server_restart(token=None):
    """Cancel the current countdown only when ``token`` matches.

    Returns ``(cancelled, snapshot)``.  On a mismatch or while firing, the
    snapshot is the actual current task so the panel can refresh its banner.
    """
    global _RESTART_JOB, _RESTART_TIMER
    with _RESTART_LOCK:
        job = _RESTART_JOB
        if job is None:
            return False, None
        if job.get('firing') or not token or job.get('token') != token:
            return False, _restart_job_snapshot(job)
        _RESTART_JOB = None
        timer = _RESTART_TIMER
        _RESTART_TIMER = None
    if timer is not None:
        timer.cancel()
    return True, None


def _restart_countdown_conflict(snapshot=None):
    """Always a valid 409 body, even when the slot disappeared mid-request."""
    if snapshot is None:
        snapshot = restart_countdown_state()
    if snapshot:
        message = 'Перезапуск уже запланирован. Дождитесь окончания или отмените отсчёт.'
    else:
        message = 'Перезапуск уже выполняется или только что завершился.'
    return jsonify({
        'success': False,
        'error': message,
        'code': 'restart_scheduled',
        'restart': snapshot,
        'last_error': restart_last_error(),
    }), 409


def _restart_announce_failure(exc):
    return jsonify({
        'success': False,
        'error': str(exc) or 'Не удалось предупредить игроков о перезапуске',
        'code': 'restart_announce_failed',
        'restart': None,
        'last_error': restart_last_error(),
    }), 503


def _restart_cancelled_while_announcing(exc):
    return jsonify({
        'success': False,
        'error': str(exc) or 'Отсчёт отменён',
        'code': 'restart_cancelled',
        'restart': restart_countdown_state(),
        'last_error': restart_last_error(),
    }), 409


def _begin_interactive_restart(reason):
    """Reserve the countdown and return ``(snapshot, error_response)``."""
    try:
        return schedule_server_restart(reason), None
    except RestartScheduled as exc:
        return None, _restart_countdown_conflict(exc.snapshot)
    except RestartAnnounceError as exc:
        return None, _restart_announce_failure(exc)
    except RestartCancelled as exc:
        return None, _restart_cancelled_while_announcing(exc)


def _scheduled_restart_snapshot(reason='scheduled'):
    """Cron-friendly wrapper: a busy slot is a skip, not an exception."""
    try:
        return schedule_server_restart(reason)
    except (RestartScheduled, RestartCancelled):
        return None
    except RestartAnnounceError as exc:
        raise RuntimeError(str(exc))
MODS_DIR = os.path.join(BEAMMP_DIR, 'Resources/Client')
DISABLED_MODS_DIR = os.path.join(BEAMMP_DIR, 'Resources/Client_Disabled')
SERVER_MODS_DIR = os.path.join(BEAMMP_DIR, 'Resources/Server')
DISABLED_SERVER_MODS_DIR = os.path.join(BEAMMP_DIR, 'Resources/Server_Disabled')
BACKUP_DIR = os.path.join(BEAMMP_DIR, 'mods_backup_old')
CONFIG_PATH = os.path.join(BEAMMP_DIR, 'ServerConfig.toml')
LOG_PATH = os.path.join(BEAMMP_DIR, 'Server.log')

_hash_cache = {}
def get_file_sha256_short(path):
    try:
        st = os.stat(path)
        key = (path, st.st_mtime, st.st_size)
        if key in _hash_cache:
            return _hash_cache[key]
        h = hashlib.sha256()
        with open(path, 'rb') as f:
            while chunk := f.read(262144):
                h.update(chunk)
        digest = h.hexdigest()[:8]
        _hash_cache[key] = digest
        return digest
    except Exception:
        return ''

for d in [BACKUP_DIR, MODS_DIR, DISABLED_MODS_DIR, SERVER_MODS_DIR, DISABLED_SERVER_MODS_DIR]:
    os.makedirs(d, exist_ok=True)

STOCK_MAPS = [
    {"name": "West Coast, USA", "path": "/levels/west_coast_usa/info.json", "type": "stock"},
    {"name": "East Coast, USA", "path": "/levels/east_coast_usa/info.json", "type": "stock"},
    {"name": "Utah, USA", "path": "/levels/utah/info.json", "type": "stock"},
    {"name": "Italy", "path": "/levels/italy/info.json", "type": "stock"},
    {"name": "Gridmap v2", "path": "/levels/gridmap_v2/info.json", "type": "stock"},
    {"name": "Jungle Rock Island", "path": "/levels/jungle_rock_island/info.json", "type": "stock"},
    {"name": "Industrial Site", "path": "/levels/industrial/info.json", "type": "stock"},
    {"name": "Johnson Valley", "path": "/levels/johnson_valley/info.json", "type": "stock"},
    {"name": "Small Island, USA", "path": "/levels/small_island/info.json", "type": "stock"},
    {"name": "Hirochi Raceway", "path": "/levels/hirochi_raceway/info.json", "type": "stock"},
    {"name": "Automation Test Track", "path": "/levels/automation_test_track/info.json", "type": "stock"},
    {"name": "Derby Arenas", "path": "/levels/driver_training/info.json", "type": "stock"},
    {"name": "North Cascades", "path": "/levels/snowy_mountain/info.json", "type": "stock"},
    {"name": "Cliff", "path": "/levels/Cliff/info.json", "type": "stock"},
    {"name": "Glow City", "path": "/levels/glow_city/info.json", "type": "stock"}
]

def format_size(bytes_sz):
    for unit in ['B', 'KB', 'MB', 'GB']:
        if bytes_sz < 1024.0:
            return f"{bytes_sz:.1f} {unit}"
        bytes_sz /= 1024.0
    return f"{bytes_sz:.1f} TB"

def _query_server_process():
    try:
        out = subprocess.check_output(['ps', '-eo', 'pid,%cpu,rss,etimes,args'], text=True)
        for line in out.splitlines():
            if 'BeamMP-Server' in line and 'SCREEN' not in line and 'grep' not in line:
                parts = line.strip().split(None, 4)
                if len(parts) >= 5:
                    pid = int(parts[0])
                    cpu = float(parts[1])
                    rss_kb = int(parts[2])
                    etime_sec = int(parts[3])
                    hrs = etime_sec // 3600
                    mins = (etime_sec % 3600) // 60
                    uptime_str = f"{hrs}h {mins}m"
                    return {
                        'running': True,
                        'pid': pid,
                        'cpu': cpu,
                        'memory_mb': round(rss_kb / 1024, 1),
                        'uptime': uptime_str,
                        'uptime_seconds': etime_sec
                    }
    except Exception:
        pass
    return {'running': False, 'pid': None, 'cpu': 0, 'memory_mb': 0, 'uptime': '0m', 'uptime_seconds': 0}


def get_server_process(force=False):
    """Cached `ps` lookup so overlapping /api/status polls do not spawn `ps`."""
    global _SERVER_PROCESS_CACHE
    now = time.monotonic()
    cached = _SERVER_PROCESS_CACHE
    if not force and cached['data'] is not None and (now - cached['ts']) < SERVER_PROCESS_CACHE_TTL:
        return dict(cached['data'])
    with _SERVER_PROCESS_LOCK:
        now = time.monotonic()
        cached = _SERVER_PROCESS_CACHE
        if not force and cached['data'] is not None and (now - cached['ts']) < SERVER_PROCESS_CACHE_TTL:
            return dict(cached['data'])
        data = _query_server_process()
        _SERVER_PROCESS_CACHE = {'ts': now, 'data': data}
        return dict(data)

EVENTS_STATE_STALE_SECONDS = 15

# Day lengths accepted by SET_DAY_LENGTH and offered by the dashboard.
TIME_DAY_LENGTH_DEFAULT = 1800
TIME_DAY_LENGTH_OPTIONS = (900, 1800, 7200, 86400)


def get_time_state():
    """Read time state published by KunetskaEvents, with freshness metadata."""
    state = {}
    stale = True
    try:
        st = os.stat(EVENTS_STATE_PATH)
        stale = time.time() - st.st_mtime > EVENTS_STATE_STALE_SECONDS
        with open(EVENTS_STATE_PATH, 'r', encoding='utf-8') as f:
            loaded = json.load(f)
        if isinstance(loaded, dict):
            state = loaded
    except Exception:
        pass
    raw_time = state.get('time')
    valid_time = isinstance(raw_time, str) and re.fullmatch(
        r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', raw_time) is not None
    # The mod may explicitly report that the clocks are not initialised yet.
    # A stale or malformed snapshot still wins over that flag.
    available = bool(
        valid_time and not stale
        and _as_bool(state.get('time_available'), True)
    )
    frozen = _as_bool(state.get('time_frozen', state.get('frozen')), False)
    day_length = _safe_int(
        state.get('time_day_length', state.get('day_length')),
        TIME_DAY_LENGTH_DEFAULT, 1)
    return {
        'time': raw_time if valid_time else '',
        'raw_time': 0,
        'frozen': frozen,
        'time_frozen': frozen,
        'time_day_length': day_length,
        'players': 0,
        'available': available,
        'module_enabled': _as_bool(state.get('time_module'), True),
        'stale': stale,
        'source': 'kunetska',
    }


PLAYERS_STALE_SECONDS = 15


def _read_players_file(include_identifiers=False):
    """Return ``(players, updated, fresh)`` from the runtime snapshot."""
    players = []
    updated = None
    fresh = False
    try:
        st = os.stat(EVENTS_PLAYERS_PATH)
        with open(EVENTS_PLAYERS_PATH, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if isinstance(data, dict):
            raw = data.get('players')
            if isinstance(raw, list):
                for item in raw:
                    if not isinstance(item, dict):
                        continue
                    try:
                        pid = int(item.get('id'))
                    except (TypeError, ValueError, OverflowError):
                        continue
                    player = {'id': pid, 'name': str(item.get('name') or pid)}
                    if include_identifiers:
                        player.update(beammp=item.get('beammp', ''), ip=item.get('ip', ''))
                    players.append(player)
            updated = data.get('updated')
            try:
                updated_num = float(updated)
            except (TypeError, ValueError, OverflowError):
                updated_num = st.st_mtime
            fresh = (time.time() - updated_num) <= PLAYERS_STALE_SECONDS
    except Exception:
        players = []
    return players, updated, fresh


def _player_count():
    """Return online players from the players file, then the state snapshot."""
    players, _updated, fresh = _read_players_file()
    if fresh:
        return len(players), 'players_file'
    state = _read_events_state()
    participants = state.get('participants') if isinstance(state, dict) else None
    if isinstance(participants, (list, tuple, dict)):
        return len(participants), 'state'
    return 0, 'unavailable'

def parse_toml_simple(filepath):
    data = {}
    if not os.path.exists(filepath):
        return data
    with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
        for line in f:
            line = line.strip()
            if line.startswith('#') or not line or '=' not in line:
                continue
            k, v = line.split('=', 1)
            k = k.strip()
            v = v.strip().strip('"\'')
            data[k] = v
    return data


def get_server_config():
    """Flat key -> raw value view of ServerConfig.toml (empty if unreadable)."""
    try:
        return parse_toml_simple(CONFIG_PATH)
    except Exception:
        return {}


def server_display_name(default='Kunetska BeamMP'):
    """BeamMP server name for generated scripts, flattened to one safe line."""
    try:
        raw = get_server_config().get('Name')
    except Exception:
        raw = None
    if not isinstance(raw, str):
        return default
    name = re.sub(r'[\r\n\t]+', ' ', raw).strip().strip('"\'')
    name = re.sub(r'\s{2,}', ' ', name).strip()
    return name[:80] or default


_TOML_KEY_RE = re.compile(r'[A-Za-z0-9_.\-]+')
_MAP_PATH_RE = re.compile(r'/levels/[A-Za-z0-9_.\-]+/info\.json')


def _is_safe_map_path(value):
    """True for a plain stock/mod map path that can be written to TOML."""
    if not isinstance(value, str):
        return False
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        return False
    text = value.strip()
    if not text or len(text) > 256:
        return False
    if any(ch in text for ch in ('"', '\\', '\r', '\n', '\t', '|', '`')):
        return False
    return _MAP_PATH_RE.fullmatch(text) is not None


def _known_enabled_map_paths():
    """Map paths the server can actually load: stock maps + enabled mod maps."""
    paths = {item['path'] for item in STOCK_MAPS}
    try:
        for entry in scan_mod_maps():
            if entry.get('enabled'):
                paths.add(entry['path'])
    except Exception:
        app.logger.exception('map list failed while validating map path')
    return paths


def set_toml_key(filepath, key, value):
    """Set a scalar TOML key atomically.

    Only a plain identifier key and a single-line value without TOML string
    metacharacters are accepted, so a caller cannot inject a new key/value or
    a ``"`` that closes the string early.
    """
    if not isinstance(key, str) or not _TOML_KEY_RE.fullmatch(key):
        return False
    if not isinstance(value, str):
        return False
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        return False
    value = value.strip()
    if not value or len(value) > 256:
        return False
    if any(ch in value for ch in ('"', '\\', '\r', '\n', '\t')):
        return False
    if not os.path.exists(filepath):
        return False
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            content = f.read()
    except OSError:
        return False
    pattern = rf'^{re.escape(key)}\s*=.*$'
    new_line = f'{key} = "{value}"'
    if re.search(pattern, content, flags=re.MULTILINE):
        new_content = re.sub(pattern, lambda _m: new_line, content, flags=re.MULTILINE)
    else:
        new_content = content + f'\n{new_line}\n'
    try:
        _atomic_write_text(filepath, new_content)
    except OSError:
        return False
    return True


def scan_mod_maps():
    mod_maps = []
    try:
        entries = _get_map_preview_index()
    except Exception:
        app.logger.exception('map preview index failed')
        entries = []
    for entry in entries:
        folder_name = entry['level_key']
        clean_name = folder_name.replace('_', ' ').title()
        has_preview = bool(entry.get('preview'))
        mod_maps.append({
            'name': f"{clean_name} ({entry['zip']})",
            'path': '/' + entry['member_path'],
            'type': 'mod',
            'enabled': os.path.normcase(entry['directory']) == os.path.normcase(MODS_DIR),
            'mod_file': entry['zip'],
            'has_preview': has_preview,
            'preview_url': _preview_url(
                '/api/maps/preview',
                key=entry['level_key'],
                file=entry['zip'],
                v=entry.get('mtime'),
            ) if has_preview else '',
        })
    return mod_maps


def _map_option_field(value, limit=160):
    """One single-line field for map_options.txt: no delimiters or controls."""
    if value is None:
        text = ''
    else:
        text = str(value)
    text = re.sub(r'[|\r\n\x00-\x1f\x7f]+', ' ', text)
    text = re.sub(r'\s+', ' ', text).strip()
    return text[:limit]


def _collect_map_options(mod_maps=None):
    """Ordered, de-duplicated list of loadable maps: stock first, then mod maps."""
    options = []
    seen = set()
    for item in STOCK_MAPS:
        path = item.get('path')
        if not _is_safe_map_path(path) or path in seen:
            continue
        seen.add(path)
        options.append({
            'path': path,
            'name': _map_option_field(item.get('name') or path),
            'type': _map_option_field(item.get('type') or 'stock', 32),
        })
    if mod_maps is None:
        try:
            mod_maps = scan_mod_maps()
        except Exception:
            app.logger.warning('map options: mod map scan failed', exc_info=True)
            mod_maps = []
    enabled_mods = []
    for entry in mod_maps or []:
        if not isinstance(entry, dict) or not entry.get('enabled'):
            continue
        path = entry.get('path')
        if not _is_safe_map_path(path) or path in seen:
            continue
        seen.add(path)
        enabled_mods.append({
            'path': path,
            'name': _map_option_field(entry.get('name') or path),
            'type': _map_option_field(entry.get('type') or 'mod', 32),
        })
    enabled_mods.sort(key=lambda item: (item['name'].casefold(), item['path']))
    options.extend(enabled_mods)
    return options


def write_map_options(current_map=None, mod_maps=None):
    """Publish the map list for the client HUD (atomic map_options.txt)."""
    try:
        if current_map is None:
            try:
                current_map = get_server_config().get('Map', '')
            except Exception:
                current_map = ''
        current_path = _map_option_field(current_map, 256)
        if mod_maps is None:
            try:
                mod_maps = scan_mod_maps()
            except Exception:
                app.logger.warning('map options: mod map scan failed', exc_info=True)
                mod_maps = []
        options = _collect_map_options(mod_maps)
        names = {item['path']: item['name'] for item in options}
        current_name = names.get(current_path)
        if not current_name:
            if current_path.endswith('/info.json') and current_path.count('/') >= 2:
                fallback = current_path.rsplit('/', 2)[-2]
            else:
                fallback = os.path.basename(current_path)
            current_name = _map_option_field(fallback or current_path)
        lines = [f'CURRENT|{current_path}|{current_name}']
        for item in options:
            lines.append(f"MAP|{item['path']}|{item['name']}|{item['type']}")
        path = _events_runtime_path('map_options.txt', 'map_options.txt')
        _atomic_write_text(path, '\n'.join(lines) + '\n')
        try:
            _track_publish_for_map_options(
                current_path, current_name, options=options, mod_maps=mod_maps)
        except Exception:
            app.logger.warning('track context publish after map options failed',
                               exc_info=True)
        return True
    except Exception:
        try:
            app.logger.warning('map options write failed', exc_info=True)
        except Exception:
            pass
        return False


def apply_map_change(map_path, restart=True, reason='map'):
    """Write a map to ServerConfig.toml and run all map-change side effects.

    Shared by ``POST /api/maps/set`` and the in-game vote watcher.  Returns a
    dict with ``ok`` plus either the API response payload (``current_map``,
    ``restart``, ``finish_cleared``) or a failure ``stage``:
    ``conflict`` (with the HTTP conflict response) or ``write``.
    """
    previous_map = str(get_server_config().get('Map', '') or '').strip()
    scheduled = None
    if restart:
        scheduled, conflict = _begin_interactive_restart(reason)
        if conflict:
            return {'ok': False, 'stage': 'conflict', 'conflict': conflict,
                    'previous_map': previous_map}
    if not set_toml_key(CONFIG_PATH, 'Map', map_path):
        if scheduled:
            cancel_server_restart(scheduled.get('token'))
        return {'ok': False, 'stage': 'write',
                'error': 'Не удалось записать карту в ServerConfig.toml',
                'previous_map': previous_map}
    try:
        _sync_events_winter_settings()
    except Exception:
        app.logger.exception('Failed to sync winter_tires after map change')
    # A finish picked on map A is meaningless on map B: the coordinates point
    # somewhere hundreds of metres in the air there and the race cannot be
    # finished. Dropping the saved point with the map change keeps maps apart.
    finish_cleared = False
    if map_path != previous_map:
        finish_cleared = clear_events_finish()
    write_map_options(map_path)
    return {
        'ok': True,
        'current_map': map_path,
        'restart': scheduled,
        'finish_cleared': finish_cleared,
        'previous_map': previous_map,
    }


def get_disk_info():
    usage = shutil.disk_usage(BEAMMP_DIR)
    total = usage.total
    used = usage.used
    free = usage.free
    pct = round((used / total) * 100, 1) if total else 0
    return {
        'total': total,
        'used': used,
        'free': free,
        'total_str': format_size(total),
        'used_str': format_size(used),
        'free_str': format_size(free),
        'percent': pct
    }

# ----------------- IMAGE PREVIEWS (MODS & MAPS) ----------------- #
_DASHBOARD_DIR = os.path.dirname(os.path.abspath(__file__))
PREVIEW_CACHE_DIR = os.path.join(_DASHBOARD_DIR, 'cache', 'previews')
MAP_PREVIEW_STATIC_DIR = os.path.join(_DASHBOARD_DIR, 'static', 'map-previews')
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
                'mod_info': mod_versions.extract_info(zf)}


def _build_mod_preview_index():
    index = {}
    for directory in (MODS_DIR, DISABLED_MODS_DIR):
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
    signature = _mod_files_signature()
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
    for directory in (MODS_DIR, DISABLED_MODS_DIR):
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
    signature = _mod_files_signature()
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
            candidate = os.path.join(MAP_PREVIEW_STATIC_DIR, base + ext)
            if os.path.isfile(candidate):
                return candidate
    try:
        for name in os.listdir(MAP_PREVIEW_STATIC_DIR):
            base, ext = os.path.splitext(name)
            if ext.lower() in _PREVIEW_IMAGE_EXTS and base.lower() == key.lower():
                candidate = os.path.join(MAP_PREVIEW_STATIC_DIR, name)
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
        PREVIEW_CACHE_DIR, digest + '.' + _PREVIEW_CT_EXT.get(chosen.get('ct'), 'jpg'))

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
            os.makedirs(PREVIEW_CACHE_DIR, exist_ok=True)
            cache_path = os.path.join(
                PREVIEW_CACHE_DIR, digest + '.' + _PREVIEW_CT_EXT[content_type])
            tmp_path = os.path.join(
                PREVIEW_CACHE_DIR, '.tmp-%s-%s' % (digest, secrets.token_hex(6)))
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
            or os.path.join(_DASHBOARD_DIR, 'data'))


def _brand_logo_ext_spec(filename):
    base = safe_clean_filename(filename or '')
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
            app.logger.warning('Could not remove old brand logo %s', path, exc_info=True)
    return removed


def _brand_logo_audit(action, detail):
    try:
        audit_action(_current_username(), action, detail)
    except Exception:
        app.logger.exception('brand logo audit failed')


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
    denied = admin_required()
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
        app.logger.exception('Brand logo save failed')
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
    denied = admin_required()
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
        ip = _client_ip()
        locked = _login_lock_remaining(ip)

        if locked:
            error = f'Слишком много попыток. Повторите через {locked} сек.'
        else:
            local = local_authenticate(username, password)
            authenticated = local if local is not None else (
                username in DASHBOARD_ALLOWED_USERS and _pam_authenticate(username, password))
            if authenticated:
                session.clear()
                session['user'] = username
                session['auth_type'] = 'local' if local is not None else 'pam'
                session.permanent = True
                _login_failures.pop(ip, None)
                return redirect(_safe_next(request.args.get('next') or request.form.get('next')))
            _record_login_failure(ip)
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
                           current_role=current_role(),
                           brand_logo_url=_brand_logo_url())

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
        state = _read_events_state()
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


def _status_fun_snapshot(online=False):
    """Compact free-roam/fun summary for the global status poll and nav badge."""
    snapshot = {'enabled': False, 'active': False, 'free_roam': False, 'spheres': 0, 'spectators': 0}
    try:
        cfg = load_fun_config()
        state = _read_fun_state()
    except Exception:
        return snapshot
    if not isinstance(state, dict):
        state = {}
    enabled = _as_bool(state.get('enabled'), _as_bool(cfg.get('enabled'), False))
    spectators = _fun_spectators(state)
    phase = 'idle'
    try:
        phase = _read_events_state().get('phase') or 'idle'
    except Exception:
        phase = 'idle'
    free_roam = bool(online and phase in ('idle', 'finished'))
    spectators_active = bool(online and spectators > 0
                             and phase in ('countdown', 'racing'))
    # `active` means the fun layer is running somewhere on the server: either
    # whole-server free roam or the spectator layer during a race.
    active = bool(enabled and (free_roam or spectators_active))
    if isinstance(state.get('active'), bool):
        active = bool(active and state.get('active'))
    snapshot['enabled'] = enabled
    snapshot['free_roam'] = free_roam
    snapshot['active'] = active
    snapshot['spectators'] = spectators if online else 0
    snapshot['spheres'] = _safe_int(state.get('spheres'), 0, 0, 9999) if active else 0
    return snapshot


def _feature_availability():
    """Which event features are available."""
    events_server = os.path.isfile(os.path.join(SERVER_MODS_DIR, 'KunetskaEvents', 'main.lua'))
    events_client = os.path.isfile(os.path.join(MODS_DIR, 'KunetskaEvents.zip'))
    events_state = bool(_read_events_state())
    events_available = bool((events_server and events_client) or events_state)
    return {
        'events': bool(events_server and events_client),
        'time': events_available,
    }


def _status_metrics():
    proc = get_server_process()
    if not proc['running']:
        return {'cpu': 0, 'mem_mb': 0, 'players': 0}
    players, _ = _player_count()
    return {'cpu': proc['cpu'], 'mem_mb': proc['memory_mb'], 'players': players}


@app.route('/api/status')
def api_status():
    proc = get_server_process()
    time_state = get_time_state()
    config = parse_toml_simple(CONFIG_PATH)
    disk = get_disk_info()
    player_total, players_source = _player_count()
    
    active_mods_count = len([f for f in os.listdir(MODS_DIR) if f.endswith('.zip') and f != 'BeamMP.zip']) if os.path.exists(MODS_DIR) else 0
    disabled_mods_count = len([f for f in os.listdir(DISABLED_MODS_DIR) if f.endswith('.zip') and f != 'BeamMP.zip']) if os.path.exists(DISABLED_MODS_DIR) else 0
    
    active_server_mods = len([f for f in os.listdir(SERVER_MODS_DIR) if os.path.isdir(os.path.join(SERVER_MODS_DIR, f)) and not f.startswith('.')]) if os.path.exists(SERVER_MODS_DIR) else 0
    disabled_server_mods = len([f for f in os.listdir(DISABLED_SERVER_MODS_DIR) if os.path.isdir(os.path.join(DISABLED_SERVER_MODS_DIR, f)) and not f.startswith('.')]) if os.path.exists(DISABLED_SERVER_MODS_DIR) else 0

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
        'time_day_length': int(time_state.get('time_day_length') or TIME_DAY_LENGTH_DEFAULT),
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
        'fun': _status_fun_snapshot(proc['running']),
        'features': _feature_availability(),
        'updated_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'updated_at_ts': int(time.time()),
        'status_source': 'dashboard'
    })

@app.route('/metrics')
def prometheus_metrics():
    """Minimal Prometheus scrape endpoint; no external stack required."""
    proc = get_server_process()
    cores = os.cpu_count() or 1
    time_state = get_time_state()
    config = parse_toml_simple(CONFIG_PATH)
    disk = get_disk_info()
    player_total, _players_source = _player_count()
    race = _status_race_snapshot()
    health = notifier.status()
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
            'version': mod_versions.bundle_version(SERVER_MODS_DIR) or 'dev',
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
        'modules': prometheus.module_flags(
            os.path.join(SERVER_MODS_DIR, 'KunetskaEvents', 'modules.runtime'),
            os.path.join(SERVER_MODS_DIR, 'KunetskaEvents', 'modules.json')),
        'notifications': {
            'enabled': bool(notifier.settings().get('enabled')),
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
    return Response(prometheus.render(snapshot), content_type=prometheus.CONTENT_TYPE)

@app.route('/api/server/action', methods=['POST'])
def api_server_action():
    # Power control over the BeamMP server is admin-only.
    denied = admin_required()
    if denied:
        return denied
    data, error = _request_json_dict()
    if error:
        return error
    action = data.get('action')
    if action not in ['start', 'stop', 'restart']:
        return jsonify({'error': 'Invalid action'}), 400
    if action != 'restart':
        active = restart_countdown_state()
        if active:
            return _restart_countdown_conflict(active)
    else:
        # One code path for every restart: the power button, the module prompt
        # and old callers all get the same cancelable countdown.
        snapshot, conflict = _begin_interactive_restart('restart')
        if conflict:
            return conflict
        audit_action(session.get('user'), 'server.restart_scheduled', {
            'reason': snapshot['reason'], 'seconds': snapshot['seconds_total']})
        return jsonify({'success': True, 'action': 'restart', 'restart': snapshot})
    try:
        run_beammp_service(action, check=True)
        if action == 'start' and not events_language_configured():
            # First start on a fresh install: tell the mod which language to
            # use before it has a saved settings.txt value.
            send_events_cmd('SET_LANGUAGE|' + EVENTS_LANGUAGE_DEFAULT)
        try:
            players, _, fresh = _read_players_file()
            notifier.emit('server.' + action, {'action': action, 'players': len(players) if fresh else None})
        except Exception:
            pass
        return jsonify({'success': True, 'action': action})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/server/restart-schedule', methods=['GET', 'POST'])
def api_server_restart_schedule():
    # Scheduling a restart is admin-only; the GET stays readable so the
    # countdown banner keeps working for every role.
    if request.method == 'GET':
        return jsonify({
            'success': True,
            'restart': restart_countdown_state(),
            'last_error': restart_last_error(),
        })
    denied = admin_required()
    if denied:
        return denied
    data, error = _request_json_dict()
    if error:
        return error
    snapshot, conflict = _begin_interactive_restart(str(data.get('reason') or 'restart')[:40])
    if conflict:
        return conflict
    audit_action(session.get('user'), 'server.restart_scheduled', {
        'reason': snapshot['reason'], 'seconds': snapshot['seconds_total']})
    return jsonify({'success': True, 'restart': snapshot})


@app.route('/api/server/restart-schedule/cancel', methods=['POST'])
def api_server_restart_cancel():
    denied = admin_required()
    if denied:
        return denied
    data = request.get_json(silent=True)
    token = data.get('token') if isinstance(data, dict) else None
    cancelled, snapshot = cancel_server_restart(token)
    if cancelled:
        audit_action(session.get('user'), 'server.restart_cancelled', {})
        return jsonify({'success': True, 'cancelled': True, 'restart': None})
    if snapshot is not None:
        code = 'restart_fired' if snapshot.get('firing') else 'restart_token_mismatch'
        message = ('Перезапуск уже выполняется — отмена невозможна.'
                   if snapshot.get('firing')
                   else 'Отсчёт уже изменился. Обновите баннер и попробуйте снова.')
        return jsonify({
            'success': False,
            'cancelled': False,
            'error': message,
            'code': code,
            'restart': snapshot,
            'last_error': restart_last_error(),
        }), 409
    return jsonify({'success': True, 'cancelled': False, 'restart': None})


@app.route('/api/maps')
def api_maps():
    config = parse_toml_simple(CONFIG_PATH)
    try:
        mod_maps = scan_mod_maps()
    except Exception:
        app.logger.warning('mod map scan failed', exc_info=True)
        mod_maps = []
    try:
        write_map_options(config.get('Map', ''), mod_maps)
    except Exception:
        app.logger.warning('map options refresh failed', exc_info=True)
    return jsonify({
        'current_map': config.get('Map', ''),
        'stock_maps': [_stock_map_item(item) for item in STOCK_MAPS],
        'mod_maps': mod_maps
    })


@app.route('/api/maps/preview')
def api_maps_preview():
    level_key = (request.args.get('key') or '').strip()
    zip_name = (request.args.get('file') or '').strip()
    if not _is_safe_level_key(level_key):
        return jsonify({'error': 'no preview'}), 404

    if zip_name:
        if not _is_plain_zip_name(zip_name):
            return jsonify({'error': 'no preview'}), 404
        directory = None
        for candidate_dir in (MODS_DIR, DISABLED_MODS_DIR):
            try:
                if zip_name in os.listdir(candidate_dir):
                    directory = candidate_dir
                    break
            except OSError:
                continue
        if directory is None:
            return jsonify({'error': 'no preview'}), 404
        try:
            entry = _find_map_index_entry(
                level_key, directory=directory, zip_name=zip_name)
        except Exception:
            app.logger.exception('map preview index failed')
            entry = None
        if not entry:
            return jsonify({'error': 'no preview'}), 404
        try:
            response = _serve_zip_preview(
                os.path.join(directory, zip_name), entry,
                entry['preview'], MAP_PREVIEW_MAX_BYTES)
        except Exception:
            app.logger.exception('map preview read failed')
            response = None
        if response is None:
            return jsonify({'error': 'no preview'}), 404
        return response

    # Stock map previews come from dashboard/static/map-previews/<key>.jpg.
    preview_path = _stock_map_preview_path(level_key)
    if preview_path:
        try:
            response = _serve_static_preview(preview_path)
        except Exception:
            app.logger.exception('stock map preview read failed')
            response = None
        if response is not None:
            return response

    # Otherwise search mod zips (active first, then disabled).
    try:
        entry = _find_map_index_entry(level_key)
    except Exception:
        app.logger.exception('map preview index failed')
        entry = None
    if not entry:
        return jsonify({'error': 'no preview'}), 404
    try:
        response = _serve_zip_preview(
            os.path.join(entry['directory'], entry['zip']), entry,
            entry['preview'], MAP_PREVIEW_MAX_BYTES)
    except Exception:
        app.logger.exception('map preview read failed')
        response = None
    if response is None:
        return jsonify({'error': 'no preview'}), 404
    return response

@app.route('/api/maps/set', methods=['POST'])
def api_maps_set():
    data, error = _request_json_dict()
    if error:
        return error
    raw_map = data.get('map')
    if not isinstance(raw_map, str) or not raw_map.strip():
        return jsonify({'error': 'Map path required'}), 400
    map_path = raw_map.strip()
    if not _is_safe_map_path(raw_map):
        return jsonify({'error': 'Недопустимый путь карты. Ожидается /levels/<имя>/info.json.'}), 400
    # Disabled mods are not loaded by the server, so their maps would fail
    # after a restart.  Only stock maps and maps from active archives are OK.
    if map_path not in _known_enabled_map_paths():
        return jsonify({
            'error': ('Карта не найдена среди стандартных или включённых модовых карт. '
                      'Включите мод или укажите существующий путь.')
        }), 400
    restart = _as_bool(data.get('restart', True), True)
    result = apply_map_change(map_path, restart=restart, reason='map')
    if not result.get('ok'):
        if result.get('stage') == 'conflict':
            return result['conflict']
        return jsonify({'error': result.get('error') or
                        'Не удалось записать карту в ServerConfig.toml'}), 500
    return jsonify({'success': True, 'current_map': result['current_map'],
                    'restart': result['restart'],
                    'finish_cleared': result['finish_cleared']})

@app.route('/api/time', methods=['POST'])
def api_time():
    if not get_time_state()['module_enabled']:
        return jsonify({'success': False, 'error': 'Time module is disabled', 'code': 'module_disabled'}), 409
    data, error = _request_json_dict()
    if error:
        return error
    action = data.get('action')
    if action == 'settime':
        raw_val = data.get('value', '')
        # Only a bare "HH:MM" may reach the event command file.  Anything
        # else (newlines, extra arguments, non-strings) is rejected outright.
        if not isinstance(raw_val, str):
            return jsonify({'error': 'Время должно быть строкой в формате HH:MM'}), 400
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_val):
            return jsonify({'error': 'Время не должно содержать переводы строк и управляющие символы'}), 400
        val = raw_val.strip()
        if not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', val):
            return jsonify({'error': 'Неверное время. Ожидается HH:MM (00:00–23:59).'}), 400
        cmd = f"SET_TIME|{val}"
    elif action == 'freeze':
        cmd = 'TIME_FREEZE|1'
    elif action == 'unfreeze':
        cmd = 'TIME_FREEZE|0'
    elif action == 'setdaylength':
        raw_len = data.get('value')
        day_length = None
        if isinstance(raw_len, (str, int)) and not isinstance(raw_len, bool):
            try:
                day_length = int(str(raw_len).strip())
            except (TypeError, ValueError, OverflowError):
                day_length = None
        if day_length not in TIME_DAY_LENGTH_OPTIONS:
            return jsonify({
                'error': 'Длина суток: допустимо 900, 1800, 7200 или 86400 секунд.'
            }), 400
        cmd = f"SET_DAY_LENGTH|{day_length}"
    elif action == 'sync':
        cmd = 'TIME_SYNC'
    else:
        return jsonify({'error': 'Unknown action'}), 400
    if not send_events_cmd(cmd):
        return jsonify({'error': 'Не удалось отправить команду времени'}), 500
    return jsonify({'success': True, 'action': action, 'state': get_time_state()})

@app.route('/api/time/config', methods=['GET', 'POST'])
def api_time_config():
    if request.method == 'GET':
        return jsonify({'day_length_options': TIME_DAY_LENGTH_OPTIONS, 'state': get_time_state()})
    if request.method == 'POST' and not get_time_state()['module_enabled']:
        return jsonify({'success': False, 'error': 'Time module is disabled', 'code': 'module_disabled'}), 409
    return jsonify({'error': 'Time is configured in KunetskaEvents'}), 410

CHAT_MAX_LENGTH = 500


def send_screen_command(line):
    """Send one sanitized command to the configured BeamMP screen session."""
    if not isinstance(line, str):
        return False
    text = re.sub(r'[\x00-\x1f\x7f]+', ' ', line).strip()
    if not text or len(text) > 600:
        return False
    try:
        subprocess.run(['screen', '-S', BEAMMP_SCREEN, '-X', 'stuff', text + '\n'], check=True)
        return True
    except Exception:
        app.logger.exception('Failed to send command to BeamMP screen')
        return False


@app.route('/api/chat', methods=['POST'])
def api_chat():
    data, error = _request_json_dict()
    if error:
        return error
    raw_msg = data.get('message')
    if not isinstance(raw_msg, str):
        return jsonify({'error': 'Сообщение должно быть строкой'}), 400
    # Newlines/control chars would allow a second console command.
    msg = re.sub(r'[\x00-\x1f\x7f]+', ' ', raw_msg)
    msg = re.sub(r'\s{2,}', ' ', msg).strip()
    if not msg:
        return jsonify({'error': 'Empty message'}), 400
    if len(msg) > CHAT_MAX_LENGTH:
        return jsonify({
            'error': f'Слишком длинное сообщение: {len(msg)} символов (максимум {CHAT_MAX_LENGTH}).'
        }), 400
    if not send_screen_command(f"say {msg}"):
        return jsonify({'error': 'Не удалось отправить сообщение'}), 500
    return jsonify({'success': True})

# ----------------- CLIENT MODS & BULK ACTIONS ----------------- #

def list_mods_in_dir(directory, is_enabled=True, preview_index=None):
    items = []
    if os.path.exists(directory):
        for f in sorted(os.listdir(directory)):
            if f.endswith('.zip') and f != 'BeamMP.zip':
                p = os.path.join(directory, f)
                st = os.stat(p)
                record = (preview_index or {}).get((directory, f)) or {}
                info = dict(record.get('mod_info') or mod_versions.read_zip_info(p))
                if f.lower() == 'kunetskaevents.zip' and not info['version']:
                    info['version'] = mod_versions.bundle_version(SERVER_MODS_DIR)
                has_preview = bool(record.get('auto'))
                items.append({
                    'name': f,
                    **info,
                    'size': st.st_size,
                    'size_str': format_size(st.st_size),
                    'mtime': datetime.fromtimestamp(st.st_mtime).strftime('%Y-%m-%d %H:%M'),
                    'mtime_ts': st.st_mtime,
                    'enabled': is_enabled,
                    'protected': f.lower() in PROTECTED_MOD_FILES,
                    'has_preview': has_preview,
                    'preview_url': _preview_url(
                        '/api/mods/preview', file=f, v=int(st.st_mtime)
                    ) if has_preview else ''
                })
    return items


@app.route('/api/mods')
def api_mods():
    try:
        preview_index = _get_mod_preview_index()
    except Exception:
        app.logger.exception('mod preview index failed')
        preview_index = {}
    active_mods = list_mods_in_dir(
        MODS_DIR, is_enabled=True, preview_index=preview_index)
    disabled_mods = list_mods_in_dir(
        DISABLED_MODS_DIR, is_enabled=False, preview_index=preview_index)
    
    backups = []
    total_backup_bytes = 0
    if os.path.exists(BACKUP_DIR):
        for f in sorted(os.listdir(BACKUP_DIR)):
            if f.endswith('.zip'):
                p = os.path.join(BACKUP_DIR, f)
                st = os.stat(p)
                total_backup_bytes += st.st_size
                backups.append({
                    'name': f,
                    'size': st.st_size,
                    'size_str': format_size(st.st_size),
                    'mtime': datetime.fromtimestamp(st.st_mtime).strftime('%Y-%m-%d %H:%M'),
                    'mtime_ts': st.st_mtime,
                    'protected': f.lower() in PROTECTED_MOD_FILES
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
        'backup_total_size': format_size(total_backup_bytes)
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
    for candidate_dir in (MODS_DIR, DISABLED_MODS_DIR):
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
        app.logger.exception('mod preview index failed')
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
        app.logger.exception('mod preview read failed')
        response = None
    if response is None:
        return jsonify({'error': 'no preview'}), 404
    return response


@app.route('/api/mods/batch-action', methods=['POST'])
def api_mods_batch_action():
    denied = admin_required()
    if denied:
        return denied
    data, error = _request_json_dict()
    if error:
        return error
    action = data.get('action') # 'enable', 'disable', 'delete', 'backup'
    filenames = data.get('filenames', [])
    restart = _as_bool(data.get('restart', True), True)

    if action not in ('enable', 'disable', 'delete', 'backup'):
        return jsonify({'error': 'Invalid action'}), 400
    if not isinstance(filenames, list) or len(filenames) == 0:
        return jsonify({'error': 'Action and filenames required'}), 400

    targets = []
    for raw_name in filenames:
        fname = _validate_mod_name(raw_name)
        if not fname:
            return jsonify({'error': f'Invalid mod filename: {raw_name!r}'}), 400
        targets.append(fname)

    # Reserve the countdown before touching files so a busy slot changes nothing.
    scheduled = None
    if restart:
        scheduled, conflict = _begin_interactive_restart('mods')
        if conflict:
            return conflict

    processed = 0
    try:
        for fname in targets:
            src_active = os.path.join(MODS_DIR, fname)
            src_disabled = os.path.join(DISABLED_MODS_DIR, fname)
            src_backup = os.path.join(BACKUP_DIR, fname)

            if action == 'disable':
                if os.path.isfile(src_active):
                    shutil.move(src_active, os.path.join(DISABLED_MODS_DIR, fname))
                    processed += 1
            elif action == 'enable':
                if os.path.isfile(src_disabled):
                    shutil.move(src_disabled, os.path.join(MODS_DIR, fname))
                    processed += 1
                elif os.path.isfile(src_backup):
                    shutil.copy2(src_backup, os.path.join(MODS_DIR, fname))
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
                    shutil.move(src, os.path.join(BACKUP_DIR, fname))
                    processed += 1
    except Exception:
        if scheduled:
            cancel_server_restart(scheduled.get('token'))
        raise

    if scheduled and processed == 0:
        # Nothing changed, so there is nothing to restart for.
        cancel_server_restart(scheduled.get('token'))
        scheduled = None

    try:
        audit_action(session.get('user'), 'mods.batch', {
            'action': action, 'files': targets, 'processed': processed, 'restart': restart})
    except Exception:
        app.logger.exception('mods batch audit failed')

    return jsonify({'success': True, 'processed': processed, 'action': action,
                    'restart': scheduled})

@app.route('/api/mods/toggle', methods=['POST'])
def api_mods_toggle():
    denied = admin_required()
    if denied:
        return denied
    data, error = _request_json_dict()
    if error:
        return error
    fname = _validate_mod_name(data.get('filename', ''))
    target_state = data.get('enable') # True = enable, False = disable
    restart = _as_bool(data.get('restart', True), True)

    if not fname or target_state is None:
        return jsonify({'error': 'Invalid arguments'}), 400
    target_state = _as_bool(target_state)

    src_active = os.path.join(MODS_DIR, fname)
    src_disabled = os.path.join(DISABLED_MODS_DIR, fname)
    if not os.path.isfile(src_active) and not os.path.isfile(src_disabled):
        return jsonify({'error': 'File not found'}), 404

    scheduled = None
    if restart:
        scheduled, conflict = _begin_interactive_restart('mods')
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
            cancel_server_restart(scheduled.get('token'))
        raise

    return jsonify({'success': True, 'filename': fname, 'enabled': target_state,
                    'restart': scheduled})

@app.route('/api/mods/sync-diff', methods=['POST'])
def api_mods_sync_diff():
    data, error = _request_json_dict()
    if error:
        return error
    client_files = data.get('files', [])
    if not isinstance(client_files, list):
        return jsonify({'error': 'files must be a list'}), 400
    
    server_mods = {}
    for d in [MODS_DIR, DISABLED_MODS_DIR]:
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
        c_size = _safe_int(cf.get('size'), 0, 0)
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
                'size_str': format_size(c_size),
                'status': 'new',
                'status_label': 'Новый мод'
            })
        else:
            s = server_mods[name]
            if s['size'] != c_size or (c_mtime and c_mtime > s['mtime'] + 2):
                to_upload.append({
                    'name': name,
                    'size': c_size,
                    'size_str': format_size(c_size),
                    'status': 'update',
                    'status_label': 'Обновление'
                })
            else:
                already_synced.append({
                    'name': name,
                    'size': c_size,
                    'size_str': format_size(c_size)
                })
    
    disk_free = shutil.disk_usage(BEAMMP_DIR).free
    return jsonify({
        'to_upload': to_upload,
        'already_synced': already_synced,
        'to_upload_bytes': sum(x['size'] for x in to_upload),
        'to_upload_size_str': format_size(sum(x['size'] for x in to_upload)),
        'disk_free_bytes': disk_free,
        'disk_free_str': format_size(disk_free)
    })

@app.route('/api/mods/upload', methods=['POST'])
def api_mods_upload():
    denied = admin_required()
    if denied:
        return denied
    if 'file' not in request.files:
        return jsonify({'error': 'No file part'}), 400
    file = request.files['file']
    if not file or file.filename == '':
        return jsonify({'error': 'No selected file'}), 400
    fname = _validate_mod_name(file.filename, allow_path=True)
    if not fname:
        return jsonify({'error': 'Only .zip mod files allowed (server archives are protected)'}), 400
    dest_path = os.path.join(MODS_DIR, fname)
    content_length = request.content_length
    if content_length is not None:
        try:
            free_space = shutil.disk_usage(MODS_DIR).free
        except OSError:
            free_space = None
        if free_space is not None and free_space < content_length + 64 * 1024 * 1024:
            return jsonify({'error': 'Недостаточно места на диске для загрузки мода'}), 507
    restart = _as_bool(request.form.get('restart'), False)
    scheduled = None
    if restart:
        scheduled, conflict = _begin_interactive_restart('mods')
        if conflict:
            return conflict
    try:
        if os.path.exists(dest_path):
            shutil.copy2(dest_path, os.path.join(BACKUP_DIR, fname))
        file.save(dest_path)
    except Exception:
        if scheduled:
            cancel_server_restart(scheduled.get('token'))
        raise
    try:
        audit_action(session.get('user'), 'mods.upload', {
            'filename': fname, 'size': os.path.getsize(dest_path)})
    except Exception:
        app.logger.exception('mods upload audit failed')
    return jsonify({'success': True, 'filename': fname, 'restart': scheduled})

@app.route('/api/mods/delete', methods=['POST'])
def api_mods_delete():
    denied = admin_required()
    if denied:
        return denied
    data, error = _request_json_dict()
    if error:
        return error
    fname = _validate_mod_name(data.get('filename', ''))
    if not fname:
        return jsonify({'error': 'Invalid mod filename'}), 400
    src = _existing_mod_source(fname)
    if src and os.path.isfile(src):
        scheduled = None
        if _as_bool(data.get('restart'), False):
            scheduled, conflict = _begin_interactive_restart('mods')
            if conflict:
                return conflict
        try:
            shutil.move(src, os.path.join(BACKUP_DIR, fname))
        except Exception:
            if scheduled:
                cancel_server_restart(scheduled.get('token'))
            raise
        try:
            audit_action(session.get('user'), 'mods.delete', {'filename': fname})
        except Exception:
            app.logger.exception('mods delete audit failed')
        return jsonify({'success': True, 'restart': scheduled})
    return jsonify({'error': 'File not found'}), 404

@app.route('/api/mods/delete-permanent', methods=['POST'])
def api_mods_delete_permanent():
    denied = admin_required()
    if denied:
        return denied
    data, error = _request_json_dict()
    if error:
        return error
    fname = _validate_mod_name(data.get('filename', ''))
    location = data.get('location')  # 'backup' or 'client'

    if not fname:
        return jsonify({'error': 'Invalid mod filename'}), 400

    if location == 'backup':
        dirs_to_check = [BACKUP_DIR]
    elif location == 'client':
        dirs_to_check = [MODS_DIR, DISABLED_MODS_DIR]
    else:
        # If unspecified, prioritize active/disabled client mods so backups are never deleted accidentally
        dirs_to_check = [MODS_DIR, DISABLED_MODS_DIR]
        if not any(os.path.isfile(os.path.join(d, fname)) for d in dirs_to_check):
            dirs_to_check = [BACKUP_DIR]

    existing = [os.path.join(d, fname) for d in dirs_to_check
                if os.path.isfile(os.path.join(d, fname))]
    if not existing:
        return jsonify({'error': 'File not found'}), 404

    scheduled = None
    if _as_bool(data.get('restart'), False) and location != 'backup':
        scheduled, conflict = _begin_interactive_restart('mods')
        if conflict:
            return conflict
    try:
        for path in existing:
            os.remove(path)
    except Exception:
        if scheduled:
            cancel_server_restart(scheduled.get('token'))
        raise
    try:
        audit_action(session.get('user'), 'mods.delete_permanent', {
            'filename': fname, 'location': location or 'client'})
    except Exception:
        app.logger.exception('mods delete permanent audit failed')
    return jsonify({'success': True, 'deleted_from': location or 'client',
                    'restart': scheduled})

@app.route('/api/mods/backup/delete', methods=['POST'])
def api_mods_backup_delete():
    denied = admin_required()
    if denied:
        return denied
    data, error = _request_json_dict()
    if error:
        return error
    fname = _validate_mod_name(data.get('filename', ''))
    if not fname:
        return jsonify({'error': 'Invalid mod filename'}), 400
    src = os.path.join(BACKUP_DIR, fname)
    if os.path.isfile(src):
        os.remove(src)
        return jsonify({'success': True})
    return jsonify({'error': 'Backup not found'}), 404

@app.route('/api/mods/backup/purge', methods=['POST'])
def api_mods_backup_purge():
    denied = admin_required()
    if denied:
        return denied
    data, error = _request_json_dict()
    if error:
        return error
    if data.get('confirm') != 'purge':
        return jsonify({'error': 'Confirmation required: send {"confirm": "purge"}'}), 400
    count = 0
    skipped_protected = 0
    if os.path.exists(BACKUP_DIR):
        for f in os.listdir(BACKUP_DIR):
            if not f.endswith('.zip'):
                continue
            if f.lower() in PROTECTED_MOD_FILES:
                skipped_protected += 1
                continue
            try:
                os.remove(os.path.join(BACKUP_DIR, f))
                count += 1
            except Exception:
                pass
    try:
        audit_action(session.get('user'), 'mods.purge', {'deleted_count': count})
    except Exception:
        app.logger.exception('mods purge audit failed')
    return jsonify({'success': True, 'deleted_count': count, 'skipped_protected': skipped_protected})

@app.route('/api/mods/restore', methods=['POST'])
def api_mods_restore():
    denied = admin_required()
    if denied:
        return denied
    data, error = _request_json_dict()
    if error:
        return error
    fname = _validate_mod_name(data.get('filename', ''))
    if not fname:
        return jsonify({'error': 'Invalid mod filename'}), 400
    src = os.path.join(BACKUP_DIR, fname)
    if not os.path.isfile(src):
        src = os.path.join(DISABLED_MODS_DIR, fname)
    if os.path.isfile(src):
        scheduled = None
        if _as_bool(data.get('restart'), False):
            scheduled, conflict = _begin_interactive_restart('mods')
            if conflict:
                return conflict
        try:
            shutil.copy2(src, os.path.join(MODS_DIR, fname))
        except Exception:
            if scheduled:
                cancel_server_restart(scheduled.get('token'))
            raise
        return jsonify({'success': True, 'restart': scheduled})
    return jsonify({'error': 'Backup not found'}), 404

@app.route('/api/mods/cleanup-manifest')
def api_mods_cleanup_manifest():
    server_name = server_display_name()

    active_mods_dict = {}
    if os.path.exists(MODS_DIR):
        for f in sorted(os.listdir(MODS_DIR)):
            if f.endswith('.zip'):
                p = os.path.join(MODS_DIR, f)
                base = f[:-4]
                h = get_file_sha256_short(p)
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

    server_name = server_display_name()

    active_mods_dict = {}
    if os.path.exists(MODS_DIR):
        for f in sorted(os.listdir(MODS_DIR)):
            if f.endswith('.zip'):
                p = os.path.join(MODS_DIR, f)
                base = f[:-4]
                h = get_file_sha256_short(p)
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
    fname = _validate_mod_name(filename, allow_protected=True)
    if not fname:
        return jsonify({'error': 'Invalid mod filename'}), 400
    if os.path.isfile(os.path.join(MODS_DIR, fname)):
        return send_from_directory(MODS_DIR, fname, as_attachment=True)
    if os.path.isfile(os.path.join(DISABLED_MODS_DIR, fname)):
        return send_from_directory(DISABLED_MODS_DIR, fname, as_attachment=True)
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
        'size_str': format_size(total_sz),
        'files': sorted(files),
        'has_config': has_config,
        'desc': desc or 'Серверный плагин Lua'
    }

def get_safe_plugin_file_path(plugin_name, relative_path):
    plugin_name = safe_clean_filename(plugin_name)
    if not plugin_name:
        return None
    
    base = os.path.join(SERVER_MODS_DIR, plugin_name)
    if not os.path.isdir(base):
        base = os.path.join(DISABLED_SERVER_MODS_DIR, plugin_name)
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

        plugin_name = safe_clean_filename(plugin_name) or safe_clean_filename(default_name)
        if plugin_name.lower() == 'kunetskaevents' and not allow_protected:
            raise ValueError('KunetskaEvents is protected')
        dest_dir = os.path.join(SERVER_MODS_DIR, plugin_name)

        members = [m for m in zf.infolist() if not m.is_dir() and not m.filename.startswith('__MACOSX')]
        if len(members) > 2000:
            raise ValueError('Archive contains too many files')
        total_size = sum(m.file_size for m in members)
        if total_size > 200 * 1024 * 1024:
            raise ValueError('Archive expands beyond the 200 MiB safety limit')
        try:
            free_bytes = shutil.disk_usage(SERVER_MODS_DIR).free
        except OSError:
            free_bytes = shutil.disk_usage(os.path.dirname(SERVER_MODS_DIR)).free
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
    denied = admin_required()
    if denied:
        return denied
    plugins = []
    if os.path.exists(SERVER_MODS_DIR):
        for d in sorted(os.listdir(SERVER_MODS_DIR)):
            p = os.path.join(SERVER_MODS_DIR, d)
            if os.path.isdir(p) and not d.startswith('.'):
                plugins.append(get_plugin_info(p, is_enabled=True))
    if os.path.exists(DISABLED_SERVER_MODS_DIR):
        for d in sorted(os.listdir(DISABLED_SERVER_MODS_DIR)):
            p = os.path.join(DISABLED_SERVER_MODS_DIR, d)
            if os.path.isdir(p) and not d.startswith('.'):
                plugins.append(get_plugin_info(p, is_enabled=False))
    return jsonify({
        'plugins': plugins,
        'count': len(plugins)
    })

@app.route('/api/server-plugins/toggle', methods=['POST'])
def api_server_plugins_toggle():
    denied = admin_required()
    if denied:
        return denied
    data, error = _request_json_dict()
    if error:
        return error
    name = safe_clean_filename(data.get('name', ''))
    target_state = data.get('enable') # True = enable, False = disable
    restart = _as_bool(data.get('restart', True), True)

    if not name or target_state is None:
        return jsonify({'error': 'Invalid arguments'}), 400
    target_state = _as_bool(target_state)
    if name.lower() == 'kunetskaevents' and not target_state:
        return jsonify({'error': 'KunetskaEvents защищён от отключения'}), 403

    src_active = os.path.join(SERVER_MODS_DIR, name)
    src_disabled = os.path.join(DISABLED_SERVER_MODS_DIR, name)

    scheduled = None
    if restart:
        scheduled, conflict = _begin_interactive_restart('plugins')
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
            cancel_server_restart(scheduled.get('token'))
        raise

    return jsonify({'success': True, 'name': name, 'enabled': target_state,
                    'restart': scheduled})

@app.route('/api/server-plugins/batch', methods=['POST'])
def api_server_plugins_batch():
    denied = admin_required()
    if denied:
        return denied
    data, error = _request_json_dict()
    if error:
        return error
    action = data.get('action') # 'enable', 'disable', 'delete'
    names = data.get('names', [])
    restart = _as_bool(data.get('restart', True), True)
    
    if not action or not isinstance(names, list):
        return jsonify({'error': 'Invalid parameters'}), 400
    if action in ('disable', 'delete') and any(safe_clean_filename(n).lower() == 'kunetskaevents' for n in names):
        return jsonify({'error': 'KunetskaEvents защищён от отключения и удаления'}), 403

    scheduled = None
    if restart:
        scheduled, conflict = _begin_interactive_restart('plugins')
        if conflict:
            return conflict

    processed = 0
    try:
        for name in names:
            name = safe_clean_filename(name)
            if not name:
                continue
            src_active = os.path.join(SERVER_MODS_DIR, name)
            src_disabled = os.path.join(DISABLED_SERVER_MODS_DIR, name)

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
            cancel_server_restart(scheduled.get('token'))
        raise

    if scheduled and processed == 0:
        cancel_server_restart(scheduled.get('token'))
        scheduled = None

    return jsonify({'success': True, 'processed': processed, 'restart': scheduled})

@app.route('/api/server-plugins/file', methods=['GET', 'POST'])
def api_server_plugins_file():
    # Plugin sources are server code: admin-only for reading and writing.
    denied = admin_required()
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
        data, error = _request_json_dict()
        if error:
            return error
        plugin = data.get('plugin', '')
        filename = data.get('file', 'config.lua')
        content = data.get('content', '')
        if not isinstance(content, str):
            return jsonify({'error': 'content должен быть строкой'}), 400
        if len(content) > 512 * 1024:
            return jsonify({'error': 'Файл плагина слишком большой'}), 400
        restart = _as_bool(data.get('restart', True), True)

        target = get_safe_plugin_file_path(plugin, filename)
        if not target:
            return jsonify({'error': 'Недопустимый путь к файлу'}), 400

        scheduled = None
        if restart:
            scheduled, conflict = _begin_interactive_restart('plugins')
            if conflict:
                return conflict
        try:
            _atomic_write_text(target, content)
        except OSError as e:
            if scheduled:
                cancel_server_restart(scheduled.get('token'))
            return jsonify({'error': str(e)}), 500
        return jsonify({'success': True, 'restart': scheduled})

@app.route('/api/server-plugins/upload', methods=['POST'])
def api_server_plugins_upload():
    denied = admin_required()
    if denied:
        return denied
    if 'file' not in request.files:
        return jsonify({'error': 'No file part'}), 400
    file = request.files['file']
    fname = safe_clean_filename(file.filename)
    if not fname:
        return jsonify({'error': 'Invalid file'}), 400

    restart = request.form.get('restart') == 'true'
    scheduled = None
    if fname.endswith('.zip'):
        p_name = os.path.splitext(fname)[0]
        if restart:
            scheduled, conflict = _begin_interactive_restart('plugins')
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
                cancel_server_restart(scheduled.get('token'))
            return jsonify({'error': str(exc)}), 400
        except Exception:
            if scheduled:
                cancel_server_restart(scheduled.get('token'))
            raise
        finally:
            if os.path.exists(tmp_zip):
                os.remove(tmp_zip)
    elif fname.endswith('.lua'):
        p_name = os.path.splitext(fname)[0]
        if restart:
            scheduled, conflict = _begin_interactive_restart('plugins')
            if conflict:
                return conflict
        try:
            dest_dir = os.path.join(SERVER_MODS_DIR, p_name)
            os.makedirs(dest_dir, exist_ok=True)
            file.save(os.path.join(dest_dir, 'main.lua'))
        except Exception:
            if scheduled:
                cancel_server_restart(scheduled.get('token'))
            raise
    else:
        return jsonify({'error': 'Only .zip or .lua files allowed'}), 400

    return jsonify({'success': True, 'name': p_name, 'restart': scheduled})

# ----------------- LOGS, CONSOLE & CONFIG ----------------- #

@app.route('/api/logs')
def api_logs():
    if not role_allows('operator'):
        return jsonify({'error': 'Operator or admin role required'}), 403
    lines_req = request.args.get('lines', 150, type=int)
    if lines_req is None:
        lines_req = 150
    lines_req = max(1, min(5000, lines_req))
    lines = []
    if os.path.exists(LOG_PATH):
        try:
            out = subprocess.check_output(['tail', '-n', str(lines_req), LOG_PATH], text=True, errors='replace')
            lines = out.splitlines()
        except Exception:
            pass
    return jsonify({'lines': lines})

@app.route('/api/console', methods=['POST'])
def api_console():
    # Console commands reach the BeamMP server process: admin-only.
    denied = admin_required()
    if denied:
        return denied
    data, error = _request_json_dict()
    if error:
        return error
    cmd = data.get('command', '')
    if not isinstance(cmd, str):
        return jsonify({'error': 'Command must be a string'}), 400
    cmd = cmd.strip()
    if not cmd:
        return jsonify({'error': 'Empty command'}), 400
    if not send_screen_command(cmd):
        return jsonify({'error': 'Failed to send command'}), 500
    return jsonify({'success': True})


@app.route('/api/config', methods=['GET', 'POST'])
def api_config():
    # ServerConfig.toml holds the BeamMP AuthKey and server-wide settings:
    # admin-only for both reading and writing.
    denied = admin_required()
    if denied:
        return denied
    if request.method == 'GET':
        content = ""
        if os.path.exists(CONFIG_PATH):
            with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
                content = f.read()
        return jsonify({'content': content})
    else:
        data, error = _request_json_dict()
        if error:
            return error
        content = data.get('content', '')
        if not isinstance(content, str):
            return jsonify({'error': 'content должен быть строкой'}), 400
        if len(content) > 512 * 1024:
            return jsonify({'error': 'Файл конфигурации слишком большой'}), 400
        try:
            tomllib.loads(content)
        except tomllib.TOMLDecodeError as exc:
            return jsonify({'error': f'Некорректный TOML: {exc}'}), 400
        restart = _as_bool(data.get('restart'), False)
        scheduled = None
        if restart:
            scheduled, conflict = _begin_interactive_restart('config')
            if conflict:
                return conflict
        try:
            os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
            backup_path = None
            if os.path.exists(CONFIG_PATH):
                backup_path = CONFIG_PATH + '.backup-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f')
                shutil.copy2(CONFIG_PATH, backup_path)
            _atomic_write_text(CONFIG_PATH, content)
        except OSError:
            if scheduled:
                cancel_server_restart(scheduled.get('token'))
            app.logger.exception('Failed to write ServerConfig.toml')
            return jsonify({'error': 'Не удалось сохранить конфигурацию'}), 500
        return jsonify({'success': True, 'backup_path': backup_path, 'restart': scheduled})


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
FUN_CONFIG_PATH = os.path.join(EVENTS_DIR, 'fun_config.json')
FUN_SETTINGS_PATH = os.path.join(EVENTS_DIR, 'fun_settings.txt')
FUN_STATE_PATH = _events_runtime_path('fun_state.json', 'fun_state.json')
FUN_DEFAULTS = {'enabled': False, 'count': 12, 'radius': 1000, 'respawn': 25, 'interval': 30, 'pool': 'fun'}
os.makedirs(EVENTS_DIR, exist_ok=True)

# Vehicle classes used by the pool filter.  The keys are persisted in
# pool_config.json; the labels are what the dashboard renders.
EVENTS_VEHICLE_CLASSES = [
    ("passenger", "Легковые"),
    ("pickup_van", "Пикапы/фургоны"),
    ("truck", "Грузовики"),
    ("bus", "Автобусы"),
    ("offroad", "Внедорожники"),
    ("other", "Прочее"),
]
EVENTS_CLASS_LABELS = dict(EVENTS_VEHICLE_CLASSES)
EVENTS_CLASS_KEYS = tuple(key for key, _label in EVENTS_VEHICLE_CLASSES)

# Transmission types persisted in pool_config.json.  `Transmission` in
# BeamNG's info_<config>.json is normalized case-insensitively to these keys.
EVENTS_TRANSMISSIONS = [
    ("automatic", "Автомат"),
    ("manual", "Механика"),
    ("cvt", "Вариатор (CVT)"),
    ("dct", "DCT"),
    ("sequential", "Секвентальная"),
    ("other", "Другая"),
]
EVENTS_TRANSMISSION_LABELS = dict(EVENTS_TRANSMISSIONS)
EVENTS_TRANSMISSION_KEYS = tuple(key for key, _label in EVENTS_TRANSMISSIONS)

# Maximum-power options, in horsepower.  0 means "no limit".
EVENTS_POWER_LIMITS = (0, 100, 200, 300, 500, 700, 900)

# Enumerations persisted in pool_config.json / settings.txt.
EVENTS_REPAIR_MODES = ('allow', 'penalty', 'freeze5', 'checkpoint', 'disq')
EVENTS_AUTO_DNF_DELAYS = ('0', '5', '10', '15', 'off')
EVENTS_AUTO_DNF_DELAY_DEFAULT = '10'
EVENTS_COLLISION_MODES = ('off', 'penalty', 'freeze', 'disq')
EVENTS_FAIRNESS_MODES = ('off', 'penalty', 'disq')
EVENTS_CUT_PENALTY_DEFAULT = 10
EVENTS_CUT_PENALTY_RANGE = (5, 60)
EVENTS_CUT_LIMIT_DEFAULT = 3
EVENTS_CUT_LIMIT_RANGE = (0, 10)
EVENTS_DRAG_PENALTY_DEFAULT = 20
EVENTS_DRAG_PENALTY_RANGE = (5, 120)
EVENTS_DRAG_LIMIT_DEFAULT = 3
EVENTS_DRAG_LIMIT_RANGE = (0, 10)
EVENTS_RING_LAPS_DEFAULT = 3
EVENTS_RING_LAPS_RANGE = (2, 5)
EVENTS_POWERUP_MODES = ('off', 'arcade', 'hardcore', 'mixed', 'mystery', 'abilities')
EVENTS_RACE_FORMATS = ('sprint', 'drag', 'rally', 'ring', 'derby', 'heat_final')
EVENTS_LANGUAGES = ('ru', 'en')
EVENTS_LANGUAGE_DEFAULT = 'en'
EVENTS_TRACKS_MODES = ('library', 'generate')
EVENTS_TRACKS_MODE_DEFAULT = 'library'
EVENTS_TRACKS_LEGACY_MODES = {
    'prefer_library': 'library',
    'collect': 'library',
    'random': 'library',
    'off': 'generate',
}
EVENTS_TRACKS_MAX_DEFAULT = 25
EVENTS_TRACKS_MAX_RANGE = (10, 100)
EVENTS_TRACKS_DEDUPE_DEFAULT = True

# Curated stock list.  `vehicle_class` is the pool-filter category, while
# `category` stays the human-readable body style.  Heavy/special vehicles are
# marked default_enabled=False so existing pools keep their old composition
# unless the operator explicitly opts in.
ROULETTE_VANILLA_CARS = [
    {"model": "autobello", "name": "Autobello Piccolina", "category": "Классика / Микро", "vehicle_class": "passenger"},
    {"model": "barstow", "name": "Gavril Barstow", "category": "Маслкар", "vehicle_class": "passenger"},
    {"model": "bastion", "name": "Bruckell Bastion", "category": "Седан", "vehicle_class": "passenger"},
    {"model": "bluebuck", "name": "Gavril Bluebuck", "category": "Классика", "vehicle_class": "passenger"},
    {"model": "bolide", "name": "Civetta Bolide", "category": "Спорткар", "vehicle_class": "passenger"},
    {"model": "burnside", "name": "Burnside Special", "category": "Классика", "vehicle_class": "passenger"},
    {"model": "bx", "name": "Ibishu BX-Series", "category": "Спорткупе", "vehicle_class": "passenger"},
    {"model": "covet", "name": "Ibishu Covet", "category": "Хэтчбек", "vehicle_class": "passenger"},
    {"model": "etk800", "name": "ETK 800-Series", "category": "Седан / Универсал", "vehicle_class": "passenger"},
    {"model": "etkc", "name": "ETK K-Series", "category": "Спорткупе", "vehicle_class": "passenger"},
    {"model": "etki", "name": "ETK I-Series", "category": "Классика", "vehicle_class": "passenger"},
    {"model": "fullsize", "name": "Gavril Grand Marshal", "category": "Седан", "vehicle_class": "passenger"},
    {"model": "hopper", "name": "Ibishu Hopper", "category": "Внедорожник", "vehicle_class": "offroad"},
    {"model": "lansdale", "name": "Soliad Lansdale", "category": "Минивэн", "vehicle_class": "pickup_van"},
    {"model": "legran", "name": "Bruckell LeGran", "category": "Седан", "vehicle_class": "passenger"},
    {"model": "midsize", "name": "Ibishu Pessima (1996-2000)", "category": "Седан", "vehicle_class": "passenger"},
    {"model": "miramar", "name": "Ibishu Miramar", "category": "Классика", "vehicle_class": "passenger"},
    {"model": "moonhawk", "name": "Bruckell Moonhawk", "category": "Маслкар", "vehicle_class": "passenger"},
    {"model": "nine", "name": "Bruckell Nine", "category": "Ретро", "vehicle_class": "passenger"},
    {"model": "pessima", "name": "Ibishu Pessima (1988-1991)", "category": "Седан", "vehicle_class": "passenger"},
    {"model": "pickup", "name": "Gavril D-Series", "category": "Пикап", "vehicle_class": "pickup_van"},
    {"model": "pigeon", "name": "Ibishu Pigeon", "category": "3-колёсный угар", "vehicle_class": "other"},
    {"model": "roamer", "name": "Gavril Roamer", "category": "Внедорожник", "vehicle_class": "offroad"},
    {"model": "sbr", "name": "Hirochi SBR4", "category": "Спорткар", "vehicle_class": "passenger"},
    {"model": "scintilla", "name": "Civetta Scintilla", "category": "Суперкар", "vehicle_class": "passenger"},
    {"model": "sunburst2", "name": "Hirochi Sunburst", "category": "Седан", "vehicle_class": "passenger"},
    {"model": "starlander", "name": "Hirochi Starlander", "category": "Внедорожник / Пикап", "vehicle_class": "pickup_van"},
    {"model": "van", "name": "Gavril H-Series", "category": "Фургон", "vehicle_class": "pickup_van"},
    {"model": "vivace", "name": "Cherrier FCV", "category": "Хэтчбек", "vehicle_class": "passenger"},
    {"model": "wendover", "name": "Soliad Wendover", "category": "Купе", "vehicle_class": "passenger"},
    {"model": "wigeon", "name": "Ibishu Wigeon", "category": "Микрокар", "vehicle_class": "passenger"},
    # Heavy / commercial / specialist stock vehicles.  Added for the class
    # filter; disabled by default for fresh configs.
    {"model": "us_semi", "name": "Gavril T-Series", "category": "Тягач / Semi", "vehicle_class": "truck", "default_enabled": False},
    {"model": "md_series", "name": "Gavril MD-Series", "category": "Средний грузовик", "vehicle_class": "truck", "default_enabled": False},
    {"model": "midtruck", "name": "Autobello Stambecco", "category": "Средний грузовик", "vehicle_class": "truck", "default_enabled": False},
    {"model": "percheron", "name": "Cherrier Percheron", "category": "Тяжёлый грузовик", "vehicle_class": "truck", "default_enabled": False},
    {"model": "dumptruck", "name": "Hirochi HT-55", "category": "Самосвал", "vehicle_class": "truck", "default_enabled": False},
    {"model": "racetruck", "name": "SP Dunekicker", "category": "Гоночный грузовик", "vehicle_class": "truck", "default_enabled": False},
    {"model": "citybus", "name": "Wentward DT40L", "category": "Городской автобус", "vehicle_class": "bus", "default_enabled": False},
    {"model": "large_roller", "name": "Large Roller", "category": "Дорожный каток", "vehicle_class": "other", "default_enabled": False},
    {"model": "wl40", "name": "Hirochi WL-40", "category": "Колёсный погрузчик", "vehicle_class": "other", "default_enabled": False},
    {"model": "rockbouncer", "name": "SP Rockbasher", "category": "Скалолаз", "vehicle_class": "offroad", "default_enabled": False},
    {"model": "atv", "name": "FPU Wydra", "category": "Квадроцикл", "vehicle_class": "offroad", "default_enabled": False},
    {"model": "utv", "name": "Hirochi Aurata", "category": "Мотовездеход", "vehicle_class": "offroad", "default_enabled": False},
]

ROULETTE_VANILLA_MODELS = {c["model"] for c in ROULETTE_VANILLA_CARS}
ROULETTE_VANILLA_MODELS_LOWER = {model.lower() for model in ROULETTE_VANILLA_MODELS}
# New stock vehicles added to the catalog after a saved pool_config already
# existed. Bump the version when adding a default-enabled base car so existing
# configs pick it up once; later saves preserve the user's choice.
EVENTS_VANILLA_CATALOG_VERSION = 2
EVENTS_VANILLA_ADDED_BY_VERSION = {2: ("starlander",)}

HEAVY_KEYWORDS = ('truck', 'semi', 'bus', 'trailer', 'prop', 'heavy', 'utility', 'tractor', 'tanker', 'loader', 'roller', 'container')


def _vehicle_class_label(class_key):
    return EVENTS_CLASS_LABELS.get(class_key, EVENTS_CLASS_LABELS["other"])


def classify_mod_vehicle(model, vehicle_type='', name=''):
    """Best-effort class for a mod vehicle from its metadata/model name.

    info.json has no standardized class field, so this is a heuristic and is
    only used for filtering the dashboard-side pool.
    """
    text = ' '.join(str(part or '') for part in (model, vehicle_type, name)).lower()
    if any(word in text for word in ('bus', 'coach', 'minibus')):
        return 'bus'
    if any(word in text for word in ('trailer', 'prop', 'container')):
        return 'other'
    if any(word in text for word in (
            'semi', 'truck', 'lorry', 'tanker', 'dump', 'tipper', 'cargo',
            'flatbed', 'percheron')):
        return 'truck'
    if any(word in text for word in ('pickup', 'van', 'minivan')):
        return 'pickup_van'
    if any(word in text for word in (
            'offroad', 'off-road', 'suv', '4x4', 'crawler', 'rock', 'atv',
            'utv', 'buggy', 'baja')):
        return 'offroad'
    if any(word in text for word in (
            'loader', 'roller', 'forklift', 'excavator', 'crane', 'tractor')):
        return 'other'
    if any(word in text for word in (
            'sedan', 'coupe', 'hatch', 'sport', 'super', 'car', 'wagon',
            'race')):
        return 'passenger'
    return 'other'


# --- Best-effort power metadata -------------------------------------------
# BeamNG's info.json does not standardize engine power.  We only accept a
# value when it is explicitly labelled as horsepower (info.json key or a
# config name like "base_350hp").  Anything else stays unknown and is kept in
# the pool instead of being silently guessed.
_POWER_INFO_KEYS = (
    'horsepower', 'power_hp', 'max_power_hp', 'engine_power_hp', 'engine_hp',
    'max_hp', 'hp', 'bhp', 'whp',
)
_POWER_INFO_SOFT_KEYS = ('power', 'maxpower', 'max_power', 'enginepower', 'engine_power')
_POWER_UNIT_RE = re.compile(r'(\d{2,4})\s*(?:hp|bhp|whp|ps|л\.?\s*с\.?)', re.IGNORECASE)
_POWER_CONFIG_RE = re.compile(
    r'(?:^|[^a-z0-9])(\d{2,4})\s*(?:hp|bhp|whp|ps|л\.?\s*с\.?)(?:$|[^a-z0-9])',
    re.IGNORECASE,
)


def _coerce_power_hp(value, allow_plain=False):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        hp = int(value)
        return hp if 20 <= hp <= 3000 else None
    if isinstance(value, str):
        match = _POWER_UNIT_RE.search(value)
        if match:
            hp = int(match.group(1))
            return hp if 20 <= hp <= 3000 else None
        if allow_plain:
            match = re.fullmatch(r'\s*(\d{2,4})\s*', value)
            if match:
                hp = int(match.group(1))
                return hp if 20 <= hp <= 3000 else None
    return None


def _info_power_hp(info):
    """Return (hp, source) only for explicitly horsepower-labelled metadata."""
    if not isinstance(info, dict):
        return None, None
    lowered = {str(key).strip().lower(): value for key, value in info.items()}
    for key in _POWER_INFO_KEYS:
        if key in lowered:
            hp = _coerce_power_hp(lowered[key], allow_plain=True)
            if hp:
                return hp, 'info'
    for key in _POWER_INFO_SOFT_KEYS:
        value = lowered.get(key)
        # A bare number in a generic "power" field is ambiguous (hp vs kW),
        # so only a string with an explicit unit is trusted here.
        if isinstance(value, str):
            hp = _coerce_power_hp(value, allow_plain=False)
            if hp:
                return hp, 'info'
    return None, None


def _config_power_hp(config_name):
    """Power encoded in a config name, e.g. "base_350hp" -> 350."""
    match = _POWER_CONFIG_RE.search(str(config_name or ''))
    if not match:
        return None
    hp = int(match.group(1))
    return hp if 20 <= hp <= 3000 else None


# BeamNG ships precomputed power in `info_<config>.json` as metric horsepower
# (PS). The in-game garage shows hp as PS * 0.98632. Vanilla vehicles live in
# the game install, not on the BeamMP server, so their per-config values are
# shipped in a generated JSON next to this file.
PS_TO_HP = 0.98632
_VANILLA_POWER_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'vanilla_power_ps.json')
_VANILLA_POWER_CACHE = {'mtime': None, 'data': {}}


def _ps_to_hp(value):
    try:
        ps = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if ps <= 0:
        return None
    hp = ps * PS_TO_HP
    return round(hp, 1) if 20 <= hp <= 4000 else None


def _load_vanilla_power_ps():
    """model -> {config_name: Power_in_PS} from the shipped JSON."""
    try:
        st = os.stat(_VANILLA_POWER_PATH)
    except OSError:
        return {}
    if _VANILLA_POWER_CACHE['mtime'] == st.st_mtime_ns:
        return _VANILLA_POWER_CACHE['data']
    try:
        with open(_VANILLA_POWER_PATH, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    _VANILLA_POWER_CACHE['mtime'] = st.st_mtime_ns
    _VANILLA_POWER_CACHE['data'] = data
    return data


# Vanilla transmission types ship in the same info_<config>.json files but are
# extracted next to the power data because the BeamMP host has no game content.
_VANILLA_TRANSMISSION_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'vanilla_transmission.json')
_VANILLA_TRANSMISSION_CACHE = {'mtime': None, 'data': {}}


def _normalize_transmission(value):
    """Map a raw Transmission value to a known key, or None if unknown."""
    if not isinstance(value, str):
        return None
    key = value.strip().lower()
    return key if key in EVENTS_TRANSMISSION_LABELS else None


def _load_vanilla_transmission():
    """model -> {config_name: normalized transmission} from the shipped JSON."""
    try:
        st = os.stat(_VANILLA_TRANSMISSION_PATH)
    except OSError:
        return {}
    if _VANILLA_TRANSMISSION_CACHE['mtime'] == st.st_mtime_ns:
        return _VANILLA_TRANSMISSION_CACHE['data']
    try:
        with open(_VANILLA_TRANSMISSION_PATH, 'r', encoding='utf-8') as f:
            raw = json.load(f)
    except Exception:
        raw = {}
    data = {}
    if isinstance(raw, dict):
        for model, configs in raw.items():
            if not isinstance(configs, dict):
                continue
            clean = {}
            for config_name, transmission in configs.items():
                normalized = _normalize_transmission(transmission)
                if normalized:
                    clean[str(config_name)] = normalized
            if clean:
                data[str(model)] = clean
    _VANILLA_TRANSMISSION_CACHE['mtime'] = st.st_mtime_ns
    _VANILLA_TRANSMISSION_CACHE['data'] = data
    return data


def _json_loads_tolerant(raw):
    """json.loads that tolerates comments and trailing commas.

    Third-party info_<config>.json files are not always strict JSON.
    """
    if not isinstance(raw, str):
        return None
    text = raw.lstrip('\ufeff')
    try:
        return json.loads(text)
    except Exception:
        pass
    out = []
    i = 0
    n = len(text)
    in_str = False
    esc = False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if esc:
                esc = False
            elif c == '\\':
                esc = True
            elif c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
            out.append(c)
            i += 1
            continue
        if c == '/' and i + 1 < n and text[i + 1] == '/':
            while i < n and text[i] != '\n':
                i += 1
            continue
        if c == '/' and i + 1 < n and text[i + 1] == '*':
            i += 2
            while i + 1 < n and not (text[i] == '*' and text[i + 1] == '/'):
                i += 1
            i += 2
            continue
        out.append(c)
        i += 1
    cleaned = re.sub(r',\s*([}\]])', r'\1', ''.join(out))
    try:
        return json.loads(cleaned)
    except Exception:
        return None

_MOD_VEHICLES_CACHE = {'signature': None, 'ts': 0.0, 'data': None, 'vanilla_configs': {}}
_EVENTS_CONFIG_CACHE = {'signature': None, 'ts': 0.0, 'config': None, 'vehicles': None}
_MOD_CACHE_LOCK = threading.RLock()
_EVENTS_POOL_LOCK = threading.RLock()
_POOL_WARNINGS_LOGGED = {'key': None}
MOD_SCAN_CACHE_TTL = 10.0


def invalidate_events_pool_cache():
    global _MOD_VEHICLES_CACHE, _EVENTS_CONFIG_CACHE
    _MOD_VEHICLES_CACHE = {'signature': None, 'ts': 0.0, 'data': None, 'vanilla_configs': {}}
    _EVENTS_CONFIG_CACHE = {'signature': None, 'ts': 0.0, 'config': None, 'vehicles': None}


def _mod_files_signature():
    """Cheap fingerprint of the client mod archives (no archive is opened).

    Used by caches that depend on the zips alone, so a pool_config.json save
    does not force a rescan of every archive.
    """
    entries = []
    for directory in (MODS_DIR, DISABLED_MODS_DIR):
        try:
            names = sorted(os.listdir(directory))
        except OSError:
            entries.append((directory, '<unreadable>'))
            continue
        for name in names:
            if not name.lower().endswith('.zip'):
                continue
            try:
                st = os.stat(os.path.join(directory, name))
                entries.append((directory, name, st.st_mtime_ns, st.st_size))
            except OSError:
                entries.append((directory, name, None, None))
    return tuple(entries)


def _pool_config_signature():
    entries = []
    for path in (EVENTS_POOL_CFG_PATH, EVENTS_SETTINGS_PATH):
        try:
            st = os.stat(path)
            entries.append((st.st_mtime_ns, st.st_size))
        except OSError:
            entries.append(None)
    return tuple(entries)


def _mod_scan_signature():
    """Fingerprint of everything that can change the vehicle pool config.

    Combines the zip listing with pool_config.json so callers that cache the
    resolved config invalidate immediately.  Any filesystem error degrades to a
    changing signature instead of raising.
    """
    return (_mod_files_signature(), _pool_config_signature())


def scan_modded_vehicles():
    global _MOD_VEHICLES_CACHE
    signature = _mod_files_signature()
    now = time.monotonic()
    cached = _MOD_VEHICLES_CACHE
    if cached['data'] is not None and cached['signature'] == signature and (now - cached['ts']) < MOD_SCAN_CACHE_TTL:
        return cached['data']
    with _MOD_CACHE_LOCK:
        now = time.monotonic()
        cached = _MOD_VEHICLES_CACHE
        if cached['data'] is not None and cached['signature'] == signature and (now - cached['ts']) < MOD_SCAN_CACHE_TTL:
            return cached['data']
        data, vanilla_configs = _scan_modded_vehicles_uncached()
        # Keep the signature sampled before the scan.  If a mod changed while
        # we were reading zips, the next call sees a mismatch and rescans.
        _MOD_VEHICLES_CACHE = {
            'signature': signature,
            'ts': now,
            'data': data,
            'vanilla_configs': vanilla_configs,
        }
        return data


def _vehicle_classes_safe_model(value):
    """Strip control chars and the '|' delimiter from a model key."""
    text = re.sub(r'[\x00-\x1f\x7f|]+', '', str(value or ''))
    return text.strip()


def write_vehicle_classes():
    """Publish ``model|class`` lines for the server plugin (atomic).

    The stock catalog goes first in its curated order; mod vehicles follow
    sorted by model.  Duplicate models keep the first entry, and a stock model
    always wins over a same-named mod model.
    """
    try:
        stock = []
        seen = set()
        for car in ROULETTE_VANILLA_CARS:
            model = _vehicle_classes_safe_model(car.get('model'))
            if not model:
                continue
            key = model.lower()
            if key in seen:
                continue
            cls = car.get('vehicle_class')
            if not isinstance(cls, str) or cls not in EVENTS_CLASS_KEYS:
                cls = 'other'
            seen.add(key)
            stock.append((model, cls))
        try:
            mod_vehicles = scan_modded_vehicles() or []
        except Exception:
            app.logger.warning('vehicle classes: mod vehicle scan failed', exc_info=True)
            mod_vehicles = []
        mods = {}
        for mv in mod_vehicles:
            if not isinstance(mv, dict):
                continue
            model = _vehicle_classes_safe_model(mv.get('model'))
            if not model:
                continue
            key = model.lower()
            if key in seen or key in mods:
                continue
            cls = mv.get('vehicle_class')
            if not isinstance(cls, str) or cls not in EVENTS_CLASS_KEYS:
                cls = 'other'
            mods[key] = (model, cls)
        entries = stock + sorted(mods.values(),
                                key=lambda item: (item[0].lower(), item[0]))
        lines = [f'{model}|{cls}' for model, cls in entries]
        text = '\n'.join(lines) + ('\n' if lines else '')
        _atomic_write_text(
            _events_runtime_path('vehicle_classes.txt', 'vehicle_classes.txt'),
            text)
        return True
    except Exception:
        try:
            app.logger.warning('vehicle classes write failed', exc_info=True)
        except Exception:
            pass
        return False


def _vanilla_config_overlay():
    """model_lower -> merged config pack data from stock-named mod folders.

    Lives in the same cache as the vehicle scan, so adding/removing a zip
    invalidates it together with the mod list.
    """
    try:
        scan_modded_vehicles()
    except Exception:
        return {}
    overlay = _MOD_VEHICLES_CACHE.get('vanilla_configs')
    return overlay if isinstance(overlay, dict) else {}


def _merge_vanilla_config_overlay(overlay, model, v_data, zip_name):
    """Accumulate vehicles/<stock_model>/ into the per-model config overlay.

    Stock vehicles live in the game install, not on the BeamMP server.  A pack
    that only ships vehicles/<stock_model>/*.pc therefore extends the stock car
    instead of becoming a separate mod.  Several zips can contribute to one
    model; a per-config value from info_<config>.json wins over a figure parsed
    from the config name, and duplicates keep the strongest source.
    """
    entry = overlay.get(model.lower())
    if entry is None:
        entry = {'model': model, 'configs': {}, 'zips': []}
        overlay[model.lower()] = entry
    if zip_name not in entry['zips']:
        entry['zips'].append(zip_name)
    configs = entry['configs']
    info_power = v_data.get('config_power_info') or {}
    info_transmission = v_data.get('config_transmission') or {}
    power_rank = {'info_config': 2, 'config_name': 1}
    for cfg_name in sorted(v_data.get('pcs') or ()):
        if not cfg_name:
            continue
        hp = info_power.get(cfg_name)
        source = 'info_config' if hp else None
        if hp is None:
            hp = _config_power_hp(cfg_name)
            source = 'config_name' if hp else None
        current = configs.get(cfg_name)
        if current is None:
            current = {'power_hp': None, 'power_source': None, 'transmission': None}
            configs[cfg_name] = current
        new_rank = power_rank.get(source, 0)
        old_rank = power_rank.get(current.get('power_source'), 0)
        if hp and new_rank > old_rank:
            current['power_hp'] = hp
            current['power_source'] = source
        transmission = info_transmission.get(cfg_name)
        if transmission and not current.get('transmission'):
            current['transmission'] = transmission


def _zip_config_pack_marker(z, names):
    """Return the parsed ke_config_pack.json marker, or None for a plain zip.

    The marker sits in the archive root.  Config-pack zips (for example
    KunetskaWinterStock.zip / KunetskaWinterMods.zip) ship only configs and
    info files; they extend an existing vehicle instead of becoming a new mod.
    """
    for name in names:
        parts = [part for part in name.replace('\\', '/').split('/') if part]
        if len(parts) != 1 or parts[0].lower() != 'ke_config_pack.json':
            continue
        try:
            raw = z.read(name).decode('utf-8', errors='ignore')
        except Exception:
            return {'kind': 'ke_config_pack'}
        marker = _json_loads_tolerant(raw)
        if isinstance(marker, dict):
            kind = str(marker.get('kind') or '').strip().lower()
            if kind and kind != 'ke_config_pack':
                return None
            return marker
        # Presence of the root marker is enough even if it is slightly broken.
        return {'kind': 'ke_config_pack'}
    return None


def _merge_mod_config_pack_pending(pending, model, v_data, zip_name):
    """Accumulate config-pack data for a non-stock model until all zips are read."""
    key = model.lower()
    entry = pending.get(key)
    if entry is None:
        entry = {
            'model': model,
            'zips': [],
            'pcs': set(),
            'config_power_info': {},
            'config_transmission': {},
        }
        pending[key] = entry
    if zip_name not in entry['zips']:
        entry['zips'].append(zip_name)
    entry['pcs'].update(v_data.get('pcs') or ())
    for cfg_name, hp in (v_data.get('config_power_info') or {}).items():
        if hp and cfg_name not in entry['config_power_info']:
            entry['config_power_info'][cfg_name] = hp
    for cfg_name, transmission in (v_data.get('config_transmission') or {}).items():
        if transmission and cfg_name not in entry['config_transmission']:
            entry['config_transmission'][cfg_name] = transmission


def _merge_mod_config_pack(mod_entry, pack):
    """Merge a config pack into an existing active mod entry (same model)."""
    configs = list(mod_entry.get('configs') or [])
    seen = set(configs)
    pack_pcs = sorted(pack.get('pcs') or ())
    for cfg_name in pack_pcs:
        if cfg_name and cfg_name not in seen:
            configs.append(cfg_name)
            seen.add(cfg_name)
    configs.sort()
    info_power = pack.get('config_power_info') or {}
    info_transmission = pack.get('config_transmission') or {}
    config_power = dict(mod_entry.get('config_power') or {})
    for cfg_name in pack_pcs:
        if not cfg_name:
            continue
        if cfg_name in info_power and info_power[cfg_name]:
            config_power[cfg_name] = info_power[cfg_name]
            continue
        hp = _config_power_hp(cfg_name)
        if hp and cfg_name not in config_power:
            config_power[cfg_name] = hp
    for cfg_name, hp in info_power.items():
        if hp:
            config_power[cfg_name] = hp
    config_transmission = dict(mod_entry.get('config_transmission') or {})
    for cfg_name, transmission in info_transmission.items():
        if transmission:
            config_transmission[cfg_name] = transmission

    old_power_hp = mod_entry.get('power_hp')
    old_power_source = mod_entry.get('power_source')
    values = [hp for hp in config_power.values() if hp]
    if info_power:
        candidates = [hp for hp in info_power.values() if hp]
        if old_power_source in ('info', 'info_config') and old_power_hp:
            candidates.append(old_power_hp)
        if candidates:
            mod_entry['power_hp'] = max(candidates)
            mod_entry['power_source'] = 'info_config'
    elif old_power_source in ('info', 'info_config') and old_power_hp:
        if values:
            mod_entry['power_hp'] = max([old_power_hp] + values)
        mod_entry['power_source'] = old_power_source
    elif values:
        mod_entry['power_hp'] = max(values)
        mod_entry['power_source'] = old_power_source or 'config_name'

    mod_entry['configs'] = configs
    mod_entry['config_count'] = len(configs)
    mod_entry['config_power'] = config_power
    mod_entry['config_transmission'] = config_transmission
    mod_entry['power_min_hp'] = min(values) if values else None
    mod_entry['power_max_hp'] = max(values) if values else None


def _scan_modded_vehicles_uncached():
    """Return (mod_vehicles, vanilla_config_overlay) from the active zips.

    Folders named after a curated stock model never become a mod entry: their
    configs land in the overlay so the stock car can offer them.  Config-pack
    zips with ke_config_pack.json also extend an existing non-stock mod by
    model name instead of creating a zip::model duplicate; that merge runs
    after all zips are read so archive alphabetical order does not matter.
    """
    results = []
    overlay = {}
    pending_mod_packs = {}
    if not os.path.exists(MODS_DIR):
        return results, overlay
    for fname in sorted(os.listdir(MODS_DIR)):
        if not fname.endswith('.zip') or fname == 'KunetskaEvents.zip':
            continue
        fpath = os.path.join(MODS_DIR, fname)
        try:
            with zipfile.ZipFile(fpath, 'r') as z:
                names = z.namelist()
                is_config_pack = _zip_config_pack_marker(z, names) is not None
                vehicles = {}
                for n in names:
                    parts = n.split('/')
                    if len(parts) >= 3 and parts[0].lower() == 'vehicles' and parts[1]:
                        v = parts[1]
                        if v.lower() == 'common':
                            continue
                        if v not in vehicles:
                            vehicles[v] = {'pcs': [], 'info': None, 'brand': '', 'type': '',
                                           'has_info': False, 'has_root_jbeam': False,
                                           'power_hp': None, 'power_source': None,
                                           'config_power_info': {}, 'config_transmission': {}}
                        if n.lower().endswith('.pc') and len(parts) == 3 and not parts[2].startswith('.'):
                            vehicles[v]['pcs'].append(parts[2][:-3])
                        elif n.lower().endswith('.jbeam') and len(parts) == 3:
                            vehicles[v]['has_root_jbeam'] = True
                        elif parts[2].lower() == 'info.json' and len(parts) == 3:
                            vehicles[v]['has_info'] = True
                            try:
                                raw = z.read(n).decode('utf-8', errors='ignore')
                                info = _json_loads_tolerant(raw)
                                if not isinstance(info, dict):
                                    info = {}
                                vehicles[v]['info'] = info.get('Name') or v
                                vehicles[v]['brand'] = info.get('Brand') or ''
                                vehicles[v]['type'] = info.get('Type') or ''
                                hp, hp_source = _info_power_hp(info)
                                if hp:
                                    vehicles[v]['power_hp'] = hp
                                    vehicles[v]['power_source'] = hp_source
                            except Exception:
                                pass
                        elif (len(parts) == 3 and parts[2].lower().startswith('info_')
                              and parts[2].lower().endswith('.json')):
                            # BeamNG's own per-config stats: Power is metric hp (PS).
                            cfg_key = parts[2][5:-5]
                            try:
                                raw = z.read(n).decode('utf-8', errors='ignore')
                                info = _json_loads_tolerant(raw)
                                if isinstance(info, dict):
                                    hp = _ps_to_hp(info.get('Power'))
                                    if hp:
                                        vehicles[v]['config_power_info'][cfg_key] = hp
                                    transmission = _normalize_transmission(
                                        info.get('Transmission'))
                                    if transmission:
                                        vehicles[v]['config_transmission'][cfg_key] = transmission
                            except Exception:
                                pass
                vanilla_keys = {m.lower() for m in ROULETTE_VANILLA_MODELS} | {'shipping_container'}
                for v_model, v_data in vehicles.items():
                    if v_model.lower() in ROULETTE_VANILLA_MODELS_LOWER:
                        # Stock-named folder: extend the stock car instead of
                        # creating a zip::model duplicate.
                        _merge_vanilla_config_overlay(overlay, v_model, v_data, fname)
                        continue
                    if is_config_pack:
                        # Config pack for a modded model: wait until every zip
                        # is read, then merge into the real mod entry (if any).
                        _merge_mod_config_pack_pending(
                            pending_mod_packs, v_model, v_data, fname)
                        continue
                    if not v_data['has_info'] and not (v_data['has_root_jbeam'] and len(v_data['pcs']) > 0 and v_model.lower() not in vanilla_keys):
                        continue
                    v_type = (v_data['type'] or '').lower()
                    disp = f"{v_data['brand']} {v_data['info']}".strip() if v_data['brand'] else (v_data['info'] or ('GAZelle Next NN' if v_model == '1GazNexKV' else v_model))
                    configs = sorted(v_data['pcs'])
                    config_power = {}
                    # Lowest confidence: a figure embedded in the config name.
                    for cfg_name in configs:
                        hp = _config_power_hp(cfg_name)
                        if hp:
                            config_power[cfg_name] = hp
                    # Highest confidence: BeamNG's own info_<config>.json.
                    info_power = v_data.get('config_power_info') or {}
                    for cfg_name, hp in info_power.items():
                        if hp:
                            config_power[cfg_name] = hp
                    power_hp = v_data['power_hp']
                    power_source = v_data['power_source']
                    if info_power:
                        power_hp = max(hp for hp in info_power.values() if hp)
                        power_source = 'info_config'
                    elif power_hp is None and config_power:
                        # Not necessarily the vehicle's maximum: it is the
                        # highest figure explicitly encoded in a config name.
                        power_hp = max(config_power.values())
                        power_source = 'config_name'
                    vehicle_class = classify_mod_vehicle(v_model, v_data['type'] or '', disp)
                    is_heavy = (vehicle_class in ('truck', 'bus')
                                or any(hw in v_type for hw in HEAVY_KEYWORDS)
                                or any(hw in v_model.lower() for hw in ('semi', 'bus', 'trailer', 'dump', 'roller')))
                    results.append({
                        'id': f"{fname}::{v_model}",
                        'zip': fname,
                        'model': v_model,
                        'name': disp,
                        'type': v_data['type'] or 'Car',
                        'is_heavy': is_heavy,
                        'vehicle_class': vehicle_class,
                        'class_label': _vehicle_class_label(vehicle_class),
                        'configs': configs,
                        'config_count': len(configs),
                        'config_power': config_power,
                        'config_transmission': dict(v_data.get('config_transmission') or {}),
                        'power_hp': power_hp,
                        'power_min_hp': min(config_power.values()) if config_power else None,
                        'power_max_hp': max(config_power.values()) if config_power else None,
                        'power_source': power_source,
                    })
        except Exception:
            continue
    for model_key in sorted(pending_mod_packs):
        pack = pending_mod_packs[model_key]
        targets = [
            mv for mv in results
            if str(mv.get('model') or '').lower() == model_key
        ]
        if not targets:
            # No active mod ships this model: ignore the pack configs rather
            # than inventing a standalone mod that only has winter configs.
            continue
        for target in targets:
            _merge_mod_config_pack(target, pack)
    return results, overlay

def _sanitize_vehicle_classes(value):
    """Return the persisted class mask, falling back to 'all' when absent."""
    if value is None:
        return list(EVENTS_CLASS_KEYS)
    if not isinstance(value, (list, tuple, set)):
        return list(EVENTS_CLASS_KEYS)
    seen = []
    for raw in value:
        key = str(raw).strip()
        if key in EVENTS_CLASS_LABELS and key not in seen:
            seen.append(key)
    return seen


def _sanitize_power_limit(value):
    try:
        power = int(float(value))
    except (TypeError, ValueError, OverflowError):
        return 0
    return power if power in EVENTS_POWER_LIMITS else 0


def _sanitize_id_list(value, known):
    """Intersect a submitted id list with the known ids.

    Returns ``(list, dropped)`` or ``(None, [])`` when the value is not a list
    (the caller answers 400 rather than persisting a value that would break
    active_pool.txt generation).
    """
    if not isinstance(value, (list, tuple)):
        return None, []
    kept = []
    dropped = []
    for raw in value:
        key = raw.strip() if isinstance(raw, str) else ''
        if key and key in known:
            if key not in kept:
                kept.append(key)
        else:
            dropped.append(str(raw))
    return kept, dropped


def _sanitize_transmissions(value):
    """Return the persisted transmission mask, falling back to 'all'."""
    if value is None:
        return list(EVENTS_TRANSMISSION_KEYS)
    if not isinstance(value, (list, tuple, set)):
        return list(EVENTS_TRANSMISSION_KEYS)
    seen = []
    for raw in value:
        key = _normalize_transmission(raw)
        if key and key not in seen:
            seen.append(key)
    return seen


def _sanitize_sabotage_target(value):
    """Public modes are random / top_self; legacy values fold into top_self."""
    if value == 'random':
        return 'random'
    return 'top_self'


def _to_str_list(value, default):
    """Coerce a persisted list to a clean list of strings.

    Returns ``(list, was_valid)``; a non-list value falls back to ``default``
    and reports it so the caller can surface a warning.
    """
    if not isinstance(value, (list, tuple)):
        return list(default), False
    out = []
    for item in value:
        if not isinstance(item, str):
            continue
        key = item.strip()
        if key and key not in out:
            out.append(key)
    return out, True


def _build_events_pool_config(mod_vehicles):
    """Build the effective pool config, sanitising each key independently.

    A single malformed key (e.g. ``countdown_sec = "oops"``) used to raise and
    silently reset every key after it.  Each key now has its own safe parser; a
    bad value falls back to the default and is recorded in ``_warnings``.
    """
    default_vanilla = [c['model'] for c in ROULETTE_VANILLA_CARS
                       if c.get('default_enabled', True)]
    default_mods = [m['id'] for m in mod_vehicles if not m['is_heavy']]

    cfg = {
        'enabled_vanilla': default_vanilla,
        'enabled_mods': default_mods,
        'vanilla_catalog_version': EVENTS_VANILLA_CATALOG_VERSION,
        'vehicle_classes': list(EVENTS_CLASS_KEYS),
        'transmissions': list(EVENTS_TRANSMISSION_KEYS),
        'min_power_hp': 0,
        'max_power_hp': 0,
        'allow_repair': False,
        'random_start': True,
        'bomzh_filter': True,
        'collision_mode': 'off',
        'collision_both': True,
        'cut_mode': 'penalty',
        'cut_penalty_sec': EVENTS_CUT_PENALTY_DEFAULT,
        'cut_limit': EVENTS_CUT_LIMIT_DEFAULT,
        'drag_mode': 'penalty',
        'drag_penalty_sec': EVENTS_DRAG_PENALTY_DEFAULT,
        'drag_limit': EVENTS_DRAG_LIMIT_DEFAULT,
        'ring_laps': EVENTS_RING_LAPS_DEFAULT,
        'reset_limit': 2,
        'countdown_sec': 10,
        'finish_timeout_sec': 45,
        'powerups_enabled': True,
        'powerup_mode': 'arcade',
        'repair_mode': 'disq',
        'race_format': 'sprint',
        'dnf_broken': True,
        'free_mech_repair': True,
        'auto_dnf_delay': EVENTS_AUTO_DNF_DELAY_DEFAULT,
        'checkpoints_enabled': False,
        'ready_check_enabled': False,
        'balance_enabled': True,
        'sabotage_target': 'top_self',
        'finish_radius': 15,
        'winter_tires_mode': 'auto',
        'winter_maps': list(EVENTS_WINTER_MAP_PATHS_DEFAULT),
        'tracks_mode': EVENTS_TRACKS_MODE_DEFAULT,
        'tracks_max': EVENTS_TRACKS_MAX_DEFAULT,
        'tracks_dedupe': EVENTS_TRACKS_DEDUPE_DEFAULT,
        'language': EVENTS_LANGUAGE_DEFAULT
    }
    warnings = []
    if os.path.exists(EVENTS_POOL_CFG_PATH):
        saved = None
        try:
            with open(EVENTS_POOL_CFG_PATH, 'r', encoding='utf-8') as f:
                saved = json.load(f)
        except Exception:
            warnings.append('pool_config.json повреждён — применены настройки по умолчанию.')
        if not isinstance(saved, dict):
            if saved is not None:
                warnings.append('pool_config.json имеет неверный формат — применены настройки по умолчанию.')
            saved = {}

        def _warn(key, value):
            warnings.append(f'Настройка «{key}» имела неверное значение, применено значение по умолчанию.')

        if 'enabled_vanilla' in saved:
            cfg['enabled_vanilla'], ok = _to_str_list(saved['enabled_vanilla'], default_vanilla)
            if not ok:
                _warn('enabled_vanilla', saved['enabled_vanilla'])
        saved_vanilla_version = 1
        try:
            saved_vanilla_version = int(saved.get('vanilla_catalog_version') or 1)
        except (TypeError, ValueError, OverflowError):
            saved_vanilla_version = 1
        for version, added_models in sorted(EVENTS_VANILLA_ADDED_BY_VERSION.items()):
            if saved_vanilla_version < version:
                for model in added_models:
                    if model in default_vanilla and model not in cfg['enabled_vanilla']:
                        cfg['enabled_vanilla'].append(model)
        cfg['vanilla_catalog_version'] = EVENTS_VANILLA_CATALOG_VERSION
        if 'enabled_mods' in saved:
            cfg['enabled_mods'], ok = _to_str_list(saved['enabled_mods'], default_mods)
            if not ok:
                _warn('enabled_mods', saved['enabled_mods'])
        if 'vehicle_classes' in saved:
            cfg['vehicle_classes'] = _sanitize_vehicle_classes(saved['vehicle_classes'])
        if 'transmissions' in saved:
            cfg['transmissions'] = _sanitize_transmissions(saved['transmissions'])
        if 'min_power_hp' in saved:
            cfg['min_power_hp'] = _sanitize_power_limit(saved['min_power_hp'])
        if 'max_power_hp' in saved:
            cfg['max_power_hp'] = _sanitize_power_limit(saved['max_power_hp'])
        for key in ('random_start', 'bomzh_filter', 'collision_both', 'dnf_broken',
                    'checkpoints_enabled', 'ready_check_enabled', 'balance_enabled'):
            if key in saved:
                cfg[key] = _as_bool(saved.get(key), cfg[key])
        if 'free_mech_repair' in saved:
            cfg['free_mech_repair'] = _sanitize_free_mech_repair(
                saved.get('free_mech_repair'))
        if 'auto_dnf_delay' in saved:
            cfg['auto_dnf_delay'] = _sanitize_auto_dnf_delay(
                saved.get('auto_dnf_delay'))
        if 'collision_mode' in saved:
            cfg['collision_mode'] = _safe_choice(
                saved.get('collision_mode'), cfg['collision_mode'], EVENTS_COLLISION_MODES)
        if 'cut_mode' in saved:
            cfg['cut_mode'] = _sanitize_fairness_mode(saved.get('cut_mode'))
        if 'cut_penalty_sec' in saved:
            cfg['cut_penalty_sec'] = _sanitize_cut_penalty(saved.get('cut_penalty_sec'))
        if 'cut_limit' in saved:
            cfg['cut_limit'] = _sanitize_cut_limit(saved.get('cut_limit'))
        if 'drag_mode' in saved:
            cfg['drag_mode'] = _sanitize_fairness_mode(saved.get('drag_mode'))
        if 'drag_penalty_sec' in saved:
            cfg['drag_penalty_sec'] = _sanitize_drag_penalty(saved.get('drag_penalty_sec'))
        if 'drag_limit' in saved:
            cfg['drag_limit'] = _sanitize_drag_limit(saved.get('drag_limit'))
        if 'ring_laps' in saved:
            cfg['ring_laps'] = _sanitize_ring_laps(saved.get('ring_laps'))
        cfg['reset_limit'] = _sanitize_reset_limit(saved.get('reset_limit', cfg['reset_limit']))
        if 'countdown_sec' in saved:
            cfg['countdown_sec'] = _safe_int(saved.get('countdown_sec'), cfg['countdown_sec'], 3, 30)
        if 'finish_timeout_sec' in saved:
            cfg['finish_timeout_sec'] = _safe_int(
                saved.get('finish_timeout_sec'), cfg['finish_timeout_sec'], 30, 120)
        if 'finish_radius' in saved:
            cfg['finish_radius'] = _safe_int(saved.get('finish_radius'), cfg['finish_radius'], 5, 150)
        if 'sabotage_target' in saved:
            cfg['sabotage_target'] = _sanitize_sabotage_target(saved.get('sabotage_target'))
        if 'winter_tires_mode' in saved:
            cfg['winter_tires_mode'] = _sanitize_winter_tires_mode(saved.get('winter_tires_mode'))
        if 'winter_maps' in saved:
            cfg['winter_maps'] = _sanitize_winter_maps(saved.get('winter_maps'))
        if 'tracks_mode' in saved:
            cfg['tracks_mode'] = _sanitize_tracks_mode(saved.get('tracks_mode'))
        if 'tracks_max' in saved:
            cfg['tracks_max'] = _sanitize_tracks_max(saved.get('tracks_max'))
        if 'tracks_dedupe' in saved:
            cfg['tracks_dedupe'] = _sanitize_tracks_dedupe(saved.get('tracks_dedupe'))
        # repair_mode is the single source of truth; allow_repair is derived.
        # Legacy configs only had allow_repair, so honour it when repair_mode
        # is absent (an old allow_repair=true must not silently become disq).
        if 'repair_mode' in saved:
            cfg['repair_mode'] = _safe_choice(
                saved.get('repair_mode'), cfg['repair_mode'], EVENTS_REPAIR_MODES)
        elif 'allow_repair' in saved:
            cfg['repair_mode'] = 'allow' if _as_bool(saved.get('allow_repair')) else 'disq'
        cfg['race_format'] = _safe_choice(
            saved.get('race_format'), 'sprint', EVENTS_RACE_FORMATS)
        cfg['allow_repair'] = cfg['repair_mode'] == 'allow'
        # powerup_mode / powerups_enabled kept consistent, mode wins.
        if 'powerup_mode' in saved:
            cfg['powerup_mode'] = _safe_choice(
                saved.get('powerup_mode'), cfg['powerup_mode'], EVENTS_POWERUP_MODES)
        elif 'powerups_enabled' in saved:
            cfg['powerups_enabled'] = _as_bool(saved.get('powerups_enabled'), True)
            if not cfg['powerups_enabled']:
                cfg['powerup_mode'] = 'off'
        cfg['powerups_enabled'] = cfg['powerup_mode'] != 'off'
        # Checkpoint repair and the ring format need checkpoints; keep the
        # effective config valid.
        if cfg['repair_mode'] == 'checkpoint' or cfg['race_format'] == 'ring':
            cfg['checkpoints_enabled'] = True
        # A legacy min > max would otherwise block unrelated saves forever.
        if cfg['max_power_hp'] > 0 and cfg['min_power_hp'] > cfg['max_power_hp']:
            warnings.append(
                'Сохранённый минимум мощности был больше максимума — минимум сброшен в 0.')
            cfg['min_power_hp'] = 0
    # Random start is always on: the dashboard has no manual start control and
    # every launch uses the shared 1-4 km random start where the format allows.
    # Keep the key in pool_config.json/settings.txt for old servers and tests.
    cfg['random_start'] = True
    # Library dedupe is always on; the key stays for old servers/tests.
    cfg['tracks_dedupe'] = True
    # settings.txt is the single source of truth for the KE language.  A stale
    # language in pool_config.json must never override the in-game setting.
    cfg['language'] = _events_language_from_settings()
    cfg['_warnings'] = warnings
    if warnings:
        try:
            key = tuple(warnings)
            if _POOL_WARNINGS_LOGGED['key'] != key:
                _POOL_WARNINGS_LOGGED['key'] = key
                app.logger.warning('pool_config sanitised: %s', '; '.join(warnings))
        except Exception:
            pass
    return cfg, mod_vehicles



def load_events_pool_config():
    """Cached pool config + vehicle scan, keyed by the filesystem signature."""
    global _EVENTS_CONFIG_CACHE
    signature = _mod_scan_signature()
    now = time.monotonic()
    cached = _EVENTS_CONFIG_CACHE
    if cached['config'] is not None and cached['signature'] == signature and (now - cached['ts']) < MOD_SCAN_CACHE_TTL:
        return dict(cached['config']), cached['vehicles']
    with _MOD_CACHE_LOCK:
        now = time.monotonic()
        cached = _EVENTS_CONFIG_CACHE
        if cached['config'] is not None and cached['signature'] == signature and (now - cached['ts']) < MOD_SCAN_CACHE_TTL:
            return dict(cached['config']), cached['vehicles']
        mod_vehicles = scan_modded_vehicles()
        cfg, mod_vehicles = _build_events_pool_config(mod_vehicles)
        _EVENTS_CONFIG_CACHE = {
            'signature': signature,
            'ts': now,
            'config': cfg,
            'vehicles': mod_vehicles,
        }
        return dict(cfg), mod_vehicles


EVENTS_SETTINGS_PATH = os.path.join(EVENTS_DIR, 'settings.txt')

# Maps that run in winter mode (snow/ice): KunetskaEvents enables winter tyres
# via winter_tires=1 in settings.txt.  The list and the auto/on/off mode live
# in pool_config.json; the default keeps snowy_mountain as the only snow map.
EVENTS_WINTER_TIRES_MODES = ('auto', 'on', 'off')
EVENTS_WINTER_MAP_PATHS_DEFAULT = ('/levels/snowy_mountain/info.json',)
# Kept for backwards compatibility with code/tests that imported the old set.
EVENTS_WINTER_MAP_PATHS = frozenset(EVENTS_WINTER_MAP_PATHS_DEFAULT)


def _sanitize_winter_tires_mode(value):
    """Winter tyres mode: auto (by map), always on, always off."""
    if isinstance(value, str):
        mode = value.strip().lower()
        if mode in EVENTS_WINTER_TIRES_MODES:
            return mode
    return 'auto'


def _sanitize_tracks_mode(value):
    """Track mode: ``library`` or ``generate``; legacy names map on read."""
    if isinstance(value, str):
        mode = value.strip().lower()
        if mode in EVENTS_TRACKS_MODES:
            return mode
        if mode in EVENTS_TRACKS_LEGACY_MODES:
            return EVENTS_TRACKS_LEGACY_MODES[mode]
    return EVENTS_TRACKS_MODE_DEFAULT


def _sanitize_tracks_max(value):
    """Per-bucket limit: 10..100; old values above 100 clamp to 100."""
    return _safe_int(value, EVENTS_TRACKS_MAX_DEFAULT, *EVENTS_TRACKS_MAX_RANGE)


def _sanitize_tracks_dedupe(value):
    """Deduplication is always enabled; keep the key for compatibility."""
    return True


def _sanitize_winter_maps(value, default=None):
    """Clean a list of BeamNG ``Map`` paths (``/levels/<name>/info.json``).

    Accepts a list/tuple or a string split on newlines, commas and semicolons.
    ``None`` returns the default list; an explicitly empty value returns ``[]``
    so the operator can disable auto winter mode for every map.
    """
    fallback = EVENTS_WINTER_MAP_PATHS_DEFAULT if default is None else default
    if value is None:
        return list(fallback)
    if isinstance(value, str):
        items = re.split(r'[\r\n,;]+', value)
    elif isinstance(value, (list, tuple)):
        items = value
    else:
        return list(fallback)
    out = []
    seen = set()
    for item in items:
        if not isinstance(item, str):
            continue
        path = item.strip()
        if not path or len(path) < 3 or len(path) > 200:
            continue
        if not path.startswith('/'):
            continue
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in path):
            continue
        if '|' in path:
            continue
        key = path.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(path)
    return out


def _events_current_map_path():
    try:
        return str(get_server_config().get('Map', '') or '').strip()
    except Exception:
        return ''


def _events_winter_settings_from_pool_file():
    """Raw winter fields from pool_config.json without a full mod scan."""
    mode = 'auto'
    maps = list(EVENTS_WINTER_MAP_PATHS_DEFAULT)
    try:
        with open(EVENTS_POOL_CFG_PATH, 'r', encoding='utf-8') as handle:
            raw = json.load(handle)
    except Exception:
        raw = None
    if isinstance(raw, dict):
        mode = _sanitize_winter_tires_mode(raw.get('winter_tires_mode'))
        if 'winter_maps' in raw:
            maps = _sanitize_winter_maps(raw.get('winter_maps'))
    return mode, maps


def _events_winter_tires_enabled(cfg=None):
    """Whether winter tyres are active for the current map and config mode."""
    if isinstance(cfg, dict):
        mode = _sanitize_winter_tires_mode(cfg.get('winter_tires_mode'))
        if 'winter_maps' in cfg:
            maps = _sanitize_winter_maps(cfg.get('winter_maps'))
        else:
            maps = list(EVENTS_WINTER_MAP_PATHS_DEFAULT)
    else:
        mode, maps = _events_winter_settings_from_pool_file()
    if mode == 'on':
        return True
    if mode == 'off':
        return False
    map_path = _events_current_map_path().lower()
    if not map_path:
        return False
    return map_path in {str(item).lower() for item in maps}


def _events_map_is_winter(cfg=None):
    return _events_winter_tires_enabled(cfg)


def _events_winter_tires_line(cfg=None):
    return f"winter_tires={'1' if _events_map_is_winter(cfg) else '0'}"


def _sanitize_language(value):
    """Only ru/en are persisted; unknown or missing values mean English."""
    if isinstance(value, str):
        language = value.strip().lower()
        if language in EVENTS_LANGUAGES:
            return language
    return EVENTS_LANGUAGE_DEFAULT


def _read_events_settings_values():
    """Parse settings.txt into a dict without creating or repairing it."""
    values = {}
    try:
        with open(EVENTS_SETTINGS_PATH, 'r', encoding='utf-8') as handle:
            for line in handle:
                line = line.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                key, _, value = line.partition('=')
                values[key.strip()] = value.strip()
    except OSError:
        pass
    return values


def events_language_configured():
    value = _read_events_settings_values().get('language')
    return isinstance(value, str) and value.strip().lower() in EVENTS_LANGUAGES


def _events_language_from_settings():
    """The KE language lives in settings.txt; pool_config.json cannot override it."""
    value = _read_events_settings_values().get('language')
    if isinstance(value, str) and value.strip().lower() in EVENTS_LANGUAGES:
        return value.strip().lower()
    return EVENTS_LANGUAGE_DEFAULT


def _persistable_events_pool_config(cfg):
    """Drop derived keys so pool_config.json stays a pool/rules file only."""
    return {key: value for key, value in cfg.items()
            if key not in ('language', '_warnings')}


def _events_pool_revision(cfg):
    """Stable revision for optimistic concurrency checks on pool saves."""
    persisted = _persistable_events_pool_config(cfg or {})
    payload = json.dumps(persisted, sort_keys=True, ensure_ascii=False,
                         separators=(',', ':'))
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()[:16]


def _events_language_command(cfg, previous_language):
    """Return SET_LANGUAGE only when the effective language actually changed."""
    language = _sanitize_language(cfg.get('language'))
    if language == _sanitize_language(previous_language):
        return None
    return f'SET_LANGUAGE|{language}'


def _sanitize_reset_limit(value):
    """Accept only the supported reset-limit choices; unknown values default to 2."""
    if isinstance(value, bool):
        return 2
    try:
        limit = int(value)
    except (TypeError, ValueError, OverflowError):
        return 2
    if isinstance(value, float) and not value.is_integer():
        return 2
    if isinstance(value, str) and str(limit) != value.strip():
        return 2
    return limit if limit in (0, 1, 2, 3, 5) else 2


def _sanitize_fairness_mode(value, default='penalty'):
    """Fairness mode: off, penalty or disq; unknown values fall back to default."""
    if isinstance(value, str):
        mode = value.strip().lower()
        if mode in EVENTS_FAIRNESS_MODES:
            return mode
    return default


def _sanitize_cut_penalty(value):
    return _safe_int(value, EVENTS_CUT_PENALTY_DEFAULT, *EVENTS_CUT_PENALTY_RANGE)


def _sanitize_cut_limit(value):
    return _safe_int(value, EVENTS_CUT_LIMIT_DEFAULT, *EVENTS_CUT_LIMIT_RANGE)


def _sanitize_drag_penalty(value):
    return _safe_int(value, EVENTS_DRAG_PENALTY_DEFAULT, *EVENTS_DRAG_PENALTY_RANGE)


def _sanitize_drag_limit(value):
    return _safe_int(value, EVENTS_DRAG_LIMIT_DEFAULT, *EVENTS_DRAG_LIMIT_RANGE)


def _sanitize_ring_laps(value):
    return _safe_int(value, EVENTS_RING_LAPS_DEFAULT, *EVENTS_RING_LAPS_RANGE)


def _sanitize_free_mech_repair(value):
    """Boolean toggle with a true default for missing or unknown values."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        if value == 1:
            return True
        if value == 0:
            return False
        return True
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ('1', 'true', 'on', 'yes'):
            return True
        if text in ('0', 'false', 'off', 'no'):
            return False
    return True


def _sanitize_auto_dnf_delay(value):
    """Auto-DNF delay choices: 0/5/10/15 seconds or off; unknown -> 10."""
    if isinstance(value, bool):
        return EVENTS_AUTO_DNF_DELAY_DEFAULT
    if isinstance(value, int):
        value = str(value)
    elif isinstance(value, float):
        if not value.is_integer():
            return EVENTS_AUTO_DNF_DELAY_DEFAULT
        value = str(int(value))
    if isinstance(value, str):
        text = value.strip().lower()
        if text in EVENTS_AUTO_DNF_DELAYS:
            return text
    return EVENTS_AUTO_DNF_DELAY_DEFAULT


def write_events_settings_file(cfg):
    # repair_mode is authoritative; allow_repair is derived from it here too so
    # settings.txt can never disagree with pool_config.json.
    repair_mode = _safe_choice(cfg.get('repair_mode'), 'disq', EVENTS_REPAIR_MODES)
    race_format = _safe_choice(cfg.get('race_format'), 'sprint', EVENTS_RACE_FORMATS)
    allow_repair = repair_mode == 'allow'
    countdown = _safe_int(cfg.get('countdown_sec'), 10, 3, 30)
    finish_timeout = _safe_int(cfg.get('finish_timeout_sec'), 45, 30, 120)
    radius = _safe_int(cfg.get('finish_radius'), 15, 5, 150)
    checkpoints_enabled = (_as_bool(cfg.get('checkpoints_enabled'), False)
                           or repair_mode == 'checkpoint' or race_format == 'ring')
    lines = [
        f"allow_repair={'1' if allow_repair else '0'}",
        f"repair_mode={repair_mode}",
        f"race_format={race_format}",
        f"ring_laps={_sanitize_ring_laps(cfg.get('ring_laps'))}",
        f"reset_limit={_sanitize_reset_limit(cfg.get('reset_limit', 2))}",
        f"dnf_broken={'1' if _as_bool(cfg.get('dnf_broken'), True) else '0'}",
        f"free_mech_repair={'1' if _sanitize_free_mech_repair(cfg.get('free_mech_repair')) else '0'}",
        f"auto_dnf_delay={_sanitize_auto_dnf_delay(cfg.get('auto_dnf_delay'))}",
        f"checkpoints_enabled={'1' if checkpoints_enabled else '0'}",
        f"ready_check_enabled={'1' if _as_bool(cfg.get('ready_check_enabled'), False) else '0'}",
        f"balance_enabled={'1' if _as_bool(cfg.get('balance_enabled'), True) else '0'}",
        f"sabotage_target={_sanitize_sabotage_target(cfg.get('sabotage_target'))}",
        "random_start=1",
        f"bomzh_filter={'1' if _as_bool(cfg.get('bomzh_filter'), True) else '0'}",
        f"collision_mode={_safe_choice(cfg.get('collision_mode'), 'off', EVENTS_COLLISION_MODES)}",
        f"collision_both={'1' if _as_bool(cfg.get('collision_both'), True) else '0'}",
        f"cut_mode={_sanitize_fairness_mode(cfg.get('cut_mode'))}",
        f"cut_penalty_sec={_sanitize_cut_penalty(cfg.get('cut_penalty_sec'))}",
        f"cut_limit={_sanitize_cut_limit(cfg.get('cut_limit'))}",
        f"drag_mode={_sanitize_fairness_mode(cfg.get('drag_mode'))}",
        f"drag_penalty_sec={_sanitize_drag_penalty(cfg.get('drag_penalty_sec'))}",
        f"drag_limit={_sanitize_drag_limit(cfg.get('drag_limit'))}",
        f"countdown_sec={countdown}",
        f"finish_timeout={finish_timeout}",
        f"powerup_mode={_safe_choice(cfg.get('powerup_mode'), 'arcade', EVENTS_POWERUP_MODES)}",
        f"finish_radius={radius}",
        f"language={_sanitize_language(cfg.get('language'))}",
        _events_winter_tires_line(cfg),
        f"tracks_mode={_sanitize_tracks_mode(cfg.get('tracks_mode'))}",
        f"tracks_max={_sanitize_tracks_max(cfg.get('tracks_max'))}",
        f"tracks_dedupe={'1' if _sanitize_tracks_dedupe(cfg.get('tracks_dedupe')) else '0'}",
    ]
    _atomic_write_text(EVENTS_SETTINGS_PATH, '\n'.join(lines) + '\n')


def _update_events_settings_file_key(key, value):
    """Replace one key in an existing settings.txt without touching the rest."""
    try:
        with open(EVENTS_SETTINGS_PATH, 'r', encoding='utf-8') as handle:
            lines = handle.read().splitlines()
    except OSError:
        return False
    out = []
    found = False
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith('#') and '=' in stripped:
            line_key, _, _rest = stripped.partition('=')
            if line_key.strip() == key:
                if not found:
                    out.append(f'{key}={value}')
                    found = True
                continue
        out.append(line)
    if not found:
        out.append(f'{key}={value}')
    try:
        _atomic_write_text(EVENTS_SETTINGS_PATH, '\n'.join(out) + '\n')
    except OSError:
        return False
    return True


# ----------------- TRACK LIBRARY (CACHE OF GENERATED TRACKS) ----------------- #
_TRACK_DB_LOCK = threading.RLock()
_TRACK_PUBLISH_LOCK = threading.RLock()
_TRACK_PUBLISH_SIGNATURE = None
_TRACK_MAP_ID_CACHE = {}
_TRACK_MAP_ID_LOCK = threading.Lock()
_TRACK_WATCH_ENABLED = True


def _track_db_path():
    try:
        return _p0_backend_module.database_path()
    except Exception:
        dashboard_dir = os.path.dirname(os.path.abspath(__file__))
        return os.environ.get('KUNETSKA_DB_PATH',
                              os.path.join(dashboard_dir, 'data', 'kunetska.db'))


def _track_runtime_dir():
    if EVENTS_RUNTIME_DIR:
        return EVENTS_RUNTIME_DIR
    path = os.path.join(tempfile.gettempdir(), 'kunetska_events_runtime')
    try:
        os.makedirs(path, mode=0o700, exist_ok=True)
    except OSError:
        pass
    return path


def _track_settings():
    """Track settings from pool_config.json without a full vehicle scan."""
    mode = EVENTS_TRACKS_MODE_DEFAULT
    max_tracks = EVENTS_TRACKS_MAX_DEFAULT
    dedupe = EVENTS_TRACKS_DEDUPE_DEFAULT
    try:
        with open(EVENTS_POOL_CFG_PATH, 'r', encoding='utf-8') as handle:
            raw = json.load(handle)
    except Exception:
        raw = None
    if isinstance(raw, dict):
        if 'tracks_mode' in raw:
            mode = _sanitize_tracks_mode(raw.get('tracks_mode'))
        if 'tracks_max' in raw:
            max_tracks = _sanitize_tracks_max(raw.get('tracks_max'))
        if 'tracks_dedupe' in raw:
            dedupe = _sanitize_tracks_dedupe(raw.get('tracks_dedupe'))
    return {'tracks_mode': mode, 'tracks_max': max_tracks,
            'tracks_dedupe': dedupe}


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


def _track_map_sig():
    """Fingerprint of active client mods (name, size, mtime)."""
    entries = []
    try:
        names = sorted(os.listdir(MODS_DIR))
    except OSError:
        names = []
    for name in names:
        if not name.lower().endswith('.zip'):
            continue
        path = os.path.join(MODS_DIR, name)
        try:
            st = os.stat(path)
        except OSError:
            continue
        mtime_ns = getattr(st, 'st_mtime_ns', int(st.st_mtime * 1000000000))
        entries.append('%s:%d:%d' % (name, st.st_size, mtime_ns))
    if not entries:
        entries = ['<none>']
    return hashlib.sha256(
        ('ke-mods-v1\0' + '\n'.join(entries)).encode('utf-8')).hexdigest()[:16]


def _track_map_fp(map_path, mod_maps=None):
    map_path = str(map_path or '').strip()
    if not map_path:
        return ''
    stock_paths = {item.get('path') for item in STOCK_MAPS}
    if map_path in stock_paths:
        source = 'stock\0'
    else:
        zip_name = ''
        candidates = mod_maps
        if candidates is None:
            try:
                candidates = scan_mod_maps()
            except Exception:
                candidates = []
        for entry in candidates or []:
            if not isinstance(entry, dict) or entry.get('path') != map_path:
                continue
            zip_name = entry.get('mod_file') or ''
            break
        if zip_name:
            digest = _track_file_sha256(os.path.join(MODS_DIR, zip_name))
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
            return _map_option_field(item.get('name') or map_path)
    for item in STOCK_MAPS:
        if item.get('path') == map_path:
            return _map_option_field(item.get('name') or map_path)
    if map_path.endswith('/info.json') and map_path.count('/') >= 2:
        fallback = map_path.rsplit('/', 2)[-2]
    else:
        fallback = os.path.basename(map_path)
    return _map_option_field(fallback or map_path)


def _track_current_map_context(map_path=None, map_name=None, mod_maps=None,
                               options=None):
    if map_path is None:
        map_path = _events_current_map_path()
    map_path = str(map_path or '').strip()
    name = map_name if map_name is not None else _track_map_name(map_path, options)
    map_fp = _track_map_fp(map_path, mod_maps) if map_path else ''
    return {
        'map_path': map_path,
        'map_fp': map_fp,
        'map_sig': _track_map_sig(),
        'algo': track_library.TRACK_ALGO_VERSION,
        'name': name,
    }


def _track_publish_context(force=False, context=None, runtime_dir=None,
                           db_path=None, settings=None):
    """Publish current_map.txt and rebuild the runtime track projection."""
    runtime = runtime_dir or _track_runtime_dir()
    ctx = context or _track_current_map_context()
    if not (ctx.get('map_path') or '').strip():
        ctx = {'map_path': '', 'map_fp': '', 'map_sig': '', 'algo': '',
               'name': ''}
    global _TRACK_PUBLISH_SIGNATURE
    with _TRACK_PUBLISH_LOCK:
        try:
            cfg = settings if isinstance(settings, dict) else _track_settings()
            tracks_max = _sanitize_tracks_max(
                cfg.get('tracks_max', EVENTS_TRACKS_MAX_DEFAULT))
            tracks_mode = _sanitize_tracks_mode(
                cfg.get('tracks_mode', EVENTS_TRACKS_MODE_DEFAULT))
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
                if os.path.isfile(current_map_file) and os.path.isfile(index_file):
                    return False
            algo = ctx.get('algo') or ''
            track_library.write_current_map(
                runtime, ctx.get('map_path') or '', ctx.get('map_fp') or '',
                ctx.get('map_sig') or '', algo, ctx.get('name') or '')
            track_library.build_runtime_projection(
                db_path or _track_db_path(), runtime,
                map_path=ctx.get('map_path') or '',
                map_fp=ctx.get('map_fp') or '',
                map_sig=ctx.get('map_sig') or '',
                algo=algo,
                tracks_max=tracks_max,
                tracks_mode=tracks_mode)
            _TRACK_PUBLISH_SIGNATURE = signature
            return True
        except Exception:
            try:
                app.logger.warning('track runtime projection failed', exc_info=True)
            except Exception:
                pass
            return False


def _track_publish_for_map_options(current_path, current_name, options=None,
                                   mod_maps=None):
    if not current_path:
        return _track_publish_context(
            context={'map_path': '', 'map_fp': '', 'map_sig': _track_map_sig(),
                     'algo': track_library.TRACK_ALGO_VERSION, 'name': ''})
    context = _track_current_map_context(
        map_path=current_path, map_name=current_name or '',
        mod_maps=mod_maps, options=options)
    return _track_publish_context(context=context)


def _track_watch_tick(runtime_dir=None, db_path=None):
    """Ingest pending/used files and refresh the projection if the map moved."""
    runtime = runtime_dir or _track_runtime_dir()
    db_path = db_path or _track_db_path()
    cfg = _track_settings()
    summary = track_library.ingest_pending_tracks(
        db_path, runtime, dedupe=True,
        mode=cfg.get('tracks_mode', EVENTS_TRACKS_MODE_DEFAULT))
    used = track_library.consume_track_used(db_path, runtime)
    summary['used'] = used
    published = False
    if summary.get('added') or summary.get('duplicates') or used:
        published = _track_publish_context(
            force=True, runtime_dir=runtime, db_path=db_path, settings=cfg)
    if _track_publish_context(runtime_dir=runtime, db_path=db_path, settings=cfg):
        published = True
    summary['published'] = published
    return summary


def _sync_events_winter_settings():
    """Refresh winter_tires in settings.txt after the active map changed.

    When pool_config.json exists, rewrite settings.txt from it (same path as a
    pool save, so every key stays consistent).  Otherwise patch only the
    winter_tires line of an existing settings.txt; a server without any KE
    files is left untouched.  No runtime command is queued: the running server
    still has the old map loaded, and the mod reads settings.txt on restart or
    on the next race preparation anyway.
    """
    synced = False
    if os.path.isfile(EVENTS_POOL_CFG_PATH):
        try:
            cfg, _vehicles = load_events_pool_config()
            if isinstance(cfg, dict):
                write_events_settings_file(cfg)
                synced = True
        except Exception:
            app.logger.exception('winter settings sync via pool config failed')
    if not synced:
        active = _events_winter_tires_enabled()
        if os.path.isfile(EVENTS_SETTINGS_PATH):
            synced = _update_events_settings_file_key(
                'winter_tires', '1' if active else '0')
    return synced

def _sanitize_fun_config(data):
    if not isinstance(data, dict):
        data = {}

    def _int(name, default, lo, hi):
        try:
            value = int(data.get(name, default))
        except (TypeError, ValueError, OverflowError):
            value = default
        return max(lo, min(hi, value))

    pool = data.get('pool', 'fun')
    if pool not in ('fun', 'arcade', 'mixed', 'hardcore'):
        pool = 'fun'
    return {
        'enabled': _as_bool(data.get('enabled'), False),
        'count': _int('count', 12, 1, 40),
        'radius': _int('radius', 1000, 100, 5000),
        'respawn': _int('respawn', 25, 5, 300),
        'interval': _int('interval', 30, 5, 300),
        'pool': pool,
    }


def load_fun_config():
    cfg = dict(FUN_DEFAULTS)
    try:
        if os.path.exists(FUN_CONFIG_PATH):
            with open(FUN_CONFIG_PATH, 'r', encoding='utf-8') as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                cfg.update(raw)
    except Exception:
        pass
    return _sanitize_fun_config(cfg)


def write_fun_settings_file(cfg):
    lines = [
        f"froam_enabled={'1' if cfg.get('enabled') else '0'}",
        f"froam_count={cfg.get('count', 12)}",
        f"froam_radius={cfg.get('radius', 1000)}",
        f"froam_respawn={cfg.get('respawn', 25)}",
        f"froam_interval={cfg.get('interval', 30)}",
        f"froam_pool={cfg.get('pool', 'fun')}",
    ]
    _atomic_write_text(FUN_SETTINGS_PATH, '\n'.join(lines) + '\n')


def _read_fun_state():
    if not os.path.exists(FUN_STATE_PATH):
        return {}
    try:
        with open(FUN_STATE_PATH, 'r', encoding='utf-8') as f:
            state = json.load(f)
        return state if isinstance(state, dict) else {}
    except Exception:
        return {}


def _fun_spectators(fun_state):
    """Optional spectator count published by newer KunetskaEvents builds.

    Current servers do not write it yet, so a missing/invalid value degrades
    to 0 instead of breaking the free-roam panel.
    """
    if not isinstance(fun_state, dict):
        return 0
    for key in ('spectators', 'spectator_count'):
        value = fun_state.get(key)
        if isinstance(value, bool):
            continue
        try:
            count = int(value)
        except (TypeError, ValueError, OverflowError):
            continue
        if 0 <= count <= 9999:
            return count
    return 0


def _pool_class_mask(cfg):
    raw = cfg.get('vehicle_classes')
    if raw is None:
        return set(EVENTS_CLASS_KEYS)
    return {c for c in _sanitize_vehicle_classes(raw)}


def _pool_power_limit(cfg):
    return _sanitize_power_limit(cfg.get('max_power_hp', 0))


def _pool_min_power_limit(cfg):
    return _sanitize_power_limit(cfg.get('min_power_hp', 0))


def _pool_transmission_mask(cfg):
    raw = cfg.get('transmissions')
    if raw is None:
        return set(EVENTS_TRANSMISSION_KEYS)
    return set(_sanitize_transmissions(raw))


def _transmission_filter_active(cfg):
    return _pool_transmission_mask(cfg) != set(EVENTS_TRANSMISSION_KEYS)


def _filter_configs_by_power(configs, config_power, min_limit, max_limit):
    """Drop configs outside the hp window.

    Unknown power is acceptable for a maximum-only filter (we cannot prove the
    car is too strong), but it cannot satisfy a minimum: a car with unknown hp
    may be far below the requested floor, so it is excluded when min is set.
    """
    kept = []
    skipped = 0
    unknown = 0
    unknown_skipped = 0
    power_map = config_power if isinstance(config_power, dict) else {}
    for config_name in configs:
        hp = power_map.get(config_name)
        if hp is None:
            if min_limit:
                unknown_skipped += 1
            else:
                kept.append(config_name)
                unknown += 1
        elif ((max_limit and float(hp) > float(max_limit))
              or (min_limit and float(hp) < float(min_limit))):
            skipped += 1
        else:
            kept.append(config_name)
    return kept, skipped, unknown, unknown_skipped


def _filter_configs_by_transmission(configs, transmission_map, allowed):
    """Drop configs whose known transmission type is disabled.

    Unknown transmissions (or a model with no data at all) are kept: we cannot
    prove they are excluded, and silently removing a whole car would be worse.
    """
    kept = []
    skipped = 0
    unknown = 0
    allowed = set(allowed or ())
    mapping = transmission_map if isinstance(transmission_map, dict) else {}
    for config_name in configs:
        transmission = _normalize_transmission(mapping.get(config_name))
        if transmission is None:
            kept.append(config_name)
            unknown += 1
        elif transmission in allowed:
            kept.append(config_name)
        else:
            skipped += 1
    return kept, skipped, unknown


_POOL_MODEL_RE = re.compile(r'[A-Za-z0-9_.\-]+')


def _pool_model(value):
    """Only plain BeamNG model keys may become active_pool.txt line prefixes."""
    text = str(value or '').strip()
    return text if text and _POOL_MODEL_RE.fullmatch(text) else None


def _pool_text(value, limit=160):
    """Flatten a display name/config for the pipe-delimited active_pool.txt."""
    text = re.sub(r'[\r\n|,]+', ' ', str(value if value is not None else ''))
    text = re.sub(r'\s{2,}', ' ', text).strip()
    return text[:limit]


def build_active_pool_entries(cfg, mod_vehicles):
    """Build active_pool.txt lines plus filter statistics (no file write)."""
    enabled_v = set(cfg.get('enabled_vanilla', []))
    enabled_m = set(cfg.get('enabled_mods', []))
    allowed_classes = _pool_class_mask(cfg)
    power_limit = _pool_power_limit(cfg)
    min_power_limit = _pool_min_power_limit(cfg)
    allowed_transmissions = _pool_transmission_mask(cfg)
    transmission_filter_active = allowed_transmissions != set(EVENTS_TRANSMISSION_KEYS)
    lines = ['# model|display_name|comma_separated_configs']
    stats = {
        'active_count': 0,
        'active_vanilla': 0,
        'active_mods': 0,
        'skipped_classes': 0,
        'skipped_vehicles_power': 0,
        'filtered_configs': 0,
        'unknown_power_configs': 0,
        'unknown_power_skipped': 0,
        'skipped_vehicles_transmission': 0,
        'skipped_transmission_configs': 0,
        'unknown_transmission_configs': 0,
        'skipped_invalid_lines': 0,
        'power_limit_hp': power_limit,
        'min_power_hp': min_power_limit,
    }
    vanilla_power = _load_vanilla_power_ps()
    vanilla_transmission = _load_vanilla_transmission()
    overlay = _vanilla_config_overlay()
    for vc in ROULETTE_VANILLA_CARS:
        model = _pool_model(vc.get('model'))
        if not model:
            stats['skipped_invalid_lines'] += 1
            continue
        if model not in enabled_v:
            continue
        if vc.get('vehicle_class', 'other') not in allowed_classes:
            stats['skipped_classes'] += 1
            continue
        configs = []
        ps_map = vanilla_power.get(vc['model']) or {}
        hp_map = {}
        for cfg_name, ps in ps_map.items():
            hp = _ps_to_hp(ps)
            if hp:
                hp_map[cfg_name] = hp
        overlay_cfgs = (overlay.get(model.lower()) or {}).get('configs') or {}
        config_names = set(hp_map)
        power_map = dict(hp_map)
        for cfg_name, cfg_data in overlay_cfgs.items():
            if not cfg_name:
                continue
            config_names.add(cfg_name)
            hp = cfg_data.get('power_hp') if isinstance(cfg_data, dict) else None
            if hp:
                # A mod config overrides the stock .pc of the same name.
                power_map[cfg_name] = hp
            elif cfg_name not in power_map:
                power_map[cfg_name] = None
        if not any(power_map.values()) and min_power_limit > 0:
            # No power data: a minimum cannot be verified, so exclude it.
            stats['skipped_vehicles_power'] += 1
            stats['unknown_power_skipped'] += 1
            continue
        if config_names:
            if power_limit > 0 or min_power_limit > 0:
                kept, skipped, unknown, unknown_skipped = _filter_configs_by_power(
                    sorted(config_names), power_map, min_power_limit, power_limit)
                stats['filtered_configs'] += skipped
                stats['unknown_power_configs'] += unknown
                stats['unknown_power_skipped'] += unknown_skipped
                if not kept:
                    stats['skipped_vehicles_power'] += 1
                    continue
                configs = kept
            else:
                # Pin the exact configs server-side so every client spawns the
                # same variant instead of each rolling its own __random__.
                configs = sorted(config_names)
        if transmission_filter_active and configs:
            trans_map = dict(vanilla_transmission.get(model) or {})
            for cfg_name, cfg_data in overlay_cfgs.items():
                transmission = cfg_data.get('transmission') if isinstance(cfg_data, dict) else None
                if transmission:
                    trans_map[cfg_name] = transmission
            kept, skipped, unknown = _filter_configs_by_transmission(
                configs, trans_map, allowed_transmissions)
            stats['skipped_transmission_configs'] += skipped
            stats['unknown_transmission_configs'] += unknown
            if not kept:
                stats['skipped_vehicles_transmission'] += 1
                continue
            configs = kept
        safe_name = _pool_text(vc.get('name') or model)
        cfgs = ','.join(filter(None, (_pool_text(c, 200) for c in configs)))
        lines.append(f"{model}|{safe_name}|{cfgs}")
        stats['active_count'] += 1
        stats['active_vanilla'] += 1
    for mv in mod_vehicles:
        if mv['id'] not in enabled_m:
            continue
        model = _pool_model(mv.get('model'))
        if not model:
            stats['skipped_invalid_lines'] += 1
            continue
        if mv.get('vehicle_class', 'other') not in allowed_classes:
            stats['skipped_classes'] += 1
            continue
        configs = [str(c) for c in mv.get('configs', [])]
        if (power_limit > 0 or min_power_limit > 0) and configs:
            kept, skipped, unknown, unknown_skipped = _filter_configs_by_power(
                configs, mv.get('config_power'), min_power_limit, power_limit)
            stats['filtered_configs'] += skipped
            stats['unknown_power_configs'] += unknown
            stats['unknown_power_skipped'] += unknown_skipped
            if not kept:
                # Every known config is outside the window; skipping the
                # vehicle is safer than letting the plugin pick at random.
                stats['skipped_vehicles_power'] += 1
                continue
            configs = kept
        elif (power_limit > 0 or min_power_limit > 0) and not configs:
            power_hp = mv.get('power_hp')
            if power_hp is None and min_power_limit > 0:
                stats['skipped_vehicles_power'] += 1
                stats['unknown_power_skipped'] += 1
                continue
            if power_hp is not None and (
                    (power_limit > 0 and int(power_hp) > power_limit)
                    or (min_power_limit > 0 and int(power_hp) < min_power_limit)):
                stats['skipped_vehicles_power'] += 1
                continue
        if transmission_filter_active and configs:
            # Mods only participate when they ship real per-config data; the
            # scanner currently does not extract it, so they stay unknown.
            raw_transmission = mv.get('config_transmission')
            if not isinstance(raw_transmission, dict):
                raw_transmission = mv.get('transmission')
            if isinstance(raw_transmission, str):
                normalized = _normalize_transmission(raw_transmission)
                raw_transmission = (
                    {config_name: normalized for config_name in configs}
                    if normalized else {}
                )
            elif not isinstance(raw_transmission, dict):
                raw_transmission = {}
            kept, skipped, unknown = _filter_configs_by_transmission(
                configs, raw_transmission, allowed_transmissions)
            stats['skipped_transmission_configs'] += skipped
            stats['unknown_transmission_configs'] += unknown
            if not kept:
                stats['skipped_vehicles_transmission'] += 1
                continue
            configs = kept
        safe_name = _pool_text(mv.get('name') or model)
        cfgs = ','.join(filter(None, (_pool_text(c, 200) for c in configs)))
        lines.append(f"{model}|{safe_name}|{cfgs}")
        stats['active_count'] += 1
        stats['active_mods'] += 1
    return lines, stats


def write_active_pool_lines(lines):
    _atomic_write_text(EVENTS_ACTIVE_POOL_PATH, '\n'.join(lines) + '\n')


def write_active_pool_file(cfg, mod_vehicles):
    lines, stats = build_active_pool_entries(cfg, mod_vehicles)
    write_active_pool_lines(lines)
    write_events_settings_file(cfg)
    write_vehicle_classes()
    return stats

_EVENTS_CMD_LOCK = threading.Lock()
_EVENTS_CMD_MAX_LEN = 300


def _events_cmd_line(line):
    """One safe command line; control chars can never split into two commands."""
    if not isinstance(line, str):
        return None
    text = re.sub(r'[\x00-\x1f\x7f]+', ' ', line).strip()
    if not text or len(text) > _EVENTS_CMD_MAX_LEN:
        return None
    return text


def send_events_cmd(line):
    """Append a command for KunetskaEvents and force it to disk.

    The lock serialises dashboard writers; flush and fsync make each append
    durable before the HTTP request returns.
    """
    text = _events_cmd_line(line)
    if text is None:
        return False
    with _EVENTS_CMD_LOCK:
        directory = os.path.dirname(EVENTS_CMD_PATH)
        if directory:
            os.makedirs(directory, exist_ok=True)
        with open(EVENTS_CMD_PATH, 'a', encoding='utf-8') as f:
            f.write(text + '\n')
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
    return True

def _fresh_online_ids():
    """Set of online player ids, or None when the players file is stale."""
    players, _updated, fresh = _read_players_file()
    if not fresh:
        return None
    return {str(p['id']) for p in players}


def _fresh_online_count():
    """Online player count from a fresh players snapshot, or None when stale."""
    ids = _fresh_online_ids()
    return None if ids is None else len(ids)


def clear_events_finish():
    """Forget the saved race finish and tell the running plugin too.

    Called when the map changes: the point was picked on the previous map, so
    its height is wrong on the new one and the finish becomes unreachable.
    Deleting the file also covers a plugin that is down for the restart.
    """
    path = os.path.join(SERVER_MODS_DIR, 'KunetskaEvents', 'finish_point.txt')
    removed = False
    try:
        os.remove(path)
        removed = True
    except FileNotFoundError:
        removed = True
    except OSError:
        app.logger.warning('could not remove %s', path)
    sent = send_events_cmd('CLEAR_FINISH')
    return removed or sent


def queue_race_selection(data):
    """Send the dashboard's participant list before a race start command.

    ``'*'`` is the explicit all-players marker.  An empty list means "clear the
    selection" (the plugin then races everyone), so callers must not send one
    unless that is intended.  A non-empty list that matches no fresh online
    player is rejected instead of silently falling back to everyone.
    """
    ids = data.get('player_ids') if isinstance(data, dict) else None
    if ids == '*':
        send_events_cmd('SET_RACE_SELECTION|*')
        return None
    if not isinstance(ids, list):
        # No selection supplied (older UI): clear any previous selection.
        send_events_cmd('SET_RACE_SELECTION|')
        return None
    clean = []
    for value in ids:
        try:
            pid = int(value)
        except (TypeError, ValueError, OverflowError):
            continue
        if pid >= 0:
            clean.append(str(pid))
    online = _fresh_online_ids()
    if clean and online is not None and not (set(clean) & online):
        return ('Выбранные участники не в сети. Обнови список игроков '
                'или запусти заезд для всех.')
    send_events_cmd('SET_RACE_SELECTION|' + ','.join(clean))
    return None

@app.route('/api/events/status')
def api_events_status():
    state = {'phase': 'idle', 'mode': 'race', 'car_name': '', 'participants': [], 'finish_order': [], 'finish': None}
    if os.path.exists(EVENTS_STATE_PATH):
        try:
            with open(EVENTS_STATE_PATH, 'r', encoding='utf-8') as f:
                state = json.load(f)
        except Exception:
            pass
    cfg = {}
    mod_vehicles = []
    try:
        cfg, mod_vehicles = load_events_pool_config()
    except Exception:
        cfg = {}
        mod_vehicles = []
    if not isinstance(cfg, dict):
        cfg = {}

    online = False
    try:
        online = bool(get_server_process().get('running'))
    except Exception:
        online = False

    players, players_source = _player_count()

    pool_count = 0
    try:
        _lines, pool_stats = build_active_pool_entries(cfg, mod_vehicles)
        pool_count = int(pool_stats.get('active_count') or 0)
    except Exception:
        for key in ('enabled_vanilla', 'enabled_mods'):
            value = cfg.get(key)
            if isinstance(value, (list, tuple, set, dict)):
                pool_count += len(value)

    return jsonify({
        'state': state,
        'config': cfg,
        'warnings': cfg.get('_warnings', []) if isinstance(cfg, dict) else [],
        'online': online,
        'players': players,
        'players_source': players_source,
        'server_time': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'pool_count': pool_count,
    })


@app.route('/api/mods/updates')
def api_mods_updates():
    if not role_allows('operator'):
        return jsonify({'success': False, 'error': 'Operator or admin role required'}), 403
    return jsonify(mod_versions.check_updates(
        mod_versions.bundle_version(SERVER_MODS_DIR),
        os.path.join(_DASHBOARD_DIR, 'data', 'mod_updates.json'),
        refresh=request.args.get('refresh') == '1', proxy=notifier.proxy()))

@app.route('/api/events/players')
def api_events_players():
    players, updated, fresh = _read_players_file()
    players.sort(key=lambda p: p['name'].lower())
    return jsonify({'players': players, 'updated': updated, 'fresh': fresh})

def _vanilla_pool_item(car, vanilla_power, vanilla_transmission, overlay, enabled):
    """One stock-vehicle row for GET /api/events/pool, with overlay configs merged.

    Config pack data must be visible here too: otherwise the panel shows the
    stock config count and power range while active_pool.txt already contains
    the mod configs.  The merge mirrors build_active_pool_entries: overlay
    configs extend the stock list, and mod power/transmission replace the
    stock value for the same config name.
    """
    model = car['model']
    ps_map = vanilla_power.get(model) or {}
    trans_map = vanilla_transmission.get(model) or {}
    overlay_cfgs = ((overlay or {}).get(model.lower()) or {}).get('configs') or {}
    hp_map = {}
    for cfg_name, ps in ps_map.items():
        hp = _ps_to_hp(ps)
        if hp:
            hp_map[cfg_name] = hp
    config_names = set(ps_map)
    transmissions = dict(trans_map)
    for cfg_name, cfg_data in overlay_cfgs.items():
        if not cfg_name:
            continue
        config_names.add(cfg_name)
        if not isinstance(cfg_data, dict):
            continue
        hp = cfg_data.get('power_hp')
        if hp:
            hp_map[cfg_name] = hp
        transmission = cfg_data.get('transmission')
        if transmission:
            transmissions[cfg_name] = transmission
    hp_values = list(hp_map.values())
    return {
        **car,
        'class_label': _vehicle_class_label(car.get('vehicle_class', 'other')),
        'power_hp': round(max(hp_values)) if hp_values else None,
        'power_min_hp': round(min(hp_values)) if hp_values else None,
        'config_count': len(config_names),
        'power_source': 'info_config' if hp_values else None,
        'has_power_data': bool(hp_values),
        'has_transmission_data': bool(transmissions),
        'enabled': enabled,
    }


@app.route('/api/events/pool', methods=['GET', 'POST'])
def api_events_pool():
    if request.method == 'GET':
        cfg, mod_vehicles = load_events_pool_config()
        try:
            write_vehicle_classes()
        except Exception:
            app.logger.warning('vehicle classes refresh failed', exc_info=True)
        # Read-only: report a missing/stale active_pool.txt instead of writing.
        try:
            _pool_lines, pool_stats = build_active_pool_entries(cfg, mod_vehicles)
        except Exception:
            # A corrupt legacy config/data file must not take the whole page
            # down; the UI falls back to the selected-vehicle counters.
            app.logger.exception('failed to build pool stats for GET')
            pool_stats = {}
        active_pool_exists = os.path.isfile(EVENTS_ACTIVE_POOL_PATH)
        active_pool_count = None
        pool_stale = True
        if active_pool_exists:
            try:
                with open(EVENTS_ACTIVE_POOL_PATH, 'r', encoding='utf-8') as f:
                    active_pool_count = sum(
                        1 for line in f
                        if line.strip() and not line.lstrip().startswith('#'))
                pool_mtime = os.stat(EVENTS_ACTIVE_POOL_PATH).st_mtime_ns
                try:
                    cfg_mtime = os.stat(EVENTS_POOL_CFG_PATH).st_mtime_ns
                except OSError:
                    cfg_mtime = 0
                pool_stale = (
                    active_pool_count != int(pool_stats.get('active_count') or 0)
                    or pool_mtime < cfg_mtime)
            except Exception:
                active_pool_count = None
                pool_stale = True
        enabled_v = set(cfg.get('enabled_vanilla') or [])
        enabled_m = set(cfg.get('enabled_mods') or [])
        vanilla_power = _load_vanilla_power_ps()
        vanilla_transmission = _load_vanilla_transmission()
        overlay = _vanilla_config_overlay()
        vanilla_list = []
        missing_power = []
        missing_transmission = []
        for c in ROULETTE_VANILLA_CARS:
            item = _vanilla_pool_item(
                c, vanilla_power, vanilla_transmission, overlay,
                c['model'] in enabled_v)
            if not item['has_power_data']:
                missing_power.append(c['model'])
            if not item['has_transmission_data']:
                missing_transmission.append(c['model'])
            vanilla_list.append(item)
        mod_list = [
            {**{k: v for k, v in m.items() if k != 'config_power'},
             'enabled': m['id'] in enabled_m}
            for m in mod_vehicles
        ]
        power_limit = _pool_power_limit(cfg)
        min_power_limit = _pool_min_power_limit(cfg)
        if power_limit > 0 or min_power_limit > 0:
            if min_power_limit and power_limit:
                window = f'от {min_power_limit} до {power_limit}'
            elif min_power_limit:
                window = f'от {min_power_limit}'
            else:
                window = f'до {power_limit}'
            if min_power_limit:
                unknown_note = ('Машины без данных о мощности исключены: минимум '
                                'нельзя подтвердить.')
            else:
                unknown_note = 'Конфиги без данных о мощности сохраняются.'
            power_note = (
                f'Фильтр мощности {window} л.с. использует данные BeamNG из '
                'info_<config>.json (Power в PS → л.с.): точные значения для '
                'стоковых машин и для модов, которые поставляют info-файлы. '
                + unknown_note
            )
        else:
            power_note = 'Фильтр мощности выключен — в пул попадают все выбранные машины.'
        allowed_transmissions = _pool_transmission_mask(cfg)
        if allowed_transmissions != set(EVENTS_TRANSMISSION_KEYS):
            enabled_labels = [label for key, label in EVENTS_TRANSMISSIONS
                              if key in allowed_transmissions]
            transmission_note = (
                'Фильтр по коробке передач: '
                + (', '.join(enabled_labels) if enabled_labels else 'ничего не выбрано')
                + '. Моды без данных о коробке передач не фильтруются.'
            )
        else:
            transmission_note = ('Фильтр по коробке передач выключен — '
                                 'в пул попадают все выбранные машины.')
        data_warnings = []
        if not vanilla_power:
            data_warnings.append(
                'vanilla_power_ps.json не найден — фильтр мощности не сможет '
                'отфильтровать стоковые машины. Переустановите панель.')
        if not vanilla_transmission:
            data_warnings.append(
                'vanilla_transmission.json не найден — фильтр по коробке передач '
                'не сможет отфильтровать стоковые машины. Переустановите панель.')
        enabled_missing_power = [m for m in missing_power if m in enabled_v]
        enabled_missing_trans = [m for m in missing_transmission if m in enabled_v]
        power_filter_active = power_limit > 0 or min_power_limit > 0
        transmission_filter_active = allowed_transmissions != set(EVENTS_TRANSMISSION_KEYS)
        no_data_models = sorted(set(enabled_missing_power) & set(enabled_missing_trans))
        if power_filter_active and enabled_missing_power:
            data_warnings.append(
                'Нет данных о мощности (конфиги не фильтруются): '
                + ', '.join(enabled_missing_power[:10])
                + (' и др.' if len(enabled_missing_power) > 10 else '') + '.')
        if transmission_filter_active and enabled_missing_trans:
            data_warnings.append(
                'Нет данных о коробке передач (конфиги не фильтруются): '
                + ', '.join(enabled_missing_trans[:10])
                + (' и др.' if len(enabled_missing_trans) > 10 else '') + '.')
        # large_roller has no power/transmission rows in the shipped JSON.  Name
        # it even when both filters are off so the operator is not surprised by
        # an unfilterable/empty-config entry in active_pool.txt.
        if not power_filter_active and not transmission_filter_active and no_data_models:
            data_warnings.append(
                'Нет данных о мощности и коробке передач: '
                + ', '.join(no_data_models[:10])
                + (' и др.' if len(no_data_models) > 10 else '')
                + ' — фильтры по этим параметрам для них не действуют.')
        if not active_pool_exists:
            data_warnings.append(
                'active_pool.txt отсутствует — пул ещё не сохранён из панели.')
        elif pool_stale:
            data_warnings.append(
                f'active_pool.txt устарел: строк {active_pool_count}, '
                f'в конфиге {pool_stats.get("active_count")} — сохраните пул.')
        return jsonify({
            'vanilla': vanilla_list,
            'mods': mod_list,
            'classes': [{'id': key, 'label': label}
                        for key, label in EVENTS_VEHICLE_CLASSES],
            'vehicle_classes': cfg['vehicle_classes'],
            'transmissions': cfg['transmissions'],
            'transmission_options': [{'id': key, 'label': label}
                                     for key, label in EVENTS_TRANSMISSIONS],
            'min_power_hp': cfg['min_power_hp'],
            'max_power_hp': cfg['max_power_hp'],
            'language': cfg['language'],
            'power_limits': list(EVENTS_POWER_LIMITS),
            'power_filter_note': power_note,
            'transmission_filter_note': transmission_note,
            'data_warnings': data_warnings,
            'warnings': cfg.get('_warnings', []),
            'pool_stats': pool_stats,
            'pool_stale': pool_stale,
            'active_pool_exists': active_pool_exists,
            'active_pool_count': active_pool_count,
            'power_data_loaded': bool(vanilla_power),
            'transmission_data_loaded': bool(vanilla_transmission),
            'power_data_models': len(vanilla_power),
            'transmission_data_models': len(vanilla_transmission),
            'allow_repair': cfg['allow_repair'],
            'random_start': cfg['random_start'],
            'bomzh_filter': cfg['bomzh_filter'],
            'collision_mode': cfg['collision_mode'],
            'collision_both': cfg['collision_both'],
            'cut_mode': cfg.get('cut_mode', 'penalty'),
            'cut_penalty_sec': cfg.get('cut_penalty_sec', EVENTS_CUT_PENALTY_DEFAULT),
            'cut_limit': cfg.get('cut_limit', EVENTS_CUT_LIMIT_DEFAULT),
            'drag_mode': cfg.get('drag_mode', 'penalty'),
            'drag_penalty_sec': cfg.get('drag_penalty_sec', EVENTS_DRAG_PENALTY_DEFAULT),
            'drag_limit': cfg.get('drag_limit', EVENTS_DRAG_LIMIT_DEFAULT),
            'ring_laps': cfg.get('ring_laps', EVENTS_RING_LAPS_DEFAULT),
            'countdown_sec': cfg['countdown_sec'],
            'finish_timeout_sec': cfg['finish_timeout_sec'],
            'powerups_enabled': cfg['powerups_enabled'],
            'powerup_mode': cfg['powerup_mode'],
            'repair_mode': cfg['repair_mode'],
            'race_format': cfg['race_format'],
            'reset_limit': cfg['reset_limit'],
            'dnf_broken': cfg['dnf_broken'],
            'free_mech_repair': cfg['free_mech_repair'],
            'auto_dnf_delay': cfg['auto_dnf_delay'],
            'checkpoints_enabled': cfg['checkpoints_enabled'],
            'ready_check_enabled': cfg['ready_check_enabled'],
            'balance_enabled': cfg['balance_enabled'],
            'sabotage_target': cfg['sabotage_target'],
            'finish_radius': cfg['finish_radius'],
            'winter_tires_mode': cfg.get('winter_tires_mode', 'auto'),
            'winter_maps': list(cfg.get('winter_maps') or []),
            'tracks_mode': cfg.get('tracks_mode', EVENTS_TRACKS_MODE_DEFAULT),
            'tracks_max': cfg.get('tracks_max', EVENTS_TRACKS_MAX_DEFAULT),
            'tracks_dedupe': cfg.get('tracks_dedupe', EVENTS_TRACKS_DEDUPE_DEFAULT),
            'revision': _events_pool_revision(cfg),
            'current_map': _events_current_map_path(),
            'winter_tires_active': _events_winter_tires_enabled(cfg)
        })
    else:
        data, error = _request_json_dict()
        if error:
            return error

        with _EVENTS_POOL_LOCK:
            current_cfg, mod_vehicles = load_events_pool_config()
            previous_language = current_cfg.get('language')
            current_revision = _events_pool_revision(current_cfg)
            client_revision = data.get('revision')
            if isinstance(client_revision, str) and client_revision.strip():
                if client_revision.strip() != current_revision:
                    return jsonify({
                        'success': False,
                        'code': 'stale_config',
                        'error': ('Настройки пула уже изменились в другой вкладке. '
                                  'Данные перезагружены — повторите действие.'),
                        'revision': current_revision,
                    }), 409
            known_vanilla = set(ROULETTE_VANILLA_MODELS)
            known_mods = {m['id'] for m in mod_vehicles}

            if 'enabled_vanilla' in data:
                enabled_vanilla, dropped_vanilla = _sanitize_id_list(
                    data.get('enabled_vanilla'), known_vanilla)
                if enabled_vanilla is None:
                    return jsonify({
                        'success': False,
                        'error': 'enabled_vanilla должен быть списком известных моделей.'
                    }), 400
            else:
                enabled_vanilla = list(current_cfg.get('enabled_vanilla') or [])
                dropped_vanilla = []
            if 'enabled_mods' in data:
                enabled_mods, dropped_mods = _sanitize_id_list(
                    data.get('enabled_mods'), known_mods)
                if enabled_mods is None:
                    return jsonify({
                        'success': False,
                        'error': 'enabled_mods должен быть списком известных модов.'
                    }), 400
            else:
                enabled_mods = list(current_cfg.get('enabled_mods') or [])
                dropped_mods = []

            if 'vehicle_classes' in data:
                vehicle_classes = _sanitize_vehicle_classes(data.get('vehicle_classes'))
            else:
                vehicle_classes = list(
                    current_cfg.get('vehicle_classes') or EVENTS_CLASS_KEYS)
            if 'transmissions' in data:
                transmissions = _sanitize_transmissions(data.get('transmissions'))
            else:
                transmissions = list(
                    current_cfg.get('transmissions') or EVENTS_TRANSMISSION_KEYS)
            if not vehicle_classes:
                return jsonify({
                    'success': False,
                    'error': 'Выберите хотя бы один класс машин — иначе пул будет пуст.'
                }), 400
            if not transmissions:
                return jsonify({
                    'success': False,
                    'error': 'Выберите хотя бы один тип коробки передач — иначе пул будет пуст.'
                }), 400

            if 'min_power_hp' in data:
                min_power_hp = _sanitize_power_limit(data.get('min_power_hp'))
            else:
                min_power_hp = current_cfg.get('min_power_hp', 0)
            if 'max_power_hp' in data:
                max_power_hp = _sanitize_power_limit(data.get('max_power_hp'))
            else:
                max_power_hp = current_cfg.get('max_power_hp', 0)
            if max_power_hp > 0 and min_power_hp > max_power_hp:
                return jsonify({
                    'success': False,
                    'error': 'Минимум мощности больше максимума — сохранение отменено.'
                }), 400

            allow_empty = _as_bool(data.get('allow_empty'), False)
            warnings = []
            if dropped_vanilla or dropped_mods:
                warnings.append(
                    'Неизвестные машины исключены из пула: '
                    + str(len(dropped_vanilla) + len(dropped_mods)) + '.')
            if not enabled_vanilla and not enabled_mods and not allow_empty:
                return jsonify({
                    'success': False,
                    'error': 'Не выбрано ни одной машины. Отметьте машины и сохраните пул.'
                }), 400

            # Missing keys keep the current value: partial saves from an old
            # client or a background tab must not reset unrelated settings.
            def current(key, default=None):
                return data.get(key, current_cfg.get(key, default))

            # repair_mode is the single source of truth: the legacy
            # allow_repair flag in the request is ignored.
            repair_mode = _safe_choice(
                data.get('repair_mode'), current_cfg.get('repair_mode', 'disq'),
                EVENTS_REPAIR_MODES)
            race_format = _safe_choice(
                data.get('race_format'), current_cfg.get('race_format', 'sprint'),
                EVENTS_RACE_FORMATS)
            powerup_mode = _safe_choice(
                data.get('powerup_mode'), current_cfg.get('powerup_mode', 'arcade'),
                EVENTS_POWERUP_MODES)
            if ('powerup_mode' not in data and 'powerups_enabled' in data
                    and not _as_bool(data.get('powerups_enabled'), True)):
                powerup_mode = 'off'
            cfg = {
                'enabled_vanilla': enabled_vanilla,
                'enabled_mods': enabled_mods,
                'vanilla_catalog_version': EVENTS_VANILLA_CATALOG_VERSION,
                'vehicle_classes': vehicle_classes,
                'transmissions': transmissions,
                'min_power_hp': min_power_hp,
                'max_power_hp': max_power_hp,
                'allow_repair': repair_mode == 'allow',
                # Always-on compatibility field: the panel no longer lets the
                # operator disable the shared random start.
                'random_start': True,
                'bomzh_filter': _as_bool(
                    data.get('bomzh_filter'), current_cfg.get('bomzh_filter', True)),
                'collision_mode': _safe_choice(
                    data.get('collision_mode'),
                    current_cfg.get('collision_mode', 'off'),
                    EVENTS_COLLISION_MODES),
                'collision_both': _as_bool(
                    data.get('collision_both'), current_cfg.get('collision_both', True)),
                'cut_mode': _sanitize_fairness_mode(current('cut_mode', 'penalty')),
                'cut_penalty_sec': _sanitize_cut_penalty(current('cut_penalty_sec')),
                'cut_limit': _sanitize_cut_limit(current('cut_limit')),
                'drag_mode': _sanitize_fairness_mode(current('drag_mode', 'penalty')),
                'drag_penalty_sec': _sanitize_drag_penalty(current('drag_penalty_sec')),
                'drag_limit': _sanitize_drag_limit(current('drag_limit')),
                'ring_laps': _sanitize_ring_laps(current('ring_laps')),
                'reset_limit': _sanitize_reset_limit(
                    current('reset_limit', 2)),
                'countdown_sec': _safe_int(
                    current('countdown_sec', 10),
                    current_cfg.get('countdown_sec', 10), 3, 30),
                'finish_timeout_sec': _safe_int(
                    current('finish_timeout_sec', 45),
                    current_cfg.get('finish_timeout_sec', 45), 30, 120),
                'powerups_enabled': powerup_mode != 'off',
                'powerup_mode': powerup_mode,
                'dnf_broken': _as_bool(
                    data.get('dnf_broken'), current_cfg.get('dnf_broken', True)),
                'free_mech_repair': _sanitize_free_mech_repair(
                    current('free_mech_repair', True)),
                'auto_dnf_delay': _sanitize_auto_dnf_delay(
                    current('auto_dnf_delay', EVENTS_AUTO_DNF_DELAY_DEFAULT)),
                'checkpoints_enabled': _as_bool(
                    data.get('checkpoints_enabled'),
                    current_cfg.get('checkpoints_enabled', False)),
                'ready_check_enabled': _as_bool(
                    data.get('ready_check_enabled'),
                    current_cfg.get('ready_check_enabled', False)),
                'balance_enabled': _as_bool(
                    data.get('balance_enabled'),
                    current_cfg.get('balance_enabled', True)),
                'sabotage_target': _sanitize_sabotage_target(
                    current('sabotage_target', 'top_self')),
                'repair_mode': repair_mode,
                'race_format': race_format,
                'finish_radius': _safe_int(
                    current('finish_radius', 15),
                    current_cfg.get('finish_radius', 15), 5, 150),
                'winter_tires_mode': _sanitize_winter_tires_mode(
                    current('winter_tires_mode')),
                'winter_maps': _sanitize_winter_maps(
                    current('winter_maps')),
                'tracks_mode': _sanitize_tracks_mode(
                    current('tracks_mode', EVENTS_TRACKS_MODE_DEFAULT)),
                'tracks_max': _sanitize_tracks_max(
                    current('tracks_max', EVENTS_TRACKS_MAX_DEFAULT)),
                'tracks_dedupe': _sanitize_tracks_dedupe(
                    current('tracks_dedupe', EVENTS_TRACKS_DEDUPE_DEFAULT)),
                'language': _sanitize_language(current('language')),
            }
            if repair_mode == 'checkpoint':
                # Rollback needs checkpoints; enable them together with the mode.
                cfg['checkpoints_enabled'] = True
            if race_format == 'ring':
                # Ring laps are counted through checkpoints around the loop.
                cfg['checkpoints_enabled'] = True

            # Build before persisting: a config that cannot produce a pool is
            # rejected instead of leaving a broken active_pool.txt behind.
            try:
                pool_lines, pool_stats = build_active_pool_entries(cfg, mod_vehicles)
            except Exception:
                app.logger.exception('Failed to build active pool')
                return jsonify({
                    'success': False,
                    'error': 'Не удалось собрать пул машин — настройки не сохранены.'
                }), 400

            if int(pool_stats.get('active_count') or 0) <= 0 and not allow_empty:
                return jsonify({
                    'success': False,
                    'error': ('После фильтров в пуле не осталось машин. '
                              'Ослабьте фильтры или выберите машины.'),
                    'pool_stats': pool_stats,
                }), 400

            try:
                _atomic_write_json(EVENTS_POOL_CFG_PATH, _persistable_events_pool_config(cfg))
                write_active_pool_lines(pool_lines)
                # settings.txt is authoritative and is written before the mod
                # command below, so it survives a lost SET_LANGUAGE.
                write_events_settings_file(cfg)
                write_vehicle_classes()
            except Exception:
                app.logger.exception('Failed to persist events pool config')
                return jsonify({
                    'success': False,
                    'error': 'Не удалось сохранить настройки пула на диск.'
                }), 500

            invalidate_events_pool_cache()
            try:
                _track_publish_context(force=True)
            except Exception:
                app.logger.warning('track projection refresh after pool save failed',
                                   exc_info=True)
            language_cmd = _events_language_command(cfg, previous_language)
            send_events_cmd(f"SET_REPAIR|{'1' if cfg['allow_repair'] else '0'}")
            send_events_cmd("SET_RANDOM_START|1")
            send_events_cmd(f"SET_BOMZH_FILTER|{'1' if cfg['bomzh_filter'] else '0'}")
            send_events_cmd(f"SET_COLLISION_MODE|{cfg['collision_mode']}")
            send_events_cmd(f"SET_COLLISION_BOTH|{'1' if cfg['collision_both'] else '0'}")
            send_events_cmd(f"SET_RESET_LIMIT|{cfg['reset_limit']}")
            send_events_cmd(f"SET_COUNTDOWN|{cfg['countdown_sec']}")
            send_events_cmd(f"SET_FINISH_TIMEOUT|{cfg['finish_timeout_sec']}")
            send_events_cmd(f"SET_POWERUP_MODE|{cfg['powerup_mode']}")
            send_events_cmd(f"SET_REPAIR_MODE|{cfg['repair_mode']}")
            send_events_cmd(f"SET_RACE_FORMAT|{cfg['race_format']}")
            send_events_cmd(f"SET_RING_LAPS|{cfg['ring_laps']}")
            send_events_cmd(f"SET_DNF_BROKEN|{'1' if cfg['dnf_broken'] else '0'}")
            send_events_cmd(f"SET_FREE_MECH_REPAIR|{'1' if cfg['free_mech_repair'] else '0'}")
            send_events_cmd(f"SET_AUTO_DNF_DELAY|{cfg['auto_dnf_delay']}")
            send_events_cmd(f"SET_CHECKPOINTS|{'1' if cfg['checkpoints_enabled'] else '0'}")
            send_events_cmd(f"SET_READY_CHECK|{'1' if cfg['ready_check_enabled'] else '0'}")
            send_events_cmd(f"SET_BALANCE|{'1' if cfg['balance_enabled'] else '0'}")
            send_events_cmd(f"SET_SABOTAGE_TARGET|{cfg['sabotage_target']}")
            try:
                send_events_cmd(f"SET_CUT_MODE|{cfg['cut_mode']}")
                send_events_cmd(f"SET_CUT_PENALTY|{cfg['cut_penalty_sec']}")
                send_events_cmd(f"SET_CUT_LIMIT|{cfg['cut_limit']}")
                send_events_cmd(f"SET_DRAG_MODE|{cfg['drag_mode']}")
                send_events_cmd(f"SET_DRAG_PENALTY|{cfg['drag_penalty_sec']}")
                send_events_cmd(f"SET_DRAG_LIMIT|{cfg['drag_limit']}")
            except Exception:
                app.logger.exception('Failed to queue fairness settings after pool save')
            try:
                winter_active = _events_winter_tires_enabled(cfg)
                send_events_cmd(f"SET_WINTER_TIRES|{'1' if winter_active else '0'}")
            except Exception:
                app.logger.exception('Failed to queue SET_WINTER_TIRES after pool save')
                winter_active = _events_winter_tires_enabled(cfg)
            if language_cmd:
                send_events_cmd(language_cmd)
        return jsonify({
            'success': True,
            'active_count': pool_stats['active_count'],
            'pool_stats': pool_stats,
            'reset_limit': cfg['reset_limit'],
            'config': cfg,
            'revision': _events_pool_revision(cfg),
            'warnings': warnings,
            'current_map': _events_current_map_path(),
            'winter_tires_active': winter_active,
        })

def _read_events_state():
    if not os.path.exists(EVENTS_STATE_PATH):
        return {}
    try:
        with open(EVENTS_STATE_PATH, 'r', encoding='utf-8') as f:
            state = json.load(f)
        return state if isinstance(state, dict) else {}
    except Exception:
        return {}


def _int_action_param(data, key, default, minimum=None, maximum=None):
    try:
        value = int(float(data.get(key, default)))
    except (TypeError, ValueError, OverflowError):
        return None
    if minimum is not None:
        value = max(minimum, value)
    if maximum is not None:
        value = min(maximum, value)
    return value


def _choice_action_param(data, key, default, allowed):
    value = data.get(key, default)
    return value if value in allowed else default


def _queue_events_command(cmd, **extra):
    """Append a command for the plugin to pick up; never claim execution."""
    plugin_main = os.path.join(SERVER_MODS_DIR, 'KunetskaEvents', 'main.lua')
    if not os.path.isfile(plugin_main):
        return jsonify({
            'success': False,
            'error': 'Серверный мод KunetskaEvents не установлен — команда не будет выполнена',
            'code': 'mod_missing'
        }), 409
    try:
        send_events_cmd(cmd)
    except Exception:
        app.logger.exception('Failed to queue events command')
        return jsonify({'success': False, 'error': 'Failed to queue command'}), 500
    payload = {'success': True, 'queued': True, 'command': cmd}
    payload.update(extra)
    return jsonify(payload)


def _events_bad_param_response(name):
    return jsonify({'success': False, 'error': f'Invalid {name}'}), 400


@app.route('/api/events/action', methods=['POST'])
def api_events_action():
    data, error = _request_json_dict()
    if error:
        return error
    action = data.get('action', '')
    if not isinstance(action, str) or not action:
        return jsonify({'success': False, 'error': 'Action required'}), 400

    if action == 'start_auto':
        # Auto mode lets the plugin pick race/derby and its own random finish,
        # so a pre-set finish point is not required here.
        cfg, mod_vehicles = load_events_pool_config()
        write_active_pool_file(cfg, mod_vehicles)
        rep = '1' if cfg['allow_repair'] else '0'
        rad = _int_action_param(data, 'radius', cfg['finish_radius'], 1, 1000)
        if rad is None:
            return _events_bad_param_response('radius')
        selection_error = queue_race_selection(data)
        if selection_error:
            return jsonify({'success': False, 'error': selection_error}), 409
        return _queue_events_command(f"START_AUTO|{rep}|{rad}|1")

    if action == 'start_race':
        cfg, mod_vehicles = load_events_pool_config()
        write_active_pool_file(cfg, mod_vehicles)
        rep = '1' if cfg['allow_repair'] else '0'
        rad = _int_action_param(data, 'radius', cfg['finish_radius'], 1, 1000)
        if rad is None:
            return _events_bad_param_response('radius')
        selection_error = queue_race_selection(data)
        if selection_error:
            return jsonify({'success': False, 'error': selection_error}), 409
        race_format = cfg.get('race_format') or 'sprint'
        # Drag and rally pick their own finish/road. Every other format gets a
        # fresh random finish on a straight road; the server then picks the
        # random start (or starts a ring from the finish line).
        if race_format in ('drag', 'rally'):
            return _queue_events_command(f"START_RACE|{rep}|{rad}|1")
        mode = _choice_action_param(data, 'mode', 'auto', ('auto', 'road', 'poi'))
        mn = _int_action_param(data, 'min_dist', 700, 10, 50000)
        mx = _int_action_param(data, 'max_dist', 3200, 10, 50000)
        if None in (mn, mx):
            return _events_bad_param_response('distance')
        # The format travels before rs so existing 7-field commands keep rs
        # last. Sprint omits the field and uses the configured format.
        if race_format == 'sprint':
            return _queue_events_command(
                f"START_RANDOM_RACE|{rep}|{rad}|{mode}|{mn}|{mx}|1")
        return _queue_events_command(
            f"START_RANDOM_RACE|{rep}|{rad}|{mode}|{mn}|{mx}|{race_format}|1")

    if action == 'start_derby':
        # Legacy dashboard action: derby is now a race format; keep the action
        # working for old clients and calendars.
        cfg, mod_vehicles = load_events_pool_config()
        write_active_pool_file(cfg, mod_vehicles)
        rep = '1' if cfg['allow_repair'] else '0'
        rad = _int_action_param(data, 'radius', cfg['finish_radius'], 1, 1000)
        if rad is None:
            return _events_bad_param_response('radius')
        selection_error = queue_race_selection(data)
        if selection_error:
            return jsonify({'success': False, 'error': selection_error}), 409
        mode = _choice_action_param(data, 'mode', 'auto', ('auto', 'road', 'poi'))
        mn = _int_action_param(data, 'min_dist', 700, 10, 50000)
        mx = _int_action_param(data, 'max_dist', 3200, 10, 50000)
        if None in (mn, mx):
            return _events_bad_param_response('distance')
        return _queue_events_command(
            f"START_RANDOM_DERBY|{rep}|{rad}|{mode}|{mn}|{mx}|1")

    if action == 'roll_car':
        cfg, mod_vehicles = load_events_pool_config()
        write_active_pool_file(cfg, mod_vehicles)
        return _queue_events_command("ROLL_CAR")

    if action == 'start_random_race':
        cfg, mod_vehicles = load_events_pool_config()
        write_active_pool_file(cfg, mod_vehicles)
        rep = '1' if cfg['allow_repair'] else '0'
        mode = _choice_action_param(data, 'mode', 'auto', ('auto', 'road', 'poi'))
        mn = _int_action_param(data, 'min_dist', 700, 10, 50000)
        mx = _int_action_param(data, 'max_dist', 3200, 10, 50000)
        rad = _int_action_param(data, 'radius', cfg['finish_radius'], 1, 1000)
        if None in (mn, mx, rad):
            return _events_bad_param_response('distance or radius')
        selection_error = queue_race_selection(data)
        if selection_error:
            return jsonify({'success': False, 'error': selection_error}), 409
        return _queue_events_command(f"START_RANDOM_RACE|{rep}|{rad}|{mode}|{mn}|{mx}|1")

    if action == 'start_random_derby':
        cfg, mod_vehicles = load_events_pool_config()
        write_active_pool_file(cfg, mod_vehicles)
        rep = '1' if cfg['allow_repair'] else '0'
        mode = _choice_action_param(data, 'mode', 'auto', ('auto', 'road', 'poi'))
        mn = _int_action_param(data, 'min_dist', 700, 10, 50000)
        mx = _int_action_param(data, 'max_dist', 3200, 10, 50000)
        rad = _int_action_param(data, 'radius', cfg['finish_radius'], 1, 1000)
        if None in (mn, mx, rad):
            return _events_bad_param_response('distance or radius')
        selection_error = queue_race_selection(data)
        if selection_error:
            return jsonify({'success': False, 'error': selection_error}), 409
        return _queue_events_command(f"START_RANDOM_DERBY|{rep}|{rad}|{mode}|{mn}|{mx}|1")

    if action == 'stop_race':
        return _queue_events_command("STOP_RACE")

    if action == 'bot_start':
        # The plugin picks the owner (a participant, else the first online
        # player): the panel has no per-player context for the bot.
        pid = data.get('pid')
        if pid not in (None, ''):
            pid = _int_action_param(data, 'pid', -1)
            if pid is None or pid < 0:
                return _events_bad_param_response('player id')
            return _queue_events_command(f"BOT_START|{pid}")
        return _queue_events_command("BOT_START")

    if action == 'bot_stop':
        return _queue_events_command("BOT_STOP")

    if action == 'start_potato':
        return _queue_events_command("START_POTATO")

    if action == 'stop_potato':
        return _queue_events_command("STOP_POTATO")

    if action == 'dnf_player':
        pid = _int_action_param(data, 'pid', -1)
        if pid is None or pid < 0:
            return _events_bad_param_response('player id')
        return _queue_events_command(f"DNF_PLAYER|{pid}")

    return jsonify({'success': False, 'error': 'Unknown action'}), 400



RADAR_STATS_PATH = _events_runtime_path('radar_stats.json', 'radar_stats.json')

@app.route('/api/telemetry/stats')
def api_telemetry_stats():
    data = {'radars': [], 'stats': [], 'feed': []}
    if os.path.exists(RADAR_STATS_PATH):
        try:
            with open(RADAR_STATS_PATH, 'r', encoding='utf-8') as f:
                data = json.load(f)
        except Exception:
            pass
    return jsonify(data)

@app.route('/api/telemetry/action', methods=['POST'])
def api_telemetry_action():
    data, error = _request_json_dict()
    if error:
        return error
    action = data.get('action', '')
    if action == 'add_radar':
        name = re.sub(r'[\r\n\t|]+', ' ', str(data.get('name', ''))).strip()[:64] or 'Камера'
        try:
            x = float(data.get('x', 0))
            y = float(data.get('y', 0))
            z = float(data.get('z', 0))
            rad = float(data.get('radius', 18))
        except (TypeError, ValueError, OverflowError):
            return jsonify({'error': 'Invalid coordinates or radius'}), 400
        if not all(math.isfinite(v) for v in (x, y, z, rad)) or rad < 1 or rad > 1000:
            return jsonify({'error': 'Invalid coordinates or radius'}), 400
        try:
            send_events_cmd(f"ADD_RADAR|{name}|{x}|{y}|{z}|{rad}")
        except Exception:
            app.logger.exception('Failed to queue radar command')
            return jsonify({'error': 'Failed to queue command'}), 500
        return jsonify({'success': True})
    elif action == 'del_radar':
        rid = _safe_int(data.get('id'), None)
        if rid is None or rid < 0 or rid > 2147483647:
            return jsonify({'error': 'Invalid radar id'}), 400
        send_events_cmd(f"DEL_RADAR|{rid}")
        return jsonify({'success': True})
    elif action == 'reset_stats':
        send_events_cmd("RESET_STATS")
        return jsonify({'success': True})
    return jsonify({'error': 'Unknown action'}), 400

@app.route('/api/fun/config', methods=['GET'])
def api_fun_config():
    return jsonify({'config': load_fun_config()})


@app.route('/api/fun/config', methods=['POST'])
def api_fun_config_save():
    data, error = _request_json_dict()
    if error:
        return error
    cfg = _sanitize_fun_config(data)
    seed = int(time.time())
    try:
        _atomic_write_json(FUN_CONFIG_PATH, cfg)
        write_fun_settings_file(cfg)
        send_events_cmd(
            f"SET_FROAM|{'1' if cfg['enabled'] else '0'}|{cfg['count']}|{cfg['radius']}|"
            f"{cfg['respawn']}|{cfg['interval']}|{cfg['pool']}|{seed}"
        )
    except Exception:
        app.logger.exception('Failed to save fun config')
        return jsonify({'success': False, 'error': 'Failed to save fun config'}), 500
    return jsonify({'success': True, 'queued': True, 'config': cfg})


@app.route('/api/fun/status')
def api_fun_status():
    cfg = load_fun_config()
    events_state = _read_events_state()
    fun_state = _read_fun_state()
    # The server's state file is the freshest source once it has written one.
    effective = dict(cfg)
    for key in ('enabled', 'count', 'radius', 'respawn', 'interval', 'pool'):
        if key in fun_state:
            effective[key] = fun_state[key]
    effective = _sanitize_fun_config(effective)
    phase = events_state.get('phase')
    if not isinstance(phase, str) or not phase:
        phase = 'idle'
    online = False
    try:
        online = bool(get_server_process().get('running'))
    except Exception:
        online = False
    server_active = fun_state.get('active')
    spectators = _fun_spectators(fun_state)
    # Free roam is the idle/finished state.  A newer server can also keep
    # non-participants in free roam during a race; expose that separately as
    # "spectators" instead of claiming the whole server is in free roam.
    free_roam = bool(online and (phase == 'idle' or phase == 'finished')
                     and server_active is not False)
    spectators_active = bool(online and spectators > 0
                             and phase in ('countdown', 'racing'))
    # The fun layer can be active for spectators mid-race; `free_roam` stays
    # false there so the UI can label it correctly.
    active = bool(effective['enabled'] and (free_roam or spectators_active))
    if server_active is not None:
        active = bool(active and server_active)
    spheres = 0
    if active:
        try:
            spheres = int(fun_state.get('spheres') or 0)
        except (TypeError, ValueError):
            spheres = 0
    updated = fun_state.get('updated')
    server_updated = ''
    if isinstance(updated, (int, float)) and updated > 0:
        server_updated = time.strftime('%H:%M:%S', time.localtime(updated))
    return jsonify({
        'online': online,
        'phase': phase,
        'free_roam': free_roam,
        'spectators': spectators,
        'spectators_active': spectators_active,
        'config': cfg,
        'effective': effective,
        'active': active,
        'spheres_active': spheres,
        'server_state': fun_state,
        'server_updated': server_updated,
    })


@app.route('/api/fun/action', methods=['POST'])
def api_fun_action():
    data, error = _request_json_dict()
    if error:
        return error
    action = data.get('action', '')
    allowed = {'confetti_all', 'disco_all', 'jump_all'}
    if action not in allowed:
        return jsonify({'success': False, 'error': 'Unknown fun action'}), 400
    try:
        send_events_cmd(f"FUN_ACTION|{action}")
    except Exception:
        app.logger.exception('Failed to queue fun action')
        return jsonify({'success': False, 'error': 'Failed to queue action'}), 500
    return jsonify({'success': True, 'queued': True, 'action': action})


# Race presets reuse the normal pool save route. Calling it inside a short
# request context keeps validation, persistence, and command dispatch in one
# place rather than maintaining a second settings path.
def _call_events_route_for_preset(endpoint, payload):
    with app.test_request_context('/api/events/pool', method='POST', json=payload):
        response = app.make_response(endpoint())
        return response.get_json(silent=True) or {}, response.status_code


def apply_race_preset_config(config):
    current, _vehicles = load_events_pool_config()
    current.update(config)
    return _call_events_route_for_preset(api_events_pool, current)


def start_race_event_action(action):
    """Queue a selected event through the existing action endpoint helper."""
    with app.test_request_context('/api/events/action', method='POST', json={'action': action}):
        response = app.make_response(api_events_action())
        return response.get_json(silent=True) or {}, response.status_code


def announce_calendar_event(event):
    title = re.sub(r'[\x00-\x1f\x7f|]', ' ', str(event.get('title') or 'Ивент'))
    title = re.sub(r'\s{2,}', ' ', title).strip()[:120]
    message = 'Ивент «%s» начинается сейчас.' % title
    if not send_screen_command('say ' + message):
        raise OSError('Could not queue calendar announcement')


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
                                                    'online': online, 'max': maximum})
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
                                notifier.emit('incident', payload)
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


# ----------------- TRACK LIBRARY API ----------------- #
def _track_audit(action, detail):
    try:
        audit_action(session.get('user', ''), action, detail)
    except Exception:
        try:
            app.logger.warning('track audit failed: %s', action, exc_info=True)
        except Exception:
            pass


def _track_operator_denied():
    if role_allows('operator'):
        return None
    return jsonify({'success': False, 'error': 'Operator or admin role required'}), 403


def _track_admin_denied():
    if role_allows('admin'):
        return None
    return jsonify({'success': False, 'error': 'Admin role required'}), 403


@app.route('/api/events/tracks', methods=['GET'])
def api_events_tracks():
    db_path = _track_db_path()
    try:
        track_library.ensure_schema(db_path)
    except Exception:
        app.logger.exception('track schema failed')
        return jsonify({'success': False, 'error': 'Track library unavailable'}), 500
    current = _track_current_map_context()
    map_arg = (request.args.get('map') or 'current').strip()
    filters = {}
    selected_map = None
    if map_arg in ('', 'current'):
        selected_map = current['map_path']
        filters.update(
            map_path=current['map_path'], map_fp=current['map_fp'],
            map_sig=current['map_sig'], algo_version=current['algo'])
    elif map_arg != 'all':
        if not _is_safe_map_path(map_arg):
            return jsonify({'success': False, 'error': 'Invalid map path'}), 400
        selected_map = map_arg
        filters['map_path'] = map_arg
    format_arg = (request.args.get('format') or '').strip().lower()
    if format_arg:
        if format_arg not in track_library.TRACK_FORMATS:
            return jsonify({'success': False, 'error': 'Invalid format'}), 400
        filters['formats'] = [format_arg]
    surface_arg = (request.args.get('surface') or '').strip().lower()
    if surface_arg:
        if surface_arg not in track_library.TRACK_SURFACES:
            return jsonify({'success': False, 'error': 'Invalid surface'}), 400
        filters['surface'] = surface_arg
    for key in ('enabled', 'favorite'):
        raw = request.args.get(key)
        if raw is not None and raw != '':
            filters[key] = _as_bool(raw, False)
    limit = _safe_int(request.args.get('limit'), 500, 1, 2000)
    tracks = track_library.list_tracks(db_path, limit=limit, **filters)
    cfg = _track_settings()
    tracks_max = _sanitize_tracks_max(cfg['tracks_max'])
    selected = track_library.select_projection_rows(tracks, tracks_max)
    active_ids = {int(track['id']) for track in selected}
    groups = track_library.group_tracks(tracks, active_ids, tracks_max)
    for track in tracks:
        track_id = int(track.get('id') or 0)
        track['active'] = track_id in active_ids
        track['hidden_by_limit'] = track_id not in active_ids
        track['bucket'] = track_library.track_bucket_key(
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
        track = track_library.get_track(_track_db_path(), track_id, full=True)
    except Exception:
        app.logger.exception('track lookup failed')
        return jsonify({'success': False, 'error': 'Track library unavailable'}), 500
    if not track:
        return jsonify({'success': False, 'error': 'Track not found'}), 404
    payload = track_library.track_to_public(track)
    payload['route'] = [[round(float(v), 2) for v in point]
                        for point in track.get('route') or []]
    payload['checkpoints'] = [[int(cp[0])] + [round(float(v), 2) for v in cp[1:]]
                              for cp in track.get('checkpoints') or []]
    return jsonify({'success': True, 'track': payload})


@app.route('/api/events/tracks/<int:track_id>/favorite', methods=['POST'])
def api_events_track_favorite(track_id):
    denied = _track_operator_denied()
    if denied:
        return denied
    data, error = _request_json_dict()
    if error:
        return error
    db_path = _track_db_path()
    current = track_library.get_track(db_path, track_id)
    if not current:
        return jsonify({'success': False, 'error': 'Track not found'}), 404
    if 'favorite' in data:
        favorite = _as_bool(data.get('favorite'), not current['favorite'])
    else:
        favorite = not current['favorite']
    updated = track_library.set_track_flags(db_path, track_id, favorite=favorite)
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
    data, error = _request_json_dict()
    if error:
        return error
    db_path = _track_db_path()
    current = track_library.get_track(db_path, track_id)
    if not current:
        return jsonify({'success': False, 'error': 'Track not found'}), 404
    if 'enabled' in data:
        enabled = _as_bool(data.get('enabled'), not current['enabled'])
    else:
        enabled = not current['enabled']
    updated = track_library.set_track_flags(db_path, track_id, enabled=enabled)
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
        removed = track_library.delete_track(_track_db_path(), track_id)
    except Exception:
        app.logger.exception('track delete failed')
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
        app.logger.exception('track ingest failed')
        return jsonify({'success': False, 'error': 'Track ingest failed'}), 500
    _track_audit('tracks.ingest', {
        'added': summary.get('added', 0),
        'duplicates': summary.get('duplicates', 0),
        'rejected': summary.get('rejected', 0),
        'ignored': summary.get('ignored', 0),
        'used': summary.get('used', 0),
    })
    return jsonify({'success': True, **summary})


@app.route('/api/events/tracks/purge', methods=['POST'])
def api_events_tracks_purge():
    denied = _track_admin_denied()
    if denied:
        return denied
    data, error = _request_json_dict()
    if error:
        return error
    raw_scope = data.get('scope')
    raw_map = data.get('map')
    if raw_scope == 'all' or raw_map == 'all':
        map_path = None
    else:
        if isinstance(raw_map, str) and raw_map.strip() and raw_map.strip() != 'current':
            if not _is_safe_map_path(raw_map):
                return jsonify({'success': False, 'error': 'Invalid map path'}), 400
            map_path = raw_map.strip()
        elif raw_scope in (None, '', 'map', 'current'):
            map_path = _events_current_map_path()
        else:
            return jsonify({'success': False, 'error': 'Invalid scope'}), 400
    try:
        deleted = track_library.purge_tracks(_track_db_path(), map_path)
    except Exception:
        app.logger.exception('track purge failed')
        return jsonify({'success': False, 'error': 'Track library unavailable'}), 500
    _track_audit('tracks.purge', {
        'scope': 'all' if map_path is None else 'map',
        'map_path': map_path or '',
        'deleted': deleted,
    })
    _track_publish_context(force=True)
    return jsonify({'success': True, 'deleted': deleted})


# ----------------- IN-GAME MAP VOTE (KunetskaEvents -> dashboard) ----------------- #
# The server plugin writes map_request.json after a unanimous map vote.  The
# dashboard consumes it atomically, re-validates everything and reuses the
# regular map-change path (TOML, 30s countdown, finish reset, winter sync).
def _map_vote_request_path():
    return _events_runtime_path('map_request.json', 'map_request.json')


def _map_vote_result_path():
    return _events_runtime_path('map_request_result.json', 'map_request_result.json')


def _map_vote_text(value, limit=80):
    if value is None:
        text = ''
    else:
        text = str(value)
    text = re.sub(r'[\x00-\x1f\x7f]+', ' ', text)
    text = re.sub(r'\s+', ' ', text).strip()
    return text[:limit]


def _map_vote_audit(action, detail):
    try:
        audit_action('map_vote', action, detail)
    except Exception:
        try:
            app.logger.warning('map vote audit failed: %s', action, exc_info=True)
        except Exception:
            pass


def _map_vote_write_result(request_id, status, reason='', map_path='', created=0):
    """Atomically publish the outcome of a map request for the server plugin.

    The plugin polls runtime/map_request_result.json after writing
    map_request.json and only announces success when id/created match.
    """
    payload = {
        'id': _map_vote_text(request_id, 64),
        'status': _map_vote_text(status, 32),
        'reason': _map_vote_text(reason, 120),
        'map': _map_vote_text(map_path, 200),
        'created': _safe_int(created, 0, 0, 4102444800),
    }
    try:
        path = _map_vote_result_path()
        _atomic_write_text(
            path, json.dumps(payload, ensure_ascii=False, separators=(',', ':')))
        return True
    except Exception:
        try:
            app.logger.warning('map vote result write failed', exc_info=True)
        except Exception:
            pass
        return False


def _map_vote_raw_field(raw, pattern):
    if not isinstance(raw, str):
        return ''
    match = re.search(pattern, raw)
    return match.group(1) if match else ''


def _consume_map_vote_request(request_path):
    """Atomically take map_request.json; returns parsed dict or an error code."""
    processing = request_path + '.processing'
    try:
        os.replace(request_path, processing)
    except FileNotFoundError:
        return None
    except OSError as exc:
        try:
            app.logger.warning('map vote request could not be consumed: %s', exc)
        except Exception:
            pass
        return None
    raw = None
    try:
        try:
            with open(processing, 'r', encoding='utf-8', errors='replace') as handle:
                raw = handle.read(65536)
        except OSError as exc:
            try:
                app.logger.warning('map vote request unreadable: %s', exc)
            except Exception:
                pass
            return {'error': 'unreadable', 'raw': None}
    finally:
        try:
            os.remove(processing)
        except OSError:
            pass
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return {'error': 'invalid_json', 'raw': raw}
    if not isinstance(data, dict):
        return {'error': 'invalid_json', 'raw': raw}
    return {'data': data}


_MAP_VOTE_REQUEST_MAX_AGE_SECONDS = 60


def process_map_vote_request(request_path=None):
    """Process at most one pending map_request.json.  Safe to call in tests.

    Returns ``None`` when there is no request, otherwise a small status dict:
    ``changed``, ``skipped`` or ``rejected`` (with a ``reason``).
    """
    if request_path is None:
        request_path = _map_vote_request_path()
    consumed = _consume_map_vote_request(request_path)
    if consumed is None:
        return None
    if 'error' in consumed:
        reason = consumed['error']
        raw = consumed.get('raw')
        raw_id = _map_vote_text(_map_vote_raw_field(
            raw, r'"id"\s*:\s*"([^"]{1,64})"'), 64)
        raw_created = _safe_int(_map_vote_raw_field(
            raw, r'"created"\s*:\s*(\d+)'), 0, 0, 4102444800)
        try:
            app.logger.warning('map vote request rejected: %s', reason)
        except Exception:
            pass
        _map_vote_audit('map.vote_rejected', {'reason': reason})
        _map_vote_write_result(raw_id, 'rejected', reason, '', raw_created)
        return {'status': 'rejected', 'reason': reason}

    data = consumed['data']
    request_id = _map_vote_text(data.get('id'), 64)
    proposer = _map_vote_text(data.get('proposer'), 80)
    vote_name = _map_vote_text(data.get('name'), 120)
    yes = _safe_int(data.get('yes'), 0, 0, 10000)
    total = _safe_int(data.get('total'), 0, 0, 10000)
    raw_created = data.get('created')
    created = _safe_int(raw_created, 0, 0, 4102444800)
    audit_base = {
        'id': request_id,
        'proposer': proposer,
        'name': vote_name,
        'yes': yes,
        'total': total,
        'created': created,
    }

    raw_map_value = data.get('map')
    result_map = raw_map_value if isinstance(raw_map_value, str) else ''

    def reject(reason, message=None):
        try:
            app.logger.warning('map vote request rejected (%s): %s', reason, message or '')
        except Exception:
            pass
        detail = dict(audit_base, reason=reason)
        _map_vote_audit('map.vote_rejected', detail)
        _map_vote_write_result(request_id, 'rejected', reason, result_map, created)
        return {'status': 'rejected', 'reason': reason}

    if (raw_created is None or isinstance(raw_created, bool)
            or (isinstance(raw_created, str) and not raw_created.strip())
            or (isinstance(raw_created, (int, float)) and raw_created <= 0)
            or created <= 0):
        return reject('invalid_created', 'invalid or missing created timestamp')
    now = int(time.time())
    if created > now + _MAP_VOTE_REQUEST_MAX_AGE_SECONDS:
        return reject('invalid_created', 'created timestamp is in the future')
    age = now - created
    if age > _MAP_VOTE_REQUEST_MAX_AGE_SECONDS:
        return reject('stale_request', 'created %d seconds ago (limit %d)' % (
            age, _MAP_VOTE_REQUEST_MAX_AGE_SECONDS))

    raw_map = data.get('map')
    if not isinstance(raw_map, str) or not _is_safe_map_path(raw_map):
        return reject('invalid_map_path', 'unsafe map path')
    map_path = raw_map.strip()
    try:
        known = _known_enabled_map_paths()
    except Exception:
        known = set()
    if map_path not in known:
        return reject('unknown_map', map_path)
    try:
        current_map = str(get_server_config().get('Map', '') or '').strip()
    except Exception:
        current_map = ''
    if map_path == current_map:
        try:
            app.logger.info('map vote request skipped: map is already active (%s)', map_path)
        except Exception:
            pass
        detail = dict(audit_base, map=map_path, reason='same_map')
        _map_vote_audit('map.vote_skipped', detail)
        _map_vote_write_result(request_id, 'skipped', 'same_map', map_path, created)
        return {'status': 'skipped', 'reason': 'same_map'}

    try:
        with app.app_context():
            result = apply_map_change(map_path, restart=True, reason='map')
    except Exception:
        try:
            app.logger.exception('map vote request failed while applying map change')
        except Exception:
            pass
        _map_vote_audit('map.vote_rejected',
                        dict(audit_base, map=map_path, reason='apply_failed'))
        _map_vote_write_result(request_id, 'rejected', 'apply_failed', map_path, created)
        return {'status': 'rejected', 'reason': 'apply_failed'}

    if result.get('ok'):
        scheduled = result.get('restart') or {}
        detail = dict(
            audit_base,
            map=map_path,
            previous_map=result.get('previous_map') or '',
            finish_cleared=bool(result.get('finish_cleared')),
            restart_token=scheduled.get('token') if isinstance(scheduled, dict) else None,
        )
        _map_vote_audit('map.vote_change', detail)
        _map_vote_write_result(request_id, 'changed', '', map_path, created)
        try:
            app.logger.info('map vote changed map to %s (id=%s)', map_path, request_id)
        except Exception:
            pass
        return {
            'status': 'changed',
            'map': map_path,
            'finish_cleared': bool(result.get('finish_cleared')),
            'restart': result.get('restart'),
        }
    if result.get('stage') == 'conflict':
        return reject('restart_scheduled', 'another restart is already scheduled')
    return reject('toml_write_failed', result.get('error') or '')


def _map_vote_watch():
    try:
        write_map_options()
    except Exception:
        try:
            app.logger.warning('initial map options write failed', exc_info=True)
        except Exception:
            pass
    try:
        write_vehicle_classes()
    except Exception:
        try:
            app.logger.warning('initial vehicle classes write failed', exc_info=True)
        except Exception:
            pass
    # Capture the production runtime/database once: tests patch the module
    # globals with temporary directories and must not race the background
    # watcher.
    watch_runtime = _track_runtime_dir()
    try:
        watch_db = _track_db_path()
    except Exception:
        watch_db = ''
    while True:
        try:
            process_map_vote_request()
        except Exception:
            try:
                app.logger.exception('map vote watcher iteration failed')
            except Exception:
                pass
        if _TRACK_WATCH_ENABLED and watch_db:
            try:
                _track_watch_tick(runtime_dir=watch_runtime, db_path=watch_db)
            except Exception:
                try:
                    app.logger.exception('track watcher iteration failed')
                except Exception:
                    pass
        time.sleep(1)


_map_vote_watch_lock = threading.Lock()
_map_vote_watch_thread = None


def _start_map_vote_watcher():
    global _map_vote_watch_thread
    with _map_vote_watch_lock:
        if _map_vote_watch_thread is not None and _map_vote_watch_thread.is_alive():
            return False
        try:
            existing_threads = list(threading.enumerate() or [])
        except Exception:
            existing_threads = []
        for existing in existing_threads:
            try:
                if (getattr(existing, 'name', '') == 'map-vote-watcher'
                        and existing.is_alive()):
                    _map_vote_watch_thread = existing
                    return False
            except Exception:
                continue
        thread = threading.Thread(
            target=_map_vote_watch, daemon=True, name='map-vote-watcher')
        _map_vote_watch_thread = thread
        thread.start()
        return True


_start_map_vote_watcher()


try:
    from . import game_admins
except ImportError:
    import game_admins

_game_admins_lock = threading.Lock()


@app.route('/api/p0/game-admins', methods=['GET', 'POST'])
@app.route('/api/p0/game-admins/<admin_id>', methods=['DELETE'])
def api_game_admins(admin_id=None):
    if not role_allows('admin'):
        return jsonify(success=False, error='Admin role required', code='forbidden'), 403
    path = os.path.join(SERVER_MODS_DIR, 'KunetskaEvents', 'admins.txt')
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
                audit_action(session.get('user'), 'game_admins.add', {'id': admin_id})
            else:
                if admin_id not in ids:
                    return jsonify(success=False, error='ID not found', code='not_found'), 404
                ids.remove(admin_id)
                game_admins.write_ids(path, ids)
                audit_action(session.get('user'), 'game_admins.remove', {'id': admin_id})
    else:
        ids = game_admins.read_ids(path)
    players, _, fresh = _read_players_file(include_identifiers=True)
    names = {str(p.get('beammp', '')): p['name'] for p in players} if fresh else {}
    return jsonify(success=True, admins=[{'id': value, 'name': names.get(value, '')} for value in ids], configured=bool(ids))


@app.route('/api/notify/settings', methods=['GET', 'POST'])
@app.route('/api/notify/status', methods=['GET'])
@app.route('/api/notify/test', methods=['POST'])
def api_notify():
    if not role_allows('admin'):
        return jsonify(success=False, error='Admin role required', code='forbidden'), 403
    if request.path.endswith('/status'):
        return jsonify(success=True, **notifier.status())
    if request.path.endswith('/test'):
        result = notifier.test()
        audit_action(session.get('user'), 'notify.test', {'success': result['success'], 'results': result['results']})
        result['status'] = notifier.status()
        return jsonify(result)
    if request.method == 'GET':
        return jsonify(success=True, settings=notifier.settings(), status=notifier.status())
    data = request.get_json(silent=True)
    try:
        settings = notifier.save(data)
    except (ValueError, TypeError) as exc:
        return jsonify(success=False, error=str(exc), code='invalid_settings'), 400
    audit_action(session.get('user'), 'notify.settings', {'updated': True})
    return jsonify(success=True, settings=settings, status=notifier.status())

try:
    from .audio_store import AudioStore, AudioError
except ImportError:
    from audio_store import AudioStore, AudioError

audio_store = AudioStore(os.path.join(_DASHBOARD_DIR, 'data', 'audio'), MODS_DIR)


def _audio_error(exc):
    return jsonify({'success': False, 'error': str(exc), 'code': exc.code}), exc.status


def _audio_json():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise AudioError('Expected a JSON object', 'invalid_request')
    return data


def _audio_admin():
    if not role_allows('admin'):
        raise AudioError('Admin role required', 'forbidden', 403)


def _audio_schedule(value):
    """Reserve the shared countdown for an interactive audio mutation."""
    if not _as_bool(value):
        return None, None
    return _begin_interactive_restart('restart')


@app.route('/api/audio/tracks', methods=['GET', 'POST'])
def api_audio_tracks():
    try:
        if request.method == 'GET':
            return jsonify(success=True, **audio_store.list())
        upload = request.files.get('file')
        if upload is None or not upload.filename:
            raise AudioError('File is required', 'missing_file')
        scheduled, conflict = _audio_schedule(request.form.get('restart'))
        if conflict:
            return conflict
        try:
            record, result = audio_store.add(upload.stream, upload.filename, request.form.get('target'),
                                             request.form.get('title', ''), _as_bool(request.form.get('replace')))
        except Exception:
            if scheduled:
                cancel_server_restart(scheduled.get('token'))
            raise
        return jsonify(success=True, track=record, empty=result['empty'],
                       restart_required=result['changed'], restart=scheduled)
    except AudioError as exc:
        return _audio_error(exc)


@app.post('/api/audio/tracks/delete')
def api_audio_delete():
    try:
        _audio_admin()
        data = _audio_json()
        scheduled, conflict = _audio_schedule(data.get('restart'))
        if conflict:
            return conflict
        try:
            result = audio_store.delete(data.get('id'))
        except Exception:
            if scheduled:
                cancel_server_restart(scheduled.get('token'))
            raise
        return jsonify(success=True, empty=result['empty'], restart=scheduled)
    except AudioError as exc:
        return _audio_error(exc)


@app.post('/api/audio/library/rebuild')
def api_audio_rebuild():
    try:
        data = _audio_json() if request.data else {}
        scheduled, conflict = _audio_schedule(data.get('restart'))
        if conflict:
            return conflict
        try:
            result = audio_store.rebuild()
        except Exception:
            if scheduled:
                cancel_server_restart(scheduled.get('token'))
            raise
        return jsonify(success=True, empty=result['empty'], zip=result['zip'],
                       restart_required=result['changed'], restart=scheduled)
    except AudioError as exc:
        return _audio_error(exc)


@app.post('/api/audio/library/clear')
def api_audio_clear():
    try:
        _audio_admin()
        data = _audio_json()
        if data.get('confirm') != 'clear':
            raise AudioError('Confirmation must be clear', 'confirmation_required')
        scheduled, conflict = _audio_schedule(data.get('restart'))
        if conflict:
            return conflict
        try:
            result = audio_store.clear()
        except Exception:
            if scheduled:
                cancel_server_restart(scheduled.get('token'))
            raise
        return jsonify(success=True, empty=result['empty'], restart=scheduled)
    except AudioError as exc:
        return _audio_error(exc)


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
