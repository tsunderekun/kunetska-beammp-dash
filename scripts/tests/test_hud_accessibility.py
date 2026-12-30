"""HUD accessibility and overlay behaviour checks for KunetskaLeaderboard."""

import unittest
from pathlib import Path

from scripts.hud_assets import check_node_syntax, hud_assets

ROOT = Path(__file__).resolve().parents[2]
VUE = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'ui' / 'modules'
       / 'apps' / 'KunetskaLeaderboard' / 'app.vue')


class HudAccessibilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assets = hud_assets()
        cls.vue = assets.vue
        cls.app_vue = assets.app_vue
        cls.template = assets.template
        cls.script = assets.script
        cls.style = assets.style

    def test_zero_cooldown_is_not_clamped_to_an_hour(self):
        self.assertNotIn('const limit = cooldown > 0 ? cooldown : 3600', self.script)
        self.assertIn('const remaining = cooldown > 0', self.script)
        self.assertIn(': 0', self.script)
        # Normal cooldowns still clamp remaining to [0, cooldown].
        self.assertIn('Math.max(0, Math.min(cooldown, Math.round(toNumber(entry.remaining, 0))))',
                      self.script)
        # abilityTitle omits the cooldown line when the ability has none.
        self.assertIn('if (cooldown > 0) parts.push(', self.script)
        self.assertIn('Math.min(3600', self.script)

    def test_escape_closes_local_overlays_only(self):
        start = self.script.index('hudKeydownHandler = (event) => {')
        end = self.script.index('document.addEventListener(\'keydown\', hudKeydownHandler, true)',
                                start)
        handler = self.script[start:end]
        self.assertIn("if (event.key !== 'Escape') return", handler)
        self.assertIn('closeSettings()', handler)
        self.assertIn('closeMapPicker()', handler)
        self.assertIn('dismissResult()', handler)
        # Server-owned vote/ready prompts are re-broadcast every second and
        # must not be hidden locally by Escape.
        for forbidden in ('hideProposal()', 'hideMapVote()', 'hideReadyCheck()',
                          'proposalOpen.value = false', 'mapVoteOpen.value = false',
                          'readyOpen.value = false'):
            self.assertNotIn(forbidden, handler)
        self.assertIn('removeEventListener(\'keydown\', hudKeydownHandler, true)', self.script)

    def test_result_dismiss_is_a_labelled_button(self):
        # The player count is plain text; closing is a separate labelled button.
        self.assertIn('class="kr-count"', self.vue)
        self.assertNotIn('<button\n                type="button"\n                class="kr-count"', self.vue)
        self.assertIn('@click="dismissResult"', self.vue)
        start = self.vue.index('class="kr-close"')
        btn_start = self.vue.rindex('<button', 0, start)
        block = self.vue[btn_start:self.vue.index('</button>', start)]
        self.assertIn('type="button"', block)
        self.assertIn(':aria-label="t(\'Закрыть результаты\', \'Close results\')"', block)
        self.assertNotIn('style="cursor:pointer"', self.vue)
        # Hover/focus pause the auto-hide timer.
        self.assertIn('@mouseenter="pauseResultAutoHide"', self.vue)
        self.assertIn('@mouseleave="resumeResultAutoHide"', self.vue)
        self.assertIn('@focusin="pauseResultAutoHide"', self.vue)
        self.assertIn('@focusout="resumeResultAutoHide"', self.vue)
        self.assertIn('v-if="resultReopenVisible"', self.vue)
        self.assertIn('@click="reopenResult"', self.vue)

    def test_result_table_has_full_aria_grid(self):
        start = self.template.index('class="kr-table"')
        block = self.template[start:self.template.index('class="kr-foot"', start)]
        for marker in (
            'role="table"',
            ':aria-label="t(\'Итоги заезда\', \'Race results\')"',
            ':aria-rowcount="players.length + 1"',
            ':aria-colcount="isDerby ? 3 : 5"',
            'role="row"',
            'role="columnheader"',
            'role="cell"',
            'aria-hidden="true"',
        ):
            self.assertIn(marker, block)
        self.assertGreaterEqual(block.count('role="row"'), 2)
        self.assertGreaterEqual(block.count('role="columnheader"'), 3)
        self.assertGreaterEqual(block.count('role="cell"'), 3)

    def test_music_and_settings_controls_have_accessible_names(self):
        for marker in (
            "t('Громкость музыки', 'Music volume')",
            ':aria-label="t(\'Выключить музыку\', \'Mute music\')"',
            ":title=\"musicMuted ? t('Включить музыку', 'Unmute music') : t('Выключить музыку', 'Mute music')\"",
            ':aria-pressed="musicMuted"',
            ':aria-label="t(\'Громкость музыки\', \'Music volume\')"',
            ':aria-valuetext="`${musicVolume}%`"',
            ':aria-label="t(\'Закрыть настройки\', \'Close settings\')"',
        ):
            self.assertIn(marker, self.vue)

    def test_music_volume_controls_have_accessible_names(self):
        start = self.template.index('class="km-radio"')
        end = self.template.index('<p v-if="missionActionError"', start)
        radio = self.template[start:end]
        for forbidden in ('musicVolume', 'onMusicVolume', 'km-radio-range',
                          'km-radio-mute'):
            with self.subTest(radio=forbidden):
                self.assertNotIn(forbidden, radio)
        panel_start = self.template.index('class="kst-panel"')
        panel = self.template[panel_start:self.template.index('</Teleport>', panel_start)]
        for marker in (
            "t('Громкость музыки', 'Music volume')",
            ':aria-label="t(\'Выключить музыку\', \'Mute music\')"',
            ":title=\"musicMuted ? t('Включить музыку', 'Unmute music') : t('Выключить музыку', 'Mute music')\"",
            ':aria-pressed="musicMuted"',
            ':aria-valuetext="`${musicVolume}%`"',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, panel)
        self.assertNotIn(':aria-label="musicMuted', panel)

    def test_coarse_pointer_targets_are_at_least_44px(self):
        self.assertIn('@media (pointer: coarse)', self.style)
        start = self.style.index('@media (pointer: coarse)')
        block = self.style[start:]
        for selector in ('.kst-music-mute', '.kst-range', '.kst-music-hint'):
            with self.subTest(selector=selector):
                self.assertIn(selector, block)
        for marker in ('width: 44px;', 'height: 44px;', 'min-height: 44px;',
                       'padding-block: 0.5rem;'):
            self.assertIn(marker, block)

    def test_focus_visible_and_reduced_motion_styles(self):
        self.assertIn(':focus-visible', self.style)
        self.assertIn('outline: 2px solid', self.style)
        for selector in (
            '.kl-gear:focus-visible',
            '.kl-profile-btn:focus-visible',
            '.kl-work-tile:focus-visible',
            '.kl-recover:focus-visible',
            '.kl-propose:focus-visible',
            '.kst-range:focus-visible',
            '.kst-music-mute:focus-visible',
            '.kst-music-hint:focus-visible',
            '.kr-close:focus-visible',
            '.kl-reopen:focus-visible',
            '.kb-btn:focus-visible',
            '.kl-ability:focus-visible',
            '.krp-btn:focus-visible',
            '.krm-option:focus-visible',
            '.krc-btn:focus-visible',
            '.kst-close:focus-visible',
            '.kst-toggle:focus-visible',
            '.kst-seg-btn:focus-visible',
            '.kst-reset:focus-visible',
        ):
            self.assertIn(selector, self.style)
        motion_start = self.style.index('@media (prefers-reduced-motion: reduce)')
        motion = self.style[motion_start:]
        self.assertIn('animation: none !important;', motion)
        self.assertIn('transition: none !important;', motion)
        # The media block still lives inside the component style block.
        self.assertGreater(motion.rindex('}'), 0)

    def test_kr_close_is_a_proper_button(self):
        start = self.style.index('.kr-close {')
        block = self.style[start:self.style.index('}', start) + 1]
        for marker in ('width: 32px;', 'height: 32px;', 'cursor: pointer;'):
            self.assertIn(marker, block)

    def test_result_focus_is_limited_to_finished_or_idle(self):
        self.assertIn(
            "if (resultVisible.value && (phase.value === 'finished' || phase.value === 'idle')) return 'result'",
            self.script)
        # User-opened dialogs are the only overlays that take focus.
        for marker in (
            "settings: '.kst-panel'",
            "proposal: '.krmf-panel'",
            "map: '.krm-panel:not(.krmf-panel)'",
            "duel: '.kduel-panel:not(.kduel-invite)'",
            "result: '.kr-panel'",
        ):
            self.assertIn(marker, self.script)
        self.assertNotIn('readyOpen', self.script[self.script.index('const localDialogKey'):self.script.index('let focusReturnEl')])
        self.assertNotIn('proposalOpen.value) return', self.script[self.script.index('const localDialogKey'):self.script.index('let focusReturnEl')])

    def test_script_setup_passes_node_check(self):
        check_node_syntax(self)

    def test_single_script_and_style_blocks(self):
        self.assertEqual(1, self.app_vue.count('<script setup>'))
        self.assertEqual(1, self.app_vue.count('</script>'))
        self.assertEqual(
            '<style scoped lang="scss" src="./styles/app.scss"></style>',
            self.app_vue[self.app_vue.index('<style'):self.app_vue.index('</style>') + len('</style>')],
        )


if __name__ == '__main__':
    unittest.main()
