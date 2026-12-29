"""P0 calendar events, queued race starts and scheduler ticks."""
import json
import os
import re
import time
import threading
from datetime import datetime

from flask import jsonify, request, session

try:
    from . import p0_core as core
    from . import race_configs
    from . import events_state as events_state_mod
except ImportError:
    import p0_core as core
    import race_configs
    import events_state as events_state_mod


_CALENDAR_RUN_LOCK = threading.Lock()
# Allow changes during announcements and server checks, up to the start decision.
_CALENDAR_FLAG_LOCK = threading.Lock()
_CALENDAR_START_PENDING_UNTIL = 0
_CALENDAR_START_PENDING_SIGNATURE = None
_CALENDAR_FORMATS = ('sprint', 'drag', 'rally', 'ring', 'derby', 'heat_final')
_CALENDAR_KINDS = ('race', 'free_roam', 'custom')


def calendar_online_count(runtime):
    """Fresh online player count for opt-in calendar auto-start.

    Unknown or unusable data counts as zero so the event waits instead of
    starting on a stale players snapshot.
    """
    if runtime.online_count is None:
        return 0
    try:
        value = runtime.online_count()
    except Exception:
        return 0
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0
    return value


def calendar_events_state(runtime, now=None):
    """Freshness/process view of state.json shared by calendar and proposals."""
    return events_state_mod.read_events_state(runtime, now=now)


def calendar_phase(runtime):
    """Effective race phase; a stale active phase is reported as unknown."""
    return calendar_events_state(runtime).phase


def _calendar_unavailable(runtime):
    """Return ``(code, message, phase, raw_phase)`` when a race cannot start.

    ``server_down`` and ``state_stale`` are transient: callers must keep the
    calendar event pending instead of marking it started/error/missed.
    """
    state = calendar_events_state(runtime)
    if not state.server_running:
        return ('server_down', 'Server is not running', state.phase,
                state.raw_phase)
    if state.stale_phase or state.phase in (None, 'unknown'):
        return ('state_stale',
                'Server race state is stale or unavailable (phase: unknown)',
                state.phase, state.raw_phase)
    if state.phase not in events_state_mod.IDLE_PHASES:
        return ('busy', 'A race is already active (phase: %s)' % state.phase,
                state.phase, state.raw_phase)
    return None


def calendar_state_signature(runtime):
    try:
        stat = os.stat(runtime.events_state_path)
        return (stat.st_mtime_ns, stat.st_size)
    except OSError:
        return None


def clear_calendar_start_pending():
    global _CALENDAR_START_PENDING_UNTIL, _CALENDAR_START_PENDING_SIGNATURE
    _CALENDAR_START_PENDING_UNTIL = 0
    _CALENDAR_START_PENDING_SIGNATURE = None


def calendar_start_is_pending(runtime, now=None):
    global _CALENDAR_START_PENDING_UNTIL, _CALENDAR_START_PENDING_SIGNATURE
    now = int(time.time()) if now is None else int(now)
    if not _CALENDAR_START_PENDING_UNTIL:
        return False
    if _CALENDAR_START_PENDING_UNTIL <= now:
        clear_calendar_start_pending()
        return False
    phase = calendar_phase(runtime)
    if phase not in ('idle', 'finished'):
        clear_calendar_start_pending()
        return False
    # The queued start may already have run (including a very short race
    # that started and stopped between polls). A phase change or a rewrite
    # of state.json while the phase is idle/finished means the pending
    # transition has completed, so the queue flag must not keep rejecting
    # scenario and calendar starts for the full two-minute window.
    signature = _CALENDAR_START_PENDING_SIGNATURE
    if isinstance(signature, tuple) and len(signature) == 2:
        baseline_phase, baseline_stat = signature
        if baseline_phase is not None and phase is not None and phase != baseline_phase:
            clear_calendar_start_pending()
            return False
        current_stat = calendar_state_signature(runtime)
        if baseline_stat is not None and current_stat is not None and current_stat != baseline_stat:
            clear_calendar_start_pending()
            return False
    return True


