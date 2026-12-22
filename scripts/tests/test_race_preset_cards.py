"""Race preset cards and the language selector moved into the System tab."""

import json
import os
import re
import unittest

from scripts.dashboard_assets import inline_script as _asset_inline_script

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
INDEX_HTML = os.path.join(ROOT, 'dashboard', 'templates', 'index.html')
P0_CSS = os.path.join(ROOT, 'dashboard', 'static', 'css', 'p0.css')
I18N_DIR = os.path.join(ROOT, 'dashboard', 'static', 'i18n')

PRESET_IDS = (
    'standard', 'friendly', 'hardcore', 'rally', 'drag', 'heat_final',
    'abilities', 'custom',
)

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

EXPECTED_PRESETS = {
    'standard': {
        'race_format': 'sprint', 'random_start': True, 'bomzh_filter': True,
        'balance_enabled': True, 'checkpoints_enabled': False,
        'ready_check_enabled': False, 'dnf_broken': True,
        'free_mech_repair': True, 'auto_dnf_delay': '10',
        'powerup_mode': 'arcade', 'sabotage_target': 'top_self',
        'repair_mode': 'disq', 'reset_limit': 2, 'collision_mode': 'off',
        'collision_both': True, 'cut_mode': 'penalty', 'cut_penalty_sec': 10,
        'cut_limit': 3, 'drag_mode': 'penalty', 'drag_penalty_sec': 20,
        'drag_limit': 3, 'ring_laps': 3, 'countdown_sec': 10, 'finish_timeout_sec': 45,
        'finish_radius': 15,
    },
    'friendly': {
        'race_format': 'sprint', 'random_start': True, 'bomzh_filter': True,
        'balance_enabled': True, 'checkpoints_enabled': False,
        'ready_check_enabled': True, 'dnf_broken': False,
        'free_mech_repair': True, 'auto_dnf_delay': '10',
        'powerup_mode': 'arcade', 'sabotage_target': 'top_self',
        'repair_mode': 'allow', 'reset_limit': 5, 'collision_mode': 'off',
        'collision_both': True, 'cut_mode': 'penalty', 'cut_penalty_sec': 5,
        'cut_limit': 0, 'drag_mode': 'penalty', 'drag_penalty_sec': 10,
        'drag_limit': 0, 'ring_laps': 3, 'countdown_sec': 10, 'finish_timeout_sec': 60,
        'finish_radius': 15,
    },
    'hardcore': {
        'race_format': 'sprint', 'random_start': True, 'bomzh_filter': True,
        'balance_enabled': False, 'checkpoints_enabled': True,
        'ready_check_enabled': True, 'dnf_broken': True,
        'free_mech_repair': True, 'auto_dnf_delay': '10',
        'powerup_mode': 'off', 'sabotage_target': 'top_self',
        'repair_mode': 'disq', 'reset_limit': 1, 'collision_mode': 'penalty',
        'collision_both': True, 'cut_mode': 'penalty', 'cut_penalty_sec': 15,
        'cut_limit': 2, 'drag_mode': 'penalty', 'drag_penalty_sec': 20,
        'drag_limit': 2, 'ring_laps': 3, 'countdown_sec': 5, 'finish_timeout_sec': 45,
        'finish_radius': 15,
    },
    'rally': {
        'race_format': 'rally', 'random_start': True, 'bomzh_filter': True,
        'balance_enabled': True, 'checkpoints_enabled': True,
        'ready_check_enabled': True, 'dnf_broken': True,
        'free_mech_repair': True, 'auto_dnf_delay': '10',
        'powerup_mode': 'arcade', 'sabotage_target': 'top_self',
        'repair_mode': 'checkpoint', 'reset_limit': 2, 'collision_mode': 'off',
        'collision_both': True, 'cut_mode': 'penalty', 'cut_penalty_sec': 10,
        'cut_limit': 3, 'drag_mode': 'penalty', 'drag_penalty_sec': 20,
        'drag_limit': 3, 'ring_laps': 3, 'countdown_sec': 10, 'finish_timeout_sec': 60,
        'finish_radius': 15,
    },
    'drag': {
        'race_format': 'drag', 'random_start': True, 'bomzh_filter': True,
        'balance_enabled': False, 'checkpoints_enabled': False,
        'ready_check_enabled': True, 'dnf_broken': True,
        'free_mech_repair': True, 'auto_dnf_delay': '10',
        'powerup_mode': 'off', 'sabotage_target': 'top_self',
        'repair_mode': 'disq', 'reset_limit': 1, 'collision_mode': 'off',
        'collision_both': True, 'cut_mode': 'penalty', 'cut_penalty_sec': 10,
        'cut_limit': 3, 'drag_mode': 'penalty', 'drag_penalty_sec': 20,
        'drag_limit': 3, 'ring_laps': 3, 'countdown_sec': 10, 'finish_timeout_sec': 60,
        'finish_radius': 15,
    },
    'heat_final': {
        'race_format': 'heat_final', 'random_start': True,
        'bomzh_filter': True, 'balance_enabled': True,
        'checkpoints_enabled': True, 'ready_check_enabled': True,
        'dnf_broken': True, 'free_mech_repair': True, 'auto_dnf_delay': '10',
        'powerup_mode': 'arcade',
        'sabotage_target': 'top_self', 'repair_mode': 'penalty',
        'reset_limit': 2, 'collision_mode': 'off', 'collision_both': True,
        'cut_mode': 'penalty', 'cut_penalty_sec': 10, 'cut_limit': 3,
        'drag_mode': 'penalty', 'drag_penalty_sec': 20, 'drag_limit': 3, 'ring_laps': 3,
        'countdown_sec': 10, 'finish_timeout_sec': 60, 'finish_radius': 15,
    },
    'abilities': {
        'race_format': 'sprint', 'random_start': True, 'bomzh_filter': True,
        'balance_enabled': True, 'checkpoints_enabled': False,
        'ready_check_enabled': False, 'dnf_broken': True,
        'free_mech_repair': True, 'auto_dnf_delay': '10',
        'powerup_mode': 'abilities', 'sabotage_target': 'top_self',
        'repair_mode': 'disq', 'reset_limit': 2, 'collision_mode': 'off',
        'collision_both': True, 'cut_mode': 'penalty', 'cut_penalty_sec': 10,
        'cut_limit': 3, 'drag_mode': 'penalty', 'drag_penalty_sec': 20,
        'drag_limit': 3, 'ring_laps': 3, 'countdown_sec': 10, 'finish_timeout_sec': 45,
        'finish_radius': 15,
    },
}

