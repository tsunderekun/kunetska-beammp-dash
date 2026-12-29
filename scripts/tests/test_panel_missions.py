"""Work (solo missions) tab: API summary/history, module flag, markup and i18n."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from flask import Flask

from scripts.tests.dashboard_fixture import app as dashboard
from scripts.dashboard_assets import read_asset
from dashboard import p0_core
from dashboard import p0_history


ROOT = Path(__file__).resolve().parents[2]
INDEX_HTML = ROOT / 'dashboard' / 'templates' / 'index.html'
I18N_DIR = ROOT / 'dashboard' / 'static' / 'i18n'
LOCALES = ('ru', 'en', 'de', 'es', 'fr', 'pl', 'pt-br')

NEW_KEYS = (
    'Соло-миссии',
    'Соло-миссии: такси и доставка',
    'Модуль «Соло-миссии» выключен. Включите его во вкладке «Модули».',
    'Открыть «Модули»',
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

        with p0_core._connect(self.db) as conn:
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
                           'p0-missions-module-off-text', 'p0-missions-open-modules',
                           'p0-missions-kpis', 'p0-missions-body',
                           'p0-missions-top-body', 'p0-missions-note'):
            with self.subTest(element_id=element_id):
                self.assertIn('id="%s"' % element_id, self.pane)
        self.assertIn('id="p0-missions-open-modules"', self.pane)
        self.assertIn("switchNavTab('modules')", self.pane)

    def test_race_settings_no_longer_has_missions_checkbox(self):
        self.assertNotIn('ev-missions-enabled', self.html)
        self.assertNotIn('ev-missions-settings-card', self.html)
        self.assertNotIn('ev-missions-enabled', self.events)
        self.assertNotIn('missions_enabled', self.events)

    def test_script_loads_api_and_localizes_module_and_bulk(self):
        self.assertIn("'/api/p0/missions?limit=50'", self.p0)
        self.assertIn('missions: p0T(', self.p0)
        self.assertIn('missions-retry', self.p0)
        self.assertIn('p0InitMissionsTab', self.p0)
        self.assertIn('p0RenderMissions', self.p0)
        self.assertIn('#pane-missions', self.css)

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


if __name__ == '__main__':
    unittest.main()
