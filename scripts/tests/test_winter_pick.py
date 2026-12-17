import importlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'winter_pick_harness.lua'
PLUGIN = ROOT / 'plugins' / 'server' / 'KunetskaEvents'


def _runtime():
    for name in ('lua53', 'lua54'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class WinterPickHarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')

        cls.temp = tempfile.mkdtemp(prefix='ke-winter-pick-')
        plugin = Path(cls.temp) / 'Resources' / 'Server' / 'KunetskaEvents'
        (plugin / 'runtime').mkdir(parents=True)
        shutil.copy(PLUGIN / 'main.lua', plugin / 'main.lua')
        (plugin / 'admins.txt').write_text('111111\n', encoding='utf-8')
        (plugin / 'finish_point.txt').write_text('0.00|0.00|0.00|15.0|Test Finish\n', encoding='utf-8')
        (plugin / 'active_pool.txt').write_text(
            'covet|Ibishu Covet|base_a,ke_winter_base_a\n', encoding='utf-8')
        (plugin / 'settings.txt').write_text(
            'language=ru\n'
            'allow_repair=0\n'
            'repair_mode=disq\n'
            'race_format=sprint\n'
            'random_start=0\n'
            'bomzh_filter=1\n'
            'winter_tires=1\n'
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
        finally:
            os.chdir(previous)
            shutil.rmtree(cls.temp, ignore_errors=True)

    def _passes(self, *names):
        for name in names:
            self.assertIn('PASS ' + name, self.text)

    def test_normal_pick_winter_toggle(self):
        self._passes(
            'winter_on_picks_winter_config',
            'winter_off_picks_normal_config',
            'winter_prefix_case_insensitive',
            'set_winter_tires_command',
        )

    def test_fallbacks_keep_race_starting(self):
        self._passes(
            'winter_on_falls_back_to_normal',
            'winter_off_falls_back_to_original',
        )

    def test_rally_surface_with_winter_filter(self):
        self._passes(
            'rally_winter_on_matches_surface',
            'rally_winter_off_matches_surface',
        )

    def test_harness_has_no_failures(self):
        self.assertEqual(0, self.failures, self.text + '\n--- prints ---\n' + self.prints)
        self.assertNotIn('FAIL', self.text)


if __name__ == '__main__':
    unittest.main()
