"""Static layout and contract checks for the notifications form."""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

from scripts.dashboard_assets import app_script_files, bootstrap_script, read_asset

ROOT = Path(__file__).resolve().parents[2]
INDEX_HTML = ROOT / 'dashboard' / 'templates' / 'index.html'
P0_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'p0.css'
P0_JS = ROOT / 'dashboard' / 'static' / 'js' / 'p0.js'

VOID_TAGS = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link',
             'meta', 'param', 'source', 'track', 'wbr'}

SERVICE_IDS = ('p0-notify-generic', 'p0-notify-discord', 'p0-notify-telegram')
EVENT_GROUPS = (
    ('players', ('player.kick', 'player.ban', 'player.mute', 'player.unban',
                 'player.unmute', 'player.join', 'player.leave')),
    ('server', ('server.start', 'server.stop', 'server.restart', 'server.crash')),
    ('races', ('race.start', 'race.finish')),
    ('system', ('backup', 'incident')),
)
EVENT_KEYS = tuple(key for _, keys in EVENT_GROUPS for key in keys)
HINT_FIELDS = (
    ('p0-notify-url', 'p0-notify-url-hint'),
    ('p0-notify-secret', 'p0-notify-secret-hint'),
    ('p0-notify-discord-url', 'p0-notify-discord-url-hint'),
    ('p0-notify-token', 'p0-notify-token-hint'),
    ('p0-notify-digest', 'p0-notify-digest-hint'),
    ('p0-notify-crash-dedup', 'p0-notify-crash-dedup-hint'),
)


def read(path):
    with path.open(encoding='utf-8') as handle:
        return handle.read()


class Node:
    def __init__(self, tag, attrs, parent=None):
        self.tag = tag
        self.attrs = dict(attrs)
        self.parent = parent
        self.children = []

    @property
    def classes(self):
        return set((self.attrs.get('class') or '').split())

    def has_class(self, name):
        return name in self.classes

    def iter_nodes(self):
        for child in self.children:
            yield child
            yield from child.iter_nodes()

    def find_id(self, node_id):
        for node in self.iter_nodes():
            if node.attrs.get('id') == node_id:
                return node
        return None

    def closest(self, predicate):
        node = self
        while node is not None:
            if predicate(node):
                return node
            node = node.parent
        return None


class FormParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node('#root', {})
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = Node(tag, attrs, self.stack[-1])
        self.stack[-1].children.append(node)
        if tag not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        node = Node(tag, attrs, self.stack[-1])
        self.stack[-1].children.append(node)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return


def notify_form_html(html):
    start = html.index('<form id="p0-notify-form"')
    end = html.index('</form>', start) + len('</form>')
    return html[start:end]


def notify_css(css):
    start = css.index('/* Notifications form')
    end = css.index('#p0-stat-list, #p0-notify-error, #p0-notify-note', start)
    return css[start:css.index('\n', end)]


def rule_body(css, selector):
    start = css.index(selector)
    brace = css.index('{', start)
    end = css.index('}', brace)
    return css[brace + 1:end]


def form_tree(html):
    parser = FormParser()
    parser.feed(notify_form_html(html))
    parser.close()
    return parser.root


class NotifyLayoutMarkupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read(INDEX_HTML)
        cls.form_html = notify_form_html(cls.html)
        cls.tree = form_tree(cls.html)

    def test_groups_are_explicit_sections(self):
        form = self.tree.find_id('p0-notify-form')
        self.assertIsNotNone(form)
        direct = {child.attrs.get('id') or child.attrs.get('class'): child for child in form.children
                  if child.tag in ('section', 'fieldset', 'p', 'div')}
        self.assertIn('p0-notify-generic', direct)
        self.assertIn('p0-notify-discord', direct)
        self.assertIn('p0-notify-telegram', direct)
        for section_id in SERVICE_IDS:
            section = self.tree.find_id(section_id)
            self.assertEqual('section', section.tag)
            self.assertTrue(section.has_class('p0-notify-group'))
            self.assertTrue(section.has_class('p0-notify-fields'))
            self.assertIn('aria-labelledby', section.attrs)
            grid = next((child for child in section.children if child.has_class('p0-notify-grid')), None)
            self.assertIsNotNone(grid, section_id)
        groups = [child for child in form.children if child.tag == 'section']
        self.assertEqual(5, len(groups))
        self.assertTrue(groups[0].has_class('p0-notify-core'))
        self.assertTrue(groups[-1].has_class('p0-notify-timings'))
        self.assertEqual(4, len([child for child in groups[-1].iter_nodes()
                                 if child.has_class('p0-field')]))
        fieldset = next(child for child in form.children if child.tag == 'fieldset')
        self.assertTrue(fieldset.has_class('p0-notify-events'))
        self.assertIsNotNone(next((n for n in fieldset.iter_nodes()
                                   if n.has_class('p0-notify-events-grid')), None))
        # The 15 switches are grouped into four semantic sections with a
        # per-group master toggle and a live counter.
        groups = [n for n in fieldset.iter_nodes()
                  if n.tag == 'section' and n.has_class('p0-notify-event-group')]
        self.assertEqual([key for key, _ in EVENT_GROUPS],
                         [g.attrs.get('data-notify-group') for g in groups])
        for group, (key, expected_keys) in zip(groups, EVENT_GROUPS):
            title = group.find_id('p0-notify-group-%s-title' % key)
            self.assertIsNotNone(title, key)
            self.assertIn('aria-labelledby', group.attrs)
            toggle = group.find_id('p0-notify-group-%s-toggle' % key)
            self.assertIsNotNone(toggle, key)
            self.assertEqual('checkbox', toggle.attrs.get('type'))
            self.assertEqual(key, toggle.attrs.get('data-notify-group-toggle'))
            members = [n.attrs.get('data-notify-event') for n in group.iter_nodes()
                       if n.tag == 'input' and 'data-notify-event' in n.attrs]
            self.assertEqual(list(expected_keys), members, key)
            self.assertIsNotNone(next((n for n in group.iter_nodes()
                                       if n.has_class('p0-notify-events-grid')), None), key)
        self.assertIsNotNone(fieldset.find_id('p0-notify-events-count'))

    def test_service_checkboxes_are_group_headers(self):
        for section_id, title in (('p0-notify-generic', 'Generic webhook'),
                                  ('p0-notify-discord', 'Discord'),
                                  ('p0-notify-telegram', 'Telegram')):
            section = self.tree.find_id(section_id)
            header = section.children[0]
            self.assertEqual('label', header.tag)
            self.assertTrue(header.has_class('p0-notify-switch'))
            checkbox = header.find_id(section_id + '-enabled')
            self.assertIsNotNone(checkbox, section_id)
            self.assertEqual('checkbox', checkbox.attrs.get('type'))
            self.assertIs(checkbox.closest(lambda n: n.has_class('p0-notify-switch')), header)
            # The switch is not a grid cell: its closest grid is outside the header.
            self.assertIsNone(checkbox.closest(lambda n: n.has_class('p0-notify-grid')))
            self.assertIn(title, self.form_html)
        # Master switch heads the core block, outside its field grid.
        core = next(child for child in self.tree.find_id('p0-notify-form').children
                    if child.tag == 'section' and child.has_class('p0-notify-core'))
        master = core.children[0]
        self.assertTrue(master.has_class('p0-notify-switch'))
        self.assertIsNotNone(master.find_id('p0-notify-enabled'))
        self.assertIsNone(master.find_id('p0-notify-enabled').closest(
            lambda n: n.has_class('p0-notify-grid')))

    def test_checkbox_options_share_one_row_style(self):
        # Shared options row inside Telegram (sound / link preview).
        telegram = self.tree.find_id('p0-notify-telegram')
        options = next((n for n in telegram.iter_nodes()
                        if n.has_class('p0-notify-options')), None)
        self.assertIsNotNone(options)
        self.assertTrue(options.has_class('p0-notify-span-all'))
        option_labels = [n for n in options.children if n.tag == 'label']
        self.assertEqual(2, len(option_labels))
        for label in option_labels:
            self.assertTrue(label.has_class('p0-notify-option'))
        ids = {n.attrs.get('id') for label in option_labels for n in label.iter_nodes()
               if n.tag == 'input'}
        self.assertEqual({'p0-notify-silent', 'p0-notify-preview'}, ids)
        # Clear checkboxes live in field meta rows, not as loose grid items.
        for clear_id in ('p0-notify-clear-proxy', 'p0-notify-clear-url',
                         'p0-notify-clear-secret', 'p0-notify-clear-discord-url',
                         'p0-notify-clear-token'):
            node = self.tree.find_id(clear_id)
            self.assertIsNotNone(node, clear_id)
            label = node.closest(lambda n: n.tag == 'label')
            self.assertTrue(label.has_class('p0-notify-check'), clear_id)
            meta = label.closest(lambda n: n.has_class('p0-notify-field-meta'))
            self.assertIsNotNone(meta, clear_id)
            self.assertIsNotNone(meta.closest(lambda n: n.has_class('p0-field')))
        # Activity options all use .p0-notify-option; group masters use their own class.
        events = next(n for n in self.tree.iter_nodes() if n.tag == 'fieldset')
        event_labels = [n for n in events.iter_nodes()
                        if n.tag == 'label' and n.has_class('p0-notify-option')]
        self.assertEqual(15, len(event_labels))
        for label in event_labels:
            self.assertTrue(label.has_class('p0-notify-option'))
        group_labels = [n for n in events.iter_nodes()
                        if n.tag == 'label' and n.has_class('p0-notify-event-group-toggle')]
        self.assertEqual(4, len(group_labels))
        for label in group_labels:
            input_node = next((n for n in label.iter_nodes() if n.tag == 'input'), None)
            self.assertIsNotNone(input_node)
            self.assertIn('data-notify-group-toggle', input_node.attrs)

    def test_hints_live_inside_their_fields(self):
        labels_by_for = {}
        for node in self.tree.iter_nodes():
            if node.tag == 'label' and node.attrs.get('for'):
                labels_by_for.setdefault(node.attrs['for'], []).append(node)
        self.assertEqual(1, len(labels_by_for.get('p0-notify-url', [])))
        for field_id, hint_id in HINT_FIELDS:
            input_node = self.tree.find_id(field_id)
            hint_node = self.tree.find_id(hint_id)
            self.assertIsNotNone(input_node, field_id)
            self.assertIsNotNone(hint_node, hint_id)
            self.assertTrue(hint_node.has_class('p0-note'), hint_id)
            input_field = input_node.closest(lambda n: n.has_class('p0-field'))
            hint_field = hint_node.closest(lambda n: n.has_class('p0-field'))
            self.assertIsNotNone(input_field, field_id)
            self.assertIs(hint_field, input_field, hint_id)
            # A hint is never a direct grid item.
            parent = hint_node.parent
            self.assertFalse(parent.has_class('p0-notify-grid'), hint_id)
        # Masked secret hints stay inside the field meta row next to Clear.
        for hint_id in ('p0-notify-url-hint', 'p0-notify-secret-hint',
                        'p0-notify-discord-url-hint', 'p0-notify-token-hint'):
            hint = self.tree.find_id(hint_id)
            self.assertIsNotNone(hint.closest(lambda n: n.has_class('p0-notify-field-meta')))
        self.assertEqual('p0-notify-digest-hint', self.tree.find_id('p0-notify-digest').attrs.get('aria-describedby'))
        self.assertEqual('p0-notify-crash-dedup-hint',
                         self.tree.find_id('p0-notify-crash-dedup').attrs.get('aria-describedby'))
        for hint_id in ('p0-notify-url-hint', 'p0-notify-discord-url-hint'):
            self.assertIn('data-i18n-skip', self.tree.find_id(hint_id).attrs)

    def test_ids_data_attributes_and_labels_preserved(self):
        required_ids = (
            'p0-notify-form', 'p0-notify-enabled', 'p0-notify-language',
            'p0-notify-proxy', 'p0-notify-clear-proxy',
            'p0-notify-generic', 'p0-notify-generic-enabled',
            'p0-notify-url', 'p0-notify-clear-url', 'p0-notify-url-hint',
            'p0-notify-secret', 'p0-notify-clear-secret', 'p0-notify-secret-hint',
            'p0-notify-discord', 'p0-notify-discord-enabled',
            'p0-notify-discord-url', 'p0-notify-clear-discord-url', 'p0-notify-discord-url-hint',
            'p0-notify-username', 'p0-notify-avatar', 'p0-notify-thread',
            'p0-notify-telegram', 'p0-notify-telegram-enabled',
            'p0-notify-token', 'p0-notify-clear-token', 'p0-notify-token-hint',
            'p0-notify-chat', 'p0-notify-parse', 'p0-notify-silent', 'p0-notify-preview',
            'p0-notify-timeout', 'p0-notify-interval', 'p0-notify-digest',
            'p0-notify-digest-hint', 'p0-notify-crash-dedup', 'p0-notify-crash-dedup-hint',
            'p0-notify-save', 'p0-notify-test',
        )
        for node_id in required_ids:
            self.assertEqual(1, len(re.findall(r'id="%s"' % re.escape(node_id), self.form_html)),
                             node_id)
        events = [node.attrs.get('data-notify-event') for node in self.tree.iter_nodes()
                  if node.tag == 'input' and 'data-notify-event' in node.attrs]
        self.assertEqual(list(EVENT_KEYS), events)
        controls = [node for node in self.tree.iter_nodes()
                    if node.tag in ('input', 'select', 'button')]
        self.assertGreaterEqual(len(controls), 38)
        for control in controls:
            name = control.attrs.get('id') or control.attrs.get('data-notify-event')
            self.assertEqual('admin', control.attrs.get('data-p0-min-role'), name)
            self.assertIn('disabled', control.attrs, name)
        # Every field control has an associated label (explicit for= or wrapping).
        explicit = {node.attrs['for'] for node in self.tree.iter_nodes()
                    if node.tag == 'label' and node.attrs.get('for')}
        for control in controls:
            if control.tag == 'button':
                continue
            control_id = control.attrs.get('id')
            if not control_id:
                continue  # event checkboxes are wrapped in labels
            wrapped = control.closest(lambda n: n.tag == 'label')
            self.assertTrue(control_id in explicit or wrapped is not None, control_id)
        # i18n skip markers for language/format options stay in place.
        for option_value in ('en', 'ru', 'de', 'es', 'pt-br', 'fr', 'pl'):
            self.assertRegex(
                self.form_html,
                r'<option value="%s" data-i18n-skip>' % re.escape(option_value))
        self.assertEqual(9, len(re.findall(r'<option value="[^"]*" data-i18n-skip>', self.form_html)))
        # Event labels are readable translated labels, not raw event keys.
        for label in ('Запуск сервера', 'Остановка сервера', 'Перезапуск сервера',
                      'Краш сервера', 'Вход игрока', 'Выход игрока',
                      'Старт заезда', 'Финиш заезда', 'Бэкап', 'Инцидент'):
            self.assertIn(label, self.form_html)
        self.assertNotIn('<span data-i18n-skip>server.start</span>', self.form_html)

    def test_p0_js_notify_ids_all_exist(self):
        js = read(P0_JS)
        literal_ids = set(re.findall(r"p0-notify-[a-z0-9-]+", js))
        html = read(INDEX_HTML)
        for node_id in sorted(literal_ids):
            self.assertIn('id="%s"' % node_id, html, node_id)
        # Dynamic ids built as 'p0-notify-' + name + '-enabled' and 'p0-notify-' + key.
        for name in ('generic', 'discord', 'telegram'):
            self.assertIn('id="p0-notify-%s-enabled"' % name, self.form_html)
        for key in ('url', 'discord-url', 'secret', 'token'):
            self.assertIn('id="p0-notify-%s"' % key, self.form_html)
        self.assertIn("NOTIFY_CLEAR_FIELDS", js)


class NotifyLayoutCssTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.css = read(P0_CSS)
        cls.block = notify_css(cls.css)

    def test_no_auto_fit_and_bounded_grids(self):
        self.assertNotIn('auto-fit', self.block)
        self.assertNotIn('auto-fill', self.block)
        self.assertNotRegex(self.block, r'repeat\(\s*auto')
        form = rule_body(self.block, '.p0-notify-form {')
        self.assertIn('display: flex', form)
        self.assertIn('flex-direction: column', form)
        group = rule_body(self.block, '.p0-notify-group {')
        self.assertIn('display: flex', group)
        grid = rule_body(self.block, '.p0-notify-grid {')
        self.assertIn('grid-template-columns: repeat(3, minmax(0, 1fr))', grid)
        self.assertIn('repeat(2, minmax(0, 1fr))', rule_body(self.block, '.p0-notify-grid--two {'))
        self.assertIn('repeat(3, minmax(0, 1fr))', rule_body(self.block, '.p0-notify-grid--three {'))
        self.assertIn('repeat(4, minmax(0, 1fr))', rule_body(self.block, '.p0-notify-grid--timings {'))
        self.assertIn('repeat(3, minmax(0, 1fr))', rule_body(self.block, '.p0-notify-events-grid {'))
        self.assertIn('grid-column: 1 / -1', rule_body(self.block, '.p0-notify-span-all {'))

    def test_responsive_columns_for_wide_medium_and_mobile(self):
        medium = self.block[self.block.index('@media (max-width: 1440px)'):]
        medium = medium[:medium.index('@media (max-width: 640px)')]
        for selector in ('.p0-notify-grid,', '.p0-notify-grid--three',
                         '.p0-notify-grid--core', '.p0-notify-grid--timings',
                         '.p0-notify-events-grid'):
            self.assertIn(selector, medium)
        self.assertGreaterEqual(medium.count('repeat(2, minmax(0, 1fr))'), 4)
        mobile = self.block[self.block.index('@media (max-width: 640px)'):]
        for selector in ('.p0-notify-grid,', '.p0-notify-grid--two',
                         '.p0-notify-grid--three', '.p0-notify-grid--core',
                         '.p0-notify-grid--timings', '.p0-notify-events-grid'):
            self.assertIn(selector, mobile)
        self.assertIn('grid-template-columns: minmax(0, 1fr)', mobile)

    def test_labels_are_not_clipped_and_use_existing_variables(self):
        label = rule_body(self.block, '.p0-notify-form .p0-field > .p0-field-label {')
        self.assertIn('line-height:', label)
        self.assertIn('overflow-wrap: anywhere', label)
        self.assertNotIn('overflow: hidden', self.block)
        self.assertNotIn('text-overflow: ellipsis', self.block)
        self.assertNotRegex(label, r'(?<!line-)height\s*:')
        self.assertNotRegex(self.block, r'line-height:\s*\d+px')
        self.assertNotRegex(self.block, r'#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(')
        self.assertIn('var(--rc-text-dim)', label)
        self.assertIn('var(--rc-border-subtle)', self.block)
        self.assertIn('var(--card-border)', self.block)
        self.assertIn('var(--card-inner)', self.block)

    def test_hidden_and_focus_states(self):
        self.assertIn('.p0-notify-group[hidden]', self.block)
        self.assertIn('.p0-notify-fields[hidden]', self.block)
        hidden_rule = self.block[self.block.index('.p0-notify-group[hidden]'):]
        self.assertIn('display: none', hidden_rule[:hidden_rule.index('}')])
        self.assertIn(':focus-visible', self.block)
        self.assertIn('outline: 2px solid var(--rc-accent)', self.block)
        self.assertIn('accent-color: var(--accent)', self.block)
        options = rule_body(self.block, '.p0-notify-options {')
        self.assertIn('display: flex', options)
        self.assertIn('min-height: var(--rc-control-height)', options)
        option = rule_body(self.block, '.p0-notify-option {')
        self.assertIn('display: flex', option)
        self.assertIn('align-items: flex-start', option)
        switch = rule_body(self.block, '.p0-notify-switch {')
        self.assertIn('display: flex', switch)
        self.assertIn('align-items: center', switch)

    def test_grouped_events_and_status_chips_use_tokens(self):
        for selector in ('.p0-notify-events-head {', '.p0-notify-events-groups {',
                         '.p0-notify-event-group {', '.p0-notify-event-group-head {',
                         '.p0-notify-event-group-title {'):
            self.assertIn(selector, self.block, selector)
        self.assertIn('grid-template-columns: repeat(2, minmax(0, 1fr))',
                      rule_body(self.block, '.p0-notify-event-group .p0-notify-events-grid {'))
        status = self.css[self.css.index('.p0-stat-list {'):]
        status = status[:status.index('\n.p0-empty-banner {')]
        for selector in ('.p0-stat-list {', '.p0-stat-chip {',
                         '.p0-stat-chip-label {', '.p0-stat-chip-value {',
                         '.p0-stat-targets {'):
            self.assertIn(selector, status, selector)
        self.assertIn('var(--radius-chip)', status)
        self.assertIn('var(--rc-surface-inset)', status)
        self.assertNotRegex(status, r'#[0-9a-fA-F]{3,8}\b|\brgba?\(')


