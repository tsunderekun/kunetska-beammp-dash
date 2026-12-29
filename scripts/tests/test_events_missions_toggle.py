"""Solo missions is controlled by the optional ``missions`` module flag."""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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
        self.unauthorized = False

    def guard(self, admin=False, mutate=False):
        if self.unauthorized:
            return {}, 401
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

    def test_shipped_manifest_declares_missions_module(self):
        manifest = self._manifest()
        self.assertEqual(1, manifest.get('schema_version'))
        self.assertTrue(manifest.get('bundle_version'))
        module = self._manifest_module('missions')
        self.assertIs(True, module['optional'])
        self.assertIs(True, module['enabled'])
        self.assertEqual('server_restart_and_client_reconnect', module['restart_policy'])
        self.assertIn('runtime/mission_stats.json', module['state_files'])
        self.assertIn('core', [req['id'] for req in module['requires']])

    def test_non_admin_cannot_toggle_missions(self):
        self.runtime_state.admin = False
        original_manifest = Path(self.manifest).read_text(encoding='utf-8')
        requests = (
            ('/api/p0/modules/missions/disable', {}, 'module.disable'),
            ('/api/p0/modules/missions/enable', {}, 'module.enable'),
            ('/api/p0/modules/bulk', {'action': 'disable', 'ids': ['missions']}, 'module.bulk'),
        )
        for path, payload, action in requests:
            with self.subTest(path=path):
                response = self.client.post(path, json=payload)
                self.assertEqual(403, response.status_code, response.get_json())
                body = response.get_json()
                self.assertIs(False, body['success'])
                self.assertEqual('admin_required', body['code'])
        self.assertEqual(original_manifest, Path(self.manifest).read_text(encoding='utf-8'))
        self.assertIs(True, self._manifest_module('missions')['enabled'])
        self.assertFalse(os.path.exists(self.runtime))
        self.assertEqual(200, self.client.get('/api/p0/modules').status_code)
        self.assertEqual(
            [('module.disable', 'denied'), ('module.enable', 'denied'), ('module.bulk', 'denied')],
            [(action, detail.get('result')) for action, detail in self.runtime_state.audits])
        self.assertTrue(all(detail.get('role') == 'viewer'
                            for _action, detail in self.runtime_state.audits))

    def test_anonymous_gets_401_without_changes(self):
        self.runtime_state.unauthorized = True
        original_manifest = Path(self.manifest).read_text(encoding='utf-8')
        for path, payload in (
            ('/api/p0/modules/missions/disable', {}),
            ('/api/p0/modules/missions/enable', {}),
            ('/api/p0/modules/bulk', {'action': 'disable', 'ids': ['missions']}),
        ):
            with self.subTest(path=path):
                response = self.client.post(path, json=payload)
                self.assertEqual(401, response.status_code, response.get_json())
                body = response.get_json()
                self.assertIs(False, body['success'])
                self.assertEqual('unauthorized', body['code'])
        self.assertEqual(401, self.client.get('/api/p0/modules').status_code)
        self.assertEqual(original_manifest, Path(self.manifest).read_text(encoding='utf-8'))
        self.assertIs(True, self._manifest_module('missions')['enabled'])
        self.assertFalse(os.path.exists(self.runtime))
        self.assertEqual([], self.runtime_state.audits)

    def test_missing_or_broken_manifest_returns_503_without_changes(self):
        sentinel = 'core=1\nmissions=1\n'
        with open(self.runtime, 'w', encoding='utf-8') as handle:
            handle.write(sentinel)
        os.remove(self.manifest)
        response = self.client.post('/api/p0/modules/missions/disable', json={})
        self.assertEqual(503, response.status_code, response.get_json())
        body = response.get_json()
        self.assertIs(False, body['success'])
        self.assertEqual('manifest_error', body['code'])
        self.assertFalse(os.path.exists(self.manifest))
        with open(self.runtime, encoding='utf-8') as handle:
            self.assertEqual(sentinel, handle.read())
        self.assertEqual(503, self.client.get('/api/p0/modules').status_code)

        for raw, expected_code in (
            ('{not json', 'manifest_error'),
            (json.dumps({'schema_version': 2, 'bundle_version': '1.0.0', 'modules': []}),
             'manifest_invalid'),
        ):
            with self.subTest(raw=raw):
                Path(self.manifest).write_text(raw, encoding='utf-8')
                response = self.client.post('/api/p0/modules/missions/enable', json={})
                self.assertEqual(503, response.status_code, response.get_json())
                body = response.get_json()
                self.assertIs(False, body['success'])
                self.assertEqual(expected_code, body['code'])
                self.assertEqual(raw, Path(self.manifest).read_text(encoding='utf-8'))
                with open(self.runtime, encoding='utf-8') as handle:
                    self.assertEqual(sentinel, handle.read())

    def test_write_failure_rolls_back_manifest_and_runtime(self):
        original_manifest = Path(self.manifest).read_text(encoding='utf-8')
        original_runtime = p0_modules._module_runtime_text(self._manifest())
        with open(self.runtime, 'w', encoding='utf-8') as handle:
            handle.write(original_runtime)
        real_write = p0_modules._fsutil.atomic_write_text
        calls = []

        def flaky(path, text, **kwargs):
            calls.append((path, text))
            if len(calls) == 2:
                raise OSError('disk full')
            return real_write(path, text, **kwargs)

        with mock.patch.object(p0_modules._fsutil, 'atomic_write_text', side_effect=flaky):
            with self.assertLogs(self.app.logger, 'ERROR'):
                response = self.client.post('/api/p0/modules/missions/disable', json={})
        self.assertEqual(500, response.status_code, response.get_json())
        body = response.get_json()
        self.assertIs(False, body['success'])
        self.assertEqual('write_failed', body['code'])
        self.assertEqual(original_manifest, Path(self.manifest).read_text(encoding='utf-8'))
        with open(self.runtime, encoding='utf-8') as handle:
            self.assertEqual(original_runtime, handle.read())
        self.assertEqual(4, len(calls))
        self.assertTrue(calls[0][0].endswith('modules.json'))
        self.assertTrue(calls[1][0].endswith('modules.runtime'))
        self.assertTrue(calls[2][0].endswith('modules.json'))
        self.assertTrue(calls[3][0].endswith('modules.runtime'))
        with p0_core._connect(self.db) as conn:
            recovery = conn.execute(
                "SELECT value FROM settings WHERE key='modules_recovery_status'").fetchone()
            pending = conn.execute(
                "SELECT value FROM settings WHERE key='modules_pending_restart'").fetchone()
            committed = conn.execute(
                "SELECT COUNT(*) FROM audit WHERE action='module.disable'").fetchone()[0]
        self.assertEqual('clean', recovery['value'])
        self.assertIsNone(pending)
        self.assertEqual(0, committed)
        self.assertEqual(
            [(action, detail.get('result'), detail.get('error'))
             for action, detail in self.runtime_state.audits],
            [('module.disable', 'rejected', 'write_failed')])

    def test_audit_records_enable_disable_and_bulk(self):
        with self.client.session_transaction() as session:
            session['user'] = 'module_auditor'
        self.assertEqual(200, self.client.post(
            '/api/p0/modules/missions/disable', json={}).status_code)
        self.assertEqual(200, self.client.post(
            '/api/p0/modules/missions/enable', json={}).status_code)
        self.assertEqual(200, self.client.post(
            '/api/p0/modules/bulk',
            json={'action': 'disable', 'ids': ['missions']}).status_code)
        self.assertEqual(200, self.client.post(
            '/api/p0/modules/bulk',
            json={'action': 'enable', 'ids': ['missions']}).status_code)
        with p0_core._connect(self.db) as conn:
            rows = conn.execute('SELECT user, action, detail FROM audit ORDER BY id').fetchall()
        self.assertEqual(['module.disable', 'module.enable', 'module.bulk', 'module.bulk'],
                         [row['action'] for row in rows])
        self.assertTrue(all(row['user'] == 'module_auditor' for row in rows))
        details = [json.loads(row['detail']) for row in rows]
        self.assertTrue(all(detail['result'] == 'committed' for detail in details))
        self.assertTrue(all(detail['changed'] == ['missions'] for detail in details))
        self.assertTrue(all(detail['ids'] == ['missions'] for detail in details))
        self.assertEqual('disable', details[2]['action'])
        self.assertEqual('enable', details[3]['action'])

    def test_toggle_preserves_mission_results_and_stats_file(self):
        server_dir = os.path.dirname(self.runtime)
        stats_dir = os.path.join(server_dir, 'runtime')
        os.makedirs(stats_dir, exist_ok=True)
        stats_path = os.path.join(stats_dir, 'mission_stats.json')
        stats_content = '{"completed": 3, "best_score": 420}\n'
        Path(stats_path).write_text(stats_content, encoding='utf-8')
        with p0_core._connect(self.db) as conn:
            conn.execute(
                'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                'distance,time,reason,ts,season_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                (1, 'driver', 'taxi', 'econom', 100, 5, 1000.0, 60, 'completed',
                 1700000000, 1))
        for path, payload in (
            ('/api/p0/modules/missions/disable', {}),
            ('/api/p0/modules/missions/enable', {}),
        ):
            with self.subTest(path=path):
                response = self.client.post(path, json=payload)
                self.assertEqual(200, response.status_code, response.get_json())
                self.assertEqual(stats_content, Path(stats_path).read_text(encoding='utf-8'))
                with p0_core._connect(self.db) as conn:
                    rows = conn.execute(
                        'SELECT pid, name, score, reason FROM mission_results').fetchall()
                self.assertEqual([(1, 'driver', 100, 'completed')],
                                 [tuple(row) for row in rows])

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
