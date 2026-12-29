"""Track player ratings: track_votes storage, ingestion, aggregate, sidecar, API/UI."""
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts.tests.dashboard_fixture import app as dashboard
from dashboard import p0_backend, track_library as tl
from scripts.dashboard_assets import bundle_index

ROOT = Path(__file__).resolve().parents[2]
I18N_DIR = ROOT / 'dashboard' / 'static' / 'i18n'
P0_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'p0.css'
LOCALES = ('en', 'ru', 'de', 'es', 'fr', 'pl', 'pt-br')

MAP = '/levels/utah/info.json'
FP = '0123456789abcdef'
SIG = 'fedcba9876543210'
OTHER_MAP = '/levels/italy/info.json'


def straight_points(length=500.0, step=25.0, y=0.0):
    count = int(round(length / step))
    return [(i * step, y, 0.0) for i in range(count + 1)]


def points_for_length(length):
    """Distinct straight lines so different tracks never dedupe together."""
    count = max(2, int(round(length / 25.0)))
    return [(i * 25.0, 0.0, 0.0) for i in range(count + 1)]


def make_track(points, fmt='sprint', surface='asphalt', map_path=MAP,
               map_fp=FP, map_sig=SIG, race_id='race-1', name='',
               source='pending'):
    raw = {
        'map_path': map_path,
        'map_fp': map_fp,
        'map_sig': map_sig,
        'algo_version': tl.TRACK_ALGO_VERSION,
        'format': fmt,
        'surface': surface,
        'start': tuple(points[0]),
        'finish': tuple(points[-1]),
        'radius': 15,
        'length': tl.polyline_length(points),
        'route': [tuple(p) for p in points],
        'checkpoints': [],
        'race_id': race_id,
        'name': name,
        'client_build': 'test',
        'source': source,
    }
    track = tl.normalize_track(raw)
    track['source'] = source
    return track


def vote_line(race_id, track_id=0, pid=1, vote=1, ref='', name='Player',
              map_path=MAP, created=100):
    return json.dumps({
        'race_id': race_id,
        'vote_ref_race_id': ref,
        'track_id': track_id,
        'pid': pid,
        'name': name,
        'vote': vote,
        'map_path': map_path,
        'created': created,
    })


class TrackVotesBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.runtime = os.path.join(self.root, 'runtime')
        os.makedirs(self.runtime)
        self.db = os.path.join(self.root, 'kunetska.db')
        tl.ensure_schema(self.db)

    def add(self, length=500.0, **kwargs):
        return tl.add_track(self.db, make_track(
            points_for_length(length), **kwargs), dedupe=False)

    def write_votes(self, lines):
        path = os.path.join(self.runtime, 'track_votes.ndjson')
        with open(path, 'w', encoding='utf-8', newline='') as handle:
            for line in lines:
                handle.write(line + '\n')
        return path

    def db_rows(self, sql='SELECT * FROM track_votes ORDER BY id', params=()):
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        try:
            return [dict(row) for row in conn.execute(sql, params)]
        finally:
            conn.close()


