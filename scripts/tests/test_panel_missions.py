"""Work (solo missions) tab: API summary/history, module flag, markup and i18n."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from flask import Flask

from scripts.tests.dashboard_fixture import app as dashboard
from scripts.dashboard_assets import read_asset
from dashboard import p0_core
from dashboard import p0_history
from dashboard import p0_modules


ROOT = Path(__file__).resolve().parents[2]
INDEX_HTML = ROOT / 'dashboard' / 'templates' / 'index.html'
I18N_DIR = ROOT / 'dashboard' / 'static' / 'i18n'
LOCALES = ('ru', 'en', 'de', 'es', 'fr', 'pl', 'pt-br')

NEW_KEYS = (
    'Соло-миссии',
    'Соло-миссии: такси и доставка',
    'Модуль «Соло-миссии» выключен. Включите его во вкладке «Модули», затем перезапустите сервер и переподключите клиентов.',
    'Изменения модуля вступят в силу после перезапуска сервера и переподключения клиентов.',
    'Показана сохранённая статистика.',
    'Открыть «Модули»',
    'Водителей пока нет',
    'Водитель:',
    'Тариф:',
    'Звёзды:',
    'Счёт:',
    'Время в пути:',
    'Итог:',
    'Миссий:',
    'Средний рейтинг:',
    'Изменить: {list}.',
    'Требуется перезапуск сервера и переподключение клиентов; автоматического перезапуска не будет.',
    'Включить модули?',
    'Выключить модули?',
    'Всего миссий',
    'Провалов',
    'Заработано',
    'Средний рейтинг',
    'Водителей',
    'Средняя дистанция:',
    'Последние миссии',
    'Водитель',
    'Тариф',
    'Звёзды',
    'Счёт',
    'Время в пути',
    'Итог',
    'Миссий пока нет',
    'Не удалось загрузить миссии.',
    'Лучшие водители',
    'Миссий',
    'Эконом',
    'Комфорт',
    'Комфорт+',
    'Бизнес',
    'Груз',
    'Завершена',
    'Прервана',
    'Пассажир ушёл',
    'Груз уничтожен',
    'м',
    'Только просмотр: роли viewer недоступно изменение настроек работы.',
    'Проверьте таймауты: целое число в допустимых пределах.',
    'Не удалось прочитать список модов — ручные классы сохранены.',
)


class _Runtime:
    def __init__(self, db_path):
        self.db_path = db_path

    def p0_endpoint(self, fn=None, **kwargs):
        if fn is None:
            return lambda func: func
        return fn


class MissionsApiTests(unittest.TestCase):
    ROWS = (
        (1, 'kunetska', 'taxi', 'business', 462, 5, 1800.0, 10, 'completed', 1000, 1),
        (1, 'kunetska', 'delivery', 'cargo', 300, 4, 2000.0, 120, 'completed', 2000, 1),
        (2, 'other', 'taxi', 'econom', 100, 2, 1000.0, 60, 'completed', 3000, 1),
        (3, 'failed', 'taxi', 'comfort', 0, 0, 400.0, 200, 'timeout', 4000, 1),
        (2, 'other', 'taxi', 'comfort', 200, 5, 1500.0, 80, 'completed', 5000, None),
    )

    def setUp(self):
        self.db = os.environ['KUNETSKA_DB_PATH']
        server_dir = os.path.join(
            os.environ['BEAMMP_DIR'], 'Resources', 'Server', 'KunetskaEvents')
        self.runtime = os.path.join(server_dir, 'modules.runtime')
        self.runtime_original = None
        if os.path.isfile(self.runtime):
            with open(self.runtime, encoding='utf-8') as handle:
                self.runtime_original = handle.read()
        self.addCleanup(self._restore_runtime)

        self._saved_settings = {}
        with p0_core._connect(self.db) as conn:
            for key in ('role:missions_admin', 'role:missions_viewer', 'modules_pending_restart'):
                row = conn.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
                self._saved_settings[key] = row['value'] if row else None
            conn.execute('DELETE FROM mission_results')
            conn.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)",
                         ('role:missions_admin', 'admin'))
        self.addCleanup(self._clear_missions)
        self._patchers = [
            mock.patch.object(dashboard, 'local_user_enabled', return_value=True),
            mock.patch.object(dashboard, 'local_user_exists', return_value=False),
            mock.patch.object(p0_history, '_ingest', return_value={'read': 0, 'offset': None}),
        ]
        for patcher in self._patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = dashboard.app.test_client()
        with self.client.session_transaction() as session:
            session['user'] = 'missions_admin'
            session['auth_type'] = 'local'

    def _restore_runtime(self):
        if self.runtime_original is None:
            try:
                os.remove(self.runtime)
            except OSError:
                pass
        else:
            os.makedirs(os.path.dirname(self.runtime), exist_ok=True)
            with open(self.runtime, 'w', encoding='utf-8') as handle:
                handle.write(self.runtime_original)

    def _write_runtime(self, missions):
        os.makedirs(os.path.dirname(self.runtime), exist_ok=True)
        with open(self.runtime, 'w', encoding='utf-8') as handle:
            handle.write('core=1\nhistory=1\nmissions=%d\n' % (1 if missions else 0))

    def _clear_missions(self):
        with p0_core._connect(self.db) as conn:
            conn.execute('DELETE FROM mission_results')
            for key, value in self._saved_settings.items():
                if value is None:
                    conn.execute('DELETE FROM settings WHERE key=?', (key,))
                else:
                    conn.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',
                                 (key, value))

    def _insert_rows(self):
        with p0_core._connect(self.db) as conn:
            conn.executemany(
                'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                'distance,time,reason,ts,season_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                self.ROWS)

    def _missions(self, query=''):
        response = self.client.get('/api/p0/missions' + query)
        self.assertEqual(200, response.status_code, response.get_json())
        return response.get_json()

    def test_empty_database_returns_zero_summary(self):
        self._write_runtime(True)
        payload = self._missions()
        self.assertIs(True, payload['success'])
        self.assertIs(True, payload['module_enabled'])
        self.assertEqual({
            'total': 0, 'completed': 0, 'failed': 0, 'earned': 0,
            'avg_stars': 0, 'avg_distance': 0, 'drivers': 0,
        }, payload['summary'])
        self.assertEqual([], payload['top_drivers'])
        self.assertEqual([], payload['missions'])
        self.assertIsNone(payload['season_id'])
        self.assertIs(False, payload['pending_restart'])

    def test_pending_restart_and_season_validation(self):
        with p0_core._connect(self.db) as conn:
            conn.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)",
                         ('modules_pending_restart', '1'))
        self.assertIs(True, self._missions()['pending_restart'])
        for query in ('?season_id=abc', '?season_id=0', '?season_id=-1', '?season_id=1.5', '?season_id='):
            with self.subTest(query=query):
                response = self.client.get('/api/p0/missions' + query)
                self.assertEqual(400, response.status_code, response.get_json())
                body = response.get_json()
                self.assertIs(False, body['success'])
                self.assertTrue(body['error'])

    def test_anonymous_gets_401_and_viewer_gets_200(self):
        anonymous = dashboard.app.test_client()
        response = anonymous.get('/api/p0/missions')
        self.assertEqual(401, response.status_code, response.get_json())
        with p0_core._connect(self.db) as conn:
            conn.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)",
                         ('role:missions_viewer', 'viewer'))
        viewer = dashboard.app.test_client()
        with viewer.session_transaction() as session:
            session['user'] = 'missions_viewer'
            session['auth_type'] = 'local'
        response = viewer.get('/api/p0/missions')
        self.assertEqual(200, response.status_code, response.get_json())

    def test_invalid_mission_events_are_ignored(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'missions.db')
            p0_core._init_db(db)
            base = {'pid': 1, 'name': 'P1', 'format': 'taxi', 'tariff': 'comfort',
                    'score': 100, 'stars': 5, 'distance': 1500, 'time': 95,
                    'reason': 'completed'}
            bad = [
                {'score': -1}, {'score': 5001}, {'score': 'bad'}, {'score': 100.5},
                {'stars': 6}, {'stars': -1}, {'stars': 'bad'}, {'stars': 4.5},
                {'distance': -1}, {'distance': 50001}, {'distance': 'bad'},
                {'time': -1}, {'time': 'bad'},
            ]
            with p0_core._connect(db) as conn:
                for override in bad:
                    data = dict(base, **override)
                    p0_history._process_event(conn, {
                        'ts': 1000, 'type': 'mission_complete', 'data': data})
                for override in ({'score': 0, 'stars': 0, 'distance': 0, 'time': 0},
                                 {'score': 5000, 'stars': 5, 'distance': 50000, 'time': 3600}):
                    data = dict(base, **override)
                    p0_history._process_event(conn, {
                        'ts': 1000, 'type': 'mission_complete', 'data': data})
            with p0_core._connect(db) as conn:
                rows = conn.execute(
                    'SELECT score,stars,distance,time FROM mission_results ORDER BY id').fetchall()
            self.assertEqual([(0, 0, 0.0, 0.0), (5000, 5, 50000.0, 3600.0)],
                             [(row['score'], row['stars'], row['distance'], row['time'])
                              for row in rows])

    def test_completed_zero_score_counts_as_completed(self):
        self._write_runtime(True)
        with p0_core._connect(self.db) as conn:
            conn.execute(
                'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                'distance,time,reason,ts,season_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                (9, 'zerodmg', 'delivery', 'cargo', 0, 4, 800.0, 200, 'completed', 6000, 1))
        payload = self._missions()
        self.assertEqual({
            'total': 1, 'completed': 1, 'failed': 0, 'earned': 0,
            'avg_stars': 4.0, 'avg_distance': 800.0, 'drivers': 1,
        }, payload['summary'])

    def test_summary_top_drivers_and_latest_missions(self):
        self._write_runtime(True)
        self._insert_rows()
        payload = self._missions()
        self.assertEqual({
            'total': 5, 'completed': 4, 'failed': 1, 'earned': 1062,
            'avg_stars': 3.2, 'avg_distance': 1340.0, 'drivers': 3,
        }, payload['summary'])
        self.assertEqual([1, 2, 3], [row['pid'] for row in payload['top_drivers']])
        self.assertEqual(762, payload['top_drivers'][0]['score'])
        self.assertEqual(2, payload['top_drivers'][0]['missions'])
        self.assertEqual(4.5, payload['top_drivers'][0]['avg_stars'])
        self.assertEqual(5, len(payload['missions']))
        self.assertEqual(5000, payload['missions'][0]['ts'])
        self.assertEqual('other', payload['missions'][0]['name'])
        self.assertIsNone(payload['season_id'])

        limited = self._missions('?limit=2')
        self.assertEqual(2, len(limited['missions']))
        self.assertEqual([5000, 4000], [row['ts'] for row in limited['missions']])

    def test_limit_clamps_to_default_range_and_keeps_summary(self):
        self._write_runtime(True)
        rows = [
            ((i % 5) + 1, 'P%d' % i, 'taxi', 'econom', i % 7, i % 6,
             100 + i, 60 + i, 'completed', 1000 + i, 1)
            for i in range(205)
        ]
        with p0_core._connect(self.db) as conn:
            conn.executemany(
                'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                'distance,time,reason,ts,season_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                rows)
        cases = (
            ('', 50), ('?limit=', 50), ('?limit=abc', 50), ('?limit=1.5', 50),
            ('?limit=0', 1), ('?limit=-1', 1), ('?limit=1', 1),
            ('?limit=2', 2), ('?limit=200', 200), ('?limit=999', 200),
        )
        first_payload = None
        for query, expected in cases:
            with self.subTest(query=query):
                payload = self._missions(query)
                self.assertEqual(expected, len(payload['missions']))
                self.assertEqual(1000 + 204, payload['missions'][0]['ts'])
                self.assertEqual(205, payload['summary']['total'])
                if first_payload is None:
                    first_payload = payload
                self.assertEqual(first_payload['summary'], payload['summary'])
                self.assertEqual(first_payload['top_drivers'], payload['top_drivers'])

    def test_xss_strings_round_trip_through_api(self):
        self._write_runtime(True)
        name = '<img src=x onerror=alert(1)>'
        reason = '"><script>alert(2)</script>'
        tariff = '"><script>alert(3)</script>'
        with p0_core._connect(self.db) as conn:
            conn.execute(
                'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                'distance,time,reason,ts,season_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                (7, name, 'taxi', tariff, 10, 5, 100.0, 60, reason, 9000, 1))
        response = self.client.get('/api/p0/missions')
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertEqual('application/json', response.mimetype)
        payload = response.get_json()
        mission = next(row for row in payload['missions'] if row['ts'] == 9000)
        self.assertEqual(name, mission['name'])
        self.assertEqual(reason, mission['reason'])
        self.assertEqual(tariff, mission['tariff'])

    def test_module_enabled_handles_missing_empty_and_broken_runtime(self):
        try:
            os.remove(self.runtime)
        except OSError:
            pass
        self.assertIs(True, self._missions()['module_enabled'])
        for content, expected in (
            ('', True),
            ('# comment\n\ngarbage\nmissions=maybe\nmissions=\ncore=1\n', True),
            ('core=1\nmissions=0\nbroken-line\n', False),
            ('core=1\nmissions=1\n', True),
        ):
            with self.subTest(content=content):
                os.makedirs(os.path.dirname(self.runtime), exist_ok=True)
                with open(self.runtime, 'w', encoding='utf-8') as handle:
                    handle.write(content)
                payload = self._missions()
                self.assertIs(expected, payload['module_enabled'])
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.object(p0_modules, '_module_runtime_path', return_value=directory):
                payload = self._missions()
                self.assertIs(True, payload['module_enabled'])

    def test_season_filter_scopes_summary_and_rows(self):
        self._write_runtime(True)
        self._insert_rows()
        payload = self._missions('?season_id=1')
        self.assertEqual(1, payload['season_id'])
        self.assertEqual({
            'total': 4, 'completed': 3, 'failed': 1, 'earned': 862,
            'avg_stars': 2.8, 'avg_distance': 1300.0, 'drivers': 3,
        }, payload['summary'])
        self.assertEqual({1, 2, 3}, {row['pid'] for row in payload['top_drivers']})
        self.assertTrue(all(row['season_id'] == 1 for row in payload['missions']))

        empty = self._missions('?season_id=99')
        self.assertEqual(0, empty['summary']['total'])
        self.assertEqual([], empty['missions'])
        self.assertEqual(99, empty['season_id'])

    def test_module_enabled_reflects_missions_runtime_flag(self):
        self._write_runtime(False)
        self.assertIs(False, self._missions()['module_enabled'])
        self._write_runtime(True)
        self.assertIs(True, self._missions()['module_enabled'])

    def test_rendered_page_has_work_tab_and_no_missions_checkbox(self):
        with mock.patch.object(dashboard, 'user_role', return_value='admin'):
            html = self.client.get('/').get_data(as_text=True)
        self.assertIn('id="nav-tab-missions"', html)
        self.assertIn('id="pane-missions"', html)
        self.assertNotIn('ev-missions-enabled', html)

    def test_events_pool_has_no_missions_enabled(self):
        cfg, _vehicles = dashboard._build_events_pool_config([])
        self.assertNotIn('missions_enabled', cfg)
        with tempfile.TemporaryDirectory() as temp:
            pool_path = os.path.join(temp, 'pool_config.json')
            settings_path = os.path.join(temp, 'settings.txt')
            with open(pool_path, 'w', encoding='utf-8') as handle:
                json.dump({'missions_enabled': False, 'language': 'en'}, handle)
            with mock.patch.object(dashboard, 'EVENTS_POOL_CFG_PATH', pool_path), \
                    mock.patch.object(dashboard, 'EVENTS_SETTINGS_PATH', settings_path):
                legacy, _vehicles = dashboard._build_events_pool_config([])
                self.assertNotIn('missions_enabled', legacy)
                dashboard.write_events_settings_file(legacy)
            with open(settings_path, encoding='utf-8') as handle:
                self.assertNotIn('missions_enabled', handle.read())
        events_api_path = ROOT / 'dashboard' / 'events_api.py'
        self.assertNotIn('missions_enabled', events_api_path.read_text(encoding='utf-8'))


class MissionsMissingTableTests(unittest.TestCase):
    def test_missing_mission_table_returns_empty_payload(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'empty.db')
            app = Flask(__name__)
            p0_history.register_history_routes(app, _Runtime(db))
            response = app.test_client().get('/api/p0/missions')
            self.assertEqual(200, response.status_code, response.get_json())
            payload = response.get_json()
            self.assertEqual(0, payload['summary']['total'])
            self.assertEqual([], payload['top_drivers'])
            self.assertEqual([], payload['missions'])
            self.assertIs(True, payload['module_enabled'])
            self.assertIs(False, payload['pending_restart'])


class MissionsMarkupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = INDEX_HTML.read_text(encoding='utf-8')
        cls.p0 = read_asset('js/p0.js')
        cls.events = read_asset('js/app-events.js')
        cls.css = read_asset('css/p0.css')
        start = cls.html.index('id="pane-missions"')
        cls.pane = cls.html[start:cls.html.index('id="pane-system"', start)]

    def test_nav_tab_and_pane_are_wired(self):
        self.assertEqual(1, self.html.count('id="nav-tab-missions"'))
        self.assertIn('data-tab="missions"', self.html)
        self.assertIn('aria-controls="pane-missions"', self.html)
        self.assertIn('data-i18n="nav.missions"', self.html)
        self.assertIn('id="pane-missions"', self.pane)
        self.assertIn('role="tabpanel"', self.pane)
        self.assertIn('class="page-title"', self.pane)
        for element_id in ('p0-missions-refresh', 'p0-missions-module-off',
                           'p0-missions-settings', 'p0-missions-config-readonly',
                           'p0-missions-config-save', 'p0-missions-config-retry',
                           'p0-missions-offer-timeout', 'p0-missions-active-timeout',
                           'p0-missions-module-off-text', 'p0-missions-module-off-pending',
                           'p0-missions-module-off-saved', 'p0-missions-open-modules',
                           'p0-missions-kpis', 'p0-missions-body',
                           'p0-missions-top-body', 'p0-missions-note'):
            with self.subTest(element_id=element_id):
                self.assertIn('id="%s"' % element_id, self.pane)
        self.assertIn('id="p0-missions-open-modules"', self.pane)
        self.assertIn("switchNavTab('modules')", self.pane)
        self.assertIn('id="p0-missions-kpis" aria-live="polite"', self.pane)
        self.assertIn('<tbody id="p0-missions-body" data-i18n-skip>', self.pane)
        self.assertIn('<tbody id="p0-missions-top-body" data-i18n-skip>', self.pane)
        self.assertIn(
            'Модуль «Соло-миссии» выключен. Включите его во вкладке «Модули», '
            'затем перезапустите сервер и переподключите клиентов.', self.pane)

    def test_race_settings_no_longer_has_missions_checkbox(self):
        self.assertNotIn('ev-missions-enabled', self.html)
        self.assertNotIn('ev-missions-settings-card', self.html)
        self.assertNotIn('ev-missions-enabled', self.events)
        self.assertNotIn('missions_enabled', self.events)

    def test_script_loads_api_and_localizes_module_and_bulk(self):
        self.assertIn("'/api/p0/missions?limit=50'", self.p0)
        self.assertIn("missions: 'Соло-миссии'", self.p0)
        self.assertIn('missions-retry', self.p0)
        self.assertIn('p0InitMissionsTab', self.p0)
        self.assertIn('p0RenderMissions', self.p0)
        self.assertIn('p0MissionTime', self.p0)
        self.assertIn('p0ModuleLabel', self.p0)
        self.assertIn('p0PlayerLink(name, pid)', self.p0)
        self.assertIn('state.missionsError', self.p0)
        self.assertIn("setAttribute('aria-busy', 'true')", self.p0)
        self.assertNotIn('.observe(pane,', self.p0)
        self.assertIn("if (tabId === 'missions' && window.P0) { window.P0.onShowMissions(); }",
                      read_asset('js/app-core.js'))
        self.assertIn('#pane-missions tbody[data-p0-mobile]', self.css)
        self.assertIn('#pane-missions tbody[data-p0-mobile] > tr > td:nth-child(9)::before',
                      self.css)
        self.assertIn('#pane-missions', self.css)

    def test_missions_render_escapes_fields_and_module_banner(self):
        start = self.p0.index('function p0RenderMissionsModuleState()')
        end = self.p0.index('function p0LoadMissions()', start)
        block = self.p0[start:end]
        for line in (
            "'<td><span class=\"p0-truncate\" title=\"' + p0Esc(name) + '\">' + nameCell + '</span></td>' +",
            "'<td>' + p0Esc(p0MissionFormatLabel(mission.format)) + '</td>' +",
            "'<td>' + p0Esc(p0MissionTariffLabel(mission.tariff)) + '</td>' +",
            "'<td>' + p0Esc(p0MissionReasonLabel(mission.reason)) + '</td>' +",
            "'<td class=\"p0-mono\">' + p0Esc(p0MissionDistance(mission.distance)) + '</td>' +",
            "'<td class=\"p0-mono p0-nowrap\">' + p0Esc(p0MissionTime(mission.time)) + '</td>' +",
        ):
            with self.subTest(line=line):
                self.assertIn(line, block)
        self.assertIn("var nameCell = pid !== '' ? p0PlayerLink(name, pid) : p0Esc(name);", block)
        player_link = self.p0[self.p0.index('function p0PlayerLink('):
                             self.p0.index('function p0CardNameEq(', self.p0.index('function p0PlayerLink('))]
        self.assertIn('p0Esc(pid)', player_link)
        self.assertIn("p0Esc(name || '\u2014')", player_link)
        for line in (
            'banner.hidden = !disabled;',
            'pending.hidden = !(disabled && state.missionsPendingRestart === true);',
            'saved.hidden = !(disabled && hasData);',
            "text.textContent = p0T('Модуль «Соло-миссии» выключен.",
            "pending.textContent = p0T('Изменения модуля вступят в силу",
            "saved.textContent = p0T('Показана сохранённая статистика.');",
        ):
            with self.subTest(banner_line=line):
                self.assertIn(line, block)

    @unittest.skipUnless(shutil.which('node'), 'node is required')
    def test_missions_render_in_node_escapes_xss_and_toggles_banner(self):
        source = self.p0.replace(
            'window.P0 = {',
            'window.P0 = {\n    _renderMissions: p0RenderMissions,\n'
            '    _renderMissionsModuleState: p0RenderMissionsModuleState,', 1)
        self.assertIn('_renderMissions: p0RenderMissions', source)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'p0.js').write_text(source, encoding='utf-8')
            (root / 'run.js').write_text("""
