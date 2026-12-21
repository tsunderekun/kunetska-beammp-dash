import importlib
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'client_fixes_harness.lua'
CLIENT = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'lua' / 'ge' /
          'extensions' / 'kunetskaEvents.lua')


def _runtime():
    for name in ('lua54', 'lua53'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class ClientFixesTests(unittest.TestCase):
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

    def test_client_fixes_harness(self):
        expected = (
            'PASS finish_sends_arrived_once',
            'PASS finish_arrived_retries_after_reset',
            'PASS finish_arrived_flag_cleared_on_go',
            'PASS crash_real_sudden_stop_still_detected',
            'PASS crash_no_false_positive_nitro',
            'PASS crash_no_false_positive_boost',
            'PASS crash_no_false_positive_trampoline',
            'PASS crash_no_false_positive_field_repair',
            'PASS player_hit_reports_relative_speed',
            'PASS refuel_glyph_mapped',
            'PASS target_fire_trusts_one_second',
            'PASS target_fire_defaults_missing_duration',
            'PASS target_debuff_does_not_echo_server_announcement',
            'PASS bot_halts_on_race_stop',
            'PASS bot_restarts_next_race',
            'PASS bot_keeps_driving_after_local_finish',
            'PASS bot_halts_and_clears_on_end_mission',
            'PASS powerup_granted_token_forwarded',
            'PASS powerup_tokens_forwarded_all_branches',
            'PASS legacy_grant_without_token_local_boost',
            'PASS mystery_token_deferred_effect',
            'PASS mystery_token_cleared_on_stop',
            'PASS repair_message_allow',
            'PASS repair_message_penalty',
            'PASS repair_message_freeze5',
            'PASS repair_message_checkpoint',
            'PASS repair_message_disq_and_legacy_fallback',
            'PASS pickup_glyph_bounds_documented',
        )
        for name in expected:
            self.assertIn(name, self.text)
        self.assertEqual(0, self.failures,
                         self.text + '\n--- prints ---\n' + self.prints)
        self.assertNotIn('FAIL', self.text)

    def test_no_new_top_level_locals(self):
        lines = CLIENT.read_text(encoding='utf-8').splitlines()
        count = sum(1 for line in lines if line.startswith('local '))
        self.assertLessEqual(count, 200)

    def test_client_source_contracts(self):
        source = CLIENT.read_text(encoding='utf-8')
        # Finish guard and relative-speed payload.
        self.assertIn('if localFinished then return end', source)
        self.assertIn('M._arrivedSent = true', source)
        self.assertIn('M._resetCrashSampler(5.0)', source)
        self.assertIn('hitRelSpeed * 3.6', source)
        self.assertNotIn('spd * 3.6', source)
        # Refuel pictogram, positive target-fire duration, and safe bot halt.
        self.assertIn('refuel = "canister"', source)
        self.assertIn('canister = {', source)
        self.assertIn('if not durSec or durSec <= 0 then durSec = FIRE_DURATION end', source)
        self.assertNotIn('durSec < 2', source)
        self.assertIn('if not localFinished and M._botHalt then M._botHalt() end', source)
        # Target sabotage does not echo the server's own chat announcement.
        self.assertIn('if TriggerServerEvent and not noReport then', source)
        self.assertIn('applyTimedDebuff(kind, L("ТЕБЕ ПОДЛОЖИЛИ: ", "SABOTAGE: "), tonumber(dur), true)',
                      source)

    def test_player_hit_payload_format_unchanged(self):
        source = CLIENT.read_text(encoding='utf-8')
        start = source.index('local function checkPlayerCollision')
        end = source.index('local pushRaceIntro', start)
        block = source[start:end]
        self.assertIn(
            'TriggerServerEvent("ke_player_hit", string.format("%.0f|%s", hitRelSpeed * 3.6,',
            block)
        self.assertIn(
            'ownerPid and tostring(ownerPid) or "-1"', block)


if __name__ == '__main__':
    unittest.main()
