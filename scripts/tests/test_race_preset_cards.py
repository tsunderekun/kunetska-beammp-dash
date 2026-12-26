"""Unified race config UI, rule editor and interface language selector."""

import json
import os
import re
import unittest

from scripts.dashboard_assets import inline_script as _asset_inline_script

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
INDEX_HTML = os.path.join(ROOT, 'dashboard', 'templates', 'index.html')
P0_CSS = os.path.join(ROOT, 'dashboard', 'static', 'css', 'p0.css')
P0_JS = os.path.join(ROOT, 'dashboard', 'static', 'js', 'p0.js')
APP_EVENTS_JS = os.path.join(ROOT, 'dashboard', 'static', 'js', 'app-events.js')
I18N_DIR = os.path.join(ROOT, 'dashboard', 'static', 'i18n')

RULE_IDS = (
    'ev-race-format', 'ev-bomzh-filter', 'ev-balance',
    'ev-checkpoints', 'ev-winter-tires-mode', 'ev-winter-maps',
    'ev-reset-limit', 'ev-repair-mode', 'ev-dnf-broken',
    'ev-free-mech-repair', 'ev-auto-dnf-delay', 'ev-ready-check',
    'ev-collision-mode', 'ev-collision-both', 'ev-cut-mode', 'ev-cut-penalty',
    'ev-cut-limit', 'ev-drag-mode', 'ev-drag-penalty', 'ev-drag-limit', 'ev-ring-laps',
    'ev-finish-timeout', 'ev-countdown-sec', 'ev-finish-radius',
    'ev-powerup-mode', 'ev-sabotage-target', 'ev-race-format-note',
    'ev-checkpoints-note', 'ev-winter-maps-field', 'ev-winter-tires-note',
    'ev-language', 'ev-min-power', 'ev-max-power',
)

NEW_I18N_KEYS = (
    'Конфиги заезда',
    'Встроенные и свои конфиги: правила заезда и характеристики пула. '
    'Примените конфиг или выберите его в календаре.',
    'Название конфига',
    'Сохранить текущий конфиг',
    'Конфигов пока нет. Выберите машины и правила, затем нажмите '
    '„Сохранить текущий конфиг“.',
    'Текущие правила заезда. Кнопка «Сохранить текущий конфиг» сохранит их '
    'вместе с характеристиками пула.',
    'Конфиг заезда',
    'Выберите конфиг',
    'Выберите конфиг заезда',
    'Формат и правила берутся из выбранного конфига. Конфиг обязателен для заезда.',
    'Формат берётся из выбранного конфига',
    'Встроенный',
    'Мой',
    'Обновил: {name}',
    'Мощность: {v}',
    'Бомж-фильтр: {v}',
    '{min}–{max} л.с.',
    'от {min} л.с.',
    'до {max} л.с.',
    'Сохранить копию',
    'Создать свою копию конфига',
    'Перезаписать',
    'Перезаписать конфиг?',
    'Перезаписать конфиг текущими настройками из формы',
    'Конфиг «{name}» будет перезаписан текущими настройками из формы.',
    'Конфиг «{name}» обновлён',
    'Удалить конфиг?',
    'Конфиг «{name}» будет удалён.',
    'Конфиг удалён',
    'Конфиг: {v}',
    'Конфиг «{name}» применён',
    'Конфиг применён',
    'Конфиг «{name}» сохранён',
    'Укажите название конфига',
    'Копия конфига «{name}» создана',
    'Встроенный конфиг нельзя удалить',
    'Удаление доступно владельцу или admin',
    'Встроенный конфиг нельзя изменить',
    '{name} (копия)',
)


def read_index():
    with open(INDEX_HTML, encoding='utf-8') as handle:
        return handle.read()


def read(path):
    with open(path, encoding='utf-8') as handle:
        return handle.read()


def inline_script(html):
    return _asset_inline_script(html)


