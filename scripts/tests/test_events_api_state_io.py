"""Server runtime file throttling: state.json freshness and players.json cache."""

import importlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / 'plugins' / 'server' / 'KunetskaEvents'
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'state_players_harness.lua'


def _runtime():
    for name in ('lua53', 'lua54'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class StatePlayersHarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')
        temp = tempfile.mkdtemp(prefix='ke-state-players-')
        try:
            plugin = Path(temp) / 'Resources' / 'Server' / 'KunetskaEvents'
            runtime_dir = plugin / 'runtime'
            runtime_dir.mkdir(parents=True)
            shutil.copy(PLUGIN / 'main.lua', plugin / 'main.lua')
            (plugin / 'admins.txt').write_text('111111\n', encoding='utf-8')
            (plugin / 'finish_point.txt').write_text(
                '0.00|0.00|0.00|15.0|Test Finish\n', encoding='utf-8')
            (plugin / 'active_pool.txt').write_text(
                'covet|Ibishu Covet|base_a\n', encoding='utf-8')
            (plugin / 'settings.txt').write_text(
                'language=ru\nallow_repair=0\nrepair_mode=disq\nrace_format=sprint\n'
                'random_start=0\nbomzh_filter=1\nwinter_tires=0\n'
                'ready_check_enabled=0\ncountdown_sec=3\nfinish_timeout=30\n'
                'checkpoints_enabled=0\ndnf_broken=0\npowerup_mode=off\n'
                'balance_enabled=0\nfinish_radius=15\n',
                encoding='utf-8')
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
        finally:
            shutil.rmtree(temp, ignore_errors=True)

    def _passes(self, *names):
        for name in names:
            self.assertIn('PASS ' + name, self.text)
        self.assertEqual(0, self.failures,
                         self.text + '\n--- prints ---\n' + self.prints)
        self.assertNotIn('FAIL', self.text)

    def test_idle_state_and_players_are_not_rewritten_periodically(self):
        self._passes(
            'idle_state_not_rewritten_periodically',
            'idle_players_not_rewritten_when_empty',
            'idle_command_change_writes_once',
            'idle_dirty_cleared_after_write',
            'idle_missing_state_recreated_once',
            'idle_clock_change_writes_once',
            'idle_same_clock_not_rewritten',
            'idle_frozen_clock_not_rewritten',
        )

    def test_players_json_fields_and_identifier_cache(self):
        self._passes(
            'players_json_fields_and_identifiers',
            'players_periodic_refresh_caches_identifiers',
            'players_roster_add_updates_immediately',
            'players_roster_leave_updates_immediately',
            'players_empty_written_once_then_quiet',
        )

    def test_active_phases_keep_state_json_fresh(self):
        self._passes(
            'race_enters_ready_phase',
            'ready_phase_heartbeat_keeps_state_fresh',
            'ready_phase_heartbeat_is_throttled',
            'ready_all_starts_countdown',
            'countdown_state_written_periodically',
            'racing_state_stays_fresh',
        )


if __name__ == '__main__':
    unittest.main()
