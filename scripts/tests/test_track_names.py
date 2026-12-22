"""Track library: generated Jitsi-style names, backfill and projection."""
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

from dashboard import track_library as tl


MAP = '/levels/utah/info.json'
FP = '0123456789abcdef'
SIG = 'fedcba9876543210'


def straight_points(length=500.0, step=25.0):
    count = int(round(length / step))
    return [(i * step, 0.0, 0.0) for i in range(count + 1)]


def make_track(points, name='', race_id='r1'):
    return tl.normalize_track({
        'map_path': MAP, 'map_fp': FP, 'map_sig': SIG,
        'algo_version': tl.TRACK_ALGO_VERSION, 'format': 'sprint',
        'surface': 'asphalt', 'start': points[0], 'finish': points[-1],
        'radius': 15, 'length': tl.polyline_length(points),
        'route': points, 'checkpoints': [], 'race_id': race_id,
        'name': name, 'client_build': 'test',
    })


class TrackNameGeneratorTests(unittest.TestCase):
    def test_generated_names_are_two_words_and_bounded(self):
        used = set()
        for _ in range(50):
            name = tl.generate_track_name(used)
            words = name.split(' ')
            self.assertEqual(2, len(words), name)
            self.assertTrue(all(words))
            self.assertLessEqual(len(name), 80)
            self.assertNotIn('|', name)
            self.assertNotIn(name.lower(), used)
            used.add(name.lower())

    def test_generated_name_respects_used_names_case_insensitive(self):
        with mock.patch.object(tl.secrets, 'choice',
                               side_effect=lambda seq: seq[0]):
            candidate = '%s %s' % (tl.TRACK_NAME_ADJECTIVES[0],
                                   tl.TRACK_NAME_NOUNS[0])
            name = tl.generate_track_name({candidate.lower()})
            self.assertNotEqual(candidate.lower(), name.lower())
            self.assertTrue(name.startswith(candidate + ' '))
            self.assertLessEqual(len(name), 80)

    def test_collision_fallback_uses_numeric_suffix(self):
        with mock.patch.object(tl.secrets, 'choice',
                               side_effect=lambda seq: seq[0]):
            candidate = '%s %s' % (tl.TRACK_NAME_ADJECTIVES[0],
                                   tl.TRACK_NAME_NOUNS[0])
            used = {candidate.lower(), (candidate + ' 2').lower()}
            name = tl.generate_track_name(used)
            self.assertEqual(candidate + ' 3', name)

    def test_all_combinations_used_still_returns_unique_name(self):
        all_names = {'%s %s' % (adj, noun)
                     for adj in tl.TRACK_NAME_ADJECTIVES
                     for noun in tl.TRACK_NAME_NOUNS}
        name = tl.generate_track_name(all_names)
        self.assertNotIn(name.lower(), {item.lower() for item in all_names})
        self.assertLessEqual(len(name), 80)


class TrackNameStorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, 'tracks.db')
        tl.ensure_schema(self.db)

    def rows(self):
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        try:
            return [dict(row) for row in conn.execute(
                'SELECT * FROM tracks ORDER BY id')]
        finally:
            conn.close()

    def test_add_track_generates_empty_name_and_keeps_given_name(self):
        first = tl.add_track(self.db, make_track(straight_points(500)))
        second = tl.add_track(self.db, make_track(
            straight_points(600), name='  Named | Track  ', race_id='r2'))
        rows = self.rows()
        self.assertEqual(first['id'], rows[0]['id'])
        self.assertTrue(rows[0]['name'])
        self.assertEqual(2, len(rows[0]['name'].split(' ')))
        self.assertEqual(second['id'], rows[1]['id'])
        self.assertEqual('Named Track', rows[1]['name'])
        self.assertNotEqual(rows[0]['name'].lower(), rows[1]['name'].lower())

    def test_dedupe_does_not_rename_existing_track(self):
        points = straight_points(500)
        first = tl.add_track(self.db, make_track(points, name='Keep Me'))
        dup = tl.add_track(self.db, make_track(
            points, name='Other Name', race_id='r2'))
        self.assertTrue(dup['duplicate'])
        self.assertEqual(first['id'], dup['id'])
        rows = self.rows()
        self.assertEqual(1, len(rows))
        self.assertEqual('Keep Me', rows[0]['name'])

    def test_backfill_is_idempotent_and_preserves_existing_names(self):
        conn = sqlite3.connect(self.db)
        for _ in range(3):
            conn.execute(
                "INSERT INTO tracks(map_path,map_fp,map_sig,algo_version,format,"
                "surface,name,length,route,route_hash,created_at,updated_at) "
                "VALUES(?,?,?,?,'sprint','asphalt','',500,'[]','hash',1,1)",
                (MAP, FP, SIG, tl.TRACK_ALGO_VERSION))
        conn.execute(
            "INSERT INTO tracks(map_path,map_fp,map_sig,algo_version,format,"
            "surface,name,length,route,route_hash,created_at,updated_at) "
            "VALUES(?,?,?,?,'sprint','asphalt','Existing Name',500,'[]','hash',1,1)",
            (MAP, FP, SIG, tl.TRACK_ALGO_VERSION))
        conn.commit()
        conn.close()

        tl.ensure_schema(self.db)
        first = self.rows()
        names = [row['name'] for row in first]
        self.assertEqual('Existing Name', names[3])
        for name in names[:3]:
            self.assertEqual(2, len(name.split(' ')))
        self.assertEqual(4, len({name.lower() for name in names}))

        tl.ensure_schema(self.db)
        second = self.rows()
        self.assertEqual(names, [row['name'] for row in second])

    def test_projection_and_api_include_generated_name(self):
        points = straight_points(500)
        result = tl.add_track(self.db, make_track(points))
        name = self.rows()[0]['name']
        self.assertTrue(name)
        runtime = os.path.join(self.tmp.name, 'runtime')
        tl.build_runtime_projection(
            self.db, runtime, map_path=MAP, map_fp=FP, map_sig=SIG,
            algo=tl.TRACK_ALGO_VERSION)
        trk_path = os.path.join(runtime, 'tracks', '%d.trk' % result['id'])
        parsed = tl.parse_trk_file(trk_path)
        self.assertEqual(name, parsed['name'])
        with open(os.path.join(runtime, 'tracks_index.txt'),
                  encoding='utf-8') as handle:
            line = [row for row in handle.read().splitlines()
                    if row.startswith('T|')][0]
        self.assertEqual(name, line.split('|')[9])
        public = tl.get_track(self.db, result['id'])
        self.assertEqual(name, public['name'])
        listed = tl.list_tracks(self.db)
        self.assertEqual(name, listed[0]['name'])

    def test_projection_fallback_for_blank_name(self):
        result = tl.add_track(self.db, make_track(straight_points(500)))
        # Force a blank name bypassing ensure_schema to test projection guard.
        conn = sqlite3.connect(self.db)
        conn.execute("UPDATE tracks SET name='' WHERE id=?", (result['id'],))
        conn.commit()
        conn.close()
        runtime = os.path.join(self.tmp.name, 'runtime')
        with mock.patch.object(tl, 'ensure_schema'):
            tl.build_runtime_projection(
                self.db, runtime, map_path=MAP, map_fp=FP, map_sig=SIG,
                algo=tl.TRACK_ALGO_VERSION)
        parsed = tl.parse_trk_file(os.path.join(
            runtime, 'tracks', '%d.trk' % result['id']))
        self.assertTrue(parsed['name'])
        self.assertEqual(2, len(parsed['name'].split(' ')))
        with open(os.path.join(runtime, 'tracks_index.txt'),
                  encoding='utf-8') as handle:
            line = [row for row in handle.read().splitlines()
                    if row.startswith('T|')][0]
        self.assertTrue(line.split('|')[9])
