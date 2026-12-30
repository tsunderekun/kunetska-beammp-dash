"""KunetskaLeaderboard HUD stays split into a compact SFC plus local modules.

`app.vue` keeps the template and wiring, logic lives in relative ESM modules
under `hud/`, styles in one `styles/app.scss` loaded through the style `src`
attribute. BeamNG's runtime only prefetches SCSS files from its own file index,
so mod-local SCSS `@import`/`@use` partials do not resolve; keep the stylesheet
self-contained. Everything is packed recursively from the client mod zip, so
relative imports must resolve inside that folder and no `@/` alias is used for
our own files.
"""

import re
import unittest
from pathlib import Path

from scripts.hud_assets import (
    HUD_BUDGETS, HUD_DIR, APP_VUE, check_node_syntax, hud_assets,
    module_budget, read,
)

IMPORT_RE = re.compile(
    r"""^\s*(?:import|export)\s+(?:[^'"]*?\s+from\s+)?['"]([^'"]+)['"]""",
    re.M)
STYLE_IMPORT_RE = re.compile(
    r"""^\s*@(?:import|use|forward)\s+(?:url\()?['"]([^'"]+)['"]""", re.M)

STYLE_SECTIONS = (
    '/* ===== Ring format',
    '/* ===== Race intro',
    '/* ===== Centre countdown',
    '/* ===== Full-screen result standings',
    '/* ===== Pre-race roulette',
    '/* ===== Mystery ("???") sphere',
    '/* ===== Accumulated catch-up boost',
    '/* ===== Player-proposed race vote dialog',
    '/* ===== Player-proposed map change',
    '/* ===== Race proposal type picker',
    '/* ===== 1x1 duel HUD',
    '/* ===== Map vote (100% agreement)',
    '/* ===== Ready-check before the start',
    '/* ===== Header controls',
    '/* ===== Compact mode',
    '/* ===== HUD scale',
    '/* ===== Class abilities',
    '/* ===== Solo missions',
    '/* ===== Settings popover',
    '@media (prefers-reduced-motion: reduce)',
)


class HudModularityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.assets = hud_assets()
        cls.app = cls.assets.app_vue

    def test_app_vue_stays_compact(self):
        lines = self.app.splitlines()
        self.assertLessEqual(len(lines), HUD_BUDGETS['app_vue'],
                             'app.vue grew back into a monolith')
        self.assertEqual(1, self.app.count('<script setup>'))
        self.assertEqual(1, self.app.count('</script>'))
        self.assertEqual(
            1, self.app.count('<style scoped lang="scss" src="./styles/app.scss"></style>'))
        self.assertEqual(1, self.app.count('<style'))
        self.assertEqual(1, self.app.count('</style>'))
        self.assertLessEqual(len(self.assets.template.splitlines()),
                             HUD_BUDGETS['template'])

    def test_relative_imports_resolve_inside_hud_folder(self):
        script = self.app.split('<script setup>', 1)[1].split('</script>', 1)[0]
        imports = IMPORT_RE.findall(script)
        relative = [spec for spec in imports if spec.startswith('./')]
        self.assertGreaterEqual(len(relative), 10)
        for spec in relative:
            self.assertTrue((HUD_DIR / spec).is_file(), spec)
        # Bare imports stay the official SFC services only.
        absolute = {spec for spec in imports if not spec.startswith('.')}
        self.assertEqual({'vue', '@/services/events', '@/bridge'}, absolute)

        # Single external stylesheet, no mod-local SCSS imports (not resolvable
        # by the BeamNG runtime file index for mod UI apps).
        self.assertEqual(1, len(self.assets.style_files))
        self.assertEqual(HUD_DIR / 'styles' / 'app.scss', self.assets.style_files[0])
        self.assertEqual([], STYLE_IMPORT_RE.findall(self.app))
        self.assertEqual([], STYLE_IMPORT_RE.findall(self.assets.style))

    def test_every_module_is_wired_and_small(self):
        modules = list((HUD_DIR / 'hud').glob('*.js'))
        self.assertEqual(len(modules), len(self.assets.modules))
        self.assertEqual(set(modules), set(self.assets.modules))
        total = 0
        for path in modules:
            with self.subTest(module=path.name):
                lines = len(read(path).splitlines())
                total += lines
                self.assertGreater(lines, 0)
                self.assertLessEqual(
                    lines, module_budget(path.name), f'{path.name} is too large')
                source = read(path)
                self.assertNotIn('@/', source)
                self.assertIn('export function create', source)
                for spec in IMPORT_RE.findall(source):
                    self.assertTrue(spec.startswith('./') or spec == 'vue', spec)
        with self.subTest(total=total):
            self.assertLessEqual(total, HUD_BUDGETS['hud_js_total'],
                                 'hud/*.js total size is too large')

    def test_lobby_module_has_its_own_tighter_budget(self):
        self.assertLessEqual(
            len(read(HUD_DIR / 'hud' / 'lobby.js').splitlines()),
            HUD_BUDGETS['modules']['lobby.js'])

    def test_style_sheet_covers_every_section(self):
        style_files = list((HUD_DIR / 'styles').glob('*.scss'))
        self.assertEqual([HUD_DIR / 'styles' / 'app.scss'], style_files)
        self.assertEqual(set(style_files), set(self.assets.style_files))
        source = read(style_files[0])
        self.assertGreater(len(source.splitlines()), 0)
        self.assertLessEqual(len(source.splitlines()), HUD_BUDGETS['style'])
        self.assertNotIn('@/', source)
        self.assertEqual([], STYLE_IMPORT_RE.findall(source))
        for marker in STYLE_SECTIONS:
            with self.subTest(section=marker):
                self.assertIn(marker, self.assets.style)

    def test_script_extracts_still_contain_feature_entry_points(self):
        for marker in (
            "const HUD_PREFS_KEY = 'kunetskaHud.prefs.v1'",
            'function applyStandings(data)',
            'function applyMusicEvent(payload)',
            'function applyRoulette(payload)',
            'function applyMystery(payload)',
            'function applyAbilities(payload)',
            'function applyRing(payload)',
            'function applyFairnessViolation(payload)',
            'function applyReadyCheck(payload)',
            'function applyProposal(payload)',
            'function applyMapVote(payload)',
            'function applyDuelStatus(payload)',
            'function applyResult(payload)',
            'new Audio()',
            'new XMLHttpRequest()',
            "engineLua('ke_uiHudReady()')",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.assets.script)

    def test_event_subscriptions_match_unsubscriptions(self):
        script = self.assets.script
        on_events = set(re.findall(
            r"events\.on\('([^']+)',\s*([A-Za-z_$][\w$]*)\)", script))
        off_events = set(re.findall(
            r"events\.off\('([^']+)',\s*([A-Za-z_$][\w$]*)\)", script))
        self.assertTrue(on_events)
        self.assertEqual(on_events, off_events)
        self.assertGreaterEqual(len(on_events), 20)

    def test_all_js_sources_pass_node_check(self):
        check_node_syntax(self)

    def test_template_still_wires_key_overlays(self):
        # The car intro card must not sit behind the draw panel: the roulette
        # reveals the same car, so show the intro only after it is gone.
        self.assertIn('introVisible && intro && !rouletteVisible', self.assets.template)
        for marker in (
            'class="kl-root"',
            ':style="hudStyleVars"',
            'class="kl-ring"',
            'class="ki-overlay"',
            'class="ki-track"',
            'class="kl-track"',
            'class="kr-track"',
            'class="kru-overlay"',
            'class="kr-overlay"',
            'class="kmz-panel"',
            'class="kb-panel"',
            'class="kab-panel"',
            'class="krp-overlay"',
            'v-if="proposalPickerOpen" class="krp-overlay krmf-overlay"',
            'v-if="mapPickerOpen" class="krp-overlay"',
            'v-if="mapVoteOpen" class="krp-overlay krmv-overlay"',
            'v-if="duelPickerOpen" class="krp-overlay kduel-overlay"',
            'class="krc-overlay"',
            'class="kst-panel"',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.assets.template)

    def test_race_track_name_wiring(self):
        script = self.assets.script
        for marker in (
            "const trackName = ref('')",
            'function applyRaceTrack(payload)',
            "events.on('KunetskaRaceTrack', applyRaceTrack)",
            "events.off('KunetskaRaceTrack', applyRaceTrack)",
            'applyRaceTrack(data.track)',
            'applyRaceTrack(payload.track)',
            'trackName, phaseLabel',
        ):
            with self.subTest(script=marker):
                self.assertIn(marker, script)
        template = self.assets.template
        for marker in (
            'v-if="trackName"',
            '{{ trackName }}',
            'class="ki-track"',
            'class="kl-track"',
            'class="kr-track"',
        ):
            with self.subTest(template=marker):
                self.assertIn(marker, template)
        # Track names are plain text, never rendered as raw HTML.
        self.assertNotIn('v-html', template)
        for marker in (
            '.ki-track {',
            '.kl-track {',
            '.kr-track {',
            '.kl-compact .kl-track,',
        ):
            with self.subTest(style=marker):
                self.assertIn(marker, self.assets.style)


