"""Regression tests for free repair after a complete mechanical breakdown."""
import importlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SERVER_HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'mech_repair_harness.lua'
CLIENT_HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'mech_repair_client_harness.lua'
PLUGIN = ROOT / 'plugins' / 'server' / 'KunetskaEvents'
CLIENT = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'lua' / 'ge' /
          'extensions' / 'kunetskaEvents.lua')
SERVER = PLUGIN / 'main.lua'

SERVER_PASSES = (
    'mech_broken_event_registered',
    'mech_free_reset_penalty_no_penalty',
    'mech_free_paired_edit_no_charge',
    'mech_after_window_next_reset_penalized',
    'mech_free_reset_freeze5_no_freeze',
    'mech_free_reset_checkpoint_no_return',
    'mech_free_reset_disq_not_disqualified',
    'mech_free_reset_derby_no_points',
    'mech_stale_timestamp_not_free',
    'mech_zero_flag_not_free',
    'mech_heartbeat_does_not_rearm_during_window',
    'mech_free_message_english',
    'mech_weird_kind_still_free',
    'mech_new_race_no_inherited_free',
    'mech_helper_window_and_expiry',
    'mech_prepare_settings_fields',
    'mech_settings_validation_defaults',
    'mech_free_repair_off_penalty_charged',
    'mech_free_repair_off_disq_charged',
    'mech_free_repair_off_derby_points_charged',
    'mech_free_repair_command_off_clears_window',
    'mech_free_repair_command_on_restores_free',
    'mech_auto_dnf_delay_commands_validate',
)

CLIENT_PASSES = (
    'mech_report_immediate_and_heartbeat',
    'mech_report_false_once',
    'mech_stop_resets_and_silences',
    'mech_new_prepare_reports_again',
    'mech_detection_command_contract',
    'mech_auto_dnf_13_ticks',
    'mech_auto_dnf_healthy_resets_strikes',
    'mech_auto_dnf_delay_0_immediate',
    'mech_auto_dnf_delay_5_ticks',
    'mech_auto_dnf_delay_15_ticks',
    'mech_auto_dnf_delay_off_never',
    'mech_full_payload_defaults_10_true',
    'mech_short_payload_rejected',
    'mech_free_repair_off_keeps_reporting',
)


def _runtime():
    for name in ('lua54', 'lua53'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class MechRepairServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')

        cls.temp = tempfile.mkdtemp(prefix='ke-mech-repair-')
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
            runtime.execute(SERVER_HARNESS.read_text(encoding='utf-8'))
            cls.text = str(runtime.globals().results_text)
            cls.failures = int(runtime.globals().results_fail)
            cls.prints = str(runtime.globals().prints_text)
        finally:
            os.chdir(previous)
            shutil.rmtree(cls.temp, ignore_errors=True)

    def test_required_passes(self):
        for name in SERVER_PASSES:
            self.assertIn('PASS ' + name, self.text)
        self.assertEqual(0, self.failures,
                         self.text + '\n--- prints ---\n' + self.prints)
        self.assertNotIn('FAIL', self.text)


class MechRepairClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')
        previous = Path.cwd()
        try:
            os.chdir(ROOT)
            runtime.execute(CLIENT_HARNESS.read_text(encoding='utf-8'))
            cls.text = str(runtime.globals().results_text)
            cls.failures = int(runtime.globals().results_fail)
            cls.prints = str(runtime.globals().prints_text)
        finally:
            os.chdir(previous)

    def test_required_passes(self):
        for name in CLIENT_PASSES:
            self.assertIn('PASS ' + name, self.text)
        self.assertEqual(0, self.failures,
                         self.text + '\n--- prints ---\n' + self.prints)
        self.assertNotIn('FAIL', self.text)


class MechRepairStaticTests(unittest.TestCase):
    def test_server_contracts(self):
        server = SERVER.read_text(encoding='utf-8')
        self.assertIn('MP.RegisterEvent("ke_mech_broken", "ke_onMechBroken")', server)
        self.assertIn('function mechanicalBreakRepairFree(playerID, p)', server)
        self.assertIn('p.mech_free_until = now + 2', server)
        edited = server.index('function ke_onVehicleEdited')
        edited_free = server.index('if mechanicalBreakRepairFree(playerID, p) then', edited)
        edited_derby = server.index('if state.mode == "derby" then', edited)
        self.assertLess(edited_free, edited_derby)
        reset = server.index('function ke_onVehicleReset')
        reset_free = server.index('if mechanicalBreakRepairFree(playerID, p) then', reset)
        reset_grace = server.index('if now < (state.grace_until or 0) then return end', reset)
        reset_derby = server.index('if state.mode == "derby" then', reset)
        self.assertLess(reset_free, reset_grace)
        self.assertLess(reset_free, reset_derby)

    def test_client_contracts(self):
        client = CLIENT.read_text(encoding='utf-8')
        self.assertIn('M._autoDnfDelay', client)
        self.assertIn('M._freeMechRepair', client)
        self.assertIn('need = math.max(1, math.ceil(tonumber(delay) / 0.8))', client)
        self.assertIn('if delay == "off" then', client)
        self.assertIn('TriggerServerEvent("ke_mech_broken", "1|" .. kind)', client)
        start = client.index('M._checkMechBroken = function(veh, dt)')
        end = client.index('function M.reportMechBroken', start)
        command = client[start:end]
        self.assertIn("getDevicesByCategory('engine')", command)
        self.assertIn("getDevicesByCategory('gearbox')", command)
        self.assertIn("getDevicesByCategory('shaft')", command)
        self.assertIn('wd.isBroken', command)
        self.assertNotIn('isTireDeflated', command)
        self.assertNotIn('isPunctured', command)

    def test_docs_mention_free_mechanical_repair(self):
        for rel, words in (
            ('docs/events.md', ('бесплатный', '10 секунд')),
            ('docs/en/events.md', ('free', '10 seconds')),
        ):
            text = (ROOT / rel).read_text(encoding='utf-8')
            for word in words:
                self.assertIn(word, text, rel)


if __name__ == '__main__':
    unittest.main()
