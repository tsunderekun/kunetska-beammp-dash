import importlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from dashboard import p0_backend as backend

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'p2_server_harness.lua'
PLUGIN = ROOT / 'plugins' / 'server' / 'KunetskaEvents'

REQUIRED_PASSES = (
    'dnf_sets_flag_and_keeps_live_disq',
    'race_end_marks_dnf_and_dq_separately',
    'race_finish_emits_dnf_false',
    'chat_dnf_command_marks_dnf',
    'random_finish_retries_next_candidate',
    'random_finish_ignores_stale_reply',
    'random_finish_sets_finish_and_launches',
    'random_finish_exhausts_without_change',
    'removed_finish_commands_ignored',
    'send_start_valid_payload_used',
    'send_start_invalid_payloads_fall_back',
    'send_pos_label_sanitized_and_truncated',
    'send_pos_invalid_coords_rejected',
    'send_pos_invalid_coords_exhausted_falls_back',
    'potato_commands_removed_noop_in_heat_intermission',
    'heat_final_still_starts_after_removed_potato_commands',
    'auth_role_aliases_bypass_whitelist',
    'auth_identifiers_fallback_by_name',
    'auth_fallback_without_api_is_safe',
    'admin_role_normalized',
    'countdown_selection_blocks_late_join',
    'countdown_without_selection_allows_late_join',
    'finish_rejected_too_fast_event',
    'finish_accepted_after_min_time_no_reject',
    'finish_rejected_checkpoints_event',
    'finish_rejected_cut_event',
    'derby_finish_no_reject_event',
)


def _runtime():
    for name in ('lua53', 'lua54'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class P2ServerLuaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')

        cls.temp = tempfile.mkdtemp(prefix='ke-p2-server-')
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
            'bomzh_filter=0\n'
            'winter_tires=0\n'
            'ready_check_enabled=0\n'
            'countdown_sec=3\n'
            'finish_timeout=30\n'
            'checkpoints_enabled=0\n'
            'dnf_broken=0\n'
            'powerup_mode=off\n'
            'balance_enabled=0\n'
            'reset_limit=2\n'
            'finish_radius=15\n',
            encoding='utf-8',
        )

        previous = os.getcwd()
        try:
            os.chdir(cls.temp)
            if os.name == 'nt':
                runtime.execute('os.execute = function() return true end')
            runtime.execute(HARNESS.read_text(encoding='utf-8'))
            cls.text = str(runtime.globals().results_text)
            cls.failures = int(runtime.globals().results_fail)
            cls.prints = str(runtime.globals().prints_text)
        finally:
            os.chdir(previous)
            shutil.rmtree(cls.temp, ignore_errors=True)

    def test_required_passes(self):
        for name in REQUIRED_PASSES:
            self.assertIn('PASS ' + name, self.text)
        self.assertGreaterEqual(self.text.count('PASS '), len(REQUIRED_PASSES), self.text)

    def test_harness_has_no_failures(self):
        self.assertEqual(0, self.failures, self.text + '\n--- prints ---\n' + self.prints)
        self.assertNotIn('FAIL', self.text)


class P2BackendResultTests(unittest.TestCase):
    def test_upsert_result_reads_dnf_and_disq(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'history.db')
            backend._init_db(db)
            with backend._connect(db) as conn:
                backend._process_event(conn, {'type': 'race_start', 'ts': 100, 'data': {
                    'race_id': 'p2-results', 'mode': 'race', 'format': 'sprint',
                    'car': 'Test car', 'track': 'Test track',
                    'participants': [{'pid': 1, 'name': 'A'}, {'pid': 2, 'name': 'B'},
                                     {'pid': 3, 'name': 'C'}],
                }})
                backend._process_event(conn, {'type': 'race_end', 'ts': 200, 'data': {
                    'race_id': 'p2-results', 'reason': 'all_finished', 'results': [
                        {'pid': 1, 'name': 'A', 'place': None, 'time': 0,
                         'dnf': True, 'disq': False},
                        {'pid': 2, 'name': 'B', 'place': None, 'time': 0,
                         'dnf': False, 'disq': True},
                        {'pid': 3, 'name': 'C', 'place': 1, 'time': 60,
                         'dnf': False, 'disq': False},
                    ],
                }})
                rows = {
                    row['pid']: (row['dnf'], row['disq'])
                    for row in conn.execute(
                        'SELECT pid,dnf,disq FROM race_results WHERE race_id=?',
                        ('p2-results',))
                }
        self.assertEqual(rows[1], (1, 0))
        self.assertEqual(rows[2], (0, 1))
        self.assertEqual(rows[3], (0, 0))


if __name__ == '__main__':
    unittest.main()
