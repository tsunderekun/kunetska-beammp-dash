import importlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'map_vote_server_harness.lua'


def _runtime():
    for name in ('lua53', 'lua54'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class MapVoteServerLuaTests(unittest.TestCase):
    def test_map_vote_protocol(self):
        runtime = _runtime()
        if runtime is None:
            self.skipTest('lupa with Lua 5.3 or 5.4 is required')

        temp = tempfile.mkdtemp(prefix='ke-mapvote-')
        plugin = Path(temp) / 'Resources' / 'Server' / 'KunetskaEvents'
        (plugin / 'runtime').mkdir(parents=True)
        shutil.copy(ROOT / 'plugins' / 'server' / 'KunetskaEvents' / 'main.lua', plugin / 'main.lua')
        (plugin / 'admins.txt').write_text('111111\n', encoding='utf-8')
        (plugin / 'radars.txt').write_text('1|Test camera|0|0|0|15|0|\n', encoding='utf-8')
        (plugin / 'finish_point.txt').write_text('0.00|0.00|0.00|15.0|test\n', encoding='utf-8')
        # The Lua harness asserts Russian chat text; pin the language explicitly
        # because the mod defaults to English now.
        (plugin / 'settings.txt').write_text('language=ru\n', encoding='utf-8')

        previous = os.getcwd()
        try:
            os.chdir(temp)
            if os.name == 'nt':
                runtime.execute('os.execute = function() return true end')
            runtime.execute(HARNESS.read_text(encoding='utf-8'))
            text = str(runtime.globals().results_text)
            failures = int(runtime.globals().results_fail)
            for required in (
                'options_missing_no_crash',
                'options_payload_filtered',
                'options_refresh_fresh',
                'propose_invalid_path_rejected',
                'propose_rate_limited',
                'propose_current_rejected',
                'propose_unknown_rejected',
                'propose_bad_path_rejected',
                'propose_blocked_by_race_proposal',
                'race_proposal_timeout_closed',
                'race_start_cancels_map_vote',
                'race_phase_reached',
                'propose_during_race_rejected',
                'vote_started_2p',
                'state_req_active_show',
                'vote_1of2_stays_active',
                'vote_2of2_succeeds_with_request',
                'vote_2of2_chat_waits_for_dashboard',
                'pending_blocks_new_vote',
                'pending_ignores_mismatched_id',
                'pending_ignores_mismatched_created',
                'success_chat_all_agreed',
                'pending_cleared_after_result',
                'state_req_idle_hide',
                'propose_cooldown_after_success',
                'vote_started_1p',
                'vote_1p_succeeds',
                'vote_1p_chat_waits_for_dashboard',
                'vote_1p_success_after_ack',
                'vote_no_blocks',
                'vote_mixed_stays_active',
                'vote_change_no_to_yes_succeeds',
                'vote_change_ack_changes',
                'timeout_closes_with_hide',
                'timeout_chat_has_totals',
                'propose_cooldown_after_timeout',
                'late_join_state_req_show',
                'join_sends_options_and_show',
                'race_proposal_blocked_by_map_vote',
                'second_map_proposal_rejected_while_active',
                'join_requires_new_player_vote',
                'join_second_yes_succeeds',
                'join_second_yes_ack',
                'disconnect_remaining_all_yes_succeeds',
                'disconnect_success_ack',
                'disconnect_last_player_closes',
                'disconnect_removes_vote_updates_show',
                'disconnect_no_voter_then_yes_succeeds',
                'disconnect_no_voter_ack',
                'reject_vote_started',
                'reject_request_pending',
                'rejected_result_no_success',
                'pending_timeout_requested',
                'pending_timeout_no_success',
                'skipped_result_no_success',
                'clear_finish_pending_started',
                'clear_finish_clears_pending',
            ):
                self.assertIn('PASS ' + required, text)
            self.assertEqual(0, failures, text)
            self.assertNotIn('FAIL', text)
        finally:
            os.chdir(previous)
            shutil.rmtree(temp, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
