"""Solo missions toggle: /api/events/pool saves and returns missions_enabled."""

import json
import os
import tempfile
import unittest
from unittest import mock

from scripts.tests.dashboard_fixture import app as dashboard


class EventsMissionsToggleTests(unittest.TestCase):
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

    def _save(self, enabled):
        response = self.client.post(
            '/api/events/pool', json=self.body(missions_enabled=enabled))
        self.assertEqual(200, response.status_code, response.get_json())
        return response.get_json()['config']

    def _settings_text(self):
        with open(self.settings, encoding='utf-8') as handle:
            return handle.read()

    def test_toggle_off_and_on_round_trip(self):
        self.assertIs(True, self.client.get('/api/events/pool').get_json()['missions_enabled'])

        config = self._save(False)
        self.assertIs(False, config['missions_enabled'])
        self.assertIs(False, self.client.get('/api/events/pool').get_json()['missions_enabled'])
        self.assertIn('missions_enabled=0', self._settings_text().splitlines())
        with open(self.pool, encoding='utf-8') as handle:
            self.assertIs(False, json.load(handle)['missions_enabled'])

        config = self._save(True)
        self.assertIs(True, config['missions_enabled'])
        self.assertIs(True, self.client.get('/api/events/pool').get_json()['missions_enabled'])
        self.assertIn('missions_enabled=1', self._settings_text().splitlines())
        with open(self.pool, encoding='utf-8') as handle:
            self.assertIs(True, json.load(handle)['missions_enabled'])

    def test_partial_save_preserves_missions_toggle(self):
        self._save(False)
        response = self.client.post('/api/events/pool', json={'language': 'en'})
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertIs(False, self.client.get('/api/events/pool').get_json()['missions_enabled'])
        self.assertIn('missions_enabled=0', self._settings_text().splitlines())


if __name__ == '__main__':
    unittest.main()
