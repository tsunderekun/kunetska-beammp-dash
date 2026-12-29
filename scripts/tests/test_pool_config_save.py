"""Pool config POST: preserve omitted keys and reject stale revisions."""

import json
import os
import tempfile
import unittest
from unittest import mock

from scripts.tests.dashboard_fixture import app as dashboard


class EventsPoolSaveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.settings = os.path.join(self.tmp.name, 'settings.txt')
        self.pool = os.path.join(self.tmp.name, 'pool_config.json')
        self.active_pool = os.path.join(self.tmp.name, 'active_pool.txt')
        self.commands = []

        def fake_cmd(command):
            self.commands.append(command)
            return True

        for patcher in (
                mock.patch.object(dashboard, 'EVENTS_SETTINGS_PATH', self.settings),
                mock.patch.object(dashboard, 'EVENTS_POOL_CFG_PATH', self.pool),
                mock.patch.object(dashboard, 'EVENTS_ACTIVE_POOL_PATH', self.active_pool),
                mock.patch.object(dashboard, 'get_server_config',
                                  side_effect=lambda: {'Map': '/levels/utah/info.json'}),
                mock.patch.object(dashboard, 'local_user_enabled', return_value=True),
                mock.patch.object(dashboard, 'user_role', return_value='admin'),
                mock.patch.object(dashboard, 'audit_action', return_value=None),
                mock.patch.object(dashboard, 'build_active_pool_entries',
                                  return_value=(['pickup|Gavril D-Series|base'],
                                                {'active_count': 1})),
                mock.patch.object(dashboard, 'send_events_cmd', side_effect=fake_cmd),
                mock.patch.object(dashboard, 'invalidate_events_pool_cache',
                                  return_value=None),
                mock.patch.object(dashboard, '_load_vanilla_power_ps', return_value={}),
                mock.patch.object(dashboard, '_load_vanilla_transmission', return_value={}),
                mock.patch.object(dashboard, '_vanilla_config_overlay', return_value={}),
                mock.patch.object(
                    dashboard, 'load_events_pool_config',
                    side_effect=lambda: dashboard._build_events_pool_config([])),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

        self.client = dashboard.app.test_client()
        with self.client.session_transaction() as session:
            session['user'] = 'admin'
            session['auth_type'] = 'local'

    def body(self, **extra):
        data = {
            'enabled_vanilla': ['pickup'],
            'enabled_mods': [],
            'vehicle_classes': list(dashboard.EVENTS_CLASS_KEYS),
            'transmissions': list(dashboard.EVENTS_TRANSMISSION_KEYS),
            'language': 'en',
        }
        data.update(extra)
        return data

    def test_partial_post_preserves_mode_and_rules(self):
        values = {
            'powerup_mode': 'abilities',
            'repair_mode': 'allow',
            'race_format': 'rally',
            'reset_limit': 5,
            'countdown_sec': 20,
            'finish_timeout_sec': 90,
            'finish_radius': 30,
            'ready_check_enabled': True,
            'random_start': True,
            'bomzh_filter': False,
            'balance_enabled': False,
            'dnf_broken': False,
            'checkpoints_enabled': True,
            'collision_mode': 'penalty',
            'collision_both': False,
            'sabotage_target': 'random',
            'cut_mode': 'disq',
            'cut_penalty_sec': 15,
            'cut_limit': 2,
            'drag_mode': 'off',
            'drag_penalty_sec': 45,
            'drag_limit': 1,
            'winter_tires_mode': 'on',
            'winter_maps': ['/levels/snowy_mountain/info.json'],
        }
        response = self.client.post('/api/events/pool', json=self.body(**values))
        self.assertEqual(200, response.status_code, response.get_json())

        # Only the language key is sent: every other setting, including the
        # track powerup mode, must stay as saved.
        self.commands.clear()
        response = self.client.post('/api/events/pool', json={'language': 'en'})
        self.assertEqual(200, response.status_code, response.get_json())
        config = response.get_json()['config']
        for key, expected in values.items():
            with self.subTest(key=key):
                self.assertEqual(expected, config[key])
        self.assertEqual(['pickup'], config['enabled_vanilla'])
        fetched = self.client.get('/api/events/pool').get_json()
        self.assertIs(True, fetched['ready_check_enabled'])
        self.assertEqual(20, fetched['countdown_sec'])
        self.assertIn('SET_POWERUP_MODE|abilities', self.commands)
        with open(self.pool, encoding='utf-8') as handle:
            saved = json.load(handle)
        self.assertEqual('abilities', saved['powerup_mode'])
        self.assertEqual('allow', saved['repair_mode'])

    def test_status_pool_count_is_cached_until_mods_or_config_change(self):
        with mock.patch.object(
                dashboard, 'build_active_pool_entries',
                return_value=(['pickup|Gavril D-Series|base'],
                              {'active_count': 7})) as build:
            first = self.client.get('/api/events/status').get_json()
            second = self.client.get('/api/events/status').get_json()
            self.assertEqual(7, first['pool_count'])
            self.assertEqual(7, second['pool_count'])
            self.assertEqual(1, build.call_count)
            # A pool_config.json change invalidates the cached entries.
            with open(self.pool, 'w', encoding='utf-8') as handle:
                json.dump({'car_pick_mode': 'vote'}, handle)
            third = self.client.get('/api/events/status').get_json()
            self.assertEqual(7, third['pool_count'])
            self.assertEqual(2, build.call_count)
            self.client.get('/api/events/status')
            self.assertEqual(2, build.call_count)

    def test_random_start_is_always_enabled(self):
        response = self.client.post('/api/events/pool', json=self.body(
            random_start=False))
        self.assertEqual(200, response.status_code, response.get_json())
        config = response.get_json()['config']
        self.assertIs(True, config['random_start'])
        self.assertIn('SET_RANDOM_START|1', self.commands)
        with open(self.settings, encoding='utf-8') as handle:
            self.assertIn('random_start=1\n', handle.read())
        with open(self.pool, encoding='utf-8') as handle:
            self.assertIs(True, json.load(handle)['random_start'])

    def test_track_modes_map_legacy_and_limit_clamps_with_dedupe_on(self):
        response = self.client.post('/api/events/pool', json=self.body(
            tracks_mode='random', tracks_max=500, tracks_dedupe=False))
        self.assertEqual(200, response.status_code, response.get_json())
        config = response.get_json()['config']
        self.assertEqual('library', config['tracks_mode'])
        self.assertEqual(100, config['tracks_max'])
        self.assertIs(True, config['tracks_dedupe'])
        with open(self.pool, encoding='utf-8') as handle:
            saved = json.load(handle)
        self.assertEqual('library', saved['tracks_mode'])
        self.assertEqual(100, saved['tracks_max'])
        self.assertIs(True, saved['tracks_dedupe'])
        with open(self.settings, encoding='utf-8') as handle:
            settings_text = handle.read()
        self.assertIn('tracks_mode=library\n', settings_text)
        self.assertIn('tracks_max=100\n', settings_text)
        self.assertIn('tracks_dedupe=1\n', settings_text)

        response = self.client.post('/api/events/pool', json=self.body(
            tracks_mode='generate', tracks_max=25, tracks_dedupe=False))
        self.assertEqual(200, response.status_code, response.get_json())
        config = response.get_json()['config']
        self.assertEqual('generate', config['tracks_mode'])
        self.assertEqual(25, config['tracks_max'])
        self.assertIs(True, config['tracks_dedupe'])
        # Partial POST without track keys keeps the new values.
        response = self.client.post('/api/events/pool', json={'language': 'en'})
        self.assertEqual(200, response.status_code, response.get_json())
        config = self.client.get('/api/events/pool').get_json()
        self.assertEqual('generate', config['tracks_mode'])
        self.assertEqual(25, config['tracks_max'])
        self.assertIs(True, config['tracks_dedupe'])

    def test_car_pick_mode_defaults_sanitize_and_settings(self):
        self.assertEqual('random', dashboard.EVENTS_CAR_PICK_MODE_DEFAULT)
        self.assertEqual(('random', 'player', 'vote'),
                         dashboard.EVENTS_CAR_PICK_MODES)
        cfg, _vehicles = dashboard._build_events_pool_config([])
        self.assertEqual('random', cfg['car_pick_mode'])
        for raw, expected in (
                (None, 'random'), ('', 'random'), ('bogus', 'random'),
                (1, 'random'), (True, 'random'), ('PLAYER', 'player'),
                (' player ', 'player'), ('random', 'random'),
                ('VOTE', 'vote'), (' vote ', 'vote'), ('vote', 'vote')):
            with self.subTest(raw=raw):
                self.assertEqual(expected, dashboard._sanitize_car_pick_mode(raw))

        with open(self.pool, 'w', encoding='utf-8') as handle:
            json.dump({'car_pick_mode': 'player'}, handle)
        cfg, _vehicles = dashboard._build_events_pool_config([])
        self.assertEqual('player', cfg['car_pick_mode'])
        persisted = dashboard._persistable_events_pool_config(cfg)
        self.assertEqual('player', persisted['car_pick_mode'])

        with open(self.pool, 'w', encoding='utf-8') as handle:
            json.dump({'car_pick_mode': 'vote'}, handle)
        cfg, _vehicles = dashboard._build_events_pool_config([])
        self.assertEqual('vote', cfg['car_pick_mode'])
        persisted = dashboard._persistable_events_pool_config(cfg)
        self.assertEqual('vote', persisted['car_pick_mode'])

        with open(self.pool, 'w', encoding='utf-8') as handle:
            json.dump({'car_pick_mode': 'nope'}, handle)
        cfg, _vehicles = dashboard._build_events_pool_config([])
        self.assertEqual('random', cfg['car_pick_mode'])

        dashboard.write_events_settings_file(
            {'language': 'en', 'car_pick_mode': 'player'})
        with open(self.settings, encoding='utf-8') as handle:
            self.assertIn('car_pick_mode=player', handle.read().splitlines())
        dashboard.write_events_settings_file(
            {'language': 'en', 'car_pick_mode': 'vote'})
        with open(self.settings, encoding='utf-8') as handle:
            self.assertIn('car_pick_mode=vote', handle.read().splitlines())
        dashboard.write_events_settings_file({'language': 'en'})
        with open(self.settings, encoding='utf-8') as handle:
            self.assertIn('car_pick_mode=random', handle.read().splitlines())

    def test_car_pick_mode_post_persists_files_and_queues_command(self):
        response = self.client.post('/api/events/pool', json=self.body(
            car_pick_mode='player'))
        self.assertEqual(200, response.status_code, response.get_json())
        config = response.get_json()['config']
        self.assertEqual('player', config['car_pick_mode'])
        self.assertIn('SET_CAR_PICK_MODE|player', self.commands)
        with open(self.pool, encoding='utf-8') as handle:
            self.assertEqual('player', json.load(handle)['car_pick_mode'])
        with open(self.settings, encoding='utf-8') as handle:
            self.assertIn('car_pick_mode=player', handle.read().splitlines())
        self.assertEqual('player',
                         self.client.get('/api/events/pool').get_json()['car_pick_mode'])

        self.commands.clear()
        response = self.client.post('/api/events/pool', json=self.body(
            car_pick_mode='vote'))
        self.assertEqual(200, response.status_code, response.get_json())
        config = response.get_json()['config']
        self.assertEqual('vote', config['car_pick_mode'])
        self.assertIn('SET_CAR_PICK_MODE|vote', self.commands)
        with open(self.pool, encoding='utf-8') as handle:
            self.assertEqual('vote', json.load(handle)['car_pick_mode'])
        with open(self.settings, encoding='utf-8') as handle:
            self.assertIn('car_pick_mode=vote', handle.read().splitlines())
        self.assertEqual('vote',
                         self.client.get('/api/events/pool').get_json()['car_pick_mode'])

        # Invalid values are sanitised to random, never stored as-is.
        self.commands.clear()
        response = self.client.post('/api/events/pool', json=self.body(
            car_pick_mode='weird'))
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertEqual('random', response.get_json()['config']['car_pick_mode'])
        self.assertIn('SET_CAR_PICK_MODE|random', self.commands)
        with open(self.pool, encoding='utf-8') as handle:
            self.assertEqual('random', json.load(handle)['car_pick_mode'])
        with open(self.settings, encoding='utf-8') as handle:
            self.assertIn('car_pick_mode=random', handle.read().splitlines())

        # Partial POST without the key keeps the saved mode.
        self.commands.clear()
        response = self.client.post('/api/events/pool', json=self.body(
            car_pick_mode='player'))
        self.assertEqual(200, response.status_code, response.get_json())
        self.commands.clear()
        response = self.client.post('/api/events/pool', json={'language': 'en'})
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertEqual('player', response.get_json()['config']['car_pick_mode'])
        self.assertIn('SET_CAR_PICK_MODE|player', self.commands)
        self.assertEqual('player',
                         self.client.get('/api/events/pool').get_json()['car_pick_mode'])

    def test_stale_revision_is_rejected(self):
        first = self.client.post('/api/events/pool', json=self.body(
            powerup_mode='arcade'))
        self.assertEqual(200, first.status_code, first.get_json())
        rev1 = first.get_json()['revision']
        self.assertTrue(rev1)
        self.assertEqual(rev1, self.client.get('/api/events/pool').get_json()['revision'])

        second = self.client.post('/api/events/pool', json={
            'language': 'en', 'powerup_mode': 'abilities', 'revision': rev1,
        })
        self.assertEqual(200, second.status_code, second.get_json())
        rev2 = second.get_json()['revision']
        self.assertNotEqual(rev1, rev2)

        # A stale tab tries to save its old powerup_mode snapshot.
        stale = self.client.post('/api/events/pool', json={
            'language': 'en', 'powerup_mode': 'hardcore', 'revision': rev1,
        })
        self.assertEqual(409, stale.status_code, stale.get_json())
        payload = stale.get_json()
        self.assertFalse(payload['success'])
        self.assertEqual('stale_config', payload['code'])
        self.assertEqual(rev2, payload['revision'])
        current = self.client.get('/api/events/pool').get_json()
        self.assertEqual('abilities', current['powerup_mode'])

        fresh = self.client.post('/api/events/pool', json={
            'language': 'en', 'powerup_mode': 'hardcore', 'revision': rev2,
        })
        self.assertEqual(200, fresh.status_code, fresh.get_json())
        self.assertEqual('hardcore',
                         self.client.get('/api/events/pool').get_json()['powerup_mode'])


if __name__ == '__main__':
    unittest.main()
