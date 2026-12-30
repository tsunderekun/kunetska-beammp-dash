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
    'Время на погрузку/выгрузку истекло',
    'Пассажир ушёл',
    'Груз уничтожен',
    'м',
    'Только просмотр: роли viewer недоступно изменение настроек работы.',
    'Проверьте таймауты: целое число в допустимых пределах.',
    'Не удалось прочитать список модов — ручные классы сохранены.',
    'Тарифы, штрафы и таймеры',
    'Множитель тарифов',
    'Порог урона такси, %',
    'Кулдаун резких манёвров, сек',
    'Таймер погрузки/выгрузки, сек',
    'Доп. время на маршрут, сек',
    'Окно рейтинга, миссий',
    'Дополнительное время на подачу (grace), сек',
    'Удержание за опоздание, %',
    'Бесплатное ожидание, сек',
    'Плата за ожидание, ₽/сек',
    'Макс. бонус за рейтинг, %',
    'Макс. бонус за вес груза, %',
    'Редкие события и цепочки',
    'Редкие события',
    'Мульти-стопы',
    'Цепочка заказов',
    'Шанс неявки, %',
    'Шанс смены адреса, %',
    'Шанс мульти-стопа, %',
    'Действует при включённом переключателе «Редкие события».',
    'Действует при включённом переключателе «Мульти-стопы».',
    'Есть несохранённые изменения — сначала сохраните настройки.',
    'Проверьте числовые настройки: значения в допустимых пределах.',
    'Штрафы',
    'Штрафы:',
    'Урон',
    'Резкое вождение',
    'Опоздание к подаче',
    'Нет штрафов',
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
        for query in ('?season_id=abc', '?season_id=0', '?season_id=-1', '?season_id=1.5',
                      '?season_id=', '?season_id=9223372036854775808',
                      '?season_id=999999999999999999999999'):
            with self.subTest(query=query):
                response = self.client.get('/api/p0/missions' + query)
                self.assertEqual(400, response.status_code, response.get_json())
                body = response.get_json()
                self.assertIs(False, body['success'])
                self.assertTrue(body['error'])
        response = self.client.get('/api/p0/missions?season_id=9223372036854775807')
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertEqual(9223372036854775807, response.get_json()['season_id'])
        response = self.client.get('/api/p0/leaderboard?season_id=9223372036854775808')
        self.assertEqual(400, response.status_code, response.get_json())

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

    def test_schema_migrates_old_mission_results_with_penalties(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'old.db')
            with p0_core._connect(db) as conn:
                conn.execute('''CREATE TABLE mission_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, pid INTEGER NOT NULL, name TEXT,
                    format TEXT, tariff TEXT, score INTEGER DEFAULT 0, stars INTEGER DEFAULT 0,
                    distance REAL DEFAULT 0, time REAL, reason TEXT, ts INTEGER,
                    season_id INTEGER)''')
                conn.execute(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                    (1, 'old', 'taxi', 'econom', 100, 5, 1000.0, 60, 'completed', 1000, 1))
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                columns = {row['name'] for row in conn.execute('PRAGMA table_info(mission_results)')}
                row = conn.execute(
                    'SELECT penalties FROM mission_results WHERE name=?', ('old',)).fetchone()
            self.assertIn('penalties', columns)
            self.assertEqual('', row['penalties'])

    def test_init_db_is_idempotent(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'idempotent.db')
            p0_core._init_db(db)
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                columns = {row['name'] for row in conn.execute(
                    'PRAGMA table_info(mission_results)')}
            self.assertIn('penalties', columns)

    def test_old_table_without_penalties_reads_empty_fallback(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'legacy.db')
            with p0_core._connect(db) as conn:
                conn.execute('''CREATE TABLE mission_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, pid INTEGER NOT NULL, name TEXT,
                    format TEXT, tariff TEXT, score INTEGER DEFAULT 0, stars INTEGER DEFAULT 0,
                    distance REAL DEFAULT 0, time REAL, reason TEXT, ts INTEGER,
                    season_id INTEGER)''')
                conn.execute(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                    (1, 'legacy', 'taxi', 'econom', 100, 5, 1000.0, 60, 'completed', 1000, 1))
            app = Flask(__name__)
            p0_history.register_history_routes(app, _Runtime(db))
            response = app.test_client().get('/api/p0/missions')
            self.assertEqual(200, response.status_code, response.get_json())
            payload = response.get_json()
            self.assertEqual(1, payload['summary']['total'])
            self.assertEqual('', payload['missions'][0]['penalties'])

    def test_insert_into_migrated_old_table(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'migrated.db')
            with p0_core._connect(db) as conn:
                conn.execute('''CREATE TABLE mission_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, pid INTEGER NOT NULL, name TEXT,
                    format TEXT, tariff TEXT, score INTEGER DEFAULT 0, stars INTEGER DEFAULT 0,
                    distance REAL DEFAULT 0, time REAL, reason TEXT, ts INTEGER,
                    season_id INTEGER)''')
                conn.execute(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                    (1, 'old', 'taxi', 'econom', 100, 5, 1000.0, 60, 'completed', 1000, 1))
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                p0_history._process_event(conn, {
                    'ts': 2000, 'type': 'mission_complete',
                    'data': {'pid': 2, 'name': 'new', 'format': 'taxi',
                             'tariff': 'econom', 'score': 100, 'stars': 5,
                             'distance': 1000, 'time': 60, 'reason': 'completed',
                             'penalties': 'late_pickup:15%'}})
            with p0_core._connect(db) as conn:
                rows = conn.execute(
                    'SELECT name,penalties FROM mission_results ORDER BY id').fetchall()
            self.assertEqual([('old', ''), ('new', 'late_pickup:15%')],
                             [(row['name'], row['penalties']) for row in rows])

    def test_read_from_db_sanitizes_penalties_and_broken_numbers(self):
        self._write_runtime(True)
        with p0_core._connect(self.db) as conn:
            conn.execute(
                'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                'distance,time,reason,ts,season_id,penalties) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                (1, 'late', 'taxi', 'econom', 100, 5, 1000.0, 60, 'completed', 7100, 1,
                 'late_pickup:15%;damage:.;damage:1..2;bad<script>;harsh:0.5'))
            conn.execute(
                'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                'distance,time,reason,ts,season_id,penalties) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                (2, 'broken', 'taxi', 'econom', 100, 5, 1000.0, 60, 'completed', 7101, 1,
                 'late_pickup:15%;damage:.;damage:1..2'))
        payload = self._missions()
        by_ts = {row['ts']: row for row in payload['missions']}
        self.assertEqual('late_pickup:15%;harsh:0.5', by_ts[7100]['penalties'])
        self.assertEqual('late_pickup:15%', by_ts[7101]['penalties'])

    def test_mission_complete_sanitizes_penalties(self):
        missing = object()
        cases = (
            (missing, ''),
            (None, ''),
            (123, ''),
            (['damage:5'], ''),
            ('', ''),
            ('damage:5;harsh:0.5', 'damage:5;harsh:0.5'),
            ('late_pickup:15%', 'late_pickup:15%'),
            ('late_pickup:15%;damage:5', 'late_pickup:15%;damage:5'),
            (' damage:5 ; harsh:0.5 ', 'damage:5;harsh:0.5'),
            ('damage:5;;harsh:0.5;', 'damage:5;harsh:0.5'),
            ('damage:5;<script>alert(1)</script>;harsh:0.5', 'damage:5;harsh:0.5'),
            ('damage:5;DROP TABLE x;harsh:0.5', 'damage:5;harsh:0.5'),
            ('damage:5;"onmouseover=alert(1)', 'damage:5'),
            ('damage:.;harsh:1..2', ''),
            ('damage:.', ''),
            ('damage:1..2', ''),
            ('damage:', ''),
            ('late_pickup:15%%', ''),
            ('late_pickup:.5%', ''),
            ('1damage:5', ''),
            ('damage:5;' + 'x' * 200, 'damage:5'),
            ('x' * 300, ''),
            (';'.join(['damage:5'] * 30), ''),
        )
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'penalties.db')
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                for index, (raw, _expected) in enumerate(cases):
                    data = {'pid': index + 1, 'name': 'P%d' % index,
                            'format': 'taxi', 'tariff': 'econom', 'score': 100,
                            'stars': 5, 'distance': 1000, 'time': 60,
                            'reason': 'completed'}
                    if raw is not missing:
                        data['penalties'] = raw
                    p0_history._process_event(conn, {
                        'ts': 1000 + index, 'type': 'mission_complete', 'data': data})
            with p0_core._connect(db) as conn:
                rows = conn.execute(
                    'SELECT penalties FROM mission_results ORDER BY id').fetchall()
            self.assertEqual([expected for _raw, expected in cases],
                             [row['penalties'] for row in rows])

    def test_latest_missions_return_penalties_and_default_empty(self):
        self._write_runtime(True)
        with p0_core._connect(self.db) as conn:
            conn.execute(
                'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                'distance,time,reason,ts,season_id,penalties) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                (1, 'withpen', 'delivery', 'cargo', 250, 4, 1000.0, 90,
                 'completed', 7000, 1, 'damage:5;harsh:0.5'))
            conn.execute(
                'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                'distance,time,reason,ts,season_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                (2, 'old', 'taxi', 'econom', 100, 5, 900.0, 60, 'completed', 7001, 1))
        payload = self._missions()
        by_ts = {row['ts']: row for row in payload['missions']}
        self.assertEqual('damage:5;harsh:0.5', by_ts[7000]['penalties'])
        self.assertEqual('', by_ts[7001]['penalties'])
        self.assertEqual(2, payload['summary']['total'])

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

    def test_top_drivers_group_by_name_when_pid_is_reused(self):
        self._write_runtime(True)
        with p0_core._connect(self.db) as conn:
            conn.executemany(
                'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                'distance,time,reason,ts,season_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                (
                    (5, 'Alice', 'taxi', 'econom', 100, 4, 1000, 60, 'completed', 1000, 1),
                    (5, 'Bob', 'taxi', 'econom', 200, 5, 1000, 60, 'completed', 2000, 1),
                    (9, None, 'taxi', 'econom', 40, 3, 1000, 60, 'completed', 3000, 1),
                ))
        payload = self._missions('?season_id=1')
        self.assertEqual(3, payload['summary']['total'])
        self.assertEqual(3, payload['summary']['drivers'])
        self.assertEqual({'Alice': 100, 'Bob': 200, '9': 40},
                         {row['name']: row['score'] for row in payload['top_drivers']})
        self.assertEqual(3, len(payload['top_drivers']))
        self.assertEqual({'Alice': 5, 'Bob': 5, '9': 9},
                         {row['name']: row['pid'] for row in payload['top_drivers']})

    def test_season_points_group_by_name_and_fallback(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'seasons.db')
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                conn.execute("INSERT INTO seasons(id,name,active) VALUES(1,'S1',1)")
                conn.execute(
                    "INSERT INTO races(id,format,track,started_at,ended_at,season_id) "
                    "VALUES('r1','sprint','Test',100,200,1)")
                conn.execute(
                    "INSERT INTO race_results(race_id,pid,name,place,score) "
                    "VALUES('r1',7,'Alice',1,50)")
                conn.executemany(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                    (
                        (5, 'Alice', 'taxi', 'econom', 100, 4, 1000, 60, 'completed', 1000, 1),
                        (5, 'Bob', 'taxi', 'econom', 200, 5, 1000, 60, 'completed', 2000, 1),
                        (9, None, 'taxi', 'econom', 40, 3, 1000, 60, 'completed', 3000, 1),
                    ))
                p0_history._rebuild_season_points(conn, 1)
                rows = {row['name']: [row['pid'], row['points']] for row in conn.execute(
                    'SELECT pid,name,points FROM season_points WHERE season_id=1')}
            self.assertEqual({'Alice': [7, 150], 'Bob': [5, 200], '9': [9, 40]}, rows)
            app = Flask(__name__)
            p0_history.register_history_routes(app, _Runtime(db))
            client = app.test_client()
            board = client.get('/api/p0/leaderboard?season_id=1').get_json()
            self.assertEqual({'Alice': 150, 'Bob': 200, '9': 40},
                             {row['name']: row['points'] for row in board['leaderboard']})
            missions = client.get('/api/p0/missions?season_id=1').get_json()
            self.assertEqual({'Alice': 100, 'Bob': 200, '9': 40},
                             {row['name']: row['score'] for row in missions['top_drivers']})
            self.assertEqual(3, missions['summary']['drivers'])

    def test_old_season_points_schema_migrates_to_name(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'old_seasons.db')
            with p0_core._connect(db) as conn:
                conn.execute('''CREATE TABLE mission_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, pid INTEGER NOT NULL, name TEXT,
                    format TEXT, tariff TEXT, score INTEGER DEFAULT 0, stars INTEGER DEFAULT 0,
                    distance REAL DEFAULT 0, time REAL, reason TEXT, ts INTEGER,
                    season_id INTEGER)''')
                conn.execute(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                    (5, 'OldName', 'taxi', 'econom', 100, 5, 1000.0, 60, 'completed', 1000, 1))
                conn.execute('''CREATE TABLE season_points (
                    season_id INTEGER, pid INTEGER, points INTEGER DEFAULT 0,
                    PRIMARY KEY (season_id, pid))''')
                conn.execute('INSERT INTO season_points(season_id,pid,points) VALUES(1,5,42)')
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                columns = {row['name'] for row in conn.execute(
                    'PRAGMA table_info(season_points)')}
                row = conn.execute(
                    'SELECT season_id,pid,name,points FROM season_points').fetchone()
            self.assertIn('name', columns)
            self.assertEqual((1, 5, 'OldName', 42),
                             (row['season_id'], row['pid'], row['name'], row['points']))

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
        self.assertIn('id="nav-tab-mission-settings"', html)
        self.assertIn('id="pane-mission-settings"', html)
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
    CONFIG_IDS = (
        'p0-missions-settings', 'p0-missions-config-readonly',
        'p0-missions-config-save', 'p0-missions-config-retry',
        'p0-missions-config-refresh', 'p0-missions-config-note',
        'p0-missions-offer-timeout', 'p0-missions-active-timeout',
        'p0-missions-tariff-scale', 'p0-missions-taxi-damage-limit',
        'p0-missions-harsh-cooldown', 'p0-missions-loading-timeout',
        'p0-missions-trip-extra-time', 'p0-missions-rating-window',
        'p0-missions-pickup-grace', 'p0-missions-pickup-late-fee',
        'p0-missions-waiting-free-seconds', 'p0-missions-waiting-pay-per-sec',
        'p0-missions-rating-bonus-max', 'p0-missions-cargo-weight-bonus-max',
        'p0-missions-events-enabled', 'p0-missions-multi-stop-enabled',
        'p0-missions-chaining-enabled', 'p0-missions-no-show-chance',
        'p0-missions-address-change-chance', 'p0-missions-multi-stop-chance',
        'p0-missions-taxi-classes', 'p0-missions-delivery-classes',
        'p0-missions-mod-classes',
    )
    STATS_IDS = (
        'p0-missions-refresh', 'p0-missions-module-off',
        'p0-missions-module-off-text', 'p0-missions-module-off-pending',
        'p0-missions-module-off-saved', 'p0-missions-open-modules',
        'p0-missions-kpis', 'p0-missions-body', 'p0-missions-top-body',
        'p0-missions-note',
    )

    @classmethod
    def setUpClass(cls):
        cls.html = INDEX_HTML.read_text(encoding='utf-8')
        cls.p0 = read_asset('js/p0.js')
        cls.events = read_asset('js/app-events.js')
        cls.core = read_asset('js/app-core.js')
        cls.css = read_asset('css/p0.css')
        start = cls.html.index('<section id="pane-missions"')
        settings_start = cls.html.index('<section id="pane-mission-settings"', start)
        system_start = cls.html.index('<section id="pane-system"', settings_start)
        cls.pane = cls.html[start:settings_start]
        cls.settings_pane = cls.html[settings_start:system_start]

    def test_nav_tab_and_pane_are_wired(self):
        self.assertEqual(1, self.html.count('id="nav-tab-missions"'))
        self.assertEqual(1, self.html.count('id="nav-tab-mission-settings"'))
        self.assertIn('data-tab="missions"', self.html)
        self.assertIn('aria-controls="pane-missions"', self.html)
        self.assertIn('data-i18n="nav.missions"', self.html)
        self.assertIn('data-tab="mission-settings"', self.html)
        self.assertIn('aria-controls="pane-mission-settings"', self.html)
        self.assertIn('data-i18n="nav.mission-settings"', self.html)
        nav_start = self.html.index('<nav class="sidebar-nav"')
        nav = self.html[nav_start:self.html.index('</nav>', nav_start)]
        self.assertLess(nav.index('id="nav-tab-missions"'),
                        nav.index('id="nav-tab-mission-settings"'))
        self.assertLess(nav.index('id="nav-tab-mission-settings"'),
                        nav.index('id="nav-tab-telemetry"'))
        settings_nav = nav[nav.index('id="nav-tab-mission-settings"'):]
        settings_nav = settings_nav[:settings_nav.index('</button>')]
        self.assertIn('onclick="switchNavTab(\'mission-settings\')"', settings_nav)
        self.assertIn('aria-controls="pane-mission-settings"', settings_nav)
        self.assertIn('role="tab"', settings_nav)
        self.assertIn('<line x1="4" y1="21" x2="4" y2="14"/>', settings_nav)

        self.assertIn('id="pane-missions"', self.pane)
        self.assertIn('role="tabpanel"', self.pane)
        self.assertIn('aria-labelledby="nav-tab-missions"', self.pane)
        self.assertIn('class="pane-head"', self.pane)
        self.assertIn('class="page-title"', self.pane)
        for element_id in self.STATS_IDS:
            with self.subTest(stats_id=element_id):
                self.assertIn('id="%s"' % element_id, self.pane)
                self.assertNotIn('id="%s"' % element_id, self.settings_pane)
        for element_id in self.CONFIG_IDS:
            with self.subTest(settings_id=element_id):
                self.assertIn('id="%s"' % element_id, self.settings_pane)
                self.assertNotIn('id="%s"' % element_id, self.pane)
        self.assertIn('id="p0-missions-open-modules"', self.pane)
        self.assertIn("switchNavTab('modules')", self.pane)
        self.assertIn('<th scope="col">Штрафы</th>', self.pane)
        self.assertIn('<td colspan="10">Загрузка…</td>', self.pane)
        self.assertIn('id="p0-missions-kpis" aria-live="polite"', self.pane)
        self.assertIn('<tbody id="p0-missions-body" data-i18n-skip>', self.pane)
        self.assertIn('<tbody id="p0-missions-top-body" data-i18n-skip>', self.pane)
        self.assertIn(
            'Модуль «Соло-миссии» выключен. Включите его во вкладке «Модули», '
            'затем перезапустите сервер и переподключите клиентов.', self.pane)

        self.assertIn('id="pane-mission-settings"', self.settings_pane)
        self.assertIn('role="tabpanel"', self.settings_pane)
        self.assertIn('aria-labelledby="nav-tab-mission-settings"', self.settings_pane)
        self.assertIn('aria-hidden="true"', self.settings_pane)
        self.assertIn('class="pane-head"', self.settings_pane)
        self.assertIn('<h1 class="page-title" data-i18n="Настройки работы">Настройки работы</h1>',
                      self.settings_pane)
        self.assertIn('data-i18n="Тарифы, штрафы и таймеры"', self.settings_pane)
        self.assertIn('data-i18n="Редкие события и цепочки"', self.settings_pane)
        self.assertIn('data-i18n="Настройки работы"', self.settings_pane)
        self.assertIn('data-i18n="Дополнительное время на подачу (grace), сек"', self.settings_pane)
        self.assertNotIn('Дедлайн подачи, сек', self.html)
        self.assertIn('title="Действует при включённом переключателе «Редкие события»."',
                      self.settings_pane)
        self.assertIn('title="Действует при включённом переключателе «Мульти-стопы»."',
                      self.settings_pane)
        self.assertIn('id="p0-missions-config-save"', self.settings_pane)
        self.assertIn('p0-missions-events-enabled', self.settings_pane)
        for element_id, attrs in (
            ('p0-missions-tariff-scale', 'min="0.5" max="2" step="0.01"'),
            ('p0-missions-taxi-damage-limit', 'min="20" max="90" step="1"'),
            ('p0-missions-harsh-cooldown', 'min="1" max="10" step="1"'),
            ('p0-missions-loading-timeout', 'min="10" max="120" step="1"'),
            ('p0-missions-trip-extra-time', 'min="0" max="300" step="1"'),
            ('p0-missions-rating-window', 'min="20" max="500" step="1"'),
            ('p0-missions-pickup-grace', 'min="0" max="120" step="1"'),
            ('p0-missions-pickup-late-fee', 'min="0" max="50" step="1"'),
            ('p0-missions-waiting-free-seconds', 'min="0" max="60" step="1"'),
            ('p0-missions-waiting-pay-per-sec', 'min="0" max="10" step="1"'),
            ('p0-missions-rating-bonus-max', 'min="0" max="25" step="1"'),
            ('p0-missions-cargo-weight-bonus-max', 'min="0" max="25" step="1"'),
            ('p0-missions-no-show-chance', 'min="0" max="50" step="1"'),
            ('p0-missions-address-change-chance', 'min="0" max="50" step="1"'),
            ('p0-missions-multi-stop-chance', 'min="0" max="50" step="1"'),
        ):
            with self.subTest(field=element_id):
                self.assertIn('id="%s"' % element_id, self.settings_pane)
                self.assertIn(attrs, self.settings_pane)
        for element_id in ('p0-missions-events-enabled', 'p0-missions-multi-stop-enabled',
                           'p0-missions-chaining-enabled'):
            with self.subTest(checkbox=element_id):
                self.assertRegex(
                    self.settings_pane,
                    r'<label class="p0-missions-chip" for="%s"><input type="checkbox" id="%s" disabled>'
                    % (element_id, element_id))
        self.assertIn('id="p0-missions-config-readonly" role="status" hidden', self.settings_pane)
        self.assertIn('id="p0-missions-config-save" data-p0-action="missions-config-save"',
                      self.settings_pane)
        self.assertIn('id="p0-missions-config-retry" data-p0-action="missions-config-retry"',
                      self.settings_pane)
        self.assertIn('id="p0-missions-config-note" role="status" aria-live="polite"',
                      self.settings_pane)

    def test_new_locale_key_present_in_all_dictionaries(self):
        expected = {
            'ru': 'Настройки работы',
            'en': 'Work settings',
            'de': 'Arbeitseinstellungen',
            'es': 'Ajustes de trabajo',
            'fr': 'Paramètres du travail',
            'pl': 'Ustawienia pracy',
            'pt-br': 'Configurações de trabalho',
        }
        self.assertEqual(set(LOCALES), set(expected))
        for code in LOCALES:
            with self.subTest(locale=code):
                data = json.loads((I18N_DIR / (code + '.json')).read_text(encoding='utf-8'))
                self.assertEqual(expected[code], data.get('nav.mission-settings'))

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
        self.assertIn('p0MissionPenaltiesText', self.p0)
        self.assertIn("'p0-missions-body': ['Дата:', 'Водитель:', 'Формат:', 'Тариф:', 'Звёзды:', 'Счёт:', 'Дистанция:', 'Время в пути:', 'Итог:', 'Штрафы:']", self.p0)
        self.assertIn('p0ModuleLabel', self.p0)
        self.assertIn('p0PlayerLink(name, pid)', self.p0)
        self.assertIn('state.missionsError', self.p0)
        self.assertIn("setAttribute('aria-busy', 'true')", self.p0)
        self.assertNotIn('.observe(pane,', self.p0)
        self.assertIn("if (tabId === 'missions' && window.P0) { window.P0.onShowMissions(); }",
                      self.core)
        self.assertIn("if (tabId === 'mission-settings' && window.P0) { window.P0.onShowMissionSettings(); }",
                      self.core)
        self.assertIn("else if (activeTab === 'mission-settings' && window.P0) { window.P0.onShowMissionSettings(); }",
                      self.core)
        self.assertIn('onShowMissionSettings: p0OnShowMissionSettings', self.p0)
        on_show_start = self.p0.index('function p0OnShowMissions()')
        on_show_end = self.p0.index('function p0OnShowSystem()', on_show_start)
        on_show = self.p0[on_show_start:on_show_end]
        self.assertIn('function p0OnShowMissionSettings()', on_show)
        mission_show = on_show[:on_show.index('function p0OnShowMissionSettings()')]
        settings_show = on_show[on_show.index('function p0OnShowMissionSettings()'):]
        self.assertIn('return p0LoadMissions();', mission_show)
        self.assertNotIn('p0LoadMissionsConfig', mission_show)
        self.assertIn('return p0LoadMissionsConfig();', settings_show)
        self.assertNotIn('p0LoadMissions();', settings_show)
        init_start = self.p0.index('function p0InitMissionsTab()')
        init_block = self.p0[init_start:self.p0.index('function p0LoadPlayers()', init_start)]
        self.assertIn("$('pane-missions')", init_block)
        self.assertIn("$('pane-mission-settings')", init_block)
        refresh_start = self.p0.index("var missionsRefresh = $('p0-missions-refresh');")
        refresh_block = self.p0[refresh_start:self.p0.index('var analyticsDays', refresh_start)]
        self.assertIn("missionsRefresh.addEventListener('click', function () { p0LoadMissions(); });",
                      refresh_block)
        self.assertIn("var missionsConfigRefresh = $('p0-missions-config-refresh');", refresh_block)
        self.assertIn("missionsConfigRefresh.addEventListener('click', function () { p0LoadMissionsConfig(); });",
                      refresh_block)
        self.assertIn("var missionsSettingsPane = $('pane-mission-settings');", refresh_block)
        self.assertNotIn("$('pane-missions')", refresh_block)
        self.assertIn('p0ApplyReadOnlySurfaces();', self.p0)
        self.assertIn('if (state.missionsConfig) p0RenderMissionsConfig();', self.p0)
        self.assertNotIn('#pane-mission-settings tbody[data-p0-mobile]', self.css)
        self.assertIn('#pane-mission-settings', self.css)
        self.assertIn('p0SetMissionsKpisEmpty', self.p0)
        self.assertIn('#p0-missions-kpis.is-empty', self.css)
        self.assertIn('grid-template-columns: repeat(2, minmax(0, 1fr));', self.css)
        retry_start = self.p0.index("} else if (action === 'missions-retry') {")
        retry_block = self.p0[retry_start:retry_start + 160]
        self.assertIn('p0LoadMissions();', retry_block)
        self.assertNotIn('p0LoadMissionsConfig', retry_block)
        self.assertIn('#pane-missions tbody[data-p0-mobile]', self.css)
        self.assertIn('#pane-missions tbody[data-p0-mobile] > tr > td:nth-child(9)::before',
                      self.css)
        self.assertIn('#pane-missions tbody[data-p0-mobile] > tr > td:nth-child(10)::before',
                      self.css)
        self.assertIn("content: var(--p0-l10, '')", self.css)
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
        for line in (
            "var penalties = p0MissionPenaltiesText(mission.penalties);",
            "p0Esc(p0T('Нет штрафов'))",
            "'>' + p0Esc(penalties) + '</td>';",
            "p0EmptyRow(10, p0T('Миссий пока нет'))",
            'colspan="10"',
        ):
            with self.subTest(penalty_line=line):
                self.assertIn(line, block)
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
    def test_missions_on_show_keeps_stats_and_settings_loads_separate(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'p0.js').write_text(self.p0, encoding='utf-8')
            (root / 'run.js').write_text("""
const fs = require('fs')
const assert = require('assert')
const elements = {}
function ensure(id) {
  if (!elements[id]) {
    elements[id] = {
      id: id, innerHTML: '', textContent: '', value: '', checked: false,
      disabled: false, hidden: false, readOnly: false, min: '', max: '',
      step: '', className: '', attrs: {}, dataset: {}, parentElement: null,
      classList: { add: function () {}, remove: function () {}, toggle: function () {} },
      setAttribute: function (k, v) { this.attrs[k] = String(v) },
      removeAttribute: function (k) { delete this.attrs[k] },
      getAttribute: function (k) {
        return this.attrs[k] === undefined ? null : this.attrs[k]
      },
      addEventListener: function () {},
      checkValidity: function () { return true },
      focus: function () {},
      querySelector: function () { return null },
      querySelectorAll: function () { return [] }
    }
  }
  return elements[id]
}
global.document = {
  readyState: 'loading',
  documentElement: { lang: 'ru' },
  addEventListener: function () {},
  getElementById: ensure,
  querySelector: function () { return null },
  querySelectorAll: function () { return [] }
}
const calls = []
global.window = { addEventListener: function () {}, console: console }
window.api = function (path, options) {
  calls.push(path)
  if (path === '/api/p0/missions?limit=50') {
    return Promise.resolve({
      summary: { total: 0 }, top_drivers: [], missions: [],
      module_enabled: true, pending_restart: false
    })
  }
  if (path === '/api/p0/missions/config') {
    return Promise.resolve({
      config: { taxi_classes: ['passenger'], delivery_classes: ['pickup_van'], class_overrides: {} },
      classes: [], mod_vehicles: [], limits: {}
    })
  }
  return Promise.reject(new Error('unexpected ' + path))
}
eval(fs.readFileSync(process.argv[2], 'utf8'))
const P0 = window.P0
;(async function () {
  await P0.onShowMissions()
  assert.deepStrictEqual(calls, ['/api/p0/missions?limit=50'])
  assert.strictEqual(P0._state.busy.missions, undefined)
  await P0.onShowMissionSettings()
  assert.deepStrictEqual(calls, ['/api/p0/missions?limit=50', '/api/p0/missions/config'])
  assert.strictEqual(P0._state.busy['missions-config'], undefined)
  assert.ok(P0._state.missionsConfig)
})().catch(function (err) {
  console.error(err)
  process.exit(1)
})
""", encoding='utf-8')
            result = subprocess.run(
                ['node', str(root / 'run.js'), str(root / 'p0.js')],
                capture_output=True, encoding='utf-8', timeout=15)
            self.assertEqual(0, result.returncode, result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'node is required')
    def test_missions_render_in_node_escapes_xss_and_toggles_banner(self):
        source = self.p0.replace(
            'window.P0 = {',
            'window.P0 = {\n    _renderMissions: p0RenderMissions,\n'
            '    _renderMissionsModuleState: p0RenderMissionsModuleState,\n'
            '    _missionReasonLabel: p0MissionReasonLabel,', 1)
        self.assertIn('_renderMissions: p0RenderMissions', source)
        self.assertIn('_missionReasonLabel: p0MissionReasonLabel', source)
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
state.missionsSummary = { total: 3, completed: 2, failed: 1, earned: 16,
  avg_stars: 5, drivers: 2, avg_distance: 100 }
