"""P1/P2 dashboard polish: prompts, section nav, modules, telemetry, tokens."""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INDEX_HTML = ROOT / 'dashboard' / 'templates' / 'index.html'
LOGIN_HTML = ROOT / 'dashboard' / 'templates' / 'login.html'
APP_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'app.css'
P0_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'p0.css'
TOKENS_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'tokens.css'
P0_JS = ROOT / 'dashboard' / 'static' / 'js' / 'p0.js'
APP_EVENTS_JS = ROOT / 'dashboard' / 'static' / 'js' / 'app-events.js'
APP_SYSTEM_JS = ROOT / 'dashboard' / 'static' / 'js' / 'app-system.js'
APP_CORE_JS = ROOT / 'dashboard' / 'static' / 'js' / 'app-core.js'
I18N_DIR = ROOT / 'dashboard' / 'static' / 'i18n'
DOC_RU = ROOT / 'docs' / 'dashboard.md'
DOC_EN = ROOT / 'docs' / 'en' / 'dashboard.md'
LOCALES = ('en', 'ru', 'de', 'es', 'fr', 'pl', 'pt-br')


def read(path):
    return Path(path).read_text(encoding='utf-8')


class ProfilePromptTests(unittest.TestCase):
    def test_profile_moderation_uses_p0_prompt_with_extra_reason_field(self):
        p0 = read(P0_JS)
        action = p0[p0.index('function p0CardAction('):]
        action = action[:action.index('function p0CloseProfile(')]
        self.assertNotIn('window.prompt(', action)
        for marker in (
                "title: p0T('Кикнуть игрока?')",
                "title: p0T('Замутить игрока?')",
                "title: p0T('Забанить игрока?')",
                "extraLabel: p0T('Причина мута (необязательно):')",
                "extraLabel: p0T('Причина бана (необязательно):')",
                "inputMode: 'numeric'",
                "tone: 'danger'",
                'validate: validMinutes'):
            self.assertIn(marker, action)
        prompt = p0[p0.index('function p0Prompt(options)'):]
        prompt = prompt[:prompt.index('function p0CloseConfirm(')]
        self.assertIn("var extraWrap = $('p0-prompt-extra-wrap');", prompt)
        self.assertIn("var extraInput = $('p0-prompt-extra');", prompt)
        self.assertIn("options.extraLabel\n        ? { value: value, extra:", prompt)
        html = read(INDEX_HTML)
        self.assertIn('id="p0-prompt-extra-wrap"', html)
        self.assertIn('id="p0-prompt-extra"', html)
        self.assertIn('.p0-field[hidden] { display: none; }', read(P0_CSS))


class SectionNavigationTests(unittest.TestCase):
    def test_history_and_system_have_working_jump_targets(self):
        html = read(INDEX_HTML)
        for target in ('p0-analytics', 'p0-history-season', 'p0-history-races',
                       'p0-history-players', 'p0-incidents-card',
                       'p0-interface-card', 'p0-group-state', 'p0-group-files',
                       'p0-group-access'):
            self.assertEqual(1, html.count('id="%s"' % target), target)
        for marker in ('class="p0-section-nav"', 'data-p0-jump="p0-group-access"',
                       'aria-label="Разделы истории"', 'aria-label="Разделы системы"'):
            self.assertIn(marker, html)
        p0 = read(P0_JS)
        self.assertIn('function p0JumpTo(targetId)', p0)
        self.assertIn("document.querySelectorAll('[data-p0-jump]')", p0)
        self.assertIn("prefers-reduced-motion: reduce", p0)
        css = read(P0_CSS)
        self.assertIn('.p0-section-nav {', css)
        self.assertIn('.p0-jump-link {', css)
        self.assertIn('.p0-jump-link { flex: 0 0 auto; min-height: 44px; }', css)

    def test_role_editors_are_labelled_separately(self):
        html = read(INDEX_HTML)
        for marker in (
                'PAM и RBAC: роли системных учётных записей',
                'Локальные учётные записи панели',
                'Таблица ниже меняет роль для входа через PAM (Linux) и общие RBAC-переопределения.',
                'Пользователи из PAM показаны для справки; их роль меняется в таблице ролей выше.',
                'id="p0-rbac-title"',
                'aria-labelledby="p0-rbac-title"'):
            self.assertIn(marker, html)


