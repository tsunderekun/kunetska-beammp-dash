"""Server per-player car picker: mode, protocol v2, turns, window, fallbacks."""

import importlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'car_pick_server_harness.lua'
PLUGIN = ROOT / 'plugins' / 'server' / 'KunetskaEvents'


def _runtime():
    for name in ('lua53', 'lua54'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class CarPickServerHarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')
        temp = tempfile.mkdtemp(prefix='ke-car-pick-server-')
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

    def test_mode_settings_and_commands(self):
        self._passes(
            'car_pick_event_registered',
            'car_pick_constants',
            'default_random_mode_no_picker',
            'command_set_car_pick_player',
            'command_player_enables_picker',
            'command_set_car_pick_random',
            'command_random_disables_picker',
            'command_unknown_mode_ignored',
            'settings_file_player_mode',
            'settings_file_unknown_mode_is_random',
        )

    def test_pool_metadata_and_filters(self):
        self._passes(
            'pool_limit_40_dedupe_sanitize',
            'metadata_and_legacy_parse',
            'picker_autogrants_single_remaining',
            'car_stats_event_before_prepare',
            'winter_picker_only_winter_models',
            'winter_picker_prepare_configs',
            'single_choice_skips_picker',
            'rally_picker_gravel_only_gravel',
            'rally_gravel_prepare_config',
            'rally_picker_asphalt_only_asphalt',
            'rally_asphalt_prepare_config',
        )

    def test_hp_window_and_turns(self):
        self._passes(
            'player_choice_invalid_ignored',
            'window_first_choice_narrows_and_rejects',
            'window_finishes_with_fixed_cards',
            'unknown_hp_first_no_window',
        )

    def test_player_picker_flow(self):
        self._passes(
            'player_start_shows_picker_to_participants',
            'player_picker_waits_before_deadline',
            'player_choice_invalid_ignored',
            'player_choice_accept_hides_chosen',
            'player_choice_updates_remaining_show',
            'player_duplicate_choice_ignored',
            'player_partial_choice_waits',
            'player_all_chosen_starts_countdown',
            'player_prepare_per_model_26_fields',
            'player_race_start_participants_car',
        )

    def test_timeout_and_ready_check(self):
        self._passes(
            'timeout_not_early',
            'timeout_turn_auto_grants_and_passes_turn',
            'timeout_last_turn_finishes_with_cards',
            'timeout_prepare_26_fields',
            'ready_check_defers_picker',
            'ready_partial_still_no_picker',
            'ready_all_starts_picker',
            'ready_picker_survives_old_deadline',
            'ready_picker_finishes_to_countdown',
            'ready_timeout_drops_unready_and_opens_picker',
            'ready_timeout_picker_finishes_two_participants',
        )

    def test_disconnect_and_cancel(self):
        self._passes(
            'disconnect_current_passes_turn_no_autopick',
            'disconnect_current_finishes_remaining',
            'disconnect_non_current_updates_show_keeps_deadline',
            'disconnect_non_current_finishes_remaining',
            'disconnect_chosen_remaining_finishes_picker',
            'disconnect_all_cancels_picker',
            'stop_hides_picker',
            'format_change_cancels_picker',
            'new_start_hides_old_picker_and_new_seq',
            'roll_hides_picker_and_no_show',
            'map_change_clear_finish_hides_picker',
        )

    def test_excluded_modes_and_late_join(self):
        self._passes(
            'roll_player_mode_no_picker',
            'duel_player_mode_no_picker',
            'late_join_player_mode_random_car_prepare',
            'late_join_random_mode_keeps_roulette',
            'late_join_random_mode_sends_roulette',
        )

    def test_frozen_mode_retry_and_cleanup(self):
        self._passes(
            'mode_switch_during_picker_keeps_player_choices',
            'mode_switch_during_picker_applies_next_launch',
            'route_retry_reuses_player_cars_no_picker',
            'clear_car_selection_clears_picker_and_hides',
            'heat_final_final_freezes_player_mode_after_switch',
        )

    def test_heat_final_and_abilities_and_swap(self):
        self._passes(
            'heat_final_heat_picker_cars',
            'heat_final_final_keeps_cars_no_picker',
            'heat_final_final_race_start_cars',
            'heat_final_single_uses_picker',
            'ability_roster_uses_participant_model',
            'ability_use_uses_participant_model',
            'swap_car_updates_participant_car_and_recovery_prepare',
            'random_helpers_no_regression',
        )


if __name__ == '__main__':
    unittest.main()
