"""HUD settings: panel transparency and the abilities panel position.

Static checks over the KunetskaLeaderboard SFC plus a `node --check` run on the
extracted `<script setup>` block. The checks cover the stored preferences
(defaults, clamping, load/save/reset) and the settings UI (slider, segmented
position choice, accessible names) so a regression cannot silently drop one of
the two new options.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VUE = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'ui' / 'modules'
       / 'apps' / 'KunetskaLeaderboard' / 'app.vue')


class HudSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vue = VUE.read_text(encoding='utf-8')
        cls.script = cls.vue.split('<script setup>', 1)[1].split('</script>', 1)[0]
        cls.style = cls.vue.split('<style scoped lang="scss">', 1)[1]

    def test_defaults_hold_opacity_and_abilities_position(self):
        for marker in (
            'const HUD_OPACITY_MIN = 0.5',
            'const HUD_OPACITY_MAX = 1',
            'const HUD_OPACITY_DEFAULT = 1',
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

    def test_settings_panel_has_the_opacity_slider(self):
        for marker in (
            "t('Прозрачность', 'Opacity')",
            "t('Прозрачность панелей HUD', 'HUD panel opacity')",
            'class="kst-range"',
            'type="range"',
            'min="50"',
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

    def test_opacity_scales_the_panel_backgrounds_only(self):
        # The variable scales the panel background alpha; the text and the
        # buttons keep their own colours, so they stay readable.
        self.assertIn('--kl-hud-opacity', self.style)
        self.assertIn('calc(0.78 * var(--kl-hud-opacity, 1))', self.style)
        for panel in ('.kl-root', '.ki-panel', '.kr-panel', '.kru-panel',
                      '.kmz-panel', '.kb-panel', '.krp-panel', '.krc-panel',
                      '.kst-panel'):
            self.assertIn(panel + ' {', self.style)
        # The interactive slots keep their own background: they must stay
        # clickable and readable at any transparency.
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

    def test_escape_still_closes_the_settings(self):
        # The new controls live inside the existing dialog: the Escape handler
        # must keep closing it.
        self.assertIn("if (event.key !== 'Escape') return", self.script)
        self.assertIn('if (settingsOpen.value) closeSettings()', self.script)
        self.assertIn('class="kst-panel"', self.vue)
        self.assertIn('role="dialog"', self.vue)

    def test_script_setup_passes_node_check(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node is required')
        with tempfile.TemporaryDirectory(prefix='ke-hud-settings-') as tmp:
            path = Path(tmp) / 'app-script.mjs'
            path.write_text(self.script, encoding='utf-8')
            result = subprocess.run([node, '--check', str(path)],
                                    capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr + result.stdout)


if __name__ == '__main__':
    unittest.main()
