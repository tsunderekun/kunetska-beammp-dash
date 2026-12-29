"""Solo missions is controlled by the optional ``missions`` module flag."""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from flask import Flask

from dashboard import p0_core
from dashboard import p0_modules


ROOT = Path(__file__).resolve().parents[2]
MANIFEST_SOURCE = ROOT / 'plugins' / 'server' / 'KunetskaEvents' / 'modules.json'


class _Runtime:
    def __init__(self, app, db_path, manifest_path):
        self.app = app
        self.db_path = db_path
        self.module_manifest_path = manifest_path
        self.audits = []
        self.admin = True

    def guard(self, admin=False, mutate=False):
        if admin and not self.admin:
            return {}, 403
        return None

    def audited(self, action, detail):
        self.audits.append((action, detail))


class EventsMissionsToggleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='ke-missions-module-')
        self.addCleanup(self.tmp.cleanup)
        server_dir = os.path.join(self.tmp.name, 'Resources', 'Server', 'KunetskaEvents')
        os.makedirs(server_dir, exist_ok=True)
        self.manifest = os.path.join(server_dir, 'modules.json')
        self.runtime = os.path.join(server_dir, 'modules.runtime')
        shutil.copyfile(MANIFEST_SOURCE, self.manifest)
        self.db = os.path.join(self.tmp.name, 'kunetska.db')
        p0_core._init_db(self.db)
        self.app = Flask(__name__)
        self.app.secret_key = 'test-secret'
        self.runtime_state = _Runtime(self.app, self.db, self.manifest)
        p0_modules.register_module_routes(self.app, self.runtime_state)
        self.client = self.app.test_client()

    def _manifest(self):
        with open(self.manifest, encoding='utf-8') as handle:
            return json.load(handle)

    def _manifest_module(self, module_id):
        return next(item for item in self._manifest()['modules'] if item['id'] == module_id)

    def _runtime_lines(self):
        with open(self.runtime, encoding='utf-8') as handle:
            return handle.read().splitlines()

    def test_modules_api_lists_missions_optional(self):
        response = self.client.get('/api/p0/modules')
        self.assertEqual(200, response.status_code, response.get_json())
        payload = response.get_json()
        module = next(item for item in payload['modules'] if item['id'] == 'missions')
        self.assertIs(True, module['optional'])
        self.assertIs(True, payload['flags']['missions'])
        self.assertIs(False, payload['pending_restart'])
        self.assertEqual('ok', payload['health'])

    def test_disable_and_enable_write_manifest_and_runtime(self):
        response = self.client.post('/api/p0/modules/missions/disable', json={})
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertIn('missions', response.get_json()['changed'])
        self.assertIs(True, response.get_json()['pending_restart'])
        self.assertIs(False, self._manifest_module('missions')['enabled'])
        self.assertIn('missions=0', self._runtime_lines())
        payload = self.client.get('/api/p0/modules').get_json()
        self.assertIs(False, payload['flags']['missions'])
        self.assertIs(True, payload['pending_restart'])
        self.assertEqual('pending_restart', payload['health'])
        self.assertEqual('pending_restart',
                         next(item for item in payload['modules']
                              if item['id'] == 'missions')['health'])

        response = self.client.post('/api/p0/modules/missions/enable', json={})
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertIs(True, self._manifest_module('missions')['enabled'])
        self.assertIn('missions=1', self._runtime_lines())
        self.assertIs(True, response.get_json()['pending_restart'])
        self.assertIs(True, self.client.get('/api/p0/modules').get_json()['flags']['missions'])

    def test_non_admin_cannot_toggle_missions(self):
        self.runtime_state.admin = False
        response = self.client.post('/api/p0/modules/missions/disable', json={})
        self.assertEqual(403, response.status_code, response.get_json())
        self.assertIs(True, self._manifest_module('missions')['enabled'])
        self.assertFalse(os.path.exists(self.runtime))
        self.assertEqual(200, self.client.get('/api/p0/modules').status_code)

    def test_bulk_toggle_updates_missions_runtime_flag(self):
        response = self.client.post('/api/p0/modules/bulk',
                                    json={'action': 'disable', 'ids': ['missions']})
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertIs(False, self._manifest_module('missions')['enabled'])
        self.assertIn('missions=0', self._runtime_lines())
        response = self.client.post('/api/p0/modules/bulk',
                                    json={'action': 'enable', 'ids': ['missions']})
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertIs(True, self._manifest_module('missions')['enabled'])
        self.assertIn('missions=1', self._runtime_lines())


if __name__ == '__main__':
    unittest.main()
