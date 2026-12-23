"""Mobile shell checks: bottom quick nav, operator screens, i18n and docs.

These tests are offline file checks. A live phone pass is still the only way
to judge safe-area padding, on-screen keyboard behaviour and real touch feel.
"""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.dashboard_assets import (
    app_script_files,
    bootstrap_script,
    inline_script as _asset_inline_script,
    inline_style as _asset_inline_style,
    read_asset,
)

ROOT = Path(__file__).resolve().parents[2]
INDEX_HTML = ROOT / 'dashboard' / 'templates' / 'index.html'
P0_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'p0.css'
P0_JS = ROOT / 'dashboard' / 'static' / 'js' / 'p0.js'
I18N_DIR = ROOT / 'dashboard' / 'static' / 'i18n'
DOC_RU = ROOT / 'docs' / 'dashboard.md'
DOC_EN = ROOT / 'docs' / 'en' / 'dashboard.md'

LOCALES = ('en', 'ru', 'de', 'es', 'fr', 'pl', 'pt-br')
NEW_I18N = {
    'Логи': {'en': 'Logs', 'ru': 'Логи'},
    'Ещё': {'en': 'More', 'ru': 'Ещё'},
    'Закрыть меню': {'en': 'Close menu', 'ru': 'Закрыть меню'},
    'Быстрая навигация': {'en': 'Quick navigation', 'ru': 'Быстрая навигация'},
    'Ещё — все разделы': {'en': 'More — all sections', 'ru': 'Ещё — все разделы'},
}


def read(path):
    return Path(path).read_text(encoding='utf-8')


def inline_style(html):
    return _asset_inline_style(html)


def inline_script(html):
    return _asset_inline_script(html)


def media_blocks(css, width):
    """Return the bodies of every @media (max-width: <width>px) block."""
    blocks = []
    needle = '@media (max-width: %dpx)' % width
    start = 0
    while True:
        index = css.find(needle, start)
        if index == -1:
            break
        brace = css.find('{', index)
        if brace == -1:
            break
        depth = 0
        for pos in range(brace, len(css)):
            if css[pos] == '{':
                depth += 1
            elif css[pos] == '}':
                depth -= 1
                if depth == 0:
                    blocks.append(css[brace + 1:pos])
                    start = pos + 1
                    break
        else:
            break
    return blocks


def extract_function(source, name):
    start = source.index('function %s(' % name)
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
    raise AssertionError('unterminated function %s' % name)


class QuickNavMarkupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read(INDEX_HTML)
        start = cls.html.index('<nav class="mobile-quicknav"')
        cls.nav = cls.html[start:cls.html.index('</nav>', start) + len('</nav>')]

    def test_quick_nav_has_tabs_chat_and_more(self):
        self.assertEqual(1, self.html.count('id="mobileQuickNav"'))
        self.assertIn('aria-label="Быстрая навигация"', self.nav)
        self.assertEqual(5, self.nav.count('class="mobile-quicknav-btn'))
        for tab in ('status', 'events', 'logs'):
            with self.subTest(tab=tab):
                self.assertIn('data-quick-tab="%s"' % tab, self.nav)
                self.assertIn("switchNavTab('%s')" % tab, self.nav)
        self.assertIn('id="mobileQuicknavChat"', self.nav)
        self.assertIn('onclick="toggleChatWidget()"', self.nav)
        self.assertIn('aria-controls="chatWidgetPanel"', self.nav)
        self.assertIn('id="mobileQuicknavMore"', self.nav)
        self.assertIn('onclick="toggleMobileSidebar()"', self.nav)
        self.assertIn('aria-controls="mainSidebar"', self.nav)
        self.assertIn('aria-expanded="false"', self.nav)
        self.assertIn('<span>Ещё</span>', self.nav)
        self.assertIn('aria-label="Ещё — все разделы"', self.nav)

    def test_quick_nav_has_accessible_names_and_initial_state(self):
        for label in ('Статус сервера', 'Заезды', 'Консоль и логи'):
            self.assertIn('aria-label="%s"' % label, self.nav)
        status = re.search(
            r'<button[^>]*data-quick-tab="status"[^>]*>', self.nav).group(0)
        self.assertIn('aria-current="page"', status)
        self.assertIn('class="mobile-quicknav-btn active"', status)
        for tab in ('events', 'logs'):
            button = re.search(
                r'<button[^>]*data-quick-tab="%s"[^>]*>' % tab, self.nav).group(0)
            self.assertNotIn('aria-current', button)

    def test_viewport_allows_safe_area_insets(self):
        self.assertIn('viewport-fit=cover', self.html)


class QuickNavStyleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read(INDEX_HTML)
        cls.style = inline_style(cls.html)
        cls.mobile = '\n'.join(media_blocks(cls.style, 900))
        cls.phone = '\n'.join(media_blocks(cls.style, 640))
        cls.p0 = read(P0_CSS)

    def test_quick_nav_hidden_on_desktop_and_fixed_on_mobile(self):
        self.assertRegex(self.style, r'\.mobile-quicknav\s*\{[^}]*display:\s*none')
        self.assertIn('.mobile-quicknav {', self.mobile)
        self.assertIn('display: grid;', self.mobile)
        self.assertIn('position: fixed;', self.mobile)
        self.assertIn('bottom: 0;', self.mobile)
        self.assertIn('grid-template-columns: repeat(5, minmax(0, 1fr));', self.mobile)
        self.assertIn('var(--mobile-quicknav-height)', self.mobile)

    def test_quick_nav_uses_safe_area_and_stays_below_scrim(self):
        self.assertIn('env(safe-area-inset-bottom, 0px)', self.mobile)
        self.assertIn('padding-bottom: calc(var(--mobile-quicknav-height) + env(safe-area-inset-bottom, 0px) + 24px);', self.mobile)
        block = self.mobile[self.mobile.index('.mobile-quicknav {'):]
        block = block[:block.index('}')]
        z_index = int(re.search(r'z-index:\s*(\d+)', block).group(1))
        scrim_z = int(re.search(r'\.sidebar-scrim\s*\{[^}]*z-index:\s*(\d+)', self.style, re.S).group(1))
        self.assertLess(z_index, scrim_z)
        self.assertIn('body.drawer-open .mobile-quicknav { visibility: hidden; }', self.mobile)

    def test_quick_nav_touch_targets_and_active_state(self):
        self.assertRegex(self.mobile, r'\.mobile-quicknav-btn\s*\{[^}]*min-height:\s*56px')
        self.assertRegex(self.mobile, r'\.mobile-quicknav-btn\s*\{[^}]*touch-action:\s*manipulation')
        self.assertIn('.mobile-quicknav-btn.active {', self.mobile)
        self.assertIn('border-top-color: var(--accent);', self.mobile)
        self.assertIn('.mobile-quicknav-btn[aria-current] { color: var(--text-on-color); }', self.mobile)


class QuickNavScriptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read(INDEX_HTML)
        cls.script = inline_script(cls.html)
        cls.switch_tab = extract_function(cls.script, 'switchNavTab')
        cls.update_quick = extract_function(cls.script, 'updateMobileQuickNav')
        cls.set_sidebar = extract_function(cls.script, 'setMobileSidebar')
        cls.refresh = extract_function(cls.script, 'refreshMobileChrome')

    def test_switch_tab_updates_quick_nav_and_closes_drawer(self):
        self.assertIn('updateMobileQuickNav(tabId);', self.switch_tab)
        self.assertIn('closeMobileSidebar();', self.switch_tab)
        self.assertIn("updateMobileQuickNav(activeTab);", extract_function(self.script, 'initSidebarState'))

    def test_quick_nav_syncs_class_and_aria_current(self):
        self.assertIn(".mobile-quicknav-btn[data-quick-tab]", self.update_quick)
        self.assertIn("el.dataset.quickTab === tabId", self.update_quick)
        self.assertIn("el.classList.toggle('active', isActive)", self.update_quick)
        self.assertIn("el.setAttribute('aria-current', 'page')", self.update_quick)
        self.assertIn("el.removeAttribute('aria-current')", self.update_quick)
        self.assertIn("document.getElementById('mobileQuicknavMore')", self.update_quick)
        self.assertIn("more.setAttribute('aria-current', 'true')", self.update_quick)

    def test_more_button_opens_drawer_and_syncs_expanded(self):
        self.assertIn("document.getElementById('mobileQuicknavMore')", self.set_sidebar)
        self.assertIn("moreBtn.setAttribute('aria-expanded', shouldOpen ? 'true' : 'false')", self.set_sidebar)
        self.assertIn("document.body.classList.toggle('drawer-open', shouldOpen)", self.set_sidebar)
        self.assertIn("document.getElementById('mobileQuickNav')", self.refresh)
        self.assertIn("moreBtn.setAttribute('aria-expanded', open ? 'true' : 'false')", self.refresh)
        self.assertIn('refreshMobileChrome();', self.script)

    def test_escape_closes_mobile_drawer(self):
        self.assertIn("if (event.key === 'Escape') closeMobileSidebar();", self.script)


class MobileScreenCssTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read(INDEX_HTML)
        cls.style = inline_style(cls.html)
        cls.mobile = '\n'.join(media_blocks(cls.style, 900))
        cls.phone = '\n'.join(media_blocks(cls.style, 640))
        cls.p0 = read(P0_CSS)
        cls.p0_mobile = '\n'.join(media_blocks(cls.p0, 900))
        cls.p0_phone = '\n'.join(media_blocks(cls.p0, 640))

    def test_ios_inputs_use_16px_on_mobile_breakpoint(self):
        ios_blocks = [
            block for block in media_blocks(self.style, 900)
            if 'input:not([type="checkbox"])' in block
            and 'font-size: 16px !important;' in block
        ]
        self.assertTrue(ios_blocks, '16px input rule must live in the 900px media block')
        self.assertIn('select,', ios_blocks[0])
        self.assertIn('textarea,', ios_blocks[0])

    def test_touch_targets_are_at_least_44px(self):
        self.assertRegex(
            self.mobile,
            r'\.btn,\s*\.btn\.btn-primary,[\s\S]*?\.btn-sm\s*\{\s*min-height:\s*44px;',
        )
        self.assertRegex(self.mobile, r'\.input-field\s*\{\s*min-height:\s*44px;')
        self.assertRegex(self.mobile, r'\.filter-btn\s*\{\s*min-height:\s*44px;')
        self.assertIn('.mobile-quicknav-btn', self.mobile)
        self.assertIn('.p0-field .input-field,', self.p0_mobile)
        self.assertIn('min-height: 44px;', self.p0_mobile)
        self.assertIn('.race-preset-actions .btn,', self.p0_mobile)
        self.assertIn('.p0-calendar-actions .btn,', self.p0_mobile)

    def test_status_mobile_layout(self):
        self.assertIn('.status-rail { grid-template-columns: 1fr; }', self.mobile)
        self.assertRegex(self.mobile, r'\.status-hero \.btn\{?[^}]*min-height:\s*44px')
        self.assertIn('.status-power-actions .btn { flex: 1 1 100%; }', self.mobile)
        self.assertRegex(self.mobile, r'\.status-hero-note\s*\{\s*overflow-wrap:\s*anywhere;')
        self.assertRegex(self.mobile, r'\.status-hero-state\s*\{\s*font-size:\s*28px;\s*overflow-wrap:\s*anywhere;')
        self.assertIn('#statusLogPreview.terminal.compact { height: 200px; max-width: 100%; overflow-x: hidden; }', self.mobile)
        self.assertIn('#pane-status .p0-ban-presets', self.p0_phone)

    def test_events_mobile_layout(self):
        self.assertIn('#pane-events { min-width: 0; }', self.mobile)
        self.assertIn('#pane-race-settings { min-width: 0; }', self.mobile)
        self.assertIn('#pane-race-settings > * { min-width: 0; }', self.mobile)
        self.assertIn('.ev-settings-grid { grid-template-columns: 1fr; }', self.mobile)
        self.assertIn('#pane-events .ev-rule-body { max-width: none; }', self.mobile)
        self.assertIn('#pane-events .ev-class-chip { min-height: 44px;', self.mobile)
        self.assertIn('#pane-race-settings .ev-check { min-height: 44px; }', self.mobile)
        self.assertIn('#pane-events .ev-field .input-field,', self.phone)
        self.assertIn('#pane-race-settings .ev-field .input-field,', self.phone)
        self.assertIn('#pane-race-settings .ev-field select,', self.phone)
        self.assertIn('#pane-race-settings .ev-field textarea,', self.phone)
        self.assertIn('width: 100% !important;', self.phone)
        self.assertIn('#pane-events .ev-mods-language .ev-field { width: 100%; }', self.phone)
        self.assertIn('#pane-race-settings .ev-mods-language .ev-field { width: 100%; }', self.phone)
        self.assertIn('#pane-race-settings .ev-tracks-controls { flex-direction: column; align-items: stretch; }', self.phone)
        self.assertIn('#pane-events .ev-mods-language { flex-direction: column; align-items: stretch; }', self.p0_phone)
        self.assertIn('#pane-race-settings .ev-mods-language { flex-direction: column; align-items: stretch; }', self.p0_phone)
        self.assertIn('flex: 0 0 auto;', self.p0_phone)
        self.assertIn('#pane-events .ev-mods-language .ev-mini-note {', self.p0_phone)
        self.assertIn('#pane-race-settings .ev-mods-language .ev-mini-note {', self.p0_phone)
        self.assertIn('#pane-race-settings .ev-tracks-card .card-title { flex-wrap: nowrap; align-items: center; }', self.p0_phone)
        self.assertIn('#pane-race-settings .ev-tracks-card .card-title > .ev-mini-actions {', self.p0_phone)
        self.assertIn('width: auto;', self.p0_phone)
        self.assertIn('#pane-race-settings .ev-track-icon-btn {', self.p0)
        self.assertIn('#pane-race-settings .ev-track-fav { min-width: 44px; min-height: 44px; }', self.p0)
        self.assertIn('#pane-events .race-preset-actions', self.p0_phone)
        self.assertIn('#pane-events .race-preset-actions .btn { flex: 1 1 auto; min-height: 44px; }', self.p0_phone)
        self.assertIn('.race-preset-cards { grid-template-columns: 1fr; }', self.p0_phone)
        self.assertIn('.race-preset-actions .btn.btn-icon', self.p0)

    def test_events_pool_headers_wrap_and_grids_shrink(self):
        self.assertIn('id="ev-mods-grid" style="display:grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 260px), 1fr));', self.html)
        self.assertIn('id="ev-vanilla-grid" style="display:grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 240px), 1fr));', self.html)
        pool = self.html[self.html.index('Модовые машины с сервера') - 160:self.html.index('ev-vanilla-grid')]
        # Outer heading row and inner button row wrap on both pool sections.
        self.assertEqual(4, pool.count('flex-wrap:wrap;'))

    def test_logs_mobile_layout_and_composer(self):
        self.assertIn('#pane-logs.active {', self.mobile)
        logs_block = self.mobile[self.mobile.index('#pane-logs.active {'):]
        logs_block = logs_block[:logs_block.index('}')]
        self.assertIn('100dvh', logs_block)
        self.assertIn('var(--mobile-topbar-height)', logs_block)
        self.assertIn('var(--mobile-quicknav-height)', logs_block)
        self.assertIn('env(safe-area-inset-bottom, 0px)', logs_block)
        self.assertIn('.terminal.fill { flex: 1 1 auto; height: auto; min-height: 160px; overflow-x: hidden; }', self.mobile)
        self.assertIn('.logs-composer .input-field { flex: 1 1 auto; min-width: 0; min-height: 44px; }', self.mobile)
        self.assertIn('.logs-composer .btn { flex: 0 0 auto; min-height: 44px; }', self.mobile)
        self.assertIn('.log-line { overflow-wrap: anywhere; }', self.mobile)
        self.assertIn('.log-search { width: 100%; font-size: 16px; min-height: 44px; }', self.mobile)
        self.assertIn('.logs-composer { flex-direction: column; align-items: stretch; }', self.phone)
        self.assertIn('.logs-composer .btn { width: 100%; }', self.phone)
        self.assertIn('.chat-widget {\n        right: 12px;\n        bottom: calc(var(--mobile-quicknav-height) + env(safe-area-inset-bottom, 0px) + 12px);\n      }', self.mobile)
        self.assertIn('.chat-widget-compose .input-field { min-width: 0; min-height: 44px; }', self.mobile)
        self.assertIn('.chat-widget-compose .btn.btn-icon.chat-send-btn {\n        width: 44px;\n        height: 44px;\n        min-width: 44px;\n        min-height: 44px;\n      }', self.mobile)

    def test_modals_fit_viewport_and_scroll_inside(self):
        self.assertIn('.modal-card {', self.mobile)
        self.assertIn('max-width: calc(100vw - 24px);', self.mobile)
        self.assertIn('max-height: calc(100dvh - 24px);', self.mobile)
        self.assertIn('#destructiveConfirmModal .modal-card { max-width: calc(100vw - 24px) !important; }', self.mobile)
        self.assertIn('#pluginEditorModal #modalFileSelect { width: 100% !important; }', self.mobile)
        self.assertIn('#pluginEditorModal #modalEditorContent {', self.mobile)
        self.assertRegex(self.style, r'\.modal-body\s*\{[^}]*overflow-y:\s*auto;')

    def test_toasts_and_restart_banner_sit_above_quick_nav(self):
        self.assertRegex(
            self.mobile,
            r'#toast-container\s*\{[^}]*bottom:\s*calc\(var\(--mobile-quicknav-height\) \+ env\(safe-area-inset-bottom, 0px\) \+ 12px\);',
        )
        self.assertIn('bottom: calc(var(--mobile-quicknav-height, 56px) + env(safe-area-inset-bottom, 0px) + 8px);', self.p0_mobile)


