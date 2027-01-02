"""Solo mission (taxi/delivery) history ingest and leaderboard points."""
import json
import os
import tempfile
import unittest

from flask import Flask

from dashboard import p0_core
from dashboard import p0_history


def _append_events(path, events):
    with open(path, 'a', encoding='utf-8') as handle:
        for item in events:
            handle.write(json.dumps(item, ensure_ascii=False) + '\n')


def _mission(pid, score, name=None, ts=1000, **extra):
    data = {
        'pid': pid, 'name': name or 'P%d' % pid, 'format': 'taxi',
        'tariff': 'comfort', 'score': score, 'stars': 5,
        'distance': 1500, 'time': 95, 'reason': 'completed',
    }
    data.update(extra)
    return {'ts': ts, 'type': 'mission_complete', 'data': data}


def _race_end(pid, score, race_id='r1', ts=1500):
    return {'ts': ts, 'type': 'race_end', 'data': {
        'race_id': race_id, 'reason': 'all_finished',
        'results': [{'pid': pid, 'name': 'P%d' % pid, 'place': 1, 'time': 50,
                     'penalty_sec': 0, 'score': score, 'dnf': False, 'disq': False}],
    }}


class _Runtime:
    def __init__(self, db_path):
        self.db_path = db_path

    def p0_endpoint(self, fn=None, **kwargs):
        if fn is None:
            return lambda func: func
        return fn


class MissionLeaderboardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='ke-missions-')
        self.addCleanup(self.temp.cleanup)
        self.db = os.path.join(self.temp.name, 'kunetska.db')
        self.events = os.path.join(self.temp.name, 'events.ndjson')
        p0_core._init_db(self.db)
        app = Flask(__name__)
        p0_history.register_history_routes(app, _Runtime(self.db))
        self.client = app.test_client()

    def _leaderboard(self, season_id=None):
        query = '' if season_id is None else '?season_id=%d' % season_id
        response = self.client.get('/api/p0/leaderboard' + query)
        self.assertEqual(200, response.status_code, response.json)
        return response.json

    def test_mission_only_points_appear_without_season(self):
        _append_events(self.events, [
            _mission(1, 147, name='kunetska'),
            _mission(1, 53, name='kunetska'),
            _mission(2, 30, name='other', format='delivery', tariff='cargo'),
        ])
        result = p0_history._ingest(self.db, self.events)
        self.assertEqual(3, result['read'])
        payload = self._leaderboard()
        self.assertIsNone(payload['season_id'])
        points = {row['pid']: (row['name'], row['points'])
                  for row in payload['leaderboard']}
        self.assertEqual({'kunetska': 200, 'other': 30},
                         {name: pts for name, pts in points.values()})
        with p0_core._connect(self.db) as conn:
            rows = conn.execute(
                'SELECT pid,name,format,tariff,score,stars,reason,ts,season_id '
                'FROM mission_results ORDER BY id').fetchall()
            self.assertEqual(3, len(rows))
            self.assertEqual(('kunetska', 'taxi', 'comfort', 147, 5, 'completed'),
                             (rows[0]['name'], rows[0]['format'], rows[0]['tariff'],
                              rows[0]['score'], rows[0]['stars'], rows[0]['reason']))
            self.assertIsNone(rows[0]['season_id'])
            player = conn.execute('SELECT name FROM players WHERE pid=1').fetchone()
            self.assertEqual('kunetska', player['name'])

    def test_race_and_mission_scores_are_summed_without_season(self):
        _append_events(self.events, [
            _race_end(1, 11),
            _mission(1, 147),
            _mission(2, 30),
        ])
        p0_history._ingest(self.db, self.events)
        points = {row['pid']: row['points']
                  for row in self._leaderboard()['leaderboard']}
        self.assertEqual({1: 158, 2: 30}, points)

    def test_active_season_includes_mission_points(self):
        with p0_core._connect(self.db) as conn:
            conn.execute("INSERT INTO seasons(id,name,active) VALUES(1,'S1',1)")
        _append_events(self.events, [
            {'ts': 900, 'type': 'race_start', 'data': {
                'race_id': 'r1', 'mode': 'race', 'format': 'sprint',
                'car': 'Covet', 'track': 'Test Track',
                'participants': [{'pid': 1, 'name': 'P1'}],
            }},
            _race_end(1, 11),
            _mission(1, 147, ts=1200),
            _mission(2, 30, name='other', ts=1300),
        ])
        p0_history._ingest(self.db, self.events)
        with p0_core._connect(self.db) as conn:
            seasons = {row['pid']: row['season_id'] for row in conn.execute(
                'SELECT pid,season_id FROM mission_results')}
            self.assertEqual({1: 1, 2: 1}, seasons)
            stored = {row['pid']: row['points'] for row in conn.execute(
                'SELECT pid,points FROM season_points WHERE season_id=1')}
            self.assertEqual({1: 158, 2: 30}, stored)
        for season_id in (None, 1):
            payload = self._leaderboard(season_id)
            self.assertEqual(1, payload['season_id'])
            points = {row['pid']: row['points'] for row in payload['leaderboard']}
            self.assertEqual({1: 158, 2: 30}, points)

    def test_rereading_same_journal_does_not_duplicate_points(self):
        _append_events(self.events, [_mission(1, 147)])
        first = p0_history._ingest(self.db, self.events)
        self.assertEqual(1, first['read'])
        second = p0_history._ingest(self.db, self.events)
        self.assertEqual(0, second['read'])
        with p0_core._connect(self.db) as conn:
            count = conn.execute('SELECT COUNT(*) FROM mission_results').fetchone()[0]
            self.assertEqual(1, count)
        points = {row['pid']: row['points']
                  for row in self._leaderboard()['leaderboard']}
        self.assertEqual({1: 147}, points)

    def test_failed_mission_recorded_with_zero_score(self):
        _append_events(self.events, [
            _mission(1, 150, name='driver'),
            _mission(2, 0, name='abandoned', reason='abandoned'),
            _mission(3, 0, name='timeout', format='delivery',
                     tariff='cargo', reason='timeout'),
        ])
        result = p0_history._ingest(self.db, self.events)
        self.assertEqual(3, result['read'])
        with p0_core._connect(self.db) as conn:
            rows = conn.execute(
                'SELECT pid,score,reason FROM mission_results ORDER BY id').fetchall()
            self.assertEqual(
                [(1, 150, 'completed'), (2, 0, 'abandoned'), (3, 0, 'timeout')],
                [(row['pid'], row['score'], row['reason']) for row in rows])
        payload = self._leaderboard()
        points = {row['pid']: row['points'] for row in payload['leaderboard']}
        self.assertEqual(150, points[1])
        for pid in (2, 3):
            self.assertIn(points.get(pid, 0), (0,))

    def test_malformed_mission_events_are_ignored(self):
        _append_events(self.events, [
            {'ts': 1000, 'type': 'mission_complete', 'data': {
                'name': 'nopid', 'format': 'taxi', 'tariff': 'econom',
                'score': 50, 'reason': 'completed'}},
            _mission(1, 'not-a-number'),
            {'ts': 1000, 'type': 'mission_complete', 'data': {
                'pid': 'bad', 'score': 50}},
            _mission(1, -1),
            _mission(1, 5001),
            _mission(1, 100, stars=6),
            _mission(1, 100, stars=-1),
            _mission(1, 100, distance=-1),
            _mission(1, 100, distance=50001),
            _mission(1, 100, time=-1),
            _mission(1, 100, stars='bad'),
            _mission(1, 100, distance='bad'),
            _mission(1, 100, time='bad'),
        ])
        p0_history._ingest(self.db, self.events)
        with p0_core._connect(self.db) as conn:
            count = conn.execute('SELECT COUNT(*) FROM mission_results').fetchone()[0]
            self.assertEqual(0, count)
        self.assertEqual([], self._leaderboard()['leaderboard'])

    def test_mission_bounds_accept_boundary_values(self):
        _append_events(self.events, [
            _mission(1, 0, stars=0, distance=0, time=0, reason='timeout'),
            _mission(2, 5000, stars=5, distance=50000, time=3600),
        ])
        result = p0_history._ingest(self.db, self.events)
        self.assertEqual(2, result['read'])
        with p0_core._connect(self.db) as conn:
            rows = conn.execute(
                'SELECT pid,score,stars,distance,time FROM mission_results ORDER BY pid').fetchall()
            self.assertEqual(
                [(1, 0, 0, 0, 0), (2, 5000, 5, 50000, 3600)],
                [(r['pid'], r['score'], r['stars'], r['distance'], r['time']) for r in rows])

    def test_uid_grouping_uses_latest_name_and_keeps_distinct_uids(self):
        uid_a = 'b:' + 'a' * 16
        uid_b = 'b:' + 'b' * 16
        _append_events(self.events, [
            _mission(1, 100, name='OldName', uid=uid_a, ts=1000),
            _mission(2, 50, name='NewName', uid=uid_a, ts=2000),
            _mission(3, 30, name='NewName', uid=uid_b, ts=1500),
            _mission(4, 20, name='Alice', ts=1600),
            _mission(5, 10, name='alice', ts=1700),
        ])
        p0_history._ingest(self.db, self.events)
        rows = self._leaderboard()['leaderboard']
        self.assertEqual(3, len(rows))
        by_uid = {row['uid']: row for row in rows}
        self.assertEqual(('NewName', 2, 150),
                         (by_uid[uid_a]['name'], by_uid[uid_a]['pid'],
                          by_uid[uid_a]['points']))
        self.assertEqual(('NewName', 3, 30),
                         (by_uid[uid_b]['name'], by_uid[uid_b]['pid'],
                          by_uid[uid_b]['points']))
        legacy = [row for row in rows if row['uid'] == ''][0]
        self.assertEqual(('alice', 5, 30),
                         (legacy['name'], legacy['pid'], legacy['points']))

    def test_uid_invalid_does_not_drop_mission(self):
        _append_events(self.events, [
            _mission(1, 40, name='BadUid', uid='"><script>alert(1)</script>'),
            _mission(2, 60, name='Mismatch', uid='p:1'),
        ])
        p0_history._ingest(self.db, self.events)
        with p0_core._connect(self.db) as conn:
            rows = conn.execute(
                'SELECT pid,score,driver_uid FROM mission_results ORDER BY pid').fetchall()
        self.assertEqual([(1, 40, ''), (2, 60, '')],
                         [(r['pid'], r['score'], r['driver_uid']) for r in rows])
        points = {row['name']: row['points']
                  for row in self._leaderboard()['leaderboard']}
        self.assertEqual({'BadUid': 40, 'Mismatch': 60}, points)

    def test_all_time_leaderboard_merges_legacy_name_into_unique_uid(self):
        uid_a = 'b:' + '1' * 16
        uid_b = 'b:' + '2' * 16
        uid_c = 'b:' + '3' * 16
        _append_events(self.events, [
            _mission(1, 300, name='Murk101', uid=uid_a, ts=1000),
            _mission(2, 100, name='Murk101', ts=2000),
            _mission(3, 7, name='Solo', ts=1500),
            _mission(4, 50, name='Twin', uid=uid_b, ts=1000),
            _mission(5, 60, name='twin', uid=uid_c, ts=1100),
            _mission(6, 10, name='TWIN', ts=1200),
            {'ts': 1600, 'type': 'race_end', 'data': {
                'race_id': 'rx', 'reason': 'all_finished',
                'results': [{'pid': 9, 'name': ' murk101 ', 'place': 1,
                             'time': 50, 'penalty_sec': 0, 'score': 20,
                             'dnf': False, 'disq': False}]}},
        ])
        p0_history._ingest(self.db, self.events)
        rows = self._leaderboard()['leaderboard']
        by_uid = {row['uid']: row for row in rows}
        legacy = {(row['name'], row['pid']): row['points']
                  for row in rows if row['uid'] == ''}
        self.assertEqual(5, len(rows))
        self.assertEqual(420, by_uid[uid_a]['points'])
        self.assertEqual(('Murk101', 2),
                         (by_uid[uid_a]['name'], by_uid[uid_a]['pid']))
        self.assertEqual(50, by_uid[uid_b]['points'])
        self.assertEqual(60, by_uid[uid_c]['points'])
        self.assertEqual({('Solo', 3): 7, ('TWIN', 6): 10}, legacy)

    def test_empty_data_keeps_leaderboard_empty(self):
        with open(self.events, 'w', encoding='utf-8'):
            pass
        result = p0_history._ingest(self.db, self.events)
        self.assertEqual(0, result['read'])
        self.assertEqual([], self._leaderboard()['leaderboard'])
        with p0_core._connect(self.db) as conn:
            conn.execute("INSERT INTO seasons(id,name,active) VALUES(1,'S1',1)")
        payload = self._leaderboard()
        self.assertEqual(1, payload['season_id'])
        self.assertEqual([], payload['leaderboard'])


if __name__ == '__main__':
    unittest.main()
