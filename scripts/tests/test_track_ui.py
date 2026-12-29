"""Track library UI, locales and contract documentation checks."""
import json
import unittest
from pathlib import Path

from scripts.dashboard_assets import bundle_index

ROOT = Path(__file__).resolve().parents[2]
INDEX_HTML = ROOT / 'dashboard' / 'templates' / 'index.html'
P0_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'p0.css'
TOKENS_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'tokens.css'
I18N_DIR = ROOT / 'dashboard' / 'static' / 'i18n'
CONTRACT = ROOT / 'docs' / 'contracts' / 'track-cache.md'
RACE_FORMATS = ROOT / 'docs' / 'contracts' / 'race-formats.md'
P0_CONTRACT = ROOT / 'docs' / 'contracts' / 'p0.md'

LOCALES = ('en', 'ru', 'de', 'es', 'fr', 'pl', 'pt-br')
KEYS = (
    'Библиотека трасс',
    'Готовые маршруты текущей карты: сервер отдаёт их клиенту вместо новой генерации. Похожие трассы склеиваются, лимит действует на формат (для ралли — на покрытие); любимые и ручные не вытесняются.',
    'Режим трасс',
    'Из библиотеки',
    'Рандомные',
    'На формат (ралли — на покрытие)',
    'Лимит трасс',
    'Карта:',
    'Трасс:',
    'Скрыто лимитом:',
    'Вернутся при увеличении лимита; из базы не удаляются.',
    'Ожидает:',
    'Трассы загружаются…',
    'Трасс пока нет — новая трасса появится после первого заезда.',
    'Избранное',
    'Ручная',
    'Свернуть группу',
    'Развернуть группу',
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
    'Удалить трассу',
    'Запустить эту трассу',
    'Трасса выключена',
    'Трасса скрыта лимитом',
    'Команда запуска трассы отправлена',
    'Не удалось запустить трассу',
    'Очистить трассы этой карты?',
    'Очистить все трассы? Это действие нельзя отменить.',
)


class TrackUiMarkupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = bundle_index()
        cls.css = P0_CSS.read_text(encoding='utf-8')

    def test_tracks_section_and_controls(self):
        for marker in (
                'id="ev-tracks-card"',
                'id="ev-tracks-mode"',
                'id="ev-tracks-max"',
                'id="ev-tracks-list"',
                'id="ev-tracks-count"',
                'id="ev-tracks-hidden"',
                'id="ev-tracks-hidden-wrap"',
                'id="ev-tracks-pending"',
                'id="ev-tracks-purge-map"',
                'id="ev-tracks-purge-all"',
                "onTrackSettingsChange()",
                "fetchEventsTracks(true)"):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.html)
        # Dedupe is always on: no checkbox in the UI.
        self.assertNotIn('id="ev-tracks-dedupe"', self.html)
        self.assertNotIn('Склеивать похожие трассы', self.html)
        # Only the two supported modes are exposed.
        mode_select = self.html[self.html.index('id="ev-tracks-mode"'):]
        mode_select = mode_select[:mode_select.index('</select>')]
        self.assertIn('<option value="library">Из библиотеки</option>', mode_select)
        self.assertIn('<option value="generate">Рандомные</option>', mode_select)
        for value in ('prefer_library', 'collect', 'random', 'off'):
            self.assertNotIn('<option value="%s">' % value, mode_select)
        # Per-bucket limit choices: 10/25/50/75/100, default 25.
        max_select = self.html[self.html.index('id="ev-tracks-max"'):]
        max_select = max_select[:max_select.index('</select>')]
        for value in ('10', '25', '50', '75', '100'):
            self.assertIn('value="%s"' % value, max_select)
        self.assertIn('<option value="25" selected>25</option>', max_select)
        for value in ('200', '500'):
            self.assertNotIn('value="%s"' % value, max_select)
        self.assertIn('На формат (ралли — на покрытие)', self.html)
        # The library lives in the race settings pane and is loaded on tab switch.
        events_start = self.html.index('<section id="pane-events"')
        events_end = self.html.index('</section>', events_start)
        events_pane = self.html[events_start:events_end]
        settings_start = self.html.index('<section id="pane-race-settings"')
        settings_end = self.html.index('</section>', settings_start)
        settings_pane = self.html[settings_start:settings_end]
        self.assertIn('id="ev-tracks-card"', settings_pane)
        self.assertNotIn('id="ev-tracks-card"', events_pane)
        self.assertIn('id="nav-tab-race-settings"', self.html)
        self.assertIn("if (tabId === 'events') { fetchEventsPool(); fetchEventsStatus(); fetchEventsPlayers(); fetchEventsTracks(); }",
                      self.html)
        self.assertIn("if (tabId === 'race-settings') { fetchEventsPool(); fetchEventsStatus(); fetchEventsTracks(); }",
                      self.html)

    def test_script_helpers_and_api_calls(self):
        for marker in (
                'async function fetchEventsTracks',
                'function renderEventsTracks()',
                'function toggleEventTrackGroup(',
                'eventsTracksCollapsed',
                'trackBucketKey',
                'ev-track-group',
                'ev-track-hidden-note',
                'Скрыто лимитом:',
                'Ручная',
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
        # Pool payload carries the track settings; dedupe is forced on.
        self.assertIn('tracks_mode, tracks_max, tracks_dedupe, car_pick_mode, allow_empty',
                      self.html)
        self.assertNotIn('missions_enabled', self.html)
        self.assertIn('const tracks_dedupe = true;', self.html)
        self.assertNotIn('ev-tracks-dedupe', self.html)
        # Admin purge buttons stay admin-only.
        self.assertIn('data-admin-only data-p0-min-role="admin"', self.html)

    def test_css_covers_track_rows_and_mobile(self):
        for selector in ('.ev-tracks-controls', '.ev-tracks-list', '.ev-track-row',
                         '.ev-track-fav', '.ev-track-main', '.ev-track-meta',
                         '.ev-track-group', '.ev-track-group-head',
                         '.ev-track-group-count', '.ev-track-subgroup',
                         '.ev-track-hidden-note', '.ev-tracks-purge'):
            with self.subTest(selector=selector):
                self.assertIn(selector, self.css)
        self.assertIn('.ev-track-row { flex-wrap: wrap;', self.css)
        block = self.css[self.css.index('/* Track library'):self.css.index('/* Calendar tab')]
        list_rule = block[block.index('.ev-tracks-list {'):]
        list_rule = list_rule[:list_rule.index('}')]
        self.assertIn('max-height: 420px', list_rule)
        self.assertIn('overflow-y: auto', list_rule)
        self.assertIn('max-height: 45vh', block)

    def test_live_refresh_is_guarded_silent_and_diffed(self):
        script = self.html.split('<script>', 1)[1].split('</script>', 1)[0]
        for marker in (
                'eventsTracksInFlight', 'eventsTracksRefreshQueued',
                'eventsTracksSig', 'function eventsTracksSignature(d)',
                'map_path: data.map_path', 'pending:', 'stats: stats', 'tracks: tracks',
                'if (eventsTracksInFlight) {', 'eventsTracksRefreshQueued = true;',
                'if (sig !== eventsTracksSig) {',
                'if (!silent) toast(', 'if (!eventsTracksLoaded) renderEventsTracks();',
                "const EVENTS_TRACKS_POLL_MS = 4000;",
                "if (!pageVisible() || (activeTab !== 'events' && activeTab !== 'race-settings')) return;",
                "if (eventsTracksInFlight) return;",
                "else if (activeTab === 'events' || activeTab === 'race-settings') { fetchEventsStatus(); fetchEventsTracks(true); }",
                "setTimeout(() => { fetchEventsStatus(); fetchEventsTracks(true); }, 400);"):
            with self.subTest(marker=marker):
                self.assertIn(marker, script)
        start = script.index('async function fetchEventsTracks(silent)')
        end = script.index('function renderEventsTracks()', start)
        body = script[start:end]
        self.assertIn('if (eventsTracksInFlight) {', body)
        self.assertIn('eventsTracksRefreshQueued = true;', body)
        self.assertRegex(body, r"const d = await api\('/api/events/tracks'\);")
        self.assertRegex(
            body,
            r'if \(sig !== eventsTracksSig\) \{\s*'
            r'eventsTracksData = next;\s*'
            r'eventsTracksSig = sig;\s*'
            r'renderEventsTracks\(\);\s*\}')
        self.assertRegex(
            body,
            r'catch \(e\) \{\s*'
            r'if \(!silent\) toast\([^\n]+\'error\'\);\s*'
            r'if \(!eventsTracksLoaded\) renderEventsTracks\(\);\s*\}')
        poll = script[script.index('const EVENTS_TRACKS_POLL_MS = 4000;'):]
        self.assertRegex(
            poll,
            r"setInterval\(\(\) => \{\s*"
            r"if \(!pageVisible\(\) \|\| \(activeTab !== 'events' && activeTab !== 'race-settings'\)\) return;\s*"
            r"if \(eventsTracksInFlight\) return;\s*"
            r"fetchEventsTracks\(true\);\s*\}, EVENTS_TRACKS_POLL_MS\);")
        # Background ticks never toast and the interval is guarded by pageVisible,
        # the active tab and the in-flight lock.
        self.assertIn('fetchEventsTracks(true);', poll.split('setInterval', 1)[1][:220])
        # Manual refresh and track actions still trigger the same fetch path.
        for marker in ("onclick=\"fetchEventsTracks(true)\"", 'async function onTrackSettingsChange()',
                       'setEventTrackFavorite', 'setEventTrackEnabled',
                       'deleteEventTrack', 'purgeEventTracks'):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.html)

    def test_track_run_and_icon_only_actions(self):
        for marker in (
                'async function runEventTrack(id, btn)',
                'window.runEventTrack = runEventTrack',
                '/api/events/tracks/${id}/run',
                "evTrackTr('Команда запуска трассы отправлена'), 'success'",
                "evTrackTr('Не удалось запустить трассу')",
                'async function deleteEventTrack(id, btn)',
                "onclick=\"deleteEventTrack(${trackId}, this)\"",
                "onclick=\"runEventTrack(${trackId}, this)\"",
                'data-track-action="run"',
                'data-track-action="delete"',
                'ev-track-icon-btn ev-track-play',
                'ev-track-icon-btn ev-track-delete',
                'aria-label="${escapeHtml(playTitle)}"',
                'title="${escapeHtml(playTitle)}"',
                'aria-label="${escapeHtml(delTitle)}"',
                'title="${escapeHtml(delTitle)}"',
                "evTrackTr('Запустить эту трассу')",
                "evTrackTr('Трасса выключена')",
                "evTrackTr('Трасса скрыта лимитом')",
                "evTrackTr('Удалить трассу')",
                'const playDisabled = !t.enabled || t.active === false || !!t.hidden_by_limit;',
                "${playDisabled ? 'disabled ' : ''}",
                'playIcon',
                'deleteIcon',
                '<svg viewBox="0 0 16 16"',
                'withBusy(btn, async () => {',
                "uiConfirm(evTrackTr('Удалить трассу?')",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.html)
        css = self.css
        block = css[css.index('/* Track library'):css.index('/* Calendar tab')]
        self.assertIn('.ev-track-icon-btn {', block)
        self.assertIn('.ev-track-icon-btn:hover:not(:disabled)', block)
        self.assertIn('.ev-track-icon-btn:focus-visible', block)
        self.assertIn('.ev-track-icon-btn:disabled', block)
        self.assertIn('width: 26px; height: 26px', block)
        self.assertIn('border-radius: var(--radius-small)', block)

    def test_track_run_nav_prefers_icon_buttons_only_for_rows(self):
        # Other panels keep their text buttons for now: only the track row
        # swaps Delete for an icon while favourite stays an icon too.
        self.assertNotIn('class="ev-track-delete">Удалить', self.html)
        self.assertIn('ev-track-fav', self.html)

    def test_track_radii_follow_theme_tokens(self):
        block = self.css[self.css.index('/* Track library'):self.css.index('/* Calendar tab')]
        self.assertNotIn('999px', block)
        self.assertNotIn('border-radius: 50%', block)
        self.assertRegex(
            block, r'\.ev-tracks-card\s*\{[^}]*border-radius:\s*var\(--radius-panel\);')
        self.assertRegex(
            block, r'\.ev-track-row\s*\{[^}]*border-radius:\s*var\(--radius-card\);')
        self.assertRegex(
            block, r'\.ev-track-badge\s*\{[^}]*border-radius:\s*var\(--radius-chip\);')
        self.assertRegex(
            block, r'\.ev-track-fav\s*\{[^}]*border-radius:\s*var\(--radius-small\);')
        self.assertRegex(
            block, r'\.ev-track-group\s*\{[^}]*border-radius:\s*var\(--radius-card\);')
        tokens = TOKENS_CSS.read_text(encoding='utf-8')
        layer = tokens[tokens.index('Radius layer'):]
        for selector in ('.ev-tracks-card', '.ev-track-row', '.ev-track-group',
                         '.ev-track-badge', '.ev-track-fav'):
            with self.subTest(selector=selector):
                self.assertIn(selector, layer)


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
        self.assertEqual('From library', dictionaries['en']['Из библиотеки'])
        self.assertEqual('Random', dictionaries['en']['Рандомные'])
        self.assertEqual('Hidden by limit:', dictionaries['en']['Скрыто лимитом:'])
        self.assertEqual('Per format (rally — per surface)',
                         dictionaries['en']['На формат (ралли — на покрытие)'])


class TrackContractDocsTests(unittest.TestCase):
    def test_contract_describes_files_protocol_and_defaults(self):
        text = CONTRACT.read_text(encoding='utf-8')
        for marker in (
                'KETRK|1', 'END', 'ke-route-v1', 'current_map.txt',
                'tracks_index.txt', 'tracks/<id>.trk', 'track_pending',
                'track_used.txt', 'tracks_mode', 'library', 'generate',
                'tracks_max', 'tracks_dedupe', 'ke_track',
                'ke_track_submit', 'track_seen', 'tracks', 'CRC',
                'бакет', '25', '100'):
            with self.subTest(marker=marker):
                self.assertIn(marker, text)
        for doc in (RACE_FORMATS, P0_CONTRACT):
            self.assertIn('track-cache.md', doc.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
