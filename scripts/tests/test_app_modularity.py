"""Structural checks for the modular dashboard split.

``dashboard/app.py`` stays the only Flask entry point; domain routes live in
``dashboard/*_api.py`` / control modules registered via ``register(app, deps)``.
The app module keeps re-exports so external imports and tests still work.
"""
import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DASHBOARD = ROOT / 'dashboard'
APP_PY = DASHBOARD / 'app.py'
INSTALL_SH = ROOT / 'deploy' / 'install.sh'
DOMAIN_MODULES = (
    'panel_api.py',
    'server_control.py',
    'mods_api.py',
    'events_api.py',
    'track_api.py',
    'map_vote.py',
)


class AppModularityTests(unittest.TestCase):
    def test_app_is_a_thin_entry_point(self):
        source = APP_PY.read_text(encoding='utf-8')
        self.assertLess(len(source.splitlines()), 1500)
        self.assertIn('@app.before_request', source)
        self.assertIn('@app.after_request', source)
        self.assertIn('@app.errorhandler(Exception)', source)
        self.assertIn("if __name__ == '__main__':", source)
        # Domain route handlers moved out of the entry point.
        for marker in (
            'def api_events_pool(',
            'def api_mods(',
            'def api_server_action(',
            'def api_events_tracks(',
            'def process_map_vote_request(',
        ):
            self.assertNotIn(marker, source)

    def test_domain_modules_exist_and_register(self):
        for name in DOMAIN_MODULES:
            path = DASHBOARD / name
            self.assertTrue(path.is_file(), name)
            source = path.read_text(encoding='utf-8')
            tree = ast.parse(source, filename=str(path))
            functions = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
            self.assertIn('register', functions, name)
            self.assertIn('_RouteRegistry', source, name)
            # No circular import back into dashboard.app at module import time.
            self.assertNotRegex(source, r'(?m)^\s*(from\s+\.?\s*app\s+import|from\s+dashboard\.app\s+import|import\s+dashboard\.app)')

    def test_installer_copies_domain_modules(self):
        text = INSTALL_SH.read_text(encoding='utf-8')
        loop = re.search(r'for\s+module\s+in\s+([^;]+);\s*do', text)
        self.assertIsNotNone(loop)
        copied = set(loop.group(1).split())
        for name in DOMAIN_MODULES:
            self.assertIn(name, copied)

    def test_app_reexports_compatibility_surface(self):
        from scripts.tests.dashboard_fixture import app as dashboard
        from dashboard import p0_backend

        for name in (
            'app', 'notifier', 'threading', 'time',
            'apply_race_preset_config', 'start_race_event_action',
            'write_events_settings_file', 'load_events_pool_config',
            'scan_modded_vehicles', 'build_active_pool_entries',
            'process_map_vote_request', 'write_map_options',
            'write_vehicle_classes', 'send_events_cmd', 'send_screen_command',
            'schedule_server_restart', 'cancel_server_restart',
            'restart_countdown_state', 'restart_last_error',
            'create_auto_backup', 'user_role', 'local_user_exists',
            'local_user_enabled', 'audit_action',
            'BEAMMP_DIR', 'MODS_DIR', 'SERVER_MODS_DIR', 'EVENTS_DIR',
            'EVENTS_SETTINGS_PATH', 'EVENTS_POOL_CFG_PATH',
            'EVENTS_ACTIVE_POOL_PATH', 'EVENTS_STATE_PATH', 'EVENTS_CMD_PATH',
            'TELEMETRY_STATS_PATH',
        ):
            self.assertTrue(hasattr(dashboard, name), name)
        self.assertIs(dashboard.create_auto_backup, p0_backend.create_auto_backup)
        rules = {rule.rule for rule in dashboard.app.url_map.iter_rules()}
        for rule in (
            '/', '/login', '/metrics', '/api/status', '/api/maps',
            '/api/mods', '/api/server-plugins', '/api/events/pool',
            '/api/events/action', '/api/events/tracks', '/api/telemetry/stats',
            '/api/p0/game-admins', '/api/notify/settings',
        ):
            self.assertIn(rule, rules)


if __name__ == '__main__':
    unittest.main()
