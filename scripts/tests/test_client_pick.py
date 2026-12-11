import importlib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'client_pick_harness.lua'


def _runtime():
    for name in ('lua54', 'lua53'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class ClientPickLuaTests(unittest.TestCase):
    def test_random_pickers_always_answer(self):
        runtime = _runtime()
        if runtime is None:
            self.skipTest('lupa with Lua 5.3 or 5.4 is required')

        previous = Path.cwd()
        try:
            # The harness loads the extension by its repository-relative path.
            import os
            os.chdir(ROOT)
            runtime.execute(HARNESS.read_text(encoding='utf-8'))
            text = str(runtime.globals().results_text)
            failures = int(runtime.globals().results_fail)
            expected = [
                'PASS finish_empty_map_answers',
                'PASS finish_empty_map_origin_fallback',
                'PASS finish_diag_logged',
                'PASS start_empty_map_answers',
                'PASS finish_no_origin_none',
                'PASS start_no_origin_none',
                'PASS finish_camera_origin',
                'PASS finish_nearest_node_answers',
                'PASS finish_nearest_node_prefers_ahead',
                'PASS finish_nearest_node_label',
                'PASS finish_nearest_diag',
                'PASS finish_window_pick',
                'PASS finish_relaxed_ring',
                'PASS finish_poi_falls_back_to_road',
                'PASS finish_poi_sphere',
                'PASS finish_one_reply_per_request',
                'PASS start_one_reply_per_request',
                'PASS start_answers_coords',
                'PASS start_dir_toward_finish',
                'PASS start_without_origin_uses_finish',
                'PASS finish_diag_not_spammed',
                'PASS start_diag_not_spammed',
            ]
            for name in expected:
                self.assertIn(name, text)
            self.assertEqual(0, failures, text)
            self.assertNotIn('FAIL', text)
        finally:
            import os
            os.chdir(previous)


if __name__ == '__main__':
    unittest.main()
