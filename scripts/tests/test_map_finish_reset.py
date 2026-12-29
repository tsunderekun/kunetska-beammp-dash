"""A map change must drop the saved race finish.

A finish picked on one map points at a different altitude on another map, so
the race cannot be finished there. The dashboard deletes the saved point and
asks the plugin to forget it too.
"""
import os
import tempfile
import unittest
from unittest import mock

from scripts.tests.dashboard_fixture import app as dashboard


class MapFinishResetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.mods = os.path.join(self.root, 'Server')
        os.makedirs(os.path.join(self.mods, 'KunetskaEvents'))
        self.finish_path = os.path.join(self.mods, 'KunetskaEvents', 'finish_point.txt')
        self.cmd_path = os.path.join(self.root, 'cmd.txt')
        with open(self.finish_path, 'w', encoding='utf-8') as handle:
            handle.write('-752.53|-914.71|163.20|15.0|место: spawns_redwood_forest\n')

    def post_map(self, map_path, current_map):
        app = dashboard.app
        app.config['TESTING'] = True
        with mock.patch.object(dashboard, 'SERVER_MODS_DIR', self.mods), \
             mock.patch.object(dashboard, 'EVENTS_CMD_PATH', self.cmd_path), \
             mock.patch.object(dashboard, 'get_server_config', return_value={'Map': current_map}), \
             mock.patch.object(dashboard, '_known_enabled_map_paths', return_value={map_path}), \
             mock.patch.object(dashboard, '_begin_interactive_restart', return_value=(None, None)), \
             mock.patch.object(dashboard, 'set_toml_key', return_value=True), \
             mock.patch.object(dashboard, 'local_user_exists', return_value=False), \
             mock.patch.object(dashboard, 'user_role', side_effect=lambda user: user):
            client = app.test_client()
            with client.session_transaction() as session:
                session['user'] = 'admin'
            return client.post('/api/maps/set', json={'map': map_path})

    def commands(self):
        if not os.path.exists(self.cmd_path):
            return []
        with open(self.cmd_path, encoding='utf-8') as handle:
            return [line.strip() for line in handle if line.strip()]

    def test_map_change_clears_finish(self):
        response = self.post_map('/levels/river_highway/info.json', '/levels/east_coast_usa/info.json')
        self.assertEqual(200, response.status_code)
        self.assertTrue(response.get_json()['finish_cleared'])
        self.assertFalse(os.path.exists(self.finish_path))
        self.assertIn('CLEAR_FINISH', self.commands())

    def test_same_map_keeps_finish(self):
        response = self.post_map('/levels/river_highway/info.json', '/levels/river_highway/info.json')
        self.assertEqual(200, response.status_code)
        self.assertFalse(response.get_json()['finish_cleared'])
        self.assertTrue(os.path.exists(self.finish_path))
        self.assertNotIn('CLEAR_FINISH', self.commands())


if __name__ == '__main__':
    unittest.main()
