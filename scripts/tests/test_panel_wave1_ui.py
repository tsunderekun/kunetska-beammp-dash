"""Wave 1 panel UI contract: login, skip link, page titles, DOM order, mobile tables.

These are static checks over the templates and stylesheets. They pin the
accessibility/JS contracts that the client script relies on (skip link target,
one H1 per pane, .is-open modals, non-live log preview, timer countdown).
"""
import re
import unittest
from pathlib import Path

from scripts.dashboard_assets import bundle_index

ROOT = Path(__file__).resolve().parents[2]
INDEX_HTML = ROOT / 'dashboard' / 'templates' / 'index.html'
LOGIN_HTML = ROOT / 'dashboard' / 'templates' / 'login.html'
APP_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'app.css'
P0_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'p0.css'


def read(path):
    return Path(path).read_text(encoding='utf-8')


def hover_rules_outside_fine_pointer(css):
    text = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
    stack = []
    prelude = ''
    bad = []
    for ch in text:
        if ch == '{':
            rule = ' '.join(prelude.split())
            in_hover = any(is_hover for is_hover, _ in stack)
            is_hover_media = (rule.startswith('@media')
                              and '(hover: hover) and (pointer: fine)' in rule)
            if ':hover' in rule and not rule.startswith('@') and not (in_hover or is_hover_media):
                bad.append(rule)
            stack.append((is_hover_media, rule.startswith('@media')))
            prelude = ''
        elif ch == '}':
            prelude = ''
            if stack:
                stack.pop()
        elif ch == ';':
            prelude = ''
        else:
            prelude += ch
    return bad


def media_block(css, header):
    start = css.index(header)
    brace = css.index('{', start)
    depth = 0
    for pos in range(brace, len(css)):
        if css[pos] == '{':
            depth += 1
        elif css[pos] == '}':
            depth -= 1
            if depth == 0:
                return css[brace + 1:pos]
    raise AssertionError('unterminated media block: %s' % header)


def media_blocks(css, header):
    blocks = []
    start = 0
    while True:
        index = css.find(header, start)
        if index == -1:
            break
        brace = css.index('{', index)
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
            raise AssertionError('unterminated media block: %s' % header)
    return blocks


class LoginWave1Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.login = read(LOGIN_HTML)
        cls.style = cls.login.split('<style>', 1)[1].split('</style>', 1)[0]

    def test_password_toggle_keeps_its_transform_and_plain_background_when_active(self):
        self.assertIn('button[type="submit"] {', self.style)
        self.assertNotRegex(self.style, r'(?m)^\s*button\s*\{')
        block = self.style[self.style.index('.pw-toggle:active,'):]
        block = block[:block.index('}')]
        self.assertIn('background: transparent;', block)
        self.assertIn('transform: translateY(-50%);', block)
        hover = self.style[self.style.index('@media (hover: hover) and (pointer: fine)'):]
        self.assertIn('.pw-toggle:hover', hover)

    def test_tablet_breakpoint_uses_16px_fields_and_44px_targets(self):
        tablet = media_block(self.style, '@media (max-width: 900px)')
        self.assertIn('input { font-size: 16px; }', tablet)
        self.assertIn('button[type="submit"] { min-height: 44px; }', tablet)
        self.assertIn('.pw-toggle { min-height: 44px;', tablet)
        self.assertIn('.lang-select { min-height: 44px; }', tablet)
        self.assertNotIn('@media (max-width: 640px)', self.style)

    def test_reduced_motion_disables_submit_transform(self):
        reduced = media_block(self.style, '@media (prefers-reduced-motion: reduce)')
        self.assertIn('button[type="submit"]:active { transform: none; }', reduced)
        self.assertIn('.pw-toggle', reduced)
        self.assertIn('transition: none;', reduced)


class SkipLinkAndHeadingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read(INDEX_HTML)
        cls.p0 = read(P0_CSS)
        cls.app = read(APP_CSS)

    def test_skip_link_is_first_focusable_and_targets_main(self):
        body = self.html[self.html.index('<body'):]
        first_tag = re.search(r'<([a-z0-9]+)\b', body.split('>', 1)[1].lstrip())
        self.assertEqual('a', first_tag.group(1))
        self.assertIn(
            '<a class="p0-skip-link" href="#main-content" '
            'data-i18n="Перейти к содержимому">Перейти к содержимому</a>',
            self.html)
        self.assertIn('<main class="content-area" id="main-content" tabindex="-1">', self.html)
        self.assertIn('.p0-skip-link {', self.p0)
        self.assertIn('.p0-skip-link:focus-visible', self.p0)
        self.assertIn('transform: translateY(calc(-100% - 16px));', self.p0)
        self.assertIn('main#main-content:focus { outline: none; }', self.p0)

    def test_every_pane_has_exactly_one_page_title_h1_outside_card_title(self):
        panes = re.findall(r'<section id="(pane-[^"]+)"', self.html)
        self.assertEqual(13, len(panes))
        self.assertEqual(13, len(re.findall(r'<h1\b', self.html)))
        for index, match in enumerate(re.finditer(r'<section id="(pane-[^"]+)"', self.html)):
            nxt = self.html.find('<section id="pane-', match.end())
            seg = self.html[match.start(): nxt if nxt != -1 else len(self.html)]
            with self.subTest(pane=match.group(1)):
                self.assertEqual(1, seg.count('<h1'), match.group(1))
                self.assertRegex(seg, r'<h1 class="[^"]*page-title[^"]*"')
        self.assertNotRegex(self.html, r'<div class="card-title">(?:(?!</div>).)*<h1')
        self.assertNotIn('.card-title .page-title', self.p0)
        self.assertIn('font-size: var(--rc-fs-22);', self.p0)
        self.assertIn('.pane-head {', self.p0)

    def test_mobile_topbar_declutters_duplicate_title(self):
        mobile = media_block(self.app, '@media (max-width: 900px)')
        self.assertIn('.mobile-topbar-title { display: none; }', mobile)
        self.assertIn('.mobile-role-badge { margin-left: auto; }', mobile)
        self.assertIn('id="mobile-topbar-name"', self.html)


class DomOrderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read(INDEX_HTML)
        cls.p0 = read(P0_CSS)

    def test_no_css_order_reordering_in_p0(self):
        self.assertIsNone(re.search(r'\border\s*:', self.p0))

    def test_system_sections_follow_visual_order(self):
        markers = (
            'id="p0-interface-card"',
            'id="p0-group-state"',
            'id="p0-crash-card"',
            'class="card p0-system-backups"',
            'id="p0-notify-card"',
            'class="card p0-system-schedules"',
            'id="p0-group-files"',
            'id="p0-bundle-card"',
            'class="card p0-system-mods"',
            'id="p0-group-access"',
            'class="card p0-system-roles"',
            'id="p0-game-admins"',
            'class="card p0-system-audit"',
        )
        positions = [self.html.index(marker) for marker in markers]
        self.assertEqual(sorted(positions), positions)
        # The System tablist still carries the legacy jump targets in order.
        nav_start = self.html.rindex('<nav', 0, self.html.index('aria-label="Разделы системы"'))
        nav = self.html[nav_start:self.html.index('</nav>', nav_start)]
        self.assertIn('role="tablist"', nav)
        jumps = re.findall(r'data-p0-jump="([^"]+)"', nav)
        self.assertEqual(['p0-interface-card', 'p0-group-state',
                          'p0-group-files', 'p0-group-access'], jumps)
        self.assertEqual(['interface', 'state', 'files', 'access'],
                         re.findall(r'data-system-tab="([^"]+)"', nav))
        self.assertEqual(4, nav.count('role="tab"'))
        self.assertEqual(4, nav.count('aria-controls="p0-system-panel-'))
        self.assertEqual(1, nav.count('aria-selected="true"'))
        for target in jumps:
            self.assertEqual(1, self.html.count('id="%s"' % target))
        # Four panels in the same order; Interface is the default open panel.
        panels = re.findall(
            r'<div id="(p0-system-panel-[^"]+)" class="p0-system-panel" '
            r'role="tabpanel" aria-labelledby="([^"]+)" tabindex="0"( hidden)?>',
            self.html)
        self.assertEqual(
            [('p0-system-panel-interface', 'p0-system-tab-interface', ''),
             ('p0-system-panel-state', 'p0-system-tab-state', ' hidden'),
             ('p0-system-panel-files', 'p0-system-tab-files', ' hidden'),
             ('p0-system-panel-access', 'p0-system-tab-access', ' hidden')],
            panels)
        panel_positions = []
        for panel_id, tab_id, _ in panels:
            start = self.html.index('id="%s"' % panel_id)
            panel_positions.append(start)
            with self.subTest(panel=panel_id):
                own_tab = self.html[self.html.index('id="%s"' % tab_id):]
                own_tab = own_tab[:own_tab.index('>')]
                self.assertIn('aria-controls="%s"' % panel_id, own_tab)
        self.assertEqual(sorted(panel_positions), panel_positions)
        # Existing theme/brand logo marker slice stays intact and lives in the
        # default Interface panel, before the other panels.
        start = self.html.index('id="p0-interface-card"')
        end = self.html.index('id="p0-system-panel-state"', start)
        self.assertIn('id="dashboard-theme"', self.html[start:end])
        self.assertIn('id="p0-brand-logo-block"', self.html[start:end])
        self.assertLess(end, self.html.index('id="p0-group-state"', start))

    def test_time_pane_has_one_dom_order_on_all_widths(self):
        start = self.html.index('<section id="pane-time"')
        end = self.html.index('</section>', start)
        pane = self.html[start:end]
        markers = ['class="panel-sub"', 'class="time-hero"', 'class="time-presets-grid"',
                   'class="time-slider-wrap"', 'class="time-controls-grid"']
        positions = [pane.index(marker) for marker in markers]
        self.assertEqual(sorted(positions), positions)
        self.assertNotIn('#pane-time .time-controls-grid { order', self.p0)
        self.assertNotIn('#pane-time .time-presets-grid { order', self.p0)

    def test_calendar_form_precedes_list_and_collapses_without_order(self):
        start = self.html.index('<section id="pane-calendar"')
        end = self.html.index('</section>', start)
        pane = self.html[start:end]
        self.assertLess(pane.index('id="p0-calendar-form-card"'),
                        pane.index('class="card p0-calendar-list-card"'))
        self.assertNotIn('.p0-calendar-list-card { order', self.p0)
        self.assertNotIn('.p0-calendar-form-card { order', self.p0)
        self.assertIn('.p0-calendar-form-card[data-collapsed="1"] { display: none; }', self.p0)
        self.assertIn('grid-template-columns: minmax(300px, 380px) minmax(0, 1fr)', self.p0)


class SidebarAndMobileNavTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read(INDEX_HTML)
        cls.app = read(APP_CSS)
        cls.p0 = read(P0_CSS)

    def test_sidebar_is_compact_with_sticky_footer_and_static_fade(self):
        self.assertIn('<div class="sidebar-nav-wrap">', self.html)
        self.assertIn('.sidebar-nav-wrap {', self.app)
        self.assertIn('.sidebar-nav-wrap::after {', self.app)
        self.assertIn('background: linear-gradient(to bottom, transparent, var(--sidebar-bg));', self.app)
        self.assertIn('overflow-y: hidden;', self.app)
        self.assertIn('.sidebar-brand { padding: 12px 12px !important;', self.app)
        self.assertIn('padding: 7px 16px;', self.app)
        block = self.app[self.app.index('/* Sidebar Footer Vitals */'):]
        block = block[block.index('.sidebar-footer {'):]
        self.assertIn('flex: 0 0 auto;', block[:block.index('}')])

    def test_hidden_scrollbar_contract_and_roving_hooks_are_untouched(self):
        self.assertIn('.sidebar,\n    .sidebar-nav {\n      scrollbar-width: none;', self.app)
        self.assertIn('.sidebar.collapsed .nav-item { justify-content: center; padding: 10px 0; }', self.app)
        self.assertIn('.sidebar.collapsed .sidebar-nav { padding: 8px 0; }', self.app)
        self.assertIn('id="nav-tab-modules"', self.html)
        self.assertIn('id="nav-tab-system"', self.html)

    def test_mobile_section_nav_has_edge_mask_and_scroll_padding(self):
        mobile = '\n'.join(media_blocks(self.p0, '@media (max-width: 900px)'))
        self.assertIn('scroll-padding-inline: 4px 28px;', mobile)
        self.assertIn('padding: 0 28px 2px 0;', mobile)
        self.assertIn('mask-image: linear-gradient(to right, #000 calc(100% - 24px), transparent);', mobile)
        self.assertIn('.p0-section-nav {\n    flex-wrap: nowrap;\n    overflow-x: auto;', mobile)
        self.assertIn('.p0-jump-link { flex: 0 0 auto; min-height: 44px; }', mobile)


class TableAndAccessibilityContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read(INDEX_HTML)
        cls.p0 = read(P0_CSS)
        cls.app = read(APP_CSS)

    def test_static_tables_have_scoped_headers_and_names(self):
        headers = re.findall(r'<th\b[^>]*>', self.html)
        self.assertTrue(headers)
        for tag in headers:
            self.assertIn('scope="col"', tag)
        tables = re.findall(r'<table\b[^>]*>', self.html)
        self.assertEqual(23, len(tables))
        for tag in tables:
            self.assertTrue('aria-label=' in tag or 'aria-labelledby=' in tag, tag)
        containers = re.findall(r'<div class="table-container[^>]*>', self.html)
        self.assertEqual(len(tables), len(containers))
        for tag in containers:
            self.assertIn('role="region"', tag)
            self.assertIn('aria-label=', tag)
            self.assertIn('tabindex="0"', tag)
        self.assertIn('.table-container:focus-visible {', self.app)

    def test_mobile_tables_hide_thead_visually_without_display_none(self):
        mobile = '\n'.join(media_blocks(self.p0, '@media (max-width: 900px)'))
        self.assertNotRegex(mobile, r'#pane-[a-z-]+ thead[^{]*\{\s*display:\s*none;')
        self.assertIn('clip-path: inset(50%);', mobile)
        mods = '\n'.join(media_blocks(self.p0, '@media (max-width: 760px)'))
        self.assertNotRegex(mods, r'thead[^{]*\{\s*display:\s*none;')
        self.assertIn('clip-path: inset(50%);', mods)

    def test_live_regions_and_timer_contract(self):
        self.assertIn('<div id="toast-container"></div>', self.html)
        self.assertNotIn('id="toast-container" aria-live', self.html)
        self.assertRegex(
            self.html,
            r'<div id="restartCountdown" class="restart-countdown" role="timer" aria-live="off" hidden>')
        self.assertIn(
            '<span id="restartCountdownStatus" class="sr-only" role="status" aria-live="polite"></span>',
            self.html)
        preview = re.search(r'<div[^>]*id="statusLogPreview"[^>]*>', self.html).group(0)
        self.assertNotIn('role="log"', preview)
        self.assertNotIn('aria-live="polite"', preview)
        self.assertIn('aria-live="off"', preview)

    def test_modal_and_chat_transition_contract(self):
        overlay = re.search(r'\.modal-overlay\s*\{([^}]*)\}', self.app).group(1)
        self.assertIn('display: none;', overlay)
        self.assertIn('z-index: 1300;', overlay)
        self.assertIn('transition-behavior: normal, allow-discrete;', overlay)
        self.assertIn('.modal-overlay.is-open {\n      display: flex;', self.app)
        self.assertIn('@starting-style {', self.app)
        self.assertIn('.modal-overlay.is-open { opacity: 0; }', self.app)
        self.assertNotIn('@keyframes p0-modal-in', self.app)
        panel = re.search(r'\.chat-widget-panel\s*\{([^}]*)\}', self.app).group(1)
        self.assertIn('display: flex;', panel)
        self.assertIn('opacity 160ms', panel)
        self.assertIn('transition-behavior: normal, normal, allow-discrete;', panel)
        self.assertRegex(self.app, r'\.chat-widget-panel\[hidden\]\s*\{\s*display:\s*none;\s*\}')
        self.assertIn('transition-duration: 100ms;', self.app)
        reduced = media_block(self.app, '@media (prefers-reduced-motion: reduce)')
        for selector in ('.modal-overlay,', '.modal-card,', '.chat-widget-panel,'):
            self.assertIn(selector, reduced)

    def test_long_mod_file_names_wrap_at_word_boundaries(self):
        block = self.app[self.app.index('.mod-name-cell strong {'):]
        block = block[:block.index('}')]
        self.assertIn('overflow-wrap: break-word;', block)
        self.assertNotIn('overflow-wrap: anywhere;', block)
        self.assertIn('.mod-name-cell .mod-name-ext { white-space: nowrap; }', self.app)


class HoverMediaTests(unittest.TestCase):
    def test_hover_rules_are_limited_to_fine_pointers(self):
        for path in (APP_CSS, P0_CSS):
            with self.subTest(file=path.name):
                self.assertEqual([], hover_rules_outside_fine_pointer(read(path)))


class BundleSmokeTests(unittest.TestCase):
    def test_bundled_index_keeps_single_h1_per_pane_and_skip_target(self):
        html = bundle_index()
        self.assertIn('href="#main-content"', html)
        self.assertIn('id="main-content"', html)
        self.assertIn('class="pane-head"', html)


if __name__ == '__main__':
    unittest.main()
