import importlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from dashboard import p0_backend as backend

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'season_points_harness.lua'
PLUGIN = ROOT / 'plugins' / 'server' / 'KunetskaEvents'

REQUIRED_PASSES = (
    'race_points_state_by_place',
    'race_points_race_end_results',
    'race_points_finish_order',
    'race_points_race_finish_events',
    'dnf_dq_score_zero',
    'derby_keeps_existing_formula',
    'heat_stage_scores_zero',
    'final_stage_awards_points',
    'heat_stands_when_one_finisher',
    'single_heat_final_awards_points',
)


def _runtime():
    for name in ('lua53', 'lua54'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class SeasonPointsLuaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')

        cls.temp = tempfile.mkdtemp(prefix='ke-season-points-')
        plugin = Path(cls.temp) / 'Resources' / 'Server' / 'KunetskaEvents'
        (plugin / 'runtime').mkdir(parents=True)
        shutil.copy(PLUGIN / 'main.lua', plugin / 'main.lua')
        (plugin / 'admins.txt').write_text('111111\n', encoding='utf-8')
        (plugin / 'finish_point.txt').write_text('0.00|0.00|0.00|15.0|Test Finish\n', encoding='utf-8')
        (plugin / 'active_pool.txt').write_text('covet|Ibishu Covet|base_a\n', encoding='utf-8')
        (plugin / 'settings.txt').write_text(
            'language=ru\n'
            'allow_repair=0\n'
            'repair_mode=disq\n'
            'race_format=sprint\n'
            'random_start=0\n'
            'bomzh_filter=1\n'
            'winter_tires=0\n'
            'ready_check_enabled=0\n'
            'countdown_sec=3\n'
            'finish_timeout=30\n'
            'checkpoints_enabled=0\n'
            'dnf_broken=0\n'
            'powerup_mode=off\n'
            'balance_enabled=0\n'
            'finish_radius=15\n',
            encoding='utf-8',
        )

        previous = os.getcwd()
        try:
            os.chdir(cls.temp)
            runtime.execute(HARNESS.read_text(encoding='utf-8'))
            cls.text = str(runtime.globals().results_text)
            cls.failures = int(runtime.globals().results_fail)
            cls.prints = str(runtime.globals().prints_text)
        finally:
            os.chdir(previous)
            shutil.rmtree(cls.temp, ignore_errors=True)

    def test_required_passes(self):
        for name in REQUIRED_PASSES:
            self.assertIn('PASS ' + name, self.text)

    def test_harness_has_no_failures(self):
        self.assertEqual(0, self.failures, self.text + '\n--- prints ---\n' + self.prints)
        self.assertNotIn('FAIL', self.text)


class SeasonPointsBackendTests(unittest.TestCase):
    def test_process_event_rebuilds_season_points(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'history.db')
            backend._init_db(db)
            with backend._connect(db) as conn:
                conn.execute("INSERT INTO seasons(id,name,active) VALUES(1,'S1',1)")
                backend._process_event(conn, {'type': 'race_start', 'ts': 100, 'data': {
                    'race_id': 'race-sprint', 'mode': 'race', 'format': 'sprint',
                    'car': 'Covet', 'track': 'Test track',
                    'participants': [{'pid': pid, 'name': f'P{pid}'} for pid in range(1, 6)],
                }})
                results = [
                    {'pid': 1, 'name': 'P1', 'place': 1, 'time': 50, 'penalty_sec': 0,
                     'score': 11, 'dnf': False, 'disq': False},
                    {'pid': 2, 'name': 'P2', 'place': 2, 'time': 51, 'penalty_sec': 0,
                     'score': 9, 'dnf': False, 'disq': False},
                    {'pid': 3, 'name': 'P3', 'place': 3, 'time': 52, 'penalty_sec': 0,
                     'score': 7, 'dnf': False, 'disq': False},
                    {'pid': 4, 'name': 'P4', 'place': None, 'time': 0, 'penalty_sec': 0,
                     'score': 0, 'dnf': True, 'disq': False},
                    {'pid': 5, 'name': 'P5', 'place': None, 'time': 0, 'penalty_sec': 0,
                     'score': 0, 'dnf': False, 'disq': True},
                ]
                backend._process_event(conn, {'type': 'race_finish', 'ts': 150, 'data': {
                    'race_id': 'race-sprint', 'pid': 1, 'name': 'P1', 'place': 1,
                    'time': 50, 'penalty_sec': 0, 'score': 11,
                    'dnf': False, 'disq': False,
                }})
                backend._process_event(conn, {'type': 'race_end', 'ts': 200, 'data': {
                    'race_id': 'race-sprint', 'reason': 'all_finished', 'results': results,
                }})
                # A derby keeps its own score, a heat stage carries zero.
                backend._process_event(conn, {'type': 'race_start', 'ts': 300, 'data': {
                    'race_id': 'race-derby', 'mode': 'derby', 'format': 'derby',
                    'car': 'Covet', 'track': 'Arena',
                    'participants': [{'pid': 1, 'name': 'P1'}, {'pid': 2, 'name': 'P2'}],
                }})
                backend._process_event(conn, {'type': 'race_end', 'ts': 400, 'data': {
                    'race_id': 'race-derby', 'reason': 'all_finished', 'results': [
                        {'pid': 1, 'name': 'P1', 'place': 1, 'time': 14,
                         'penalty_sec': 0, 'score': 300, 'dnf': False, 'disq': False},
                        {'pid': 2, 'name': 'P2', 'place': 2, 'time': 15,
                         'penalty_sec': 0, 'score': 285, 'dnf': False, 'disq': False},
                    ],
                }})
                backend._process_event(conn, {'type': 'race_start', 'ts': 500, 'data': {
                    'race_id': 'race-heat', 'mode': 'race', 'format': 'heat_final',
                    'stage': 'heat', 'car': 'Covet', 'track': 'Test · отбор',
                    'participants': [{'pid': 1, 'name': 'P1'}, {'pid': 2, 'name': 'P2'}],
                }})
                backend._process_event(conn, {'type': 'race_end', 'ts': 600, 'data': {
                    'race_id': 'race-heat', 'reason': 'all_finished', 'results': [
                        {'pid': 1, 'name': 'P1', 'place': 1, 'time': 40,
                         'penalty_sec': 0, 'score': 0, 'dnf': False, 'disq': False},
                        {'pid': 2, 'name': 'P2', 'place': 2, 'time': 41,
                         'penalty_sec': 0, 'score': 0, 'dnf': False, 'disq': False},
                    ],
                }})
                points = {
                    row['pid']: row['points']
                    for row in conn.execute(
                        'SELECT pid,points FROM season_points WHERE season_id=1')
                }
                stored = {
                    row['pid']: (row['score'], row['disq'], row['dnf'])
                    for row in conn.execute(
                        'SELECT pid,score,disq,dnf FROM race_results WHERE race_id=?',
                        ('race-sprint',))
                }
        self.assertEqual(points[1], 311)
        self.assertEqual(points[2], 294)
        self.assertEqual(points[3], 7)
        self.assertEqual(points[4], 0)
        self.assertEqual(points[5], 0)
        self.assertEqual(stored[1], (11, 0, 0))
        self.assertEqual(stored[4], (0, 0, 1))
        self.assertEqual(stored[5], (0, 1, 0))

    def test_rebuild_uses_driver_uid_schema_and_latest_name(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'history.db')
            backend._init_db(db)
            uid = 'b:' + 'a' * 16
            with backend._connect(db) as conn:
                conn.execute("INSERT INTO seasons(id,name,active) VALUES(1,'S1',1)")
                conn.execute(
                    "INSERT INTO races(id,format,started_at,ended_at,season_id) "
                    "VALUES('r1','sprint',100,150,1)")
                conn.execute(
                    "INSERT INTO race_results(race_id,pid,name,place,score,driver_uid) "
                    "VALUES('r1',1,'RaceName',1,20,?)", (uid,))
                conn.execute(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id,driver_uid) '
                    "VALUES(2,'MissionName','taxi','econom',30,5,100,60,"
                    "'completed',200,1,?)", (uid,))
                conn.execute(
                    'INSERT INTO mission_results(pid,name,format,tariff,score,stars,'
                    'distance,time,reason,ts,season_id) '
                    "VALUES(3,'Legacy',  'taxi','econom',10,5,100,60,"
                    "'completed',250,1)")
                backend._rebuild_season_points(conn, 1)
                rows = {row['driver_key']: dict(row) for row in conn.execute(
                    'SELECT driver_key,driver_uid,pid,name,points,legacy_carry '
                    'FROM season_points WHERE season_id=1')}
            self.assertEqual(uid, rows[uid]['driver_uid'])
            self.assertEqual(2, rows[uid]['pid'])
            self.assertEqual('MissionName', rows[uid]['name'])
            self.assertEqual(50, rows[uid]['points'])
            self.assertEqual(0, rows[uid]['legacy_carry'])
            self.assertEqual('legacy:name:legacy', rows['legacy:name:legacy']['driver_key'])
            self.assertEqual(10, rows['legacy:name:legacy']['points'])
            self.assertEqual('', rows['legacy:name:legacy']['driver_uid'])


if __name__ == '__main__':
    unittest.main()
