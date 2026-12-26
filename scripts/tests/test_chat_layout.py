"""Game chat is a floating bottom-right widget, not a full sidebar tab."""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'app.css'
TOKENS_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'tokens.css'
INDEX_HTML = ROOT / 'dashboard' / 'templates' / 'index.html'
APP_CORE = ROOT / 'dashboard' / 'static' / 'js' / 'app-core.js'
APP_LOGS = ROOT / 'dashboard' / 'static' / 'js' / 'app-logs.js'


class ChatLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = APP_CSS.read_text(encoding='utf-8')
        cls.tokens = TOKENS_CSS.read_text(encoding='utf-8')
        cls.html = INDEX_HTML.read_text(encoding='utf-8')
        cls.core = APP_CORE.read_text(encoding='utf-8')
        cls.logs = APP_LOGS.read_text(encoding='utf-8')

    def test_chat_lives_in_a_floating_widget_not_in_the_sidebar(self):
        self.assertNotIn('id="nav-tab-chat"', self.html)
        self.assertNotIn('id="pane-chat"', self.html)
        for marker in (
                'id="chatWidget"',
                'id="chatWidgetPanel"',
                'id="chatWidgetTitle"',
                'id="chatFeed"',
                'id="chatInput"',
                'id="chatFab"',
                'onclick="toggleChatWidget()"',
                'id="chatCloseBtn"',
                'onclick="closeChatWidget()"'):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.html)

    def test_widget_panel_orders_header_feed_presets_and_input(self):
        start = self.html.index('id="chatWidgetPanel"')
        panel = self.html[start:self.html.index('id="chatFab"', start)]
        order = ['class="chat-widget-head"', 'class="chat-feed-wrap"',
                 'class="chat-widget-presets"', 'chat-widget-compose']
        positions = [panel.index(marker) for marker in order]
        self.assertEqual(sorted(positions), positions)
        self.assertIn(' role="dialog"', panel)
        self.assertIn(' hidden>', panel)
        self.assertIn('id="chatRetryBtn"', panel)
        self.assertIn('id="chatNewBtn"', panel)
        self.assertIn('aria-label="Отправить" title="Отправить"', panel)

    def test_widget_css_is_fixed_bottom_right_with_internal_feed_scroll(self):
        widget = re.search(r'\.chat-widget\s*\{([^}]*)\}', self.app).group(1)
        self.assertIn('position: fixed;', widget)
        self.assertIn('right: 20px;', widget)
        self.assertIn('bottom: 20px;', widget)
        panel = re.search(r'\.chat-widget-panel\s*\{([^}]*)\}', self.app).group(1)
        self.assertIn('display: flex;', panel)
        self.assertIn('flex-direction: column;', panel)
        self.assertIn('overflow: hidden;', panel)
        self.assertRegex(self.app, r'\.chat-widget-panel\[hidden\]\s*\{\s*display:\s*none;\s*\}')
        feed = re.search(r'\.chat-widget \.chat-feed\s*\{([^}]*)\}', self.app).group(1)
        self.assertIn('flex: 1 1 auto;', feed)
        self.assertIn('min-height: 0;', feed)
        self.assertIn('.chat-widget-presets {\n      display: flex;', self.app)

    def test_widget_is_available_on_every_tab_and_polls_while_open(self):
        self.assertIn("if (tabId === 'chat') {", self.core)
        self.assertIn("tabId = 'status';", self.core)
        self.assertIn('if (typeof openChatWidget === \'function\') openChatWidget();', self.core)
        self.assertIn('if (chatWidgetOpen) fetchChatFeed();', self.core)
        self.assertIn('if (chatWidgetOpen) fetchChatFeed();', self.logs)
        self.assertIn('let chatWidgetOpen = false;', self.core)
        for fn in ('function openChatWidget()', 'function closeChatWidget()',
                   'function toggleChatWidget()', 'function updateChatWidgetUi()'):
            with self.subTest(fn=fn):
                self.assertIn(fn, self.logs)
        self.assertIn("event.key === 'Escape'", self.logs)

    def test_mobile_fab_sits_above_quick_nav_and_theme_tokens_cover_panel(self):
        mobile = self.app[self.app.index('@media (max-width: 900px)'):]
        self.assertRegex(
            mobile,
            r'\.chat-widget\s*\{[^}]*bottom:\s*calc\(var\(--mobile-quicknav-height\)'
            r'\s*\+\s*env\(safe-area-inset-bottom, 0px\)\s*\+\s*12px\);')
        self.assertIn('.chat-widget-panel {\n        width: min(380px, calc(100vw - 24px));\n        height: min(62dvh, 520px);\n      }', mobile)
        self.assertGreaterEqual(
            self.tokens.count('html[data-theme="liquid-glass"] .chat-widget-panel,'), 1)
        self.assertIn(
            'html[data-theme="material"] .chat-widget-panel {',
            self.tokens)
        self.assertIn('.chat-widget-panel, .table-container', self.tokens)

    def test_quick_restart_buttons_are_explicit_announcements(self):
        panel = self.html[self.html.index('class="chat-widget-presets"'):self.html.index('chat-widget-compose')]
        self.assertIn('>Анонс: рестарт через 5 мин</button>', panel)
        self.assertIn('>Анонс: рестарт через 1 мин</button>', panel)
        self.assertNotIn('>Рестарт 5 мин</button>', panel)
        self.assertNotIn('>Рестарт 1 мин</button>', panel)
        # Existing handlers and explanatory tooltips stay in place.
        self.assertIn("sendQuickChat('Сервер перезагрузится через 5 минут!')", panel)
        self.assertIn("sendQuickChat('Сервер перезагрузится через 1 минуту!')", panel)
        self.assertIn('title="Объявление в чат: рестарт через 5 минут. Сервер не перезапускается."', panel)
        self.assertIn('title="Объявление в чат: рестарт через 1 минуту. Сервер не перезапускается."', panel)
        locales = ('en', 'ru', 'de', 'es', 'fr', 'pl', 'pt-br')
        i18n_dir = ROOT / 'dashboard' / 'static' / 'i18n'
        dicts = {code: json.loads((i18n_dir / (code + '.json')).read_text(encoding='utf-8'))
                 for code in locales}
        for key in ('Анонс: рестарт через 5 мин', 'Анонс: рестарт через 1 мин'):
            for code in locales:
                value = dicts[code].get(key)
                self.assertIsInstance(value, str, (code, key))
                self.assertTrue(value.strip(), (code, key))
                if code != 'ru':
                    self.assertNotEqual(key, value, (code, key))
                if code not in ('en', 'ru'):
                    self.assertNotEqual(dicts['en'][key], value, (code, key))
            self.assertNotIn('Рестарт 5 мин', dicts['en'])
            self.assertNotIn('Рестарт 1 мин', dicts['en'])
        self.assertEqual('Announce: restart in 5 min', dicts['en']['Анонс: рестарт через 5 мин'])
        self.assertEqual('Announce: restart in 1 min', dicts['en']['Анонс: рестарт через 1 мин'])


if __name__ == '__main__':
    unittest.main()
