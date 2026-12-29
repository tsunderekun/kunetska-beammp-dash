"""Derive mod config power/stats from .pc parts + jbeam engine curves.

Mods such as daciapack (M0 Platform) ship info_<config>.json without Power
and Gazelle Next NN ships no info files at all.  The scanner estimates peak
power from the engine torque curve, fills missing transmission/drivetrain/
torque/induction fields, and marks such power as ``jbeam_config`` so the UI
shows it as an estimate.  The pool power filters must use those values.
"""

import json
import math
import os
import tempfile
import unittest
import zipfile
from unittest import mock

from scripts.tests.dashboard_fixture import app as dashboard
from dashboard import events_api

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


def curve_hp(torque_nm, rpm):
    kw = torque_nm * rpm * 2.0 * math.pi / 60000.0
    return dashboard._ps_to_hp(kw * 1.35962)


def parse_pool_line(test, line):
    parts = line.split('|')
    test.assertEqual(12, len(parts), line)
    configs = [c for c in parts[2].split(',') if c]
    meta = {}
    for field, raw in zip(META_FIELDS, parts[3:]):
        cells = raw.split(',') if configs else []
        if configs:
            test.assertEqual(len(configs), len(cells), (field, line))
        meta[field] = cells
    return {'model': parts[0], 'name': parts[1], 'configs': configs,
            'meta': meta}


JBEAM_ENGINE = """
{
// engine 1: naturally aspirated, 100 Nm at 6000 rpm
"test_engine_base": {
    "information": {"authors": "test", "name": "1.0L Base Engine",},
    "mainEngine": {
        "torque": [
            ["rpm", "torque"],
            [0, 0],
            [2000, 70],
            [6000, 100], // peak
            [7000, 80],
        ],
        "idleRPM": 800,
    },
},
// engine 2: turbo, 300 Nm at 6000 rpm
"test_engine_high": {
    "information": {"name": "2.0L Turbo Engine"},
    "powertrain": [["type", "name"], ["combustionEngine", "mainEngine"]],
    "mainEngine": {
        "torque": [[0, 0], [3000, 250], [6000, 300], [7000, 240]],
    },
},
"test_turbo": {
    "information": {"name": "Stock Turbocharger"},
    "turbocharger": {"wastegateStart": 20, "pressurePSI": [[0, -3], [90000, 20]]},
},
"test_engine_ecu_i4_1.5_diesel_90": {
    "information": {"name": "dCi 90 ECU"},
    "mainEngine": {"revLimiterRPM": 4500},
},
"test_engine_ecu_i3_0.9_90_stage1": {
    "information": {"name": "Stage 1 ECU"},
    "mainEngine": {"revLimiterRPM": 6500},
},
}

// second root object is tolerated by BeamNG
{
"test_engine_ecu_i4_2.0t_400": {
    "information": {"name": "Formula One ECU"},
    "turbocharger": {"wastegateStart": 35},
},
}
"""


class ModStatsDerivationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.mods_dir = os.path.join(self.tmp.name, 'mods')
        self.disabled_dir = os.path.join(self.tmp.name, 'disabled')
        os.makedirs(self.mods_dir)
        os.makedirs(self.disabled_dir)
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
        events_api._JB_DERIVED_CACHE.clear()
        self.addCleanup(events_api._JB_DERIVED_CACHE.clear)
        for name, value in (
                ('_load_vanilla_power_ps', {}),
                ('_load_vanilla_transmission', {}),
                ('_load_vanilla_stats', {})):
            loader = mock.patch.object(dashboard, name, return_value=value)
            loader.start()
            self.addCleanup(loader.stop)

    def write_zip(self, name, entries):
        path = os.path.join(self.mods_dir, name)
        with zipfile.ZipFile(path, 'w') as zf:
            for entry, data in entries.items():
                if isinstance(data, (bytes, str)):
                    payload = data
                else:
                    payload = json.dumps(data)
                zf.writestr(entry, payload)
        return path

    def build_lines(self, cfg):
        mods = dashboard.scan_modded_vehicles()
        lines, stats = dashboard.build_active_pool_entries(cfg, mods)
        parsed = {}
        for line in lines:
            if line.strip() and not line.lstrip().startswith('#'):
                item = parse_pool_line(self, line)
                parsed[item['model']] = item
        return mods, parsed, stats

    def test_jbeam_parser_handles_comments_curves_turbo_and_ecu(self):
        strip = events_api._jbeam_strip_comments(JBEAM_ENGINE)
        blocks = dict(events_api._jbeam_part_blocks(strip))
        self.assertIn('test_engine_base', blocks)
        self.assertIn('test_engine_high', blocks)
        self.assertIn('test_engine_ecu_i4_2.0t_400', blocks)
        engines, turbo, ecu = events_api._jbeam_engine_index(
            mock.Mock(read=lambda n: JBEAM_ENGINE.encode('utf-8')),
            ['engine.jbeam'])
        self.assertAlmostEqual(curve_hp(100, 6000), engines['test_engine_base']['hp'])
        self.assertEqual(100, engines['test_engine_base']['torque'])
        self.assertEqual(300, engines['test_engine_high']['torque'])
        self.assertIn('test_turbo', turbo)
        # Named rating and key suffix rating are both recognized; stage1 and
        # the speed-limiter style names are not mistaken for power.
        self.assertEqual(dashboard._ps_to_hp(90),
                         ecu['test_engine_ecu_i4_1.5_diesel_90'])
        self.assertEqual(dashboard._ps_to_hp(400),
                         ecu['test_engine_ecu_i4_2.0t_400'])
        self.assertNotIn('test_engine_ecu_i3_0.9_90_stage1', ecu)
        self.assertEqual(
            (None, None),
            (events_api._jbeam_ecu_power_ps(
                'x_ecu_electric_speedlimit_160',
                '"information": {"name": "160 km/h Speed Limiter"}'), None))

    def test_mod_without_info_derives_power_stats_and_filters(self):
        # M0 Platform-like mod: info files exist but carry no Power.
        self.write_zip('dacia_like.zip', {
            'vehicles/sandero/info.json': {
                'Name': 'M0 Platform', 'Type': 'Car', 'Brand': 'Dacia'},
            'vehicles/sandero/jbeam/engine.jbeam': JBEAM_ENGINE,
            'vehicles/sandero/base.pc': {
                'parts': {
                    'sandero_engine': 'test_engine_base',
                    'sandero_transmission': 'sandero_transmission_5M',
                    'sandero_transfer_case': 'sandero_transfer_case_FWD',
                }},
            'vehicles/sandero/diesel90.pc': {
                'parts': {
                    'sandero_engine': 'test_engine_base',
                    'sandero_engine_ecu': 'test_engine_ecu_i4_1.5_diesel_90',
                    'sandero_transmission': 'sandero_transmission_5M',
                    'sandero_transfer_case': 'sandero_transfer_case_FWD',
                }},
            'vehicles/sandero/stage1.pc': {
                'parts': {
                    'sandero_engine': 'test_engine_base',
                    'sandero_engine_ecu': 'test_engine_ecu_i3_0.9_90_stage1',
                    'sandero_transmission': 'sandero_transmission_5A',
                    'sandero_transfer_case': 'sandero_transfer_case_FWD',
                }},
            'vehicles/sandero/fast.pc': {
                'parts': {
                    'sandero_engine': 'test_engine_high',
                    'sandero_turbo': 'test_turbo',
                    'sandero_engine_ecu': 'test_engine_ecu_i4_2.0t_400',
                    'sandero_transmission': 'sandero_transmission_5M',
                    'sandero_transfer_case': 'sandero_transfer_case_RWD',
                }},
            'vehicles/sandero/info_base.json': {
                'Transmission': 'Manual', 'Drivetrain': 'FWD'},
            'vehicles/sandero/info_stage1.json': {
                'Transmission': 'Easy-R', 'Drivetrain': 'FWD'},
        })
        mods = dashboard.scan_modded_vehicles()
        self.assertEqual(1, len(mods))
        mod = mods[0]
        self.assertEqual('passenger', mod['vehicle_class'])
        self.assertEqual('jbeam_config', mod['power_source'])
        base_hp = curve_hp(100, 6000)
        high_hp = curve_hp(300, 6000)
        self.assertEqual(round(base_hp, 1), mod['config_power']['base'])
        self.assertEqual(dashboard._ps_to_hp(90),
                         mod['config_power']['diesel90'])
        self.assertEqual(round(base_hp, 1), mod['config_power']['stage1'])
        # 400 PS ECU rating beats the 300 Nm turbo curve (~253 hp).
        self.assertEqual(dashboard._ps_to_hp(400),
                         mod['config_power']['fast'])
        self.assertEqual(min(mod['config_power'].values()), mod['power_min_hp'])
        self.assertEqual(max(mod['config_power'].values()), mod['power_max_hp'])
        stats_base = mod['config_stats']['base']
        self.assertEqual('manual', stats_base['trans'])
        self.assertEqual('FWD', stats_base['drive'])
        self.assertEqual('NA', stats_base['induction'])
        self.assertEqual(100, stats_base['torque'])
        self.assertEqual('automatic', mod['config_stats']['stage1']['trans'])
        self.assertEqual('Turbo', mod['config_stats']['fast']['induction'])
        self.assertEqual('RWD', mod['config_stats']['fast']['drive'])
        self.assertEqual(300, mod['config_stats']['fast']['torque'])

        # No power filter: every config is present with hp metadata aligned.
        _mods, entries, _stats = self.build_lines(pool_config(
            enabled_mods=[mod['id']]))
        item = entries['sandero']
        self.assertEqual(['base', 'diesel90', 'fast', 'stage1'],
                         item['configs'])
        expected_hp = [str(mod['config_power'][cfg])
                       for cfg in item['configs']]
        self.assertEqual(expected_hp, item['meta']['hp'])

        # max 100 hp: the high-power config is dropped, low-power stay.
        _mods, entries, stats = self.build_lines(pool_config(
            enabled_mods=[mod['id']], max_power_hp=100))
        item = entries['sandero']
        self.assertEqual(['base', 'diesel90', 'stage1'], item['configs'])
        self.assertEqual(1, stats['filtered_configs'])
        self.assertEqual(0, stats['unknown_power_configs'])
        self.assertEqual(
            [str(mod['config_power'][cfg]) for cfg in item['configs']],
            item['meta']['hp'])

        # min 100 hp: low-power configs are dropped, high-power stays.
        _mods, entries, stats = self.build_lines(pool_config(
            enabled_mods=[mod['id']], min_power_hp=100))
        item = entries['sandero']
        self.assertEqual(['fast'], item['configs'])
        self.assertEqual([str(mod['config_power']['fast'])],
                         item['meta']['hp'])
        self.assertEqual(3, stats['filtered_configs'])
        self.assertEqual(0, stats['unknown_power_skipped'])

    def test_gazelle_without_info_files_gets_power_and_van_class(self):
        self.write_zip('GazelleNextNN_test.zip', {
            'vehicles/1GazNexKV/gaznext.jbeam': '{"GazNexKV_body": {}}',
            'vehicles/1GazNexKV/jbeam/diesel.jbeam': """
{
"GazNexKV_engine_g51a": {
    "information": {"name": "G51A Diesel"},
    "mainEngine": {"torque": [[0, 0], [2000, 200], [4000, 180]]},
},
"GazNexKV_intake_diesel": {
    "turbocharger": {"wastegateStart": 15},
},
}
""",
            'vehicles/1GazNexKV/jbeam/petrol.jbeam': """
{
"GazNexKV_engine_petrol": {
    "mainEngine": {"torque": [[0, 0], [3000, 300], [5500, 400]]},
},
}
""",
            'vehicles/1GazNexKV/diesel.pc': {
                'parts': {
                    'GazNexKV_engine': 'GazNexKV_engine_g51a',
                    'GazNexKV_intake': 'GazNexKV_intake_diesel',
                    'GazNexKV_transmission': 'GazNexKV_transmission_5M',
                    'GazNexKV_transfer_case': 'GazNexKV_transfer_case_RWD',
                }},
            'vehicles/1GazNexKV/petrol.pc': {
                'parts': {
                    'GazNexKV_engine': 'GazNexKV_engine_petrol',
                    'GazNexKV_transmission': 'GazNexKV_transmission_5M',
                    'GazNexKV_transfer_case': 'GazNexKV_transfer_case_RWD',
                }},
            'vehicles/1GazNexKV/default.jpg': b'jpg',
        })
        mods = dashboard.scan_modded_vehicles()
        self.assertEqual(1, len(mods))
        mod = mods[0]
        self.assertEqual('1GazNexKV', mod['model'])
        self.assertEqual('pickup_van', mod['vehicle_class'])
        self.assertEqual('GAZelle Next NN', mod['name'])
        self.assertEqual('jbeam_config', mod['power_source'])
        self.assertEqual(round(curve_hp(180, 4000), 1),
                         mod['config_power']['diesel'])
        self.assertEqual(round(curve_hp(400, 5500), 1),
                         mod['config_power']['petrol'])
        self.assertEqual(round(curve_hp(180, 4000), 1),
                         mod['power_min_hp'])
        self.assertEqual(round(curve_hp(400, 5500), 1),
                         mod['power_max_hp'])
        self.assertEqual('Turbo', mod['config_stats']['diesel']['induction'])
        self.assertEqual('NA', mod['config_stats']['petrol']['induction'])
        self.assertEqual('manual', mod['config_transmission']['diesel'])
        self.assertEqual('RWD', mod['config_stats']['diesel']['drive'])

        # Van class filter keeps the Gazelle, a low max limit drops it fully.
        _mods, entries, stats = self.build_lines(pool_config(
            enabled_mods=[mod['id']], max_power_hp=100))
        self.assertNotIn('1GazNexKV', entries)
        self.assertEqual(1, stats['skipped_vehicles_power'])
        _mods, entries, _stats = self.build_lines(pool_config(
            enabled_mods=[mod['id']], vehicle_classes=['passenger']))
        self.assertNotIn('1GazNexKV', entries)
        _mods, entries, _stats = self.build_lines(pool_config(
            enabled_mods=[mod['id']], vehicle_classes=['pickup_van']))
        self.assertIn('1GazNexKV', entries)

    def test_exact_info_power_is_never_replaced_by_jbeam_estimate(self):
        self.write_zip('mixed.zip', {
            'vehicles/mymod/info.json': {'Name': 'My Mod', 'Type': 'Car'},
            'vehicles/mymod/jbeam/engine.jbeam': JBEAM_ENGINE,
            'vehicles/mymod/base.pc': {
                'parts': {'mymod_engine': 'test_engine_high'}},
            'vehicles/mymod/other.pc': {
                'parts': {'mymod_engine': 'test_engine_base'}},
            'vehicles/mymod/info_base.json': {'Power': 123},
        })
        mods = dashboard.scan_modded_vehicles()
        self.assertEqual(1, len(mods))
        mod = mods[0]
        self.assertEqual(dashboard._ps_to_hp(123), mod['config_power']['base'])
        self.assertEqual(round(curve_hp(100, 6000), 1),
                         mod['config_power']['other'])
        # Mixed exact + estimated data is marked as an estimate overall.
        self.assertEqual('jbeam_config', mod['power_source'])

    def test_all_exact_info_power_keeps_info_config_source(self):
        self.write_zip('exact.zip', {
            'vehicles/mymod/info.json': {'Name': 'My Mod', 'Type': 'Car'},
            'vehicles/mymod/jbeam/engine.jbeam': JBEAM_ENGINE,
            'vehicles/mymod/base.pc': {
                'parts': {'mymod_engine': 'test_engine_base'}},
            'vehicles/mymod/info_base.json': {'Power': 123},
        })
        mods = dashboard.scan_modded_vehicles()
        self.assertEqual('info_config', mods[0]['power_source'])
        self.assertEqual(dashboard._ps_to_hp(123),
                         mods[0]['config_power']['base'])

    def test_gazelle_classify_and_ecu_suffix_edge_cases(self):
        self.assertEqual(
            'pickup_van',
            dashboard.classify_mod_vehicle('1GazNexKV', '', 'GAZelle Next NN'))
        self.assertEqual(
            'pickup_van',
            dashboard.classify_mod_vehicle('x', '', 'ГАЗель Next'))
        self.assertEqual(
            'passenger',
            dashboard.classify_mod_vehicle('sandero', 'Car', 'M0 Platform'))


if __name__ == '__main__':
    unittest.main()
