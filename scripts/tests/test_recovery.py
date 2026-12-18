import importlib
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'recovery_harness.lua'
PLUGIN = ROOT / 'plugins' / 'server' / 'KunetskaEvents'


def _runtime():
    for name in ('lua53', 'lua54'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class RecoveryLuaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')

        cls.temp = tempfile.mkdtemp(prefix='ke-recovery-')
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
            cls.state_first = str(runtime.globals().state_json_after_first)
            cls.state_second = str(runtime.globals().state_json_after_second)
        finally:
            os.chdir(previous)
            shutil.rmtree(cls.temp, ignore_errors=True)

    def _passes(self, *names):
        for name in names:
            self.assertIn('PASS ' + name, self.text)

    def test_recover_racing_accept_and_cooldown(self):
        self._passes(
            'recover_event_registered',
            'race_reaches_racing',
            'recover_ok_first',
            'recover_state_fields_first',
            'recover_no_incidents_first',
            'recover_cooldown_denied',
            'recover_ok_after_cooldown',
        )

    def test_recover_rejections(self):
        self._passes(
            'recover_non_participant_denied',
            'recover_after_dnf_denied',
            'recover_after_finish_denied',
            'recover_countdown_denied',
            'recover_idle_denied',
        )

    def test_recover_works_in_formats(self):
        self._passes(
            'recover_works_in_drag_format',
            'recover_works_in_derby_format',
            'recover_works_in_rally_format',
        )

    def test_state_json_is_valid_and_counts_recoveries(self):
        for raw, expected in ((self.state_first, 1), (self.state_second, 2)):
            data = json.loads(raw)
            self.assertEqual('racing', data['phase'])
            part = next(p for p in data['participants'] if p['pid'] == 0)
            self.assertEqual(expected, part['recoveries'])
            self.assertEqual(0, part['penalty_sec'])
            self.assertEqual(0, part['resets'])
            self.assertEqual(0, part['drag_violations'])
            self.assertEqual(0, part['cut_count'])
            self.assertEqual(0, part['repair_points'])
            self.assertFalse(part['disq'])
            self.assertIsNone(part['dq_reason'])

    def test_harness_has_no_failures(self):
        self.assertEqual(0, self.failures, self.text + '\n--- prints ---\n' + self.prints)
        self.assertNotIn('FAIL', self.text)


if __name__ == '__main__':
    unittest.main()
