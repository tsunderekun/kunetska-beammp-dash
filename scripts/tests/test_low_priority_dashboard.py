"""Regression tests for low-priority dashboard/backend fixes."""
import json
import os
import re
import tempfile
import unittest
from unittest import mock

from dashboard import notify
from scripts.dashboard_assets import (
    bundle_index,
    inline_script as _asset_inline_script,
    inline_style,
)

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
INDEX_HTML = os.path.join(ROOT, 'dashboard', 'templates', 'index.html')
LOGIN_HTML = os.path.join(ROOT, 'dashboard', 'templates', 'login.html')
P0_JS = os.path.join(ROOT, 'dashboard', 'static', 'js', 'p0.js')
EN_JSON = os.path.join(ROOT, 'dashboard', 'static', 'i18n', 'en.json')
RU_JSON = os.path.join(ROOT, 'dashboard', 'static', 'i18n', 'ru.json')
APP_PY = os.path.join(ROOT, 'dashboard', 'app.py')
REQUIREMENTS = os.path.join(ROOT, 'dashboard', 'requirements.txt')
DOCS_RU = os.path.join(ROOT, 'docs', 'installation.md')
DOCS_EN = os.path.join(ROOT, 'docs', 'en', 'installation.md')


def read(path):
    with open(path, encoding='utf-8') as handle:
        return handle.read()


def inline_script(html):
    return _asset_inline_script(html)


