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
    'Grace-период подачи, сек',
    'Настройка класса машины',
    'Настройка',
    'Настроить класс для работы',
    'Закрыть окно настройки класса',
    'Класс для работы',
    'Определённый класс',
    'Переопределение класса действует только на соло-миссии.',
    'Авто: {value}',
    'Вручную: {value}',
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
    'Конфиги работы',
    'Встроенные и свои конфиги: классы машин, тарифы, штрафы, таймеры, события и цепочки. Примените конфиг — он сразу сохранится в настройках работы.',
    'Конфигов работы пока нет. Настройте параметры и нажмите „Сохранить текущий конфиг“.',
    'Не удалось загрузить конфиги работы',
    'Конфиг «{name}» применён.',
    'Конфиг «{name}» сохранён.',
    'Удалить конфиг «{name}»?',
    'Сохранение конфига',
    'Применение конфига',
    'Удаление конфига',
    'Оффер {n} с',
    'Активная {n} с',
    'Погрузка {n} с',
    'Тариф ×{n}',
    'Урон {n}%',
    'Резкие манёвры {n} с',
    'Grace {n} с',
    'Удержание {n}%',
    'События: {v}',
    'Мульти-стопы: {v}',
    'Цепочка: {v}',
    'Применить конфиг?',
    'Несохранённые изменения будут потеряны.',
    'Стандарт',
    'Быстрая смена',
    'Спокойная работа',
    'События и цепочки',
    'Хардкор',
    'Повреждённый конфиг',
    'Конфиг повреждён или несовместим',
    'Конфиг с таким названием уже существует',
    'Недостаточно прав',
    'Переопределение класса действует только на соло-миссии. «Применить» меняет только черновик — чтобы записать настройки, нажмите общую кнопку «Сохранить».',
    'Автобус',
    'Автобус повреждён',
    'Маршрут недоступен',
    'Пропущено остановок',
    'Пропущена остановка',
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

    def test_zero_star_failures_do_not_lower_summary_or_driver_avg(self):
        self._write_runtime(True)
        with p0_core._connect(self.db) as conn:
            conn.executemany(
                'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                'distance,time,reason,ts,season_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                (
                    (1, 'Alice', 'taxi', 'econom', 100, 5, 1000, 60, 'completed', 1000, 1),
                    (1, 'Alice', 'taxi', 'econom', 80, 4, 1200, 70, 'completed', 2000, 1),
                    (1, 'Alice', 'taxi', 'econom', 0, 0, 300, 200, 'timeout', 3000, 1),
                    (2, 'Bob', 'taxi', 'econom', 0, 0, 500, 240, 'timeout', 4000, 1),
                    (2, 'Bob', 'taxi', 'econom', 0, 0, 500, 240, 'timeout', 5000, 1),
                ))
        payload = self._missions('?season_id=1')
        self.assertEqual({
            'total': 5, 'completed': 2, 'failed': 3, 'earned': 180,
            'avg_stars': 4.5, 'avg_distance': 700.0, 'drivers': 2,
        }, payload['summary'])
        top = {row['name']: row for row in payload['top_drivers']}
        self.assertEqual((3, 180, 4.5),
                         (top['Alice']['missions'], top['Alice']['score'],
                          top['Alice']['avg_stars']))
        self.assertEqual((2, 0, 0.0),
                         (top['Bob']['missions'], top['Bob']['score'],
                          top['Bob']['avg_stars']))

    def test_all_zero_star_missions_report_zero_avg_stars(self):
        self._write_runtime(True)
        with p0_core._connect(self.db) as conn:
            conn.executemany(
                'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                'distance,time,reason,ts,season_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                (
                    (1, 'Fail1', 'taxi', 'econom', 0, 0, 300, 200, 'timeout', 1000, 1),
                    (2, 'Fail2', 'taxi', 'econom', 0, 0, 300, 200, 'timeout', 2000, 1),
                    (3, 'Legacy', 'taxi', 'econom', 0, None, 300, 200, 'timeout', 3000, 1),
                ))
        payload = self._missions('?season_id=1')
        self.assertEqual({
            'total': 3, 'completed': 0, 'failed': 3, 'earned': 0,
            'avg_stars': 0, 'avg_distance': 300.0, 'drivers': 3,
        }, payload['summary'])
        self.assertEqual([0.0, 0.0, 0.0],
                         [row['avg_stars'] for row in payload['top_drivers']])
        self.assertEqual([1, 1, 1],
                         [row['missions'] for row in payload['top_drivers']])

    def test_mission_stats_excludes_zero_stars_from_average(self):
        stats = p0_history._mission_stats([
            {'reason': 'completed', 'score': 100, 'stars': 5, 'distance': 1000},
            {'reason': 'completed', 'score': 80, 'stars': 4, 'distance': 2000},
            {'reason': 'timeout', 'score': 0, 'stars': 0, 'distance': 500},
            {'reason': 'timeout', 'score': 0, 'stars': None, 'distance': 500},
        ])
        self.assertEqual({
            'total': 4, 'completed': 2, 'failed': 2, 'earned': 180,
            'avg_stars': 4.5, 'avg_distance': 1000.0,
        }, stats)
        failed = p0_history._mission_stats([
            {'reason': 'timeout', 'score': 0, 'stars': 0, 'distance': 300},
        ])
        self.assertEqual({
            'total': 1, 'completed': 0, 'failed': 1, 'earned': 0,
            'avg_stars': 0, 'avg_distance': 300.0,
        }, failed)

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
            'avg_stars': 4.0, 'avg_distance': 1340.0, 'drivers': 3,
        }, payload['summary'])
        self.assertEqual([1, 2, 3], [row['pid'] for row in payload['top_drivers']])
        self.assertEqual(762, payload['top_drivers'][0]['score'])
        self.assertEqual(2, payload['top_drivers'][0]['missions'])
        self.assertEqual(4.5, payload['top_drivers'][0]['avg_stars'])
        self.assertEqual([4.5, 3.5, 0.0],
                         [row['avg_stars'] for row in payload['top_drivers']])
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
            'avg_stars': 3.7, 'avg_distance': 1300.0, 'drivers': 3,
        }, payload['summary'])
        self.assertEqual({1, 2, 3}, {row['pid'] for row in payload['top_drivers']})
        self.assertEqual({1: 4.5, 2: 2.0, 3: 0.0},
                         {row['pid']: row['avg_stars'] for row in payload['top_drivers']})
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