class RaceConfigMarkupTests(unittest.TestCase):
    def setUp(self):
        self.html = read_index()

    def test_unified_configs_block_and_name_form(self):
        events_start = self.html.index('<section id="pane-events"')
        next_section = self.html.index('<section', events_start + len('<section'))
        pane = self.html[events_start:next_section]
        for fragment in (
                'id="race-preset-panel"', 'class="card race-presets-card"',
                'race-preset-heading', 'Конфиги заезда',
                'Встроенные и свои конфиги: правила заезда и характеристики пула.',
                'id="race-preset-name-input"', 'id="race-preset-save"',
                'Сохранить текущий конфиг', 'id="race-preset-cards"',
                'id="race-presets-note"', 'data-p0-min-role="operator"'):
            self.assertIn(fragment, pane)

    def test_old_ready_preset_cards_are_gone(self):
        for marker in (
                'ev-preset-panel', 'ev-preset-head', 'ev-preset-status',
                'ev-preset-card', 'ev-preset-cards', 'data-preset=',
                'selectRacePreset', 'ev-preset-current', 'ev-preset-desc',
                'Готовые конфиги заезда', 'Сейчас: Стандартный',
                'Мои сценарии', 'Кастомные правила'):
            self.assertNotIn(marker, self.html, marker)

    def test_rule_editor_is_visible_and_contains_all_rule_details(self):
        self.assertEqual(1, self.html.count('id="ev-custom-rules"'))
        self.assertRegex(
            self.html,
            r'<div id="ev-custom-rules" class="ev-custom-rules">')
        custom_start = self.html.index('id="ev-custom-rules"')
        participants = self.html.index('id="ev-participants-box"')
        rules_start = self.html.index('<div class="ev-rules">')
        self.assertLess(custom_start, rules_start)
        self.assertLess(rules_start, participants)
        self.assertEqual(4, self.html.count('<details class="ev-rule">'))
        for match in re.finditer(r'<details class="ev-rule">', self.html):
            self.assertGreater(match.start(), custom_start)
            self.assertLess(match.start(), participants)
        self.assertIn('Тонкая настройка правил', self.html)

    def test_rule_control_ids_preserved(self):
        for element_id in RULE_IDS:
            self.assertIn('id="%s"' % element_id, self.html)

    def test_global_settings_live_in_race_settings_tab(self):
        events_start = self.html.index('<section id="pane-events"')
        events_end = self.html.index('</section>', events_start)
        settings_start = self.html.index('<section id="pane-race-settings"')
        settings_end = self.html.index('</section>', settings_start)
        events_pane = self.html[events_start:events_end]
        settings_pane = self.html[settings_start:settings_end]
        for moved_id in (
                'ev-countdown-sec', 'ev-ready-check', 'ev-language',
                'ev-winter-tires-mode', 'ev-winter-maps', 'ev-winter-maps-field',
                'ev-winter-tires-note', 'ev-tracks-card', 'ev-tracks-mode',
                'ev-tracks-max'):
            with self.subTest(id=moved_id):
                self.assertIn('id="%s"' % moved_id, settings_pane)
                self.assertNotIn('id="%s"' % moved_id, events_pane)
        self.assertIn('id="ev-custom-rules"', events_pane)
        self.assertIn('id="ev-race-format"', events_pane)
        self.assertIn('id="ev-finish-timeout"', events_pane)
        self.assertIn('id="ev-finish-radius"', events_pane)
        self.assertNotIn('Финиш и отсчёт', self.html)
        self.assertNotIn('Ресеты, ремонт, столкновения и готовность', self.html)
        nav = self.html[self.html.index('<nav class="sidebar-nav"'):self.html.index('</nav>', self.html.index('<nav class="sidebar-nav"'))]
        self.assertIn('id="nav-tab-race-settings"', nav)
        self.assertIn('data-i18n="nav.race-settings"', nav)
        self.assertLess(nav.index('id="nav-tab-events"'), nav.index('id="nav-tab-race-settings"'))
        self.assertLess(nav.index('id="nav-tab-race-settings"'), nav.index('id="nav-tab-calendar"'))


