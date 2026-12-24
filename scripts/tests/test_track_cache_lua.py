"""Track cache Lua protocol: server selection/submit and client apply/fallback."""

import importlib
import os
import shutil
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SERVER_HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'track_cache_server_harness.lua'
CLIENT_HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'track_cache_client_harness.lua'
PLUGIN = ROOT / 'plugins' / 'server' / 'KunetskaEvents'


def _runtime():
    for name in ('lua53', 'lua54'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class TrackCacheServerHarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')
        temp = tempfile.mkdtemp(prefix='ke-track-cache-server-')
        plugin = Path(temp) / 'Resources' / 'Server' / 'KunetskaEvents'
        runtime_dir = plugin / 'runtime'
        (runtime_dir / 'tracks').mkdir(parents=True)
        (runtime_dir / 'track_pending').mkdir(parents=True)
        shutil.copy(PLUGIN / 'main.lua', plugin / 'main.lua')
        (plugin / 'admins.txt').write_text('111111\n', encoding='utf-8')
        (plugin / 'finish_point.txt').write_text(
            '0.00|0.00|0.00|15.0|Test Finish\n', encoding='utf-8')
        (plugin / 'settings.txt').write_text(
            'language=ru\nallow_repair=0\nrepair_mode=disq\nrace_format=sprint\n'
            'ring_laps=3\nrandom_start=1\nready_check_enabled=0\n'
            'countdown_sec=3\nfinish_timeout=30\ncheckpoints_enabled=0\n'
            'dnf_broken=0\npowerup_mode=off\nbalance_enabled=0\nfinish_radius=15\n',
            encoding='utf-8')
        previous = os.getcwd()
        try:
            os.chdir(temp)
            if os.name == 'nt':
                runtime.execute('os.execute = function() return true end')
            runtime.execute(SERVER_HARNESS.read_text(encoding='utf-8'))
            cls.text = str(runtime.globals().results_text)
            cls.failures = int(runtime.globals().results_fail)
            cls.prints = str(runtime.globals().prints_text)
            cls.crc_value = str(runtime.globals().crc_standard_value)
            cls.pending_text = str(runtime.globals().server_pending_text)
        finally:
            os.chdir(previous)
            shutil.rmtree(temp, ignore_errors=True)

    def test_server_track_cache(self):
        for name in (
            'library_no_pickers',
            'library_track_before_prepare_all',
            'library_race_track_before_prepare',
            'library_prepare_finish_start',
            'library_track_used',
            'library_finish_point_saved',
            'default_tracks_max_25',
            'library_lru_picks_unused',
            'old_mode_random_selects_enabled_library',
            'tracks_max_clamps_to_100',
            'tracks_max_clamps_to_10',
            'rally_library_adopts_surface',
            'rally_library_surface_state',
            'ring_library_start_finish_equals_finish',
            'drag_library_skips_picker',
            'broken_library_falls_back_to_picker',
            'index_header_mismatch_falls_back',
            'old_mode_collect_selects_library',
            'old_mode_off_selects_library',
            'library_generation_context_header_only',
            'submit_foreign_player_ignored',
            'submit_wrong_race_ignored',
            'submit_writes_pending_with_context',
            'submit_duplicate_ignored',
            'submit_race_still_running',
            'submit_bad_crc_ignored',
            'library_full_limit_no_enabled_no_context_no_pending',
            'generate_no_ke_track',
            'generate_ignores_library',
            'late_join_track_before_prepare',
            'late_join_race_track_before_prepare',
            'late_join_sprint_unavailable_removes_only_late',
            'recovery_track_before_prepare',
            'heat_uses_library_track',
            'heat_final_reuses_heat_track',
            'heat_final_race_track_stage_label',
            'heat_final_not_prepared_for_eliminated',
            'heat_final_track_used_reported',
            'heat_final_start_by_pid_drops_heat_track',
            'library_under_limit_generates_not_replay',
            'library_under_limit_ignores_used_falling_out_of_recent',
            'library_full_limit_rotates_recent_tracks',
            'rally_limit_buckets_separate',
            'library_finish_payload_has_avoid',
            'library_finish_retry_keeps_avoid',
            'library_start_payload_has_avoid',
            'library_submit_accepted_for_recent',
            'library_submit_finish_enters_avoid',
            'library_submit_start_enters_avoid',
            'library_context_change_clears_recent_avoid',
            'library_context_change_start_old_payload',
            'generate_finish_payload_no_avoid_initially',
            'generate_start_payload_old_format',
            'generate_no_ke_track_submit_ignored',
            'generate_avoid_uses_recent_generated_not_library',
            'generate_start_avoid_uses_recent_generated_not_library',
            'generate_context_change_clears_recent_generated',
            'generate_context_change_start_old_payload',
            'generate_heat_final_no_cache',
            'roll_race_track_empty',
            'start_track_forces_library_id',
            'start_track_uses_track_name_and_format',
            'start_track_unknown_id_no_launch',
            'start_track_does_not_stick_next_race',
            'start_track_select_by_id_filters',
            'start_track_works_in_generate_mode',
            'ring_submit_broadcasts_shared_track',
            'ring_second_submit_no_rebroadcast',
            'rally_force_select_below_limit',
            'rally_force_select_ignores_generate_mode',
            'rally_send_start_none_falls_back_to_library',
            'rally_library_fallback_saves_library_finish',
            'rally_fallback_history_deferred_before_go',
            'rally_send_start_none_no_pending',
            'rally_history_start_logged_at_go',
            'rally_send_start_none_without_library_retries_finish',
            'rally_send_start_none_retry_completes_launch',
            'rally_countdown_unavailable_falls_back_to_library',
            'rally_duplicate_unavailable_single_fallback',
            'rally_countdown_fallback_no_history_before_go',
            'submit_bad_crc_then_valid_second',
            'ring_submit_rejects_zero_cp_and_wrong_finish',
            'sprint_countdown_unavailable_library_fallback_below_max',
            'start_random_race_full_bucket_skips_picker',
            'track_launch_uses_track_format_and_config_radius',
            'submit_abandoned_slot_expires_for_next_client',
            'library_failed_launch_rolls_back_finish',
            'library_successful_launch_saves_finish',
            'sprint_unavailable_failed_library_retry_keeps_finish',
            'start_track_failed_launch_rolls_back_finish',
            'start_track_success_saves_finish',
        ):
            self.assertIn('PASS ' + name, self.text)
        self.assertEqual(0, self.failures, self.text + '\n--- prints ---\n' + self.prints)
        self.assertNotIn('FAIL', self.text)

    def test_crc_matches_zlib(self):
        expected = '%08x' % (zlib.crc32(b'123456789') & 0xffffffff)
        self.assertEqual(expected, self.crc_value)

    def test_pending_text_ingests_with_dashboard_parser(self):
        from dashboard import track_library
        parsed = track_library.parse_trk_text(self.pending_text)
        normalized = track_library.normalize_track(parsed)
        self.assertEqual('sprint', normalized['format'])
        self.assertEqual('utah' in normalized['map_path'], True)
        self.assertEqual(normalized['map_fp'], '7f3a1b2c4d5e6f70')
        self.assertAlmostEqual(400.0, normalized['length'], delta=5.0)
        self.assertEqual(1, len(normalized['checkpoints']))


class TrackCacheClientHarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')
        previous = os.getcwd()
        try:
            os.chdir(ROOT)
            runtime.execute(CLIENT_HARNESS.read_text(encoding='utf-8'))
            cls.text = str(runtime.globals().results_text)
            cls.failures = int(runtime.globals().results_fail)
            cls.prints = str(runtime.globals().prints_text)
            cls.crc_value = str(runtime.globals().client_crc_value)
            cls.submitted_text = str(runtime.globals().submitted_sprint_text)
        finally:
            os.chdir(previous)

    def test_client_track_cache(self):
        for name in (
            'crc_matches_standard',
            'chunks_assembled_multi',
            'track_bad_crc_rejected',
            'track_wrong_parts_rejected',
            'track_incomplete_chunks_pending',
            'track_late_chunk_completes',
            'track_duplicate_and_foreign_chunks_ignored',
            'track_oversize_chunk_ignored',
            'context_header_parts_zero',
            'cached_sprint_no_route_builders',
            'cached_sprint_route_and_cp_meta',
            'cached_sprint_finish_plane',
            'cached_sprint_grid_and_decks',
            'cached_sprint_go_and_cp_trigger',
            'cached_sprint_cp_hit_sends_event',
            'cached_sprint_offroute_tracks_route',
            'cached_sprint_recover_on_route',
            'cached_ring_no_builders_and_bounds',
            'cached_ring_finish_plane',
            'cached_ring_lap_and_cp_reset',
            'cached_track_accepts_config_finish_radius',
            'cached_ring_zero_cp_generated',
            'cached_rally_surface_and_cp_radius',
            'cached_drag_applies_without_builder',
            'cached_heat_final_maps_format',
            'fallback_map_mismatch',
            'fallback_algo_mismatch',
            'fallback_format_mismatch',
            'fallback_surface_mismatch',
            'fallback_finish_mismatch',
            'fallback_start_mismatch',
            'fallback_bad_crc',
            'fallback_submits_valid_trk_once',
            'fallback_recovery_no_duplicate_submit',
            'fallback_recovery_header_no_duplicate_submit',
            'fallback_new_race_submits_again',
            'old_server_without_ke_track_no_submit',
            'cancelled_route_no_submit',
            'stale_cache_not_reused_in_new_race',
            'prepare_without_header_clears_context_no_submit',
            'malformed_context_header_no_submit',
            'submit_multi_chunk_limits',
            'race_track_event_sanitized',
            'race_track_event_capped',
            'race_track_reemitted_on_hud_ready',
            'race_track_in_standings',
            'race_track_in_intro',
            'race_track_cleared_on_stop',
            'ring_broadcast_applies_authoritative_route',
            'ring_broadcast_reteleports_grid',
            'ke_track_handler_available',
        ):
            self.assertIn('PASS ' + name, self.text)
        self.assertEqual(0, self.failures, self.text + '\n--- prints ---\n' + self.prints)
        self.assertNotIn('FAIL', self.text)

    def test_client_crc_matches_zlib(self):
        expected = '%08x' % (zlib.crc32(b'123456789') & 0xffffffff)
        self.assertEqual(expected, self.crc_value)

    def test_client_submit_text_ingests_with_dashboard_parser(self):
        from dashboard import track_library
        parsed = track_library.parse_trk_text(self.submitted_text)
        normalized = track_library.normalize_track(parsed)
        self.assertEqual('sprint', normalized['format'])
        self.assertEqual('asphalt', normalized['surface'])
        self.assertEqual('race-fallback', normalized['race_id'])
        self.assertGreater(len(normalized['route']), 100)
        self.assertGreater(len(normalized['checkpoints']), 0)
        self.assertAlmostEqual(1000.0, normalized['length'], delta=5.0)


if __name__ == '__main__':
    unittest.main()
