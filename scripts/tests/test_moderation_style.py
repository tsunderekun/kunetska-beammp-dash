"""Moderation details in the Status tab use the dashboard card language."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INDEX_HTML = ROOT / 'dashboard' / 'templates' / 'index.html'
P0_JS = ROOT / 'dashboard' / 'static' / 'js' / 'p0.js'
P0_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'p0.css'


class ModerationStyleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = INDEX_HTML.read_text(encoding='utf-8')
        cls.js = P0_JS.read_text(encoding='utf-8')
        cls.css = P0_CSS.read_text(encoding='utf-8')

    def test_moderation_markup_uses_panel_sections(self):
        for marker in (
                'id="p0-moderation-details" class="p0-moderation"',
                'class="p0-moderation-summary"',
                'class="p0-moderation-chevron"',
                'class="p0-moderation-body"',
                'class="p0-moderation-bar"',
                'class="p0-field p0-moderation-search"',
                'class="p0-moderation-grid"',
                'class="p0-moderation-panel"',
                'class="p0-moderation-head"',
                'id="p0-whitelist-count" class="p0-moderation-count"',
                'id="p0-ban-count" class="p0-moderation-count"',
                'id="p0-mute-count" class="p0-moderation-count"',
                'id="p0-identities" class="p0-moderation-panel p0-moderation-identities"'):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.html)
        # Existing IDs and handlers stay intact for the JS wiring.
        for marker in ('id="p0-whitelist-toggle"', 'id="p0-moderation-filter"',
                       'id="p0-whitelist-list"', 'id="p0-ban-list"',
                       'id="p0-mute-list"', 'id="p0-identities-search"',
                       'id="p0-identities-shared"', 'id="p0-identities-list"'):
            with self.subTest(id=marker):
                self.assertIn(marker, self.html)

    def test_moderation_js_wraps_empty_states_and_rows(self):
        for marker in (
                "class=\"p0-moderation-empty\"",
                "class=\"p0-user-row p0-moderation-row\"",
                'class="p0-moderation-row-head"',
                'class="p0-dim p0-moderation-ids"',
                'class="p0-moderation-detail"',
                'class="p0-user-row p0-moderation-row p0-identity-row"',
                'class="p0-note is-warn p0-moderation-shared"'):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.js)
        # Empty list copy must be inside the styled empty-state div, not a bare
        # text node in a CSS grid.
        self.assertRegex(
            self.js,
            r'<div class="p0-moderation-empty">\' \+ p0Esc\(p0T\(\'Список пуст\'\)\) \+ \'</div>')

    def test_moderation_css_matches_panel_tokens(self):
        # The identities field sits in a vertical flex panel: the horizontal
        # bar's 220px flex-basis must not become a 220px-tall gap there.
        self.assertRegex(
            self.css,
            r'\.p0-moderation-bar \.p0-moderation-search\s*\{[^}]*flex:\s*1 1 220px;')
        self.assertRegex(
            self.css,
            r'\.p0-moderation-identities \.p0-moderation-search\s*\{[^}]*flex:\s*0 0 auto;')
        self.assertRegex(
            self.css,
            r'@media \(max-width: 640px\) \{[^}]*\.p0-moderation-bar \.p0-moderation-search \{ max-width: none; flex-basis: 100%; \}')
        root = self.css[self.css.index('.p0-moderation {'):]
        root = root[:root.index('}')]
        self.assertIn('background: var(--rc-surface-inset);', root)
        self.assertIn('border: 1px solid var(--rc-border-subtle);', root)
        for selector, marker in (
                ('.p0-moderation-summary', 'list-style: none;'),
                ('.p0-moderation-chevron', 'transform: rotate(-45deg);'),
                ('.p0-moderation-grid',
                 'grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));'),
                ('.p0-moderation-panel', 'background: var(--rc-surface-1);'),
                ('.p0-moderation-count', 'font-family: var(--rc-font-mono);'),
                ('.p0-moderation-row', 'background: var(--rc-surface-2);'),
                ('.p0-moderation-empty', 'border: 1px dashed var(--rc-border);'),
                ('.p0-moderation-shared', 'background: var(--rc-warn-soft);')):
            with self.subTest(selector=selector):
                self.assertRegex(
                    self.css,
                    re.escape(selector) + r'\s*\{[^}]*' + re.escape(marker))
        self.assertIn('.p0-moderation-identities[hidden] { display: none; }', self.css)
        self.assertIn('.p0-moderation-grid { grid-template-columns: 1fr; }', self.css)
        self.assertRegex(
            self.css,
            r'(?s)@media \(max-width: 640px\) \{.*?\.p0-moderation-grid \{ grid-template-columns: 1fr; \}')


if __name__ == '__main__':
    unittest.main()
