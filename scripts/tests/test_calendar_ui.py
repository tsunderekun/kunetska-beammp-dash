"""Calendar tab, event kinds and the unified race config cards."""

import io
import json
import os
import re
import unittest

from scripts.dashboard_assets import inline_script as _asset_inline_script

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
INDEX_HTML = os.path.join(ROOT, 'dashboard', 'templates', 'index.html')
P0_JS = os.path.join(ROOT, 'dashboard', 'static', 'js', 'p0.js')
P0_CSS = os.path.join(ROOT, 'dashboard', 'static', 'css', 'p0.css')
I18N_DIR = os.path.join(ROOT, 'dashboard', 'static', 'i18n')


def read(path):
    with io.open(path, encoding='utf-8') as handle:
        return handle.read()


def inline_script(html):
    return _asset_inline_script(html)


class CalendarMarkupTests(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX_HTML)

    def test_sidebar_has_calendar_tab_and_pane(self):
        self.assertEqual(1, self.html.count('id="nav-tab-calendar"'))
        self.assertEqual(1, self.html.count('id="pane-calendar"'))
        self.assertEqual(1, self.html.count('id="nav-tab-events"'))
        self.assertIn('data-tab="calendar"', self.html)
        self.assertIn('onclick="switchNavTab(\'calendar\')"', self.html)
        self.assertIn('aria-controls="pane-calendar"', self.html)
        nav = self.html[self.html.index('<nav class="sidebar-nav"'):self.html.index('</nav>', self.html.index('<nav class="sidebar-nav"'))]
        self.assertIn('id="nav-tab-calendar"', nav)
        self.assertIn('data-i18n="nav.calendar"', nav)

    def test_calendar_pane_has_form_and_list_controls(self):
        calendar_start = self.html.index('<section id="pane-calendar"')
        calendar_end = self.html.index('</section>', calendar_start)
        pane = self.html[calendar_start:calendar_end]
        for marker in (
                'id="p0-calendar-form"', 'id="p0-calendar-kind"',
                'id="p0-calendar-title"', 'id="p0-calendar-starts"',
                'id="p0-calendar-ends"', 'p0-calendar-time-row',
                'Окончание (необязательно)',
                'id="p0-calendar-preset"', 'id="p0-calendar-format"',
                'id="p0-calendar-race-fields"', 'id="p0-calendar-description"',
                'id="p0-calendar-announce"', 'id="p0-calendar-note"',
                'id="p0-calendar-refresh"', 'id="p0-calendar-list"',
                'maxlength="500"', 'onchange="p0CalendarKindChanged()"',
                'Конфиг заезда', '<option value="">Выберите конфиг</option>',
                'Формат и правила берутся из выбранного конфига. Конфиг обязателен для заезда.',
                'id="p0-calendar-format" class="input-field" disabled'):
            self.assertIn(marker, pane)
        self.assertNotIn('Без пресета', pane)
        self.assertRegex(
            pane,
            r'<select id="p0-calendar-preset"[^>]*\brequired\b')
        self.assertEqual(1, pane.count('<input type="datetime-local" id="p0-calendar-ends" class="input-field"'))
        for kind in ('race', 'free_roam', 'custom'):
            self.assertIn('<option value="%s">' % kind, pane)
        for event_format in ('sprint', 'drag', 'rally', 'derby', 'heat_final'):
            self.assertIn('<option value="%s">' % event_format, pane)
        self.assertNotIn('id="p0-calendar-body"', self.html)

    def test_calendar_form_is_not_inside_events_pane(self):
        events_start = self.html.index('<section id="pane-events"')
        next_section = self.html.index('<section', events_start + len('<section'))
        events_pane = self.html[events_start:next_section]
        self.assertNotIn('id="p0-calendar-form"', events_pane)
        self.assertNotIn('id="p0-calendar-list"', events_pane)
        self.assertNotIn('id="p0-calendar-refresh"', events_pane)
        self.assertNotIn('Календарь ивентов', events_pane)

    def test_events_pane_has_unified_race_configs_block(self):
        events_start = self.html.index('<section id="pane-events"')
        next_section = self.html.index('<section', events_start + len('<section'))
        events_pane = self.html[events_start:next_section]
        for marker in (
                'id="race-preset-panel"', 'Конфиги заезда',
                'Встроенные и свои конфиги: правила заезда и характеристики пула.',
                'id="race-preset-name-input"', 'id="race-preset-save"',
                'id="race-preset-cards"', 'id="race-presets-note"',
                'data-p0-min-role="operator"'):
            self.assertIn(marker, events_pane)
        self.assertNotIn('Мои сценарии', events_pane)
        self.assertNotIn('Готовые конфиги выше меняют только правила.', events_pane)
        self.assertNotIn('id="p0-race-now-note"', self.html)
        self.assertNotIn('id="race-preset-select"', self.html)
        for old_id in ('race-preset-apply', 'race-preset-apply-start',
                       'race-preset-delete', 'p0-race-now'):
            self.assertNotIn('id="%s"' % old_id, self.html)

    def test_rule_editor_replaces_old_preset_cards(self):
        for marker in ('ev-preset-panel', 'ev-preset-cards', 'selectRacePreset',
                       'ev-preset-card', 'Готовые конфиги заезда'):
            self.assertNotIn(marker, self.html)
        self.assertIn('ev-custom-rules', self.html)
        self.assertRegex(
            self.html, r'<div id="ev-custom-rules" class="ev-custom-rules">')


