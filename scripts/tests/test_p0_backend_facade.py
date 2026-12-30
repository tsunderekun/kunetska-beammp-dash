"""Compatibility surface and route completeness for the split p0_backend."""
import os
import tempfile
import types
import unittest
from unittest import mock

from flask import Flask

from dashboard import p0_backend
from dashboard import p0_core
from dashboard import p0_analytics
from dashboard import p0_manifest
from dashboard import p0_calendar
from dashboard import p0_backups
from dashboard import p0_modules
from dashboard import track_library

FACADE_NAMES = (
    # Roles, validation and shared constants.
    'ROLES', 'ROLE_RANKS', 'role_rank', 'role_at_least',
    'SUSPICION_SHORT_FINISH_SECONDS', 'SUSPICION_HISTORY_LIMIT',
    'SUSPICION_MIN_SAMPLES', 'SUSPICION_MEDIAN_RATIO',
    'SUSPICION_MIN_PARTICIPANTS', 'SUSPICION_CUTS', 'SUSPICION_RESETS',
    'AUTO_BACKUP_RETENTION', 'MANUAL_BACKUP_RETENTION',
    '_BACKUP_RE', '_BUNDLE_FILES', '_BUNDLE_REQUIRED', '_BUNDLE_ID_RE',
    '_CALENDAR_FORMATS', '_CALENDAR_KINDS', '_CRASH_MARKERS',
    '_MODULE_ID_RE', '_MODULE_VERSION_RE',
    # Locks and mutable state patched by tests.
    '_DB_LOCK', '_RBAC_DB_PATH', '_MANIFEST_LOCK', '_MANIFEST_CACHE',
    '_MANIFEST_HASH_LOCK', '_MANIFEST_HASH_CACHE',
    '_MANIFEST_HASH_CACHE_PATH', '_MANIFEST_HASH_CACHE_LOADED',
    '_MANIFEST_WARM_STARTED', '_SCHEDULER_STARTED', '_SCHEDULER_LOCK',
    '_MODULE_LOCK', '_BUNDLE_LOCK', '_CALENDAR_RUN_LOCK',
    '_CALENDAR_START_PENDING_UNTIL', '_CALENDAR_START_PENDING_SIGNATURE',
    '_CRASH_SCAN_LOCK', '_DIAGNOSTICS_STARTED',
    # Core persistence / RBAC / audit / request helpers.
    '_connect', '_ClosingConnection', '_init_db', 'database_path',
    '_setting', '_set_setting', '_ensure_bootstrap_roles', '_role',
    'local_authenticate', 'local_user_enabled', 'local_user_exists',
    '_enabled_admin_count', 'user_role', '_audit', 'audit_action',
    '_response_error', '_json_body', '_int_arg', '_number', '_pid', '_name',
    '_has_presence',
    # History ingest / suspicion / stats.
    '_refresh_player_stats', '_upsert_result', '_update_suspicion',
    '_rebuild_season_points', '_process_event', '_touch_player', '_ingest',
    # Manifest cache.
    '_version_from_zip', '_zip_sha256', '_manifest_hash_cache_path',
    '_load_hash_cache', '_save_hash_cache', '_scan_manifest',
    # Backups and bundle.
    '_safe_archive_name', '_backup_kind', 'backups_directory',
    '_backup_create', 'create_auto_backup', '_list_backups',
    '_remove_backup', '_prune_backups', '_prune_auto_backups',
    '_bundle_sha256', '_bundle_checked_path', '_bundle_version',
    '_bundle_current', '_bundle_snapshot_meta', '_bundle_list_snapshots',
    '_bundle_prune', '_bundle_restore', '_backup_restore',
    # Modules.
    '_ModuleError', '_module_error_response', '_module_revision',
    '_module_atomic_write', '_module_runtime_path', '_module_runtime_text',
    '_module_write_runtime', '_module_runtime_flags',
    '_module_flag_enabled', '_module_version', '_module_range_matches',
    '_validate_module_manifest', '_module_describe', '_module_preflight',
    '_module_pending', '_module_recovery', '_recover_module_transaction',
    'clear_modules_pending_restart',
    'register_p0_routes',
    # Imported stdlib/Flask helpers historically present in the module.
    'hashlib', 'json', 'os', 're', 'shutil', 'sqlite3', 'statistics',
    'tarfile', 'tempfile', 'threading', 'time', 'zipfile', 'datetime',
    'jsonify', 'request', 'session', 'generate_password_hash',
    'check_password_hash', 'track_library',
)

