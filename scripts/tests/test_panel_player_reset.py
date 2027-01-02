"""Player statistics reset: durable-UID protocol, acks, scoped DB cleanup and UI."""
import json
import os
import shutil
import sqlite3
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
I18N_DIR = ROOT / 'dashboard' / 'static' / 'i18n'
LOCALES = ('ru', 'en', 'de', 'es', 'fr', 'pl', 'pt-br')


class PlayerResetApiTests(unittest.TestCase):
    UID = 'b:aaaaaaaaaaaaaaaa'
    OTHER_UID = 'b:bbbbbbbbbbbbbbbb'
    THIRD_UID = 'n:cccccccccccccccc'

    def setUp(self):
        self.db = os.environ['KUNETSKA_DB_PATH']
        p0_core._init_db(self.db)
        self.ack_path = events_api._player_reset_ack_path()
        self.runtime_dir = os.path.dirname(self.ack_path)
        self.assertEqual(
            os.path.abspath(self.ack_path),
            os.path.abspath(os.path.join(
                os.environ['BEAMMP_DIR'], 'Resources', 'Server',
                'KunetskaEvents', 'runtime', 'player_reset_ack.txt')))
        self.original_ack = None
        if os.path.isfile(self.ack_path):
            with open(self.ack_path, 'rb') as handle:
                self.original_ack = handle.read()
        self.addCleanup(self._restore_ack)
        self._saved_settings = {}
        self.role_users = {
            'reset_admin': 'admin',
            'reset_operator': 'operator',
            'reset_viewer': 'viewer',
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
        self._clear_stats()
        self.addCleanup(self._clear_stats)
        if os.path.exists(self.ack_path):
            os.remove(self.ack_path)
        self._patchers = [
            mock.patch.object(dashboard, 'local_user_enabled', return_value=True),
            mock.patch.object(dashboard, 'local_user_exists', return_value=False),
            mock.patch.object(p0_history, '_ingest', return_value={'read': 0, 'offset': None}),
            mock.patch.object(p0_history, 'PLAYER_RESET_SYNC_TIMEOUT', 0.06),
            mock.patch.object(p0_history, 'PLAYER_RESET_SYNC_INTERVAL', 0.005),
        ]
        for patcher in self._patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = self._client('reset_admin')

    def _client(self, user):
        client = dashboard.app.test_client()
        with client.session_transaction() as session:
            session['user'] = user
            session['auth_type'] = 'local'
        return client

    def _restore_ack(self):
        if self.original_ack is None:
            try:
                os.remove(self.ack_path)
            except OSError:
                pass
        else:
            os.makedirs(self.runtime_dir, exist_ok=True)
            with open(self.ack_path, 'wb') as handle:
                handle.write(self.original_ack)

    def _restore_settings(self):
        with p0_core._connect(self.db) as conn:
            for key, value in self._saved_settings.items():
                if value is None:
                    conn.execute('DELETE FROM settings WHERE key=?', (key,))
                else:
                    conn.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',
                                 (key, value))

    def _clear_stats(self):
        with p0_core._connect(self.db) as conn:
            for table in ('incidents', 'season_points', 'race_participants',
                          'race_results', 'mission_results', 'races', 'seasons',
                          'players'):
                try:
                    conn.execute('DELETE FROM ' + table)
                except sqlite3.OperationalError:
                    pass
            if p0_core._has_presence(conn):
                conn.execute('DELETE FROM player_presence')

    def _write_ack(self, req, status, removed):
        os.makedirs(self.runtime_dir, exist_ok=True)
        with open(self.ack_path, 'a', encoding='utf-8', newline='') as handle:
            handle.write('%s|%s|%s\n' % (req, status, removed))

    def _read_ack(self):
        with open(self.ack_path, 'r', encoding='utf-8') as handle:
            return handle.read()

    def _parse_command(self, command):
        self.assertLessEqual(len(command), 300, command)
        parts = command.split('|')
        self.assertEqual(4, len(parts), command)
        self.assertEqual('RESET_PLAYER_STATS', parts[0])
        self.assertRegex(parts[1], r'^[0-9a-f]{1,32}$')
        self.assertRegex(parts[2], r'^(?:b:[0-9a-f]{16}|n:[0-9a-f]{16})$')
        name_hex = parts[3]
        self.assertRegex(name_hex, r'^(?:[0-9a-f]{2})*$')
        name = bytes.fromhex(name_hex).decode('utf-8') if name_hex else ''
        self.assertLessEqual(len(name.encode('utf-8')), 120)
        return parts[1], parts[2], name

    def _server_send(self, status='ok', removed=1, write_ack=True):
        calls = []

        def fake_send(command):
            req, uid, name = self._parse_command(command)
            calls.append((req, uid, name, command))
            if write_ack:
                self._write_ack(req, status, removed)
            return True

        fake_send.calls = calls
        return fake_send

    def _seed_full(self):
        uid = self.UID
        other_uid = self.OTHER_UID
        with p0_core._connect(self.db) as conn:
            conn.execute("INSERT OR IGNORE INTO seasons(id,name,active) VALUES(1,'S1',1)")
            conn.executemany(
                'INSERT INTO races(id,mode,format,started_at,ended_at,season_id) '
                'VALUES(?,?,?,?,?,?)',
                (('r1', 'race', 'sprint', 100, 200, 1),
                 ('r2', 'race', 'sprint', 110, 210, 1)))
            conn.execute(
                'INSERT INTO players(pid,name,first_seen,last_seen,races,wins,podiums,best_time) '
                'VALUES(?,?,?,?,?,?,?,?)',
                (7, 'Alice', 150, 180, 2, 1, 2, 50.0))
            conn.execute(
                'INSERT INTO players(pid,name,first_seen,last_seen,races,wins,podiums,best_time) '
                'VALUES(?,?,?,?,?,?,?,?)',
                (8, 'Bob', 120, 190, 3, 2, 3, 40.0))
            conn.executemany(
                'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                'distance,time,reason,ts,season_id,penalties,driver_uid) '
                'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (
                    (7, 'Alice', 'taxi', 'econom', 100, 5, 1000, 60, 'completed', 100, 1, '', uid),
                    (7, ' alice ', 'taxi', 'econom', 50, 4, 1000, 60, 'completed', 110, 1, '', ''),
                    (8, 'Bob', 'taxi', 'econom', 80, 4, 1000, 60, 'completed', 120, 1, '', other_uid),
                ))
            conn.executemany(
                'INSERT INTO race_results(race_id,pid,name,place,finish_time,penalty_sec,'
                'score,disq,dnf,driver_uid) VALUES(?,?,?,?,?,?,?,?,?,?)',
                (
                    ('r1', 7, 'Alice', 1, 50.0, 0, 10, 0, 0, uid),
                    ('r1', 8, 'Bob', 2, 55.0, 0, 8, 0, 0, other_uid),
                    ('r2', 7, 'ALICE', 2, 60.0, 0, 6, 0, 0, ''),
                ))
            conn.executemany(
                'INSERT INTO race_participants(race_id,pid,name,driver_uid) VALUES(?,?,?,?)',
                (
                    ('r1', 7, 'Alice', uid),
                    ('r1', 8, 'Bob', other_uid),
                    ('r2', 7, ' Alice ', ''),
                ))
            conn.executemany(
                'INSERT INTO season_points(season_id,driver_key,driver_uid,pid,name,points,'
                'legacy_carry) VALUES(?,?,?,?,?,?,?)',
                (
                    (1, uid, uid, 7, 'Alice', 10, 0),
                    (1, 'legacy:name:alice', '', 7, 'Alice', 5, 0),
                    (1, 'legacy:alice', '', 7, 'alice', 2, 0),
                    (1, other_uid, other_uid, 8, 'Bob', 7, 0),
                ))
            conn.executemany(
                'INSERT INTO incidents(race_id,ts,pid,name,kind,detail,other_pid,other_name) '
                'VALUES(?,?,?,?,?,?,?,?)',
                (
                    ('r1', 100, 7, 'Alice', 'cut', 'off track', 8, 'Bob'),
                    ('r1', 101, 8, 'Bob', 'reset', 'reset', 7, 'Alice'),
                    ('r1', 102, 8, 'Bob', 'cut', 'cut', 9, 'Carol'),
                    ('r2', 103, 7, 'Alice', 'cut', 'legacy race', 8, 'Bob'),
                ))

    def _seed_simple(self, uid=None, name='Alice', pid=7):
        uid = self.UID if uid is None else uid
        with p0_core._connect(self.db) as conn:
            conn.execute("INSERT OR IGNORE INTO seasons(id,name,active) VALUES(1,'S1',1)")
            conn.execute(
                'INSERT OR IGNORE INTO races(id,mode,format,started_at,ended_at,season_id) '
                "VALUES('r1','race','sprint',100,200,1)")
            conn.execute(
                'INSERT INTO players(pid,name,first_seen,last_seen,races,wins,podiums,best_time) '
                'VALUES(?,?,?,?,?,?,?,?)',
                (pid, name, 10, 20, 1, 1, 1, 42.0))
            conn.execute(
                'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                'distance,time,reason,ts,season_id,penalties,driver_uid) '
                'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (pid, name, 'taxi', 'econom', 100, 5, 1000, 60, 'completed', 100, 1, '', uid))
            conn.execute(
                'INSERT INTO race_results(race_id,pid,name,place,finish_time,penalty_sec,'
                'score,disq,dnf,driver_uid) VALUES(?,?,?,?,?,?,?,?,?,?)',
                ('r1', pid, name, 1, 50.0, 0, 10, 0, 0, uid))

    def _post(self, path, body=None, client=None):
        payload = {} if body is None else body
        return (client or self.client).post(path, json=payload)

    def _counts(self):
        with p0_core._connect(self.db) as conn:
            return {
                table: conn.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0]
                for table in ('mission_results', 'race_results', 'race_participants',
                              'season_points', 'incidents', 'players')
            }

    def test_uid_reset_ignores_body_name_and_leaves_all_legacy_rows(self):
        self._seed_full()
        fake = self._server_send(status='ok', removed=1)
        with mock.patch.object(events_api, 'send_events_cmd', side_effect=fake):
            response = self._post(
                '/api/p0/players/uid/%s/reset-stats' % self.UID,
                {'name': 'Bob'})
        self.assertEqual(200, response.status_code, response.get_json())
        payload = response.get_json()
        self.assertIs(True, payload['success'])
        self.assertIs(True, payload['ok'])
        self.assertEqual(self.UID, payload['uid'])
        self.assertEqual('Alice', payload['name'])
        self.assertEqual({
            'missions': 1, 'races': 1, 'season_points': 1,
            'incidents': 2, 'participants': 1,
        }, payload['removed'])
        self.assertEqual(1, payload['players_refreshed'])
        self.assertIs(True, payload['server_reset'])
        self.assertEqual(1, len(fake.calls))
        req, cmd_uid, cmd_name, command = fake.calls[0]
        self.assertEqual(self.UID, cmd_uid)
        self.assertEqual('Alice', cmd_name)
        self.assertIn(req + '|ok|1', self._read_ack())

        with p0_core._connect(self.db) as conn:
            mission_rows = [dict(r) for r in conn.execute(
                'SELECT name,driver_uid FROM mission_results WHERE pid=7')]
            self.assertEqual([(' alice ', '')], [(r['name'], r['driver_uid'])
                                                 for r in mission_rows])
            self.assertEqual(1, conn.execute(
                'SELECT COUNT(*) FROM mission_results WHERE pid=8').fetchone()[0])
            race_rows = [dict(r) for r in conn.execute(
                'SELECT race_id,name,driver_uid FROM race_results WHERE pid=7')]
            self.assertEqual([('r2', 'ALICE', '')],
                             [(r['race_id'], r['name'], r['driver_uid']) for r in race_rows])
            self.assertEqual(1, conn.execute(
                'SELECT COUNT(*) FROM race_results WHERE pid=8').fetchone()[0])
            part_rows = [dict(r) for r in conn.execute(
                'SELECT race_id,name,driver_uid FROM race_participants WHERE pid=7')]
            self.assertEqual([('r2', ' Alice ', '')],
                             [(r['race_id'], r['name'], r['driver_uid']) for r in part_rows])
            self.assertEqual(1, conn.execute(
                'SELECT COUNT(*) FROM race_participants WHERE pid=8').fetchone()[0])
            sp_rows = {
                r['driver_key']: (r['points'], r['pid'], r['driver_uid'])
                for r in conn.execute(
                    'SELECT driver_key,points,pid,driver_uid FROM season_points '
                    'WHERE pid=7')}
            self.assertEqual({'legacy:name:alice': (56, 7, '')}, sp_rows)
            self.assertEqual(1, conn.execute(
                'SELECT COUNT(*) FROM season_points WHERE pid=8').fetchone()[0])
            self.assertEqual([102, 103], [r['ts'] for r in conn.execute(
                'SELECT ts FROM incidents ORDER BY ts')])
            alice = dict(conn.execute('SELECT * FROM players WHERE pid=7').fetchone())
            self.assertEqual(('Alice', 150, 180, 1, 0, 1),
                             (alice['name'], alice['first_seen'], alice['last_seen'],
                              alice['races'], alice['wins'], alice['podiums']))
            bob = dict(conn.execute('SELECT * FROM players WHERE pid=8').fetchone())
            self.assertEqual(('Bob', 3, 2, 40.0),
                             (bob['name'], bob['races'], bob['wins'], bob['best_time']))
            final = conn.execute(
                "SELECT detail FROM audit WHERE action='player.stats.reset' "
                'ORDER BY id DESC LIMIT 1').fetchone()
            requested = conn.execute(
                "SELECT detail FROM audit WHERE action='player.stats.reset.requested' "
                'ORDER BY id DESC LIMIT 1').fetchone()
        self.assertIsNotNone(final)
        self.assertIn('"missions":1', final['detail'])
        self.assertIn('"req"', final['detail'])
        self.assertIsNotNone(requested)
        self.assertIn(self.UID, requested['detail'])

    def test_uid_reset_missing_uid_is_404_even_with_body_name(self):
        response = self._post(
            '/api/p0/players/uid/%s/reset-stats' % self.UID, {'name': 'Alice'})
        self.assertEqual(404, response.status_code, response.get_json())
        self.assertEqual('Driver not found', response.get_json()['error'])

    def test_uid_reset_duplicate_name_across_durable_uids_disables_legacy(self):
        with p0_core._connect(self.db) as conn:
            conn.execute("INSERT OR IGNORE INTO seasons(id,name,active) VALUES(1,'S1',1)")
            conn.execute(
                'INSERT INTO races(id,mode,format,started_at,ended_at,season_id) '
                "VALUES('r1','race','sprint',100,200,1)")
            conn.execute(
                'INSERT INTO players(pid,name,first_seen,last_seen,races,wins,podiums,best_time) '
                'VALUES(7,?,?,?,?,?,?,?)', ('Alice', 1, 2, 1, 1, 1, 10.0))
            conn.executemany(
                'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                'distance,time,reason,ts,season_id,penalties,driver_uid) '
                'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (
                    (7, 'Alice', 'taxi', 'econom', 100, 5, 1000, 60, 'completed', 100, 1, '', self.UID),
                    (8, 'Alice', 'taxi', 'econom', 80, 4, 1000, 60, 'completed', 110, 1, '', self.OTHER_UID),
                    (7, 'Alice', 'taxi', 'econom', 50, 3, 1000, 60, 'completed', 120, 1, '', ''),
                ))
            conn.executemany(
                'INSERT INTO race_results(race_id,pid,name,place,finish_time,penalty_sec,'
                'score,disq,dnf,driver_uid) VALUES(?,?,?,?,?,?,?,?,?,?)',
                (
                    ('r1', 7, 'Alice', 1, 50.0, 0, 10, 0, 0, self.UID),
                    ('r1', 8, 'Alice', 2, 55.0, 0, 8, 0, 0, self.OTHER_UID),
                ))
            conn.execute(
                'INSERT INTO race_participants(race_id,pid,name,driver_uid) VALUES(?,?,?,?)',
                ('r1', 7, 'Alice', ''))
            conn.executemany(
                'INSERT INTO season_points(season_id,driver_key,driver_uid,pid,name,points,'
                'legacy_carry) VALUES(?,?,?,?,?,?,?)',
                (
                    (1, self.UID, self.UID, 7, 'Alice', 10, 0),
                    (1, 'legacy:name:alice', '', 7, 'Alice', 5, 0),
                    (1, self.OTHER_UID, self.OTHER_UID, 8, 'Alice', 7, 0),
                ))
        fake = self._server_send()
        with mock.patch.object(events_api, 'send_events_cmd', side_effect=fake):
            response = self._post('/api/p0/players/uid/%s/reset-stats' % self.UID)
        self.assertEqual(200, response.status_code, response.get_json())
        payload = response.get_json()
        self.assertEqual('Alice', payload['name'])
        self.assertEqual(1, payload['removed']['missions'])
        self.assertEqual(1, payload['removed']['races'])
        self.assertEqual(0, payload['removed']['participants'])
        self.assertEqual(1, payload['removed']['season_points'])
        req, cmd_uid, cmd_name, _ = fake.calls[0]
        self.assertEqual('Alice', cmd_name)
        self.assertIn(req + '|ok|', self._read_ack())
        with p0_core._connect(self.db) as conn:
            self.assertEqual(0, conn.execute(
                'SELECT COUNT(*) FROM mission_results WHERE driver_uid=?',
                (self.UID,)).fetchone()[0])
        with p0_core._connect(self.db) as conn:
            remaining = [(r['pid'], r['driver_uid']) for r in conn.execute(
                'SELECT pid,driver_uid FROM mission_results ORDER BY ts')]
            self.assertEqual([(8, self.OTHER_UID), (7, '')], remaining)
            sp_rows = {r['driver_key']: r['points'] for r in conn.execute(
                'SELECT driver_key,points FROM season_points')}
            self.assertEqual({self.OTHER_UID: 138}, sp_rows)
            self.assertEqual(1, conn.execute(
                'SELECT COUNT(*) FROM race_results WHERE pid=8').fetchone()[0])
            self.assertEqual(1, conn.execute(
                'SELECT COUNT(*) FROM race_participants WHERE pid=7').fetchone()[0])

    def test_uid_reset_long_name_skips_legacy_and_command_name(self):
        long_name = 'Ж' * 61  # 122 UTF-8 bytes
        self._seed_simple(name=long_name)
        with p0_core._connect(self.db) as conn:
            conn.execute(
                'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                'distance,time,reason,ts,season_id,penalties,driver_uid) '
                'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (7, long_name, 'taxi', 'econom', 10, 4, 100, 30,
                 'completed', 120, 1, '', ''))
        fake = self._server_send()
        with mock.patch.object(events_api, 'send_events_cmd', side_effect=fake):
            response = self._post('/api/p0/players/uid/%s/reset-stats' % self.UID)
        self.assertEqual(200, response.status_code, response.get_json())
        payload = response.get_json()
        self.assertEqual(long_name, payload['name'])
        self.assertEqual(1, payload['removed']['missions'])
        _, _, cmd_name, _ = fake.calls[0]
        self.assertEqual('', cmd_name)
        with p0_core._connect(self.db) as conn:
            self.assertEqual(1, conn.execute(
                'SELECT COUNT(*) FROM mission_results WHERE driver_uid=?',
                ('',)).fetchone()[0])

    def test_uid_reset_hex_encodes_unicode_and_pipe_name(self):
        name = 'Иван|Тест'
        with p0_core._connect(self.db) as conn:
            conn.execute("INSERT OR IGNORE INTO seasons(id,name,active) VALUES(1,'S1',1)")
            conn.execute(
                'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                'distance,time,reason,ts,season_id,penalties,driver_uid) '
                'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (7, name, 'taxi', 'econom', 100, 5, 1000, 60, 'completed', 100, 1, '', self.UID))
            conn.execute(
                'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                'distance,time,reason,ts,season_id,penalties,driver_uid) '
                'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (7, name, 'taxi', 'econom', 50, 4, 1000, 60, 'completed', 110, 1, '', ''))
        fake = self._server_send()
        with mock.patch.object(events_api, 'send_events_cmd', side_effect=fake):
            response = self._post('/api/p0/players/uid/%s/reset-stats' % self.UID)
        self.assertEqual(200, response.status_code, response.get_json())
        req, uid, cmd_name, command = fake.calls[0]
        self.assertEqual(name, cmd_name)
        self.assertNotIn(name, command)
        self.assertEqual(name.encode('utf-8').hex(), command.split('|')[3])
        self.assertEqual(1, response.get_json()['removed']['missions'])
        with p0_core._connect(self.db) as conn:
            self.assertEqual(1, conn.execute(
                'SELECT COUNT(*) FROM mission_results WHERE driver_uid=?',
                ('',)).fetchone()[0])

    def test_uid_reset_command_failure_keeps_db_untouched(self):
        for result in (False, RuntimeError('queue down')):
            with self.subTest(result=result):
                self._clear_stats()
                self._seed_simple()
                before = self._counts()
                kwargs = ({'return_value': False} if result is False
                          else {'side_effect': result})
                with mock.patch.object(events_api, 'send_events_cmd', **kwargs), \
                        mock.patch.object(dashboard.app.logger, 'warning'):
                    response = self._post('/api/p0/players/uid/%s/reset-stats' % self.UID)
                self.assertEqual(503, response.status_code, response.get_json())
                payload = response.get_json()
                self.assertIs(False, payload['success'])
                self.assertEqual('player_reset_cmd_failed', payload['code'])
                self.assertEqual(before, self._counts())

    def test_uid_reset_missing_foreign_error_or_partial_ack_keeps_db_untouched(self):
        cases = ('no_ack', 'foreign', 'error', 'partial', 'malformed')
        for case in cases:
            with self.subTest(case=case):
                self._clear_stats()
                if os.path.exists(self.ack_path):
                    os.remove(self.ack_path)
                self._seed_simple()
                before = self._counts()

                def fake_send(command, mode=case):
                    req, _, _ = self._parse_command(command)
                    if mode == 'foreign':
                        self._write_ack('deadbeefdeadbeef', 'ok', 1)
                    elif mode == 'error':
                        self._write_ack(req, 'error', 0)
                    elif mode == 'partial':
                        self._write_ack(req, 'partial', 1)
                    elif mode == 'malformed':
                        with open(self.ack_path, 'w', encoding='utf-8') as handle:
                            handle.write('garbage\n' + req + '|weird|1\n')
                    return True

                with mock.patch.object(events_api, 'send_events_cmd', side_effect=fake_send):
                    response = self._post('/api/p0/players/uid/%s/reset-stats' % self.UID)
                self.assertEqual(503, response.status_code, response.get_json())
                payload = response.get_json()
                self.assertIs(False, payload['success'])
                expected = ('player_reset_apply_failed' if case in ('error', 'partial')
                            else 'player_reset_sync_timeout')
                self.assertEqual(expected, payload['code'])
                if case == 'partial':
                    self.assertIs(True, payload['server_partial'])
                else:
                    self.assertNotIn('server_partial', payload)
                self.assertEqual(before, self._counts())

    def test_uid_reset_db_failure_after_ack_reports_server_reset_true(self):
        self._seed_simple()
        before = self._counts()
        fake = self._server_send()
        with mock.patch.object(events_api, 'send_events_cmd', side_effect=fake), \
                mock.patch.object(p0_history, '_reset_player_stats_db',
                                  side_effect=RuntimeError('db down')), \
                mock.patch.object(dashboard.app.logger, 'exception'):
            response = self._post('/api/p0/players/uid/%s/reset-stats' % self.UID)
        self.assertEqual(503, response.status_code, response.get_json())
        payload = response.get_json()
        self.assertIs(False, payload['success'])
        self.assertEqual('player_reset_db_failed', payload['code'])
        self.assertIs(True, payload['server_reset'])
        self.assertEqual(self.UID, payload['uid'])
        self.assertEqual('Alice', payload['name'])
        self.assertEqual(before, self._counts())

    def test_uid_reset_audit_intent_failure_blocks_everything(self):
        self._seed_simple()
        before = self._counts()
        with mock.patch.object(p0_core, '_audit', side_effect=RuntimeError('audit down')), \
                mock.patch.object(events_api, 'send_events_cmd', return_value=True) as send, \
                mock.patch.object(dashboard.app.logger, 'warning') as warn:
            response = self._post('/api/p0/players/uid/%s/reset-stats' % self.UID)
        self.assertEqual(503, response.status_code, response.get_json())
        payload = response.get_json()
        self.assertIs(False, payload['success'])
        self.assertEqual('player_reset_audit_failed', payload['code'])
        send.assert_not_called()
        self.assertEqual(before, self._counts())
        self.assertTrue(warn.called)

    def test_uid_reset_final_audit_failure_still_returns_success(self):
        self._seed_simple()
        original_audit = p0_core._audit
        actions = []

        def flaky_audit(conn, username, action, detail):
            actions.append(action)
            if action == 'player.stats.reset':
                raise RuntimeError('final audit down')
            return original_audit(conn, username, action, detail)

        fake = self._server_send()
        with mock.patch.object(p0_core, '_audit', side_effect=flaky_audit), \
                mock.patch.object(events_api, 'send_events_cmd', side_effect=fake), \
                mock.patch.object(dashboard.app.logger, 'warning') as warn:
            response = self._post('/api/p0/players/uid/%s/reset-stats' % self.UID)
        self.assertEqual(200, response.status_code, response.get_json())
        payload = response.get_json()
        self.assertIs(True, payload['success'])
        self.assertIs(True, payload['server_reset'])
        self.assertIn('player.stats.reset.requested', actions)
        self.assertIn('player.stats.reset', actions)
        self.assertTrue(warn.called)
        with p0_core._connect(self.db) as conn:
            self.assertEqual(0, conn.execute(
                'SELECT COUNT(*) FROM mission_results').fetchone()[0])

    def test_pid_reset_endpoint_is_removed(self):
        self._seed_full()
        before = self._counts()
        with mock.patch.object(events_api, 'send_events_cmd', return_value=True) as send:
            response = self._post('/api/p0/players/7/reset-stats', {'name': 'Alice'})
        self.assertEqual(404, response.status_code)
        send.assert_not_called()
        self.assertEqual(before, self._counts())

    def test_incidents_are_deleted_only_by_unambiguous_race_pid_ownership(self):
        with p0_core._connect(self.db) as conn:
            conn.execute("INSERT OR IGNORE INTO seasons(id,name,active) VALUES(1,'S1',1)")
            conn.executemany(
                'INSERT INTO races(id,mode,format,started_at,ended_at,season_id) '
                'VALUES(?,?,?,?,?,?)',
                (('rA', 'race', 'sprint', 100, 200, 1),
                 ('rB', 'race', 'sprint', 100, 200, 1),
                 ('rAmb', 'race', 'sprint', 100, 200, 1),
                 ('rEmpty', 'race', 'sprint', 100, 200, 1),
                 ('rOther', 'race', 'sprint', 100, 200, 1)))
            conn.executemany(
                'INSERT INTO race_results(race_id,pid,name,place,finish_time,penalty_sec,'
                'score,disq,dnf,driver_uid) VALUES(?,?,?,?,?,?,?,?,?,?)',
                (
                    ('rA', 1, 'Target', 1, 50.0, 0, 10, 0, 0, self.UID),
                    ('rB', 1, 'Other', 1, 50.0, 0, 10, 0, 0, self.OTHER_UID),
                    ('rAmb', 1, 'Target', 1, 50.0, 0, 10, 0, 0, self.UID),
                    ('rEmpty', 1, 'Target', 1, 50.0, 0, 10, 0, 0, ''),
                    ('rOther', 2, 'Target', 1, 50.0, 0, 10, 0, 0, self.UID),
                ))
            conn.executemany(
                'INSERT INTO race_participants(race_id,pid,name,driver_uid) VALUES(?,?,?,?)',
                (('rA', 1, 'Target', self.UID),
                 ('rB', 1, 'Other', self.OTHER_UID),
                 ('rAmb', 1, 'Other', self.OTHER_UID),
                 ('rEmpty', 1, 'Target', ''),
                 ('rOther', 2, 'Target', self.UID)))
            conn.executemany(
                'INSERT INTO incidents(race_id,ts,pid,name,kind,detail,other_pid,other_name) '
                'VALUES(?,?,?,?,?,?,?,?)',
                (
                    ('rA', 1, 1, 'Target', 'cut', 'owned pid', None, ''),
                    ('rOther', 2, 7, 'X', 'reset', 'owned other', 2, 'Target'),
                    ('rB', 3, 1, 'Other', 'cut', 'other owner same pid', None, ''),
                    ('rAmb', 4, 1, 'Target', 'cut', 'ambiguous mixed uid', None, ''),
                    ('rEmpty', 5, 1, 'Target', 'cut', 'empty uid', None, ''),
                    ('rB', 6, 3, 'Other', 'cut', 'unrelated', None, ''),
                ))
        self._seed_simple_for_target_only()
        fake = self._server_send()
        with mock.patch.object(events_api, 'send_events_cmd', side_effect=fake):
            response = self._post('/api/p0/players/uid/%s/reset-stats' % self.UID)
        self.assertEqual(200, response.status_code, response.get_json())
        payload = response.get_json()
        self.assertEqual(2, payload['removed']['incidents'])
        with p0_core._connect(self.db) as conn:
            remaining = [row[0] for row in conn.execute(
                'SELECT ts FROM incidents ORDER BY ts')]
        self.assertEqual([3, 4, 5, 6], remaining)

    def _seed_simple_for_target_only(self):
        with p0_core._connect(self.db) as conn:
            conn.execute(
                'INSERT INTO players(pid,name,first_seen,last_seen,races,wins,podiums,best_time) '
                'VALUES(1,?,?,?,?,?,?,?)', ('Target', 1, 2, 1, 1, 1, 50.0))

    def test_validation_roles_and_missing_records(self):
        anonymous = dashboard.app.test_client()
        self.assertEqual(401, anonymous.post(
            '/api/p0/players/uid/%s/reset-stats' % self.UID, json={}).status_code)
        viewer = self._client('reset_viewer')
        self.assertEqual(403, viewer.post(
            '/api/p0/players/uid/%s/reset-stats' % self.UID, json={}).status_code)
        bad = self._post('/api/p0/players/uid/not-a-uid/reset-stats')
        self.assertEqual(400, bad.status_code, bad.get_json())
        self.assertEqual(404, self._post(
            '/api/p0/players/uid/%s/reset-stats' % self.UID).status_code)
        self.assertEqual(404, self._post('/api/p0/players/7/reset-stats').status_code)

    def test_new_i18n_keys_exist_in_all_locales(self):
        keys = (
            'Сбросить статистику?',
            'Будут удалены миссии, заезды, рейтинг, инциденты и сезонные очки. '
            'Действие необратимо.',
            'Статистика игрока сброшена',
            'Статистика на сервере сброшена, но панель не обновилась — повторите или обновите.',
            'Статистика на сервере сброшена частично — повторите сброс или обновите.',
            'Не удалось отправить команду сброса статистики',
            'Сервер не подтвердил сброс статистики',
            'Сервер не смог выполнить сброс статистики',
            'Не удалось зафиксировать аудит сброса статистики',
            'Не удалось сбросить статистику игрока',
            'Игрок не найден',
            'Некорректный UID водителя',
            'Сброс статистики недоступен для этого игрока',
        )
        for code in LOCALES:
            data = json.loads((I18N_DIR / (code + '.json')).read_text(encoding='utf-8'))
            for key in keys:
                with self.subTest(locale=code, key=key):
                    self.assertIsInstance(data.get(key), str)
                    self.assertTrue(data[key].strip())


class PlayerResetUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p0 = read_asset('js/p0.js')

    def test_js_contract_and_localized_error_codes(self):
        for marker in (
            'data-card-action="',
            "'reset-stats'",
            'p0CardActionButton',
            'p0CardResetStats',
            'p0CardResetErrorMessage',
            '/reset-stats',
            'player_reset_cmd_failed',
            'player_reset_sync_timeout',
            'player_reset_apply_failed',
            'player_reset_audit_failed',
            'player_reset_db_failed',
            'server_partial',
            'Статистика на сервере сброшена, но панель не обновилась — повторите или обновите.',
            'Статистика на сервере сброшена частично — повторите сброс или обновите.',
            'Статистика игрока сброшена',
            'playerCard.cache = {}',
            'playerCard.lookup = null',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.p0)
        start = self.p0.index('function p0CardResetStats(')
        end = self.p0.index('function p0CardAction(', start)
        reset_block = self.p0[start:end]
        self.assertIn("p0Api(path, { method: 'POST' })", reset_block)
        self.assertNotIn('p0JsonBody', reset_block)

    @unittest.skipUnless(shutil.which('node'), 'node is required')
    def test_reset_actions_protocol_and_errors_in_node(self):
        source = self.p0.replace(
            'window.P0 = {',
            'window.P0 = {\n    _cardRender: p0CardRender,\n'
            '    _uidCardRender: p0CardUidRender,\n'
            '    _cardAction: p0CardAction,\n'
            '    _resetError: p0CardResetErrorMessage,\n'
            '    _cardState: function () { return playerCard; },', 1)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'p0.js').write_text(source, encoding='utf-8')
            (root / 'run.js').write_text(r"""
const fs = require('fs')
const assert = require('assert')
const elements = {}
const toasts = []
const apiCalls = []
let apiHandler = function () { return Promise.reject(new Error('unexpected api')) }
let confirmResult = true
const confirmCalls = []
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
    focus: function () {},
    querySelector: function () { return null },
    querySelectorAll: function () { return [] }
  }
}
function el(id) {
  if (!elements[id]) elements[id] = makeEl(id)
  return elements[id]
}
global.document = {
  readyState: 'loading',
  documentElement: { lang: 'ru' },
  activeElement: null,
  addEventListener: function () {},
  contains: function () { return false },
  getElementById: function (id) {
    if (id === 'p0ConfirmModal') return null
    return el(id)
  },
  querySelector: function () { return null },
  querySelectorAll: function () { return [] }
}
global.window = global
window.addEventListener = function () {}
window.console = console
window.confirm = function (message) { confirmCalls.push(String(message)); return confirmResult }
window.toast = function (message, type) { toasts.push({ message: String(message), type: type }) }
window.api = function (path, options) {
  apiCalls.push({ path: path, options: options || {} })
  return apiHandler(path, options || {})
}
global.p0SetModalOpen = function () {}
eval(fs.readFileSync(process.argv[2], 'utf8'))
const P0 = window.P0
const state = P0._state
const uid = 'b:0123456789abcdef'
state.roleKnown = true
state.role = 'operator'
state.historyModuleEnabled = true
const profile = {
  uid: uid,
  player: { name: 'Racer', pid: 7, last_seen: 1700000000, missions: 2,
    score: 100, avg_stars: 5, failures: 0, races: 1, race_score: 20 },
  missions: []
}
;(async function () {
  // Localized error mapping for every new protocol code.
  assert.strictEqual(P0._resetError({ status: 503, data: { code: 'player_reset_cmd_failed' } }),
    'Не удалось отправить команду сброса статистики')
  assert.strictEqual(P0._resetError({ status: 503, data: { code: 'player_reset_sync_timeout' } }),
    'Сервер не подтвердил сброс статистики')
  assert.strictEqual(P0._resetError({ status: 503, data: { code: 'player_reset_apply_failed' } }),
    'Сервер не смог выполнить сброс статистики')
  assert.strictEqual(P0._resetError({ status: 503, data: { code: 'player_reset_apply_failed', server_partial: true } }),
    'Статистика на сервере сброшена частично — повторите сброс или обновите.')
  assert.strictEqual(P0._resetError({ status: 503, data: { code: 'player_reset_audit_failed' } }),
    'Не удалось зафиксировать аудит сброса статистики')
  assert.strictEqual(P0._resetError({ status: 503, data: { code: 'player_reset_db_failed', server_reset: true } }),
    'Статистика на сервере сброшена, но панель не обновилась — повторите или обновите.')
  assert.strictEqual(P0._resetError({ status: 409 }),
    'Сброс статистики недоступен для этого игрока')

  // UID card button, viewer disabled, confirm cancel makes no POST.
  P0._cardState().open = true
  P0._uidCardRender({ uid: uid, name: 'Racer' }, profile)
  let body = el('p0-profile-body').innerHTML
  assert.ok(body.indexOf('data-card-action="reset-stats"') !== -1, body)
  assert.ok(body.indexOf('btn-danger-ghost') !== -1, body)
  state.role = 'viewer'
  P0._uidCardRender({ uid: uid, name: 'Racer' }, profile)
  body = el('p0-profile-body').innerHTML
  const viewerBtn = body.slice(body.indexOf('data-card-action="reset-stats"') - 160,
    body.indexOf('data-card-action="reset-stats"') + 220)
  assert.ok(viewerBtn.indexOf('disabled') !== -1, viewerBtn)
  state.role = 'operator'

  P0._uidCardRender({ uid: uid, name: 'Racer' }, profile)
  let resetCalls = []
  let reloadCalls = 0
  apiHandler = function (path, options) {
    if (path === '/api/p0/players/uid/' + encodeURIComponent(uid) + '/reset-stats') {
      resetCalls.push({ path: path, options: options || {} })
      return Promise.resolve({ success: true, ok: true, uid: uid, name: 'Racer',
        removed: { missions: 2, races: 1, season_points: 0, incidents: 0, participants: 0 },
        players_refreshed: 1, server_reset: true })
    }
    if (path === '/api/p0/players/uid/' + encodeURIComponent(uid)) {
      reloadCalls += 1
      return Promise.resolve({ success: true, uid: uid, player: {
        name: 'Racer', pid: 7, last_seen: 1700000000, missions: 0, score: 0,
        avg_stars: 0, failures: 0 }, missions: [] })
    }
    return Promise.reject(new Error('unexpected ' + path))
  }
  confirmResult = false
  await P0._cardAction('reset-stats', el('p0-profile-body'))
  assert.strictEqual(confirmCalls.length, 1)
  assert.ok(confirmCalls[0].indexOf('Racer') !== -1, confirmCalls[0])
  assert.strictEqual(resetCalls.length, 0)
  confirmResult = true
  await P0._cardAction('reset-stats', el('p0-profile-body'))
  assert.strictEqual(confirmCalls.length, 2)
  assert.strictEqual(resetCalls.length, 1)
  assert.strictEqual(resetCalls[0].options.method, 'POST')
  assert.strictEqual(resetCalls[0].options.body, undefined)
  assert.ok(!JSON.stringify(resetCalls[0].options).includes('Racer'))
  assert.ok(reloadCalls >= 1)
  assert.ok(toasts.some(t => t.message === 'Статистика игрока сброшена' && t.type === 'success'), JSON.stringify(toasts))

  // Old server_reset:false is not a success anymore.
  P0._uidCardRender({ uid: uid, name: 'Racer' }, profile)
  toasts.length = 0
  apiHandler = function (path) {
    if (path.indexOf('/reset-stats') !== -1) {
      return Promise.resolve({ success: true, ok: true, uid: uid, name: 'Racer',
        removed: {}, players_refreshed: 1, server_reset: false })
    }
    return Promise.reject(new Error('unexpected ' + path))
  }
  await P0._cardAction('reset-stats', el('p0-profile-body'))
  assert.ok(!toasts.some(t => t.type === 'success'))
  assert.strictEqual(el('p0-card-note').textContent, 'Сервер не подтвердил сброс статистики')
  assert.ok(toasts.some(t => t.message === 'Сервер не подтвердил сброс статистики' && t.type === 'error'))

  // DB failure after server ack shows the partial warning, not success.
  P0._uidCardRender({ uid: uid, name: 'Racer' }, profile)
  toasts.length = 0
  apiHandler = function (path) {
    if (path.indexOf('/reset-stats') !== -1) {
      const err = new Error('Failed to update player stats database')
      err.status = 503
      err.data = { success: false, code: 'player_reset_db_failed', server_reset: true }
      return Promise.reject(err)
    }
    return Promise.reject(new Error('unexpected ' + path))
  }
  await P0._cardAction('reset-stats', el('p0-profile-body'))
  assert.strictEqual(el('p0-card-note').textContent,
    'Статистика на сервере сброшена, но панель не обновилась — повторите или обновите.')
  assert.ok(toasts.some(t => t.message === 'Статистика на сервере сброшена, но панель не обновилась — повторите или обновите.' && t.type === 'warning'))

  // Partial server ack warning is localized, warning-styled, and keeps the card alive.
  P0._uidCardRender({ uid: uid, name: 'Racer' }, profile)
  toasts.length = 0
  apiHandler = function (path) {
    if (path.indexOf('/reset-stats') !== -1) {
      const err = new Error('Server partially applied player stats reset')
      err.status = 503
      err.data = { success: false, code: 'player_reset_apply_failed', server_partial: true }
      return Promise.reject(err)
    }
    return Promise.reject(new Error('unexpected ' + path))
  }
  await P0._cardAction('reset-stats', el('p0-profile-body'))
  assert.strictEqual(el('p0-card-note').textContent,
    'Статистика на сервере сброшена частично — повторите сброс или обновите.')
  assert.ok(toasts.some(t => t.message === 'Статистика на сервере сброшена частично — повторите сброс или обновите.' && t.type === 'warning'))
  assert.ok(el('p0-profile-body').innerHTML.indexOf('data-card-action="reset-stats"') !== -1)

  // A 409/503 error keeps the UID card intact and shows localized text.
  apiHandler = function (path) {
    if (path.indexOf('/reset-stats') !== -1) {
      const err = new Error('conflict')
      err.status = 409
      err.data = { success: false, code: 'conflict' }
      return Promise.reject(err)
    }
    return Promise.reject(new Error('unexpected ' + path))
  }
  await P0._cardAction('reset-stats', el('p0-profile-body'))
  assert.strictEqual(el('p0-card-note').textContent, 'Сброс статистики недоступен для этого игрока')
  assert.ok(el('p0-profile-body').innerHTML.indexOf('data-card-action="reset-stats"') !== -1)

  // PID cards (normal and ambiguous) no longer expose the reset-stats button.
  P0._cardState().open = true
  P0._cardRender({ pid: 7, name: 'Racer' }, {
    player: { name: 'Racer', pid: 7, races: 1, wins: 1, podiums: 1, best_time: 50 },
    results: [], incidents: []
  }, { success: true, bans: [], mutes: [], whitelist: [] }, [], null, '')
  body = el('p0-profile-body').innerHTML
  assert.ok(body.indexOf('data-card-action="reset-stats"') === -1, body)
  P0._cardRender({ pid: 7, name: 'Racer' }, null,
    { success: true, bans: [], mutes: [], whitelist: [] }, [], null, 'OtherName')
  body = el('p0-profile-body').innerHTML
  assert.ok(body.indexOf('data-card-action="reset-stats"') === -1, body)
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
