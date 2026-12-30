import importlib
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'mission_client_harness.lua'


def _runtime():
    for name in ('lua54', 'lua53'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


EXPECTED = [
    'PASS offers_emitted',
    'PASS start_activates_and_sets_gps',
    'PASS loaded_dropoff_and_taxi_dummy',
    'PASS loaded_delivery_no_dummy',
    'PASS prompt_wait_loading_stages_and_dummy_clear',
    'PASS end_resets_dummy',
    'PASS abandoned_resets_dummy',
    'PASS profile_parses_avg_stars_and_streak',
    'PASS request_point_pickup_three_calls',
    'PASS request_point_dropoff_one_call',
    'PASS poi_name_substituted_and_pipe_cleaned',
    'PASS poi_name_used_in_sent_point',
    'PASS route_request_contributes_three_routes',
    'PASS offers_market_fields_parsed',
    'PASS offers_empty_clears_cards',
    'PASS start_extended_fields_and_timers',
    'PASS mission_start_hp_from_core_vehicles',
    'PASS mission_start_hp_fallback_150',
    'PASS mission_start_model_sanitized',
    'PASS arrival_sent_once_then_retried_after_2_5s',
    'PASS arrival_requires_stopped_car',
    'PASS doors_open_then_close_once',
    'PASS door_targets_expected_parts_only',
    'PASS door_close_retried_on_wait_loading',
    'PASS harsh_sends_flag_and_rate_limit',
    'PASS harsh_ignores_hitch_and_teleport',
    'PASS damage_section_delta_reported',
    'PASS damage_deformation_fallback',
    'PASS damage_not_sent_outside_stages',
    'PASS sub_one_percent_deltas_dropped',
    'PASS exact_one_percent_damage_sent',
    'PASS damage_boundary_normalized_to_one',
    'PASS mission_flushes_pending_damage_before_unloading_close',
    'PASS delivery_harsh_not_sent',
    'PASS marker_mission_ring_created',
    'PASS marker_mission_moves_on_target_change',
    'PASS marker_delivery_blue_color',
    'PASS marker_toggle_off_fallback_and_back',
    'PASS marker_mission_cleared_on_end',
    'PASS hud_ready_replays_active_and_offers',
    'PASS modules_missions_off_resets_mission_and_offers',
    'PASS modules_missions_off_blocks_bridges',
    'PASS modules_missions_off_ignores_server_events',
    'PASS modules_missions_off_stops_tick',
    'PASS modules_missions_on_restores_flag_and_bridge',
    'PASS on_stop_keeps_mission_and_restores_gps',
    'PASS client_end_mission_resets_and_clears_dummy',
    'PASS mission_start_no_vehicle_emits_error',
    'PASS mission_error_event_resets_and_emits',
    'PASS mission_error_preserves_existing_mission',
    'PASS penalties_not_sent_on_the_way_to_pickup',
    'PASS abandoned_idle_clears_without_result',
    'PASS abandoned_abandoned_browsing_flag',
    'PASS radio_bridge_returns_same_playlist',
    'PASS accept_sends_road_approach_distance',
    'PASS hud_distance_to_target_uses_road_route',
    'PASS short_route_endpoint_orientation_not_reversed',
    'PASS accept_finds_exact_order_id_before_index',
    'PASS accept_approach_distance_clamped_to_cap',
    'PASS mission_distance_preserves_active_gps_route',
]


class MissionClientLuaTests(unittest.TestCase):
    def test_mission_client_harness(self):
        runtime = _runtime()
        if runtime is None:
            self.skipTest('lupa with Lua 5.3 or 5.4 is required')

        previous = Path.cwd()
        try:
            os.chdir(ROOT)
            runtime.execute(HARNESS.read_text(encoding='utf-8'))
            text = str(runtime.globals().results_text)
            failures = int(runtime.globals().results_fail)
            for name in EXPECTED:
                self.assertIn(name, text)
            self.assertEqual(0, failures, text)
            self.assertNotIn('FAIL', text)
        finally:
            os.chdir(previous)


if __name__ == '__main__':
    unittest.main()
