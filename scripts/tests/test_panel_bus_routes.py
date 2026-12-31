"""Work tab: server-generated bus route library API, markup, JS and i18n."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts.tests.dashboard_fixture import app as dashboard
from scripts.dashboard_assets import read_asset
from dashboard import events_api
from dashboard import p0_core
from dashboard import p0_history


ROOT = Path(__file__).resolve().parents[2]
INDEX_HTML = ROOT / 'dashboard' / 'templates' / 'index.html'
I18N_DIR = ROOT / 'dashboard' / 'static' / 'i18n'
LOCALES = ('ru', 'en', 'de', 'es', 'fr', 'pl', 'pt-br')

NEW_KEYS = (
    'Маршруты автобуса',
    'Очистить все',
    'Сгенерированные сервером автобусные маршруты.',
    'Только просмотр: роли viewer недоступно управление маршрутами.',
    '№',
    '№:',
    'Тип:',
    'Остановки',
    'Остановки:',
    'Использований',
    'Использований:',
    'Линейный',
    'Кольцевой',
    'Сгенерированных маршрутов пока нет',
    'Не удалось загрузить маршруты автобуса',
    'Удалить маршрут?',
    'Маршрут {name} будет удалён с сервера.',
    'Удалить маршрут {name}',
    'Очистить все маршруты?',
    'Будет удалено маршрутов: {count}. Номера линий сохранятся.',
    'Маршрут удалён',
    'Все маршруты очищены',
    'Изменения применятся после перезапуска сервера.',
    'Удаление маршрута',
    'Очистка маршрутов',
    'Загрузка маршрутов',
    'Маршрут не найден',
    'Не удалось отправить команду серверу',
    'Сервер не подтвердил изменение маршрутов',
    'Не удалось прочитать маршруты автобуса',
    'Сервер временно недоступен',
    'Не удалось выполнить действие с маршрутами',
    'Сервер не смог выполнить изменение маршрутов',
    'Удалено маршрутов: {count}.',
    'Операция выполнена, но список не обновился — нажмите «Обновить».',
    'Карт:',
    'Маршрутов:',
    'Кольцевых:',
    'Линейных:',
    'маршрутов',
    'карт',
    '≈ оценка',
    'Остановок:',
)


def route_line(rid=1, map_key='west_coast_usa', line_no=7, kind='linear',
               signature='sig-1', approx=0, created_at=1700000000, uses=2,
               dir_a='Downtown', dist_a=1250.5, eta_a=120,
               stops_a='1.0,2.0,3.0,m,0.0,Central Station;4.0,5.0,6.0,s,250.5,Main Street Park',
               dir_b='Uptown', dist_b=1300.0, eta_b=130,
               stops_b='7.0,8.0,9.0,m,0.0,North End;10.0,11.0,12.0,f,300.0,South End'):
    return '|'.join(str(value) for value in (
        'r', rid, map_key, line_no, kind, signature, approx, created_at, uses,
        dir_a, dist_a, eta_a, stops_a, dir_b, dist_b, eta_b, stops_b))


class BusRoutesApiTests(unittest.TestCase):
    def setUp(self):
        self.db = os.environ['KUNETSKA_DB_PATH']
        self.runtime_dir = os.path.join(
            os.environ['BEAMMP_DIR'], 'Resources', 'Server', 'KunetskaEvents', 'runtime')
        self.path = events_api._bus_routes_path()
        self.assertEqual(os.path.abspath(self.path),
                         os.path.abspath(os.path.join(self.runtime_dir, 'bus_routes.txt')))
        self.ack_path = events_api._bus_routes_ack_path()
        self.assertEqual(os.path.abspath(self.ack_path),
                         os.path.abspath(os.path.join(self.runtime_dir, 'bus_routes_ack.txt')))
        self.original = None
        if os.path.isfile(self.path):
            with open(self.path, 'rb') as handle:
                self.original = handle.read()
        self.original_ack = None
        if os.path.isfile(self.ack_path):
            with open(self.ack_path, 'rb') as handle:
                self.original_ack = handle.read()
        self.addCleanup(self._restore_file)
        self._saved_settings = {}
        self.role_users = {
            'bus_routes_admin': 'admin',
            'bus_routes_operator': 'operator',
            'bus_routes_viewer': 'viewer',
        }
        with p0_core._connect(self.db) as conn:
            for user in self.role_users:
                key = 'role:' + user
                row = conn.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
                self._saved_settings[key] = row['value'] if row else None
            for user, role in self.role_users.items():
                conn.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',
                             ('role:' + user, role))
        self.addCleanup(self._restore_settings)
        self._patchers = [
            mock.patch.object(dashboard, 'local_user_enabled', return_value=True),
            mock.patch.object(dashboard, 'local_user_exists', return_value=False),
            mock.patch.object(p0_history, '_ingest', return_value={'read': 0, 'offset': None}),
            mock.patch.object(p0_history, 'BUS_ROUTES_SYNC_TIMEOUT', 0.06),
            mock.patch.object(p0_history, 'BUS_ROUTES_SYNC_INTERVAL', 0.005),
        ]
        for patcher in self._patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = self._client('bus_routes_admin')

    def _client(self, user):
        client = dashboard.app.test_client()
        with client.session_transaction() as session:
            session['user'] = user
            session['auth_type'] = 'local'
        return client

    def _restore_file(self):
        for path, data in ((self.path, self.original),
                           (self.ack_path, self.original_ack)):
            if data is None:
                try:
                    os.remove(path)
                except OSError:
                    pass
            else:
                os.makedirs(self.runtime_dir, exist_ok=True)
                with open(path, 'wb') as handle:
                    handle.write(data)

    def _restore_settings(self):
        with p0_core._connect(self.db) as conn:
            for key, value in self._saved_settings.items():
                if value is None:
                    conn.execute('DELETE FROM settings WHERE key=?', (key,))
                else:
                    conn.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',
                                 (key, value))

    def _write(self, text):
        os.makedirs(self.runtime_dir, exist_ok=True)
        with open(self.path, 'w', encoding='utf-8', newline='') as handle:
            handle.write(text)

    def _write_atomic(self, text):
        os.makedirs(self.runtime_dir, exist_ok=True)
        temp = self.path + '.server-tmp'
        with open(temp, 'w', encoding='utf-8', newline='') as handle:
            handle.write(text)
        os.replace(temp, self.path)

    def _read_file(self):
        with open(self.path, 'r', encoding='utf-8') as handle:
            return handle.read()

    def _write_ack(self, req, status, removed):
        os.makedirs(self.runtime_dir, exist_ok=True)
        with open(self.ack_path, 'a', encoding='utf-8', newline='') as handle:
            handle.write('%s|%s|%s\n' % (req, status, removed))

    def _read_ack(self):
        with open(self.ack_path, 'r', encoding='utf-8') as handle:
            return handle.read()

    def _parse_delete_cmd(self, command, route_id):
        parts = command.split('|')
        self.assertEqual(3, len(parts), command)
        self.assertEqual('BUS_ROUTE_DELETE', parts[0], command)
        self.assertEqual(str(route_id), parts[1], command)
        self.assertRegex(parts[2], r'^[A-Za-z0-9_-]{1,32}$')
        return parts[2]

    def _parse_clear_cmd(self, command):
        parts = command.split('|')
        self.assertEqual(3, len(parts), command)
        self.assertEqual('BUS_ROUTES_CLEAR', parts[0], command)
        self.assertRegex(parts[1], r'^[A-Za-z0-9_-]{1,32}$')
        self.assertRegex(parts[2], r'^[0-9]+$')
        return parts[1], int(parts[2])

    def _get_routes(self, client=None):
        response = (client or self.client).get('/api/p0/missions/bus-routes')
        self.assertEqual(200, response.status_code, response.get_json())
        payload = response.get_json()
        self.assertIs(True, payload['success'])
        return payload

    def _server_delete_line(self, route_id):
        kept = []
        for line in self._read_file().splitlines():
            if line.startswith('r|'):
                parts = line.split('|', 2)
                if len(parts) > 1 and parts[1].strip() == str(route_id):
                    continue
            kept.append(line)
        self._write_atomic('\n'.join(kept) + ('\n' if kept else ''))

    def _server_clear_routes(self):
        kept = [line for line in self._read_file().splitlines()
                if not line.startswith('r|')]
        self._write_atomic('\n'.join(kept) + ('\n' if kept else ''))

    def test_missing_file_returns_empty_routes(self):
        if os.path.exists(self.path):
            os.remove(self.path)
        payload = self._get_routes()
        self.assertEqual([], payload['routes'])
        self.assertEqual(0, payload['count'])
        self.assertEqual([], payload['maps'])

    def test_get_parses_routes_ring_stops_and_ignores_metadata_and_malformed(self):
        self._write('\r\n'.join([
            'm|west_coast_usa|12',
            'm|italy|3',
            's|42',
            'garbage line',
            route_line(rid=2, map_key='west_coast_usa', line_no=7, uses=5),
            route_line(rid=1, map_key='west_coast_usa', line_no=7, uses=2),
            route_line(rid=5, map_key='italy', line_no=2, kind='ring', approx=1,
                       signature='sig-ring', created_at=1700000100, uses=9,
                       dir_a='Loop A', dir_b='Loop B',
                       stops_a='1.0,2.0,3.0,m,0.0,Central Station;4.0,5.0,6.0,s,250.5,Main Street Park',
                       stops_b='7.0,8.0,9.0,m,0.0,North End'),
            'r|not-enough|fields',
            'r|3|west_coast_usa|1|linear|sig|0|0|1|A|100|10|bad|B|100|10|stop',
            route_line(rid=4, map_key='west_coast_usa', line_no=1000),
            route_line(rid=6, kind='spiral'),
            route_line(rid=7, stops_a='bad-stop'),
            route_line(rid=8, dist_a='nan'),
            route_line(rid=9, approx=2),
        ]) + '\r\n')
        payload = self._get_routes()
        routes = payload['routes']
        self.assertEqual(3, len(routes))
        self.assertEqual([5, 1, 2], [route['id'] for route in routes])
        self.assertEqual(['italy', 'west_coast_usa'], payload['maps'])

        ring = routes[0]
        self.assertEqual(2, ring['line_no'])
        self.assertEqual('2К', ring['route_no'])
        self.assertEqual('ring', ring['kind'])
        self.assertIs(True, ring['approx'])
        self.assertEqual(1700000100, ring['created_at'])
        self.assertEqual(9, ring['uses'])
        self.assertEqual('Loop A', ring['direction_a'])
        self.assertEqual('Loop B', ring['direction_b'])
        self.assertEqual(2, ring['stops_a_count'])
        self.assertEqual(1, ring['stops_b_count'])
        self.assertEqual([{'label': 'Central Station', 'flags': 'm'},
                          {'label': 'Main Street Park', 'flags': 's'}], ring['stops_a'])
        self.assertEqual([{'label': 'North End', 'flags': 'm'}], ring['stops_b'])
        self.assertEqual(['Central Station', 'Main Street Park'], ring['labels_a'])
        self.assertEqual('Central Station', ring['first_a'])
        self.assertEqual('Main Street Park', ring['last_a'])
        self.assertEqual([], ring['via_a'])

        linear = routes[1]
        self.assertEqual(1, linear['id'])
        self.assertEqual('west_coast_usa', linear['map_key'])
        self.assertEqual('7', linear['route_no'])
        self.assertIs(False, linear['approx'])
        self.assertEqual(1250.5, linear['distance_a'])
        self.assertEqual(120.0, linear['eta_a'])
        self.assertEqual(1300.0, linear['distance_b'])
        self.assertEqual(130.0, linear['eta_b'])
        self.assertEqual(2, linear['stops_a_count'])
        self.assertEqual(2, linear['stops_b_count'])
        self.assertEqual(['Central Station', 'Main Street Park'], linear['labels_a'])
        self.assertEqual('Central Station', linear['first_a'])
        self.assertEqual('Main Street Park', linear['last_a'])
        self.assertEqual(['North End', 'South End'], linear['labels_b'])
        self.assertEqual([{'label': 'Central Station', 'flags': 'm'},
                          {'label': 'Main Street Park', 'flags': 's'}], linear['stops_a'])
        self.assertEqual([{'label': 'North End', 'flags': 'm'},
                          {'label': 'South End', 'flags': 'f'}], linear['stops_b'])
        self.assertEqual(2, routes[2]['id'])

    def test_get_accepts_stop_leg_up_to_100000_and_rejects_out_of_range(self):
        self._write('\n'.join([
            route_line(rid=11, map_key='west_coast_usa', line_no=3,
                       stops_a='1.0,2.0,3.0,m,0.0,Start;4.0,5.0,6.0,s,60000.0,Far;'
                               '7.0,8.0,9.0,s,90000.0,Farther;10.0,11.0,12.0,f,100000.0,End',
                       stops_b='1.0,2.0,3.0,m,0.0,Start;4.0,5.0,6.0,f,75000.0,End'),
            route_line(rid=12, stops_a='1.0,2.0,3.0,m,0.0,Start;4.0,5.0,6.0,f,100001.0,TooFar'),
            route_line(rid=13, stops_a='1.0,2.0,3.0,m,0.0,Start;4.0,5.0,6.0,f,-1.0,Negative'),
        ]) + '\n')
        loaded = events_api.load_bus_routes()
        self.assertEqual([11], [route['id'] for route in loaded])
        self.assertEqual(4, loaded[0]['stops_a_count'])
        self.assertEqual(2, loaded[0]['stops_b_count'])
        payload = self._get_routes()
        self.assertEqual([11], [route['id'] for route in payload['routes']])
        self.assertEqual(4, payload['routes'][0]['stops_a_count'])
        self.assertEqual(['Start', 'Far', 'Farther', 'End'],
                         payload['routes'][0]['labels_a'])

    def test_get_ignores_current_and_legacy_s_metadata(self):
        self._write('\n'.join([
            'm|italy|3',
            's|42',
            's|43|1700000000',
            route_line(rid=1, map_key='italy'),
        ]) + '\n')
        payload = self._get_routes()
        self.assertEqual([1], [route['id'] for route in payload['routes']])
        content = self._read_file()
        self.assertIn('s|42', content)
        self.assertIn('s|43|1700000000', content)

    def test_get_survives_invalid_utf8_and_returns_more_than_300_routes(self):
        os.makedirs(self.runtime_dir, exist_ok=True)
        with open(self.path, 'wb') as handle:
            handle.write(b'\xff\xfe broken\n')
            handle.write((route_line(rid=1) + '\n').encode('utf-8'))
        self.assertEqual([1], [route['id'] for route in self._get_routes()['routes']])

        lines = []
        for index in range(1, 351):
            map_key = 'map_a' if index <= 180 else 'map_b'
            line_no = index if index <= 180 else index - 180
            lines.append(route_line(rid=index, map_key=map_key, line_no=line_no,
                                    signature='sig-%d' % index))
        self._write('\n'.join(lines) + '\n')
        payload = self._get_routes()
        self.assertEqual(350, len(payload['routes']))
        self.assertEqual(350, payload['count'])
        self.assertEqual(1, payload['routes'][0]['id'])
        self.assertEqual(180, payload['routes'][179]['id'])
        self.assertEqual(181, payload['routes'][180]['id'])
        self.assertEqual(['map_a', 'map_b'], payload['maps'])

    def test_get_read_error_returns_503_not_empty(self):
        with mock.patch.object(events_api, '_read_bus_route_lines',
                               side_effect=PermissionError('denied')):
            response = self.client.get('/api/p0/missions/bus-routes')
        self.assertEqual(503, response.status_code, response.get_json())
        payload = response.get_json()
        self.assertIs(False, payload['success'])
        self.assertEqual('bus_routes_read_failed', payload['code'])

    def test_delete_one_sends_req_command_and_ack_confirms(self):
        self._write('\n'.join([
            'm|west_coast_usa|12',
            'm|italy|3',
            's|42',
            route_line(rid=1),
            route_line(rid=2, line_no=8),
            route_line(rid=3, line_no=9, map_key='italy'),
            'garbage',
        ]) + '\n')

        def fake_send(command):
            req = self._parse_delete_cmd(command, 2)
            self._server_delete_line(2)
            self._write_ack(req, 'ok', 1)
            return True

        with mock.patch.object(events_api, 'send_events_cmd', side_effect=fake_send) as send, \
                mock.patch.object(dashboard, '_atomic_write_text') as panel_write:
            response = self.client.delete('/api/p0/missions/bus-routes/2')
        self.assertEqual(200, response.status_code, response.get_json())
        payload = response.get_json()
        self.assertIs(True, payload['success'])
        self.assertIs(True, payload['ok'])
        self.assertEqual(2, payload['id'])
        self.assertEqual([3, 1], [route['id'] for route in payload['routes']])
        self.assertEqual(2, payload['count'])
        self.assertNotIn('reload', payload)
        self.assertEqual(1, send.call_count)
        req = self._parse_delete_cmd(send.call_args[0][0], 2)
        self.assertIn(req + '|ok|1', self._read_ack())
        panel_write.assert_not_called()

        content = self._read_file()
        lines = content.splitlines()
        self.assertEqual(['m|west_coast_usa|12', 'm|italy|3', 's|42'], lines[:3])
        self.assertNotIn(route_line(rid=2, line_no=8), lines)
        self.assertIn(route_line(rid=1), lines)
        self.assertIn(route_line(rid=3, line_no=9, map_key='italy'), lines)
        self.assertEqual([3, 1], [route['id'] for route in self._get_routes()['routes']])

        with p0_core._connect(self.db) as conn:
            row = conn.execute(
                "SELECT detail FROM audit WHERE action='missions.bus_route.delete' "
                'ORDER BY id DESC LIMIT 1').fetchone()
        self.assertIsNotNone(row)
        self.assertIn('"id":2', row['detail'])

    def test_delete_one_ack_missing_returns_404(self):
        original = 'm|west_coast_usa|12\ns|42\n' + route_line(rid=1) + '\n'
        self._write(original)

        def fake_send(command):
            req = self._parse_delete_cmd(command, 1)
            self._write_ack(req, 'missing', 0)
            return True

        with mock.patch.object(events_api, 'send_events_cmd', side_effect=fake_send) as send:
            response = self.client.delete('/api/p0/missions/bus-routes/1')
        self.assertEqual(404, response.status_code, response.get_json())
        payload = response.get_json()
        self.assertIs(False, payload['success'])
        self.assertEqual(1, send.call_count)
        self.assertEqual(original, self._read_file())

    def test_delete_one_ack_error_returns_503_apply_failed(self):
        original = 'm|west_coast_usa|12\ns|42\n' + route_line(rid=1) + '\n'
        self._write(original)

        def fake_send(command):
            req = self._parse_delete_cmd(command, 1)
            self._write_ack(req, 'error', 0)
            return True

        with mock.patch.object(events_api, 'send_events_cmd', side_effect=fake_send):
            response = self.client.delete('/api/p0/missions/bus-routes/1')
        self.assertEqual(503, response.status_code, response.get_json())
        payload = response.get_json()
        self.assertIs(False, payload['success'])
        self.assertEqual('bus_routes_apply_failed', payload['code'])
        self.assertEqual(original, self._read_file())

    def test_delete_one_command_failure_returns_503_without_writing(self):
        original = 'm|west_coast_usa|12\n' + route_line(rid=1) + '\n'
        self._write(original)
        for result in (False, RuntimeError('cmd failed')):
            with self.subTest(result=result):
                kwargs = {'return_value': False} if result is False else {'side_effect': result}
                with mock.patch.object(events_api, 'send_events_cmd', **kwargs) as send, \
                        mock.patch.object(dashboard, '_atomic_write_text') as panel_write:
                    response = self.client.delete('/api/p0/missions/bus-routes/1')
                self.assertEqual(503, response.status_code, response.get_json())
                payload = response.get_json()
                self.assertIs(False, payload['success'])
                self.assertEqual('bus_routes_cmd_failed', payload['code'])
                self.assertEqual(original, self._read_file())
                self.assertEqual(1, send.call_count)
                self._parse_delete_cmd(send.call_args[0][0], 1)
                panel_write.assert_not_called()

    def test_delete_one_timeout_without_ack_returns_503(self):
        original = 'm|west_coast_usa|12\n' + route_line(rid=1) + '\n'
        self._write(original)
        with mock.patch.object(events_api, 'send_events_cmd', return_value=True) as send, \
                mock.patch.object(dashboard, '_atomic_write_text') as panel_write:
            response = self.client.delete('/api/p0/missions/bus-routes/1')
        self.assertEqual(503, response.status_code, response.get_json())
        payload = response.get_json()
        self.assertIs(False, payload['success'])
        self.assertEqual('bus_routes_sync_timeout', payload['code'])
        self.assertEqual(original, self._read_file())
        self.assertEqual(1, send.call_count)
        self._parse_delete_cmd(send.call_args[0][0], 1)
        panel_write.assert_not_called()

    def test_delete_one_foreign_ack_and_file_change_are_not_confirmation(self):
        original = 'm|west_coast_usa|12\n' + route_line(rid=1) + '\n'
        self._write(original)

        def fake_send(command):
            self._parse_delete_cmd(command, 1)
            self._server_delete_line(1)
            self._write_ack('someone-else', 'ok', 1)
            return True

        with mock.patch.object(events_api, 'send_events_cmd', side_effect=fake_send):
            response = self.client.delete('/api/p0/missions/bus-routes/1')
        self.assertEqual(503, response.status_code, response.get_json())
        self.assertEqual('bus_routes_sync_timeout', response.get_json()['code'])

    def test_delete_one_unknown_or_missing_returns_404_without_command(self):
        self._write('m|west_coast_usa|12\n' + route_line(rid=1) + '\n')
        before = self._read_file()
        with mock.patch.object(events_api, 'send_events_cmd', return_value=True) as send:
            response = self.client.delete('/api/p0/missions/bus-routes/99')
            self.assertEqual(404, response.status_code, response.get_json())
            self.assertIs(False, response.get_json()['success'])
            self.assertEqual(before, self._read_file())
            os.remove(self.path)
            response = self.client.delete('/api/p0/missions/bus-routes/1')
            self.assertEqual(404, response.status_code, response.get_json())
            send.assert_not_called()

    def test_delete_one_read_error_returns_503(self):
        with mock.patch.object(events_api, '_read_bus_route_lines',
                               side_effect=PermissionError('denied')), \
                mock.patch.object(events_api, 'send_events_cmd', return_value=True) as send:
            response = self.client.delete('/api/p0/missions/bus-routes/1')
        self.assertEqual(503, response.status_code, response.get_json())
        self.assertEqual('bus_routes_read_failed', response.get_json()['code'])
        send.assert_not_called()

    def test_delete_all_uses_snapshot_ack_and_returns_new_routes(self):
        self._write('\n'.join([
            'm|west_coast_usa|12',
            'm|italy|3',
            's|42',
            route_line(rid=1),
            route_line(rid=2, line_no=8),
        ]) + '\n')

        def fake_send(command):
            req, snapshot = self._parse_clear_cmd(command)
            self.assertEqual(2, snapshot)
            # A player creates route 3 after the snapshot: the server keeps it.
            self._write_atomic('\n'.join([
                'm|west_coast_usa|12',
                'm|italy|3',
                's|42',
                route_line(rid=3, line_no=10),
            ]) + '\n')
            self._write_ack(req, 'ok', 2)
            return True

        with mock.patch.object(events_api, 'send_events_cmd', side_effect=fake_send) as send, \
                mock.patch.object(dashboard, '_atomic_write_text') as panel_write:
            response = self.client.delete('/api/p0/missions/bus-routes')
        self.assertEqual(200, response.status_code, response.get_json())
        payload = response.get_json()
        self.assertIs(True, payload['success'])
        self.assertIs(True, payload['ok'])
        self.assertEqual([3], [route['id'] for route in payload['routes']])
        self.assertEqual(1, payload['count'])
        self.assertEqual(2, payload['removed'])
        self.assertEqual(1, send.call_count)
        req, snapshot = self._parse_clear_cmd(send.call_args[0][0])
        self.assertEqual(2, snapshot)
        self.assertIn(req + '|ok|2', self._read_ack())
        panel_write.assert_not_called()
        content = self._read_file()
        self.assertIn('m|west_coast_usa|12', content)
        self.assertIn('m|italy|3', content)
        self.assertIn('s|42', content)
        self.assertIn(route_line(rid=3, line_no=10), content)
        self.assertNotIn(route_line(rid=1), content)
        self.assertNotIn(route_line(rid=2, line_no=8), content)
        self.assertEqual([3], [route['id'] for route in self._get_routes()['routes']])
        with p0_core._connect(self.db) as conn:
            row = conn.execute(
                "SELECT detail FROM audit WHERE action='missions.bus_routes.clear' "
                'ORDER BY id DESC LIMIT 1').fetchone()
        self.assertIsNotNone(row)
        self.assertIn('"removed":2', row['detail'])

    def test_delete_all_uses_explicit_smaller_snapshot_and_keeps_newer_routes(self):
        self._write('\n'.join([
            'm|west_coast_usa|12',
            's|42',
            route_line(rid=1),
            route_line(rid=2, line_no=8),
            route_line(rid=3, line_no=9),
        ]) + '\n')

        def fake_send(command):
            req, snapshot = self._parse_clear_cmd(command)
            self.assertEqual(2, snapshot)
            kept = []
            for line in self._read_file().splitlines():
                if line.startswith('r|'):
                    parts = line.split('|', 2)
                    if len(parts) > 1 and parts[1].strip().isdigit() \
                            and int(parts[1].strip()) <= snapshot:
                        continue
                kept.append(line)
            self._write_atomic('\n'.join(kept) + ('\n' if kept else ''))
            self._write_ack(req, 'ok', 2)
            return True

        audit_actions = []

        def record_audit(conn, username, action, detail):
            audit_actions.append((action, detail))
            return original_audit(conn, username, action, detail)

        original_audit = p0_core._audit
        with mock.patch.object(events_api, 'send_events_cmd', side_effect=fake_send), \
                mock.patch.object(p0_core, '_audit', side_effect=record_audit):
            response = self.client.delete(
                '/api/p0/missions/bus-routes?snapshot_max_id=2')
        self.assertEqual(200, response.status_code, response.get_json())
        payload = response.get_json()
        self.assertIs(True, payload['success'])
        self.assertIs(True, payload['ok'])
        self.assertEqual([3], [route['id'] for route in payload['routes']])
        self.assertEqual(1, payload['count'])
        self.assertEqual(2, payload['removed'])
        content = self._read_file()
        self.assertIn(route_line(rid=3, line_no=9), content)
        self.assertNotIn(route_line(rid=1), content)
        self.assertNotIn(route_line(rid=2, line_no=8), content)
        requested = [detail for action, detail in audit_actions
                     if action == 'missions.bus_routes.clear.requested']
        self.assertTrue(requested)
        self.assertEqual(2, requested[-1]['snapshot_max_id'])

    def test_delete_all_clamps_larger_snapshot_and_falls_back_on_invalid(self):
        original = 'm|italy|3\n' + route_line(rid=1, map_key='italy') + '\n' + \
            route_line(rid=2, map_key='italy', line_no=2) + '\n'
        for query, expected_snapshot in (
            ('?snapshot_max_id=99', 2),
            ('?snapshot_max_id=abc', 2),
            ('?snapshot_max_id=0', 2),
        ):
            with self.subTest(query=query):
                self._write(original)
                if os.path.exists(self.ack_path):
                    os.remove(self.ack_path)
                seen = {}

                def fake_send(command):
                    req, snapshot = self._parse_clear_cmd(command)
                    seen['snapshot'] = snapshot
                    self._server_clear_routes()
                    self._write_ack(req, 'ok', 2)
                    return True

                with mock.patch.object(events_api, 'send_events_cmd', side_effect=fake_send):
                    response = self.client.delete('/api/p0/missions/bus-routes' + query)
                self.assertEqual(200, response.status_code, response.get_json())
                self.assertEqual(expected_snapshot, seen['snapshot'])
                self.assertEqual([], response.get_json()['routes'])
                self.assertEqual(2, response.get_json()['removed'])

    def test_delete_all_plain_clear_writes_ack_and_keeps_metadata(self):
        self._write('\n'.join([
            'm|west_coast_usa|12',
            's|42',
            route_line(rid=1),
            route_line(rid=2, line_no=8),
        ]) + '\n')

        def fake_send(command):
            req, snapshot = self._parse_clear_cmd(command)
            self.assertEqual(2, snapshot)
            self._server_clear_routes()
            self._write_ack(req, 'ok', 2)
            return True

        with mock.patch.object(events_api, 'send_events_cmd', side_effect=fake_send):
            response = self.client.delete('/api/p0/missions/bus-routes')
        self.assertEqual(200, response.status_code, response.get_json())
        payload = response.get_json()
        self.assertIs(True, payload['ok'])
        self.assertEqual([], payload['routes'])
        self.assertEqual(0, payload['count'])
        self.assertEqual(2, payload['removed'])
        self.assertEqual('m|west_coast_usa|12\ns|42\n', self._read_file())

    def test_delete_all_empty_or_missing_returns_200_with_zero_removed(self):
        with mock.patch.object(events_api, 'send_events_cmd', return_value=True) as send:
            if os.path.exists(self.path):
                os.remove(self.path)
            response = self.client.delete('/api/p0/missions/bus-routes')
            self.assertEqual(200, response.status_code, response.get_json())
            payload = response.get_json()
            self.assertIs(True, payload['success'])
            self.assertIs(True, payload['ok'])
            self.assertEqual([], payload['routes'])
            self.assertEqual(0, payload['removed'])
            self._write('m|italy|3\ns|42\n')
            response = self.client.delete('/api/p0/missions/bus-routes')
            self.assertEqual(200, response.status_code, response.get_json())
            self.assertEqual(0, response.get_json()['removed'])
            send.assert_not_called()

    def test_delete_all_command_failure_and_timeout_return_503(self):
        original = 'm|italy|3\n' + route_line(rid=1, map_key='italy') + '\n'
        self._write(original)
        with mock.patch.object(events_api, 'send_events_cmd', return_value=False) as send:
            response = self.client.delete('/api/p0/missions/bus-routes')
        self.assertEqual(503, response.status_code, response.get_json())
        self.assertEqual('bus_routes_cmd_failed', response.get_json()['code'])
        self.assertEqual(original, self._read_file())
        self.assertEqual(1, send.call_count)
        req, snapshot = self._parse_clear_cmd(send.call_args[0][0])
        self.assertEqual(1, snapshot)

        with mock.patch.object(events_api, 'send_events_cmd', return_value=True) as send:
            response = self.client.delete('/api/p0/missions/bus-routes')
        self.assertEqual(503, response.status_code, response.get_json())
        self.assertEqual('bus_routes_sync_timeout', response.get_json()['code'])
        self.assertEqual(original, self._read_file())
        self.assertEqual(1, send.call_count)
        self._parse_clear_cmd(send.call_args[0][0])

    def test_delete_all_ack_error_or_missing_returns_503_apply_failed(self):
        original = 'm|italy|3\ns|42\n' + route_line(rid=1, map_key='italy') + '\n'
        for status in ('error', 'missing'):
            with self.subTest(status=status):
                self._write(original)
                if os.path.exists(self.ack_path):
                    os.remove(self.ack_path)

                def fake_send(command, ack_status=status):
                    req, snapshot = self._parse_clear_cmd(command)
                    self.assertEqual(1, snapshot)
                    self._write_ack(req, ack_status, 0)
                    return True

                with mock.patch.object(events_api, 'send_events_cmd', side_effect=fake_send):
                    response = self.client.delete('/api/p0/missions/bus-routes')
                self.assertEqual(503, response.status_code, response.get_json())
                payload = response.get_json()
                self.assertIs(False, payload['success'])
                self.assertEqual('bus_routes_apply_failed', payload['code'])
                self.assertEqual(original, self._read_file())

    def test_delete_all_read_error_returns_503(self):
        with mock.patch.object(events_api, '_read_bus_route_lines',
                               side_effect=PermissionError('denied')), \
                mock.patch.object(events_api, 'send_events_cmd', return_value=True) as send:
            response = self.client.delete('/api/p0/missions/bus-routes')
        self.assertEqual(503, response.status_code, response.get_json())
        self.assertEqual('bus_routes_read_failed', response.get_json()['code'])
        send.assert_not_called()

    def test_delete_audit_intent_failure_blocks_command_and_write(self):
        original = 'm|west_coast_usa|12\ns|42\n' + route_line(rid=1) + '\n'
        self._write(original)
        with mock.patch.object(p0_core, '_audit', side_effect=RuntimeError('audit down')), \
                mock.patch.object(events_api, 'send_events_cmd', return_value=True) as send, \
                mock.patch.object(dashboard.app.logger, 'warning') as warn:
            response = self.client.delete('/api/p0/missions/bus-routes/1')
        self.assertEqual(503, response.status_code, response.get_json())
        payload = response.get_json()
        self.assertIs(False, payload['success'])
        self.assertEqual('bus_routes_audit_failed', payload['code'])
        send.assert_not_called()
        self.assertEqual(original, self._read_file())
        self.assertTrue(warn.called)

    def test_clear_audit_intent_failure_blocks_command_and_write(self):
        original = 'm|italy|3\ns|42\n' + route_line(rid=1, map_key='italy') + '\n'
        self._write(original)
        with mock.patch.object(p0_core, '_audit', side_effect=RuntimeError('audit down')), \
                mock.patch.object(events_api, 'send_events_cmd', return_value=True) as send, \
                mock.patch.object(dashboard.app.logger, 'warning') as warn:
            response = self.client.delete('/api/p0/missions/bus-routes')
        self.assertEqual(503, response.status_code, response.get_json())
        payload = response.get_json()
        self.assertIs(False, payload['success'])
        self.assertEqual('bus_routes_audit_failed', payload['code'])
        send.assert_not_called()
        self.assertEqual(original, self._read_file())
        self.assertTrue(warn.called)

    def test_delete_final_audit_failure_still_returns_success(self):
        self._write('\n'.join([
            'm|west_coast_usa|12',
            's|42',
            route_line(rid=1),
            route_line(rid=2, line_no=8),
        ]) + '\n')
        original_audit = p0_core._audit
        actions = []

        def flaky_audit(conn, username, action, detail):
            actions.append(action)
            if action == 'missions.bus_route.delete':
                raise RuntimeError('final audit down')
            return original_audit(conn, username, action, detail)

        def fake_send(command):
            req = self._parse_delete_cmd(command, 1)
            self._server_delete_line(1)
            self._write_ack(req, 'ok', 1)
            return True

        with mock.patch.object(p0_core, '_audit', side_effect=flaky_audit), \
                mock.patch.object(events_api, 'send_events_cmd', side_effect=fake_send), \
                mock.patch.object(dashboard.app.logger, 'warning') as warn:
            response = self.client.delete('/api/p0/missions/bus-routes/1')
        self.assertEqual(200, response.status_code, response.get_json())
        payload = response.get_json()
        self.assertIs(True, payload['success'])
        self.assertIs(True, payload['ok'])
        self.assertEqual([2], [route['id'] for route in payload['routes']])
        self.assertIn('missions.bus_route.delete.requested', actions)
        self.assertIn('missions.bus_route.delete', actions)
        content = self._read_file()
        self.assertNotIn(route_line(rid=1), content)
        self.assertIn('s|42', content)
        self.assertTrue(warn.called)

    def test_clear_final_audit_failure_still_returns_success(self):
        self._write('m|italy|3\ns|42\n' + route_line(rid=1, map_key='italy') + '\n')
        original_audit = p0_core._audit
        actions = []

        def flaky_audit(conn, username, action, detail):
            actions.append(action)
            if action == 'missions.bus_routes.clear':
                raise RuntimeError('final audit down')
            return original_audit(conn, username, action, detail)

        def fake_send(command):
            req, snapshot = self._parse_clear_cmd(command)
            self.assertEqual(1, snapshot)
            self._server_clear_routes()
            self._write_ack(req, 'ok', 1)
            return True

        with mock.patch.object(p0_core, '_audit', side_effect=flaky_audit), \
                mock.patch.object(events_api, 'send_events_cmd', side_effect=fake_send), \
                mock.patch.object(dashboard.app.logger, 'warning') as warn:
            response = self.client.delete('/api/p0/missions/bus-routes')
        self.assertEqual(200, response.status_code, response.get_json())
        payload = response.get_json()
        self.assertIs(True, payload['success'])
        self.assertIs(True, payload['ok'])
        self.assertEqual([], payload['routes'])
        self.assertEqual(1, payload['removed'])
        self.assertIn('missions.bus_routes.clear.requested', actions)
        self.assertIn('missions.bus_routes.clear', actions)
        self.assertEqual('m|italy|3\ns|42\n', self._read_file())
        self.assertTrue(warn.called)

    def test_delete_refresh_failure_after_ack_still_audits_and_returns_200(self):
        self._write('m|west_coast_usa|12\ns|42\n' + route_line(rid=1) + '\n')
        real_load = events_api.load_bus_routes
        loads = {'count': 0}

        def flaky_load():
            loads['count'] += 1
            if loads['count'] == 1:
                return real_load()
            raise PermissionError('denied')

        original_audit = p0_core._audit
        actions = []

        def record_audit(conn, username, action, detail):
            actions.append(action)
            return original_audit(conn, username, action, detail)

        def fake_send(command):
            req = self._parse_delete_cmd(command, 1)
            self._write_ack(req, 'ok', 1)
            return True

        with mock.patch.object(events_api, 'load_bus_routes', side_effect=flaky_load), \
                mock.patch.object(events_api, 'send_events_cmd', side_effect=fake_send), \
                mock.patch.object(p0_core, '_audit', side_effect=record_audit):
            response = self.client.delete('/api/p0/missions/bus-routes/1')
        self.assertEqual(200, response.status_code, response.get_json())
        payload = response.get_json()
        self.assertIs(True, payload['success'])
        self.assertIs(True, payload['ok'])
        self.assertEqual(1, payload['id'])
        self.assertIsNone(payload['routes'])
        self.assertIs(True, payload['refresh_failed'])
        self.assertIn('missions.bus_route.delete.requested', actions)
        self.assertIn('missions.bus_route.delete', actions)

    def test_clear_refresh_failure_after_ack_still_audits_and_returns_200(self):
        self._write('m|italy|3\ns|42\n' + route_line(rid=1, map_key='italy') + '\n')
        real_load = events_api.load_bus_routes
        loads = {'count': 0}

        def flaky_load():
            loads['count'] += 1
            if loads['count'] == 1:
                return real_load()
            raise PermissionError('denied')

        original_audit = p0_core._audit
        actions = []

        def record_audit(conn, username, action, detail):
            actions.append(action)
            return original_audit(conn, username, action, detail)

        def fake_send(command):
            req, snapshot = self._parse_clear_cmd(command)
            self.assertEqual(1, snapshot)
            self._write_ack(req, 'ok', 1)
            return True

        with mock.patch.object(events_api, 'load_bus_routes', side_effect=flaky_load), \
                mock.patch.object(events_api, 'send_events_cmd', side_effect=fake_send), \
                mock.patch.object(p0_core, '_audit', side_effect=record_audit):
            response = self.client.delete('/api/p0/missions/bus-routes')
        self.assertEqual(200, response.status_code, response.get_json())
        payload = response.get_json()
        self.assertIs(True, payload['success'])
        self.assertIs(True, payload['ok'])
        self.assertEqual(1, payload['removed'])
        self.assertIsNone(payload['routes'])
        self.assertIs(True, payload['refresh_failed'])
        self.assertIn('missions.bus_routes.clear.requested', actions)
        self.assertIn('missions.bus_routes.clear', actions)

    def test_roles_viewer_reads_but_cannot_mutate(self):
        self._write('m|west_coast_usa|12\n' + route_line(rid=1) + '\n')
        anonymous = dashboard.app.test_client()
        self.assertEqual(401, anonymous.get('/api/p0/missions/bus-routes').status_code)
        self.assertEqual(401, anonymous.delete('/api/p0/missions/bus-routes/1').status_code)
        self.assertEqual(401, anonymous.delete('/api/p0/missions/bus-routes').status_code)

        viewer = self._client('bus_routes_viewer')
        self.assertEqual(1, len(self._get_routes(viewer)['routes']))
        with mock.patch.object(events_api, 'send_events_cmd', return_value=True) as send:
            response = viewer.delete('/api/p0/missions/bus-routes/1')
            self.assertEqual(403, response.status_code, response.get_json())
            response = viewer.delete('/api/p0/missions/bus-routes')
            self.assertEqual(403, response.status_code, response.get_json())
            send.assert_not_called()
        self.assertIn(route_line(rid=1), self._read_file())

        operator = self._client('bus_routes_operator')

        def fake_send(command):
            req = self._parse_delete_cmd(command, 1)
            self._server_delete_line(1)
            self._write_ack(req, 'ok', 1)
            return True

        with mock.patch.object(events_api, 'send_events_cmd', side_effect=fake_send):
            response = operator.delete('/api/p0/missions/bus-routes/1')
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertIs(True, response.get_json()['ok'])


class BusRoutesUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = INDEX_HTML.read_text(encoding='utf-8')
        cls.p0 = read_asset('js/p0.js')
        cls.css = read_asset('css/p0.css')
        cls.history_src = (ROOT / 'dashboard' / 'p0_history.py').read_text(encoding='utf-8')
        cls.events_src = (ROOT / 'dashboard' / 'events_api.py').read_text(encoding='utf-8')
        start = cls.html.index('<section id="pane-missions"')
        settings_start = cls.html.index('<section id="pane-mission-settings"', start)
        cls.pane = cls.html[start:settings_start]

    def test_markup_card_controls_and_columns(self):
        self.assertIn('<details class="card ev-tracks-card" id="p0-bus-routes-card" open>',
                      self.pane)
        self.assertIn('<summary class="ev-tracks-fold-head">', self.pane)
        self.assertIn('id="p0-bus-routes-fold-meta"', self.pane)
        self.assertIn('class="ev-tracks-fold-body"', self.pane)
        self.assertIn('ev-tracks-tools-row', self.pane)
        self.assertIn('ev-tracks-summary', self.pane)
        self.assertIn('class="ev-tracks-list"', self.pane)
        self.assertIn('id="p0-bus-routes-refresh"', self.pane)
        self.assertIn('id="p0-bus-routes-clear"', self.pane)
        self.assertIn('data-p0-min-role="operator"', self.pane)
        self.assertIn('id="p0-bus-routes-body"', self.pane)
        self.assertIn('id="p0-bus-routes-readonly"', self.pane)
        self.assertIn('id="p0-bus-routes-note"', self.pane)
        for label in ('Маршруты автобуса', 'Очистить все', 'Карт:', 'Маршрутов:',
                      'Кольцевых:', 'Линейных:'):
            with self.subTest(label=label):
                self.assertIn(label, self.pane)
        self.assertIn('data-i18n="Маршруты автобуса"', self.pane)
        self.assertIn('data-i18n="Очистить все"', self.pane)
        card_start = self.pane.index(
            '<details class="card ev-tracks-card" id="p0-bus-routes-card"')
        self.assertNotIn('<table', self.pane[card_start:])
        self.assertIn('.p0-bus-route-stops', self.css)
        self.assertIn('#pane-missions .ev-track-icon-btn', self.css)

    def test_new_keys_exist_in_all_locales(self):
        dictionaries = {}
        for code in LOCALES:
            dictionaries[code] = json.loads(
                (I18N_DIR / (code + '.json')).read_text(encoding='utf-8'))
        for key in NEW_KEYS:
            for code in LOCALES:
                with self.subTest(locale=code, key=key):
                    value = dictionaries[code].get(key)
                    self.assertIsInstance(value, str)
                    self.assertTrue(value.strip())

    def test_backend_uses_server_commands_without_direct_writes(self):
        self.assertNotIn('BUS_ROUTES_RELOAD', self.history_src)
        self.assertNotIn('BUS_ROUTES_RELOAD', self.events_src)
        self.assertNotIn('def remove_bus_route', self.events_src)
        self.assertNotIn('def clear_bus_routes', self.events_src)
        self.assertNotIn('_write_bus_route_lines', self.events_src)
        self.assertIn('BUS_ROUTE_DELETE|', self.history_src)
        self.assertIn('BUS_ROUTES_CLEAR|', self.history_src)
        self.assertIn('BUS_ROUTES_SYNC_TIMEOUT', self.history_src)
        self.assertIn('BUS_ROUTES_SYNC_INTERVAL', self.history_src)
        self.assertIn('missions.bus_route.delete.requested', self.history_src)
        self.assertIn('missions.bus_routes.clear.requested', self.history_src)
        self.assertIn('bus_routes_audit_failed', self.history_src)
        self.assertIn('bus_routes_cmd_failed', self.history_src)
        self.assertIn('bus_routes_sync_timeout', self.history_src)
        self.assertIn('bus_routes_read_failed', self.history_src)
        self.assertIn('bus_routes_apply_failed', self.history_src)
        self.assertIn('snapshot_max_id', self.history_src)
        self.assertIn('refresh_failed', self.history_src)
        self.assertIn('secrets.token_hex', self.history_src)
        self.assertIn('BUS_ROUTE_DELETE|%d|%s', self.history_src)
        self.assertIn('BUS_ROUTES_CLEAR|%s|%d', self.history_src)
        self.assertIn('bus_routes_ack.txt', self.events_src)
        self.assertIn('load_bus_route_ack', self.events_src)

    def test_js_wires_bus_routes_api_and_actions(self):
        for marker in (
            "'/api/p0/missions/bus-routes'",
            "'/api/p0/missions/bus-routes/'",
            'p0LoadBusRoutes',
            'p0RenderBusRoutes',
            'p0DeleteBusRoute',
            'p0ClearBusRoutes',
            "p0Guard('bus-routes'",
            "action === 'bus-route-delete'",
            "action === 'bus-routes-retry'",
            "p0DeleteBusRoute(el.getAttribute('data-id'), el)",
            "data-p0-action=\"bus-route-delete\"",
            "bus-route-group-toggle",
            'p0ToggleBusRouteGroup',
            'ev-track-group',
            'ev-track-row',
            'ev-track-icon-btn',
            "p0-bus-routes-refresh",
            "p0-bus-routes-clear",
            "p0-bus-routes-body",
            "p0-bus-routes-note",
            'busRoutesRequestSeq',
            'p0BusRoutesErrorMessage',
            'p0FocusBusRoutesControl',
            "bus_routes_cmd_failed",
            "bus_routes_sync_timeout",
            "bus_routes_read_failed",
            "bus_routes_apply_failed",
            "refresh_failed",
            "snapshot_max_id",
            'Удалить маршрут {name}',
            'Будет удалено маршрутов: {count}. Номера линий сохранятся.',
            'Удалено маршрутов: {count}.',
            'Операция выполнена, но список не обновился — нажмите «Обновить».',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.p0)
        init_block = self.p0[self.p0.index('function p0InitMissionsTab()'):
                             self.p0.index('function p0BusStopLabels(')]
        self.assertIn("$('pane-missions')", init_block)
        self.assertIn('p0LoadBusRoutes();', init_block)
        self.assertIn('p0LoadMissions();', init_block)

    @unittest.skipUnless(shutil.which('node'), 'node is required')
    def test_bus_routes_node_render_busy_stale_focus_and_errors(self):
        source = self.p0.replace(
            'window.P0 = {',
            'window.P0 = {\n    _renderBusRoutes: p0RenderBusRoutes,\n'
            '    _busStopsText: p0BusStopsText,\n'
            '    _loadBusRoutes: p0LoadBusRoutes,\n'
            '    _deleteBusRoute: p0DeleteBusRoute,\n'
            '    _clearBusRoutes: p0ClearBusRoutes,\n'
            '    _toggleBusRouteGroup: p0ToggleBusRouteGroup,\n'
            '    _busRoutesError: p0BusRoutesErrorMessage,\n'
            '    _busRouteBusy: p0BusRouteBusy,', 1)
        self.assertIn('_deleteBusRoute: p0DeleteBusRoute', source)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'p0.js').write_text(source, encoding='utf-8')
            (root / 'run.js').write_text(r"""
