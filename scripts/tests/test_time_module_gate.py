"""Disabled time module must not revive night/evening timers or broadcasts."""

import importlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'time_module_gate_harness.lua'


def _runtime():
    for name in ('lua53', 'lua54'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class TimeModuleGateTests(unittest.TestCase):
    def test_disabled_time_ignores_stale_night_events(self):
        runtime = _runtime()
        if runtime is None:
            self.skipTest('lupa with Lua 5.3 or 5.4 is required')
        temp = tempfile.mkdtemp(prefix='ke-timegate-')
        plugin = Path(temp) / 'Resources' / 'Server' / 'KunetskaEvents'
        (plugin / 'runtime').mkdir(parents=True)
        shutil.copy(ROOT / 'plugins' / 'server' / 'KunetskaEvents' / 'main.lua',
                    plugin / 'main.lua')
        (plugin / 'modules.runtime').write_text('time=0\n', encoding='utf-8')
        (plugin / 'admins.txt').write_text('111111\n', encoding='utf-8')
        (plugin / 'radars.txt').write_text('', encoding='utf-8')
        (plugin / 'settings.txt').write_text('language=ru\n', encoding='utf-8')
        future = 9999999999
        (plugin / 'runtime' / 'night.txt').write_text(
            f'{future}|12:00|old-night\n', encoding='utf-8')
        (plugin / 'runtime' / 'evening.txt').write_text(
            f'{future}|12:00|old-evening\n', encoding='utf-8')

        previous = os.getcwd()
        try:
            os.chdir(temp)
            runtime.execute('os.execute = function() return true end')
            runtime.execute(HARNESS.read_text(encoding='utf-8'))
            text = str(runtime.globals().results_text)
            self.assertEqual(0, int(runtime.globals().results_fail), text)
            for name in (
                'stale_time_files_removed',
                'stale_track_broadcasts_absent',
            ):
                self.assertIn('PASS ' + name, text)
        finally:
            os.chdir(previous)
            shutil.rmtree(temp, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
