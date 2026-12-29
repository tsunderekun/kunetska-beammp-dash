import importlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'ghost_server_harness.lua'
PLUGIN = ROOT / 'plugins' / 'server' / 'KunetskaEvents'


def _runtime():
    for name in ('lua53', 'lua54'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class GhostServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')

        cls.temp = tempfile.mkdtemp(prefix='ke-ghost-')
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
            'checkpoints_enabled=0\n'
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

    def test_server_uses_12s_ghost_constant(self):
        source = (PLUGIN / 'main.lua').read_text(encoding='utf-8')
        self.assertIn('KE.const.GHOST_SECONDS = 12', source)
        self.assertNotIn('ghost_until = state.race_start_time + 5', source)
        self.assertNotIn('ghost_until or 0, os.time() + 5', source)
        self.assertNotIn('ghost_until or 0, now + 5', source)
        self.assertNotIn('"ke_ghost", tostring(playerID) .. "|5"', source)

    def test_go_ghost_ignores_contact_for_12s(self):
        self.assertIn('PASS go_ghost_ignores_contact_for_12s', self.text)

    def test_recover_broadcasts_ke_ghost_pid_12(self):
        self.assertIn('PASS recover_broadcasts_ke_ghost_pid_12', self.text)
        self.assertIn('PASS recover_ghost_ignores_attack_and_target_12s', self.text)

    def test_checkpoint_repair_ghost_windows(self):
        self.assertIn('PASS checkpoint_edit_broadcasts_ke_ghost_and_ignores_hit', self.text)
        self.assertIn('PASS checkpoint_reset_broadcasts_ke_ghost', self.text)

    def test_two_recoveries_and_reconnect_reset_ghost(self):
        self.assertIn('PASS two_recoveries_ghost_independently', self.text)
        self.assertIn('PASS ghost_reset_on_reconnect_and_stop', self.text)

    def test_derby_ghost_ignores_attacker_and_target(self):
        self.assertIn('PASS derby_ghost_ignores_attacker_and_target', self.text)

    def test_derby_duplicate_pair_report_once(self):
        self.assertIn('PASS derby_duplicate_pair_report_once', self.text)

    def test_derby_shield_spent_only_by_accepted_report(self):
        self.assertIn('PASS derby_shield_spent_only_by_accepted_report', self.text)

    def test_harness_has_no_failures(self):
        self.assertEqual(0, self.failures, self.text + '\n--- prints ---\n' + self.prints)
        self.assertNotIn('FAIL', self.text)


if __name__ == '__main__':
    unittest.main()
