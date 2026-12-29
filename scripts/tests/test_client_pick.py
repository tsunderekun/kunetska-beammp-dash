import importlib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'client_pick_harness.lua'


def _runtime():
    for name in ('lua54', 'lua53'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class ClientPickLuaTests(unittest.TestCase):
    def test_random_pickers_always_answer(self):
        runtime = _runtime()
        if runtime is None:
            self.skipTest('lupa with Lua 5.3 or 5.4 is required')

        previous = Path.cwd()
        try:
            # The harness loads the extension by its repository-relative path.
            import os
            os.chdir(ROOT)
            runtime.execute(HARNESS.read_text(encoding='utf-8'))
            text = str(runtime.globals().results_text)
            failures = int(runtime.globals().results_fail)
            expected = [
                'PASS finish_empty_map_answers',
                'PASS finish_empty_map_origin_fallback',
                'PASS finish_diag_logged',
                'PASS start_empty_map_answers',
                'PASS finish_no_origin_none',
                'PASS start_no_origin_none',
                'PASS finish_camera_origin',
                'PASS finish_nearest_node_answers',
                'PASS finish_nearest_node_prefers_ahead',
                'PASS finish_nearest_node_label',
                'PASS finish_nearest_diag',
                'PASS finish_window_pick',
                'PASS finish_relaxed_ring',
                'PASS finish_poi_falls_back_to_road',
                'PASS finish_poi_sphere',
                'PASS finish_sky_poi_rejected',
                'PASS finish_auto_prefers_straight_road',
                'PASS finish_auto_ignores_poi_yard',
                'PASS start_picker_prefers_straight_road',
                'PASS finish_avoid_skips_used_road',
                'PASS finish_without_avoid_old_payload',
                'PASS start_avoid_skips_used_road',
                'PASS start_without_avoid_old_payload',
                'PASS finish_avoid_falls_back_to_farthest',
                'PASS start_avoid_falls_back_to_farthest',
                'PASS snap_sky_finish_to_road',
                'PASS snap_grounded_finish_kept',
                'PASS snap_without_roads_keeps_point',
                'PASS snap_same_level_node_kept_over_closer_other_level',
                'PASS finish_one_reply_per_request',
                'PASS start_one_reply_per_request',
                'PASS start_answers_coords',
                'PASS start_dir_toward_finish',
                'PASS start_without_origin_uses_finish',
                'PASS finish_diag_not_spammed',
                'PASS start_diag_not_spammed',
                'PASS ke_early_compact_queued',
                'PASS ke_early_compact_applied_once',
                'PASS ke_early_compact_sync_no_replay',
                'PASS ke_early_reset_queued',
                'PASS ke_early_reset_applied_once',
                'PASS ke_live_compact_immediate',
                'PASS ke_early_lang_stored',
                'PASS ke_init_push_keeps_early_lang',
                'PASS ke_late_hud_lang_once',
                'PASS ke_lang_confirmed',
                'PASS ke_lang_sync_no_replay',
                'PASS ke_compact_requeued_after_unmount',
                'PASS ke_compact_after_remount_once',
                'PASS ke_open_queued',
                'PASS ke_open_applied_once',
                'PASS dnf_code_engine',
                'PASS dnf_toast_en',
                'PASS dnf_code_driveshaft',
                'PASS dnf_toast_ru',
                'PASS dnf_detail_sanitized',
                'PASS dnf_code_unknown',
                'PASS handlers_registered_once',
                'PASS handler_source_stable',
                'PASS handlers_removed_on_unload',
                'PASS handlers_single_after_reload',
                'PASS ready_check_dashed_id_shows',
                'PASS ready_vote_dashed_id',
                'PASS ready_vote_rejects_cancel',
                'PASS ready_check_queues_hud',
                'PASS ready_check_autoadds_hud',
                'PASS ready_check_late_hud_replayed',
                'PASS hud0_module_flag_emitted',
                'PASS hud0_no_lobby_autoadd',
                'PASS hud0_ready_check_queues_hud',
                'PASS hud0_ready_check_autoadds_hud',
                'PASS hud0_late_mount_gets_module_state',
                'PASS hud0_car_pick_autoadds_hud',
                'PASS hud0_car_pick_late_hud_replayed',
                'PASS hud0_window_closed_cancels_autoadd',
                'PASS hud0_expired_ready_skips_autoadd',
                'PASS hud0_no_autoadd_outside_window',
                'PASS hud0_car_vote_autoadds_hud',
                'PASS hud0_car_vote_late_hud_replayed',
                'PASS hud1_restores_autoadd',
                'PASS hud0_toggle_cancels_pending_autoadd',
                'PASS markers_toggle_on',
                'PASS markers_toggle_off',
                'PASS markers_missing_module_falls_back',
                'PASS mystery_no_repeats',
                'PASS mystery_no_jokes',
                'PASS mystery_penalty_skips_effect',
                'PASS mystery_mark_used_broadcasts',
                'PASS mystery_penalty_event_sets_cooldown',
                'PASS drag_picker_straight_road',
                'PASS drag_picker_direction',
                'PASS drag_picker_no_road_none',
                'PASS rally_surface_event_sets_asphalt',
                'PASS rally_surface_event_sets_gravel',
                'PASS rally_picker_asphalt_reply',
                'PASS rally_picker_gravel_reply',
                'PASS rally_surface_clears_on_sprint',
                'PASS barrier_blocks_crossing',
                'PASS barrier_allows_roadside',
                'PASS picker_skips_gated_road',
                'PASS barrier_scan_reads_static_shapes',
                'PASS height_filter_rejects_underground_ai_node',
                'PASS prepare_sends_cp_total',
                'PASS hud0_roulette_spawns_without_ack',
                'PASS nodegrab_no_report_before_threshold',
                'PASS nodegrab_in_race_reports_and_releases',
                'PASS nodegrab_one_report_per_grab',
                'PASS nodegrab_new_grab_move_reports',
                'PASS nodegrab_not_sent_outside_race',
                'PASS nodegrab_not_sent_before_go',
                'PASS checkpoint_resets_cut_reported',
                'PASS nodegrab_not_sent_after_disq',
                'PASS nodegrab_other_vehicle_ignored',
                'PASS nodegrab_own_vehicle_reports_and_releases',
                'PASS fairness_cfg_defaults',
                'PASS fairness_cfg_parses',
                'PASS fairness_cfg_clamps_and_defaults',
                'PASS fairness_cfg_empty_resets_defaults',
                'PASS fairness_violation_hud_parse_emit',
                'PASS fairness_violation_hud_ready',
                'PASS fairness_violation_hud_drag_disq',
                'PASS fairness_config_request_sent',
                'PASS fairness_config_retry_waits',
                'PASS fairness_config_retry_resends',
                'PASS fairness_config_retry_stops_after_receive',
                'PASS fairness_prepare_requests_config_and_resets_hud',
                'PASS nodegrab_off_mode_no_report_no_release',
                'PASS nodegrab_off_mode_holds_ignored',
                'PASS nodegrab_disq_mode_reports_and_releases',
                'PASS offroute_on_route_no_report',
                'PASS offroute_starts_state',
                'PASS offroute_under_100_no_report',
                'PASS offroute_warns_after_3s',
                'PASS offroute_reports_after_100',
                'PASS offroute_reports_once',
                'PASS offroute_resets_on_return',
                'PASS offroute_not_reported_when_cut_off',
                'PASS offroute_reset_on_stop',
                'PASS offroute_returning_not_reported',
                'PASS route_progress_stays_on_current_leg_when_route_overlaps',
                'PASS offroute_moving_away_still_reported',
                'PASS recover_handlers_registered',
                'PASS recover_not_outside_race',
                'PASS recover_request_in_race',
                'PASS recover_antispam_blocks',
                'PASS recover_ok_route_candidate_not_ahead',
                'PASS recover_ok_route_direction',
                'PASS recover_ok_no_damage_reset',
                'PASS recover_ok_sets_cooldown',
                'PASS recover_cooldown_blocks',
                'PASS recover_ok_uses_start_without_route',
                'PASS recover_ok_uses_last_checkpoint',
                'PASS recover_denied_toasts',
                'PASS recover_denied_no_teleport',
                'PASS recover_ok_ignored_after_disq',
                'PASS recover_ok_ignored_after_finish',
                'PASS seq_legacy_finish_payload_unchanged',
                'PASS seq_legacy_start_payload_unchanged',
                'PASS seq_legacy_none_exactly_unchanged',
                'PASS seq_finish_echo_empty_surface',
                'PASS seq_not_reused_after_legacy_request',
                'PASS seq_finish_echo_surface',
                'PASS seq_finish_none_echo',
                'PASS seq_start_none_echo',
                'PASS seq_finish_avoid_semicolon_kept',
                'PASS seq_finish_avoid_pipe_kept',
                'PASS seq_start_avoid_semicolon_kept',
                'PASS seq_start_avoid_pipe_kept',
                'PASS seq_legacy_drag_ten_fields',
                'PASS seq_drag_echo_11th_field',
                'PASS seq_drag_repeat_same_seq_answers_twice',
                'PASS seq_drag_none_echo',
                'PASS seq_legacy_duel_ten_fields',
                'PASS seq_duel_echo_11th_field',
                'PASS seq_duel_repeat_and_lower_seq_answered',
                'PASS seq_duel_none_echo',
            ]
            for name in expected:
                self.assertIn(name, text)
            self.assertEqual(0, failures, text)
            self.assertNotIn('FAIL', text)
        finally:
            import os
            os.chdir(previous)

    def test_route_checkpoints_are_not_resnapped(self):
        # Route-based checkpoints are already on the route road; re-snapping
        # them to a nearby node can jump them onto another road behind.
        source = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'lua'
                  / 'ge' / 'extensions' / 'kunetskaEvents.lua').read_text(encoding='utf-8')
        self.assertNotIn('_snapCheckpoints', source)
        start = source.index('generateCheckpoints(sp, finishPos, seed, route, routeLen)')
        end = source.index('TriggerServerEvent("ke_cp_total"', start)
        body = source[start:end]
        self.assertNotIn('_snapToRoad', body)
        self.assertNotIn('_snapCheckpoints', body)


if __name__ == '__main__':
    unittest.main()
