import importlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'p1_s1_server_harness.lua'
PLUGIN = ROOT / 'plugins' / 'server' / 'KunetskaEvents'

REQUIRED_PASSES = (
    'finish_first_is_neutral_and_unranked',
    'finish_final_order_by_final_time',
    'finish_human_places_are_frozen',
    'finish_events_final_places_once',
    'finish_leaderboard_single_final_stats',
    'finish_final_table_once',
    'timeout_finalizes_finished_places',
    'timeout_finalize_idempotent',
    'stop_finalizes_partial_finishers',
    'finish_equal_time_tie_breaker',
    'finish_equal_time_tie_breaker_reversed',
    'bots_do_not_shift_human_places',
    'derby_starts_as_derby',
    'derby_does_not_leak_into_race',
    'ready_single_player_does_not_start',
    'ready_single_player_timeout_cancels',
    'ready_disconnect_single_remaining_does_not_start',
    'ready_disconnect_timeout_cancels',
    'ready_two_players_start',
    'time_bonus_announced_in_race',
    'time_bonus_capped_at_minus_30',
    'time_bonus_zero_delta_message',
    'time_bonus_cannot_drop_below_min_finish',
    'penalty_totals_use_signed_format',
    'derby_finish_finalizes_order_without_top',
    'duel_win_not_in_race_leaderboard',
)


def _runtime():
    for name in ('lua53', 'lua54'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class P1S1ServerLuaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')

        cls.temp = tempfile.mkdtemp(prefix='ke-p1-s1-')
        plugin = Path(cls.temp) / 'Resources' / 'Server' / 'KunetskaEvents'
        (plugin / 'runtime').mkdir(parents=True)
        shutil.copy(PLUGIN / 'main.lua', plugin / 'main.lua')
        (plugin / 'admins.txt').write_text('111111\n', encoding='utf-8')
        (plugin / 'finish_point.txt').write_text('0.00|0.00|0.00|15.0|Test Finish\n', encoding='utf-8')
        (plugin / 'active_pool.txt').write_text('covet|Ibishu Covet|base_a\n', encoding='utf-8')
        (plugin / 'settings.txt').write_text(
            'language=ru\n'
            'allow_repair=0\n'
            'repair_mode=disq\n'
            'race_format=sprint\n'
            'random_start=0\n'
            'bomzh_filter=1\n'
            'winter_tires=0\n'
            'ready_check_enabled=0\n'
            'countdown_sec=3\n'
            'finish_timeout=30\n'
            'checkpoints_enabled=0\n'
            'dnf_broken=0\n'
            'powerup_mode=arcade\n'
            'balance_enabled=0\n'
            'finish_radius=15\n',
            encoding='utf-8',
        )

        previous = os.getcwd()
        try:
            os.chdir(cls.temp)
            runtime.execute(HARNESS.read_text(encoding='utf-8'))
            cls.text = str(runtime.globals().results_text)
            cls.failures = int(runtime.globals().results_fail)
            cls.prints = str(runtime.globals().prints_text)
        finally:
            os.chdir(previous)
            shutil.rmtree(cls.temp, ignore_errors=True)

    def test_finish_and_leaderboard(self):
        for name in REQUIRED_PASSES[:12]:
            self.assertIn('PASS ' + name, self.text)

    def test_derby_format_does_not_leak(self):
        for name in ('derby_starts_as_derby', 'derby_does_not_leak_into_race'):
            self.assertIn('PASS ' + name, self.text)

    def test_ready_check_minimum_two_players(self):
        for name in (
            'ready_single_player_does_not_start',
            'ready_single_player_timeout_cancels',
            'ready_disconnect_single_remaining_does_not_start',
            'ready_disconnect_timeout_cancels',
            'ready_two_players_start',
        ):
            self.assertIn('PASS ' + name, self.text)

    def test_time_bonus_and_penalty_signs(self):
        for name in (
            'time_bonus_announced_in_race',
            'time_bonus_capped_at_minus_30',
            'time_bonus_zero_delta_message',
            'time_bonus_cannot_drop_below_min_finish',
            'penalty_totals_use_signed_format',
        ):
            self.assertIn('PASS ' + name, self.text)

    def test_derby_and_duel_leaderboard_isolation(self):
        for name in (
            'derby_finish_finalizes_order_without_top',
            'duel_win_not_in_race_leaderboard',
        ):
            self.assertIn('PASS ' + name, self.text)

    def test_harness_has_no_failures(self):
        self.assertEqual(0, self.failures, self.text + '\n--- prints ---\n' + self.prints)
        self.assertNotIn('FAIL', self.text)


if __name__ == '__main__':
    unittest.main()
