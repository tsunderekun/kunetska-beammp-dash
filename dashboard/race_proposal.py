"""Server race proposal requests: atomic consume, config start, result file."""
import json
import os
import threading
import time

try:
    from . import background as _background
    from . import fsutil as _fsutil
    from . import p0_core as core
    from . import p0_calendar as calendar
    from . import race_configs
except ImportError:
    import background as _background
    import fsutil as _fsutil
    import p0_core as core
    import p0_calendar as calendar
    import race_configs


_WATCHER_LOCK = threading.Lock()
_WATCHER_STARTED = False
PROPOSAL_MAX_AGE_SECONDS = 60
RECOVERED_REASON = 'watcher_recovered'
PROCESSING_SUFFIX = '.processing'


def _proposal_audit(runtime, detail):
    db_path = getattr(runtime, 'db_path', None)
    if not db_path:
        return
    try:
        with core._DB_LOCK, core._connect(db_path) as conn:
            core._audit(conn, 'race-proposal', 'race.proposal.start', detail)
    except Exception:
        pass


def _finish(runtime, request_id, status, reason, created, audit_extra=None):
    payload = {
        'id': request_id if isinstance(request_id, str) else '',
        'status': status,
        'reason': reason,
        'created': created if isinstance(created, int) and not isinstance(created, bool) else 0,
    }
    try:
        _fsutil.atomic_write_json(
            runtime.runtime_path('race_request_result.json'), payload)
    except Exception:
        try:
            runtime.app.logger.warning('Failed to write race_request_result.json',
                                       exc_info=True)
        except Exception:
            pass
    detail = {
        'id': payload['id'],
        'config_id': None,
        'config_name': None,
        'proposer': None,
        'result': status,
        'detail': reason,
    }
    if isinstance(audit_extra, dict):
        detail.update(audit_extra)
    _proposal_audit(runtime, detail)
    return payload


def _recover_processing(runtime, request_path=None):
    """Resolve a stray ``race_request.json.processing`` left by a crash.

    The Lua side waits for ``race_request_result.json`` matching its request
    id.  On panel restart the processed request would otherwise disappear
    silently when the next request overwrites ``.processing``; instead write
    a rejected result with reason ``watcher_recovered`` and remove the file.
    """
    if runtime is None:
        return None
    request_path = request_path or runtime.runtime_path('race_request.json')
    processing_path = request_path + PROCESSING_SUFFIX
    try:
        if not os.path.exists(processing_path):
            return None
    except OSError:
        return None
    request_id = ''
    created = 0
    raw = None
    try:
        with open(processing_path, 'r', encoding='utf-8') as handle:
            raw = handle.read()
    except (OSError, UnicodeDecodeError):
        raw = None
    if raw is not None:
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            data = None
        if isinstance(data, dict):
            candidate = data.get('id')
            if (isinstance(candidate, str) and candidate.strip()
                    and len(candidate) <= 200):
                request_id = candidate
            value = data.get('created')
            if isinstance(value, int) and not isinstance(value, bool):
                created = value
    try:
        return _finish(runtime, request_id, 'rejected', RECOVERED_REASON, created)
    finally:
        try:
            os.remove(processing_path)
        except OSError:
            pass


