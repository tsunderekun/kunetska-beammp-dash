"""Final UI regression checks: destructive-confirm focus trap and HUD zoom."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.dashboard_assets import bundle_index
from scripts.hud_assets import hud_assets, check_node_syntax

ROOT = Path(__file__).resolve().parents[2]
INDEX_HTML = ROOT / 'dashboard' / 'templates' / 'index.html'
VUE = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'ui' / 'modules'
       / 'apps' / 'KunetskaLeaderboard' / 'app.vue')


def extract_js_function(source, name):
    start = source.index(f'function {name}(')
    brace = source.index('{', start)
    depth = 0
    for pos in range(brace, len(source)):
        char = source[pos]
        if char == '{':
            depth += 1
        elif char == '}':
            depth -= 1
            if depth == 0:
                return source[start:pos + 1]
    raise AssertionError(f'unterminated function {name}')


class DestructiveConfirmFocusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = bundle_index()
        cls.script = cls.html.split('<script>', 1)[1].split('</script>', 1)[0]
        cls.trap = extract_js_function(cls.script, 'trapDestructiveConfirmFocus')

    def test_trap_recovers_focus_outside_modal_and_keeps_cycle(self):
        self.assertIn('modal.contains(active)', self.trap)
        self.assertIn('first.focus()', self.trap)
        self.assertIn('last.focus()', self.trap)
        self.assertIn('modal.focus()', self.trap)
        self.assertIn('tabindex="-1"', self.html)
        self.assertIn(
            'id="destructiveConfirmModal" role="alertdialog" aria-modal="true" tabindex="-1"',
            self.html,
        )

    def test_escape_still_closes_destructive_confirm(self):
        keydown = self.script[self.script.index(
            "const destructive = document.getElementById('destructiveConfirmModal');"
        ):]
        keydown = keydown[:keydown.index("if (event.key === 'Tab')", 0) + 120]
        self.assertIn("if (event.key === 'Escape')", keydown)
        self.assertIn('closeDestructiveConfirm(false)', keydown)
        self.assertIn('trapDestructiveConfirmFocus(event)', keydown)

    def test_trap_behaviour_in_node(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node is required')
        harness = r"""
const fs = require('fs');
const vm = require('vm');
const source = fs.readFileSync(process.argv[2], 'utf8');
const context = { console };
vm.createContext(context);
vm.runInContext(source + '\n;globalThis.__trap = trapDestructiveConfirmFocus;', context);

function makeEl(name, visible = true) {
  return {
    name,
    getClientRects() { return visible ? [{}] : []; },
    focus() { doc.activeElement = this; },
  };
}
const cancel = makeEl('cancel');
const ok = makeEl('ok');
const outside = makeEl('outside');
const modal = {
  name: 'modal',
  items: [cancel, ok],
  querySelectorAll() { return this.items; },
  contains(el) { return el === this || this.items.includes(el); },
  focus() { doc.activeElement = this; },
};
const doc = {
  activeElement: outside,
  getElementById(id) { return id === 'destructiveConfirmModal' ? modal : null; },
};
context.document = doc;

function press(key, shiftKey = false) {
  let prevented = false;
  context.__trap({
    key,
    shiftKey,
    preventDefault() { prevented = true; },
  });
  return prevented;
}
function assert(cond, message) {
  if (!cond) throw new Error(message);
}

// Tab from outside the modal pulls focus to the first control.
doc.activeElement = outside;
assert(press('Tab') === true, 'outside Tab must be prevented');
assert(doc.activeElement === cancel, 'outside Tab must focus first control');

// Shift+Tab from outside wraps to the last control.
doc.activeElement = outside;
assert(press('Tab', true) === true, 'outside Shift+Tab must be prevented');
assert(doc.activeElement === ok, 'outside Shift+Tab must focus last control');

// Cyclic Tab inside the modal still wraps at both ends.
doc.activeElement = ok;
assert(press('Tab') === true, 'Tab on last must be prevented');
assert(doc.activeElement === cancel, 'Tab on last must wrap to first');