class DriverUidTests(unittest.TestCase):
    VALID_B = 'b:0123456789abcdef'
    VALID_N = 'n:fedcba9876543210'
    VALID_P = 'p:12345'

    def _flask(self, db):
        app = Flask(__name__)
        p0_history.register_history_routes(app, _Runtime(db))
        return app.test_client()

    def test_sanitize_driver_uid(self):
        self.assertEqual(self.VALID_B, p0_history._sanitize_driver_uid(self.VALID_B))
        self.assertEqual(self.VALID_N, p0_history._sanitize_driver_uid(self.VALID_N))
        self.assertEqual('', p0_history._sanitize_driver_uid(self.VALID_P))
        self.assertEqual('', p0_history._sanitize_driver_uid(self.VALID_P, 12345))
        self.assertEqual('', p0_history._sanitize_driver_uid(self.VALID_P, 54321))
        cases = (
            None, 123, ['b:' + 'a' * 16], '', ' ', self.VALID_B.upper(),
            'B:' + 'a' * 16, 'b:' + 'A' * 16, 'b:' + 'a' * 15,
            'b:' + 'a' * 17, 'n:' + 'g' * 16, 'p:abc', 'p:',
            'p:12345', 'p:12345678901234567890', 'p:１２３', 'x:' + 'a' * 16,
            'b:' + 'a' * 16 + ' ', ' ' + self.VALID_B,
            'b:' + 'a' * 16 + '\n', 'b:' + 'a' * 16 + '\x00',
            "b:0123456789abcdef' OR 1=1 --",
            '"><script>alert(1)</script>', 'b:' + 'a' * 40,
        )
        for raw in cases:
            with self.subTest(raw=raw):
                self.assertEqual('', p0_history._sanitize_driver_uid(raw))

    def test_invalid_uid_keeps_mission_and_race_results(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'uid.db')
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                conn.execute("INSERT INTO seasons(id,name,active) VALUES(1,'S1',1)")
                base = {'format': 'taxi', 'tariff': 'econom', 'stars': 5,
                        'distance': 100, 'time': 60, 'reason': 'completed'}
                p0_history._process_event(conn, {
                    'ts': 1000, 'type': 'mission_complete',
                    'data': dict(base, pid=1, name='Valid', uid=self.VALID_B, score=100)})
                p0_history._process_event(conn, {
                    'ts': 1001, 'type': 'mission_complete',
                    'data': dict(base, pid=2, name='Bad', uid='"><script>alert(1)</script>', score=50)})
                p0_history._process_event(conn, {
                    'ts': 1002, 'type': 'mission_complete',
                    'data': dict(base, pid=3, name='Mismatch', uid='p:999', score=30)})
                conn.execute(
                    "INSERT INTO races(id,format,started_at,ended_at,season_id) "
                    "VALUES('r1','sprint',100,200,1)")
                p0_history._process_event(conn, {
                    'ts': 150, 'type': 'race_end',
                    'data': {'race_id': 'r1', 'reason': 'all_finished', 'results': [
                        {'pid': 1, 'name': 'Valid', 'uid': self.VALID_B, 'place': 1,
                         'time': 50, 'score': 11, 'dnf': False, 'disq': False},
                        {'pid': 2, 'name': 'Bad', 'uid': 'bad-uid', 'place': 2,
                         'time': 51, 'score': 9, 'dnf': False, 'disq': False},
                        {'pid': 3, 'name': 'Mismatch', 'uid': 'p:999', 'place': 3,
                         'time': 52, 'score': 7, 'dnf': False, 'disq': False},
                    ]}})
                p0_history._process_event(conn, {
                    'ts': 160, 'type': 'race_amend',
                    'data': {'race_id': 'r1', 'results': [
                        {'pid': 1, 'name': 'Valid', 'place': 1, 'time': 50,
                         'score': 12, 'dnf': False, 'disq': False},
                        {'pid': 2, 'name': 'Bad', 'uid': self.VALID_N, 'place': 2,
                         'time': 51, 'score': 8, 'dnf': False, 'disq': False},
                    ]}})
                missions = conn.execute(
                    'SELECT pid,score,driver_uid FROM mission_results ORDER BY pid').fetchall()
                self.assertEqual(
                    [(1, 100, self.VALID_B), (2, 50, ''), (3, 30, '')],
                    [(r['pid'], r['score'], r['driver_uid']) for r in missions])
                races = conn.execute(
                    'SELECT pid,score,driver_uid FROM race_results ORDER BY pid').fetchall()
                self.assertEqual(
                    [(1, 12, self.VALID_B), (2, 8, self.VALID_N), (3, 7, '')],
                    [(r['pid'], r['score'], r['driver_uid']) for r in races])

    def test_migration_adds_driver_uid_to_result_tables(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'old_results.db')
            with p0_core._connect(db) as conn:
                conn.execute('''CREATE TABLE race_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, race_id TEXT NOT NULL,
                    pid INTEGER, name TEXT, place INTEGER, finish_time REAL,
                    penalty_sec REAL DEFAULT 0, score INTEGER DEFAULT 0,
                    disq INTEGER DEFAULT 0, dnf INTEGER DEFAULT 0,
                    UNIQUE(race_id, pid))''')
                conn.execute('''CREATE TABLE mission_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, pid INTEGER NOT NULL, name TEXT,
                    format TEXT, tariff TEXT, score INTEGER DEFAULT 0, stars INTEGER DEFAULT 0,
                    distance REAL DEFAULT 0, time REAL, reason TEXT, ts INTEGER,
                    season_id INTEGER)''')
                conn.execute(
                    "INSERT INTO race_results(race_id,pid,name,place,score) "
                    "VALUES('r1',1,'Old',1,10)")
                conn.execute(
                    "INSERT INTO mission_results(pid,name,format,tariff,score,stars,"
                    "distance,time,reason,ts,season_id) "
                    "VALUES(1,'Old','taxi','econom',100,5,100,60,'completed',1000,1)")
            p0_core._init_db(db)
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                race_cols = {r['name'] for r in conn.execute(
                    'PRAGMA table_info(race_results)')}
                mission_cols = {r['name'] for r in conn.execute(
                    'PRAGMA table_info(mission_results)')}
                self.assertIn('driver_uid', race_cols)
                self.assertIn('driver_uid', mission_cols)
                race = conn.execute(
                    'SELECT driver_uid FROM race_results WHERE pid=1').fetchone()
                mission = conn.execute(
                    'SELECT driver_uid FROM mission_results WHERE pid=1').fetchone()
                self.assertEqual('', race['driver_uid'])
                self.assertEqual('', mission['driver_uid'])
                indexes = {r['name'] for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='index'")}
                self.assertIn('race_results_driver_uid_idx', indexes)
                self.assertIn('mission_results_driver_uid_idx', indexes)

    def test_season_points_migrates_legacy_pid_schema_and_carry(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'legacy_pid.db')
            with p0_core._connect(db) as conn:
                conn.execute('''CREATE TABLE mission_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, pid INTEGER NOT NULL, name TEXT,
                    format TEXT, tariff TEXT, score INTEGER DEFAULT 0, stars INTEGER DEFAULT 0,
                    distance REAL DEFAULT 0, time REAL, reason TEXT, ts INTEGER,
                    season_id INTEGER)''')
                conn.execute(
                    "INSERT INTO mission_results(pid,name,format,tariff,score,stars,"
                    "distance,time,reason,ts,season_id) VALUES"
                    "(5,'OldName','taxi','econom',20,5,1000,60,'completed',1000,1),"
                    "(6,'Another','taxi','econom',30,5,1000,60,'completed',1000,1)")
                conn.execute('''CREATE TABLE season_points (
                    season_id INTEGER, pid INTEGER, points INTEGER DEFAULT 0,
                    PRIMARY KEY (season_id, pid))''')
                conn.execute('INSERT INTO season_points(season_id,pid,points) VALUES(1,5,42)')
                conn.execute('INSERT INTO season_points(season_id,pid,points) VALUES(1,99,7)')
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                rows = {r['driver_key']: dict(r) for r in conn.execute(
                    'SELECT season_id,driver_key,driver_uid,pid,name,points,legacy_carry '
                    'FROM season_points WHERE season_id=1')}
                self.assertEqual(
                    {'legacy:name:oldname': {'season_id': 1, 'driver_key': 'legacy:name:oldname',
                                             'driver_uid': '', 'pid': 5, 'name': 'OldName',
                                             'points': 42, 'legacy_carry': 22},
                     'legacy:pid:99': {'season_id': 1, 'driver_key': 'legacy:pid:99',
                                       'driver_uid': '', 'pid': 99, 'name': '99',
                                       'points': 7, 'legacy_carry': 7}},
                    rows)
                p0_history._rebuild_season_points(conn, 1)
                rebuilt = {r['driver_key']: dict(r) for r in conn.execute(
                    'SELECT driver_key,points,legacy_carry FROM season_points '
                    'WHERE season_id=1')}
                self.assertEqual(42, rebuilt['legacy:name:oldname']['points'])
                self.assertEqual(22, rebuilt['legacy:name:oldname']['legacy_carry'])
                self.assertEqual(7, rebuilt['legacy:pid:99']['points'])
                self.assertEqual(7, rebuilt['legacy:pid:99']['legacy_carry'])
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                count = conn.execute(
                    'SELECT COUNT(*) FROM season_points WHERE season_id=1').fetchone()[0]
            # The rebuild also materialises the mission-only legacy:another row.
            self.assertEqual(3, count)

    def test_season_points_migrates_current_name_schema_and_merges_case(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'legacy_name.db')
            with p0_core._connect(db) as conn:
                conn.execute('''CREATE TABLE mission_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, pid INTEGER NOT NULL, name TEXT,
                    format TEXT, tariff TEXT, score INTEGER DEFAULT 0, stars INTEGER DEFAULT 0,
                    distance REAL DEFAULT 0, time REAL, reason TEXT, ts INTEGER,
                    season_id INTEGER, penalties TEXT DEFAULT '')''')
                conn.execute(
                    "INSERT INTO mission_results(pid,name,format,tariff,score,stars,"
                    "distance,time,reason,ts,season_id) VALUES"
                    "(5,'Alice','taxi','econom',100,5,1000,60,'completed',1000,1),"
                    "(8,'Recovered','taxi','econom',10,5,1000,60,'completed',1000,1)")
                conn.execute('''CREATE TABLE season_points (
                    season_id INTEGER, pid INTEGER, name TEXT NOT NULL DEFAULT '',
                    points INTEGER DEFAULT 0, PRIMARY KEY (season_id, name))''')
                conn.executemany(
                    'INSERT INTO season_points(season_id,pid,name,points) VALUES(?,?,?,?)',
                    ((1, 5, 'Alice', 150), (1, 5, 'alice', 50),
                     (1, 7, 'NoSource', 30), (1, 8, '', 15)))
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                rows = {r['driver_key']: dict(r) for r in conn.execute(
                    'SELECT driver_key,driver_uid,pid,name,points,legacy_carry '
                    'FROM season_points WHERE season_id=1')}
                self.assertEqual(200, rows['legacy:name:alice']['points'])
                self.assertEqual(100, rows['legacy:name:alice']['legacy_carry'])
                self.assertEqual('Alice', rows['legacy:name:alice']['name'])
                self.assertEqual(30, rows['legacy:name:nosource']['points'])
                self.assertEqual(30, rows['legacy:name:nosource']['legacy_carry'])
                self.assertEqual(15, rows['legacy:name:recovered']['points'])
                self.assertEqual(5, rows['legacy:name:recovered']['legacy_carry'])
                self.assertEqual('Recovered', rows['legacy:name:recovered']['name'])
                cols = {r['name'] for r in conn.execute(
                    'PRAGMA table_info(season_points)')}
                self.assertTrue({'season_id', 'driver_key', 'driver_uid', 'pid',
                                 'name', 'points', 'legacy_carry'} <= cols)
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                self.assertEqual(3, conn.execute(
                    'SELECT COUNT(*) FROM season_points WHERE season_id=1').fetchone()[0])

    def test_missions_api_groups_by_uid_and_exposes_uid(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'missions_uid.db')
            p0_core._init_db(db)
            uid_a = 'b:aaaaaaaaaaaaaaaa'
            uid_b = 'b:bbbbbbbbbbbbbbbb'
            uid_c = 'b:cccccccccccccccc'
            with p0_core._connect(db) as conn:
                conn.executemany(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id,driver_uid) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (
                        (1, 'Shared', 'taxi', 'econom', 100, 4, 100, 60,
                         'completed', 1000, 1, uid_a),
                        (2, 'Shared', 'taxi', 'econom', 60, 5, 100, 60,
                         'completed', 2000, 1, uid_b),
                        (3, 'OldName', 'taxi', 'econom', 40, 3, 100, 60,
                         'completed', 3000, 1, uid_a),
                        (4, 'NewName', 'taxi', 'econom', 20, 2, 100, 60,
                         'completed', 4000, 1, uid_a),
                        (5, 'NewName', 'taxi', 'econom', 30, 4, 100, 60,
                         'completed', 3500, 1, uid_c),
                        (6, 'Alice', 'taxi', 'econom', 50, 5, 100, 60,
                         'completed', 5000, 1, ''),
                        (7, 'alice', 'taxi', 'econom', 30, 3, 100, 60,
                         'completed', 6000, 1, ''),
                    ))
            payload = self._flask(db).get('/api/p0/missions?season_id=1').get_json()
            self.assertEqual(4, payload['summary']['drivers'])
            top = {row['uid'] or row['name']: row for row in payload['top_drivers']}
            self.assertEqual(160, top[uid_a]['score'])
            self.assertEqual('NewName', top[uid_a]['name'])
            self.assertEqual(4, top[uid_a]['pid'])
            self.assertEqual(3, top[uid_a]['missions'])
            self.assertEqual(60, top[uid_b]['score'])
            self.assertEqual(30, top[uid_c]['score'])
            self.assertEqual('NewName', top[uid_c]['name'])
            self.assertEqual(80, top['alice']['score'])
            self.assertEqual('alice', top['alice']['name'])
            self.assertEqual(7, top['alice']['pid'])
            self.assertEqual('', top['alice']['uid'])
            self.assertEqual(uid_c, top[uid_c]['uid'])
            by_ts = {row['ts']: row for row in payload['missions']}
            self.assertEqual(uid_a, by_ts[4000]['uid'])
            self.assertEqual(uid_b, by_ts[2000]['uid'])
            self.assertEqual('', by_ts[5000]['uid'])

    def test_leaderboard_groups_by_uid_and_legacy_name(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'leaderboard_uid.db')
            p0_core._init_db(db)
            uid_a = 'b:aaaaaaaaaaaaaaaa'
            uid_b = 'b:bbbbbbbbbbbbbbbb'
            uid_c = 'b:cccccccccccccccc'
            with p0_core._connect(db) as conn:
                conn.execute("INSERT INTO seasons(id,name,active) VALUES(1,'S1',1)")
                p0_history._process_event(conn, {
                    'ts': 100, 'type': 'race_start',
                    'data': {'race_id': 'r1', 'mode': 'race', 'format': 'sprint',
                             'car': 'Covet', 'track': 'Track'}})
                p0_history._process_event(conn, {
                    'ts': 150, 'type': 'race_end',
                    'data': {'race_id': 'r1', 'reason': 'all_finished', 'results': [
                        {'pid': 1, 'name': 'Alice', 'uid': uid_a, 'place': 1,
                         'time': 50, 'score': 50, 'dnf': False, 'disq': False},
                        {'pid': 2, 'name': 'Bob', 'uid': uid_b, 'place': 2,
                         'time': 51, 'score': 40, 'dnf': False, 'disq': False},
                        {'pid': 3, 'name': 'Bob', 'uid': uid_a, 'place': 3,
                         'time': 52, 'score': 10, 'dnf': False, 'disq': False},
                        {'pid': 4, 'name': 'OldNick', 'place': 4,
                         'time': 53, 'score': 20, 'dnf': False, 'disq': False},
                    ]}})
                base = {'format': 'taxi', 'tariff': 'econom', 'stars': 5,
                        'distance': 100, 'time': 60, 'reason': 'completed'}
                p0_history._process_event(conn, {
                    'ts': 200, 'type': 'mission_complete',
                    'data': dict(base, pid=5, name='Alice2', uid=uid_a, score=100)})
                p0_history._process_event(conn, {
                    'ts': 250, 'type': 'mission_complete',
                    'data': dict(base, pid=7, name='Bob', uid=uid_c, score=25)})
                p0_history._process_event(conn, {
                    'ts': 300, 'type': 'mission_complete',
                    'data': dict(base, pid=6, name='oldnick', score=30)})
            client = self._flask(db)
            payload = client.get('/api/p0/leaderboard?season_id=1').get_json()
            rows = {row['uid'] or row['name']: row for row in payload['leaderboard']}
            self.assertEqual(4, len(payload['leaderboard']))
            self.assertEqual(('Alice2', 5, 160),
                             (rows[uid_a]['name'], rows[uid_a]['pid'], rows[uid_a]['points']))
            self.assertEqual(('Bob', 2, 40),
                             (rows[uid_b]['name'], rows[uid_b]['pid'], rows[uid_b]['points']))
            self.assertEqual(('Bob', 7, 25),
                             (rows[uid_c]['name'], rows[uid_c]['pid'], rows[uid_c]['points']))
            self.assertEqual(('oldnick', 6, 50),
                             (rows['oldnick']['name'], rows['oldnick']['pid'],
                              rows['oldnick']['points']))
            self.assertEqual('', rows['oldnick']['uid'])
            with p0_core._connect(db) as conn:
                conn.execute('UPDATE seasons SET active=0')
            all_time = client.get('/api/p0/leaderboard').get_json()
            self.assertIsNone(all_time['season_id'])
            rows = {row['uid'] or row['name']: row for row in all_time['leaderboard']}
            self.assertEqual(160, rows[uid_a]['points'])
            self.assertEqual('Alice2', rows[uid_a]['name'])
            self.assertEqual(5, rows[uid_a]['pid'])
            self.assertEqual(50, rows['oldnick']['points'])
            self.assertEqual(6, rows['oldnick']['pid'])

    def test_uid_endpoint_returns_profile_and_no_moderation_fields(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'uid_endpoint.db')
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                conn.execute("INSERT INTO seasons(id,name,active) VALUES(1,'S1',1)")
                conn.executemany(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id,penalties,driver_uid) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    (
                        (1, 'Old', 'taxi', 'econom', 100, 5, 1000, 60,
                         'completed', 100, 1, 'damage:5', self.VALID_B),
                        (2, 'New', 'delivery', 'cargo', 50, 4, 500, 30,
                         'timeout', 200, 1, '', self.VALID_B),
                        (9, 'Other', 'taxi', 'econom', 10, 5, 100, 60,
                         'completed', 300, 1, '', p0_history._sanitize_driver_uid('p:9', 9)),
                    ))
            client = self._flask(db)
            response = client.get('/api/p0/players/uid/' + self.VALID_B)
            self.assertEqual(200, response.status_code, response.get_json())
            payload = response.get_json()
            self.assertIs(True, payload['success'])
            self.assertEqual(self.VALID_B, payload['uid'])
            player = payload['player']
            self.assertEqual('New', player['name'])
            self.assertEqual(2, player['pid'])
            self.assertEqual(200, player['last_seen'])
            self.assertEqual(2, player['missions'])
            self.assertEqual(150, player['score'])
            self.assertEqual(4.5, player['avg_stars'])
            self.assertEqual(1, player['failures'])
            self.assertEqual(2, len(payload['missions']))
            self.assertEqual(200, payload['missions'][0]['ts'])
            self.assertEqual('timeout', payload['missions'][0]['reason'])
            self.assertEqual('damage:5', payload['missions'][1]['penalties'])
            self.assertEqual(self.VALID_B, payload['missions'][0]['uid'])
            dumped = json.dumps(payload, ensure_ascii=False).lower()
            for forbidden in ('beammp', 'moderation', 'ban', 'mute', 'whitelist',
                              'incidents'):
                with self.subTest(forbidden=forbidden):
                    self.assertNotIn(forbidden, dumped)

            for bad in ('not-a-uid', 'B:' + 'a' * 16, 'b:123',
                        'p:9', 'p:10', 'p:12345678901234567890'):
                with self.subTest(bad=bad):
                    response = client.get('/api/p0/players/uid/' + bad)
                    self.assertEqual(400, response.status_code, response.get_json())
                    self.assertIs(False, response.get_json()['success'])
            missing = client.get('/api/p0/players/uid/n:' + 'f' * 16)
            self.assertEqual(404, missing.status_code, missing.get_json())

    def test_zero_star_excluded_per_driver_with_uid_and_legacy_groups(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'uid_zero_stars.db')
            p0_core._init_db(db)
            uid_a = 'b:aaaaaaaaaaaaaaaa'
            uid_b = 'b:bbbbbbbbbbbbbbbb'
            with p0_core._connect(db) as conn:
                conn.executemany(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id,driver_uid) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (
                        (1, 'Alice', 'taxi', 'econom', 100, 5, 1000, 60,
                         'completed', 1000, 1, uid_a),
                        (1, 'Alice', 'taxi', 'econom', 0, 0, 400, 200,
                         'timeout', 2000, 1, uid_a),
                        (2, 'Legacy', 'taxi', 'econom', 90, 4, 1000, 60,
                         'completed', 3000, 1, ''),
                        (3, 'legacy', 'taxi', 'econom', 0, 0, 400, 200,
                         'timeout', 4000, 1, ''),
                        (4, 'Bob', 'taxi', 'econom', 0, 0, 400, 200,
                         'timeout', 5000, 1, uid_b),
                    ))
            payload = self._flask(db).get('/api/p0/missions?season_id=1').get_json()
            self.assertEqual({
                'total': 5, 'completed': 2, 'failed': 3, 'earned': 190,
                'avg_stars': 4.5, 'avg_distance': 640.0, 'drivers': 3,
            }, payload['summary'])
            top = {row['uid'] or row['name']: row for row in payload['top_drivers']}
            self.assertEqual((2, 100, 5.0),
                             (top[uid_a]['missions'], top[uid_a]['score'],
                              top[uid_a]['avg_stars']))
            self.assertEqual((2, 90, 4.0),
                             (top['legacy']['missions'], top['legacy']['score'],
                              top['legacy']['avg_stars']))
            self.assertEqual((1, 0, 0.0),
                             (top[uid_b]['missions'], top[uid_b]['score'],
                              top[uid_b]['avg_stars']))

    def test_uid_endpoint_excludes_zero_stars_from_avg(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'uid_zero_stars_profile.db')
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                conn.executemany(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id,driver_uid) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (
                        (1, 'Mixed', 'taxi', 'econom', 100, 5, 1000, 60,
                         'completed', 1000, 1, self.VALID_B),
                        (1, 'Mixed', 'taxi', 'econom', 80, 4, 1200, 70,
                         'completed', 2000, 1, self.VALID_B),
                        (1, 'Mixed', 'taxi', 'econom', 0, 0, 400, 200,
                         'timeout', 3000, 1, self.VALID_B),
                        (2, 'Failed', 'taxi', 'econom', 0, 0, 400, 200,
                         'timeout', 1000, 1, self.VALID_N),
                        (2, 'Failed', 'taxi', 'econom', 0, 0, 400, 200,
                         'timeout', 2000, 1, self.VALID_N),
                    ))
            client = self._flask(db)
            mixed = client.get('/api/p0/players/uid/' + self.VALID_B).get_json()
            player = mixed['player']
            self.assertEqual(3, player['missions'])
            self.assertEqual(2, player['completed'])
            self.assertEqual(1, player['failures'])
            self.assertEqual(180, player['score'])
            self.assertEqual(4.5, player['avg_stars'])
            self.assertEqual(3, len(mixed['missions']))
            self.assertIn(0, [mission['stars'] for mission in mixed['missions']])

            failed = client.get('/api/p0/players/uid/' + self.VALID_N).get_json()
            player = failed['player']
            self.assertEqual(2, player['missions'])
            self.assertEqual(2, player['failures'])
            self.assertEqual(0, player['score'])
            self.assertEqual(0.0, player['avg_stars'])
            self.assertEqual(2, len(failed['missions']))

    def test_uid_endpoint_requires_login(self):
        anonymous = dashboard.app.test_client()
        response = anonymous.get('/api/p0/players/uid/' + self.VALID_B)
        self.assertEqual(401, response.status_code, response.get_json())
        self.assertIs(False, response.get_json()['success'])

    def test_migration_pid_reuse_is_season_scoped_and_does_not_double_count(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'pid_reuse.db')
            with p0_core._connect(db) as conn:
                conn.execute('''CREATE TABLE mission_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, pid INTEGER NOT NULL, name TEXT,
                    format TEXT, tariff TEXT, score INTEGER DEFAULT 0, stars INTEGER DEFAULT 0,
                    distance REAL DEFAULT 0, time REAL, reason TEXT, ts INTEGER,
                    season_id INTEGER)''')
                conn.executemany(
                    "INSERT INTO mission_results(pid,name,format,tariff,score,stars,"
                    "distance,time,reason,ts,season_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        (5, 'Alice', 'taxi', 'econom', 60, 5, 1000, 60, 'completed', 1000, 1),
                        (5, 'Bob', 'taxi', 'econom', 40, 5, 1000, 60, 'completed', 2000, 1),
                        (5, 'Dave', 'taxi', 'econom', 60, 5, 1000, 60, 'completed', 3000, 2),
                        (5, 'Eve', 'taxi', 'econom', 40, 5, 1000, 60, 'completed', 4000, 2),
                        (5, 'Carol', 'taxi', 'econom', 999, 5, 1000, 60, 'completed', 5000, 3),
                    ))
                conn.execute('''CREATE TABLE season_points (
                    season_id INTEGER, pid INTEGER, points INTEGER DEFAULT 0,
                    PRIMARY KEY (season_id, pid))''')
                conn.executemany(
                    'INSERT INTO season_points(season_id,pid,points) VALUES(?,?,?)',
                    ((1, 5, 100), (2, 5, 150)))
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                migrated = {row['season_id']: (row['driver_key'], row['points'], row['legacy_carry'])
                            for row in conn.execute(
                                'SELECT season_id,driver_key,points,legacy_carry '
                                'FROM season_points')}
                self.assertEqual((None, None, None), migrated.get(1, (None, None, None)))
                self.assertEqual(('legacy:pid:5', 50, 50), migrated[2])
                p0_history._rebuild_season_points(conn, 1)
                p0_history._rebuild_season_points(conn, 2)
                season1 = {row['driver_key']: row['points'] for row in conn.execute(
                    'SELECT driver_key,points FROM season_points WHERE season_id=1')}
                season2 = {row['driver_key']: row['points'] for row in conn.execute(
                    'SELECT driver_key,points FROM season_points WHERE season_id=2')}
                self.assertEqual({'legacy:name:alice': 60, 'legacy:name:bob': 40}, season1)
                self.assertEqual(100, sum(season1.values()))
                self.assertEqual({
                    'legacy:name:dave': 60, 'legacy:name:eve': 40,
                    'legacy:pid:5': 50,
                }, season2)
                self.assertEqual(150, sum(season2.values()))
                self.assertNotIn('legacy:name:carol', season1)
                self.assertNotIn('legacy:name:carol', season2)
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                self.assertEqual(2, conn.execute(
                    'SELECT COUNT(*) FROM season_points WHERE season_id=1').fetchone()[0])
                self.assertEqual(3, conn.execute(
                    'SELECT COUNT(*) FROM season_points WHERE season_id=2').fetchone()[0])
                self.assertEqual(100, conn.execute(
                    'SELECT SUM(points) FROM season_points WHERE season_id=1').fetchone()[0])
                self.assertEqual(150, conn.execute(
                    'SELECT SUM(points) FROM season_points WHERE season_id=2').fetchone()[0])

    def test_migration_empty_names_and_carry_only_rows(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'empty_names.db')
            with p0_core._connect(db) as conn:
                conn.execute('''CREATE TABLE mission_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, pid INTEGER NOT NULL, name TEXT,
                    format TEXT, tariff TEXT, score INTEGER DEFAULT 0, stars INTEGER DEFAULT 0,
                    distance REAL DEFAULT 0, time REAL, reason TEXT, ts INTEGER,
                    season_id INTEGER)''')
                conn.executemany(
                    "INSERT INTO mission_results(pid,name,format,tariff,score,stars,"
                    "distance,time,reason,ts,season_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    ((8, '', 'taxi', 'econom', 10, 5, 1000, 60, 'completed', 1000, 1),))
                conn.execute('''CREATE TABLE season_points (
                    season_id INTEGER, pid INTEGER, points INTEGER DEFAULT 0,
                    PRIMARY KEY (season_id, pid))''')
                conn.executemany(
                    'INSERT INTO season_points(season_id,pid,points) VALUES(?,?,?)',
                    ((1, 7, 20), (1, 8, 15)))
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                rows = {row['driver_key']: (row['points'], row['legacy_carry'], row['name'])
                        for row in conn.execute(
                            'SELECT driver_key,points,legacy_carry,name FROM season_points')}
                self.assertEqual((20, 20, '7'), rows['legacy:pid:7'])
                self.assertEqual((15, 5, '8'), rows['legacy:pid:8'])
                p0_history._rebuild_season_points(conn, 1)
                rebuilt = {row['driver_key']: (row['points'], row['legacy_carry'])
                           for row in conn.execute(
                               'SELECT driver_key,points,legacy_carry FROM season_points')}
                self.assertEqual((20, 20), rebuilt['legacy:pid:7'])
                self.assertEqual((15, 5), rebuilt['legacy:pid:8'])
            p0_core._init_db(db)
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                self.assertEqual(2, conn.execute(
                    'SELECT COUNT(*) FROM season_points').fetchone()[0])
                self.assertEqual(35, conn.execute(
                    'SELECT SUM(points) FROM season_points').fetchone()[0])
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'empty_name_schema.db')
            with p0_core._connect(db) as conn:
                conn.execute('''CREATE TABLE mission_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, pid INTEGER NOT NULL, name TEXT,
                    format TEXT, tariff TEXT, score INTEGER DEFAULT 0, stars INTEGER DEFAULT 0,
                    distance REAL DEFAULT 0, time REAL, reason TEXT, ts INTEGER,
                    season_id INTEGER)''')
                conn.execute('''CREATE TABLE season_points (
                    season_id INTEGER, pid INTEGER, name TEXT NOT NULL DEFAULT '',
                    points INTEGER DEFAULT 0, PRIMARY KEY (season_id, name))''')
                conn.execute(
                    "INSERT INTO season_points(season_id,pid,name,points) VALUES(1,9,'',12)")
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                rows = {row['driver_key']: (row['points'], row['legacy_carry'])
                        for row in conn.execute(
                            'SELECT driver_key,points,legacy_carry FROM season_points')}
                self.assertEqual({'legacy:pid:9': (12, 12)}, rows)

    def test_migration_collision_between_pid_name_and_empty_pid(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'collision.db')
            with p0_core._connect(db) as conn:
                conn.execute('''CREATE TABLE mission_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, pid INTEGER NOT NULL, name TEXT,
                    format TEXT, tariff TEXT, score INTEGER DEFAULT 0, stars INTEGER DEFAULT 0,
                    distance REAL DEFAULT 0, time REAL, reason TEXT, ts INTEGER,
                    season_id INTEGER)''')
                conn.execute(
                    "INSERT INTO mission_results(pid,name,format,tariff,score,stars,"
                    "distance,time,reason,ts,season_id) VALUES"
                    "(7,'pid:42','taxi','econom',20,5,1000,60,'completed',1000,1)")
                conn.execute('''CREATE TABLE season_points (
                    season_id INTEGER, pid INTEGER, name TEXT NOT NULL DEFAULT '',
                    points INTEGER DEFAULT 0, PRIMARY KEY (season_id, name))''')
                conn.executemany(
                    'INSERT INTO season_points(season_id,pid,name,points) VALUES(?,?,?,?)',
                    ((1, 7, 'pid:42', 50), (1, 42, '', 10)))
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                rows = {row['driver_key']: (row['pid'], row['name'], row['points'],
                                            row['legacy_carry'])
                        for row in conn.execute(
                            'SELECT driver_key,pid,name,points,legacy_carry '
                            'FROM season_points WHERE season_id=1')}
                self.assertEqual((7, 'pid:42', 50, 30), rows['legacy:name:pid:42'])
                self.assertEqual((42, '42', 10, 10), rows['legacy:pid:42'])
                p0_history._rebuild_season_points(conn, 1)
                rebuilt = {row['driver_key']: (row['points'], row['legacy_carry'])
                           for row in conn.execute(
                               'SELECT driver_key,points,legacy_carry FROM season_points')}
                self.assertEqual((50, 30), rebuilt['legacy:name:pid:42'])
                self.assertEqual((10, 10), rebuilt['legacy:pid:42'])
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                self.assertEqual(2, conn.execute(
                    'SELECT COUNT(*) FROM season_points').fetchone()[0])

    def test_migrated_legacy_pid_keys_reclassify_idempotently(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'reclassify.db')
            p0_core._init_db(db)
            uid = self.VALID_B
            with p0_core._connect(db) as conn:
                conn.executemany(
                    'INSERT INTO season_points(season_id,driver_key,driver_uid,pid,name,'
                    'points,legacy_carry) VALUES(?,?,?,?,?,?,?)',
                    (
                        (1, 'legacy:pid:42', '', 42, 'pid:42', 30, 10),
                        (1, 'legacy:name:pid:42', '', 7, 'pid:42', 50, 20),
                        (1, 'legacy:pid:7', '', 7, '7', 5, 5),
                        (1, 'legacy:pid:5', '', 5, 'Alice', 40, 15),
                        (1, 'legacy:oldname', '', 5, 'OldName', 25, 5),
                        (1, uid, uid, 9, 'Stable', 70, 0),
                    ))
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                rows = {row['driver_key']: (row['points'], row['legacy_carry'], row['driver_uid'])
                        for row in conn.execute(
                            'SELECT driver_key,points,legacy_carry,driver_uid '
                            'FROM season_points WHERE season_id=1')}
                self.assertNotIn('legacy:pid:42', rows)
                self.assertNotIn('legacy:pid:5', rows)
                self.assertNotIn('legacy:oldname', rows)
                self.assertEqual((80, 30, ''), rows['legacy:name:pid:42'])
                self.assertEqual((40, 15, ''), rows['legacy:name:alice'])
                self.assertEqual((25, 5, ''), rows['legacy:name:oldname'])
                self.assertEqual((5, 5, ''), rows['legacy:pid:7'])
                self.assertEqual((70, 0, uid), rows[uid])
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                self.assertEqual(5, conn.execute(
                    'SELECT COUNT(*) FROM season_points WHERE season_id=1').fetchone()[0])

    def test_uid_endpoint_race_only_and_combined_stats(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'uid_races.db')
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                conn.executemany(
                    'INSERT INTO races(id,format,started_at,ended_at,season_id) VALUES(?,?,?,?,?)',
                    (('r1', 'sprint', 100, 200, 1), ('r2', 'sprint', 300, 400, 1),
                     ('r3', 'sprint', 500, 600, 1)))
                conn.executemany(
                    'INSERT INTO race_results(race_id,pid,name,place,score,driver_uid) '
                    'VALUES(?,?,?,?,?,?)',
                    (
                        ('r1', 3, 'RaceOnly', 1, 25, self.VALID_N),
                        ('r2', 4, 'RaceNew', 2, 15, self.VALID_N),
                        ('r3', 2, 'RaceMixed', 1, 30, self.VALID_B),
                    ))
                conn.execute(
                    "INSERT INTO mission_results(pid,name,format,tariff,score,stars,"
                    "distance,time,reason,ts,season_id,driver_uid) "
                    "VALUES(1,'OldMission','taxi','econom',100,5,1000,60,'completed',500,1,?)",
                    (self.VALID_B,))
            client = self._flask(db)
            race_only = client.get('/api/p0/players/uid/' + self.VALID_N)
            self.assertEqual(200, race_only.status_code, race_only.get_json())
            payload = race_only.get_json()
            self.assertEqual([], payload['missions'])
            player = payload['player']
            self.assertEqual(0, player['missions'])
            self.assertEqual(0, player['score'])
            self.assertEqual(0, player['failures'])
            self.assertEqual(2, player['races'])
            self.assertEqual(40, player['race_score'])
            self.assertEqual('RaceNew', player['name'])
            self.assertEqual(4, player['pid'])
            self.assertEqual(400, player['last_seen'])

            combined = client.get('/api/p0/players/uid/' + self.VALID_B).get_json()
            player = combined['player']
            self.assertEqual('RaceMixed', player['name'])
            self.assertEqual(2, player['pid'])
            self.assertEqual(600, player['last_seen'])
            self.assertEqual(1, player['missions'])
            self.assertEqual(100, player['score'])
            self.assertEqual(1, player['races'])
            self.assertEqual(30, player['race_score'])
            self.assertEqual(1, len(combined['missions']))

    def test_uid_endpoint_kpis_use_all_rows_and_history_is_limited(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'uid_many.db')
            p0_core._init_db(db)
            rows = []
            for i in range(65):
                rows.append((
                    1, 'Many', 'taxi', 'econom', 10, 4, 1000.0, 60,
                    'completed' if i < 60 else 'timeout', 1000 + i, 1, self.VALID_B))
            with p0_core._connect(db) as conn:
                conn.executemany(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id,driver_uid) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)', rows)
            payload = self._flask(db).get(
                '/api/p0/players/uid/' + self.VALID_B).get_json()
            player = payload['player']
            self.assertEqual(65, player['missions'])
            self.assertEqual(60, player['completed'])
            self.assertEqual(5, player['failures'])
            self.assertEqual(650, player['score'])
            self.assertEqual(4.0, player['avg_stars'])
            self.assertEqual(1000.0, player['avg_distance'])
            self.assertEqual(50, len(payload['missions']))
            self.assertEqual(1064, payload['missions'][0]['ts'])
            self.assertEqual(1015, payload['missions'][-1]['ts'])

    def test_legacy_p_uid_is_grouped_as_legacy_not_uid(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'legacy_p.db')
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                conn.executemany(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id,driver_uid) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (
                        (42, '', 'taxi', 'econom', 20, 5, 1000, 60,
                         'completed', 1000, 1, 'p:42'),
                        (7, 'Alice', 'taxi', 'econom', 30, 5, 1000, 60,
                         'completed', 2000, 1, 'p:7'),
                    ))
            client = self._flask(db)
            # No active season_points rows yet; all-time board groups legacy keys.
            all_time = client.get('/api/p0/leaderboard').get_json()
            rows = {(row['name'], row['uid']): row['points']
                    for row in all_time['leaderboard']}
            self.assertEqual({('42', ''): 20, ('Alice', ''): 30}, rows)
            missions = client.get('/api/p0/missions?season_id=1').get_json()
            self.assertEqual(2, missions['summary']['drivers'])
            top = {(row['name'], row['uid']): row['score']
                   for row in missions['top_drivers']}
            self.assertEqual({('42', ''): 20, ('Alice', ''): 30}, top)
            self.assertEqual(400, client.get('/api/p0/players/uid/p:42').status_code)

    def test_legacy_rows_merge_into_unique_uid_in_missions_admin(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'missions_legacy_merge.db')
            p0_core._init_db(db)
            uid = 'b:1111111111111111'
            rows = []
            for index in range(4):
                rows.append((1, 'Murk101', 'taxi', 'econom', 400, 5, 1000, 60,
                             'completed', 1000 + index, 1, uid))
            for index in range(5):
                rows.append((1, 'Murk101', 'taxi', 'econom', 400, 4, 1000, 60,
                             'completed', 1010 + index, 1, uid))
            rows.append((1, 'Murk101', 'taxi', 'econom', 11, 4, 1000, 60,
                         'completed', 1020, 1, uid))
            for index in range(4):
                rows.append((1, 'Murk101', 'taxi', 'econom', 0, 0, 400, 200,
                             'timeout', 1030 + index, 1, uid))
            for index, score in enumerate((200, 200, 200, 200, 135)):
                rows.append((8, 'Murk101', 'taxi', 'econom', score, 4, 1000, 60,
                             'completed', 2000 + index, 1, ''))
            rows.append((8, 'Murk101', 'taxi', 'econom', 0, 0, 400, 200,
                         'timeout', 3000, 1, ''))
            with p0_core._connect(db) as conn:
                conn.executemany(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id,driver_uid) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)', rows)
            payload = self._flask(db).get('/api/p0/missions?season_id=1').get_json()
            self.assertEqual(1, payload['summary']['drivers'])
            self.assertEqual(20, payload['summary']['total'])
            self.assertEqual(15, payload['summary']['completed'])
            self.assertEqual(4546, payload['summary']['earned'])
            self.assertEqual(4.3, payload['summary']['avg_stars'])
            self.assertEqual(1, len(payload['top_drivers']))
            top = payload['top_drivers'][0]
            self.assertEqual({
                'pid': 8, 'name': 'Murk101', 'missions': 20, 'score': 4546,
                'avg_stars': 4.3, 'uid': uid,
            }, top)

    def test_ambiguous_legacy_name_stays_separate_and_invalid_uid_is_legacy(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'missions_ambiguous.db')
            p0_core._init_db(db)
            uid_a = self.VALID_B
            uid_b = self.VALID_N
            with p0_core._connect(db) as conn:
                conn.executemany(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id,driver_uid) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (
                        (1, 'Shared', 'taxi', 'econom', 100, 5, 100, 60,
                         'completed', 1000, 1, uid_a),
                        (2, ' shared ', 'taxi', 'econom', 60, 4, 100, 60,
                         'completed', 2000, 1, uid_b),
                        (3, 'SHARED', 'taxi', 'econom', 40, 3, 100, 60,
                         'completed', 3000, 1, ''),
                        (4, ' solo ', 'taxi', 'econom', 10, 5, 100, 60,
                         'completed', 4000, 1, ''),
                        (5, 'puser', 'taxi', 'econom', 5, 4, 100, 60,
                         'completed', 5000, 1, 'p:3'),
                    ))
            payload = self._flask(db).get('/api/p0/missions?season_id=1').get_json()
            self.assertEqual(5, payload['summary']['drivers'])
            top = {(row['uid'], row['name']): row for row in payload['top_drivers']}
            self.assertEqual(100, top[(uid_a, 'Shared')]['score'])
            self.assertEqual(60, top[(uid_b, 'shared')]['score'])
            self.assertEqual((40, 1), (top[('', 'SHARED')]['score'],
                                       top[('', 'SHARED')]['missions']))
            self.assertEqual(10, top[('', 'solo')]['score'])
            self.assertEqual(5, top[('', 'puser')]['score'])
            self.assertNotIn((uid_a, 'SHARED'), top)

    def test_legacy_name_normalization_matches_durable_uid(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'missions_normalize.db')
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                conn.executemany(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id,driver_uid) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (
                        (10, '  Murk101  ', 'taxi', 'econom', 100, 5, 100, 60,
                         'completed', 1000, 1, self.VALID_B),
                        (7, 'MURK101', 'taxi', 'econom', 40, 3, 100, 60,
                         'completed', 2000, 1, ''),
                        (8, ' murk101 ', 'taxi', 'econom', 20, 4, 100, 60,
                         'completed', 3000, 1, ''),
                    ))
            payload = self._flask(db).get('/api/p0/missions?season_id=1').get_json()
            self.assertEqual(1, payload['summary']['drivers'])
            self.assertEqual(1, len(payload['top_drivers']))
            self.assertEqual({
                'pid': 8, 'name': 'murk101', 'missions': 3, 'score': 160,
                'avg_stars': 4.0, 'uid': self.VALID_B,
            }, payload['top_drivers'][0])

    def test_season_points_keeps_legacy_carry_under_legacy_key(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'season_points_merge.db')
            p0_core._init_db(db)
            uid_m = 'b:1111111111111111'
            with p0_core._connect(db) as conn:
                conn.execute("INSERT INTO seasons(id,name,active) VALUES(1,'S1',1)")
                conn.executemany(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id,driver_uid) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (
                        (1, 'Murk101', 'taxi', 'econom', 300, 5, 100, 60,
                         'completed', 1000, 1, uid_m),
                        (2, 'Murk101', 'taxi', 'econom', 100, 4, 100, 60,
                         'completed', 2000, 1, ''),
                        (3, 'Twin', 'taxi', 'econom', 50, 5, 100, 60,
                         'completed', 1000, 1, self.VALID_B),
                        (4, 'Twin', 'taxi', 'econom', 60, 5, 100, 60,
                         'completed', 2000, 1, self.VALID_N),
                        (5, 'Twin', 'taxi', 'econom', 10, 3, 100, 60,
                         'completed', 3000, 1, ''),
                        (6, 'Solo', 'taxi', 'econom', 5, 3, 100, 60,
                         'completed', 4000, 1, ''),
                    ))
                conn.executemany(
                    'INSERT INTO season_points(season_id,driver_key,driver_uid,pid,'
                    'name,points,legacy_carry) VALUES(?,?,?,?,?,?,?)',
                    (
                        (1, uid_m, uid_m, 1, 'Murk101', 120, 20),
                        (1, 'legacy:name:murk101', '', 2, 'Murk101', 130, 30),
                        (1, 'legacy:name:twin', '', 5, 'Twin', 50, 40),
                        (1, 'legacy:name:solo', '', 6, 'Solo', 15, 10),
                    ))
            for _ in range(2):
                with p0_core._connect(db) as conn:
                    p0_history._rebuild_season_points(conn, 1)
                    rows = {row['driver_key']: dict(row) for row in conn.execute(
                        'SELECT driver_key,driver_uid,pid,name,points,legacy_carry '
                        'FROM season_points WHERE season_id=1')}
                self.assertEqual(
                    (uid_m, 2, 'Murk101', 420, 20),
                    (rows[uid_m]['driver_uid'], rows[uid_m]['pid'],
                     rows[uid_m]['name'], rows[uid_m]['points'],
                     rows[uid_m]['legacy_carry']))
                self.assertEqual(
                    ('', 30, 30, 'Murk101'),
                    (rows['legacy:name:murk101']['driver_uid'],
                     rows['legacy:name:murk101']['points'],
                     rows['legacy:name:murk101']['legacy_carry'],
                     rows['legacy:name:murk101']['name']))
                self.assertEqual((50, 0), (rows[self.VALID_B]['points'],
                                           rows[self.VALID_B]['legacy_carry']))
                self.assertEqual((60, 0), (rows[self.VALID_N]['points'],
                                           rows[self.VALID_N]['legacy_carry']))
                self.assertEqual(
                    ('', 50, 40),
                    (rows['legacy:name:twin']['driver_uid'],
                     rows['legacy:name:twin']['points'],
                     rows['legacy:name:twin']['legacy_carry']))
                self.assertEqual(
                    ('', 15, 10),
                    (rows['legacy:name:solo']['driver_uid'],
                     rows['legacy:name:solo']['points'],
                     rows['legacy:name:solo']['legacy_carry']))
                self.assertEqual(625, sum(row['points'] for row in rows.values()))
                self.assertEqual(6, len(rows))
            board = self._flask(db).get(
                '/api/p0/leaderboard?season_id=1').get_json()['leaderboard']
            by_uid = {row['uid']: row for row in board if row['uid']}
            self.assertEqual(450, by_uid[uid_m]['points'])
            self.assertEqual(5, len(board))
            self.assertEqual([15, 50], sorted(
                row['points'] for row in board if row['uid'] == ''))

    def test_legacy_carry_survives_second_uid_and_reset(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'carry_survives.db')
            p0_core._init_db(db)
            uid_a = 'b:1111111111111111'
            uid_b = 'b:2222222222222222'
            insert_sql = (
                'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                'distance,time,reason,ts,season_id,driver_uid) '
                'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)')
            with p0_core._connect(db) as conn:
                conn.execute("INSERT INTO seasons(id,name,active) VALUES(1,'S1',1)")
                conn.executemany(insert_sql, (
                    (1, 'Murk101', 'taxi', 'econom', 300, 5, 100, 60,
                     'completed', 1000, 1, uid_a),
                    (2, 'Murk101', 'taxi', 'econom', 100, 4, 100, 60,
                     'completed', 2000, 1, ''),
                ))
                conn.execute(
                    'INSERT INTO season_points(season_id,driver_key,driver_uid,pid,'
                    'name,points,legacy_carry) VALUES(?,?,?,?,?,?,?)',
                    (1, 'legacy:name:murk101', '', 2, 'Murk101', 140, 40))
            with p0_core._connect(db) as conn:
                p0_history._rebuild_season_points(conn, 1)
                rows = {row['driver_key']: dict(row) for row in conn.execute(
                    'SELECT driver_key,points,legacy_carry,driver_uid '
                    'FROM season_points WHERE season_id=1')}
            self.assertEqual((400, 0), (rows[uid_a]['points'],
                                        rows[uid_a]['legacy_carry']))
            self.assertEqual((40, 40, ''),
                             (rows['legacy:name:murk101']['points'],
                              rows['legacy:name:murk101']['legacy_carry'],
                              rows['legacy:name:murk101']['driver_uid']))
            self.assertEqual(440, sum(row['points'] for row in rows.values()))
            board = self._flask(db).get(
                '/api/p0/leaderboard?season_id=1').get_json()['leaderboard']
            self.assertEqual([(uid_a, 440)],
                             [(row['uid'], row['points']) for row in board])

            with p0_core._connect(db) as conn:
                conn.execute(insert_sql, (
                    3, 'Murk101', 'taxi', 'econom', 50, 4, 100, 60,
                    'completed', 3000, 1, uid_b))
                p0_history._rebuild_season_points(conn, 1)
                rows = {row['driver_key']: dict(row) for row in conn.execute(
                    'SELECT driver_key,points,legacy_carry,driver_uid '
                    'FROM season_points WHERE season_id=1')}
            self.assertEqual(300, rows[uid_a]['points'])
            self.assertEqual(50, rows[uid_b]['points'])
            self.assertEqual((140, 40, ''),
                             (rows['legacy:name:murk101']['points'],
                              rows['legacy:name:murk101']['legacy_carry'],
                              rows['legacy:name:murk101']['driver_uid']))
            self.assertEqual(490, sum(row['points'] for row in rows.values()))
            board = self._flask(db).get(
                '/api/p0/leaderboard?season_id=1').get_json()['leaderboard']
            self.assertEqual(3, len(board))
            self.assertEqual({uid_a: 300, uid_b: 50, '': 140},
                             {row['uid']: row['points'] for row in board})

            with p0_core._connect(db) as conn:
                p0_history._reset_player_stats_db(conn, uid_a)
                rows = {row['driver_key']: dict(row) for row in conn.execute(
                    'SELECT driver_key,points,legacy_carry '
                    'FROM season_points WHERE season_id=1')}
            self.assertNotIn(uid_a, rows)
            self.assertEqual((150, 0),
                             (rows[uid_b]['points'],
                              rows[uid_b]['legacy_carry']))
            self.assertEqual((40, 40),
                             (rows['legacy:name:murk101']['points'],
                              rows['legacy:name:murk101']['legacy_carry']))
            self.assertEqual(190, sum(row['points'] for row in rows.values()))
            self.assertEqual(2, len(rows))

            with p0_core._connect(db) as conn:
                p0_history._reset_player_stats_db(conn, uid_b)
                rows = {row['driver_key']: dict(row) for row in conn.execute(
                    'SELECT driver_key,points,legacy_carry '
                    'FROM season_points WHERE season_id=1')}
            self.assertEqual({('legacy:name:murk101', 140, 40)},
                             {(key, row['points'], row['legacy_carry'])
                              for key, row in rows.items()})

    def test_season_leaderboard_read_merges_legacy_without_rebuild(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'season_read_merge.db')
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                conn.executemany(
                    'INSERT INTO season_points(season_id,driver_key,driver_uid,pid,'
                    'name,points,legacy_carry) VALUES(?,?,?,?,?,?,?)',
                    (
                        (7, self.VALID_B, self.VALID_B, 1, 'Murk101', 10, 0),
                        (7, 'legacy:name:murk101', '', 2, 'MURK101', 20, 20),
                    ))
            payload = self._flask(db).get(
                '/api/p0/leaderboard?season_id=7').get_json()
            self.assertEqual([{
                'uid': self.VALID_B, 'pid': 1, 'name': 'Murk101', 'points': 30,
            }], payload['leaderboard'])
            with p0_core._connect(db) as conn:
                self.assertEqual(2, conn.execute(
                    'SELECT COUNT(*) FROM season_points').fetchone()[0])
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'old_season_points.db')
            with p0_core._connect(db) as conn:
                conn.execute(
                    'CREATE TABLE players(pid INTEGER PRIMARY KEY, name TEXT)')
                conn.execute(
                    'CREATE TABLE season_points(season_id INTEGER, '
                    'driver_key TEXT, pid INTEGER, name TEXT, points INTEGER, '
                    'legacy_carry INTEGER DEFAULT 0)')
                conn.execute(
                    "INSERT INTO season_points(season_id,driver_key,pid,name,"
                    "points,legacy_carry) VALUES(3,'legacy:name:alice',1,'Alice',12,0)")
            payload = self._flask(db).get(
                '/api/p0/leaderboard?season_id=3').get_json()
            self.assertEqual([{
                'uid': '', 'pid': 1, 'name': 'Alice', 'points': 12,
            }], payload['leaderboard'])

    def test_reset_rebuilds_season_to_keep_legacy_points(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'reset_rebuild.db')
            p0_core._init_db(db)
            uid = 'b:1111111111111111'
            with p0_core._connect(db) as conn:
                conn.execute("INSERT INTO seasons(id,name,active) VALUES(1,'S1',1)")
                conn.executemany(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id,driver_uid) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (
                        (1, 'Murk101', 'taxi', 'econom', 20, 5, 100, 60,
                         'completed', 1000, 1, uid),
                        (2, 'Murk101', 'taxi', 'econom', 10, 4, 100, 60,
                         'completed', 2000, 1, ''),
                    ))
                p0_history._rebuild_season_points(conn, 1)
                before = {row['driver_key']: row['points'] for row in conn.execute(
                    'SELECT driver_key,points FROM season_points WHERE season_id=1')}
            self.assertEqual({uid: 30}, before)
            with p0_core._connect(db) as conn:
                p0_history._reset_player_stats_db(conn, uid)
                rows = {row['driver_key']: dict(row) for row in conn.execute(
                    'SELECT driver_key,driver_uid,pid,name,points,legacy_carry '
                    'FROM season_points WHERE season_id=1')}
            self.assertEqual({'legacy:name:murk101'}, set(rows))
            self.assertEqual(('', 10, 0, 'Murk101'),
                             (rows['legacy:name:murk101']['driver_uid'],
                              rows['legacy:name:murk101']['points'],
                              rows['legacy:name:murk101']['legacy_carry'],
                              rows['legacy:name:murk101']['name']))
            board = self._flask(db).get(
                '/api/p0/leaderboard?season_id=1').get_json()['leaderboard']
            self.assertEqual([{
                'uid': '', 'pid': 2, 'name': 'Murk101', 'points': 10,
            }], board)
            with p0_core._connect(db) as conn:
                removed, _ = p0_history._reset_player_stats_db(conn, uid)
            self.assertEqual(0, sum(removed.values()))
            board = self._flask(db).get(
                '/api/p0/leaderboard?season_id=1').get_json()['leaderboard']
            self.assertEqual(10, board[0]['points'])

    def test_reset_uid_only_in_season_points_keeps_other_rows(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'reset_sp_only.db')
            p0_core._init_db(db)
            uid = 'b:1111111111111111'
            with p0_core._connect(db) as conn:
                conn.executemany(
                    'INSERT INTO season_points(season_id,driver_key,driver_uid,pid,'
                    'name,points,legacy_carry) VALUES(?,?,?,?,?,?,?)',
                    (
                        (1, uid, uid, 1, 'Alice', 100, 0),
                        (1, 'legacy:name:bob', '', 2, 'Bob', 200, 0),
                        (1, 'legacy:name:carol', '', 3, 'Carol', 300, 0),
                    ))
            with p0_core._connect(db) as conn:
                removed, _ = p0_history._reset_player_stats_db(conn, uid)
                rows = {row['driver_key']: row['points'] for row in conn.execute(
                    'SELECT driver_key,points FROM season_points WHERE season_id=1')}
            self.assertEqual(1, removed['season_points'])
            self.assertEqual({'legacy:name:bob': 200, 'legacy:name:carol': 300},
                             rows)
            board = self._flask(db).get(
                '/api/p0/leaderboard?season_id=1').get_json()['leaderboard']
            self.assertEqual({'Bob': 200, 'Carol': 300},
                             {row['name']: row['points'] for row in board})

    def test_rebuild_and_read_share_saved_uid_name_map(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'saved_uid_map.db')
            p0_core._init_db(db)
            uid_a = 'b:1111111111111111'
            uid_b = 'b:2222222222222222'
            with p0_core._connect(db) as conn:
                conn.executemany(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id,driver_uid) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (
                        (1, 'Alice', 'taxi', 'econom', 20, 5, 100, 60,
                         'completed', 1000, 1, uid_b),
                        (2, 'Alice', 'taxi', 'econom', 10, 4, 100, 60,
                         'completed', 2000, 1, ''),
                    ))
                conn.execute(
                    'INSERT INTO season_points(season_id,driver_key,driver_uid,pid,'
                    'name,points,legacy_carry) VALUES(?,?,?,?,?,?,?)',
                    (1, uid_a, uid_a, 5, 'Alice', 100, 0))
                p0_history._rebuild_season_points(conn, 1)
                rows = {row['driver_key']: (row['driver_uid'], row['points'],
                                            row['legacy_carry'])
                        for row in conn.execute(
                            'SELECT driver_key,driver_uid,points,legacy_carry '
                            'FROM season_points WHERE season_id=1')}
            self.assertEqual({
                uid_a: (uid_a, 100, 0),
                uid_b: (uid_b, 20, 0),
                'legacy:name:alice': ('', 10, 0),
            }, rows)
            board = self._flask(db).get(
                '/api/p0/leaderboard?season_id=1').get_json()['leaderboard']
            self.assertEqual(3, len(board))
            self.assertEqual({uid_a: 100, uid_b: 20, '': 10},
                             {row['uid']: row['points'] for row in board})

            with p0_core._connect(db) as conn:
                conn.execute(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id,driver_uid) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (6, 'AliceTwo', 'taxi', 'econom', 5, 5, 100, 60,
                     'completed', 3000, 1, uid_a))
            board = self._flask(db).get(
                '/api/p0/leaderboard?season_id=1').get_json()['leaderboard']
            self.assertEqual({uid_a: 100, uid_b: 30},
                             {row['uid']: row['points'] for row in board})
            with p0_core._connect(db) as conn:
                p0_history._rebuild_season_points(conn, 1)
                rows = {row['driver_key']: row['points'] for row in conn.execute(
                    'SELECT driver_key,points FROM season_points WHERE season_id=1')}
            self.assertEqual({uid_a: 5, uid_b: 30}, rows)
            with p0_core._connect(db) as conn:
                conn.execute('DELETE FROM mission_results WHERE driver_uid=?', (uid_a,))
                p0_history._rebuild_season_points(conn, 1)
                rows = {row['driver_key']: row['points'] for row in conn.execute(
                    'SELECT driver_key,points FROM season_points WHERE season_id=1')}
            self.assertEqual({uid_a: 5, uid_b: 30}, rows)

    def test_rebuild_preserves_fallback_uid_points_before_legacy_merge(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'fallback_uid_points.db')
            p0_core._init_db(db)
            uid_a = 'b:1111111111111111'
            uid_b = 'b:2222222222222222'
            with p0_core._connect(db) as conn:
                conn.executemany(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id,driver_uid) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (
                        (2, 'Alice', 'taxi', 'econom', 10, 4, 100, 60,
                         'completed', 2000, 1, ''),
                        (3, 'Bob', 'taxi', 'econom', 20, 5, 100, 60,
                         'completed', 1500, 1, uid_b),
                    ))
                conn.execute(
                    'INSERT INTO season_points(season_id,driver_key,driver_uid,pid,'
                    'name,points,legacy_carry) VALUES(?,?,?,?,?,?,?)',
                    (1, uid_a, uid_a, 5, 'Alice', 100, 0))
                p0_history._rebuild_season_points(conn, 1)
                rows = {row['driver_key']: (row['driver_uid'], row['points'],
                                            row['legacy_carry'])
                        for row in conn.execute(
                            'SELECT driver_key,driver_uid,points,legacy_carry '
                            'FROM season_points WHERE season_id=1')}
            self.assertEqual({
                uid_a: (uid_a, 100, 0),
                uid_b: (uid_b, 20, 0),
                'legacy:name:alice': ('', 10, 0),
            }, rows)
            board = self._flask(db).get(
                '/api/p0/leaderboard?season_id=1').get_json()['leaderboard']
            self.assertEqual(2, len(board))
            self.assertEqual({uid_a: 110, uid_b: 20},
                             {row['uid']: row['points'] for row in board})

    def test_reset_with_uid_source_keeps_saved_legacy_without_sources(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'reset_keep_saved_legacy.db')
            p0_core._init_db(db)
            uid = 'b:1111111111111111'
            with p0_core._connect(db) as conn:
                conn.execute("INSERT INTO seasons(id,name,active) VALUES(1,'S1',1)")
                conn.execute(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id,driver_uid) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (1, 'Alice', 'taxi', 'econom', 20, 5, 100, 60,
                     'completed', 1000, 1, uid))
                conn.executemany(
                    'INSERT INTO season_points(season_id,driver_key,driver_uid,pid,'
                    'name,points,legacy_carry) VALUES(?,?,?,?,?,?,?)',
                    (
                        (1, uid, uid, 1, 'Alice', 20, 0),
                        (1, 'legacy:name:bob', '', 2, 'Bob', 70, 0),
                    ))
                p0_history._reset_player_stats_db(conn, uid)
                rows = {row['driver_key']: row['points'] for row in conn.execute(
                    'SELECT driver_key,points FROM season_points WHERE season_id=1')}
            self.assertEqual({'legacy:name:bob': 70}, rows)
            board = self._flask(db).get(
                '/api/p0/leaderboard?season_id=1').get_json()['leaderboard']
            self.assertEqual({'Bob': 70},
                             {row['name']: row['points'] for row in board})

    def test_rebuild_and_read_do_not_resplit_separated_legacy_sources(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'legacy_no_resplit.db')
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                conn.executemany(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id,driver_uid) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (
                        (42, '42', 'taxi', 'econom', 40, 5, 100, 60,
                         'completed', 1000, 1, ''),
                        (99, '42', 'taxi', 'econom', 10, 4, 100, 60,
                         'completed', 2000, 1, ''),
                    ))
                p0_history._rebuild_season_points(conn, 1)
                rows = {row['driver_key']: row['points'] for row in conn.execute(
                    'SELECT driver_key,points FROM season_points WHERE season_id=1')}
            self.assertEqual({'legacy:pid:42': 40, 'legacy:name:42': 10}, rows)
            board = self._flask(db).get(
                '/api/p0/leaderboard?season_id=1').get_json()['leaderboard']
            self.assertEqual(2, len(board))
            self.assertEqual({42: 40, 99: 10},
                             {row['pid']: row['points'] for row in board})
            self.assertTrue(all(row['uid'] == '' for row in board))
            self.assertEqual(50, sum(row['points'] for row in board))

    def test_rebuild_does_not_double_mixed_placeholder_sources(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'legacy_placeholder_mixed.db')
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                conn.executemany(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id,driver_uid) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (
                        (42, '42', 'taxi', 'econom', 40, 5, 100, 60,
                         'completed', 1000, 1, ''),
                        (42, '', 'taxi', 'econom', 5, 4, 100, 60,
                         'completed', 2000, 1, ''),
                    ))
                conn.executemany(
                    'INSERT INTO season_points(season_id,driver_key,driver_uid,pid,'
                    'name,points,legacy_carry) VALUES(?,?,?,?,?,?,?)',
                    (
                        (1, 'legacy:name:42', '', 42, '42', 40, 0),
                        (1, 'legacy:pid:42', '', 42, '', 5, 0),
                    ))
                p0_history._rebuild_season_points(conn, 1)
                rows = {row['driver_key']: row['points'] for row in conn.execute(
                    'SELECT driver_key,points FROM season_points WHERE season_id=1')}
            self.assertEqual({'legacy:pid:42': 45}, rows)
            board = self._flask(db).get(
                '/api/p0/leaderboard?season_id=1').get_json()['leaderboard']
            self.assertEqual(45, sum(row['points'] for row in board))
            self.assertEqual({42: 45},
                             {row['pid']: row['points'] for row in board})

    def test_rebuild_does_not_double_legacy_placeholder_snapshot(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'legacy_placeholder_no_double.db')
            p0_core._init_db(db)
            uid = 'b:1111111111111111'
            with p0_core._connect(db) as conn:
                conn.execute("INSERT INTO seasons(id,name,active) VALUES(1,'S1',1)")
                conn.executemany(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id,driver_uid) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (
                        (1, 'Other', 'taxi', 'econom', 20, 5, 100, 60,
                         'completed', 1000, 1, uid),
                        (42, '42', 'taxi', 'econom', 40, 4, 100, 60,
                         'completed', 2000, 1, ''),
                    ))
                conn.executemany(
                    'INSERT INTO season_points(season_id,driver_key,driver_uid,pid,'
                    'name,points,legacy_carry) VALUES(?,?,?,?,?,?,?)',
                    (
                        (1, uid, uid, 1, 'Other', 20, 0),
                        (1, 'legacy:name:42', '', 42, '42', 40, 0),
                    ))
                p0_history._reset_player_stats_db(conn, uid)
                rows = {row['driver_key']: row['points'] for row in conn.execute(
                    'SELECT driver_key,points FROM season_points WHERE season_id=1')}
            self.assertEqual({'legacy:pid:42': 40}, rows)
            board = self._flask(db).get(
                '/api/p0/leaderboard?season_id=1').get_json()['leaderboard']
            self.assertEqual(40, sum(row['points'] for row in board))
            self.assertEqual({42: 40},
                             {row['pid']: row['points'] for row in board})

    def test_saved_legacy_name_row_survives_pid_source_rebuild(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'saved_legacy_name_vs_pid.db')
            p0_core._init_db(db)
            uid = 'b:1111111111111111'
            with p0_core._connect(db) as conn:
                conn.execute("INSERT INTO seasons(id,name,active) VALUES(1,'S1',1)")
                conn.execute(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id,driver_uid) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (1, 'Other', 'taxi', 'econom', 20, 5, 100, 60,
                     'completed', 1000, 1, uid))
                conn.execute(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id,driver_uid) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (42, '', 'taxi', 'econom', 40, 4, 100, 60,
                     'completed', 2000, 1, ''))
                conn.executemany(
                    'INSERT INTO season_points(season_id,driver_key,driver_uid,pid,'
                    'name,points,legacy_carry) VALUES(?,?,?,?,?,?,?)',
                    (
                        (1, uid, uid, 1, 'Other', 20, 0),
                        (1, 'legacy:name:42', '', 99, '42', 70, 0),
                        (1, 'legacy:pid:42', '', 42, '42', 40, 0),
                    ))
                p0_history._reset_player_stats_db(conn, uid)
                rows = {row['driver_key']: row['points'] for row in conn.execute(
                    'SELECT driver_key,points FROM season_points WHERE season_id=1')}
            self.assertEqual({
                'legacy:name:42': 70,
                'legacy:pid:42': 40,
            }, rows)
            board = self._flask(db).get(
                '/api/p0/leaderboard?season_id=1').get_json()['leaderboard']
            self.assertEqual(110, sum(row['points'] for row in board))
            self.assertTrue(all(row['uid'] == '' for row in board))

    def test_season_read_does_not_redistribute_legacy_carry(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'legacy_carry_no_split.db')
            p0_core._init_db(db)
            uid = 'b:1111111111111111'
            with p0_core._connect(db) as conn:
                conn.executemany(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id,driver_uid) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (
                        (42, '42', 'taxi', 'econom', 40, 5, 100, 60,
                         'completed', 1000, 1, ''),
                        (99, '42', 'taxi', 'econom', 10, 4, 100, 60,
                         'completed', 2000, 1, ''),
                    ))
                conn.executemany(
                    'INSERT INTO season_points(season_id,driver_key,driver_uid,pid,'
                    'name,points,legacy_carry) VALUES(?,?,?,?,?,?,?)',
                    (
                        (1, uid, uid, 7, '42', 80, 0),
                        (1, 'legacy:pid:42', '', 42, '42', 40, 0),
                        (1, 'legacy:name:42', '', 99, '42', 40, 40),
                    ))
            board = self._flask(db).get(
                '/api/p0/leaderboard?season_id=1').get_json()['leaderboard']
            self.assertEqual({uid: 120, '': 40},
                             {row['uid']: row['points'] for row in board})
            self.assertEqual(160, sum(row['points'] for row in board))

    def test_season_read_splits_legacy_placeholder_snapshot(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'legacy_snapshot_split.db')
            p0_core._init_db(db)
            uid = 'b:1111111111111111'
            with p0_core._connect(db) as conn:
                conn.executemany(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id,driver_uid) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (
                        (42, '42', 'taxi', 'econom', 40, 5, 100, 60,
                         'completed', 1000, 1, ''),
                        (99, '42', 'taxi', 'econom', 10, 4, 100, 60,
                         'completed', 2000, 1, ''),
                    ))
                conn.executemany(
                    'INSERT INTO season_points(season_id,driver_key,driver_uid,pid,'
                    'name,points,legacy_carry) VALUES(?,?,?,?,?,?,?)',
                    (
                        (1, 'legacy:name:42', '', 42, '42', 50, 0),
                        (1, uid, uid, 7, '42', 0, 0),
                    ))
            client = self._flask(db)
            board = client.get(
                '/api/p0/leaderboard?season_id=1').get_json()['leaderboard']
            by_uid = {row['uid']: row for row in board}
            self.assertEqual(2, len(board))
            self.assertEqual((7, '42', 10),
                             (by_uid[uid]['pid'], by_uid[uid]['name'],
                              by_uid[uid]['points']))
            legacy = by_uid['']
            self.assertEqual((42, '42', 40),
                             (legacy['pid'], legacy['name'], legacy['points']))
            self.assertEqual(50, sum(row['points'] for row in board))
            with p0_core._connect(db) as conn:
                conn.execute('DELETE FROM season_points WHERE driver_key=?', (uid,))
            board = client.get(
                '/api/p0/leaderboard?season_id=1').get_json()['leaderboard']
            self.assertEqual(2, len(board))
            self.assertTrue(all(row['uid'] == '' for row in board))
            self.assertEqual([10, 40], sorted(row['points'] for row in board))
            self.assertEqual({42: 40, 99: 10},
                             {row['pid']: row['points'] for row in board})
            self.assertEqual(50, sum(row['points'] for row in board))

    def test_season_read_uses_source_name_pid_pairs(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'season_source_pairs.db')
            p0_core._init_db(db)
            uid_x = 'b:1111111111111111'
            uid_y = 'b:2222222222222222'
            with p0_core._connect(db) as conn:
                conn.executemany(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id,driver_uid) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (
                        (42, '42', 'taxi', 'econom', 20, 5, 100, 60,
                         'completed', 1000, 1, uid_x),
                        (99, '', 'taxi', 'econom', 5, 4, 100, 60,
                         'completed', 2000, 1, uid_x),
                        (5, 'Alice', 'taxi', 'econom', 30, 5, 100, 60,
                         'completed', 1000, 1, uid_y),
                        (88, '42', 'taxi', 'econom', 10, 4, 100, 60,
                         'completed', 1500, 1, ''),
                        (6, 'Alice', 'taxi', 'econom', 15, 3, 100, 60,
                         'completed', 1200, 1, ''),
                    ))
                p0_history._rebuild_season_points(conn, 1)
                sp = {row['driver_key']: dict(row) for row in conn.execute(
                    'SELECT driver_key,pid,name,points FROM season_points '
                    'WHERE season_id=1')}
            self.assertEqual((99, '42', 25),
                             (sp[uid_x]['pid'], sp[uid_x]['name'],
                              sp[uid_x]['points']))
            self.assertEqual(45, sp[uid_y]['points'])
            self.assertEqual(10, sp['legacy:name:42']['points'])
            board = self._flask(db).get(
                '/api/p0/leaderboard?season_id=1').get_json()['leaderboard']
            by_uid = {row['uid']: row for row in board}
            self.assertEqual(3, len(board))
            self.assertEqual(25, by_uid[uid_x]['points'])
            self.assertEqual(45, by_uid[uid_y]['points'])
            self.assertEqual(10, by_uid['']['points'])

    def test_season_read_ignores_players_name_for_legacy_matching(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'season_players_name.db')
            p0_core._init_db(db)
            uid = 'b:1111111111111111'
            with p0_core._connect(db) as conn:
                conn.execute(
                    'INSERT INTO players(pid,name,first_seen,last_seen) '
                    "VALUES(42,'Alice',1,2)")
                conn.execute(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id,driver_uid) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (5, 'Alice', 'taxi', 'econom', 30, 5, 100, 60,
                     'completed', 1000, 1, uid))
                conn.executemany(
                    'INSERT INTO season_points(season_id,driver_key,driver_uid,pid,'
                    'name,points,legacy_carry) VALUES(?,?,?,?,?,?,?)',
                    (
                        (1, uid, uid, 5, 'Alice', 30, 0),
                        (1, 'legacy:pid:42', '', 42, '', 10, 10),
                    ))
            board = self._flask(db).get(
                '/api/p0/leaderboard?season_id=1').get_json()['leaderboard']
            by_uid = {row['uid']: row for row in board}
            self.assertEqual(2, len(board))
            self.assertEqual((5, 'Alice', 30),
                             (by_uid[uid]['pid'], by_uid[uid]['name'],
                              by_uid[uid]['points']))
            self.assertEqual(('', 42, 'Alice', 10),
                             (by_uid['']['uid'], by_uid['']['pid'],
                              by_uid['']['name'], by_uid['']['points']))

    def test_pid_placeholder_names_do_not_canonicalize(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'placeholder_names.db')
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                conn.executemany(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id,driver_uid) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (
                        (7, '42', 'taxi', 'econom', 100, 5, 100, 60,
                         'completed', 1000, 1, self.VALID_B),
                        (42, '42', 'taxi', 'econom', 40, 4, 100, 60,
                         'completed', 2000, 1, ''),
                        (9, '42', 'taxi', 'econom', 10, 3, 100, 60,
                         'completed', 3000, 1, ''),
                        (42, '42', 'taxi', 'econom', 200, 5, 100, 60,
                         'completed', 1000, 2, self.VALID_N),
                        (9, '42', 'taxi', 'econom', 30, 4, 100, 60,
                         'completed', 2000, 2, ''),
                    ))
            client = self._flask(db)
            season1 = client.get('/api/p0/missions?season_id=1').get_json()
            self.assertEqual(2, season1['summary']['drivers'])
            top1 = {row['uid']: row for row in season1['top_drivers']}
            self.assertEqual((2, 110),
                             (top1[self.VALID_B]['missions'],
                              top1[self.VALID_B]['score']))
            self.assertEqual((1, 40), (top1['']['missions'], top1['']['score']))
            season2 = client.get('/api/p0/missions?season_id=2').get_json()
            self.assertEqual(2, season2['summary']['drivers'])
            top2 = {row['uid']: row for row in season2['top_drivers']}
            self.assertEqual(200, top2[self.VALID_N]['score'])
            self.assertEqual(30, top2['']['score'])

            for season_id in (1, 2):
                with p0_core._connect(db) as conn:
                    p0_history._rebuild_season_points(conn, season_id)
            with p0_core._connect(db) as conn:
                sp1 = {row['driver_key']: row['points'] for row in conn.execute(
                    'SELECT driver_key,points FROM season_points WHERE season_id=1')}
                sp2 = {row['driver_key']: row['points'] for row in conn.execute(
                    'SELECT driver_key,points FROM season_points WHERE season_id=2')}
            self.assertEqual({self.VALID_B: 110, 'legacy:pid:42': 40}, sp1)
            self.assertEqual({self.VALID_N: 200, 'legacy:name:42': 30}, sp2)

            board1 = client.get(
                '/api/p0/leaderboard?season_id=1').get_json()['leaderboard']
            self.assertEqual({self.VALID_B: 110, '': 40},
                             {row['uid']: row['points'] for row in board1})
            board2 = client.get(
                '/api/p0/leaderboard?season_id=2').get_json()['leaderboard']
            self.assertEqual({self.VALID_N: 200, '': 30},
                             {row['uid']: row['points'] for row in board2})
            all_time = client.get('/api/p0/leaderboard').get_json()['leaderboard']
            self.assertEqual({self.VALID_B: 140, self.VALID_N: 200, '': 40},
                             {row['uid']: row['points'] for row in all_time})

    def test_race_start_uid_resolves_finish_amend_and_new_race(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'race_uid.db')
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                conn.execute("INSERT INTO seasons(id,name,active) VALUES(1,'S1',1)")
                p0_history._process_event(conn, {
                    'ts': 100, 'type': 'race_start', 'data': {
                        'race_id': 'r1', 'mode': 'race', 'format': 'sprint',
                        'participants': [
                            {'pid': 5, 'name': 'Alice', 'uid': self.VALID_B},
                            {'pid': 6, 'name': 'Bob', 'uid': self.VALID_N},
                        ]}})
                participants = {row['pid']: row['driver_uid'] for row in conn.execute(
                    'SELECT pid,driver_uid FROM race_participants WHERE race_id=?', ('r1',))}
                self.assertEqual({5: self.VALID_B, 6: self.VALID_N}, participants)
                p0_history._process_event(conn, {
                    'ts': 150, 'type': 'race_finish', 'data': {
                        'race_id': 'r1', 'pid': 5, 'name': 'Alice', 'place': 1,
                        'time': 50, 'score': 11}})
                p0_history._process_event(conn, {
                    'ts': 160, 'type': 'race_amend', 'data': {
                        'race_id': 'r1', 'results': [
                            {'pid': 6, 'name': 'Bob', 'place': 2, 'time': 51, 'score': 9}]}})
                p0_history._process_event(conn, {
                    'ts': 170, 'type': 'race_amend', 'data': {
                        'race_id': 'r1', 'results': [
                            {'pid': 5, 'name': 'Alice', 'place': 1, 'time': 50, 'score': 12}]}})
                results = {row['pid']: (row['score'], row['driver_uid'])
                           for row in conn.execute(
                               'SELECT pid,score,driver_uid FROM race_results WHERE race_id=?',
                               ('r1',))}
                self.assertEqual({5: (12, self.VALID_B), 6: (9, self.VALID_N)}, results)
                p0_history._process_event(conn, {
                    'ts': 300, 'type': 'race_start', 'data': {
                        'race_id': 'r2', 'mode': 'race', 'format': 'sprint',
                        'participants': [{'pid': 5, 'name': 'NewGuy'}]}})
                p0_history._process_event(conn, {
                    'ts': 350, 'type': 'race_finish', 'data': {
                        'race_id': 'r2', 'pid': 5, 'name': 'NewGuy', 'place': 1,
                        'time': 50, 'score': 5}})
                p0_history._process_event(conn, {
                    'ts': 400, 'type': 'race_start', 'data': {
                        'race_id': 'r3', 'mode': 'race', 'format': 'sprint',
                        'participants': [{'pid': 5, 'name': 'Third', 'uid': self.VALID_N}]}})
                p0_history._process_event(conn, {
                    'ts': 450, 'type': 'race_finish', 'data': {
                        'race_id': 'r3', 'pid': 5, 'name': 'Third', 'place': 1,
                        'time': 50, 'score': 7}})
                fresh = {row['race_id']: row['driver_uid'] for row in conn.execute(
                    'SELECT race_id,driver_uid FROM race_results WHERE pid=5')}
                self.assertEqual({'r1': self.VALID_B, 'r2': '', 'r3': self.VALID_N},
                                 fresh)

    @unittest.skipUnless(shutil.which('node'), 'node is required')
    def test_uid_links_and_card_render_escape_xss_in_node(self):
        source = read_asset('js/p0.js')
        source = source.replace(
            'window.P0 = {',
            'window.P0 = {\n    _playerLink: p0PlayerLink,\n'
            '    _uidCardRender: p0CardUidRender,', 1)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'p0.js').write_text(source, encoding='utf-8')
            (root / 'run.js').write_text("""
const fs = require('fs')
const assert = require('assert')
const elements = {}
function el(id) {
  if (!elements[id]) elements[id] = { innerHTML: '', textContent: '' }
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
const evil = '"><img src=x onerror=alert(1)>'
const link = P0._playerLink(evil, 7, '', 'b:0123456789abcdef')
assert.ok(link.includes('data-uid="b:0123456789abcdef"'), link)
assert.ok(link.includes('data-pid="7"'), link)
assert.ok(!link.includes('<img'), link)
assert.ok(link.includes('&lt;img'), link)
const oldLink = P0._playerLink('Bob', 5)
assert.ok(oldLink.includes('data-pid="5"'), oldLink)
assert.ok(!oldLink.includes('data-uid'), oldLink)
const evilUid = '"><img src=x onerror=alert(2)>'
P0._uidCardRender({ uid: evilUid, name: evil }, {
  uid: evilUid,
  player: { name: evil, pid: 7, last_seen: 1700000000, missions: 1,
    score: 10, avg_stars: 5, failures: 0 },
  missions: [{ ts: 1700000000, pid: 7, name: evil, format: 'taxi',
    tariff: 'econom', score: 10, stars: 5, distance: 100, time: 60,
    reason: 'completed',
    penalties: 'foo:<img src=x onerror=alert(3)>;damage:5' }]
})
const body = el('p0-profile-body').innerHTML
assert.ok(!body.includes('<img'), body)
assert.ok(!body.includes('<script'), body)
assert.ok(body.includes('&lt;img'), body)
assert.ok(body.includes('data-card-action="reset-stats"'), body)
assert.ok(body.includes('disabled'), body)
assert.ok(!body.toLowerCase().includes('beammp'), body)
assert.ok(!body.toLowerCase().includes('/api/moderation'), body)
assert.ok(body.includes('p0-card-uid'), body)
assert.ok(body.includes('Урон: 5'), body)
assert.strictEqual(el('p0-profile-title').textContent, 'Карточка водителя по UID')
""", encoding='utf-8')
            result = subprocess.run(
                ['node', str(root / 'run.js'), str(root / 'p0.js')],
                capture_output=True, encoding='utf-8', timeout=15)
            self.assertEqual(0, result.returncode, result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'node is required')
    def test_uid_card_errors_are_retryable_and_race_only_renders_in_node(self):
        source = read_asset('js/p0.js')
        source = source.replace(
            'window.P0 = {',
            'window.P0 = {\n'
            '    _playerLink: p0PlayerLink,\n'
            '    _uidProfile: p0CardUidProfile,\n'
            '    _uidErrorRender: p0CardUidErrorRender,\n'
            '    _uidRender: p0CardUidRender,', 1)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'p0.js').write_text(source, encoding='utf-8')
            (root / 'run.js').write_text("""
const fs = require('fs')
const assert = require('assert')
const elements = {}
function el(id) {
  if (!elements[id]) elements[id] = { innerHTML: '', textContent: '' }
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
const uid = 'b:0123456789abcdef'
let calls = 0
let mode = 'error'
window.api = function (path) {
  assert.strictEqual(path, '/api/p0/players/uid/' + encodeURIComponent(uid), path)
  calls += 1
  if (mode === 'error') {
    const e = new Error('boom'); e.status = 500; e.data = { error: 'boom' }
    return Promise.reject(e)
  }
  if (mode === 'disabled') {
    const e = new Error('History module is disabled')
    e.status = 409; e.data = { code: 'module_disabled' }
    return Promise.reject(e)
  }
  return Promise.resolve({
    success: true, uid: uid,
    player: { name: 'Racer', pid: 7, last_seen: 1700000000, missions: 0,
      score: 0, avg_stars: 0, failures: 0, races: 3, race_score: 90 },
    missions: []
  })
}
;(async function () {
  await P0._uidProfile(uid).then(function () { assert.fail('expected reject') },
    function (e) { assert.strictEqual(e.status, 500) })
  assert.strictEqual(calls, 1)
  mode = 'disabled'
  await P0._uidProfile(uid).then(function () { assert.fail('expected reject') },
    function (e) { assert.strictEqual(e.status, 409) })
  assert.strictEqual(calls, 2)
  P0._uidErrorRender({ uid: uid, name: 'Racer' },
    { status: 409, data: { code: 'module_disabled' }, message: 'History module is disabled' })
  let body = el('p0-profile-body').innerHTML
  assert.ok(body.includes('role="status"'), body)
  assert.ok(body.includes('data-card-action="uid-retry"'), body)
  assert.ok(body.includes('История водителей недоступна'), body)
  assert.ok(!body.includes('Водитель не найден'), body)
  P0._uidErrorRender({ uid: uid, name: 'Рейсер' }, new Error('offline'))
  body = el('p0-profile-body').innerHTML
  assert.ok(body.includes('role="alert"'), body)
  assert.ok(body.includes('Нет связи с сервером'), body)
  assert.ok(body.includes('data-card-action="uid-retry"'), body)
  assert.ok(!body.toLowerCase().includes('beammp'), body)
  mode = 'ok'
  const profile = await P0._uidProfile(uid)
  assert.strictEqual(profile.player.races, 3)
  assert.strictEqual(calls, 3)
  const cached = await P0._uidProfile(uid)
  assert.strictEqual(cached.player.race_score, 90)
  assert.strictEqual(calls, 3)
  P0._uidRender({ uid: uid, name: 'Racer' }, profile)
  body = el('p0-profile-body').innerHTML
  assert.ok(body.includes('Миссий пока нет'), body)
  assert.ok(body.includes('Заездов'), body)
  assert.ok(body.includes('Очки гонок'), body)
  assert.ok(body.includes('90'), body)
  assert.ok(body.includes('data-card-action="reset-stats"'), body)
  const uid2 = 'n:fedcba9876543210'
  let calls2 = 0
  window.api = function (path) {
    assert.ok(path.endsWith(encodeURIComponent(uid2)), path)
    calls2 += 1
    const e = new Error('Driver not found')
    e.status = 404; e.data = { error: 'Driver not found' }
    return Promise.reject(e)
  }
  assert.strictEqual(await P0._uidProfile(uid2), null)
  assert.strictEqual(await P0._uidProfile(uid2), null)
  assert.strictEqual(calls2, 1)
  const uid3 = 'b:bbbbbbbbbbbbbbbb'
  let calls3 = 0
  window.api = function () { calls3 += 1; return Promise.resolve({}) }
  P0._state.historyModuleEnabled = false
  await P0._uidProfile(uid3).then(function () { assert.fail('expected reject') },
    function (e) { assert.strictEqual(e.status, 409) })
  assert.strictEqual(calls3, 0)
  const disabledLink = P0._playerLink('Racer', 7, '', 'b:0123456789abcdef')
  assert.strictEqual(disabledLink, 'Racer')
  assert.ok(!disabledLink.includes('data-p0-action'), disabledLink)
})().catch(function (err) {
  console.error(err)
  process.exit(1)
})
""", encoding='utf-8')
            result = subprocess.run(
                ['node', str(root / 'run.js'), str(root / 'p0.js')],
                capture_output=True, encoding='utf-8', timeout=15)
            self.assertEqual(0, result.returncode, result.stderr)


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
        work_title = nav.index('>Работа</div>')
        stats_title = nav.index('>Статистика</div>')
        self.assertLess(work_title, nav.index('id="nav-tab-missions"'))
        self.assertLess(nav.index('id="nav-tab-mission-settings"'), stats_title)
        self.assertLess(stats_title, nav.index('id="nav-tab-history"'))
        self.assertLess(nav.index('id="nav-tab-history"'),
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
        self.assertIn('data-i18n="Grace-период подачи, сек"', self.settings_pane)
        self.assertNotIn('Дополнительное время на подачу (grace), сек', self.html)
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
        self.assertIn("var uid = String(p0Pick(mission, ['uid', 'driver_uid'], ''));", block)
        self.assertIn("? p0PlayerLink(name, pid, '', uid)", block)
        self.assertIn(": (pid !== '' ? p0PlayerLink(name, pid) : p0Esc(name));", block)
        self.assertIn("var uid = String(p0Pick(driver, ['uid', 'driver_uid'], ''));", block)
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
  if (path === '/api/p0/missions/bus-routes') {
    return Promise.resolve({ success: true, routes: [] })
  }
  if (path === '/api/p0/missions/presets') {
    return Promise.resolve({ success: true, presets: [] })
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
  assert.deepStrictEqual(calls, ['/api/p0/missions?limit=50', '/api/p0/missions/bus-routes'])
  assert.strictEqual(P0._state.busy.missions, undefined)
  assert.strictEqual(P0._state.busy['bus-routes'], undefined)
  await P0.onShowMissionSettings()
  assert.deepStrictEqual(calls, [
    '/api/p0/missions?limit=50',
    '/api/p0/missions/bus-routes',
    '/api/p0/missions/presets',
    '/api/p0/missions/config'
  ])
  assert.strictEqual(P0._state.busy['missions-config'], undefined)
  assert.strictEqual(P0._state.busy['mission-presets'], undefined)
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

    @unittest.skipUnless(shutil.which('node'), 'node is required')
    def test_missions_penalties_text_hides_zero_damage_in_node(self):
        source = self.p0.replace(
            'window.P0 = {',
            'window.P0 = {\n    _missionPenaltiesText: p0MissionPenaltiesText,', 1)
        self.assertIn('_missionPenaltiesText: p0MissionPenaltiesText', source)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'p0.js').write_text(source, encoding='utf-8')
            (root / 'run.js').write_text("""
const fs = require('fs')
const path = require('path')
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
const dictionaries = {}
for (const code of ['ru', 'en']) {
  dictionaries[code] = JSON.parse(fs.readFileSync(path.join(process.argv[3], code + '.json'), 'utf8'))
}
let lang = 'ru'
window = {}
window.ki18n = {
  t: function (text) {
    if (lang === 'ru') return text
    const current = dictionaries[lang] || {}
    if (Object.prototype.hasOwnProperty.call(current, text)) return current[text]
    if (Object.prototype.hasOwnProperty.call(dictionaries.en, text)) return dictionaries.en[text]
    return text
  }
}
global.window = window
eval(fs.readFileSync(process.argv[2], 'utf8'))
const fmt = window.P0._missionPenaltiesText
assert.strictEqual(fmt('damage:0;damage:5;harsh:0.5'), 'Урон: 5; Резкое вождение: 0.5')
assert.strictEqual(fmt('damage:0;damage:0.00'), '—')
assert.strictEqual(fmt('damage:0.5'), '—')
assert.strictEqual(fmt('damage:0.0;damage:0.00;damage:-1;damage:0.5'), '—')
assert.strictEqual(fmt('damage:0.02'), '—')
assert.strictEqual(fmt('damage:0.99'), '—')
assert.strictEqual(fmt('damage:0.5;harsh:0.5'), 'Резкое вождение: 0.5')
assert.strictEqual(fmt('damage:0.5;damage:0.5'), 'Урон: 1')
assert.strictEqual(fmt('damage:0.995'), '—')
assert.strictEqual(fmt('damage:0.5;damage:0.496'), '—')
assert.strictEqual(fmt('damage:0.9999999995'), 'Урон: 1')
assert.strictEqual(fmt('damage:0.995;harsh'), 'Резкое вождение')
assert.strictEqual(fmt('damage:1.2;damage:0.5'), 'Урон: 1.7')
assert.strictEqual(fmt('damage:1;damage:0.5'), 'Урон: 1.5')
assert.strictEqual(fmt('damage:0;harsh'), 'Резкое вождение')
assert.strictEqual(fmt('damage:0;damage:;damage:bad'), 'Урон; Урон: bad')
assert.strictEqual(fmt('damage:0;late_pickup:15%'), 'Опоздание к подаче: 15%')
assert.strictEqual(fmt('damage:0;'), '—')
assert.strictEqual(fmt(''), '—')
assert.strictEqual(fmt('damage:2;damage:0.5;harsh;harsh;harsh'), 'Урон: 2.5; Резкое вождение: 3')
assert.strictEqual(fmt('harsh;damage:5;harsh;damage:1'), 'Резкое вождение: 2; Урон: 6')
assert.strictEqual(fmt('damage:3.19;harsh:2'), 'Урон: 3.19; Резкое вождение: 2')
assert.strictEqual(fmt('damage:2.19;damage:0.5'), 'Урон: 2.69')
assert.strictEqual(fmt('damage:0.1;damage:0.2'), '—')
assert.strictEqual(fmt('damage:5;damage:2'), 'Урон: 7')
assert.strictEqual(fmt('damage:2.675'), 'Урон: 2.68')
assert.strictEqual(fmt('damage:0.004'), '—')
assert.strictEqual(fmt('damage:0'), '—')
assert.strictEqual(fmt('damage:0.004;damage:0.004'), '—')
assert.strictEqual(fmt('harsh:2.0;harsh'), 'Резкое вождение: 3')
assert.strictEqual(fmt('harsh'), 'Резкое вождение')
assert.strictEqual(fmt('damage:0;harsh;harsh'), 'Резкое вождение: 2')
assert.strictEqual(fmt('harsh:0.5;harsh'), 'Резкое вождение: 0.5; Резкое вождение')
lang = 'en'
assert.strictEqual(fmt('damage:0;damage:5;harsh:0.5'), 'Damage: 5; Harsh driving: 0.5')
assert.strictEqual(fmt('damage:0;damage:0.00'), '—')
assert.strictEqual(fmt('damage:2;damage:0.5;harsh;harsh;harsh'), 'Damage: 2.5; Harsh driving: 3')
assert.strictEqual(fmt('harsh;damage:5;harsh;damage:1'), 'Harsh driving: 2; Damage: 6')
assert.strictEqual(fmt('damage:3.19;harsh:2'), 'Damage: 3.19; Harsh driving: 2')
assert.strictEqual(fmt('damage:2.675'), 'Damage: 2.68')
assert.strictEqual(fmt('harsh'), 'Harsh driving')
assert.strictEqual(fmt('damage:0;harsh;harsh'), 'Harsh driving: 2')
assert.strictEqual(fmt('harsh:0.5;harsh'), 'Harsh driving: 0.5; Harsh driving')
assert.strictEqual(fmt('damage:0.5'), '—')
assert.strictEqual(fmt('damage:0.02'), '—')
assert.strictEqual(fmt('damage:0.5;harsh:0.5'), 'Harsh driving: 0.5')
assert.strictEqual(fmt('damage:0.5;damage:0.5'), 'Damage: 1')
assert.strictEqual(fmt('damage:0.995'), '—')
assert.strictEqual(fmt('damage:0.5;damage:0.496'), '—')
assert.strictEqual(fmt('damage:0.9999999995'), 'Damage: 1')
assert.strictEqual(fmt('damage:0.995;harsh'), 'Harsh driving')
assert.strictEqual(fmt('damage:1.2;damage:0.5'), 'Damage: 1.7')
assert.strictEqual(fmt('damage:1;damage:0.5'), 'Damage: 1.5')
""", encoding='utf-8')
            result = subprocess.run(
                ['node', str(root / 'run.js'), str(root / 'p0.js'), str(I18N_DIR)],
                capture_output=True, encoding='utf-8', timeout=15)
            self.assertEqual(0, result.returncode, result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'node is required')
    def test_bus_mission_labels_and_penalties_in_node(self):
        source = self.p0.replace(
            'window.P0 = {',
            'window.P0 = {\n'
            '    _missionFormatLabel: p0MissionFormatLabel,\n'
            '    _missionTariffLabel: p0MissionTariffLabel,\n'
            '    _missionReasonLabel: p0MissionReasonLabel,\n'
            '    _missionPenaltiesText: p0MissionPenaltiesText,', 1)
        for marker in (
            '_missionFormatLabel: p0MissionFormatLabel',
            '_missionTariffLabel: p0MissionTariffLabel',
            '_missionReasonLabel: p0MissionReasonLabel',
            '_missionPenaltiesText: p0MissionPenaltiesText',
        ):
            self.assertIn(marker, source)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'p0.js').write_text(source, encoding='utf-8')
            (root / 'run.js').write_text("""
const fs = require('fs')
const path = require('path')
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
const dictionaries = {}
for (const code of ['ru', 'en']) {
  dictionaries[code] = JSON.parse(fs.readFileSync(path.join(process.argv[3], code + '.json'), 'utf8'))
}
let lang = 'ru'
window = {}
window.ki18n = {
  t: function (text) {
    if (lang === 'ru') return text
    const current = dictionaries[lang] || {}
    if (Object.prototype.hasOwnProperty.call(current, text)) return current[text]
    if (Object.prototype.hasOwnProperty.call(dictionaries.en, text)) return dictionaries.en[text]
    return text
  }
}
global.window = window
eval(fs.readFileSync(process.argv[2], 'utf8'))
const P0 = window.P0
const fmt = P0._missionFormatLabel
const tariff = P0._missionTariffLabel
const reason = P0._missionReasonLabel
const pen = P0._missionPenaltiesText
assert.strictEqual(fmt('bus'), 'Автобус')
assert.strictEqual(fmt('taxi'), 'Такси')
assert.strictEqual(fmt('delivery'), 'Доставка')
assert.strictEqual(fmt('unknown'), 'Нет данных')
assert.strictEqual(tariff('bus'), 'Автобус')
assert.strictEqual(tariff('cargo'), 'Груз')
assert.strictEqual(tariff('unknown'), 'Нет данных')
assert.strictEqual(reason('bus_disabled'), 'Автобус повреждён')
assert.strictEqual(reason('route_failed'), 'Маршрут недоступен')
assert.strictEqual(reason('completed'), 'Завершена')
assert.strictEqual(reason('unknown'), 'Нет данных')
assert.strictEqual(pen('missed_stop:2'), 'Пропущено остановок: 2')
assert.strictEqual(pen('missed_stop'), 'Пропущена остановка')
assert.strictEqual(pen('damage:0;missed_stop:3;harsh:0.5'),
  'Пропущено остановок: 3; Резкое вождение: 0.5')
assert.strictEqual(pen('damage:5;missed_stop;harsh'),
  'Урон: 5; Пропущена остановка; Резкое вождение')
assert.strictEqual(pen('damage:0.5;missed_stop:1'), 'Пропущено остановок: 1')
assert.strictEqual(pen('missed_stop;damage:0;harsh;harsh'),
  'Пропущена остановка; Резкое вождение: 2')
lang = 'en'
assert.strictEqual(fmt('bus'), 'Bus')
assert.strictEqual(tariff('bus'), 'Bus')
assert.strictEqual(reason('bus_disabled'), 'Bus damaged')
assert.strictEqual(reason('route_failed'), 'Route unavailable')
assert.strictEqual(pen('missed_stop:2'), 'Missed stops: 2')
assert.strictEqual(pen('missed_stop'), 'Missed stop')
assert.strictEqual(pen('damage:0;missed_stop:4;harsh:0.5'),
  'Missed stops: 4; Harsh driving: 0.5')
assert.strictEqual(pen('damage:5;missed_stop;harsh'),
  'Damage: 5; Missed stop; Harsh driving')
""", encoding='utf-8')
            result = subprocess.run(
                ['node', str(root / 'run.js'), str(root / 'p0.js'), str(I18N_DIR)],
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
    if (sel === '.p0-missions-mod-open') return [modSel]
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
  if (path === '/api/p0/missions/presets') {
    return Promise.resolve({ success: true, presets: [] })
  }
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
  assert.deepStrictEqual(calls.map(function (c) { return c.path }), [
    '/api/p0/missions/presets', '/api/p0/missions/config'
  ])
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
  assert.strictEqual(calls.length, 2, 'class validation does not POST')
  assert.strictEqual(taxiBox.getAttribute('aria-invalid'), 'true')
  assert.strictEqual(taxiBox.getAttribute('aria-describedby'), 'p0-missions-config-note')
  assert.strictEqual(focusedChip, true)
  taxiSel = [taxiItem]

  // Timeout validation links the exact input, then typing clears the link.
  const offer = el('p0-missions-offer-timeout')
  offer.value = '10.5'
  await P0._saveMissionsConfig(el('p0-missions-config-save'))
  assert.strictEqual(calls.length, 2, 'timeout validation does not POST')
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
  const configGets = function () {
    return calls.filter(function (c) {
      return c.path === '/api/p0/missions/config' && !(c.options && c.options.method === 'POST')
    }).length
  }
  const configGetsBefore = configGets()
  await P0.onShowMissionSettings()
  assert.strictEqual(calls.length, before + 1, 'only presets reload on reopen')
  assert.strictEqual(calls[before].path, '/api/p0/missions/presets')
  assert.strictEqual(configGets(), configGetsBefore, 'dirty config is not reloaded')
  assert.strictEqual(grace.value, '55', 'draft survives reopen')
  assert.strictEqual(state.missionsConfigDirty, true)
  assert.ok(el('p0-missions-config-note').textContent.includes('Есть несохранённые изменения'))

  // A successful save clears dirty and renders the server response.
  failPost = false
  const postsBefore = calls.filter(function (c) {
    return c.path === '/api/p0/missions/config' && c.options && c.options.method === 'POST'
  }).length
  await P0._saveMissionsConfig(btn)
  assert.strictEqual(calls.filter(function (c) {
    return c.path === '/api/p0/missions/config' && c.options && c.options.method === 'POST'
  }).length, postsBefore + 1)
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

    def test_mod_class_cards_modal_and_field_alignment_markup(self):
        modal_start = self.html.index('id="p0MissionsModModal"')
        modal = self.html[modal_start:self.html.index('<!-- P0: CONFIRMATION MODAL')]
        self.assertIn('role="dialog" aria-modal="true" aria-labelledby="p0-missions-mod-title"', modal)
        self.assertIn('aria-describedby="p0-missions-mod-hint"', modal)
        for element_id in (
            'p0-missions-mod-title', 'p0-missions-mod-close', 'p0-missions-mod-preview',
            'p0-missions-mod-name', 'p0-missions-mod-zip', 'p0-missions-mod-detected',
            'p0-missions-mod-select', 'p0-missions-mod-hint', 'p0-missions-mod-reset',
            'p0-missions-mod-cancel', 'p0-missions-mod-apply',
        ):
            with self.subTest(modal_id=element_id):
                self.assertIn('id="%s"' % element_id, modal)
        for text in (
            'Настройка класса машины', 'Класс для работы', 'Определённый класс',
            'Переопределение класса действует только на соло-миссии. «Применить» меняет только черновик — чтобы записать настройки, нажмите общую кнопку «Сохранить».',
            'Сбросить', 'Отмена', 'Применить',
        ):
            with self.subTest(modal_i18n=text):
                self.assertIn('data-i18n="%s"' % text, modal)
        self.assertIn('data-i18n-aria="Закрыть окно настройки класса"', modal)
        self.assertIn('role="list" aria-label="Классы модовых машин"', self.settings_pane)

        render_start = self.p0.index('function p0MissionsCardHtml(')
        render_block = self.p0[render_start:self.p0.index('function p0MissionsSetOverride(', render_start)]
        for marker in (
            "'/api/mods/preview?file=' + encodeURIComponent(zip) + '&variant=thumb'",
            "'/static/img/placeholder-mod.svg'",
            'class="p0-missions-mod-card"',
            'role="listitem"',
            'width="56" height="32"',
            'data-p0-mission-mod-open="',
            "p0T('Настроить класс для работы') + ': ' + name",
            "p0T('Настройка')",
            "p0T('{value} конф.')",
            "p0T('Авто: {value}')",
            "p0T('Вручную: {value}')",
            'p0Esc(previewSrc)',
            'p0Esc(model)',
            'p0Esc(name)',
            "p0Esc(zip || '—')",
        ):
            with self.subTest(card_marker=marker):
                self.assertIn(marker, render_block)
        self.assertIn('onerror=', render_block)

        modal_js_start = self.p0.index('function p0MissionsSetOverride(')
        modal_js = self.p0[modal_js_start:self.p0.index('function p0LoadMissionsConfig(', modal_js_start)]
        for marker in (
            "p0T('Авто (определённый класс)') + ': ' + detected",
            'p0SetModalOpen(modal, true)',
            'p0InertBackground(modal)',
            'p0RestoreBackground()',
            'state.missionsModOverrides[key] = value ? String(value) : \'\'',
            'p0RefreshMissionsModCards()',
        ):
            with self.subTest(modal_js_marker=marker):
                self.assertIn(marker, modal_js)
        self.assertIn("var opener = target.closest('[data-p0-mission-mod-open]');", self.p0)
        self.assertIn("if (missionsModEl && p0ModalIsOpen(missionsModEl)) {", self.p0)
        self.assertIn("if (event.target === missionsModModalEl) p0CloseMissionsModModal();", self.p0)
        self.assertIn("event.key !== 'Tab'", self.p0)
        self.assertIn("var overrides = {};", self.p0)
        self.assertIn("else delete overrides[key];", self.p0)

        fields_css = self.css[self.css.index('.p0-missions-fields {'):]
        fields_css = fields_css[:fields_css.index('}')]
        self.assertIn('align-items: end;', fields_css)
        field_css = self.css[self.css.index('.p0-missions-fields .p0-field {'):]
        field_css = field_css[:field_css.index('}')]
        self.assertIn('justify-content: flex-end;', field_css)
        list_css = self.css[self.css.index('.p0-missions-mod-list {'):]
        list_css = list_css[:list_css.index('}')]
        self.assertIn('minmax(min(100%, 260px), 1fr)', list_css)
        self.assertIn('max-height: 400px;', list_css)
        self.assertIn('overflow-y: auto;', list_css)
        card_css = self.css[self.css.index('.p0-missions-mod-card {'):]
        card_css = card_css[:card_css.index('}')]
        self.assertIn('border: 1px solid var(--card-border);', card_css)
        self.assertIn('background: var(--tint);', card_css)
        self.assertRegex(self.css, r'\.p0-missions-mod-open \{[^}]*min-height: 44px;')

    @unittest.skipUnless(shutil.which('node'), 'node is required')
    def test_missions_mod_cards_modal_and_override_draft_in_node(self):
        source = self.p0.replace(
            'window.P0 = {',
            'window.P0 = {\n'
            '    _renderMissionsConfig: p0RenderMissionsConfig,\n'
            '    _openMod: p0OpenMissionsModModal,\n'
            '    _closeMod: p0CloseMissionsModModal,\n'
            '    _applyMod: p0ApplyMissionsModModal,\n'
            '    _saveMissionsConfig: p0SaveMissionsConfig,\n', 1)
        self.assertIn('_openMod: p0OpenMissionsModModal', source)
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
      disabled: false, hidden: false, readOnly: false, min: '', max: '', step: '',
      className: '', attrs: {}, dataset: {}, parentElement: null, focused: false,
      classList: {
        _set: {},
        add: function (c) { this._set[c] = true },
        remove: function (c) { delete this._set[c] },
        contains: function (c) { return !!this._set[c] },
        toggle: function (c, on) { if (on) this._set[c] = true; else delete this._set[c] }
      },
      setAttribute: function (k, v) { this.attrs[k] = String(v) },
      removeAttribute: function (k) { delete this.attrs[k] },
      getAttribute: function (k) {
        return this.attrs[k] === undefined ? null : this.attrs[k]
      },
      addEventListener: function () {},
      querySelectorAll: function () { return [] },
      checkValidity: function () { return true },
      focus: function () { this.focused = true },
      contains: function () { return false }
    }
  }
  return elements[id]
}
global.document = {
  readyState: 'loading',
  documentElement: { lang: 'ru' },
  body: {},
  activeElement: null,
  addEventListener: function () {},
  getElementById: el,
  contains: function (node) { return !!(node && node._connected) },
  querySelector: function () { return null },
  querySelectorAll: function (sel) {
    if (sel.indexOf('data-group="taxi"') !== -1) {
      return [{ getAttribute: function () { return 'passenger' } }]
    }
    if (sel.indexOf('data-group="delivery"') !== -1) {
      return [{ getAttribute: function () { return 'pickup_van' } }]
    }
    return []
  }
}
function p0ModalIsOpen(node) {
  return !!(node && node.classList && node.classList.contains('is-open'))
}
function p0SetModalOpen(node, open) {
  if (!node || !node.classList) return
  if (open) node.classList.add('is-open')
  else node.classList.remove('is-open')
}
global.p0ModalIsOpen = p0ModalIsOpen
global.p0SetModalOpen = p0SetModalOpen
global.window = { p0ModalIsOpen: p0ModalIsOpen, p0SetModalOpen: p0SetModalOpen }
const calls = []
let serverConfig = null
window.api = function (path, options) {
  if (path !== '/api/p0/missions/config') return Promise.reject(new Error('unexpected ' + path))
  if (options && options.method === 'POST') {
    const body = JSON.parse(options.body)
    calls.push({ path: path, body: body })
    serverConfig = {
      taxi_classes: ['passenger'], delivery_classes: ['pickup_van'],
      offer_timeout: 90, active_timeout: 1200, tariff_scale: 1,
      taxi_damage_limit: 50, harsh_cooldown: 2, loading_timeout: 45,
      trip_extra_time: 0, rating_window: 100, pickup_grace: 30,
      pickup_late_fee: 15, waiting_free_seconds: 10, waiting_pay_per_sec: 2,
      rating_bonus_max: 10, cargo_weight_bonus_max: 10, events_enabled: 0,
      no_show_chance: 10, address_change_chance: 15, multi_stop_enabled: 0,
      multi_stop_chance: 25, chaining_enabled: 0,
      class_overrides: body.class_overrides
    }
    return Promise.resolve({
      config: serverConfig,
      classes: state.missionsClasses,
      mod_vehicles: state.missionsModVehicles.map(function (mv) {
        const next = Object.assign({}, mv)
        const cls = body.class_overrides[String(mv.model).toLowerCase()] || ''
        next.override = cls
        next.effective_class = cls || mv.detected_class
        next.effective_label = cls === 'truck' ? 'Грузовики' : mv.detected_label
        return next
      }),
      limits: state.missionsConfigLimits
    })
  }
  return Promise.resolve({
    config: serverConfig, classes: state.missionsClasses,
    mod_vehicles: state.missionsModVehicles, limits: state.missionsConfigLimits
  })
}
eval(fs.readFileSync(process.argv[2], 'utf8'))
const P0 = window.P0
const state = P0._state
async function run() {
  state.roleKnown = true
  state.role = 'admin'
  state.busy = {}
  state.missionsClasses = [
    { id: 'passenger', label: 'Легковые' },
    { id: 'pickup_van', label: 'Пикапы/фургоны' },
    { id: 'truck', label: 'Грузовики' },
    { id: 'bus', label: 'Автобусы' },
    { id: 'offroad', label: 'Внедорожники' },
    { id: 'other', label: 'Прочее' }
  ]
  const evilName = '"><img src=x onerror=alert(1)>Van'
  const evilZip = 'x"><img src=x onerror=alert(2)>.zip'
  state.missionsModVehicles = [
    { id: evilZip + '::Mod<Van>', model: 'Mod<Van>', name: evilName, zip: evilZip,
      detected_class: 'other', detected_label: 'Прочее', override: '',
      effective_class: 'other', effective_label: 'Прочее',
      config_count: 2, class_label: 'Прочее', is_heavy: false,
      power_hp: 220, power_min_hp: 180, power_max_hp: 220,
      power_source: 'info_config' },
    { id: 'bus.zip::CityBus', model: 'CityBus', name: 'City Bus', zip: 'bus.zip',
      detected_class: 'bus', detected_label: 'Автобусы', override: '',
      effective_class: 'bus', effective_label: 'Автобусы',
      config_count: 4, class_label: 'Автобусы', is_heavy: true,
      power_hp: null, power_min_hp: null, power_max_hp: null, power_source: '' }
  ]
  state.missionsConfigLimits = {}
  serverConfig = {
    taxi_classes: ['passenger'], delivery_classes: ['pickup_van'],
    offer_timeout: 90, active_timeout: 1200, tariff_scale: 1,
    taxi_damage_limit: 50, harsh_cooldown: 2, loading_timeout: 45,
    trip_extra_time: 0, rating_window: 100, pickup_grace: 30,
    pickup_late_fee: 15, waiting_free_seconds: 10, waiting_pay_per_sec: 2,
    rating_bonus_max: 10, cargo_weight_bonus_max: 10, events_enabled: 0,
    no_show_chance: 10, address_change_chance: 15, multi_stop_enabled: 0,
    multi_stop_chance: 25, chaining_enabled: 0,
    class_overrides: { HiddenVan: 'pickup_van' }
  }
  state.missionsConfig = serverConfig
  state.missionsConfigDirty = false
  P0._renderMissionsConfig()
  let cards = el('p0-missions-mod-classes').innerHTML
  assert.ok(cards.includes('p0-missions-mod-card'), cards)
  assert.ok(cards.includes('/api/mods/preview?file=' + encodeURIComponent(evilZip)), cards)
  assert.ok(cards.includes('variant=thumb'), cards)
  assert.ok(cards.includes('placeholder-mod.svg'), cards)
  assert.ok(!cards.includes('<img src=x'), cards)
  assert.ok(cards.includes('&lt;img src=x onerror=alert(1)&gt;'), cards)
  assert.ok(cards.includes('data-p0-mission-mod-open="x&quot;&gt;&lt;img src=x onerror=alert(2)&gt;.zip::Mod&lt;Van&gt;"'), cards)
  assert.ok(!cards.includes('data-p0-mission-mod-open="Mod&lt;Van&gt;"'), cards)
  assert.ok(cards.includes('aria-label="Настроить класс для работы: &quot;&gt;&lt;img'), cards)
  assert.ok(cards.includes('2 конф.'), cards)
  assert.ok(cards.includes('180–220 л.с.'), cards)
  assert.ok(cards.includes('Авто: Прочее'), cards)
  assert.ok(cards.includes('Авто: Автобусы'), cards)
  assert.ok(cards.includes('title="City Bus"'), cards)

  // Viewer, unknown role and busy states disable the opener and block the modal.
  state.role = 'viewer'
  P0._renderMissionsConfig()
  cards = el('p0-missions-mod-classes').innerHTML
  assert.ok(cards.includes('data-p0-mission-mod-open="bus.zip::CityBus"'), cards)
  assert.ok(cards.includes('title="Настроить класс для работы" disabled>'), cards)
  assert.ok(el('p0-missions-mod-select').disabled, 'viewer modal select disabled')
  P0._openMod('CityBus')
  assert.strictEqual(p0ModalIsOpen(el('p0MissionsModModal')), false, 'viewer cannot open modal')

  state.role = 'admin'
  state.roleKnown = false
  P0._renderMissionsConfig()
  assert.ok(el('p0-missions-mod-classes').innerHTML.includes('disabled>'), 'unknown role disabled')
  P0._openMod('CityBus')
  assert.strictEqual(p0ModalIsOpen(el('p0MissionsModModal')), false, 'unknown role blocked')
  state.roleKnown = true

  state.busy = { 'missions-config': true }
  P0._renderMissionsConfig()
  assert.ok(el('p0-missions-mod-classes').innerHTML.includes('disabled>'), 'busy disabled')
  P0._openMod('CityBus')
  assert.strictEqual(p0ModalIsOpen(el('p0MissionsModModal')), false, 'busy blocked')
  state.busy = {}

  P0._renderMissionsConfig()
  const select = el('p0-missions-mod-select')
  P0._openMod('CityBus')
  assert.strictEqual(p0ModalIsOpen(el('p0MissionsModModal')), true)
  assert.strictEqual(el('p0-missions-mod-name').textContent, 'City Bus')
  assert.strictEqual(el('p0-missions-mod-zip').textContent, 'bus.zip')
  assert.strictEqual(el('p0-missions-mod-detected').textContent, 'Автобусы')
  assert.ok(el('p0-missions-mod-preview').src.indexOf(
    '/api/mods/preview?file=bus.zip&variant=thumb') === 0)
  assert.ok(select.innerHTML.indexOf('Авто (определённый класс): Автобусы') !== -1,
    select.innerHTML)
  assert.ok(select.innerHTML.indexOf('value="truck"') !== -1, select.innerHTML)
  assert.strictEqual(select.value, '')
  assert.strictEqual(select.disabled, false)

  // Apply edits the draft only and updates the card badge without a POST.
  select.value = 'truck'
  P0._applyMod(false)
  assert.strictEqual(state.missionsConfigDirty, true)
  assert.strictEqual(state.missionsModOverrides.citybus, 'truck')
  assert.strictEqual(state.missionsModOverrides.hiddenvan, 'pickup_van')
  assert.strictEqual(p0ModalIsOpen(el('p0MissionsModModal')), false)
  assert.strictEqual(calls.length, 0, 'apply does not POST')
  cards = el('p0-missions-mod-classes').innerHTML
  assert.ok(cards.includes('Вручную: Грузовики'), cards)
  assert.ok(!cards.includes('Авто: Автобусы'), cards)

  // Reopening shows the draft; cancel leaves it untouched.
  P0._openMod('CityBus')
  assert.strictEqual(el('p0-missions-mod-select').value, 'truck')
  el('p0-missions-mod-select').value = 'passenger'
  P0._closeMod()
  assert.strictEqual(p0ModalIsOpen(el('p0MissionsModModal')), false)
  assert.strictEqual(state.missionsModOverrides.citybus, 'truck')

  // Reset marks the override for deletion and shows the auto badge.
  P0._openMod('CityBus')
  P0._applyMod(true)
  assert.strictEqual(state.missionsModOverrides.citybus, '')
  cards = el('p0-missions-mod-classes').innerHTML
  assert.ok(cards.includes('Авто: Автобусы'), cards)
  assert.ok(!cards.includes('Вручную:'), cards)

  // Save merges hidden overrides with the current draft and renders server state.
  P0._openMod('CityBus')
  el('p0-missions-mod-select').value = 'truck'
  P0._applyMod(false)
  await P0._saveMissionsConfig(el('p0-missions-config-save'))
  assert.strictEqual(calls.length, 1)
  assert.deepStrictEqual(calls[0].body.class_overrides,
    { hiddenvan: 'pickup_van', citybus: 'truck' })
  assert.strictEqual(state.missionsModOverrides, null)
  assert.strictEqual(state.missionsConfigDirty, false)
  assert.ok(el('p0-missions-mod-classes').innerHTML.includes('Вручную: Грузовики'))

  // Resetting a saved override removes it while hidden overrides survive.
  P0._openMod('CityBus')
  P0._applyMod(true)
  await P0._saveMissionsConfig(el('p0-missions-config-save'))
  assert.strictEqual(calls.length, 2)
  assert.deepStrictEqual(calls[1].body.class_overrides, { hiddenvan: 'pickup_van' })
  assert.ok(el('p0-missions-mod-classes').innerHTML.includes('Авто: Автобусы'))
}
run().catch(function (err) {
  console.error(err)
  process.exit(1)
})
""", encoding='utf-8')
            result = subprocess.run(
                ['node', str(root / 'run.js'), str(root / 'p0.js')],
                capture_output=True, encoding='utf-8', timeout=15)
            self.assertEqual(0, result.returncode, result.stderr)

    def test_mission_presets_markup_and_locales(self):
        self.assertEqual(1, self.settings_pane.count('id="mission-preset-panel"'))
        self.assertNotIn('id="mission-preset-panel"', self.pane)
        self.assertLess(
            self.settings_pane.index('id="mission-preset-panel"'),
            self.settings_pane.index('id="p0-missions-settings"'))
        for marker in (
            '<div class="card race-presets-card" id="mission-preset-panel">',
            'data-i18n="Конфиги работы"',
            'data-i18n="Встроенные и свои конфиги: классы машин, тарифы, штрафы, таймеры, события и цепочки. Примените конфиг — он сразу сохранится в настройках работы."',
            'for="mission-preset-name-input"',
            'data-i18n="Название конфига"',
            'id="mission-preset-name-input"',
            'maxlength="80"',
            'autocomplete="off"',
            'id="mission-preset-save"',
            'data-p0-min-role="operator"',
            'disabled data-i18n="Сохранить текущий конфиг"',
            'id="mission-preset-name-error" class="p0-field-error" role="alert" hidden',
            'id="mission-preset-cards" class="race-preset-cards" data-i18n-skip',
            'Конфигов работы пока нет. Настройте параметры и нажмите „Сохранить текущий конфиг“.',
            'id="mission-presets-note" class="p0-note" hidden',
        ):
            with self.subTest(preset_marker=marker):
                self.assertIn(marker, self.settings_pane)
        self.assertIn('#mission-preset-name-error', self.css)

        new_keys = (
            'Конфиги работы',
            'Встроенные и свои конфиги: классы машин, тарифы, штрафы, таймеры, события и цепочки. Примените конфиг — он сразу сохранится в настройках работы.',
            'Конфигов работы пока нет. Настройте параметры и нажмите „Сохранить текущий конфиг“.',
            'Не удалось загрузить конфиги работы',
            'Конфиг «{name}» применён.',
            'Конфиг «{name}» сохранён.',
            'Удалить конфиг «{name}»?',
            'Сохранение конфига',
            'Применение конфига',
            'Удаление конфига',
            'Оффер {n} с',
            'Активная {n} с',
            'Погрузка {n} с',
            'Тариф ×{n}',
            'Урон {n}%',
            'Резкие манёвры {n} с',
            'Grace {n} с',
            'Удержание {n}%',
            'События: {v}',
            'Мульти-стопы: {v}',
            'Цепочка: {v}',
        )
        dictionaries = {
            code: json.loads((I18N_DIR / (code + '.json')).read_text(encoding='utf-8'))
            for code in LOCALES
        }
        for key in new_keys:
            for code in LOCALES:
                with self.subTest(locale=code, key=key):
                    self.assertIn(key, dictionaries[code])
                    self.assertTrue(dictionaries[code][key].strip())
        self.assertEqual('Work configs', dictionaries['en']['Конфиги работы'])
        self.assertEqual('Config “{name}” applied.',
                         dictionaries['en']['Конфиг «{name}» применён.'])
        self.assertEqual('Config “{name}” saved.',
                         dictionaries['en']['Конфиг «{name}» сохранён.'])
        self.assertEqual('Delete config “{name}”?',
                         dictionaries['en']['Удалить конфиг «{name}»?'])

    def test_shared_preset_cards_scroll_container(self):
        self.assertIn('id="race-preset-cards" class="race-preset-cards"',
                      self.html)
        self.assertIn('id="mission-preset-cards" class="race-preset-cards"',
              self.settings_pane)
        start = self.css.index('.race-preset-cards {')
        block = self.css[start:self.css.index('}', start)]
        self.assertIn('overflow-y: auto', block)
        self.assertIn('max-height:', block)
        self.assertIn('display: grid', block)
        card_start = self.css.index('.race-preset-card {')
        card_block = self.css[card_start:self.css.index('}', card_start)]
        self.assertIn('scroll-margin: 8px', card_block)

    def test_mission_presets_script_markers(self):
        for marker in (
            'missionPresets: []',
            'missionPresetsError: false',
            "appliedMissionPresetId: ''",
            'function p0LoadMissionPresets(',
            "p0Guard('mission-presets'",
            "'/api/p0/missions/presets'",
            'function p0RenderMissionPresets()',
            'function p0RenderMissionPresetCard(',
            'function p0ApplyMissionPreset(',
            'function p0SaveMissionPreset(',
            'function p0DeleteMissionPreset(',
            'function p0SyncMissionPresetControls(',
            'function p0MissionsCollectPayload(',
            "encodeURIComponent(String(id)) + '/apply'",
            "p0Api('/api/p0/missions/presets', p0JsonBody({ name: name, config: config }))",
            "p0Api('/api/p0/missions/presets/' + encodeURIComponent(String(id)), { method: 'DELETE' })",
            'data-p0-action="mission-preset-apply"',
            'data-p0-action="mission-preset-delete"',
            'data-p0-action="mission-presets-retry"',
            "action === 'mission-preset-apply'",
            "action === 'mission-preset-delete'",
            "action === 'mission-presets-retry'",
            "p0ApplyMissionPreset(el.getAttribute('data-id'), el)",
            "p0DeleteMissionPreset(el.getAttribute('data-id'), el)",
            "p0T('Не удалось загрузить конфиги работы')",
            "p0T('Конфигов работы пока нет. Настройте параметры и нажмите „Сохранить текущий конфиг“.')",
            "p0PresetT('Удалить конфиг «{name}»?', { name: displayName })",
            "p0PresetT('Конфиг «{name}» применён.', { name: name })",
            "p0PresetT('Конфиг «{name}» сохранён.', { name: savedName })",
            "missionPresetSave.addEventListener('click'",
            "missionPresetNameInput.addEventListener('input'",
            'p0RenderMissionPresets();',
        ):
            with self.subTest(preset_script=marker):
                self.assertIn(marker, self.p0)
        save_preset = self.p0[
            self.p0.index('function p0SaveMissionPreset('):
            self.p0.index('function p0ApplyMissionPreset(')]
        self.assertIn('p0MissionsCollectPayload()', save_preset)
        save_config = self.p0[
            self.p0.index('function p0SaveMissionsConfig('):
            self.p0.index('function p0MissionsCollectPayload(')]
        self.assertIn('p0MissionsCollectPayload()', save_config)
        helper = self.p0[
            self.p0.index('function p0MissionsCollectPayload('):
            self.p0.index('function p0LoadMissions(')]
        for marker in (
            "var existing = (state.missionsConfig && state.missionsConfig.class_overrides) || {};",
            'state.missionsModOverrides',
            'class_overrides: overrides',
            'numericSpecs = [',
            'taxi_classes: taxiClasses',
            'delivery_classes: deliveryClasses',
            'events_enabled: flagValues.events_enabled',
            'multi_stop_chance: numericValues.multi_stop_chance',
            'chaining_enabled: flagValues.chaining_enabled',
        ):
            with self.subTest(helper_marker=marker):
                self.assertIn(marker, helper)
        on_show = self.p0[
            self.p0.index('function p0OnShowMissionSettings()'):
            self.p0.index('function p0OnShowSystem()')]
        self.assertIn('p0LoadMissionPresets();', on_show)
        self.assertIn('return p0LoadMissionsConfig();', on_show)
        init_block = self.p0[
            self.p0.index('function p0InitMissionsTab()'):
            self.p0.index('/* ------------------------------------------------------ work config presets */')]
        self.assertIn('p0LoadMissionPresets();', init_block)
        self.assertIn('p0LoadMissionsConfig();', init_block)
        deny = self.p0[self.p0.index('function p0DeleteMissionPreset('):
                       self.p0.index('function p0LoadPlayers()')]
        self.assertIn('p0Confirm({', deny)
        self.assertIn("tone: 'danger'", deny)

    @unittest.skipUnless(shutil.which('node'), 'node is required')
    def test_mission_presets_render_cards_badges_chips_and_viewer_disabled(self):
        source = self.p0.replace(
            'window.P0 = {',
            'window.P0 = {\n'
            '    _renderMissionPresets: p0RenderMissionPresets,\n'
            '    _renderMissionPresetCard: p0RenderMissionPresetCard,\n'
            '    _syncMissionPresetControls: p0SyncMissionPresetControls,', 1)
        self.assertIn('_renderMissionPresets: p0RenderMissionPresets', source)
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
      hidden: false, className: '', attrs: {}, dataset: {}, focused: false,
      classList: { add: function () {}, remove: function () {}, toggle: function () {} },
      setAttribute: function (k, v) { this.attrs[k] = String(v) },
      removeAttribute: function (k) { delete this.attrs[k] },
      getAttribute: function (k) {
        return this.attrs[k] === undefined ? null : this.attrs[k]
      },
      addEventListener: function () {},
      focus: function () { this.focused = true },
      querySelector: function () { return null },
      querySelectorAll: function () { return [] },
      contains: function () { return false }
    }
  }
  return elements[id]
}
global.document = {
  readyState: 'loading',
  documentElement: { lang: 'ru' },
  activeElement: null,
  addEventListener: function () {},
  getElementById: el,
  querySelector: function () { return null },
  querySelectorAll: function () { return [] }
}
global.window = {}
eval(fs.readFileSync(process.argv[2], 'utf8'))
const P0 = window.P0
const state = P0._state
const root = el('mission-preset-cards')
state.roleKnown = true
state.role = 'operator'
state.user = 'me'
state.missionsConfig = { taxi_classes: ['passenger'], delivery_classes: ['pickup_van'] }
state.missionPresets = [
  { id: 'builtin:rush', name: 'Час пик', name_en: 'Rush hour', builtin: true,
    config: { offer_timeout: 60, active_timeout: 900, loading_timeout: 40,
      tariff_scale: 1.5, taxi_damage_limit: 40, harsh_cooldown: 3,
      pickup_grace: 20, pickup_late_fee: 10, events_enabled: 1,
      multi_stop_enabled: 0, chaining_enabled: 1 },
    can_delete: false, summary: 'Быстрый режим', summary_en: 'Fast mode' },
  { id: 'user-1', name: 'Мой конфиг <script>alert(1)</script>', builtin: false,
    created_by: 'me', updated_by: 'admin', can_delete: true,
    config: { offer_timeout: 90, active_timeout: 1200, loading_timeout: 45,
      tariff_scale: 1, taxi_damage_limit: 50, harsh_cooldown: 2,
      pickup_grace: 30, pickup_late_fee: 15, events_enabled: 0,
      multi_stop_enabled: 0, chaining_enabled: 0 } },
  { id: 'user-2', name: 'Other', builtin: false, created_by: 'bob', can_delete: false,
    config: { offer_timeout: 100, active_timeout: 1000, loading_timeout: 50,
      tariff_scale: 0.8, taxi_damage_limit: 60, harsh_cooldown: 1,
      pickup_grace: 10, pickup_late_fee: 20, events_enabled: 1,
      multi_stop_enabled: 1, chaining_enabled: 0 } }
]
state.appliedMissionPresetId = 'user-1'
P0._renderMissionPresets()
let html = root.innerHTML
assert.ok(html.includes('class="race-preset-card"'), html)
assert.ok(html.includes('data-preset-id="builtin:rush"'), html)
assert.ok(html.includes('data-preset-kind="builtin"'), html)
assert.ok(html.includes('Час пик'), html)
assert.ok(html.includes('>Встроенный<'), html)
assert.ok(!html.includes('Быстрый режим'), html)
assert.ok(html.includes('Оффер 60 с'), html)
assert.ok(html.includes('Активная 900 с'), html)
assert.ok(html.includes('Погрузка 40 с'), html)
assert.ok(html.includes('Тариф ×1.5'), html)
assert.ok(html.includes('Урон 40%'), html)
assert.ok(html.includes('Резкие манёвры 3 с'), html)
assert.ok(html.includes('Grace 20 с'), html)
assert.ok(html.includes('Удержание 10%'), html)
assert.ok(html.includes('События: вкл'), html)
assert.ok(html.includes('Мульти-стопы: выкл'), html)
assert.ok(html.includes('Цепочка: вкл'), html)
const builtinCard = html.slice(html.indexOf('data-preset-id="builtin:rush"'),
  html.indexOf('data-preset-id="user-1"'))
assert.ok(!builtinCard.includes('mission-preset-delete'), builtinCard)
assert.ok(builtinCard.includes('data-p0-action="mission-preset-apply"'), builtinCard)
assert.ok(html.includes('&lt;script&gt;alert(1)&lt;/script&gt;'), html)
assert.ok(!html.includes('<script>'), html)
assert.ok(html.includes('data-preset-kind="user"'), html)
assert.ok(html.includes('>Мой<'), html)
assert.ok(html.includes('title="Обновил: admin"'), html)
assert.ok(html.includes('>bob<'), html)
assert.ok(html.includes('data-applied="1"'), html)
assert.ok(html.includes('>Применён<'), html)
assert.ok(html.includes('data-p0-action="mission-preset-delete" data-id="user-1"'), html)
assert.ok(!html.includes('data-p0-action="mission-preset-delete" data-id="user-2"'), html)
assert.strictEqual(el('mission-preset-save').disabled, false)
assert.strictEqual(el('mission-preset-name-input').disabled, false)

document.documentElement.lang = 'en'
P0._renderMissionPresets()
html = root.innerHTML
assert.ok(html.includes('Rush hour'), html)
assert.ok(!html.includes('Fast mode'), html)
assert.ok(!html.includes('>Час пик<'), html)
document.documentElement.lang = 'ru'

state.role = 'viewer'
P0._renderMissionPresets()
html = root.innerHTML
assert.ok(/data-p0-action="mission-preset-apply" data-id="builtin:rush"[^>]* disabled>/.test(html), html)
assert.ok(/data-p0-action="mission-preset-delete" data-id="user-1"[^>]* disabled>/.test(html), html)
assert.strictEqual(el('mission-preset-save').disabled, true)
assert.strictEqual(el('mission-preset-name-input').disabled, true)

state.role = 'operator'
state.roleKnown = false
P0._renderMissionPresets()
assert.strictEqual(el('mission-preset-save').disabled, true)
state.roleKnown = true
state.busy = { 'missions-config': true }
P0._renderMissionPresets()
assert.strictEqual(el('mission-preset-save').disabled, true)
state.busy = {}
state.missionsConfig = null
P0._renderMissionPresets()
assert.strictEqual(el('mission-preset-save').disabled, true)
state.missionsConfig = { taxi_classes: ['passenger'], delivery_classes: ['pickup_van'] }

state.missionPresets = []
state.missionPresetsError = false
P0._renderMissionPresets()
html = root.innerHTML
assert.ok(html.includes('race-preset-empty'), html)
assert.ok(html.includes('Конфигов работы пока нет'), html)
assert.strictEqual(el('mission-preset-save').disabled, false)

state.missionPresetsError = true
P0._renderMissionPresets()
html = root.innerHTML
assert.ok(html.includes('Не удалось загрузить конфиги работы'), html)
assert.ok(html.includes('data-p0-action="mission-presets-retry"'), html)
assert.ok(html.includes('Повторить'), html)
assert.ok(!html.includes('Конфигов работы пока нет'), html)
""", encoding='utf-8')
            result = subprocess.run(
                ['node', str(root / 'run.js'), str(root / 'p0.js')],
                capture_output=True, encoding='utf-8', timeout=15)
            self.assertEqual(0, result.returncode, result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'node is required')
    def test_mission_preset_save_sends_current_form_and_handles_errors(self):
        source = self.p0.replace(
            'window.P0 = {',
            'window.P0 = {\n'
            '    _saveMissionPreset: p0SaveMissionPreset,\n'
            '    _loadMissionPresets: p0LoadMissionPresets,\n'
            '    _missionPresetNameError: p0MissionPresetNameError,', 1)
        self.assertIn('_saveMissionPreset: p0SaveMissionPreset', source)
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
const selected = {
  taxi: [{ getAttribute: function () { return 'passenger' } }],
  delivery: [{ getAttribute: function () { return 'pickup_van' } }]
}
global.document = {
  readyState: 'loading',
  documentElement: { lang: 'ru' },
  activeElement: null,
  addEventListener: function () {},
  getElementById: el,
  querySelector: function () { return null },
  querySelectorAll: function (sel) {
    if (sel.indexOf('data-group="taxi"') !== -1) return selected.taxi
    if (sel.indexOf('data-group="delivery"') !== -1) return selected.delivery
    return []
  }
}
const toasts = []
global.window = {
  console: console,
  toast: function (message, type) { toasts.push({ message: message, type: type }) }
}
let serverPresets = []
let mode = 'ok'
const calls = []
window.api = function (path, options) {
  calls.push({ path: path, options: options })
  if (path === '/api/p0/missions/presets') {
    if (options && options.method === 'POST') {
      if (mode === '409') {
        const e = new Error('Такое название уже занято')
        e.status = 409
        return Promise.reject(e)
      }
      if (mode === '400') {
        const e = new Error('Некорректный конфиг')
        e.status = 400
        return Promise.reject(e)
      }
      if (mode === '403') {
        const e = new Error('Forbidden')
        e.status = 403
        return Promise.reject(e)
      }
      if (mode === '422') {
        const e = new Error('Preset config is invalid')
        e.status = 422
        return Promise.reject(e)
      }
      const body = JSON.parse(options.body)
      const preset = { id: 'user-1', name: body.name, config: body.config,
        builtin: false, can_edit: true, can_delete: true }
      serverPresets = [preset]
      return Promise.resolve({ success: true, preset: preset })
    }
    return Promise.resolve({ success: true, presets: serverPresets })
  }
  return Promise.reject(new Error('unexpected ' + path))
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
  class_overrides: { HiddenVan: 'pickup_van', RemoveMe: 'truck' }
}
state.missionsModOverrides = { RemoveMe: '', CityBus: 'truck' }
state.missionsConfigDirty = true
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
el('p0-missions-events-enabled').checked = false
el('p0-missions-multi-stop-enabled').checked = false
el('p0-missions-chaining-enabled').checked = true
el('p0-missions-no-show-chance').disabled = true
el('p0-missions-address-change-chance').disabled = true
el('p0-missions-multi-stop-chance').disabled = true
;(async function () {
  const input = el('mission-preset-name-input')
  const btn = el('mission-preset-save')
  input.value = '   '
  const emptyCalls = calls.length
  await P0._saveMissionPreset(btn)
  assert.strictEqual(calls.length, emptyCalls)
  assert.strictEqual(el('mission-preset-name-error').hidden, false)
  assert.strictEqual(el('mission-preset-name-error').textContent, 'Укажите название конфига')
  assert.strictEqual(input.focused, true)
  assert.strictEqual(input.getAttribute('aria-invalid'), 'true')

  input.value = '  Rush hour  '
  input.focused = false
  await P0._saveMissionPreset(btn)
  const post = calls.find(function (c) {
    return c.path === '/api/p0/missions/presets' && c.options && c.options.method === 'POST'
  })
  assert.ok(post, 'preset POST expected')
  const body = JSON.parse(post.options.body)
  const cfg = body.config
  assert.ok(cfg, 'config payload expected')
  assert.strictEqual(body.name, 'Rush hour')
  assert.deepStrictEqual(cfg.taxi_classes, ['passenger'])
  assert.deepStrictEqual(cfg.delivery_classes, ['pickup_van'])
  assert.strictEqual(cfg.offer_timeout, 90)
  assert.strictEqual(cfg.active_timeout, 1200)
  assert.strictEqual(cfg.tariff_scale, 1.25)
  assert.strictEqual(cfg.taxi_damage_limit, 50)
  assert.strictEqual(cfg.harsh_cooldown, 2)
  assert.strictEqual(cfg.loading_timeout, 45)
  assert.strictEqual(cfg.trip_extra_time, 0)
  assert.strictEqual(cfg.rating_window, 100)
  assert.strictEqual(cfg.pickup_grace, 40)
  assert.strictEqual(cfg.pickup_late_fee, 20)
  assert.strictEqual(cfg.waiting_free_seconds, 15)
  assert.strictEqual(cfg.waiting_pay_per_sec, 4)
  assert.strictEqual(cfg.rating_bonus_max, 12)
  assert.strictEqual(cfg.cargo_weight_bonus_max, 9)
  assert.strictEqual(cfg.events_enabled, 0)
  assert.strictEqual(cfg.no_show_chance, 18)
  assert.strictEqual(cfg.address_change_chance, 22)
  assert.strictEqual(cfg.multi_stop_enabled, 0)
  assert.strictEqual(cfg.multi_stop_chance, 33)
  assert.strictEqual(cfg.chaining_enabled, 1)
  assert.deepStrictEqual(cfg.class_overrides, { hiddenvan: 'pickup_van', citybus: 'truck' })
  assert.strictEqual(input.value, '', 'name input cleared after save')
  assert.strictEqual(el('mission-preset-name-error').hidden, true)
  assert.ok(el('mission-presets-note').textContent.includes('Конфиг «Rush hour» сохранён.'),
    el('mission-presets-note').textContent)
  assert.strictEqual(el('mission-presets-note').className, 'p0-note is-ok')
  assert.ok(el('mission-preset-cards').innerHTML.includes('Rush hour'))
  assert.ok(calls.some(function (c) {
    return c.path === '/api/p0/missions/presets' && !(c.options && c.options.method)
  }), 'preset list reloaded after save')
  assert.strictEqual(state.missionsConfigDirty, true, 'saving a preset keeps config draft dirty')

  mode = '409'
  input.value = 'Rush hour'
  await P0._saveMissionPreset(btn)
  assert.strictEqual(el('mission-preset-name-error').hidden, false)
  assert.strictEqual(el('mission-preset-name-error').textContent,
    'Конфиг с таким названием уже существует')
  assert.ok(el('mission-presets-note').textContent.includes('Конфиг с таким названием уже существует'))
  assert.strictEqual(el('mission-presets-note').className, 'p0-note is-error')
  assert.strictEqual(input.value, 'Rush hour', 'name kept on 409')
  assert.strictEqual(toasts[toasts.length - 1].type, 'error')

  mode = '400'
  input.value = 'Bad config'
  await P0._saveMissionPreset(btn)
  assert.strictEqual(el('mission-preset-name-error').hidden, true, '400 is not a name error')
  assert.strictEqual(el('mission-preset-name-error').textContent, '')
  assert.ok(el('mission-presets-note').textContent.includes('Некорректный конфиг'))
  assert.strictEqual(input.value, 'Bad config', 'name kept on 400')

  mode = '403'
  input.value = 'Denied'
  await P0._saveMissionPreset(btn)
  assert.strictEqual(el('mission-preset-name-error').hidden, true)
  assert.strictEqual(el('mission-presets-note').textContent, 'Недостаточно прав')
  assert.strictEqual(el('mission-presets-note').className, 'p0-note is-error')
  assert.strictEqual(toasts[toasts.length - 1].message, 'Недостаточно прав')

  mode = '422'
  input.value = 'Broken'
  await P0._saveMissionPreset(btn)
  assert.strictEqual(el('mission-preset-name-error').hidden, true)
  assert.strictEqual(el('mission-presets-note').textContent, 'Конфиг повреждён или несовместим')
  assert.strictEqual(el('mission-presets-note').className, 'p0-note is-error')

  mode = 'ok'
  state.role = 'viewer'
  const viewerCalls = calls.length
  input.value = 'Viewer attempt'
  await P0._saveMissionPreset(btn)
  assert.strictEqual(calls.length, viewerCalls, 'viewer cannot save preset')
  assert.strictEqual(toasts[toasts.length - 1].type, 'error')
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
    def test_mission_preset_apply_updates_state_form_and_dirty(self):
        source = self.p0.replace(
            'window.P0 = {',
            'window.P0 = {\n'
            '    _applyMissionPreset: p0ApplyMissionPreset,\n'
            '    _renderMissionsConfig: p0RenderMissionsConfig,\n'
            '    _renderMissionPresets: p0RenderMissionPresets,\n'
            '    _closeConfirm: p0CloseConfirm,', 1)
        self.assertIn('_applyMissionPreset: p0ApplyMissionPreset', source)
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
      classList: {
        _set: {},
        add: function (c) { this._set[c] = true },
        remove: function (c) { delete this._set[c] },
        contains: function (c) { return !!this._set[c] },
        toggle: function (c, on) { if (on) this._set[c] = true; else delete this._set[c] }
      },
      setAttribute: function (k, v) { this.attrs[k] = String(v) },
      removeAttribute: function (k) { delete this.attrs[k] },
      getAttribute: function (k) {
        return this.attrs[k] === undefined ? null : this.attrs[k]
      },
      checkValidity: function () { return true },
      querySelector: function () { return null },
      querySelectorAll: function () { return [] },
      focus: function () { this.focused = true }
    }
  }
  return elements[id]
}
global.document = {
  readyState: 'loading',
  documentElement: { lang: 'ru' },
  activeElement: null,
  body: {},
  addEventListener: function () {},
  getElementById: el,
  querySelector: function () { return null },
  querySelectorAll: function () { return [] }
}
function p0ModalIsOpen(node) {
  return !!(node && node.classList && node.classList.contains('is-open'))
}
function p0SetModalOpen(node, open) {
  if (!node || !node.classList) return
  if (open) node.classList.add('is-open')
  else node.classList.remove('is-open')
}
global.p0ModalIsOpen = p0ModalIsOpen
global.p0SetModalOpen = p0SetModalOpen
const toasts = []
global.window = {
  console: console,
  p0ModalIsOpen: p0ModalIsOpen,
  p0SetModalOpen: p0SetModalOpen,
  toast: function (message, type) { toasts.push({ message: message, type: type }) }
}
const newConfig = {
  taxi_classes: ['pickup_van'], delivery_classes: ['truck'],
  offer_timeout: 60, active_timeout: 900, tariff_scale: 1.5,
  taxi_damage_limit: 40, harsh_cooldown: 3, loading_timeout: 40,
  trip_extra_time: 15, rating_window: 120, pickup_grace: 20,
  pickup_late_fee: 10, waiting_free_seconds: 12, waiting_pay_per_sec: 3,
  rating_bonus_max: 8, cargo_weight_bonus_max: 9, events_enabled: 1,
  no_show_chance: 12, address_change_chance: 20, multi_stop_enabled: 1,
  multi_stop_chance: 30, chaining_enabled: 1,
  class_overrides: { citybus: 'truck' }
}
const newClasses = [
  { id: 'pickup_van', label: 'Пикапы/фургоны' },
  { id: 'truck', label: 'Грузовики' }
]
const newMods = [
  { model: 'CityBus', name: 'City Bus', zip: 'bus.zip', detected_class: 'bus',
    override: 'truck', effective_class: 'truck', class_label: 'Грузовики' }
]
const newLimits = {
  offer_timeout: { min: 10, max: 600 },
  tariff_scale: { min: 0.5, max: 2, step: 0.01 }
}
let mode = 'ok'
const calls = []
window.api = function (path, options) {
  calls.push({ path: path, options: options })
  if (path === '/api/p0/missions/presets/' + encodeURIComponent('builtin:rush') + '/apply') {
    if (mode === '409') {
      const e = new Error('Конфликт применений')
      e.status = 409
      return Promise.reject(e)
    }
    if (mode === '422') {
      const e = new Error('Preset config is invalid')
      e.status = 422
      return Promise.reject(e)
    }
    if (mode === '403') {
      const e = new Error('Forbidden')
      e.status = 403
      return Promise.reject(e)
    }
    return Promise.resolve({
      success: true,
      preset: { id: 'builtin:rush', name: 'Час пик', name_en: 'Rush hour',
        builtin: true, config: newConfig, can_delete: false },
      config: Object.assign({}, newConfig),
      classes: newClasses,
      mod_vehicles: newMods,
      mod_scan_error: true,
      limits: newLimits
    })
  }
  if (path === '/api/p0/missions/presets') {
    return Promise.resolve({ success: true, presets: [
      { id: 'builtin:rush', name: 'Час пик', name_en: 'Rush hour', builtin: true,
        config: newConfig, can_delete: false }
    ] })
  }
  return Promise.reject(new Error('unexpected ' + path))
}
eval(fs.readFileSync(process.argv[2], 'utf8'))
const P0 = window.P0
const state = P0._state
;(async function () {
  state.roleKnown = true
  state.role = 'operator'
  state.busy = {}
  state.missionsClasses = [{ id: 'passenger', label: 'Легковые' }]
  state.missionsModVehicles = []
  state.missionsConfigLimits = {}
  state.missionsModScanError = false
  state.missionsConfig = {
    taxi_classes: ['passenger'], delivery_classes: ['pickup_van'],
    offer_timeout: 90, active_timeout: 1200, tariff_scale: 1,
    taxi_damage_limit: 50, harsh_cooldown: 2, loading_timeout: 45,
    trip_extra_time: 0, rating_window: 100, pickup_grace: 30,
    pickup_late_fee: 15, waiting_free_seconds: 10, waiting_pay_per_sec: 2,
    rating_bonus_max: 10, cargo_weight_bonus_max: 10, events_enabled: 0,
    no_show_chance: 10, address_change_chance: 15, multi_stop_enabled: 0,
    multi_stop_chance: 25, chaining_enabled: 0, class_overrides: {}
  }
  state.missionsConfigDirty = true
  state.missionsModOverrides = { CityBus: 'pickup_van' }
  state.missionPresets = []
  state.appliedMissionPresetId = 'previous'
  state.missionPresets = [{ id: 'builtin:rush', builtin: true, name: 'Час пик',
    name_en: 'Rush hour', config: newConfig }]
  const btn = el('mission-preset-save')
  const applyPromise = P0._applyMissionPreset('builtin:rush', btn)
  await Promise.resolve()
  assert.strictEqual(el('p0-confirm-title').textContent, 'Применить конфиг?')
  assert.strictEqual(el('p0-confirm-text').textContent, 'Несохранённые изменения будут потеряны.')
  assert.strictEqual(calls.length, 0, 'apply waits for dirty confirmation')
  assert.strictEqual(state.missionsConfigDirty, true)
  P0._closeConfirm(false)
  await applyPromise
  assert.strictEqual(calls.length, 0, 'cancel does not apply or change state')
  assert.strictEqual(state.missionsConfigDirty, true)
  assert.strictEqual(state.appliedMissionPresetId, 'previous')
  assert.strictEqual(state.busy['missions-config'], undefined)

  const confirmedPromise = P0._applyMissionPreset('builtin:rush', btn)
  await Promise.resolve()
  P0._closeConfirm(true)
  await confirmedPromise
  const applyCall = calls.find(function (c) { return c.path.indexOf('/apply') !== -1 })
  assert.ok(applyCall, 'apply POST expected')
  assert.strictEqual(applyCall.path,
    '/api/p0/missions/presets/' + encodeURIComponent('builtin:rush') + '/apply')
  assert.strictEqual(applyCall.options.method, 'POST')
  assert.strictEqual(state.missionsConfig.pickup_grace, 20)
  assert.strictEqual(state.missionsConfig.offer_timeout, 60)
  assert.strictEqual(state.missionsConfigDirty, false)
  assert.strictEqual(state.missionsModOverrides, null)
  assert.strictEqual(state.missionsModScanError, true)
  assert.strictEqual(state.missionsConfigLimits.tariff_scale.step, 0.01)
  assert.strictEqual(state.missionsClasses.length, 2)
  assert.strictEqual(state.missionsModVehicles.length, 1)
  assert.strictEqual(state.appliedMissionPresetId, 'builtin:rush')
  assert.strictEqual(el('p0-missions-pickup-grace').value, '20')
  assert.strictEqual(el('p0-missions-offer-timeout').value, '60')
  assert.strictEqual(el('p0-missions-tariff-scale').value, '1.5')
  assert.strictEqual(el('p0-missions-active-timeout').value, '900')
  assert.strictEqual(el('p0-missions-events-enabled').checked, true)
  assert.strictEqual(el('p0-missions-multi-stop-enabled').checked, true)
  assert.strictEqual(el('p0-missions-chaining-enabled').checked, true)
  assert.ok(el('p0-missions-taxi-classes').innerHTML.includes('data-class="pickup_van" checked'))
  assert.ok(el('p0-missions-delivery-classes').innerHTML.includes('data-class="truck" checked'))
  assert.ok(el('p0-missions-mod-classes').innerHTML.includes('City Bus'))
  assert.ok(el('mission-preset-cards').innerHTML.includes('data-applied="1"'))
  assert.ok(el('mission-presets-note').textContent.includes('Конфиг «Час пик» применён.'),
    el('mission-presets-note').textContent)
  assert.strictEqual(el('mission-presets-note').className, 'p0-note is-ok')
  assert.ok(calls.some(function (c) {
    return c.path === '/api/p0/missions/presets' && !(c.options && c.options.method)
  }), 'preset list reloaded after apply')

  const previousConfig = state.missionsConfig
  const previousDirty = state.missionsConfigDirty
  mode = '409'
  await P0._applyMissionPreset('builtin:rush', btn)
  assert.strictEqual(state.missionsConfig, previousConfig)
  assert.strictEqual(state.missionsConfigDirty, previousDirty)
  assert.ok(el('mission-presets-note').textContent.includes('Конфликт применений'))
  assert.strictEqual(el('mission-presets-note').className, 'p0-note is-error')

  mode = '422'
  await P0._applyMissionPreset('builtin:rush', btn)
  assert.strictEqual(state.missionsConfig, previousConfig)
  assert.strictEqual(el('mission-presets-note').textContent, 'Конфиг повреждён или несовместим')
  assert.strictEqual(el('mission-presets-note').className, 'p0-note is-error')

  mode = '403'
  await P0._applyMissionPreset('builtin:rush', btn)
  assert.strictEqual(el('mission-presets-note').textContent, 'Недостаточно прав')
  assert.strictEqual(el('mission-presets-note').className, 'p0-note is-error')

  mode = 'ok'
  state.role = 'viewer'
  const viewerCalls = calls.length
  await P0._applyMissionPreset('builtin:rush', btn)
  assert.strictEqual(calls.length, viewerCalls, 'viewer cannot apply preset')
  assert.strictEqual(toasts[toasts.length - 1].type, 'error')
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
    def test_mission_preset_delete_confirms_and_reloads(self):
        source = self.p0.replace(
            'window.P0 = {',
            'window.P0 = {\n'
            '    _deleteMissionPreset: p0DeleteMissionPreset,\n'
            '    _closeConfirm: p0CloseConfirm,', 1)
        self.assertIn('_deleteMissionPreset: p0DeleteMissionPreset', source)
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
      disabled: false, hidden: false, readOnly: false, className: '',
      attrs: {}, dataset: {}, parentElement: null, focused: false,
      classList: {
        _set: {},
        add: function (c) { this._set[c] = true },
        remove: function (c) { delete this._set[c] },
        contains: function (c) { return !!this._set[c] },
        toggle: function (c, on) { if (on) this._set[c] = true; else delete this._set[c] }
      },
      setAttribute: function (k, v) { this.attrs[k] = String(v) },
      removeAttribute: function (k) { delete this.attrs[k] },
      getAttribute: function (k) {
        return this.attrs[k] === undefined ? null : this.attrs[k]
      },
      addEventListener: function () {},
      querySelector: function () { return null },
      querySelectorAll: function () { return [] },
      focus: function () { this.focused = true }
    }
  }
  return elements[id]
}
global.document = {
  readyState: 'loading',
  documentElement: { lang: 'ru' },
  activeElement: null,
  body: {},
  addEventListener: function () {},
  getElementById: el,
  contains: function () { return false },
  querySelector: function () { return null },
  querySelectorAll: function () { return [] }
}
function p0ModalIsOpen(node) {
  return !!(node && node.classList && node.classList.contains('is-open'))
}
function p0SetModalOpen(node, open) {
  if (!node || !node.classList) return
  if (open) node.classList.add('is-open')
  else node.classList.remove('is-open')
}
global.p0ModalIsOpen = p0ModalIsOpen
global.p0SetModalOpen = p0SetModalOpen
const toasts = []
global.window = {
  console: console,
  p0ModalIsOpen: p0ModalIsOpen,
  p0SetModalOpen: p0SetModalOpen,
  toast: function (message, type) { toasts.push({ message: message, type: type }) }
}
let presets = [
  { id: 'builtin:speed', name: 'Скорость', name_en: 'Speed', builtin: true,
    can_delete: false, config: { offer_timeout: 60 } },
  { id: 'user-1', name: 'Rush hour', builtin: false, created_by: 'me',
    can_delete: true, config: { offer_timeout: 90 } },
  { id: 'user-2', name: 'Other', builtin: false, created_by: 'bob',
    can_delete: false, config: { offer_timeout: 100 } }
]
let deleteError = false
const calls = []
window.api = function (path, options) {
  calls.push({ path: path, options: options })
  if (path.indexOf('/api/p0/missions/presets/') === 0 && options && options.method === 'DELETE') {
    if (deleteError) {
      const e = new Error('Сбой удаления')
      e.status = 500
      return Promise.reject(e)
    }
    const deletedId = decodeURIComponent(path.slice('/api/p0/missions/presets/'.length))
    presets = presets.filter(function (item) { return item.id !== deletedId })
    return Promise.resolve({ success: true, id: deletedId })
  }
  if (path === '/api/p0/missions/presets') {
    return Promise.resolve({ success: true, presets: presets })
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
  state.missionsConfig = { taxi_classes: ['passenger'], delivery_classes: ['pickup_van'] }
  state.missionPresets = presets.slice()
  state.appliedMissionPresetId = 'user-1'
  const btn = el('mission-preset-save')

  const cancelPromise = P0._deleteMissionPreset('user-1', btn)
  assert.strictEqual(el('p0-confirm-title').textContent, 'Удалить конфиг «Rush hour»?')
  assert.strictEqual(el('p0-confirm-text').textContent, 'Конфиг «Rush hour» будет удалён.')
  P0._closeConfirm(false)
  await cancelPromise
  assert.strictEqual(calls.length, 0, 'cancel does not DELETE')
  assert.strictEqual(state.missionPresets.length, 3)
  assert.strictEqual(state.appliedMissionPresetId, 'user-1')

  const deletePromise = P0._deleteMissionPreset('user-1', btn)
  P0._closeConfirm(true)
  await deletePromise
  const deleteCall = calls.find(function (c) { return c.options && c.options.method === 'DELETE' })
  assert.ok(deleteCall, 'DELETE expected')
  assert.strictEqual(deleteCall.path, '/api/p0/missions/presets/user-1')
  assert.strictEqual(state.appliedMissionPresetId, '')
  assert.strictEqual(state.missionPresets.length, 2)
  assert.ok(state.missionPresets.every(function (item) { return item.id !== 'user-1' }))
  assert.ok(el('mission-presets-note').textContent.includes('Конфиг удалён'))
  assert.strictEqual(el('mission-presets-note').className, 'p0-note is-ok')
  assert.ok(el('mission-preset-cards').innerHTML.includes('builtin:speed'))
  assert.ok(!el('mission-preset-cards').innerHTML.includes('user-1'))
  assert.strictEqual(toasts[toasts.length - 1].type, 'success')

  const builtinCalls = calls.length
  await P0._deleteMissionPreset('builtin:speed', btn)
  assert.strictEqual(calls.length, builtinCalls, 'builtin is not deleted')
  assert.strictEqual(toasts[toasts.length - 1].type, 'error')
  await P0._deleteMissionPreset('user-2', btn)
  assert.strictEqual(calls.length, builtinCalls, 'non-deletable preset is not deleted')
  assert.strictEqual(toasts[toasts.length - 1].type, 'error')

  presets.push({ id: 'user-3', name: 'Temp', builtin: false, created_by: 'me',
    can_delete: true, config: {} })
  state.missionPresets = presets.slice()
  deleteError = true
  const failCalls = calls.length
  const failPromise = P0._deleteMissionPreset('user-3', btn)
  P0._closeConfirm(true)
  await failPromise
  assert.strictEqual(calls.length, failCalls + 1)
  assert.ok(el('mission-presets-note').textContent.includes('Сбой удаления'))
  assert.strictEqual(el('mission-presets-note').className, 'p0-note is-error')
  assert.ok(state.missionPresets.some(function (item) { return item.id === 'user-3' }))
})().catch(function (err) {
  console.error(err)
  process.exit(1)
})
""", encoding='utf-8')
            result = subprocess.run(
                ['node', str(root / 'run.js'), str(root / 'p0.js')],
                capture_output=True, encoding='utf-8', timeout=15)
            self.assertEqual(0, result.returncode, result.stderr)

    def test_mission_preset_accessibility_markup_and_locale_names(self):
        dictionaries = {
            code: json.loads((I18N_DIR / (code + '.json')).read_text(encoding='utf-8'))
            for code in LOCALES
        }
        new_keys = (
            'Применить конфиг?',
            'Несохранённые изменения будут потеряны.',
            'Стандарт',
            'Быстрая смена',
            'Спокойная работа',
            'События и цепочки',
            'Повреждённый конфиг',
            'Конфиг повреждён или несовместим',
            'Конфиг с таким названием уже существует',
            'Недостаточно прав',
            'Переопределение класса действует только на соло-миссии. «Применить» меняет только черновик — чтобы записать настройки, нажмите общую кнопку «Сохранить».',
        )
        for key in new_keys:
            for code in LOCALES:
                with self.subTest(locale=code, key=key):
                    self.assertIn(key, dictionaries[code])
                    self.assertTrue(dictionaries[code][key].strip())
        expected_names = {
            'de': {
                'Стандарт': 'Standard',
                'Быстрая смена': 'Schneller Wechsel',
                'Спокойная работа': 'Ruhige Arbeit',
                'События и цепочки': 'Ereignisse & Ketten',
                'Хардкор': 'Hardcore',
            },
            'es': {
                'Стандарт': 'Estándar',
                'Быстрая смена': 'Turno rápido',
                'Спокойная работа': 'Trabajo tranquilo',
                'События и цепочки': 'Eventos y cadenas',
            },
            'fr': {
                'Стандарт': 'Standard',
                'Быстрая смена': 'Changement rapide',
                'Спокойная работа': 'Travail détendu',
                'События и цепочки': 'Événements et chaînes',
            },
            'pl': {
                'Стандарт': 'Standard',
                'Быстрая смена': 'Szybka zmiana',
                'Спокойная работа': 'Spokojna praca',
                'События и цепочки': 'Zdarzenia i łańcuchy',
            },
            'pt-br': {
                'Стандарт': 'Padrão',
                'Быстрая смена': 'Troca rápida',
                'Спокойная работа': 'Trabalho tranquilo',
                'События и цепочки': 'Eventos e cadeias',
            },
        }
        for code, expected in expected_names.items():
            for key, value in expected.items():
                with self.subTest(locale=code, builtin=key):
                    self.assertEqual(value, dictionaries[code][key])
        self.assertEqual('Apply config?', dictionaries['en']['Применить конфиг?'])
        self.assertEqual('Unsaved changes will be lost.',
                         dictionaries['en']['Несохранённые изменения будут потеряны.'])
        self.assertEqual('A config with this name already exists',
                         dictionaries['en']['Конфиг с таким названием уже существует'])
        self.assertEqual('Corrupted config', dictionaries['en']['Повреждённый конфиг'])
        self.assertEqual('Insufficient permissions', dictionaries['en']['Недостаточно прав'])
        for code in ('de', 'es', 'fr', 'pl', 'pt-br'):
            for key in ('Применить конфиг?', 'Несохранённые изменения будут потеряны.',
                        'Стандарт', 'Быстрая смена', 'Спокойная работа',
                        'События и цепочки', 'Повреждённый конфиг',
                        'Конфиг повреждён или несовместим',
                        'Конфиг с таким названием уже существует', 'Недостаточно прав'):
                with self.subTest(locale=code, translated=key):
                    self.assertNotEqual(dictionaries[code][key], key)

        self.assertIn(
            '<div id="race-preset-cards" class="race-preset-cards" data-i18n-skip '
            'tabindex="0" role="region" aria-label="Конфиги заезда" '
            'data-i18n-aria="Конфиги заезда">', self.html)
        self.assertIn(
            '<div id="mission-preset-cards" class="race-preset-cards" data-i18n-skip '
            'tabindex="0" role="region" aria-label="Конфиги работы" '
            'data-i18n-aria="Конфиги работы">', self.settings_pane)
        for region_id in ('race-preset-cards', 'mission-preset-cards'):
            start = self.html.index('id="%s"' % region_id)
            tag = self.html[self.html.rfind('<', 0, start):self.html.index('>', start) + 1]
            self.assertNotIn('disabled', tag)
            self.assertNotIn('data-p0-min-role', tag)
        focus_css = self.css[self.css.index('.race-preset-cards:focus-visible {'):]
        focus_css = focus_css[:focus_css.index('}')]
        self.assertIn('outline: 2px solid var(--focus-outline);', focus_css)
        self.assertIn('outline-offset: 2px;', focus_css)
        self.assertIn('.race-preset-actions .btn { scroll-margin: 8px; }', self.css)
        self.assertIn('minmax(min(100%, 260px), 1fr)', self.css)
        self.assertIn(
            'Переопределение класса действует только на соло-миссии. «Применить» '
            'меняет только черновик — чтобы записать настройки, нажмите общую кнопку '
            '«Сохранить».', self.html)

        self.assertIn('function p0RefreshMissionsForLanguage()', self.p0)
        self.assertIn('p0RefreshMissionsForLanguage();', self.p0)
        self.assertIn('p0RefreshMissionsModCards();', self.p0)
        self.assertIn('p0RefreshMissionsModModalLocale();', self.p0)
        self.assertIn('P0_MISSION_BUILTIN_NAME_KEYS', self.p0)
        self.assertIn("'builtin:standard': 'Стандарт'", self.p0)
        self.assertIn("'builtin:quick': 'Быстрая смена'", self.p0)
        self.assertIn("'builtin:relaxed': 'Спокойная работа'", self.p0)
        self.assertIn("'builtin:events': 'События и цепочки'", self.p0)
        self.assertIn("'builtin:hardcore': 'Хардкор'", self.p0)
        for marker in (
            "p0T('Применить конфиг?')",
            "p0T('Несохранённые изменения будут потеряны.')",
            "p0T('Конфиг с таким названием уже существует')",
            "p0T('Недостаточно прав')",
            "p0T('Конфиг повреждён или несовместим')",
            "p0T('Повреждённый конфиг')",
            "p0T('Конфиги заезда')",
            "p0T('Конфиги работы')",
            'data-p0-action="mission-preset-apply"',
            'data-p0-action="mission-preset-delete"',
            'data-invalid="',
            'race-preset-invalid',
            'p0ModalIsOpen(modal)',
        ):
            with self.subTest(preset_marker=marker):
                self.assertIn(marker, self.p0)
        self.assertGreaterEqual(self.p0.count("p0Guard('missions-config'"), 5)
        card_start = self.p0.index('function p0RenderMissionPresetCard(')
        card_block = self.p0[card_start:self.p0.index('function p0SyncMissionPresetControls(', card_start)]
        self.assertNotIn("p0PresetText(preset, 'summary')", card_block)
        self.assertNotIn('race-preset-meta', card_block)
        sync_start = self.p0.index('function p0SyncMissionPresetControls(')
        sync_block = self.p0[sync_start:self.p0.index('function p0RenderMissionPresets()', sync_start)]
        self.assertIn('mission-preset-apply', sync_block)
        self.assertIn('mission-preset-delete', sync_block)

    @unittest.skipUnless(shutil.which('node'), 'node is required')
    def test_mission_presets_builtin_names_use_locale_in_node(self):
        source = self.p0.replace(
            'window.P0 = {',
            'window.P0 = {\n'
            '    _renderMissionPresets: p0RenderMissionPresets,\n'
            '    _renderMissionPresetCard: p0RenderMissionPresetCard,', 1)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'p0.js').write_text(source, encoding='utf-8')
            (root / 'run.js').write_text("""
