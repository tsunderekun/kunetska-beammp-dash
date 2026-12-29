"""Vehicle pool metadata columns, previews and vanilla_stats generation."""

import json
import os
import tempfile
import unittest
import zipfile
from unittest import mock

from scripts.tests.dashboard_fixture import app as dashboard
from dashboard import events_api
from scripts import generate_vanilla_stats as gen

PS_TO_HP = dashboard.PS_TO_HP
META_FIELDS = ('hp', 'weight', 'drive', 'trans', 'top', 'accel',
               'torque', 'induction', 'preview')


def pool_config(**overrides):
    cfg = {
        'enabled_vanilla': [],
        'enabled_mods': [],
        'vehicle_classes': list(dashboard.EVENTS_CLASS_KEYS),
        'transmissions': list(dashboard.EVENTS_TRANSMISSION_KEYS),
        'min_power_hp': 0,
        'max_power_hp': 0,
    }
    cfg.update(overrides)
    return cfg


def parse_pool_line(test, line):
    parts = line.split('|')
    test.assertEqual(12, len(parts), line)
    configs = [c for c in parts[2].split(',') if c]
    meta = {}
    for field, raw in zip(META_FIELDS, parts[3:]):
        if not configs:
            cells = []
        else:
            cells = raw.split(',')
            test.assertEqual(len(configs), len(cells), (field, line))
        meta[field] = cells
    return {
        'model': parts[0],
        'name': parts[1],
        'configs': configs,
        'meta': meta,
    }


class VehicleStatsPoolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.mods_dir = os.path.join(self.root, 'mods')
        self.disabled_dir = os.path.join(self.root, 'disabled')
        os.makedirs(self.mods_dir)
        os.makedirs(self.disabled_dir)
        self.vanilla_power = {
            'covet': {
                'base': 100.0,
                'fast': 250.0,
                'slow': 50.0,
                'auto_cfg': 120.0,
                'unk_cfg': 90.0,
            },
        }
        self.vanilla_transmission = {
            'covet': {
                'base': 'manual',
                'fast': 'manual',
                'slow': 'manual',
                'auto_cfg': 'automatic',
            },
        }
        self.vanilla_stats = {
            'covet': {
                'base': {
                    'hp': 98.6, 'weight': 1100, 'drive': 'FWD',
                    'trans': 'manual', 'top': 180, 'accel': 9.5,
                    'torque': 180, 'induction': 'NA',
                    'preview': '/vehicles/covet/base.jpg',
                },
                'fast': {
                    'hp': 246.6, 'weight': 1200, 'drive': 'RWD',
                    'trans': 'manual', 'top': 240, 'accel': 5.2,
                    'torque': 380, 'induction': 'Turbo',
                    'preview': '/vehicles/covet/fast.jpg',
                },
                'slow': {
                    'hp': 49.3, 'weight': 1000, 'drive': 'FWD',
                    'trans': 'manual', 'top': 140, 'accel': 15.0,
                    'torque': 100, 'induction': 'NA',
                    'preview': '/vehicles/covet/slow.jpg',
                },
                'auto_cfg': {
                    'hp': 118.4, 'weight': 1150, 'drive': 'FWD',
                    'trans': 'automatic', 'top': 175, 'accel': 10.5,
                    'torque': 190, 'induction': 'NA',
                    'preview': '/vehicles/covet/auto_cfg.jpg',
                },
                'unk_cfg': {
                    'hp': 88.8, 'weight': 1300, 'drive': 'AWD',
                    'trans': '', 'top': 165, 'accel': 11.2,
                    'torque': 160, 'induction': 'NA',
                    'preview': '/vehicles/covet/default.jpg',
                },
            },
        }
        patcher = mock.patch.multiple(
            dashboard,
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
        for name, value in (
                ('_load_vanilla_power_ps', self.vanilla_power),
                ('_load_vanilla_transmission', self.vanilla_transmission),
                ('_load_vanilla_stats', self.vanilla_stats)):
            loader = mock.patch.object(dashboard, name, return_value=value)
            loader.start()
            self.addCleanup(loader.stop)

    def write_zip(self, name, entries, directory=None):
        path = os.path.join(directory or self.mods_dir, name)
        with zipfile.ZipFile(path, 'w') as zf:
            for entry, data in entries.items():
                if isinstance(data, bytes):
                    payload = data
                elif isinstance(data, str):
                    payload = data
                else:
                    payload = json.dumps(data)
                zf.writestr(entry, payload)
        return path

    def build_lines(self, cfg):
        mod_vehicles = dashboard.scan_modded_vehicles()
        lines, stats = dashboard.build_active_pool_entries(cfg, mod_vehicles)
        data_lines = [line for line in lines
                      if line.strip() and not line.lstrip().startswith('#')]
        parsed = [parse_pool_line(self, line) for line in data_lines]
        return {item['model']: item for item in parsed}, stats

    def test_vanilla_metadata_aligned_after_power_filter(self):
        entries, _stats = self.build_lines(pool_config(
            enabled_vanilla=['covet'], max_power_hp=100))
        item = entries['covet']
        # fast (246.6 hp) and auto_cfg (118.4 hp) are too strong; base, slow
        # and unk_cfg stay.
        self.assertEqual(['base', 'slow', 'unk_cfg'], item['configs'])
        self.assertEqual(['98.6', '49.3', '88.8'], item['meta']['hp'])
        self.assertEqual(['1100', '1000', '1300'], item['meta']['weight'])
        self.assertEqual(['FWD', 'FWD', 'AWD'], item['meta']['drive'])
        self.assertEqual(['manual', 'manual', ''], item['meta']['trans'])
        self.assertEqual(['180', '140', '165'], item['meta']['top'])
        self.assertEqual(['9.5', '15.0', '11.2'], item['meta']['accel'])
        self.assertEqual(['180', '100', '160'], item['meta']['torque'])
        self.assertEqual(['NA', 'NA', 'NA'], item['meta']['induction'])
        self.assertEqual(
            ['/vehicles/covet/base.jpg', '/vehicles/covet/slow.jpg',
             '/vehicles/covet/default.jpg'],
            item['meta']['preview'])

    def test_transmission_filter_keeps_metadata_aligned(self):
        entries, _stats = self.build_lines(pool_config(
            enabled_vanilla=['covet'], transmissions=['manual']))
        item = entries['covet']
        # auto_cfg is automatic and dropped; unk_cfg has unknown gearbox and stays.
        self.assertEqual(['base', 'fast', 'slow', 'unk_cfg'], item['configs'])
        self.assertEqual(['98.6', '246.6', '49.3', '88.8'],
                         item['meta']['hp'])
        self.assertEqual(['manual', 'manual', 'manual', ''],
                         item['meta']['trans'])
        self.assertEqual(
            ['/vehicles/covet/base.jpg', '/vehicles/covet/fast.jpg',
             '/vehicles/covet/slow.jpg', '/vehicles/covet/default.jpg'],
            item['meta']['preview'])

    def test_vanilla_stats_fallback_to_old_maps_when_missing(self):
        with mock.patch.object(dashboard, '_load_vanilla_stats', return_value={}):
            entries, _stats = self.build_lines(pool_config(
                enabled_vanilla=['covet'], max_power_hp=100))
        item = entries['covet']
        self.assertEqual(['base', 'slow', 'unk_cfg'], item['configs'])
        self.assertEqual(
            [str(dashboard._ps_to_hp(100.0)),
             str(dashboard._ps_to_hp(50.0)),
             str(dashboard._ps_to_hp(90.0))],
            item['meta']['hp'])
        self.assertEqual(['manual', 'manual', ''], item['meta']['trans'])
        for field in ('weight', 'drive', 'top', 'accel', 'torque',
                      'induction', 'preview'):
            self.assertEqual(['', '', ''], item['meta'][field], field)

    def test_line_still_has_12_fields_without_any_metadata(self):
        with mock.patch.object(
                dashboard, '_load_vanilla_power_ps',
                return_value={'covet': {'base': 100.0}}), \
                mock.patch.object(
                    dashboard, '_load_vanilla_transmission', return_value={}), \
                mock.patch.object(
                    dashboard, '_load_vanilla_stats', return_value={}):
            entries, _stats = self.build_lines(pool_config(
                enabled_vanilla=['covet']))
        item = entries['covet']
        self.assertEqual(['base'], item['configs'])
        self.assertEqual([str(dashboard._ps_to_hp(100.0))], item['meta']['hp'])
        for field in META_FIELDS[1:]:
            self.assertEqual([''], item['meta'][field], field)

    def test_missing_vanilla_stats_file_returns_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = os.path.join(tmp, 'vanilla_stats.json')
            with mock.patch.object(events_api, '_VANILLA_STATS_PATH', missing), \
                    mock.patch.object(
                        events_api, '_VANILLA_STATS_CACHE',
                        {'mtime': None, 'data': {}}):
                self.assertEqual({}, events_api._load_vanilla_stats())

    def test_vanilla_stats_loader_normalizes_and_sanitizes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'vanilla_stats.json')
            with open(path, 'w', encoding='utf-8') as handle:
                json.dump({
                    'covet': {
                        'base': {
                            'hp': 123.456,
                            'weight': '1100',
                            'drive': 'rwd|x',
                            'trans': 'Manual',
                            'top': 180.4,
                            'accel': 7.25,
                            'torque': 200.6,
                            'induction': 'Turbo;~x',
                            'preview': '/vehicles/covet/base.jpg',
                        },
                        'bad': {'hp': -5},
                    },
                }, handle)
            with mock.patch.object(events_api, '_VANILLA_STATS_PATH', path), \
                    mock.patch.object(
                        events_api, '_VANILLA_STATS_CACHE',
                        {'mtime': None, 'data': {}}):
                loaded = events_api._load_vanilla_stats()
        self.assertEqual(['base'], list(loaded['covet']))
        base = loaded['covet']['base']
        self.assertEqual(123.5, base['hp'])
        self.assertEqual(1100, base['weight'])
        self.assertEqual('RWD X', base['drive'])
        self.assertEqual('manual', base['trans'])
        self.assertEqual(180, base['top'])
        self.assertEqual(7.2, base['accel'])
        self.assertEqual(201, base['torque'])
        self.assertEqual('Turbo x', base['induction'])
        self.assertEqual('/vehicles/covet/base.jpg', base['preview'])

    def test_mod_info_stats_previews_and_default_fallback(self):
        self.write_zip('mymod.zip', {
            'vehicles/mymod/info.json': {
                'Name': 'My Mod Car', 'Brand': 'Mod', 'Type': 'Car'},
            'vehicles/mymod/base.pc': '',
            'vehicles/mymod/info_base.json': {
                'Power': 200, 'Weight': 1200, 'Drivetrain': 'AWD',
                'Transmission': 'Manual', 'Top Speed': 50.0,
                '0-100 km/h': 6.4, 'Torque': 300,
                'Induction Type': 'Turbo',
            },
            'vehicles/mymod/BASE.JPG': b'jpg',
            'vehicles/mymod/other.pc': '',
            'vehicles/mymod/default.jpg': b'jpg',
        })
        entries, _stats = self.build_lines(pool_config(
            enabled_mods=['mymod.zip::mymod']))
        item = entries['mymod']
        self.assertEqual(['base', 'other'], item['configs'])
        self.assertEqual([str(dashboard._ps_to_hp(200)), ''],
                         item['meta']['hp'])
        self.assertEqual(['1200', ''], item['meta']['weight'])
        self.assertEqual(['AWD', ''], item['meta']['drive'])
        self.assertEqual(['manual', ''], item['meta']['trans'])
        self.assertEqual(['180', ''], item['meta']['top'])
        self.assertEqual(['6.4', ''], item['meta']['accel'])
        self.assertEqual(['300', ''], item['meta']['torque'])
        self.assertEqual(['Turbo', ''], item['meta']['induction'])
        self.assertEqual(
            ['/vehicles/mymod/BASE.JPG', '/vehicles/mymod/default.jpg'],
            item['meta']['preview'])

    def test_mod_without_info_uses_name_hp_and_zip_preview(self):
        self.write_zip('gazelle.zip', {
            'vehicles/gazelle/info.json': {
                'Name': 'Gazelle Next', 'Brand': 'GAZ', 'Type': 'Car'},
            'vehicles/gazelle/base_200hp.pc': '',
            'vehicles/gazelle/base_200hp.png': b'png',
        })
        entries, _stats = self.build_lines(pool_config(
            enabled_mods=['gazelle.zip::gazelle']))
        item = entries['gazelle']
        self.assertEqual(['base_200hp'], item['configs'])
        self.assertEqual(['200.0'], item['meta']['hp'])
        self.assertEqual([''], item['meta']['weight'])
        self.assertEqual(
            ['/vehicles/gazelle/base_200hp.png'], item['meta']['preview'])

    def test_mod_config_pack_carries_stats_previews_and_filtering(self):
        self.write_zip('KunetskaWinterMod_modcar.zip', {
            'ke_config_pack.json': {
                'schema': 1, 'kind': 'ke_config_pack', 'target': 'mods'},
            'vehicles/modcar/ke_winter_base.pc': '',
            'vehicles/modcar/info_ke_winter_base.json': {
                'Power': 300, 'Weight': 1300, 'Drivetrain': 'RWD',
                'Transmission': 'Manual', 'Top Speed': 55.0,
                '0-100 km/h': 5.1, 'Torque': 420,
                'Induction Type': 'Turbo',
            },
            'vehicles/modcar/ke_winter_base.jpg': b'jpg',
        })
        self.write_zip('mymod.zip', {
            'vehicles/modcar/info.json': {
                'Name': 'Mod Car', 'Brand': 'Mod', 'Type': 'Car'},
            'vehicles/modcar/base.pc': '',
            'vehicles/modcar/info_base.json': {
                'Power': 200, 'Weight': 1200, 'Drivetrain': 'AWD',
                'Transmission': 'Manual', 'Top Speed': 50.0,
                '0-100 km/h': 6.4, 'Torque': 300,
                'Induction Type': 'Turbo',
            },
            'vehicles/modcar/base.jpg': b'jpg',
        })
        mods = dashboard.scan_modded_vehicles()
        self.assertEqual(1, len(mods))
        mod = mods[0]
        self.assertEqual(['base', 'ke_winter_base'], mod['configs'])
        self.assertEqual(1300,
                         mod['config_stats']['ke_winter_base']['weight'])
        self.assertEqual(
            '/vehicles/modcar/ke_winter_base.jpg',
            mod['config_preview']['ke_winter_base'])
        self.assertEqual('/vehicles/modcar/base.jpg',
                         mod['config_preview']['base'])

        entries, _stats = self.build_lines(pool_config(
            enabled_mods=['mymod.zip::modcar']))
        item = entries['modcar']
        self.assertEqual(['base', 'ke_winter_base'], item['configs'])
        self.assertEqual(
            [str(dashboard._ps_to_hp(200)),
             str(dashboard._ps_to_hp(300))],
            item['meta']['hp'])
        self.assertEqual(['1200', '1300'], item['meta']['weight'])
        self.assertEqual(
            ['/vehicles/modcar/base.jpg',
             '/vehicles/modcar/ke_winter_base.jpg'],
            item['meta']['preview'])

        # The 300 PS winter config is filtered out; metadata follows the
        # remaining subset instead of staying at the original indexes.
        entries, _stats = self.build_lines(pool_config(
            enabled_mods=['mymod.zip::modcar'], max_power_hp=200))
        item = entries['modcar']
        self.assertEqual(['base'], item['configs'])
        self.assertEqual([str(dashboard._ps_to_hp(200))], item['meta']['hp'])
        self.assertEqual(['1200'], item['meta']['weight'])
        self.assertEqual(['/vehicles/modcar/base.jpg'],
                         item['meta']['preview'])

    def test_stock_config_pack_overlay_stats_and_previews(self):
        self.write_zip('KunetskaWinterStock.zip', {
            'ke_config_pack.json': {
                'schema': 1, 'kind': 'ke_config_pack', 'target': 'stock'},
            'vehicles/covet/ke_winter_base.pc': '',
            'vehicles/covet/info_ke_winter_base.json': {
                'Power': 120, 'Weight': 1200, 'Drivetrain': 'AWD',
                'Transmission': 'Manual', 'Top Speed': 40.0,
                '0-100 km/h': 9.9, 'Torque': 180,
                'Induction Type': 'Turbo',
            },
            'vehicles/covet/ke_winter_base.jpg': b'jpg',
            'vehicles/covet/ke_winter_other.pc': '',
            'vehicles/covet/default.jpg': b'jpg',
        })
        entries, _stats = self.build_lines(pool_config(
            enabled_vanilla=['covet']))
        item = entries['covet']
        self.assertEqual(
            ['auto_cfg', 'base', 'fast', 'ke_winter_base',
             'ke_winter_other', 'slow', 'unk_cfg'],
            item['configs'])
        index = {name: i for i, name in enumerate(item['configs'])}
        self.assertEqual('1100', item['meta']['weight'][index['base']])
        self.assertEqual('1200',
                         item['meta']['weight'][index['ke_winter_base']])
        self.assertEqual(
            str(dashboard._ps_to_hp(120)),
            item['meta']['hp'][index['ke_winter_base']])
        self.assertEqual(
            ['/vehicles/covet/auto_cfg.jpg',
             '/vehicles/covet/base.jpg',
             '/vehicles/covet/fast.jpg',
             '/vehicles/covet/ke_winter_base.jpg',
             '/vehicles/covet/default.jpg',
             '/vehicles/covet/slow.jpg',
             '/vehicles/covet/default.jpg'],
            item['meta']['preview'])

    def test_metadata_sanitizer_removes_delimiters_and_newlines(self):
        self.write_zip('mymod.zip', {
            'vehicles/mymod/info.json': {
                'Name': 'My Mod Car', 'Brand': 'Mod', 'Type': 'Car'},
            'vehicles/mymod/evil.pc': '',
            'vehicles/mymod/info_evil.json': {
                'Power': 200, 'Weight': 1200,
                'Drivetrain': 'RWD|AWD,4x4;~x\r\nY',
                'Transmission': 'Manual',
                'Induction Type': 'Turbo|Twin, Scroll;~Charge\r\n',
            },
        })
        mods = dashboard.scan_modded_vehicles()
        entries, _stats = self.build_lines(pool_config(
            enabled_mods=[mods[0]['id']]))
        item = entries['mymod']
        drive = item['meta']['drive'][0]
        induction = item['meta']['induction'][0]
        self.assertEqual('RWD AWD 4X4 X Y', drive)
        self.assertEqual('Turbo Twin Scroll Charge', induction)
        for value in (drive, induction):
            for forbidden in ('|', ',', ';', '~', '\r', '\n'):
                self.assertNotIn(forbidden, value)


