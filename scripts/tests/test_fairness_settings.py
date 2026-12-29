"""Fairness settings for cuts and Ctrl drag: pool config, settings, API, UI."""

import json
import os
import tempfile
import unittest
from unittest import mock

from scripts.tests.dashboard_fixture import app as dashboard
from scripts.dashboard_assets import bundle_index

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
INDEX_HTML = os.path.join(ROOT, 'dashboard', 'templates', 'index.html')


class FairnessSanitizerTests(unittest.TestCase):
    def test_modes(self):
        self.assertEqual(('off', 'penalty', 'disq'), dashboard.EVENTS_FAIRNESS_MODES)
        for bad in (None, '', 'oops', 1, True):
            self.assertEqual('penalty', dashboard._sanitize_fairness_mode(bad))
        self.assertEqual('off', dashboard._sanitize_fairness_mode(' OFF '))
        self.assertEqual('disq', dashboard._sanitize_fairness_mode('disq'))
        self.assertEqual('off', dashboard._sanitize_fairness_mode('off', default='disq'))

    def test_penalty_and_limit_clamps(self):
        self.assertEqual(10, dashboard._sanitize_cut_penalty(None))
        self.assertEqual(10, dashboard._sanitize_cut_penalty('oops'))
        self.assertEqual(10, dashboard._sanitize_cut_penalty(True))
        self.assertEqual(5, dashboard._sanitize_cut_penalty(1))
        self.assertEqual(60, dashboard._sanitize_cut_penalty(999))
        self.assertEqual(15, dashboard._sanitize_cut_penalty('15'))

        self.assertEqual(3, dashboard._sanitize_cut_limit(None))
        self.assertEqual(0, dashboard._sanitize_cut_limit(-5))
        self.assertEqual(10, dashboard._sanitize_cut_limit(99))
        self.assertEqual(0, dashboard._sanitize_cut_limit(0))

        self.assertEqual(20, dashboard._sanitize_drag_penalty(None))
        self.assertEqual(20, dashboard._sanitize_drag_penalty('oops'))
        self.assertEqual(5, dashboard._sanitize_drag_penalty(1))
        self.assertEqual(120, dashboard._sanitize_drag_penalty(999))
        self.assertEqual(45, dashboard._sanitize_drag_penalty('45'))

        self.assertEqual(3, dashboard._sanitize_drag_limit(None))
        self.assertEqual(0, dashboard._sanitize_drag_limit(-1))
        self.assertEqual(10, dashboard._sanitize_drag_limit(99))


class FairnessConfigReadTests(unittest.TestCase):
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

    def test_defaults_without_pool_config(self):
        cfg, _vehicles = dashboard._build_events_pool_config([])
        self.assertEqual('penalty', cfg['cut_mode'])
        self.assertEqual(10, cfg['cut_penalty_sec'])
        self.assertEqual(3, cfg['cut_limit'])
        self.assertEqual('penalty', cfg['drag_mode'])
        self.assertEqual(20, cfg['drag_penalty_sec'])
        self.assertEqual(3, cfg['drag_limit'])

    def test_saved_values_are_read_and_sanitized(self):
        self.write_pool({
            'cut_mode': 'disq',
            'cut_penalty_sec': 15,
            'cut_limit': 5,
            'drag_mode': 'off',
            'drag_penalty_sec': 45,
            'drag_limit': 0,
        })
        cfg, _vehicles = dashboard._build_events_pool_config([])
        self.assertEqual('disq', cfg['cut_mode'])
        self.assertEqual(15, cfg['cut_penalty_sec'])
        self.assertEqual(5, cfg['cut_limit'])
        self.assertEqual('off', cfg['drag_mode'])
        self.assertEqual(45, cfg['drag_penalty_sec'])
        self.assertEqual(0, cfg['drag_limit'])

        persisted = dashboard._persistable_events_pool_config(cfg)
        for key in ('cut_mode', 'cut_penalty_sec', 'cut_limit',
                    'drag_mode', 'drag_penalty_sec', 'drag_limit'):
            self.assertIn(key, persisted)

        self.write_pool({
            'cut_mode': 'bogus',
            'cut_penalty_sec': 999,
            'cut_limit': 99,
            'drag_mode': 42,
            'drag_penalty_sec': 1,
            'drag_limit': -1,
        })
        cfg, _vehicles = dashboard._build_events_pool_config([])
        self.assertEqual('penalty', cfg['cut_mode'])
        self.assertEqual(60, cfg['cut_penalty_sec'])
        self.assertEqual(10, cfg['cut_limit'])
        self.assertEqual('penalty', cfg['drag_mode'])
        self.assertEqual(5, cfg['drag_penalty_sec'])
        self.assertEqual(0, cfg['drag_limit'])

    def test_write_settings_contains_fairness_lines(self):
        values = {
            'language': 'en',
            'cut_mode': 'disq',
            'cut_penalty_sec': 15,
            'cut_limit': 4,
            'drag_mode': 'off',
            'drag_penalty_sec': 45,
            'drag_limit': 0,
        }
        dashboard.write_events_settings_file(values)
        with open(self.settings, encoding='utf-8') as handle:
            lines = handle.read().splitlines()
        self.assertIn('cut_mode=disq', lines)
        self.assertIn('cut_penalty_sec=15', lines)
        self.assertIn('cut_limit=4', lines)
        self.assertIn('drag_mode=off', lines)
        self.assertIn('drag_penalty_sec=45', lines)
        self.assertIn('drag_limit=0', lines)

        dashboard.write_events_settings_file({'language': 'en'})
        with open(self.settings, encoding='utf-8') as handle:
            lines = handle.read().splitlines()
        self.assertIn('cut_mode=penalty', lines)
        self.assertIn('cut_penalty_sec=10', lines)
        self.assertIn('cut_limit=3', lines)
        self.assertIn('drag_mode=penalty', lines)
        self.assertIn('drag_penalty_sec=20', lines)
        self.assertIn('drag_limit=3', lines)


class FairnessPoolApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.settings = os.path.join(self.tmp.name, 'settings.txt')
        self.pool = os.path.join(self.tmp.name, 'pool_config.json')
        self.active_pool = os.path.join(self.tmp.name, 'active_pool.txt')
        self.state = {'Map': '/levels/utah/info.json'}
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

    def test_get_reports_fairness_defaults_and_saved_values(self):
        data = self.client.get('/api/events/pool').get_json()
        self.assertEqual('penalty', data['cut_mode'])
        self.assertEqual(10, data['cut_penalty_sec'])
        self.assertEqual(3, data['cut_limit'])
        self.assertEqual('penalty', data['drag_mode'])
        self.assertEqual(20, data['drag_penalty_sec'])
        self.assertEqual(3, data['drag_limit'])
        # Existing winter fields stay present.
        self.assertEqual('auto', data['winter_tires_mode'])
        self.assertIn('winter_maps', data)
        self.assertIn('current_map', data)

        with open(self.pool, 'w', encoding='utf-8') as handle:
            json.dump({
                'cut_mode': 'disq',
                'cut_penalty_sec': 15,
                'cut_limit': 5,
                'drag_mode': 'off',
                'drag_penalty_sec': 45,
                'drag_limit': 2,
                'winter_tires_mode': 'off',
                'winter_maps': ['/levels/custom_snow/info.json'],
            }, handle)
        data = self.client.get('/api/events/pool').get_json()
        self.assertEqual('disq', data['cut_mode'])
        self.assertEqual(15, data['cut_penalty_sec'])
        self.assertEqual(5, data['cut_limit'])
        self.assertEqual('off', data['drag_mode'])
        self.assertEqual(45, data['drag_penalty_sec'])
        self.assertEqual(2, data['drag_limit'])
        self.assertEqual('off', data['winter_tires_mode'])
        self.assertEqual(['/levels/custom_snow/info.json'], data['winter_maps'])

    def test_post_saves_fields_writes_settings_and_sends_commands(self):
        response = self.client.post('/api/events/pool', json=self.body(
            cut_mode='disq',
            cut_penalty_sec=15,
            cut_limit=4,
            drag_mode='off',
            drag_penalty_sec=45,
            drag_limit=2))
        self.assertEqual(200, response.status_code, response.get_json())
        config = response.get_json()['config']
        self.assertEqual('disq', config['cut_mode'])
        self.assertEqual(15, config['cut_penalty_sec'])
        self.assertEqual(4, config['cut_limit'])
        self.assertEqual('off', config['drag_mode'])
        self.assertEqual(45, config['drag_penalty_sec'])
        self.assertEqual(2, config['drag_limit'])
        for command in ('SET_CUT_MODE|disq', 'SET_CUT_PENALTY|15',
                        'SET_CUT_LIMIT|4', 'SET_DRAG_MODE|off',
                        'SET_DRAG_PENALTY|45', 'SET_DRAG_LIMIT|2'):
            self.assertIn(command, self.commands)

        with open(self.pool, encoding='utf-8') as handle:
            saved = json.load(handle)
        self.assertEqual('disq', saved['cut_mode'])
        self.assertEqual(15, saved['cut_penalty_sec'])
        self.assertEqual(4, saved['cut_limit'])
        self.assertEqual('off', saved['drag_mode'])
        self.assertEqual(45, saved['drag_penalty_sec'])
        self.assertEqual(2, saved['drag_limit'])
        with open(self.settings, encoding='utf-8') as handle:
            lines = handle.read().splitlines()
        self.assertIn('cut_mode=disq', lines)
        self.assertIn('cut_penalty_sec=15', lines)
        self.assertIn('cut_limit=4', lines)
        self.assertIn('drag_mode=off', lines)
        self.assertIn('drag_penalty_sec=45', lines)
        self.assertIn('drag_limit=2', lines)

    def test_post_without_keys_preserves_saved_values(self):
        response = self.client.post('/api/events/pool', json=self.body(
            cut_mode='disq',
            cut_penalty_sec=15,
            cut_limit=4,
            drag_mode='off',
            drag_penalty_sec=45,
            drag_limit=2))
        self.assertEqual(200, response.status_code, response.get_json())

        # An old client or a race preset without the fairness keys must keep
        # the saved values instead of resetting them to defaults.
        self.commands.clear()
        response = self.client.post('/api/events/pool', json=self.body(
            winter_tires_mode='on'))
        self.assertEqual(200, response.status_code, response.get_json())
        config = response.get_json()['config']
        self.assertEqual('disq', config['cut_mode'])
        self.assertEqual(15, config['cut_penalty_sec'])
        self.assertEqual(4, config['cut_limit'])
        self.assertEqual('off', config['drag_mode'])
        self.assertEqual(45, config['drag_penalty_sec'])
        self.assertEqual(2, config['drag_limit'])
        self.assertIn('SET_CUT_MODE|disq', self.commands)
        self.assertIn('SET_DRAG_PENALTY|45', self.commands)
        with open(self.pool, encoding='utf-8') as handle:
            saved = json.load(handle)
        self.assertEqual('disq', saved['cut_mode'])
        self.assertEqual(45, saved['drag_penalty_sec'])

        # Applying a race preset that does not carry fairness keys keeps them.
        result, status = dashboard.apply_race_preset_config(
            {'reset_limit': 1, 'language': 'en'})
        self.assertEqual(200, status, result)
        config = result['config']
        self.assertEqual(1, config['reset_limit'])
        self.assertEqual('disq', config['cut_mode'])
        self.assertEqual(15, config['cut_penalty_sec'])
        self.assertEqual(4, config['cut_limit'])
        self.assertEqual('off', config['drag_mode'])
        self.assertEqual(45, config['drag_penalty_sec'])
        self.assertEqual(2, config['drag_limit'])

    def test_post_sanitizes_invalid_values(self):
        response = self.client.post('/api/events/pool', json=self.body(
            cut_mode='bogus',
            cut_penalty_sec=999,
            cut_limit=-5,
            drag_mode='off',
            drag_penalty_sec=1,
            drag_limit=99))
        self.assertEqual(200, response.status_code, response.get_json())
        config = response.get_json()['config']
        self.assertEqual('penalty', config['cut_mode'])
        self.assertEqual(60, config['cut_penalty_sec'])
        self.assertEqual(0, config['cut_limit'])
        self.assertEqual('off', config['drag_mode'])
        self.assertEqual(5, config['drag_penalty_sec'])
        self.assertEqual(10, config['drag_limit'])


class FairnessTemplateTests(unittest.TestCase):
    def test_template_has_fairness_controls_and_winter_controls(self):
        html = bundle_index()
        for element_id in (
                'ev-cut-mode', 'ev-cut-penalty', 'ev-cut-limit',
                'ev-drag-mode', 'ev-drag-penalty', 'ev-drag-limit',
                'winter_tires_mode'):
            self.assertIn(element_id, html)
        for field in ('cut_mode', 'cut_penalty_sec', 'cut_limit',
                      'drag_mode', 'drag_penalty_sec', 'drag_limit'):
            self.assertIn(field, html)
        self.assertIn('onFairnessModeChange', html)


if __name__ == '__main__':
    unittest.main()
