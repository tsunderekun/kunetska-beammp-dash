"""Vehicle pool: stock config packs must extend the stock car, not add a mod.

A pack such as ModslabConfigPack ships only ``vehicles/<stock_model>/*.pc``
and ``info_<config>.json``.  The scanner has to merge those configs into the
curated stock entry instead of emitting a ``zip::model`` duplicate.
"""

import json
import os
import tempfile
import unittest
import zipfile
from unittest import mock

from dashboard import app as dashboard

PS_TO_HP = dashboard.PS_TO_HP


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


class VehiclePoolOverlayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.mods_dir = os.path.join(self.root, 'mods')
        self.disabled_dir = os.path.join(self.root, 'disabled')
        os.makedirs(self.mods_dir)
        os.makedirs(self.disabled_dir)
        self.vanilla_power = {'pickup': {'stock_cfg': 250.0}}
        self.vanilla_transmission = {'pickup': {'stock_cfg': 'automatic'}}
        patcher = mock.patch.multiple(
            dashboard,
            MODS_DIR=self.mods_dir,
            DISABLED_MODS_DIR=self.disabled_dir,
            _MOD_VEHICLES_CACHE={'signature': None, 'ts': 0.0, 'data': None,
                                 'vanilla_configs': {}},
            _EVENTS_CONFIG_CACHE={'signature': None, 'ts': 0.0, 'config': None,
                                  'vehicles': None},
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        for name, value in (
                ('_load_vanilla_power_ps', self.vanilla_power),
                ('_load_vanilla_transmission', self.vanilla_transmission)):
            loader = mock.patch.object(dashboard, name, return_value=value)
            loader.start()
            self.addCleanup(loader.stop)

    def write_zip(self, name, entries, directory=None):
        path = os.path.join(directory or self.mods_dir, name)
        with zipfile.ZipFile(path, 'w') as zf:
            for entry, data in entries.items():
                zf.writestr(entry, data if isinstance(data, str) else json.dumps(data))
        return path

    def build(self, cfg):
        mod_vehicles = dashboard.scan_modded_vehicles()
        lines, stats = dashboard.build_active_pool_entries(cfg, mod_vehicles)
        entries = {}
        for line in lines:
            if not line.strip() or line.lstrip().startswith('#'):
                continue
            model, name, configs = line.split('|', 2)
            entries[model] = {
                'name': name,
                'configs': [c for c in configs.split(',') if c],
            }
        return entries, stats

    def test_stock_config_pack_extends_pickup_without_mod_duplicate(self):
        self.write_zip('ModslabConfigPack.zip', {
            'vehicles/pickup/test_cfg.pc': '',
            'vehicles/pickup/info_test_cfg.json': {'Power': 300, 'Transmission': 'Manual'},
        })

        self.assertEqual([], dashboard.scan_modded_vehicles())

        entries, stats = self.build(pool_config(enabled_vanilla=['pickup']))
        self.assertIn('pickup', entries)
        self.assertEqual(['stock_cfg', 'test_cfg'], entries['pickup']['configs'])
        self.assertEqual(1, stats['active_vanilla'])
        self.assertEqual(0, stats['active_mods'])

    def test_several_packs_merge_configs_for_one_stock_model(self):
        self.write_zip('pack_a.zip', {
            'vehicles/pickup/a_cfg.pc': '',
            'vehicles/pickup/info_a_cfg.json': {'Power': 300},
        })
        self.write_zip('pack_b.zip', {
            'vehicles/pickup/b_cfg.pc': '',
        })

        self.assertEqual([], dashboard.scan_modded_vehicles())
        entries, _stats = self.build(pool_config(enabled_vanilla=['pickup']))
        self.assertEqual(['a_cfg', 'b_cfg', 'stock_cfg'], entries['pickup']['configs'])

    def test_regular_mod_vehicle_still_becomes_a_mod(self):
        self.write_zip('mymod.zip', {
            'vehicles/mymod/info.json': {
                'Name': 'My Mod Car', 'Brand': 'Mod', 'Type': 'Car'},
            'vehicles/mymod/base.pc': '',
        })

        mods = dashboard.scan_modded_vehicles()
        self.assertEqual(1, len(mods))
        mod_id = mods[0]['id']
        self.assertEqual('mymod.zip::mymod', mod_id)

        entries, stats = self.build(pool_config(enabled_mods=[mod_id]))
        self.assertIn('mymod', entries)
        self.assertEqual(['base'], entries['mymod']['configs'])
        self.assertEqual(1, stats['active_mods'])
        self.assertEqual(0, stats['active_vanilla'])

    def test_power_window_applies_to_overlay_configs(self):
        self.write_zip('pack.zip', {
            'vehicles/pickup/slow_cfg.pc': '',
            'vehicles/pickup/info_slow_cfg.json': {
                'Power': 150, 'Transmission': 'Automatic'},
            'vehicles/pickup/fast_cfg.pc': '',
            'vehicles/pickup/info_fast_cfg.json': {
                'Power': 450, 'Transmission': 'Manual'},
            'vehicles/pickup/unknown_cfg.pc': '',
        })

        configs = self.build(pool_config(
            enabled_vanilla=['pickup'], max_power_hp=200))[0]['pickup']['configs']
        # 150 PS and the unknown config stay (max-only keeps unknown power),
        # 450 PS and the stock 250 PS config are too strong.
        self.assertEqual(['slow_cfg', 'unknown_cfg'], configs)

        configs = self.build(pool_config(
            enabled_vanilla=['pickup'], min_power_hp=300))[0]['pickup']['configs']
        # Unknown power cannot satisfy a minimum.
        self.assertEqual(['fast_cfg'], configs)

        configs = self.build(pool_config(
            enabled_vanilla=['pickup'], max_power_hp=500))[0]['pickup']['configs']
        self.assertEqual(['fast_cfg', 'slow_cfg', 'stock_cfg', 'unknown_cfg'], configs)

    def test_transmission_filter_applies_to_overlay_configs(self):
        self.write_zip('pack.zip', {
            'vehicles/pickup/manual_cfg.pc': '',
            'vehicles/pickup/info_manual_cfg.json': {
                'Power': 300, 'Transmission': 'Manual'},
            'vehicles/pickup/auto_cfg.pc': '',
            'vehicles/pickup/info_auto_cfg.json': {
                'Power': 300, 'Transmission': 'Automatic'},
            'vehicles/pickup/unknown_cfg.pc': '',
        })

        configs = self.build(pool_config(
            enabled_vanilla=['pickup'], transmissions=['manual']))[0]['pickup']['configs']
        # Unknown transmission is kept: it cannot be proven excluded.
        self.assertEqual(['manual_cfg', 'unknown_cfg'], configs)

    def test_info_power_beats_config_name_heuristic(self):
        self.write_zip('pack.zip', {
            'vehicles/pickup/base_180hp.pc': '',
            'vehicles/pickup/info_base_180hp.json': {'Power': 400},
        })

        overlay = dashboard._vanilla_config_overlay()
        self.assertAlmostEqual(
            round(400 * PS_TO_HP, 1),
            overlay['pickup']['configs']['base_180hp']['power_hp'])

        configs = self.build(pool_config(
            enabled_vanilla=['pickup'], max_power_hp=300))[0]['pickup']['configs']
        # 400 PS wins over the "180hp" in the file name, so it is filtered out.
        self.assertNotIn('base_180hp', configs)
        self.assertIn('stock_cfg', configs)

    def test_info_config_from_a_later_zip_beats_a_name_heuristic(self):
        self.write_zip('pack_a.zip', {
            'vehicles/pickup/base_180hp.pc': '',
        })
        self.write_zip('pack_b.zip', {
            'vehicles/pickup/base_180hp.pc': '',
            'vehicles/pickup/info_base_180hp.json': {'Power': 400},
        })

        overlay = dashboard._vanilla_config_overlay()
        self.assertEqual(
            'info_config', overlay['pickup']['configs']['base_180hp']['power_source'])
        self.assertAlmostEqual(
            round(400 * PS_TO_HP, 1),
            overlay['pickup']['configs']['base_180hp']['power_hp'])

    def test_mod_config_overrides_the_stock_config_of_the_same_name(self):
        self.write_zip('pack.zip', {
            'vehicles/pickup/stock_cfg.pc': '',
            'vehicles/pickup/info_stock_cfg.json': {'Power': 400},
            'vehicles/pickup/ok_cfg.pc': '',
            'vehicles/pickup/info_ok_cfg.json': {'Power': 150},
        })

        configs = self.build(pool_config(
            enabled_vanilla=['pickup'], max_power_hp=300))[0]['pickup']['configs']
        # The mod .pc replaces the stock one: 400 PS, not the shipped 250 PS.
        self.assertNotIn('stock_cfg', configs)
        self.assertIn('ok_cfg', configs)

    def test_duplicate_config_appears_once(self):
        self.write_zip('pack_a.zip', {
            'vehicles/pickup/dup_cfg.pc': '',
            'vehicles/pickup/info_dup_cfg.json': {'Power': 300},
        })
        self.write_zip('pack_b.zip', {
            'vehicles/pickup/dup_cfg.pc': '',
            'vehicles/pickup/info_dup_cfg.json': {'Power': 350},
        })

        overlay = dashboard._vanilla_config_overlay()
        # The first zip (sorted by name) supplies the strongest source.
        self.assertAlmostEqual(
            round(300 * PS_TO_HP, 1),
            overlay['pickup']['configs']['dup_cfg']['power_hp'])

        configs = self.build(pool_config(enabled_vanilla=['pickup']))[0]['pickup']['configs']
        self.assertEqual(1, configs.count('dup_cfg'))
        self.assertEqual(['dup_cfg', 'stock_cfg'], configs)

    def test_disabled_pack_is_ignored(self):
        self.write_zip('pack.zip', {
            'vehicles/pickup/off_cfg.pc': '',
        }, directory=self.disabled_dir)

        entries, _stats = self.build(pool_config(enabled_vanilla=['pickup']))
        self.assertNotIn('off_cfg', entries['pickup']['configs'])
        self.assertEqual([], dashboard.scan_modded_vehicles())

    def test_overlay_cache_invalidates_when_a_zip_is_added(self):
        self.write_zip('pack_a.zip', {'vehicles/pickup/a_cfg.pc': ''})
        self.assertIn('pickup', dashboard._vanilla_config_overlay())

        self.write_zip('pack_b.zip', {'vehicles/pickup/b_cfg.pc': ''})
        overlay = dashboard._vanilla_config_overlay()
        self.assertEqual(
            ['a_cfg', 'b_cfg'], sorted(overlay['pickup']['configs']))
        self.assertEqual(
            ['pack_a.zip', 'pack_b.zip'], sorted(overlay['pickup']['zips']))

    def test_broken_info_json_keeps_the_config(self):
        self.write_zip('pack.zip', {
            'vehicles/pickup/broken_cfg.pc': '',
            'vehicles/pickup/info_broken_cfg.json': '{not json',
        })

        configs = self.build(pool_config(enabled_vanilla=['pickup']))[0]['pickup']['configs']
        self.assertIn('broken_cfg', configs)

    def vanilla_car(self, model):
        return next(car for car in dashboard.ROULETTE_VANILLA_CARS
                    if car['model'] == model)

    def test_pool_item_config_count_includes_overlay_configs(self):
        self.write_zip('pack.zip', {
            'vehicles/pickup/test_cfg.pc': '',
            'vehicles/pickup/info_test_cfg.json': {'Power': 300},
        })
        overlay = dashboard._vanilla_config_overlay()
        car = self.vanilla_car('pickup')

        item = dashboard._vanilla_pool_item(
            car, self.vanilla_power, self.vanilla_transmission, overlay, True)
        self.assertEqual(2, item['config_count'])
        self.assertTrue(item['enabled'])

        plain = dashboard._vanilla_pool_item(
            car, self.vanilla_power, self.vanilla_transmission, {}, False)
        self.assertEqual(1, plain['config_count'])

    def test_pool_item_power_range_includes_overlay_configs(self):
        self.write_zip('pack.zip', {
            'vehicles/pickup/stock_cfg.pc': '',
            'vehicles/pickup/info_stock_cfg.json': {'Power': 400},
            'vehicles/pickup/low_cfg.pc': '',
            'vehicles/pickup/info_low_cfg.json': {'Power': 100},
        })
        overlay = dashboard._vanilla_config_overlay()

        item = dashboard._vanilla_pool_item(
            self.vanilla_car('pickup'), self.vanilla_power,
            self.vanilla_transmission, overlay, False)
        self.assertEqual(2, item['config_count'])
        # The mod stock_cfg replaces the shipped 250 PS value.
        self.assertEqual(round(dashboard._ps_to_hp(400)), item['power_hp'])
        self.assertEqual(round(dashboard._ps_to_hp(100)), item['power_min_hp'])
        self.assertTrue(item['has_power_data'])
        self.assertFalse(item['enabled'])

    def test_pool_item_overlay_only_data_is_not_missing(self):
        self.write_zip('pack.zip', {
            'vehicles/pickup/test_cfg.pc': '',
            'vehicles/pickup/info_test_cfg.json': {
                'Power': 300, 'Transmission': 'Manual'},
        })
        overlay = dashboard._vanilla_config_overlay()
        car = self.vanilla_car('pickup')

        item = dashboard._vanilla_pool_item(car, {}, {}, overlay, True)
        self.assertTrue(item['has_power_data'])
        self.assertTrue(item['has_transmission_data'])
        self.assertEqual(1, item['config_count'])

        plain = dashboard._vanilla_pool_item(car, {}, {}, {}, True)
        self.assertFalse(plain['has_power_data'])
        self.assertFalse(plain['has_transmission_data'])
        self.assertEqual(0, plain['config_count'])


class StockCatalogTests(unittest.TestCase):
    def test_starlander_and_new_stock_maps_are_listed(self):
        self.assertIn('starlander', dashboard.ROULETTE_VANILLA_MODELS)
        paths = {m['path'] for m in dashboard.STOCK_MAPS}
        for path in ('/levels/snowy_mountain/info.json',
                     '/levels/Cliff/info.json',
                     '/levels/glow_city/info.json'):
            self.assertIn(path, paths)
        for key in ('snowy_mountain', 'cliff', 'glow_city'):
            self.assertTrue(os.path.isfile(dashboard._stock_map_preview_path(key)))

    def test_saved_config_picks_up_starlander_before_catalog_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'pool_config.json')
            with open(path, 'w', encoding='utf-8') as f:
                json.dump({'enabled_vanilla': ['pickup'], 'enabled_mods': []}, f)
            with mock.patch.object(dashboard, 'EVENTS_POOL_CFG_PATH', path):
                cfg, _ = dashboard._build_events_pool_config([])
            self.assertIn('starlander', cfg['enabled_vanilla'])
            self.assertIn('pickup', cfg['enabled_vanilla'])
            self.assertEqual(dashboard.EVENTS_VANILLA_CATALOG_VERSION,
                             cfg['vanilla_catalog_version'])

    def test_saved_config_keeps_disabled_starlander_after_catalog_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'pool_config.json')
            with open(path, 'w', encoding='utf-8') as f:
                json.dump({
                    'enabled_vanilla': ['pickup'],
                    'enabled_mods': [],
                    'vanilla_catalog_version': dashboard.EVENTS_VANILLA_CATALOG_VERSION,
                }, f)
            with mock.patch.object(dashboard, 'EVENTS_POOL_CFG_PATH', path):
                cfg, _ = dashboard._build_events_pool_config([])
            self.assertNotIn('starlander', cfg['enabled_vanilla'])
            self.assertIn('pickup', cfg['enabled_vanilla'])


if __name__ == '__main__':
    unittest.main()
