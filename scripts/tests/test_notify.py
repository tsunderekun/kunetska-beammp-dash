import copy
import hashlib
import hmac
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from dashboard import notify


class NotifyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.notifier = notify.Notifier(os.path.join(self.temp.name, 'notify.json'), start=False)

    def test_generic_signature(self):
        settings = copy.deepcopy(notify.DEFAULTS)
        settings.update(url='https://example.test/hook', secret='private')
        _, headers, body = notify.build_request(settings, 'race.start', {'a': 1})
        self.assertEqual(headers['X-Kunetska-Signature'], 'sha256=' + hmac.new(b'private', body, hashlib.sha256).hexdigest())
        self.assertEqual(json.loads(body)['event'], 'race.start')

    def test_discord_and_telegram_payloads(self):
        settings = copy.deepcopy(notify.DEFAULTS)
        settings.update(mode='discord', url='https://example.test/hook')
        url, _, body = notify.build_request(settings, 'x' * 500, {}, 'z' * 8000, True)
        payload = json.loads(body)
        self.assertIn('wait=true', url)
        self.assertEqual(payload['allowed_mentions'], {'parse': []})
        self.assertEqual(len(payload['embeds'][0]['title']), 256)
        self.assertEqual(len(payload['embeds'][0]['description']), 4096)
        settings['mode'] = 'telegram'
        settings['telegram'].update(bot_token='secret', chat_id='42')
        url, _, body = notify.build_request(settings, 'x', {}, '<&>' * 2000)
        payload = json.loads(body)
        self.assertTrue(url.endswith('/sendMessage'))
        self.assertLessEqual(len(payload['text']), 4096)
        self.assertTrue(payload['text'].startswith('&lt;&amp;&gt;'))
        self.assertEqual(payload['link_preview_options'], {'is_disabled': True})

    def test_mask_filter_and_round_trip(self):
        masked = self.notifier.save({'enabled': True, 'url': 'https://example.test/secret', 'secret': 'abc',
                                     'proxy': 'socks5h://user:pass@example.test:1080',
                                     'telegram': {'token': 'token123', 'chat_id': '123'}})
        self.assertNotIn('secret', masked)
        self.assertNotIn('secret', json.dumps(masked['telegram']))
        self.assertTrue(masked['telegram']['token_set'])
        self.assertTrue(masked['proxy_set'])
        self.assertEqual(masked['proxy'], '')
        self.notifier.save(dict(masked, url='', secret='', proxy='', telegram=dict(masked['telegram'], token='')))
        self.assertEqual(self.notifier._load()['telegram']['bot_token'], 'token123')
        self.assertEqual(self.notifier._load()['proxy'], 'socks5h://user:pass@example.test:1080')
        self.assertTrue(self.notifier.emit('race.start', {}))
        self.assertFalse(self.notifier.emit('player.join', {}))

    def test_retry_and_terminal(self):
        self.notifier.save({'url': 'https://example.test/hook', 'min_interval': 0})
        with patch.object(notify.proxy, 'request', side_effect=[(429, {'Retry-After': '7'}, b''), (500, {}, b''), (200, {}, b'')]) as request, patch.object(notify.time, 'sleep') as sleep:
            self.notifier._deliver('race.start', {}, None)
            self.assertEqual(request.call_count, 3)
            self.assertEqual([c.args[0] for c in sleep.call_args_list], [7, 10])
        with patch.object(notify.proxy, 'request', return_value=(404, {}, b'')) as request:
            self.notifier._deliver('race.start', {}, None)
            self.assertEqual(request.call_count, 1)
        self.assertEqual(self.notifier.status()['sent'], 1)
        self.assertEqual(self.notifier.status()['failed'], 1)

    def test_synchronous_test(self):
        self.notifier.save({'url': 'https://example.test/hook', 'mode': 'discord', 'min_interval': 0})
        with patch.object(notify.proxy, 'request', return_value=(200, {}, b'{}')) as request:
            self.assertTrue(self.notifier.test()['success'])
            self.assertIn('wait=true', request.call_args.args[0])


class NotifyApiTests(unittest.TestCase):
    def test_admin_and_audit(self):
        with tempfile.TemporaryDirectory() as directory:
            env = {'DASHBOARD_SECRET': 'test-key', 'KUNETSKA_DB_PATH': os.path.join(directory, 'test.db'),
                   'KUNETSKA_NOTIFY_PATH': os.path.join(directory, 'notify.json'),
                   'BEAMMP_DIR': directory}
            with patch.dict(os.environ, env):
                from dashboard import app as module
                client = module.app.test_client()
                with client.session_transaction() as session:
                    session['user'] = 'tester'
                with patch.object(module, 'local_user_exists', return_value=False), patch.object(module, 'user_role', return_value='admin'):
                    response = client.post('/api/notify/settings', json={'url': 'https://example.test/hook', 'telegram': {'token': 'test-token'}})
                    self.assertEqual(response.status_code, 200)
                    self.assertTrue(response.json['settings']['telegram']['token_set'])
                    self.assertIn('queue_size', response.json['status'])
                    with patch.object(notify.proxy, 'request', return_value=(200, {}, b'{}')):
                        response = client.post('/api/notify/test')
                    self.assertTrue(response.json['success'])
                    self.assertIsInstance(response.json['status'], dict)
                    self.assertEqual(client.get('/api/notify/settings').status_code, 200)
                with patch.object(module, 'local_user_exists', return_value=False), patch.object(module, 'user_role', return_value='viewer'):
                    self.assertEqual(client.get('/api/notify/status').status_code, 403)
                import sqlite3
                from dashboard import p0_backend
                db = sqlite3.connect(p0_backend._RBAC_DB_PATH)
                try:
                    actions = [row[0] for row in db.execute('SELECT action FROM audit')]
                finally:
                    db.close()
                self.assertIn('notify.settings', actions)
                self.assertIn('notify.test', actions)


if __name__ == '__main__':
    unittest.main()
