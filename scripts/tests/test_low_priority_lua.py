"""Low-priority Lua message/log fixes: trap prefix, ready-check chat, panel
vote cancellation text and removal of the vehicle-edit diagnostic print."""
import importlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'low_priority_lua_harness.lua'
PLUGIN = ROOT / 'plugins' / 'server' / 'KunetskaEvents'
SERVER = PLUGIN / 'main.lua'
CLIENT = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'lua' / 'ge' /
          'extensions' / 'kunetskaEvents.lua')

REQUIRED_PASSES = (
    'mixed_trap_prefix_neutral',
    'hardcore_trap_prefix_kept',
    'ready_all_ready_announced',
    'ready_disconnect_all_ready_announced',
    'panel_stop_cancels_ready_check_clearly',
    'panel_ready_toggle_cancel_clear',
    'panel_start_cancels_race_vote_clearly',
    'vehicle_edit_diag_print_removed',
    'map_change_cancels_race_vote_clearly',
    'map_change_cancels_map_vote_clearly',
)


def _runtime():
    for name in ('lua54', 'lua53'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class LowPriorityLuaStaticTests(unittest.TestCase):
    def setUp(self):
        self.server = SERVER.read_text(encoding='utf-8')
        self.client = CLIENT.read_text(encoding='utf-8')

    def test_server_trap_prefix_depends_on_mode(self):
        start = self.server.index('function ke_onDebuffHit(')
        end = self.server.index('function ke_onMysteryUsed(', start)
        block = self.server[start:end]
        self.assertIn('state.powerup_mode == "hardcore"', block)
        self.assertIn('[ХАРДКОР]', block)
        self.assertIn('[ЛОВУШКА]', block)
        self.assertIn('[TRAP]', block)

    def test_server_vehicle_edit_diag_print_removed(self):
        self.assertNotIn('vehicle edit id: ', self.server)
        self.assertNotIn('botRacer.vehDiag', self.server)
        self.assertIn('function ke_onVehicleEdited(playerID, vehID, data)', self.server)
        self.assertIn('if not isRaceCarEvent(playerID, vehID) then return end', self.server)

    def test_server_ready_check_and_panel_messages(self):
        self.assertIn('Все готовы (%d/%d) — старт!', self.server)
        self.assertIn('Everyone is ready (%d/%d) — starting!', self.server)
        self.assertIn('Проверка готовности отменена из дашборда.', self.server)
        self.assertIn('Голосование за заезд отменено: запускается заезд.', self.server)
        self.assertIn('Голосование за заезд отменено: карта меняется из дашборда.', self.server)
        self.assertIn('Голосование за смену карты отменено: карта меняется из дашборда.', self.server)

    def test_client_target_debuff_does_not_echo(self):
        start = self.client.index('local function notifyDebuff(')
        end = self.client.index('local function launchCar(', start)
        block = self.client[start:end]
        self.assertIn('not noReport', block)
        target_start = self.client.index('local function onTargetDebuff(')
        target_end = self.client.index('local function onShieldBreak(', target_start)
        target_block = self.client[target_start:target_end]
        self.assertIn(
            'notifyDebuff(L("ПОДЖОГ", "FIRE"), L("Кто-то поджёг твою машину! Потухнет через " .. durSec .. " сек.", "Someone set your car on fire! It burns out in " .. durSec .. " s."), true)',
            target_block)
        self.assertIn(
            'notifyDebuff(L("ПРОКОЛ КОЛЕСА", "FLAT TIRE"), L("Кто-то проколол тебе колесо!", "Someone flattened your tire!"), true)',
            target_block)
        self.assertIn(
            'applyTimedDebuff(kind, L("ТЕБЕ ПОДЛОЖИЛИ: ", "SABOTAGE: "), tonumber(dur), true)',
            target_block)


class LowPriorityServerLuaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')

        cls.temp = tempfile.mkdtemp(prefix='ke-low-prio-')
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


if __name__ == '__main__':
    unittest.main()