class CalendarScriptTests(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX_HTML)
        self.script = read(P0_JS)
        self.inline = inline_script(self.html)

    def test_switch_nav_tab_calls_calendar_hook(self):
        self.assertIn("if (tabId === 'calendar' && window.P0) { window.P0.onShowCalendar(); }", self.inline)

    def test_calendar_and_preset_functions_exist(self):
        for marker in (
                'function p0RenderRacePresets()', 'function p0RenderRacePresetCard(',
                'function p0ApplyRacePresetById(',
                'function p0DeleteRacePresetById(', 'function p0SaveRacePreset(button)',
                'function p0CalendarKindChanged()', 'function p0CalendarPresetChanged()',
                'function p0OnShowCalendar()', 'onShowCalendar: p0OnShowCalendar',
                'window.p0CalendarKindChanged = p0CalendarKindChanged;',
                'window.p0CalendarPresetChanged = p0CalendarPresetChanged;',
                'function p0RenderCalendar(events)', 'function p0CreateCalendarEvent(form)',
                'function p0CalendarAction(action, id, button)'):
            self.assertIn(marker, self.script)
        self.assertNotIn('function p0RaceNowById(', self.script)

    def test_calendar_renders_into_new_list(self):
        self.assertIn("var root = $('p0-calendar-list');", self.script)
        self.assertNotIn('p0-calendar-body', self.script)
        self.assertNotIn('race-preset-select', self.script)
        for marker in ("'Ближайшие'", "'Прошедшие'",
                       'p0-calendar-empty', 'p0-calendar-card',
                       'p0-calendar-kind-badge', 'p0-calendar-date',
                       'data-p0-action="calendar-run"',
                       'data-p0-action="calendar-cancel"',
                       'data-p0-action="calendar-finish"',
                       'data-p0-action="calendar-delete"'):
            self.assertIn(marker, self.script)

    def test_delegated_preset_actions_are_handled(self):
        for action in ('preset-apply', 'preset-apply-start', 'preset-copy',
                       'preset-overwrite', 'preset-delete'):
            self.assertIn("action === '%s'" % action, self.script)
        self.assertNotIn("action === 'preset-run'", self.script)
        self.assertIn("data-p0-action=\"preset-apply\"", self.script)
        self.assertIn("data-p0-action=\"preset-apply-start\"", self.script)
        self.assertNotIn("data-p0-action=\"preset-run\"", self.script)
        self.assertIn("data-p0-action=\"preset-copy\"", self.script)
        self.assertIn("data-p0-action=\"preset-delete\"", self.script)
        self.assertIn("p0ApplyRacePresetById(el.getAttribute('data-id'), false, el)", self.script)
        self.assertIn("p0ApplyRacePresetById(el.getAttribute('data-id'), true, el)", self.script)
        self.assertNotIn("p0RaceNowById(el.getAttribute('data-id'), el)", self.script)
        self.assertIn("p0CopyRacePresetById(el.getAttribute('data-id'), el)", self.script)
        self.assertIn("p0OverwriteRacePresetById(el.getAttribute('data-id'), el)", self.script)
        self.assertIn("p0DeleteRacePresetById(el.getAttribute('data-id'), el)", self.script)
        card_start = self.script.index('function p0RenderRacePresetCard(')
        card_end = self.script.index('function p0RenderRacePresets(', card_start)
        card = self.script[card_start:card_end]
        self.assertIn("p0T('Применить')", card)
        self.assertIn("p0T('Запустить')", card)
        self.assertIn("p0T('Сохранить копию')", card)
        self.assertNotIn('preset-run', card)
        self.assertNotIn('На сервере', card)

    def test_create_calendar_event_payload_matches_contract(self):
        start = self.script.index('function p0CreateCalendarEvent(form)')
        end = self.script.index('function p0CalendarAction(', start)
        body = self.script[start:end]
        for marker in ('kind: kind', 'description:', 'announce_min:',
                       'config_id: kind === \'race\' ? configId : null',
                       'ends_at:', 'p0-calendar-ends',
                       'Окончание должно быть позже начала',
                       'endsDate.getTime() <= startsDate.getTime()',
                       'p0-calendar-announce', "announce.value = '10'",
                       'p0CalendarKindChanged()', 'p0LoadCalendar()',
                       'Выберите конфиг заезда'):
            self.assertIn(marker, body)
        self.assertIn("configId = kind === 'race' && preset && preset.value ? String(preset.value) : null", body)
        self.assertIn("if (kind === 'race' && !configId)", body)
        self.assertNotIn('preset_id:', body)
        self.assertNotIn('eventFormat', body)
        self.assertIn("ends_at: endsIso", body)
        self.assertIn("if (ends) ends.value = ''", body)

    def test_calendar_kind_toggle_hides_race_fields(self):
        start = self.script.index('function p0CalendarPresetChanged()')
        end = self.script.index('window.p0CalendarKindChanged =', start)
        preset_body = self.script[start:end]
        self.assertIn("preset.disabled = kind !== 'race'", preset_body)
        self.assertIn("preset.required = kind === 'race'", preset_body)
        self.assertIn('format.disabled = true', preset_body)
        self.assertIn("field.hidden = kind !== 'race'", preset_body)
        start = self.script.index('function p0CalendarKindChanged()')
        end = self.script.index('window.p0CalendarKindChanged =', start)
        body = self.script[start:end]
        self.assertIn("raceFields.hidden = kind !== 'race'", body)
        self.assertIn("title.placeholder = kind === 'free_roam'", body)
        self.assertIn('p0CalendarPresetChanged()', body)

    def test_calendar_preset_list_is_still_filled(self):
        start = self.script.index('function p0RenderRacePresets()')
        end = self.script.index('function p0LoadRacePresets()', start)
        body = self.script[start:end]
        self.assertIn("$('p0-calendar-preset')", body)
        self.assertIn("$('race-preset-cards')", body)
        self.assertIn("p0T('Выберите конфиг')", body)
        self.assertIn('p0CalendarPresetChanged()', body)
        self.assertNotIn('Без пресета', body)
        self.assertNotIn('race-preset-select', body)

    def test_on_show_hooks(self):
        self.assertIn('function p0OnShowEvents() {\n    p0LoadRacePresets();\n  }', self.script)
        self.assertIn('function p0OnShowCalendar()', self.script)
        calendar_hook = self.script[self.script.index('function p0OnShowCalendar()'):]
        calendar_hook = calendar_hook[:calendar_hook.index('function p0Init()')]
        self.assertIn('p0CalendarKindChanged()', calendar_hook)
        self.assertIn('p0LoadRacePresets().then(p0LoadCalendar)', calendar_hook)

    def test_calendar_status_and_kind_labels(self):
        for marker in ('Запланировано', 'Запущено', 'Завершено', 'Отменено', 'Пропущено',
                       'Ошибка', 'Свободная езда', 'Своё событие',
                       'p0FormatLabel'):
            self.assertIn(marker, self.script)
        self.assertIn("'Заезд'", self.script)
        start = self.script.index('var P0_CALENDAR_STATUS_LABELS = {')
        end = self.script.index('};', start)
        self.assertIn("ended: 'Завершено'", self.script[start:end])

    def test_calendar_card_shows_end_and_started_actions(self):
        start = self.script.index('function p0CalendarEndParts(item)')
        end = self.script.index('function p0CalendarSortMs(', start)
        body = self.script[start:end]
        for marker in ('item.ends_at', 'sameDay', 'p0-calendar-end-time',
                       "p0PresetT('До: {v}'", "p0PresetT('до {v}'",
                       "status === 'started'", "kind === 'race'",
                       'Запустить ещё заезд', 'calendar-run',
                       'calendar-finish', "p0T('Завершить')",
                       'endedByTime', 'Date.now() >= endParts.ms',
                       'item.config_name', 'item.config_id',
                       "p0PresetT('Конфиг: {v}'", "p0T('Конфиг удалён')"):
            self.assertIn(marker, body)
        self.assertIn("if (status === 'pending')", body)
        self.assertIn("} else if (status === 'started') {", body)

    def test_calendar_finish_action_is_wired(self):
        self.assertIn("action === 'calendar-finish'", self.script)
        self.assertIn("p0CalendarAction('finish', el.getAttribute('data-id'), el)", self.script)
        start = self.script.index('function p0CalendarAction(action, id, button)')
        end = self.script.index('function p0FillTimelineRaceFilter()', start)
        body = self.script[start:end]
        for marker in ("action === 'finish'", 'Завершить событие?',
                       'Событие «{name}» будет отмечено завершённым.',
                       'Событие завершено.', "finish: 'завершить'",
                       'p0Confirm'):
            self.assertIn(marker, body)
        self.assertIn("action === 'delete' && (!state.roleKnown || state.role !== 'admin')", body)
        self.assertIn("action !== 'delete' && !p0Can('operator')", body)

    def test_calendar_action_note_depends_on_kind(self):
        start = self.script.index('function p0CalendarAction(action, id, button)')
        end = self.script.index('function p0FillTimelineRaceFilter()', start)
        body = self.script[start:end]
        self.assertIn('p0CalendarEventKind(item)', body)
        self.assertIn('Событие отмечено запущенным.', body)
        self.assertIn('Команда старта поставлена в очередь.', body)
        self.assertIn('p0Confirm', body)