class NotifyLayoutScriptTests(unittest.TestCase):
    def test_group_toggles_and_status_chips_are_wired(self):
        js = read(P0_JS)
        for marker in (
                'function p0NotifyUpdateEventsMeta()',
                'function p0NotifyBindEvents()',
                "querySelectorAll('[data-notify-group-toggle]')",
                "p0T('Включено {value} из 15').replace('{value}', String(enabled))",
                'toggle.indeterminate = checked > 0 && checked < members.length;',
                "p0NotifyUpdateEventsMeta();",
                "function chip(kind, label, value, tone)",
                'p0-stat-chip-label',
                'p0-stat-chip-value',
                'data-notify-target='):
            self.assertIn(marker, js, marker)
        # Saving/loading still reads the same [data-notify-event] contract.
        self.assertIn("querySelectorAll('[data-notify-event]').forEach(function (el) { events[el.dataset.notifyEvent] = el.checked; });", js)
        # New notification strings exist in every locale.
        locales = ('en', 'ru', 'de', 'es', 'fr', 'pl', 'pt-br')
        keys = ('Игроки', 'Сервер', 'Заезды', 'Система', 'Все',
                'Включить или выключить всю группу', 'Включено {value} из 15')
        dictionaries = {}
        for code in locales:
            data = json.loads((P0_JS.parents[1] / 'i18n' / (code + '.json')).read_text(encoding='utf-8'))
            dictionaries[code] = data
            for key in keys:
                self.assertIn(key, data, (code, key))
                self.assertTrue(isinstance(data[key], str) and data[key].strip(), (code, key))
        self.assertEqual('Enabled {value} of 15', dictionaries['en']['Включено {value} из 15'])
        self.assertEqual('Включено {value} из 15', dictionaries['ru']['Включено {value} из 15'])
        self.assertNotEqual(dictionaries['de']['Включено {value} из 15'],
                            dictionaries['en']['Включено {value} из 15'])

    def test_inline_script_and_p0_js_pass_node_check(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node is required')
        html = read(INDEX_HTML)
        sources = {'index-bootstrap.js': bootstrap_script(html), 'p0.js': read(P0_JS)}
        for name in app_script_files(html):
            sources[Path(name).name] = read_asset(name)
        with tempfile.TemporaryDirectory(prefix='ke-notify-layout-') as tmp:
            for name, source in sources.items():
                with self.subTest(file=name):
                    path = Path(tmp) / name
                    path.write_text(source, encoding='utf-8')
                    result = subprocess.run([node, '--check', str(path)],
                                            capture_output=True, text=True)
                    self.assertEqual(0, result.returncode, result.stderr + result.stdout)


if __name__ == '__main__':
    unittest.main()