class TrackVotesSchemaTests(unittest.TestCase):
    def test_init_track_tables_creates_votes_with_unique_race_pid(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, 'p0.db')
            conn = sqlite3.connect(db)
            conn.execute('CREATE TABLE races (id TEXT PRIMARY KEY)')
            conn.commit()
            conn.close()
            p0_backend._init_db(db)
            p0_backend._init_db(db)
            conn = sqlite3.connect(db)
            tables = {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            cols = {row[1] for row in conn.execute(
                'PRAGMA table_info(track_votes)')}
            indexes = {row[1] for row in conn.execute(
                'PRAGMA index_list(track_votes)')}
            conn.close()
            self.assertIn('track_votes', tables)
            for column in ('id', 'race_id', 'vote_ref_race_id', 'track_id',
                           'pid', 'name', 'vote', 'map_path', 'created'):
                self.assertIn(column, cols)
            self.assertTrue(any('race_pid' in name for name in indexes))
            self.assertTrue(any(name.startswith('track_votes_track') for name in indexes))
            self.assertTrue(any(name.startswith('track_votes_ref') for name in indexes))

    def test_rating_index_created_for_latest_vote_lookup(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, 'rating.db')
            tl.ensure_schema(db)
            conn = sqlite3.connect(db)
            indexes = {row[1] for row in conn.execute(
                'PRAGMA index_list(track_votes)')}
            conn.close()
            self.assertIn('track_votes_rating_idx', indexes)

    def test_ensure_schema_runs_once_for_repeated_polls(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, 'once.db')
            real_init = tl.init_track_tables
            real_backfill = tl.backfill_track_names
            with mock.patch.object(
                    tl, 'init_track_tables', side_effect=real_init) as init_mock, \
                 mock.patch.object(
                    tl, 'backfill_track_names',
                    side_effect=real_backfill) as backfill_mock:
                tl.ensure_schema(db)
                tl.ensure_schema(db)
                tl.list_tracks(db)
                tl.list_tracks(db)
                tl.get_track(db, 1)
            self.assertEqual(1, init_mock.call_count)
            self.assertEqual(1, backfill_mock.call_count)

    def test_ensure_schema_migrates_existing_db_without_recreating_tracks(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, 'old.db')
            tl.ensure_schema(db)
            track_id = tl.add_track(db, make_track(
                points_for_length(500), name='Old'))['id']
            conn = sqlite3.connect(db)
            conn.execute('DROP TABLE track_votes')
            conn.commit()
            conn.close()
            tl.ensure_schema(db)
            conn = sqlite3.connect(db)
            self.assertEqual(
                'track_votes',
                conn.execute("SELECT name FROM sqlite_master WHERE type='table' "
                             "AND name='track_votes'").fetchone()[0])
            self.assertEqual(track_id, conn.execute(
                'SELECT id FROM tracks').fetchone()[0])
            conn.close()


class TrackVotesIngestTests(TrackVotesBase):
    def test_consume_valid_and_bad_lines_upsert_and_skip(self):
        track = self.add(race_id='r-track')
        lines = [
            '# comment',
            '',
            vote_line('race-1', track_id=track['id'], pid=1, vote=1,
                      name='Alice', created=100),
            '{broken json',
            vote_line('race-1', track_id=track['id'], pid=2, vote=0,
                      name='Bob', created=101),
            json.dumps({'race_id': 'race-1', 'pid': 3, 'vote': 5}),
            json.dumps({'race_id': '', 'pid': 4, 'vote': 1}),
            'not-json',
        ]
        path = self.write_votes(lines)
        self.assertEqual(2, tl.consume_track_votes(self.db, self.runtime))
        self.assertFalse(os.path.exists(path))
        self.assertFalse(os.path.exists(path + '.processing'))
        rows = self.db_rows()
        self.assertEqual(2, len(rows))
        self.assertEqual((1, 100, 'Alice', track['id']),
                         (rows[0]['vote'], rows[0]['created'],
                          rows[0]['name'], rows[0]['track_id']))
        self.assertEqual(0, rows[1]['vote'])

        # Same (race_id, pid) upserts the previous choice.
        self.write_votes([vote_line(
            'race-1', track_id=track['id'], pid=1, vote=-1,
            name='Alice', created=200)])
        self.assertEqual(1, tl.consume_track_votes(self.db, self.runtime))
        rows = self.db_rows()
        self.assertEqual(2, len(rows))
        first = [row for row in rows if row['pid'] == 1][0]
        self.assertEqual(-1, first['vote'])
        self.assertEqual(200, first['created'])

    def test_vote_id_resolves_from_track_id_and_seen_and_late_resolve(self):
        track = self.add(500, race_id='orig-race')
        # Library vote carries track_id directly; heat_final generated vote
        # keeps its own race_id but resolves through vote_ref_race_id.
        lines = [
            vote_line('lib-race', track_id=track['id'], pid=1, vote=1,
                      created=10),
            vote_line('final-race', track_id=0, ref='orig-race', pid=2,
                      vote=1, created=11),
            # Newly generated track not ingested yet: stored with NULL track_id.
            vote_line('late-final', track_id=0, ref='late-race', pid=3,
                      vote=1, created=12),
        ]
        self.write_votes(lines)
        self.assertEqual(3, tl.consume_track_votes(self.db, self.runtime))
        rows = {row['race_id']: row for row in self.db_rows()}
        self.assertEqual(track['id'], rows['lib-race']['track_id'])
        self.assertEqual(track['id'], rows['final-race']['track_id'])
        self.assertEqual('orig-race', rows['final-race']['vote_ref_race_id'])
        self.assertIsNone(rows['late-final']['track_id'])

        # Track appears later (ke_track_submit/ingest): the next aggregate
        # resolves the pending vote through track_seen.
        late = self.add(800, race_id='late-race')
        ratings = tl.compute_track_ratings(self.db)
        self.assertEqual(2, ratings[track['id']]['likes'])
        self.assertEqual(1, ratings[late['id']]['likes'])
        rows = {row['race_id']: row for row in self.db_rows()}
        self.assertEqual(late['id'], rows['late-final']['track_id'])

    def test_resolve_unresolved_track_votes_direct(self):
        self.write_votes([vote_line(
            'pending-final', track_id=0, ref='pending-race', pid=5, vote=-1)])
        self.assertEqual(1, tl.consume_track_votes(self.db, self.runtime))
        self.assertIsNone(self.db_rows()[0]['track_id'])
        track = self.add(900, race_id='pending-race')
        self.assertEqual(1, tl.resolve_unresolved_track_votes(self.db))
        self.assertEqual(track['id'], self.db_rows()[0]['track_id'])


class TrackRatingsAggregateTests(TrackVotesBase):
    def test_latest_vote_per_track_pid_and_skip_excluded(self):
        track = self.add(500, race_id='r-a')
        other = self.add(700, race_id='r-b')
        lines = [
            # pid1 liked first, then disliked in a later race -> latest wins.
            vote_line('r-a1', track_id=track['id'], pid=1, vote=1, created=10),
            vote_line('r-a2', track_id=track['id'], pid=1, vote=-1, created=20),
            vote_line('r-a1', track_id=track['id'], pid=2, vote=1, created=10),
            # Skip is stored but never counted in likes/dislikes/score.
            vote_line('r-a1', track_id=track['id'], pid=3, vote=0, created=10),
            # other: 3 likes -> not new, explore bonus drops to zero.
            vote_line('r-b1', track_id=other['id'], pid=1, vote=1, created=10),
            vote_line('r-b1', track_id=other['id'], pid=2, vote=1, created=10),
            vote_line('r-b1', track_id=other['id'], pid=3, vote=1, created=10),
        ]
        self.write_votes(lines)
        self.assertEqual(len(lines), tl.consume_track_votes(self.db, self.runtime))
        ratings = tl.compute_track_ratings(self.db)
        stat = ratings[track['id']]
        self.assertEqual((1, 1, 1, 2), (stat['likes'], stat['dislikes'],
                                        stat['skips'], stat['rating_votes']))
        self.assertEqual(50, stat['rating_percent'])
        self.assertTrue(stat['rating_new'])
        # base = (5+1)/(10+2)=0.5; explore=0.15*(1-2/3)=0.05 -> 0.55
        self.assertAlmostEqual(0.55, stat['score'], places=6)
        other_stat = ratings[other['id']]
        self.assertEqual((3, 0, 3), (other_stat['likes'], other_stat['dislikes'],
                                     other_stat['rating_votes']))
        self.assertEqual(100, other_stat['rating_percent'])
        self.assertFalse(other_stat['rating_new'])
        self.assertAlmostEqual((5.0 + 3.0) / (10.0 + 3.0),
                               other_stat['score'], places=6)

    def test_only_skips_gives_no_percent_and_zero_real_votes(self):
        track = self.add(500, race_id='r-skip')
        self.write_votes([vote_line(
            'r-skip', track_id=track['id'], pid=1, vote=0)])
        tl.consume_track_votes(self.db, self.runtime)
        stat = tl.compute_track_ratings(self.db)[track['id']]
        self.assertEqual((0, 0, 0), (stat['likes'], stat['dislikes'],
                                     stat['rating_votes']))
        self.assertIsNone(stat['rating_percent'])
        self.assertTrue(stat['rating_new'])

    def test_rating_score_formula_constants(self):
        self.assertAlmostEqual(0.5 + 0.15, tl._rating_score(0, 0), places=6)
        self.assertAlmostEqual(0.55, tl._rating_score(1, 1), places=6)
        self.assertAlmostEqual(0.6153846, tl._rating_score(3, 0), places=6)
        self.assertAlmostEqual(0.75, tl._rating_score(10, 0), places=6)

    def test_repeated_polls_use_rating_cache_and_new_votes_invalidate(self):
        track = self.add(500, race_id='r-cache')
        self.write_votes([
            vote_line('r-cache', track_id=track['id'], pid=1, vote=1, created=1),
        ])
        tl.consume_track_votes(self.db, self.runtime)
        real_aggregate = tl._aggregate_track_ratings
        with mock.patch.object(
                tl, '_aggregate_track_ratings', side_effect=real_aggregate) as agg:
            first = tl.list_tracks(self.db)
            self.assertEqual(1, first[0]['likes'])
            tl.list_tracks(self.db)
            tl.get_track(self.db, track['id'])
            tl.compute_track_ratings(self.db)
            self.assertEqual(1, agg.call_count)
            # New vote invalidates the cache and is reflected immediately.
            self.write_votes([
                vote_line('r-cache2', track_id=track['id'], pid=2, vote=1,
                          created=2),
            ])
            tl.consume_track_votes(self.db, self.runtime)
            after = tl.list_tracks(self.db)
            self.assertEqual(2, after[0]['likes'])
            self.assertEqual(2, agg.call_count)
            # A later poll hits the refreshed cache.
            tl.get_track(self.db, track['id'])
            tl.list_tracks(self.db)
            self.assertEqual(2, agg.call_count)
            # Deleting/purging invalidates too.
            tl.delete_track(self.db, track['id'])
            tl.compute_track_ratings(self.db)
            self.assertEqual(3, agg.call_count)


class TrackRatingsSidecarTests(TrackVotesBase):
    def test_sidecar_header_rows_and_empty_without_votes(self):
        first = self.add(500, race_id='r1')
        second = self.add(700, race_id='r2')
        foreign = self.add(500, race_id='r3', map_path=OTHER_MAP)
        # No votes yet: header only, even when tracks exist.
        tl.write_track_ratings(self.db, self.runtime, map_path=MAP,
                               map_fp=FP, map_sig=SIG,
                               algo=tl.TRACK_ALGO_VERSION)
        path = os.path.join(self.runtime, 'tracks_rating.txt')
        with open(path, encoding='utf-8') as handle:
            self.assertEqual(
                ['KERATE|1|ke-route-v1|%s|%s' % (FP, SIG)],
                handle.read().splitlines())

        lines = [
            vote_line('r1', track_id=first['id'], pid=1, vote=1, created=1),
            vote_line('r1', track_id=first['id'], pid=2, vote=1, created=2),
            vote_line('r1', track_id=first['id'], pid=3, vote=-1, created=3),
            vote_line('r2', track_id=second['id'], pid=1, vote=-1, created=4),
            vote_line('r3', track_id=foreign['id'], pid=1, vote=1, created=5),
        ]
        self.write_votes(lines)
        tl.consume_track_votes(self.db, self.runtime)
        tl.write_track_ratings(self.db, self.runtime, map_path=MAP,
                               map_fp=FP, map_sig=SIG,
                               algo=tl.TRACK_ALGO_VERSION)
        with open(path, encoding='utf-8') as handle:
            out = handle.read().splitlines()
        self.assertEqual('KERATE|1|ke-route-v1|%s|%s' % (FP, SIG), out[0])
        self.assertEqual(3, len(out))
        rows = [line.split('|') for line in out[1:]]
        self.assertEqual([str(first['id']), str(second['id'])],
                         [row[0] for row in rows])
        self.assertEqual(['2', '0'], [row[2] for row in rows])
        self.assertEqual(['1', '1'], [row[3] for row in rows])
        first_score = float(rows[0][1])
        second_score = float(rows[1][1])
        self.assertAlmostEqual(tl._rating_score(2, 1), first_score, places=4)
        self.assertAlmostEqual(tl._rating_score(0, 1), second_score, places=4)
        self.assertRegex(rows[0][1], r'^\d+\.\d{4}$')

        # Empty context writes a neutral header without rows.
        tl.write_track_ratings(self.db, self.runtime, map_path='',
                               map_fp='', map_sig='', algo='')
        with open(path, encoding='utf-8') as handle:
            self.assertEqual(['KERATE|1|||'], handle.read().splitlines())

    def test_build_runtime_projection_writes_sidecar_and_keeps_index(self):
        track = self.add(500, race_id='r1')
        self.write_votes([
            vote_line('r1', track_id=track['id'], pid=1, vote=1),
            vote_line('r1', track_id=track['id'], pid=2, vote=-1),
        ])
        tl.consume_track_votes(self.db, self.runtime)
        tl.build_runtime_projection(
            self.db, self.runtime, map_path=MAP, map_fp=FP, map_sig=SIG,
            algo=tl.TRACK_ALGO_VERSION)
        with open(os.path.join(self.runtime, 'tracks_index.txt'),
                  encoding='utf-8') as handle:
            index_lines = handle.read().splitlines()
        self.assertEqual('INDEX|1|ke-route-v1|%s|%s' % (FP, SIG),
                         index_lines[0])
        self.assertTrue(index_lines[1].startswith('T|%d|' % track['id']))
        with open(os.path.join(self.runtime, 'tracks_rating.txt'),
                  encoding='utf-8') as handle:
            rating_lines = handle.read().splitlines()
        self.assertEqual('KERATE|1|ke-route-v1|%s|%s' % (FP, SIG),
                         rating_lines[0])
        self.assertEqual(2, len(rating_lines))
        parts = rating_lines[1].split('|')
        self.assertEqual([str(track['id']), '1', '1'], [parts[0], parts[2], parts[3]])
        self.assertAlmostEqual(0.55, float(parts[1]), places=4)


class TrackVotesCleanupTests(TrackVotesBase):
    def test_delete_track_cleans_votes_by_track_id_and_ref_race(self):
        track = self.add(500, race_id='r-del')
        other = self.add(700, race_id='r-keep')
        self.write_votes([
            vote_line('v1', track_id=track['id'], pid=1, vote=1),
            vote_line('v2', track_id=other['id'], pid=1, vote=1),
        ])
        tl.consume_track_votes(self.db, self.runtime)
        # Pending vote still referencing the deleted track's seen race_id.
        conn = sqlite3.connect(self.db)
        conn.execute(
            'INSERT INTO track_votes(race_id, vote_ref_race_id, track_id, pid, '
            'name, vote, map_path, created) VALUES(?,?,?,?,?,?,?,?)',
            ('v-pending', 'r-del', None, 2, 'Late', 1, MAP, 10))
        conn.commit()
        conn.close()
        self.assertTrue(tl.delete_track(self.db, track['id']))
        rows = self.db_rows()
        self.assertEqual(1, len(rows))
        self.assertEqual(other['id'], rows[0]['track_id'])

    def test_purge_tracks_cleans_votes_for_map_and_all(self):
        track = self.add(500, race_id='r-map')
        other = self.add(500, race_id='r-other', map_path=OTHER_MAP)
        self.write_votes([
            vote_line('v1', track_id=track['id'], pid=1, vote=1),
            vote_line('v2', track_id=other['id'], pid=1, vote=1),
            # Unresolved vote for the purged map is cleaned as well.
            vote_line('v3', track_id=0, pid=2, vote=1),
        ])
        tl.consume_track_votes(self.db, self.runtime)
        conn = sqlite3.connect(self.db)
        conn.execute(
            'INSERT INTO track_votes(race_id, vote_ref_race_id, track_id, pid, '
            'name, vote, map_path, created) VALUES(?,?,?,?,?,?,?,?)',
            ('v-pending', 'r-map', None, 3, 'Late', 1, MAP, 10))
        conn.commit()
        conn.close()
        self.assertEqual(1, tl.purge_tracks(self.db, MAP))
        rows = self.db_rows()
        self.assertEqual([other['id']], [row['track_id'] for row in rows])
        self.assertEqual(['v2'], [row['race_id'] for row in rows])
        self.assertEqual(1, tl.purge_tracks(self.db, None))
        self.assertEqual([], self.db_rows())


class TrackRatingsApiTests(unittest.TestCase):
    ROLES = {'viewer1': 'viewer', 'operator1': 'operator', 'admin1': 'admin'}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.runtime = os.path.join(self.root, 'runtime')
        os.makedirs(self.runtime)
        self.db = os.path.join(self.root, 'kunetska.db')
        self.pool = os.path.join(self.root, 'pool_config.json')
        self.settings = os.path.join(self.root, 'settings.txt')
        self.mods = os.path.join(self.root, 'mods')
        os.makedirs(self.mods)
        self.context = {
            'map_path': MAP, 'map_fp': FP, 'map_sig': SIG,
            'algo': tl.TRACK_ALGO_VERSION, 'name': 'Utah',
        }
        tl.ensure_schema(self.db)
        self.audit = mock.Mock()
        patchers = [
            mock.patch.object(dashboard, 'EVENTS_RUNTIME_DIR', self.runtime),
            mock.patch.object(dashboard, 'EVENTS_POOL_CFG_PATH', self.pool),
            mock.patch.object(dashboard, 'EVENTS_SETTINGS_PATH', self.settings),
            mock.patch.object(dashboard, 'MODS_DIR', self.mods),
            mock.patch.object(dashboard, 'get_server_config',
                              side_effect=lambda: {'Map': MAP}),
            mock.patch.object(dashboard, '_track_db_path', return_value=self.db),
            mock.patch.object(
                dashboard, '_track_current_map_context',
                side_effect=lambda *args, **kwargs: dict(self.context)),
            mock.patch.object(dashboard, 'local_user_enabled', return_value=True),
            mock.patch.object(dashboard, 'local_user_exists', return_value=False),
            mock.patch.object(
                dashboard, 'user_role',
                side_effect=lambda user: self.ROLES.get(user, 'viewer')),
            mock.patch.object(dashboard, 'audit_action', self.audit),
            mock.patch.object(dashboard, '_TRACK_WATCH_ENABLED', False),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = dashboard.app.test_client()

    def login(self, username):
        with self.client.session_transaction() as session:
            session['user'] = username
            session['auth_type'] = 'local'
        return self.client

    def add(self, length, **kwargs):
        return tl.add_track(self.db, make_track(
            points_for_length(length), **kwargs), dedupe=False)

    def test_list_and_detail_expose_rating_fields(self):
        zero = self.add(500, race_id='r1', name='Zero')
        mixed = self.add(700, race_id='r2', name='Mixed')
        liked = self.add(900, race_id='r3', name='Liked')
        lines = [
            vote_line('r2', track_id=mixed['id'], pid=1, vote=1),
            vote_line('r2', track_id=mixed['id'], pid=2, vote=-1),
            vote_line('r3', track_id=liked['id'], pid=1, vote=1),
            vote_line('r3', track_id=liked['id'], pid=2, vote=1),
            vote_line('r3', track_id=liked['id'], pid=3, vote=1),
            vote_line('r3', track_id=liked['id'], pid=4, vote=0),
        ]
        with open(os.path.join(self.runtime, 'track_votes.ndjson'),
                  'w', encoding='utf-8', newline='') as handle:
            handle.write('\n'.join(lines) + '\n')
        tl.consume_track_votes(self.db, self.runtime)
        client = self.login('viewer1')
        response = client.get('/api/events/tracks')
        self.assertEqual(200, response.status_code, response.get_json())
        payload = response.get_json()
        by_id = {track['id']: track for track in payload['tracks']}
        self.assertEqual([zero['id'], mixed['id'], liked['id']],
                         [track['id'] for track in payload['tracks']])
        z = by_id[zero['id']]
        self.assertEqual((0, 0, 0, None, True),
                         (z['likes'], z['dislikes'], z['rating_votes'],
                          z['rating_percent'], z['rating_new']))
        m = by_id[mixed['id']]
        self.assertEqual((1, 1, 2, 50, True),
                         (m['likes'], m['dislikes'], m['rating_votes'],
                          m['rating_percent'], m['rating_new']))
        l = by_id[liked['id']]
        self.assertEqual((3, 0, 3, 100, False),
                         (l['likes'], l['dislikes'], l['rating_votes'],
                          l['rating_percent'], l['rating_new']))
        detail = client.get('/api/events/tracks/%d' % mixed['id']).get_json()
        self.assertTrue(detail['success'])
        self.assertEqual(50, detail['track']['rating_percent'])
        self.assertEqual(1, detail['track']['likes'])
        self.assertEqual(1, detail['track']['dislikes'])

    def test_watch_tick_consumes_votes_force_publishes_and_resolves_late(self):
        # Establish the current map context via the real publish path.
        with mock.patch.object(dashboard, '_events_current_map_path',
                               return_value=MAP), \
             mock.patch.object(dashboard, 'scan_mod_maps', return_value=[]):
            self.assertTrue(dashboard.write_map_options())
        with open(os.path.join(self.runtime, 'current_map.txt'),
                  encoding='utf-8') as handle:
            map_parts = handle.read().strip().split('|')
        algo, map_fp, map_sig = map_parts[3], map_parts[1], map_parts[2]
        tick_context = {
            'map_path': MAP, 'map_fp': map_fp, 'map_sig': map_sig,
            'algo': algo, 'name': 'Utah',
        }
        track = tl.add_track(self.db, make_track(
            points_for_length(500), map_path=MAP, map_fp=map_fp,
            map_sig=map_sig, race_id='r-tick', name='Ticked'),
            dedupe=False)['id']
        with open(os.path.join(self.runtime, 'track_votes.ndjson'),
                  'w', encoding='utf-8', newline='') as handle:
            handle.write(vote_line(
                'r-tick', track_id=track, pid=1, vote=1) + '\n')
            # Late generated track vote: resolves after pending ingest below.
            handle.write(vote_line(
                'late-final', track_id=0, ref='late-race', pid=2, vote=-1) + '\n')
        with mock.patch.object(dashboard, '_track_settings',
                               return_value={'tracks_mode': 'library',
                                             'tracks_max': 25,
                                             'tracks_dedupe': True}), \
             mock.patch.object(dashboard, '_track_current_map_context',
                               side_effect=lambda *a, **k: dict(tick_context)):
            summary = dashboard._track_watch_tick(
                runtime_dir=self.runtime, db_path=self.db)
        self.assertEqual(2, summary['votes'])
        self.assertTrue(summary['published'])
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        votes = {row['race_id']: dict(row) for row in conn.execute(
            'SELECT * FROM track_votes')}
        conn.close()
        self.assertEqual(track, votes['r-tick']['track_id'])
        self.assertIsNone(votes['late-final']['track_id'])
        rating_path = os.path.join(self.runtime, 'tracks_rating.txt')
        with open(rating_path, encoding='utf-8') as handle:
            lines = handle.read().splitlines()
        self.assertEqual('KERATE|1|%s|%s|%s' % (algo, map_fp, map_sig), lines[0])
        self.assertEqual(2, len(lines))

        # Pending track arrives on a later tick: the pending vote resolves and
        # the sidecar is rewritten with both tracks.
        pending_dir = os.path.join(self.runtime, 'track_pending')
        os.makedirs(pending_dir, exist_ok=True)
        with open(os.path.join(pending_dir, 'late-race.trk'), 'w',
                  encoding='utf-8', newline='') as handle:
            handle.write(tl.format_trk(make_track(
                points_for_length(800), map_path=MAP, map_fp=map_fp,
                map_sig=map_sig, race_id='late-race', name='Late')))
        with mock.patch.object(dashboard, '_track_settings',
                               return_value={'tracks_mode': 'library',
                                             'tracks_max': 25,
                                             'tracks_dedupe': True}), \
             mock.patch.object(dashboard, '_track_current_map_context',
                               side_effect=lambda *a, **k: dict(tick_context)):
            summary = dashboard._track_watch_tick(
                runtime_dir=self.runtime, db_path=self.db)
        self.assertEqual(0, summary['votes'])
        self.assertEqual(1, summary['added'])
        self.assertTrue(summary['published'])
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        late_track = conn.execute(
            "SELECT id FROM tracks WHERE race_id='late-race'").fetchone()['id']
        late_vote = conn.execute(
            "SELECT track_id FROM track_votes WHERE race_id='late-final'").fetchone()
        conn.close()
        self.assertEqual(late_track, late_vote['track_id'])
        with open(rating_path, encoding='utf-8') as handle:
            lines = handle.read().splitlines()
        self.assertEqual(3, len(lines))
        ids = [line.split('|')[0] for line in lines[1:]]
        self.assertEqual(sorted([str(track), str(late_track)], key=int), ids)


class TrackRatingUiTests(unittest.TestCase):
    def test_ui_markup_and_css_show_rating_and_new_badge(self):
        html = bundle_index()
        for marker in (
                'rating_votes', 'rating_percent', 'rating_new',
                "evTrackTr('{percent}% · {count} голосов')",
                "evTrackTr('Оценок пока нет')",
                "evTrackTr('Обкатка')",
                'ev-track-badge--new', 'ev-track-rating'):
            with self.subTest(marker=marker):
                self.assertIn(marker, html)
        css = P0_CSS.read_text(encoding='utf-8')
        block = css[css.index('/* Track library'):css.index('/* Calendar tab')]
        self.assertIn('.ev-track-badge--new {', block)
        self.assertIn('.ev-track-rating {', block)
        self.assertNotIn('999px', block)
        self.assertNotIn('border-radius: 50%', block)

    def test_all_locales_cover_rating_keys(self):
        keys = ('Обкатка', '{percent}% · {count} голосов', 'Оценок пока нет')
        dictionaries = {}
        for code in LOCALES:
            data = json.loads((I18N_DIR / (code + '.json')).read_text(encoding='utf-8'))
            dictionaries[code] = data
            for key in keys:
                with self.subTest(locale=code, key=key):
                    self.assertIn(key, data)
                    self.assertTrue(isinstance(data[key], str) and data[key].strip())
                    if code != 'ru':
                        self.assertNotEqual(key, data[key])
        self.assertEqual('New', dictionaries['en']['Обкатка'])
        self.assertEqual('{percent}% · {count} votes',
                         dictionaries['en']['{percent}% · {count} голосов'])
        self.assertEqual('No ratings yet', dictionaries['en']['Оценок пока нет'])


if __name__ == '__main__':
    unittest.main()