class CalendarStyleTests(unittest.TestCase):
    def test_calendar_and_scenario_styles(self):
        css = read(P0_CSS)
        for fragment in (
                '.race-presets-card', '.race-preset-header',
                '.race-preset-subtitle', '.race-preset-save',
                '.race-preset-cards', '.race-preset-card',
                '.race-preset-card-title', '.race-preset-meta',
                '.race-preset-chips', '.race-preset-chip',
                '.race-preset-actions', '.race-preset-empty',
                '.p0-calendar-hero', '.p0-calendar-layout',
                '.p0-calendar-form-card', '.p0-calendar-list-card',
                '.p0-calendar-form', '.p0-calendar-race-fields',
                '.p0-calendar-race-fields[hidden]',
                '.p0-calendar-section-title', '.p0-calendar-cards',
                '.p0-calendar-card', '.p0-calendar-date',
                '.p0-calendar-time', '.p0-calendar-kind-badge',
                '.p0-calendar-desc', '.p0-calendar-meta',
                '.p0-calendar-actions', '.p0-calendar-empty',
                '.p0-calendar-time-row', '.p0-calendar-end-time',
                '.p0-calendar-status[data-status="pending"]',
                '.p0-calendar-status[data-status="ended"]',
                '.p0-calendar-card[data-status="ended"]',
                'grid-template-columns: minmax(300px, 380px) minmax(0, 1fr)',
                'var(--rc-surface-inset)', 'var(--rc-ok-soft)'):
            self.assertIn(fragment, css)
        for width in ('max-width: 1000px', 'max-width: 640px'):
            self.assertIn(width, css)

    def test_calendar_time_fields_stack_and_mobile_scenario_save_does_not_stretch(self):
        css = read(P0_CSS)
        time_row = css[css.index('.p0-calendar-time-row {'):css.index('.p0-calendar-race-fields')]
        self.assertIn('grid-template-columns: minmax(0, 1fr);', time_row)
        self.assertNotIn('minmax(0, 1fr) minmax(0, 1fr)', time_row)
        mobile = css[css.index('@media (max-width: 640px)'):]
        self.assertIn('.race-preset-name-field { flex: 0 0 auto; width: 100%; max-width: none; }', mobile)