EXPECTED_ROUTES = frozenset({
    '/api/p0/users', '/api/p0/users/<username>',
    '/api/p0/bundle/status', '/api/p0/bundle/snapshots',
    '/api/p0/bundle/snapshot', '/api/p0/bundle/rollback',
    '/api/p0/bundle/snapshots/<snapshot_id>',
    '/api/p0/crash/events', '/api/p0/crash/snapshots',
    '/api/p0/crash/health', '/api/p0/crash/scan',
    '/api/p0/mods/integrity', '/api/p0/mods/integrity/baseline',
    '/api/p0/modules', '/api/p0/modules/<module_id>',
    '/api/p0/modules/<module_id>/enable', '/api/p0/modules/<module_id>/disable',
    '/api/p0/modules/bulk', '/api/p0/modules/presets',
    '/api/p0/modules/presets/<name>/apply', '/api/p0/modules/health',
    '/api/p0/history', '/api/p0/missions', '/api/p0/missions/config',
    '/api/p0/missions/bus-routes', '/api/p0/missions/bus-routes/<int:route_id>',
    '/api/p0/missions/presets', '/api/p0/missions/presets/<preset_id>',
    '/api/p0/missions/presets/<preset_id>/apply',
    '/api/p0/analytics/summary', '/api/p0/analytics/players',
    '/api/p0/presets', '/api/p0/presets/<preset_id>',
    '/api/p0/presets/<preset_id>/apply',
    '/api/p0/presets/<preset_id>/start',
    '/api/p0/calendar', '/api/p0/calendar/<int:event_id>',
    '/api/p0/calendar/<int:event_id>/cancel',
    '/api/p0/calendar/<int:event_id>/auto-start',
    '/api/p0/calendar/<int:event_id>/finish',
    '/api/p0/calendar/<int:event_id>/run',
    '/api/p0/players', '/api/p0/players/<int:pid>', '/api/p0/players/uid/<uid>',
    '/api/p0/players/uid/<uid>/reset-stats',
    '/api/p0/leaderboard', '/api/p0/seasons',
    '/api/p0/seasons/<int:season_id>/activate',
    '/api/p0/incidents', '/api/p0/incidents/timeline',
    '/api/p0/mods', '/api/p0/mods/refresh',
    '/api/p0/backups', '/api/p0/backups/run',
    '/api/p0/backups/<name>', '/api/p0/backups/restore',
    '/api/p0/schedules', '/api/p0/schedules/<int:schedule_id>',
    '/api/p0/rbac', '/api/p0/audit',
})