def calendar_apply_and_start(runtime, config, preset_id=None):
    global _CALENDAR_START_PENDING_UNTIL, _CALENDAR_START_PENDING_SIGNATURE
    if runtime.apply_race_preset_config is None or runtime.start_event_action is None:
        return {'success': False, 'error': 'Race start is unavailable'}, 503
    result, status = runtime.apply_race_preset_config(config)
    if status >= 400:
        return {'success': False, 'stage': 'apply',
                'error': (result or {}).get('error', 'Preset apply failed')}, status
    applied_config = result.get('config', config) if isinstance(result, dict) else config
    # Derby is a race format now: one start action covers every format and
    # the plugin picks the mode from race_format.
    action = 'start_race'
    start_result, start_status = runtime.start_event_action(action)
    if start_status >= 400:
        payload = {'success': False, 'stage': 'start',
                   'error': (start_result or {}).get('error', 'Race start failed'),
                   'applied': True, 'config': applied_config}
        if isinstance(start_result, dict) and start_result.get('code'):
            payload['code'] = start_result['code']
        return payload, start_status
    _CALENDAR_START_PENDING_UNTIL = int(time.time()) + 120
    _CALENDAR_START_PENDING_SIGNATURE = (calendar_phase(runtime), calendar_state_signature(runtime))
    return {'success': True, 'queued': True, 'action': action,
            'preset_id': preset_id, 'config': applied_config}, start_status


def _validated_snapshot_config(raw, label='Race config is invalid'):
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            raise ValueError(label)
    else:
        parsed = raw
    if not isinstance(parsed, dict):
        raise ValueError(label)
    try:
        return race_configs.normalize_config(
            race_configs.clean_legacy_config(parsed))
    except ValueError:
        raise ValueError(label)


def calendar_config_for_event(runtime, event):
    if (event.get('kind') or 'race') != 'race':
        raise ValueError('Only race calendar events have a race config')
    event_format = event.get('format')
    if event_format not in _CALENDAR_FORMATS:
        raise ValueError('format must be one of: ' + ', '.join(_CALENDAR_FORMATS))
    snapshot = event.get('config_json')
    if isinstance(snapshot, str) and snapshot.strip():
        config = _validated_snapshot_config(snapshot)
    elif event.get('preset_id') is not None:
        # Legacy calendar rows without a snapshot fall back to the preset.
        with core._connect(runtime.db_path) as conn:
            preset = conn.execute('SELECT config FROM race_presets WHERE id=?',
                                  (event['preset_id'],)).fetchone()
        if not preset:
            raise LookupError('Selected race preset no longer exists')
        config = _validated_snapshot_config(preset['config'],
                                            'Race preset config is invalid')
    else:
        # Legacy format-only rows predate config snapshots.
        config = {'race_format': event_format}
    # Calendar's format is the event's mode contract; keep it authoritative.
    config = dict(config)
    config['race_format'] = event_format
    return config