const fs = require('fs')
const path = require('path')
const assert = require('assert')
const elements = {}
function el(id) {
  if (!elements[id]) {
    elements[id] = {
      id: id, innerHTML: '', textContent: '', value: '', disabled: false,
      hidden: false, className: '', attrs: {}, dataset: {}, focused: false,
      classList: { add: function () {}, remove: function () {}, toggle: function () {} },
      setAttribute: function (k, v) { this.attrs[k] = String(v) },
      removeAttribute: function (k) { delete this.attrs[k] },
      getAttribute: function (k) {
        return this.attrs[k] === undefined ? null : this.attrs[k]
      },
      addEventListener: function () {},
      focus: function () { this.focused = true },
      querySelector: function () { return null },
      querySelectorAll: function () { return [] },
      contains: function () { return false }
    }
  }
  return elements[id]
}
global.document = {
  readyState: 'loading',
  documentElement: { lang: 'ru' },
  activeElement: null,
  addEventListener: function () {},
  getElementById: el,
  querySelector: function () { return null },
  querySelectorAll: function () { return [] }
}
const dictionaries = {}
for (const code of ['ru', 'en', 'de', 'es', 'fr', 'pl', 'pt-br']) {
  dictionaries[code] = JSON.parse(fs.readFileSync(path.join(process.argv[3], code + '.json'), 'utf8'))
}
let lang = 'ru'
const ki = {
  t: function (text) {
    if (lang === 'ru') return text
    const current = dictionaries[lang] || {}
    if (Object.prototype.hasOwnProperty.call(current, text)) return current[text]
    if (Object.prototype.hasOwnProperty.call(dictionaries.en, text)) return dictionaries.en[text]
    return text
  }
}
global.window = { ki18n: ki, console: console }
function esc(value) {
  return String(value === null || value === undefined ? '' : value).replace(/[&<>"']/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
  })
}
eval(fs.readFileSync(process.argv[2], 'utf8'))
const P0 = window.P0
const state = P0._state
const builtinNames = ['Стандарт', 'Быстрая смена', 'Спокойная работа', 'События и цепочки', 'Хардкор']
const specs = [
  ['builtin:standard', 'Стандарт', 'Standard', 90],
  ['builtin:quick', 'Быстрая смена', 'Quick shift', 45],
  ['builtin:relaxed', 'Спокойная работа', 'Relaxed work', 150],
  ['builtin:events', 'События и цепочки', 'Events & chaining', 90],
  ['builtin:hardcore', 'Хардкор', 'Hardcore', 30]
]
function baseConfig(offer) {
  return { offer_timeout: offer, active_timeout: 1200, loading_timeout: 45,
    tariff_scale: 1, taxi_damage_limit: 50, harsh_cooldown: 2, pickup_grace: 30,
    pickup_late_fee: 15, events_enabled: 0, multi_stop_enabled: 0, chaining_enabled: 0 }
}
state.roleKnown = true
state.role = 'operator'
state.busy = {}
state.missionsConfig = { taxi_classes: ['passenger'], delivery_classes: ['pickup_van'] }
state.missionPresets = specs.map(function (spec) {
  return { id: spec[0], builtin: true, name: spec[1], name_en: spec[2],
    created_by: 'system', updated_by: 'system', can_delete: false, can_edit: false,
    config: baseConfig(spec[3]), summary: 'Старое описание', summary_en: 'Old summary' }
})
const root = el('mission-preset-cards')
for (const code of ['de', 'es', 'fr', 'pl', 'pt-br']) {
  lang = code
  document.documentElement.lang = code
  P0._renderMissionPresets()
  const html = root.innerHTML
  for (const name of builtinNames) {
    const localized = dictionaries[code][name]
    assert.ok(localized && localized !== name, code + ' missing name ' + name)
    assert.ok(html.includes('>' + esc(localized) + '</h3>'),
      code + ' should render ' + localized + ': ' + html)
    assert.ok(!html.includes('>' + esc(name) + '</h3>'), code + ' still shows Russian ' + name)
  }
  const quickChip = dictionaries[code]['Оффер {n} с'].replace('{n}', '45')
  assert.ok(html.includes(esc(quickChip)), code + ' localized chip expected: ' + quickChip)
  assert.ok(!html.includes('Старое описание'), code + ' must not show server ru summary')
  assert.ok(!html.includes('Old summary'), code + ' must not show server en summary')
}
assert.strictEqual(dictionaries.de['Быстрая смена'], 'Schneller Wechsel')
assert.strictEqual(dictionaries.es['Спокойная работа'], 'Trabajo tranquilo')
assert.strictEqual(dictionaries.fr['События и цепочки'], 'Événements et chaînes')
assert.strictEqual(dictionaries.pl['Стандарт'], 'Standard')
assert.strictEqual(dictionaries['pt-br']['Хардкор'], 'Hardcore')
""", encoding='utf-8')
            result = subprocess.run(
                ['node', str(root / 'run.js'), str(root / 'p0.js'), str(I18N_DIR)],
                capture_output=True, encoding='utf-8', timeout=15)
            self.assertEqual(0, result.returncode, result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'node is required')
    def test_mission_presets_invalid_and_shared_lock_in_node(self):
        source = self.p0.replace(
            'window.P0 = {',
            'window.P0 = {\n'
            '    _renderMissionPresets: p0RenderMissionPresets,\n'
            '    _applyMissionPreset: p0ApplyMissionPreset,\n'
            '    _saveMissionPreset: p0SaveMissionPreset,\n'
            '    _saveMissionsConfig: p0SaveMissionsConfig,\n'
            '    _loadMissionsConfig: p0LoadMissionsConfig,\n'
            '    _deleteMissionPreset: p0DeleteMissionPreset,\n'
            '    _closeConfirm: p0CloseConfirm,', 1)
        self.assertIn('_loadMissionsConfig: p0LoadMissionsConfig', source)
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
      disabled: false, hidden: false, readOnly: false, min: '', max: '', step: '',
      className: '', attrs: {}, dataset: {}, parentElement: null, focused: false,
      classList: {
        _set: {},
        add: function (c) { this._set[c] = true },
        remove: function (c) { delete this._set[c] },
        contains: function (c) { return !!this._set[c] },
        toggle: function (c, on) { if (on) this._set[c] = true; else delete this._set[c] }
      },
      setAttribute: function (k, v) { this.attrs[k] = String(v) },
      removeAttribute: function (k) { delete this.attrs[k] },
      getAttribute: function (k) {
        return this.attrs[k] === undefined ? null : this.attrs[k]
      },
      addEventListener: function () {},
      checkValidity: function () { return true },
      querySelector: function () { return null },
      querySelectorAll: function () { return [] },
      focus: function () { this.focused = true },
      contains: function () { return false }
    }
  }
  return elements[id]
}
function p0ModalIsOpen(node) {
  return !!(node && node.classList && node.classList.contains('is-open'))
}
function p0SetModalOpen(node, open) {
  if (!node || !node.classList) return
  if (open) node.classList.add('is-open')
  else node.classList.remove('is-open')
}
global.p0ModalIsOpen = p0ModalIsOpen
global.p0SetModalOpen = p0SetModalOpen
global.document = {
  readyState: 'loading',
  documentElement: { lang: 'ru' },
  activeElement: null,
  body: {},
  addEventListener: function () {},
  getElementById: el,
  contains: function () { return false },
  querySelector: function () { return null },
  querySelectorAll: function () { return [] }
}
const toasts = []
global.window = {
  console: console,
  p0ModalIsOpen: p0ModalIsOpen,
  p0SetModalOpen: p0SetModalOpen,
  toast: function (message, type) { toasts.push({ message: message, type: type }) }
}
let state = null
let applyCalls = 0
let resolveApply = null
let rejectApply = null
const calls = []
window.api = function (path, options) {
  calls.push({ path: path, options: options })
  if (path.indexOf('/apply') !== -1) {
    applyCalls++
    return new Promise(function (resolve, reject) { resolveApply = resolve; rejectApply = reject })
  }
  if (path.indexOf('/api/p0/missions/presets/') === 0 && options && options.method === 'DELETE') {
    const id = decodeURIComponent(path.slice('/api/p0/missions/presets/'.length))
    state.missionPresets = state.missionPresets.filter(function (item) { return String(item.id) !== id })
    return Promise.resolve({ success: true })
  }
  if (path === '/api/p0/missions/presets') {
    return Promise.resolve({ success: true, presets: state.missionPresets })
  }
  if (path === '/api/p0/missions/config') {
    return Promise.resolve({ config: state.missionsConfig, classes: [], mod_vehicles: [], limits: {} })
  }
  return Promise.reject(new Error('unexpected ' + path))
}
function buttonTag(html, action, id) {
  const marker = 'data-p0-action="' + action + '" data-id="' + id + '"'
  const start = html.indexOf(marker)
  if (start === -1) return ''
  const open = html.lastIndexOf('<button', start)
  const end = html.indexOf('>', start)
  return html.slice(open, end + 1)
}
eval(fs.readFileSync(process.argv[2], 'utf8'))
const P0 = window.P0
state = P0._state
;(async function () {
  state.roleKnown = true
  state.role = 'admin'
  state.busy = {}
  state.missionsClasses = []
  state.missionsModVehicles = []
  state.missionsConfigLimits = {}
  state.missionsConfig = { taxi_classes: ['passenger'], delivery_classes: ['pickup_van'], class_overrides: {} }
  state.missionsConfigDirty = false
  state.appliedMissionPresetId = ''
  state.missionPresets = [
    { id: 'valid-1', name: 'Valid 1', builtin: false, created_by: 'me',
      can_delete: true, can_edit: true, config: { offer_timeout: 90 } },
    { id: 'valid-2', name: 'Valid 2', builtin: false, created_by: 'me',
      can_delete: true, can_edit: true, config: { offer_timeout: 80 } },
    { id: 'broken-1', name: 'Broken', builtin: false, created_by: 'me',
      can_delete: true, can_edit: true, invalid: true, config: { offer_timeout: 70 } }
  ]
  P0._renderMissionPresets()
  const root = el('mission-preset-cards')
  let html = root.innerHTML
  assert.ok(html.includes('Повреждённый конфиг'), html)
  assert.ok(html.includes('data-invalid="1"'), html)
  let invalidApply = buttonTag(html, 'mission-preset-apply', 'broken-1')
  assert.ok(/ disabled>/.test(invalidApply), invalidApply)
  let invalidDelete = buttonTag(html, 'mission-preset-delete', 'broken-1')
  assert.ok(invalidDelete && !/ disabled>/.test(invalidDelete), invalidDelete)
  let validApply = buttonTag(html, 'mission-preset-apply', 'valid-1')
  assert.ok(validApply && !/ disabled>/.test(validApply), validApply)

  state.role = 'viewer'
  P0._renderMissionPresets()
  html = root.innerHTML
  invalidDelete = buttonTag(html, 'mission-preset-delete', 'broken-1')
  assert.ok(invalidDelete && / disabled>/.test(invalidDelete), invalidDelete)
  invalidApply = buttonTag(html, 'mission-preset-apply', 'broken-1')
  assert.ok(/ disabled>/.test(invalidApply), invalidApply)

  state.role = 'admin'
  P0._renderMissionPresets()
  const beforeInvalidApply = calls.length
  await P0._applyMissionPreset('broken-1', el('mission-preset-save'))
  assert.strictEqual(calls.length, beforeInvalidApply, 'invalid preset is not posted')
  assert.strictEqual(el('mission-presets-note').textContent, 'Конфиг повреждён или несовместим')
  assert.strictEqual(el('mission-presets-note').className, 'p0-note is-error')
  assert.strictEqual(toasts[toasts.length - 1].type, 'error')

  const deletePromise = P0._deleteMissionPreset('broken-1', el('mission-preset-save'))
  P0._closeConfirm(true)
  await deletePromise
  assert.ok(calls.some(function (call) {
    return call.path === '/api/p0/missions/presets/broken-1' &&
      call.options && call.options.method === 'DELETE'
  }), 'invalid preset can be deleted by its owner')
  assert.ok(!state.missionPresets.some(function (item) { return item.id === 'broken-1' }))

  state.missionPresets = [
    { id: 'valid-1', name: 'Valid 1', builtin: false, created_by: 'me',
      can_delete: true, can_edit: true, config: { offer_timeout: 90 } },
    { id: 'valid-2', name: 'Valid 2', builtin: false, created_by: 'me',
      can_delete: true, can_edit: true, config: { offer_timeout: 80 } }
  ]
  state.missionsConfigDirty = false
  applyCalls = 0
  P0._renderMissionPresets()
  const first = P0._applyMissionPreset('valid-1', el('mission-preset-save'))
  await Promise.resolve()
  await Promise.resolve()
  assert.strictEqual(applyCalls, 1, 'first apply starts a request')
  assert.strictEqual(state.busy['missions-config'], true)
  const second = P0._applyMissionPreset('valid-2', el('mission-preset-save'))
  const savePreset = P0._saveMissionPreset(el('mission-preset-save'))
  const saveConfig = P0._saveMissionsConfig(el('p0-missions-config-save'))
  const loadConfig = P0._loadMissionsConfig()
  const raced = await Promise.all([second, savePreset, saveConfig, loadConfig])
  assert.deepStrictEqual(raced, [null, null, null, null])
  assert.strictEqual(applyCalls, 1, 'concurrent clicks do not start extra requests')
  assert.strictEqual(state.busy['missions-config'], true, 'lock stays held')
  assert.strictEqual(el('mission-preset-save').disabled, true)
  assert.strictEqual(el('mission-preset-name-input').disabled, true)
  assert.strictEqual(el('p0-missions-config-save').disabled, true)
  assert.strictEqual(el('p0-missions-offer-timeout').disabled, true)
  assert.strictEqual(el('p0-missions-mod-apply').disabled, true)
  assert.strictEqual(el('p0-missions-mod-reset').disabled, true)
  assert.strictEqual(el('p0-missions-mod-close').disabled, true)
  assert.strictEqual(el('p0-missions-mod-cancel').disabled, true)
  html = root.innerHTML
  assert.ok(/ disabled>/.test(buttonTag(html, 'mission-preset-apply', 'valid-1')), html)
  assert.ok(/ disabled>/.test(buttonTag(html, 'mission-preset-delete', 'valid-1')), html)

  rejectApply(Object.assign(new Error('Preset config is invalid'), { status: 422 }))
  await first
  assert.strictEqual(state.busy['missions-config'], undefined, 'lock released after error')
  assert.strictEqual(el('mission-presets-note').textContent, 'Конфиг повреждён или несовместим')
  assert.strictEqual(el('mission-preset-save').disabled, false)
  assert.strictEqual(el('mission-preset-name-input').disabled, false)
  assert.strictEqual(el('p0-missions-config-save').disabled, false)
  assert.strictEqual(el('p0-missions-offer-timeout').disabled, false)
  assert.strictEqual(el('p0-missions-mod-apply').disabled, false)
  assert.strictEqual(el('p0-missions-mod-close').disabled, false)
  assert.strictEqual(el('p0-missions-mod-cancel').disabled, false)
  html = root.innerHTML
  assert.ok(!/ disabled>/.test(buttonTag(html, 'mission-preset-apply', 'valid-1')), html)
  assert.ok(!/ disabled>/.test(buttonTag(html, 'mission-preset-delete', 'valid-1')), html)
  assert.strictEqual(el('p0-missions-config-save').getAttribute('aria-busy'), null)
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
    def test_applied_mission_preset_badge_resets_on_manual_changes_in_node(self):
        source = self.p0.replace(
            'window.P0 = {',
            'window.P0 = {\n'
            '    _renderMissionsConfig: p0RenderMissionsConfig,\n'
            '    _renderMissionPresets: p0RenderMissionPresets,\n'
            '    _onMissionsConfigInput: p0OnMissionsConfigInput,\n'
            '    _setOverride: p0MissionsSetOverride,\n'
            '    _loadMissionsConfig: p0LoadMissionsConfig,\n'
            '    _saveMissionsConfig: p0SaveMissionsConfig,', 1)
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
      disabled: false, hidden: false, readOnly: false, min: '', max: '', step: '',
      className: '', attrs: {}, dataset: {}, parentElement: null, focused: false,
      classList: {
        _set: {},
        add: function (c) { this._set[c] = true },
        remove: function (c) { delete this._set[c] },
        contains: function (c) { return !!this._set[c] },
        toggle: function (c, on) { if (on) this._set[c] = true; else delete this._set[c] }
      },
      setAttribute: function (k, v) { this.attrs[k] = String(v) },
      removeAttribute: function (k) { delete this.attrs[k] },
      getAttribute: function (k) {
        return this.attrs[k] === undefined ? null : this.attrs[k]
      },
      addEventListener: function () {},
      checkValidity: function () { return true },
      querySelector: function () { return null },
      querySelectorAll: function () { return [] },
      focus: function () { this.focused = true },
      contains: function () { return false }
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
  activeElement: null,
  body: {},
  addEventListener: function () {},
  getElementById: el,
  contains: function () { return false },
  querySelector: function () { return null },
  querySelectorAll: function (sel) {
    if (sel.indexOf('data-group="taxi"') !== -1) return selected.taxi
    if (sel.indexOf('data-group="delivery"') !== -1) return selected.delivery
    return []
  }
}
global.window = { console: console, toast: function () {} }
const baseConfig = {
  taxi_classes: ['passenger'], delivery_classes: ['pickup_van'],
  offer_timeout: 90, active_timeout: 1200, tariff_scale: 1,
  taxi_damage_limit: 50, harsh_cooldown: 2, loading_timeout: 45,
  trip_extra_time: 0, rating_window: 100, pickup_grace: 30,
  pickup_late_fee: 15, waiting_free_seconds: 10, waiting_pay_per_sec: 2,
  rating_bonus_max: 10, cargo_weight_bonus_max: 10, events_enabled: 0,
  no_show_chance: 10, address_change_chance: 15, multi_stop_enabled: 0,
  multi_stop_chance: 25, chaining_enabled: 0, class_overrides: {}
}
let state = null
const calls = []
window.api = function (path, options) {
  calls.push({ path: path, options: options })
  if (path === '/api/p0/missions/config') {
    if (options && options.method === 'POST') {
      const body = JSON.parse(options.body)
      return Promise.resolve({
        config: Object.assign({}, baseConfig, body),
        classes: state.missionsClasses,
        mod_vehicles: state.missionsModVehicles,
        limits: state.missionsConfigLimits
      })
    }
    return Promise.resolve({
      config: Object.assign({}, baseConfig, { pickup_grace: 35 }),
      classes: state.missionsClasses,
      mod_vehicles: state.missionsModVehicles,
      limits: state.missionsConfigLimits
    })
  }
  if (path === '/api/p0/missions/presets') {
    return Promise.resolve({ success: true, presets: state.missionPresets })
  }
  return Promise.reject(new Error('unexpected ' + path))
}
eval(fs.readFileSync(process.argv[2], 'utf8'))
const P0 = window.P0
state = P0._state
;(async function () {
  state.roleKnown = true
  state.role = 'admin'
  state.busy = {}
  state.missionsClasses = [{ id: 'truck', label: 'Грузовики' }]
  state.missionsModVehicles = [{ id: 'm1', model: 'Dup', name: 'Dup Van', zip: 'dup.zip',
    detected_class: 'other', detected_label: 'Прочее', override: '', config_count: 1 }]
  state.missionsConfigLimits = {}
  state.missionsModScanError = false
  state.missionsConfig = Object.assign({}, baseConfig)
  state.missionsModOverrides = null
  state.missionsConfigDirty = false
  state.missionPresets = [{ id: 'p1', name: 'Mine', builtin: false, created_by: 'me',
    can_delete: true, config: { offer_timeout: 90 } }]
  state.appliedMissionPresetId = 'p1'
  const root = el('mission-preset-cards')
  P0._renderMissionsConfig()
  P0._renderMissionPresets()
  assert.ok(root.innerHTML.includes('data-applied="1"'), root.innerHTML)
  assert.ok(root.innerHTML.includes('Применён'), root.innerHTML)

  P0._onMissionsConfigInput({
    type: 'input',
    target: {
      tagName: 'INPUT',
      attrs: {},
      closest: function (sel) { return sel === '.p0-missions-config' ? {} : null },
      classList: { contains: function () { return false } },
      getAttribute: function (k) { return this.attrs[k] === undefined ? null : this.attrs[k] },
      setAttribute: function (k, v) { this.attrs[k] = String(v) },
      removeAttribute: function (k) { delete this.attrs[k] }
    }
  })
  assert.strictEqual(state.appliedMissionPresetId, '', 'manual form edit clears applied badge')
  assert.strictEqual(state.missionsConfigDirty, true)
  assert.ok(!root.innerHTML.includes('data-applied="1"'), root.innerHTML)
  assert.ok(!root.innerHTML.includes('Применён'), root.innerHTML)

  state.appliedMissionPresetId = 'p1'
  state.missionsConfigDirty = false
  P0._renderMissionPresets()
  P0._setOverride('Dup', 'truck')
  assert.strictEqual(state.missionsModOverrides.dup, 'truck')
  assert.strictEqual(state.appliedMissionPresetId, '', 'override draft clears applied badge')
  assert.strictEqual(state.missionsConfigDirty, true)
  assert.ok(!root.innerHTML.includes('data-applied="1"'), root.innerHTML)

  state.appliedMissionPresetId = 'p1'
  state.missionsConfigDirty = false
  P0._renderMissionPresets()
  assert.ok(root.innerHTML.includes('data-applied="1"'), root.innerHTML)
  await P0._loadMissionsConfig()
  assert.strictEqual(state.appliedMissionPresetId, '', 'config load clears applied badge')
  assert.ok(!root.innerHTML.includes('data-applied="1"'), root.innerHTML)
  assert.strictEqual(el('p0-missions-pickup-grace').value, '35')

  state.appliedMissionPresetId = 'p1'
  state.missionsConfigDirty = true
  P0._renderMissionPresets()
  assert.ok(root.innerHTML.includes('data-applied="1"'), root.innerHTML)
  await P0._saveMissionsConfig(el('p0-missions-config-save'))
  assert.strictEqual(state.appliedMissionPresetId, '', 'saving settings clears applied badge')
  assert.ok(!root.innerHTML.includes('data-applied="1"'), root.innerHTML)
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
    def test_mod_cards_duplicate_ids_focus_and_modal_locale_in_node(self):
        source = self.p0.replace(
            'window.P0 = {',
            'window.P0 = {\n'
            '    _renderMissionsConfig: p0RenderMissionsConfig,\n'
            '    _openMod: p0OpenMissionsModModal,\n'
            '    _applyMod: p0ApplyMissionsModModal,\n'
            '    _refreshLanguage: p0RefreshMissionsForLanguage,', 1)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'p0.js').write_text(source, encoding='utf-8')
            (root / 'run.js').write_text("""
