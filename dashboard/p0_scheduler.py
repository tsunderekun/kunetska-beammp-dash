"""P0 background scheduler: scheduled actions, calendar ticks, diagnostics."""
import threading
import time

try:
    from . import background as _background
    from . import p0_core as core
    from . import p0_backups as backups
    from . import p0_manifest as manifest
    from . import p0_crash as crash
except ImportError:
    import background as _background
    import p0_core as core
    import p0_backups as backups
    import p0_manifest as manifest
    import p0_crash as crash


_SCHEDULER_STARTED = False
_SCHEDULER_LOCK = threading.Lock()
_MANIFEST_WARM_STARTED = False
_DIAGNOSTICS_STARTED = False


def scheduler_loop(runtime):
    db_path = runtime.db_path
    while True:
        try:
            now = int(time.time())
            with core._DB_LOCK, core._connect(db_path) as conn:
                due = [dict(row) for row in conn.execute(
                    'SELECT * FROM schedules WHERE enabled=1 AND next_run<=?', (now,))]
                for job in due:
                    conn.execute('UPDATE schedules SET next_run=? WHERE id=?',
                                 (now + job['interval_seconds'], job['id']))
            for job in due:
                try:
                    if job['action'] == 'backup':
                        result = backups._backup_create(runtime.beammp_dir, runtime.backups_dir, False)
                        runtime.notify('backup', result)
                    elif job['action'] == 'restart':
                        if runtime.restart_scheduler is not None:
                            # Scheduled restarts share the panel countdown
                            # so players get the same 30-second warning.
                            snapshot = runtime.restart_scheduler('scheduled')
                            if snapshot:
                                result = {'action': 'restart', 'scheduled': True,
                                          'seconds': snapshot.get('seconds_total')}
                            else:
                                result = {'action': 'restart',
                                          'skipped': 'restart_already_scheduled'}
                        else:
                            runtime.run_service('restart', check=True)
                            result = {'action': 'restart'}
                    else:
                        continue
                    with core._DB_LOCK, core._connect(db_path) as conn:
                        core._audit(conn, 'scheduler', 'schedule.execute',
                                    {'id': job['id'], 'action': job['action'], 'result': result})
                except Exception as exc:
                    runtime.app.logger.exception('Scheduled P0 action failed: %s', job['id'])
                    with core._DB_LOCK, core._connect(db_path) as conn:
                        core._audit(conn, 'scheduler', 'schedule.error',
                                    {'id': job['id'], 'action': job['action'], 'error': str(exc)[:300]})
            if runtime.calendar_tick is not None:
                runtime.calendar_tick(now)
        except Exception:
            runtime.app.logger.exception('P0 scheduler loop failed')
        time.sleep(30)


def start_scheduler(runtime):
    """Start the P0 scheduler, manifest warm-up and crash diagnostics once.

    Threads are registered by name in ``dashboard.background``, so a second
    call (or a re-imported app in the same process) never duplicates them.
    """
    global _SCHEDULER_STARTED, _DIAGNOSTICS_STARTED, _MANIFEST_WARM_STARTED
    with _SCHEDULER_LOCK:
        if not _MANIFEST_WARM_STARTED:
            def manifest_warmup():
                try:
                    items, total = manifest._scan_manifest(runtime.beammp_dir)
                    with manifest._MANIFEST_LOCK:
                        manifest._MANIFEST_CACHE.update(built_at=int(time.time()), items=items,
                                                        total_bytes=total)
                except Exception:
                    runtime.app.logger.exception('Mod manifest warm-up failed')
            if _background.start_thread('kunetska-mod-manifest', manifest_warmup) \
                    or _background.find_thread('kunetska-mod-manifest') is not None:
                _MANIFEST_WARM_STARTED = True
        if not _SCHEDULER_STARTED:
            if _background.start_thread(
                    'kunetska-p0-scheduler', scheduler_loop, args=(runtime,)) \
                    or _background.find_thread('kunetska-p0-scheduler') is not None:
                _SCHEDULER_STARTED = True
        if not _DIAGNOSTICS_STARTED:
            def diagnostics_loop():
                while True:
                    time.sleep(60)
                    try:
                        crash.scan_crashes(runtime)
                    except Exception:
                        runtime.app.logger.exception('Crash diagnostics scan failed')
            if _background.start_thread(
                    'kunetska-crash-diagnostics', diagnostics_loop) \
                    or _background.find_thread('kunetska-crash-diagnostics') is not None:
                _DIAGNOSTICS_STARTED = True
