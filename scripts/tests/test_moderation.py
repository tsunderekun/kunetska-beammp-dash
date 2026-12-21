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
                                   lambda *args: audit.append(args), start_sweeper=False)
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
        self.assertEqual(client.post('/api/moderation/ban', json={'pid': 1}).status_code, 200)
        self.assertEqual(client.post('/api/moderation/whitelist', json={'action': 'add', 'beammp': '42'}).status_code, 403)
        role('admin')
        self.assertEqual(client.post('/api/moderation/ban', json={'pid': 2}).json['code'], 'missing_identifier')
        self.assertEqual(client.post('/api/moderation/ban', json={'pid': 1}).status_code, 200)
        self.assertEqual(client.get('/api/moderation').json['bans'][0]['beammp'], '42')
        # Two bans landed on the same player: the operator's and the admin's.
        self.assertEqual(client.post('/api/moderation/unban', json={'ip': '127.0.0.1'}).json['removed'], 2)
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

    def test_migration_mutes_and_sweep(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, 'w') as f:
            json.dump({'version': 1, 'whitelist_enabled': False, 'bans': [], 'whitelist': []}, f)
        self.assertEqual(self.store.read()['version'], 3)
        with open(self.path) as f:
            self.assertEqual(json.load(f)['mutes'], [])
        self.store.add_mute({'beammp': '1', 'ip': 'ip', 'until': 100})
        self.assertFalse(matches({'beammp': '1', 'ip': 'ip'}, '2', 'ip'))
        self.assertTrue(matches({'beammp': '1', 'ip': 'ip'}, '', 'ip'))
        self.assertEqual(self.store.sweep_expired(now=101)['mutes'][0]['beammp'], '1')
        self.store.add_mute({'beammp': '2', 'ip': 'ip', 'until': 0})
        self.assertEqual(self.store.remove_mute('1', 'ip'), 0)
        self.assertEqual(self.store.remove_mute('', 'ip'), 1)

    def test_mute_notifications_audit_and_rate_limit(self):
        app = Flask(__name__)
        app.secret_key = 'test'
        audit, events = [], []
        register_moderation_routes(app, self.path,
            lambda: ([{'id': 1, 'name': 'P', 'beammp': '42', 'ip': 'ip'}], 0, True),
            lambda: session.get('role', 'viewer'), lambda cmd: True,
            lambda *args: audit.append(args), emit=lambda *args: events.append(args), start_sweeper=False)
        client = app.test_client()
        with client.session_transaction() as s:
            s.update(user='operator', role='viewer')
        self.assertEqual(client.post('/api/moderation/mute', json={'pid': 1}).status_code, 403)
        with client.session_transaction() as s:
            s['role'] = 'operator'
        response = client.post('/api/moderation/mute', json={'pid': 1, 'minutes': 2, 'reason': 'spam'})
        self.assertEqual(response.json['entry']['beammp'], '42')
        self.assertNotIn('ip', response.json['entry'])
        self.assertEqual(client.get('/api/moderation').json['mutes'][0]['name'], 'P')
        self.assertEqual(client.post('/api/moderation/unmute', json={'beammp': '42'}).json['removed'], 1)
        self.assertEqual([e[0] for e in events], ['player.mute', 'player.unmute'])
        self.assertEqual(audit[0][2]['minutes'], 2)
        self.assertEqual(audit[0][0], 'operator')
        with client.session_transaction() as s:
            s.update(user='admin', role='admin')
        self.assertEqual(client.post('/api/moderation/whitelist', json={'action': 'enable'}).json['code'], 'whitelist_empty')
        for _ in range(29):
            self.assertEqual(client.post('/api/moderation/whitelist', json={'action': 'disable'}).status_code, 200)
        limited = client.post('/api/moderation/whitelist', json={'action': 'disable'})
        self.assertEqual(limited.status_code, 429)
        self.assertGreater(int(limited.headers['Retry-After']), 0)
        self.assertEqual(client.get('/api/moderation').status_code, 200)

    def test_v2_migration(self):
        os.makedirs(os.path.dirname(self.path))
        original = {'version': 2, 'whitelist_enabled': True, 'bans': [{'until': 0}], 'mutes': [{'until': 0}], 'whitelist': [{'beammp': '1'}]}
        with open(self.path, 'w') as f:
            json.dump(original, f)
        migrated = self.store.read()
        self.assertEqual(migrated['version'], 3)
        self.assertEqual(migrated['identities'], [])
        for key in ('bans', 'mutes', 'whitelist'):
            self.assertEqual(migrated[key], original[key])
        with open(self.path) as f:
            self.assertEqual(json.load(f)['version'], 3)

    def test_identities_and_evasion(self):
        app = Flask(__name__)
        app.secret_key = 'test'
        players = [{'id': 1, 'name': 'First', 'beammp': 'a', 'ip': 'shared'}]
        store = register_moderation_routes(app, self.path, lambda: (players, 0, True),
            lambda: session.get('role', 'viewer'), lambda cmd: True, lambda *args: None, start_sweeper=False)
        client = app.test_client()
        with client.session_transaction() as s:
            s.update(user='admin', role='admin', beammp='a', ip='shared')
        first = client.post('/api/moderation/ban', json={'pid': 1}).json
        self.assertEqual(first['entry']['kind'], 'beammp')
        self.assertFalse(first['evasion'])
        self.assertEqual(len(store.read()['identities']), 1)
        players[:] = [{'id': 2, 'name': 'Second', 'beammp': 'b', 'ip': 'shared'}]
        client.get('/api/players')
        with patch.object(store, '_write', wraps=store._write) as write:
            client.get('/api/players')
            write.assert_not_called()
        second = client.post('/api/moderation/ban', json={'pid': 2}).json
        self.assertTrue(second['evasion'])
        self.assertEqual(second['related'][0]['beammp'], 'a')
        self.assertEqual(client.post('/api/moderation/ban', json={'ip': 'other'}).json['entry']['kind'], 'ip')
        data = client.get('/api/moderation/identities?q=second').json
        self.assertEqual(len(data['identities']), 1)
        self.assertEqual(len(data['shared']), 1)
        with client.session_transaction() as s:
            s['role'] = 'operator'
        self.assertEqual(client.get('/api/moderation/identities').status_code, 403)
        mute = client.post('/api/moderation/mute', json={'pid': 2}).json
        self.assertNotIn('ip', mute['related'][0])

    def test_identity_cap(self):
        state = self.store.read()
        players = [{'beammp': str(i), 'ip': 'ip', 'name': 'P'} for i in range(1001)]
        for i, player in enumerate(players):
            self.store.record(state, [player], i + 1)
        self.assertEqual(len(state['identities']), 1000)
        self.assertNotIn('0', [entry['beammp'] for entry in state['identities']])


if __name__ == '__main__':
    unittest.main()
