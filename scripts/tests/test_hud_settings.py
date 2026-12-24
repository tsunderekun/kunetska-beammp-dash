"""HUD settings: panel transparency and the abilities panel position.

Static checks over the KunetskaLeaderboard SFC and its HUD modules plus a
`node --check` run on each JS module. The checks cover the stored preferences
(defaults, clamping, load/save/reset) and the settings UI (slider, segmented
position choice, accessible names) so a regression cannot silently drop one of
the two new options.
"""

import unittest
from pathlib import Path

from scripts.hud_assets import check_node_syntax, hud_assets

ROOT = Path(__file__).resolve().parents[2]
VUE = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'ui' / 'modules'
       / 'apps' / 'KunetskaLeaderboard' / 'app.vue')


class HudSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assets = hud_assets()
        cls.vue = assets.vue
        cls.script = assets.script
        cls.style = assets.style

    def test_defaults_hold_opacity_and_abilities_position(self):
        for marker in (
            'const HUD_OPACITY_MIN = 0.85',
            'const HUD_OPACITY_MAX = 1',
            'const HUD_OPACITY_DEFAULT = 1',
            'const HUD_SCALES = [100, 120]',
            "const ABILITY_POSITIONS = ['left', 'center', 'right']",
            "const ABILITY_POSITION_DEFAULT = 'center'",
            'opacity: HUD_OPACITY_DEFAULT,',
            'abilitiesPos: ABILITY_POSITION_DEFAULT,',
        ):
            self.assertIn(marker, self.script)

    def test_opacity_is_clamped_into_the_supported_range(self):
        self.assertIn('function clampOpacity(value) {', self.script)
        self.assertIn('if (!Number.isFinite(n)) return HUD_OPACITY_DEFAULT', self.script)
        self.assertIn(
            'const clamped = Math.max(HUD_OPACITY_MIN, Math.min(HUD_OPACITY_MAX, n))',
            self.script)
        # The stored value snaps to the slider step (5 %).
        self.assertIn(
            'return Math.round(clamped * HUD_OPACITY_STEPS) / HUD_OPACITY_STEPS',
            self.script)

    def test_position_value_is_validated(self):
        self.assertIn('function normalizeAbilityPos(value) {', self.script)
        self.assertIn(
            'return ABILITY_POSITIONS.indexOf(text) >= 0 ? text : ABILITY_POSITION_DEFAULT',
            self.script)

    def test_load_restores_both_new_preferences(self):
        self.assertIn('hudPrefs.opacity = clampOpacity(data.opacity)', self.script)
        self.assertIn(
            'hudPrefs.abilitiesPos = normalizeAbilityPos(data.abilitiesPos)', self.script)

    def test_save_persists_both_new_preferences(self):
        self.assertIn('opacity: clampOpacity(hudPrefs.opacity),', self.script)
        self.assertIn(
            'abilitiesPos: normalizeAbilityPos(hudPrefs.abilitiesPos),', self.script)

    def test_reset_restores_the_new_preferences(self):
        start = self.script.index('function resetHudPrefs() {')
        block = self.script[start:self.script.index('}', start)]
        self.assertIn('Object.assign(hudPrefs, HUD_PREFS_DEFAULTS)', block)
        self.assertIn('saveHudPrefs()', block)
        # The transparency has to reach the CSS variable again.
        self.assertIn('applyHudOpacity()', block)

    def test_opacity_reaches_the_css_variable(self):
        self.assertIn('function applyHudOpacity() {', self.script)
        self.assertIn(
            "document.documentElement.style.setProperty('--kl-hud-opacity', String(value))",
            self.script)
        # The HUD root carries the variable inline as well.
        self.assertIn(':style="hudStyleVars"', self.vue)
        self.assertIn(
            "'--kl-hud-opacity': String(clampOpacity(hudPrefs.opacity)),", self.script)
        # Any change (slider, reset, restore) repaints the variable.
        self.assertIn('watch(() => hudPrefs.opacity, () => {', self.script)
        self.assertIn('applyHudOpacity()', self.script)

    def test_setters_store_and_persist(self):
        self.assertIn('function setOpacity(value) {', self.script)
        self.assertIn('function setAbilitiesPos(value) {', self.script)
        self.assertIn('function onOpacityInput(event) {', self.script)
        for block_start, block_end in (
            ('function setOpacity(value) {', 'function setAbilitiesPos(value) {'),
            ('function setAbilitiesPos(value) {', 'function resetHudPrefs() {'),
        ):
            start = self.script.index(block_start)
            end = self.script.index(block_end, start)
            block = self.script[start:end]
            self.assertIn('saveHudPrefs()', block)

    def test_scale_choice_keeps_only_100_and_120(self):
        self.assertIn('v-for="value in [100, 120]"', self.vue)
        self.assertNotIn('v-for="value in [80, 100, 120]"', self.vue)
        # Old 80% saves migrate to 100% and setScale rejects unknown values.
        self.assertIn("if (data.scale === 100 || data.scale === 120) hudPrefs.scale = data.scale",
                      self.script)
        self.assertIn("if (HUD_SCALES.indexOf(value) < 0) return", self.script)

    def test_settings_panel_has_the_opacity_slider(self):
        for marker in (
            "t('Прозрачность', 'Opacity')",
            "t('Прозрачность панелей HUD', 'HUD panel opacity')",
            'class="kst-range"',
            'type="range"',
            'min="85"',
            'max="100"',
            'step="5"',
            ':value="opacityPercent"',
            ':aria-valuetext="`${opacityPercent}%`"',
            '@input="onOpacityInput"',
            '{{ opacityPercent }}%',
        ):
            self.assertIn(marker, self.vue)

    def test_settings_panel_has_the_position_choice(self):
        for marker in (
            "t('Панель способностей', 'Abilities panel')",
            "t('Положение панели способностей', 'Abilities panel position')",
            "t('Слева', 'Left')",
            "t('По центру', 'Center')",
            "t('Справа', 'Right')",
            '@click="setAbilitiesPos(\'left\')"',
            '@click="setAbilitiesPos(\'center\')"',
            '@click="setAbilitiesPos(\'right\')"',
            ':aria-pressed="hudPrefs.abilitiesPos === \'left\'"',
            ':aria-pressed="hudPrefs.abilitiesPos === \'center\'"',
            ':aria-pressed="hudPrefs.abilitiesPos === \'right\'"',
            "const abilitiesPosClass = computed(() => `kl-abilities-${normalizeAbilityPos(hudPrefs.abilitiesPos)}`)",
            ':class="[`kl-zoom-${hudPrefs.scale}`, abilitiesPosClass]"',
        ):
            self.assertIn(marker, self.vue)

    def test_opacity_scales_only_in_game_hud_surfaces(self):
        # The variable scales the compact HUD backgrounds over the world; the
        # text and buttons keep their own colours, so they stay readable.
        self.assertIn('--kl-hud-opacity', self.style)
        self.assertIn('calc(0.85 * var(--kl-hud-opacity, 1))', self.style)
        for panel in ('.kl-root', '.kl-ring', '.kmz-panel', '.kb-panel'):
            self.assertIn(panel + ' {', self.style)
        # Interactive overlays and the sticky header stay opaque even when the
        # HUD slider is at 50%; otherwise the car/world or table rows show
        # through the text.
        for selector in ('.kl-head', '.ki-panel', '.kc-drag', '.kr-panel',
                         '.kru-panel', '.krp-panel', '.krc-panel',
                         '.kst-panel'):
            self.assertIn(selector + ' {', self.style)
            start = self.style.index(selector + ' {')
            block = self.style[start:self.style.index('}', start) + 1]
            self.assertNotIn('var(--kl-hud-opacity', block)
            self.assertIn('rgb(', block)
        self.assertIn('.kl-ability {', self.style)
        self.assertNotIn('opacity: var(--kl-hud-opacity', self.style)

    def test_abilities_panel_positions(self):
        for marker in (
            '.kab-panel.kl-abilities-center {',
            '.kab-panel.kl-abilities-left {',
            '.kab-panel.kl-abilities-right {',
        ):
            self.assertIn(marker, self.style)
        center = self.style.index('.kab-panel.kl-abilities-center {')
        center_block = self.style[center:self.style.index('}', center) + 1]
        # The default keeps the historic 55 % offset.
        self.assertIn('left: 55%;', center_block)
        left = self.style.index('.kab-panel.kl-abilities-left {')
        left_block = self.style[left:self.style.index('}', left) + 1]
        self.assertIn('left: 11rem;', left_block)
        right = self.style.index('.kab-panel.kl-abilities-right {')
        right_block = self.style[right:self.style.index('}', right) + 1]
        self.assertIn('right: 14.5rem;', right_block)
        # The narrow-screen media query keeps all three spots.
        media = self.style[self.style.index('@media (max-width: 1400px)'):]
        self.assertIn('.kab-panel.kl-abilities-center {', media)
        self.assertIn('.kab-panel.kl-abilities-left {', media)
        self.assertIn('.kab-panel.kl-abilities-right {', media)

    def test_slider_has_its_own_styles(self):
        for marker in (
            '.kst-slider {',
            '.kst-range {',
            '.kst-slider-val {',
            '.kst-range:focus-visible',
        ):
            self.assertIn(marker, self.style)

    def test_reset_is_two_step_and_disarms(self):
        self.assertIn('const resetArmed = ref(false)', self.script)
        self.assertIn('function askResetHudPrefs() {', self.script)
        self.assertIn('function cancelResetHudPrefs() {', self.script)
        start = self.script.index('function resetHudPrefs() {')
        block = self.script[start:self.script.index('}', start)]
        self.assertIn('resetArmed.value = false', block)
        start = self.script.index('function setSettingsOpen(value) {')
        block = self.script[start:self.script.index('}', start)]
        self.assertIn('if (!settingsOpen.value) resetArmed.value = false', block)
        for marker in (
            'class="kst-reset-row"',
            ':class="{ \'kst-reset-armed\': resetArmed }"',
            '@click="resetArmed ? resetHudPrefs() : askResetHudPrefs()"',
            "{{ resetArmed ? t('Подтвердить сброс?', 'Confirm reset?') "
            ": t('Сбросить настройки', 'Reset settings') }}",
            'v-if="resetArmed"',
            '@click="cancelResetHudPrefs"',
            "{{ t('Отмена', 'Cancel') }}",
        ):
            self.assertIn(marker, self.vue)
        for selector in ('.kst-reset-row {', '.kst-reset-armed {', '.kst-reset-cancel {'):
            self.assertIn(selector, self.style)

    def test_escape_still_closes_the_settings(self):
        # The new controls live inside the existing dialog: the Escape handler
        # must keep closing it.
        self.assertIn("if (event.key !== 'Escape') return", self.script)
        self.assertIn('if (settingsOpen.value) closeSettings()', self.script)
        self.assertIn('class="kst-panel"', self.vue)
        self.assertIn('role="dialog"', self.vue)

    def test_script_setup_passes_node_check(self):
        check_node_syntax(self)


if __name__ == '__main__':
    unittest.main()
