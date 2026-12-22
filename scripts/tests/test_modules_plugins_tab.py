"""Merged Modules & plugins tab: one nav entry, admin-only plugins card."""
import json
import unittest
from pathlib import Path

from scripts.dashboard_assets import bootstrap_script, read_asset

ROOT = Path(__file__).resolve().parents[2]
INDEX = ROOT / 'dashboard' / 'templates' / 'index.html'
I18N_DIR = ROOT / 'dashboard' / 'static' / 'i18n'
VERIFY_UI = ROOT / 'scripts' / 'verify_ui.py'
LOCALES = ('ru', 'en', 'de', 'es', 'fr', 'pl', 'pt-br')
LABEL_KEY = 'Модули и плагины'
PLUGIN_IDS = (
    'serverPluginFileInput',
    'server-plugins-stale-badge',
    'server-plugins-note',
    'server-plugins-note-text',
    'server-plugins-retry',
    'serverPluginsTableBody',
)


def read(path):
    return Path(path).read_text(encoding='utf-8')


def extract_function(source, name):
    start = source.index('function %s(' % name)
    brace = source.index('{', start)
    depth = 0
    for pos in range(brace, len(source)):
        if source[pos] == '{':
            depth += 1
        elif source[pos] == '}':
            depth -= 1
            if depth == 0:
                return source[start:pos + 1]
    raise AssertionError('unterminated function %s' % name)


class ModulesPluginsTabTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read(INDEX)
        start = cls.html.index('<nav class="sidebar-nav"')
        cls.nav = cls.html[start:cls.html.index('</nav>', start) + len('</nav>')]
        pane_start = cls.html.index('id="pane-modules"')
        cls.pane = cls.html[pane_start:cls.html.index('id="pane-time"', pane_start)]

    def test_single_modules_tab_in_sidebar(self):
        self.assertEqual(1, self.html.count('id="nav-tab-modules"'))
        self.assertIn('data-tab="modules"', self.nav)
        self.assertIn('aria-controls="pane-modules"', self.nav)
        self.assertIn('data-i18n="nav.modules"', self.nav)
        self.assertIn(LABEL_KEY, self.nav)
        for removed in (
            'nav-tab-server-mods',
            'pane-server-mods',
            'data-tab="server-mods"',
            'nav-server-mods-count',
        ):
            with self.subTest(removed=removed):
                self.assertNotIn(removed, self.html)

    def test_plugin_card_is_inside_modules_pane_and_admin_only(self):
        self.assertEqual(1, self.html.count('id="server-plugins-card"'))
        self.assertRegex(
            self.pane,
            r'<div[^>]*\bid="server-plugins-card"[^>]*\bdata-admin-only\b[^>]*>')
        for element_id in PLUGIN_IDS:
            with self.subTest(element_id=element_id):
                self.assertIn('id="%s"' % element_id, self.pane)

    def test_role_bootstrap_keeps_modules_tab_visible(self):
        boot = bootstrap_script(self.html)
        gate = boot.split('function applyRoleGating()', 1)[1].split('\n    }', 1)[0]
        self.assertIn("'nav-tab-config'", gate)
        self.assertNotIn('nav-tab-server-mods', gate)
        self.assertNotIn('nav-tab-modules', gate)

    def test_switch_nav_tab_loads_modules_for_all_and_plugins_for_admin(self):
        script = read_asset('js/app-core.js')
        body = extract_function(script, 'switchNavTab')
        self.assertIn("if (tabId === 'server-mods') tabId = 'modules';", body)
        self.assertIn('if (tabId === \'modules\') {', body)
        self.assertIn('window.P0.onShowModules()', body)
        self.assertIn("hasRole('admin')", body)
        self.assertIn('fetchServerPlugins()', body)
        self.assertNotIn("if (tabId === 'server-mods') { fetchServerPlugins(); }", body)
        self.assertNotIn('nav-server-mods-count', script)
        self.assertNotIn('nav-server-mods-count', read_asset('js/app-mods.js'))

    def test_new_label_is_translated_in_every_locale(self):
        dictionaries = {
            code: json.loads(read(I18N_DIR / (code + '.json')))
            for code in LOCALES
        }
        reference = set(dictionaries['en'])
        for code in LOCALES:
            with self.subTest(locale=code):
                self.assertEqual(reference, set(dictionaries[code]))
                value = dictionaries[code].get(LABEL_KEY)
                self.assertIsInstance(value, str)
                self.assertTrue(value.strip())
                if code != 'ru':
                    self.assertNotEqual(LABEL_KEY, value)
        self.assertEqual('Modules & plugins', dictionaries['en'][LABEL_KEY])
        self.assertEqual(LABEL_KEY, dictionaries['ru'][LABEL_KEY])

    def test_verify_ui_fallback_uses_modules_tab(self):
        source = read(VERIFY_UI)
        self.assertNotIn('"server-mods"', source)
        self.assertIn('"modules"', source)


if __name__ == '__main__':
    unittest.main()
