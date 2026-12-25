"""Shared runtime context for the P0 domain modules."""
import os
from urllib.parse import urlparse

from flask import jsonify, request, session

try:
    from . import p0_core as core
    from . import p0_history as history
    from . import p0_backups as backups
    from . import p0_modules as modules
except ImportError:
    import p0_core as core
    import p0_history as history
    import p0_backups as backups
    import p0_modules as modules


def _cross_site_request():
    """True when the browser marks the request as cross-site.

    GET endpoints in P0 run the idempotent event ingest as a side effect; a
    cross-site top-level navigation must not advance the journal/notify
    cursors, so the ingest is skipped for cross-site metadata and the panel
    falls back to the already-ingested data (the background watcher keeps
    pumping every 5 s).
    """
    origin = request.headers.get('Origin')
    if origin:
        try:
            parsed = urlparse(origin.strip())
            if (parsed.scheme not in ('http', 'https') or not parsed.hostname
                    or (parsed.hostname or '').lower() != (urlparse('//' + (request.host or '')).hostname or '').lower()):
                return True
        except (ValueError, AttributeError):
            return True
    fetch_site = (request.headers.get('Sec-Fetch-Site') or '').strip().lower()
    if fetch_site and fetch_site != 'same-origin':
        return True
    return False


class P0Runtime:
    """Holds the registration parameters and cross-domain operations."""

    def __init__(self, app, beammp_dir, events_settings_path, run_service, allowed_users,
                 db_path, module_manifest_path, backups_dir, bundle_snapshots_dir,
                 apply_race_preset_config=None, crash_log_path=None, process_state=None,
                 snapshots_dir=None, start_event_action=None, send_events_cmd=None,
                 events_state_path=None, announce_event=None, notify_emit=None,
                 events_path=None, restart_scheduler=None, online_count=None):
        self.app = app
        self.beammp_dir = beammp_dir
        self.events_settings_path = events_settings_path
        self.run_service = run_service
        self.allowed_users = list(allowed_users)
        self.db_path = db_path
        self.module_manifest_path = module_manifest_path
        self.backups_dir = backups_dir
        self.bundle_snapshots_dir = bundle_snapshots_dir
        self.apply_race_preset_config = apply_race_preset_config
        self.crash_log_path = crash_log_path
        self.process_state = process_state
        self.snapshots_dir = snapshots_dir
        self.start_event_action = start_event_action
        self.send_events_cmd = send_events_cmd
        self.events_state_path = events_state_path
        self.announce_event = announce_event
        self.notify_emit = notify_emit
        self.events_path = events_path
        self.restart_scheduler = restart_scheduler
        self.online_count = online_count
        self.calendar_tick = None
        if events_state_path:
            self.runtime_dir = os.path.dirname(os.path.abspath(events_state_path))
        else:
            self.runtime_dir = os.path.join(
                beammp_dir, 'Resources', 'Server', 'KunetskaEvents', 'runtime')

    def runtime_path(self, name):
        """Absolute path to a file in the KunetskaEvents runtime directory."""
        return os.path.join(self.runtime_dir, name)

    def notify(self, event, data):
        try:
            if self.notify_emit:
                self.notify_emit(event, data)
        except Exception:
            pass

    def ingest(self):
        return history._ingest(self.db_path, self.events_path)

    def auto_backup(self, reason):
        """Automatic backup that never blocks the caller.

        A full disk must not stop a restart or a rollback, so failures are
        logged and reported to the notifier instead of raised.
        """
        try:
            result = backups.create_auto_backup(self.beammp_dir, self.backups_dir, reason)
        except Exception as exc:
            message = str(exc)[:300] or exc.__class__.__name__
            self.app.logger.warning('Automatic backup failed (reason=%s): %s', reason, message)
            self.notify('backup', {'ok': False, 'auto': True, 'error': message})
            return None
        self.app.logger.info('Automatic backup created: %s (reason=%s)', result.get('name'), reason)
        self.notify('backup', dict(result, ok=True, auto=True))
        return result

    def history_module_enabled(self):
        """Dashboard-side runtime flag for the history module."""
        return modules._module_flag_enabled(self.module_manifest_path, 'history')

    def guard(self, admin=False, mutate=False):
        username = session.get('user')
        if not username:
            return core._response_error('Unauthorized', 401)
        with core._connect(self.db_path) as conn:
            role = core._role(conn, username)
        if admin and not core.role_at_least(role, 'admin'):
            return core._response_error('Admin role required', 403)
        if mutate and not core.role_at_least(role, 'operator'):
            return core._response_error('Operator or admin role required', 403)
        return None

    def audited(self, action, detail):
        with core._DB_LOCK, core._connect(self.db_path) as conn:
            core._audit(conn, session.get('user', ''), action, detail)

    def p0_endpoint(self, fn=None, *, admin=False, mutate=False, do_ingest=True, requires_history=False):
        if fn is None:
            return lambda endpoint: self.p0_endpoint(endpoint, admin=admin, mutate=mutate,
                                                     do_ingest=do_ingest,
                                                     requires_history=requires_history)
        def wrapped(*args, **kwargs):
            denied = self.guard(admin=admin, mutate=mutate)
            if denied:
                if request.method == 'POST' and request.path in (
                        '/api/p0/crash/scan', '/api/p0/mods/integrity/baseline'):
                    try:
                        with core._DB_LOCK, core._connect(self.db_path) as conn:
                            core._audit(conn, session.get('user', ''),
                                        'crash.scan' if request.path.endswith('/crash/scan')
                                        else 'mods.integrity.baseline',
                                        {'result': 'denied', 'role': core.user_role(session.get('user', ''))})
                    except Exception:
                        self.app.logger.exception('Failed to audit denied diagnostics mutation')
                return denied
            history_enabled = True
            if requires_history or do_ingest:
                history_enabled = self.history_module_enabled()
            if requires_history and not history_enabled:
                return jsonify({'success': False, 'error': 'History module is disabled',
                                'code': 'module_disabled'}), 409
            if do_ingest and history_enabled and not _cross_site_request():
                self.ingest()
            try:
                return fn(*args, **kwargs)
            except ValueError as exc:
                return core._response_error(exc, 400)
            except FileNotFoundError:
                return core._response_error('Not found', 404)
            except Exception:
                self.app.logger.exception('P0 endpoint failed: %s', request.path)
                return core._response_error('Internal server error', 500)
        wrapped.__name__ = fn.__name__
        return wrapped
