"""The System tab audit trail scrolls inside its card."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
P0_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'p0.css'
INDEX_HTML = ROOT / 'dashboard' / 'templates' / 'index.html'


class SystemAuditScrollTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p0 = P0_CSS.read_text(encoding='utf-8')
        cls.html = INDEX_HTML.read_text(encoding='utf-8')

    def test_audit_and_mods_cards_have_internal_vertical_scroll(self):
        self.assertIn('class="card p0-system-audit"', self.html)
        self.assertIn('id="p0-audit-body"', self.html)
        self.assertIn('class="card p0-system-mods"', self.html)
        self.assertIn('id="p0-mods-body"', self.html)
        match = re.search(
            r'\.p0-system-audit \.table-container,\s*\.p0-system-mods \.table-container\s*\{([^}]*)\}',
            self.p0)
        self.assertIsNotNone(match)
        block = match.group(1)
        self.assertRegex(block, r'max-height:\s*min\(58vh,\s*560px\);')
        self.assertRegex(block, r'overflow-y:\s*auto;')
        self.assertRegex(block, r'overscroll-behavior:\s*contain;')

    def test_table_headers_stay_sticky_and_mobile_override_safe(self):
        self.assertRegex(
            self.p0,
            r'\.p0-system-audit thead th,\s*\.p0-system-mods thead th\s*\{[^}]*position:\s*sticky;\s*top:\s*0;')
        # Mobile #pane-system .table-container set overflow-x: visible; the
        # card-specific selectors must keep the scroll container on mobile too.
        self.assertIn('#pane-system .p0-system-audit .table-container,', self.p0)
        self.assertIn('#pane-system .p0-system-mods .table-container { overflow-x: auto; }', self.p0)


if __name__ == '__main__':
    unittest.main()
