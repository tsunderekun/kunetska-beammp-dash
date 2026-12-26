"""System sub-tabs: markup, keyboard/role gating and quick Races folds."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INDEX_HTML = ROOT / 'dashboard' / 'templates' / 'index.html'
P0_JS = ROOT / 'dashboard' / 'static' / 'js' / 'p0.js'
P0_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'p0.css'
I18N_DIR = ROOT / 'dashboard' / 'static' / 'i18n'
DOC_RU = ROOT / 'docs' / 'dashboard.md'
DOC_EN = ROOT / 'docs' / 'en' / 'dashboard.md'
LOCALES = ('en', 'ru', 'de', 'es', 'fr', 'pl', 'pt-br')


def read(path):
    return Path(path).read_text(encoding='utf-8')


class SystemSubTabMarkupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read(INDEX_HTML)
        start = cls.html.index('<section id="pane-system"')
        end = cls.html.index('<!-- Quick navigation', start)
        cls.pane = cls.html[start:end]

    def test_tablist_has_four_accessible_tabs_in_visual_order(self):
        nav = self.pane[self.pane.index('<nav class="p0-section-nav p0-system-tabs"'):]
        nav = nav[:nav.index('</nav>')]
        self.assertIn('role="tablist"', nav)
        self.assertIn('aria-label="Разделы системы"', nav)
        self.assertEqual(
            ['interface', 'state', 'files', 'access'],
            re.findall(r'data-system-tab="([^"]+)"', nav))
        tabs = re.findall(r'<button\b[^>]*role="tab"[^>]*>', nav)
        self.assertEqual(4, len(tabs))
        labels = {
            'interface': ('p0-system-tab-interface', 'p0-system-panel-interface', 'Интерфейс'),
            'state': ('p0-system-tab-state', 'p0-system-panel-state', 'Состояние и уведомления'),
            'files': ('p0-system-tab-files', 'p0-system-panel-files', 'Релизы и файлы'),
            'access': ('p0-system-tab-access', 'p0-system-panel-access', 'Доступ'),
        }
        for key, (tab_id, panel_id, label) in labels.items():
            with self.subTest(tab=key):
                tag = next(t for t in tabs if 'data-system-tab="%s"' % key in t)
                self.assertIn('id="%s"' % tab_id, tag)
                self.assertIn('aria-controls="%s"' % panel_id, tag)
                self.assertIn('data-p0-jump="', tag)
                self.assertIn('data-i18n="%s"' % label, nav)
        self.assertEqual(1, nav.count('aria-selected="true"'))
        self.assertRegex(nav, r'id="p0-system-tab-interface"[^>]*aria-selected="true"')
        self.assertRegex(nav, r'id="p0-system-tab-interface"[^>]*tabindex="0"')
        for key in ('state', 'files', 'access'):
            self.assertRegex(
                nav, r'id="p0-system-tab-%s"[^>]*aria-selected="false"' % key)
            self.assertRegex(nav, r'id="p0-system-tab-%s"[^>]*tabindex="-1"' % key)

    def test_panels_are_ordered_and_only_interface_is_open(self):
        marker = r'<div id="p0-system-panel-([a-z]+)" class="p0-system-panel" role="tabpanel" aria-labelledby="p0-system-tab-\1" tabindex="0"( hidden)?>'
        panels = re.findall(marker, self.pane)
        self.assertEqual(
            [('interface', ''), ('state', ' hidden'),
             ('files', ' hidden'), ('access', ' hidden')], panels)
        positions = [self.pane.index('id="p0-system-panel-%s"' % key)
                     for key in ('interface', 'state', 'files', 'access')]
        self.assertEqual(sorted(positions), positions)

    def test_all_cards_and_ids_stay_in_their_groups(self):
        def block(key, next_key=None):
            start = self.pane.index('id="p0-system-panel-%s"' % key)
            if next_key:
                end = self.pane.index('id="p0-system-panel-%s"' % next_key)
            else:
                end = len(self.pane)
            return self.pane[start:end]

        interface = block('interface', 'state')
        state = block('state', 'files')
        files = block('files', 'access')
        access = block('access')
        for marker in ('id="p0-interface-card"', 'id="dashboard-language"',
                       'id="dashboard-theme"', 'id="p0-theme-swatch"',
                       'id="p0-brand-logo-block"'):
            self.assertIn(marker, interface)
        for marker in ('id="p0-group-state"', 'id="p0-crash-card"',
                       'class="card p0-system-backups"', 'id="p0-notify-card"',
                       'class="card p0-system-schedules"'):
            self.assertIn(marker, state)
        for marker in ('id="p0-group-files"', 'id="p0-bundle-card"',
                       'class="card p0-system-mods"'):
            self.assertIn(marker, files)
        for marker in ('id="p0-group-access"', 'class="card p0-system-roles"',
                       'id="p0-game-admins"', 'class="card p0-system-audit"'):
            self.assertIn(marker, access)
        for legacy_id in ('p0-interface-card', 'p0-group-state',
                          'p0-group-files', 'p0-group-access'):
            self.assertEqual(1, self.html.count('id="%s"' % legacy_id))

    def test_mobile_tablist_reuses_scrollable_section_nav_contract(self):
        css = read(P0_CSS)
        mobile = css[css.index('@media (max-width: 900px)'):]
        self.assertIn('.p0-section-nav {\n    flex-wrap: nowrap;\n    overflow-x: auto;', mobile)
        self.assertIn('.p0-jump-link { flex: 0 0 auto; min-height: 44px; }', mobile)
        self.assertIn('.p0-system-panel[hidden] { display: none; }', css)
        self.assertIn('.p0-system-tab[hidden] { display: none !important; }', css)
        self.assertIn('.p0-system-tab[aria-selected="true"] {', css)

    def test_races_folds_keep_phase_and_configs_first(self):
        events = self.html[self.html.index('<section id="pane-events"'):]
        events = events[:events.index('</section>')]
        for marker in ('id="ev-rules-card"', 'id="ev-duels-card"',
                       'id="ev-pool-card"', '<summary class="ev-fold-head">'):
            self.assertIn(marker, events)
        self.assertLess(events.index('id="race-preset-panel"'),
                        events.index('id="ev-rules-card"'))
        self.assertLess(events.index('id="ev-rules-card"'),
                        events.index('id="ev-duels-card"'))
        self.assertLess(events.index('id="ev-duels-card"'),
                        events.index('id="ev-pool-card"'))


class SystemSubTabScriptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p0 = read(P0_JS)

    def test_tab_helpers_handle_keyboard_and_role_filtering(self):
        for marker in (
                'function p0SystemTablist()',
                'function p0SystemTabs()',
                'function p0SystemTabAvailable(tab)',
                'function p0SystemVisibleTabs()',
                'function p0SystemSwitchTab(key, focusTab)',
                'function p0SyncSystemTabs()',
                'function p0InitSystemTabs()',
                'tab.hidden || tab.disabled || tab.getAttribute(\'aria-hidden\') === \'true\'',
                "var minRole = tab.getAttribute('data-p0-tab-min-role');",
                "var keys = ['ArrowLeft', 'ArrowRight', 'Home', 'End'];",
                "if (event.key === 'ArrowRight')",
                "if (event.key === 'ArrowLeft')",
                "else if (event.key === 'Home')",
                "else if (event.key === 'End')",
                "tab.tabIndex = active ? 0 : -1;",
                "if (panel) panel.hidden = !active;",
                "p0SystemSwitchTab(target.getAttribute('data-system-tab'), false);"):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.p0)
        init = self.p0[self.p0.index('function p0InitSystemTabs()'):]
        init = init[:init.index('function p0JumpTo(')]
        self.assertIn("list.addEventListener('keydown'", init)
        self.assertIn("list.addEventListener('click'", init)
        self.assertNotIn('% tabs.length', init)
        self.assertIn('if (next >= tabs.length) return;', init)
        self.assertIn('if (next < 0) return;', init)

    def test_init_and_jump_links_integrate_with_system_tabs(self):
        self.assertIn('p0InitSystemTabs();', self.p0)
        self.assertIn("if (btn.hasAttribute('data-system-tab')) return;", self.p0)
        self.assertIn('p0SyncSystemTabs();', self.p0)
        jump = self.p0[self.p0.index('function p0JumpTo(targetId)'):]
        jump = jump[:jump.index('function p0Init()')]
        self.assertIn("target.closest('.p0-system-panel')", jump)
        self.assertIn("document.querySelector('.p0-system-tab[aria-controls=\"' + systemPanel.id + '\"]')", jump)
        self.assertIn("p0SystemSwitchTab(ownerTab.getAttribute('data-system-tab'), false)", jump)

    def test_js_behaviour_with_fake_dom_skips_hidden_and_role_locked_tabs(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node is required')
        start = self.p0.index('/* ---------------------------------------------------------- system tabs */')
        end = self.p0.index('function p0JumpTo(', start)
        body = self.p0[start:end]
        harness = '\n'.join((
            'class El {',
            '  constructor(attrs) {',
            '    this.attrs = Object.assign({}, attrs || {});',
            '    this.hidden = false;',
            '    this.disabled = false;',
            '    this.tabIndex = -1;',
            '    this.listeners = {};',
            '  }',
            "  getAttribute(name) { return Object.prototype.hasOwnProperty.call(this.attrs, name) ? this.attrs[name] : null; }",
            '  setAttribute(name, value) { this.attrs[name] = String(value); }',
            '  removeAttribute(name) { delete this.attrs[name]; }',
            "  focus() { document.activeElement = this; }",
            '  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }',
            '  contains(node) { return node === this || tabs.indexOf(node) >= 0; }',
            "  closest(selector) { return selector.indexOf('[role=\\\"tab\\\"]') >= 0 ? this : null; }",
            '  dispatch(type, target) { (this.listeners[type] || []).forEach(fn => fn({ target: target, key: target && target.key, preventDefault() {} })); }',
            '}',
            'function mkTab(key, minRole) {',
            "  const attrs = { role: 'tab', 'data-system-tab': key, 'data-p0-tab-min-role': minRole || '', 'aria-selected': 'false', 'aria-controls': 'p0-system-panel-' + key };",
            '  if (!minRole) delete attrs[\'data-p0-tab-min-role\'];',
            '  return new El(attrs);',
            '}',
            "const tabs = [mkTab('interface'), mkTab('state'), mkTab('files', 'operator'), mkTab('access', 'admin')];",
            'const panels = {};',
            "tabs.forEach(tab => { const id = tab.getAttribute('aria-controls'); panels[id] = new El({ id: id }); panels[id].hidden = id !== 'p0-system-panel-interface'; });",
            "const list = new El({ role: 'tablist' });",
            "list.querySelectorAll = () => tabs;",
            "const document = { activeElement: tabs[0], querySelector: sel => sel.indexOf('p0-system-tabs') >= 0 ? list : null, getElementById: id => panels[id] || null };",
            'const state = { systemTab: \'interface\' };',
            "let role = 'viewer';",
            "function p0Can(min) { const rank = { viewer: 1, operator: 2, admin: 3 }; return (rank[role] || 1) >= (rank[min] || 2); }",
            body,
            'function assert(cond, msg) { if (!cond) throw new Error(msg); }',
            'p0InitSystemTabs();',
            "assert(tabs[0].getAttribute('aria-selected') === 'true', 'interface selected');",
            "assert(tabs[1].getAttribute('aria-selected') === 'false', 'state not selected');",
            "assert(panels['p0-system-panel-interface'].hidden === false, 'interface panel open');",
            "assert(panels['p0-system-panel-state'].hidden === true, 'state panel hidden');",
            "assert(tabs[2].hidden && tabs[2].disabled && tabs[2].getAttribute('aria-hidden') === 'true', 'operator tab hidden for viewer');",
            "assert(tabs[3].hidden && tabs[3].disabled, 'admin tab hidden for viewer');",
            'p0SystemSwitchTab(\'access\', false);',
            "assert(state.systemTab === 'interface', 'hidden tab falls back to first visible');",
            'document.activeElement = tabs[0];',
            "list.dispatch('keydown', { key: 'ArrowRight' });",
            'assert(document.activeElement === tabs[1], \'ArrowRight moves to next visible tab\');',
            'assert(tabs[0].tabIndex === -1 && tabs[1].tabIndex === 0, \'roving tabindex follows focus\');',
            "list.dispatch('keydown', { key: 'ArrowRight' });",
            'assert(document.activeElement === tabs[1], \'no wrap into hidden tabs\');',
            "list.dispatch('keydown', { key: 'End' });",
            'assert(document.activeElement === tabs[1], \'End stops at last visible tab\');',
            "list.dispatch('keydown', { key: 'Home' });",
            'assert(document.activeElement === tabs[0], \'Home focuses first visible tab\');',
            "list.dispatch('keydown', { key: 'ArrowLeft' });",
            'assert(document.activeElement === tabs[0], \'no wrap to the left\');',
            "list.dispatch('click', tabs[1]);",
            "assert(state.systemTab === 'state' && tabs[1].getAttribute('aria-selected') === 'true', 'click selects state');",
            "assert(panels['p0-system-panel-state'].hidden === false, 'state panel shown');",
            "assert(panels['p0-system-panel-interface'].hidden === true, 'interface panel hidden');",
            "role = 'operator'; p0SyncSystemTabs();",
            "assert(!tabs[2].hidden && !tabs[2].disabled, 'operator tab visible for operator');",
            "assert(tabs[3].hidden && tabs[3].disabled, 'admin tab hidden for operator');",
            "p0SystemSwitchTab('files', false);",
            "assert(state.systemTab === 'files' && panels['p0-system-panel-files'].hidden === false, 'operator can open files');",
            "role = 'viewer'; p0SyncSystemTabs();",
            "assert(state.systemTab === 'interface', 'active hidden tab falls back to first visible tab');",
            "assert(panels['p0-system-panel-interface'].hidden === false, 'fallback panel shown');",
            "assert(panels['p0-system-panel-files'].hidden === true, 'hidden panel stays hidden');",
        ))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'check_system_tabs.js')
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write(harness)
            result = subprocess.run([node, path], capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr + result.stdout)


class SystemSubTabI18nAndDocsTests(unittest.TestCase):
    def test_subtab_label_is_translated_in_every_locale(self):
        dictionaries = {
            code: json.loads(read(I18N_DIR / (code + '.json')))
            for code in LOCALES
        }
        en_keys = set(dictionaries['en'])
        for code in LOCALES:
            self.assertEqual(en_keys, set(dictionaries[code]), code)
        key = 'Состояние и уведомления'
        self.assertEqual(key, dictionaries['ru'][key])
        self.assertEqual('Status and notifications', dictionaries['en'][key])
        cyrillic = re.compile(r'[\u0400-\u04ff]')
        for code in LOCALES:
            if code in ('en', 'ru'):
                continue
            value = dictionaries[code][key]
            self.assertTrue(value.strip(), code)
            self.assertNotEqual('Status and notifications', value, code)
            self.assertIsNone(cyrillic.search(value), code)

    def test_docs_describe_system_subtabs_and_compact_folds(self):
        ru = read(DOC_RU)
        en = read(DOC_EN)
        for marker in ('Состояние и уведомления', 'под-вкладк', 'Релизы и файлы',
                       'Тонкая настройка правил', 'Дуэли 1×1', 'Пул машин'):
            self.assertIn(marker, ru)
        for marker in ('Status and notifications', 'sub-tab', 'Releases and files',
                       'Fine-tune rules', '1×1 duels', 'vehicle pool'):
            self.assertIn(marker, en)


if __name__ == '__main__':
    unittest.main()
