"""Regression tests for the P1 dashboard UI fixes."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from scripts.dashboard_assets import bundle_index, inline_script as _asset_inline_script

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
INDEX_HTML = os.path.join(ROOT, 'dashboard', 'templates', 'index.html')
P0_JS = os.path.join(ROOT, 'dashboard', 'static', 'js', 'p0.js')
I18N_DIR = os.path.join(ROOT, 'dashboard', 'static', 'i18n')


def read(path):
    with open(path, encoding='utf-8') as handle:
        return handle.read()


def inline_script(html):
    return _asset_inline_script(html)


class ReadyCheckDefaultTests(unittest.TestCase):
    def test_ready_check_reads_strict_boolean(self):
        script = inline_script(read(INDEX_HTML))
        self.assertIn("if ('ready_check_enabled' in d && d.ready_check_enabled !== undefined", script)
        self.assertIn("setChecked('ev-ready-check', !!d.ready_check_enabled);", script)
        self.assertNotIn("setChecked('ev-ready-check', d.ready_check_enabled !== false)", script)

    def test_missing_ready_check_is_not_reset_at_runtime(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node is required for the runtime check')
        script = inline_script(read(INDEX_HTML))
        start = script.index('function applyEventsPoolControls(d) {')
        end = script.index('    function applyRacePresetFormConfig(cfg) {', start)
        function_src = script[start:end]
        harness = '\n'.join((
            "var elements = { 'ev-ready-check': { checked: false } };",
            "var document = { getElementById: function (id) { return elements[id] || null; },",
            "  createElement: function () { return { options: [] }; } };",
            'function updateRaceFormatNote() {}',
            'function onFairnessModeChange() {}',
            'function onWinterModeChange() {}',
            'function applyRepairModeDependentControls() {}',
            'function syncRacePresetCardFromControls() {}',
            function_src,
            "function assertChecked(expected, label) {",
            "  if (elements['ev-ready-check'].checked !== expected) {",
            "    throw new Error(label + ': got ' + elements['ev-ready-check'].checked);",
            '  }',
            '}',
            "applyEventsPoolControls({}); assertChecked(false, 'missing keeps false');",
            "elements['ev-ready-check'].checked = true;",
            "applyEventsPoolControls({}); assertChecked(true, 'missing keeps true');",
            "applyEventsPoolControls({ ready_check_enabled: false }); assertChecked(false, 'false');",
            "applyEventsPoolControls({ ready_check_enabled: true }); assertChecked(true, 'true');",
        ))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'check.js')
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write(harness)
            result = subprocess.run([node, path], capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)


class I18nCoverageTests(unittest.TestCase):
    def _load(self, name):
        with open(os.path.join(I18N_DIR, name), encoding='utf-8') as handle:
            return json.load(handle)

    def test_all_p0_literal_keys_exist_in_en_and_ru(self):
        en = self._load('en.json')
        ru = self._load('ru.json')
        self.assertEqual(set(en), set(ru))
        sources = (
            ('p0.js', read(P0_JS)),
            ('index-app.js', inline_script(read(INDEX_HTML))),
        )
        for name, text in sources:
            for match in re.finditer(r"p0(?:Preset)?T\(\s*(['\"])((?:\\.|(?!\1).)*)\1", text):
                key = match.group(2)
                with self.subTest(path=name, key=key):
                    self.assertIn(key, en)
                    self.assertIn(key, ru)
                    self.assertTrue(str(en[key]).strip())

    def test_confirm_keys_are_translated(self):
        en = self._load('en.json')
        ru = self._load('ru.json')
        for key in ('Удалить BeamMP ID из списка?', 'Файл плагина'):
            self.assertIn(key, en)
            self.assertEqual(key, ru[key])
        html = bundle_index()
        self.assertNotIn('fun-spheres-text', html)


class PresetDescriptionTests(unittest.TestCase):
    def test_old_ready_preset_descriptions_are_gone(self):
        html = read(INDEX_HTML)
        self.assertNotIn('class="ev-preset-desc"', html)
        self.assertNotIn('data-preset="', html)
        self.assertNotIn('selectRacePreset', html)

    def test_unified_config_ui_describes_rules_and_pool(self):
        html = read(INDEX_HTML)
        for fragment in (
                'Конфиги заезда',
                'Встроенные и свои конфиги: правила заезда и характеристики пула.',
                'Текущие правила заезда. Кнопка «Сохранить текущий конфиг» '
                'сохранит их вместе с характеристиками пула.',
                'Формат и правила берутся из выбранного конфига. '
                'Конфиг обязателен для заезда.',
                'id="ev-free-mech-repair"', 'id="ev-auto-dnf-delay"'):
            self.assertIn(fragment, html)
        p0 = read(P0_JS)
        for marker in (
                'function p0PresetRuleChips(cfg)',
                'function p0PresetPoolSummary(cfg)',
                "'Мощность: {v}'", "'Бомж-фильтр: {v}'",
                "'Классы: {n}'", "'Коробки: {n}'"):
            self.assertIn(marker, p0)


class ModalAndA11yTests(unittest.TestCase):
    def test_modal_overlay_above_mobile_sidebar(self):
        html = bundle_index()
        modal = re.search(r'\.modal-overlay\s*\{([^}]*)\}', html)
        self.assertIsNotNone(modal)
        z = re.search(r'z-index:\s*(\d+)', modal.group(1))
        self.assertIsNotNone(z)
        self.assertGreater(int(z.group(1)), 1200)
        self.assertIn('z-index: 1150;', html)
        self.assertIn('z-index: 1200;', html)

    def test_aria_labels_and_confirm_translation(self):
        html = read(INDEX_HTML)
        self.assertRegex(
            html, r'<select id="modalFileSelect"[^>]*aria-label="Файл плагина"')
        self.assertRegex(
            html, r'<button[^>]*id="p0-whitelist-toggle"[^>]*aria-label="[^"]+"')
        js = read(P0_JS)
        self.assertIn("p0T('Удалить BeamMP ID из списка?')", js)
        self.assertIn("p0Confirm({", js)
        self.assertNotIn("window.confirm(p0T('Удалить BeamMP ID из списка?'))", js)
        self.assertIn("whitelistToggle.setAttribute('aria-label', whitelistLabel)", js)


if __name__ == '__main__':
    unittest.main()
