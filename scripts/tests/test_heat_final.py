import importlib
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from dashboard import p0_backend as backend
from scripts.dashboard_assets import bundle_index

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'heat_final_harness.lua'
PLUGIN = ROOT / 'plugins' / 'server' / 'KunetskaEvents'
def _runtime():
    for name in ('lua53', 'lua54'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class HeatFinalHarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')

        cls.temp = tempfile.mkdtemp(prefix='ke-heat-final-')
        plugin = Path(cls.temp) / 'Resources' / 'Server' / 'KunetskaEvents'
        (plugin / 'runtime').mkdir(parents=True)
        shutil.copy(PLUGIN / 'main.lua', plugin / 'main.lua')
        (plugin / 'admins.txt').write_text('111111\n', encoding='utf-8')
        (plugin / 'finish_point.txt').write_text('0.00|0.00|0.00|15.0|Test Finish\n', encoding='utf-8')
        (plugin / 'settings.txt').write_text(
            'language=ru\n'
            'allow_repair=0\n'
            'repair_mode=disq\n'
            'race_format=heat_final\n'
            'random_start=0\n'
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

    def _passes(self, *names):
        for name in names:
            self.assertIn('PASS ' + name, self.text)

    def test_heat_to_final_transition(self):
        self._passes(
            'heat_started_four',
            'heat_intermission',
            'heat_qualifiers_named',
            'heat_eliminated_named',
            'heat_blocks_second_start',
            'final_started_two',
            'final_only_qualifiers',
            'final_only_qualifiers_prepared',
            'final_winner_by_final',
            'history_two_stages',
        )

    def test_small_field_has_no_final(self):
        self._passes('small_field_no_final')

    def test_final_is_cancelled_when_finalists_leave(self):
        self._passes('final_cancelled_without_two', 'final_cancelled_scores_heat',
                     'final_cancelled_writes_race_amend')

    def test_three_player_finalist_disconnect_and_cancel(self):
        self._passes(
            'three_player_final_survives_finalist_disconnect',
            'three_player_nonqualifier_online_final_still_cancelled',
        )

    def test_three_player_final_timeout_closes_without_hang(self):
        self._passes('three_player_final_timeout_closes_without_hang')

    def test_heat_final_checkpoint_flow(self):
        self._passes('heat_final_cp_flow_and_diagnostics')

    def test_heat_final_per_pid_starts_and_late_join(self):
        self._passes(
            'final_prepare_uses_per_pid_starts',
            'heat_late_join_captures_start_and_gets_prepare',
            'final_missing_start_falls_back_to_available',
        )

    def test_finalist_pid_reuse_keeps_heat_snapshot_and_blocks_new_player(self):
        self._passes(
            'final_pid_reuse_amend_uses_heat_snapshot',
            'final_pid_reuse_new_player_not_in_final',
        )

    def test_existing_formats_are_unchanged(self):
        self._passes('sprint_unchanged', 'rally_checkpoints', 'drag_no_checkpoints',
                     'drag_powerups_off', 'rally_surface_both_pick',
                     'rally_car_matches_surface', 'rally_surface_broadcast',
                     'picker_retry_uses_next_pid', 'picker_retry_launches')

    def test_harness_has_no_failures(self):
        self.assertEqual(0, self.failures, self.text + '\n--- prints ---\n' + self.prints)
        self.assertNotIn('FAIL', self.text)


class HeatFinalDashboardTests(unittest.TestCase):
    def test_race_format_allowlist_accepts_heat_final(self):
        source = (ROOT / 'dashboard' / 'events_api.py').read_text(encoding='utf-8')
        match = re.search(r'EVENTS_RACE_FORMATS\s*=\s*\(([^)]*)\)', source)
        self.assertIsNotNone(match)
        self.assertIn("'heat_final'", match.group(1))

    def test_p0_calendar_accepts_heat_final(self):
        source = ''.join(
            (ROOT / 'dashboard' / name).read_text(encoding='utf-8')
            for name in ('p0_backend.py', 'p0_calendar.py'))
        match = re.search(r'_CALENDAR_FORMATS\s*=\s*\(([^)]*)\)', source)
        self.assertIsNotNone(match)
        self.assertIn("'heat_final'", match.group(1))

    def test_dashboard_exposes_heat_final_option(self):
        html = bundle_index()
        self.assertIn('<option value="heat_final">', html)
        self.assertIn('ev-race-format-note', html)
        self.assertIn("case 'heat_final'", html)


class HeatFinalHistoryTests(unittest.TestCase):
    """The chosen history shape must be ingestible by p0_backend unchanged."""

    def test_two_stage_events_are_ingested(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'history.db')
            backend._init_db(db)
            with backend._connect(db) as conn:
                for stage, track, winner in (('heat', 'Test · отбор', 1),
                                             ('final', 'Test · финал', 2)):
                    race_id = 'race-' + stage
                    backend._process_event(conn, {'type': 'race_start', 'ts': 100, 'data': {
                        'race_id': race_id, 'mode': 'race', 'format': 'heat_final',
                        'stage': stage, 'car': 'Test car', 'track': track,
                        'participants': [{'pid': 1, 'name': 'P1'}, {'pid': 2, 'name': 'P2'}],
                    }})
                    backend._process_event(conn, {'type': 'race_end', 'ts': 200, 'data': {
                        'race_id': race_id, 'reason': 'all_finished', 'results': [
                            {'pid': 1, 'place': 1 if winner == 1 else 2, 'time': 60},
                            {'pid': 2, 'place': 1 if winner == 2 else 2, 'time': 61},
                        ],
                    }})
                races = [dict(row) for row in conn.execute(
                    'SELECT id,format,track FROM races ORDER BY id')]
                final_winner = conn.execute(
                    'SELECT pid FROM race_results WHERE race_id=? AND place=1',
                    ('race-final',)).fetchone()[0]

        self.assertEqual(['race-final', 'race-heat'], [race['id'] for race in races])
        self.assertEqual({'heat_final'}, {race['format'] for race in races})
        self.assertEqual({'Test · отбор', 'Test · финал'}, {race['track'] for race in races})
        self.assertEqual(2, final_winner)

    def test_race_amend_updates_scores_and_season_points_idempotently(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'history.db')
            backend._init_db(db)
            with backend._connect(db) as conn:
                conn.execute("INSERT INTO seasons(id,name,active) VALUES(1,'S1',1)")
                backend._process_event(conn, {'type': 'race_start', 'ts': 100, 'data': {
                    'race_id': 'race-heat', 'mode': 'race', 'format': 'heat_final',
                    'stage': 'heat', 'car': 'Test car', 'track': 'Test · отбор',
                    'participants': [{'pid': 1, 'name': 'P1'}, {'pid': 2, 'name': 'P2'}],
                }})
                backend._process_event(conn, {'type': 'race_end', 'ts': 200, 'data': {
                    'race_id': 'race-heat', 'reason': 'all_finished', 'results': [
                        {'pid': 1, 'name': 'P1', 'place': 1, 'time': 60, 'score': 0},
                        {'pid': 2, 'name': 'P2', 'place': 2, 'time': 61, 'score': 0},
                    ],
                }})
                ended_at = conn.execute(
                    'SELECT ended_at FROM races WHERE id=?', ('race-heat',)).fetchone()[0]
                amend = {'type': 'race_amend', 'ts': 250, 'data': {
                    'race_id': 'race-heat', 'format': 'heat_final', 'stage': 'heat',
                    'results': [
                        {'pid': 1, 'name': 'P1', 'place': 1, 'time': 60, 'score': 11},
                        {'pid': 2, 'name': 'P2', 'place': 2, 'time': 61, 'score': 9},
                    ],
                }}
                backend._process_event(conn, amend)
                backend._process_event(conn, amend)
                results = {
                    row['pid']: row['score']
                    for row in conn.execute(
                        'SELECT pid,score FROM race_results WHERE race_id=?', ('race-heat',))
                }
                points = {
                    row['pid']: row['points']
                    for row in conn.execute(
                        'SELECT pid,points FROM season_points WHERE season_id=1')
                }
                count = conn.execute(
                    'SELECT COUNT(*) FROM race_results WHERE race_id=?', ('race-heat',)).fetchone()[0]
                ended_after = conn.execute(
                    'SELECT ended_at FROM races WHERE id=?', ('race-heat',)).fetchone()[0]
        self.assertEqual({1: 11, 2: 9}, results)
        self.assertEqual({1: 11, 2: 9}, points)
        self.assertEqual(2, count)
        self.assertEqual(ended_at, ended_after)


if __name__ == '__main__':
    unittest.main()
