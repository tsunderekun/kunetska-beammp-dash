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
    'start_requests_route',
    'duplicate_start_rejected',
    'route_validation_rejects_bad_points',
    'first_route_creates_library_and_offer',
    'offers_appear_gradually_max_three',
    'route_library_dedupes_and_persists',
    'route_library_reloads_on_init',
    'accept_starts_full_order_and_removes_from_market',
    'shared_market_taken_order_pruned_for_other_player',
    'mission_tariff_hp_boundaries',
    'urgent_order_badge_coefficient_and_shorter_timers',
    'trip_limit_long_route_scales_and_survives_loaded',
    'urgent_trip_limit_long_route_scales_and_survives_loaded',
    'active_deadline_extends_past_old_timeout_for_long_trip',
    'active_deadline_allows_late_arrival_within_loading_window',
    'active_deadline_timeout_after_trip_and_loading_window',
    'active_timeout_still_applies_before_loading_completes',
    'retarget_extends_active_deadline_after_loading',
    'multi_stop_extends_active_deadline_after_loading',
    'pickup_loading_sends_loaded_and_starts_trip_timer',
    'fast_taxi_completes_with_positive_score',
    'late_trip_penalises_score_and_rating',
    'wait_timeout_abandons_and_fails_order',
    'delivery_damage_never_abandons',
    'delivery_damage_reduces_pay_only',
    'damage_event_reduces_star',
    'harsh_star_and_cooldown',
    'harsh_large_not_double_penalized',
    'delivery_ignores_harsh_penalty',
    'taxi_harsh_still_counted_after_arrival',
    'separate_damage_rate_limits_harsh_and_normal',
    'final_damage_bypasses_rate_limit',
    'taxi_damage_over_50_passenger_left',
    'taxi_wrong_class_rejected',
    'delivery_wrong_class_rejected',
    'mission_config_classes_overrides_and_timeouts',
    'cancel_before_accept_no_failure_stats',
    'active_cancel_counts_once_and_double_abandon_ignored',
    'mission_finish_send_error_no_double_stats',
    'mission_stats_persist_and_load_on_init',
    'mission_stats_reload_command',
    'reset_player_stats_command',
    'reset_player_stats_ambiguous_and_empty_uid',
    'reset_player_stats_normalized_name',
    'reset_player_stats_invalid_and_ack_limit',
    'leaderboard_atomic_save',
    'reset_player_stats_rollback_on_failures',
    'reset_player_stats_pending_ack_retry',
    'disconnect_clears_active_mission_keeps_stats',
    'routes_bind_to_map_and_clamp_distance_eta',
    'route_upload_limited_to_three_per_session',
    'stale_accept_resends_offers_and_does_not_start',
    'damage_sends_state_event',
    'arrive_after_wait_deadline_fails_order',
    'race_phase_cancels_missions_without_failure',
    'stale_vehicle_start_and_2d_arrival',
    'accept_rejects_offer_from_other_map',
    'market_caps_two_orders_per_route',
    'strict_class_list_rejects_unknown_and_empty_model',
    'missions_enabled_setting_does_not_block_start',
    'race_without_ready_check_skips_busy_mission_player',
    'race_with_ready_check_cancels_participant_missions',
    'missions_module_flag_blocks_all_handlers',
    'missions_module_flag_blocks_tick',
    'mission_config_new_defaults',
    'mission_config_parses_and_clamps_new_keys',
    'tariff_scale_multiplies_fare',
    'taxi_damage_limit_custom_threshold',
    'harsh_cooldown_custom_seconds',
    'trip_extra_time_and_start_loading_field',
    'loading_timeout_abandons_after_deadline',
    'loading_deadline_reset_and_unloading_timeout',
    'damage_after_load_timeout_keeps_timeout',
    'damage_after_active_timeout_keeps_timeout',
    'damage_before_deadline_still_passenger_left',
    'rating_window_sliding_average',
    'rating_recent_persist_and_profile_fields',
    'rating_old_stats_fallback_and_seed',
    'profile_history_cap_and_newest_first',
    'rating_zero_star_failure_excluded',
    'rating_seed_deferred_until_success',
    'rating_old_recent_zero_entries_filtered',
    'rating_legacy_fallback_rated_only',
    'rating_all_failures_zero_average',
    'penalties_state_end_and_mission_complete',
    'penalties_aggregate_damage_single_token',
    'damage_token_capped_at_100',
    'damage_rounding_matches_total',
    'penalty_limit_unique_preserves_aggregates',
    'penalties_aggregate_damage_and_harsh',
    'sub_one_percent_damage_ignored',
    'pickup_grace_soft_deadline_and_late_fee',
    'pickup_grace_wait_timeout_after_deadline',
    'paid_waiting_bonus_adds_to_score',
    'rating_bonus_fare_for_driver_history',
    'cargo_weight_bonus_fare',
    'mission_rates_profile_fields_and_persistence',
    'priority_affects_offer_spacing',
    'no_show_abandons_without_failure',
    'client_cancel_during_to_pickup',
    'client_cancel_disabled_or_zero_chance',
    'client_cancel_skipped_near_pickup_or_loading',
    'client_cancel_single_attempt',
    'client_cancel_ignores_late_events',
    'client_cancel_unknown_position_skips_and_retries',
    'address_change_retargets_destination_and_fare',
    'multi_stop_route_intermediate_leg_and_final_finish',
    'multi_stop_minimal_detour_and_trip_limit',
    'multi_stop_skips_without_valid_via',
    'clamp_route_distance_allows_long_detours',
    'route_query_pending_timeout_completes_loading',
    'route_query_wrong_qid_and_duplicate_ignored',
    'route_query_invalid_distance_falls_back',
    'chaining_confirmation_offers_next_order',
    'chaining_releases_reservation_on_failure',
    'late_pickup_zero_fee_no_penalty_or_state',
    'delivery_full_damage_negates_wait_bonus',
    'address_change_long_retarget_updates_eta_trip_and_cancels_multistop',
    'chaining_reservation_blocks_other_player',
    'chaining_reservation_released_on_race_cancel',
    'chaining_reservation_released_on_load_and_active_timeout',
    'offers_shown_stats_flush_batched',
    'offers_include_weight_kg',
    'start_fields_wait_soft_and_weight',
    'state_event_shows_wait_bonus',
    'chaining_cancel_browsing_releases_reservation',
    'chaining_browse_timeout_releases_reservation',
    'chaining_disconnect_releases_browsing_reservation',
    'accept_after_browse_timeout_aborts',
    'accept_after_browse_timeout_releases_chained_reservation',
    'door_after_load_deadline_times_out_without_bonus',
    'door_after_active_timeout_times_out',
    'duel_blocks_solo_missions_and_cancels',
    'chaining_offer_counts_as_shown',
    'mission_files_atomic_write_keeps_old_on_failure',
    'uid_hash_vectors_and_prefixes',
    'uid_hash_high_half_content_dependent',
    'uid_salt_corrupt_preserved_and_disabled',
    'uid_salt_created_valid_32hex',
    'uid_salt_write_failure_not_accepted',
    'uid_priority_beammp_nick_pid',
    'uid_beammp_not_leaked_in_logs_or_stats',
    'uid_nick_normalization',
    'uid_same_nick_different_beammp',
    'uid_guest_and_empty_nick_fallback',
    'uid_transient_missing_beammp_then_appears',
    'uid_nick_change_and_reconnect_same_beammp',
    'uid_pid_reuse_isolated',
    'uid_join_disconnect_join_reuse_new_uid',
    'uid_legacy_stats_migrate_on_first_access',
    'uid_legacy_merge_with_existing_record',
    'uid_legacy_no_migration_for_n_and_p',
    'uid_legacy_streak_zero_preserved',
    'uid_legacy_seed_recent_on_merge',
    'uid_legacy_untouched_and_pid5_preserved',
    'mission_complete_contains_uid',
    'mission_complete_durable_uid_only',
    'race_events_and_results_include_uid',
    'penalties_ignored_before_pickup',
    'abandon_without_mission_ack',
    'start_rejections_emit_error_codes',
    'duplicate_start_active_emits_error',
    'accept_approach_distance_extends_wait_timer',
    'accept_approach_distance_clamps_to_cap',
    'wait_deadline_capped_by_active_timeout',
    'arrival_and_loading_not_in_transport_budget',
    'unloading_time_not_in_transport_time',
    'late_transport_penalises_on_arrival',
    'multi_stop_transport_timer_fixed_on_final_arrival',
    'late_pickup_does_not_change_transport_time_factor',
    'late_transport_does_not_add_late_pickup',
    'mission_route_search_id_ignores_stale_and_post_id_legacy',
    'mission_route_quota_and_length_before_token',
    'route_eta_canonical_from_distance',
    'route_eta_canonical_urgent_and_trip_extra',
    'route_eta_min_max_clamp',
    'route_eta_invalid_input_accepted',
    'route_eta_retarget_multistop_canonical',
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
