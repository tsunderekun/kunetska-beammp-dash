"""Client-side car vote protocol (car_pick_mode=vote): Lua harness plus wiring checks."""

import importlib
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'car_vote_client_harness.lua'
CLIENT_LUA = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'lua' / 'ge' /
              'extensions' / 'kunetskaEvents.lua')
MODSCRIPT = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'scripts' /
             'KunetskaEvents' / 'modScript.lua')

CLIENT_PASSES = (
    'car_vote_show_parses_fields',
    'car_vote_rounds_and_new_seq_reset',
    'car_vote_counts_and_blind',
    'car_vote_clamps_fields',
    'car_vote_invalid_and_empty_hides',
    'car_vote_wire_payloads',
    'car_vote_state_hide_and_deadline',
    'car_vote_expiry',
    'car_vote_hud_ready_reemits_active',
    'car_vote_lifecycle_cleanup',
    'car_vote_global_bridge',
)


def _runtime():
    for name in ('lua54', 'lua53'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class CarVoteClientHarnessTests(unittest.TestCase):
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
        finally:
            os.chdir(previous)

    def test_required_client_passes(self):
        for name in CLIENT_PASSES:
            with self.subTest(name=name):
                self.assertIn('PASS ' + name, self.text)

    def test_client_harness_has_no_failures(self):
        self.assertEqual(0, self.failures, self.text)
        self.assertNotIn('FAIL', self.text)


class CarVoteClientStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = CLIENT_LUA.read_text(encoding='utf-8')
        cls.modscript = MODSCRIPT.read_text(encoding='utf-8')

    def test_client_registers_handler_and_bridges(self):
        for marker in (
            'addSafeHandler("ke_car_vote", M.ke_car_vote)',
            'guihooks.trigger("KunetskaCarVote", payload)',
            'TriggerServerEvent("ke_vote_car"',
            'M.ke_vote_car = ke_vote_car',
            'M._carVoteTick()',
            'function M.ke_car_vote(raw)',
            'function ke_vote_car(model)',
            'M._hideCarVote = function()',
            'M._emitCarVote = function(state)',
            'show|1|<seq>|<round>|<maxRounds>|<seconds>|<blind>|<voted>|<total>|<myVote>|<counts>|<items>',
            'model|name|config|hp|weight|drive|trans|top|accel|torque|induction|preview',
            'st.localDeadline = os.clock() + sec',
            'remaining = math.ceil(localDeadline - os.clock())',
            'and os.clock() >= st.localDeadline then',
            'if votedN > totalN then votedN = totalN end',
            'M._resetCarVote = function(st)',
            'if st.myVote == chosen then return false end',
            'if not allowed then return false end',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.client)

    def test_client_clears_vote_on_prepare_stop_end_mission_and_hud_ready(self):
        prepare = self.client[self.client.index('local function onPrepare(rawData)'):]
        prepare = prepare[:prepare.index('\nlocal function onCountdown')]
        self.assertIn('M._hideCarVote()', prepare)
        end_mission = self.client[self.client.index('function M.onClientEndMission()'):]
        end_mission = end_mission[:end_mission.index('-- ================= RACE FORMAT HUD')]
        self.assertIn('M._hideCarVote()', end_mission)
        on_stop = self.client[self.client.index('local function onStop(reason)'):]
        on_stop = on_stop[:on_stop.index('local function onDisq')]
        self.assertIn('M._hideCarVote()', on_stop)
        hud_ready = self.client[self.client.index('function ke_uiHudReady()'):]
        hud_ready = hud_ready[:hud_ready.index('M.ke_uiHudReady')]
        self.assertIn('M._emitCarVote(M._carVote)', hud_ready)
        self.assertIn('M._emitCarPick(M._carPick)', hud_ready)
        on_update = self.client[self.client.index('function M.onUpdate(dt)'):]
        on_update = on_update[:on_update.index('M._lastFrameDt', 0) + 200]
        self.assertIn('M._carVoteTick()', on_update)
        self.assertIn('M._carPickTick()', on_update)

    def test_client_has_no_new_top_level_locals_for_car_vote(self):
        block = self.client[self.client.index('-- ================= CAR VOTE'):]
        block = block[:block.index('function M.ke_modules(raw)')]
        self.assertIn('function M.ke_car_vote(raw)', block)
        for line in block.splitlines():
            self.assertFalse(line.startswith('local '), line)

    def test_mod_script_has_early_car_vote_stub(self):
        self.assertIn(
            'if not ke_vote_car then function ke_vote_car(model) return false end end',
            self.modscript)
        self.assertIn(
            'if not ke_send_car then function ke_send_car(model) return false end end',
            self.modscript)


if __name__ == '__main__':
    unittest.main()
