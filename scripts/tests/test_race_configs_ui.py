"""Unified race configs UI: cards, copy/delete rules, calendar config_id."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from scripts.dashboard_assets import inline_script as _asset_inline_script

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
INDEX_HTML = os.path.join(ROOT, 'dashboard', 'templates', 'index.html')
P0_JS = os.path.join(ROOT, 'dashboard', 'static', 'js', 'p0.js')
APP_EVENTS_JS = os.path.join(ROOT, 'dashboard', 'static', 'js', 'app-events.js')
APP_CORE_JS = os.path.join(ROOT, 'dashboard', 'static', 'js', 'app-core.js')
P0_CSS = os.path.join(ROOT, 'dashboard', 'static', 'css', 'p0.css')
I18N_DIR = os.path.join(ROOT, 'dashboard', 'static', 'i18n')
LOCALES = ('en', 'ru', 'de', 'es', 'fr', 'pl', 'pt-br')

REQUIRED_CONFIG_KEYS = (
    'race_format', 'checkpoints_enabled', 'repair_mode',
    'collision_mode', 'collision_both', 'dnf_broken', 'free_mech_repair',
    'auto_dnf_delay', 'balance_enabled', 'powerup_mode', 'cut_mode',
    'cut_penalty_sec', 'cut_limit', 'drag_mode', 'drag_penalty_sec',
    'drag_limit', 'ring_laps', 'reset_limit', 'finish_timeout_sec',
    'finish_radius', 'random_start', 'bomzh_filter',
    'sabotage_target', 'vehicle_classes', 'transmissions', 'min_power_hp',
    'max_power_hp',
)

NEW_I18N_KEYS = (
    'Конфиги заезда',
    'Конфиг заезда',
    'Выберите конфиг',
    'Выберите конфиг заезда',
    'Название конфига',
    'Сохранить текущий конфиг',
    'Встроенный',
    'Мой',
    'Сохранить копию',
    'Перезаписать',
    'Перезаписать конфиг?',
    'Удалить конфиг?',
    'Конфиг удалён',
    'Конфиг: {v}',
    'Мощность: {v}',
    'Бомж-фильтр: {v}',
    '{min}–{max} л.с.',
    'от {min} л.с.',
    'до {max} л.с.',
    '{name} (копия)',
    'Копия конфига «{name}» создана',
    'Встроенный конфиг нельзя удалить',
    'Удаление доступно владельцу или admin',
    'Встроенный конфиг нельзя изменить',
    'Формат берётся из выбранного конфига',
)


def read(path):
    with open(path, encoding='utf-8') as handle:
        return handle.read()


def function_block(script, name, next_name):
    start = script.index('function %s(' % name)
    end = script.index('function %s(' % next_name, start)
    return script[start:end]


class UnifiedRaceConfigTests(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX_HTML)
        self.script = read(P0_JS)
        self.inline = _asset_inline_script(self.html)
        self.app_events = read(APP_EVENTS_JS)

    def test_single_configs_block_without_old_cards(self):
        for marker in (
                'id="race-preset-panel"', 'Конфиги заезда',
                'id="race-preset-name-input"', 'id="race-preset-save"',
                'Сохранить текущий конфиг', 'id="race-preset-cards"',
                'id="race-presets-note"'):
            self.assertIn(marker, self.html)
        for marker in (
                'ev-preset-panel', 'ev-preset-card', 'data-preset=',
                'selectRacePreset', 'Мои сценарии',
                'Готовые конфиги заезда', 'Без пресета'):
            self.assertNotIn(marker, self.html)
        for marker in (
                'EV_RACE_PRESETS', 'EV_RACE_PRESET_CONTROLS',
                'selectRacePreset', 'applyActiveRacePresetCard',
                'syncRacePresetCardFromControls'):
            self.assertNotIn(marker, self.script)
            self.assertNotIn(marker, self.app_events)
            self.assertNotIn(marker, self.inline)

    def test_rule_editor_is_present_inside_collapsible_rules(self):
        self.assertIn('id="ev-custom-rules" class="ev-custom-rules">', self.html)
        self.assertNotIn('id="ev-custom-rules" class="ev-custom-rules" hidden', self.html)
        self.assertIn('Тонкая настройка правил', self.html)
        self.assertEqual(4, self.html.count('<details class="ev-rule">'))
        self.assertIn('<details class="card ev-rules-card ev-fold" id="ev-rules-card">', self.html)
        self.assertIn('id="ev-custom-rules"', self.html)

    def test_rules_duels_and_pool_are_collapsible_details(self):
        events = self.html[self.html.index('<section id="pane-events"'):]
        events = events[:events.index('</section>')]
        for marker in (
                '<details class="card ev-rules-card ev-fold" id="ev-rules-card">',
                '<summary class="ev-fold-head">',
                '<details class="card ev-fold" id="ev-duels-card">',
                '<details class="card ev-pool-fold ev-fold" id="ev-pool-card">',
                'id="ev-player-list"', 'id="ev-custom-rules"',
                'id="ev-participants-box"', 'id="ev-allow-empty"',
                'id="ev-save-pool-btn"', 'id="ev-mods-grid"',
                'id="ev-vanilla-grid"', 'Дуэли 1×1',
                'Пул машин для рулетки ('):
            with self.subTest(marker=marker):
                self.assertIn(marker, events)
        # Phase and compact configs stay above the collapsible blocks.
        positions = [events.index(marker) for marker in (
            'id="ev-phase-block"', 'id="ev-start-btn"', 'id="ev-stop-btn"',
            'id="race-preset-panel"', 'id="ev-rules-card"',
            'id="ev-duels-card"', 'id="ev-pool-card"')]
        self.assertEqual(sorted(positions), positions)
        # Details toggles instantly; only the chevron may transition and it
        # respects reduced motion.
        css = read(P0_CSS)
        fold = css[css.index('/* Collapsible Races sections'):css.index('/* Event settings and infrequent tools')]
        self.assertIn('.ev-fold.card { padding: 0; }', fold)
        self.assertIn('.ev-fold > .ev-fold-head {', fold)
        self.assertIn('min-height: 44px;', fold)
        self.assertIn('.ev-fold > .ev-fold-head::-webkit-details-marker { display: none; }', fold)
        self.assertIn('.ev-fold[open] > .ev-fold-head::before { transform: rotate(45deg); }', fold)
        self.assertNotRegex(fold, r'transition:\s*[^;]*(?:height|max-height)')
        self.assertIn('@media (prefers-reduced-motion: reduce)', fold)
        self.assertIn('.ev-fold > .ev-fold-head::before { transition: none; }', fold)

    def test_builtin_cards_are_read_only_and_support_copy(self):
        card = function_block(self.script, 'p0RenderRacePresetCard', 'p0RenderRacePresets')
        for marker in (
                "p0PresetIsBuiltin(preset)", "p0T('Встроенный')",
                "p0T('Мой')", "data-p0-action=\"preset-copy\"",
                "p0T('Сохранить копию')",
                "p0T('Применить')", "p0T('Запустить')",
                'canDelete = !builtin && preset.can_delete === true',
                "data-p0-action=\"preset-delete\"",
                "if (canDelete) {",
                "data-p0-action=\"preset-overwrite\"",
                'preset.can_edit'):
            self.assertIn(marker, card)
        self.assertIn("p0PresetPoolSummary(cfg)", card)
        self.assertNotIn('Встроенный конфиг нельзя удалить', card)
        for marker in (
                'class="btn btn-sm" data-p0-action="preset-apply"',
                'class="btn btn-sm\' + (applied ? \' btn-primary\' : \'\') + \'" data-p0-action="preset-apply-start"',
                'class="btn btn-sm btn-icon" data-p0-action="preset-copy"',
                'class="btn btn-sm btn-icon" data-p0-action="preset-overwrite"',
                'class="btn btn-sm btn-danger-ghost btn-icon" data-p0-action="preset-delete"',
                'class="btn-label">',
                'P0_ICON_CHECK', 'P0_ICON_PLAY', 'P0_ICON_COPY', 'P0_ICON_SAVE',
                'P0_ICON_TRASH'):
            self.assertIn(marker, card)
        # Primary actions stay labelled; secondary actions are compact icon
        # buttons that carry aria-label and title from the dictionary.
        self.assertIn("aria-label=\"' + p0Esc(p0T('Сохранить копию')) + '\"", card)
        self.assertIn("aria-label=\"' + p0Esc(p0T('Перезаписать')) + '\"", card)
        self.assertIn("aria-label=\"' + p0Esc(p0T('Удалить')) + '\"", card)
        self.assertIn("p0T('Сохранить копию')", card)
        self.assertIn("p0T('Перезаписать')", card)
        self.assertIn("p0T('Удалить')", card)
        self.assertEqual(3, card.count('btn-icon'))

    def test_copy_uses_prompt_default_and_posts_config(self):
        copy = function_block(self.script, 'p0CopyRacePresetById', 'p0OverwriteRacePresetById')
        for marker in (
                "p0PresetT('{name} (копия)'", 'p0Prompt({',
                "p0T('Название конфига')",
                "p0Api('/api/p0/presets', p0JsonBody({ name: name, config: config }))",
                'p0LoadRacePresets()', 'p0Fail('):
            self.assertIn(marker, copy)
        self.assertNotIn('window.prompt(', copy)
        self.assertNotIn('enabled_mods:', copy)
        self.assertNotIn('enabled_vanilla:', copy)

    def test_delete_requires_can_delete_and_rejects_builtin(self):
        delete = function_block(self.script, 'p0DeleteRacePresetById', 'p0CalendarKindValue')
        for marker in (
                "p0PresetIsBuiltin(preset)", "p0T('Встроенный конфиг нельзя удалить')",
                'preset.can_delete !== true',
                "p0T('Удаление доступно владельцу или admin')",
                "method: 'DELETE'", 'encodeURIComponent(String(id))', 'p0Confirm'):
            self.assertIn(marker, delete)
        self.assertNotIn("p0Can('admin')", delete)

    def test_overwrite_updates_own_config_from_form(self):
        overwrite = function_block(self.script, 'p0OverwriteRacePresetById', 'p0ApplyRacePresetById')
        for marker in (
                'p0PresetIsBuiltin(preset)', '!preset.can_edit',
                "name: preset.name, config: p0RacePresetFormConfig()",
                "p0T('Перезаписать конфиг?')", 'p0LoadRacePresets()'):
            self.assertIn(marker, overwrite)

    def test_apply_and_start_work_for_string_ids(self):
        apply = function_block(self.script, 'p0ApplyRacePresetById', 'p0DeleteRacePresetById')
        self.assertIn("encodeURIComponent(String(id))", apply)
        self.assertIn("(start ? '/start' : '/apply')", apply)
        self.assertIn('applyRacePresetFormConfig', apply)

    def test_form_config_has_rules_and_pool_characteristics_only(self):
        form = function_block(self.script, 'p0RacePresetFormConfig', 'p0LoadModules')
        for key in REQUIRED_CONFIG_KEYS:
            with self.subTest(key=key):
                self.assertIn(key + ':', form)
        self.assertNotIn('countdown_sec:', form)
        self.assertNotIn('ev-countdown-sec', form)
        self.assertNotIn('ready_check_enabled:', form)
        self.assertNotIn('ev-ready-check', form)
        self.assertNotIn('language:', form)
        self.assertNotIn('winter_tires_mode:', form)
        self.assertNotIn('tracks_mode:', form)
        self.assertNotIn('car_pick_mode:', form)
        self.assertNotIn('ev-car-pick-mode', form)
        self.assertIn("selected('.ev-class-chk:checked', 'data-class')", form)
        self.assertIn("selected('.ev-trans-chk:checked', 'data-transmission')", form)
        self.assertNotIn('enabled_mods', form)
        self.assertNotIn('enabled_vanilla', form)

    def test_apply_form_config_does_not_require_old_pool_lists(self):
        start = self.app_events.index('function applyRacePresetFormConfig(cfg)')
        end = self.app_events.index('window.applyRacePresetFormConfig', start)
        body = self.app_events[start:end]
        for marker in (
                'applyEventsPoolControls(cfg)',
                'renderPoolClassChips()', 'renderPoolTransmissionChips()',
                'applyPoolClassFilter()', "getElementById('ev-min-power')",
                "getElementById('ev-max-power')", 'updatePoolCounter()',
                'fetchEventsPool()'):
            self.assertIn(marker, body)
        self.assertNotIn('enabled_mods', body)
        self.assertNotIn('enabled_vanilla', body)
        self.assertIn("setChecked('ev-bomzh-filter', d.bomzh_filter !== false)", self.app_events)
        self.assertIn("setValue('ev-min-power', d.min_power_hp || 0)", self.app_events)
        self.assertIn("setValue('ev-max-power', d.max_power_hp || 0)", self.app_events)

    def test_calendar_requires_config_and_sends_config_id(self):
        create = function_block(self.script, 'p0CreateCalendarEvent', 'p0CalendarAction')
        self.assertIn("configId = kind === 'race' && preset && preset.value ? String(preset.value) : null", create)
        self.assertIn("config_id: kind === 'race' ? configId : null", create)
        self.assertIn("if (kind === 'race' && !configId)", create)
        self.assertIn("p0T('Выберите конфиг заезда')", create)
        self.assertNotIn('preset_id', create)
        self.assertNotIn('format:', create)
        self.assertNotIn('p0-calendar-format', create)
        calendar_html = self.html[self.html.index('<section id="pane-calendar"'):]
        calendar_html = calendar_html[:calendar_html.index('</section>')]
        self.assertIn('<option value="">Выберите конфиг</option>', calendar_html)
        self.assertNotIn('Без пресета', calendar_html)
        self.assertRegex(calendar_html, r'<select id="p0-calendar-preset"[^>]*\brequired\b')
        self.assertIn('id="p0-calendar-format" class="input-field" disabled', calendar_html)

    def test_calendar_preset_select_and_kind_toggle(self):
        render = function_block(self.script, 'p0RenderRacePresets', 'p0LoadRacePresets')
        self.assertIn("p0T('Выберите конфиг')", render)
        self.assertIn('state.racePresets.map', render)
        self.assertIn("$('p0-calendar-preset')", render)
        changed = function_block(self.script, 'p0CalendarPresetChanged', 'p0CalendarKindChanged')
        self.assertIn("state.racePresets.find(", changed)
        self.assertIn("preset.disabled = kind !== 'race'", changed)
        self.assertIn("preset.required = kind === 'race'", changed)
        self.assertIn('format.disabled = true', changed)
        self.assertIn("field.hidden = kind !== 'race'", changed)
        kind = function_block(self.script, 'p0CalendarKindChanged', 'p0CalendarEventKind')
        self.assertIn("raceFields.hidden = kind !== 'race'", kind)
        self.assertIn('p0CalendarPresetChanged()', kind)

    def test_calendar_card_shows_config_name_or_format(self):
        card = function_block(self.script, 'p0RenderCalendarCard', 'p0CalendarSortMs')
        for marker in (
                'item.config_name', 'item.config_id',
                "p0PresetT('Конфиг: {v}'", "p0T('Конфиг удалён')",
                "p0PresetT('Формат: {v}'"):
            self.assertIn(marker, card)
        self.assertNotIn('preset_id', card)

    def test_mobile_configs_grid_is_single_column(self):
        css = read(P0_CSS)
        phone = css[css.index('@media (max-width: 640px)'):]
        self.assertIn('.race-preset-cards { grid-template-columns: 1fr; }', phone)
        self.assertIn('.race-preset-badge[data-kind="builtin"]', css)
        self.assertIn('var(--preset-active-accent)', css)
        self.assertNotIn('.ev-preset-card', css)
        self.assertNotIn('.ev-preset-panel', css)


class CountdownGlobalSettingTests(unittest.TestCase):
    def setUp(self):
        self.script = read(APP_EVENTS_JS)

    def test_countdown_is_not_part_of_race_config_form(self):
        p0 = read(P0_JS)
        form = p0[p0.index('function p0RacePresetFormConfig()'):]
        form = form[:form.index('function p0LoadModules()')]
        self.assertNotIn('countdown_sec', form)
        self.assertIn('ev-countdown-sec', read(INDEX_HTML))

    def test_global_settings_tab_has_moved_fields(self):
        html = read(INDEX_HTML)
        self.assertEqual(1, html.count('id="nav-tab-race-settings"'))
        self.assertEqual(1, html.count('id="pane-race-settings"'))
        self.assertIn('data-i18n="nav.race-settings"', html)
        nav = html[html.index('<nav class="sidebar-nav"'):html.index('</nav>', html.index('<nav class="sidebar-nav"'))]
        self.assertLess(nav.index('id="nav-tab-events"'), nav.index('id="nav-tab-race-settings"'))
        self.assertLess(nav.index('id="nav-tab-race-settings"'), nav.index('id="nav-tab-calendar"'))
        events_start = html.index('<section id="pane-events"')
        events_end = html.index('</section>', events_start)
        settings_start = html.index('<section id="pane-race-settings"')
        settings_end = html.index('</section>', settings_start)
        events_pane = html[events_start:events_end]
        settings_pane = html[settings_start:settings_end]
        for moved_id in ('ev-countdown-sec', 'ev-ready-check', 'ev-language',
                         'ev-car-pick-mode',
                         'ev-winter-tires-mode', 'ev-winter-maps',
                         'ev-tracks-card', 'ev-tracks-mode', 'ev-tracks-max'):
            with self.subTest(id=moved_id):
                self.assertIn('id="%s"' % moved_id, settings_pane)
                self.assertNotIn('id="%s"' % moved_id, events_pane)
        for kept_id in ('ev-race-format', 'ev-finish-timeout', 'ev-finish-radius',
                        'ev-checkpoints', 'ev-repair-mode', 'ev-pool-count'):
            with self.subTest(kept=kept_id):
                self.assertIn('id="%s"' % kept_id, events_pane)
        self.assertRegex(
            settings_pane,
            r'<select id="ev-car-pick-mode"[^>]*onchange="saveEventsPool\(true\)"')
        self.assertIn('<option value="random">Случайно из пула</option>', settings_pane)
        self.assertIn('<option value="player">Выбор игроком</option>', settings_pane)
        self.assertIn('<option value="vote">Голосование</option>', settings_pane)
        self.assertIn('id="ev-settings-readonly-banner"', settings_pane)
        self.assertIn('id="ev-readonly-banner"', events_pane)
        self.assertIn("switchNavTab('race-settings')", events_pane)
        self.assertNotIn('Финиш и отсчёт', html)
        self.assertNotIn('Ресеты, ремонт, столкновения и готовность', html)
        self.assertIn('Ресеты, ремонт, столкновения и нарушения', html)

    def test_apply_pool_controls_keeps_countdown_global_and_draft_safe(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node is required')
        body = function_block(self.script, 'applyEventsPoolControls', 'applyRacePresetFormConfig')
        harness = '\n'.join((
            "var elements = { 'ev-countdown-sec': { value: '30' } };",
            'var evPoolData = {};',
            'var evSaveInFlight = 0;',
            'var evCountdownLastServer = null;',
            'var evCountdownDraftSent = null;',
            'var document = { getElementById: function (id) { return elements[id] || null; } };',
            'function updateRaceFormatNote() {}',
            'function onFairnessModeChange() {}',
            'function onWinterModeChange() {}',
            'function applyRepairModeDependentControls() {}',
            body,
            'function assertValue(expected, label) {',
            "  if (elements['ev-countdown-sec'].value !== expected) {",
            "    throw new Error(label + ': got ' + elements['ev-countdown-sec'].value);",
            '  }',
            '}',
            "applyEventsPoolControls({ countdown_sec: 30 });",
            "assertValue('30', 'initial');",
            "applyEventsPoolControls({ race_format: 'rally' });",
            "assertValue('30', 'config without countdown');",
            "elements['ev-countdown-sec'].value = '60';",
            'evSaveInFlight = 1;',
            "applyEventsPoolControls({ countdown_sec: 30 });",
            "assertValue('60', 'draft kept while another save is in flight');",
            "evCountdownDraftSent = '60';",
            "applyEventsPoolControls({ countdown_sec: 60 });",
            "assertValue('60', 'sent draft');",
            "if (evCountdownLastServer !== '60') throw new Error('server baseline not updated');",
            'evSaveInFlight = 0;',
            "elements['ev-countdown-sec'].value = '60';",
            "evCountdownDraftSent = '60';",
            "applyEventsPoolControls({ countdown_sec: 30 });",
            "assertValue('30', 'server clamp after sent save');",
        ))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'check.js')
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write(harness)
            result = subprocess.run([node, path], capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)

    def test_apply_pool_controls_keeps_ready_check_and_language_global(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node is required')
        body = function_block(self.script, 'applyEventsPoolControls', 'applyRacePresetFormConfig')
        harness = '\n'.join((
            "var elements = { 'ev-ready-check': { checked: true }, 'ev-language': { value: 'ru' } };",
            'var evPoolData = {};',
            'var evSaveInFlight = 0;',
            'var evCountdownLastServer = null;',
            'var evCountdownDraftSent = null;',
            'var document = { getElementById: function (id) { return elements[id] || null; } };',
            'function updateRaceFormatNote() {}',
            'function onFairnessModeChange() {}',
            'function onWinterModeChange() {}',
            'function applyRepairModeDependentControls() {}',
            body,
            'function assertState(checked, language, label) {',
            "  if (elements['ev-ready-check'].checked !== checked || elements['ev-language'].value !== language) {",
            "    throw new Error(label + ': got ' + elements['ev-ready-check'].checked + '/' + elements['ev-language'].value);",
            '  }',
            '}',
            "applyEventsPoolControls({ race_format: 'rally' });",
            "assertState(true, 'ru', 'config without globals');",
            "applyEventsPoolControls({ ready_check_enabled: false, language: 'en' });",
            "assertState(false, 'en', 'explicit globals');",
            "applyEventsPoolControls({ ready_check_enabled: true, language: 'ru' });",
            "assertState(true, 'ru', 'explicit globals again');",
        ))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'check.js')
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write(harness)
            result = subprocess.run([node, path], capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)

    def test_apply_pool_controls_keeps_car_pick_mode_global(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node is required')
        body = function_block(self.script, 'applyEventsPoolControls', 'applyRacePresetFormConfig')
        harness = '\n'.join((
            "var elements = { 'ev-car-pick-mode': { value: 'random' } };",
            'var evPoolData = {};',
            'var evSaveInFlight = 0;',
            'var evCountdownLastServer = null;',
            'var evCountdownDraftSent = null;',
            'var document = { getElementById: function (id) { return elements[id] || null; } };',
            'function updateRaceFormatNote() {}',
            'function onFairnessModeChange() {}',
            'function onWinterModeChange() {}',
            'function applyRepairModeDependentControls() {}',
            body,
            'function assertMode(expected, label) {',
            "  if (elements['ev-car-pick-mode'].value !== expected) {",
            "    throw new Error(label + ': got ' + elements['ev-car-pick-mode'].value);",
            '  }',
            '}',
            "applyEventsPoolControls({ race_format: 'rally' });",
            "assertMode('random', 'config without car pick mode');",
            "applyEventsPoolControls({ car_pick_mode: 'player' });",
            "assertMode('player', 'explicit player mode');",
            "applyEventsPoolControls({ car_pick_mode: 'vote' });",
            "assertMode('vote', 'explicit vote mode');",
            "applyEventsPoolControls({ car_pick_mode: 'bogus' });",
            "assertMode('random', 'unknown value falls back to random');",
            "applyEventsPoolControls({ car_pick_mode: 'vote' });",
            "applyEventsPoolControls({ race_format: 'sprint' });",
            "assertMode('vote', 'partial config keeps current mode');",
        ))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'check.js')
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write(harness)
            result = subprocess.run([node, path], capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)

    def test_save_pool_keeps_vote_car_pick_mode(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node is required')
        self.assertNotIn("carPickEl.value === 'player'", self.script)
        self.assertNotIn("d.car_pick_mode === 'player'", self.script)
        save = self.script[self.script.index('async function saveEventsPool('):]
        save = save[:save.index('async function ensureEventsPoolSaved(')]
        start = save.index("const carPickEl = document.getElementById('ev-car-pick-mode');")
        end = save.index("? carPickEl.value : 'random';", start) + len("? carPickEl.value : 'random';")
        snippet = save[start:end]
        harness = '\n'.join((
            'function pickMode(value, withElement) {',
            '  var element = withElement ? { value: value } : null;',
            "  var document = { getElementById: function (id) { return id === 'ev-car-pick-mode' ? element : null; } };",
            '  ' + snippet.replace('\n', '\n  '),
            '  return car_pick_mode;',
            '}',
            'var checks = [',
            "  ['vote', true, 'vote'],",
            "  ['player', true, 'player'],",
            "  ['random', true, 'random'],",
            "  ['bogus', true, 'random'],",
            "  ['', true, 'random'],",
            "  ['vote', false, 'random'],",
            '];',
            'checks.forEach(function (item) {',
            '  var got = pickMode(item[0], item[1]);',
            "  if (got !== item[2]) throw new Error(item[0] + ': expected ' + item[2] + ', got ' + got);",
            '});',
        ))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'check.js')
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write(harness)
            result = subprocess.run([node, path], capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)

    def test_status_poll_applies_external_config_once_per_change(self):
        start = self.script.index('async function fetchEventsStatus()')
        end = self.script.index('setInterval(', start)
        body = self.script[start:end]
        for marker in (
                'eventsConfigSignature(statusCfg)',
                'cfgSig !== eventsStatusConfigSig',
                'evSaveInFlight <= 0 && !evSaveQueued && !evFilterSaveTimer',
                'eventsStatusConfigSig = cfgSig;',
                'applyExternalEventsConfig(statusCfg);'):
            self.assertIn(marker, body)
        for marker in ('applyPoolClassFilter();', 'updatePoolCounter();'):
            self.assertIn(marker, self.script)
        helper = self.script[self.script.index('function applyExternalEventsConfig('):]
        helper = helper[:helper.index('function renderPoolDataWarnings(')]
        self.assertIn("active.closest('#pane-events')", helper)
        self.assertIn("active.closest('#pane-race-settings')", helper)
        self.assertIn('el.value = preserve.value;', helper)
        self.assertIn('el.checked = preserve.checked;', helper)
        self.assertNotIn('fetchEventsPool()', helper)
        sig = self.script[self.script.index('function eventsConfigSignature('):]
        sig = sig[:sig.index('function applyEventsPoolControls(')]
        self.assertIn('EVENTS_CONFIG_SIG_KEYS.map', sig)
        self.assertNotIn('_warnings', sig)
        save = self.script[self.script.index('async function saveEventsPool('):]
        save = save[:save.index('async function ensureEventsPoolSaved(')]
        self.assertIn('evCountdownDraftSent = String(countdownEl.value);', save)
        self.assertIn('eventsStatusConfigSig = eventsConfigSignature(d.config);', save)
        self.assertIn('ready_check_enabled', save)
        self.assertIn('ev-car-pick-mode', save)
        self.assertIn('car_pick_mode', save)
        self.assertIn("'car_pick_mode'", self.script)
        self.assertIn("if (!evSaveQueued) applyEventsPoolControls(d.config);", save)

    def test_race_settings_tab_script_and_role_lock(self):
        core = read(APP_CORE_JS)
        script = read(APP_EVENTS_JS)
        self.assertIn("if (tabId === 'race-settings') { fetchEventsPool(); fetchEventsStatus(); fetchEventsTracks(); }", core)
        self.assertIn("else if (activeTab === 'events' || activeTab === 'race-settings') { fetchEventsStatus(); fetchEventsTracks(true); }", core)
        self.assertIn("'race-settings': !features || features.events !== false", core)
        self.assertIn("(activeTab === 'events' || activeTab === 'race-settings')", core)
        lock = script[script.index('function applyEventsRoleLock()'):]
        lock = lock[:lock.index('function applyEventsControlState')]
        self.assertIn("['ev-readonly-banner', 'ev-settings-readonly-banner']", lock)
        for marker in (
                "'#pane-race-settings .ev-global-settings-card input'",
                "'#pane-race-settings .ev-global-settings-card select'",
                "'#pane-race-settings .ev-winter-settings-card textarea'",
                "'#pane-race-settings .ev-tracks-controls select'",
                "'#pane-race-settings .ev-tracks-card .ev-track-actions button'",
                "'#pane-race-settings .ev-tracks-purge button'"):
            self.assertIn(marker, lock)
        polls = script[script.index('setInterval(() => {', script.index('async function fetchEventsStatus')):]
        self.assertIn("const settingsPane = document.getElementById('pane-race-settings');", polls)
        self.assertIn("settingsPane.classList.contains('active')", polls)
        self.assertIn("(activeTab !== 'events' && activeTab !== 'race-settings')", polls)


class RaceConfigI18nTests(unittest.TestCase):
    def _load(self, name):
        return json.loads(read(os.path.join(I18N_DIR, name + '.json')))

    def test_all_locales_have_same_keys_and_cover_new_strings(self):
        dictionaries = {code: self._load(code) for code in LOCALES}
        en_keys = set(dictionaries['en'])
        for code in LOCALES:
            self.assertEqual(en_keys, set(dictionaries[code]), code)
        for key in NEW_I18N_KEYS:
            with self.subTest(key=key):
                self.assertIn(key, dictionaries['en'])
                self.assertIn(key, dictionaries['ru'])
                self.assertTrue(dictionaries['en'][key].strip())
                self.assertEqual(key, dictionaries['ru'][key])
                self.assertNotEqual(key, dictionaries['en'][key])
                for code in LOCALES:
                    self.assertTrue(dictionaries[code][key].strip(), (code, key))

    def test_car_pick_mode_i18n_keys_in_every_locale(self):
        dictionaries = {code: self._load(code) for code in LOCALES}
        expected_en = {
            'Выбор машины': 'Car choice',
            'Случайно из пула': 'Random from pool',
            'Выбор игроком': 'Player choice',
            'Голосование': 'Vote',
            'Активные фильтры классов, мощности, коробок и бомж-фильтр ограничивают '
            'список машин. Голосование: все участники видят один случайный список машин, '
            'побеждает большинство, и одна машина выдаётся всем. Конфиг случаен и виден в карточке.':
                'Active class, power, gearbox and banger filters limit the vehicle list. '
                'Voting: all participants see one random vehicle list, the majority wins, '
                'and one vehicle is given to everyone. The config is random and shown on the card.',
        }
        for key, english in expected_en.items():
            with self.subTest(key=key):
                self.assertEqual(english, dictionaries['en'][key])
                self.assertEqual(key, dictionaries['ru'][key])
                for code in LOCALES:
                    value = dictionaries[code].get(key)
                    self.assertTrue(isinstance(value, str) and value.strip(), (code, key))
                    if code not in ('en', 'ru'):
                        self.assertNotEqual(key, value, (code, key))
        expected_vote = {
            'en': 'Vote', 'ru': 'Голосование', 'de': 'Abstimmung',
            'es': 'Votación', 'fr': 'Vote', 'pl': 'Głosowanie',
            'pt-br': 'Votação',
        }
        for code, label in expected_vote.items():
            self.assertEqual(label, dictionaries[code]['Голосование'], code)
        html = read(INDEX_HTML)
        for key in expected_en:
            self.assertIn(key, html)
        self.assertIn('<option value="vote">Голосование</option>', html)

    def test_static_config_strings_are_in_en_dictionary(self):
        en = self._load('en')
        html = read(INDEX_HTML)
        for text in (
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
                'Формат и правила берутся из выбранного конфига. Конфиг обязателен для заезда.'):
            self.assertIn(text, html)
            self.assertIn(text, en)


if __name__ == '__main__':
    unittest.main()