class InterfaceLanguageTests(unittest.TestCase):
    def setUp(self):
        self.html = read_index()

    def test_sidebar_has_no_language_switch(self):
        for marker in ('sidebar-lang', 'lang-switch', 'lang-btn', 'lang-note'):
            self.assertNotIn(marker, self.html)
        aside_start = self.html.index('<aside')
        aside_end = self.html.index('</aside>', aside_start)
        sidebar = self.html[aside_start:aside_end]
        self.assertNotIn('dashboard-language', sidebar)

    def test_language_select_is_inside_system_pane(self):
        self.assertEqual(1, self.html.count('id="dashboard-language"'))
        pane_start = self.html.index('<section id="pane-system"')
        pane_end = self.html.index('</section>', pane_start)
        lang_index = self.html.index('id="dashboard-language"')
        self.assertGreater(lang_index, pane_start)
        self.assertLess(lang_index, pane_end)
        pane = self.html[pane_start:pane_end]
        self.assertIn('id="p0-interface-card"', pane)
        self.assertIn('Интерфейс', pane)
        self.assertIn('Язык интерфейса', pane)
        self.assertIn('for="dashboard-language"', pane)
        for value, label in (
                ('en', 'EN'), ('ru', 'RU'), ('de', 'DE'), ('es', 'ES'),
                ('pt-br', 'PT-BR'), ('fr', 'FR'), ('pl', 'PL')):
            self.assertIn(
                '<option value="%s">%s</option>' % (value, label), pane)


class RacePresetScriptTests(unittest.TestCase):
    def setUp(self):
        self.html = read_index()
        self.script = inline_script(self.html)
        self.p0 = read(P0_JS)
        self.app_events = read(APP_EVENTS_JS)

    def test_dead_builtin_preset_logic_is_removed(self):
        for marker in (
                'EV_RACE_PRESETS', 'EV_RACE_PRESET_CONTROLS',
                'readRacePresetControlState', 'racePresetMatchesControlState',
                'findMatchingRacePreset', 'applyActiveRacePresetCard',
                'syncRacePresetCardFromControls', 'selectRacePreset'):
            self.assertNotIn(marker, self.script, marker)
            self.assertNotIn(marker, self.app_events, marker)

    def test_unified_preset_functions_exist(self):
        for marker in (
                'function p0RenderRacePresets()', 'function p0RenderRacePresetCard(',
                'function p0PresetIsBuiltin(', 'function p0PresetPoolSummary(',
                'function p0LoadRacePresets()', 'function p0SaveRacePreset(button)',
                'function p0CopyRacePresetById(', 'function p0OverwriteRacePresetById(',
                'function p0ApplyRacePresetById(', 'function p0DeleteRacePresetById(',
                'function p0RacePresetFormConfig()'):
            self.assertIn(marker, self.p0)
        for action in (
                'preset-apply', 'preset-apply-start', 'preset-copy',
                'preset-overwrite', 'preset-delete'):
            self.assertIn("action === '%s'" % action, self.p0)
        self.assertIn("data-p0-action=\"preset-copy\"", self.p0)
        self.assertIn("data-p0-action=\"preset-delete\"", self.p0)
        self.assertIn("encodeURIComponent(String(id))", self.p0)

    def test_form_config_includes_pool_characteristics_without_old_pool_lists(self):
        start = self.p0.index('function p0RacePresetFormConfig()')
        end = self.p0.index('function p0LoadModules()', start)
        body = self.p0[start:end]
        for marker in (
                "vehicle_classes: selected('.ev-class-chk:checked', 'data-class')",
                "transmissions: selected('.ev-trans-chk:checked', 'data-transmission')",
                "min_power_hp: Number(value('ev-min-power')) || 0",
                "max_power_hp: Number(value('ev-max-power')) || 0",
                "bomzh_filter: checked('ev-bomzh-filter')",
                'race_format:', 'checkpoints_enabled:',
                'repair_mode:', 'collision_mode:', 'collision_both:',
                'dnf_broken:', 'free_mech_repair:', 'auto_dnf_delay:',
                'balance_enabled:', 'powerup_mode:', 'cut_mode:',
                'cut_penalty_sec:', 'cut_limit:', 'drag_mode:',
                'drag_penalty_sec:', 'drag_limit:', 'ring_laps:',
                'reset_limit:', 'finish_timeout_sec:', 'finish_radius:',
                'random_start:', 'sabotage_target:'):
            self.assertIn(marker, body)
        self.assertNotIn('countdown_sec:', body)
        self.assertNotIn('ready_check_enabled:', body)
        self.assertNotIn('ev-ready-check', body)
        self.assertNotIn('ev-countdown-sec', body)
        self.assertNotIn('ev-language', body)
        self.assertNotIn('ev-winter', body)
        self.assertNotIn('ev-tracks', body)
        self.assertNotIn('enabled_mods', body)
        self.assertNotIn('enabled_vanilla', body)


