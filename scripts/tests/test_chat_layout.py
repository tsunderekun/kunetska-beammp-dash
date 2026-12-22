"""Chat composer and feed share the same card frame so headers align."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'app.css'
TOKENS_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'tokens.css'
INDEX_HTML = ROOT / 'dashboard' / 'templates' / 'index.html'


class ChatLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = APP_CSS.read_text(encoding='utf-8')
        cls.tokens = TOKENS_CSS.read_text(encoding='utf-8')
        cls.html = INDEX_HTML.read_text(encoding='utf-8')

    def test_both_chat_columns_are_cards_with_headers_outside_content(self):
        for sel in ('.chat-composer', '.chat-feed-panel'):
            match = re.search(re.escape(sel) + r'\s*\{([^}]*)\}', self.app)
            self.assertIsNotNone(match, sel)
            block = match.group(1)
            with self.subTest(sel=sel):
                self.assertIn('background: var(--card-bg);', block)
                self.assertIn('border: 1px solid var(--card-border);', block)
                self.assertIn('padding: 18px 20px;', block)

    def test_panel_heads_precede_content_in_both_columns(self):
        composer = self.html[self.html.index('class="chat-composer"'):]
        composer = composer[:composer.index('class="chat-feed-panel"')]
        self.assertLess(
            composer.index('class="panel-head"'),
            composer.index('class="chat-compose-row"'))
        feed = self.html[self.html.index('class="chat-feed-panel"'):]
        feed = feed[:feed.index('</section>', self.html.index('class="chat-feed-panel"'))]
        self.assertLess(
            feed.index('class="panel-head"'),
            feed.index('class="chat-feed-wrap"'))

    def test_theme_overrides_cover_feed_panel(self):
        self.assertGreaterEqual(
            self.tokens.count('html[data-theme="liquid-glass"] .chat-feed-panel,'), 1)
        self.assertIn(
            'html[data-theme="material"] .chat-composer,\n'
            'html[data-theme="material"] .chat-feed-panel {',
            self.tokens)
        self.assertIn('.chat-composer, .chat-feed-panel, .table-container', self.tokens)


if __name__ == '__main__':
    unittest.main()