const fs = require('fs')
const assert = require('assert')
const elements = {}
function el(id) {
  if (!elements[id]) elements[id] = { innerHTML: '', textContent: '', hidden: false }
  return elements[id]
}
global.document = {
  readyState: 'loading',
  documentElement: { lang: 'ru' },
  addEventListener: function () {},
  getElementById: el
}
global.window = {}
eval(fs.readFileSync(process.argv[2], 'utf8'))
const P0 = window.P0
const state = P0._state
state.missionsError = null
state.missionsSummary = { total: 2, completed: 1, failed: 1, earned: 10,
  avg_stars: 5, drivers: 1, avg_distance: 100 }
state.missions = [
  { id: 1, ts: 1700000000, pid: 7, name: '<img src=x onerror=alert(1)>',
    format: 'taxi', tariff: '"><script>alert(2)</script>', score: 10, stars: 5,
    distance: 100, time: 60, reason: '"><script>alert(3)</script>' },
  { id: 2, ts: 1700000001, pid: '', name: '"><script>alert(4)</script>',
    format: 'x', tariff: 'x', score: 1, stars: 1, distance: 0, time: 0,
    reason: 'completed' }
]
state.missionsTop = [
  { pid: 7, name: '"><img src=x onerror=alert(5)>', missions: 1, score: 10,
    avg_stars: 5 }
]
state.missionsModuleEnabled = true
state.missionsPendingRestart = false
P0._renderMissions()
const body = el('p0-missions-body').innerHTML
const top = el('p0-missions-top-body').innerHTML
assert.ok(!body.includes('<img'), body)
assert.ok(!body.includes('<script'), body)
assert.ok(!top.includes('<img'), top)
assert.ok(!top.includes('<script'), top)
assert.ok(body.includes('&lt;img src=x onerror=alert(1)&gt;'), body)
assert.ok(body.includes('&quot;&gt;&lt;script&gt;alert(4)&lt;/script&gt;'), body)
assert.ok(top.includes('&quot;&gt;&lt;img src=x onerror=alert(5)&gt;'), top)
const banner = el('p0-missions-module-off')
const text = el('p0-missions-module-off-text')
const pending = el('p0-missions-module-off-pending')
const saved = el('p0-missions-module-off-saved')
state.missionsModuleEnabled = false
state.missionsPendingRestart = false
state.missionsSummary = { total: 0 }
P0._renderMissionsModuleState()
assert.strictEqual(banner.hidden, false)
assert.strictEqual(pending.hidden, true)
assert.strictEqual(saved.hidden, true)
assert.ok(text.textContent.includes('Соло-миссии'))
state.missionsSummary = { total: 2 }
P0._renderMissionsModuleState()
assert.strictEqual(banner.hidden, false)
assert.strictEqual(saved.hidden, false)
assert.ok(saved.textContent.includes('Показана сохранённая статистика.'))
state.missionsPendingRestart = true
P0._renderMissionsModuleState()
assert.strictEqual(pending.hidden, false)
assert.ok(pending.textContent.includes('после перезапуска сервера'))
assert.strictEqual(saved.hidden, false)
state.missionsModuleEnabled = true
P0._renderMissionsModuleState()
assert.strictEqual(banner.hidden, true)
assert.strictEqual(pending.hidden, true)
assert.strictEqual(saved.hidden, true)
""", encoding='utf-8')
            result = subprocess.run(
                ['node', str(root / 'run.js'), str(root / 'p0.js')],
                capture_output=True, encoding='utf-8', timeout=15)
            self.assertEqual(0, result.returncode, result.stderr)

    def test_missions_config_ui_validates_and_preserves_hidden_overrides(self):
        start = self.p0.index('function p0SaveMissionsConfig(')
        end = self.p0.index('function p0InitMissionsTab', start)
        block = self.p0[start:end]
        for line in (
            "var existing = (state.missionsConfig && state.missionsConfig.class_overrides) || {};",
            "overrides[String(key).toLowerCase()] = existing[key];",
            "var key = String(model).toLowerCase();",
            'delete overrides[key]',
            'el.checkValidity()',
            'Math.floor(value) === value',
            'if (taxiBoxEl) taxiBoxEl.removeAttribute(\'aria-invalid\');',
            "setAttribute('aria-invalid', 'true')",
            "'Не удалось прочитать список модов — ручные классы сохранены.'",
        ):
            with self.subTest(line=line):
                self.assertIn(line, self.p0 if line.startswith("'Не удалось") else block)
        self.assertIn("state.missionsModScanError = !!(data && data.mod_scan_error);", self.p0)
        self.assertIn("else if (action === 'missions-config-retry')", self.p0)
        self.assertIn('id="p0-missions-config-readonly"', self.pane)
        self.assertIn('Только просмотр: роли viewer недоступно изменение настроек работы.', self.pane)

    def test_i18n_keys_present_in_all_locales(self):
        dictionaries = {
            code: json.loads((I18N_DIR / (code + '.json')).read_text(encoding='utf-8'))
            for code in LOCALES
        }
        for key in NEW_KEYS:
            for code in LOCALES:
                with self.subTest(locale=code, key=key):
                    self.assertIn(key, dictionaries[code])
                    self.assertTrue(dictionaries[code][key].strip())
        for code in LOCALES:
            with self.subTest(locale=code):
                self.assertNotIn('Соло-миссии (такси и доставка)', dictionaries[code])


if __name__ == '__main__':
    unittest.main()
