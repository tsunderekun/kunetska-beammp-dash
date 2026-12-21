"""HUD accessibility and overlay behaviour checks for KunetskaLeaderboard."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VUE = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'ui' / 'modules'
       / 'apps' / 'KunetskaLeaderboard' / 'app.vue')


class HudAccessibilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vue = VUE.read_text(encoding='utf-8')
        script = cls.vue.split('<script setup>', 1)[1].split('</script>', 1)[0]
        cls.script = script
        cls.style = cls.vue.split('<style scoped lang="scss">', 1)[1]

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
        self.assertIn('class="kr-count"', self.vue)
        self.assertNotIn('<div class="kr-count"', self.vue)
        self.assertIn('@click="dismissResult"', self.vue)
        start = self.vue.index('class="kr-count"')
        btn_start = self.vue.rindex('<button', 0, start)
        block = self.vue[btn_start:self.vue.index('</button>', start)]
        self.assertIn('type="button"', block)
        self.assertIn(':aria-label="t(\'Закрыть результаты\', \'Close results\')"', block)
        self.assertNotIn('style="cursor:pointer"', self.vue)

    def test_music_and_settings_controls_have_accessible_names(self):
        for marker in (
            ':aria-label="musicMuted ? t(\'Включить музыку\', \'Unmute music\') : t(\'Выключить музыку\', \'Mute music\')"',
            ':aria-pressed="musicMuted"',
            ':aria-label="t(\'Громкость гоночного саундтрека\', \'Race soundtrack volume\')"',
            ':aria-valuetext="`${musicVolume}%`"',
            ':aria-label="t(\'Закрыть настройки\', \'Close settings\')"',
        ):
            self.assertIn(marker, self.vue)

    def test_focus_visible_and_reduced_motion_styles(self):
        self.assertIn(':focus-visible', self.style)
        self.assertIn('outline: 2px solid', self.style)
        for selector in (
            '.kl-gear:focus-visible',
            '.kl-recover:focus-visible',
            '.kl-propose:focus-visible',
            '.kl-mute:focus-visible',
            '.kl-music-range:focus-visible',
            '.kr-count:focus-visible',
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

    def test_kr_count_css_resets_button_defaults(self):
        start = self.style.index('.kr-count {')
        block = self.style[start:self.style.index('}', start) + 1]
        for marker in ('border: none;', 'background: none;', 'cursor: pointer;'):
            self.assertIn(marker, block)

    def test_script_setup_passes_node_check(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node is required')
        with tempfile.TemporaryDirectory(prefix='ke-hud-') as tmp:
            path = Path(tmp) / 'app-script.mjs'
            path.write_text(self.script, encoding='utf-8')
            result = subprocess.run([node, '--check', str(path)],
                                    capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr + result.stdout)

    def test_single_script_and_style_blocks(self):
        self.assertEqual(1, self.vue.count('<script setup>'))
        self.assertEqual(1, self.vue.count('</script>'))
        self.assertEqual(1, self.vue.count('<style scoped lang="scss">'))
        self.assertEqual(1, self.vue.count('</style>'))


if __name__ == '__main__':
    unittest.main()