const fs = require('fs')
const assert = require('assert')
const elements = {}
const focused = []
const confirmCalls = []
const toasts = []
const apiCalls = []
let confirmResult = true
let apiHandler = function () { return Promise.reject(new Error('unexpected api')) }
const retryButton = {
  disabled: false, attrs: {},
  setAttribute: function (k, v) { this.attrs[k] = String(v) },
  removeAttribute: function (k) { delete this.attrs[k] }
}
function makeEl(id) {
  return {
    id: id, innerHTML: '', textContent: '', hidden: false, disabled: false,
    value: '', checked: false, attrs: {}, dataset: {}, className: '',
    style: { setProperty: function () {} },
    classList: {
      add: function () {}, remove: function () {},
      toggle: function () {}, contains: function () { return false }
    },
    setAttribute: function (k, v) { this.attrs[k] = String(v) },
    removeAttribute: function (k) { delete this.attrs[k] },
    getAttribute: function (k) {
      return this.attrs[k] === undefined ? null : this.attrs[k]
    },
    addEventListener: function () {},
    focus: function () { focused.push(id) },
    querySelector: function () { return null },
    querySelectorAll: function () { return [] }
  }
}
function el(id) {
  if (!elements[id]) elements[id] = makeEl(id)
  return elements[id]
}
function tick() { return new Promise(function (resolve) { setImmediate(resolve) }) }
function deleteButtons() {
  const state = window.P0 && window.P0._state
  const routes = (state && state.busRoutes) || []
  return routes.map(function (route) {
    return {
      disabled: false,
      getAttribute: function (key) {
        return key === 'data-id' ? String(route.id) : null
      },
      focus: function () { focused.push('delete:' + route.id) }
    }
  })
}
global.document = {
  readyState: 'loading',
  documentElement: { lang: 'ru' },
  addEventListener: function () {},
  getElementById: function (id) {
    if (id === 'p0ConfirmModal') return null
    return el(id)
  },
  querySelector: function () { return null },
  querySelectorAll: function (selector) {
    if (selector.indexOf('bus-route-delete') !== -1) return deleteButtons()
    if (selector.indexOf('bus-routes-retry') !== -1) return [retryButton]
    return []
  }
}
global.window = {
  addEventListener: function () {},
  console: console,
  confirm: function (message) { confirmCalls.push(String(message)); return confirmResult },
  toast: function (message, type) { toasts.push({ message: String(message), type: type }) },
  api: function (path, options) {
    apiCalls.push({ path: path, options: options || {} })
    return apiHandler(path, options || {})
  }
}
eval(fs.readFileSync(process.argv[2], 'utf8'))
const P0 = window.P0
const state = P0._state
const route1 = {
  id: 1, map_key: 'west_coast_usa', line_no: 7, route_no: '7',
  kind: 'linear', approx: false, created_at: 1700000000, uses: 4,
  distance_a: 1500, stops_a: [{ label: 'A', flags: 'm' }],
  stops_b: [{ label: 'B', flags: 'm' }]
}
const route2 = {
  id: 2, map_key: 'italy', line_no: 8, route_no: '8',
  kind: 'ring', approx: true, created_at: 1700000000, uses: 2,
  distance_a: 900, stops_a: [{ label: 'C', flags: 'm' }],
  stops_b: [{ label: 'D', flags: 'm' }]
}
const route3 = {
  id: 3, map_key: 'west_coast_usa', line_no: 12, route_no: '12К',
  kind: 'ring', approx: false, created_at: 1700000000, uses: 1,
  distance_a: 1200, stops_a: [{ label: 'Main <script>alert(2)</script>', flags: 'm' },
                              { label: 'Park & Ride', flags: 's' }],
  stops_b: [{ label: '<b>North</b>', flags: 'm' }]
}
const route4 = {
  id: 99, map_key: 'italy', line_no: 33, route_no: '33',
  kind: 'linear', approx: false, created_at: 1700000000, uses: 1,
  distance_a: 500, stops_a: [{ label: 'New', flags: 'm' }],
  stops_b: [{ label: 'Back', flags: 'm' }]
}
function reset(routes) {
  state.roleKnown = true
  state.role = 'operator'
  state.busRoutes = (routes || [route1, route2, route3]).map(function (r) { return r })
  state.busRoutesLoaded = true
  state.busRoutesError = null
  state.busy = {}
  focused.length = 0
  confirmCalls.length = 0
  toasts.length = 0
  apiCalls.length = 0
  confirmResult = true
  apiHandler = function () { return Promise.reject(new Error('unexpected api')) }
  retryButton.disabled = false
  el('p0-bus-routes-body').innerHTML = ''
  el('p0-bus-routes-note').textContent = ''
  el('p0-bus-routes-note').hidden = true
  el('p0-bus-routes-clear').disabled = false
  el('p0-bus-routes-refresh').disabled = false
}
;(async function () {
  // Render: library-style groups/rows, escaping, ring badges, approx badge,
  // summary/fold-meta and route_no + map in accessible delete name.
  reset()
  P0._renderBusRoutes()
  let html = el('p0-bus-routes-body').innerHTML
  assert.ok(html.indexOf('<img') === -1, html)
  assert.ok(html.indexOf('<script') === -1, html)
  assert.ok(html.indexOf('<b>') === -1, html)
  assert.ok(html.indexOf('ev-track-group') !== -1, html)
  assert.ok(html.indexOf('data-group-key="italy"') !== -1, html)
  assert.ok(html.indexOf('data-group-key="west_coast_usa"') !== -1, html)
  assert.ok(html.indexOf('aria-expanded="true"') !== -1, html)
  assert.ok(html.indexOf('№ 8К') !== -1, html)
  assert.ok(html.indexOf('№ 12К') !== -1, html)
  assert.ok(html.indexOf('≈ оценка') !== -1, html)
  assert.ok(html.indexOf('Кольцевой') !== -1, html)
  assert.ok(html.indexOf('ev-track-row') !== -1, html)
  assert.ok(html.indexOf('ev-track-icon-btn ev-track-delete') !== -1, html)
  assert.ok(html.indexOf('Main &lt;script&gt;alert(2)&lt;/script&gt; → Park &amp; Ride') !== -1, html)
  assert.ok(html.indexOf('aria-label="Удалить маршрут 7 · west_coast_usa"') !== -1, html)
  assert.ok(html.indexOf('title="Удалить маршрут 8К · italy"') !== -1, html)
  assert.ok(html.indexOf('data-p0-action="bus-route-delete"') !== -1, html)
  assert.strictEqual(el('p0-bus-routes-fold-meta').textContent, '3 маршрутов · 2 карт')
  assert.strictEqual(el('p0-bus-routes-maps-count').textContent, '2')
  assert.strictEqual(el('p0-bus-routes-count').textContent, '3')
  assert.strictEqual(el('p0-bus-routes-ring-count').textContent, '2')
  assert.strictEqual(el('p0-bus-routes-linear-count').textContent, '1')
  assert.strictEqual(el('p0-bus-routes-clear').disabled, false)
  assert.strictEqual(el('p0-bus-routes-refresh').disabled, false)
  assert.strictEqual(el('p0-bus-routes-readonly').hidden, true)

  // Groups collapse/expand and keep their state across renders.
  P0._toggleBusRouteGroup('italy')
  P0._renderBusRoutes()
  html = el('p0-bus-routes-body').innerHTML
  assert.ok(html.indexOf('ev-track-group is-collapsed') !== -1, html)
  assert.ok(html.indexOf('aria-expanded="false"') !== -1, html)
  assert.ok(html.indexOf('▸') !== -1, html)
  P0._toggleBusRouteGroup('italy')
  P0._renderBusRoutes()
  html = el('p0-bus-routes-body').innerHTML
  assert.ok(html.indexOf('ev-track-group is-collapsed') === -1, html)
  assert.ok(html.indexOf('aria-expanded="true"') !== -1, html)

  // Viewer controls.
  state.role = 'viewer'
  P0._renderBusRoutes()
  assert.strictEqual(el('p0-bus-routes-clear').disabled, true)
  assert.strictEqual(el('p0-bus-routes-readonly').hidden, false)
  assert.ok(el('p0-bus-routes-body').innerHTML.indexOf(' disabled') !== -1)

  // Localized API errors.
  assert.strictEqual(P0._busRoutesError({ status: 404 }), 'Маршрут не найден')
  assert.strictEqual(P0._busRoutesError({ status: 403 }), 'Недостаточно прав')
  assert.strictEqual(P0._busRoutesError({ status: 503 }), 'Сервер временно недоступен')
  assert.strictEqual(P0._busRoutesError({ status: 503, data: { code: 'bus_routes_cmd_failed' } }),
    'Не удалось отправить команду серверу')
  assert.strictEqual(P0._busRoutesError({ status: 503, data: { code: 'bus_routes_sync_timeout' } }),
    'Сервер не подтвердил изменение маршрутов')
  assert.strictEqual(P0._busRoutesError({ status: 503, data: { code: 'bus_routes_read_failed' } }),
    'Не удалось прочитать маршруты автобуса')
  assert.strictEqual(P0._busRoutesError({ status: 503, data: { code: 'bus_routes_apply_failed' } }),
    'Сервер не смог выполнить изменение маршрутов')

  // Load error, then retry clears the error/banner and shows loading without active Retry.
  reset([])
  state.busRoutesLoaded = false
  apiHandler = function () {
    const err = new Error('raw english server error')
    err.status = 503
    err.data = { code: 'bus_routes_sync_timeout' }
    return Promise.reject(err)
  }
  await P0._loadBusRoutes()
  assert.strictEqual(el('p0-bus-routes-note').textContent, 'Сервер не подтвердил изменение маршрутов')
  assert.strictEqual(el('p0-bus-routes-note').hidden, false)
  assert.ok(state.busRoutesError)
  html = el('p0-bus-routes-body').innerHTML
  assert.ok(html.indexOf('Не удалось загрузить маршруты автобуса') !== -1, html)
  assert.ok(html.indexOf('bus-routes-retry') !== -1, html)
  assert.ok(el('p0-bus-routes-note').textContent.indexOf('raw english') === -1)
  apiCalls.length = 0
  let resolveRetry = null
  apiHandler = function () {
    return new Promise(function (resolve) { resolveRetry = resolve })
  }
  const retryLoad = P0._loadBusRoutes()
  await tick()
  assert.ok(resolveRetry)
  assert.strictEqual(state.busRoutesError, null)
  assert.strictEqual(el('p0-bus-routes-note').textContent, '')
  assert.strictEqual(el('p0-bus-routes-note').hidden, true)
  html = el('p0-bus-routes-body').innerHTML
  assert.ok(html.indexOf('Загрузка…') !== -1, html)
  assert.ok(html.indexOf('bus-routes-retry') === -1, html)
  assert.strictEqual(el('p0-bus-routes-refresh').disabled, true)
  assert.strictEqual(retryButton.disabled, true)
  resolveRetry({ success: true, routes: [route1] })
  await retryLoad
  assert.strictEqual(state.busRoutes.length, 1)
  assert.strictEqual(el('p0-bus-routes-refresh').disabled, false)
  assert.strictEqual(retryButton.disabled, false)

  // Busy blocks load/delete/clear and disables refresh, delete/clear and retry controls.
  reset()
  state.busy = { 'bus-routes': true }
  P0._renderBusRoutes()
  assert.strictEqual(await P0._loadBusRoutes(), null)
  assert.strictEqual(await P0._deleteBusRoute(1), null)
  assert.strictEqual(await P0._clearBusRoutes(), null)
  assert.strictEqual(apiCalls.length, 0)
  assert.strictEqual(confirmCalls.length, 0)
  assert.strictEqual(el('p0-bus-routes-refresh').disabled, true)
  assert.strictEqual(el('p0-bus-routes-clear').disabled, true)
  assert.strictEqual(retryButton.disabled, true)
  assert.ok(el('p0-bus-routes-body').innerHTML.indexOf('data-p0-action="bus-route-delete" data-id="1"') !== -1)

  // Delete: confirm names route_no + map, applies fresh routes, focuses next delete,
  // and ignores a stale GET that resolves afterwards.
  reset()
  let resolveStaleGet = null
  apiHandler = function (path, options) {
    if (path === '/api/p0/missions/bus-routes') {
      return new Promise(function (resolve) { resolveStaleGet = resolve })
    }
    if (path === '/api/p0/missions/bus-routes/1' && options.method === 'DELETE') {
      return Promise.resolve({ success: true, ok: true, id: 1, routes: [route2, route3], count: 2 })
    }
    return Promise.reject(new Error('unexpected ' + path))
  }
  const staleLoad = P0._loadBusRoutes()
  await tick()
  assert.ok(resolveStaleGet)
  assert.strictEqual(state.busy['bus-routes'], true)
  delete state.busy['bus-routes']
  const deletePromise = P0._deleteBusRoute(1)
  await deletePromise
  assert.strictEqual(confirmCalls.length, 1)
  assert.ok(confirmCalls[0].indexOf('7 · west_coast_usa') !== -1, confirmCalls[0])
  assert.deepStrictEqual(state.busRoutes.map(function (r) { return r.id }), [2, 3])
  assert.ok(focused.indexOf('delete:2') !== -1, focused.join(','))
  assert.strictEqual(el('p0-bus-routes-note').textContent, 'Маршрут удалён')
  resolveStaleGet({ success: true, routes: [route1, route2, route3] })
  await staleLoad
  assert.deepStrictEqual(state.busRoutes.map(function (r) { return r.id }), [2, 3])

  // Delete API 404 localized and leaves state intact.
  reset([route1])
  apiHandler = function () {
    const err = new Error('Bus route not found')
    err.status = 404
    err.data = { success: false, error: 'Bus route not found' }
    return Promise.reject(err)
  }
  await P0._deleteBusRoute(1)
  assert.strictEqual(el('p0-bus-routes-note').textContent, 'Маршрут не найден')
  assert.ok(toasts.some(function (t) { return t.message === 'Маршрут не найден' && t.type === 'error' }))
  assert.deepStrictEqual(state.busRoutes.map(function (r) { return r.id }), [1])

  // Clear: sends snapshot_max_id from the confirmed list, applies removed/routes
  // from the response (including a route created after the snapshot), shows the
  // removed count and focuses Refresh.
  reset([route2, route3])
  let clearPath = '';
  apiHandler = function (path, options) {
    if (path.indexOf('/api/p0/missions/bus-routes?snapshot_max_id=') === 0 &&
        options.method === 'DELETE') {
      clearPath = path;
      return Promise.resolve({ success: true, ok: true, routes: [route4], count: 1, removed: 2 })
    }
    return Promise.reject(new Error('unexpected ' + path))
  }
  await P0._clearBusRoutes()
  assert.strictEqual(confirmCalls.length, 1)
  assert.ok(confirmCalls[0].indexOf('Будет удалено маршрутов: 2') !== -1, confirmCalls[0])
  assert.strictEqual(clearPath, '/api/p0/missions/bus-routes?snapshot_max_id=3')
  assert.deepStrictEqual(state.busRoutes.map(function (r) { return r.id }), [99])
  assert.strictEqual(el('p0-bus-routes-clear').disabled, false)
  assert.ok(el('p0-bus-routes-body').innerHTML.indexOf('data-bus-route-id="99"') !== -1)
  assert.strictEqual(el('p0-bus-routes-note').textContent, 'Удалено маршрутов: 2.')
  assert.strictEqual(focused[focused.length - 1], 'p0-bus-routes-refresh')

  // Delete with refresh_failed keeps the current list and shows a warning note.
  reset([route1, route2, route3])
  P0._renderBusRoutes()
  apiHandler = function (path, options) {
    if (path === '/api/p0/missions/bus-routes/1' && options.method === 'DELETE') {
      return Promise.resolve({ success: true, ok: true, id: 1, routes: null, refresh_failed: true })
    }
    return Promise.reject(new Error('unexpected ' + path))
  }
  await P0._deleteBusRoute(1)
  assert.deepStrictEqual(state.busRoutes.map(function (r) { return r.id }), [1, 2, 3])
  assert.strictEqual(el('p0-bus-routes-note').textContent,
    'Операция выполнена, но список не обновился — нажмите «Обновить».')
  assert.strictEqual(el('p0-bus-routes-note').hidden, false)
  assert.strictEqual(focused[focused.length - 1], 'p0-bus-routes-refresh')

  // Clear with refresh_failed does not wipe the current list with null/empty routes.
  reset([route2, route3])
  P0._renderBusRoutes()
  let failedClearPath = '';
  apiHandler = function (path, options) {
    if (path.indexOf('/api/p0/missions/bus-routes?snapshot_max_id=') === 0 &&
        options.method === 'DELETE') {
      failedClearPath = path;
      return Promise.resolve({ success: true, ok: true, routes: null, removed: 2,
                               refresh_failed: true })
    }
    return Promise.reject(new Error('unexpected ' + path))
  }
  await P0._clearBusRoutes()
  assert.strictEqual(failedClearPath, '/api/p0/missions/bus-routes?snapshot_max_id=3')
  assert.deepStrictEqual(state.busRoutes.map(function (r) { return r.id }), [2, 3])
  assert.strictEqual(el('p0-bus-routes-note').textContent,
    'Операция выполнена, но список не обновился — нажмите «Обновить».')
  assert.strictEqual(el('p0-bus-routes-note').hidden, false)
  assert.strictEqual(focused[focused.length - 1], 'p0-bus-routes-refresh')
})().catch(function (err) {
  console.error(err)
  process.exit(1)
})
""", encoding='utf-8')
            result = subprocess.run(
                ['node', str(root / 'run.js'), str(root / 'p0.js')],
                capture_output=True, encoding='utf-8', timeout=25)
            self.assertEqual(0, result.returncode, result.stderr)


if __name__ == '__main__':
    unittest.main()
