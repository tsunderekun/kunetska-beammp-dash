"""Client-side player car-pick protocol: Lua harness plus HUD wiring checks."""

import importlib
import os
import unittest
from pathlib import Path

from scripts.hud_assets import HUD_DIR, hud_assets, read

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'car_pick_client_harness.lua'
CLIENT_LUA = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'lua' / 'ge' /
              'extensions' / 'kunetskaEvents.lua')
MODSCRIPT = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'scripts' /
             'KunetskaEvents' / 'modScript.lua')

CLIENT_PASSES = (
    'car_pick_show_payload',
    'car_pick_clamps_seconds_and_name',
    'car_pick_invalid_and_empty_hides',
    'car_pick_wire_payloads',
    'car_pick_state_and_hide',
    'car_pick_expiry',
    'car_pick_deadline_rejects_click',
    'car_pick_hud_ready_reemits_active',
    'car_pick_global_bridge',
)


def _runtime():
    for name in ('lua54', 'lua53'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class CarPickClientHarnessTests(unittest.TestCase):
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


class CarPickClientStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = CLIENT_LUA.read_text(encoding='utf-8')
        cls.modscript = MODSCRIPT.read_text(encoding='utf-8')
        cls.assets = hud_assets()
        cls.vue = cls.assets.vue
        cls.template = cls.assets.template
        cls.script = cls.assets.script
        cls.style = cls.assets.style
        cls.car_pick_js = read(HUD_DIR / 'hud' / 'carPick.js')

    def test_client_registers_handler_and_bridges(self):
        for marker in (
            'addSafeHandler("ke_car_pick", M.ke_car_pick)',
            'guihooks.trigger("KunetskaCarPick", payload)',
            'TriggerServerEvent("ke_send_car"',
            'M.ke_send_car = ke_send_car',
            'M._carPickTick()',
            'function M.ke_car_pick(raw)',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.client)

    def test_client_clears_pick_on_prepare_stop_end_mission_and_hud_ready(self):
        prepare = self.client[self.client.index('local function onPrepare(rawData)'):]
        prepare = prepare[:prepare.index('\nlocal function onCountdown')]
        self.assertIn('M._hideCarPick()', prepare)
        end_mission = self.client[self.client.index('function M.onClientEndMission()'):]
        end_mission = end_mission[:end_mission.index('-- ================= RACE FORMAT HUD')]
        self.assertIn('M._hideCarPick()', end_mission)
        on_stop = self.client[self.client.index('local function onStop(reason)'):]
        on_stop = on_stop[:on_stop.index('local function onDisq')]
        self.assertIn('M._hideCarPick()', on_stop)
        hud_ready = self.client[self.client.index('function ke_uiHudReady()'):]
        hud_ready = hud_ready[:hud_ready.index('M.ke_uiHudReady')]
        self.assertIn('M._emitCarPick(M._carPick)', hud_ready)
        on_update = self.client[self.client.index('function M.onUpdate(dt)'):]
        on_update = on_update[:on_update.index('M._lastFrameDt', 0) + 200]
        self.assertIn('M._carPickTick()', on_update)

    def test_client_has_no_new_top_level_locals_for_car_pick(self):
        block = self.client[self.client.index('-- ================= CAR PICK'):]
        block = block[:block.index('function M.ke_modules(raw)')]
        for line in block.splitlines():
            self.assertFalse(line.startswith('local '), line)

    def test_mod_script_has_early_car_pick_stub(self):
        self.assertIn(
            'if not ke_send_car then function ke_send_car(', self.modscript)

    def test_hud_picker_markup_and_accessibility(self):
        for marker in (
            'v-if="carPickOpen && !rouletteVisible"',
            'class="krp-panel kcp-panel"',
            'role="dialog"',
            'role="listbox"',
            'role="option"',
            ":aria-label=\"t('Выбери машину', 'Choose car')\"",
            "t('Выбери машину', 'Choose car')",
            "t('Выбери машину для заезда', 'Choose a car for this race')",
            "t('Выбор отправлен', 'Choice sent')",
            'carPickSeconds',
            'carPickBarPct',
            'carPickKeydown($event, index)',
            '@click="pickCar(item.model)"',
            ':disabled="carPickSent"',
            ":aria-selected=\"item.model === carPickChosen\"",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.template)

    def test_hud_subscription_and_module_wiring(self):
        for marker in (
            "import { createCarPick } from './hud/carPick.js'",
            'const carPick = createCarPick(core)',
            "events.on('KunetskaCarPick', applyCarPick)",
            "events.off('KunetskaCarPick', applyCarPick)",
            'hideCarPick()',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.script)
        for marker in (
            'export function createCarPick(core) {',
            'function applyCarPick(payload)',
            'function pickCar(model)',
            'function hideCarPick()',
            'function clearCarPickTimer()',
            "engineLua(`ke_send_car('${escaped}')`)",
            'payload.show === false',
            'carPickTimer = setInterval(',
            'clearInterval(carPickTimer)',
            'Math.max(0, Math.min(120, Math.round(toNumber(payload.seconds, 0))))',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.car_pick_js)
        # Narrow-screen and unmount cleanup: no leaked timer after removal.
        unmount = self.script[self.script.index('onUnmounted(('):]
        self.assertIn('hideCarPick()', unmount)

    def test_hud_picker_styles_and_budgets(self):
        for marker in ('.kcp-panel {', '.kcp-option:disabled {', '.kcp-sent {'):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.style)
        self.assertNotIn('linear-gradient', self.style)
        self.assertNotIn('box-shadow', self.style)
        self.assertLessEqual(len(self.assets.app_vue.splitlines()), 1500)
        self.assertLessEqual(len(self.assets.template.splitlines()), 1050)
        self.assertLessEqual(len(self.style.splitlines()), 3000)
        self.assertLessEqual(len(self.car_pick_js.splitlines()), 900)


if __name__ == '__main__':
    unittest.main()