def calendar_start_event(runtime, event, username, source):
    db_path = runtime.db_path
    kind = event.get('kind') or 'race'
    action_name = 'calendar.' + ('run' if source == 'manual' else 'start')
    if kind != 'race':
        # Informational events never touch the race pipeline or its phase
        # checks; they only flip to started and optionally announce.
        with core._DB_LOCK, core._connect(db_path) as conn:
            conn.execute("UPDATE race_events SET status='started',started_at=?,error=NULL WHERE id=?",
                         (int(time.time()), event['id']))
        announce_min = core._number(event.get('announce_min'), 0, True) or 0
        should_announce = (source == 'manual' or
                           (source == 'scheduler' and announce_min == 0))
        announced = False
        announce_error = None
        if should_announce and runtime.announce_event:
            try:
                runtime.announce_event(event)
                announced = True
            except Exception as exc:
                announce_error = str(exc)[:200]
        with core._DB_LOCK, core._connect(db_path) as conn:
            if announce_error:
                core._audit(conn, username, 'calendar.announce_error',
                            {'id': event['id'], 'error': announce_error})
            detail = {'id': event['id'], 'result': 'started', 'kind': kind,
                      'announced': announced}
            if announce_error:
                detail['error'] = announce_error
            core._audit(conn, username, action_name, detail)
        return {'success': True, 'kind': kind, 'started': True,
                'announced': announced}, 200
    unavailable = _calendar_unavailable(runtime)
    if unavailable is not None:
        code, message, phase, raw_phase = unavailable
        with core._DB_LOCK, core._connect(db_path) as conn:
            detail = {'id': event['id'], 'result': code}
            if code == 'busy':
                detail['phase'] = phase
            else:
                detail['phase'] = raw_phase
            core._audit(conn, username, 'calendar.' + ('run' if source == 'manual' else 'start'),
                        detail)
        if code == 'busy':
            return {'success': False, 'error': message}, 409
        return {'success': False, 'error': message, 'code': code}, 409
    if calendar_start_is_pending(runtime):
        message = 'A race start is already queued'
        with core._DB_LOCK, core._connect(db_path) as conn:
            core._audit(conn, username, 'calendar.' + ('run' if source == 'manual' else 'start'),
                        {'id': event['id'], 'result': 'busy', 'error': message})
        return {'success': False, 'error': message}, 409
    try:
        config = calendar_config_for_event(runtime, event)
    except LookupError as exc:
        with core._DB_LOCK, core._connect(db_path) as conn:
            conn.execute("UPDATE race_events SET status='error',error=? WHERE id=?",
                         (str(exc)[:300], event['id']))
            core._audit(conn, username, 'calendar.error', {'id': event['id'], 'error': str(exc)[:200]})
        return {'success': False, 'error': str(exc)}, 404
    except ValueError as exc:
        with core._DB_LOCK, core._connect(db_path) as conn:
            conn.execute("UPDATE race_events SET status='error',error=? WHERE id=?",
                         (str(exc)[:300], event['id']))
            core._audit(conn, username, 'calendar.error', {'id': event['id'], 'error': str(exc)[:200]})
        return {'success': False, 'error': str(exc)}, 422
    result, status = calendar_apply_and_start(runtime, config, event.get('preset_id'))
    transient_code = None
    if status >= 400 and isinstance(result, dict):
        if result.get('code') in ('server_down', 'state_stale'):
            transient_code = result['code']
    with core._DB_LOCK, core._connect(db_path) as conn:
        if status < 400:
            conn.execute("UPDATE race_events SET status='started',started_at=COALESCE(started_at,?),error=NULL WHERE id=?",
                         (int(time.time()), event['id']))
        elif transient_code:
            # Server went down between the pre-check and the command: keep
            # the event pending so it is not lost as a failed/missed start.
            conn.execute("UPDATE race_events SET error=? WHERE id=? AND status='pending'",
                         (str(result.get('error', 'Race start failed'))[:300], event['id']))
        else:
            conn.execute("UPDATE race_events SET status='error',error=? WHERE id=?",
                         (str(result.get('error', 'Race start failed'))[:300], event['id']))
        audit_result = ('started' if status < 400 else
                        (transient_code or 'error'))
        core._audit(conn, username, 'calendar.' + ('run' if source == 'manual' else 'start'),
                    {'id': event['id'], 'result': audit_result,
                     'action': result.get('action'), 'error': result.get('error'),
                     'auto': bool(event.get('auto_start'))})
    return result, status


def calendar_record(row):
    item = dict(row)
    item['preset_id'] = int(item['preset_id']) if item.get('preset_id') is not None else None
    item['kind'] = item.get('kind') or 'race'
    item['config_id'] = item.get('config_id')
    item['config_name'] = item.get('config_name') or ''
    description = item.get('description')
    item['description'] = description if isinstance(description, str) else ''
    item['ends_at'] = int(item['ends_at']) if item.get('ends_at') is not None else None
    item['auto_start'] = bool(int(item.get('auto_start') or 0))
    return item