class ModuleTelemetryPolishTests(unittest.TestCase):
    def test_modules_drop_duplicate_health_column_and_always_enabled_copy(self):
        html = read(INDEX_HTML)
        modules = html[html.index('<section id="pane-modules"'):html.index('<section id="pane-time"')]
        self.assertNotIn('Здоровье', modules)
        self.assertIn('<th scope="col">Применение</th><th scope="col">Действие</th>', modules)
        p0 = read(P0_JS)
        render = p0[p0.index('function p0RenderModules('):]
        render = render[:render.index('function p0UpdateModuleSelection()')]
        self.assertEqual(1, render.count("'Всегда включён'"))
        self.assertIn("alwaysOn ? 'Всегда включён'", render)
        self.assertIn("healthKey !== 'enabled' && healthKey !== 'disabled'", render)
        self.assertIn("p0EmptyRow(7, p0T('Список модулей недоступен.'))", render)
        self.assertIn('data-p0-action="modules-retry"', p0)
        self.assertIn("action === 'modules-retry'", p0)
        self.assertIn('p0-modules-bulk', html)
        self.assertIn('.p0-bulk[data-selected="0"]', read(P0_CSS))
        self.assertIn('p0UpdateModuleSelection', p0)
        self.assertIn('bulk.dataset.selected = selected.length ?', p0)

    def test_telemetry_has_no_emoji_inline_palette_or_empty_cards(self):
        html = read(INDEX_HTML)
        pane = html[html.index('<section id="pane-telemetry"'):html.index('<section id="pane-config"')]
        for old in ('⚡', '💥', '🛣', 'style="margin-bottom: 16px;"',
                    'grid-template-columns: repeat(auto-fit'):
            self.assertNotIn(old, pane)
        self.assertIn('class="telemetry-noms"', pane)
        self.assertIn('class="telemetry-empty"', pane)
        self.assertIn('Сессия ещё не началась', pane)
        js = read(APP_SYSTEM_JS)
        for old in ('⚡', '💥', '🛣', 'background:var(--action-soft)',
                    'background:var(--danger-soft-10)', 'background:var(--success-soft-10)'):
            self.assertNotIn(old, js)
        for marker in ('telemetry-nom', 'telemetry-empty', 'telemetry-feed-item',
                       'telemetryTr(', 'Сбросить статистику и номинации'):
            self.assertIn(marker, js)
        css = read(P0_CSS)
        for marker in ('.telemetry-noms {', '.telemetry-nom {', '.telemetry-empty {',
                       '.telemetry-feed-item {', 'border-left-color: var(--rc-danger);'):
            self.assertIn(marker, css)


class ThemeTokenPolishTests(unittest.TestCase):
    def test_power_and_icon_colors_use_shared_tokens(self):
        app = read(APP_CSS)
        tokens = read(TOKENS_CSS)
        for token in ('--rc-power-unknown', '--rc-power-d', '--rc-power-c',
                      '--rc-power-b', '--rc-power-a', '--rc-power-s1',
                      '--rc-power-s2', '--rc-power-x'):
            self.assertIn(token + ':', tokens)
        block = app[app.index('.ev-power-class {'):app.index('.ev-power-class-sep')]
        self.assertNotRegex(block, r'#[0-9a-fA-F]{3,8}\b')
        self.assertIn('var(--rc-power-d)', block)
        self.assertIn('var(--rc-text-inverse)', block)
        self.assertIn('color: var(--text-on-color);', app)
        self.assertNotIn('"Inter",', tokens)
        self.assertIn('--rc-font-sans: -apple-system', tokens)

    def test_typography_scale_and_mobile_targets(self):
        app = read(APP_CSS)
        p0 = read(P0_CSS)
        html = read(INDEX_HTML)
        login = read(LOGIN_HTML)
        for css in (app, p0):
            self.assertNotRegex(css, r'font-size:\s*(?:10|10\.5|11|11\.5|12\.5|13\.5)px')
        self.assertNotRegex(html, r'font-size:\s*(?:10|10\.5|11|11\.5)px')
        self.assertNotRegex(login, r'font-size:\s*(?:10|10\.5|11|11\.5|12\.5)px')
        self.assertIn('font-size: 58px;', app)
        self.assertIn('.p0-subhead {\n  margin: 16px 0 8px;\n  color: var(--rc-text-secondary);\n  font-size: var(--rc-fs-13);', p0)
        self.assertNotIn('text-transform: uppercase;', p0[p0.index('.p0-subhead {'):p0.index('.p0-subhead:first-child')])
        self.assertIn('.p0-notify-option,\n  .p0-notify-check,\n  .p0-notify-switch { min-height: 44px; }', p0)
        self.assertIn('summary { min-height: 44px; }', p0)
        self.assertIn('#timeSlider.time-slider { padding: 18px 0; }', p0)
        self.assertIn('.sidebar-account .btn,', p0)
        self.assertIn('.p0-live-players .btn,\n  .p0-card-actions .btn,', p0)


