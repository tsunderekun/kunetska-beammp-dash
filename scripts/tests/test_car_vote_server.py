"""Server car vote: mode, protocol, sampling, ties, cleanup, retries, heat_final."""

import importlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'car_vote_server_harness.lua'
PLUGIN = ROOT / 'plugins' / 'server' / 'KunetskaEvents'


def _runtime():
    for name in ('lua53', 'lua54'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class CarVoteServerHarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')
        temp = tempfile.mkdtemp(prefix='ke-car-vote-server-')
        plugin = Path(temp) / 'Resources' / 'Server' / 'KunetskaEvents'
        (plugin / 'runtime').mkdir(parents=True)
        shutil.copy(PLUGIN / 'main.lua', plugin / 'main.lua')
        (plugin / 'admins.txt').write_text('111111\n', encoding='utf-8')
        (plugin / 'finish_point.txt').write_text(
            '0.00|0.00|0.00|15.0|Test Finish\n', encoding='utf-8')
        (plugin / 'active_pool.txt').write_text(
            'covet|Ibishu Covet|cfg_covet\n', encoding='utf-8')
        (plugin / 'settings.txt').write_text(
            'language=ru\nallow_repair=0\nrepair_mode=disq\n'
            'race_format=sprint\nrandom_start=0\nready_check_enabled=0\n'
            'countdown_sec=3\nfinish_timeout=30\ncheckpoints_enabled=0\n'
            'dnf_broken=0\npowerup_mode=off\nbalance_enabled=0\n'
            'finish_radius=15\n', encoding='utf-8')
        previous = os.getcwd()
        try:
            os.chdir(temp)
            if os.name == 'nt':
                runtime.execute('os.execute = function() return true end')
            runtime.execute(HARNESS.read_text(encoding='utf-8'))
            globals_ = runtime.globals()
            cls.text = str(globals_.results_text)
            cls.failures = int(globals_.results_fail)
            cls.prints = str(globals_.prints_text)
        finally:
            os.chdir(previous)
            shutil.rmtree(temp, ignore_errors=True)

    def _passes(self, *names):
        for name in names:
            self.assertIn('PASS ' + name, self.text)
        self.assertEqual(0, self.failures,
                         self.text + '\n--- prints ---\n' + self.prints)
        self.assertNotIn('FAIL', self.text)

    def test_mode_settings_and_regressions(self):
        self._passes(
            'car_vote_event_registered',
            'car_vote_constants',
            'random_mode_no_vote_and_roulette',
            'player_mode_no_vote_regression',
            'settings_file_vote_mode',
            'command_set_car_pick_vote',
            'command_vote_enables_vote',
            'command_set_car_pick_random',
            'command_random_disables_vote',
            'command_unknown_mode_ignored',
            'settings_file_unknown_mode_is_random',
        )

    def test_random_choices_and_cards(self):
        self._passes(
            'random_choices_sampling_and_cards',
            'random_choices_winter_filter',
            'random_choices_rally_filter',
            'random_choices_fallback_pool',
        )

    def test_zero_and_single_cards(self):
        self._passes(
            'zero_cards_fallback_random_start',
            'single_card_auto_grant_no_vote',
        )

    def test_vote_flow_and_early_finish(self):
        self._passes(
            'vote_start_personal_shows_same_items',
            'new_player_during_vote_not_added',
            'vote_invalid_inputs_ignored',
            'vote_accept_and_personal_my_vote',
            'vote_duplicate_is_noop',
            'vote_change_overwrites',
            'vote_partial_waits',
            'vote_early_finish_unique_leader',
        )

    def test_deadline_votes_and_random_card(self):
        self._passes(
            'vote_deadline_partial_one_vote_wins',
            'vote_one_vote_of_eight_wins',
            'vote_zero_votes_random_card',
        )

    def test_ties_and_reruns(self):
        self._passes(
            'vote_all_voted_tie_waits_deadline',
            'vote_tie_rerun_round2_leaders_15s',
            'vote_round2_tie_random_leader',
            'vote_tie_2_2_rerun_two_leaders',
            'vote_tie_3_3_2_rerun_only_leaders',
            'vote_round2_repeated_tie_random_leader',
            'vote_two_players_1_1_random_immediately',
        )

    def test_single_participant(self):
        self._passes(
            'vote_single_participant_vote_wins',
            'vote_single_participant_afk_random_card',
        )

    def test_disconnect_and_ready_check(self):
        self._passes(
            'disconnect_voter_updates_total_and_removes_vote',
            'disconnect_non_voter_all_voted_unique_awards',
            'disconnect_leaves_one_voted_awards',
            'disconnect_leaves_one_not_voted_waits_deadline',
            'disconnect_all_voted_tie_waits_then_rerun',
            'disconnect_all_cancels_vote',
            'ready_check_defers_vote_then_starts',
            'vote_guards_ke_onReady_and_finishReadyTimeout',
            'ready_check_vote_finishes_to_countdown',
            'ready_timeout_drops_unready_and_opens_vote',
        )

    def test_cleanup_modes_and_duel(self):
        self._passes(
            'stop_hides_vote',
            'format_change_cancels_vote',
            'map_change_clear_finish_hides_vote',
            'new_start_hides_old_vote_and_new_seq',
            'roll_hides_vote_and_rolls',
            'duel_cancels_vote_with_hide',
            'duel_vote_mode_no_vote_shared_car',
        )

    def test_builtin_event_guards(self):
        self._passes(
            'fake_disconnect_and_join_ignored',
            'fake_console_chat_and_auth_ignored',
            'real_player_join_still_works',
            'real_console_input_still_works',
            'vote_still_works_after_forged_events',
            'fake_disconnect_duel_ignored_real_works',
            'fake_vehicle_events_ignored_real_works',
        )

    def test_frozen_car_pick_mode(self):
        self._passes(
            'mode_switch_during_vote_keeps_winner_shared',
            'mode_switch_during_vote_applies_next_launch',
            'mode_switch_during_ready_check_keeps_pending_mode',
            'retry_after_mode_switch_preserves_vote_winner',
            'clear_car_selection_clears_vote_and_hides',
        )

    def test_late_join_heat_final_and_retries(self):
        self._passes(
            'late_join_vote_winner_shared_prepare',
            'heat_final_heat_votes_final_keeps_winner',
            'heat_final_single_votes',
            'route_retry_preserves_winner_no_vote',
            'rally_retry_preserves_winner_no_vote',
            'fresh_rally_library_fallback_uses_current_random_mode',
            'fresh_rally_library_fallback_in_vote_mode_starts_new_vote',
            'vote_recovery_resend_uses_random_path',
        )


if __name__ == '__main__':
    unittest.main()
