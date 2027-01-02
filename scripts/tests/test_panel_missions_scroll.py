"""Checks for the scrollable 'Recent missions' table on the Work tab."""
import re
import unittest

from scripts.dashboard_assets import INDEX_HTML, STATIC, read


def _normalize_css(text):
    text = re.sub(r'/\*.*?\*/', '', text, flags=re.S)
    return re.sub(r'\s+', ' ', text)


def _rule_body(css, selector):
    pattern = re.escape(selector) + r'\s*\{([^}]*)\}'
    match = re.search(pattern, css)
    return match.group(1) if match else None


class PanelMissionsScrollTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read(INDEX_HTML)
        cls.css = _normalize_css(read(STATIC / 'css' / 'p0.css'))

    def test_recent_missions_container_has_scroll_class(self):
        match = re.search(
            r'<div[^>]*id="p0-missions-recent"[^>]*>(.*?)<tbody', self.html, flags=re.S)
        self.assertIsNotNone(match, 'card #p0-missions-recent not found')
        card = match.group(1)
        container = re.search(
            r'<div class="([^"]*\btable-container\b[^"]*)"[^>]*aria-label="Последние миссии"',
            card)
        self.assertIsNotNone(container, 'recent missions table-container not found')
        self.assertIn('p0-missions-scroll', container.group(1).split())

    def test_recent_missions_scroll_rules_bound_height_and_scroll(self):
        body = _rule_body(self.css, '#p0-missions-recent > .p0-missions-scroll')
        self.assertIsNotNone(body, 'scroll container rule missing')
        self.assertRegex(body, r'max-height\s*:\s*clamp\(')
        self.assertRegex(body, r'overflow-y\s*:\s*auto\b')
        self.assertRegex(body, r'overflow-x\s*:\s*auto\b')
        self.assertRegex(body, r'overscroll-behavior\s*:\s*contain\b')

    def test_recent_missions_sticky_header(self):
        body = _rule_body(self.css, '#p0-missions-recent thead th')
        self.assertIsNotNone(body, 'sticky header rule missing')
        self.assertRegex(body, r'position\s*:\s*sticky\b')
        self.assertRegex(body, r'top\s*:\s*0\b')
        self.assertRegex(body, r'z-index\s*:\s*\d+')

    def test_mobile_layout_resets_desktop_scroll(self):
        media = re.search(
            r'@media \(max-width: 900px\) \{((?:[^{}]|\{[^{}]*\})*?)'
            r'#p0-missions-recent thead th \{ position: static; \}', self.css)
        self.assertIsNotNone(media, 'mobile override for recent missions missing')
        self.assertRegex(media.group(1), r'#p0-missions-recent > \.p0-missions-scroll \{[^}]*'
                         r'max-height: none;[^}]*overflow: visible;')


if __name__ == '__main__':
    unittest.main()