doc.activeElement = cancel;
assert(press('Tab', true) === true, 'Shift+Tab on first must be prevented');
assert(doc.activeElement === ok, 'Shift+Tab on first must wrap to last');

// Tab between inner controls is left to the browser.
doc.activeElement = cancel;
assert(press('Tab') === false, 'Tab on first must not be intercepted');
assert(doc.activeElement === cancel, 'Tab on first must not move focus itself');

// No visible focusable elements: fall back to the dialog itself.
cancel.__visible = false;
modal.items = [makeEl('hidden', false)];
doc.activeElement = outside;
assert(press('Tab') === true, 'fallback Tab must be prevented');
assert(doc.activeElement === modal, 'fallback must focus the modal');
console.log('ok');
"""
        with tempfile.TemporaryDirectory(prefix='ke-focus-') as tmp:
            fn_path = Path(tmp) / 'trap.js'
            harness_path = Path(tmp) / 'harness.js'
            fn_path.write_text(self.trap, encoding='utf-8')
            harness_path.write_text(harness, encoding='utf-8')
            result = subprocess.run(
                [node, str(harness_path), str(fn_path)],
                capture_output=True, text=True,
            )
        self.assertEqual(0, result.returncode, result.stderr + result.stdout)
        self.assertIn('ok', result.stdout)


class HudOverlayZoomTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assets = hud_assets()
        cls.vue = assets.vue
        cls.template = assets.template
        cls.style = assets.style

    def test_fullscreen_overlays_receive_scale_class(self):
        for marker in (
            '<div class="ki-panel" :class="`kl-zoom-${hudPrefs.scale}`">',
            '<div class="kru-panel" :class="`kl-zoom-${hudPrefs.scale}`">',
            'class="kr-panel"',
            'class="kc-number" :class="[{ \'kc-go\': isCountdownGo }, `kl-zoom-${hudPrefs.scale}`]"',
            'class="kc-drag" :class="`kl-zoom-${hudPrefs.scale}`"',
        ):
            self.assertIn(marker, self.template)
        start = self.template.index('class="kr-panel"')
        self.assertIn(':class="`kl-zoom-${hudPrefs.scale}`"',
                      self.template[start:self.template.index('</div>', start)])

    def test_zoom_css_covers_overlays_for_120_only(self):
        start = self.style.index(f'/* ===== HUD scale')
        end = self.style.index('/* ===== Class abilities', start)
        block = self.style[start:end]
        for selector in ('.ki-panel', '.kru-panel', '.kr-panel',
                         '.kc-number', '.kc-drag'):
            self.assertIn(f'{selector}.kl-zoom-120', self.style)
        rule_match = re.search(
            r'([^{}]*\.kl-zoom-120[^{}]*)\{\s*zoom:\s*1\.2;',
            block,
        )
        self.assertIsNotNone(rule_match, 'missing zoom 1.2 rule')
        selectors = rule_match.group(1)
        for selector in ('.ki-panel', '.kru-panel', '.kr-panel',
                         '.kc-number', '.kc-drag'):
            self.assertIn(f'{selector}.kl-zoom-120', selectors)
        # The unreadable 80% zoom is gone; 100% has no zoom rule either.
        self.assertNotIn('.kl-zoom-80', self.style)
        self.assertNotIn('.kl-zoom-100', self.style)

    def test_120_percent_viewport_panels_do_not_overflow(self):
        self.assertIn('.kru-panel.kl-zoom-120', self.style)
        self.assertIn('.kr-panel.kl-zoom-120', self.style)
        self.assertIn('max-height: 73.33vh;', self.style)
        self.assertIn('.kst-panel.kl-zoom-120', self.style)
        self.assertIn('max-height: 63vh;', self.style)
        # The main panel compensates the zoom so it fits the app slot and
        # drops the secondary table columns instead of clipping names.
        root = self.style[self.style.index('.kl-root.kl-zoom-120 {'):]
        root = root[:root.index('}') + 1]
        self.assertIn('width: calc(100% / 1.2);', root)
        self.assertIn('height: calc(100% / 1.2);', root)
        self.assertIn('transform: scale(1.2);', root)
        self.assertIn('.kl-root.kl-zoom-120 .kl-dist', self.style)
        self.assertIn('.kl-root.kl-zoom-120 .kl-pen', self.style)

    def test_no_tiny_hud_fonts_below_07rem(self):
        sizes = [float(m.group(1))
                 for m in re.finditer(r'font-size\s*:\s*([0-9.]+)rem', self.style)]
        self.assertTrue(sizes)
        self.assertGreaterEqual(min(sizes), 0.7)

    def test_flat_hud_without_backdrop_filters_or_glow(self):
        self.assertNotIn('backdrop-filter', self.style)
        self.assertNotIn('filter:', self.style)
        self.assertNotIn('linear-gradient', self.style)
        self.assertNotIn('box-shadow', self.style)

    def test_progress_bars_use_transform_and_run_in_reduced_motion(self):
        self.assertIn(":style=\"{ transform: 'scaleX(' + boostBarPct + ')' }\"", self.template)
        self.assertIn(":style=\"{ transform: 'scaleX(' + readyBarPct + ')' }\"", self.template)
        self.assertNotIn('transition: width', self.style)
        self.assertIn('transition: transform 0.18s linear;', self.style)
        self.assertIn('transition: transform 0.4s linear;', self.style)
        motion = self.style[self.style.index('@media (prefers-reduced-motion: reduce)'):]
        animation_part = motion[:motion.index('transition: none !important;')]
        # The mystery progress bar carries state: it must not be frozen at 100%.
        self.assertNotIn('.kmz-bar-fill', animation_part)

    def test_mystery_reel_skips_idle_cycle_for_single_label(self):
        script = hud_assets().script
        self.assertIn("const MYSTERY_LABELS = ['???']", script)
        self.assertIn('if (MYSTERY_LABELS.length > 1) {', script)
        # No blur anywhere in the mystery tick animation.
        self.assertNotIn('filter: blur', self.style)

    def test_compact_mode_hugs_content_and_hides_chips_row(self):
        compact = self.style[self.style.index('.kl-compact {'):]
        block = compact[:compact.index('}') + 1]
        self.assertIn('height: auto;', block)
        self.assertIn('max-height: 100%;', block)
        self.assertIn('.kl-compact .kl-chips {', self.style)
        chips = self.style[self.style.index('.kl-compact .kl-chips {'):]
        self.assertIn('display: none;', chips[:chips.index('}') + 1])
        table = self.style[self.style.index('.kl-compact .kl-table {'):]
        self.assertIn('flex: 0 1 auto;', table[:table.index('}') + 1])


class ScriptSyntaxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = bundle_index()
        cls.html_script = cls.html.split('<script>', 1)[1].split('</script>', 1)[0]

    def _node_check(self, name, source):
        node = shutil.which('node')
        if not node:
            self.skipTest('node is required')
        with tempfile.TemporaryDirectory(prefix='ke-final-ui-') as tmp:
            path = Path(tmp) / name
            path.write_text(source, encoding='utf-8')
            result = subprocess.run([node, '--check', str(path)],
                                    capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr + result.stdout)

    def test_vue_script_setup_passes_node_check(self):
        check_node_syntax(self)

    def test_index_inline_script_passes_node_check(self):
        self._node_check('index-inline.js', self.html_script)

    def test_dashboard_chat_micro_labels_readable(self):
        for selector in ('.chat-badge {', '.chat-time {'):
            start = self.html.index(selector)
            block = self.html[start:self.html.index('}', start)]
            self.assertIn('font-size: 12px;', block)


if __name__ == '__main__':
    unittest.main()