NEW_I18N_KEYS = (
    'Интерфейс',
    'Язык интерфейса',
    'Готовые конфиги заезда',
    'Сейчас: Стандартный',
    'Стандартный',
    'Обычный спринт: сферы-аркада, 2 ресета, ремонт запрещён, '
    'срезы +10 сек и Ctrl-драг +20 сек с DQ на 3-м нарушении.',
    'Дружеский',
    'Спокойный заезд без жёстких наказаний: ремонт разрешён, 5 ресетов, '
    'столкновения выкл, срезы +5 сек без DQ, Ctrl-драг +10 сек без DQ, '
    'поломки не выбивают.',
    'Хардкор',
    'Строгий заезд по чекпоинтам: без сфер, ремонт запрещён, 1 ресет, '
    'столкновения +10 сек, срезы +15 сек с DQ на 2-м, Ctrl-драг +20 сек '
    'с DQ на 2-м, отсчёт 5 сек, готовность перед стартом, поломки выбивают.',
    'Раллийный заезд по чекпоинтам: ремонт возвращает на последний '
    'чекпоинт, 2 ресета, столкновения выкл, срезы +10 сек, '
    'Ctrl-драг +20 сек.',
    'Драг на 1/4 мили: без сфер и бустов, без чекпоинтов, ремонт запрещён, '
    '1 ресет, столкновения выкл, срезы +10 сек и Ctrl-драг +20 сек с DQ на 3-м.',
    'Хит + финал',
    'Отборочный заезд и финал для лучших: чекпоинты, ремонт +15 сек, '
    '2 ресета, столкновения выкл, срезы +10 сек, Ctrl-драг +20 сек, '
    'готовность перед стартом.',
    'Способности',
    'Классовые способности в HUD без сфер: обычный спринт, 2 ресета, '
    'ремонт запрещён, срезы +10 сек и Ctrl-драг +20 сек с DQ на 3-м '
    'нарушении.',
    'Кастомные правила',
    'Свои параметры: формат, чекпоинты, ремонт, ресеты, срезы, Ctrl-драг, '
    'столкновения, сферы, отсчёт, финиш, готовность, зимние шины и пул машин.',
    'Тонкая настройка правил',
    'Изменение любого параметра переключает карточку на '
    '«Кастомные правила».',
)