const fs = require('fs')
const path = require('path')
const assert = require('assert')
const elements = {}
function el(id) {
  if (!elements[id]) {
    elements[id] = {
      id: id, innerHTML: '', textContent: '', value: '', checked: false,
      disabled: false, hidden: false, readOnly: false, min: '', max: '', step: '',
      className: '', attrs: {}, dataset: {}, parentElement: null, focused: false,
      classList: {
        _set: {},
        add: function (c) { this._set[c] = true },
        remove: function (c) { delete this._set[c] },
        contains: function (c) { return !!this._set[c] },
        toggle: function (c, on) { if (on) this._set[c] = true; else delete this._set[c] }
      },
      setAttribute: function (k, v) { this.attrs[k] = String(v) },
      removeAttribute: function (k) { delete this.attrs[k] },
      getAttribute: function (k) {
        return this.attrs[k] === undefined ? null : this.attrs[k]
      },
      addEventListener: function () {},
      checkValidity: function () { return true },
      querySelector: function () { return null },
      querySelectorAll: function () { return [] },
      focus: function () { this.focused = true },
      contains: function () { return false }
    }
  }
  return elements[id]
}
function p0ModalIsOpen(node) {
  return !!(node && node.classList && node.classList.contains('is-open'))
}
function p0SetModalOpen(node, open) {
  if (!node || !node.classList) return
  if (open) node.classList.add('is-open')
  else node.classList.remove('is-open')
}
global.p0ModalIsOpen = p0ModalIsOpen
global.p0SetModalOpen = p0SetModalOpen
let queryAllImpl = function () { return [] }
global.document = {
  readyState: 'loading',
  documentElement: { lang: 'ru' },
  activeElement: null,
  body: {},
  addEventListener: function () {},
  getElementById: el,
  contains: function () { return false },
  querySelector: function () { return null },
  querySelectorAll: function (sel) { return queryAllImpl(sel) }
}
const dictionaries = {}
for (const code of ['ru', 'en', 'de']) {
  dictionaries[code] = JSON.parse(fs.readFileSync(path.join(process.argv[3], code + '.json'), 'utf8'))
}
let lang = 'ru'
const ki = {
  t: function (text) {
    if (lang === 'ru') return text
    const current = dictionaries[lang] || {}
    if (Object.prototype.hasOwnProperty.call(current, text)) return current[text]
    if (Object.prototype.hasOwnProperty.call(dictionaries.en, text)) return dictionaries.en[text]
    return text
  }
}
global.window = {
  console: console,
  p0ModalIsOpen: p0ModalIsOpen,
  p0SetModalOpen: p0SetModalOpen,
  ki18n: ki,
  toast: function () {}
}
eval(fs.readFileSync(process.argv[2], 'utf8'))
const P0 = window.P0
const state = P0._state
state.roleKnown = true
state.role = 'admin'
state.busy = {}
state.missionsClasses = [
  { id: 'bus', label: 'Автобусы' },
  { id: 'truck', label: 'Грузовики' },
  { id: 'passenger', label: 'Легковые' }
]
state.missionsModVehicles = [
  { id: 'zipA::Dup', model: 'Dup', name: 'Alpha', zip: 'zipA.zip',
    detected_class: 'bus', detected_label: 'Автобусы', override: '',
    effective_class: 'bus', effective_label: 'Автобусы', config_count: 1 },
  { id: 'zipB::Dup', model: 'Dup', name: 'Beta', zip: 'zipB.zip',
    detected_class: 'bus', detected_label: 'Автобусы', override: '',
    effective_class: 'bus', effective_label: 'Автобусы', config_count: 2 }
]
state.missionsConfig = {
  taxi_classes: ['passenger'], delivery_classes: ['passenger'],
  offer_timeout: 90, active_timeout: 1200, tariff_scale: 1,
  taxi_damage_limit: 50, harsh_cooldown: 2, loading_timeout: 45,
  trip_extra_time: 0, rating_window: 100, pickup_grace: 30,
  pickup_late_fee: 15, waiting_free_seconds: 10, waiting_pay_per_sec: 2,
  rating_bonus_max: 10, cargo_weight_bonus_max: 10, events_enabled: 0,
  no_show_chance: 10, address_change_chance: 15, multi_stop_enabled: 0,
  multi_stop_chance: 25, chaining_enabled: 0, class_overrides: {}
}
state.missionsConfigLimits = {}
state.missionsConfigDirty = false
state.missionsModOverrides = null
P0._renderMissionsConfig()
const modBox = el('p0-missions-mod-classes')
let cards = modBox.innerHTML
assert.ok(cards.includes('data-p0-mission-mod-open="zipA::Dup"'), cards)
assert.ok(cards.includes('data-p0-mission-mod-open="zipB::Dup"'), cards)
assert.ok(!cards.includes('data-p0-mission-mod-open="Dup"'), cards)