def _calendar_time(value):
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text.replace('Z', '+00:00'))
            return int(parsed.timestamp())
        except ValueError:
            return core._number(value, None, True)
    return core._number(value, None, True)


def calendar_tick(runtime, now):
    db_path = runtime.db_path
    if not _CALENDAR_RUN_LOCK.acquire(blocking=False):
        return
    try:
        with core._DB_LOCK, core._connect(db_path) as conn:
            expired = [dict(row) for row in conn.execute(
                "SELECT id,kind FROM race_events WHERE status='started' "
                "AND ends_at IS NOT NULL AND ends_at<=? ORDER BY id", (int(now),))]
            for event in expired:
                updated = conn.execute(
                    "UPDATE race_events SET status='ended',error=NULL WHERE id=? AND status='started'",
                    (event['id'],)).rowcount
                if updated:
                    core._audit(conn, 'scheduler', 'calendar.end',
                                {'id': event['id'], 'kind': event['kind'] or 'race'})
            pending = [calendar_record(row) for row in conn.execute(
                "SELECT * FROM race_events WHERE status='pending' ORDER BY starts_at,id")]
        # Advance announcements for every pending event, regardless of kind.
        for event in pending:
            event_id = event['id']
            announce_at = event['starts_at'] - event['announce_min'] * 60
            announcement_key = 'calendar_announced:' + str(event_id)
            if event['announce_min'] > 0 and announce_at <= now:
                with core._DB_LOCK, core._connect(db_path) as conn:
                    already = core._setting(conn, announcement_key) == '1'
                if not already and runtime.announce_event:
                    try:
                        runtime.announce_event(event)
                        with core._DB_LOCK, core._connect(db_path) as conn:
                            core._set_setting(conn, announcement_key, '1')
                            core._audit(conn, 'scheduler', 'calendar.announce', {'id': event_id})
                    except Exception as exc:
                        with core._DB_LOCK, core._connect(db_path) as conn:
                            core._audit(conn, 'scheduler', 'calendar.announce_error',
                                        {'id': event_id, 'error': str(exc)[:200]})
        # Informational events start independently of race phase/pending
        # start, and several may start in the same tick.
        for event in pending:
            if event['starts_at'] > now or event['kind'] == 'race':
                continue
            calendar_start_event(runtime, event, 'scheduler', 'scheduler')
        # Manual races still get their announcement but never consume a scheduler turn.
        for event in pending:
            if event['starts_at'] > now or event['kind'] != 'race' or not event['auto_start']:
                continue
            event_id = event['id']
            race_state = calendar_events_state(runtime)
            phase = race_state.phase
            wait_reason = None
            if not race_state.server_running:
                wait_reason = 'server_down'
            elif race_state.stale_phase or phase in (None, 'unknown'):
                wait_reason = 'state_stale'
            idle = phase in events_state_mod.IDLE_PHASES
            online = calendar_online_count(runtime) if idle and not wait_reason else 0
            with _CALENDAR_FLAG_LOCK:
                # The operator may have disabled auto-start since we read the list.
                with core._DB_LOCK, core._connect(db_path) as conn:
                    if not conn.execute(
                        "SELECT 1 FROM race_events WHERE id=? AND status='pending' AND auto_start=1",
                        (event_id,)
                    ).fetchone():
                        continue
                    if wait_reason:
                        wait_key = 'calendar_wait_%s:%d' % (wait_reason, event_id)
                        if core._setting(conn, wait_key) != '1':
                            core._set_setting(conn, wait_key, '1')
                            core._audit(conn, 'scheduler', 'calendar.wait_server',
                                        {'id': event_id, 'reason': wait_reason,
                                         'phase': race_state.raw_phase})
                        break
                    if not idle:
                        conn.execute("UPDATE race_events SET status='missed',error=? WHERE id=? AND status='pending'",
                                     ('Server busy at scheduled start (phase: %s)' % (phase or 'unknown'), event_id))
                        core._audit(conn, 'scheduler', 'calendar.missed', {'id': event_id, 'phase': phase})
                        break
                    if online < 2:
                        wait_key = 'calendar_wait_players:' + str(event_id)
                        if core._setting(conn, wait_key) != '1':
                            core._set_setting(conn, wait_key, '1')
                            core._audit(conn, 'scheduler', 'calendar.wait_players',
                                        {'id': event_id, 'online': online, 'min': 2})
                        continue
                if calendar_start_is_pending(runtime, now):
                    break
                calendar_start_event(runtime, event, 'scheduler', 'scheduler')
            # At most one due race start is queued per scheduler tick.
            break
    finally:
        _CALENDAR_RUN_LOCK.release()


