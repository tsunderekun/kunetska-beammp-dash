"""Work settings: mission_config.txt API, defaults, overrides and validation."""
import os
import unittest
from unittest import mock

from scripts.tests.dashboard_fixture import app as dashboard
from dashboard import events_api
from dashboard import p0_core


class MissionConfigApiTests(unittest.TestCase):
    def setUp(self):
        self.db = os.environ['KUNETSKA_DB_PATH']
        self.config_path = os.path.join(dashboard.EVENTS_DIR, 'mission_config.txt')
        try:
            os.remove(self.config_path)
        except OSError:
            pass
        self.addCleanup(self._cleanup_config)
        with p0_core._connect(self.db) as conn:
            conn.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)",
                         ('role:mission_cfg_admin', 'admin'))
            conn.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)",
                         ('role:mission_cfg_viewer', 'viewer'))
        self.addCleanup(self._drop_roles)
        self._patchers = [
            mock.patch.object(dashboard, 'local_user_enabled', return_value=True),
            mock.patch.object(dashboard, 'local_user_exists', return_value=False),
        ]
        for patcher in self._patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = dashboard.app.test_client()
        with self.client.session_transaction() as session:
            session['user'] = 'mission_cfg_admin'
            session['auth_type'] = 'local'
        self.mods = [
            {'model': 'ModVan', 'name': 'Mod Cargo Van', 'zip': 'vanmod.zip',
             'vehicle_class': 'other', 'id': 'vanmod.zip::ModVan'},
            {'model': 'CityBus', 'name': 'City Bus', 'zip': 'bus.zip',
             'vehicle_class': 'bus', 'id': 'bus.zip::CityBus'},
        ]
        self.scan = mock.patch.object(events_api, 'scan_modded_vehicles',
                                      return_value=self.mods)
        self.scan.start()
        self.addCleanup(self.scan.stop)

    def _cleanup_config(self):
        try:
            os.remove(self.config_path)
        except OSError:
            pass

    def _drop_roles(self):
        with p0_core._connect(self.db) as conn:
            conn.execute("DELETE FROM settings WHERE key IN (?,?)",
                         ('role:mission_cfg_admin', 'role:mission_cfg_viewer'))

    def test_get_defaults_and_mod_vehicle_list(self):
        response = self.client.get('/api/p0/missions/config')
        self.assertEqual(200, response.status_code, response.get_json())
        data = response.get_json()
        self.assertIs(True, data['success'])
        cfg = data['config']
        self.assertEqual(['passenger'], cfg['taxi_classes'])
        self.assertEqual(['pickup_van'], cfg['delivery_classes'])
        self.assertEqual(90, cfg['offer_timeout'])
        self.assertEqual(1200, cfg['active_timeout'])
        self.assertEqual({}, cfg['class_overrides'])
        self.assertEqual(6, len(data['classes']))
        self.assertEqual({'offer_timeout': {'min': 10, 'max': 600},
                          'active_timeout': {'min': 60, 'max': 7200}},
                         data['limits'])
        mods = {item['model']: item for item in data['mod_vehicles']}
        self.assertEqual('other', mods['ModVan']['detected_class'])
        self.assertEqual('', mods['ModVan']['override'])
        self.assertEqual('other', mods['ModVan']['effective_class'])

    def test_save_writes_file_and_override_is_effective(self):
        response = self.client.post('/api/p0/missions/config', json={
            'taxi_classes': ['passenger', 'pickup_van', 'bogus', 'passenger'],
            'delivery_classes': ['pickup_van'],
            'offer_timeout': 5,
            'active_timeout': 999999,
            'class_overrides': {'ModVan': 'pickup_van', 'CityBus': 'not-a-class',
                                'bad|model\r\n': 'truck'},
        })
        self.assertEqual(200, response.status_code, response.get_json())
        data = response.get_json()
        cfg = data['config']
        self.assertEqual(['passenger', 'pickup_van'], cfg['taxi_classes'])
        self.assertEqual(['pickup_van'], cfg['delivery_classes'])
        self.assertEqual(10, cfg['offer_timeout'])
        self.assertEqual(7200, cfg['active_timeout'])
        self.assertEqual({'modvan': 'pickup_van', 'badmodel': 'truck'},
                         cfg['class_overrides'])
        mods = {item['model']: item for item in data['mod_vehicles']}
        self.assertEqual('pickup_van', mods['ModVan']['override'])
        self.assertEqual('pickup_van', mods['ModVan']['effective_class'])
        self.assertEqual('', mods['CityBus']['override'])
        self.assertEqual('bus', mods['CityBus']['effective_class'])
        with open(self.config_path, encoding='utf-8') as handle:
            text = handle.read()
        self.assertEqual(
            'taxi_classes=passenger,pickup_van\n'
            'delivery_classes=pickup_van\n'
            'offer_timeout=10\n'
            'active_timeout=7200\n'
            'class_override=badmodel|truck\n'
            'class_override=modvan|pickup_van\n',
            text)
        self.assertNotIn('\r', text)
        fetched = self.client.get('/api/p0/missions/config').get_json()['config']
        self.assertEqual(cfg, fetched)

    def test_save_rejects_empty_classes_and_bad_types(self):
        for payload in (
            {'taxi_classes': []},
            {'taxi_classes': ['bogus']},
            {'taxi_classes': 'passenger'},
            {'delivery_classes': []},
            {'delivery_classes': ['nope']},
            {'class_overrides': ['passenger']},
        ):
            with self.subTest(payload=payload):
                response = self.client.post('/api/p0/missions/config', json=payload)
                self.assertEqual(400, response.status_code, response.get_json())
                self.assertIs(False, response.get_json()['success'])
        self.assertFalse(os.path.exists(self.config_path))

    def test_strict_timeouts_reject_non_numbers(self):
        for payload in (
            {'offer_timeout': 'abc'},
            {'offer_timeout': ''},
            {'offer_timeout': None},
            {'offer_timeout': True},
            {'offer_timeout': []},
            {'offer_timeout': {}},
            {'offer_timeout': 'NaN'},
            {'offer_timeout': 'inf'},
            {'offer_timeout': 45.5},
            {'offer_timeout': '45.9'},
            {'active_timeout': 300.25},
            {'active_timeout': 'abc'},
            {'active_timeout': ''},
            {'active_timeout': None},
            {'active_timeout': False},
            {'active_timeout': 'Infinity'},
        ):
            with self.subTest(payload=payload):
                response = self.client.post('/api/p0/missions/config', json=payload)
                self.assertEqual(400, response.status_code, response.get_json())
                self.assertIs(False, response.get_json()['success'])
        self.assertFalse(os.path.exists(self.config_path))
        for payload, expected in (
            ({'offer_timeout': '45'}, 45),
            ({'active_timeout': 300.0}, 300),
        ):
            with self.subTest(clamped=payload):
                response = self.client.post('/api/p0/missions/config', json=payload)
                self.assertEqual(200, response.status_code, response.get_json())
                self.assertEqual(expected, response.get_json()['config'][next(iter(payload))])

    def test_scan_error_is_reported_and_overrides_survive(self):
        self.client.post('/api/p0/missions/config', json={
            'class_overrides': {'ModVan': 'pickup_van'},
        })
        with mock.patch.object(events_api, 'scan_modded_vehicles',
                               side_effect=RuntimeError('broken mods')) as scan:
            response = self.client.get('/api/p0/missions/config')
            self.assertEqual(1, scan.call_count)
        self.assertEqual(200, response.status_code, response.get_json())
        data = response.get_json()
        self.assertIs(True, data['mod_scan_error'])
        self.assertEqual([], data['mod_vehicles'])
        self.assertEqual({'modvan': 'pickup_van'}, data['config']['class_overrides'])

    def test_operator_role_can_save(self):
        with p0_core._connect(self.db) as conn:
            conn.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)",
                         ('role:mission_cfg_op', 'operator'))
        client = dashboard.app.test_client()
        with client.session_transaction() as session:
            session['user'] = 'mission_cfg_op'
            session['auth_type'] = 'local'
        response = client.post('/api/p0/missions/config', json={'offer_timeout': 60})
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertEqual(60, response.get_json()['config']['offer_timeout'])
        with p0_core._connect(self.db) as conn:
            conn.execute("DELETE FROM settings WHERE key=?", ('role:mission_cfg_op',))

    def test_partial_save_keeps_other_values(self):
        first = self.client.post('/api/p0/missions/config', json={
            'taxi_classes': ['passenger', 'offroad'], 'offer_timeout': 45,
        }).get_json()['config']
        self.assertEqual(45, first['offer_timeout'])
        second = self.client.post('/api/p0/missions/config', json={
            'active_timeout': 300,
        }).get_json()['config']
        self.assertEqual(['passenger', 'offroad'], second['taxi_classes'])
        self.assertEqual(['pickup_van'], second['delivery_classes'])
        self.assertEqual(45, second['offer_timeout'])
        self.assertEqual(300, second['active_timeout'])

    def test_permissions_and_broken_file_fallback(self):
        anonymous = dashboard.app.test_client()
        self.assertEqual(401, anonymous.get('/api/p0/missions/config').status_code)
        viewer = dashboard.app.test_client()
        with viewer.session_transaction() as session:
            session['user'] = 'mission_cfg_viewer'
            session['auth_type'] = 'local'
        self.assertEqual(200, viewer.get('/api/p0/missions/config').status_code)
        self.assertEqual(403, viewer.post('/api/p0/missions/config',
                                           json={'offer_timeout': 45}).status_code)
        with open(self.config_path, 'w', encoding='utf-8') as handle:
            handle.write('taxi_classes=bogus\noffer_timeout=1\nactive_timeout=nan\n'
                         'class_override=van|other\n')
        cfg = self.client.get('/api/p0/missions/config').get_json()['config']
        self.assertEqual(['passenger'], cfg['taxi_classes'])
        self.assertEqual(10, cfg['offer_timeout'])
        self.assertEqual(1200, cfg['active_timeout'])
        self.assertEqual({'van': 'other'}, cfg['class_overrides'])


class MissionClassHeuristicTests(unittest.TestCase):
    def test_cargo_van_is_pickup_van_not_truck(self):
        self.assertEqual('pickup_van',
                         dashboard.classify_mod_vehicle('cargo_van', 'Cargo', 'Cargo Van'))
        self.assertEqual('pickup_van',
                         dashboard.classify_mod_vehicle('modvan', 'Van', 'Delivery Van'))
        self.assertEqual('truck',
                         dashboard.classify_mod_vehicle('cargo_truck', 'Truck', 'Cargo Truck'))


if __name__ == '__main__':
    unittest.main()
