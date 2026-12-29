import importlib
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'ghost_client_harness.lua'
CLIENT = ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'lua' / 'ge' / 'extensions' / 'kunetskaEvents.lua'


def _runtime():
    for name in ('lua54', 'lua53'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class GhostClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')
        previous = Path.cwd()
        try:
            os.chdir(ROOT)
            runtime.execute(HARNESS.read_text(encoding='utf-8'))
            cls.text = str(runtime.globals().results_text)
            cls.failures = int(runtime.globals().results_fail)
            cls.prints = str(runtime.globals().prints_text)
        finally:
            os.chdir(previous)

    def test_go_ghosts_own_and_local_vehicles_for_12s(self):
        for name in ('go_ghosts_own_and_local_vehicles', 'go_ghost_expires_after_12s'):
            self.assertIn('PASS ' + name, self.text)

    def test_recover_and_repair_checkpoint_ghost_own_12s(self):
        for name in (
            'recover_ghosts_own_for_12s',
            'repair_checkpoint_ghosts_own_for_12s',
        ):
            self.assertIn('PASS ' + name, self.text)

    def test_two_ghost_targets_expire_and_clear_independently(self):
        for name in (
            'two_ghost_targets_expire_independently',
            'two_ghost_targets_cleared_on_stop_reconnect_prepare',
        ):
            self.assertIn('PASS ' + name, self.text)

    def test_server_ghost_event_targets_pid(self):
        self.assertIn('PASS ke_ghost_targets_pid_for_12s', self.text)
        self.assertIn('PASS ke_ghost_uses_payload_duration', self.text)
        self.assertIn('PASS ke_ghost_fallback_12s', self.text)

    def test_cleanup_on_stop_disq_endmission_prepare(self):
        self.assertIn('PASS stop_disq_endmission_prepare_clear_ghost', self.text)

    def test_collision_suppressed_while_ghosted(self):
        for name in (
            'recover_ghost_suppresses_hit_until_expiry',
            'derby_ghost_suppresses_hit_until_expiry',
        ):
            self.assertIn('PASS ' + name, self.text)

    def test_client_uses_queue_object_fast_lua_and_registers_ke_ghost(self):
        source = CLIENT.read_text(encoding='utf-8')
        self.assertIn('be:queueObjectFastLua(vid, lua)', source)
        self.assertIn('"obj:setGhostEnabled(true)"', source)
        self.assertIn('"obj:setGhostEnabled(false)"', source)
        self.assertIn('addSafeHandler("ke_ghost", M.ke_ghost)', source)
        self.assertIn('function M.ke_ghost(raw)', source)
        self.assertIn('M._ghostSeconds = 12', source)
        self.assertNotIn('M._ghostAll(5)', source)
        self.assertNotIn('M._ghostOwn(5)', source)
        lines = source.splitlines()
        self.assertLessEqual(sum(1 for line in lines if line.startswith('local ')), 200)

    def test_harness_has_no_failures(self):
        self.assertEqual(0, self.failures, self.text + '\n--- prints ---\n' + self.prints)
        self.assertNotIn('FAIL', self.text)


if __name__ == '__main__':
    unittest.main()
