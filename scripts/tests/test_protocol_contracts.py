"""Wire protocol contracts: server builders and client parsers stay in sync.

Calls the real server payload builders (ke_prepare, wire item, ke_car_vote,
ke_car_pick v2) and feeds the produced strings (plus truncated/corrupted
variants) into the real client extension parser. Field-count drift or a
missing client rejection makes this test fail immediately.
"""

import importlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / 'plugins' / 'server' / 'KunetskaEvents'
CLIENT_LUA = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'lua' / 'ge' /
              'extensions' / 'kunetskaEvents.lua')
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'protocol_contracts_harness.lua'


def _runtime():
    for name in ('lua53', 'lua54'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class ProtocolContractsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')
        temp = tempfile.mkdtemp(prefix='ke-protocol-contracts-')
        try:
            plugin = Path(temp) / 'Resources' / 'Server' / 'KunetskaEvents'
            runtime_dir = plugin / 'runtime'
            runtime_dir.mkdir(parents=True)
            shutil.copy(PLUGIN / 'main.lua', plugin / 'main.lua')
            shutil.copy(CLIENT_LUA, Path(temp) / 'kunetskaEvents.lua')
            (plugin / 'admins.txt').write_text('111111\n', encoding='utf-8')
            (plugin / 'finish_point.txt').write_text(
                '0.00|0.00|0.00|15.0|Test Finish\n', encoding='utf-8')
            (plugin / 'active_pool.txt').write_text(
                'covet|Ibishu Covet|cfg_a|150\nhopper|SBR Hopper|cfg_b|300\n',
                encoding='utf-8')
            (plugin / 'settings.txt').write_text(
                'language=ru\nallow_repair=0\nrepair_mode=disq\nrace_format=sprint\n'
                'random_start=0\nready_check_enabled=0\ncountdown_sec=3\n'
                'finish_timeout=30\ncheckpoints_enabled=0\ndnf_broken=0\n'
                'powerup_mode=off\nbalance_enabled=0\nfinish_radius=15\n',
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

    def test_server_payload_field_counts(self):
        self._passes(
            'server_helpers_available',
            'car_pool_hp_for_active_pool',
            'ke_prepare_has_26_fields',
            'wire_item_has_12_fields',
            'car_vote_payload_12_header_and_items',
            'car_vote_header_token_count',
            'car_pick_payload_v2_9_header_and_items',
            'car_pick_personal_acting_flag',
        )

    def test_ke_prepare_golden_examples(self):
        self._passes(
            'ke_prepare_golden_sprint',
            'ke_prepare_golden_ring_repair_freeze5',
            'ke_prepare_golden_derby_no_start',
            'ke_prepare_golden_drag_penalty',
            'ke_prepare_golden_duel',
        )

    def test_client_accepts_generated_payloads(self):
        self._passes(
            'client_accepts_server_prepare',
            'client_car_stats_override_intro_power',
            'client_car_stats_ignores_malformed',
            'client_parses_golden_ring_prepare',
            'client_parses_golden_derby_prepare',
            'client_parses_golden_drag_prepare',
            'client_parses_golden_duel_prepare',
            'client_ignores_prepare_field9_repair_flag',
            'client_accepts_server_car_vote',
            'client_car_vote_personal_my_vote_empty',
            'client_accepts_server_car_pick',
            'client_car_pick_acting_false_for_waiting_player',
        )

    def test_client_rejects_malformed_packets(self):
        self._passes(
            'client_rejects_prepare_25_fields',
            'client_vote_rejects_item_11_fields',
            'client_vote_rejects_item_13_fields',
            'client_vote_rejects_extra_pipe_item',
            'client_vote_rejects_empty_items',
            'client_vote_rejects_empty_tilde_items',
            'client_vote_rejects_only_tildes',
            'client_vote_rejects_missing_items_token',
            'client_vote_rejects_seq_minus_one',
            'client_vote_rejects_seq_bad_chars',
            'client_vote_rejects_seq_empty',
            'client_vote_ignores_empty_tilde_chunks',
            'client_pick_rejects_item_11_fields',
            'client_pick_rejects_item_13_fields',
            'client_pick_rejects_extra_pipe_item',
            'client_pick_rejects_empty_items',
            'client_pick_rejects_empty_tilde_items',
            'client_pick_rejects_missing_items_token',
            'client_pick_rejects_seq_minus_one',
            'client_pick_rejects_seq_bad_chars',
            'client_pick_rejects_seq_empty',
            'client_pick_drops_broken_items_keeps_valid',
        )


if __name__ == '__main__':
    unittest.main()
