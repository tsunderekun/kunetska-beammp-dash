"""Icon-only dashboard actions: geometry, accessible names and preserved handlers."""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INDEX_HTML = ROOT / 'dashboard' / 'templates' / 'index.html'
APP_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'app.css'
P0_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'p0.css'
I18N_DIR = ROOT / 'dashboard' / 'static' / 'i18n'
JS_DIR = ROOT / 'dashboard' / 'static' / 'js'
LOCALES = ('en', 'ru', 'de', 'es', 'fr', 'pl', 'pt-br')


def read(path):
    return Path(path).read_text(encoding='utf-8')


def buttons(html):
    return re.findall(r'<button\b[^>]*>.*?</button>', html, re.S)


def visible_text(button):
    body = re.search(r'>\s*(.*?)\s*</button>', button, re.S).group(1)
    body = re.sub(r'<svg\b.*?</svg>', '', body, flags=re.S)
    body = re.sub(r'<[^>]+>', ' ', body)
    return re.sub(r'\s+', ' ', body).strip()


ICON_BUTTONS_BY_ID = {
    'p0-modules-refresh': 'Обновить',
    'server-plugins-retry': 'Повторить',
    'map-retry': 'Повторить',
    'mods-retry': 'Повторить',
    'mods-update-check': 'Проверить обновления',
    'music-rebuild': 'Пересобрать',
    'music-clear': 'Очистить библиотеку',
    'chatRetryBtn': 'Повторить',
    'logPauseBtn': 'Пауза',
    'ev-tracks-refresh': 'Обновить',
    'p0-calendar-refresh': 'Обновить',
    'tel-reset': 'Сбросить статистику',
    'configSecretToggle': 'Показать AuthKey',
    'configRetryBtn': 'Повторить',
    'p0-analytics-refresh': 'Обновить',
    'p0-history-refresh': 'Обновить',
    'p0-players-refresh': 'Обновить',
    'p0-incident-refresh': 'Обновить',
    'p0-system-refresh': 'Обновить всё',
    'p0-notify-test': 'Проверить',
    'p0-mods-refresh': 'Пересчитать',
    'p0-integrity-baseline': 'Обновить baseline',
    'p0-profile-close': 'Закрыть профиль',
    'chatNewBtn': 'Новые сообщения',
    'logSearchReset': 'Сбросить поиск',
}

ICON_BUTTONS_BY_LABEL = {
    'Загрузить плагин (.zip / .lua)',
    'Загрузить .zip',
    'Отменить загрузку',
    'Выбрать папку на ПК',
    'Закрыть редактор плагина',
}

NEW_I18N = {
    'Продолжить': 'Resume',
    'Скрыть AuthKey': 'Hide AuthKey',
    'Новые сообщения': 'New messages',
    'Сбросить поиск': 'Clear search',
    'Закрыть профиль': 'Close profile',
}


class StaticIconButtonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read(INDEX_HTML)
        cls.items = buttons(cls.html)

    def _by_id(self, button_id):
        matches = [b for b in self.items if ('id="%s"' % button_id) in b]
        self.assertEqual(1, len(matches), button_id)
        return matches[0]

    def _by_label(self, label):
        matches = [b for b in self.items if ('aria-label="%s"' % label) in b]
        self.assertEqual(1, len(matches), label)
        return matches[0]

    def test_icon_buttons_have_accessible_names_and_svg(self):
        for button_id, label in ICON_BUTTONS_BY_ID.items():
            with self.subTest(id=button_id):
                button = self._by_id(button_id)
                if button_id == 'chatNewBtn':
                    self.assertIn('chat-new-btn', button)
                else:
                    self.assertIn('btn-icon', button)
                self.assertIn('aria-label="%s"' % label, button)
                self.assertIn('title="%s"' % label, button)
                self.assertIn('<svg', button)
                self.assertIn('aria-hidden="true"', button)
                self.assertEqual('', visible_text(button))
        for label in ICON_BUTTONS_BY_LABEL:
            with self.subTest(label=label):
                button = self._by_label(label)
                self.assertIn('btn-icon', button)
                self.assertIn('title="%s"' % label, button)
                self.assertIn('<svg', button)
                self.assertIn('aria-hidden="true"', button)
                self.assertEqual('', visible_text(button))

    def test_handlers_and_ids_survive(self):
        expected = {
            'p0-modules-refresh': 'id="p0-modules-refresh"',
            'server-plugins-retry': 'onclick="fetchServerPlugins()"',
            'map-retry': 'onclick="fetchMaps()"',
            'mods-retry': 'onclick="fetchMods()"',
            'music-clear': 'id="music-clear"',
            'configSecretToggle': 'onclick="toggleConfigSecret()"',
            'p0-profile-close': 'id="p0-profile-close"',
            'logSearchReset': 'onclick="resetLogSearch()"',
            'logPauseBtn': 'onclick="toggleLogPause(this)"',
            'chatNewBtn': 'onclick="scrollChatToBottom()"',
            'ev-tracks-refresh': 'onclick="fetchEventsTracks(true)"',
        }
        for button_id, marker in expected.items():
            with self.subTest(id=button_id):
                self.assertIn(marker, self._by_id(button_id))
        self.assertIn("onclick=\"purgeEventTracks('map', this)\"",
                      self._by_id('ev-tracks-purge-map'))
        self.assertIn("onclick=\"purgeEventTracks('all', this)\"",
                      self._by_id('ev-tracks-purge-all'))
        self.assertIn('onclick="closePluginEditorModal()"',
                      self._by_label('Закрыть редактор плагина'))

    def test_confirm_and_form_actions_keep_text(self):
        for button_id, text in (
                ('destructive-confirm-ok', 'Удалить'),
                ('p0-confirm-ok', 'Подтвердить'),
                ('restartCountdownCancel', 'Отменить'),
                ('p0-brand-logo-upload', 'Загрузить'),
                ('p0-crash-scan', 'Сканировать'),
                ('p0-brand-logo-reset', 'Сбросить')):
            with self.subTest(id=button_id):
                button = self._by_id(button_id)
                self.assertNotIn('btn-icon', button)
                self.assertEqual(text, visible_text(button))
        music_submit = self._by_id('music-submit')
        self.assertNotIn('btn-icon', music_submit)
        self.assertEqual('Загрузить', visible_text(music_submit))
        # Two adjacent bulk track purges must keep visible labels: identical
        # trash icons gave no way to tell "this map" from "all maps".
        for button_id, text in (
                ('ev-tracks-purge-map', 'Очистить трассы карты'),
                ('ev-tracks-purge-all', 'Очистить все трассы')):
            with self.subTest(id=button_id):
                button = self._by_id(button_id)
                self.assertNotIn('btn-icon', button)
                self.assertIn('<svg', button)
                self.assertEqual(text, visible_text(button))
        self.assertIn('>Открыть консоль<', self.html)


class IconButtonStyleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.css = read(APP_CSS)
        cls.p0 = read(P0_CSS)

    def test_shared_icon_button_geometry_uses_tokens(self):
        block = self.css[self.css.index('.btn.btn-icon {'):]
        block = block[:block.index('}')]
        for marker in ('width: 28px;', 'height: 28px;', 'min-width: 28px;',
                       'padding: 0;', 'border-radius: var(--radius-small);'):
            self.assertIn(marker, block)
        svg = self.css[self.css.index('.btn-icon svg {'):]
        svg = svg[:svg.index('}')]
        self.assertIn('width: 16px;', svg)
        self.assertIn('height: 16px;', svg)
        self.assertIn('pointer-events: none;', svg)

    def test_mobile_targets_and_row_overrides(self):
        self.assertRegex(self.css, r'\.btn\.btn-icon\s*\{\s*width:\s*44px;[\s\S]*?height:\s*44px;')
        self.assertIn('.chat-new-btn { width: 44px; height: 44px; }', self.css)
        for marker in (
                '.p0-notify-form > .p0-toolbar .btn.btn-icon',
                '#pane-config .config-actions .btn.btn-icon',
                '#pane-events .race-preset-actions .btn.btn-icon',
                '#pane-events .ev-mini-actions .btn.btn-icon',
                '.p0-calendar-actions .btn.btn-icon'):
            self.assertIn(marker, self.p0)


class DynamicIconButtonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.logs = read(JS_DIR / 'app-logs.js')
        cls.mods = read(JS_DIR / 'app-mods.js')
        cls.audio = read(JS_DIR / 'audio.js')
        cls.p0 = read(JS_DIR / 'p0.js')

    def test_log_toggles_swap_icon_and_accessible_name(self):
        for marker in ('LOG_ICON_PAUSE', 'LOG_ICON_PLAY', 'LOG_ICON_EYE', 'LOG_ICON_EYE_OFF',
                       "logsPaused ? 'Продолжить' : 'Пауза'",
                       "configSecretShown ? 'Скрыть AuthKey' : 'Показать AuthKey'",
                       "btn.setAttribute('aria-label', label)",
                       "toggle.setAttribute('aria-label', label)",
                       "window.applyTranslations(btn)",
                       "window.applyTranslations(toggle)"):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.logs)

    def test_dynamic_rows_are_icon_only_with_labels(self):
        for marker in (
                'btn btn-sm row-action btn-icon',
                'btn btn-sm row-action row-action--danger btn-icon',
                'title="Восстановить мод из бэкапа"',
                'title="Удалить мод"',
                'title="Удалить плагин"'):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.mods)
        self.assertNotIn('>Восстановить</button>', self.mods)
        self.assertNotIn('>Удалить</button>', self.mods)
        for marker in (
                'MUSIC_TRASH_ICON',
                'btn btn-sm btn-danger-ghost btn-icon',
                'aria-label="Удалить" title="Удалить"'):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.audio)
        self.assertNotIn('>Удалить</button>', self.audio)
        for marker in (
                'P0_ICON_TRASH', 'P0_ICON_RESTORE', 'P0_ICON_REFRESH',
                'data-p0-action="bundle-rollback"', 'data-p0-action="bundle-delete"',
                'data-p0-action="restore-backup"', 'data-p0-action="delete-backup"',
                'data-p0-action="delete-schedule"', 'data-p0-action="preset-delete"',
                'data-p0-action="calendar-delete"', 'data-user-action="delete"',
                'data-game-admin-id="', 'data-p0-action="mods-retry"',
                'aria-label="\' + p0Esc(p0T(\'Удалить\')) + \'"'):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.p0)
        for old in (
                '>Откатить</button>', '>Восстановить</button>',
                'data-p0-action="mods-retry">' + "' + p0Esc(p0T('Повторить')) + '"):
            with self.subTest(old=old):
                self.assertNotIn(old, self.p0)


class IconButtonI18nTests(unittest.TestCase):
    def test_new_labels_exist_in_all_locales(self):
        dictionaries = {}
        for code in LOCALES:
            dictionaries[code] = json.loads(read(I18N_DIR / (code + '.json')))
        keys = set(dictionaries['en'])
        for code in LOCALES:
            with self.subTest(locale=code):
                self.assertEqual(keys, set(dictionaries[code]))
        for key, english in NEW_I18N.items():
            for code in LOCALES:
                with self.subTest(locale=code, key=key):
                    value = dictionaries[code].get(key)
                    self.assertIsInstance(value, str)
                    self.assertTrue(value.strip())
            self.assertEqual(english, dictionaries['en'][key])
            self.assertEqual(key, dictionaries['ru'][key])

    def test_label_sources_match_dictionary_keys(self):
        en = json.loads(read(I18N_DIR / 'en.json'))
        for label in list(ICON_BUTTONS_BY_ID.values()) + sorted(ICON_BUTTONS_BY_LABEL) + ['Пауза', 'Скрыть AuthKey', 'Продолжить']:
            with self.subTest(label=label):
                self.assertIn(label, en)
        for code in LOCALES:
            if code != 'ru':
                data = json.loads(read(I18N_DIR / (code + '.json')))
                for key in NEW_I18N:
                    self.assertNotEqual(key, data[key], (code, key))


if __name__ == '__main__':
    unittest.main()
