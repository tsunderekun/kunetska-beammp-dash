import importlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'server_guard_harness.lua'


def _runtime():
    for name in ('lua53', 'lua54'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class ServerGuardLuaTests(unittest.TestCase):
    def test_client_event_guards(self):
        runtime = _runtime()
        if runtime is None:
            self.skipTest('lupa with Lua 5.3 or 5.4 is required')

        temp = tempfile.mkdtemp(prefix='ke-guard-')
        plugin = Path(temp) / 'Resources' / 'Server' / 'KunetskaEvents'
        plugin.mkdir(parents=True)
        shutil.copy(ROOT / 'plugins' / 'server' / 'KunetskaEvents' / 'main.lua', plugin / 'main.lua')
        (plugin / 'admins.txt').write_text('111111\n', encoding='utf-8')
        (plugin / 'radars.txt').write_text('1|Test camera|0|0|0|15|0|\n', encoding='utf-8')
        (plugin / 'finish_point.txt').write_text('0.00|0.00|0.00|15.0|test\n', encoding='utf-8')

        try:
            os.makedirs('/tmp', exist_ok=True)
        except OSError:
            pass
        for name in ('kunetska_events_state.json', 'kunetska_radar_stats.json',
                     'kunetska_events_cmd.txt', 'kunetska_events.ndjson'):
            try:
                os.remove(os.path.join('/tmp', name))
            except OSError:
                pass

        previous = os.getcwd()
        try:
            os.chdir(temp)
            runtime.execute(HARNESS.read_text(encoding='utf-8'))
            text = str(runtime.globals().results_text)
            failures = int(runtime.globals().results_fail)
            self.assertIn('PASS admin_listed_owner', text)
            self.assertIn('PASS radar_first_allowed', text)
            self.assertIn('PASS early_finish_rejected', text)
            self.assertIn('PASS normal_finish_recorded', text)
            self.assertGreaterEqual(text.count('PASS '), 18, text)
            self.assertEqual(0, failures, text)
            self.assertNotIn('FAIL', text)
        finally:
            os.chdir(previous)
            shutil.rmtree(temp, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