def read_index():
    with open(INDEX_HTML, encoding='utf-8') as handle:
        return handle.read()


def inline_script(html):
    return _asset_inline_script(html)


def parse_preset_fields(script, preset_id):
    match = re.search(
        r"id:\s*'%s'[\s\S]*?fields:\s*\{([^}]*)\}" % re.escape(preset_id),
        script)
    if not match:
        return None
    fields = {}
    for part in match.group(1).split(','):
        part = part.strip()
        if not part:
            continue
        key, raw = part.split(':', 1)
        key = key.strip().strip("'\"")
        raw = raw.strip()
        if raw == 'true':
            value = True
        elif raw == 'false':
            value = False
        elif re.fullmatch(r'-?\d+', raw):
            value = int(raw)
        else:
            value = raw.strip("'\"")
        fields[key] = value
    return fields


class RacePresetCardsMarkupTests(unittest.TestCase):
    def setUp(self):
        self.html = read_index()

    def test_preset_cards_and_custom_rules_container(self):
        for fragment in (
                'ev-preset-panel', 'ev-preset-head', 'ev-preset-status',
                'ev-preset-dot', 'ev-preset-cards', 'ev-preset-check',
                'id="ev-preset-current"', 'id="ev-custom-rules"',
                'class="ev-custom-rules"', 'hidden',
                'Тонкая настройка правил'):
            self.assertIn(fragment, self.html)
        for preset_id in PRESET_IDS:
            self.assertEqual(
                1, self.html.count('data-preset="%s"' % preset_id),
                preset_id)
        self.assertRegex(
            self.html,
            r'<div id="ev-custom-rules"[^>]*\bhidden\b')

    def test_custom_rules_contain_all_rule_details(self):
        custom_start = self.html.index('id="ev-custom-rules"')
        participants = self.html.index('id="ev-participants-box"')
        rules_start = self.html.index('<div class="ev-rules">')
        self.assertLess(custom_start, rules_start)
        self.assertLess(rules_start, participants)
        self.assertEqual(4, self.html.count('<details class="ev-rule">'))
        for match in re.finditer(r'<details class="ev-rule">', self.html):
            self.assertGreater(match.start(), custom_start)
            self.assertLess(match.start(), participants)

    def test_rule_control_ids_preserved(self):
        for element_id in RULE_IDS:
            self.assertIn('id="%s"' % element_id, self.html)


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

    def test_preset_definitions_and_functions_exist(self):
        for marker in (
                'EV_RACE_PRESETS', 'EV_RACE_PRESET_CONTROLS',
                'readRacePresetControlState', 'racePresetMatchesControlState',
                'findMatchingRacePreset', 'applyActiveRacePresetCard',
                'syncRacePresetCardFromControls', 'selectRacePreset'):
            self.assertIn(marker, self.script)
        for preset_id in PRESET_IDS:
            self.assertIn("id: '%s'" % preset_id, self.script)
        self.assertIn(
            "{ id: 'custom', title: 'Кастомные правила' }", self.script)
        self.assertGreaterEqual(
            self.script.count('syncRacePresetCardFromControls();'), 2)

    def test_each_ready_preset_has_exact_fields(self):
        for preset_id, expected in EXPECTED_PRESETS.items():
            with self.subTest(preset=preset_id):
                self.assertEqual(
                    expected, parse_preset_fields(self.script, preset_id))

    def test_abilities_preset_is_standard_with_abilities_powerup_mode(self):
        abilities = parse_preset_fields(self.script, 'abilities')
        standard = parse_preset_fields(self.script, 'standard')
        self.assertEqual('abilities', abilities['powerup_mode'])
        self.assertTrue(abilities['free_mech_repair'])
        self.assertEqual('10', abilities['auto_dnf_delay'])
        differing = {
            key for key in abilities
            if abilities.get(key) != standard.get(key)
        }
        self.assertEqual({'powerup_mode'}, differing)
        self.assertIn("title: 'Способности'", self.script)
        self.assertIn(
            "powerup_mode: { id: 'ev-powerup-mode', type: 'value' }",
            self.script)
        self.assertIn('<option value="abilities">', self.html)

    def test_abilities_card_applies_preset(self):
        self.assertIn(
            'data-preset="abilities" aria-pressed="false" '
            "onclick=\"selectRacePreset('abilities')\"", self.html)

    def test_standard_matches_app_defaults(self):
        standard = parse_preset_fields(self.script, 'standard')
        self.assertEqual('disq', standard['repair_mode'])
        self.assertEqual(2, standard['reset_limit'])
        self.assertEqual('arcade', standard['powerup_mode'])
        self.assertEqual(10, standard['cut_penalty_sec'])
        self.assertEqual(3, standard['cut_limit'])
        self.assertEqual(20, standard['drag_penalty_sec'])
        self.assertEqual(3, standard['drag_limit'])
        self.assertFalse(standard['ready_check_enabled'])
        self.assertFalse(standard['checkpoints_enabled'])
        self.assertEqual('off', standard['collision_mode'])
        self.assertTrue(standard['free_mech_repair'])
        self.assertEqual('10', standard['auto_dnf_delay'])

    def test_initial_controls_match_standard_preset(self):
        self.assertIn(
            '<input type="checkbox" id="ev-ready-check" class="custom-check" '
            'onchange="saveEventsPool(true)">', self.html)
        self.assertIn('<option value="top_self" selected>', self.html)
        self.assertNotIn(
            '<input type="checkbox" id="ev-ready-check" '
            'class="custom-check" checked', self.html)


