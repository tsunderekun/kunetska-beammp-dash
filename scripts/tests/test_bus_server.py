"""Bus mission server lifecycle: routes, offers, trips, shifts and conflicts.

Loads the real main.lua through lupa with a mock BeamMP API and verifies the
bus pipeline: class/capacity validation, route library (signatures, line
numbers, persistence), offers, accept/service/completion, ring + reverse
continuation and shift limits, disabled skip, deadlines, damage (harsh
ignored), conflicts with taxi/race/duel and hello resync.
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
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'bus_server_harness.lua'

REQUIRED_PASSES = (
    'bus_config_defaults',
    'bus_config_parses_and_clamps',
    'bus_start_rejects_wrong_models',
    'bus_start_accepts_bus_model_and_requests',
    'bus_start_van_capacity_clamp_and_invalid_power',
    'bus_route_linear_creates_offer',
    'bus_route_ring_offer_and_line_numbers',
    'bus_route_dedupes_and_persists',
    'bus_route_validation_rejects_bad_payloads',
    'bus_route_requires_browsing_session',
    'bus_route_direction_pair_validation',
    'bus_route_sanitizes_labels_and_directions',
    'bus_accept_creates_trip_and_state',
    'bus_accept_approach_extends_wait_and_caps_deadlines',
    'bus_arrive_opens_service',
    'bus_service_completion_advances',
    'bus_trip_completes_paid_with_result_fields',
    'bus_mission_complete_event_stats_season',
    'ring_trip_starts_closed_at_station',
    'ring_finish_offers_reverse_continuation',
    'ring_continue_flips_direction_and_resets_trip',
    'ring_reverse_paid_and_shift_limit_stops_continuation',
    'bus_shift_two_trips_totalled_in_stats',
    'bus_skip_is_inert_noop',
    'bus_skip_full_trip_no_missed_penalty_full_bonus',
    'bus_approx_requires_all_stops_full_bonus',
    'bus_leg_limits_exclude_service_time',
    'bus_service_time_total_matches_actual_short_small',
    'bus_dwell_timer_limit_uses_ceil',
    'bus_wait_timeout_zero_result',
    'bus_failed_trip_keeps_rating_average',
    'bus_failed_trip_does_not_seed_recent',
    'bus_late_stop_adds_penalty_and_completes',
    'bus_late_stop_time_factor_and_star_rule',
    'bus_arrive_after_wait_deadline_times_out',
    'bus_arrival_limit_keeps_wait_before_service',
    'bus_deadline_boundary_completes_final_service',
    'bus_stop_late_overrun_completes_with_penalty',
    'bus_leg_timer_counts_down_and_excludes_service',
    'bus_early_stop_bonus_rewards_arrival',
    'bus_total_time_with_waits_never_times_out',
    'bus_first_stop_wait_timeout_preserved',
    'bus_finish_without_trip_deadline_stats',
    'bus_interrupted_stop_rechecks_on_completion',
    'bus_repeat_arrive_in_service_keeps_arrival_time',
    'bus_leg_limits_frozen_after_config_change',
    'bus_damage_ignores_harsh_and_disables',
    'bus_damage_penalty_total_caps_at_100',
    'bus_arrive_height_tolerance_30m',
    'bus_approach_cap_and_deadline_cap',
    'bus_late_pickup_fee',
    'bus_taxi_conflicts_both_ways',
    'bus_switch_from_failed_browsing_to_delivery',
    'bus_switch_browsing_cancels_old_session',
    'race_without_ready_check_excludes_bus_player',
    'race_with_ready_check_cancels_bus_participant',
    'duel_blocks_and_cancels_bus_state',
    'disconnect_clears_bus_state',
    'bus_hello_cancel_result_and_end_shift',
    'bus_cancel_browsing_goes_idle',
    'bus_decline_and_result_hello',
    'bus_continuation_expires',
    'bus_approx_route_paid',
    'bus_library_reloads_and_line_numbers_increment',
    'bus_line_numbers_unique_per_map',
    'bus_routes_reload_command_syncs_library',
    'bus_routes_reload_empty_missing_corrupt',
    'bus_routes_delete_clear_commands_high_water',
    'bus_routes_delete_clear_rollback',
    'bus_prune_browsing_offers',
    'bus_prune_continuations',
    'bus_prune_keeps_active_trip',
    'bus_prune_rollback_no_notifications',
    'bus_routes_reload_preserves_counters',
    'bus_routes_reload_persists_raised_counters',
    'bus_routes_ack_snapshot_clear',
    'bus_routes_ack_errors_and_limits',
    'bus_routes_ack_pending_retry',
    'bus_module_flag_blocks_handlers',
    'bus_capacity_clamped_by_class_and_model',
    'bus_route_geometry_rejects_fake_far_long_approx_dup',
    'bus_route_long_30km_default_accepted',
    'bus_route_max_km_100_allows_90km',
    'bus_route_long_persists_and_reloads',
    'bus_route_eta_14400_boundary_and_above_rejected',
    'bus_route_boundaries_min_max_roundtrip',
    'bus_route_reuse_refreshes_under_lower_limit',
    'bus_route_lower_limit_blocks_old_continuation',
    'bus_route_eta_min_30_new_load_legacy_10',
    'bus_search_id_stale_route_and_failed_ignored',
    'bus_route_update_refreshes_other_offers',
    'bus_route_update_revokes_continuation',
    'bus_route_fractional_normalization_roundtrip',
    'bus_route_oversize_payload_rejected',
    'bus_reload_preserves_unchanged_line_version',
    'bus_reload_changed_line_bumps_version_and_refreshes',
    'bus_reload_failure_keeps_versions_and_offers',
    'bus_route_rate_limit_and_limits',
    'bus_route_immediate_pair_linear_ring',
    'bus_library_line_cap',
    'bus_route_persist_failure_rolls_back',
    'bus_route_failed_clears_browsing',
    'bus_browsing_timeout_clears',
    'bus_accept_failure_keeps_offers',
    'bus_hello_state_reports_damage_seq_and_service_started',
    'bus_aborted_first_service_returns_wait_timer',
    'bus_linear_reverse_dedup_chooses_start_direction',
    'bus_ring_same_start_reuse_and_rotated_new_line',
    'bus_service_interrupted_when_vehicle_leaves',
    'bus_first_stop_wait_does_not_consume_trip',
    'bus_load_bonus_uses_incoming_onboard',
    'bus_damage_seq_dedupe_and_stale_trip_id',
    'bus_damage_after_stop_deadline_still_applies',
    'bus_trip_id_stale_events_ignored',
    'bus_end_shift_only_from_result',
    'bus_cancel_respects_trip_id',
    'bus_continue_busy_with_taxi_race_duel',
    'bus_duel_race_clear_result_continuation',
    'bus_repeated_start_hello_and_failed_keeps_offers',
    'bus_search_protocol_sticky_and_reset',
    'bus_offer_removal_ends_browsing',
    'bus_start_and_mission_reject_preserves_taxi_browsing',
    'mission_start_validation_preserves_bus_browsing',
    'bus_approx_duplicate_does_not_overwrite_exact',
    'bus_approx_to_exact_and_invalid_limit_updates',
    'bus_reload_validates_stored_routes',
    'bus_continuation_revoked_by_line_identity_change',
    'bus_route_distance_sum_tenths_tolerance',
    'bus_load_keeps_line_under_current_limit',
    'bus_route_version_seq_survives_delete_and_reload',
    'bus_repeat_start_validates_new_bus_without_offers',
    'bus_accept_last_offer_error_after_idle',
    'bus_map_key_change_bumps_version_and_revokes_continuation',
    'bus_map_key_change_prunes_browsing_offer',
    'bus_map_key_mismatch_rejects_accept_and_continue',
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


class BusServerLuaTests(unittest.TestCase):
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
            'bus|bus\ncoach|bus\ncitybus|bus\npickup|pickup_van\ncovet|passenger\ntruck|truck\n',
            encoding='utf-8')
        (runtime_dir / 'current_map.txt').write_text(
            '/levels/test/info.json|0123456789abcdef|0123456789abcdef|algo|Test Map\n',
            encoding='utf-8')
        (server / 'mission_uid.salt').write_text(
            '00112233445566778899aabbccddeeff', encoding='utf-8')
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
