import importlib
import os
import tempfile
import time
import unittest
from contextlib import closing
from unittest.mock import patch

from dashboard.metrics import MetricsStore


class MetricsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = MetricsStore(os.path.join(self.temp.name, 'nested', 'metrics.db'))

    def test_empty_and_validation(self):
        result = self.store.read(now=100000)
        self.assertEqual(result['samples'], [])
        self.assertIsNone(result['latest'])
        self.assertEqual(result['max'], {'cpu': 0, 'mem_mb': 0, 'players': 0})
        for value in (4, 1441, '30', True):
            with self.assertRaises(ValueError):
                self.store.read(value)

    def test_order_retention_and_maxima(self):
        self.store.add(3, 4, 5, now=100000)
        self.store.add(10, 2, 1, now=99990)
        self.store.add(1, 1, 1, now=13599)
        result = self.store.read(1440, now=100000)
        self.assertEqual([r['ts'] for r in result['samples']], [99990, 100000])
        self.assertEqual(result['latest']['ts'], 100000)
        self.assertEqual(result['max'], {'cpu': 10, 'mem_mb': 4, 'players': 5})
        self.store.add(0, 0, 0, now=186401)
        self.assertEqual(self.store.read(1440, now=186401)['latest']['ts'], 186401)
        with closing(self.store._connect()) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM samples').fetchone()[0], 1)

    def test_downsample_and_latest(self):
        for i in range(500):
            self.store.add(999 if i == 1 else i, i, i % 10, now=100000 + i)
        result = self.store.read(30, now=100499)
        self.assertEqual(len(result['samples']), 360)
        self.assertEqual(result['samples'][-1], result['latest'])
        self.assertEqual(result['max']['cpu'], 999)


class MetricsApiTests(unittest.TestCase):
    def test_roles_and_bad_window(self):
        with tempfile.TemporaryDirectory() as temp:
            env = {'KUNETSKA_DB_PATH': os.path.join(temp, 'p0.db')}
            with patch.dict(os.environ, env), patch('threading.Thread.start'):
                module = importlib.import_module('dashboard.app')
            store = MetricsStore(os.path.join(temp, 'metrics.db'))
            store.add(2, 3, 4, now=int(time.time()))
            with patch.object(module, 'metrics_store', store), patch.object(module, 'local_user_exists', return_value=False), patch.object(module, 'user_role', side_effect=lambda name: name):
                client = module.app.test_client()
                self.assertEqual(client.get('/api/p0/metrics').status_code, 401)
                for role in ('viewer', 'admin'):
                    with client.session_transaction() as session:
                        session['user'] = role
                    response = client.get('/api/p0/metrics')
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json['latest']['players'], 4)
                    for bad in ('4', '1441', 'abc', '1.5', ''):
                        self.assertEqual(client.get('/api/p0/metrics?minutes=' + bad).status_code, 400)

    def test_stopped_server_is_zero(self):
        module = importlib.import_module('dashboard.app')
        with patch.object(module, 'get_server_process', return_value={'running': False}), patch.object(module, '_player_count') as count:
            self.assertEqual(module._status_metrics(), {'cpu': 0, 'mem_mb': 0, 'players': 0})
            count.assert_not_called()
