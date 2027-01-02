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
    'PASS abandoned_client_cancel_clears_mission_gps_marker',
    'PASS client_cancel_ignored_when_inactive_or_late',
    'PASS profile_parses_avg_stars_and_streak',
    'PASS profile_history_filters_zero_stars',
    'PASS request_point_pickup_three_calls',
    'PASS request_point_dropoff_one_call',
    'PASS poi_name_substituted_and_pipe_cleaned',
    'PASS poi_name_used_in_sent_point',
    'PASS route_request_contributes_three_routes',
    'PASS mission_route_search_id_echoed',
    'PASS mission_request_route_restores_hud_browsing',
    'PASS offers_market_fields_parsed',
    'PASS offers_empty_clears_cards',
    'PASS start_extended_fields_and_timers',
    'PASS unloading_without_load_timer_hides_trip',
    'PASS mission_start_hp_from_core_vehicles',
    'PASS mission_start_hp_fallback_150',
    'PASS mission_start_model_sanitized',
    'PASS arrival_sent_once_then_retried_after_2_5s',
    'PASS arrival_requires_stopped_car',
    'PASS doors_open_then_close_once',
    'PASS door_targets_expected_parts_only',
    'PASS door_close_retried_on_wait_loading',
    'PASS door_lost_open_recovers_via_prompt_then_loaded',
    'PASS door_normal_cycle_no_extra_open',
    'PASS door_retries_capped_and_load_timer_kept',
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
    'PASS mission_route_long_detour_ratio',
    'PASS mission_hud_and_approach_use_long_detour',
    'PASS route_query_retarget_multi_fallback_invalid',
    'PASS bus_start_bridge_hp_model_capacity',
    'PASS bus_route_poi_mode_linear_and_ring_approx',
    'PASS bus_route_graph_mode_linear_and_ring',
    'PASS bus_offers_start_state_snapshot_and_idempotency',
    'PASS bus_result_continuation_idle_cancel_error',
    'PASS bus_tick_arrival_retry_and_distance',
    'PASS bus_tick_no_auto_skip_arrival_only',
    'PASS bus_tick_doors_and_dummy_seats',
    'PASS bus_damage_only_no_harsh_after_service',
    'PASS bus_bridges_accept_continue_decline_cancel_end_shift',
    'PASS bus_hud_ready_replays_snapshot_and_hello',
    'PASS bus_modules_off_resets_and_blocks_tick_bridges',
    'PASS bus_request_max_dist_and_stop_clamp',
    'PASS bus_route_failed_reports_and_clears_browsing',
    'PASS bus_route_failed_no_pois_and_no_position',
    'PASS bus_gps_marker_follows_stop_and_clears',
    'PASS bus_gps_priority_taxi_and_race',
    'PASS bus_repeat_start_same_trip_keeps_state',
    'PASS bus_cancel_payload_trip_vs_idle',
    'PASS bus_dummy_seats_vehicle_change_and_door_reopen',
    'PASS bus_timer_continuation_hud_cadence',
    'PASS bus_route_via_label_ring',
    'PASS bus_state_seeds_damage_seq_and_service_after_reload',
    'PASS bus_continuation_via_label_old_and_new',
    'PASS bus_cancel_reason_error_and_cleanup',
    'PASS bus_offers_empty_keeps_error_and_request_resets',
    'PASS bus_start_teleports_to_first_stop_and_arrives',
    'PASS bus_teleport_once_per_trip_and_not_mid_trip',
    'PASS bus_teleport_new_trip_continue_reverse',
    'PASS bus_teleport_does_not_touch_taxi',
    'PASS bus_teleport_grace_blocks_damage_then_resumes',
    'PASS bus_marker_checkpoint_direction_follows_route',
    'PASS bus_poi_collect_userdata_pos_and_names',
    'PASS bus_long_poi_route_spans_far_stops',
    'PASS bus_long_graph_route_uses_far_nodes',
    'PASS bus_route_single_poi_scan_on_road_fallback',
    'PASS bus_teleport_failure_retries',
    'PASS bus_teleport_rejects_wrong_landing',
    'PASS bus_teleport_vehicle_change_clears_rejected',
    'PASS bus_teleport_skips_when_already_at_start',
    'PASS bus_teleport_blocked_during_race_or_duel',
    'PASS bus_teleport_vehicle_change_same_trip_skipped',
    'PASS bus_teleport_requires_accept_or_continue',
    'PASS bus_teleport_pending_cleared_on_error_offers_result',
    'PASS bus_teleport_survives_nonempty_offers_update',
    'PASS bus_teleport_empty_offers_clears_pending',
    'PASS bus_teleport_pending_ignores_previous_trip',
    'PASS bus_detour_ratio_allows_winding_route',
    'PASS bus_route_max_dist_no_fallback_fails',
    'PASS bus_long_graph_route_over_15km',
    'PASS bus_long_poi_route_over_15km_approx',
    'PASS bus_ring_allowed_when_over_old_ratio_cap',
    'PASS mission_route_dist_override_and_bus_pair_dist',
    'PASS bus_default_max_dist_50km',
    'PASS bus_poi_name_inheritance_no_chain',
    'PASS bus_poi_name_inheritance_height_limit',
    'PASS bus_build_direction_failure_returns',
    'PASS bus_compact_fallback_last_attempt',
    'PASS bus_search_id_echoed_on_route_and_failure',
    'PASS bus_pool_keeps_nearest_among_241_candidates',
    'PASS bus_route_rounded_geometry_not_sent',
    'PASS bus_route_short_distance_rejected_or_replaced',
    'PASS bus_tick_hud_distance_beyond_15km',
    'PASS bus_error_cleared_on_mission_start',
    'PASS bus_error_cleared_on_solo_start_and_client_cancel_label',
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