P0._openMod('zipB::Dup')
assert.strictEqual(p0ModalIsOpen(el('p0MissionsModModal')), true)
assert.strictEqual(el('p0-missions-mod-name').textContent, 'Beta')
assert.strictEqual(el('p0-missions-mod-zip').textContent, 'zipB.zip')
const select = el('p0-missions-mod-select')
select.value = 'truck'
P0._applyMod(false)
assert.deepStrictEqual(state.missionsModOverrides, { dup: 'truck' })
assert.strictEqual(p0ModalIsOpen(el('p0MissionsModModal')), false)

P0._openMod('zipB::Dup')
assert.strictEqual(el('p0-missions-mod-name').textContent, 'Beta')
select.value = 'passenger'
lang = 'de'
document.documentElement.lang = 'de'
P0._refreshLanguage()
assert.strictEqual(p0ModalIsOpen(el('p0MissionsModModal')), true)
assert.strictEqual(select.value, 'passenger', 'selected option survives language change')
assert.ok(select.innerHTML.includes(dictionaries.de['Авто (определённый класс)']),
  select.innerHTML)
assert.ok(select.innerHTML.includes(dictionaries.de['Грузовики']), select.innerHTML)
assert.strictEqual(el('p0-missions-mod-detected').textContent, dictionaries.de['Автобусы'])
cards = modBox.innerHTML
const manualBadge = dictionaries.de['Вручную: {value}'].replace('{value}', dictionaries.de['Грузовики'])
assert.ok(cards.includes(manualBadge), cards)
assert.ok(cards.includes(dictionaries.de['Настроить класс для работы'] + ': Beta'), cards)
assert.ok(cards.includes(dictionaries.de['Настроить класс для работы'] + ': Alpha'), cards)

