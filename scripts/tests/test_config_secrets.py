"""Regression tests for AuthKey handling in the dashboard config editor.

ServerConfig.toml is an admin-only surface: the file holds the BeamMP AuthKey
and the server-wide settings. Operators and viewers get 403 on both read and
write, and admins keep full control over the AuthKey.
"""
import os
import tempfile
import unittest
from unittest import mock

from scripts.tests.dashboard_fixture import app as dashboard
tomllib = dashboard.tomllib

CONFIG_TEMPLATE = (
    '[General]\n'
    'Name = "BeamMP Server"\n'
    'AuthKey = "secret-123"\n'
    'Port = 30814\n'
    '\n'
    '[Misc]\n'
    'SendErrors = true\n'
)


class ConfigSecretsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config_path = os.path.join(self.tmp.name, 'ServerConfig.toml')
        self.write_config(CONFIG_TEMPLATE)

        roles = {'operator1': 'operator', 'admin1': 'admin', 'viewer1': 'viewer'}
        patchers = [
            mock.patch.object(dashboard, 'CONFIG_PATH', self.config_path),
            mock.patch.object(dashboard, 'user_role',
                              side_effect=lambda user: roles.get(user)),
            mock.patch.object(dashboard, 'local_user_exists', return_value=False),
            mock.patch.object(dashboard, 'local_user_enabled', return_value=True),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

        self.client = dashboard.app.test_client()

    def write_config(self, text):
        with open(self.config_path, 'w', encoding='utf-8') as handle:
            handle.write(text)

    def read_config(self):
        with open(self.config_path, encoding='utf-8') as handle:
            return handle.read()

    def login(self, username):
        with self.client.session_transaction() as session:
            session['user'] = username
            session['auth_type'] = 'local'

    def get_config(self, username):
        self.login(username)
        response = self.client.get('/api/config')
        self.assertEqual(response.status_code, 200)
        return response.get_json()['content']

    def post_config(self, username, content):
        self.login(username)
        return self.client.post('/api/config', json={'content': content})

    def test_operator_and_viewer_cannot_read_or_write_config(self):
        for username in ('operator1', 'viewer1'):
            with self.subTest(user=username):
                self.login(username)
                self.assertEqual(403, self.client.get('/api/config').status_code)
                self.assertEqual(403, self.client.post(
                    '/api/config', json={'content': CONFIG_TEMPLATE}).status_code)
        self.assertEqual(CONFIG_TEMPLATE, self.read_config())

    def test_admin_get_and_post_can_change_authkey(self):
        content = self.get_config('admin1')
        self.assertIn('AuthKey = "secret-123"', content)

        edited = content.replace(
            'AuthKey = "secret-123"', 'AuthKey = "admin-new-key"')
        response = self.post_config('admin1', edited)
        self.assertEqual(response.status_code, 200)

        saved = self.read_config()
        parsed = tomllib.loads(saved)
        self.assertEqual(parsed['General']['AuthKey'], 'admin-new-key')

    def test_admin_can_rewrite_the_whole_file(self):
        content = self.get_config('admin1')
        edited = content.replace('Name = "BeamMP Server"', 'Name = "Admin Edited"')
        response = self.post_config('admin1', edited)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()['success'])

        saved = self.read_config()
        parsed = tomllib.loads(saved)
        self.assertEqual(parsed['General']['Name'], 'Admin Edited')
        self.assertEqual(parsed['General']['AuthKey'], 'secret-123')

    def test_invalid_toml_is_rejected_without_writing(self):
        self.login('admin1')
        response = self.client.post('/api/config', json={'content': 'AuthKey = '})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.read_config(), CONFIG_TEMPLATE)


if __name__ == '__main__':
    unittest.main()
