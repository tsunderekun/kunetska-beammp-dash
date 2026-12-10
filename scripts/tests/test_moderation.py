import json
import os
import tempfile
import time
import unittest
from unittest.mock import patch

from flask import Flask, session

from dashboard.moderation import ModerationStore, matches, register_moderation_routes


class ModerationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = os.path.join(self.temp.name, 'mod', 'moderation.json')
        self.store = ModerationStore(self.path)

    def test_store_missing_malformed_atomic_and_prune(self):
        self.assertEqual(self.store.read()['bans'], [])
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, 'w') as f:
            f.write('{')
        self.assertFalse(self.store.read()['whitelist_enabled'])
        now = int(time.time())
        with patch('dashboard.moderation.os.replace', wraps=os.replace) as replace:
            self.store.change(lambda d: d['bans'].extend([
                {'beammp': '1', 'ip': '', 'until': 0},
                {'beammp': '', 'ip': '127.0.0.1', 'until': now + 60},
                {'beammp': '3', 'ip': '', 'until': now - 1}]))
            self.assertEqual(os.path.dirname(replace.call_args.args[0]), os.path.dirname(self.path))
        bans = self.store.read()['bans']
        self.assertEqual(len(bans), 2)
        self.assertTrue(matches(bans[0], '1', ''))
        self.assertTrue(matches(bans[1], '', '127.0.0.1'))
        self.assertFalse(matches(bans[0], '', ''))
        with open(self.path) as f:
            self.assertEqual(len(json.load(f)['bans']), 2)

    def test_routes_and_limits(self):
        app = Flask(__name__)
        app.secret_key = 'test'
        audit = []
        commands = []
        players = [{'id': 1, 'name': 'Test', 'beammp': '42', 'ip': '127.0.0.1'},
                   {'id': 2, 'name': 'No ID', 'beammp': '', 'ip': ''}]
        register_moderation_routes(app, self.path, lambda: (players, time.time(), True),
                                   lambda: session.get('role', 'viewer'),
                                   lambda cmd: commands.append(cmd) or True,
                                   lambda *args: audit.append(args))
        client = app.test_client()
        def role(value):
            with client.session_transaction() as s:
                s['user'], s['role'] = 'tester', value
        role('viewer')
        self.assertNotIn('ip', client.get('/api/players').json['players'][0])
        self.assertEqual(client.post('/api/moderation/kick', json={'pid': 1}).status_code, 403)
        role('operator')
        self.assertEqual(client.post('/api/moderation/kick', json={'pid': 1, 'reason': 'a|b'}).status_code, 200)
        self.assertEqual(commands[-1], 'ADMIN|KICK|1|ab')
        self.assertEqual(client.post('/api/moderation/ban', json={'pid': 1}).status_code, 403)
        role('admin')
        self.assertEqual(client.post('/api/moderation/ban', json={'pid': 2}).json['code'], 'missing_identifier')
        self.assertEqual(client.post('/api/moderation/ban', json={'pid': 1}).status_code, 200)
        self.assertEqual(client.get('/api/moderation').json['bans'][0]['beammp'], '42')
        self.assertEqual(client.post('/api/moderation/unban', json={'ip': '127.0.0.1'}).json['removed'], 1)
        self.assertEqual(client.post('/api/moderation/whitelist', json={'action': 'add', 'beammp': '42'}).status_code, 200)
        client.post('/api/moderation/whitelist', json={'action': 'enable'})
        self.assertTrue(client.get('/api/moderation').json['whitelist_enabled'])
        self.assertEqual(client.post('/api/moderation/whitelist', json={'action': 'remove', 'beammp': '42'}).json['removed'], 1)
        self.store.change(lambda d: d['bans'].extend({'until': 0} for _ in range(500)))
        self.assertEqual(client.post('/api/moderation/ban', json={'beammp': '9'}).status_code, 409)
        self.assertIn('moderation.kick', [a[1] for a in audit])
        self.assertIn('moderation.ban', [a[1] for a in audit])
        self.assertIn('moderation.unban', [a[1] for a in audit])
        self.assertIn('moderation.whitelist', [a[1] for a in audit])


if __name__ == '__main__':
    unittest.main()
