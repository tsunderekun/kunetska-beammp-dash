import importlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'fairness_penalty_harness.lua'
PLUGIN = ROOT / 'plugins' / 'server' / 'KunetskaEvents'


def _runtime():
    for name in ('lua53', 'lua54'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class FairnessPenaltyLuaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')

        cls.temp = tempfile.mkdtemp(prefix='ke-fairness-')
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
            'finish_timeout=120\n'
            'checkpoints_enabled=1\n'
            'dnf_broken=0\n'
            'powerup_mode=off\n'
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

    def _passes(self, *names):
        for name in names:
            self.assertIn('PASS ' + name, self.text)

    def test_cp_total_and_checkpoint_sequence(self):
        self._passes(
            'race_reaches_racing',
            'cp_total_accept_countdown',
            'cp_total_reject_non_participant',
            'cp_total_reject_malformed',
            'cp_total_accept_racing',
            'cp_total_reject_idle',
            'cp_sequence_duplicate_ignored',
            'cp_skip_cut_penalty',
            'cp_skip_penalty_cap_60',
        )

    def test_ke_cut_and_arrived(self):
        self._passes(
            'ke_cut_penalty_and_throttle',
            'cut_repeated_finish_attempt_no_double',
            'arrived_incomplete_cp_rejected',
            'arrived_rejection_no_finish_order',
            'arrived_after_cut_no_double',
            'cut_arrived_after_ke_cut_no_double',
            'arrived_without_cp_total_allowed',
            'honest_finish_with_penalty',
        )

    def test_nodegrabber_and_route_jump(self):
        self._passes(
            'nodegrab_first_penalty',
            'nodegrab_throttle',
            'nodegrab_second_penalty',
            'nodegrab_third_disq',
            'nodegrab_ignored_outside_racing',
            'nodegrab_works_in_drag_format',
            'pos_normal_decrement_accepted',
            'pos_route_jump_penalized',
            'pos_route_jump_no_repeat',
            'pos_backward_move_no_penalty',
            'pos_jump_in_grace_no_penalty',
            'pos_route_jump_limit_zero_single_penalty',
            'pos_route_jump_cut_off_mode_logs_only',
            'pos_route_jump_drag_format_no_penalty',
            'pos_route_jump_derby_no_penalty',
        )

    def test_formats_do_not_get_cut_penalty(self):
        self._passes(
            'drag_format_no_cut_penalty',
            'derby_no_cut_penalty',
            'rally_gets_cut_penalty',
        )

    def test_fairness_settings_and_commands(self):
        self._passes(
            'fairness_config_defaults_request',
            'fairness_config_req_rejects_offline',
            'fairness_settings_loaded',
            'fairness_settings_clamped',
            'fairness_commands_cut',
            'fairness_commands_drag',
        )

    def test_cut_modes_custom_penalty_and_disq(self):
        self._passes(
            'cut_off_finish_allowed_no_penalty',
            'cut_off_gap_logs_only',
            'cut_custom_penalty_limit_dq',
            'cut_disq_blocks_more_penalties',
            'cut_penalty_custom_cap',
            'cut_disq_mode_immediate',
            'cut_disq_mode_checkpoint_gap',
        )

    def test_sector_and_offroute_detection(self):
        self._passes(
            'sector_short_dt_ignored',
            'sector_too_fast_penalty',
            'sector_gap_priority_single_violation',
            'sector_too_fast_disq',
            'sector_too_fast_off',
            'sector_base_reset_after_route_jump',
            'offroute_penalty_and_detail',
            'offroute_throttled',
            'offroute_repeats_after_throttle',
            'offroute_off_mode_logs_only',
            'offroute_disq_mode',
            'offroute_ignored_outside_racing',
            'offroute_then_checkpoint_gap_single_penalty',
            'cut_since_cp_resets_after_checkpoint',
            'offroute_then_normal_checkpoint_no_double',
            'offroute_then_ke_cut_no_double',
            'offroute_then_arrived_reduces_missing',
            'offroute_then_arrived_missing_zero_no_double',
        )

    def test_repair_and_recover_teleport_protection(self):
        self._passes(
            'repair_checkpoint_race_ready',
            'repair_checkpoint_route_jump_ignored',
            'repair_checkpoint_protection_expires',
            'repair_checkpoint_sector_fast_ignored',
            'recover_route_jump_ignored',
            'checkpoint_realign_route_and_sector_baseline',
            'checkpoint_realign_baseline_holds',
            'penalty_reset_route_jump_ignored',
        )

    def test_drag_modes_and_custom_limits(self):
        self._passes(
            'drag_off_nodegrab_ignored',
            'drag_off_route_jump_accepted',
            'drag_disq_mode_immediate',
            'drag_disq_route_jump_not_disq',
            'drag_custom_penalty_limit_dq',
            'drag_limit_zero_no_dq',
        )

    def test_harness_has_no_failures(self):
        self.assertEqual(0, self.failures, self.text + '\n--- prints ---\n' + self.prints)
        self.assertNotIn('FAIL', self.text)

    def test_dashboard_accepts_drag_incident(self):
        journal = (ROOT / 'dashboard' / 'events_journal.py').read_text(encoding='utf-8')
        self.assertIn("'drag'", journal)
        self.assertIn(
            "_INCIDENT_KINDS = ('contact', 'reset', 'dq', 'cut', 'drag', 'incident')",
            journal)
        p0 = (ROOT / 'dashboard' / 'static' / 'js' / 'p0.js').read_text(encoding='utf-8')
        self.assertIn("drag: 'Ctrl-драг'", p0)
        html = (ROOT / 'dashboard' / 'templates' / 'index.html').read_text(encoding='utf-8')
        self.assertIn('<option value="drag">Ctrl-драг</option>', html)


if __name__ == '__main__':
    unittest.main()