def hex_luminance(value):
    value = value.lstrip('#')
    channels = [int(value[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast_ratio(first, second):
    a, b = sorted((hex_luminance(first), hex_luminance(second)), reverse=True)
    return (a + 0.05) / (b + 0.05)


class NotifyClearTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = os.path.join(self.temp.name, 'notify.json')
        self.notifier = notify.Notifier(self.path, start=False)

    def _save_secret_settings(self):
        return self.notifier.save({
            'proxy': 'socks5h://user:pass@example.test:1080',
            'targets': {
                'generic': {'url': 'https://example.test/hook', 'secret': 'abc'},
                'discord': {'url': 'https://example.test/discord'},
                'telegram': {'bot_token': 'token123', 'chat_id': '123'},
            },
        })

    def test_empty_and_masked_values_still_keep_secrets(self):
        self._save_secret_settings()
        self.notifier.save({
            'proxy': '',
            'targets': {
                'generic': {'url': '••••••••', 'secret': ''},
                'discord': {'url': '••••••••'},
                'telegram': {'bot_token': '••••••••'},
            },
        })
        loaded = self.notifier._load()
        self.assertEqual(loaded['proxy'], 'socks5h://user:pass@example.test:1080')
        self.assertEqual(loaded['targets']['generic']['url'], 'https://example.test/hook')
        self.assertEqual(loaded['targets']['generic']['secret'], 'abc')
        self.assertEqual(loaded['targets']['discord']['url'], 'https://example.test/discord')
        self.assertEqual(loaded['targets']['telegram']['bot_token'], 'token123')

    def test_null_explicitly_clears_fields_and_persists(self):
        self._save_secret_settings()
        masked = self.notifier.save({
            'proxy': None,
            'targets': {
                'generic': {'url': None, 'secret': None},
                'discord': {'url': None},
                'telegram': {'bot_token': None},
            },
        })
        self.assertEqual(masked['proxy'], '')
        self.assertFalse(masked['proxy_set'])
        self.assertEqual(masked['targets']['generic']['url'], '')
        self.assertEqual(masked['targets']['generic']['secret'], '')
        self.assertEqual(masked['targets']['discord']['url'], '')
        self.assertEqual(masked['targets']['telegram']['bot_token'], '')

        fresh = notify.Notifier(self.path, start=False)
        loaded = fresh._load()
        self.assertEqual(loaded['proxy'], '')
        self.assertEqual(loaded['targets']['generic']['url'], '')
        self.assertEqual(loaded['targets']['generic']['secret'], '')
        self.assertEqual(loaded['targets']['discord']['url'], '')
        self.assertEqual(loaded['targets']['telegram']['bot_token'], '')
        self.assertEqual(loaded['targets']['telegram']['chat_id'], '123')

    def test_null_is_rejected_for_non_clearable_fields(self):
        with self.assertRaises(ValueError):
            self.notifier.save({'language': None})
        with self.assertRaises(ValueError):
            self.notifier.save({'targets': {'discord': {'username': None}}})

    def test_clear_flags_and_validation(self):
        self._save_secret_settings()
        result = self.notifier.save({
            'clear_proxy': True,
            'clear_generic_url': False,
            'clear_generic_secret': True,
        })
        self.assertEqual(result['proxy'], '')
        self.assertFalse(result['proxy_set'])
        self.assertEqual(result['targets']['generic']['url'], '••••••••')
        self.assertEqual(result['targets']['generic']['secret'], '')
        loaded = self.notifier._load()
        self.assertEqual(loaded['proxy'], '')
        self.assertEqual(loaded['targets']['generic']['url'], 'https://example.test/hook')
        self.assertEqual(loaded['targets']['generic']['secret'], '')
        self.assertEqual(loaded['targets']['discord']['url'], 'https://example.test/discord')
        self.assertEqual(loaded['targets']['telegram']['bot_token'], 'token123')
        with self.assertRaises(ValueError):
            self.notifier.save({'clear_proxy': 'yes'})

    def test_api_accepts_null_clear(self):
        from scripts.tests.dashboard_fixture import app as module
        with tempfile.TemporaryDirectory() as directory:
            env = {'DASHBOARD_SECRET': 'test-key',
                   'KUNETSKA_DB_PATH': os.path.join(directory, 'test.db'),
                   'KUNETSKA_NOTIFY_PATH': os.path.join(directory, 'notify.json'),
                   'BEAMMP_DIR': directory}
            with mock.patch.dict(os.environ, env):
                local_notifier = notify.Notifier(os.path.join(directory, 'notify.json'), start=False)
                local_notifier.save({
                    'proxy': 'socks5h://user:pass@example.test:1080',
                    'targets': {
                        'generic': {'url': 'https://example.test/hook', 'secret': 'abc'},
                        'discord': {'url': 'https://example.test/discord'},
                        'telegram': {'bot_token': 'token123', 'chat_id': '123'},
                    },
                })
                client = module.app.test_client()
                with client.session_transaction() as session:
                    session['user'] = 'tester'
                with mock.patch.object(module, 'notifier', local_notifier), \
                        mock.patch.object(module, 'audit_action'), \
                        mock.patch.object(module, 'local_user_exists', return_value=False), \
                        mock.patch.object(module, 'user_role', return_value='admin'):
                    response = client.post('/api/notify/settings', json={
                        'proxy': None,
                        'targets': {
                            'generic': {'secret': None},
                            'discord': {'url': None},
                        },
                    })
                    self.assertEqual(response.status_code, 200, response.json)
                    settings = response.json['settings']
                    self.assertFalse(settings['proxy_set'])
                    self.assertEqual(settings['proxy'], '')
                    self.assertEqual(settings['targets']['generic']['url'], '••••••••')
                    self.assertEqual(settings['targets']['generic']['secret'], '')
                    self.assertEqual(settings['targets']['discord']['url'], '')
                    self.assertEqual(settings['targets']['telegram']['bot_token'], '••••••••')
                    saved = client.get('/api/notify/settings').json['settings']
                    self.assertEqual(saved['targets']['generic']['secret'], '')
                    self.assertEqual(saved['targets']['discord']['url'], '')


class NotifyUiClearTests(unittest.TestCase):
    def test_ui_has_explicit_clear_checkboxes(self):
        html = read(INDEX_HTML)
        js = read(P0_JS)
        for checkbox_id in ('p0-notify-clear-proxy', 'p0-notify-clear-url', 'p0-notify-clear-secret',
                            'p0-notify-clear-discord-url', 'p0-notify-clear-token'):
            self.assertIn('id="' + checkbox_id + '"', html)
        self.assertIn('function p0NotifySecretValue', js)
        self.assertIn('return null;', js)
        self.assertIn("proxy: p0NotifySecretValue('p0-notify-proxy', 'p0-notify-clear-proxy')", js)
        self.assertIn("url: p0NotifySecretValue('p0-notify-url', 'p0-notify-clear-url')", js)
        self.assertIn("secret: p0NotifySecretValue('p0-notify-secret', 'p0-notify-clear-secret')", js)
        self.assertIn("url: p0NotifySecretValue('p0-notify-discord-url', 'p0-notify-clear-discord-url')", js)
        self.assertIn("bot_token: p0NotifySecretValue('p0-notify-token', 'p0-notify-clear-token')", js)

    def test_en_and_ru_have_clear_label(self):
        en = json.loads(read(EN_JSON))
        ru = json.loads(read(RU_JSON))
        self.assertEqual(set(en), set(ru))
        self.assertEqual(en['Очистить'], 'Clear')
        self.assertEqual(ru['Очистить'], 'Очистить')


class HiddenTabPollingTests(unittest.TestCase):
    def setUp(self):
        self.script = inline_script(read(INDEX_HTML))

    def test_visibility_listener_and_pause_guards(self):
        self.assertIn("document.addEventListener('visibilitychange', refreshAfterVisible);", self.script)
        start = self.script.index('function refreshAfterVisible()')
        end = self.script.index("document.addEventListener('visibilitychange'", start)
        body = self.script[start:end]
        for marker in ('updateStatus();', 'restartCountdownSync();', 'fetchStatusLogs();',
                       'fetchLogs();', 'fetchChatFeed();', 'fetchEventsStatus();',
                       'fetchTelemetryStats();'):
            self.assertIn(marker, body)
        self.assertNotIn('fetchFunStatus();', body)
        self.assertIn('if (pageVisible()) updateStatus();', self.script)
        self.assertIn('if (pageVisible()) restartCountdownSync();', self.script)
        self.assertGreaterEqual(self.script.count('if (!pageVisible()) return;'), 3)
        self.assertIn('setInterval(restartCountdownTick, 1000);', self.script)
        js = read(P0_JS)
        self.assertIn("document.addEventListener('visibilitychange', p0LiveSync);", js)
        self.assertIn("document.addEventListener('visibilitychange', p0MetricsSync);", js)


class ExternalResourcesAndLoginTests(unittest.TestCase):
    def test_no_external_fonts_or_resources_in_templates(self):
        index_html = read(INDEX_HTML)
        login_html = read(LOGIN_HTML)
        for text in (index_html, login_html):
            self.assertNotRegex(text, r'fonts\.(?:googleapis|gstatic)\.com')
            self.assertNotRegex(text, r'<link[^>]+href=["\']https?://')
            self.assertNotRegex(text, r'<script[^>]+src=["\']https?://')
            self.assertNotRegex(text, r'@import\s+(?:url\()?["\']?https?://')
        index_style = inline_style(index_html)
        tokens_css = read(os.path.join(ROOT, 'dashboard', 'static', 'css', 'tokens.css'))
        self.assertIn('--rc-font-sans: -apple-system, BlinkMacSystemFont, "Segoe UI",', tokens_css)
        self.assertIn('--rc-font-mono: "JetBrains Mono", "Cascadia Code", Consolas, "Courier New",', tokens_css)
        self.assertIn('--font: var(--rc-font-sans);', tokens_css)
        self.assertIn('--mono: var(--rc-font-mono);', tokens_css)
        self.assertIn('font-family: var(--font);', index_style)
        self.assertIn('--font: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;', login_html)
        self.assertIn('--mono: "JetBrains Mono", "Cascadia Code", Consolas, "Courier New", monospace;', login_html)
        css_dir = os.path.join(ROOT, 'dashboard', 'static', 'css')
        for name in os.listdir(css_dir):
            if not name.endswith('.css'):
                continue
            text = read(os.path.join(css_dir, name))
            self.assertNotRegex(text, r'fonts\.(?:googleapis|gstatic)\.com')
            self.assertNotRegex(text, r'url\(\s*["\']?https?://')

    def test_login_dim_text_meets_aa_contrast(self):
        login_html = read(LOGIN_HTML)
        colors = {}
        for name in ('bg', 'card-bg', 'card-inner', 'text-dim'):
            match = re.search(r'--' + re.escape(name) + r':\s*(#[0-9a-fA-F]{6})\s*;', login_html)
            self.assertIsNotNone(match, name)
            colors[name] = match.group(1)
        for background in ('bg', 'card-bg', 'card-inner'):
            ratio = contrast_ratio(colors['text-dim'], colors[background])
            self.assertGreaterEqual(ratio, 4.5, '%s on %s is %.2f' % (colors['text-dim'], colors[background], ratio))


class ProductionWsgiTests(unittest.TestCase):
    def test_waitress_serve_with_flask_fallback(self):
        app_source = read(APP_PY)
        main_index = app_source.rindex("if __name__ == '__main__':")
        main_block = app_source[main_index:]
        self.assertIn('from waitress import serve', main_block)
        self.assertIn('except ImportError', main_block)
        self.assertIn('serve = None', main_block)
        self.assertIn('serve(app, host=DASHBOARD_HOST, port=DASHBOARD_PORT, threads=DASHBOARD_THREADS)', main_block)
        self.assertIn('app.run(host=DASHBOARD_HOST, port=DASHBOARD_PORT, debug=False, threaded=True)', main_block)
        self.assertRegex(app_source, r"(?m)^DASHBOARD_THREADS = .*DASHBOARD_THREADS")

    def test_requirements_and_docs_mention_waitress(self):
        requirements = read(REQUIREMENTS)
        self.assertRegex(requirements, r'(?m)^waitress>=3\.0,<4\s*$')
        for path in (DOCS_RU, DOCS_EN):
            text = read(path)
            self.assertIn('waitress', text.lower())
            self.assertIn('DASHBOARD_THREADS', text)


class TemplateEscapingTests(unittest.TestCase):
    def test_mtime_and_size_cells_are_escaped(self):
        html = bundle_index()
        for marker in ('${escapeHtml(m.mtime)}', '${escapeHtml(item.size_str)}', '${escapeHtml(p.size_str)}'):
            self.assertIn(marker, html)
        for raw in ('${m.mtime}', '${p.size_str}', '<td style="color: #a1a1aa;">${item.size_str}</td>'):
            self.assertNotIn(raw, html)


if __name__ == '__main__':
    unittest.main()
