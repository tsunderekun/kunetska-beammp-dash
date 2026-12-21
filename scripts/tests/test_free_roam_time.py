"""Server and client checks for free-roam night/dynasty time sync.

The server harness loads the real plugin in a temporary directory and checks
ke_froam_time in free roam, its phase/module gates, throttle, unknown kind and
player. The client harness loads the real extension with mock BeamNG objects
and checks ke_froam_time, the offline local-track fallback, unchanged race
claim-token flow and track dedupe by event id.
"""
import importlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SERVER_HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'free_roam_time_harness.lua'
CLIENT_HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'free_roam_time_client_harness.lua'

SERVER_ENABLED_PASSES = (
    'froam_time_event_registered',
    'froam_disabled_rejects',
    'froam_disabled_rejects_dynasty',
    'unknown_kind_and_player_ignored',
    'froam_night_starts_time_and_track',
    'froam_time_throttled_per_player',
    'froam_night_expires',
    'froam_dynasty_starts_evening_and_track',
    'froam_dynasty_expires',
    'race_phase_rejects_froam_time',
    'duel_rejects_froam_time',
    'froam_can_restart_after_events',
)

SERVER_DISABLED_PASSES = (
    'time_disabled_rejects_night',
    'time_disabled_rejects_dynasty',
)

CLIENT_PASSES = (
    'froam_night_sends_server_time',
    'froam_dynasty_sends_server_time',
    'race_tokens_unchanged',
    'offline_night_local_fallback',
    'offline_dynasty_local_fallback',
    'track_dedupe_by_event_id',
)


def _runtime():
    for name in ('lua54', 'lua53'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class FreeRoamTimeServerTests(unittest.TestCase):
    def _run_server(self, modules_runtime, time_disabled=False):
        runtime = _runtime()
        if runtime is None:
            self.skipTest('lupa with Lua 5.3 or 5.4 is required')
        temp = tempfile.mkdtemp(prefix='ke-froamtime-')
        plugin = Path(temp) / 'Resources' / 'Server' / 'KunetskaEvents'
        (plugin / 'runtime').mkdir(parents=True)
        shutil.copy(ROOT / 'plugins' / 'server' / 'KunetskaEvents' / 'main.lua',
                    plugin / 'main.lua')
        (plugin / 'modules.runtime').write_text(modules_runtime, encoding='utf-8')
        (plugin / 'admins.txt').write_text('111111\n', encoding='utf-8')
        (plugin / 'radars.txt').write_text('', encoding='utf-8')
        (plugin / 'settings.txt').write_text('language=en\n', encoding='utf-8')
        previous = os.getcwd()
        try:
            os.chdir(temp)
            runtime.execute('os.execute = function() return true end')
            if time_disabled:
                runtime.execute('_G.KE_TIME_DISABLED = true')
            runtime.execute(SERVER_HARNESS.read_text(encoding='utf-8'))
            return (str(runtime.globals().results_text),
                    int(runtime.globals().results_fail))
        finally:
            os.chdir(previous)
            shutil.rmtree(temp, ignore_errors=True)

    def test_server_free_roam_time_enabled(self):
        text, failures = self._run_server('time=1\npowerups=1\n')
        self.assertEqual(0, failures, text)
        self.assertNotIn('FAIL', text)
        for name in SERVER_ENABLED_PASSES:
            self.assertIn('PASS ' + name, text)

    def test_server_free_roam_time_disabled_without_time_module(self):
        text, failures = self._run_server('time=0\npowerups=1\n', time_disabled=True)
        self.assertEqual(0, failures, text)
        self.assertNotIn('FAIL', text)
        for name in SERVER_DISABLED_PASSES:
            self.assertIn('PASS ' + name, text)


class FreeRoamTimeClientTests(unittest.TestCase):
    def test_client_free_roam_time_harness(self):
        runtime = _runtime()
        if runtime is None:
            self.skipTest('lupa with Lua 5.3 or 5.4 is required')
        previous = os.getcwd()
        try:
            os.chdir(ROOT)
            runtime.execute(CLIENT_HARNESS.read_text(encoding='utf-8'))
            text = str(runtime.globals().results_text)
            failures = int(runtime.globals().results_fail)
            prints = str(runtime.globals().prints_text)
            self.assertEqual(0, failures, text + '\n--- prints ---\n' + prints)
            self.assertNotIn('FAIL', text)
            for name in CLIENT_PASSES:
                self.assertIn('PASS ' + name, text)
        finally:
            os.chdir(previous)


if __name__ == '__main__':
    unittest.main()
