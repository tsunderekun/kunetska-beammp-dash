"""Solo mission server lifecycle: start, arrive, doors, damage and scoring.

Loads the real main.lua through lupa with a mock BeamMP API and verifies the
mission pipeline: tariff selection, point generation, door sequencing, damage
thresholds and the zero-score abandonment path.
"""
import os
import shutil
import tempfile
import unittest
from pathlib import Path

try:
    import lupa
    LuaRuntime = lupa.LuaRuntime
except Exception:  # pragma: no cover
    LuaRuntime = None

ROOT = Path(__file__).resolve().parents[2]
SERVER_PLUGIN = ROOT / 'plugins' / 'server' / 'KunetskaEvents' / 'main.lua'
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'mission_server_harness.lua'

REQUIRED_PASSES = (
    'taxi_start_requests_pickup_point',
    'mission_point_rejects_bad_coords',
    'taxi_collects_three_points_and_sends_offers',
    'taxi_accepts_offer_and_starts',
    'taxi_start_sends_mission_event',
    'taxi_start_comfort_tariff_for_150hp',
    'taxi_duplicate_start_rejected',
    'delivery_start_requests_pickup_point',
    'delivery_offers_three_points',
    'delivery_start_cargo_tariff',
    'arrive_at_pickup_starts_loading',
    'door_close_requests_dropoff_point',
    'door_close_after_delay_generates_dropoff',
    'arrive_at_dropoff_starts_unloading',
    'door_close_at_dropoff_completes_mission',
    'completed_taxi_pays_full_comfort_score',
    'new_mission_after_completion',
    'large_damage_abandons_taxi',
    'taxi_passenger_class_starts',
    'cancel_before_accept_no_failure_stats',
    'taxi_wrong_class_rejected',
    'delivery_pickup_class_starts',
    'delivery_wrong_class_rejected',
    'mission_config_classes_overrides_and_timeouts',
    'offer_timeout_abandons_without_stats',
    'active_mission_timeout_finishes_zero_score',
    'mission_point_rejects_pickup_out_of_range',
    'mission_point_accepts_valid_pickup_within_radius',
    'mission_arrive_rejects_far_or_bad_coords',
    'mission_arrive_uses_2d_and_accepts',
    'door_close_without_open_ignored',
    'door_repeat_open_does_not_extend',
    'door_close_after_open_requests_dropoff',
    'mission_point_rejects_dropoff_far_from_pickup',
    'mission_point_rejects_dropoff_far_from_player',
    'mission_point_dropoff_validates_radius_and_utf8_label',
    'mission_arrive_at_dropoff_starts_unloading_2d',
    'door_close_early_prompts_wait_loading',
    'door_close_far_from_target_ignored',
    'door_close_at_dropoff_after_checks_completes',
    'mission_started_at_resets_on_accept',
    'mission_tariff_hp_boundaries',
    'mission_start_rejects_hp_out_of_range',
    'mission_start_requires_server_position',
    'mission_damage_ignored_outside_active_stage',
    'mission_damage_taxi_clamp_and_50_51_threshold',
    'mission_damage_delivery_never_abandons',
    'mission_damage_delivery_reduces_pay_only',
    'mission_damage_4_reduces_star',
    'mission_damage_harsh_star_and_cooldown',
    'mission_damage_harsh_large_not_double_penalized',
    'mission_double_abandon_counts_once',
    'mission_finish_send_error_no_double_stats',
    'mission_stats_persist_and_load_on_init',
    'profile_prefers_active_mission_tariff',
    'disconnect_clears_active_mission_keeps_stats',
    'missions_enabled_setting_does_not_block_start',
    'missions_module_flag_blocks_start',
    'missions_module_flag_blocks_all_handlers',
    'missions_module_flag_blocks_tick',
)


def _lua_runtime():
    import importlib
    for name in ('lua53', 'lua54'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class MissionServerLuaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _lua_runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')
        cls.temp = tempfile.TemporaryDirectory()
        base = Path(cls.temp.name)
        server = base / 'Resources' / 'Server' / 'KunetskaEvents'
        server.mkdir(parents=True)
        runtime_dir = server / 'runtime'
        runtime_dir.mkdir()
        (runtime_dir / 'vehicle_classes.txt').write_text(
            'covet|passenger\npickup|pickup_van\n', encoding='utf-8')
        shutil.copy2(SERVER_PLUGIN, server / 'main.lua')
        (server / 'admins.txt').write_text('', encoding='utf-8')
        (server / 'active_pool.txt').write_text(
            'covet|Ibishu Covet|race\n', encoding='utf-8')
        (server / 'settings.txt').write_text(
            'language=en\nrace_format=sprint\npowerup_mode=off\n', encoding='utf-8')
        previous = os.getcwd()
        try:
            os.chdir(base)
            runtime.execute(HARNESS.read_text(encoding='utf-8'))
            cls.text = str(runtime.globals().results_text)
            cls.failures = int(runtime.globals().results_fail)
        finally:
            os.chdir(previous)

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, 'temp'):
            cls.temp.cleanup()

    def test_required_passes(self):
        for name in REQUIRED_PASSES:
            with self.subTest(name=name):
                self.assertIn('PASS ' + name, self.text)

    def test_harness_has_no_failures(self):
        self.assertEqual(0, self.failures, self.text)


if __name__ == '__main__':
    unittest.main()
