import importlib
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'repair_checkpoint_client_harness.lua'
CLIENT = ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'lua' / 'ge' / 'extensions' / 'kunetskaEvents.lua'


def _runtime():
    for name in ('lua54', 'lua53'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class RepairCheckpointClientTests(unittest.TestCase):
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

    def test_repair_checkpoint_resets_matcher_and_telemetry(self):
        expected = (
            'PASS repair_checkpoint_setup_reaches_cp1',
            'PASS repair_checkpoint_teleports_to_last_cp',
            'PASS repair_checkpoint_resets_route_and_protects',
            'PASS repair_checkpoint_route_progress_resets_to_checkpoint',
            'PASS repair_checkpoint_no_false_crash',
            'PASS repair_start_teleports_to_start_and_resets',
            'PASS repair_start_no_false_crash',
        )
        for name in expected:
            self.assertIn(name, self.text)
        self.assertEqual(0, self.failures, self.text + '\n--- prints ---\n' + self.prints)
        self.assertNotIn('FAIL', self.text)

    def test_no_new_top_level_locals(self):
        lines = CLIENT.read_text(encoding='utf-8').splitlines()
        count = sum(1 for line in lines if line.startswith('local '))
        self.assertLessEqual(count, 200)

    def test_repair_uses_shared_teleport_reset(self):
        source = CLIENT.read_text(encoding='utf-8')
        self.assertIn('M._resetAfterTeleport = function(protectSec)', source)
        repair_start = source.index('function M.ke_repair_checkpoint()')
        repair_end = source.index('-- ================= STUCK RECOVERY', repair_start)
        repair_body = source[repair_start:repair_end]
        self.assertGreaterEqual(repair_body.count('M._resetAfterTeleport('), 2)
        self.assertIn('if not lastAt then', source)


if __name__ == '__main__':
    unittest.main()