def register_calendar_routes(app, runtime):
    db_path = runtime.db_path

    @app.get('/api/p0/calendar')
    @runtime.p0_endpoint
    def p0_calendar_list():
        with core._connect(db_path) as conn:
            rows = [calendar_record(row) for row in conn.execute(
                'SELECT * FROM race_events ORDER BY starts_at,id')]
        return jsonify({'success': True, 'events': rows})

    @app.post('/api/p0/calendar')
    @runtime.p0_endpoint(mutate=True)
    def p0_calendar_create():
        data = core._json_body()
        title = core._name(data.get('title'))
        starts_at = _calendar_time(data.get('starts_at'))
        raw_ends_at = data.get('ends_at')
        ends_at = None
        if raw_ends_at is not None:
            ends_at = _calendar_time(raw_ends_at)
            if ends_at is None or ends_at <= 0:
                raise ValueError('ends_at must be a valid timestamp or ISO date/time')
        kind = data.get('kind')
        if kind is None:
            kind = 'race'
        raw_description = data.get('description')
        if raw_description is None:
            description = ''
        elif not isinstance(raw_description, str):
            raise ValueError('description must be a string')
        else:
            description = re.sub(r'\s+', ' ', raw_description).strip()
        raw_auto_start = data.get('auto_start', False)
        if isinstance(raw_auto_start, bool):
            auto_start = raw_auto_start
        elif isinstance(raw_auto_start, int) and raw_auto_start in (0, 1):
            auto_start = bool(raw_auto_start)
        else:
            raise ValueError('auto_start must be a boolean')
        announce_min = core._number(data.get('announce_min', 0), None, True)
        if not isinstance(kind, str) or kind not in _CALENDAR_KINDS:
            raise ValueError('kind must be one of: ' + ', '.join(_CALENDAR_KINDS))
        if kind != 'race':
            # Auto-start is a race-only option; informational events ignore it
            # the same way they already ignore preset_id and format.
            auto_start = False
        if not title or len(title) > 120:
            raise ValueError('title must be 1–120 characters')
        if starts_at is None or starts_at <= 0:
            raise ValueError('starts_at must be a valid timestamp or ISO date/time')
        if ends_at is not None and ends_at <= starts_at:
            raise ValueError('ends_at must be after starts_at')
        if announce_min is None or announce_min < 0 or announce_min > 10080:
            raise ValueError('announce_min must be between 0 and 10080')
        if len(description) > 500:
            raise ValueError('description must be 500 characters or fewer')
        if kind == 'race':
            reference = data.get('config_id')
            if reference is None:
                reference = data.get('preset_id')
            if reference is None or (isinstance(reference, str) and not reference.strip()):
                raise ValueError('config_id is required for race events')
            record, resolve_error = race_configs.resolve_config(db_path, reference)
            if resolve_error == 'invalid_config':
                raise ValueError('Race config is invalid')
            if resolve_error or record is None:
                raise ValueError('Race config not found')
            config_snapshot = record['config']
            event_format = config_snapshot.get('race_format', 'sprint')
            if event_format not in _CALENDAR_FORMATS:
                raise ValueError('format must be one of: ' + ', '.join(_CALENDAR_FORMATS))
            preset_id = race_configs.preset_id_int(record)
            config_id_value = race_configs.config_id_string(record)
            config_name_value = record['name']
            config_json_value = json.dumps(
                config_snapshot, ensure_ascii=False, separators=(',', ':'))
        else:
            # Free roam and custom events are informational: config/format
            # inputs are ignored and the format mirrors the kind.
            preset_id = None
            event_format = kind
            config_id_value = None
            config_name_value = ''
            config_json_value = None

        now = int(time.time())
        with core._DB_LOCK, core._connect(db_path) as conn:
            cursor = conn.execute('''INSERT INTO race_events
                (title,starts_at,ends_at,preset_id,format,kind,description,status,announce_min,auto_start,
                 config_id,config_name,config_json,created_at,created_by)
                VALUES(?,?,?,?,?,?,?,'pending',?,?,?,?,?,?,?)''',
                (title, starts_at, ends_at, preset_id, event_format, kind, description,
                 announce_min, 1 if auto_start else 0, config_id_value, config_name_value,
                 config_json_value, now, session['user']))
            event_id = cursor.lastrowid
            row = conn.execute('SELECT * FROM race_events WHERE id=?', (event_id,)).fetchone()
            core._audit(conn, session['user'], 'calendar.create', {
                'id': event_id, 'preset_id': preset_id, 'config_id': config_id_value,
                'config_name': config_name_value,
                'format': event_format, 'kind': kind, 'description': description,
                'starts_at': starts_at, 'ends_at': ends_at, 'auto_start': auto_start})
        return jsonify({'success': True, 'event': calendar_record(row)}), 201

    @app.delete('/api/p0/calendar/<int:event_id>')
    @runtime.p0_endpoint(admin=True, mutate=True)
    def p0_calendar_delete(event_id):
        with core._DB_LOCK, core._connect(db_path) as conn:
            row = conn.execute('SELECT title,status FROM race_events WHERE id=?', (event_id,)).fetchone()
            if not row:
                return core._response_error('Calendar event not found', 404)
            conn.execute('DELETE FROM race_events WHERE id=?', (event_id,))
            conn.execute('DELETE FROM settings WHERE key IN (?,?,?,?)',
                         ('calendar_announced:' + str(event_id), 'calendar_wait_players:' + str(event_id),
                          'calendar_wait_server:' + str(event_id), 'calendar_wait_state_stale:' + str(event_id)))
            core._audit(conn, session['user'], 'calendar.delete', {'id': event_id, 'title': row['title']})
        return jsonify({'success': True, 'id': event_id})

    @app.post('/api/p0/calendar/<int:event_id>/cancel')
    @runtime.p0_endpoint(mutate=True)
    def p0_calendar_cancel(event_id):
        with core._DB_LOCK, core._connect(db_path) as conn:
            row = conn.execute('SELECT status FROM race_events WHERE id=?', (event_id,)).fetchone()
            if not row:
                return core._response_error('Calendar event not found', 404)
            if row['status'] != 'pending':
                return core._response_error('Only pending calendar events can be cancelled', 409)
            conn.execute("UPDATE race_events SET status='cancelled',error=NULL WHERE id=?", (event_id,))
            conn.execute('DELETE FROM settings WHERE key IN (?,?,?,?)',
                         ('calendar_announced:' + str(event_id), 'calendar_wait_players:' + str(event_id),
                          'calendar_wait_server:' + str(event_id), 'calendar_wait_state_stale:' + str(event_id)))
            core._audit(conn, session['user'], 'calendar.cancel', {'id': event_id})
        return jsonify({'success': True, 'id': event_id, 'status': 'cancelled'})

    @app.post('/api/p0/calendar/<int:event_id>/auto-start')
    @runtime.p0_endpoint(mutate=True)
    def p0_calendar_auto_start(event_id):
        data = core._json_body()
        if 'auto_start' not in data:
            raise ValueError('auto_start is required')
        raw = data.get('auto_start')
        if isinstance(raw, bool):
            auto_start = raw
        elif isinstance(raw, int) and raw in (0, 1):
            auto_start = bool(raw)
        else:
            raise ValueError('auto_start must be a boolean')
        with _CALENDAR_FLAG_LOCK:
            with core._DB_LOCK, core._connect(db_path) as conn:
                row = conn.execute('SELECT status,kind FROM race_events WHERE id=?', (event_id,)).fetchone()
                if not row:
                    return core._response_error('Calendar event not found', 404)
                if (row['kind'] or 'race') != 'race':
                    return core._response_error('Auto-start is only available for race events', 409)
                if row['status'] != 'pending':
                    return core._response_error('Only pending calendar events can be changed', 409)
                conn.execute('UPDATE race_events SET auto_start=? WHERE id=?',
                             (1 if auto_start else 0, event_id))
                if auto_start:
                    conn.execute('DELETE FROM settings WHERE key=?',
                                 ('calendar_wait_players:' + str(event_id),))
                core._audit(conn, session['user'], 'calendar.auto_start',
                            {'id': event_id, 'auto_start': auto_start})
        return jsonify({'success': True, 'id': event_id, 'auto_start': auto_start})

    @app.post('/api/p0/calendar/<int:event_id>/finish')
    @runtime.p0_endpoint(mutate=True)
    def p0_calendar_finish(event_id):
        with core._DB_LOCK, core._connect(db_path) as conn:
            row = conn.execute('SELECT status,kind FROM race_events WHERE id=?', (event_id,)).fetchone()
            if not row:
                return core._response_error('Calendar event not found', 404)
            if row['status'] != 'started':
                return core._response_error('Only started calendar events can be ended', 409)
            conn.execute("UPDATE race_events SET status='ended',error=NULL WHERE id=?", (event_id,))
            core._audit(conn, session['user'], 'calendar.finish',
                        {'id': event_id, 'kind': row['kind'] or 'race'})
        return jsonify({'success': True, 'id': event_id, 'status': 'ended'})

    @app.post('/api/p0/calendar/<int:event_id>/run')
    @runtime.p0_endpoint(mutate=True)
    def p0_calendar_run_event(event_id):
        # Informational events do not need the race start lock: they must be
        # startable even while a race is queued or is active.
        with core._connect(db_path) as conn:
            probe = conn.execute('SELECT * FROM race_events WHERE id=?', (event_id,)).fetchone()
        if probe is not None:
            probe_event = calendar_record(probe)
            if probe_event['kind'] != 'race':
                if probe_event['status'] != 'pending':
                    return core._response_error('Only pending calendar events can be started', 409)
                result, status = calendar_start_event(runtime, probe_event, session['user'], 'manual')
                return jsonify(result), status
        if not _CALENDAR_RUN_LOCK.acquire(blocking=False):
            return core._response_error('Another calendar event is being started', 409)
        try:
            with core._connect(db_path) as conn:
                row = conn.execute('SELECT * FROM race_events WHERE id=?', (event_id,)).fetchone()
            if not row:
                return core._response_error('Calendar event not found', 404)
            if row['status'] == 'started' and row['ends_at'] is not None and int(time.time()) >= int(row['ends_at']):
                with core._DB_LOCK, core._connect(db_path) as conn:
                    conn.execute("UPDATE race_events SET status='ended',error=NULL WHERE id=? AND status='started'",
                                 (event_id,))
                    core._audit(conn, session['user'], 'calendar.end',
                                {'id': event_id, 'kind': row['kind'] or 'race'})
                return core._response_error('Event has ended', 409)
            if row['status'] not in ('pending', 'started'):
                return core._response_error('Only pending or active calendar events can be started', 409)
            result, status = calendar_start_event(runtime, calendar_record(row), session['user'], 'manual')
            return jsonify(result), status
        finally:
            _CALENDAR_RUN_LOCK.release()

    def tick(now):
        return calendar_tick(runtime, now)

    return tick
