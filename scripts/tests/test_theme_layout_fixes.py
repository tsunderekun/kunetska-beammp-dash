"""Regression checks for theme-matched preset highlights and badge padding."""

import io
import os
import re
import unittest

from scripts.dashboard_assets import bundle_index

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
INDEX = os.path.join(ROOT, 'dashboard', 'templates', 'index.html')
P0_CSS = os.path.join(ROOT, 'dashboard', 'static', 'css', 'p0.css')
APP_CSS = os.path.join(ROOT, 'dashboard', 'static', 'css', 'app.css')
TOKENS = os.path.join(ROOT, 'dashboard', 'static', 'css', 'tokens.css')


def read(path):
    with io.open(path, encoding='utf-8') as handle:
        return handle.read()


class ThemeLayoutFixTests(unittest.TestCase):
    def setUp(self):
        self.index = bundle_index()
        self.p0 = read(P0_CSS)
        self.app = read(APP_CSS)
        self.tokens = read(TOKENS)

    def test_events_action_bar_aligns_groups_and_wraps_right_side(self):
        self.assertIn('class="ev-action-side"', self.index)
        block = re.search(r'\.ev-action-bar\s*\{([^}]*)\}', self.index)
        self.assertIsNotNone(block)
        body = block.group(1)
        self.assertIn('align-items: flex-start', body)
        self.assertIn('margin-bottom: 14px', body)
        side = re.search(r'\.ev-action-side\s*\{([^}]*)\}', self.index)
        self.assertIsNotNone(side)
        self.assertIn('border-left: 1px solid var(--card-border)', side.group(1))
        # Mobile layout must stack the whole right-hand side instead of leaving
        # the stop group with its own border-left.
        self.assertRegex(self.index, r'\.ev-action-side\s*\{[^}]*flex-direction:\s*column')

    def test_preset_highlight_uses_theme_tokens(self):
        self.assertIn('--preset-active-accent', self.p0)
        self.assertIn('background: var(--preset-active-bg)', self.p0)
        self.assertIn('box-shadow: inset 2px 0 0 var(--preset-active-accent)', self.p0)
        self.assertIn('.race-preset-badge[data-kind="builtin"] {', self.p0)
        badge = self.p0[self.p0.index('.race-preset-badge[data-kind="builtin"]'):]
        badge = badge[:badge.index('}')]
        self.assertIn('color: var(--rc-text-muted)', badge)
        self.assertNotIn('var(--rc-ok)', badge)
        self.assertNotIn('inset 2px', badge)
        for theme in ('ocean', 'emerald', 'motorsport', 'violet', 'liquid-glass',
                      'beamng-classic', 'beamng-modern', 'beamng-legacy'):
            block = re.search(r'html\[data-theme="%s"\]\s*\{(.*?)\n\}' % theme, self.tokens, re.S)
            self.assertIsNotNone(block, theme)
            self.assertIn('--preset-active-accent: var(--rc-accent)', block.group(1), theme)
        material = re.search(r'html\[data-theme="material"\]\s*\{(.*?)\n\}', self.tokens, re.S)
        self.assertIn('--preset-active-accent: var(--md-primary)', material.group(1))
        self.assertIn('--preset-active-bg: var(--md-primary-container)', material.group(1))

    def test_status_badge_padding_is_not_stripped_by_reset(self):
        # tokens.css primitives use :where() (zero specificity); the page-wide
        # `* { padding: 0 }` reset needs a real class rule to win.
        self.assertRegex(self.p0, r'\.status-badge\s*\{\s*padding:\s*2px var\(--rc-space-2\);')
        material = re.search(r'html\[data-theme="material"\] \.status-badge,\s*html\[data-theme="liquid-glass"\] \.status-badge\s*\{(.*?)\}', self.tokens, re.S)
        self.assertIsNotNone(material)
        self.assertIn('padding: 3px 11px', material.group(1))
        self.assertIn('min-height: 24px', material.group(1))

    def test_module_health_stays_on_one_line(self):
        block = re.search(r'\.p0-module-health\s*\{([^}]*)\}', self.p0)
        self.assertIsNotNone(block)
        self.assertIn('white-space: nowrap', block.group(1))

    def test_pool_cards_join_radius_layer(self):
        layer = self.tokens[self.tokens.index('Radius layer'):]
        self.assertIn('.ev-pool-card)', layer)
        self.assertIn('border-radius: var(--radius-small);', layer)

    def test_desktop_uses_a_single_scroll_container(self):
        # The page itself must not scroll on desktop: only .content-area does.
        # Absolute .sr-only labels inside panes would otherwise escape clipping
        # and stretch the root document, producing a second scrollbar.
        self.assertRegex(self.app, r'html\s*\{\s*height:\s*100%;\s*overflow:\s*hidden;\s*\}')
        body = re.search(r'body\s*\{([^}]*)\}', self.app)
        self.assertIsNotNone(body)
        self.assertIn('height: 100dvh;', body.group(1))
        self.assertIn('overflow: hidden;', body.group(1))
        content = re.search(r'\.content-area\s*\{([^}]*)\}', self.app)
        self.assertIsNotNone(content)
        self.assertIn('position: relative;', content.group(1))
        self.assertIn('overflow-y: auto;', content.group(1))
        self.assertIn('height: 100dvh;', content.group(1))
        # Below 900px the document scrolls again, as one column.
        mobile = self.app[self.app.index('@media (max-width: 900px)'):]
        mobile = mobile[:mobile.index('.app-layout {')]
        self.assertIn('height: auto;', mobile)
        self.assertIn('overflow: visible;', mobile)

    def test_sidebar_hides_native_scrollbar_and_fits_collapsed_rail(self):
        self.assertIn('.sidebar,\n    .sidebar-nav {\n      scrollbar-width: none;', self.index)
        self.assertIn('.sidebar::-webkit-scrollbar,\n    .sidebar-nav::-webkit-scrollbar {', self.index)
        scrollbar_rule = self.index[self.index.index('.sidebar-nav::-webkit-scrollbar {'):]
        self.assertIn('display: none;', scrollbar_rule[:160])
        self.assertIn('.sidebar.collapsed .nav-item { justify-content: center; padding: 10px 0; }', self.index)
        self.assertIn('.sidebar.collapsed .sidebar-nav { padding: 8px 0; }', self.index)

    def test_updates_strip_centres_text_chip_and_button(self):
        self.assertIn('.p0-inline-form.mods-updates {\n  align-items: center;', self.p0)
        self.assertIn('.p0-inline-form.mods-updates > * {\n  align-self: center;', self.p0)

    def test_bulk_actions_and_pool_actions_centre_their_rows(self):
        self.assertIn('.p0-bulk {\n  align-items: center;\n}', self.p0)
        self.assertIn('.p0-bulk > * {\n  align-self: center;\n}', self.p0)
        self.assertIn('class="ev-pool-actions"', self.index)
        self.assertIn('.ev-pool-actions .ev-check {\n      align-items: center;\n      margin-bottom: 0;\n    }', self.index)

    def test_status_and_metrics_adapt_on_small_laptops(self):
        self.assertIn('@media (max-width: 1200px) and (min-width: 901px)', self.index)
        self.assertIn('.status-rail { grid-template-columns: 1fr; }', self.index)
        self.assertIn('overflow-wrap: break-word;', self.index)
        self.assertIn('@media (max-width: 1100px) { .p0-metrics-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }', self.p0)

    def test_metric_charts_use_smooth_curves_and_theme_area_fill(self):
        js = read(os.path.join(ROOT, 'dashboard', 'static', 'js', 'p0.js'))
        self.assertIn('function p0MetricCurve(points)', js)
        self.assertIn("d += ' C '", js)
        self.assertIn("class=\"p0-metric-area\"", js)
        self.assertIn("class=\"p0-metric-line\"", js)
        self.assertNotIn('<polyline points="' + "' + points.join", js)
        self.assertIn('.p0-metric-line { fill: none;', self.p0)
        self.assertIn('stroke-linecap: round', self.p0)
        self.assertIn('html[data-theme="material"] .p0-metric-area,', self.p0)
        self.assertIn('html[data-theme="liquid-glass"] .p0-metric-area { opacity: 1; }', self.p0)
        self.assertIn('html[data-theme="liquid-glass"] .p0-metric-line { filter: drop-shadow(0 0 4px currentColor); }', self.p0)

    def test_metric_charts_share_one_baseline_when_headers_wrap(self):
        self.assertIn('.p0-metric { min-width: 0; display: flex; flex-direction: column; }', self.p0)
        self.assertIn('margin-bottom: 6px;', self.p0[self.p0.index('.p0-metric-head {'):self.p0.index('.p0-metric-value {')])
        self.assertIn('.p0-metric svg { display: block; width: 100%; height: 48px; margin: auto 0 2px;', self.p0)
        self.assertIn('html[data-theme="liquid-glass"] .p0-metric svg { height: 56px; margin: auto 0 4px; }', self.p0)

    def test_liquid_glass_keeps_radius_badge_and_preset_markers(self):
        glass = re.search(r'html\[data-theme="liquid-glass"\]\s*\{(.*?)\n\}', self.tokens, re.S)
        self.assertIsNotNone(glass)
        body = glass.group(1)
        self.assertIn('--radius-panel: var(--radius-lg)', body)
        self.assertIn('--radius-input: var(--radius-md)', body)
        self.assertIn('--preset-active-accent: var(--rc-accent)', body)
        self.assertIn('html[data-theme="liquid-glass"] .status-badge', self.tokens)
        self.assertIn('corner-shape: squircle', self.tokens)
        self.assertIn('prefers-reduced-transparency: reduce', self.tokens)
        self.assertIn('prefers-contrast: more', self.tokens)

    def test_notifications_form_has_compact_wide_grid(self):
        media = self.p0[self.p0.index('@media (min-width: 1360px)'):]
        media = media[:media.index('#p0-stat-list')]
        self.assertIn('#p0-notify-form {', media)
        self.assertIn('display: grid', media)
        self.assertIn('grid-template-columns: repeat(2, minmax(0, 1fr))', media)
        self.assertIn('#p0-notify-form > .p0-notify-core,', media)
        self.assertIn('#p0-notify-form .p0-notify-events-groups { grid-template-columns: repeat(4, minmax(0, 1fr))', media)
        self.assertIn('#p0-notify-form .p0-notify-events-grid { grid-template-columns: minmax(0, 1fr)', media)
        self.assertIn('#p0-notify-form .p0-notify-grid--timings { grid-template-columns: repeat(2, minmax(0, 1fr))', media)


    def test_motion_and_layout_shift_guards(self):
        # Action hint reserves its line instead of toggling display:none.
        hint = re.search(r'\.ev-action-hint\s*\{([^}]*)\}', self.app)
        self.assertIsNotNone(hint)
        self.assertIn('min-height: 17px;', hint.group(1))
        self.assertNotIn('.ev-action-hint:empty { display: none; }', self.app)
        # Mobile toasts keep one bottom anchor while chat opens/closes.
        self.assertNotIn('body.chat-open #toast-container', self.app)
        # Progress bars animate transform, not width.
        vital = re.search(r'\.vital-fill\s*\{([^}]*)\}', self.app)
        self.assertIsNotNone(vital)
        self.assertIn('transform-origin: left center;', vital.group(1))
        self.assertIn('transition: transform 200ms var(--ease-out);', vital.group(1))
        self.assertNotIn('transition: width', self.app)
        self.assertNotIn('transition: width', self.tokens)
        meter = self.tokens[self.tokens.index(':where(.meter-fill) {'):]
        meter = meter[:meter.index('}')]
        self.assertIn('transform-origin: left center;', meter)
        self.assertIn('transition: transform var(--rc-transition-slow);', meter)
        core = read(os.path.join(ROOT, 'dashboard', 'static', 'js', 'app-core.js'))
        mods = read(os.path.join(ROOT, 'dashboard', 'static', 'js', 'app-mods.js'))
        self.assertIn('sbCpuBar.style.transform = `scaleX(', core)
        self.assertIn('sbRamBar.style.transform = `scaleX(', core)
        self.assertIn('sbDiskBar.style.transform = `scaleX(', core)
        self.assertNotIn(".style.width = `${pct}%`", mods)
        self.assertIn("syncProgressFill').style.transform = `scaleX(${pct / 100})`", mods)
        self.assertIn("syncProgressFill').style.transform = 'scaleX(1)'", mods)
        # Legacy timing curves use the shared ease-out.
        self.assertNotIn('cubic-bezier(0.32, 0.72, 0, 1)', self.app)
        self.assertNotIn('transition: transform 0.15s ease', self.p0)
        self.assertNotIn('transition: color 0.15s ease', self.p0)


if __name__ == '__main__':
    unittest.main()
