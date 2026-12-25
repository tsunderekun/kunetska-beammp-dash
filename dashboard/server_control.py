"""Server process control, restart scheduler, config, maps, time, chat and logs routes."""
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
try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib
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

_SERVER_PROCESS_CACHE = {'ts': 0.0, 'data': None}
_SERVER_PROCESS_LOCK = threading.Lock()
SERVER_PROCESS_CACHE_TTL = 1.5


def invalidate_server_process_cache():
    global _SERVER_PROCESS_CACHE
    _SERVER_PROCESS_CACHE = {'ts': 0.0, 'data': None}


def run_beammp_service(action, check=False):
    if action not in ('start', 'stop', 'restart'):
        raise ValueError('Invalid service action')
    if _dep.BEAMMP_CONTROL == 'supervisor':
        cmd = ['supervisorctl', '-c', '/etc/supervisor/conf.d/beammp.conf', action, 'beammp']
    else:
        cmd = ['systemctl', action, _dep.BEAMMP_SERVICE] if hasattr(os, 'geteuid') and os.geteuid() == 0 else ['sudo', '-n', 'systemctl', action, _dep.BEAMMP_SERVICE]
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
        english = _dep._events_language_from_settings() == 'en'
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
    _dep.app.logger.info('Delayed server restart fired (reason=%s)', reason)
    try:
        try:
            _dep.run_beammp_service('restart', check=True)
        except Exception as exc:
            _dep.app.logger.exception('Delayed server restart failed')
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
            players, _, fresh = _dep._read_players_file()
            _dep.notifier.emit('server.restart', {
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
        _dep.audit_action(_current_username(), action, detail)
    except Exception:
        pass


def _notify_backup_event(payload):
    """Push a backup event to the notifier; a broken webhook is not fatal."""
    try:
        _dep.notifier.emit('backup', payload)
    except Exception:
        pass


def _auto_backup_dir():
    """Directory that stores the dashboard backups."""
    return _dep.backups_directory(_dep._DASHBOARD_DIR)


def _auto_backup_before_restart(reason):
    """Snapshot the server before a panel-initiated restart.

    The restart never depends on the backup: a full disk or a missing file
    must not block the operator.  A failure is logged, audited and sent to
    the notifier, and the restart continues.
    """
    try:
        result = _dep.create_auto_backup(_dep.BEAMMP_DIR, _dep._auto_backup_dir(), reason)
    except Exception as exc:
        message = str(exc)[:300] or exc.__class__.__name__
        _dep.app.logger.warning('Automatic pre-restart backup failed (reason=%s): %s', reason, message)
        _audit_restart_event('backup.auto_failed', {'reason': reason, 'error': message})
        _notify_backup_event({'ok': False, 'auto': True, 'error': message})
        return None
    _dep.app.logger.info('Automatic pre-restart backup created: %s (reason=%s)',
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
        _dep._auto_backup_before_restart(reason)
    token, snapshot = _reserve_restart_slot(reason)
    if token is None:
        raise RestartScheduled(snapshot)

    players = None
    try:
        _players, _updated, fresh = _dep._read_players_file()
        players = len(_players) if fresh else None
    except Exception:
        players = None

    # A stopped server has nobody to warn; a running one must receive the
    # warning or the countdown is cancelled with a visible error.
    running = False
    try:
        running = bool(_dep.get_server_process().get('running'))
    except Exception:
        running = False
    if running:
        try:
            sent = bool(_dep.send_screen_command(
                'say ' + _restart_countdown_message(reason, players)))
        except Exception:
            _dep.app.logger.exception('Failed to announce delayed restart in chat')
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
EVENTS_STATE_IDLE_PHASES = ('idle', 'finished')

# Day lengths accepted by SET_DAY_LENGTH and offered by the dashboard.
TIME_DAY_LENGTH_DEFAULT = 1800
TIME_DAY_LENGTH_OPTIONS = (900, 1800, 7200, 86400)


def _time_server_running():
    """True when the BeamMP process is running; unknown counts as running."""
    getter = getattr(_dep, 'get_server_process', None)
    if not callable(getter):
        return True
    try:
        info = getter()
    except Exception:
        return False
    if isinstance(info, dict):
        return bool(info.get('running'))
    return bool(info)


def get_time_state():
    """Read time state published by KunetskaEvents, with freshness metadata."""
    state = {}
    stale = True
    try:
        st = os.stat(_dep.EVENTS_STATE_PATH)
        stale = time.time() - st.st_mtime > EVENTS_STATE_STALE_SECONDS
        with open(_dep.EVENTS_STATE_PATH, 'r', encoding='utf-8') as f:
            loaded = json.load(f)
        if isinstance(loaded, dict):
            state = loaded
    except Exception:
        pass
    raw_time = state.get('time')
    valid_time = isinstance(raw_time, str) and re.fullmatch(
        r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', raw_time) is not None
    # In idle/finished state.json is only rewritten when something changes
    # (including the clock string), so an old mtime is normal there.  Active
    # phases keep a ~1-2 s heartbeat; a stale active snapshot means the plugin
    # stopped writing.  Either way a stopped server makes time unavailable.
    phase = state.get('phase')
    idle_like = isinstance(phase, str) and phase in EVENTS_STATE_IDLE_PHASES
    fresh_ok = (not stale) or idle_like
    server_running = _time_server_running()
    # The mod may explicitly report that the clocks are not initialised yet.
    # A stale active or malformed snapshot still wins over that flag.
    available = bool(
        valid_time and server_running and fresh_ok
        and _dep._as_bool(state.get('time_available'), True)
    )
    frozen = _dep._as_bool(state.get('time_frozen', state.get('frozen')), False)
    day_length = _dep._safe_int(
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
        'module_enabled': _dep._as_bool(state.get('time_module'), True),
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
        st = os.stat(_dep.EVENTS_PLAYERS_PATH)
        with open(_dep.EVENTS_PLAYERS_PATH, 'r', encoding='utf-8') as f:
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
    players, _updated, fresh = _dep._read_players_file()
    if fresh:
        return len(players), 'players_file'
    state = _dep._read_events_state()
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
        return parse_toml_simple(_dep.CONFIG_PATH)
    except Exception:
        return {}


def server_display_name(default='Kunetska BeamMP'):
    """BeamMP server name for generated scripts, flattened to one safe line."""
    try:
        raw = _dep.get_server_config().get('Name')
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
        for entry in _dep.scan_mod_maps():
            if entry.get('enabled'):
                paths.add(entry['path'])
    except Exception:
        _dep.app.logger.exception('map list failed while validating map path')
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
        _dep._atomic_write_text(filepath, new_content)
    except OSError:
        return False
    return True


def scan_mod_maps():
    mod_maps = []
    try:
        entries = _dep._get_map_preview_index()
    except Exception:
        _dep.app.logger.exception('map preview index failed')
        entries = []
    for entry in entries:
        folder_name = entry['level_key']
        clean_name = folder_name.replace('_', ' ').title()
        has_preview = bool(entry.get('preview'))
        mod_maps.append({
            'name': f"{clean_name} ({entry['zip']})",
            'path': '/' + entry['member_path'],
            'type': 'mod',
            'enabled': os.path.normcase(entry['directory']) == os.path.normcase(_dep.MODS_DIR),
            'mod_file': entry['zip'],
            'has_preview': has_preview,
            'preview_url': _dep._preview_url(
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
            mod_maps = _dep.scan_mod_maps()
        except Exception:
            _dep.app.logger.warning('map options: mod map scan failed', exc_info=True)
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
                current_map = _dep.get_server_config().get('Map', '')
            except Exception:
                current_map = ''
        current_path = _map_option_field(current_map, 256)
        if mod_maps is None:
            try:
                mod_maps = _dep.scan_mod_maps()
            except Exception:
                _dep.app.logger.warning('map options: mod map scan failed', exc_info=True)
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
        path = _dep._events_runtime_path('map_options.txt', 'map_options.txt')
        _dep._atomic_write_text(path, '\n'.join(lines) + '\n')
        try:
            _dep._track_publish_for_map_options(
                current_path, current_name, options=options, mod_maps=mod_maps)
        except Exception:
            _dep.app.logger.warning('track context publish after map options failed',
                               exc_info=True)
        return True
    except Exception:
        try:
            _dep.app.logger.warning('map options write failed', exc_info=True)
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
    previous_map = str(_dep.get_server_config().get('Map', '') or '').strip()
    scheduled = None
    if restart:
        scheduled, conflict = _dep._begin_interactive_restart(reason)
        if conflict:
            return {'ok': False, 'stage': 'conflict', 'conflict': conflict,
                    'previous_map': previous_map}
    if not _dep.set_toml_key(_dep.CONFIG_PATH, 'Map', map_path):
        if scheduled:
            _dep.cancel_server_restart(scheduled.get('token'))
        return {'ok': False, 'stage': 'write',
                'error': 'Не удалось записать карту в ServerConfig.toml',
                'previous_map': previous_map}
    try:
        _dep._sync_events_winter_settings()
    except Exception:
        _dep.app.logger.exception('Failed to sync winter_tires after map change')
    # A finish picked on map A is meaningless on map B: the coordinates point
    # somewhere hundreds of metres in the air there and the race cannot be
    # finished. Dropping the saved point with the map change keeps maps apart.
    finish_cleared = False
    if map_path != previous_map:
        finish_cleared = _dep.clear_events_finish()
    _dep.write_map_options(map_path)
    return {
        'ok': True,
        'current_map': map_path,
        'restart': scheduled,
        'finish_cleared': finish_cleared,
        'previous_map': previous_map,
    }


def get_disk_info():
    usage = shutil.disk_usage(_dep.BEAMMP_DIR)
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

@app.route('/api/server/action', methods=['POST'])
def api_server_action():
    # Power control over the BeamMP server is admin-only.
    denied = _dep.admin_required()
    if denied:
        return denied
    data, error = _dep._request_json_dict()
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
        snapshot, conflict = _dep._begin_interactive_restart('restart')
        if conflict:
            return conflict
        _dep.audit_action(session.get('user'), 'server.restart_scheduled', {
            'reason': snapshot['reason'], 'seconds': snapshot['seconds_total']})
        return jsonify({'success': True, 'action': 'restart', 'restart': snapshot})
    try:
        _dep.run_beammp_service(action, check=True)
        if action == 'start' and not _dep.events_language_configured():
            # First start on a fresh install: tell the mod which language to
            # use before it has a saved settings.txt value.
            _dep.send_events_cmd('SET_LANGUAGE|' + _dep.EVENTS_LANGUAGE_DEFAULT)
        try:
            players, _, fresh = _dep._read_players_file()
            _dep.notifier.emit('server.' + action, {'action': action, 'players': len(players) if fresh else None})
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
    denied = _dep.admin_required()
    if denied:
        return denied
    data, error = _dep._request_json_dict()
    if error:
        return error
    snapshot, conflict = _dep._begin_interactive_restart(str(data.get('reason') or 'restart')[:40])
    if conflict:
        return conflict
    _dep.audit_action(session.get('user'), 'server.restart_scheduled', {
        'reason': snapshot['reason'], 'seconds': snapshot['seconds_total']})
    return jsonify({'success': True, 'restart': snapshot})


@app.route('/api/server/restart-schedule/cancel', methods=['POST'])
def api_server_restart_cancel():
    denied = _dep.admin_required()
    if denied:
        return denied
    data = request.get_json(silent=True)
    token = data.get('token') if isinstance(data, dict) else None
    cancelled, snapshot = _dep.cancel_server_restart(token)
    if cancelled:
        _dep.audit_action(session.get('user'), 'server.restart_cancelled', {})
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
    # GET must stay read-only: map_options.txt is published at startup, on
    # map change (POST /api/maps/set or the in-game vote watcher).
    config = parse_toml_simple(_dep.CONFIG_PATH)
    try:
        mod_maps = _dep.scan_mod_maps()
    except Exception:
        _dep.app.logger.warning('mod map scan failed', exc_info=True)
        mod_maps = []
    return jsonify({
        'current_map': config.get('Map', ''),
        'stock_maps': [_dep._stock_map_item(item) for item in STOCK_MAPS],
        'mod_maps': mod_maps
    })


@app.route('/api/maps/preview')
def api_maps_preview():
    level_key = (request.args.get('key') or '').strip()
    zip_name = (request.args.get('file') or '').strip()
    if not _dep._is_safe_level_key(level_key):
        return jsonify({'error': 'no preview'}), 404

    if zip_name:
        if not _dep._is_plain_zip_name(zip_name):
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
            entry = _dep._find_map_index_entry(
                level_key, directory=directory, zip_name=zip_name)
        except Exception:
            _dep.app.logger.exception('map preview index failed')
            entry = None
        if not entry:
            return jsonify({'error': 'no preview'}), 404
        try:
            response = _dep._serve_zip_preview(
                os.path.join(directory, zip_name), entry,
                entry['preview'], _dep.MAP_PREVIEW_MAX_BYTES)
        except Exception:
            _dep.app.logger.exception('map preview read failed')
            response = None
        if response is None:
            return jsonify({'error': 'no preview'}), 404
        return response

    # Stock map previews come from dashboard/static/map-previews/<key>.jpg.
    preview_path = _dep._stock_map_preview_path(level_key)
    if preview_path:
        try:
            response = _dep._serve_static_preview(preview_path)
        except Exception:
            _dep.app.logger.exception('stock map preview read failed')
            response = None
        if response is not None:
            return response

    # Otherwise search mod zips (active first, then disabled).
    try:
        entry = _dep._find_map_index_entry(level_key)
    except Exception:
        _dep.app.logger.exception('map preview index failed')
        entry = None
    if not entry:
        return jsonify({'error': 'no preview'}), 404
    try:
        response = _dep._serve_zip_preview(
            os.path.join(entry['directory'], entry['zip']), entry,
            entry['preview'], _dep.MAP_PREVIEW_MAX_BYTES)
    except Exception:
        _dep.app.logger.exception('map preview read failed')
        response = None
    if response is None:
        return jsonify({'error': 'no preview'}), 404
    return response

@app.route('/api/maps/set', methods=['POST'])
def api_maps_set():
    data, error = _dep._request_json_dict()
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
    if map_path not in _dep._known_enabled_map_paths():
        return jsonify({
            'error': ('Карта не найдена среди стандартных или включённых модовых карт. '
                      'Включите мод или укажите существующий путь.')
        }), 400
    restart = _dep._as_bool(data.get('restart', True), True)
    result = _dep.apply_map_change(map_path, restart=restart, reason='map')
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
    data, error = _dep._request_json_dict()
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
    if not _dep.send_events_cmd(cmd):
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
        subprocess.run(['screen', '-S', _dep.BEAMMP_SCREEN, '-X', 'stuff', text + '\n'], check=True)
        return True
    except Exception:
        _dep.app.logger.exception('Failed to send command to BeamMP screen')
        return False


@app.route('/api/chat', methods=['POST'])
def api_chat():
    data, error = _dep._request_json_dict()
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
    if not _dep.send_screen_command(f"say {msg}"):
        return jsonify({'error': 'Не удалось отправить сообщение'}), 500
    return jsonify({'success': True})

# ----------------- LOGS, CONSOLE & CONFIG ----------------- #

@app.route('/api/logs')
def api_logs():
    if not _dep.role_allows('operator'):
        return jsonify({'error': 'Operator or admin role required'}), 403
    lines_req = request.args.get('lines', 150, type=int)
    if lines_req is None:
        lines_req = 150
    lines_req = max(1, min(5000, lines_req))
    lines = []
    if os.path.exists(_dep.LOG_PATH):
        try:
            out = subprocess.check_output(['tail', '-n', str(lines_req), _dep.LOG_PATH], text=True, errors='replace')
            lines = out.splitlines()
        except Exception:
            pass
    return jsonify({'lines': lines})

@app.route('/api/console', methods=['POST'])
def api_console():
    # Console commands reach the BeamMP server process: admin-only.
    denied = _dep.admin_required()
    if denied:
        return denied
    data, error = _dep._request_json_dict()
    if error:
        return error
    cmd = data.get('command', '')
    if not isinstance(cmd, str):
        return jsonify({'error': 'Command must be a string'}), 400
    cmd = cmd.strip()
    if not cmd:
        return jsonify({'error': 'Empty command'}), 400
    if not _dep.send_screen_command(cmd):
        return jsonify({'error': 'Failed to send command'}), 500
    return jsonify({'success': True})


@app.route('/api/config', methods=['GET', 'POST'])
def api_config():
    # ServerConfig.toml holds the BeamMP AuthKey and server-wide settings:
    # admin-only for both reading and writing.
    denied = _dep.admin_required()
    if denied:
        return denied
    if request.method == 'GET':
        content = ""
        if os.path.exists(_dep.CONFIG_PATH):
            with open(_dep.CONFIG_PATH, 'r', encoding='utf-8') as f:
                content = f.read()
        return jsonify({'content': content})
    else:
        data, error = _dep._request_json_dict()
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
        restart = _dep._as_bool(data.get('restart'), False)
        scheduled = None
        if restart:
            scheduled, conflict = _dep._begin_interactive_restart('config')
            if conflict:
                return conflict
        try:
            os.makedirs(os.path.dirname(_dep.CONFIG_PATH), exist_ok=True)
            backup_path = None
            if os.path.exists(_dep.CONFIG_PATH):
                backup_path = _dep.CONFIG_PATH + '.backup-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f')
                shutil.copy2(_dep.CONFIG_PATH, backup_path)
            _dep._atomic_write_text(_dep.CONFIG_PATH, content)
        except OSError:
            if scheduled:
                _dep.cancel_server_restart(scheduled.get('token'))
            _dep.app.logger.exception('Failed to write ServerConfig.toml')
            return jsonify({'error': 'Не удалось сохранить конфигурацию'}), 500
        return jsonify({'success': True, 'backup_path': backup_path, 'restart': scheduled})


def register(flask_app, deps):
    global _dep
    _dep = deps
    for rule, options, view in app.rules:
        flask_app.add_url_rule(rule, endpoint=view.__name__, view_func=view, **options)
