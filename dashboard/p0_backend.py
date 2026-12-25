"""P0 persistence and operational API facade for the Kunetska dashboard.

The implementation is split across small ``p0_*`` domain modules.  This
module keeps the historical import surface: every public and private name is
proxied to its owning module, and assignments (including ``mock.patch``) are
forwarded to that module so existing monkeypatches keep working.
"""
import os as _os
import sys as _sys
import types as _types

try:
    from . import p0_core as _core
    from . import p0_history as _history
    from . import p0_analytics as _analytics
    from . import p0_manifest as _manifest
    from . import p0_backups as _backups
    from . import p0_modules as _modules
    from . import p0_calendar as _calendar
    from . import p0_presets as _presets
    from . import p0_crash as _crash
    from . import p0_mods as _mods
    from . import p0_admin as _admin
    from . import p0_scheduler as _scheduler
    from . import p0_runtime as _runtime
    from . import race_configs as _race_configs
    from . import race_proposal as _race_proposal
except ImportError:
    import p0_core as _core
    import p0_history as _history
    import p0_analytics as _analytics
    import p0_manifest as _manifest
    import p0_backups as _backups
    import p0_modules as _modules
    import p0_calendar as _calendar
    import p0_presets as _presets
    import p0_crash as _crash
    import p0_mods as _mods
    import p0_admin as _admin
    import p0_scheduler as _scheduler
    import p0_runtime as _runtime
    import race_configs as _race_configs
    import race_proposal as _race_proposal


_DOMAIN_MODULES = (_core, _history, _analytics, _manifest, _backups, _modules,
                   _calendar, _presets, _crash, _mods, _admin, _scheduler,
                   _race_configs, _race_proposal)
_INTERNAL_NAMES = frozenset({
    '__builtins__', '__cached__', '__doc__', '__file__', '__loader__',
    '__name__', '__package__', '__spec__', '__all__',
    '_DOMAIN_MODULES', '_EXPORT_OWNERS', '_EXPORT_TARGETS', '_INTERNAL_NAMES',
    '_P0FacadeModule',
    '_os', '_sys', '_types', '_core', '_history', '_analytics', '_manifest',
    '_backups', '_modules', '_calendar', '_presets', '_crash', '_mods',
    '_admin', '_scheduler', '_runtime', '_race_configs', '_race_proposal',
    'register_p0_routes',
})
_EXPORT_OWNERS = {}
_EXPORT_TARGETS = {}
for _domain in _DOMAIN_MODULES:
    for _name in dir(_domain):
        if _name.startswith('__') or _name in _INTERNAL_NAMES:
            continue
        if _name not in _EXPORT_OWNERS:
            _EXPORT_OWNERS[_name] = _domain.__name__
            _EXPORT_TARGETS[_name] = []
        _EXPORT_TARGETS[_name].append(_domain.__name__)
del _domain, _name
_EXPORT_TARGETS = {_name: tuple(_owners) for _name, _owners in _EXPORT_TARGETS.items()}
__all__ = sorted(
    [name for name in _EXPORT_OWNERS if not name.startswith('_')]
    + ['register_p0_routes']
)


class _P0FacadeModule(_types.ModuleType):
    def __getattr__(self, name):
        owner_name = _EXPORT_OWNERS.get(name)
        if owner_name is not None:
            module = _sys.modules.get(owner_name)
            if module is not None:
                return getattr(module, name)
        raise AttributeError('module %r has no attribute %r' % (self.__name__, name))

    def __setattr__(self, name, value):
        targets = _EXPORT_TARGETS.get(name)
        if targets:
            patched = False
            for owner_name in targets:
                module = _sys.modules.get(owner_name)
                if module is not None:
                    setattr(module, name, value)
                    patched = True
            if patched:
                return
        super().__setattr__(name, value)

    def __delattr__(self, name):
        targets = _EXPORT_TARGETS.get(name)
        if targets:
            deleted = False
            for owner_name in targets:
                module = _sys.modules.get(owner_name)
                if module is not None and hasattr(module, name):
                    delattr(module, name)
                    deleted = True
            if deleted:
                return
        super().__delattr__(name)

    def __dir__(self):
        return sorted(set(super().__dir__()) | set(_EXPORT_OWNERS))


