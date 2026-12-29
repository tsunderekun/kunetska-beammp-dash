"""Vehicle ability classes: model -> class runtime file for the server plugin.

The dashboard publishes ``vehicle_classes.txt`` (``model|class`` lines) so the
server mod can pick class-based active abilities without scanning zips itself.
"""

import json
import os
import tempfile
import unittest
import zipfile
from unittest import mock

from scripts.tests.dashboard_fixture import app as dashboard
from dashboard import events_api
from scripts.dashboard_assets import bundle_index

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
INDEX_HTML = os.path.join(ROOT, 'dashboard', 'templates', 'index.html')
I18N_DIR = os.path.join(ROOT, 'dashboard', 'static', 'i18n')


class VehicleClassesFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.runtime = os.path.join(self.root, 'runtime')
        os.makedirs(self.runtime)
        self.mods_dir = os.path.join(self.root, 'mods')
        self.disabled_dir = os.path.join(self.root, 'disabled')
        os.makedirs(self.mods_dir)
        os.makedirs(self.disabled_dir)
        patcher = mock.patch.multiple(
            dashboard,
            EVENTS_RUNTIME_DIR=self.runtime,
            MODS_DIR=self.mods_dir,
            DISABLED_MODS_DIR=self.disabled_dir,
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        cache_patcher = mock.patch.multiple(
            events_api,
            _MOD_VEHICLES_CACHE={'signature': None, 'ts': 0.0, 'data': None,
                                 'vanilla_configs': {}},
            _EVENTS_CONFIG_CACHE={'signature': None, 'ts': 0.0, 'config': None,
                                  'vehicles': None},
        )
        cache_patcher.start()
        self.addCleanup(cache_patcher.stop)
        self.path = os.path.join(self.runtime, 'vehicle_classes.txt')

    def lines(self):
        with open(self.path, encoding='utf-8') as handle:
            return handle.read().splitlines()

    def test_stock_classes_in_curated_order_and_atomic_write(self):
        with mock.patch.object(dashboard, 'scan_modded_vehicles', return_value=[]):
            with mock.patch.object(
                    dashboard, '_atomic_write_text',
                    wraps=dashboard._atomic_write_text) as atomic:
                self.assertTrue(dashboard.write_vehicle_classes())
        atomic.assert_called_once()
        self.assertEqual(self.path, atomic.call_args.args[0])

        expected = [
            f"{car['model']}|{car.get('vehicle_class', 'other')}"
            for car in dashboard.ROULETTE_VANILLA_CARS
        ]
        lines = self.lines()
        self.assertEqual(expected, lines)
        with open(self.path, encoding='utf-8') as handle:
            text = handle.read()
        self.assertTrue(text.endswith('\n'))
        self.assertNotIn('\r', text)
        for line in lines:
            parts = line.split('|')
            self.assertEqual(2, len(parts), line)
            self.assertTrue(parts[0])
            self.assertIn(parts[1], dashboard.EVENTS_CLASS_KEYS)
        # Atomic write leaves no .tmp-* file behind.
        self.assertEqual(['vehicle_classes.txt'], os.listdir(self.runtime))

    def test_mods_appended_sorted_deduped_and_stock_wins(self):
        mods = [
            {'model': 'Zebra', 'vehicle_class': 'truck'},
            {'model': 'alpha_car', 'vehicle_class': 'bus'},
            {'model': 'ALPHA_CAR', 'vehicle_class': 'passenger'},
            {'model': 'pickup', 'vehicle_class': 'passenger'},
            {'model': 'other_mod', 'vehicle_class': 'offroad'},
            {'model': 'other_mod', 'vehicle_class': 'bus'},
        ]
        with mock.patch.object(dashboard, 'scan_modded_vehicles', return_value=mods):
            self.assertTrue(dashboard.write_vehicle_classes())

        lines = self.lines()
        stock_count = len(dashboard.ROULETTE_VANILLA_CARS)
        self.assertEqual(stock_count + 3, len(lines))
        self.assertEqual(lines[:stock_count], [
            f"{car['model']}|{car.get('vehicle_class', 'other')}"
            for car in dashboard.ROULETTE_VANILLA_CARS
        ])
        self.assertEqual(
            ['alpha_car|bus', 'other_mod|offroad', 'Zebra|truck'],
            lines[stock_count:])
        # Same-named mod must not overwrite the stock class.
        self.assertEqual(
            ['pickup|pickup_van'],
            [line for line in lines if line.split('|')[0].lower() == 'pickup'])
        lower = [line.split('|')[0].lower() for line in lines]
        self.assertEqual(len(lower), len(set(lower)))

    def test_sanitizes_models_and_falls_back_to_other(self):
        mods = [
            {'model': 'bad|model\r\nname\x00', 'vehicle_class': 'bogus'},
            {'model': '  spaced_ok  ', 'vehicle_class': None},
            {'model': '   ', 'vehicle_class': 'truck'},
            {'model': 'weird_class', 'vehicle_class': ['truck']},
            {'model': 'noclass', 'vehicle_class': 'truck'},
        ]
        with mock.patch.object(dashboard, 'scan_modded_vehicles', return_value=mods):
            self.assertTrue(dashboard.write_vehicle_classes())
        with open(self.path, encoding='utf-8') as handle:
            text = handle.read()
        self.assertNotIn('\x00', text)
        self.assertNotIn('\r', text)
        lines = text.splitlines()
        self.assertTrue(all(len(line.split('|')) == 2 for line in lines))
        self.assertIn('badmodelname|other', lines)
        self.assertIn('spaced_ok|other', lines)
        self.assertIn('weird_class|other', lines)
        self.assertIn('noclass|truck', lines)

    def test_stock_sanitizes_model_and_unknown_class(self):
        cars = [
            {'model': 'Pipe|Car\r\n', 'vehicle_class': 'not_a_class'},
            {'model': 'ok_car', 'vehicle_class': 'bus'},
            {'model': 'OK_CAR', 'vehicle_class': 'truck'},
            {'model': '', 'vehicle_class': 'passenger'},
        ]
        with mock.patch.object(dashboard, 'ROULETTE_VANILLA_CARS', cars), \
                mock.patch.object(dashboard, 'scan_modded_vehicles', return_value=[]):
            self.assertTrue(dashboard.write_vehicle_classes())
        self.assertEqual(['PipeCar|other', 'ok_car|bus'], self.lines())

    def test_scan_error_still_writes_stock_and_logs(self):
        with mock.patch.object(dashboard, 'scan_modded_vehicles',
                               side_effect=RuntimeError('boom')), \
                mock.patch.object(dashboard.app.logger, 'warning') as warning:
            self.assertTrue(dashboard.write_vehicle_classes())
        warning.assert_called()
        self.assertEqual(len(dashboard.ROULETTE_VANILLA_CARS), len(self.lines()))

    def test_write_failure_returns_false_and_logs(self):
        with mock.patch.object(dashboard, 'scan_modded_vehicles', return_value=[]), \
                mock.patch.object(dashboard, '_atomic_write_text',
                                  side_effect=OSError('read-only')), \
                mock.patch.object(dashboard.app.logger, 'warning') as warning:
            self.assertFalse(dashboard.write_vehicle_classes())
        warning.assert_called()

    def test_replaces_existing_file(self):
        with open(self.path, 'w', encoding='utf-8') as handle:
            handle.write('stale|other\n')
        with mock.patch.object(dashboard, 'scan_modded_vehicles', return_value=[]):
            self.assertTrue(dashboard.write_vehicle_classes())
        lines = self.lines()
        self.assertNotIn('stale|other', lines)
        self.assertIn('pickup|pickup_van', lines)

    def test_real_mod_scan_uses_classified_vehicle_class(self):
        zip_path = os.path.join(self.mods_dir, 'busmod.zip')
        with zipfile.ZipFile(zip_path, 'w') as archive:
            archive.writestr(
                'vehicles/mybus/info.json',
                json.dumps({'Name': 'City Bus', 'Type': 'Bus'}))
            archive.writestr('vehicles/mybus/base.pc', '')
        self.assertTrue(dashboard.write_vehicle_classes())
        self.assertIn('mybus|bus', self.lines())

    def test_write_active_pool_file_refreshes_vehicle_classes(self):
        pool_path = os.path.join(self.root, 'active_pool.txt')
        settings_path = os.path.join(self.root, 'settings.txt')
        mods = [{'model': 'modvan', 'vehicle_class': 'pickup_van',
                 'id': 'm.zip::modvan'}]
        with mock.patch.multiple(
                dashboard,
                EVENTS_ACTIVE_POOL_PATH=pool_path,
                EVENTS_SETTINGS_PATH=settings_path), \
                mock.patch.object(
                    dashboard, 'build_active_pool_entries',
                    return_value=(['pickup|Gavril D-Series|base'],
                                  {'active_count': 1})), \
                mock.patch.object(dashboard, 'write_events_settings_file'), \
                mock.patch.object(dashboard, 'scan_modded_vehicles',
                                  return_value=mods):
            dashboard.write_active_pool_file({'language': 'en'}, mods)
        self.assertTrue(os.path.isfile(pool_path))
        lines = self.lines()
        self.assertIn('modvan|pickup_van', lines)
        self.assertIn('pickup|pickup_van', lines)

    def test_watcher_startup_writes_vehicle_classes(self):
        with mock.patch.object(dashboard, 'write_map_options') as map_options, \
                mock.patch.object(dashboard, 'write_vehicle_classes') as classes, \
                mock.patch.object(dashboard, 'process_map_vote_request',
                                  return_value=None), \
                mock.patch.object(dashboard.time, 'sleep',
                                  side_effect=StopIteration('stop')):
            with self.assertRaises(StopIteration):
                dashboard._map_vote_watch()
        map_options.assert_called_once_with()
        classes.assert_called_once_with()


class AbilityClassesPoolApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.runtime = os.path.join(self.root, 'runtime')
        os.makedirs(self.runtime)
        self.settings = os.path.join(self.root, 'settings.txt')
        self.pool = os.path.join(self.root, 'pool_config.json')
        self.active_pool = os.path.join(self.root, 'active_pool.txt')
        self.classes_path = os.path.join(self.runtime, 'vehicle_classes.txt')
        self.mods_dir = os.path.join(self.root, 'mods')
        self.disabled_dir = os.path.join(self.root, 'disabled')
        os.makedirs(self.mods_dir)
        os.makedirs(self.disabled_dir)
        self.mod_vehicles = [{
            'id': 'mymod.zip::mymod',
            'zip': 'mymod.zip',
            'model': 'mymod',
            'name': 'My Mod Car',
            'type': 'Truck',
            'is_heavy': True,
            'vehicle_class': 'truck',
            'class_label': 'Грузовики',
            'configs': ['base'],
            'config_count': 1,
            'config_power': {},
            'config_transmission': {},
            'power_hp': None,
            'power_min_hp': None,
            'power_max_hp': None,
            'power_source': None,
        }]
        self.commands = []

        def fake_cmd(command):
            self.commands.append(command)
            return True

        for patcher in (
                mock.patch.multiple(
                    dashboard,
                    EVENTS_RUNTIME_DIR=self.runtime,
                    EVENTS_SETTINGS_PATH=self.settings,
                    EVENTS_POOL_CFG_PATH=self.pool,
                    EVENTS_ACTIVE_POOL_PATH=self.active_pool,
                    MODS_DIR=self.mods_dir,
                    DISABLED_MODS_DIR=self.disabled_dir,
                ),
                mock.patch.multiple(
                    events_api,
                    _MOD_VEHICLES_CACHE={'signature': None, 'ts': 0.0,
                                         'data': None, 'vanilla_configs': {}},
                    _EVENTS_CONFIG_CACHE={'signature': None, 'ts': 0.0,
                                          'config': None, 'vehicles': None},
                ),
                mock.patch.object(dashboard, 'scan_modded_vehicles',
                                  side_effect=lambda: list(self.mod_vehicles)),
                mock.patch.object(
                    dashboard, 'get_server_config',
                    return_value={'Map': '/levels/utah/info.json'}),
                mock.patch.object(dashboard, 'local_user_enabled',
                                  return_value=True),
                mock.patch.object(dashboard, 'user_role', return_value='admin'),
                mock.patch.object(dashboard, 'audit_action', return_value=None),
                mock.patch.object(
                    dashboard, 'build_active_pool_entries',
                    return_value=(['mymod|My Mod Car|base'],
                                  {'active_count': 1})),
                mock.patch.object(dashboard, 'send_events_cmd',
                                  side_effect=fake_cmd),
                mock.patch.object(dashboard, 'invalidate_events_pool_cache',
                                  return_value=None),
                mock.patch.object(dashboard, '_load_vanilla_power_ps',
                                  return_value={}),
                mock.patch.object(dashboard, '_load_vanilla_transmission',
                                  return_value={}),
                mock.patch.object(dashboard, '_vanilla_config_overlay',
                                  return_value={}),
                mock.patch.object(
                    dashboard, 'load_events_pool_config',
                    side_effect=lambda: dashboard._build_events_pool_config(
                        list(self.mod_vehicles))),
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
            'enabled_mods': ['mymod.zip::mymod'],
            'vehicle_classes': list(dashboard.EVENTS_CLASS_KEYS),
            'transmissions': list(dashboard.EVENTS_TRANSMISSION_KEYS),
            'language': 'en',
            'powerup_mode': 'arcade',
            'sabotage_target': 'top_self',
        }
        data.update(extra)
        return data

    def test_pool_save_writes_vehicle_classes(self):
        self.assertFalse(os.path.exists(self.classes_path))
        response = self.client.post('/api/events/pool', json=self.body())
        self.assertEqual(200, response.status_code, response.get_json())
        with open(self.classes_path, encoding='utf-8') as handle:
            lines = handle.read().splitlines()
        self.assertIn('mymod|truck', lines)
        self.assertIn('pickup|pickup_van', lines)

    def test_pool_get_refreshes_vehicle_classes(self):
        self.assertFalse(os.path.exists(self.classes_path))
        response = self.client.get('/api/events/pool')
        self.assertEqual(200, response.status_code, response.get_json())
        with open(self.classes_path, encoding='utf-8') as handle:
            lines = handle.read().splitlines()
        self.assertIn('mymod|truck', lines)
        self.assertIn('pickup|pickup_van', lines)

    def test_pool_get_does_not_rewrite_unchanged_vehicle_classes(self):
        self.assertEqual(200, self.client.get('/api/events/pool').status_code)
        first_stat = os.stat(self.classes_path)
        with open(self.classes_path, encoding='utf-8') as handle:
            first_text = handle.read()
        self.assertEqual(200, self.client.get('/api/events/pool').status_code)
        second_stat = os.stat(self.classes_path)
        with open(self.classes_path, encoding='utf-8') as handle:
            self.assertEqual(first_text, handle.read())
        self.assertEqual(first_stat.st_mtime_ns, second_stat.st_mtime_ns)
        # A new mod changes the published content and triggers a write.
        self.mod_vehicles = list(self.mod_vehicles) + [{
            'id': 'other.zip::other', 'zip': 'other.zip', 'model': 'othermod',
            'name': 'Other', 'vehicle_class': 'bus', 'configs': ['base'],
            'is_heavy': False,
            'config_count': 1, 'config_power': {},
            'config_transmission': {}, 'power_hp': None,
            'power_min_hp': None, 'power_max_hp': None, 'power_source': None,
        }]
        self.assertEqual(200, self.client.get('/api/events/pool').status_code)
        with open(self.classes_path, encoding='utf-8') as handle:
            self.assertIn('othermod|bus', handle.read().splitlines())

    def test_pool_accepts_abilities_track_mode(self):
        response = self.client.post('/api/events/pool', json=self.body(powerup_mode='abilities'))
        self.assertEqual(200, response.status_code, response.get_json())
        data = response.get_json()
        self.assertEqual('abilities', data.get('config', {}).get('powerup_mode'))


class AbilityUiTests(unittest.TestCase):
    def read_index(self):
        return bundle_index()

    def load_i18n(self, name):
        with open(os.path.join(I18N_DIR, name), encoding='utf-8') as handle:
            return json.load(handle)

    def test_powerup_mode_switches_spheres_and_abilities(self):
        html = self.read_index()
        start = html.index('id="ev-powerup-mode"')
        select_block = html[start:html.index('</select>', start)]
        for value in ('arcade', 'hardcore', 'mixed', 'mystery', 'abilities', 'off'):
            self.assertIn('value="%s"' % value, select_block)
        self.assertIn('<option value="abilities">Способности машин (классовые)</option>',
                      select_block)
        self.assertIn('<option value="arcade">Сферы: аркада (баффы)</option>',
                      select_block)
        self.assertIn('<option value="off">Выключено</option>', select_block)
        self.assertIn('Сферы и способности', html)
        self.assertIn('Режим трассы', html)
        self.assertIn("['off', 'arcade', 'hardcore', 'mixed', 'mystery', 'abilities'].includes(powerupRaw)",
                      html)
        self.assertIn('<option value="top_self" selected>', html)
        self.assertIn('Случайный соперник', html)
        self.assertIn('Лучший соперник (лидер)', html)
        self.assertIn('Куда бьют вражеские способности и сферы «Порча».', html)

    def test_new_strings_have_en_and_ru_entries(self):
        en = self.load_i18n('en.json')
        ru = self.load_i18n('ru.json')
        self.assertEqual(set(en), set(ru))
        keys = (
            'Сферы и способности',
            'Режим трассы и цель атак',
            'Режим трассы',
            'Сферы: аркада (баффы)',
            'Сферы: хардкор (дебаффы)',
            'Сферы: смешанный (баффы + дебаффы)',
            'Сферы: ??? (случайный эффект)',
            'Способности машин (классовые)',
            'Выключено',
            'Сферы — классические баффы и дебаффы на трассе (в дерби свой набор); '
            'Способности машин — 3–5 классовых способностей с кулдауном, активация '
            'в HUD или Alt+1…Alt+5; Выключено — без сфер и способностей.',
            'Цель атак и порчи',
            'Случайный соперник',
            'Лучший соперник (лидер)',
            'Куда бьют вражеские способности и сферы «Порча».',
        )
        for key in keys:
            with self.subTest(key=key):
                self.assertIn(key, en)
                self.assertIsInstance(en[key], str)
                self.assertTrue(en[key].strip())
                self.assertNotEqual(key, en[key])
                self.assertIn(key, ru)
                self.assertEqual(key, ru[key])


if __name__ == '__main__':
    unittest.main()
