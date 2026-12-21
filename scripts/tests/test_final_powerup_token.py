"""Final-Lua regression tests: single-use ke_powerup claim tokens, repair
mode field in ke_prepare, and glyph boundary documentation."""
import importlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'final_powerup_token_harness.lua'
PLUGIN = ROOT / 'plugins' / 'server' / 'KunetskaEvents'
CLIENT = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'lua' / 'ge' /
          'extensions' / 'kunetskaEvents.lua')
SERVER = PLUGIN / 'main.lua'

REQUIRED_PASSES = (
    'no_token_rejected_valid_token_applies',
    'wrong_kind_rejected',
    'replay_token_rejected',
    'foreign_token_rejected_owner_applies',
    'expired_token_rejected',
    'mystery_token_allows_one_draw',
    'mode_change_clears_tokens',
    'new_race_clears_tokens',
    'dummy_shield_token_ignored_freeze_works',
    'shield_token_applied',
    'clear_penalties_token_applied',
    'field_repair_token_blocks_reset',
    'swap_car_token_applied',
    'target_effects_with_tokens',
    'dynasty_and_night_tokens_applied',
    'derby_time_token_applied',
    'derby_rage_token_applied',
    'derby_repair_token_applied',
    'derby_armor_token_applied',
    'shield_token_blocks_derby_hit',
    'repair_mode_prepare_payload',
)


def _runtime():
    for name in ('lua53', 'lua54'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class FinalPowerupTokenServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')

        cls.temp = tempfile.mkdtemp(prefix='ke-final-powerup-')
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


class FinalPowerupTokenStaticTests(unittest.TestCase):
    def test_server_token_and_payload_contracts(self):
        server = SERVER.read_text(encoding='utf-8')
        self.assertIn('p.powerup_tokens[id] = { kind = tostring(kind or ""), expires = now + 30 }', server)
        self.assertIn('if kind ~= entry.kind and entry.kind ~= "mystery" then return end', server)
        self.assertIn('tokens[token] = nil', server)
        self.assertIn('p.powerup_tokens = nil', server)
        self.assertIn('while tokenCount >= 16 do', server)
        self.assertIn('local repairMode = state.repair_mode or (state.allow_repair and "allow" or "disq")', server)
        self.assertIn('local autoDnfDelay = state.auto_dnf_delay or "10"', server)
        self.assertIn('local freeMechFlag = state.free_mech_repair and "1" or "0"', server)
        self.assertIn('local ringLaps = math.max(2, math.min(5, math.floor(tonumber(state.ring_laps) or 3)))', server)
        self.assertIn('state.collision_mode or "off", puFlag, dnfFlag, cpFlag, repairMode,\n        autoDnfDelay, freeMechFlag, ringLaps)', server)

    def test_client_token_and_repair_mode_contracts(self):
        client = CLIENT.read_text(encoding='utf-8')
        self.assertIn('applyPowerup({ type = (kind ~= "" and kind) or pu.type, token = id })', client)
        self.assertIn('M._mysteryToken = pu.token', client)
        self.assertIn('applyPowerup({ type = eff, token = mysteryToken })', client)
        self.assertIn('Ремонт разрешён, но со штрафом', client)
        self.assertIn('Ремонт разрешён, но заморозит на 5 сек', client)
        self.assertIn('Ремонт вернёт на последний чекпоинт', client)
        self.assertIn('2D strokes in [-0.55, 0.55]', client)


if __name__ == '__main__':
    unittest.main()