class CalendarI18nTests(unittest.TestCase):
    def _load(self, name):
        return json.loads(read(os.path.join(I18N_DIR, name)))

    def test_nav_calendar_key(self):
        en = self._load('en.json')
        ru = self._load('ru.json')
        self.assertEqual('Calendar', en['nav.calendar'])
        self.assertEqual('Календарь', ru['nav.calendar'])

    def test_new_strings_have_en_and_ru_entries(self):
        en = self._load('en.json')
        ru = self._load('ru.json')
        keys = (
            'Конфиги заезда', 'Название конфига', 'Сохранить текущий конфиг',
            'Конфиг заезда', 'Выберите конфиг', 'Выберите конфиг заезда',
            'Календарь событий', 'Новое событие', 'Тип события',
            'Свободная езда', 'Своё событие', 'Добавить событие',
            'Ближайшие', 'Прошедшие', 'Запланировано', 'Запущено',
            'Отменено', 'Пропущено', 'Ошибка', 'Начать',
            'Пул не сохранён', 'Моды: {mods} · Стоковые: {vanilla}',
            'Формат: {v}', 'Ремонт: {v}', 'Ресеты: {v}',
            'Чекпоинты: {v}', 'Срезы: {v}', 'Ctrl-драг: {v}',
            'Столкновения: {v}', 'Конфиг: {v}', 'Конфиг удалён',
            'Мощность: {v}', 'Бомж-фильтр: {v}',
            'Пока ничего не запланировано. Создайте заезд, свободную езду или своё событие.',
            'Окончание (необязательно)', 'Необязательно',
            'Когда событие автоматически завершится',
            'Окончание должно быть позже начала',
            'Завершено', 'Завершить', 'Завершить событие?',
            'Событие «{name}» будет отмечено завершённым.',
            'Запустить ещё заезд', 'Событие завершено.',
            'До: {v}', 'до {v}', 'завершить',
        )
        for key in keys:
            with self.subTest(key=key):
                self.assertIn(key, en)
                self.assertIsInstance(en[key], str)
                self.assertTrue(en[key].strip())
                self.assertNotEqual(en[key], key)
                self.assertIn(key, ru)
                self.assertEqual(key, ru[key])

    def test_dicts_stay_in_sync(self):
        en = self._load('en.json')
        ru = self._load('ru.json')
        self.assertEqual(set(en), set(ru))

    def test_static_calendar_strings_are_translated(self):
        en = self._load('en.json')
        html = read(INDEX_HTML)
        calendar_start = html.index('<section id="pane-calendar"')
        calendar_end = html.index('</section>', calendar_start)
        pane = html[calendar_start:calendar_end]
        for text in re.findall(r'>([^<>{}]+)<', pane):
            value = text.strip()
            if not value or not re.search(r'[А-Яа-яЁё]', value):
                continue
            if value in ('Календарь событий', 'Новое событие', 'Тип события',
                         'Заезд', 'Свободная езда', 'Своё событие', 'Название',
                         'Дата и время', 'Конфиг заезда', 'Формат', 'Дерби',
                         'Спринт', 'Драг', 'Ралли', 'Хит + финал',
                         'Формат и правила берутся из выбранного конфига. '
                         'Конфиг обязателен для заезда.',
                         'Описание', 'Анонс, минут', 'Добавить событие',
                         'События', 'Обновить',
                         'Пока ничего не запланировано. Создайте заезд, свободную '
                         'езду или своё событие.'):
                self.assertIn(value, en)
        for attr in re.findall(r'placeholder="([^"]+)"', pane):
            self.assertIn(attr, en)


if __name__ == '__main__':
    unittest.main()
