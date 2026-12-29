"""Track library dashboard API, migrations, projection and RBAC."""
import json
import os
import sqlite3
import tempfile
import unittest
import zipfile
from unittest import mock

from scripts.tests.dashboard_fixture import app as dashboard
from dashboard import p0_backend, track_api as track_api_mod, track_library as tl

MAP = '/levels/utah/info.json'
FP = '0123456789abcdef'
SIG = 'fedcba9876543210'
OTHER_MAP = '/levels/italy/info.json'


def straight_points(length=500.0, step=25.0, y=0.0):
    count = int(round(length / step))
    return [(i * step, y, 0.0) for i in range(count + 1)]


def rect_loop(width=200.0, height=200.0, x0=0.0, y0=0.0, per_side=20):
    corners = [(x0, y0), (x0 + width, y0), (x0 + width, y0 + height),
               (x0, y0 + height)]
    points = []
    for index in range(4):
        ax, ay = corners[index]
        bx, by = corners[(index + 1) % 4]
        for step in range(per_side):
            t = step / per_side
            points.append((ax + (bx - ax) * t, ay + (by - ay) * t, 0.0))
    return points


def make_track(points, fmt='sprint', surface='asphalt', start=None, finish=None,
               map_path=MAP, map_fp=FP, map_sig=SIG, race_id='race-1',
               name='', checkpoints=None, source='pending'):
    closed = fmt in tl.RING_FORMATS
    if start is None:
        start = points[0]
    if finish is None:
        finish = points[0] if closed else points[-1]
    raw = {
        'map_path': map_path,
        'map_fp': map_fp,
        'map_sig': map_sig,
        'algo_version': tl.TRACK_ALGO_VERSION,
        'format': fmt,
        'surface': surface,
        'start': tuple(start),
        'finish': tuple(finish),
        'radius': 15,
        'length': tl.polyline_length(points, closed=closed),
        'route': [tuple(p) for p in points],
        'checkpoints': checkpoints or [],
        'race_id': race_id,
        'name': name,
        'client_build': 'test',
        'source': source,
    }
    track = tl.normalize_track(raw)
    track['source'] = source
    return track


def trk_text(track, track_id=0):
    return tl.format_trk(track, track_id=track_id)


class TrackApiBase(unittest.TestCase):
    ROLES = {'admin1': 'admin', 'operator1': 'operator', 'viewer1': 'viewer'}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.runtime = os.path.join(self.root, 'runtime')
        self.pending = os.path.join(self.runtime, 'track_pending')
        os.makedirs(self.pending)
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
        self.client.application.config['TESTING'] = True

    def login(self, username):
        with self.client.session_transaction() as session:
            session['user'] = username
            session['auth_type'] = 'local'
        return self.client

    def write_pending(self, name, track=None, text=None):
        path = os.path.join(self.pending, name)
        with open(path, 'w', encoding='utf-8', newline='') as handle:
            handle.write(trk_text(track) if text is None else text)
        return path

    def db_rows(self, sql='SELECT * FROM tracks ORDER BY id', params=()):
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        try:
            return [dict(row) for row in conn.execute(sql, params)]
        finally:
            conn.close()

    def set_pool(self, **values):
        with open(self.pool, 'w', encoding='utf-8') as handle:
            json.dump(values, handle)


class TrackMigrationTests(unittest.TestCase):
    def test_init_db_creates_track_tables_idempotently(self):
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
            track_cols = {row[1] for row in conn.execute('PRAGMA table_info(tracks)')}
            seen_cols = {row[1] for row in conn.execute('PRAGMA table_info(track_seen)')}
            conn.close()
            self.assertIn('tracks', tables)
            self.assertIn('track_seen', tables)
            for column in ('id', 'map_path', 'map_fp', 'map_sig', 'algo_version',
                           'format', 'surface', 'finish_x', 'start_x', 'radius',
                           'length', 'route', 'checkpoints', 'route_hash',
                           'favorite', 'enabled', 'source', 'created_at',
                           'updated_at', 'last_used_at', 'times_used',
                           'seen_count', 'race_id', 'client_build', 'name'):
                self.assertIn(column, track_cols)
            for column in ('track_id', 'race_id', 'alias_track_id',
                           'similarity', 'reversed', 'seen_at'):
                self.assertIn(column, seen_cols)
            self.assertTrue(p0_backend.database_path())


