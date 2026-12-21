"""Regression tests for AuthKey handling in the dashboard config editor.

Operators must see a mask and must not be able to overwrite the stored
AuthKey when saving ServerConfig.toml through POST /api/config. Admins keep
the ability to view and change it.
"""
import os
import tempfile
import unittest
from unittest import mock

from dashboard import app as dashboard
from dashboard.app import tomllib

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

        roles = {'operator1': 'operator', 'admin1': 'admin'}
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

    def test_operator_get_returns_mask_not_authkey(self):
        content = self.get_config('operator1')
        self.assertNotIn('secret-123', content)
        self.assertIn('AuthKey = "********"', content)
        self.assertEqual(tomllib.loads(content)['General']['AuthKey'], '********')

    def test_operator_post_masked_config_keeps_stored_authkey(self):
        content = self.get_config('operator1')
        edited = content.replace('Name = "BeamMP Server"', 'Name = "Operator Edited"')
        response = self.post_config('operator1', edited)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()['success'])

        saved = self.read_config()
        parsed = tomllib.loads(saved)
        self.assertEqual(parsed['General']['Name'], 'Operator Edited')
        self.assertEqual(parsed['General']['AuthKey'], 'secret-123')
        self.assertNotIn('********', saved)

    def test_operator_post_arbitrary_authkey_keeps_stored_authkey(self):
        content = self.get_config('operator1').replace(
            'AuthKey = "********"', 'AuthKey = "hacked-key"')
        content = content.replace('Port = 30814', 'Port = 30815')
        response = self.post_config('operator1', content)
        self.assertEqual(response.status_code, 200)

        saved = self.read_config()
        parsed = tomllib.loads(saved)
        self.assertEqual(parsed['General']['Port'], 30815)
        self.assertEqual(parsed['General']['AuthKey'], 'secret-123')
        self.assertNotIn('hacked-key', saved)

    def test_operator_post_without_authkey_restores_stored_line(self):
        content = self.get_config('operator1')
        without_authkey = '\n'.join(
            line for line in content.splitlines()
            if not line.lstrip().startswith('AuthKey')) + '\n'
        response = self.post_config('operator1', without_authkey)
        self.assertEqual(response.status_code, 200)

        saved = self.read_config()
        self.assertEqual(tomllib.loads(saved)['General']['AuthKey'], 'secret-123')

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

    def test_invalid_toml_is_rejected_without_writing(self):
        self.login('admin1')
        response = self.client.post('/api/config', json={'content': 'AuthKey = '})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.read_config(), CONFIG_TEMPLATE)


if __name__ == '__main__':
    unittest.main()
