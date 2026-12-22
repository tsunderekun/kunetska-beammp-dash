"""KunetskaLeaderboard HUD stays split into a compact SFC plus local modules.

`app.vue` keeps the template and wiring, logic lives in relative ESM modules
under `hud/`, styles in Swift/SCSS partials under `styles/`. Everything is
packed recursively from the client mod zip, so relative imports must resolve
inside that folder and no `@/` alias is used for our own files.
"""

import re
import unittest
from pathlib import Path

from scripts.hud_assets import (
    HUD_DIR, APP_VUE, check_node_syntax, hud_assets, read,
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
        self.assertLessEqual(len(lines), 1500, 'app.vue grew back into a monolith')
        self.assertEqual(1, self.app.count('<script setup>'))
        self.assertEqual(1, self.app.count('</script>'))
        self.assertEqual(1, self.app.count('<style scoped lang="scss">'))
        self.assertEqual(1, self.app.count('</style>'))
        self.assertLessEqual(len(self.assets.template.splitlines()), 1050)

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

        style = self.app.split('<style scoped lang="scss">', 1)[1]
        style_imports = STYLE_IMPORT_RE.findall(style)
        self.assertGreaterEqual(len(style_imports), 3)
        for spec in style_imports:
            self.assertTrue(spec.startswith('./'), spec)
            self.assertTrue((HUD_DIR / spec).is_file(), spec)

    def test_every_module_is_wired_and_small(self):
        modules = list((HUD_DIR / 'hud').glob('*.js'))
        self.assertEqual(len(modules), len(self.assets.modules))
        self.assertEqual(set(modules), set(self.assets.modules))
        for path in modules:
            with self.subTest(module=path.name):
                lines = len(read(path).splitlines())
                self.assertGreater(lines, 0)
                self.assertLessEqual(lines, 900, f'{path.name} is too large')
                source = read(path)
                self.assertNotIn('@/', source)
                self.assertIn('export function create', source)
                for spec in IMPORT_RE.findall(source):
                    self.assertTrue(spec.startswith('./') or spec == 'vue', spec)

    def test_style_partials_cover_every_section(self):
        style_files = list((HUD_DIR / 'styles').glob('*.scss'))
        self.assertEqual(len(style_files), len(self.assets.style_files))
        self.assertEqual(set(style_files), set(self.assets.style_files))
        for path in style_files:
            with self.subTest(partial=path.name):
                source = read(path)
                self.assertGreater(len(source.splitlines()), 0)
                self.assertLessEqual(len(source.splitlines()), 900)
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
        for marker in (
            'class="kl-root"',
            ':style="hudStyleVars"',
            'class="kl-ring"',
            'class="ki-overlay"',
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


if __name__ == '__main__':
    unittest.main()
