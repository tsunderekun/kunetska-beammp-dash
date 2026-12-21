"""Track library UI, locales and contract documentation checks."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INDEX_HTML = ROOT / 'dashboard' / 'templates' / 'index.html'
P0_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'p0.css'
I18N_DIR = ROOT / 'dashboard' / 'static' / 'i18n'
CONTRACT = ROOT / 'docs' / 'contracts' / 'track-cache.md'
RACE_FORMATS = ROOT / 'docs' / 'contracts' / 'race-formats.md'
P0_CONTRACT = ROOT / 'docs' / 'contracts' / 'p0.md'

LOCALES = ('en', 'ru', 'de', 'es', 'fr', 'pl', 'pt-br')
KEYS = (
    'Библиотека трасс',
    'Готовые маршруты текущей карты: сервер отдаёт их клиенту вместо новой генерации. Похожие трассы склеиваются, любимые и ручные не вытесняются лимитом.',
    'Режим трасс',
    'Авто из библиотеки',
    'Собирать новые',
    'Случайная из библиотеки',
    'Лимит трасс',
    'Склеивать похожие трассы',
    'Карта:',
    'Трасс:',
    'Ожидает:',
    'Трассы загружаются…',
    'Трасс пока нет — новая трасса появится после первого заезда.',
    'Избранное',
    'Очистить трассы карты',
    'Очистить все трассы',
    'Покрытие:',
    'Длина:',
    'Использовано:',
    'Копий:',
    'Асфальт',
    'Гравий',
    'Смешанное',
    'Грунт',
    'Снег',
    'Удалить трассу?',
    'Очистить трассы этой карты?',
    'Очистить все трассы? Это действие нельзя отменить.',
)


class TrackUiMarkupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = INDEX_HTML.read_text(encoding='utf-8')
        cls.css = P0_CSS.read_text(encoding='utf-8')

    def test_tracks_section_and_controls(self):
        for marker in (
                'id="ev-tracks-card"',
                'id="ev-tracks-mode"',
                'id="ev-tracks-max"',
                'id="ev-tracks-dedupe"',
                'id="ev-tracks-list"',
                'id="ev-tracks-count"',
                'id="ev-tracks-pending"',
                'id="ev-tracks-purge-map"',
                'id="ev-tracks-purge-all"',
                "onTrackSettingsChange()",
                "fetchEventsTracks(true)"):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.html)
        for value in ('prefer_library', 'collect', 'random', 'off'):
            self.assertIn('<option value="%s">' % value, self.html)
        # The section lives in the events pane and is loaded on tab switch.
        self.assertIn("if (tabId === 'events') { fetchEventsPool(); fetchEventsStatus(); fetchEventsPlayers(); fetchEventsTracks(); }",
                      self.html)

    def test_script_helpers_and_api_calls(self):
        for marker in (
                'async function fetchEventsTracks',
                'function renderEventsTracks()',
                'async function onTrackSettingsChange()',
                'async function setEventTrackFavorite(',
                'async function setEventTrackEnabled(',
                'async function deleteEventTrack(',
                'async function purgeEventTracks(',
                '/api/events/tracks',
                '/favorite',
                '/enabled',
                '/api/events/tracks/purge',
                'tracks_mode, tracks_max, tracks_dedupe'):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.html)
        # Pool payload carries the track settings.
        self.assertIn('tracks_mode, tracks_max, tracks_dedupe, allow_empty',
                      self.html)
        # Admin purge buttons stay admin-only.
        self.assertIn('data-admin-only data-p0-min-role="admin"', self.html)

    def test_css_covers_track_rows_and_mobile(self):
        for selector in ('.ev-tracks-controls', '.ev-tracks-list', '.ev-track-row',
                         '.ev-track-fav', '.ev-track-main', '.ev-track-meta',
                         '.ev-tracks-purge'):
            with self.subTest(selector=selector):
                self.assertIn(selector, self.css)
        self.assertIn('.ev-track-row { flex-wrap: wrap;', self.css)


class TrackLocaleTests(unittest.TestCase):
    def test_all_locales_cover_track_keys(self):
        dictionaries = {}
        for code in LOCALES:
            path = I18N_DIR / (code + '.json')
            data = json.loads(path.read_text(encoding='utf-8'))
            dictionaries[code] = data
            for key in KEYS:
                with self.subTest(locale=code, key=key):
                    self.assertIn(key, data)
                    self.assertTrue(isinstance(data[key], str) and data[key].strip())
                    if code != 'ru':
                        self.assertNotEqual(data[key], key)
        self.assertEqual(set(dictionaries['en']), set(dictionaries['ru']))
        self.assertEqual('Track library', dictionaries['en']['Библиотека трасс'])
        self.assertEqual('Track mode', dictionaries['en']['Режим трасс'])
        self.assertEqual('Merge similar tracks',
                         dictionaries['en']['Склеивать похожие трассы'])


class TrackContractDocsTests(unittest.TestCase):
    def test_contract_describes_files_protocol_and_defaults(self):
        text = CONTRACT.read_text(encoding='utf-8')
        for marker in (
                'KETRK|1', 'END', 'ke-route-v1', 'current_map.txt',
                'tracks_index.txt', 'tracks/<id>.trk', 'track_pending',
                'track_used.txt', 'tracks_mode', 'prefer_library', 'collect',
                'random', 'tracks_max', 'tracks_dedupe', 'ke_track',
                'ke_track_submit', 'track_seen', 'tracks', 'CRC'):
            with self.subTest(marker=marker):
                self.assertIn(marker, text)
        for doc in (RACE_FORMATS, P0_CONTRACT):
            self.assertIn('track-cache.md', doc.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