def register_p0_routes(app, beammp_dir, events_settings_path, run_service, allowed_users,
                       apply_race_preset_config=None, crash_log_path=None,
                       process_state=None, snapshots_dir=None, start_background=True,
                       start_event_action=None, send_events_cmd=None, events_state_path=None,
                       announce_event=None, notify_emit=None, events_path=None,
                       restart_scheduler=None, online_count=None):
    dashboard_dir = _os.path.dirname(_os.path.abspath(__file__))
    db_path = _os.environ.get('KUNETSKA_DB_PATH', _os.path.join(dashboard_dir, 'data', 'kunetska.db'))
    _core._RBAC_DB_PATH = db_path
    _manifest._MANIFEST_HASH_CACHE_PATH = _os.path.join(_os.path.dirname(db_path), 'mod_manifest_cache.json')
    module_manifest_path = _os.environ.get(
        'KUNETSKA_MODULES_MANIFEST',
        _os.path.join(beammp_dir, 'Resources', 'Server', 'KunetskaEvents', 'modules.json'))
    events_path = events_path or _os.environ.get('KUNETSKA_EVENTS_NDJSON', _os.path.join(
        beammp_dir, 'Resources', 'Server', 'KunetskaEvents', 'runtime', 'events.ndjson'))
    events_state_path = events_state_path or _os.environ.get(
        'KUNETSKA_EVENTS_STATE', _os.path.join(beammp_dir, 'Resources', 'Server', 'KunetskaEvents', 'runtime', 'state.json'))
    backups_dir = _backups.backups_directory(dashboard_dir)
    crash_log_path = crash_log_path or _os.path.join(beammp_dir, 'Server.log')
    snapshots_dir = snapshots_dir or _os.environ.get(
        'KUNETSKA_CRASH_SNAPSHOTS_DIR', _os.path.join(dashboard_dir, 'data', 'crash_snapshots'))
    bundle_snapshots_dir = _os.environ.get(
        'KUNETSKA_BUNDLE_SNAPSHOTS_DIR', _os.path.join(dashboard_dir, 'data', 'bundle_snapshots'))
    _core._init_db(db_path)
    _core._ensure_bootstrap_roles(db_path, list(allowed_users))

    runtime = _runtime.P0Runtime(
        app, beammp_dir, events_settings_path, run_service, allowed_users,
        db_path=db_path, module_manifest_path=module_manifest_path,
        backups_dir=backups_dir, bundle_snapshots_dir=bundle_snapshots_dir,
        apply_race_preset_config=apply_race_preset_config,
        crash_log_path=crash_log_path, process_state=process_state,
        snapshots_dir=snapshots_dir, start_event_action=start_event_action,
        send_events_cmd=send_events_cmd, events_state_path=events_state_path,
        announce_event=announce_event, notify_emit=notify_emit,
        events_path=events_path, restart_scheduler=restart_scheduler,
        online_count=online_count)

    _admin.register_admin_routes(app, runtime)
    _backups.register_backup_routes(app, runtime)
    _crash.register_crash_routes(app, runtime)
    _mods.register_mod_routes(app, runtime)
    try:
        _modules._recover_module_transaction(db_path, module_manifest_path)
    except Exception:
        app.logger.exception('Module manifest recovery failed')
    _modules.register_module_routes(app, runtime)
    _history.register_history_routes(app, runtime)
    _analytics.register_analytics_routes(app, runtime)
    try:
        _race_configs.publish_runtime_configs(
            db_path, runtime.runtime_path('race_configs.json'))
    except Exception:
        app.logger.warning('Failed to publish race_configs.json', exc_info=True)
    _presets.register_preset_routes(app, runtime)
    runtime.calendar_tick = _calendar.register_calendar_routes(app, runtime)
    if start_background:
        _scheduler.start_scheduler(runtime)
        _race_proposal.start_proposal_watcher(runtime)
    app.extensions['p0_calendar_tick'] = runtime.calendar_tick


_sys.modules[__name__].__class__ = _P0FacadeModule
