import copy
import hashlib
import hmac
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from dashboard import notify

LANGUAGES = {'en', 'ru', 'de', 'es', 'pt-br', 'fr', 'pl'}


class NotifyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.notifier = notify.Notifier(os.path.join(self.temp.name, 'notify.json'), start=False)

    def test_generic_signature(self):
        settings = copy.deepcopy(notify.DEFAULTS)
        settings['targets']['generic'].update(enabled=True, url='https://example.test/hook', secret='private')
        _, headers, body = notify.build_request(settings, 'race.start', {'a': 1})
        self.assertEqual(headers['X-Kunetska-Signature'], 'sha256=' + hmac.new(b'private', body, hashlib.sha256).hexdigest())
        self.assertEqual(json.loads(body)['event'], 'race.start')

    def test_moderation_formatting(self):
        for event, color in [('kick', 'warning'), ('ban', 'critical'), ('mute', 'warning'),
                             ('unban', 'success'), ('unmute', 'success')]:
            key = 'player.' + event
            self.assertFalse(notify.DEFAULTS['events'][key])
            for language, labels in [('en', ('Player', 'Reason', 'By')), ('ru', ('Игрок', 'Причина', 'Модератор'))]:
                rich = notify.format_event(key, {'name': 'P', 'reason': 'spam', 'until': 0, 'by': 'admin'}, language)
                self.assertEqual(rich['color'], notify.COLORS[color])
                self.assertTrue(set(labels).issubset({f['name'] for f in rich['fields']}))
                if event in ('ban', 'mute'):
                    self.assertIn('Навсегда' if language == 'ru' else 'Permanent', [f['value'] for f in rich['fields']])

    def test_discord_and_telegram_payloads(self):
        settings = copy.deepcopy(notify.DEFAULTS)
        settings['targets']['discord'].update(enabled=True, url='https://example.test/hook')
        url, _, body = notify.build_request(settings, 'x' * 500, {}, 'z' * 8000, True)
        payload = json.loads(body)
        self.assertIn('wait=true', url)
        self.assertEqual(payload['allowed_mentions'], {'parse': []})
        self.assertEqual(len(payload['embeds'][0]['title']), 256)
        self.assertEqual(len(payload['embeds'][0]['description']), 4096)
        settings['targets']['telegram'].update(enabled=True, bot_token='secret', chat_id='42')
        requests = notify.build_requests(settings, 'test', {})
        self.assertEqual([r['target'] for r in requests], ['discord', 'telegram'])
        settings['targets']['discord']['enabled'] = False
        url, _, body = notify.build_request(settings, 'x', {}, '<&>' * 2000)
        payload = json.loads(body)
        self.assertTrue(url.endswith('/sendMessage'))
        self.assertLessEqual(len(payload['text']), 4096)
        self.assertIn('&lt;&amp;&gt;', payload['text'])
        self.assertEqual(payload['link_preview_options'], {'is_disabled': True})

    def test_mask_filter_and_round_trip(self):
        masked = self.notifier.save({'enabled': True, 'targets': {'generic': {'enabled': True, 'url': 'https://example.test/secret', 'secret': 'abc'},
                                     'discord': {'url': 'https://example.test/discord'},
                                     'telegram': {'bot_token': 'token123', 'chat_id': '123'}},
                                     'proxy': 'socks5h://user:pass@example.test:1080',
                                     })
        self.assertNotIn('token123', json.dumps(masked))
        self.assertEqual(masked['targets']['telegram']['bot_token'], '••••••••')
        self.assertTrue(masked['proxy_set'])
        self.assertEqual(masked['proxy'], '')
        self.notifier.save(masked)
        self.notifier.save({'targets': {'generic': {'url': ''}}})
        self.assertEqual(self.notifier._load()['targets']['telegram']['bot_token'], 'token123')
        self.assertEqual(self.notifier._load()['targets']['discord']['url'], 'https://example.test/discord')
        self.assertEqual(self.notifier._load()['targets']['generic']['secret'], 'abc')
        self.assertEqual(self.notifier._load()['proxy'], 'socks5h://user:pass@example.test:1080')
        self.assertTrue(self.notifier.emit('race.start', {}))
        self.assertFalse(self.notifier.emit('player.join', {}))

    def test_retry_and_terminal(self):
        self.notifier.save({'targets': {'generic': {'enabled': True, 'url': 'https://example.test/hook'}}, 'min_interval': 0})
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
        self.notifier.save({'targets': {'discord': {'enabled': True, 'url': 'https://example.test/hook'}}, 'min_interval': 0})
        with patch.object(notify.proxy, 'request', return_value=(200, {}, b'{}')) as request:
            self.assertTrue(self.notifier.test()['success'])
            self.assertIn('wait=true', request.call_args.args[0])

    def test_rich_localization_and_standings(self):
        data = {'format': 'sprint', 'track': 'West', 'participants': [{'name': 'Ann'}, {'name': 'Bob'}],
                'reason': 'finished', 'results': [{'name': 'Bob', 'place': None, 'disq': True},
                {'name': 'Ann', 'place': 1, 'time': 12, 'penalty_sec': 2, 'score': 5}]}
        rich = notify.format_event('race.finish', data, 'ru')
        self.assertEqual(rich['title'], 'Спринт · West')
        self.assertEqual(rich['color'], 0xF2B632)
        self.assertIn('🥇 Ann · 12.0 · +2 с · 5 очк.', rich['text'])
        self.assertIn('• Bob · DSQ', rich['text'])
        self.assertIn('Победитель', [f['name'] for f in rich['fields']])
        self.assertIn('Финиш', [f['value'] for f in rich['fields'] if f['name'] == 'Причина'])
        self.assertEqual(notify.format_event('server.start', {}, 'en')['title'], 'Server started')
        self.assertEqual(notify.format_event('backup', {'ok': False})['color'], 0xE5484D)

    def test_event_payload_unwraps_ndjson_envelope(self):
        item = {'ts': 1, 'type': 'race_start', 'data': {'race_id': 'r1', 'track': 'West',
                'format': 'sprint', 'car': 'Aria', 'participants': [{'name': 'Ann'}]}}
        payload = notify.event_payload(item)
        self.assertEqual(payload['race_id'], 'r1')
        self.assertEqual(payload['car'], 'Aria')
        flat = {'race_id': 'r2', 'track': 'East'}
        self.assertIs(notify.event_payload(flat), flat)
        self.assertEqual(notify.event_payload(None), {})

    def test_race_start_includes_car_and_participants(self):
        data = {'race_id': 'r1', 'format': 'sprint', 'track': 'West', 'car': 'Aria',
                'participants': [{'name': 'Ann'}, {'name': 'Bob'}]}
        rich = notify.format_event('race.start', data, 'ru')
        names = [field['name'] for field in rich['fields']]
        self.assertIn('Формат', names)
        self.assertIn('Трасса', names)
        self.assertIn('Машина', names)
        self.assertIn('Участники', names)
        self.assertIn('Aria', [field['value'] for field in rich['fields'] if field['name'] == 'Машина'])

    def test_manual_finish_and_finish_reason_are_readable(self):
        data = {'format': 'sprint', 'track': 'вручную', 'reason': 'all_finished',
                'participants': [{'name': 'Ann'}],
                'results': [{'name': 'Ann', 'place': 1, 'time': 12}]}
        rich = notify.format_event('race.finish', data, 'ru')
        self.assertEqual(rich['title'], 'Спринт · финиш задан вручную')
        fields = {field['name']: field['value'] for field in rich['fields']}
        self.assertEqual(fields['Трасса'], 'финиш задан вручную')
        self.assertEqual(fields['Причина'], 'Все финишировали')
        english = notify.format_event('race.finish', data, 'en')
        self.assertEqual(english['title'], 'Sprint · finish set manually')
        self.assertIn('All finished', [field['value'] for field in english['fields']])

    def test_heat_final_stage_keeps_manual_finish_readable(self):
        data = {'format': 'heat_final', 'track': 'вручную · финал', 'reason': 'all_finished',
                'participants': [{'name': 'Ann'}],
                'results': [{'name': 'Ann', 'place': 1, 'time': 12}]}
        rich = notify.format_event('race.finish', data, 'ru')
        self.assertEqual(rich['title'], 'Хит+финал · финиш задан вручную · финал')
        fields = {field['name']: field['value'] for field in rich['fields']}
        self.assertEqual(fields['Трасса'], 'финиш задан вручную · финал')

    def test_translation_tables_complete(self):
        for table in (notify.TITLES, notify.LABELS, notify.FORMAT_LABELS, notify.REASON_LABELS,
                      {'permanent': notify.PERMANENT, 'penalty': notify.PENALTY, 'score': notify.SCORE,
                       'manual': notify.MANUAL_FINISH}):
            for key, translations in table.items():
                with self.subTest(key=key):
                    self.assertEqual(set(translations), LANGUAGES)
                    self.assertTrue(all(isinstance(v, str) and v.strip() for v in translations.values()))

    def test_all_languages_and_validation(self):
        for language in LANGUAGES:
            with self.subTest(language=language):
                settings = copy.deepcopy(notify.DEFAULTS)
                settings['targets']['generic'].update(enabled=True, url='https://example.test/hook')
                settings['language'] = language
                notify._validate(settings)
                self.assertEqual(self.notifier.save({'language': language})['language'], language)
                for event in notify.TITLES:
                    rich = notify.format_event(event, {}, language)
                    _, _, body = notify.build_request(settings, event, {})
                    for title in (rich['title'], json.loads(body)['title']):
                        self.assertTrue(title)
                        self.assertNotIn('{', title)
                        self.assertNotIn('}', title)
                rich = notify.format_event('race.finish', {'format': 'drag', 'reason': 'timeout',
                    'results': [{'name': 'A', 'place': 1, 'penalty_sec': 2, 'score': 5}]}, language)
                self.assertIn('+2 с' if language == 'ru' else '+2 s', rich['text'])
                self.assertIn('5 очк.' if language == 'ru' else '5 pts', rich['text'])
        settings['language'] = 'pt'
        with self.assertRaisesRegex(ValueError, 'Invalid language'):
            notify._validate(settings)
        with self.assertRaisesRegex(ValueError, 'Invalid language'):
            self.notifier.save({'language': 'pt'})
        self.assertEqual(self.notifier.save({'language': 'pt-br'})['language'], 'pt-br')

    def test_missing_translation_falls_back_to_english(self):
        for table, key in ((notify.TITLES, 'server.start'), (notify.LABELS, 'Version'),
                           (notify.FORMAT_LABELS, 'sprint'), (notify.REASON_LABELS, 'finished')):
            with self.subTest(key=key), patch.dict(table[key]):
                del table[key]['de']
                rich = notify.format_event('server.start', {'version': '1'}, 'de')
                race = notify.format_event('race.finish', {'format': 'sprint', 'reason': 'finished'}, 'de')
                if table is notify.TITLES:
                    self.assertEqual(rich['title'], 'Server started')
                elif table is notify.LABELS:
                    self.assertEqual(rich['fields'][0]['name'], 'Version')
                elif table is notify.FORMAT_LABELS:
                    self.assertEqual(race['title'], 'Sprint')
                else:
                    self.assertIn('Finished', [field['value'] for field in race['fields']])

    def test_rich_payloads_and_limits(self):
        settings = copy.deepcopy(notify.DEFAULTS)
        settings['targets']['discord'].update(enabled=True, url='https://example.test/hook')
        _, _, body = notify.build_request(settings, 'race.start', {'track': 'x' * 9000, 'format': 'f'})
        embed = json.loads(body)['embeds'][0]
        self.assertEqual(embed['color'], 0x3E63DD)
        self.assertLessEqual(sum(len(f['name']) + len(f['value']) for f in embed['fields']) + len(embed['title']) + len(embed['description']) + len(embed['footer']['text']), 6000)
        self.assertTrue(all(len(f['value']) <= 1024 for f in embed['fields']))
        settings['targets']['discord']['enabled'] = False
        settings['targets']['telegram']['enabled'] = True
        for mode, expected in [('HTML', '&lt;&amp;&gt;'), ('MarkdownV2', r'\_\*\[')]:
            settings['targets']['telegram']['parse_mode'] = mode
            _, _, body = notify.build_request(settings, 'player.join', {'name': '<&>_*[' * 2000}, text='<&>_*[')
            message = json.loads(body)['text']
            self.assertLessEqual(len(message), 4096)
            self.assertIn(expected, message)
        settings['targets']['telegram']['enabled'] = False
        settings['targets']['generic']['enabled'] = True
        _, _, body = notify.build_request(settings, 'player.join', {'name': 'Ann'})
        self.assertEqual(json.loads(body)['fields'][0]['value'], 'Ann')
        self.assertIn('title', json.loads(body))

    def test_digest_and_dedup(self):
        rich = notify.format_event('player.digest', {'joins': [{'name': 'Ann', 'online': 3, 'max': 16}],
                                  'leaves': [{'name': 'Bob', 'online': 2, 'max': 16}]})
        self.assertEqual(rich['text'], '+ Ann (3/16)\n- Bob (2/16)')
        self.notifier.save({'enabled': True, 'targets': {'generic': {'enabled': True, 'url': 'https://example.test/hook'}}, 'crash_dedup_seconds': 600})
        with patch.object(notify.time, 'monotonic', side_effect=[100, 101, 701]):
            self.assertTrue(self.notifier.emit('server.crash', {}))
            self.assertFalse(self.notifier.emit('server.crash', {}))
            self.assertTrue(self.notifier.emit('race.start', {}))
            self.assertTrue(self.notifier.emit('server.crash', {}))
        self.assertEqual(self.notifier.queue.get()[1]['recent_count'], 1)
        self.notifier.queue.get()
        self.assertEqual(self.notifier.queue.get()[1]['recent_count'], 2)

    def test_old_settings_and_validation(self):
        with open(self.notifier.path, 'w', encoding='utf-8') as output:
            json.dump({'enabled': False, 'telegram': {'chat_id': '1', 'bot_token': 'token'}, 'mode': 'telegram'}, output)
        settings = self.notifier.settings()
        self.assertEqual(settings['language'], 'en')
        self.assertEqual(settings['player_digest_seconds'], 300)
        self.assertEqual(settings['crash_dedup_seconds'], 600)
        with self.assertRaises(ValueError):
            self.notifier.save({'player_digest_seconds': 1.5})
        with self.assertRaises(ValueError):
            self.notifier.save({'crash_dedup_seconds': 86401})

    def test_migration_all_modes(self):
        for mode in ('generic', 'discord', 'telegram'):
            with self.subTest(mode=mode):
                old = {'enabled': True, 'mode': mode, 'url': 'https://example.test/hook', 'secret': 'secret',
                       'discord': {'username': 'Bot'}, 'telegram': {'bot_token': 'token', 'chat_id': '123'}, 'unknown': 1}
                with open(self.notifier.path, 'w', encoding='utf-8') as output:
                    json.dump(old, output)
                settings = self.notifier._load()
                self.assertEqual([n for n, t in settings['targets'].items() if t['enabled']], [mode])
                self.assertEqual(settings['targets']['telegram']['bot_token'], 'token')
                self.notifier.save({})
                with open(self.notifier.path, encoding='utf-8') as source:
                    self.assertNotIn('unknown', json.load(source))

    def test_partial_delivery_and_restore(self):
        self.notifier.save({'enabled': True, 'min_interval': 0, 'targets': {
            'discord': {'enabled': True, 'url': 'https://example.test/hook'},
            'telegram': {'enabled': True, 'bot_token': 'token', 'chat_id': '123'}}})
        self.notifier.emit('race.start', {})
        item = self.notifier.queue.get_nowait()
        responses = [(False, 401, 'HTTP 401', None)] + [(False, 500, 'HTTP 500', None)] * 4
        with patch.object(self.notifier, '_send', side_effect=responses), patch.object(notify.time, 'sleep'):
            self.notifier._deliver(*item)
        self.assertEqual(self.notifier.spool[0]['done'], ['discord'])
        with patch.object(notify.threading.Thread, 'start'):
            restored = notify.Notifier(self.notifier.path)
        with patch.object(restored, '_send', return_value=(True, 200, None, None)) as send:
            restored._deliver(*restored.queue.get_nowait())
        self.assertEqual(send.call_count, 1)
        self.assertEqual(send.call_args.args[0]['target'], 'telegram')
        self.assertEqual(restored.status()['spooled'], 0)

    def test_multi_target_test_results(self):
        self.notifier.save({'targets': {'discord': {'enabled': True, 'url': 'https://example.test/hook'},
                                      'telegram': {'enabled': True, 'bot_token': 'token', 'chat_id': '123'}}})
        with patch.object(self.notifier, '_send', side_effect=[(True, 200, None, None), (False, 401, 'HTTP 401', None)]):
            result = self.notifier.test()
        self.assertFalse(result['success'])
        self.assertTrue(result['results']['discord']['success'])
        self.assertEqual(result['results']['telegram']['status'], 401)

    def test_spool_delivery_and_retry(self):
        self.notifier.save({'enabled': True, 'targets': {'generic': {'enabled': True, 'url': 'https://example.test/secret', 'secret': 'private'}}})
        self.assertFalse(self.notifier.emit('player.join', {}))
        self.assertEqual(self.notifier.status()['spooled'], 0)
        for response, remaining in [((True, 200, None, None), 0),
                                    ((False, 401, 'HTTP 401', None), 0),
                                    ((False, 500, 'HTTP 500', None), 1)]:
            self.assertTrue(self.notifier.emit('race.start', {'track': 'West'}))
            item = self.notifier.queue.get_nowait()
            with open(self.notifier.spool_path, encoding='utf-8') as source:
                lines = source.read()
            self.assertNotIn('private', lines)
            self.assertNotIn('example.test', lines)
            entry = json.loads(lines.splitlines()[-1])
            self.assertRegex(entry['id'], r'^[0-9a-f]{16}$')
            with patch.object(self.notifier, '_send', return_value=response), patch.object(notify.time, 'sleep'):
                self.notifier._deliver(*item)
            self.assertEqual(self.notifier.status()['spooled'], remaining)

    def test_spool_restart_filter_and_corruption(self):
        self.notifier.save({'enabled': True, 'targets': {'generic': {'enabled': True, 'url': 'https://example.test/hook'}}})
        self.notifier.emit('race.start', {'track': 'A'})
        self.notifier.emit('race.finish', {'track': 'B'})
        with open(self.notifier.spool_path, encoding='utf-8') as source:
            first = source.readline()
        with open(self.notifier.spool_path, 'a', encoding='utf-8') as output:
            output.write(first + 'not json\n')
        self.notifier.save({'events': {'race.finish': False}})
        with patch.object(notify.threading.Thread, 'start'):
            restored = notify.Notifier(self.notifier.path)
        self.assertEqual(restored.status()['spooled'], 1)
        self.assertEqual(restored.queue.get_nowait()[:2], ('race.start', {'track': 'A'}))
        with open(restored.spool_path, encoding='utf-8') as source:
            self.assertEqual(len(source.readlines()), 1)

    def test_spool_cap_and_full_queue(self):
        self.notifier.save({'enabled': True, 'targets': {'generic': {'enabled': True, 'url': 'https://example.test/hook'}}})
        for index in range(501):
            self.assertEqual(self.notifier.emit('race.start', {'index': index}), index < 500)
        with open(self.notifier.spool_path, encoding='utf-8') as source:
            entries = [json.loads(line) for line in source]
        self.assertEqual(len(entries), 500)
        self.assertEqual(entries[0]['data']['index'], 1)
        self.assertEqual(entries[-1]['data']['index'], 500)
        self.assertEqual(len({item['id'] for item in entries}), 500)
        with patch.object(notify.threading.Thread, 'start'):
            restored = notify.Notifier(self.notifier.path)
        self.assertEqual(restored.queue.qsize(), 500)
        self.assertEqual(restored.queue.get_nowait()[1]['index'], 1)

    def test_spool_path_override_and_missing_destination(self):
        custom = os.path.join(self.temp.name, 'custom.ndjson')
        with patch.dict(os.environ, {'KUNETSKA_NOTIFY_SPOOL': custom}):
            notifier = notify.Notifier(self.notifier.path, start=False)
            self.assertEqual(notifier.spool_path, custom)
            self.assertEqual(notify.Notifier(self.notifier.path, start=False, spool_path='explicit').spool_path, 'explicit')
            with self.assertRaisesRegex(ValueError, 'at least one'):
                notifier.save({'enabled': True})
            with patch.object(notify.threading.Thread, 'start'):
                restored = notify.Notifier(notifier.path)
            self.assertEqual(restored.status()['spooled'], 0)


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
                    response = client.post('/api/notify/settings', json={'targets': {'discord': {'enabled': True, 'url': 'https://example.test/hook'}, 'telegram': {'bot_token': 'test-token', 'parse_mode': 'MarkdownV2'}}, 'language': 'ru', 'player_digest_seconds': 5, 'crash_dedup_seconds': 42})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json['settings']['targets']['telegram']['bot_token'], '••••••••')
                    self.assertEqual(response.json['settings']['language'], 'ru')
                    self.assertEqual(response.json['settings']['targets']['telegram']['parse_mode'], 'MarkdownV2')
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