let focusedButton = false
const fakeButton = {
  getAttribute: function (key) {
    return key === 'data-p0-mission-mod-open' ? 'zipB::Dup' : null
  },
  focus: function () { focusedButton = true }
}
const active = {
  closest: function (sel) {
    if (sel !== '[data-p0-mission-mod-open]') return null
    return { getAttribute: function (key) {
      return key === 'data-p0-mission-mod-open' ? 'zipB::Dup' : null
    } }
  }
}
modBox.contains = function (node) { return node === active }
document.activeElement = active
queryAllImpl = function (sel) {
  if (sel === '[data-p0-mission-mod-open]') return [fakeButton]
  return []
}
P0._refreshLanguage()
assert.strictEqual(focusedButton, true, 'focus returns to the same mod open button')
""", encoding='utf-8')
            result = subprocess.run(
                ['node', str(root / 'run.js'), str(root / 'p0.js'), str(I18N_DIR)],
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
                         dictionaries['en']['Grace-период подачи, сек'])
        self.assertEqual('Loading time expired',
                         dictionaries['en']['Время на погрузку/выгрузку истекло'])
        self.assertEqual('Auto: {value}', dictionaries['en']['Авто: {value}'])
        self.assertEqual('Manual: {value}', dictionaries['en']['Вручную: {value}'])
        self.assertEqual('Bus', dictionaries['en']['Автобус'])
        self.assertEqual('Bus damaged', dictionaries['en']['Автобус повреждён'])
        self.assertEqual('Route unavailable', dictionaries['en']['Маршрут недоступен'])
        self.assertEqual('Missed stops', dictionaries['en']['Пропущено остановок'])
        self.assertEqual('Missed stop', dictionaries['en']['Пропущена остановка'])
        bus_values = {
            'ru': 'Автобус',
            'en': 'Bus',
            'de': 'Autobus',
            'es': 'Autobús',
            'fr': 'Autobus',
            'pl': 'Autobus',
            'pt-br': 'Ônibus',
        }
        for code in LOCALES:
            with self.subTest(bus_locale=code):
                self.assertEqual(bus_values[code], dictionaries[code]['Автобус'])
        for code in LOCALES:
            with self.subTest(locale=code):
                self.assertNotIn('Соло-миссии (такси и доставка)', dictionaries[code])
                self.assertNotIn('Дедлайн подачи, сек', dictionaries[code])
                self.assertNotIn('Дополнительное время на подачу (grace), сек', dictionaries[code])
                self.assertIn('Grace-период подачи, сек', dictionaries[code])
                self.assertIn('Есть несохранённые изменения — сначала сохраните настройки.',
                              dictionaries[code])
                self.assertIn('Действует при включённом переключателе «Редкие события».',
                              dictionaries[code])
                self.assertIn('Действует при включённом переключателе «Мульти-стопы».',
                              dictionaries[code])


if __name__ == '__main__':
    unittest.main()