class MobileAssetIntegrityTests(unittest.TestCase):
    def test_no_duplicate_ids_in_index(self):
        html = read(INDEX_HTML)
        ids = re.findall(r'\bid="([^"]+)"', html)
        duplicates = sorted({value for value in ids if ids.count(value) > 1})
        self.assertEqual([], duplicates)

    def test_i18n_keys_have_full_parity_for_new_labels(self):
        dictionaries = {}
        for code in LOCALES:
            data = json.loads(read(I18N_DIR / ('%s.json' % code)))
            dictionaries[code] = data
            for key in NEW_I18N:
                with self.subTest(locale=code, key=key):
                    self.assertIn(key, data)
                    self.assertIsInstance(data[key], str)
                    self.assertTrue(data[key].strip())
        en_keys = set(dictionaries['en'])
        for code in LOCALES:
            self.assertEqual(en_keys, set(dictionaries[code]), code)
        for key, expected in NEW_I18N.items():
            for code, value in expected.items():
                self.assertEqual(value, dictionaries[code][key])

    def test_docs_describe_mobile_quick_nav(self):
        ru = read(DOC_RU)
        en = read(DOC_EN)
        for marker in ('Статус', 'Заезды', 'Логи', 'Ещё', 'safe-area-inset-bottom', '900px'):
            self.assertIn(marker, ru)
        for marker in ('Status', 'Races', 'Logs', 'More', 'safe-area-inset-bottom', '900px'):
            self.assertIn(marker, en)

    def test_javascript_passes_node_check(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node is required')
        html = read(INDEX_HTML)
        sources = {'p0.js': read(P0_JS), 'index-bootstrap.js': bootstrap_script(html)}
        for name in app_script_files(html):
            sources[Path(name).name] = read_asset(name)
        with tempfile.TemporaryDirectory(prefix='ke-mobile-') as tmp:
            for name, source in sources.items():
                with self.subTest(file=name):
                    path = Path(tmp) / name
                    path.write_text(source, encoding='utf-8')
                    result = subprocess.run([node, '--check', str(path)],
                                            capture_output=True, text=True)
                    self.assertEqual(0, result.returncode, result.stderr + result.stdout)


if __name__ == '__main__':
    unittest.main()
