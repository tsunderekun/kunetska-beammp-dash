"""Work settings: mission_config.txt API, defaults, overrides and validation."""
import json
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
        self.assertEqual(1.0, cfg['tariff_scale'])
        self.assertEqual(50, cfg['taxi_damage_limit'])
        self.assertEqual(2, cfg['harsh_cooldown'])
        self.assertEqual(45, cfg['loading_timeout'])
        self.assertEqual(0, cfg['trip_extra_time'])
        self.assertEqual(100, cfg['rating_window'])
        self.assertEqual(30, cfg['pickup_grace'])
        self.assertEqual(15, cfg['pickup_late_fee'])
        self.assertEqual(10, cfg['waiting_free_seconds'])
        self.assertEqual(2, cfg['waiting_pay_per_sec'])
        self.assertEqual(10, cfg['rating_bonus_max'])
        self.assertEqual(10, cfg['cargo_weight_bonus_max'])
        self.assertEqual(0, cfg['events_enabled'])
        self.assertIs(type(cfg['events_enabled']), int)
        self.assertEqual(10, cfg['no_show_chance'])
        self.assertEqual(15, cfg['address_change_chance'])
        self.assertEqual(0, cfg['multi_stop_enabled'])
        self.assertIs(type(cfg['multi_stop_enabled']), int)
        self.assertEqual(25, cfg['multi_stop_chance'])
        self.assertEqual(0, cfg['chaining_enabled'])
        self.assertIs(type(cfg['chaining_enabled']), int)
        self.assertEqual({}, cfg['class_overrides'])
        self.assertEqual(6, len(data['classes']))
        self.assertEqual({
            'offer_timeout': {'min': 10, 'max': 600},
            'active_timeout': {'min': 60, 'max': 7200},
            'tariff_scale': {'min': 0.5, 'max': 2.0, 'step': 0.01},
            'taxi_damage_limit': {'min': 20, 'max': 90},
            'harsh_cooldown': {'min': 1, 'max': 10},
            'loading_timeout': {'min': 10, 'max': 120},
            'trip_extra_time': {'min': 0, 'max': 300},
            'rating_window': {'min': 20, 'max': 500},
            'pickup_grace': {'min': 0, 'max': 120},
            'pickup_late_fee': {'min': 0, 'max': 50},
            'waiting_free_seconds': {'min': 0, 'max': 60},
            'waiting_pay_per_sec': {'min': 0, 'max': 10},
            'rating_bonus_max': {'min': 0, 'max': 25},
            'cargo_weight_bonus_max': {'min': 0, 'max': 25},
            'events_enabled': {'min': 0, 'max': 1},
            'no_show_chance': {'min': 0, 'max': 50},
            'address_change_chance': {'min': 0, 'max': 50},
            'multi_stop_enabled': {'min': 0, 'max': 1},
            'multi_stop_chance': {'min': 0, 'max': 50},
            'chaining_enabled': {'min': 0, 'max': 1},
        }, data['limits'])
        mods = {item['model']: item for item in data['mod_vehicles']}
        self.assertEqual('other', mods['ModVan']['detected_class'])
        self.assertEqual('', mods['ModVan']['override'])
        self.assertEqual('other', mods['ModVan']['effective_class'])
        van = mods['ModVan']
        self.assertEqual('vanmod.zip::ModVan', van['id'])
        self.assertEqual('vanmod.zip', van['zip'])
        self.assertEqual('Mod Cargo Van', van['name'])
        self.assertEqual(0, van['config_count'])
        self.assertEqual('Прочее', van['class_label'])
        self.assertIs(False, van['is_heavy'])
        self.assertIsNone(van['power_hp'])
        self.assertIsNone(van['power_min_hp'])
        self.assertIsNone(van['power_max_hp'])
        self.assertEqual('', van['power_source'])
        self.assertEqual('Прочее', van['detected_label'])
        self.assertEqual('Прочее', van['effective_label'])

    def test_mod_vehicle_payload_exposes_scan_fields_safely(self):
        rich = [
            {'id': 'truck.zip::DumpTruck', 'zip': 'truck.zip', 'model': 'DumpTruck',
             'name': 'Dump Truck', 'vehicle_class': 'truck',
             'class_label': 'Грузовики', 'config_count': 3, 'is_heavy': True,
             'power_hp': 540, 'power_min_hp': 400, 'power_max_hp': '540.0',
             'power_source': 'info_config'},
            {'zip': 'bad.zip', 'model': 'BadPower', 'name': 'Bad Power',
             'vehicle_class': 'nope', 'config_count': 'oops',
             'power_hp': 'NaN', 'power_min_hp': True, 'power_max_hp': 'abc'},
            {'model': 'ConfigsOnly', 'configs': ['a', 'b', 'c']},
        ]
        with mock.patch.object(events_api, 'scan_modded_vehicles', return_value=rich):
            response = self.client.get('/api/p0/missions/config')
        self.assertEqual(200, response.status_code, response.get_json())
        mods = {item['model']: item for item in response.get_json()['mod_vehicles']}
        truck = mods['DumpTruck']
        self.assertEqual('truck.zip::DumpTruck', truck['id'])
        self.assertEqual(3, truck['config_count'])
        self.assertEqual('Грузовики', truck['class_label'])
        self.assertIs(True, truck['is_heavy'])
        self.assertEqual(540, truck['power_hp'])
        self.assertEqual(400, truck['power_min_hp'])
        self.assertEqual(540, truck['power_max_hp'])
        self.assertEqual('info_config', truck['power_source'])
        bad = mods['BadPower']
        self.assertEqual('bad.zip::BadPower', bad['id'])
        self.assertEqual('other', bad['detected_class'])
        self.assertEqual('Прочее', bad['class_label'])
        self.assertEqual(0, bad['config_count'])
        self.assertIsNone(bad['power_hp'])
        self.assertIsNone(bad['power_min_hp'])
        self.assertIsNone(bad['power_max_hp'])
        self.assertEqual('', bad['power_source'])
        configs_only = mods['ConfigsOnly']
        self.assertEqual('ConfigsOnly', configs_only['id'])
        self.assertEqual(3, configs_only['config_count'])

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
            'tariff_scale=1.0\n'
            'taxi_damage_limit=50\n'
            'harsh_cooldown=2\n'
            'loading_timeout=45\n'
            'trip_extra_time=0\n'
            'rating_window=100\n'
            'pickup_grace=30\n'
            'pickup_late_fee=15\n'
            'waiting_free_seconds=10\n'
            'waiting_pay_per_sec=2\n'
            'rating_bonus_max=10\n'
            'cargo_weight_bonus_max=10\n'
            'events_enabled=0\n'
            'no_show_chance=10\n'
            'address_change_chance=15\n'
            'multi_stop_enabled=0\n'
            'multi_stop_chance=25\n'
            'chaining_enabled=0\n'
            'class_override=badmodel|truck\n'
            'class_override=modvan|pickup_van\n',
            text)
        self.assertNotIn('\r', text)
        fetched = self.client.get('/api/p0/missions/config').get_json()['config']
        self.assertEqual(cfg, fetched)

    def test_save_audits_all_mission_settings(self):
        payload = {
            'taxi_classes': ['passenger'],
            'delivery_classes': ['pickup_van'],
            'offer_timeout': 60,
            'active_timeout': 600,
            'tariff_scale': 1.23,
            'taxi_damage_limit': 45,
            'harsh_cooldown': 3,
            'loading_timeout': 50,
            'trip_extra_time': 15,
            'rating_window': 150,
            'pickup_grace': 40,
            'pickup_late_fee': 20,
            'waiting_free_seconds': 12,
            'waiting_pay_per_sec': 3,
            'rating_bonus_max': 12,
            'cargo_weight_bonus_max': 9,
            'events_enabled': 1,
            'no_show_chance': 18,
            'address_change_chance': 22,
            'multi_stop_enabled': 1,
            'multi_stop_chance': 33,
            'chaining_enabled': 1,
        }
        response = self.client.post('/api/p0/missions/config', json=payload)
        self.assertEqual(200, response.status_code, response.get_json())
        cfg = response.get_json()['config']
        with p0_core._connect(self.db) as conn:
            row = conn.execute(
                "SELECT detail FROM audit WHERE action='missions.config.save' "
                'ORDER BY id DESC LIMIT 1').fetchone()
        self.assertIsNotNone(row)
        detail = json.loads(row['detail'])
        expected = dict(payload)
        expected['class_overrides'] = 0
        for key, value in expected.items():
            with self.subTest(key=key):
                self.assertIn(key, detail)
                self.assertEqual(value, detail[key])
        self.assertEqual(cfg['tariff_scale'], detail['tariff_scale'])
        self.assertEqual(cfg['class_overrides'], {})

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

    def test_new_numeric_settings_roundtrip_and_clamp(self):
        response = self.client.post('/api/p0/missions/config', json={
            'tariff_scale': 1.234,
            'taxi_damage_limit': 150,
            'harsh_cooldown': 0,
            'loading_timeout': 999,
            'trip_extra_time': -5,
            'rating_window': 10,
            'class_overrides': {'ModVan': 'pickup_van'},
        })
        self.assertEqual(200, response.status_code, response.get_json())
        cfg = response.get_json()['config']
        self.assertEqual(1.23, cfg['tariff_scale'])
        self.assertEqual(90, cfg['taxi_damage_limit'])
        self.assertEqual(1, cfg['harsh_cooldown'])
        self.assertEqual(120, cfg['loading_timeout'])
        self.assertEqual(0, cfg['trip_extra_time'])
        self.assertEqual(20, cfg['rating_window'])
        with open(self.config_path, encoding='utf-8') as handle:
            text = handle.read()
        for line in ('tariff_scale=1.23', 'taxi_damage_limit=90', 'harsh_cooldown=1',
                     'loading_timeout=120', 'trip_extra_time=0', 'rating_window=20'):
            self.assertIn(line + '\n', text)
        self.assertLess(text.index('active_timeout='), text.index('tariff_scale='))
        self.assertLess(text.index('rating_window='), text.index('class_override='))
        fetched = self.client.get('/api/p0/missions/config').get_json()['config']
        self.assertEqual(cfg, fetched)

        response = self.client.post('/api/p0/missions/config', json={
            'tariff_scale': 0.1,
            'taxi_damage_limit': 20,
            'harsh_cooldown': 10,
            'loading_timeout': 10,
            'trip_extra_time': 300,
            'rating_window': 500,
        })
        self.assertEqual(200, response.status_code, response.get_json())
        cfg = response.get_json()['config']
        self.assertEqual(0.5, cfg['tariff_scale'])
        self.assertEqual(20, cfg['taxi_damage_limit'])
        self.assertEqual(10, cfg['harsh_cooldown'])
        self.assertEqual(10, cfg['loading_timeout'])
        self.assertEqual(300, cfg['trip_extra_time'])
        self.assertEqual(500, cfg['rating_window'])

        for value, expected in ((1.25, 1.25), ('1.5', 1.5), (2.5, 2.0),
                                (0.25, 0.5), (1.239, 1.24)):
            with self.subTest(tariff_scale=value):
                response = self.client.post('/api/p0/missions/config',
                                            json={'tariff_scale': value})
                self.assertEqual(200, response.status_code, response.get_json())
                self.assertEqual(expected, response.get_json()['config']['tariff_scale'])

        response = self.client.post('/api/p0/missions/config', json={
            'taxi_damage_limit': '55',
            'harsh_cooldown': 4.0,
            'loading_timeout': 60,
            'trip_extra_time': 15,
            'rating_window': 150,
        })
        self.assertEqual(200, response.status_code, response.get_json())
        cfg = response.get_json()['config']
        self.assertEqual(55, cfg['taxi_damage_limit'])
        self.assertEqual(4, cfg['harsh_cooldown'])
        self.assertEqual(60, cfg['loading_timeout'])
        self.assertEqual(15, cfg['trip_extra_time'])
        self.assertEqual(150, cfg['rating_window'])

    def test_new_numeric_settings_reject_bad_types(self):
        int_fields = ('taxi_damage_limit', 'harsh_cooldown', 'loading_timeout',
                      'trip_extra_time', 'rating_window')
        bad_values = ('abc', '', '   ', None, True, False, 12.5, '45.9',
                      'NaN', 'inf', 'Infinity', 'nan', [], {})
        for field in int_fields:
            for value in bad_values:
                payload = {field: value}
                with self.subTest(payload=payload):
                    response = self.client.post('/api/p0/missions/config', json=payload)
                    self.assertEqual(400, response.status_code, response.get_json())
                    self.assertIs(False, response.get_json()['success'])
        for value in ('abc', '', None, True, False, 'NaN', 'inf', 'Infinity', [], {}):
            payload = {'tariff_scale': value}
            with self.subTest(payload=payload):
                response = self.client.post('/api/p0/missions/config', json=payload)
                self.assertEqual(400, response.status_code, response.get_json())
                self.assertIs(False, response.get_json()['success'])
        self.assertFalse(os.path.exists(self.config_path))

    def test_new_int_and_flag_settings_roundtrip_clamp_and_file_order(self):
        response = self.client.post('/api/p0/missions/config', json={
            'pickup_grace': 45,
            'pickup_late_fee': 20,
            'waiting_free_seconds': 15,
            'waiting_pay_per_sec': 3,
            'rating_bonus_max': 12,
            'cargo_weight_bonus_max': 8,
            'events_enabled': 1,
            'no_show_chance': 20,
            'address_change_chance': 25,
            'multi_stop_enabled': True,
            'multi_stop_chance': 30,
            'chaining_enabled': 0,
            'class_overrides': {'ModVan': 'pickup_van'},
        })
        self.assertEqual(200, response.status_code, response.get_json())
        cfg = response.get_json()['config']
        self.assertEqual(45, cfg['pickup_grace'])
        self.assertEqual(20, cfg['pickup_late_fee'])
        self.assertEqual(15, cfg['waiting_free_seconds'])
        self.assertEqual(3, cfg['waiting_pay_per_sec'])
        self.assertEqual(12, cfg['rating_bonus_max'])
        self.assertEqual(8, cfg['cargo_weight_bonus_max'])
        self.assertIs(1, cfg['events_enabled'])
        self.assertEqual(20, cfg['no_show_chance'])
        self.assertEqual(25, cfg['address_change_chance'])
        self.assertIs(1, cfg['multi_stop_enabled'])
        self.assertEqual(30, cfg['multi_stop_chance'])
        self.assertIs(0, cfg['chaining_enabled'])
        self.assertEqual({'modvan': 'pickup_van'}, cfg['class_overrides'])
        with open(self.config_path, encoding='utf-8') as handle:
            text = handle.read()
        expected_block = (
            'rating_window=100\n'
            'pickup_grace=45\n'
            'pickup_late_fee=20\n'
            'waiting_free_seconds=15\n'
            'waiting_pay_per_sec=3\n'
            'rating_bonus_max=12\n'
            'cargo_weight_bonus_max=8\n'
            'events_enabled=1\n'
            'no_show_chance=20\n'
            'address_change_chance=25\n'
            'multi_stop_enabled=1\n'
            'multi_stop_chance=30\n'
            'chaining_enabled=0\n'
            'class_override=modvan|pickup_van\n'
        )
        self.assertIn(expected_block, text)
        fetched = self.client.get('/api/p0/missions/config').get_json()['config']
        self.assertEqual(cfg, fetched)
        response = self.client.post('/api/p0/missions/config', json={
            'pickup_grace': 999,
            'pickup_late_fee': -5,
            'waiting_free_seconds': 999,
            'waiting_pay_per_sec': 999,
            'rating_bonus_max': 999,
            'cargo_weight_bonus_max': -1,
            'events_enabled': False,
            'no_show_chance': 999,
            'address_change_chance': -3,
            'multi_stop_enabled': 1,
            'multi_stop_chance': 999,
            'chaining_enabled': True,
        })
        self.assertEqual(200, response.status_code, response.get_json())
        cfg = response.get_json()['config']
        self.assertEqual(120, cfg['pickup_grace'])
        self.assertEqual(0, cfg['pickup_late_fee'])
        self.assertEqual(60, cfg['waiting_free_seconds'])
        self.assertEqual(10, cfg['waiting_pay_per_sec'])
        self.assertEqual(25, cfg['rating_bonus_max'])
        self.assertEqual(0, cfg['cargo_weight_bonus_max'])
        self.assertIs(0, cfg['events_enabled'])
        self.assertEqual(50, cfg['no_show_chance'])
        self.assertEqual(0, cfg['address_change_chance'])
        self.assertIs(1, cfg['multi_stop_enabled'])
        self.assertEqual(50, cfg['multi_stop_chance'])
        self.assertIs(1, cfg['chaining_enabled'])

    def test_new_int_and_flag_settings_reject_bad_types(self):
        int_fields = ('pickup_grace', 'pickup_late_fee', 'waiting_free_seconds',
                      'waiting_pay_per_sec', 'rating_bonus_max',
                      'cargo_weight_bonus_max', 'no_show_chance',
                      'address_change_chance', 'multi_stop_chance')
        bad_values = ('abc', '', '   ', None, True, False, 12.5, '45.9',
                      'NaN', 'inf', 'Infinity', 'nan', [], {})
        for field in int_fields:
            for value in bad_values:
                payload = {field: value}
                with self.subTest(payload=payload):
                    response = self.client.post('/api/p0/missions/config', json=payload)
                    self.assertEqual(400, response.status_code, response.get_json())
                    self.assertIs(False, response.get_json()['success'])
        for field in ('events_enabled', 'multi_stop_enabled', 'chaining_enabled'):
            for value in ('abc', '', '   ', None, 2, -1, 0.5, 1.0, 0.0,
                          '0', '1', 'true', 'false', 'NaN', 'inf', [], {}):
                payload = {field: value}
                with self.subTest(payload=payload):
                    response = self.client.post('/api/p0/missions/config', json=payload)
                    self.assertEqual(400, response.status_code, response.get_json())
                    self.assertIs(False, response.get_json()['success'])
        self.assertFalse(os.path.exists(self.config_path))
        for field in ('events_enabled', 'multi_stop_enabled', 'chaining_enabled'):
            for value, expected in ((True, 1), (False, 0), (1, 1), (0, 0)):
                with self.subTest(field=field, value=value):
                    response = self.client.post('/api/p0/missions/config',
                                                json={field: value})
                    self.assertEqual(200, response.status_code, response.get_json())
                    saved = response.get_json()['config'][field]
                    self.assertIs(type(saved), int)
                    self.assertEqual(expected, saved)

    def test_load_old_file_and_invalid_new_values_use_defaults(self):
        with open(self.config_path, 'w', encoding='utf-8') as handle:
            handle.write('taxi_classes=passenger\ndelivery_classes=pickup_van\n'
                         'offer_timeout=45\nactive_timeout=300\n')
        cfg = self.client.get('/api/p0/missions/config').get_json()['config']
        self.assertEqual(45, cfg['offer_timeout'])
        self.assertEqual(300, cfg['active_timeout'])
        self.assertEqual(1.0, cfg['tariff_scale'])
        self.assertEqual(50, cfg['taxi_damage_limit'])
        self.assertEqual(2, cfg['harsh_cooldown'])
        self.assertEqual(45, cfg['loading_timeout'])
        self.assertEqual(0, cfg['trip_extra_time'])
        self.assertEqual(100, cfg['rating_window'])
        self.assertEqual(30, cfg['pickup_grace'])
        self.assertEqual(15, cfg['pickup_late_fee'])
        self.assertEqual(10, cfg['waiting_free_seconds'])
        self.assertEqual(2, cfg['waiting_pay_per_sec'])
        self.assertEqual(10, cfg['rating_bonus_max'])
        self.assertEqual(10, cfg['cargo_weight_bonus_max'])
        self.assertIs(0, cfg['events_enabled'])
        self.assertEqual(10, cfg['no_show_chance'])
        self.assertEqual(15, cfg['address_change_chance'])
        self.assertIs(0, cfg['multi_stop_enabled'])
        self.assertEqual(25, cfg['multi_stop_chance'])
        self.assertIs(0, cfg['chaining_enabled'])
        with open(self.config_path, 'w', encoding='utf-8') as handle:
            handle.write('tariff_scale=5\ntaxi_damage_limit=abc\nharsh_cooldown=0\n'
                         'loading_timeout=999\ntrip_extra_time=-10\nrating_window=NaN\n'
                         'pickup_grace=999\npickup_late_fee=abc\n'
                         'waiting_free_seconds=-1\nwaiting_pay_per_sec=abc\n'
                         'rating_bonus_max=100\ncargo_weight_bonus_max=abc\n'
                         'events_enabled=abc\nno_show_chance=999\n'
                         'address_change_chance=abc\nmulti_stop_enabled=2\n'
                         'multi_stop_chance=abc\nchaining_enabled=true\n')
        cfg = self.client.get('/api/p0/missions/config').get_json()['config']
        self.assertEqual(2.0, cfg['tariff_scale'])
        self.assertEqual(50, cfg['taxi_damage_limit'])
        self.assertEqual(1, cfg['harsh_cooldown'])
        self.assertEqual(120, cfg['loading_timeout'])
        self.assertEqual(0, cfg['trip_extra_time'])
        self.assertEqual(100, cfg['rating_window'])
        self.assertEqual(120, cfg['pickup_grace'])
        self.assertEqual(15, cfg['pickup_late_fee'])
        self.assertEqual(0, cfg['waiting_free_seconds'])
        self.assertEqual(2, cfg['waiting_pay_per_sec'])
        self.assertEqual(25, cfg['rating_bonus_max'])
        self.assertEqual(10, cfg['cargo_weight_bonus_max'])
        self.assertIs(0, cfg['events_enabled'])
        self.assertEqual(50, cfg['no_show_chance'])
        self.assertEqual(15, cfg['address_change_chance'])
        self.assertIs(0, cfg['multi_stop_enabled'])
        self.assertEqual(25, cfg['multi_stop_chance'])
        self.assertIs(0, cfg['chaining_enabled'])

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

    def test_save_preserves_manual_bus_lines_without_duplicates(self):
        with open(self.config_path, 'w', encoding='utf-8') as handle:
            handle.write('taxi_classes=passenger\n'
                         'bus_base=333\n'
                         'bus_classes=bus,pickup_van\n'
                         'bus_per_km=17\n')
        response = self.client.post('/api/p0/missions/config',
                                    json={'offer_timeout': 61})
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertEqual(61, response.get_json()['config']['offer_timeout'])
        with open(self.config_path, encoding='utf-8') as handle:
            text = handle.read()
        self.assertIn('offer_timeout=61\n', text)
        self.assertIn('bus_base=333\n', text)
        self.assertIn('bus_classes=bus,pickup_van\n', text)
        self.assertIn('bus_per_km=17\n', text)
        lines = text.splitlines()
        self.assertEqual(1, lines.count('bus_base=333'))
        self.assertEqual(1, lines.count('bus_classes=bus,pickup_van'))

        # Repeated saves keep the bus lines and do not duplicate them.
        response = self.client.post('/api/p0/missions/config',
                                    json={'active_timeout': 420})
        self.assertEqual(200, response.status_code, response.get_json())
        with open(self.config_path, encoding='utf-8') as handle:
            text = handle.read()
        self.assertEqual(1, text.splitlines().count('bus_base=333'))
        self.assertEqual(1, text.splitlines().count('bus_per_km=17'))
        self.assertIn('active_timeout=420\n', text)

        # bus_* fields in POST are ignored: existing manual values stay as-is.
        response = self.client.post('/api/p0/missions/config',
                                    json={'bus_base': 444, 'offer_timeout': 62})
        self.assertEqual(200, response.status_code, response.get_json())
        with open(self.config_path, encoding='utf-8') as handle:
            text = handle.read()
        lines = text.splitlines()
        self.assertEqual(1, lines.count('bus_base=333'))
        self.assertNotIn('bus_base=444', text)
        self.assertIn('bus_classes=bus,pickup_van\n', text)
        self.assertIn('offer_timeout=62\n', text)
        self.assertNotIn('bus_', json.dumps(response.get_json()['config']))
        self.assertNotIn(
            'bus_', json.dumps(events_api.normalize_mission_config(
                {'bus_base': 444, 'offer_timeout': 62}, base=events_api.default_mission_config())))

        # POST cannot add bus_* lines when the file has none.
        with open(self.config_path, 'w', encoding='utf-8') as handle:
            handle.write('taxi_classes=passenger\n')
        response = self.client.post('/api/p0/missions/config',
                                    json={'bus_base': 444, 'offer_timeout': 63})
        self.assertEqual(200, response.status_code, response.get_json())
        with open(self.config_path, encoding='utf-8') as handle:
            text = handle.read()
        self.assertNotIn('bus_', text)
        self.assertIn('offer_timeout=63\n', text)

    def test_save_ignores_invalid_duplicate_bus_lines(self):
        with open(self.config_path, 'w', encoding='utf-8') as handle:
            handle.write('taxi_classes=passenger\n'
                         'bus_base=333\n'
                         'bus_base=oops\n'
                         'bus_stops_min=4\n'
                         'bus_stops_min=abc\n'
                         'bus_classes=bus,pickup_van\n'
                         'bus_classes=unknown\n')
        response = self.client.post('/api/p0/missions/config',
                                    json={'offer_timeout': 61})
        self.assertEqual(200, response.status_code, response.get_json())
        with open(self.config_path, encoding='utf-8') as handle:
            lines = handle.read().splitlines()
        self.assertEqual(1, lines.count('bus_base=333'))
        self.assertNotIn('bus_base=oops', lines)
        self.assertEqual(1, lines.count('bus_stops_min=4'))
        self.assertNotIn('bus_stops_min=abc', lines)
        self.assertEqual(1, lines.count('bus_classes=bus,pickup_van'))
        self.assertNotIn('bus_classes=unknown', lines)
        self.assertIn('offer_timeout=61', lines)
        # Subsequent save remains deduplicated and keeps the effective values.
        self.client.post('/api/p0/missions/config', json={'offer_timeout': 62})
        with open(self.config_path, encoding='utf-8') as handle:
            lines = handle.read().splitlines()
        self.assertEqual(1, lines.count('bus_base=333'))
        self.assertEqual(1, lines.count('bus_stops_min=4'))
        self.assertEqual(1, lines.count('bus_classes=bus,pickup_van'))
        self.assertEqual(3, sum(1 for line in lines if line.startswith('bus_')))

    def test_save_keeps_bus_route_max_km_within_extended_range(self):
        with open(self.config_path, 'w', encoding='utf-8') as handle:
            handle.write('taxi_classes=passenger\n'
                         'bus_route_max_km=80\n')
        response = self.client.post('/api/p0/missions/config',
                                    json={'offer_timeout': 61})
        self.assertEqual(200, response.status_code, response.get_json())
        with open(self.config_path, encoding='utf-8') as handle:
            lines = handle.read().splitlines()
        self.assertIn('bus_route_max_km=80', lines)
        self.assertIn('offer_timeout=61', lines)

        for value, expected in (('101', '100'), ('0', '1'), ('150', '100')):
            with open(self.config_path, 'w', encoding='utf-8') as handle:
                handle.write('taxi_classes=passenger\n'
                             'bus_route_max_km=' + value + '\n'
                             'bus_base=333\n')
            response = self.client.post('/api/p0/missions/config',
                                        json={'offer_timeout': 62})
            self.assertEqual(200, response.status_code, response.get_json())
            with open(self.config_path, encoding='utf-8') as handle:
                lines = handle.read().splitlines()
            self.assertIn('bus_route_max_km=' + expected, lines)
            self.assertEqual(1, sum(1 for line in lines
                                    if line.startswith('bus_route_max_km=')))
            self.assertIn('bus_base=333', lines)

    def test_save_clamps_bus_int_values_like_server(self):
        with open(self.config_path, 'w', encoding='utf-8') as handle:
            handle.write('taxi_classes=passenger\n'
                         'bus_base=333\n'
                         'bus_base=oops\n'
                         'bus_route_max_km=150\n'
                         'bus_stop_radius=12.9\n'
                         'bus_capacity_max=999\n'
                         'bus_stops_min=1\n'
                         'bus_per_km=nan\n')
        response = self.client.post('/api/p0/missions/config',
                                    json={'offer_timeout': 61})
        self.assertEqual(200, response.status_code, response.get_json())
        with open(self.config_path, encoding='utf-8') as handle:
            lines = handle.read().splitlines()
        self.assertIn('bus_base=333', lines)
        self.assertNotIn('bus_base=oops', lines)
        self.assertEqual(1, sum(1 for line in lines if line.startswith('bus_base=')))
        self.assertIn('bus_route_max_km=100', lines)
        self.assertIn('bus_stop_radius=12', lines)
        self.assertIn('bus_capacity_max=80', lines)
        self.assertIn('bus_stops_min=2', lines)
        self.assertFalse(any(line.startswith('bus_per_km=') for line in lines))
        self.assertEqual(1, sum(1 for line in lines
                                if line.startswith('bus_route_max_km=')))

        # Repeated save keeps normalized values stable.
        self.client.post('/api/p0/missions/config', json={'offer_timeout': 62})
        with open(self.config_path, encoding='utf-8') as handle:
            lines = handle.read().splitlines()
        self.assertIn('bus_base=333', lines)
        self.assertIn('bus_route_max_km=100', lines)
        self.assertEqual(1, sum(1 for line in lines
                                if line.startswith('bus_route_max_km=')))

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
        self.assertEqual(1.0, cfg['tariff_scale'])
        self.assertEqual(50, cfg['taxi_damage_limit'])
        self.assertEqual(2, cfg['harsh_cooldown'])
        self.assertEqual(45, cfg['loading_timeout'])
        self.assertEqual(0, cfg['trip_extra_time'])
        self.assertEqual(100, cfg['rating_window'])
        self.assertEqual(30, cfg['pickup_grace'])
        self.assertEqual(15, cfg['pickup_late_fee'])
        self.assertEqual(10, cfg['waiting_free_seconds'])
        self.assertEqual(2, cfg['waiting_pay_per_sec'])
        self.assertEqual(10, cfg['rating_bonus_max'])
        self.assertEqual(10, cfg['cargo_weight_bonus_max'])
        self.assertIs(0, cfg['events_enabled'])
        self.assertEqual(10, cfg['no_show_chance'])
        self.assertEqual(15, cfg['address_change_chance'])
        self.assertIs(0, cfg['multi_stop_enabled'])
        self.assertEqual(25, cfg['multi_stop_chance'])
        self.assertIs(0, cfg['chaining_enabled'])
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