class HudBeamNgPaletteTests(unittest.TestCase):
    """The HUD follows BeamNG's in-game palette: black surfaces, neutral text,
    BeamNG orange accent (#ff6600) and restrained green/red status colours."""

    @classmethod
    def setUpClass(cls):
        cls.assets = hud_assets()
        cls.style = cls.assets.style
        cls.script = cls.assets.script
        cls.vue = cls.assets.vue

    def _block(self, selector):
        start = self.style.index(selector + ' {')
        end = self.style.index('}', start)
        return self.style[start:end + 1]

    def test_old_blue_black_blue_gray_and_gold_palette_is_gone(self):
        for token in (
            'rgb(10 12 16', 'rgb(16 20 27', 'rgb(9 11 15',
            'rgba(10, 12, 16', 'rgba(9, 11, 15', 'rgba(18, 22, 30',
            'rgba(24, 58, 84', 'rgba(4, 6, 10', 'rgba(8, 10, 14',
            '#0a0c10', '#12151a', '#e9edf3', 'rgba(233, 237, 243',
            '#ff9b3d', 'rgba(255, 155, 61', '#ffb066', '#ff8a4a',
            '#ffd46a', '#ffd25a', '#ffd24a', '#ffe6a3', '#fff0c2',
            'rgba(255, 210,', 'rgba(255, 212,',
            '#3fa9f5', '#ffb020', '#ffd166', '#d9a916',
            '#4be38a', '#57d98a', '#6fcf97', '#8ff0b4',
            '#ff5f5f', '#ff7a7a', '#ff8c8c', '#ffa8a8', '#ffb1a6',
            '#d08a4e', '#cdd3da', '#dfe5ec',
        ):
            with self.subTest(token=token):
                self.assertNotIn(token, self.vue)

    def test_beamng_orange_accent_and_neutral_ink(self):
        for marker in (
            '#ff6600',
            'rgba(255, 102, 0,',
            'color: #f0f0f0;',
            'color: #ffffff;',
            'outline: 2px solid #ffa64d;',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.style)

    def test_status_colours_use_restrained_green_and_red(self):
        for marker in (
            '#5fd68a', '#8fe8ad', 'rgba(95, 214, 138,',
            '#ff5c5c', '#ff9a9a', 'rgba(255, 92, 92,',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.style)

    def test_panel_surfaces_are_neutral_black_with_opacity(self):
        for selector in (
            '.kl-root', '.kl-ring', '.kmz-panel', '.kb-panel',
        ):
            with self.subTest(selector=selector):
                block = self._block(selector)
                self.assertIn('rgb(0 0 0 /', block)
                self.assertIn('var(--kl-hud-opacity', block)
                self.assertNotIn('rgb(16 20 27', block)
                self.assertNotIn('rgb(9 11 15', block)
                self.assertNotIn('rgb(10 12 16', block)

    def test_modal_overlays_stay_opaque_at_low_hud_opacity(self):
        # The opacity slider is for the compact HUD surfaces over the road.
        # Results, roulette, intro, proposals, ready-check, settings popover
        # and the sticky table header must not reveal the world/car or rows
        # behind their text when the HUD is made translucent.
        for selector in (
            '.kl-head', '.ki-panel', '.kc-drag', '.kr-panel', '.kru-panel',
            '.krp-panel', '.krc-panel', '.kst-panel',
        ):
            with self.subTest(selector=selector):
                block = self._block(selector)
                self.assertNotIn('var(--kl-hud-opacity', block)
                self.assertIn('rgb(', block)
                self.assertRegex(block, r'rgb\((?:0 0 0|20 20 20) / 0\.(?:8|9\d?)\b')

    def test_root_opacity_scales_the_black_surface(self):
        block = self._block('.kl-root')
        self.assertIn(
            'background: rgb(0 0 0 / calc(0.85 * var(--kl-hud-opacity, 1)));',
            block)
        self.assertIn('color: #f0f0f0;', block)
        self.assertNotIn('backdrop-filter', block)

    def test_hud_js_fallback_colours_match_the_theme(self):
        self.assertIn("const rouletteColor = ref('#ff6600')", self.script)
        self.assertIn("return '#ff6600'", self.script)
        self.assertNotIn('#3fa9f5', self.script)


if __name__ == '__main__':
    unittest.main()