class RacePresetStylesTests(unittest.TestCase):
    def test_unified_config_card_styles(self):
        css = read(P0_CSS)
        for fragment in (
                '.race-presets-card', '.race-preset-header',
                '.race-preset-subtitle', '.race-preset-save',
                '.race-preset-cards', '.race-preset-card',
                '.race-preset-card-head', '.race-preset-card-title',
                '.race-preset-badge', '.race-preset-badge[data-kind="builtin"]',
                '.race-preset-summary', '.race-preset-meta',
                '.race-preset-chips', '.race-preset-chip',
                '.race-preset-actions', '.race-preset-empty',
                '.ev-custom-rules', '.ev-custom-rules[hidden]',
                'var(--preset-active-accent)', 'var(--preset-active-bg)'):
            self.assertIn(fragment, css)
        self.assertNotIn('.ev-preset-card', css)
        self.assertNotIn('.ev-preset-panel', css)
        head = re.search(r'\.race-preset-card-head\s*\{([^}]*)\}', css)
        self.assertIsNotNone(head)
        # Source/applied tags sit right next to the config name, not at the far edge.
        self.assertIn('justify-content: flex-start', head.group(1))
        self.assertNotIn('justify-content: space-between', head.group(1))


class PresetI18nTests(unittest.TestCase):
    def _load(self, name):
        with open(os.path.join(I18N_DIR, name), encoding='utf-8') as handle:
            return json.load(handle)

    def test_en_and_ru_dictionaries_are_valid_and_cover_new_strings(self):
        en = self._load('en.json')
        ru = self._load('ru.json')
        for key in NEW_I18N_KEYS:
            with self.subTest(key=key):
                self.assertIn(key, en)
                self.assertIsInstance(en[key], str)
                self.assertTrue(en[key].strip())
                self.assertIn(key, ru)
                self.assertEqual(key, ru[key])

    def test_new_strings_cover_all_locales(self):
        for name in ('en.json', 'ru.json', 'de.json', 'es.json', 'fr.json',
                     'pl.json', 'pt-br.json'):
            data = self._load(name)
            for key in NEW_I18N_KEYS:
                with self.subTest(locale=name, key=key):
                    self.assertIn(key, data)
                    self.assertIsInstance(data[key], str)
                    self.assertTrue(data[key].strip())

    def test_static_config_heading_has_en_translation(self):
        en = self._load('en.json')
        html = read_index()
        for text in ('Конфиги заезда', 'Название конфига',
                     'Сохранить текущий конфиг'):
            self.assertIn(text, html)
            self.assertIn(text, en)


if __name__ == '__main__':
    unittest.main()
