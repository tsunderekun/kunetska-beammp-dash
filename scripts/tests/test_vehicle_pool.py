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

from scripts.tests.dashboard_fixture import app as dashboard
from dashboard import events_api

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
        self.vanilla_stats = {}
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
                zf.writestr(entry, data if isinstance(data, str) else json.dumps(data))
        return path

    def build(self, cfg):
        mod_vehicles = dashboard.scan_modded_vehicles()
        lines, stats = dashboard.build_active_pool_entries(cfg, mod_vehicles)
        entries = {}
        for line in lines:
            if not line.strip() or line.lstrip().startswith('#'):
                continue
            parts = line.split('|')
            self.assertEqual(12, len(parts), line)
            model, name, configs = parts[0], parts[1], parts[2]
            entries[model] = {
                'name': name,
                'configs': [c for c in configs.split(',') if c],
                'meta': parts[3:],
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

    def test_config_pack_for_modded_model_without_source_mod_is_ignored(self):
        self.write_zip('KunetskaWinterMods.zip', {
            'ke_config_pack.json': {
                'schema': 1, 'kind': 'ke_config_pack', 'target': 'mods'},
            'vehicles/orphan/info.json': {
                'Name': 'Orphan Car', 'Brand': 'Mod', 'Type': 'Car'},
            'vehicles/orphan/ke_winter_base.pc': '',
            'vehicles/orphan/info_ke_winter_base.json': {'Power': 300},
            'vehicles/common/tyre_part.pc': '',
        })

        self.assertEqual([], dashboard.scan_modded_vehicles())

    def test_config_pack_merges_into_existing_modded_model(self):
        # The pack sorts before the source mod by archive name, so the merge
        # must happen after every zip has been read.
        self.write_zip('KunetskaWinterMods.zip', {
            'ke_config_pack.json': (
                '{"schema": 1, "kind": "ke_config_pack", '
                '"target": "mods",}'),
            'vehicles/MyMod/ke_winter_base.pc': '',
            'vehicles/MyMod/info_ke_winter_base.json': {
                'Power': 300, 'Transmission': 'Manual'},
            'vehicles/common/tyre_part.pc': '',
        })
        self.write_zip('mymod.zip', {
            'vehicles/mymod/info.json': {
                'Name': 'My Mod Car', 'Brand': 'Mod', 'Type': 'Car'},
            'vehicles/mymod/base.pc': '',
            'vehicles/mymod/info_base.json': {
                'Power': 200, 'Transmission': 'Automatic'},
        })

        mods = dashboard.scan_modded_vehicles()
        self.assertEqual(1, len(mods))
        mod = mods[0]
        mod_id = mod['id']
        self.assertEqual('mymod.zip::mymod', mod_id)
        self.assertEqual(['base', 'ke_winter_base'], mod['configs'])
        self.assertEqual(2, mod['config_count'])
        self.assertAlmostEqual(
            round(300 * PS_TO_HP, 1), mod['config_power']['ke_winter_base'])
        self.assertEqual(
            'manual', mod['config_transmission']['ke_winter_base'])
        self.assertEqual('info_config', mod['power_source'])
        self.assertEqual(round(300 * PS_TO_HP, 1), mod['power_hp'])
        self.assertEqual(round(200 * PS_TO_HP, 1), mod['power_min_hp'])
        self.assertEqual(round(300 * PS_TO_HP, 1), mod['power_max_hp'])

        entries, stats = self.build(pool_config(enabled_mods=[mod_id]))
        self.assertEqual(['base', 'ke_winter_base'], entries['mymod']['configs'])
        self.assertEqual(1, stats['active_mods'])

    def test_config_pack_merges_into_every_mod_with_same_model(self):
        self.write_zip('KunetskaWinterMod_sharedcar.zip', {
            'ke_config_pack.json': {
                'schema': 1, 'kind': 'ke_config_pack', 'target': 'mods'},
            'vehicles/sharedcar/ke_winter_cfg.pc': '',
            'vehicles/sharedcar/info_ke_winter_cfg.json': {'Power': 300},
        })
        self.write_zip('dupe_a.zip', {
            'vehicles/sharedcar/info.json': {
                'Name': 'Shared Car A', 'Brand': 'Mod', 'Type': 'Car'},
            'vehicles/sharedcar/base.pc': '',
        })
        self.write_zip('dupe_b.zip', {
            'vehicles/sharedcar/info.json': {
                'Name': 'Shared Car B', 'Brand': 'Mod', 'Type': 'Car'},
            'vehicles/sharedcar/alt.pc': '',
        })

        mods = dashboard.scan_modded_vehicles()
        self.assertEqual(2, len(mods))
        by_id = {mod['id']: mod for mod in mods}
        self.assertEqual(
            {'dupe_a.zip::sharedcar', 'dupe_b.zip::sharedcar'}, set(by_id))
        for mod_id, base_cfg in (
                ('dupe_a.zip::sharedcar', 'base'),
                ('dupe_b.zip::sharedcar', 'alt')):
            mod = by_id[mod_id]
            self.assertEqual(
                sorted([base_cfg, 'ke_winter_cfg']), mod['configs'])
            self.assertEqual(2, mod['config_count'])
            self.assertEqual(1, mod['configs'].count('ke_winter_cfg'))
            self.assertAlmostEqual(
                round(300 * PS_TO_HP, 1),
                mod['config_power']['ke_winter_cfg'])
            self.assertEqual('info_config', mod['power_source'])
            self.assertAlmostEqual(
                round(300 * PS_TO_HP, 1), mod['power_hp'])

        _entries, stats = self.build(pool_config(
            enabled_mods=['dupe_a.zip::sharedcar', 'dupe_b.zip::sharedcar']))
        self.assertEqual(2, stats['active_mods'])

    def test_stock_config_pack_marker_still_merges_into_overlay(self):
        self.write_zip('KunetskaWinterStock.zip', {
            'ke_config_pack.json': {
                'schema': 1, 'kind': 'ke_config_pack', 'target': 'stock'},
            'vehicles/pickup/ke_winter_stock_cfg.pc': '',
            'vehicles/pickup/info_ke_winter_stock_cfg.json': {
                'Power': 280, 'Transmission': 'Manual'},
            'vehicles/common/tyre_part.pc': '',
        })

        self.assertEqual([], dashboard.scan_modded_vehicles())
        overlay = dashboard._vanilla_config_overlay()
        self.assertIn('ke_winter_stock_cfg', overlay['pickup']['configs'])
        entries, stats = self.build(pool_config(enabled_vanilla=['pickup']))
        self.assertIn('ke_winter_stock_cfg', entries['pickup']['configs'])
        self.assertEqual(0, stats['active_mods'])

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


class WinterTiresSettingsTests(unittest.TestCase):
    def test_winter_tires_follows_current_map(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = os.path.join(tmp, 'settings.txt')
            with mock.patch.object(dashboard, 'EVENTS_SETTINGS_PATH', settings):
                for map_path, expected in (
                        ('/levels/snowy_mountain/info.json', 'winter_tires=1'),
                        ('/levels/utah/info.json', 'winter_tires=0'),
                        ('', 'winter_tires=0')):
                    with mock.patch.object(
                            dashboard, 'get_server_config',
                            return_value={'Map': map_path}):
                        dashboard.write_events_settings_file({'language': 'en'})
                    with open(settings, encoding='utf-8') as handle:
                        lines = handle.read().splitlines()
                    self.assertIn(expected, lines)
                    self.assertIn('language=en', lines)

    def test_map_set_refreshes_winter_tires_without_pool_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = os.path.join(tmp, 'settings.txt')
            with open(settings, 'w', encoding='utf-8') as handle:
                handle.write('language=en\nwinter_tires=0\n')
            pool = os.path.join(tmp, 'pool_config.json')  # not created yet
            cmd_path = os.path.join(tmp, 'cmd.txt')
            mods = os.path.join(tmp, 'Server')
            os.makedirs(os.path.join(mods, 'KunetskaEvents'))
            state = {'Map': '/levels/utah/info.json'}

            def fake_get_config():
                return dict(state)

            def fake_set_toml(_path, key, value):
                state[key] = value
                return True

            app = dashboard.app
            app.config['TESTING'] = True
            with mock.patch.object(dashboard, 'SERVER_MODS_DIR', mods), \
                 mock.patch.object(dashboard, 'EVENTS_CMD_PATH', cmd_path), \
                 mock.patch.object(dashboard, 'EVENTS_SETTINGS_PATH', settings), \
                 mock.patch.object(dashboard, 'EVENTS_POOL_CFG_PATH', pool), \
                 mock.patch.object(dashboard, 'get_server_config',
                                   side_effect=fake_get_config), \
                 mock.patch.object(dashboard, '_known_enabled_map_paths',
                                   return_value={'/levels/snowy_mountain/info.json'}), \
                 mock.patch.object(dashboard, '_begin_interactive_restart',
                                   return_value=(None, None)), \
                 mock.patch.object(dashboard, 'set_toml_key',
                                   side_effect=fake_set_toml), \
                 mock.patch.object(dashboard, 'local_user_exists',
                                   return_value=False), \
                 mock.patch.object(dashboard, 'user_role',
                                   side_effect=lambda user: user):
                client = app.test_client()
                with client.session_transaction() as session:
                    session['user'] = 'admin'
                response = client.post(
                    '/api/maps/set',
                    json={'map': '/levels/snowy_mountain/info.json'})
            self.assertEqual(200, response.status_code, response.get_json())
            with open(settings, encoding='utf-8') as handle:
                lines = handle.read().splitlines()
            self.assertIn('winter_tires=1', lines)
            self.assertIn('language=en', lines)
            # The old map is still loaded, so no SET_WINTER_TIRES is queued;
            # the mod reads settings.txt on restart / next race prep.  Other
            # map-change commands such as CLEAR_FINISH may still be written.
            cmds = []
            if os.path.exists(cmd_path):
                with open(cmd_path, encoding='utf-8') as handle:
                    cmds = handle.read().splitlines()
            self.assertFalse(
                any(cmd.startswith('SET_WINTER_TIRES') for cmd in cmds))


if __name__ == '__main__':
    unittest.main()