class TrackIngestAndProjectionTests(TrackApiBase):
    def test_ingest_pending_dedup_and_bad_file(self):
        self.login('operator1')
        first = make_track(straight_points(500), race_id='r1', name='First')
        path = self.write_pending('r1.trk', first)
        response = self.client.post('/api/events/tracks/ingest')
        self.assertEqual(200, response.status_code, response.get_json())
        payload = response.get_json()
        self.assertEqual(1, payload['added'])
        self.assertEqual(0, payload['duplicates'])
        self.assertEqual(0, payload['rejected'])
        self.assertFalse(os.path.exists(path))
        rows = self.db_rows()
        self.assertEqual(1, len(rows))
        self.assertEqual('First', rows[0]['name'])
        self.assertEqual('r1', rows[0]['race_id'])
        # Audit + runtime projection.
        self.assertTrue(self.audit.called)
        self.assertEqual('tracks.ingest', self.audit.call_args.args[1])
        with open(os.path.join(self.runtime, 'current_map.txt'),
                  encoding='utf-8') as handle:
            self.assertEqual(
                '%s|%s|%s|ke-route-v1|Utah' % (MAP, FP, SIG),
                handle.read().strip())
        with open(os.path.join(self.runtime, 'tracks_index.txt'),
                  encoding='utf-8') as handle:
            index_lines = handle.read().splitlines()
        self.assertEqual('INDEX|1|ke-route-v1|%s|%s' % (FP, SIG),
                         index_lines[0])
        self.assertEqual(2, len(index_lines))
        parts = index_lines[1].split('|')
        self.assertEqual('T', parts[0])
        self.assertEqual(str(rows[0]['id']), parts[1])
        self.assertEqual('sprint', parts[2])
        self.assertEqual('asphalt', parts[3])
        self.assertEqual('0', parts[5])  # favorite
        self.assertEqual('1', parts[6])  # enabled
        track_file = os.path.join(self.runtime, 'tracks', '%d.trk' % rows[0]['id'])
        self.assertTrue(os.path.isfile(track_file))
        parsed = tl.parse_trk_file(track_file)
        self.assertEqual(rows[0]['id'], parsed['id'])
        self.assertEqual('First', parsed['name'])

        # Reversed duplicate updates seen_count and track_seen only.
        points = straight_points(500)
        dup = make_track(list(reversed(points)), start=points[-1],
                         finish=points[0], race_id='r2')
        self.write_pending('r2.trk', dup)
        response = self.client.post('/api/events/tracks/ingest')
        payload = response.get_json()
        self.assertEqual(0, payload['added'])
        self.assertEqual(1, payload['duplicates'])
        rows = self.db_rows()
        self.assertEqual(1, len(rows))
        self.assertEqual(2, rows[0]['seen_count'])
        seen = self.db_rows('SELECT * FROM track_seen ORDER BY id')
        self.assertEqual(['r1', 'r2'], [row['race_id'] for row in seen])
        self.assertEqual(1, seen[1]['reversed'])
        self.assertGreater(seen[1]['similarity'], 0.5)

        # A malformed file is quarantined and does not break the next ingest.
        bad_path = self.write_pending('bad.trk', text='not a trk\n')
        response = self.client.post('/api/events/tracks/ingest')
        self.assertEqual(200, response.status_code)
        payload = response.get_json()
        self.assertEqual(1, payload['rejected'])
        self.assertFalse(os.path.exists(bad_path))
        self.assertTrue(os.path.exists(bad_path + '.bad'))
        self.assertFalse(os.path.exists(bad_path + '.processing'))
        third = make_track(straight_points(600), race_id='r3')
        self.write_pending('r3.trk', third)
        payload = self.client.post('/api/events/tracks/ingest').get_json()
        self.assertEqual(1, payload['added'])

    def test_track_used_updates_usage_and_seen(self):
        self.login('operator1')
        track = make_track(straight_points(500), name='Used')
        result = tl.add_track(self.db, track)
        with open(os.path.join(self.runtime, 'track_used.txt'), 'w',
                  encoding='utf-8') as handle:
            handle.write('%d|race-9|1700000000\n' % result['id'])
        response = self.client.post('/api/events/tracks/ingest')
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertEqual(1, response.get_json()['used'])
        rows = self.db_rows()
        self.assertEqual(1700000000, rows[0]['last_used_at'])
        self.assertEqual(1, rows[0]['times_used'])
        self.assertEqual('race-9', rows[0]['race_id'])
        self.assertFalse(os.path.exists(
            os.path.join(self.runtime, 'track_used.txt')))
        seen = self.db_rows('SELECT * FROM track_seen ORDER BY id')
        self.assertEqual('used', seen[-1]['source'])
        # Projection published with the usage fields.
        with open(os.path.join(self.runtime, 'tracks_index.txt'),
                  encoding='utf-8') as handle:
            line = handle.read().splitlines()[1]
        parts = line.split('|')
        self.assertEqual('1', parts[7])      # times_used
        self.assertEqual('1700000000', parts[8])

    def test_list_filters_current_context_and_detail(self):
        self.login('viewer1')
        a = tl.add_track(self.db, make_track(straight_points(500)))
        b = tl.add_track(self.db, make_track(
            straight_points(500), surface='gravel'))
        c = tl.add_track(self.db, make_track(
            straight_points(500), map_fp='1111111111111111'))
        d = tl.add_track(self.db, make_track(
            straight_points(500), map_path=OTHER_MAP))
        response = self.client.get('/api/events/tracks')
        self.assertEqual(200, response.status_code, response.get_json())
        payload = response.get_json()
        self.assertEqual(MAP, payload['map_path'])
        self.assertEqual(FP, payload['map_fp'])
        self.assertEqual('library', payload['mode'])
        self.assertEqual(25, payload['max'])
        self.assertIs(True, payload['dedupe'])
        self.assertEqual([a['id'], b['id']], [t['id'] for t in payload['tracks']])
        self.assertEqual(2, payload['stats']['total'])
        self.assertEqual(2, payload['stats']['active'])
        self.assertEqual(0, payload['stats']['hidden'])
        self.assertIs(True, payload['tracks'][0]['active'])
        sprint_groups = [g for g in payload['groups'] if g['format'] == 'sprint']
        self.assertEqual(1, len(sprint_groups))
        self.assertEqual(2, sprint_groups[0]['active'])
        self.assertEqual(2, sprint_groups[0]['count'])
        self.assertEqual(25, sprint_groups[0]['limit'])
        self.assertEqual(0, sprint_groups[0]['hidden'])
        listed = payload['tracks'][0]
        self.assertNotIn('route', listed)
        self.assertIn('points_count', listed)
        self.assertEqual(0, listed['dup_count'])

        detail = self.client.get('/api/events/tracks/%d' % a['id']).get_json()
        self.assertTrue(detail['success'])
        self.assertGreater(len(detail['track']['route']), 2)
        self.assertEqual(404, self.client.get('/api/events/tracks/99999').status_code)

        all_payload = self.client.get('/api/events/tracks?map=all').get_json()
        self.assertEqual(4, len(all_payload['tracks']))
        self.assertIn(d['id'], [t['id'] for t in all_payload['tracks']])
        by_map = self.client.get(
            '/api/events/tracks?map=%s' % MAP).get_json()
        self.assertEqual({a['id'], b['id'], c['id']},
                         {t['id'] for t in by_map['tracks']})
        by_surface = self.client.get(
            '/api/events/tracks?map=%s&surface=gravel' % MAP).get_json()
        self.assertEqual([b['id']], [t['id'] for t in by_surface['tracks']])
        by_format = self.client.get(
            '/api/events/tracks?map=all&format=rally').get_json()
        self.assertEqual([], by_format['tracks'])
        self.assertEqual(400, self.client.get(
            '/api/events/tracks?format=derby').status_code)
        self.assertEqual(400, self.client.get(
            '/api/events/tracks?surface=lava').status_code)
        self.assertEqual(400, self.client.get(
            '/api/events/tracks?map=/etc/passwd').status_code)

    def test_rbac_favorite_enabled_delete_and_purge(self):
        viewer = self.login('viewer1')
        a = tl.add_track(self.db, make_track(straight_points(500)))['id']
        b = tl.add_track(self.db, make_track(straight_points(600)))['id']
        other = tl.add_track(self.db, make_track(
            straight_points(500), map_path=OTHER_MAP))['id']
        self.assertEqual(200, viewer.get('/api/events/tracks').status_code)
        self.assertEqual(403, viewer.post(
            '/api/events/tracks/%d/favorite' % a, json={'favorite': True}).status_code)
        self.assertEqual(403, viewer.delete(
            '/api/events/tracks/%d' % a).status_code)

        operator = self.login('operator1')
        response = operator.post(
            '/api/events/tracks/%d/favorite' % a, json={'favorite': True})
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertTrue(response.get_json()['track']['favorite'])
        self.assertEqual('tracks.favorite', self.audit.call_args.args[1])
        response = operator.post(
            '/api/events/tracks/%d/enabled' % a, json={'enabled': False})
        self.assertTrue(response.get_json()['success'])
        self.assertFalse(response.get_json()['track']['enabled'])
        self.assertEqual('tracks.enabled', self.audit.call_args.args[1])
        # Projection reflects the flags immediately.
        with open(os.path.join(self.runtime, 'tracks_index.txt'),
                  encoding='utf-8') as handle:
            lines = handle.read().splitlines()
        row_a = [line for line in lines if line.startswith('T|%d|' % a)][0]
        parts = row_a.split('|')
        self.assertEqual('1', parts[5])
        self.assertEqual('0', parts[6])
        # Toggle without explicit body flips the flag.
        toggled = operator.post('/api/events/tracks/%d/favorite' % a, json={}).get_json()
        self.assertFalse(toggled['track']['favorite'])

        response = operator.delete('/api/events/tracks/%d' % b)
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertEqual('tracks.delete', self.audit.call_args.args[1])
        self.assertFalse(os.path.exists(os.path.join(
            self.runtime, 'tracks', '%d.trk' % b)))
        self.assertEqual(404, operator.delete('/api/events/tracks/%d' % b).status_code)

        # Purge is admin-only.
        self.audit.reset_mock()
        self.assertEqual(403, operator.post(
            '/api/events/tracks/purge', json={'scope': 'map'}).status_code)
        self.assertFalse(any(call.args[1] == 'tracks.purge'
                             for call in self.audit.call_args_list))
        admin = self.login('admin1')
        response = admin.post('/api/events/tracks/purge', json={'scope': 'map'})
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertEqual(1, response.get_json()['deleted'])
        self.assertEqual('tracks.purge', self.audit.call_args.args[1])
        self.assertEqual([other], [row['id'] for row in self.db_rows()])
        self.assertEqual(400, admin.post(
            '/api/events/tracks/purge', json={'scope': 'weird'}).status_code)
        response = admin.post('/api/events/tracks/purge', json={'scope': 'all'})
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertEqual(1, response.get_json()['deleted'])
        self.assertEqual([], self.db_rows())
        self.assertEqual([], [name for name in os.listdir(
            os.path.join(self.runtime, 'tracks')) if name.endswith('.trk')])

    def test_projection_limit_keeps_favorites_and_manual(self):
        self.login('operator1')
        self.set_pool(tracks_mode='library', tracks_max=10,
                      tracks_dedupe=True)
        ids = []
        for index in range(12):
            points = straight_points(500 + index * 60)
            source = 'manual' if index == 1 else 'pending'
            result = tl.add_track(self.db, make_track(points, race_id='r%d' % index),
                                  source=source)
            ids.append(result['id'])
        # Oldest tracks become favourites, so they must survive the limit.
        tl.set_track_flags(self.db, ids[0], favorite=True, enabled=False)
        tl.set_track_flags(self.db, ids[2], favorite=True)
        self.assertTrue(dashboard._track_publish_context(force=True))
        with open(os.path.join(self.runtime, 'tracks_index.txt'),
                  encoding='utf-8') as handle:
            lines = handle.read().splitlines()
        t_lines = [line for line in lines if line.startswith('T|')]
        self.assertEqual(10, len(t_lines))
        kept = {int(line.split('|')[1]) for line in t_lines}
        self.assertTrue({ids[0], ids[1], ids[2]}.issubset(kept))
        # Remaining slots keep the oldest enabled tracks; the newest is dropped.
        self.assertIn(ids[4], kept)
        self.assertNotIn(ids[11], kept)
        files = [name for name in os.listdir(os.path.join(self.runtime, 'tracks'))
                 if name.endswith('.trk')]
        self.assertEqual(10, len(files))
        # Disabled track still carries enabled=0 in the index.
        row = [line for line in t_lines if line.startswith('T|%d|' % ids[0])][0]
        self.assertEqual('0', row.split('|')[6])
        # Hidden tracks remain in DB and are flagged in the API.
        self.assertEqual(12, len(self.db_rows()))
        payload = self.client.get('/api/events/tracks').get_json()
        self.assertEqual(12, payload['stats']['total'])
        self.assertEqual(10, payload['stats']['active'])
        self.assertEqual(2, payload['stats']['hidden'])
        by_id = {t['id']: t for t in payload['tracks']}
        self.assertTrue(by_id[ids[0]]['active'])
        self.assertFalse(by_id[ids[11]]['active'])
        self.assertTrue(by_id[ids[11]]['hidden_by_limit'])

    def test_projection_limit_is_per_bucket_and_hidden_restored(self):
        self.login('operator1')
        self.set_pool(tracks_mode='library', tracks_max=10, tracks_dedupe=True)
        sprint_ids = []
        for index in range(12):
            result = tl.add_track(self.db, make_track(
                straight_points(500 + index * 60), fmt='sprint',
                surface='asphalt', race_id='s%d' % index))
            sprint_ids.append(result['id'])
        gravel_ids = []
        for index in range(3):
            result = tl.add_track(self.db, make_track(
                straight_points(400 + index * 80), fmt='rally',
                surface='gravel', race_id='g%d' % index))
            gravel_ids.append(result['id'])
        asphalt_ids = []
        for index in range(2):
            result = tl.add_track(self.db, make_track(
                straight_points(450 + index * 90), fmt='rally',
                surface='asphalt', race_id='a%d' % index))
            asphalt_ids.append(result['id'])

        def index_ids():
            with open(os.path.join(self.runtime, 'tracks_index.txt'),
                      encoding='utf-8') as handle:
                lines = handle.read().splitlines()
            return {int(line.split('|')[1]) for line in lines
                    if line.startswith('T|')}

        self.assertTrue(dashboard._track_publish_context(force=True))
        kept = index_ids()
        hidden_sprint = set(sprint_ids) - kept
        self.assertEqual(2, len(hidden_sprint))
        self.assertTrue(set(sprint_ids[:10]).issubset(kept))
        self.assertTrue(set(gravel_ids).issubset(kept))
        self.assertTrue(set(asphalt_ids).issubset(kept))
        self.assertEqual(15, len(kept))
        # Hidden sprint tracks leave the runtime projection but stay in SQLite.
        for track_id in hidden_sprint:
            self.assertFalse(os.path.exists(os.path.join(
                self.runtime, 'tracks', '%d.trk' % track_id)))
        self.assertEqual(17, len(self.db_rows()))

        payload = self.client.get('/api/events/tracks').get_json()
        self.assertEqual('library', payload['mode'])
        self.assertEqual(10, payload['max'])
        self.assertEqual(17, payload['stats']['total'])
        self.assertEqual(15, payload['stats']['active'])
        self.assertEqual(2, payload['stats']['hidden'])
        groups = {g['key']: g for g in payload['groups']}
        self.assertEqual((10, 12, 10, 2), (
            groups['sprint']['active'], groups['sprint']['count'],
            groups['sprint']['limit'], groups['sprint']['hidden']))
        self.assertEqual((3, 3, 10, 0), (
            groups['rally:gravel']['active'], groups['rally:gravel']['count'],
            groups['rally:gravel']['limit'], groups['rally:gravel']['hidden']))
        self.assertEqual((2, 2, 10, 0), (
            groups['rally:asphalt']['active'], groups['rally:asphalt']['count'],
            groups['rally:asphalt']['limit'], groups['rally:asphalt']['hidden']))

        # Raising the limit restores hidden tracks without touching SQLite.
        self.set_pool(tracks_mode='library', tracks_max=25, tracks_dedupe=True)
        self.assertTrue(dashboard._track_publish_context(force=True))
        self.assertEqual(17, len(index_ids()))
        for track_id in hidden_sprint:
            self.assertTrue(os.path.exists(os.path.join(
                self.runtime, 'tracks', '%d.trk' % track_id)))
        self.assertEqual(17, len(self.db_rows()))
        payload = self.client.get('/api/events/tracks').get_json()
        self.assertEqual(17, payload['stats']['active'])
        self.assertEqual(0, payload['stats']['hidden'])
        self.assertEqual(25, payload['max'])

        # Lowering the limit again hides ordinary rows again, never deletes.
        self.set_pool(tracks_mode='library', tracks_max=10, tracks_dedupe=True)
        self.assertTrue(dashboard._track_publish_context(force=True))
        self.assertEqual(15, len(index_ids()))
        self.assertEqual(17, len(self.db_rows()))

    def test_generate_mode_ignores_pending_and_library_always_dedupes(self):
        self.login('operator1')
        self.set_pool(tracks_mode='generate', tracks_max=500, tracks_dedupe=False)
        payload = self.client.get('/api/events/tracks').get_json()
        self.assertEqual('generate', payload['mode'])
        self.assertEqual(100, payload['max'])
        self.assertIs(True, payload['dedupe'])
        track = make_track(straight_points(500), race_id='r1', name='Generated')
        path = self.write_pending('r1.trk', track)
        response = self.client.post('/api/events/tracks/ingest')
        self.assertEqual(200, response.status_code, response.get_json())
        body = response.get_json()
        self.assertEqual(0, body['added'])
        self.assertEqual(0, body['duplicates'])
        self.assertEqual(1, body['ignored'])
        self.assertFalse(os.path.exists(path))
        self.assertEqual([], self.db_rows())
        # Old mode names fall back to library and ingest normally.
        self.set_pool(tracks_mode='off', tracks_max=25, tracks_dedupe=False)
        payload = self.client.get('/api/events/tracks').get_json()
        self.assertEqual('library', payload['mode'])
        self.write_pending('r2.trk', make_track(
            straight_points(500), race_id='r2', name='Collected'))
        body = self.client.post('/api/events/tracks/ingest').get_json()
        self.assertEqual(1, body['added'])
        self.assertEqual(1, len(self.db_rows()))
        # Dedupe is forced on even though the old config says false.
        self.write_pending('r3.trk', make_track(
            straight_points(500), race_id='r3', name='Duplicate'))
        body = self.client.post('/api/events/tracks/ingest').get_json()
        self.assertEqual(0, body['added'])
        self.assertEqual(1, body['duplicates'])
        self.assertEqual(1, len(self.db_rows()))

    def test_purge_with_explicit_map_path(self):
        admin = self.login('admin1')
        a = tl.add_track(self.db, make_track(straight_points(500)))['id']
        other = tl.add_track(self.db, make_track(
            straight_points(500), map_path=OTHER_MAP))['id']
        response = admin.post('/api/events/tracks/purge',
                              json={'scope': 'map', 'map': OTHER_MAP})
        self.assertEqual(200, response.status_code)
        self.assertEqual(1, response.get_json()['deleted'])
        self.assertEqual([a], [row['id'] for row in self.db_rows()])
        self.assertNotIn(other, [row['id'] for row in self.db_rows()])
        self.assertFalse(os.path.exists(os.path.join(
            self.runtime, 'tracks', '%d.trk' % other)))


class CurrentMapFilesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.runtime = os.path.join(self.root, 'runtime')
        os.makedirs(self.runtime)
        self.db = os.path.join(self.root, 'kunetska.db')
        self.pool = os.path.join(self.root, 'pool_config.json')
        self.mods = os.path.join(self.root, 'mods')
        os.makedirs(self.mods)
        self.state = {'Map': MAP}
        self.mod_maps = []
        tl.ensure_schema(self.db)
        patchers = [
            mock.patch.object(dashboard, 'EVENTS_RUNTIME_DIR', self.runtime),
            mock.patch.object(dashboard, 'EVENTS_POOL_CFG_PATH', self.pool),
            mock.patch.object(dashboard, 'MODS_DIR', self.mods),
            mock.patch.object(dashboard, '_track_db_path', return_value=self.db),
            mock.patch.object(dashboard, '_events_current_map_path',
                              side_effect=lambda: self.state['Map']),
            mock.patch.object(dashboard, 'scan_mod_maps',
                              side_effect=lambda: list(self.mod_maps)),
            mock.patch.object(dashboard, 'get_server_config',
                              side_effect=lambda: dict(self.state)),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.set_pool()

    def set_pool(self, **values):
        with open(self.pool, 'w', encoding='utf-8') as handle:
            json.dump(values, handle)

    def current_map_line(self):
        with open(os.path.join(self.runtime, 'current_map.txt'),
                  encoding='utf-8') as handle:
            return handle.read().strip()

    def index_header(self):
        with open(os.path.join(self.runtime, 'tracks_index.txt'),
                  encoding='utf-8') as handle:
            return handle.read().splitlines()[0]

    def test_write_map_options_publishes_current_map_and_index(self):
        self.assertTrue(dashboard.write_map_options())
        line = self.current_map_line()
        parts = line.split('|')
        self.assertEqual(5, len(parts))
        self.assertEqual(MAP, parts[0])
        self.assertRegex(parts[1], r'^[0-9a-f]{16}$')
        self.assertRegex(parts[2], r'^[0-9a-f]{16}$')
        self.assertEqual('ke-route-v1', parts[3])
        self.assertTrue(parts[4])
        header = self.index_header().split('|')
        self.assertEqual(['INDEX', '1', 'ke-route-v1', parts[1], parts[2]],
                         header)

        # Changing the map changes map_path and map_fp.
        self.state['Map'] = OTHER_MAP
        self.assertTrue(dashboard.write_map_options())
        new_parts = self.current_map_line().split('|')
        self.assertEqual(OTHER_MAP, new_parts[0])
        self.assertNotEqual(parts[1], new_parts[1])
        self.assertNotEqual(parts[0:2], new_parts[0:2])
        self.assertEqual(new_parts[1], self.index_header().split('|')[3])

    def test_map_sig_tracks_mods_and_mod_map_fp_tracks_archive(self):
        self.assertTrue(dashboard.write_map_options())
        before = self.current_map_line().split('|')
        sig1 = before[2]
        # A new map-affecting mod (zip with levels/) changes map_sig.
        zip_path = os.path.join(self.mods, 'MapMod.zip')

        def write_zip(entries):
            with zipfile.ZipFile(zip_path, 'w') as archive:
                for name, content in entries.items():
                    archive.writestr(name, content)

        write_zip({'levels/mod_map/info.json': '{"name":"Mod Map"}'})
        self.assertTrue(dashboard.write_map_options())
        sig2 = self.current_map_line().split('|')[2]
        self.assertNotEqual(sig1, sig2)
        # Changing the archive content/size changes the signature again.
        write_zip({'levels/mod_map/info.json': '{"name":"Mod Map v2","extra":1}'})
        self.assertTrue(dashboard.write_map_options())
        sig3 = self.current_map_line().split('|')[2]
        self.assertNotEqual(sig2, sig3)

        # Ordinary vehicle mods and our own Kunetska archives do not change
        # map_sig: updating the client HUD must keep the track library visible.
        with zipfile.ZipFile(os.path.join(self.mods, 'CarMod.zip'), 'w') as archive:
            archive.writestr('vehicles/carmod/info.json', '{}')
        with open(os.path.join(self.mods, 'KunetskaEvents.zip'), 'wb') as handle:
            handle.write(b'new client hud zip')
        self.assertTrue(dashboard.write_map_options())
        self.assertEqual(sig3, self.current_map_line().split('|')[2])

        # A mod map's fingerprint depends on the map archive hash.
        self.mod_maps = [{
            'name': 'Mod Map', 'path': '/levels/mod_map/info.json',
            'type': 'mod', 'enabled': True, 'mod_file': 'MapMod.zip',
        }]
        self.state['Map'] = '/levels/mod_map/info.json'
        self.assertTrue(dashboard.write_map_options())
        mod_line = self.current_map_line().split('|')
        self.assertEqual('/levels/mod_map/info.json', mod_line[0])
        self.assertNotEqual(before[1], mod_line[1])
        write_zip({'levels/mod_map/info.json': '{"name":"Mod Map v3","extra":2}'})
        self.assertTrue(dashboard.write_map_options())
        changed = self.current_map_line().split('|')
        self.assertNotEqual(mod_line[1], changed[1])
        self.assertEqual(changed[1], self.index_header().split('|')[3])

    def test_watch_tick_publishes_mod_changes_and_map_change(self):
        self.assertTrue(dashboard.write_map_options())
        old_sig = self.current_map_line().split('|')[2]
        with zipfile.ZipFile(os.path.join(self.mods, 'ModA.zip'), 'w') as archive:
            archive.writestr('levels/mod_a/info.json', '{"name":"A"}')
        result = dashboard._track_watch_tick(runtime_dir=self.runtime,
                                             db_path=self.db)
        self.assertIn('published', result)
        new_sig = self.current_map_line().split('|')[2]
        self.assertNotEqual(old_sig, new_sig)
        self.state['Map'] = OTHER_MAP
        dashboard._track_watch_tick(runtime_dir=self.runtime, db_path=self.db)
        self.assertEqual(OTHER_MAP, self.current_map_line().split('|')[0])

    def test_empty_map_writes_neutral_current_map(self):
        self.state['Map'] = ''
        self.assertTrue(dashboard.write_map_options())
        self.assertEqual('||||', self.current_map_line())
        self.assertEqual('INDEX|1|||', self.index_header())

    def test_watch_tick_caches_settings_and_map_context_until_inputs_change(self):
        self.set_pool(tracks_mode='library', tracks_max=25, tracks_dedupe=True)
        with mock.patch.object(
                dashboard, '_track_current_map_context',
                wraps=dashboard._track_current_map_context) as context, \
             mock.patch.object(
                track_api_mod, '_track_settings_from_file',
                wraps=track_api_mod._track_settings_from_file) as settings_read:
            dashboard._track_watch_tick(
                runtime_dir=self.runtime, db_path=self.db)
            dashboard._track_watch_tick(
                runtime_dir=self.runtime, db_path=self.db)
            self.assertEqual(1, context.call_count)
            self.assertLessEqual(settings_read.call_count, 1)
            # Pool config mtime change re-reads settings without recomputing
            # the map context.
            self.set_pool(tracks_mode='generate', tracks_max=40,
                          tracks_dedupe=True)
            dashboard._track_watch_tick(
                runtime_dir=self.runtime, db_path=self.db)
            self.assertEqual(2, settings_read.call_count)
            self.assertEqual(1, context.call_count)
            # Map change recomputes the context.
            self.state['Map'] = OTHER_MAP
            dashboard._track_watch_tick(
                runtime_dir=self.runtime, db_path=self.db)
            self.assertEqual(2, context.call_count)

    def test_track_settings_cache_tracks_pool_config_mtime(self):
        self.set_pool(tracks_mode='library', tracks_max=25, tracks_dedupe=True)
        with mock.patch.object(
                track_api_mod, '_track_settings_from_file',
                wraps=track_api_mod._track_settings_from_file) as settings_read:
            first = dashboard._track_settings()
            second = dashboard._track_settings()
            self.assertEqual(1, settings_read.call_count)
            self.assertEqual(first, second)
            self.set_pool(tracks_mode='generate', tracks_max=50,
                          tracks_dedupe=False)
            third = dashboard._track_settings()
            self.assertEqual(2, settings_read.call_count)
            self.assertEqual('generate', third['tracks_mode'])
            self.assertEqual(50, third['tracks_max'])

    def test_track_runtime_fallback_is_private_and_not_predictable(self):
        with tempfile.TemporaryDirectory() as temp, \
                mock.patch.object(tempfile, 'tempdir', temp), \
                mock.patch.object(track_api_mod, '_TRACK_RUNTIME_FALLBACK', None), \
                mock.patch.object(dashboard, 'EVENTS_RUNTIME_DIR', None):
            path = dashboard._track_runtime_dir()
            self.assertTrue(os.path.isdir(path))
            normalized = path.replace('\\', '/')
            self.assertNotIn('/tmp/kunetska_', normalized)
            self.assertTrue(
                os.path.basename(path).startswith('ke_track_runtime_'), path)
            self.assertEqual(path, dashboard._track_runtime_dir())


class TrackPoolConfigTests(TrackApiBase):
    def test_pool_defaults_sanitizers_and_settings_file(self):
        cfg, _ = dashboard._build_events_pool_config([])
        self.assertEqual('library', cfg['tracks_mode'])
        self.assertEqual(25, cfg['tracks_max'])
        self.assertIs(True, cfg['tracks_dedupe'])
        # Invalid saved values fall back to defaults.
        self.set_pool(tracks_mode='weird', tracks_max='oops',
                      tracks_dedupe='bogus')
        cfg, _ = dashboard._build_events_pool_config([])
        self.assertEqual('library', cfg['tracks_mode'])
        self.assertEqual(25, cfg['tracks_max'])
        self.assertIs(True, cfg['tracks_dedupe'])
        # Old modes fall back to library; dedupe is always on.
        for legacy in ('prefer_library', 'collect', 'random', 'off'):
            with self.subTest(legacy=legacy):
                self.set_pool(tracks_mode=legacy, tracks_max=25,
                              tracks_dedupe=False)
                cfg, _ = dashboard._build_events_pool_config([])
                self.assertEqual('library', cfg['tracks_mode'])
                self.assertEqual(25, cfg['tracks_max'])
                self.assertIs(True, cfg['tracks_dedupe'])
        # Old limits > 100 clamp to 100; 25/100 stay; missing uses 25.
        for saved, expected in ((100, 100), (200, 100), (500, 100),
                                (25, 25), (5, 10), ('oops', 25)):
            with self.subTest(saved=saved):
                self.set_pool(tracks_mode='library', tracks_max=saved)
                cfg, _ = dashboard._build_events_pool_config([])
                self.assertEqual(expected, cfg['tracks_max'])
        self.set_pool(tracks_mode='generate')
        cfg, _ = dashboard._build_events_pool_config([])
        self.assertEqual('generate', cfg['tracks_mode'])
        self.assertEqual(25, cfg['tracks_max'])
        # Settings file writes only the new mode names and dedupe=1.
        dashboard.write_events_settings_file({
            'language': 'en', 'tracks_mode': 'random', 'tracks_max': 50,
            'tracks_dedupe': False,
        })
        with open(self.settings, encoding='utf-8') as handle:
            lines = handle.read().splitlines()
        self.assertIn('tracks_mode=library', lines)
        self.assertIn('tracks_max=50', lines)
        self.assertIn('tracks_dedupe=1', lines)
        dashboard.write_events_settings_file({
            'language': 'en', 'tracks_mode': 'off', 'tracks_max': 500,
            'tracks_dedupe': False,
        })
        with open(self.settings, encoding='utf-8') as handle:
            lines = handle.read().splitlines()
        self.assertIn('tracks_mode=library', lines)
        self.assertIn('tracks_max=100', lines)
        self.assertIn('tracks_dedupe=1', lines)
        self.assertEqual('library', dashboard._sanitize_tracks_mode(' OFF '))
        self.assertEqual('library', dashboard._sanitize_tracks_mode(' collect '))
        self.assertEqual('library', dashboard._sanitize_tracks_mode('prefer_library'))
        self.assertEqual('generate', dashboard._sanitize_tracks_mode('generate'))
        self.assertEqual('library', dashboard._sanitize_tracks_mode('library'))
        self.assertEqual('library', dashboard._sanitize_tracks_mode(None))
        self.assertEqual('library', dashboard._sanitize_tracks_mode(''))
        self.assertEqual(10, dashboard._sanitize_tracks_max(-5))
        self.assertEqual(25, dashboard._sanitize_tracks_max(True))
        self.assertEqual(100, dashboard._sanitize_tracks_max(500))
        self.assertIs(True, dashboard._sanitize_tracks_dedupe(False))
        self.assertIs(True, dashboard._sanitize_tracks_dedupe('0'))

    def test_pool_save_persists_tracks_settings_and_partial_post_keeps_them(self):
        self.commands = []
        with mock.patch.object(dashboard, 'EVENTS_ACTIVE_POOL_PATH',
                               os.path.join(self.root, 'active_pool.txt')), \
             mock.patch.object(dashboard, 'get_server_config',
                               side_effect=lambda: {'Map': MAP}), \
             mock.patch.object(dashboard, 'build_active_pool_entries',
                               return_value=(['pickup|Gavril D-Series|base'],
                                             {'active_count': 1})), \
             mock.patch.object(dashboard, 'send_events_cmd',
                               side_effect=lambda cmd: self.commands.append(cmd) or True), \
             mock.patch.object(dashboard, 'invalidate_events_pool_cache'), \
             mock.patch.object(dashboard, '_load_vanilla_power_ps', return_value={}), \
             mock.patch.object(dashboard, '_load_vanilla_transmission', return_value={}), \
             mock.patch.object(dashboard, '_vanilla_config_overlay', return_value={}), \
             mock.patch.object(dashboard, 'load_events_pool_config',
                               side_effect=lambda: dashboard._build_events_pool_config([])), \
             mock.patch.object(dashboard, 'clear_events_finish', return_value=True):
            self.login('admin1')
            response = self.client.post('/api/events/pool', json={
                'enabled_vanilla': ['pickup'], 'enabled_mods': [],
                'vehicle_classes': list(dashboard.EVENTS_CLASS_KEYS),
                'transmissions': list(dashboard.EVENTS_TRANSMISSION_KEYS),
                'tracks_mode': 'generate', 'tracks_max': 50,
                'tracks_dedupe': False,
            })
            self.assertEqual(200, response.status_code, response.get_json())
            config = response.get_json()['config']
            self.assertEqual('generate', config['tracks_mode'])
            self.assertEqual(50, config['tracks_max'])
            self.assertIs(True, config['tracks_dedupe'])
            with open(self.settings, encoding='utf-8') as handle:
                settings_text = handle.read()
            self.assertIn('tracks_mode=generate\n', settings_text)
            self.assertIn('tracks_max=50\n', settings_text)
            self.assertIn('tracks_dedupe=1\n', settings_text)
            with open(self.pool, encoding='utf-8') as handle:
                persisted = json.load(handle)
            self.assertEqual('generate', persisted['tracks_mode'])
            self.assertIs(True, persisted['tracks_dedupe'])
            # Partial save keeps the track settings.
            response = self.client.post('/api/events/pool',
                                        json={'language': 'en'})
            self.assertEqual(200, response.status_code, response.get_json())
            config = self.client.get('/api/events/pool').get_json()
            self.assertEqual('generate', config['tracks_mode'])
            self.assertEqual(50, config['tracks_max'])
            self.assertIs(True, config['tracks_dedupe'])
            # Legacy POST values are mapped to the new mode names.
            response = self.client.post('/api/events/pool', json={
                'language': 'en', 'tracks_mode': 'collect', 'tracks_max': 500,
                'tracks_dedupe': False,
            })
            self.assertEqual(200, response.status_code, response.get_json())
            config = response.get_json()['config']
            self.assertEqual('library', config['tracks_mode'])
            self.assertEqual(100, config['tracks_max'])
            self.assertIs(True, config['tracks_dedupe'])
            with open(self.settings, encoding='utf-8') as handle:
                settings_text = handle.read()
            self.assertIn('tracks_mode=library\n', settings_text)
            self.assertIn('tracks_max=100\n', settings_text)
            self.assertIn('tracks_dedupe=1\n', settings_text)


class TrackRunEndpointTests(TrackApiBase):
    def prepare_run_environment(self, mod_installed=True):
        mods_dir = os.path.join(self.root, 'server_mods')
        os.makedirs(mods_dir, exist_ok=True)
        if mod_installed:
            plugin_dir = os.path.join(mods_dir, 'KunetskaEvents')
            os.makedirs(plugin_dir, exist_ok=True)
            with open(os.path.join(plugin_dir, 'main.lua'), 'w',
                      encoding='utf-8') as handle:
                handle.write('-- test plugin\n')
        self.cmd_path = os.path.join(self.root, 'cmd.txt')
        self.active_pool = os.path.join(self.root, 'active_pool.txt')
        cfg = dashboard._build_events_pool_config([])[0]
        cfg['allow_repair'] = True
        cfg['repair_mode'] = 'allow'
        cfg['finish_radius'] = 18
        self.run_cfg = cfg
        patches = [
            mock.patch.object(dashboard, 'SERVER_MODS_DIR', mods_dir),
            mock.patch.object(dashboard, 'EVENTS_CMD_PATH', self.cmd_path),
            mock.patch.object(dashboard, 'EVENTS_ACTIVE_POOL_PATH',
                              self.active_pool),
            mock.patch.object(dashboard, 'load_events_pool_config',
                              side_effect=lambda: (dict(self.run_cfg), [])),
            mock.patch.object(
                dashboard, 'build_active_pool_entries',
                return_value=(['pickup|Gavril D-Series|base'],
                              {'active_count': 1})),
            mock.patch.object(dashboard, 'write_vehicle_classes',
                              return_value=True),
            # Commands are queued only while the server process is running.
            mock.patch.object(dashboard, 'get_server_process',
                              return_value={'running': True}),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def _audit_tracks_run(self):
        return [call for call in self.audit.call_args_list
                if len(call.args) > 1 and call.args[1] == 'tracks.run']

    def test_run_rbac_and_command_pool_projection_audit(self):
        self.prepare_run_environment()
        for name in ('_queue_events_command', 'load_events_pool_config',
                     'write_active_pool_file'):
            self.assertTrue(callable(getattr(dashboard, name, None)), name)
        track_id = tl.add_track(
            self.db, make_track(straight_points(500), name='Run target'))['id']

        viewer = self.login('viewer1')
        self.audit.reset_mock()
        denied = viewer.post('/api/events/tracks/%d/run' % track_id)
        self.assertEqual(403, denied.status_code)
        self.assertFalse(os.path.exists(self.cmd_path))
        self.assertEqual([], self._audit_tracks_run())

        operator = self.login('operator1')
        missing = operator.post('/api/events/tracks/99999/run')
        self.assertEqual(404, missing.status_code)
        response = operator.post('/api/events/tracks/%d/run' % track_id)
        self.assertEqual(200, response.status_code, response.get_json())
        payload = response.get_json()
        command = 'START_TRACK|%d|1|18|1' % track_id
        self.assertTrue(payload['success'])
        self.assertTrue(payload['queued'])
        self.assertEqual(command, payload['command'])
        self.assertEqual(track_id, payload['track']['id'])
        self.assertEqual('Run target', payload['track']['name'])
        self.assertEqual('sprint', payload['track']['format'])
        with open(self.cmd_path, encoding='utf-8') as handle:
            self.assertEqual(command + '\n', handle.read())
        with open(self.active_pool, encoding='utf-8') as handle:
            self.assertIn('pickup|Gavril D-Series|base\n', handle.read())
        with open(self.settings, encoding='utf-8') as handle:
            self.assertIn('finish_radius=18\n', handle.read())
        self.assertTrue(os.path.isfile(os.path.join(
            self.runtime, 'tracks', '%d.trk' % track_id)))
        with open(os.path.join(self.runtime, 'tracks_index.txt'),
                  encoding='utf-8') as handle:
            self.assertIn('T|%d|sprint|asphalt|' % track_id, handle.read())
        runs = self._audit_tracks_run()
        self.assertEqual(1, len(runs))
        detail = runs[0].args[2]
        self.assertEqual(track_id, detail['id'])
        self.assertEqual(command, detail['command'])
        self.assertEqual('sprint', detail['format'])

        # Admin is allowed too; repair/radius come from the active pool config.
        self.run_cfg['allow_repair'] = False
        self.run_cfg['repair_mode'] = 'disq'
        self.run_cfg['finish_radius'] = 15
        admin = self.login('admin1')
        second = admin.post('/api/events/tracks/%d/run' % track_id)
        self.assertEqual(200, second.status_code, second.get_json())
        second_cmd = 'START_TRACK|%d|0|15|1' % track_id
        self.assertEqual(second_cmd, second.get_json()['command'])
        with open(self.cmd_path, encoding='utf-8') as handle:
            self.assertEqual(command + '\n' + second_cmd + '\n', handle.read())
        self.assertEqual(2, len(self._audit_tracks_run()))

    def test_run_rejects_disabled_foreign_hidden_and_unsupported(self):
        self.prepare_run_environment()
        operator = self.login('operator1')
        self.audit.reset_mock()

        disabled = tl.add_track(
            self.db, make_track(straight_points(500), name='Disabled'))['id']
        tl.set_track_flags(self.db, disabled, enabled=False)
        response = operator.post('/api/events/tracks/%d/run' % disabled)
        self.assertEqual(409, response.status_code, response.get_json())
        self.assertEqual('track_disabled', response.get_json()['code'])

        foreign = tl.add_track(self.db, make_track(
            straight_points(500), map_path=OTHER_MAP, name='Foreign'))['id']
        response = operator.post('/api/events/tracks/%d/run' % foreign)
        self.assertEqual(409, response.status_code, response.get_json())
        self.assertEqual('track_foreign_context', response.get_json()['code'])

        unsupported = tl.add_track(self.db, make_track(
            straight_points(700), name='Bad format'), dedupe=False)['id']
        conn = sqlite3.connect(self.db)
        conn.execute("UPDATE tracks SET format='derby' WHERE id=?",
                     (unsupported,))
        conn.commit()
        conn.close()
        response = operator.post('/api/events/tracks/%d/run' % unsupported)
        self.assertEqual(409, response.status_code, response.get_json())
        self.assertEqual('track_unsupported_format',
                         response.get_json()['code'])

        self.set_pool(tracks_mode='library', tracks_max=10,
                      tracks_dedupe=True)
        ids = []
        for index in range(11):
            result = tl.add_track(self.db, make_track(
                straight_points(500 + index * 120), race_id='h%d' % index,
                name='Hidden %d' % index), dedupe=False)
            ids.append(result['id'])
        response = operator.post('/api/events/tracks/%d/run' % ids[-1])
        self.assertEqual(409, response.status_code, response.get_json())
        self.assertEqual('track_hidden_by_limit',
                         response.get_json()['code'])
        self.assertFalse(os.path.exists(self.cmd_path))
        self.assertEqual([], self._audit_tracks_run())

    def test_run_missing_mod_is_409_without_command_or_audit(self):
        self.prepare_run_environment(mod_installed=False)
        track_id = tl.add_track(
            self.db, make_track(straight_points(500), name='No mod'))['id']
        operator = self.login('operator1')
        self.audit.reset_mock()
        response = operator.post('/api/events/tracks/%d/run' % track_id)
        self.assertEqual(409, response.status_code, response.get_json())
        self.assertEqual('mod_missing', response.get_json()['code'])
        self.assertIn('не установлен', response.get_json()['error'])
        self.assertFalse(os.path.exists(self.cmd_path))
        self.assertEqual([], self._audit_tracks_run())


if __name__ == '__main__':
    unittest.main()
