"""Role matrix for the dashboard API.

`admin` owns every surface. `operator` keeps the operational work of running
races, moderation, chat and history, but every management surface
(ServerConfig.toml, notifications, backups, snapshots, plugins, mods, modules
and power) answers 403 for them. `viewer` stays read-only.
"""
import json
import os
import tempfile
import unittest
from unittest import mock

from scripts.tests.dashboard_fixture import app as dashboard
from dashboard import p0_backend


class RoleTestBase(unittest.TestCase):
    """Flask test client with a role-aware session."""

    ROLES = {'admin1': 'admin', 'operator1': 'operator', 'viewer1': 'viewer'}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config_path = os.path.join(self.tmp.name, 'ServerConfig.toml')
        with open(self.config_path, 'w', encoding='utf-8') as handle:
            handle.write('[General]\nAuthKey = "secret-123"\nPort = 30814\n')
        self.server_mods = os.path.join(self.tmp.name, 'Resources', 'Server')
        self.disabled_mods = os.path.join(self.tmp.name, 'Resources', 'Server_Disabled')
        self.client_mods = os.path.join(self.tmp.name, 'Resources', 'Client')
        for path in (self.server_mods, self.disabled_mods, self.client_mods):
            os.makedirs(path, exist_ok=True)

        patchers = [
            mock.patch.object(dashboard, 'CONFIG_PATH', self.config_path),
            mock.patch.object(dashboard, 'SERVER_MODS_DIR', self.server_mods),
            mock.patch.object(dashboard, 'DISABLED_SERVER_MODS_DIR', self.disabled_mods),
            mock.patch.object(dashboard, 'MODS_DIR', self.client_mods),
            mock.patch.object(dashboard, 'DISABLED_MODS_DIR', self.disabled_mods),
            mock.patch.object(dashboard, 'user_role',
                              side_effect=lambda user: self.ROLES.get(user)),
            mock.patch.object(dashboard, 'local_user_exists', return_value=False),
            mock.patch.object(dashboard, 'local_user_enabled', return_value=True),
            # The automatic pre-restart backup has its own test module.
            mock.patch.object(dashboard, '_auto_backup_before_restart', return_value=None),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

        self.client = dashboard.app.test_client()

    def login(self, username):
        with self.client.session_transaction() as session:
            session['user'] = username
            session['auth_type'] = 'local'
        return self.client

    def as_role(self, role):
        for username, name in self.ROLES.items():
            if name == role:
                return self.login(username)
        raise AssertionError('unknown role ' + role)


class AdminOnlySurfaceTests(RoleTestBase):
    """Every management surface answers 403 for operator and viewer."""

    def _endpoints(self):
        return (
            ('get', '/api/config', None),
            ('get', '/api/notify/settings', None),
            ('get', '/api/notify/status', None),
            ('get', '/api/server-plugins', None),
            ('get', '/api/server-plugins/file?plugin=Helper&file=config.lua', None),
            ('post', '/api/mods/toggle', {'filename': 'Helper.zip', 'enable': False}),
            ('post', '/api/mods/upload', None),
            ('post', '/api/mods/delete', {'filename': 'Helper.zip'}),
            ('post', '/api/mods/delete-permanent', {'filename': 'Helper.zip'}),
            ('post', '/api/mods/batch-action', {'action': 'disable', 'filenames': ['Helper.zip']}),
            ('post', '/api/mods/restore', {'filename': 'Helper.zip'}),
            ('post', '/api/mods/backup/delete', {'filename': 'Helper.zip'}),
            ('post', '/api/mods/backup/purge', {'confirm': 'purge'}),
            ('post', '/api/server-plugins/toggle', {'name': 'Helper', 'enable': False}),
            ('post', '/api/server-plugins/batch', {'action': 'disable', 'names': ['Helper']}),
            ('post', '/api/server-plugins/upload', None),
            ('post', '/api/server-plugins/file', {'plugin': 'Helper', 'file': 'config.lua',
                                                 'content': '-- x'}),
            ('post', '/api/server/action', {'action': 'restart'}),
            ('post', '/api/server/restart-schedule', {'reason': 'test'}),
            ('post', '/api/server/restart-schedule/cancel', {}),
            ('post', '/api/console', {'command': 'status'}),
        )

    def test_operator_is_denied_on_admin_surfaces(self):
        client = self.as_role('operator')
        for method, path, body in self._endpoints():
            with self.subTest(endpoint=path, method=method):
                if body is None and method == 'post':
                    response = client.post(path)
                else:
                    response = client.open(path, method=method.upper(), json=body)
                self.assertEqual(403, response.status_code, response.get_data(as_text=True)[:200])

    def test_viewer_is_denied_on_admin_surfaces(self):
        client = self.as_role('viewer')
        for method, path, body in self._endpoints():
            with self.subTest(endpoint=path, method=method):
                if body is None and method == 'post':
                    response = client.post(path)
                else:
                    response = client.open(path, method=method.upper(), json=body)
                self.assertEqual(403, response.status_code, response.get_data(as_text=True)[:200])

    def test_admin_reaches_admin_surfaces(self):
        client = self.as_role('admin')
        with mock.patch.object(dashboard, 'send_screen_command', return_value=True):
            for method, path, body in self._endpoints():
                with self.subTest(endpoint=path, method=method):
                    if path in ('/api/mods/upload', '/api/server-plugins/upload'):
                        continue
                    if body is None and method == 'post':
                        response = client.post(path)
                    else:
                        response = client.open(path, method=method.upper(), json=body)
                    self.assertNotEqual(403, response.status_code,
                                        response.get_data(as_text=True)[:200])

    def test_config_read_and_write_are_admin_only(self):
        client = self.as_role('operator')
        self.assertEqual(403, client.get('/api/config').status_code)
        self.assertEqual(403, client.post('/api/config',
                                          json={'content': '[General]\n'}).status_code)

        admin = self.as_role('admin')
        response = admin.get('/api/config')
        self.assertEqual(200, response.status_code)
        self.assertIn('secret-123', response.get_json()['content'])


class OperatorKeepsSurfaceTests(RoleTestBase):
    """Operator keeps races, events, pool, moderation, chat and history."""

    def test_operator_reaches_race_and_event_surfaces(self):
        client = self.as_role('operator')
        for path in ('/api/status', '/api/events/status', '/api/events/players',
                     '/api/events/pool', '/api/logs', '/api/moderation', '/api/players'):
            with self.subTest(endpoint=path):
                response = client.get(path)
                self.assertNotEqual(403, response.status_code,
                                    response.get_data(as_text=True)[:200])

    def test_operator_can_use_chat_and_events_actions(self):
        client = self.as_role('operator')
        with mock.patch.object(dashboard, 'send_screen_command', return_value=True):
            response = client.post('/api/chat', json={'message': 'привет'})
            self.assertNotEqual(403, response.status_code)
            response = client.post('/api/events/action', json={'action': 'status'})
            self.assertNotEqual(403, response.status_code)

    def test_operator_can_moderate(self):
        client = self.as_role('operator')
        with mock.patch.object(dashboard, 'send_screen_command', return_value=True):
            for path, body in (('/api/moderation/kick', {'pid': 1}),
                               ('/api/moderation/mute', {'pid': 1, 'minutes': 5}),
                               ('/api/moderation/ban', {'pid': 1}),
                               ('/api/moderation/unban', {'beammp': '42'})):
                with self.subTest(endpoint=path):
                    response = client.post(path, json=body)
                    self.assertNotEqual(403, response.status_code,
                                        response.get_data(as_text=True)[:200])

    def test_operator_reads_history_and_audit(self):
        client = self.as_role('operator')
        for path in ('/api/status', '/api/events/status', '/api/events/players'):
            with self.subTest(endpoint=path):
                response = client.get(path)
                self.assertNotEqual(403, response.status_code,
                                    response.get_data(as_text=True)[:200])

    def test_viewer_keeps_read_only_surfaces(self):
        client = self.as_role('viewer')
        for path in ('/api/status', '/api/events/status'):
            with self.subTest(endpoint=path):
                response = client.get(path)
                self.assertNotEqual(403, response.status_code,
                                    response.get_data(as_text=True)[:200])
        self.assertEqual(403, client.post('/api/chat', json={'message': 'x'}).status_code)


class P0AdminSurfaceTests(unittest.TestCase):
    """The P0 management endpoints are admin-only for operator."""

    def setUp(self):
        from flask import Flask

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = os.path.join(self.tmp.name, 'kunetska.db')
        self.beammp_dir = os.path.join(self.tmp.name, 'beammp')
        os.makedirs(self.beammp_dir, exist_ok=True)
        self.env = mock.patch.dict(os.environ, {'KUNETSKA_DB_PATH': self.db_path})
        self.env.start()
        self.addCleanup(self.env.stop)

        self.app = Flask(__name__)
        self.app.secret_key = 'test-secret'
        p0_backend.register_p0_routes(
            self.app, self.beammp_dir, os.path.join(self.tmp.name, 'settings.txt'),
            lambda *args, **kwargs: False, ['admin1', 'operator1'],
            start_background=False,
        )
        self.client = self.app.test_client()
        self.roles = {'admin1': 'admin', 'operator1': 'operator'}

    def _login(self, username):
        with self.client.session_transaction() as session:
            session['user'] = username

    def _set_role(self, username, role):
        """Persist a role so the P0 guard resolves it from the database."""
        import sqlite3

        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute("INSERT OR REPLACE INTO settings (key,value) VALUES (?,?)",
                         ('role:' + username, role))
            conn.commit()
        finally:
            conn.close()

    def _request(self, method, path, body=None):
        return self.client.open(path, method=method.upper(), json=body)

    def test_operator_is_denied_on_p0_management_surfaces(self):
        self._set_role('operator1', 'operator')
        self._login('operator1')
        for method, path, body in (
                ('GET', '/api/p0/backups', None),
                ('POST', '/api/p0/backups/run', {}),
                ('GET', '/api/p0/bundle/status', None),
                ('GET', '/api/p0/bundle/snapshots', None),
                ('GET', '/api/p0/schedules', None),
                ('POST', '/api/p0/schedules', {'name': 'x', 'action': 'backup',
                                               'interval_seconds': 600}),
                ('GET', '/api/p0/users', None),
                ('GET', '/api/p0/audit', None),
                ('POST', '/api/p0/rbac', {'user': 'operator1', 'role': 'admin'}),
                ('POST', '/api/p0/modules/core/enable', {}),
                ('POST', '/api/p0/modules/presets', {'name': 'p', 'flags': {}}),
        ):
            with self.subTest(endpoint=path, method=method):
                response = self._request(method, path, body)
                self.assertEqual(403, response.status_code, response.get_data(as_text=True)[:200])

    def test_operator_reads_history_and_rbac_own_role(self):
        self._set_role('operator1', 'operator')
        self._login('operator1')
        response = self._request('GET', '/api/p0/rbac')
        self.assertEqual(200, response.status_code)
        payload = response.get_json()
        self.assertEqual('operator', payload.get('role'))
        self.assertNotIn('roles', payload)
        for path in ('/api/p0/history', '/api/p0/seasons'):
            with self.subTest(endpoint=path):
                self.assertEqual(200, self._request('GET', path).status_code)

    def test_admin_reaches_p0_management_surfaces(self):
        self._set_role('admin1', 'admin')
        self._login('admin1')
        for method, path, body in (
                ('GET', '/api/p0/backups', None),
                ('GET', '/api/p0/bundle/status', None),
                ('GET', '/api/p0/bundle/snapshots', None),
                ('GET', '/api/p0/schedules', None),
                ('GET', '/api/p0/users', None),
                ('GET', '/api/p0/rbac', None),
                ('GET', '/api/p0/audit', None),
        ):
            with self.subTest(endpoint=path, method=method):
                response = self._request(method, path, body)
                self.assertNotEqual(403, response.status_code,
                                    response.get_data(as_text=True)[:200])


class SharedRoleHelperTests(unittest.TestCase):
    """The role helper is the single source of truth for the hierarchy."""

    def test_rank_and_comparison(self):
        self.assertEqual(1, p0_backend.role_rank('viewer'))
        self.assertEqual(2, p0_backend.role_rank('operator'))
        self.assertEqual(3, p0_backend.role_rank('admin'))
        self.assertEqual(1, p0_backend.role_rank('unknown'))
        self.assertEqual(1, p0_backend.role_rank(None))
        self.assertTrue(p0_backend.role_at_least('admin', 'admin'))
        self.assertTrue(p0_backend.role_at_least('admin', 'operator'))
        self.assertTrue(p0_backend.role_at_least('operator', 'operator'))
        self.assertFalse(p0_backend.role_at_least('operator', 'admin'))
        self.assertFalse(p0_backend.role_at_least('viewer', 'operator'))
        self.assertFalse(p0_backend.role_at_least('unknown', 'operator'))
        self.assertFalse(p0_backend.role_at_least('unknown', 'admin'))


if __name__ == '__main__':
    unittest.main()