def process_race_proposal_request(runtime, request_path=None):
    """Consume one runtime/race_request.json and apply/start its config.

    Returns the result payload when a request file was consumed (or a stale
    ``.processing`` request was recovered), else ``None``.  Never raises for
    malformed requests; errors become ``rejected`` results.
    """
    if runtime is None:
        return None
    request_path = request_path or runtime.runtime_path('race_request.json')
    processing_path = request_path + PROCESSING_SUFFIX
    recovered = _recover_processing(runtime, request_path)
    try:
        os.replace(request_path, processing_path)
    except FileNotFoundError:
        return recovered
    except OSError:
        return recovered
    try:
        try:
            with open(processing_path, 'r', encoding='utf-8') as handle:
                raw = handle.read()
        except (OSError, UnicodeDecodeError):
            return _finish(runtime, '', 'rejected', 'invalid_json', 0)
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            return _finish(runtime, '', 'rejected', 'invalid_json', 0)
        if not isinstance(data, dict):
            return _finish(runtime, '', 'rejected', 'invalid_request', 0)
        request_id = data.get('id')
        if (not isinstance(request_id, str) or not request_id.strip()
                or len(request_id) > 200):
            return _finish(runtime, '', 'rejected', 'invalid_request', 0)
        created = data.get('created')
        if (isinstance(created, bool) or not isinstance(created, (int, float))
                or (isinstance(created, float)
                    and (created != created or abs(created) == float('inf')))):
            return _finish(runtime, request_id, 'rejected', 'invalid_request', 0)
        created = int(created)
        config_id = data.get('config_id')
        if (isinstance(config_id, bool)
                or not isinstance(config_id, (str, int))
                or (isinstance(config_id, str) and not config_id.strip())):
            return _finish(runtime, request_id, 'rejected', 'invalid_request',
                           created)
        now = int(time.time())
        if now - created > PROPOSAL_MAX_AGE_SECONDS or created > now:
            return _finish(runtime, request_id, 'rejected', 'stale_request', created,
                           {'config_id': config_id})
        proposer = data.get('proposer')
        if not isinstance(proposer, str):
            proposer = ''
        record, resolve_error = race_configs.resolve_config(
            runtime.db_path, config_id)
        audit_base = {
            'config_id': (race_configs.config_id_string(record) if record
                          else str(config_id)),
            'config_name': record['name'] if record else data.get('config_name'),
            'proposer': proposer,
        }
        if resolve_error == 'invalid_config':
            return _finish(runtime, request_id, 'rejected', 'invalid_config',
                           created, audit_base)
        if resolve_error or record is None:
            return _finish(runtime, request_id, 'rejected', 'config_missing',
                           created, audit_base)
        config = record['config']
        audit_base['config_id'] = race_configs.config_id_string(record)
        audit_base['config_name'] = record['name']
        audit_base['format'] = config.get('race_format', 'sprint')

        def phase_rejection():
            state = calendar.calendar_events_state(runtime)
            if not state.server_running:
                audit_base['phase'] = state.raw_phase
                return 'server_down'
            if state.stale_phase or state.phase in (None, 'unknown'):
                audit_base['phase'] = state.raw_phase
                return 'state_stale'
            if (state.phase not in ('idle', 'finished')
                    or calendar.calendar_start_is_pending(runtime)):
                audit_base['phase'] = state.phase
                return 'busy'
            return None

        rejected = phase_rejection()
        if rejected:
            return _finish(runtime, request_id, 'rejected', rejected, created,
                           audit_base)
        if not calendar._CALENDAR_RUN_LOCK.acquire(blocking=False):
            return _finish(runtime, request_id, 'rejected', 'busy', created,
                           audit_base)
        try:
            rejected = phase_rejection()
            if rejected:
                return _finish(runtime, request_id, 'rejected', rejected,
                               created, audit_base)
            preset_id = race_configs.preset_id_int(record)
            result, status = calendar.calendar_apply_and_start(
                runtime, config, preset_id)
        finally:
            calendar._CALENDAR_RUN_LOCK.release()
        if status < 400 and isinstance(result, dict) and result.get('success'):
            audit_base['status'] = status
            return _finish(runtime, request_id, 'started', 'ok', created,
                           audit_base)
        reason = 'apply_failed'
        if isinstance(result, dict) and result.get('stage') == 'start':
            reason = 'start_failed'
            if result.get('code') in ('server_down', 'state_stale'):
                reason = result['code']
        if isinstance(result, dict) and result.get('error'):
            audit_base['error'] = str(result.get('error'))[:300]
        audit_base['status'] = status
        return _finish(runtime, request_id, 'rejected', reason, created,
                       audit_base)
    finally:
        try:
            os.remove(processing_path)
        except OSError:
            pass


def _watch_loop(runtime):
    while True:
        try:
            process_race_proposal_request(runtime)
        except Exception:
            try:
                runtime.app.logger.exception('Race proposal watcher failed')
            except Exception:
                pass
        time.sleep(1)


def start_proposal_watcher(runtime):
    """Start the race proposal watcher once; recover stale ``.processing``."""
    global _WATCHER_STARTED
    with _WATCHER_LOCK:
        if _WATCHER_STARTED:
            return False
        _WATCHER_STARTED = True
    try:
        recovered = _recover_processing(runtime)
        if recovered is not None:
            try:
                runtime.app.logger.warning(
                    'Recovered stale race proposal processing file (id=%s)',
                    recovered.get('id') or '')
            except Exception:
                pass
        started = _background.start_thread(
            'race-proposal-watcher', _watch_loop, args=(runtime,))
    except Exception:
        with _WATCHER_LOCK:
            _WATCHER_STARTED = False
        raise
    if not started:
        # A watcher with the same name is already alive in this process.
        return False
    return True
