"""Route builder rules: simple ring loops, unified checkpoints, finish plane,
grid, strict drag tiers, sprint/rally validation and route-tangent orientation."""

import importlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLIENT_HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'route_builder_client_harness.lua'
SERVER_HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'route_guard_server_harness.lua'
PLUGIN = ROOT / 'plugins' / 'server' / 'KunetskaEvents'
CLIENT_LUA = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'lua' / 'ge'
              / 'extensions' / 'kunetskaEvents.lua')
SERVER_LUA = PLUGIN / 'main.lua'


def _runtime():
    for name in ('lua53', 'lua54'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class RouteBuilderClientHarnessTests(unittest.TestCase):
    def test_client_route_rules(self):
        runtime = _runtime()
        if runtime is None:
            self.skipTest('lupa with Lua 5.3 or 5.4 is required')
        previous = Path.cwd()
        try:
            os.chdir(ROOT)
            runtime.execute(CLIENT_HARNESS.read_text(encoding='utf-8'))
            text = str(runtime.globals().results_text)
            failures = int(runtime.globals().results_fail)
            prints = str(runtime.globals().prints_text)
        finally:
            os.chdir(previous)
        for name in (
            'ring_accepts_target_1000',
            'ring_accepts_soft_800',
            'ring_accepts_soft_1500',
            'ring_rejects_short_400',
            'ring_rejects_long_2400',
            'ring_rejects_self_intersection_same_z',
            'ring_accepts_bridge_crossing',
            'ring_rejects_dead_end_out_and_back',
            'ring_accepts_parallel_track_branches',
            'ring_rejects_out_and_back_parallel_branches',
            'ring_overlap_accepts_userdata_like_points',
            'ring_accepts_long_optimized_edges',
            'ring_accepts_single_sided_map_links',
            'blocked_graph_uses_single_sided_links',
            'ring_picker_chooses_loop_finish',
            'ring_candidate_filter_skips_dead_ends',
            'ring_picker_finds_nearby_loop_before_window',
            'ring_picker_no_loop_replies_none',
            'ring_core_picker_skips_large_tree',
            'ring_big_tree_no_loop_fast_none',
            'ring_route_cache_hit_and_copy_isolation',
            'ring_picker_repeat_uses_route_cache',
            'ring_route_cache_resets_on_map_and_context_change',
            'ring_core_keeps_single_sided_loop',
            'ring_build_respects_pick_deadline',
            'ring_unavailable_prepare_sends_event',
            'ring_checkpoints_count_and_spacing',
            'ring_cp_trigger_direction_and_progress',
            'ring_finish_plane_rejects_behind_side_height_and_start',
            'sprint_finish_plane',
            'grid_default_rows_and_lateral',
            'grid_long_vehicle_gap',
            'grid_narrow_single_column_and_drag_lateral',
            'grid_ring_direction_and_tail',
            'grid_sprint_straight_back',
            'grid_narrow_road_center_line',
            'sprint_cp_windows_250_290_never_outside',
            'checkpoint_count_sprint_rally',
            'checkpoint_avoids_junction',
            'checkpoint_avoids_crest',
            'drag_quarter_straight_tier_a',
            'drag_rejects_s_shaped_straight',
            'drag_rejects_no_runoff',
            'drag_tier_b_runoff_100',
            'drag_eighth_mile_fallback',
            'drag_rejects_steep_slope',
            'drag_requires_prestart_straight',
            'drag_no_road_none',
            'drag_finish_normal_uses_explicit_direction',
            'drag_detour_route_cancelled',
            'drag_picker_respects_one_way_direction',
            'drag_prestart_349_rejected',
            'drag_prestart_35_accepted',
            'duel_prestart_349_rejected',
            'duel_prestart_35_accepted',
            'drag_duel_shared_fixture_tier_criteria',
            'drag_picker_deadline_aborts_1_8s',
            'sprint_cp_lag_window_and_height_diag',
            'sprint_cp_swept_segment_and_teleport_guard',
            'sprint_self_overlap_start_prefers_early_leg',
            'sprint_self_overlap_teleport_anchor_follows_checkpoint',
            'sprint_no_route_cancelled',
            'sprint_short_route_cancelled',
            'sprint_min_400_and_fast_500',
            'rally_stage_accepted',
            'rally_low_drivability_runoff_accepted',
            'rally_short_stage_cancelled',
            'rally_long_stage_cancelled',
            'rally_curved_finish_cancelled',
            'rally_detour_cancelled',
            'rally_short_runoff_cancelled',
            'rally_outside_target_warns_only',
            'rally_surface_mismatch_logged_and_reported',
            'rally_finish_picker_prefers_long_straight',
            'rally_stage_issue_helper_reasons',
            'rally_start_picker_chooses_valid_candidate',
            'rally_start_picker_none_without_valid_start',
            'rally_mixed_junction_not_dirt_finish',
            'rally_finish_picker_rejects_short_runoff',
            'rally_finish_picker_rejects_crest',
            'rally_finish_picker_scans_beyond_24',
            'rally_finish_picker_ignores_vehicle_heading',
            'rally_start_picker_large_dirt_pool_multiple_attempts',
            'rally_pickers_no_pure_surface_none',
            'grid_start_faces_route_tangent_not_finish',
            'repair_start_faces_route_not_finish',
            'recover_checkpoint_faces_route_not_finish',
            'repair_checkpoint_faces_route_not_finish',
            'ring_repair_start_faces_loop_tangent',
            'ring_recover_faces_forward_away_from_finish',
            'ring_repair_checkpoint_faces_route_tangent',
            'route_tangent_fallback_without_route',
            'offroute_suppressed_before_go',
            'offroute_30m_below_threshold',
            'offroute_warns_after_3s_above_35',
            'offroute_reports_after_100m',
            'offroute_resets_between_20_25m',
            'offroute_suppressed_in_recovery_grace',
            'offroute_suppressed_cut_mode_off',
            'offroute_suppressed_in_drag_and_derby',
            'recover_corner_rolls_back_before_turn',
            'recover_hairpin_rolls_back_before_turn',
            'recover_avoids_junction_10m',
            'recover_no_safe_point_falls_back_to_cp',
            'recover_no_safe_point_falls_back_to_start',
            'grid_drag_long_slot_fallback_on_road',
            'grid_duel_slot_snaps_to_nearest_road',
            'grid_duel_no_near_road_falls_back_to_line',
            'grid_no_road_graph_keeps_slot',
            'finish_rejected_setup_local_finish',
            'finish_rejected_resets_and_allows_repeat',
            'finish_rejected_safe_payload',
            'finish_rejected_ring_restores_final_lap',
        ):
            self.assertIn('PASS ' + name, text)
        self.assertEqual(0, failures, text + '\n--- prints ---\n' + prints)
        self.assertNotIn('FAIL', text)


class RouteGuardServerHarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')
        temp = tempfile.mkdtemp(prefix='ke-route-guard-')
        plugin = Path(temp) / 'Resources' / 'Server' / 'KunetskaEvents'
        (plugin / 'runtime').mkdir(parents=True)
        shutil.copy(PLUGIN / 'main.lua', plugin / 'main.lua')
        (plugin / 'admins.txt').write_text('111111\n', encoding='utf-8')
        (plugin / 'finish_point.txt').write_text(
            '0.00|0.00|0.00|15.0|Test Finish\n', encoding='utf-8')
        (plugin / 'settings.txt').write_text(
            'language=ru\nallow_repair=0\nrepair_mode=disq\nrace_format=ring\n'
            'ring_laps=3\nrandom_start=0\nready_check_enabled=0\n'
            'countdown_sec=3\nfinish_timeout=30\ncheckpoints_enabled=0\n'
            'dnf_broken=0\npowerup_mode=off\nbalance_enabled=0\nfinish_radius=15\n',
            encoding='utf-8')
        previous = os.getcwd()
        try:
            os.chdir(temp)
            runtime.execute(SERVER_HARNESS.read_text(encoding='utf-8'))
            cls.text = str(runtime.globals().results_text)
            cls.failures = int(runtime.globals().results_fail)
            cls.prints = str(runtime.globals().prints_text)
        finally:
            os.chdir(previous)
            shutil.rmtree(temp, ignore_errors=True)

    def test_server_route_guards(self):
        for name in (
            'ring_unavailable_cancels_countdown',
            'ring_unavailable_ignored_when_idle',
            'ring_late_join_unavailable_removes_only_late',
            'rally_late_join_unavailable_removes_only_late',
            'sprint_unavailable_cancels_countdown',
            'rally_unavailable_retries_new_finish',
            'rally_unavailable_duplicate_ignored',
            'rally_unavailable_exhausted_cancels_without_history',
            'drag_none_cancels_without_race',
            'drag_invalid_cancels_without_race',
            'drag_timeout_cancels_without_race',
            'drag_eighth_payload_accepted',
            'drag_short_payload_rejected',
            'ring_picker_none_cancels_without_old_finish',
            'ring_live_settings_frozen',
            'drag_reversed_direction_rejected',
            'derby_no_checkpoints_and_guards',
            'sprint_start_none_retries_then_positions',
            'sprint_start_invalid_retries_then_positions',
            'sprint_start_disconnect_retries_then_positions',
            'sprint_start_timeout_retries_then_positions',
            'drag_cancel_single_message',
            'ring_finish_picker_seq_stale_ignored',
            'ring_finish_picker_none_seq_accepted',
            'ring_finish_picker_legacy_accepted',
            'sprint_start_picker_seq_stale_ignored',
            'sprint_start_picker_none_seq_accepted',
            'sprint_start_picker_legacy_accepted',
            'drag_picker_seq_stale_ignored',
            'drag_picker_none_seq_accepted',
            'drag_picker_legacy_accepted',
            'rally_retry_cancel_restores_finish',
            'rally_finish_none_retries_new_finish',
            'rally_finish_none_cancel_keeps_finish',
            'rally_finish_none_retry_then_success_saves_finish',
            'rally_bad_finish_retries_new_finish',
            'rally_finish_timeout_cancel_restores_finish',
            'rally_unavailable_cancel_restores_finish',
            'rally_launch_saves_new_finish',
        ):
            self.assertIn('PASS ' + name, self.text)
        self.assertEqual(0, self.failures, self.text + '\n--- prints ---\n' + self.prints)
        self.assertNotIn('FAIL', self.text)


class RouteBuilderStaticTests(unittest.TestCase):
    def test_no_synthetic_ring_and_new_events_wired(self):
        client = CLIENT_LUA.read_text(encoding='utf-8')
        self.assertNotIn('syntheticLoop', client)
        self.assertIn('"ke_ring_unavailable"', client)
        self.assertIn('"ke_sprint_unavailable"', client)
        self.assertIn('"ke_rally_unavailable"', client)
        server = SERVER_LUA.read_text(encoding='utf-8')
        for event in ('ke_ring_unavailable', 'ke_sprint_unavailable', 'ke_rally_unavailable'):
            self.assertIn('MP.RegisterEvent("%s"' % event, server)
        self.assertIn('_routeTangentAt', client)
        self.assertNotIn('старт с текущей точки финиша', server)


if __name__ == '__main__':
    unittest.main()
