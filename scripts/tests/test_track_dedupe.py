"""Track library: .trk format, normalization, dedupe and track_seen."""
import json
import os
import sqlite3
import tempfile
import unittest

from dashboard import track_library as tl


MAP = '/levels/utah/info.json'
FP = '0123456789abcdef'
SIG = 'fedcba9876543210'


def straight_points(length=500.0, step=25.0, y=0.0, z=0.0):
    count = int(round(length / step))
    return [(i * step, y, z) for i in range(count + 1)]


def rect_loop(width=200.0, height=200.0, x0=0.0, y0=0.0, per_side=20, z=0.0):
    corners = [(x0, y0), (x0 + width, y0), (x0 + width, y0 + height),
               (x0, y0 + height)]
    points = []
    for index in range(4):
        ax, ay = corners[index]
        bx, by = corners[(index + 1) % 4]
        for step in range(per_side):
            t = step / per_side
            points.append((ax + (bx - ax) * t, ay + (by - ay) * t, z))
    return points


def raw_track(points, fmt='sprint', surface='asphalt', start=None, finish=None,
              map_path=MAP, map_fp=FP, map_sig=SIG, algo=tl.TRACK_ALGO_VERSION,
              race_id='race-1', name='', radius=15, checkpoints=None,
              client_build='test'):
    closed = fmt in tl.RING_FORMATS
    if start is None:
        start = points[0]
    if finish is None:
        finish = points[0] if closed else points[-1]
    if checkpoints is None:
        checkpoints = []
    return {
        'map_path': map_path,
        'map_fp': map_fp,
        'map_sig': map_sig,
        'algo_version': algo,
        'format': fmt,
        'surface': surface,
        'start': tuple(start),
        'finish': tuple(finish),
        'radius': radius,
        'length': tl.polyline_length(points, closed=closed),
        'route': [tuple(p) for p in points],
        'checkpoints': checkpoints,
        'race_id': race_id,
        'name': name,
        'client_build': client_build,
    }


def normalized(points, **kwargs):
    return tl.normalize_track(raw_track(points, **kwargs))


class TrkFormatTests(unittest.TestCase):
    def test_format_and_parse_roundtrip(self):
        points = rect_loop(200, 200)
        track = normalized(points, fmt='ring', surface='asphalt',
                           checkpoints=[(0, 0, 0, 0), (5, 200, 0, 0)],
                           name='  Test | Track~name\n ')
        text = tl.format_trk(track, track_id=7)
        self.assertTrue(text.startswith('KETRK|1\n'))
        self.assertTrue(text.endswith('\nEND\n'))
        self.assertIn('\nID|7\n', text)
        self.assertNotIn('|', track['name'])
        parsed = tl.parse_trk_text(text)
        again = tl.normalize_track(parsed)
        self.assertEqual(track['format'], again['format'])
        self.assertEqual(track['route_hash'], again['route_hash'])
        self.assertAlmostEqual(track['length'], again['length'], places=1)
        self.assertEqual(len(track['checkpoints']), len(again['checkpoints']))
        # 2D points and CP index are recomputed onto the normalized route.
        for cp in again['checkpoints']:
            self.assertGreaterEqual(cp[0], 0)
            self.assertLess(cp[0], len(again['route']))

    def test_parse_rejects_malformed_documents(self):
        good = tl.format_trk(normalized(straight_points(500)))
        bad_cases = [
            good.replace('KETRK|1', 'KETRK|2'),
            good.replace('END\n', ''),
            good.replace('P|0.00|0.00|0.00', 'P|nan|0.00|0.00'),
            good.replace('FORMAT|sprint', 'FORMAT|figure8'),
            good.replace('SURFACE|asphalt', 'SURFACE|lava'),
            good.replace('ALGO|ke-route-v1', 'ALGO|ke-route-v2'),
            good.replace('MAP_FP|' + FP, 'MAP_FP|not-hex'),
            good.replace('LENGTH|500.00', 'LENGTH|99999.00'),
        ]
        for index, text in enumerate(bad_cases):
            with self.subTest(case=index):
                with self.assertRaises(tl.TrackFormatError):
                    tl.normalize_track(tl.parse_trk_text(text))

    def test_limits_on_points_and_checkpoints(self):
        track = normalized(straight_points(500))
        text = tl.format_trk(track)
        parsed = tl.parse_trk_text(text)
        parsed['checkpoints'] = [(0, 0, 0, 0)] * (tl.MAX_CHECKPOINTS + 1)
        with self.assertRaises(tl.TrackFormatError):
            tl.normalize_track(parsed)
        parsed['checkpoints'] = []
        too_many = text.replace('END\n', ''.join(
            'P|1.00|0.00|0.00\n' for _ in range(tl.MAX_ROUTE_POINTS + 1)) + 'END\n')
        with self.assertRaises(tl.TrackFormatError):
            tl.parse_trk_text(too_many)

    def test_resampling_is_uniform_and_bounded(self):
        route = tl.resample_polyline(straight_points(1000, step=100))
        self.assertLessEqual(len(route), tl.MAX_ROUTE_POINTS)
        self.assertGreater(len(route), 100)
        self.assertEqual((0.0, 0.0, 0.0), tuple(round(v, 2) for v in route[0]))
        self.assertEqual((1000.0, 0.0, 0.0), tuple(round(v, 2) for v in route[-1]))
        lengths = [tl._dist3(route[i], route[i + 1])
                   for i in range(len(route) - 1)]
        self.assertLess(max(lengths), tl.RESAMPLE_STEP_M + 1.0)


class DedupeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, 'tracks.db')
        tl.ensure_schema(self.db)

    def add(self, track, dedupe=True, source='pending'):
        return tl.add_track(self.db, track, dedupe=dedupe, source=source)

    def rows(self, sql='SELECT * FROM tracks ORDER BY id', params=()):
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        try:
            return [dict(row) for row in conn.execute(sql, params)]
        finally:
            conn.close()

    def test_exact_duplicate_merges_and_track_seen(self):
        first = normalized(straight_points(500), race_id='r1')
        self.assertFalse(self.add(first)['duplicate'])
        result = self.add(normalized(straight_points(500), race_id='r2'))
        self.assertTrue(result['duplicate'])
        rows = self.rows()
        self.assertEqual(1, len(rows))
        self.assertEqual(2, rows[0]['seen_count'])
        seen = self.rows('SELECT * FROM track_seen ORDER BY id')
        self.assertEqual(2, len(seen))
        self.assertEqual('r2', seen[1]['race_id'])
        self.assertEqual(result['id'], seen[1]['track_id'])
        self.assertEqual(0, seen[1]['reversed'])
        self.assertGreater(seen[1]['similarity'], 0.9)

    def test_reversed_open_track_is_duplicate_only_with_swapped_endpoints(self):
        points = straight_points(500)
        self.add(normalized(points))
        reversed_points = list(reversed(points))
        # Swapped start/finish -> mirrored duplicate.
        result = self.add(normalized(
            reversed_points, start=points[-1], finish=points[0]))
        self.assertTrue(result['duplicate'])
        self.assertTrue(result['reversed'])
        # Same road, same endpoints, opposite polyline order: still the same
        # geometry with the same start/finish, so it merges directly.
        same = self.add(normalized(
            reversed_points, start=points[0], finish=points[-1]))
        self.assertTrue(same['duplicate'])
        self.assertFalse(same['reversed'])
        # Different endpoints (shifted 100 m) -> separate track.
        shifted = [(x + 100.0, y, z) for x, y, z in points]
        mismatch = self.add(normalized(shifted))
        self.assertFalse(mismatch['duplicate'])
        self.assertEqual(2, len(self.rows()))

    def test_open_start_shift_beyond_25m_is_not_duplicate(self):
        points = straight_points(600)
        self.add(normalized(points))
        shifted = [(x + 100.0, y, z) for x, y, z in points]
        self.assertFalse(self.add(normalized(shifted))['duplicate'])

    def test_ring_cyclic_shift_and_reverse_are_duplicates(self):
        loop = rect_loop(200, 200, per_side=20)
        first = self.add(normalized(loop, fmt='ring', surface='gravel'))
        self.assertFalse(first['duplicate'])
        # Start moved to the opposite corner: same closed loop.
        shift = 40
        shifted = loop[shift:] + loop[:shift]
        dup_shift = self.add(normalized(shifted, fmt='ring', surface='gravel'))
        self.assertTrue(dup_shift['duplicate'])
        self.assertEqual(first['id'], dup_shift['id'])
        # Reversed loop, start still elsewhere.
        rev = list(reversed(loop))
        rev = rev[7:] + rev[:7]
        dup_rev = self.add(normalized(rev, fmt='ring', surface='gravel'))
        self.assertTrue(dup_rev['duplicate'])
        self.assertEqual(first['id'], dup_rev['id'])
        self.assertTrue(dup_rev['reversed'])
        rows = self.rows()
        self.assertEqual(1, len(rows))
        self.assertEqual(3, rows[0]['seen_count'])
        seen = self.rows('SELECT * FROM track_seen ORDER BY id')
        self.assertTrue(any(row['reversed'] for row in seen))
        duplicate_seen = [row for row in seen if row['similarity'] is not None]
        self.assertTrue(duplicate_seen)
        self.assertTrue(all(row['similarity'] > 0.8 for row in duplicate_seen))

    def test_ring_different_loop_and_parallel_loop_are_not_duplicates(self):
        loop = rect_loop(200, 200, per_side=20)
        first = self.add(normalized(loop, fmt='ring'))
        # Same size, shifted 35 m sideways: p95/max above 15/30.
        parallel = rect_loop(200, 200, x0=35.0, per_side=20)
        result = self.add(normalized(parallel, fmt='ring'))
        self.assertFalse(result['duplicate'])
        self.assertIsNotNone(result['alias_track_id'])
        self.assertEqual(first['id'], result['alias_track_id'])
        # Different length > 3%.
        bigger = rect_loop(220, 200, per_side=20)
        self.assertFalse(self.add(normalized(bigger, fmt='ring'))['duplicate'])

    def test_ring_loop_with_different_traversal_order_is_not_duplicate(self):
        # Two loops share the same geometric figure (a crossing X) but visit
        # the arms in a different order.
        arm = rect_loop(100, 100, per_side=8)
        other_order = arm[::2] + arm[1::2]
        self.add(normalized(arm, fmt='ring'))
        result = self.add(normalized(other_order, fmt='ring'))
        # Even if polyline metrics are close, ordering guard rejects it.
        self.assertFalse(result['duplicate'])

    def test_parallel_and_crossing_roads_are_not_duplicates(self):
        straight = straight_points(500, y=0.0)
        self.add(normalized(straight))
        # Parallel road 20 m away: start/finish within 25 m, p95 20 > 12.
        parallel = straight_points(500, y=20.0)
        result = self.add(normalized(parallel))
        self.assertFalse(result['duplicate'])
        self.assertIsNotNone(result['alias_track_id'])
        # Cross road: different endpoints (precondition fails).
        cross = [(250.0, -250.0 + i * 25.0, 0.0) for i in range(21)]
        cross_result = self.add(normalized(cross))
        self.assertFalse(cross_result['duplicate'])
        self.assertIsNone(cross_result['alias_track_id'])
        # Shaped path with the same endpoints but a 60 m bulge: max/p95 > 25.
        bulge = [(0.0, 0.0, 0.0), (250.0, 60.0, 0.0), (500.0, 0.0, 0.0)]
        bulge_track = normalized(bulge)
        # Its length is ~514 m (within the 25 m absolute tolerance).
        self.assertFalse(self.add(bulge_track)['duplicate'])
        self.assertEqual(4, len(self.rows()))

    def test_bucket_isolation(self):
        points = straight_points(500)
        base = self.add(normalized(points))['id']
        variants = [
            dict(map_fp='1111111111111111'),
            dict(map_sig='2222222222222222'),
            dict(fmt='rally'),
            dict(surface='gravel'),
            dict(map_path='/levels/italy/info.json'),
        ]
        for kwargs in variants:
            with self.subTest(kwargs=kwargs):
                # Different buckets never merge, even for identical geometry.
                result = self.add(tl.normalize_track(raw_track(points, **kwargs)))
                self.assertFalse(result['duplicate'])
                self.assertNotEqual(base, result['id'])
        # Different algorithm version never matches either.
        other_algo = normalized(points)
        other_algo['algo_version'] = 'ke-route-v2'
        result = self.add(other_algo)
        self.assertFalse(result['duplicate'])
        self.assertEqual(len(variants) + 2, len(self.rows()))

    def test_open_thresholds_and_similarity(self):
        base_points = straight_points(1000, step=50)
        base = normalized(base_points)
        # Small parallel offset inside thresholds: duplicate.
        ok = normalized(straight_points(1000, step=50, y=10.0))
        result = tl.compare_tracks(base, ok)
        self.assertTrue(result['duplicate'])
        self.assertFalse(result['reversed'])
        self.assertGreater(result['similarity'], 0.5)
        # 14 m offset: p95 > 12 -> not duplicate, still alias candidate.
        near = normalized(straight_points(1000, step=50, y=14.0))
        result = tl.compare_tracks(base, near)
        self.assertFalse(result['duplicate'])
        self.assertGreater(result['p95'], 12.0)
        # 30 m offset: start/finish precondition fails -> None.
        far = normalized(straight_points(1000, step=50, y=30.0))
        self.assertIsNone(tl.compare_tracks(base, far))
        # Length tolerance: 4% of 1000 = 40 m. Same endpoints, ~30 m longer
        # is a candidate (not necessarily a duplicate); ~60 m longer is not.
        import math
        y_ok = math.sqrt((1030.0 / 2.0) ** 2 - 500.0 ** 2)
        y_bad = math.sqrt((1060.0 / 2.0) ** 2 - 500.0 ** 2)
        longer_ok = normalized([(0.0, 0.0, 0.0), (500.0, y_ok, 0.0), (1000.0, 0.0, 0.0)])
        longer_bad = normalized([(0.0, 0.0, 0.0), (500.0, y_bad, 0.0), (1000.0, 0.0, 0.0)])
        self.assertIsNotNone(tl.compare_tracks(base, longer_ok))
        self.assertIsNone(tl.compare_tracks(base, longer_bad))
        # Spike above max limit even when p95 is low.
        spike = list(base_points[:-1]) + [(1000.0, 0.0, 0.0)]
        # A single point pushed 40 m away in Y creates max > 25 near the end.
        spike[10] = (spike[10][0], 45.0, 0.0)
        track = normalized(spike)
        result = tl.compare_tracks(base, track)
        self.assertIsNotNone(result)
        self.assertFalse(result['duplicate'])
        self.assertGreater(result['max'], 25.0)

    def test_dedupe_disabled_inserts_new_with_alias(self):
        track = normalized(straight_points(500))
        first = self.add(track, dedupe=False)
        second = self.add(normalized(straight_points(500), race_id='r2'), dedupe=False)
        self.assertFalse(first['duplicate'])
        self.assertFalse(second['duplicate'])
        self.assertNotEqual(first['id'], second['id'])
        self.assertEqual(first['id'], second['alias_track_id'])
        rows = self.rows()
        self.assertEqual(2, len(rows))
        self.assertEqual(1, rows[0]['seen_count'])

    def test_manual_source_survives_and_flags_update(self):
        result = self.add(normalized(straight_points(500)), source='manual')
        updated = tl.set_track_flags(self.db, result['id'], favorite=True,
                                     enabled=False)
        self.assertTrue(updated['favorite'])
        self.assertFalse(updated['enabled'])
        public = tl.get_track(self.db, result['id'])
        self.assertEqual('manual', public['source'])
        self.assertTrue(public['favorite'])

    def test_mode_and_limit_sanitizers(self):
        self.assertEqual('library', tl.normalize_track_mode(None))
        self.assertEqual('library', tl.normalize_track_mode(''))
        self.assertEqual('library', tl.normalize_track_mode('weird'))
        self.assertEqual('library', tl.normalize_track_mode('library'))
        self.assertEqual('generate', tl.normalize_track_mode('generate'))
        for legacy in ('prefer_library', 'collect', 'random', ' COLLECT '):
            self.assertEqual('library', tl.normalize_track_mode(legacy))
        self.assertEqual('generate', tl.normalize_track_mode('off'))
        self.assertEqual('generate', tl.normalize_track_mode(' OFF '))
        self.assertEqual(25, tl.sanitize_tracks_max(None))
        self.assertEqual(25, tl.sanitize_tracks_max('oops'))
        self.assertEqual(25, tl.sanitize_tracks_max(True))
        self.assertEqual(10, tl.sanitize_tracks_max(-5))
        self.assertEqual(25, tl.sanitize_tracks_max(25))
        self.assertEqual(100, tl.sanitize_tracks_max(100))
        self.assertEqual(100, tl.sanitize_tracks_max(200))
        self.assertEqual(100, tl.sanitize_tracks_max(500))

    def test_bucket_limits_split_rally_by_surface(self):
        self.assertEqual(('sprint', ''), tl.track_bucket('sprint', 'gravel'))
        self.assertEqual(('drag', ''), tl.track_bucket('drag', 'asphalt'))
        self.assertEqual(('rally', 'gravel'),
                         tl.track_bucket('rally', 'gravel'))
        self.assertEqual(('rally', 'asphalt'),
                         tl.track_bucket('rally', 'asphalt'))
        self.assertEqual('rally:gravel',
                         tl.track_bucket_key('rally', 'gravel'))
        self.assertEqual('sprint', tl.track_bucket_key('sprint', 'gravel'))
        ids_sprint = []
        for index in range(12):
            ids_sprint.append(self.add(normalized(
                straight_points(500 + index * 60), race_id='s%d' % index))['id'])
        ids_gravel = [self.add(normalized(
            straight_points(400 + index * 80), fmt='rally',
            surface='gravel', race_id='g%d' % index))['id'] for index in range(3)]
        ids_asphalt = [self.add(normalized(
            straight_points(450 + index * 90), fmt='rally',
            surface='asphalt', race_id='a%d' % index))['id'] for index in range(2)]
        # Promote the newest sprint track as a favourite: it survives the limit
        # and takes an ordinary slot, while the bucket still holds 10 active.
        tl.set_track_flags(self.db, ids_sprint[11], favorite=True)
        rows = self.rows()
        selected = tl.select_projection_rows(rows, 10)
        selected_ids = {int(row['id']) for row in selected}
        self.assertTrue(set(ids_sprint[:9]).issubset(selected_ids))
        self.assertIn(ids_sprint[11], selected_ids)
        self.assertNotIn(ids_sprint[10], selected_ids)
        self.assertTrue(set(ids_gravel).issubset(selected_ids))
        self.assertTrue(set(ids_asphalt).issubset(selected_ids))
        self.assertEqual(10, len([i for i in ids_sprint if i in selected_ids]))
        groups = {g['key']: g for g in tl.group_tracks(
            [tl.track_to_public(row) for row in rows], selected_ids, 10)}
        self.assertEqual((10, 12, 2), (
            groups['sprint']['active'], groups['sprint']['count'],
            groups['sprint']['hidden']))
        self.assertEqual((3, 3, 0), (
            groups['rally:gravel']['active'], groups['rally:gravel']['count'],
            groups['rally:gravel']['hidden']))
        self.assertEqual((2, 2, 0), (
            groups['rally:asphalt']['active'], groups['rally:asphalt']['count'],
            groups['rally:asphalt']['hidden']))
        # Group order: format order, rally surfaces gravel then asphalt.
        self.assertEqual(['sprint', 'rally:gravel', 'rally:asphalt'],
                         [g['key'] for g in tl.group_tracks(
                             [tl.track_to_public(row) for row in rows],
                             selected_ids, 10)])
        # Raising the limit returns the hidden tracks; DB still has all rows.
        selected25 = tl.select_projection_rows(rows, 25)
        self.assertEqual(17, len(selected25))
        self.assertEqual(17, len(rows))


if __name__ == '__main__':
    unittest.main()