class VanillaStatsGeneratorTests(unittest.TestCase):
    def test_tolerant_json_accepts_comments_and_trailing_commas(self):
        raw = '{\n // comment\n "Power": 100,\n "Transmission": "Manual",\n}'
        self.assertEqual(
            {'Power': 100, 'Transmission': 'Manual'},
            gen.tolerant_json(raw))

    def test_stats_from_info_converts_units_and_sanitizes(self):
        stats = gen.stats_from_info({
            'Power': 100,
            'Weight': 1200.4,
            'Drivetrain': 'rwd|test',
            'Transmission': 'CVT',
            'Top Speed': 50.0,
            '0-100 km/h': 7.3,
            'Torque': 210.4,
            'Induction Type': 'Turbo;~x',
        })
        self.assertEqual(round(100 * PS_TO_HP, 1), stats['hp'])
        self.assertEqual(1200, stats['weight'])
        self.assertEqual('RWD TEST', stats['drive'])
        self.assertEqual('cvt', stats['trans'])
        self.assertEqual(180, stats['top'])
        self.assertEqual(7.3, stats['accel'])
        self.assertEqual(210, stats['torque'])
        self.assertEqual('Turbo x', stats['induction'])
        self.assertEqual('', stats['preview'])

    def test_build_vanilla_stats_scans_info_and_previews(self):
        with tempfile.TemporaryDirectory() as tmp:
            content = os.path.join(tmp, 'content', 'vehicles')
            os.makedirs(content)
            with zipfile.ZipFile(os.path.join(content, 'testcar.zip'), 'w') as z:
                z.writestr('vehicles/testcar/info_base.json', json.dumps({
                    'Power': 100, 'Weight': 1200, 'Drivetrain': 'rwd',
                    'Transmission': 'CVT', 'Top Speed': 50.0,
                    '0-100 km/h': 7.3, 'Torque': 210.4,
                    'Induction Type': 'Turbo',
                }))
                z.writestr('vehicles/testcar/info_nodefault.json', json.dumps({
                    'Power': 50,
                }))
                z.writestr('vehicles/testcar/info_none.json', '{}')
                z.writestr('vehicles/testcar/BASE.JPG', b'jpg')
                z.writestr('vehicles/testcar/default.png', b'png')
                z.writestr('vehicles/testcar/none.png', b'png')
            with zipfile.ZipFile(os.path.join(content, 'bare.zip'), 'w') as z:
                z.writestr('vehicles/bare/info_only.json', json.dumps({
                    'Power': 200,
                }))

            vanilla = gen.build_vanilla_stats(content)

        base = vanilla['testcar']['base']
        self.assertEqual(round(100 * PS_TO_HP, 1), base['hp'])
        self.assertEqual(1200, base['weight'])
        self.assertEqual('RWD', base['drive'])
        self.assertEqual('cvt', base['trans'])
        self.assertEqual(180, base['top'])
        self.assertEqual(7.3, base['accel'])
        self.assertEqual(210, base['torque'])
        self.assertEqual('Turbo', base['induction'])
        self.assertEqual('/vehicles/testcar/BASE.JPG', base['preview'])

        nodefault = vanilla['testcar']['nodefault']
        self.assertEqual('/vehicles/testcar/default.png',
                         nodefault['preview'])
        self.assertIsNone(nodefault['weight'])

        none = vanilla['testcar']['none']
        self.assertEqual('/vehicles/testcar/none.png', none['preview'])
        self.assertIsNone(none['hp'])

        bare = vanilla['bare']['only']
        self.assertEqual(round(200 * PS_TO_HP, 1), bare['hp'])
        self.assertEqual('', bare['preview'])

    def test_shipped_vanilla_stats_has_etk800_and_covet(self):
        path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(
                os.path.abspath(__file__)))),
            'dashboard', 'vanilla_stats.json')
        with open(path, encoding='utf-8') as handle:
            data = json.load(handle)
        self.assertIn('etk800', data)
        self.assertIn('covet', data)
        etk = data['etk800']['844_150_A']
        self.assertEqual(149.9, etk['hp'])
        self.assertEqual(1491, etk['weight'])
        self.assertEqual('RWD', etk['drive'])
        self.assertEqual('automatic', etk['trans'])
        self.assertEqual(227, etk['top'])
        self.assertEqual(8.2, etk['accel'])
        self.assertEqual(245, etk['torque'])
        self.assertEqual('Turbo', etk['induction'])
        self.assertEqual('/vehicles/etk800/844_150_A.jpg', etk['preview'])
        covet = data['covet']['13s_M']
        self.assertEqual(65.1, covet['hp'])
        self.assertEqual('/vehicles/covet/13s_M.jpg', covet['preview'])
        for model, configs in data.items():
            for config, stats in configs.items():
                for field in META_FIELDS:
                    self.assertIn(field, stats, (model, config, field))


if __name__ == '__main__':
    unittest.main()