class P0BackendFacadeTests(unittest.TestCase):
    def test_facade_reexports_full_compatibility_surface(self):
        missing = [name for name in FACADE_NAMES if not hasattr(p0_backend, name)]
        self.assertEqual([], missing)

    def test_facade_forwards_patching_to_domain_modules(self):
        sentinel = object()
        with mock.patch.object(p0_backend, '_zip_sha256', sentinel):
            self.assertIs(p0_manifest._zip_sha256, sentinel)
            self.assertIs(p0_backend._zip_sha256, sentinel)
        with mock.patch.object(p0_backend, '_CALENDAR_START_PENDING_UNTIL', 12345):
            self.assertEqual(p0_calendar._CALENDAR_START_PENDING_UNTIL, 12345)
            self.assertEqual(p0_backend._CALENDAR_START_PENDING_UNTIL, 12345)
        with mock.patch.object(p0_backend, 'MANUAL_BACKUP_RETENTION', 77):
            self.assertEqual(p0_backups.MANUAL_BACKUP_RETENTION, 77)
            self.assertEqual(p0_backend.MANUAL_BACKUP_RETENTION, 77)
        self.assertIs(p0_backend.create_auto_backup, p0_backups.create_auto_backup)
        self.assertIs(p0_backend.database_path, p0_core.database_path)

    def test_star_import_exposes_public_names(self):
        namespace = {}
        exec('from dashboard.p0_backend import *', namespace)
        expected = {
            'ROLES', 'ROLE_RANKS', 'role_rank', 'role_at_least',
            'user_role', 'audit_action', 'database_path', 'local_authenticate',
            'create_auto_backup', 'backups_directory',
            'clear_modules_pending_restart', 'register_p0_routes',
        }
        self.assertEqual([], sorted(name for name in expected if name not in namespace))
        public_names = {name for name in p0_backend._EXPORT_OWNERS
                        if not name.startswith('_')}
        public_names.add('register_p0_routes')
        self.assertEqual(public_names, set(p0_backend.__all__))
        self.assertEqual(public_names, {name for name in namespace
                                        if not name.startswith('__')})
        for name in ('_runtime', 'p0_runtime', '_EXPORT_OWNERS',
                     '_EXPORT_TARGETS', '_P0FacadeModule'):
            self.assertNotIn(name, p0_backend.__all__)
            self.assertNotIn(name, namespace)
        facade_dir = dir(p0_backend)
        self.assertIn('__all__', facade_dir)
        self.assertIn('ROLES', facade_dir)
        self.assertIn('_connect', facade_dir)

    def test_domain_exports_have_no_conflicting_names(self):
        """Domain modules must not export different objects under one name.

        Shared stdlib/Flask imports (``os``/``json``/``time``/``request``...)
        are expected and keep the historic multi-owner ``mock.patch`` targets;
        dashboard-defined helpers must be unique per module.
        """
        owners = {}
        for domain in p0_backend._DOMAIN_MODULES:
            for name in dir(domain):
                if name.startswith('__') or name in p0_backend._INTERNAL_NAMES:
                    continue
                owners.setdefault(name, []).append((domain.__name__, getattr(domain, name)))

        def shared_import(value):
            if isinstance(value, types.ModuleType):
                return True
            module = getattr(value, '__module__', None)
            if isinstance(module, str) and not module.startswith('dashboard'):
                return True
            if type(value).__module__.split('.', 1)[0] not in ('builtins',):
                return True
            return False

        conflicts = []
        for name, entries in sorted(owners.items()):
            if len(entries) < 2:
                continue
            values = [value for _owner, value in entries]
            same = all(value is values[0] for value in values)
            if same and all(shared_import(value) for value in values):
                continue
            conflicts.append((name, [owner for owner, _value in entries]))
        self.assertEqual([], conflicts)

    def test_shared_db_lock_with_track_library(self):
        from dashboard import db as shared_db
        self.assertIs(p0_core._DB_LOCK, track_library._DB_LOCK)
        self.assertIs(p0_core._DB_LOCK, shared_db.DB_LOCK)
        self.assertIs(p0_core._ClosingConnection, track_library._ClosingConnection)

    def test_facade_has_no_legacy_colliding_helpers(self):
        # The former collisions were split into unique names.
        self.assertFalse(hasattr(p0_backend._scheduler, 'start_background'))
        self.assertTrue(hasattr(p0_backend._scheduler, 'start_scheduler'))
        self.assertFalse(hasattr(p0_backend._race_proposal, 'start_background'))
        self.assertTrue(hasattr(p0_backend._race_proposal, 'start_proposal_watcher'))
        self.assertFalse(hasattr(p0_backend._race_proposal, '_atomic_write_json'))
        self.assertFalse(hasattr(p0_backend._race_proposal, '_audit'))
        self.assertFalse(hasattr(p0_core, 'RACE_PRESET_FIELDS'))

    def test_shared_global_patch_updates_every_owner(self):
        modules = (p0_core, p0_calendar, p0_analytics, p0_modules)
        originals = [module.time for module in modules]
        sentinel = object()
        with mock.patch.object(p0_backend, 'time', sentinel):
            for module in modules:
                self.assertIs(module.time, sentinel)
            self.assertIs(p0_backend.time, sentinel)
        for module, original in zip(modules, originals):
            self.assertIs(module.time, original)
        self.assertIs(p0_backend.time, originals[0])

    def test_graph_route_postpass_sees_split_p0_routes(self):
        import importlib.util
        script = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
            'scripts', 'graphify_route_edges.py')
        spec = importlib.util.spec_from_file_location('graphify_route_edges', script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        routes = {(path, handler) for path, handler, _ in module.parse_all_routes()}
        for expected in (
                ('/api/p0/users', 'p0_users'),
                ('/api/p0/rbac', 'p0_rbac'),
                ('/api/p0/modules', 'p0_modules'),
                ('/api/p0/calendar', 'p0_calendar_list'),
                ('/api/p0/history', 'p0_history')):
            with self.subTest(route=expected):
                self.assertIn(expected, routes)

    def test_all_p0_routes_are_registered(self):
        with tempfile.TemporaryDirectory() as temp:
            env = mock.patch.dict(os.environ, {
                'KUNETSKA_DB_PATH': os.path.join(temp, 'kunetska.db'),
            })
            env.start()
            self.addCleanup(env.stop)
            app = Flask(__name__)
            app.secret_key = 'test-secret'
            beammp = os.path.join(temp, 'beammp')
            os.makedirs(beammp)
            with mock.patch.object(p0_core, '_RBAC_DB_PATH', None), \
                    mock.patch.object(p0_manifest, '_MANIFEST_HASH_CACHE_PATH', None):
                p0_backend.register_p0_routes(
                    app, beammp, os.path.join(temp, 'settings.txt'),
                    lambda *args, **kwargs: False, ['admin'],
                    start_background=False,
                    events_state_path=os.path.join(temp, 'state.json'),
                    events_path=os.path.join(temp, 'events.ndjson'),
                )
            rules = {rule.rule for rule in app.url_map.iter_rules()
                     if rule.rule.startswith('/api/p0/')}
            self.assertEqual(EXPECTED_ROUTES, rules)
            self.assertIn('p0_calendar_tick', app.extensions)


if __name__ == '__main__':
    unittest.main()