class I18nPolishTests(unittest.TestCase):
    def test_new_strings_exist_in_all_locales(self):
        dictionaries = {
            code: json.loads(read(I18N_DIR / (code + '.json')))
            for code in LOCALES
        }
        reference = set(dictionaries['en'])
        for code in LOCALES:
            self.assertEqual(reference, set(dictionaries[code]), code)
        keys = (
            'Конфигурация сервера',
            'Разделы истории', 'Разделы системы',
            'PAM и RBAC: роли системных учётных записей',
            'Локальные учётные записи панели',
            'Забанить игрока?', 'будет отключён от сервера.',
            'каждые {v} мин', 'каждые {v} сек', '(вы)', 'Активно',
            'Нарушена работа', 'Требуется восстановление',
            'Список модулей недоступен.',
            'Сессия ещё не началась',
            'Заезды, скорость и аварии появятся здесь после первых кругов.',
            'События пока не записаны',
            'Закрыть уведомление',
            'Синхронизировано в {value}',
            'Текущее время отправлено клиентам',
            'Статистика сброшена',
            'Сбросить статистику и номинации за текущую сессию?',
            'мод', 'мода', 'модов', '{count} {unit} · {size}',
        )
        for key in keys:
            for code in LOCALES:
                value = dictionaries[code].get(key)
                self.assertTrue(isinstance(value, str) and value.strip(), (code, key))
            self.assertEqual(key, dictionaries['ru'][key])
            if '{count}' not in key:
                self.assertNotEqual(key, dictionaries['en'][key])

    def test_dynamic_literals_use_i18n_helpers(self):
        p0 = read(P0_JS)
        self.assertIn("p0Esc(p0T('(вы)'))", p0)
        self.assertIn("p0Esc(p0T('Сохранить'))", p0)
        self.assertIn("p0PresetT('каждые {v} мин'", p0)
        self.assertIn("p0T('Бэкап')", p0)
        self.assertIn("'Активно' : 'Выключено'", p0)
        system = read(APP_SYSTEM_JS)
        self.assertIn('telemetryTr(', system)
        self.assertIn("document.documentElement.lang || undefined", system)
        core = read(APP_CORE_JS)
        self.assertIn('function pluralForm(count, forms)', core)
        self.assertIn('Intl.PluralRules', core)
        self.assertIn("window.ki18n.t('Закрыть уведомление')", core)

    def test_docs_describe_countdown_sections_and_editors(self):
        ru = read(DOC_RU)
        en = read(DOC_EN)
        for marker in ('countdown_sec', 'глобальная настройка', 'якоря',
                       'PAM и RBAC', 'Локальные учётные записи'):
            self.assertIn(marker, ru)
        for marker in ('countdown_sec', 'global start countdown', 'jump links',
                       'PAM and RBAC', 'Local panel accounts'):
            self.assertIn(marker, en)


class NavigationPolishTests(unittest.TestCase):
    def test_telemetry_lives_under_statistics_and_config_is_named_clearly(self):
        html = read(INDEX_HTML)
        nav = html[html.index('<nav class="sidebar-nav"'):html.index('</nav>', html.index('<nav class="sidebar-nav"'))]
        stats = nav[nav.index('>Статистика</div>'):]
        self.assertLess(stats.index('id="nav-tab-history"'), stats.index('id="nav-tab-telemetry"'))
        self.assertIn('data-i18n="nav.config">Конфигурация сервера</span>', nav)
        for tab in ('status', 'time', 'maps', 'events', 'race-settings', 'calendar',
                    'missions', 'mission-settings', 'history',
                    'telemetry', 'mods', 'logs', 'config', 'modules', 'system'):
            self.assertEqual(1, nav.count('data-tab="%s"' % tab), tab)

    def test_sidebar_sections_group_tabs_in_order_and_titles_are_presentational(self):
        html = read(INDEX_HTML)
        nav = html[html.index('<nav class="sidebar-nav"'):html.index('</nav>', html.index('<nav class="sidebar-nav"'))]
        entries = re.findall(
            r'<div class="nav-section-title" role="presentation">([^<]+)</div>'
            r'|<button\b[^>]*class="nav-item[^"]*"[^>]*data-tab="([^"]+)"',
            nav,
        )
        sections = []
        for title, tab in entries:
            if title:
                sections.append((title, []))
            else:
                self.assertTrue(sections, 'tab %s appears before any section title' % tab)
                sections[-1][1].append(tab)
        self.assertEqual([
            ('Основное', ['status', 'time', 'maps']),
            ('Заезды', ['events', 'race-settings', 'calendar']),
            ('Работа', ['missions', 'mission-settings']),
            ('Статистика', ['history', 'telemetry']),
            ('Контент и моды', ['mods']),
            ('Управление', ['logs', 'config', 'modules', 'system']),
        ], sections)
        self.assertEqual(6, nav.count('class="nav-section-title" role="presentation"'))
        self.assertEqual(6, nav.count('role="presentation"'))
        self.assertEqual(15, nav.count('role="tab"'))
        self.assertEqual(15, len(re.findall(r'<button\b[^>]*role="tab"[^>]*>', nav)))
        self.assertEqual(15, len(re.findall(r'<button\b[^>]*class="nav-item[^"]*"[^>]*role="tab"[^>]*>', nav)))
        title_tags = re.findall(r'<div class="nav-section-title"[^>]*>', nav)
        self.assertEqual(6, len(title_tags))
        for tag in title_tags:
            self.assertNotIn('role="tab"', tag)
            self.assertNotIn('data-tab=', tag)
            self.assertIn('role="presentation"', tag)


if __name__ == '__main__':
    unittest.main()
