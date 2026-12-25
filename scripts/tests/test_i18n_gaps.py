"""Completeness checks for dashboard locale keys and dynamic translations."""

import io
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
I18N = os.path.join(ROOT, 'dashboard', 'static', 'i18n')
I18N_JS = os.path.join(ROOT, 'dashboard', 'static', 'js', 'i18n.js')
P0_CSS = os.path.join(ROOT, 'dashboard', 'static', 'css', 'p0.css')
LOCALES = ('en', 'ru', 'de', 'es', 'fr', 'pl', 'pt-br')
CYRILLIC_RE = re.compile(r'[\u0400-\u04ff]')
# Keys whose non-Russian values are allowed to equal the Russian source key
# (tokens/names that are written the same in every language).
SOURCE_IDENTICAL_KEYS = frozenset({'ID:', 'SHA-256:'})


def read(path):
    with io.open(path, encoding='utf-8') as handle:
        return handle.read()


class I18nGapTests(unittest.TestCase):
    def test_non_russian_locales_do_not_copy_russian_keys(self):
        dictionaries = {}
        for code in LOCALES:
            dictionaries[code] = json.loads(read(os.path.join(I18N, code + '.json')))
        reference = set(dictionaries['en'])
        for code in LOCALES:
            self.assertEqual(reference, set(dictionaries[code]), code)
        copied = []
        for key in sorted(dictionaries['en']):
            if not CYRILLIC_RE.search(key):
                continue
            for code in LOCALES:
                if code == 'ru':
                    continue
                value = dictionaries[code].get(key)
                self.assertTrue(isinstance(value, str) and value.strip(), (code, key))
                if value == key and key not in SOURCE_IDENTICAL_KEYS:
                    copied.append((code, key))
        self.assertEqual([], copied[:20], 'Russian source keys copied: %r' % (copied[:20],))

    def test_english_has_specific_translations(self):
        en = json.loads(read(os.path.join(I18N, 'en.json')))
        self.assertEqual('Mod language (KE chat and client messages)',
                         en['Язык мода (чат и клиентские сообщения KE)'])
        self.assertEqual('All players selected ({value}).', en['Выбраны все игроки ({value}).'])
        self.assertEqual('{value} free', en['{value} свободно'])

    def test_dynamic_patterns_exist(self):
        js = read(I18N_JS)
        for fragment in (
            'Выбраны все игроки ({value}).',
            'Выбрано {value} из {size}.',
            'Список игроков загружается — старт применится ко всем игрокам ({value}).',
            '{value} свободно',
        ):
            self.assertIn(fragment, js)
        # The suffix pattern must not swallow the general exact lookup.
        self.assertIn('/^(.+) свободно$/', js)

    def test_toast_literals_and_dynamic_patterns_are_in_every_locale(self):
        dictionaries = {
            code: json.loads(read(os.path.join(I18N, code + '.json')))
            for code in LOCALES
        }
        js_dir = os.path.join(ROOT, 'dashboard', 'static', 'js')
        i18n = read(I18N_JS)
        pattern_keys = set(re.findall(r"\[/.+?/\s*,\s*'([^']+)'\]", i18n))
        self.assertTrue(pattern_keys)
        for key in pattern_keys:
            for code in LOCALES:
                self.assertIn(key, dictionaries[code], (code, key))
        toast_re = re.compile(
            r"(?<![\w.])(?:p0Toast|toast)\(\s*(?:p0T\(\s*)?'((?:[^'\\]|\\.)*)'")
        for name in sorted(os.listdir(js_dir)):
            if not name.endswith('.js') or name == 'i18n.js':
                continue
            source = read(os.path.join(js_dir, name))
            for match in toast_re.finditer(source):
                key = match.group(1).replace("\\'", "'").replace('\\"', '"')
                if key in pattern_keys:
                    continue
                if any(item.startswith(key) and '{' in item
                       for item in dictionaries['en']):
                    continue
                for code in LOCALES:
                    self.assertIn(key, dictionaries[code], (name, code, key))

    def test_dynamic_toast_patterns_translate_known_messages(self):
        js = read(I18N_JS)
        for fragment in (
            "[/^Ошибка сохранения: (.+)$/, 'Ошибка сохранения: {value}']",
            "[/^Не удалось загрузить трассы: (.+)$/, 'Не удалось загрузить трассы: {value}']",
            "[/^Мод (.+): включен\\. Отсчёт перезапуска запущен\\.$/, "
            "'Мод {value}: включен. Отсчёт перезапуска запущен.']",
            "[/^Загружено (\\d+) из (\\d+); ошибок: (\\d+)\\.$/, "
            "'Загружено {value} из {size}; ошибок: {count}.']",
            "[/^Установка времени: (.+)\\.\\.\\.$/, 'Установка времени: {value}...']",
            "[/^Роль обновлена: (.+)$/, 'Роль обновлена: {value}']",
        ):
            self.assertIn(fragment, js)
        en = json.loads(read(os.path.join(I18N, 'en.json')))
        self.assertEqual('Save error: {value}', en['Ошибка сохранения: {value}'])
        self.assertEqual('Could not load tracks: {value}',
                         en['Не удалось загрузить трассы: {value}'])
        self.assertEqual('Restart is already scheduled.', en['Перезапуск уже запланирован.'])

    def test_mod_language_row_aligns_field_and_hint(self):
        css = read(P0_CSS)
        block = css[css.index('.ev-mods-language {'):]
        block = block[:block.index('}', block.index('.ev-mods-language {'))]
        self.assertIn('align-items: center', block)
        self.assertIn('.ev-mods-language .ev-field {', css)
        field_rule = css[css.index('.ev-mods-language .ev-field {'):]
        self.assertIn('margin-bottom: 0', field_rule[:field_rule.index('}')])


if __name__ == '__main__':
    unittest.main()