class RacePresetStylesTests(unittest.TestCase):
    def test_preset_card_styles(self):
        with open(P0_CSS, encoding='utf-8') as handle:
            css = handle.read()
        for fragment in (
                '.ev-preset-panel', '.ev-preset-head', '.ev-preset-status',
                '.ev-preset-dot', '.ev-preset-cards', '.ev-preset-card',
                '.ev-preset-title', '.ev-preset-desc', '.ev-preset-check',
                '.ev-preset-card.is-active', '.ev-preset-card:focus-visible',
                '.ev-custom-rules', '.ev-custom-rules[hidden]',
                'grid-template-columns', 'var(--rc-ok)', 'opacity: 0'):
            self.assertIn(fragment, css)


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

    def test_abilities_preset_strings_cover_all_locales(self):
        for name in ('en.json', 'ru.json', 'de.json', 'es.json', 'fr.json',
                     'pl.json', 'pt-br.json'):
            data = self._load(name)
            for key in ('Способности',
                        'Классовые способности в HUD без сфер: обычный '
                        'спринт, 2 ресета, ремонт запрещён, срезы +10 сек '
                        'и Ctrl-драг +20 сек с DQ на 3-м нарушении.'):
                with self.subTest(locale=name, key=key):
                    self.assertIn(key, data)
                    self.assertTrue(data[key].strip())

    def test_static_html_preset_strings_have_en_translations(self):
        en = self._load('en.json')
        html = read_index()
        for match in re.finditer(
                r'<span class="ev-preset-title">([^<]+)</span>', html):
            title = match.group(1).strip()
            self.assertIn(title, en)
        for match in re.finditer(
                r'<span class="ev-preset-desc">([^<]+)</span>', html):
            desc = match.group(1).strip()
            self.assertIn(desc, en)


if __name__ == '__main__':
    unittest.main()