state.missions = [
  { id: 1, ts: 1700000000, pid: 7, name: '<img src=x onerror=alert(1)>',
    format: 'taxi', tariff: '"><script>alert(2)</script>', score: 10, stars: 5,
    distance: 100, time: 60, reason: '"><script>alert(3)</script>',
    penalties: 'damage:5;harsh:0.5;late_pickup:15%' },
  { id: 2, ts: 1700000001, pid: '', name: '"><script>alert(4)</script>',
    format: 'x', tariff: 'x', score: 1, stars: 1, distance: 0, time: 0,
    reason: 'completed', penalties: 'foo:<img src=x onerror=alert(6)>' },
  { id: 3, ts: 1700000002, pid: 8, name: 'clean',
    format: 'delivery', tariff: 'cargo', score: 5, stars: 4, distance: 300,
    time: 30, reason: 'completed', penalties: '' }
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
assert.ok(body.includes('Урон: 5'), body)
assert.ok(body.includes('Резкое вождение: 0.5'), body)
assert.ok(body.includes('Опоздание к подаче: 15%'), body)
assert.ok(body.includes('foo:&lt;img src=x onerror=alert(6)&gt;'), body)
assert.ok(body.includes('title="Нет штрафов">—</td>'), body)
assert.strictEqual((body.match(/<tr>/g) || []).length, 3)
assert.strictEqual((body.match(/<td/g) || []).length, 30)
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
assert.strictEqual(P0._missionReasonLabel('load_timeout'),
  'Время на погрузку/выгрузку истекло')
assert.ok(!String(el('p0-missions-kpis').className || '').includes('is-empty'))
state.missionsSummary = { total: 0, completed: 0, failed: 0, earned: 0,
  avg_stars: 0, avg_distance: 0, drivers: 0 }
state.missions = []
state.missionsTop = []
P0._renderMissions()
assert.ok(String(el('p0-missions-kpis').className || '').includes('is-empty'))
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
            'p0MissionsClearFieldError(taxiBoxEl);',
            'p0MissionsMarkFieldError(taxiBoxEl);',
            'p0MissionsMarkFieldError(firstChip);',
            'p0MissionsMarkFieldError(field);',
            "'Не удалось прочитать список модов — ручные классы сохранены.'",
        ):
            with self.subTest(line=line):
                self.assertIn(line, self.p0 if line.startswith("'Не удалось") else block)
        for helper_line in (
            "el.setAttribute('aria-invalid', 'true');",
            "ids.push(P0_MISSIONS_CONFIG_NOTE);",
            "el.setAttribute('aria-describedby', ids.join(' '));",
            "el.removeAttribute('aria-invalid');",
        ):
            with self.subTest(helper_line=helper_line):
                self.assertIn(helper_line, self.p0)
        self.assertIn("state.missionsModScanError = !!(data && data.mod_scan_error);", self.p0)
        self.assertIn("else if (action === 'missions-config-retry')", self.p0)
        self.assertIn('id="p0-missions-config-readonly"', self.settings_pane)
        self.assertIn('Только просмотр: роли viewer недоступно изменение настроек работы.',
                      self.settings_pane)
        self.assertNotIn('Только просмотр: роли viewer недоступно изменение настроек работы.',
                         self.pane)
        render_start = self.p0.index('function p0RenderMissionsConfig(')
        render_block = self.p0[render_start:start]
        fields_start = self.p0.index('var P0_MISSIONS_NUMBER_FIELDS = [')
        fields_end = self.p0.index('function p0MissionsEditable()', fields_start)
        fields_block = self.p0[fields_start:fields_end]
        for marker in (
            "['p0-missions-tariff-scale', 'tariff_scale', 1]",
            "['p0-missions-taxi-damage-limit', 'taxi_damage_limit', 50]",
            "['p0-missions-harsh-cooldown', 'harsh_cooldown', 2]",
            "['p0-missions-loading-timeout', 'loading_timeout', 45]",
            "['p0-missions-trip-extra-time', 'trip_extra_time', 0]",
            "['p0-missions-rating-window', 'rating_window', 100]",
            "['p0-missions-pickup-grace', 'pickup_grace', 30]",
            "['p0-missions-pickup-late-fee', 'pickup_late_fee', 15]",
            "['p0-missions-waiting-free-seconds', 'waiting_free_seconds', 10]",
            "['p0-missions-waiting-pay-per-sec', 'waiting_pay_per_sec', 2]",
            "['p0-missions-rating-bonus-max', 'rating_bonus_max', 10]",
            "['p0-missions-cargo-weight-bonus-max', 'cargo_weight_bonus_max', 10]",
            "['p0-missions-no-show-chance', 'no_show_chance', 10]",
            "['p0-missions-address-change-chance', 'address_change_chance', 15]",
            "['p0-missions-multi-stop-chance', 'multi_stop_chance', 25]",
            "['p0-missions-events-enabled', 'events_enabled']",
            "['p0-missions-multi-stop-enabled', 'multi_stop_enabled']",
            "['p0-missions-chaining-enabled', 'chaining_enabled']",
        ):
            with self.subTest(field_marker=marker):
                self.assertIn(marker, fields_block)
        for marker in (
            'state.missionsConfigLimits',
            'limits.min',
            'limits.max',
            'limits.step',
            'input.readOnly = !editable;',
            'input.disabled = !cfg || configBusy || !state.roleKnown ||',
            'p0MissionsChanceOff(spec[1], flags);',
            "(editable && !configBusy ? '' : ' disabled')",
            'offer.disabled = !editable || configBusy;',
            'active.disabled = !editable || configBusy;',
            'if (state.missionsConfigDirty && cfg)',
            'p0MissionsChanceOff(spec[1], flags)',
            'p0MissionsClearFieldError(input);',
            'readonly.hidden = editable;',
        ):
            with self.subTest(render_marker=marker):
                self.assertIn(marker, render_block)
        for marker in (
            "var message = p0T('Проверьте числовые настройки: значения в допустимых пределах.');",
            "numericSpecs = [",
            "tariff_scale: numericValues.tariff_scale,",
            'taxi_damage_limit: numericValues.taxi_damage_limit,',
            'harsh_cooldown: numericValues.harsh_cooldown,',
            'loading_timeout: numericValues.loading_timeout,',
            'trip_extra_time: numericValues.trip_extra_time,',
            'rating_window: numericValues.rating_window,',
            'pickup_grace: numericValues.pickup_grace,',
            'pickup_late_fee: numericValues.pickup_late_fee,',
            'waiting_free_seconds: numericValues.waiting_free_seconds,',
            'waiting_pay_per_sec: numericValues.waiting_pay_per_sec,',
            'rating_bonus_max: numericValues.rating_bonus_max,',
            'cargo_weight_bonus_max: numericValues.cargo_weight_bonus_max,',
            'events_enabled: flagValues.events_enabled,',
            'no_show_chance: numericValues.no_show_chance,',
            'address_change_chance: numericValues.address_change_chance,',
            'multi_stop_enabled: flagValues.multi_stop_enabled,',
            'multi_stop_chance: numericValues.multi_stop_chance,',
            'chaining_enabled: flagValues.chaining_enabled,',
            'Number.isFinite(value)',
            'spec[2] ? isWhole(field) : isFiniteNumber(field)',
            "if (state.busy['missions-config'] === true) return Promise.resolve(null);",
            "if (!p0MissionsEditable()) {",
            "var pending = p0Guard('missions-config', function () {",
            'p0SyncMissionsConfigDisabled(true);',
            'state.missionsConfigDirty = false;',
            'state.missionsConfigDirty = true;',
            'if (saved) p0RenderMissionsConfig();',
            'p0RenderMissionsConfig();',
            'else p0SyncMissionsConfigDisabled(false);',
        ):
            with self.subTest(save_marker=marker):
                self.assertIn(marker, block)
        self.assertIn("state.missionsConfigDirty && cfg", self.p0)
        self.assertIn("if (state.missionsConfigDirty) {", self.p0)
        self.assertIn("window.addEventListener('beforeunload'", self.p0)
        self.assertIn("missionsSettingsPane.addEventListener('input', p0OnMissionsConfigInput);", self.p0)
        self.assertIn("missionsSettingsPane.addEventListener('change', p0OnMissionsConfigInput);", self.p0)
        self.assertIn("p0SetNote(P0_MISSIONS_CONFIG_NOTE, text, kind, true);", self.p0)
        self.assertIn("p0MissionsMarkFieldError(field);", self.p0)
        self.assertIn("P0_MISSIONS_CONFIG_NOTE", self.p0)

    @unittest.skipUnless(shutil.which('node'), 'node is required')
    def test_missions_config_render_applies_limits_readonly_and_disabled(self):
        source = self.p0.replace(
            'window.P0 = {',
            'window.P0 = {\n    _renderMissionsConfig: p0RenderMissionsConfig,\n'
            '    _onMissionsConfigInput: p0OnMissionsConfigInput,', 1)
        self.assertIn('_renderMissionsConfig: p0RenderMissionsConfig', source)
        self.assertIn('_onMissionsConfigInput: p0OnMissionsConfigInput', source)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'p0.js').write_text(source, encoding='utf-8')
            (root / 'run.js').write_text("""
const fs = require('fs')
const assert = require('assert')
const elements = {}
function el(id) {
  if (!elements[id]) {
    elements[id] = {
      id: id, innerHTML: '', textContent: '', value: '', disabled: false,
      checked: false, parentElement: null,
      hidden: false, readOnly: false, min: '', max: '', step: '', attrs: {},
      setAttribute: function (k, v) { this.attrs[k] = String(v) },
      removeAttribute: function (k) { delete this.attrs[k] },
      getAttribute: function (k) {
        return this.attrs[k] === undefined ? null : this.attrs[k]
      },
      checkValidity: function () {
        if (String(this.value).trim() === '') return false
        var v = Number(this.value)
        if (!isFinite(v)) return false
        if (this.min !== '' && v < Number(this.min)) return false
        if (this.max !== '' && v > Number(this.max)) return false
        if (this.step !== '' && this.step !== 'any') {
          var base = this.min !== '' ? Number(this.min) : 0
          var ratio = (v - base) / Number(this.step)
          if (Math.abs(ratio - Math.round(ratio)) > 1e-9) return false
        }
        return true
      },
      focus: function () {}
    }
  }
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
const render = P0._renderMissionsConfig
const ids = {
  tariff: 'p0-missions-tariff-scale',
  taxi: 'p0-missions-taxi-damage-limit',
  harsh: 'p0-missions-harsh-cooldown',
  loading: 'p0-missions-loading-timeout',
  trip: 'p0-missions-trip-extra-time',
  rating: 'p0-missions-rating-window',
  grace: 'p0-missions-pickup-grace',
  late: 'p0-missions-pickup-late-fee',
  waitFree: 'p0-missions-waiting-free-seconds',
  waitPay: 'p0-missions-waiting-pay-per-sec',
  ratingBonus: 'p0-missions-rating-bonus-max',
  weightBonus: 'p0-missions-cargo-weight-bonus-max',
  noShow: 'p0-missions-no-show-chance',
  address: 'p0-missions-address-change-chance',
  multiChance: 'p0-missions-multi-stop-chance'
}
const flags = {
  events: 'p0-missions-events-enabled',
  multi: 'p0-missions-multi-stop-enabled',
  chain: 'p0-missions-chaining-enabled'
}
const numbers = {
  pickup_grace: { id: ids.grace, min: 0, max: 120, value: 45 },
  pickup_late_fee: { id: ids.late, min: 0, max: 50, value: 20 },
  waiting_free_seconds: { id: ids.waitFree, min: 0, max: 60, value: 15 },
  waiting_pay_per_sec: { id: ids.waitPay, min: 0, max: 10, value: 3 },
  rating_bonus_max: { id: ids.ratingBonus, min: 0, max: 25, value: 12 },
  cargo_weight_bonus_max: { id: ids.weightBonus, min: 0, max: 25, value: 8 },
  no_show_chance: { id: ids.noShow, min: 0, max: 50, value: 20 },
  address_change_chance: { id: ids.address, min: 0, max: 50, value: 25 },
  multi_stop_chance: { id: ids.multiChance, min: 0, max: 50, value: 30 }
}
state.missionsConfigLimits = {
  tariff_scale: { min: 0.5, max: 2.0, step: 0.01 },
  taxi_damage_limit: { min: 20, max: 90 },
  harsh_cooldown: { min: 1, max: 10 },
  loading_timeout: { min: 10, max: 120 },
  trip_extra_time: { min: 0, max: 300 },
  rating_window: { min: 20, max: 500 }
}
Object.keys(numbers).forEach(function (k) {
  state.missionsConfigLimits[k] = { min: numbers[k].min, max: numbers[k].max }
})
state.roleKnown = true
state.role = 'admin'
state.busy = {}
state.missionsClasses = []
state.missionsModVehicles = []
state.missionsConfig = null
render()
Object.keys(ids).forEach(function (k) {
  assert.strictEqual(el(ids[k]).disabled, true, k + ' disabled on error')
})
Object.keys(flags).forEach(function (k) {
  assert.strictEqual(el(flags[k]).disabled, true, k + ' disabled on error')
})
state.missionsConfig = {
  taxi_classes: ['passenger'], delivery_classes: ['pickup_van'],
  offer_timeout: 90, active_timeout: 1200,
  tariff_scale: 1.23, taxi_damage_limit: 50, harsh_cooldown: 2,
  loading_timeout: 45, trip_extra_time: 0, rating_window: 100,
  pickup_grace: 45, pickup_late_fee: 20, waiting_free_seconds: 15,
  waiting_pay_per_sec: 3, rating_bonus_max: 12,
  cargo_weight_bonus_max: 8, events_enabled: 1, no_show_chance: 20,
  address_change_chance: 25, multi_stop_enabled: 0,
  multi_stop_chance: 30, chaining_enabled: 1,
  class_overrides: {}
}
render()
assert.strictEqual(el('p0-missions-config-readonly').hidden, true, 'admin sees no readonly banner')
assert.strictEqual(el(ids.tariff).value, '1.23')
assert.strictEqual(el(ids.tariff).min, '0.5')
assert.strictEqual(el(ids.tariff).max, '2')
assert.strictEqual(el(ids.tariff).step, '0.01')
assert.strictEqual(el(ids.tariff).checkValidity(), true)
el(ids.tariff).value = '1.235'
assert.strictEqual(el(ids.tariff).checkValidity(), false)
el(ids.tariff).value = '1.23'
assert.strictEqual(el(ids.taxi).value, '50')
assert.strictEqual(el(ids.taxi).min, '20')
assert.strictEqual(el(ids.taxi).max, '90')
assert.strictEqual(el(ids.harsh).value, '2')
assert.strictEqual(el(ids.loading).value, '45')
assert.strictEqual(el(ids.trip).value, '0')
assert.strictEqual(el(ids.rating).value, '100')
Object.keys(numbers).forEach(function (k) {
  const node = el(numbers[k].id)
  assert.strictEqual(node.value, String(numbers[k].value), k + ' value')
  assert.strictEqual(node.min, String(numbers[k].min), k + ' min')
  assert.strictEqual(node.max, String(numbers[k].max), k + ' max')
})
assert.strictEqual(el(flags.events).checked, true)
assert.strictEqual(el(flags.multi).checked, false)
assert.strictEqual(el(flags.chain).checked, true)
assert.strictEqual(el('p0-missions-config-save').disabled, false)
Object.keys(ids).forEach(function (k) {
  const node = el(ids[k])
  const expectedDisabled = k === 'multiChance'
  assert.strictEqual(node.disabled, expectedDisabled, k + ' toggle-locked chance')
  assert.strictEqual(node.readOnly, false, k + ' editable')
})
Object.keys(flags).forEach(function (k) {
  assert.strictEqual(el(flags[k]).disabled, false, k + ' enabled')
})
// Chance inputs follow their switches without losing typed values.
state.missionsConfig.events_enabled = 0
state.missionsConfig.multi_stop_enabled = 1
render()
assert.strictEqual(el(ids.noShow).disabled, true, 'no-show locked with events off')
assert.strictEqual(el(ids.address).disabled, true, 'address change locked with events off')
assert.strictEqual(el(ids.multiChance).disabled, false, 'multi stop unlocked with toggle on')
assert.strictEqual(el(ids.noShow).value, '20')
el(flags.events).checked = true
el(flags.multi).checked = false
P0._onMissionsConfigInput({ type: 'change', target: el(flags.events) })
assert.strictEqual(el(ids.noShow).disabled, false, 'events toggle unlocks chance inputs')
assert.strictEqual(el(ids.noShow).value, '20', 'toggle keeps chance value')
el(flags.multi).checked = true
P0._onMissionsConfigInput({ type: 'change', target: el(flags.multi) })
assert.strictEqual(el(ids.multiChance).disabled, false, 'multi toggle unlocks chance input')
assert.strictEqual(el(ids.multiChance).value, '30', 'multi toggle keeps chance value')
assert.strictEqual(state.missionsConfigDirty, true, 'toggle marks draft dirty')
state.missionsConfig.events_enabled = 1
state.missionsConfig.multi_stop_enabled = 0
state.missionsConfigDirty = false
state.role = 'viewer'
render()
assert.strictEqual(el('p0-missions-config-readonly').hidden, false, 'viewer sees readonly banner')
Object.keys(ids).forEach(function (k) {
  const node = el(ids[k])
  const expectedDisabled = k === 'multiChance'
  assert.strictEqual(node.disabled, expectedDisabled, k + ' chance visibility for viewer')
  assert.strictEqual(node.readOnly, true, k + ' readonly for viewer')
})
Object.keys(flags).forEach(function (k) {
  assert.strictEqual(el(flags[k]).disabled, true, k + ' disabled for viewer')
})
state.roleKnown = false
state.role = 'viewer'
render()
assert.strictEqual(el('p0-missions-config-readonly').hidden, false, 'unknown role sees readonly banner')
assert.strictEqual(el('p0-missions-config-save').disabled, true, 'unknown role cannot save')
Object.keys(ids).forEach(function (k) {
  const node = el(ids[k])
  assert.strictEqual(node.disabled, true, k + ' disabled for unknown role')
  assert.strictEqual(node.readOnly, true, k + ' readonly for unknown role')
})
Object.keys(flags).forEach(function (k) {
  assert.strictEqual(el(flags[k]).disabled, true, k + ' disabled for unknown role')
})
state.roleKnown = true
state.role = 'admin'
state.busy = { 'missions-config': true }
render()
Object.keys(ids).forEach(function (k) {
  assert.strictEqual(el(ids[k]).disabled, true, k + ' disabled while loading')
})
Object.keys(flags).forEach(function (k) {
  assert.strictEqual(el(flags[k]).disabled, true, k + ' disabled while loading')
})
""", encoding='utf-8')
            result = subprocess.run(
                ['node', str(root / 'run.js'), str(root / 'p0.js')],
                capture_output=True, encoding='utf-8', timeout=15)
            self.assertEqual(0, result.returncode, result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'node is required')
    def test_missions_config_save_sends_new_fields(self):
        source = self.p0.replace(
            'window.P0 = {',
            'window.P0 = {\n    _saveMissionsConfig: p0SaveMissionsConfig,', 1)
        self.assertIn('_saveMissionsConfig: p0SaveMissionsConfig', source)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'p0.js').write_text(source, encoding='utf-8')
            (root / 'run.js').write_text("""
const fs = require('fs')
const assert = require('assert')
const elements = {}
function el(id) {
  if (!elements[id]) {
    elements[id] = {
      id: id, innerHTML: '', textContent: '', value: '', checked: false,
      disabled: false, hidden: false, readOnly: false, min: '', max: '',
      step: '', className: '', attrs: {}, dataset: {}, parentElement: null,
      classList: { add: function () {}, remove: function () {}, toggle: function () {} },
      setAttribute: function (k, v) { this.attrs[k] = String(v) },
      removeAttribute: function (k) { delete this.attrs[k] },
      getAttribute: function (k) {
        return this.attrs[k] === undefined ? null : this.attrs[k]
      },
      checkValidity: function () { return true },
      querySelector: function () { return null },
      focus: function () {}
    }
  }
  return elements[id]
}
const selected = {
  taxi: [{ getAttribute: function () { return 'passenger' } }],
  delivery: [{ getAttribute: function () { return 'pickup_van' } }]
}
global.document = {
  readyState: 'loading',
  documentElement: { lang: 'ru' },
  addEventListener: function () {},
  getElementById: el,
  querySelectorAll: function (sel) {
    if (sel.indexOf('data-group="taxi"') !== -1) return selected.taxi
    if (sel.indexOf('data-group="delivery"') !== -1) return selected.delivery
    return []
  }
}
global.window = {}
const calls = []
window.api = function (path, options) {
  calls.push({ path: path, options: options })
  const data = {
    config: state.missionsConfig, classes: [], mod_vehicles: [],
    limits: state.missionsConfigLimits
  }
  const parsed = JSON.parse(options.body)
  data.config = Object.assign({}, state.missionsConfig, parsed)
  return Promise.resolve(data)
}
eval(fs.readFileSync(process.argv[2], 'utf8'))
const P0 = window.P0
const state = P0._state
state.roleKnown = true
state.role = 'admin'
state.busy = {}
state.missionsClasses = []
state.missionsModVehicles = []
state.missionsConfigLimits = {}
state.missionsConfig = {
  taxi_classes: ['passenger'], delivery_classes: ['pickup_van'],
  class_overrides: { HiddenVan: 'pickup_van' }
}
const values = {
  'p0-missions-offer-timeout': '90',
  'p0-missions-active-timeout': '1200',
  'p0-missions-tariff-scale': '1.25',
  'p0-missions-taxi-damage-limit': '50',
  'p0-missions-harsh-cooldown': '2',
  'p0-missions-loading-timeout': '45',
  'p0-missions-trip-extra-time': '0',
  'p0-missions-rating-window': '100',
  'p0-missions-pickup-grace': '40',
  'p0-missions-pickup-late-fee': '20',
  'p0-missions-waiting-free-seconds': '15',
  'p0-missions-waiting-pay-per-sec': '4',
  'p0-missions-rating-bonus-max': '12',
  'p0-missions-cargo-weight-bonus-max': '9',
  'p0-missions-no-show-chance': '18',
  'p0-missions-address-change-chance': '22',
  'p0-missions-multi-stop-chance': '33'
}
Object.keys(values).forEach(function (id) { el(id).value = values[id] })
el('p0-missions-events-enabled').checked = true
el('p0-missions-multi-stop-enabled').checked = false
el('p0-missions-chaining-enabled').checked = true
P0._saveMissionsConfig(null)
setTimeout(function () {
  assert.strictEqual(calls.length, 1)
  assert.strictEqual(calls[0].path, '/api/p0/missions/config')
  const body = JSON.parse(calls[0].options.body)
  assert.strictEqual(body.pickup_grace, 40)
  assert.strictEqual(body.pickup_late_fee, 20)
  assert.strictEqual(body.waiting_free_seconds, 15)
  assert.strictEqual(body.waiting_pay_per_sec, 4)
  assert.strictEqual(body.rating_bonus_max, 12)
  assert.strictEqual(body.cargo_weight_bonus_max, 9)
  assert.strictEqual(body.events_enabled, 1)
  assert.strictEqual(body.no_show_chance, 18)
  assert.strictEqual(body.address_change_chance, 22)
  assert.strictEqual(body.multi_stop_enabled, 0)
  assert.strictEqual(body.multi_stop_chance, 33)
  assert.strictEqual(body.chaining_enabled, 1)
  assert.deepStrictEqual(body.class_overrides, { hiddenvan: 'pickup_van' })
  assert.strictEqual(body.taxi_classes[0], 'passenger')
  assert.strictEqual(body.delivery_classes[0], 'pickup_van')
  // Fractional value on a new integer field blocks saving and highlights it.
  el('p0-missions-pickup-grace').value = '1.5'
  el('p0-missions-pickup-grace').removeAttribute('aria-invalid')
  P0._saveMissionsConfig(null)
  setTimeout(function () {
    assert.strictEqual(calls.length, 1)
    assert.strictEqual(el('p0-missions-pickup-grace').getAttribute('aria-invalid'), 'true')
    assert.strictEqual(el('p0-missions-pickup-grace').getAttribute('aria-describedby'),
      'p0-missions-config-note')
    assert.strictEqual(el('p0-missions-config-note').getAttribute('role'), null)
  }, 10)
}, 10)
""", encoding='utf-8')
            result = subprocess.run(
                ['node', str(root / 'run.js'), str(root / 'p0.js')],
                capture_output=True, encoding='utf-8', timeout=15)
            self.assertEqual(0, result.returncode, result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'node is required')
    def test_missions_config_save_blocks_form_and_ignores_repeat_clicks(self):
        source = self.p0.replace(
            'window.P0 = {',
            'window.P0 = {\n    _saveMissionsConfig: p0SaveMissionsConfig,', 1)
        self.assertIn('_saveMissionsConfig: p0SaveMissionsConfig', source)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'p0.js').write_text(source, encoding='utf-8')
            (root / 'run.js').write_text("""
const fs = require('fs')
const assert = require('assert')
const elements = {}
function el(id) {
  if (!elements[id]) {
    elements[id] = {
      id: id, innerHTML: '', textContent: '', value: '', checked: false,
      disabled: false, hidden: false, readOnly: false, min: '', max: '',
      step: '', className: '', attrs: {}, dataset: {}, parentElement: null,
      classList: { add: function () {}, remove: function () {}, toggle: function () {} },
      setAttribute: function (k, v) { this.attrs[k] = String(v) },
      removeAttribute: function (k) { delete this.attrs[k] },
      getAttribute: function (k) {
        return this.attrs[k] === undefined ? null : this.attrs[k]
      },
      checkValidity: function () { return true },
      querySelector: function () { return null },
      focus: function () {}
    }
  }
  return elements[id]
}
const selected = {
  taxi: [{ getAttribute: function () { return 'passenger' } }],
  delivery: [{ getAttribute: function () { return 'pickup_van' } }]
}
const chip = {
  disabled: false, checked: true, parentElement: {
    classList: { toggle: function () {} }
  }
}
const modSel = { disabled: false }
global.document = {
  readyState: 'loading',
  documentElement: { lang: 'ru' },
  addEventListener: function () {},
  getElementById: el,
  querySelectorAll: function (sel) {
    if (sel === '.p0-missions-class-chk') return [chip]
    if (sel === '.p0-missions-mod-select') return [modSel]
    if (sel.indexOf('data-group="taxi"') !== -1) return selected.taxi
    if (sel.indexOf('data-group="delivery"') !== -1) return selected.delivery
    return []
  }
}
global.window = {}
const calls = []
let resolveApi = null
window.api = function (path, options) {
  calls.push({ path: path, options: options })
  return new Promise(function (resolve) { resolveApi = resolve })
}
eval(fs.readFileSync(process.argv[2], 'utf8'))
const P0 = window.P0
const state = P0._state
state.roleKnown = true
state.role = 'admin'
state.busy = {}
state.missionsClasses = [{ id: 'passenger', label: 'Passenger' }]
state.missionsModVehicles = [{ model: 'ModVan', name: 'Van', zip: '',
  detected_label: 'Other', override: '' }]
state.missionsConfigLimits = {
  tariff_scale: { min: 0.5, max: 2.0, step: 0.01 }
}
state.missionsConfig = {
  taxi_classes: ['passenger'], delivery_classes: ['pickup_van'],
  offer_timeout: 90, active_timeout: 1200, tariff_scale: 1.23,
  taxi_damage_limit: 50, harsh_cooldown: 2, loading_timeout: 45,
  trip_extra_time: 0, rating_window: 100, pickup_grace: 40,
  pickup_late_fee: 20, waiting_free_seconds: 15, waiting_pay_per_sec: 4,
  rating_bonus_max: 12, cargo_weight_bonus_max: 9, events_enabled: 1,
  no_show_chance: 18, address_change_chance: 22, multi_stop_enabled: 0,
  multi_stop_chance: 33, chaining_enabled: 1, class_overrides: {}
}
const values = {
  'p0-missions-offer-timeout': '90',
  'p0-missions-active-timeout': '1200',
  'p0-missions-tariff-scale': '1.23',
  'p0-missions-taxi-damage-limit': '50',
  'p0-missions-harsh-cooldown': '2',
  'p0-missions-loading-timeout': '45',
  'p0-missions-trip-extra-time': '0',
  'p0-missions-rating-window': '100',
  'p0-missions-pickup-grace': '40',
  'p0-missions-pickup-late-fee': '20',
  'p0-missions-waiting-free-seconds': '15',
  'p0-missions-waiting-pay-per-sec': '4',
  'p0-missions-rating-bonus-max': '12',
  'p0-missions-cargo-weight-bonus-max': '9',
  'p0-missions-no-show-chance': '18',
  'p0-missions-address-change-chance': '22',
  'p0-missions-multi-stop-chance': '33'
}
Object.keys(values).forEach(function (id) { el(id).value = values[id] })
el('p0-missions-events-enabled').checked = true
el('p0-missions-multi-stop-enabled').checked = false
el('p0-missions-chaining-enabled').checked = true
const btn = el('p0-missions-config-save')
;(async function () {
  const p1 = P0._saveMissionsConfig(btn)
  assert.strictEqual(state.busy['missions-config'], true, 'busy flag set')
  assert.strictEqual(btn.disabled, true, 'save button disabled')
  assert.strictEqual(btn.getAttribute('aria-busy'), 'true', 'save button busy')
  assert.strictEqual(el('p0-missions-settings').getAttribute('aria-busy'), 'true',
    'settings card busy during POST')
  Object.keys(values).forEach(function (id) {
    assert.strictEqual(el(id).disabled, true, id + ' disabled during POST')
  })
  assert.strictEqual(el('p0-missions-pickup-grace').value, '40', 'values unchanged during POST')
  Object.keys(values).forEach(function (id) {
    assert.strictEqual(el(id).readOnly, false, id + ' stays editable after POST')
  })
  ;[
    'p0-missions-events-enabled', 'p0-missions-multi-stop-enabled',
    'p0-missions-chaining-enabled'
  ].forEach(function (id) {
    assert.strictEqual(el(id).disabled, true, id + ' disabled during POST')
  })
  assert.strictEqual(chip.disabled, true, 'class chips disabled during POST')
  assert.strictEqual(modSel.disabled, true, 'mod override disabled during POST')
  const p2 = P0._saveMissionsConfig(btn)
  await p2
  assert.strictEqual(calls.length, 1, 'repeat click ignored; one POST started')
  assert.strictEqual(state.busy['missions-config'], true, 'first POST still busy')
  resolveApi({
    config: Object.assign({}, state.missionsConfig, { pickup_grace: 45 }),
    classes: state.missionsClasses,
    mod_vehicles: state.missionsModVehicles,
    limits: state.missionsConfigLimits
  })
  await p1
  assert.strictEqual(calls.length, 1)
  assert.strictEqual(state.busy['missions-config'], undefined, 'busy flag cleared')
  assert.strictEqual(btn.disabled, false, 'save button enabled again')
  assert.strictEqual(btn.getAttribute('aria-busy'), null, 'save button not busy')
  assert.strictEqual(el('p0-missions-settings').getAttribute('aria-busy'), null,
    'settings card not busy after POST')
  Object.keys(values).forEach(function (id) {
    const expectedDisabled = id === 'p0-missions-multi-stop-chance'
    assert.strictEqual(el(id).disabled, expectedDisabled, id + ' enabled after POST')
  })
  Object.keys(values).forEach(function (id) {
    assert.strictEqual(el(id).readOnly, false, id + ' remains editable')
  })
  assert.strictEqual(el('p0-missions-pickup-grace').value, '45',
    'successful save renders server values')
  assert.strictEqual(state.missionsConfigDirty, false, 'successful save clears dirty')
  ;[
    'p0-missions-events-enabled', 'p0-missions-multi-stop-enabled',
    'p0-missions-chaining-enabled'
  ].forEach(function (id) {
    assert.strictEqual(el(id).disabled, false, id + ' enabled after POST')
  })
  assert.strictEqual(chip.disabled, false, 'class chips enabled after POST')
  assert.strictEqual(modSel.disabled, false, 'mod override enabled after POST')
  assert.strictEqual(el('p0-missions-config-note').textContent, 'Настройки сохранены.')
})().catch(function (err) {
  console.error(err)
  process.exit(1)
})
""", encoding='utf-8')
            result = subprocess.run(
                ['node', str(root / 'run.js'), str(root / 'p0.js')],
                capture_output=True, encoding='utf-8', timeout=15)
            self.assertEqual(0, result.returncode, result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'node is required')
    def test_missions_config_error_preserves_draft_dirty_reopen_and_success(self):
        source = self.p0.replace(
            'window.P0 = {',
            'window.P0 = {\n    _saveMissionsConfig: p0SaveMissionsConfig,\n'
            '    _onMissionsConfigInput: p0OnMissionsConfigInput,', 1)
        self.assertIn('_saveMissionsConfig: p0SaveMissionsConfig', source)
        self.assertIn('_onMissionsConfigInput: p0OnMissionsConfigInput', source)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'p0.js').write_text(source, encoding='utf-8')
            (root / 'run.js').write_text("""
const fs = require('fs')
const assert = require('assert')
const elements = {}
function el(id) {
  if (!elements[id]) {
    elements[id] = {
      id: id, innerHTML: '', textContent: '', value: '', checked: false,
      disabled: false, hidden: false, readOnly: false, min: '', max: '',
      step: '', className: '', attrs: {}, dataset: {}, parentElement: null,
      focused: false,
      classList: { add: function () {}, remove: function () {}, toggle: function () {} },
      setAttribute: function (k, v) { this.attrs[k] = String(v) },
      removeAttribute: function (k) { delete this.attrs[k] },
      getAttribute: function (k) {
        return this.attrs[k] === undefined ? null : this.attrs[k]
      },
      checkValidity: function () { return true },
      querySelector: function () { return null },
      focus: function () { this.focused = true }
    }
  }
  return elements[id]
}
const taxiItem = { getAttribute: function () { return 'passenger' } }
let taxiSel = [taxiItem]
const deliverySel = [{ getAttribute: function () { return 'pickup_van' } }]
global.document = {
  readyState: 'loading',
  documentElement: { lang: 'ru' },
  addEventListener: function () {},
  getElementById: el,
  querySelectorAll: function (sel) {
    if (sel.indexOf('data-group="taxi"') !== -1) return taxiSel
    if (sel.indexOf('data-group="delivery"') !== -1) return deliverySel
    return []
  }
}
global.window = {}
const baseConfig = {
  taxi_classes: ['passenger'], delivery_classes: ['pickup_van'],
  offer_timeout: 90, active_timeout: 1200, tariff_scale: 1,
  taxi_damage_limit: 50, harsh_cooldown: 2, loading_timeout: 45,
  trip_extra_time: 0, rating_window: 100, pickup_grace: 40,
  pickup_late_fee: 20, waiting_free_seconds: 15, waiting_pay_per_sec: 4,
  rating_bonus_max: 12, cargo_weight_bonus_max: 9, events_enabled: 1,
  no_show_chance: 18, address_change_chance: 22, multi_stop_enabled: 0,
  multi_stop_chance: 33, chaining_enabled: 1, class_overrides: {}
}
const calls = []
let lastPost = null
let failPost = true
window.api = function (path, options) {
  calls.push({ path: path, options: options })
  if (path === '/api/p0/missions/config') {
    if (options && options.method === 'POST') {
      const body = JSON.parse(options.body)
      lastPost = body
      if (failPost) return Promise.reject(new Error('boom'))
      return Promise.resolve({
        config: Object.assign({}, baseConfig, body, { pickup_grace: 60 }),
        classes: [], mod_vehicles: [], limits: {}
      })
    }
    return Promise.resolve({
      config: Object.assign({}, baseConfig), classes: [], mod_vehicles: [], limits: {}
    })
  }
  return Promise.reject(new Error('unexpected ' + path))
}
eval(fs.readFileSync(process.argv[2], 'utf8'))
const P0 = window.P0
const state = P0._state
;(async function () {
  state.roleKnown = true
  state.role = 'admin'
  state.busy = {}
  state.missionsClasses = []
  state.missionsModVehicles = []
  state.missionsConfigLimits = {}
  state.missionsConfig = null
  state.missionsConfigDirty = false
  await P0.onShowMissionSettings()
  assert.strictEqual(calls.length, 1)
  assert.strictEqual(el('p0-missions-pickup-grace').value, '40')

  // Class validation links the group and focus target to the shared note.
  taxiSel = []
  const taxiBox = el('p0-missions-taxi-classes')
  let focusedChip = false
  taxiBox.querySelector = function () {
    return {
      attrs: {},
      setAttribute: function (k, v) { this.attrs[k] = String(v) },
      removeAttribute: function (k) { delete this.attrs[k] },
      getAttribute: function (k) { return this.attrs[k] === undefined ? null : this.attrs[k] },
      focus: function () { focusedChip = true }
    }
  }
  await P0._saveMissionsConfig(el('p0-missions-config-save'))
  assert.strictEqual(calls.length, 1, 'class validation does not POST')
  assert.strictEqual(taxiBox.getAttribute('aria-invalid'), 'true')
  assert.strictEqual(taxiBox.getAttribute('aria-describedby'), 'p0-missions-config-note')
  assert.strictEqual(focusedChip, true)
  taxiSel = [taxiItem]

  // Timeout validation links the exact input, then typing clears the link.
  const offer = el('p0-missions-offer-timeout')
  offer.value = '10.5'
  await P0._saveMissionsConfig(el('p0-missions-config-save'))
  assert.strictEqual(calls.length, 1, 'timeout validation does not POST')
  assert.strictEqual(offer.getAttribute('aria-invalid'), 'true')
  assert.strictEqual(offer.getAttribute('aria-describedby'), 'p0-missions-config-note')
  assert.strictEqual(offer.focused, true)
  offer.value = '90'
  P0._onMissionsConfigInput({ type: 'input', target: offer })
  assert.strictEqual(offer.getAttribute('aria-invalid'), null)
  assert.strictEqual(offer.getAttribute('aria-describedby'), null)
  assert.strictEqual(state.missionsConfigDirty, true)

  // Failed POST keeps the typed value and dirty draft, and unlocks again.
  const grace = el('p0-missions-pickup-grace')
  grace.value = '55'
  P0._onMissionsConfigInput({ type: 'input', target: grace })
  const btn = el('p0-missions-config-save')
  const failing = P0._saveMissionsConfig(btn)
  assert.strictEqual(state.busy['missions-config'], true)
  assert.strictEqual(grace.disabled, true)
  assert.strictEqual(grace.value, '55', 'POST does not overwrite values')
  await failing
  assert.strictEqual(lastPost.pickup_grace, 55)
  assert.strictEqual(grace.value, '55', 'failed POST keeps typed value')
  assert.strictEqual(state.missionsConfig.pickup_grace, 40, 'failed POST keeps old state')
  assert.strictEqual(state.missionsConfigDirty, true, 'failed POST keeps draft dirty')
  assert.strictEqual(grace.disabled, false, 'failed POST unlocks fields')
  assert.strictEqual(grace.readOnly, false)
  assert.strictEqual(btn.disabled, false)
  assert.strictEqual(el('p0-missions-settings').getAttribute('aria-busy'), null)
  assert.ok(el('p0-missions-config-note').textContent.includes('Не удалось сохранить настройки работы.'))
  assert.strictEqual(el('p0-missions-config-note').getAttribute('role'), null,
    'shared note stays role=status')

  // Reopening the tab/refreshing must not replace the dirty draft.
  const before = calls.length
  await P0.onShowMissionSettings()
  assert.strictEqual(calls.length, before, 'dirty config is not reloaded')
  assert.strictEqual(grace.value, '55', 'draft survives reopen')
  assert.strictEqual(state.missionsConfigDirty, true)
  assert.ok(el('p0-missions-config-note').textContent.includes('Есть несохранённые изменения'))

  // A successful save clears dirty and renders the server response.
  failPost = false
  await P0._saveMissionsConfig(btn)
  assert.strictEqual(calls.length, before + 1)
  assert.strictEqual(lastPost.pickup_grace, 55)
  assert.strictEqual(state.missionsConfig.pickup_grace, 60, 'state updates from server')
  assert.strictEqual(grace.value, '60', 'successful save updates the form')
  assert.strictEqual(state.missionsConfigDirty, false, 'successful save clears dirty')
  assert.strictEqual(el('p0-missions-config-note').textContent, 'Настройки сохранены.')
})().catch(function (err) {
  console.error(err)
  process.exit(1)
})
""", encoding='utf-8')
            result = subprocess.run(
                ['node', str(root / 'run.js'), str(root / 'p0.js')],
                capture_output=True, encoding='utf-8', timeout=15)
            self.assertEqual(0, result.returncode, result.stderr)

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
        self.assertEqual('Pickup grace period, sec',
                         dictionaries['en']['Дополнительное время на подачу (grace), сек'])
        self.assertEqual('Loading time expired',
                         dictionaries['en']['Время на погрузку/выгрузку истекло'])
        for code in LOCALES:
            with self.subTest(locale=code):
                self.assertNotIn('Соло-миссии (такси и доставка)', dictionaries[code])
                self.assertNotIn('Дедлайн подачи, сек', dictionaries[code])
                self.assertIn('Дополнительное время на подачу (grace), сек', dictionaries[code])
                self.assertIn('Есть несохранённые изменения — сначала сохраните настройки.',
                              dictionaries[code])
                self.assertIn('Действует при включённом переключателе «Редкие события».',
                              dictionaries[code])
                self.assertIn('Действует при включённом переключателе «Мульти-стопы».',
                              dictionaries[code])


if __name__ == '__main__':
    unittest.main()
