"""Completeness checks for dashboard locale keys and dynamic translations."""

import io
import json
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
I18N = os.path.join(ROOT, 'dashboard', 'static', 'i18n')
I18N_JS = os.path.join(ROOT, 'dashboard', 'static', 'js', 'i18n.js')
P0_CSS = os.path.join(ROOT, 'dashboard', 'static', 'css', 'p0.css')
LOCALES = ('en', 'ru', 'de', 'es', 'fr', 'pl', 'pt-br')
KEYS = (
    'Бот-соперник', 'Добавить бота', 'Убрать бота', 'Ботов нет',
    'Язык мода (чат и клиентские сообщения KE)',
    'Язык чата и клиентских сообщений KE. Интерфейс панели и уведомления Discord/Telegram не меняются.',
    'Обычный заезд по текущим правилам.', 'тяжёлая', 'Хит+финал',
    'Место:', 'Игрок:', 'Очки:', 'Модуль:', 'Сторона:', 'Версия:', 'Статус:',
    'Состояние:', 'Применение:', 'Мод:', 'Изменён:', 'Целостность:', 'Файл:',
    'Создан:', 'Задача:', 'Интервал:', 'Следующий запуск:', 'Время:',
    'Пользователь:', 'Действие:', 'Детали:', 'Заездов:', 'Побед:', 'Подиумов:',
    'Лучшее время:', 'Заезд:', 'Другой игрок:', 'Маркер:', 'Деталь:', 'Снимок:',
    'Каталог:', 'ID:', 'Роль:', 'Восстановить', 'Откатить', 'Ждёт перезапуска',
    'активный', 'Активный', 'Всего', 'КБ', 'ГБ', 'Б',
    'Выбраны все игроки ({value}).', 'Выбрано {value} из {size}.',
    'Список игроков загружается — старт применится ко всем игрокам ({value}).',
    'Никто не выбран — старт заблокирован. Отметьте игроков или нажмите «Все».',
    '{value} свободно',
)
IDENTICAL_KEYS = ('SHA-256:', 'ID:', 'КБ', 'ГБ', 'Б')


def read(path):
    with io.open(path, encoding='utf-8') as handle:
        return handle.read()


class I18nGapTests(unittest.TestCase):
    def test_all_locales_cover_previously_missing_keys(self):
        dictionaries = {}
        for code in LOCALES:
            dictionaries[code] = json.loads(read(os.path.join(I18N, code + '.json')))
        reference = set(dictionaries['en'])
        for code in LOCALES:
            self.assertEqual(reference, set(dictionaries[code]), code)
        for key in KEYS:
            for code in LOCALES:
                value = dictionaries[code].get(key)
                self.assertTrue(isinstance(value, str) and value.strip(), (code, key))
                if code != 'ru' and key not in IDENTICAL_KEYS:
                    self.assertNotEqual(key, value, (code, key))

    def test_english_has_specific_translations(self):
        en = json.loads(read(os.path.join(I18N, 'en.json')))
        self.assertEqual('Mod language (KE chat and client messages)',
                         en['Язык мода (чат и клиентские сообщения KE)'])
        self.assertEqual('Bot rival', en['Бот-соперник'])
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
