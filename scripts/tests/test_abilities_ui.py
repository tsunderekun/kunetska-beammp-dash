"""Class abilities: client Lua protocol, Vue HUD, input actions and Lua harness."""

import importlib
import json
import re
import unittest
from pathlib import Path

from scripts.hud_assets import hud_assets

ROOT = Path(__file__).resolve().parents[2]
CLIENT = ROOT / 'plugins' / 'client' / 'KunetskaEvents'
LUA = CLIENT / 'lua' / 'ge' / 'extensions' / 'kunetskaEvents.lua'
VUE = CLIENT / 'ui' / 'modules' / 'apps' / 'KunetskaLeaderboard' / 'app.vue'
MOD_SCRIPT = CLIENT / 'scripts' / 'KunetskaEvents' / 'modScript.lua'
ACTIONS = CLIENT / 'lua' / 'ge' / 'extensions' / 'core' / 'input' / 'actions' / 'kunetska.json'
KEYMAP = CLIENT / 'settings' / 'inputmaps' / 'keyboard_kunetska.diff'
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'ability_client_harness.lua'

ABILITY_IDS = ('nitro', 'shield', 'freeze_rival', 'misfire', 'fuel_leak', 'flat_tire', 'trampoline')


def _runtime():
    for name in ('lua54', 'lua53'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class AbilityLuaStaticTests(unittest.TestCase):
    def setUp(self):
        self.lua = LUA.read_text(encoding='utf-8')

    def test_extension_has_protocol_handlers_and_bridges(self):
        for marker in (
            'function M.onAbilityRoster(raw)',
            'function M.onAbilityEffect(raw)',
            'function M.onAbilityDenied(raw)',
            'function M.hideAbilities()',
            'function M._emitAbilities()',
            'function M.useAbility(slot)',
            'function M.requestAbilities()',
            'M._emitAbilities = function(' if 'M._emitAbilities = function(' in self.lua
            else 'function M._emitAbilities()',
            'guihooks.trigger("KunetskaAbilities"',
            'addSafeHandler("ke_ability_roster", M.onAbilityRoster)',
            'addSafeHandler("ke_ability_effect", M.onAbilityEffect)',
            'addSafeHandler("ke_ability_denied", M.onAbilityDenied)',
            'M.ke_ability_roster = M.onAbilityRoster',
            'M.ke_ability_effect = M.onAbilityEffect',
            'M.ke_ability_denied = M.onAbilityDenied',
            'function ke_use_ability(slot)',
            'function ke_ability_request()',
            'M.ke_use_ability = ke_use_ability',
            'M.ke_ability_request = ke_ability_request',
        ):
            self.assertIn(marker, self.lua)

    def test_extension_uses_server_contract(self):
        start = self.lua.index('CLASS ABILITIES (race)')
        end = self.lua.index('-- Hardcore random debuffs are awarded by distance', start)
        block = self.lua[start:end]
        for marker in (
            'TriggerServerEvent("ke_use_ability", tostring(n))',
            'TriggerServerEvent("ke_ability_state_req", "")',
            'M.ABILITY_COOLDOWNS = {',
            'nitro = 25',
            'shield = 45',
            'freeze_rival = 55',
            'misfire = 40',
            'fuel_leak = 50',
            'flat_tire = 55',
            'trampoline = 90',
            'M.ABILITY_MAX_SLOTS = 5',
            'M.abilityState = { show = false, className = "", abilities = {} }',
            'KunetskaAbilities',
            'applyPowerup({ type = "boost" })',
            'M._rt.shieldTimer = 10.0',
            'ke_powerup',
            'if not M._race.raceActive then return false end',
            'ke_ability_denied',
        ):
            self.assertIn(marker, block)
        # Nothing in the effect handlers may send a powerup packet.
        effect_start = block.index('function M.onAbilityEffect(raw)')
        effect_end = block.index('function M.onAbilityDenied(raw)')
        effect = block[effect_start:effect_end]
        self.assertNotIn('TriggerServerEvent', effect)
        self.assertNotIn('ke_powerup', effect.replace(
            'the boost branch never\n        -- sends ke_powerup to the server', ''))

    def test_denied_toasts_localized(self):
        start = self.lua.index('function M.onAbilityDenied(raw)')
        block = self.lua[start:self.lua.index('function M.useAbility(slot)', start)]
        for marker in (
            'Способность перезаряжается',
            'Ability is on cooldown',
            'Нет подходящей цели',
            'No valid target',
            'Цель под щитом',
            'Target is shielded',
            'Способность недоступна',
            'Ability unavailable',
        ):
            self.assertIn(marker, block)

    def test_abilities_hidden_on_stop_clear_and_end_mission(self):
        self.assertGreaterEqual(
            self.lua.count('if M.hideAbilities then M.hideAbilities() end'), 4)
        markers = (
            'function M.hideAbilities()',
            'if M.hideAbilities then M.hideAbilities() end',
        )
        for marker in markers:
            self.assertIn(marker, self.lua)

    def test_track_mode_switches_between_spheres_and_abilities(self):
        self.assertEqual(3, self.lua.count('generatePowerupsAlongRoute('))
        self.assertIn('local function generatePowerupsAlongRoute(', self.lua)
        self.assertIn('M._ringRefreshPowerups = function(lap)', self.lua)
        self.assertIn('elseif rawPu == "abilities" then M._race.powerupMode = "abilities"', self.lua)
        prep_start = self.lua.index('local function onPrepare(rawData)')
        prep_end = self.lua.index('local function onCountdown(val)', prep_start)
        prepare = self.lua[prep_start:prep_end]
        self.assertIn(
            'M._race.powerupMode ~= "off" and M._race.powerupMode ~= "abilities"',
            prepare)
        self.assertIn(
            'generatePowerupsAlongRoute(sp, M._race.finishPos, seed, M._race.powerupMode, route, routeLen, M._race.derbyMode, ringMode and 1 or nil)',
            prepare)
        self.assertIn('clearPowerups()', prepare)
        update_start = self.lua.index('function M.onUpdate(dt)')
        update_end = self.lua.index('function M.onPreframe(', update_start) \
            if 'function M.onPreframe(' in self.lua else self.lua.index(
                'function M.onClientEndMission()', update_start)
        update = self.lua[update_start:update_end]
        self.assertIn('updatePowerups(dt)', update)
        self.assertIn('maybeApplyDistanceDebuff()', update)
        # Free-roam orbs are removed; race powerups stay race-only.
        self.assertNotIn('freeRoam', self.lua)
        self.assertNotIn('ke_froam', self.lua)

    def test_pickups_draw_pictograms_not_spheres(self):
        self.assertNotIn('debugDrawer:drawSphere(pu.pos', self.lua)
        self.assertIn('M._drawPickupGlyph = function(pu, meta, vp, colors)', self.lua)
        self.assertIn('M._pickupGlyphMap = {', self.lua)
        self.assertIn('M._pickupGlyphs = {', self.lua)
        for glyph in ('bolt', 'shield', 'clock', 'snow', 'plus', 'swap', 'check',
                      'warn', 'tire', 'drop', 'flame', 'gear', 'star', 'moon',
                      'question', 'up'):
            with self.subTest(glyph=glyph):
                self.assertIn(f'    {glyph} = {{', self.lua)
        self.assertEqual(1, self.lua.count('M._drawPickupGlyph(pu, meta, vp, colors)'))
        self.assertIn('pickupPlaque = ColorF(', self.lua)
        self.assertIn('debugDrawer:drawCylinder(', self.lua)

    def test_no_new_top_level_locals(self):
        count = sum(1 for line in self.lua.splitlines() if re.match(r'^local\s', line))
        self.assertLessEqual(count, 200)

    def test_mod_script_has_early_ability_stubs(self):
        mod_script = MOD_SCRIPT.read_text(encoding='utf-8')
        for name in ('ke_use_ability', 'ke_ability_request'):
            self.assertIn(f'if not {name} then function {name}(', mod_script)


class AbilityInputTests(unittest.TestCase):
    def test_input_actions_define_five_slots(self):
        actions = json.loads(ACTIONS.read_text(encoding='utf-8'))
        for slot in range(1, 6):
            name = f'kunetska_ability_{slot}'
            self.assertIn(name, actions)
            entry = actions[name]
            self.assertEqual('gameplay', entry['cat'])
            self.assertEqual(501 + slot, entry['order'])
            self.assertEqual('tlua', entry['ctx'])
            self.assertEqual(f'Kunetska Ability {slot}', entry['title'])
            self.assertIn(f'extensions.kunetskaEvents.useAbility({slot})', entry['onDown'])
            self.assertIn(f'slot {slot}', entry['desc'])
        # Existing bindings stay untouched.
        self.assertEqual(500, actions['kunetska_boost']['order'])
        self.assertEqual(501, actions['kunetska_recover']['order'])

    def test_keyboard_diff_binds_alt_digits(self):
        keymap = json.loads(KEYMAP.read_text(encoding='utf-8'))
        bindings = keymap['bindings']
        by_action = {(b['action'], b['actionMap'], b['control']) for b in bindings}
        self.assertIn(('kunetska_boost', 'Normal', 't'), by_action)
        self.assertIn(('kunetska_recover', 'Normal', 'y'), by_action)
        for slot in range(1, 6):
            self.assertIn((f'kunetska_ability_{slot}', 'Normal', f'alt {slot}'), by_action)


class AbilityVueTests(unittest.TestCase):
    def setUp(self):
        self.vue = hud_assets().vue

    def test_ability_slots_markup_and_icons(self):
        for marker in (
            'class="kab-panel"',
            'v-if="abilitiesVisible"',
            ':class="`kl-zoom-${hudPrefs.scale}`"',
            'class="kl-ability"',
            ':disabled="item.remaining > 0"',
            '@click="useAbility(item)"',
            ':title="abilityTitle(item)"',
            ':aria-label="abilityTitle(item)"',
            'kl-ability-cooling',
            'class="kl-ability-icon"',
            'class="kl-ability-svg"',
            'class="kl-ability-key"',
            'Alt+{{ item.slot }}',
            'class="kl-ability-cool"',
            'class="kl-ability-secs"',
            "item.id === 'nitro'",
            "item.id === 'shield'",
            "item.id === 'freeze_rival'",
            "item.id === 'misfire'",
            "item.id === 'fuel_leak'",
            "item.id === 'trampoline'",
        ):
            self.assertIn(marker, self.vue)
        for ability_id in ABILITY_IDS:
            self.assertIn(f'{ability_id}:', self.vue)

    def test_ability_localization_strings(self):
        for marker in (
            'Форсаж', 'Nitro', 'Рывок вперёд (+55 км/ч)', 'Forward burst (+55 km/h)',
            'Щит', 'Shield', '10 с: блокирует саботаж и первый таран',
            '10 s: blocks sabotage and the first ram',
            'Стоп-соперник', 'Freeze Rival',
            'Замораживает лучшего соперника на 2 с', 'Freezes the top rival for 2 s',
            'Троит двигатель', 'Engine Misfire',
            'Двигатель соперника троит 10 с', 'Rival engine misfires for 10 s',
            'Течь топлива', 'Fuel Leak',
            'У соперника утекает топливо 15 с', 'Rival leaks fuel for 15 s',
            'Прокол колеса', 'Flat Tire',
            'Пробивает сопернику колесо', 'Flattens a rival tire',
            'Трамплин', 'Trampoline',
            'Подбрасывает машину трамплином на 25°', 'Launches the car off a 25° ramp',
        ):
            self.assertIn(marker, self.vue)

    def test_ability_state_events_and_timers(self):
        for marker in (
            "events.on('KunetskaAbilities', applyAbilities)",
            "events.off('KunetskaAbilities', applyAbilities)",
            "engineLua('ke_ability_request()')",
            'function applyAbilities(payload)',
            'function useAbility(item)',
            'function hideAbilities()',
            'function clearAbilityTimer()',
            'function startAbilityTimer()',
            'abilityTimer = setInterval(',
            'clearInterval(abilityTimer)',
            'abilityList.value = list',
            'list.length >= 5',
            'Math.min(3600',
            'engineLua(`ke_use_ability(${slot})`)',
            'if (phase.value !== \'racing\') return',
            'if (abilityShow.value || abilityList.value.length || abilityTimer) hideAbilities()',
            "} else if (previousPhase !== 'racing') {",
            'hideAbilities()',
            'const abilitiesVisible = computed(() => abilityShow.value && phase.value === \'racing\'',
            'payload.show === false',
        ):
            self.assertIn(marker, self.vue)

    def test_ability_panel_css(self):
        for marker in (
            '.kab-panel {',
            '.kab-panel.kl-zoom-120',
            'position: fixed;',
            'bottom: clamp(0.6rem, 2vh, 1.4rem);',
            'left: 55%;',
            'pointer-events: none;',
            'pointer-events: auto;',
            '.kl-ability {',
            '.kl-ability-buff',
            '.kl-ability-attack',
            '.kl-ability-cool',
            '.kl-ability-secs',
            '.kl-ability-key',
            '@media (max-width: 1400px)',
            '.kab-fade-enter-active',
        ):
            self.assertIn(marker, self.vue)


class AbilityLuaHarnessTests(unittest.TestCase):
    def test_ability_client_harness(self):
        runtime = _runtime()
        if runtime is None:
            self.skipTest('lupa with Lua 5.3 or 5.4 is required')
        import os
        previous = Path.cwd()
        try:
            os.chdir(ROOT)
            runtime.execute(HARNESS.read_text(encoding='utf-8'))
            text = str(runtime.globals().results_text)
            failures = int(runtime.globals().results_fail)
            expected = [
                'PASS extension_loaded',
                'PASS handlers_registered',
                'PASS roster_off_hides',
                'PASS roster_five_slots_parse',
                'PASS roster_garbage_clamped_filtered',
                'PASS roster_empty_and_unknown_hide',
                'PASS effect_nitro_local_boost',
                'PASS effect_shield_blocks_debuff_without_packet',
                'PASS denied_codes_toast',
                'PASS request_and_bridge_send_state_req',
                'PASS use_ability_outside_race_rejected',
                'PASS prepare_race_ok',
                'PASS go_requests_abilities',
                'PASS prepare_abilities_draws_no_spheres',
                'PASS use_ability_in_race_valid_slots',
                'PASS prepare_arcade_draws_pictograms',
                'PASS use_ability_invalid_and_string_slots',
                'PASS stop_hides_abilities',
                'PASS end_mission_hides_abilities',
                'PASS use_ability_after_stop_rejected',
            ]
            for name in expected:
                self.assertIn(name, text)
            self.assertEqual(0, failures, text)
            self.assertNotIn('FAIL', text)
        finally:
            os.chdir(previous)


if __name__ == '__main__':
    unittest.main()
