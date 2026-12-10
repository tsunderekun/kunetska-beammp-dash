import os
import sqlite3
import tempfile
import unittest
from contextlib import closing

from dashboard import p0_backend as backend


class SuspicionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = os.path.join(self.temp.name, 'history.db')
        backend._init_db(self.path)

    def race(self, race_id, ts, finish=60, participants=2, dnf=False, incidents=()):
        with backend._connect(self.path) as conn:
            backend._process_event(conn, {'type': 'race_start', 'ts': ts, 'data': {
                'race_id': race_id, 'track': 'track', 'format': 'sprint',
                'participants': [{'pid': i, 'name': str(i)} for i in range(1, participants + 1)]}})
            for kind in incidents:
                backend._process_event(conn, {'type': 'incident', 'ts': ts, 'data': {
                    'race_id': race_id, 'kind': kind}})
            results = [{'pid': i, 'place': i, 'time': finish + i - 1, 'dnf': dnf}
                       for i in range(1, participants + 1)]
            backend._process_event(conn, {'type': 'race_end', 'ts': ts + 1, 'data': {
                'race_id': race_id, 'results': results}})
            return dict(conn.execute('SELECT * FROM races WHERE id=?', (race_id,)).fetchone())

    def test_normal_and_short_finish(self):
        self.assertEqual(self.race('normal', 10)['suspicious'], 0)
        race = self.race('short', 20, finish=3)
        self.assertEqual((race['suspicious'], race['suspicion']), (1, 'short_finish'))

    def test_fast_against_median_and_minimum_samples(self):
        for i in range(5):
            self.race('prior' + str(i), 10 + i * 10, finish=100)
        race = self.race('fast', 100, finish=30)
        self.assertEqual((race['suspicious'], race['suspicion']), (1, 'fast_vs_median'))
        self.assertEqual(self.race('solo', 110, finish=30, participants=1)['suspicious'], 0)

    def test_incident_reasons_and_no_winner(self):
        incidents = ['cut'] * 2 + ['reset'] * 10
        race = self.race('incidents', 10, finish=3, incidents=incidents)
        self.assertEqual((race['suspicious'], race['suspicion']),
                         (1, 'short_finish,many_cuts,many_resets'))
        race = self.race('dnf', 20, finish=3, participants=1, dnf=True, incidents=incidents)
        self.assertEqual((race['suspicious'], race['suspicion']), (0, ''))

    def test_migration(self):
        old = os.path.join(self.temp.name, 'old.db')
        with closing(sqlite3.connect(old)) as conn, conn:
            conn.execute('CREATE TABLE races (id TEXT PRIMARY KEY, started_at INTEGER)')
            conn.execute("INSERT INTO races VALUES ('old', 1)")
        backend._init_db(old)
        backend._init_db(old)
        with backend._connect(old) as conn:
            row = conn.execute('SELECT suspicious,suspicion FROM races WHERE id=?', ('old',)).fetchone()
            self.assertEqual(tuple(row), (0, ''))


if __name__ == '__main__':
    unittest.main()
