"""Configurable winter maps and winter tyres mode (auto/on/off)."""

import json
import os
import tempfile
import unittest
from unittest import mock

from scripts.tests.dashboard_fixture import app as dashboard


class WinterSanitizerTests(unittest.TestCase):
    def test_mode_defaults_and_values(self):
        self.assertEqual('auto', dashboard._sanitize_winter_tires_mode(None))
        self.assertEqual('auto', dashboard._sanitize_winter_tires_mode('oops'))
        self.assertEqual('auto', dashboard._sanitize_winter_tires_mode(1))
        self.assertEqual('on', dashboard._sanitize_winter_tires_mode(' ON '))
        self.assertEqual('off', dashboard._sanitize_winter_tires_mode('off'))
        self.assertEqual(('auto', 'on', 'off'), dashboard.EVENTS_WINTER_TIRES_MODES)

    def test_maps_sanitizer_validates_dedups_and_splits(self):
        self.assertEqual(
            ['/levels/snowy_mountain/info.json'],
            dashboard._sanitize_winter_maps(None))
        self.assertEqual([], dashboard._sanitize_winter_maps(''))
        self.assertEqual([], dashboard._sanitize_winter_maps([]))

        raw = (
            ' /levels/custom_snow/info.json , /levels/snowy_mountain/info.json\n'
            '/levels/CUSTOM_SNOW/info.json; ; levels/no_slash/info.json; /a; '
            '/levels/bad|pipe/info.json; /levels/with\x01ctrl/info.json; '
            '/' + 'x' * 250
        )
        self.assertEqual(
            ['/levels/custom_snow/info.json', '/levels/snowy_mountain/info.json'],
            dashboard._sanitize_winter_maps(raw))

        self.assertEqual(
            ['/levels/custom_snow/info.json'],
            dashboard._sanitize_winter_maps(
                ['/levels/custom_snow/info.json', '/levels/custom_snow/info.json',
                 123, '', '/levels/bad\nnewline/info.json']))

    def test_default_maps_list_is_independent_copy(self):
        first = dashboard._sanitize_winter_maps(None)
        first.append('/levels/extra/info.json')
        second = dashboard._sanitize_winter_maps(None)
        self.assertEqual(['/levels/snowy_mountain/info.json'], second)


class WinterConfigReadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.settings = os.path.join(self.tmp.name, 'settings.txt')
        self.pool = os.path.join(self.tmp.name, 'pool_config.json')
        for patcher in (
                mock.patch.object(dashboard, 'EVENTS_SETTINGS_PATH', self.settings),
                mock.patch.object(dashboard, 'EVENTS_POOL_CFG_PATH', self.pool)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def write_pool(self, data):
        with open(self.pool, 'w', encoding='utf-8') as handle:
            json.dump(data, handle)

    def test_auto_mode_default_and_custom_maps(self):
        with mock.patch.object(dashboard, 'get_server_config',
                               return_value={'Map': '/levels/snowy_mountain/info.json'}):
            self.assertTrue(dashboard._events_map_is_winter())
            self.assertEqual('winter_tires=1', dashboard._events_winter_tires_line())
            self.assertTrue(dashboard._events_map_is_winter(
                {'winter_tires_mode': 'auto'}))
            self.assertFalse(dashboard._events_map_is_winter(
                {'winter_tires_mode': 'auto', 'winter_maps': []}))
        with mock.patch.object(dashboard, 'get_server_config',
                               return_value={'Map': '/levels/utah/info.json'}):
            self.assertFalse(dashboard._events_map_is_winter())
            self.assertEqual('winter_tires=0', dashboard._events_winter_tires_line())

        custom = {'winter_tires_mode': 'auto',
                  'winter_maps': ['/levels/custom_snow/info.json']}
        with mock.patch.object(dashboard, 'get_server_config',
                               return_value={'Map': '/levels/custom_snow/info.json'}):
            self.assertTrue(dashboard._events_map_is_winter(custom))
        with mock.patch.object(dashboard, 'get_server_config',
                               return_value={'Map': '/levels/CUSTOM_SNOW/info.json'}):
            self.assertTrue(dashboard._events_map_is_winter(custom))
        with mock.patch.object(dashboard, 'get_server_config',
                               return_value={'Map': '/levels/snowy_mountain/info.json'}):
            self.assertFalse(dashboard._events_map_is_winter(custom))

    def test_on_and_off_modes_override_map(self):
        for map_path in ('/levels/utah/info.json', '/levels/snowy_mountain/info.json', ''):
            with mock.patch.object(dashboard, 'get_server_config',
                                   return_value={'Map': map_path}):
                self.assertTrue(dashboard._events_map_is_winter(
                    {'winter_tires_mode': 'on', 'winter_maps': []}))
                self.assertFalse(dashboard._events_map_is_winter(
                    {'winter_tires_mode': 'off',
                     'winter_maps': ['/levels/snowy_mountain/info.json']}))

    def test_raw_pool_file_modes_without_cfg(self):
        with mock.patch.object(dashboard, 'get_server_config',
                               return_value={'Map': '/levels/utah/info.json'}):
            self.assertFalse(dashboard._events_map_is_winter())
            self.write_pool({'winter_tires_mode': 'on'})
            self.assertTrue(dashboard._events_map_is_winter())
            self.assertTrue(dashboard._events_winter_tires_line() == 'winter_tires=1')

        with mock.patch.object(dashboard, 'get_server_config',
                               return_value={'Map': '/levels/snowy_mountain/info.json'}):
            self.write_pool({'winter_tires_mode': 'off'})
            self.assertFalse(dashboard._events_map_is_winter())
            self.write_pool({'winter_maps': ['/levels/other/info.json']})
            self.assertFalse(dashboard._events_map_is_winter())
            self.write_pool({'winter_tires_mode': 'auto',
                             'winter_maps': ['/levels/snowy_mountain/info.json']})
            self.assertTrue(dashboard._events_map_is_winter())
            # Corrupt or non-dict files fall back to defaults.
            with open(self.pool, 'w', encoding='utf-8') as handle:
                handle.write('{broken')
            self.assertTrue(dashboard._events_map_is_winter())
            self.write_pool(['not', 'a', 'dict'])
            self.assertTrue(dashboard._events_map_is_winter())

    def test_write_settings_uses_cfg_mode_and_maps(self):
        with mock.patch.object(dashboard, 'get_server_config',
                               return_value={'Map': '/levels/utah/info.json'}):
            dashboard.write_events_settings_file(
                {'language': 'en', 'winter_tires_mode': 'on', 'winter_maps': []})
        with open(self.settings, encoding='utf-8') as handle:
            self.assertIn('winter_tires=1', handle.read().splitlines())

        with mock.patch.object(dashboard, 'get_server_config',
                               return_value={'Map': '/levels/snowy_mountain/info.json'}):
            dashboard.write_events_settings_file(
                {'language': 'en', 'winter_tires_mode': 'off'})
        with open(self.settings, encoding='utf-8') as handle:
            self.assertIn('winter_tires=0', handle.read().splitlines())

        with mock.patch.object(dashboard, 'get_server_config',
                               return_value={'Map': '/levels/custom_snow/info.json'}):
            dashboard.write_events_settings_file(
                {'language': 'en', 'winter_tires_mode': 'auto',
                 'winter_maps': ['/levels/custom_snow/info.json']})
        with open(self.settings, encoding='utf-8') as handle:
            self.assertIn('winter_tires=1', handle.read().splitlines())

    def test_build_config_defaults_and_saved_values(self):
        cfg, _vehicles = dashboard._build_events_pool_config([])
        self.assertEqual('auto', cfg['winter_tires_mode'])
        self.assertEqual(['/levels/snowy_mountain/info.json'], cfg['winter_maps'])

        self.write_pool({'winter_tires_mode': 'off',
                         'winter_maps': ['/levels/custom_snow/info.json',
                                         '/levels/custom_snow/info.json']})
        cfg, _vehicles = dashboard._build_events_pool_config([])
        self.assertEqual('off', cfg['winter_tires_mode'])
        self.assertEqual(['/levels/custom_snow/info.json'], cfg['winter_maps'])

        persisted = dashboard._persistable_events_pool_config(cfg)
        self.assertEqual('off', persisted['winter_tires_mode'])
        self.assertEqual(['/levels/custom_snow/info.json'], persisted['winter_maps'])

        self.write_pool({'winter_tires_mode': 'bogus',
                         'winter_maps': ['bad', '/levels/ok/info.json']})
        cfg, _vehicles = dashboard._build_events_pool_config([])
        self.assertEqual('auto', cfg['winter_tires_mode'])
        self.assertEqual(['/levels/ok/info.json'], cfg['winter_maps'])


class WinterSyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.settings = os.path.join(self.tmp.name, 'settings.txt')
        self.pool = os.path.join(self.tmp.name, 'pool_config.json')
        self.cmd = os.path.join(self.tmp.name, 'cmd.txt')

    def patch_common(self, map_path='/levels/snowy_mountain/info.json'):
        return (
            mock.patch.object(dashboard, 'EVENTS_SETTINGS_PATH', self.settings),
            mock.patch.object(dashboard, 'EVENTS_POOL_CFG_PATH', self.pool),
            mock.patch.object(dashboard, 'EVENTS_CMD_PATH', self.cmd),
            mock.patch.object(dashboard, 'get_server_config',
                              return_value={'Map': map_path}),
        )

    def test_sync_without_pool_config_patches_settings_without_command(self):
        with open(self.settings, 'w', encoding='utf-8') as handle:
            handle.write('language=en\nwinter_tires=0\n')
        patchers = self.patch_common('/levels/snowy_mountain/info.json')
        with patchers[0], patchers[1], patchers[2], patchers[3]:
            self.assertTrue(dashboard._sync_events_winter_settings())
        with open(self.settings, encoding='utf-8') as handle:
            lines = handle.read().splitlines()
        self.assertIn('winter_tires=1', lines)
        self.assertIn('language=en', lines)
        self.assertFalse(os.path.exists(self.cmd))

    def test_sync_with_pool_config_writes_settings_without_command(self):
        with open(self.pool, 'w', encoding='utf-8') as handle:
            json.dump({'winter_tires_mode': 'off', 'language': 'en'}, handle)
        patchers = self.patch_common('/levels/snowy_mountain/info.json')
        fake_cfg = {'language': 'en', 'winter_tires_mode': 'off'}
        with patchers[0], patchers[1], patchers[2], patchers[3], \
                mock.patch.object(dashboard, 'load_events_pool_config',
                                  return_value=(fake_cfg, [])):
            self.assertTrue(dashboard._sync_events_winter_settings())
        with open(self.settings, encoding='utf-8') as handle:
            lines = handle.read().splitlines()
        self.assertIn('winter_tires=0', lines)
        self.assertIn('language=en', lines)
        self.assertFalse(os.path.exists(self.cmd))

    def test_sync_with_pool_config_respects_off_mode_without_command(self):
        with open(self.pool, 'w', encoding='utf-8') as handle:
            json.dump({'winter_tires_mode': 'off'}, handle)
        with open(self.settings, 'w', encoding='utf-8') as handle:
            handle.write('language=en\nwinter_tires=1\n')
        patchers = self.patch_common('/levels/snowy_mountain/info.json')
        fake_load = mock.Mock(side_effect=lambda: dashboard._build_events_pool_config([]))
        with patchers[0], patchers[1], patchers[2], patchers[3], \
                mock.patch.object(dashboard, 'load_events_pool_config', fake_load):
            self.assertTrue(dashboard._sync_events_winter_settings())
        with open(self.settings, encoding='utf-8') as handle:
            self.assertIn('winter_tires=0', handle.read().splitlines())
        self.assertFalse(os.path.exists(self.cmd))


class WinterPoolApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.settings = os.path.join(self.tmp.name, 'settings.txt')
        self.pool = os.path.join(self.tmp.name, 'pool_config.json')
        self.active_pool = os.path.join(self.tmp.name, 'active_pool.txt')
        self.state = {'Map': '/levels/snowy_mountain/info.json'}
        self.commands = []

        def fake_cmd(command):
            self.commands.append(command)
            return True

        for patcher in (
                mock.patch.object(dashboard, 'EVENTS_SETTINGS_PATH', self.settings),
                mock.patch.object(dashboard, 'EVENTS_POOL_CFG_PATH', self.pool),
                mock.patch.object(dashboard, 'EVENTS_ACTIVE_POOL_PATH', self.active_pool),
                mock.patch.object(dashboard, 'get_server_config',
                                  side_effect=lambda: dict(self.state)),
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

    def test_post_saves_winter_fields_writes_settings_and_sends_command(self):
        response = self.client.post('/api/events/pool', json=self.body(
            winter_tires_mode='on',
            winter_maps='/levels/custom_snow/info.json\n/levels/snowy_mountain/info.json'))
        self.assertEqual(200, response.status_code, response.get_json())
        config = response.get_json()['config']
        self.assertEqual('on', config['winter_tires_mode'])
        self.assertEqual(['/levels/custom_snow/info.json',
                          '/levels/snowy_mountain/info.json'], config['winter_maps'])
        self.assertIn('SET_WINTER_TIRES|1', self.commands)

        with open(self.pool, encoding='utf-8') as handle:
            saved = json.load(handle)
        self.assertEqual('on', saved['winter_tires_mode'])
        self.assertEqual(['/levels/custom_snow/info.json',
                          '/levels/snowy_mountain/info.json'], saved['winter_maps'])
        with open(self.settings, encoding='utf-8') as handle:
            self.assertIn('winter_tires=1', handle.read().splitlines())

        # An old client without the winter keys keeps the saved values.
        self.commands.clear()
        response = self.client.post('/api/events/pool', json=self.body())
        self.assertEqual(200, response.status_code, response.get_json())
        config = response.get_json()['config']
        self.assertEqual('on', config['winter_tires_mode'])
        self.assertEqual(['/levels/custom_snow/info.json',
                          '/levels/snowy_mountain/info.json'], config['winter_maps'])
        with open(self.pool, encoding='utf-8') as handle:
            saved = json.load(handle)
        self.assertEqual('on', saved['winter_tires_mode'])

    def test_post_off_mode_disables_on_snowy_map(self):
        response = self.client.post('/api/events/pool', json=self.body(
            winter_tires_mode='off'))
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertIn('SET_WINTER_TIRES|0', self.commands)
        with open(self.settings, encoding='utf-8') as handle:
            self.assertIn('winter_tires=0', handle.read().splitlines())

    def test_get_reports_winter_fields_and_current_map(self):
        with open(self.pool, 'w', encoding='utf-8') as handle:
            json.dump({'winter_tires_mode': 'off',
                       'winter_maps': ['/levels/custom_snow/info.json']}, handle)
        response = self.client.get('/api/events/pool')
        self.assertEqual(200, response.status_code, response.get_json())
        data = response.get_json()
        self.assertEqual('off', data['winter_tires_mode'])
        self.assertEqual(['/levels/custom_snow/info.json'], data['winter_maps'])
        self.assertEqual('/levels/snowy_mountain/info.json', data['current_map'])
        self.assertIs(False, data['winter_tires_active'])

        self.state['Map'] = '/levels/custom_snow/info.json'
        with open(self.pool, 'w', encoding='utf-8') as handle:
            json.dump({'winter_tires_mode': 'auto',
                       'winter_maps': ['/levels/custom_snow/info.json']}, handle)
        data = self.client.get('/api/events/pool').get_json()
        self.assertEqual('/levels/custom_snow/info.json', data['current_map'])
        self.assertIs(True, data['winter_tires_active'])


if __name__ == '__main__':
    unittest.main()
