"""Client-side player car-pick protocol: Lua harness plus HUD wiring checks."""

import importlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.hud_assets import (
    HUD_BUDGETS, HUD_DIR, check_node_syntax, hud_assets, read,
)

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'car_pick_client_harness.lua'
CLIENT_LUA = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'lua' / 'ge' /
              'extensions' / 'kunetskaEvents.lua')
MODSCRIPT = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'scripts' /
             'KunetskaEvents' / 'modScript.lua')

CLIENT_PASSES = (
    'car_pick_v2_payload',
    'car_pick_v2_acting_and_turn',
    'car_pick_clamps_fields',
    'car_pick_v1_fallback',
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
            'show|2|<seq>|<seconds>|<acting>|<turnName>|<baseHp>|<windowPct>|<items>',
            'model|name|config|hp|weight|drive|trans|top|accel|torque|induction|preview',
            'M._carPickText = function(raw, maxLen, pathMode)',
            'M._carPickNumber = function(raw, lo, hi)',
            'preview = M._carPickText(f[12], 160, true)',
            'if st.acting ~= true then return false end',
            'acting = st.acting == true',
            'turnName = tostring(st.turnName or "")',
            'windowPct = tonumber(st.windowPct) or 0',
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

    def test_client_hides_roulette_on_prepare_stop_and_hud_handles_hide(self):
        prepare = self.client[self.client.index('local function onPrepare(rawData)'):]
        prepare = prepare[:prepare.index('\nlocal function onCountdown')]
        self.assertIn('M._hideRouletteHud()', prepare)
        on_stop = self.client[self.client.index('local function onStop(reason)'):]
        on_stop = on_stop[:on_stop.index('local function onDisq')]
        self.assertIn('M._hideRouletteHud()', on_stop)
        self.assertIn('guihooks.trigger("KunetskaRaceRoulette", { show = false })', self.client)
        effects = read(HUD_DIR / 'hud' / 'effects.js')
        node = shutil.which('node')
        if not node:
            self.skipTest('node is required')
        with tempfile.TemporaryDirectory(prefix='ke-roulette-hide-') as tmp:
            root = Path(tmp)
            (root / 'vue.mjs').write_text(
                'export const ref = (value) => ({ value })\n'
                'export const computed = (fn) => ({ get value() { return fn() } })\n',
                encoding='utf-8')
            (root / 'effects.mjs').write_text(
                effects.replace("from 'vue'", "from './vue.mjs'"), encoding='utf-8')
            (root / 'run.mjs').write_text(
                "import { createEffects } from './effects.mjs'\n"
                "const calls = []\n"
                "const fx = createEffects({ engineLua: (src) => calls.push(src) })\n"
                "fx.applyRoulette({ model: 'a', config: 'b', color: '#112233', countdown: 10, "
                "models: ['a'], configs: ['b'] })\n"
                "const shown = fx.rouletteVisible.value\n"
                "fx.applyRoulette({ show: false })\n"
                "const hidden = fx.rouletteVisible.value\n"
                "fx.applyRoulette({ model: 'a', config: 'b', color: '#112233', countdown: 10, "
                "models: ['a'], configs: ['b'] })\n"
                "const reshown = fx.rouletteVisible.value\n"
                "fx.applyRoulette('hide')\n"
                "const hidden2 = fx.rouletteVisible.value\n"
                "fx.clearRouletteTimers()\n"
                "console.log(JSON.stringify({ shown, hidden, reshown, hidden2, "
                "doneCalls: calls.filter(c => c === 'ke_rouletteDone()').length }))\n",
                encoding='utf-8')
            result = subprocess.run([node, str(root / 'run.mjs')],
                                    capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(
            {'shown': True, 'hidden': False, 'reshown': True, 'hidden2': False, 'doneCalls': 2},
            json.loads(result.stdout.strip()))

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
            'v-if="(carPickOpen || carVoteOpen) && !rouletteVisible"',
            'class="krp-panel kcp-panel"',
            'role="dialog"',
            'role="listbox"',
            'role="option"',
            ":aria-label=\"t('Выбери машину', 'Choose car')\"",
            "t('Выбери машину', 'Choose car')",
            "t('Выбери машину для заезда', 'Choose a car for this race')",
            "t('Выбор отправлен', 'Choice sent')",
            "t('Ваш ход', 'Your turn')",
            "t('Ход: ', 'Turn: ')",
            "t('Окно мощности', 'Power window')",
            "t('Другой игрок', 'Other player')",
            'carPickSeconds',
            'carPickBarPct',
            'carPickKeydown($event, index)',
            '@click="pickCar(item.model)"',
            ':disabled="!carPickCanPick"',
            ":aria-selected=\"item.model === carPickChosen\"",
            ':aria-label="carPickCardLabel(item)"',
            ":class=\"{ 'kcp-locked': !carPickActing }\"",
            ':src="carPickImageSrc(item)"',
            '@error="carPickImageError(item)"',
            'carPickHpWindow',
            'carPickHpMin',
            'carPickHpMax',
            'carPickWindowPct',
            'carPickTurnName',
            "'kcp-cols-' + carPickGridCols",
            'item.config',
            'item.hp',
            'item.weight',
            'item.drive',
            'item.trans',
            'item.top',
            'item.accel',
            'item.torque',
            'item.induction',
            'class="kcp-class"',
            'carPickPowerClass(item.hp)',
            'kcp-stats-primary',
            'kcp-stats-secondary',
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
            'if (!carPickTimer) {',
            'clearInterval(carPickTimer)',
            'Math.max(0, Math.min(120, Math.round(toNumber(payload.seconds, 0))))',
            'export function carPickPowerClass(hp) {',
            'export function carPickModelsSignature(models) {',
            'carPickModelsSignature(carPickModels.value) === carPickModelsSignature(models)',
            'const carPickActing = ref(false)',
            'const carPickTurnName = ref(\'\')',
            'const carPickCanPick = computed(() => carPickOpen.value && carPickActing.value && !carPickSent.value)',
            'const carPickHpWindow = computed(() => carPickBaseHp.value > 0 && carPickWindowPct.value > 0)',
            'const carPickGridCols = computed(() => Math.max(1, Math.min(3, carPickModels.value.length || 1)))',
            'payload.acting === true || payload.acting === 1 || payload.acting === \'1\'',
            'payload.sent === true',
            'function normalizeCarPickModels(raw)',
            'CAR_PICK_PREVIEW_RE',
            'function carPickPreviewCandidates(item)',
            'function carPickImageSrc(item)',
            'function carPickImageError(item)',
            'function carPickCardLabel(item)',
            '/vehicles/',
            'default.jpg',
            'local://local',
            'if (!carPickOpen.value || !carPickActing.value || carPickSent.value) return',
            'if (attempt >= list.length) return',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.car_pick_js)
        # Narrow-screen and unmount cleanup: no leaked timer after removal.
        unmount = self.script[self.script.index('onUnmounted(('):]
        self.assertIn('hideCarPick()', unmount)

    def test_hud_picker_styles_and_budgets(self):
        for marker in (
            '.kcp-panel {', '.kcp-panel.kl-zoom-120 {', '.kcp-list {',
            '.kcp-option:disabled {', '.kcp-sent {', '.kcp-thumb {',
            '.kcp-thumb-img {', '.kcp-window {', '.kcp-turn-mine {',
            '.kcp-stats-primary {', '.kcp-stats-secondary {', '.kcp-class {',
            'grid-template-columns: repeat(3, minmax(0, 1fr));',
            'grid-auto-rows: 16rem;',
            'max-height: calc(3 * 16rem + 0.8rem + 0.7rem);',
            '.kcp-panel.kcp-cols-2 { width: min(31rem, 92vw); }',
            '.kcp-panel.kcp-cols-1 { width: min(20rem, 92vw); }',
            '.kcp-panel.kcp-cols-2.kl-zoom-120 {',
            '@media (min-width: 1101px)',
            '.kcp-cols-2 .kcp-list { grid-template-columns: repeat(2, minmax(0, 1fr)); }',
            '.kcp-cols-1 .kcp-list { grid-template-columns: minmax(0, 1fr); }',
            '.kcp-list { grid-template-columns: repeat(2, minmax(0, 1fr)); }',
            '@media (max-width: 1100px)', '@media (max-width: 640px)',
            'outline: 2px solid #ffa64d;',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.style)
        self.assertNotIn('linear-gradient', self.style)
        self.assertNotIn('box-shadow', self.style)
        self.assertNotIn('filter:', self.style)
        self.assertLessEqual(len(self.assets.app_vue.splitlines()), HUD_BUDGETS['app_vue'])
        self.assertLessEqual(len(self.assets.template.splitlines()), HUD_BUDGETS['template'])
        self.assertLessEqual(len(self.style.splitlines()), HUD_BUDGETS['style'])
        self.assertLessEqual(len(self.car_pick_js.splitlines()), HUD_BUDGETS['module'])

    def test_hud_scripts_pass_node_check(self):
        check_node_syntax(self, [('hud/carPick.js', self.car_pick_js)])

    def test_power_class_boundaries_and_model_reuse_in_node(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node is required')
        with tempfile.TemporaryDirectory(prefix='ke-car-pick-') as tmp:
            root = Path(tmp)
            (root / 'vue.mjs').write_text(
                'export const ref = (value) => ({ value })\n'
                'export const computed = (fn) => ({ get value() { return fn() } })\n',
                encoding='utf-8')
            pick = self.car_pick_js.replace("from 'vue'", "from './vue.mjs'")
            (root / 'carPick.mjs').write_text(pick, encoding='utf-8')
            (root / 'run.mjs').write_text(
                "import { createCarPick, carPickPowerClass } from './carPick.mjs'\n"
                "const hpCases = [0, -5, '', null, 'abc', 1, 100, 101, 200, 201, 300, 301, "
                "500, 501, 700, 701, 900, 901, 1500]\n"
                "const classes = hpCases.map((hp) => { const c = carPickPowerClass(hp); "
                "return c ? c.label + ':' + c.key : '-' })\n"
                "const pick = createCarPick({ engineLua: () => {}, "
                "toNumber: (v, f = 0) => { const n = Number(v); return Number.isFinite(n) ? n : f } })\n"
                "const models = [\n"
                "  { model: 'a', name: 'Alpha', config: 'c1', hp: 150, preview: '' },\n"
                "  { model: 'b', name: 'Beta', config: 'c2', hp: 450, preview: '' },\n"
                "]\n"
                "pick.applyCarPick({ show: true, seq: '5', seconds: 30, acting: true, "
                "turnName: 'Alice', baseHp: 150, windowPct: 15, models })\n"
                "const ref1 = pick.carPickModels.value\n"
                "const timer1 = pick.carPickTimer\n"
                "pick.applyCarPick({ show: true, seq: '5', seconds: 28, acting: false, "
                "turnName: 'Bob', baseHp: 150, windowPct: 15, models })\n"
                "const reused = pick.carPickModels.value === ref1\n"
                "const timerSame = pick.carPickTimer === timer1\n"
                "const actingAfter = pick.carPickActing.value\n"
                "pick.applyCarPick({ show: true, seq: '5', seconds: 25, acting: true, "
                "turnName: 'Alice', baseHp: 150, windowPct: 15, "
                "models: [{ model: 'c', name: 'Gamma', config: 'c3', hp: 300, preview: '' }] })\n"
                "const replacedOnModels = pick.carPickModels.value !== ref1\n"
                "const lenAfter = pick.carPickModels.value.length\n"
                "pick.hideCarPick()\n"
                "console.log(JSON.stringify({ classes, reused, timerSame, actingAfter, "
                "replacedOnModels, lenAfter, closed: pick.carPickOpen.value === false, "
                "timerCleared: pick.carPickTimer === null }))\n",
                encoding='utf-8')
            result = subprocess.run([node, str(root / 'run.mjs')],
                                    capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)
        out = json.loads(result.stdout.strip())
        self.assertEqual([
            '-', '-', '-', '-', '-', 'D:d', 'D:d', 'C:c', 'C:c', 'B:b', 'B:b',
            'A:a', 'A:a', 'S1:s1', 'S1:s1', 'S2:s2', 'S2:s2', 'X:x', 'X:x',
        ], out['classes'])
        self.assertEqual({
            'reused': True, 'timerSame': True, 'actingAfter': False,
            'replacedOnModels': True, 'lenAfter': 1, 'closed': True,
            'timerCleared': True,
        }, {k: v for k, v in out.items() if k != 'classes'})


if __name__ == '__main__':
    unittest.main()
