"""Track library for KunetskaEvents.

The dashboard owns the canonical cache of generated race tracks (SQLite in
``dashboard/data/kunetska.db``).  The server plugin gets a small line-based
projection in ``Resources/Server/KunetskaEvents/runtime`` and the game client
receives a ``.trk`` file through ``ke_track``.

This module deliberately uses only the Python standard library.  It contains:

* the line-based ``.trk`` v1 parser/formatter;
* route validation, resampling and reverse/cyclic de-duplication;
* SQLite storage (``tracks`` and ``track_seen``);
* runtime projection (``current_map.txt``, ``tracks_index.txt``,
  ``tracks/<id>.trk``);
* ingestion of server-side ``track_pending/*.trk`` and ``track_used.txt``.

The contract for ``.trk`` and the runtime files lives in
``docs/contracts/track-cache.md``.
"""
import hashlib
import json
import logging
import math
import os
import re
import secrets
import sqlite3
import tempfile
import threading
import time

log = logging.getLogger(__name__)

TRACK_ALGO_VERSION = 'ke-route-v1'
TRACK_FORMATS = ('sprint', 'rally', 'drag', 'ring', 'heat_final')
RING_FORMATS = frozenset({'ring'})
TRACK_SURFACES = ('asphalt', 'gravel', 'mixed', 'dirt', 'snow')
TRACK_MODES = ('library', 'generate')
TRACK_MODE_DEFAULT = 'library'
TRACK_MAX_DEFAULT = 25
TRACK_MAX_MIN = 10
TRACK_MAX_MAX = 100
TRACK_DEDUPE_DEFAULT = True
RALLY_BUCKET_SURFACES = ('gravel', 'asphalt')
TRACK_RATING_ALGO = 'kerate-v1'
TRACK_RATING_NEW_VOTES = 3
TRACK_RATING_PRIOR_WEIGHT = 5.0
TRACK_RATING_PRIOR_TOTAL = 10.0
TRACK_RATING_EXPLORE_BONUS = 0.15
TRACK_RATING_EXPLORE_VOTES = 3.0

MAX_TRK_BYTES = 512 * 1024
MAX_ROUTE_POINTS = 2000
MIN_ROUTE_POINTS = 2
MAX_CHECKPOINTS = 64
MAX_COORD = 1000000.0
MAX_LENGTH = 50000.0
MIN_LENGTH = 1.0
RESAMPLE_STEP_M = 8.0
OPEN_SAMPLE_POINTS = 160
RING_SAMPLE_POINTS = 128

OPEN_START_FINISH_LIMIT = 25.0
OPEN_LENGTH_ABS = 25.0
OPEN_LENGTH_REL = 0.04
OPEN_P95_LIMIT = 12.0
OPEN_MAX_LIMIT = 25.0
RING_LENGTH_REL = 0.03
RING_P95_LIMIT = 15.0
RING_MAX_LIMIT = 30.0

# Sanity ranges for a single generated route.  They are intentionally wider
# than the generator's own limits so old/imported routes are not lost.
FORMAT_LENGTH_LIMITS = {
    'sprint': (50.0, 30000.0),
    'heat_final': (50.0, 30000.0),
    'rally': (100.0, 50000.0),
    'ring': (100.0, 20000.0),
    'drag': (50.0, 2000.0),
}

_MAP_PATH_RE = re.compile(r'/levels/[A-Za-z0-9_.\-]+/info\.json')
_HEX_RE = re.compile(r'^[0-9a-f]{8,64}$')
_RACE_ID_RE = re.compile(r'^[A-Za-z0-9_.\-]{1,64}$')

_DB_LOCK = threading.RLock()
_LOG = log
_SCHEMA_READY = {}
_RATINGS_CACHE = {}
_CACHE_LOCK = threading.Lock()

TRACK_SCHEMA_SQL = '''
    CREATE TABLE IF NOT EXISTS tracks (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      map_path TEXT NOT NULL,
      map_fp TEXT NOT NULL DEFAULT '',
      map_sig TEXT NOT NULL DEFAULT '',
      algo_version TEXT NOT NULL DEFAULT 'ke-route-v1',
      format TEXT NOT NULL,
      surface TEXT NOT NULL DEFAULT 'asphalt',
      name TEXT NOT NULL DEFAULT '',
      finish_x REAL NOT NULL DEFAULT 0,
      finish_y REAL NOT NULL DEFAULT 0,
      finish_z REAL NOT NULL DEFAULT 0,
      start_x REAL NOT NULL DEFAULT 0,
      start_y REAL NOT NULL DEFAULT 0,
      start_z REAL NOT NULL DEFAULT 0,
      radius REAL NOT NULL DEFAULT 15,
      length REAL NOT NULL DEFAULT 0,
      route TEXT NOT NULL,
      checkpoints TEXT NOT NULL DEFAULT '[]',
      route_hash TEXT NOT NULL,
      favorite INTEGER NOT NULL DEFAULT 0,
      enabled INTEGER NOT NULL DEFAULT 1,
      source TEXT NOT NULL DEFAULT 'pending',
      created_at INTEGER NOT NULL,
      updated_at INTEGER NOT NULL,
      last_used_at INTEGER,
      times_used INTEGER NOT NULL DEFAULT 0,
      seen_count INTEGER NOT NULL DEFAULT 1,
      race_id TEXT NOT NULL DEFAULT '',
      client_build TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX IF NOT EXISTS tracks_bucket_idx
      ON tracks(map_path, map_fp, map_sig, algo_version, format, surface);
    CREATE INDEX IF NOT EXISTS tracks_map_format_idx
      ON tracks(map_path, format);
    CREATE TABLE IF NOT EXISTS track_seen (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      track_id INTEGER NOT NULL,
      race_id TEXT NOT NULL DEFAULT '',
      map_path TEXT NOT NULL DEFAULT '',
      map_fp TEXT NOT NULL DEFAULT '',
      map_sig TEXT NOT NULL DEFAULT '',
      alias_track_id INTEGER,
      similarity REAL,
      reversed INTEGER NOT NULL DEFAULT 0,
      source TEXT NOT NULL DEFAULT '',
      seen_at INTEGER NOT NULL
    );
    CREATE INDEX IF NOT EXISTS track_seen_track_idx ON track_seen(track_id);
    CREATE INDEX IF NOT EXISTS track_seen_race_idx ON track_seen(race_id);
    CREATE TABLE IF NOT EXISTS track_votes (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      race_id TEXT NOT NULL,
      vote_ref_race_id TEXT NOT NULL DEFAULT '',
      track_id INTEGER,
      pid INTEGER NOT NULL,
      name TEXT NOT NULL DEFAULT '',
      vote INTEGER NOT NULL DEFAULT 0,
      map_path TEXT NOT NULL DEFAULT '',
      created INTEGER NOT NULL DEFAULT 0
    );
    CREATE UNIQUE INDEX IF NOT EXISTS track_votes_race_pid_idx
      ON track_votes(race_id, pid);
    CREATE INDEX IF NOT EXISTS track_votes_track_idx ON track_votes(track_id);
    CREATE INDEX IF NOT EXISTS track_votes_race_idx ON track_votes(race_id);
    CREATE INDEX IF NOT EXISTS track_votes_ref_idx ON track_votes(vote_ref_race_id);
    CREATE INDEX IF NOT EXISTS track_votes_rating_idx
      ON track_votes(track_id, pid, created, id);
'''


class TrackFormatError(ValueError):
    """Raised when a ``.trk`` file or track payload is malformed."""


def normalize_track_mode(value, default=TRACK_MODE_DEFAULT):
    """Return ``library`` or ``generate``; anything else uses ``default``."""
    if isinstance(value, str):
        mode = value.strip().lower()
        if mode in TRACK_MODES:
            return mode
    return default


def sanitize_tracks_max(value, default=TRACK_MAX_DEFAULT):
    """Clamp a per-bucket track limit to 10..100; missing/invalid -> 25."""
    if isinstance(value, bool):
        return default
    try:
        number = int(float(value))
    except (TypeError, ValueError, OverflowError):
        return default
    if number < TRACK_MAX_MIN:
        return TRACK_MAX_MIN
    if number > TRACK_MAX_MAX:
        return TRACK_MAX_MAX
    return number


def track_bucket(format_name, surface=''):
    """Limit bucket: ``rally`` splits by surface, other formats use one bucket."""
    fmt = str(format_name or '').strip().lower()
    if fmt == 'rally':
        surf = str(surface or '').strip().lower() or 'asphalt'
        return (fmt, surf)
    return (fmt, '')


def track_bucket_key(format_name, surface=''):
    fmt, surf = track_bucket(format_name, surface)
    return '%s:%s' % (fmt, surf) if surf else fmt


def init_track_tables(conn):
    """Create the track tables if they do not exist (idempotent)."""
    try:
        conn.execute('PRAGMA journal_mode=WAL')
    except sqlite3.DatabaseError:
        pass
    conn.executescript(TRACK_SCHEMA_SQL)


class _ClosingConnection(sqlite3.Connection):
    """Release the file handle on ``with conn:`` (needed on Windows)."""

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


def _connect(db_path):
    directory = os.path.dirname(os.path.abspath(db_path))
    if directory:
        os.makedirs(directory, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=15, factory=_ClosingConnection)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA busy_timeout=15000')
    return conn


def _db_file_signature(db_path):
    """Cheap fingerprint of the main SQLite file (connection writes change it)."""
    try:
        st = os.stat(db_path)
    except OSError:
        return None
    return (st.st_size, st.st_mtime_ns,
            getattr(st, 'st_ctime_ns', 0), getattr(st, 'st_ino', 0))


def _invalidate_ratings_cache(db_path=None):
    with _CACHE_LOCK:
        if db_path is None:
            _RATINGS_CACHE.clear()
        else:
            _RATINGS_CACHE.pop(os.path.abspath(db_path), None)


def ensure_schema(db_path):
    """Create/upgrade track tables once per DB change instead of per request.

    The fingerprint covers schema/file changes (including an externally
    dropped table, as tests exercise): reads do not modify the file, so the
    hot 4 s poll path skips the DDL/backfill entirely.
    """
    key = os.path.abspath(db_path)
    signature = _db_file_signature(db_path)
    if signature is not None and _SCHEMA_READY.get(key) == signature:
        return
    with _DB_LOCK:
        signature = _db_file_signature(db_path)
        if signature is not None and _SCHEMA_READY.get(key) == signature:
            return
        conn = _connect(db_path)
        try:
            init_track_tables(conn)
            backfill_track_names(conn)
            conn.commit()
        finally:
            conn.close()
        _SCHEMA_READY[key] = _db_file_signature(db_path)


def _atomic_write_text(path, text):
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    tmp = os.path.join(directory, '.tmp-%s-%s' % (os.path.basename(path),
                                                  secrets.token_hex(6)))
    try:
        with open(tmp, 'w', encoding='utf-8', newline='') as handle:
            handle.write(text)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        os.replace(tmp, path)
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass


def _clean_text(value, limit=80, allow_empty=True):
    if value is None:
        value = ''
    text = str(value)
    text = re.sub(r'[\x00-\x1f\x7f|~]+', ' ', text)
    text = re.sub(r'\s+', ' ', text).strip()
    text = text[:limit]
    if not text and not allow_empty:
        raise TrackFormatError('empty text value')
    return text


def _finite(value, name='number'):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise TrackFormatError('invalid %s' % name)
    if not math.isfinite(number):
        raise TrackFormatError('non-finite %s' % name)
    if abs(number) > MAX_COORD:
        raise TrackFormatError('%s out of range' % name)
    return number


def _coord3(parts, name):
    if len(parts) != 3:
        raise TrackFormatError('%s needs 3 coordinates' % name)
    return tuple(_finite(part, name) for part in parts)


def _hex_field(value, name):
    if not isinstance(value, str):
        raise TrackFormatError('missing %s' % name)
    text = value.strip().lower()
    if not _HEX_RE.fullmatch(text):
        raise TrackFormatError('invalid %s' % name)
    return text


def parse_trk_text(text):
    """Parse a ``.trk`` v1 document into a raw dictionary.

    The parser is strict about the envelope (header line, END marker, field
    counts, finite coordinates) and ignores unknown ``KEY|value`` header lines
    so v1-compatible extensions do not break old panels.
    """
    if not isinstance(text, str):
        raise TrackFormatError('trk must be text')
    raw_bytes = text.encode('utf-8', 'strict')
    if len(raw_bytes) > MAX_TRK_BYTES:
        raise TrackFormatError('trk file is too large')
    raw_lines = []
    for raw in text.replace('\r\n', '\n').replace('\r', '\n').split('\n'):
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        raw_lines.append(line)
    if not raw_lines or raw_lines[0] != 'KETRK|1':
        raise TrackFormatError('missing KETRK|1 header')

    data = {
        'id': 0,
        'race_id': '',
        'map_path': '',
        'map_fp': '',
        'map_sig': '',
        'algo_version': '',
        'format': '',
        'surface': '',
        'name': '',
        'finish': None,
        'start': None,
        'radius': 15.0,
        'length': None,
        'client_build': '',
        'route': [],
        'checkpoints': [],
        'source': 'pending',
    }
    ended = False
    for line in raw_lines[1:]:
        if line == 'END':
            ended = True
            break
        if line.startswith('P|'):
            parts = line.split('|')
            if len(parts) != 4:
                raise TrackFormatError('bad P line')
            data['route'].append(tuple(_finite(v, 'route') for v in parts[1:]))
            continue
        if line.startswith('CP|'):
            parts = line.split('|')
            if len(parts) != 5:
                raise TrackFormatError('bad CP line')
            try:
                index = int(parts[1])
            except (TypeError, ValueError):
                raise TrackFormatError('bad CP index')
            if index < 0 or index > 1000000:
                raise TrackFormatError('bad CP index')
            data['checkpoints'].append(
                (index,) + tuple(_finite(v, 'checkpoint') for v in parts[2:]))
            continue
        if line.startswith('FINISH|'):
            parts = line.split('|')[1:]
            data['finish'] = _coord3(parts, 'FINISH')
            continue
        if line.startswith('START|'):
            parts = line.split('|')[1:]
            data['start'] = _coord3(parts, 'START')
            continue
        if '|' not in line:
            raise TrackFormatError('unknown trk line')
        key, _, value = line.partition('|')
        if key == 'ID':
            try:
                data['id'] = int(value.strip())
            except (TypeError, ValueError):
                raise TrackFormatError('bad ID')
            if data['id'] < 0:
                raise TrackFormatError('bad ID')
        elif key == 'RACE_ID':
            data['race_id'] = value.strip()
        elif key == 'MAP_PATH':
            data['map_path'] = value.strip()
        elif key == 'MAP_FP':
            data['map_fp'] = value.strip()
        elif key == 'MAP_SIG':
            data['map_sig'] = value.strip()
        elif key == 'ALGO':
            data['algo_version'] = value.strip()
        elif key == 'FORMAT':
            data['format'] = value.strip().lower()
        elif key == 'SURFACE':
            data['surface'] = value.strip().lower()
        elif key == 'NAME':
            data['name'] = value.strip()
        elif key == 'RADIUS':
            data['radius'] = _finite(value, 'RADIUS')
        elif key == 'LENGTH':
            data['length'] = _finite(value, 'LENGTH')
        elif key == 'CLIENT_BUILD':
            data['client_build'] = value.strip()
        # Unknown KEY|value lines are ignored for forward compatibility.
    if not ended:
        raise TrackFormatError('missing END marker')
    if len(data['route']) < MIN_ROUTE_POINTS:
        raise TrackFormatError('route needs at least %d points' % MIN_ROUTE_POINTS)
    if len(data['route']) > MAX_ROUTE_POINTS:
        raise TrackFormatError('too many route points')
    if len(data['checkpoints']) > MAX_CHECKPOINTS:
        raise TrackFormatError('too many checkpoints')
    if data['finish'] is None or data['start'] is None:
        raise TrackFormatError('FINISH and START are required')
    if data['length'] is None:
        raise TrackFormatError('LENGTH is required')
    if not data['map_path'] or not data['algo_version']:
        raise TrackFormatError('MAP_PATH and ALGO are required')
    return data


def parse_trk_file(path):
    try:
        size = os.path.getsize(path)
    except OSError as exc:
        raise TrackFormatError(str(exc))
    if size > MAX_TRK_BYTES:
        raise TrackFormatError('trk file is too large')
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            text = handle.read(MAX_TRK_BYTES + 1)
    except (OSError, UnicodeDecodeError) as exc:
        raise TrackFormatError(str(exc))
    return parse_trk_text(text)


def _dist3(a, b):
    dx = a[0] - b[0]
    dy = a[1] - b[1]
    dz = a[2] - b[2]
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def _clean_route_points(points, closed=False):
    cleaned = []
    for point in points:
        if len(point) != 3:
            raise TrackFormatError('point needs 3 coordinates')
        p = tuple(_finite(value, 'route') for value in point)
        if cleaned and _dist3(cleaned[-1], p) < 1e-6:
            continue
        cleaned.append(p)
    if closed and len(cleaned) > 1 and _dist3(cleaned[0], cleaned[-1]) < 1e-6:
        cleaned.pop()
    return cleaned


def _segments(points, closed=False):
    segments = []
    count = len(points)
    for i in range(count - 1):
        a, b = points[i], points[i + 1]
        length = _dist3(a, b)
        if length > 0:
            segments.append((a, b, length))
    if closed and count > 1:
        a, b = points[-1], points[0]
        length = _dist3(a, b)
        if length > 0:
            segments.append((a, b, length))
    return segments


def polyline_length(points, closed=False):
    return sum(segment[2] for segment in _segments(points, closed))


def _sample_along(points, count, closed=False):
    """Evenly sample ``count`` points by arc length from a polyline."""
    segments = _segments(points, closed)
    total = sum(segment[2] for segment in segments)
    if total <= 0 or not segments:
        raise TrackFormatError('zero-length route')
    if count < 2:
        count = 2
    samples = []
    seg_index = 0
    walked = 0.0
    for k in range(count):
        if closed:
            target = total * k / count
        else:
            target = total * k / (count - 1)
        while seg_index < len(segments) - 1:
            next_end = walked + segments[seg_index][2]
            if target <= next_end + 1e-9:
                break
            walked = next_end
            seg_index += 1
        a, b, seg_len = segments[seg_index]
        local = min(max(target - walked, 0.0), seg_len)
        ratio = local / seg_len if seg_len > 0 else 0.0
        samples.append((
            tuple(round(a[i] + (b[i] - a[i]) * ratio, 2) for i in range(3))
        ))
    return samples


def resample_polyline(points, closed=False, step=RESAMPLE_STEP_M,
                      max_points=MAX_ROUTE_POINTS):
    points = _clean_route_points(points, closed=closed)
    if len(points) < MIN_ROUTE_POINTS:
        raise TrackFormatError('route has too few points')
    total = polyline_length(points, closed=closed)
    if total <= 0:
        raise TrackFormatError('zero-length route')
    intervals = max(1, int(math.ceil(total / max(step, 1.0))))
    if closed:
        intervals = max(3, intervals)
        intervals = min(intervals, max_points)
        count = intervals
    else:
        count = min(intervals + 1, max_points)
    samples = _sample_along(points, count, closed=closed)
    if not closed:
        # Keep the exact endpoints so start/finish markers stay put.
        samples[0] = tuple(round(v, 2) for v in points[0])
        samples[-1] = tuple(round(v, 2) for v in points[-1])
    return samples


def _nearest_route_index(point, route, closed=False):
    best_index = 0
    best_dist = None
    for index, candidate in enumerate(route):
        dist = _dist3(point, candidate)
        if best_dist is None or dist < best_dist:
            best_dist = dist
            best_index = index
    return best_index


def normalize_track(data):
    """Validate and normalize a parsed ``.trk`` dictionary.

    Returns a dictionary ready for DB insertion (route/checkpoints are lists
    of tuples, all scalar fields sanitized).
    """
    if not isinstance(data, dict):
        raise TrackFormatError('track must be a mapping')
    map_path = str(data.get('map_path') or '').strip()
    if not _MAP_PATH_RE.fullmatch(map_path) or len(map_path) > 256:
        raise TrackFormatError('invalid MAP_PATH')
    map_fp = _hex_field(data.get('map_fp'), 'MAP_FP')
    map_sig = _hex_field(data.get('map_sig'), 'MAP_SIG')
    algo = str(data.get('algo_version') or data.get('algo') or '').strip()
    if algo != TRACK_ALGO_VERSION:
        raise TrackFormatError('unsupported ALGO')
    fmt = str(data.get('format') or '').strip().lower()
    if fmt not in TRACK_FORMATS:
        raise TrackFormatError('unsupported FORMAT')
    surface = str(data.get('surface') or 'asphalt').strip().lower()
    if surface not in TRACK_SURFACES:
        raise TrackFormatError('unsupported SURFACE')
    race_id = str(data.get('race_id') or '').strip()
    if race_id and not _RACE_ID_RE.fullmatch(race_id):
        raise TrackFormatError('invalid RACE_ID')
    name = _clean_text(data.get('name'), 80)
    client_build = _clean_text(data.get('client_build'), 80)
    radius = _finite(data.get('radius', 15), 'RADIUS')
    if radius < 2 or radius > 150:
        raise TrackFormatError('RADIUS out of range')

    finish = _coord3(list(data.get('finish') or []), 'FINISH')
    start = _coord3(list(data.get('start') or []), 'START')
    route_raw = data.get('route') or []
    if len(route_raw) < MIN_ROUTE_POINTS:
        raise TrackFormatError('route needs at least %d points' % MIN_ROUTE_POINTS)
    if len(route_raw) > MAX_ROUTE_POINTS:
        raise TrackFormatError('too many route points')
    closed = fmt in RING_FORMATS
    cleaned = _clean_route_points(
        [tuple(point) for point in route_raw], closed=closed)
    if len(cleaned) < MIN_ROUTE_POINTS:
        raise TrackFormatError('route has too few distinct points')
    raw_length = polyline_length(cleaned, closed=closed)
    if raw_length <= 0 or raw_length > MAX_LENGTH:
        raise TrackFormatError('route length out of range')
    low, high = FORMAT_LENGTH_LIMITS.get(fmt, (MIN_LENGTH, MAX_LENGTH))
    if raw_length < low or raw_length > high:
        raise TrackFormatError('route length %0.1f outside %s limits' % (raw_length, fmt))
    declared_length = _finite(data.get('length'), 'LENGTH')
    if declared_length <= 0:
        raise TrackFormatError('LENGTH must be positive')
    if abs(declared_length - raw_length) > max(50.0, 0.15 * raw_length):
        raise TrackFormatError('LENGTH does not match route')
    route = resample_polyline(cleaned, closed=closed)
    length = polyline_length(route, closed=closed)
    if length < low or length > high:
        raise TrackFormatError('normalized length out of range')

    checkpoints_in = data.get('checkpoints') or []
    if len(checkpoints_in) > MAX_CHECKPOINTS:
        raise TrackFormatError('too many checkpoints')
    checkpoints = []
    for item in checkpoints_in:
        if len(item) != 4:
            raise TrackFormatError('checkpoint needs index and 3 coordinates')
        index = int(item[0])
        if index < 0:
            raise TrackFormatError('negative checkpoint index')
        xyz = tuple(_finite(v, 'checkpoint') for v in item[1:])
        nearest = _nearest_route_index(xyz, route, closed=closed)
        checkpoints.append((nearest, xyz[0], xyz[1], xyz[2]))

    hash_source = '|'.join([
        fmt, surface,
        ';'.join('%.2f,%.2f,%.2f' % point for point in route),
        'F:%.2f,%.2f,%.2f' % finish,
        'S:%.2f,%.2f,%.2f' % start,
    ])
    route_hash = hashlib.sha256(hash_source.encode('utf-8')).hexdigest()
    return {
        'id': int(data.get('id') or 0),
        'map_path': map_path,
        'map_fp': map_fp,
        'map_sig': map_sig,
        'algo_version': algo,
        'format': fmt,
        'surface': surface,
        'name': name,
        'finish': tuple(round(v, 2) for v in finish),
        'start': tuple(round(v, 2) for v in start),
        'radius': round(radius, 2),
        'length': round(length, 2),
        'route': [tuple(round(v, 2) for v in point) for point in route],
        'checkpoints': checkpoints,
        'route_hash': route_hash,
        'race_id': race_id,
        'client_build': client_build,
        'source': str(data.get('source') or 'pending'),
    }


def _sanitize_field(value, limit=80):
    return _clean_text(value, limit)


TRACK_NAME_ADJECTIVES = (
    'Angry', 'Black', 'Bold', 'Brave', 'Bright', 'Burnt', 'Carbon', 'Chrome',
    'Copper', 'Crimson', 'Dusty', 'Fast', 'Fierce', 'Fresh', 'Golden', 'Iron',
    'Loud', 'Low', 'Lucky', 'Midnight', 'Neon', 'Quiet', 'Rapid', 'Red',
    'Roaring', 'Rusty', 'Shiny', 'Silver', 'Slick', 'Smooth', 'Solar',
    'Steady', 'Swift', 'Thunder', 'Turbo', 'Wide', 'Wild',
)
TRACK_NAME_NOUNS = (
    'Apex', 'Asphalt', 'Axle', 'Boost', 'Brake', 'Bumper', 'Carburetor',
    'Chassis', 'Circuit', 'Clutch', 'Cockpit', 'Differential', 'Drift',
    'Drivetrain', 'Engine', 'Exhaust', 'Gear', 'Gravel', 'Grid',
    'Intercooler', 'Lane', 'Nitro', 'Oversteer', 'Piston', 'Pit', 'Rally',
    'Ramp', 'Redline', 'Rev', 'Rotor', 'Shift', 'Spoiler', 'Throttle',
    'Tire', 'Torque', 'Valve', 'Wheel',
)


def generate_track_name(used_names=None):
    """Return a unique automotive-theme ``Adjective Noun`` name (max 80 chars)."""
    used = {str(name).strip().lower() for name in (used_names or ())
            if str(name).strip()}
    candidate = ''
    for _attempt in range(64):
        candidate = _sanitize_field(
            '%s %s' % (secrets.choice(TRACK_NAME_ADJECTIVES),
                       secrets.choice(TRACK_NAME_NOUNS)), 80)
        if candidate.lower() not in used:
            return candidate
    base = candidate or 'Track'
    suffix = 2
    while True:
        tail = ' %d' % suffix
        name = _sanitize_field(base[:80 - len(tail)] + tail, 80)
        if name.lower() not in used:
            return name
        suffix += 1


def backfill_track_names(conn):
    """Give existing rows with an empty ``name`` unique generated names."""
    empty = conn.execute(
        "SELECT id FROM tracks WHERE name IS NULL OR trim(name)='' ORDER BY id"
    ).fetchall()
    if not empty:
        return 0
    used = {str(row[0]).strip().lower()
            for row in conn.execute(
                "SELECT name FROM tracks WHERE name IS NOT NULL AND trim(name)<>''")
            if row[0] and str(row[0]).strip()}
    for row in empty:
        name = generate_track_name(used)
        used.add(name.lower())
        conn.execute('UPDATE tracks SET name=? WHERE id=?', (name, row[0]))
    return len(empty)


def format_trk(track, track_id=None):
    """Serialize a normalized track dictionary to the ``.trk`` v1 format."""
    route = track.get('route') or []
    if route and not isinstance(route[0], (list, tuple)):
        raise TrackFormatError('route must be a point list')
    checkpoints = track.get('checkpoints') or []
    finish = track.get('finish')
    start = track.get('start')
    if finish is None:
        finish = (track.get('finish_x'), track.get('finish_y'), track.get('finish_z'))
    if start is None:
        start = (track.get('start_x'), track.get('start_y'), track.get('start_z'))
    length = track.get('length')
    if length is None:
        length = polyline_length(route, closed=track.get('format') in RING_FORMATS)
    radius = track.get('radius', 15)
    tid = int(track_id if track_id is not None else (track.get('id') or 0))
    lines = [
        'KETRK|1',
        'ID|%d' % tid,
        'RACE_ID|%s' % _sanitize_field(track.get('race_id'), 64),
        'MAP_PATH|%s' % _sanitize_field(track.get('map_path'), 256),
        'MAP_FP|%s' % _sanitize_field(track.get('map_fp'), 64),
        'MAP_SIG|%s' % _sanitize_field(track.get('map_sig'), 64),
        'ALGO|%s' % _sanitize_field(track.get('algo_version', TRACK_ALGO_VERSION), 32),
        'FORMAT|%s' % _sanitize_field(track.get('format'), 32),
        'SURFACE|%s' % _sanitize_field(track.get('surface', 'asphalt'), 32),
        'NAME|%s' % _sanitize_field(track.get('name'), 80),
        'FINISH|%.2f|%.2f|%.2f' % tuple(finish),
        'START|%.2f|%.2f|%.2f' % tuple(start),
        'RADIUS|%.2f' % float(radius),
        'LENGTH|%.2f' % float(length),
        'CLIENT_BUILD|%s' % _sanitize_field(track.get('client_build'), 80),
    ]
    for point in route:
        lines.append('P|%.2f|%.2f|%.2f' % tuple(point))
    for cp in checkpoints:
        lines.append('CP|%d|%.2f|%.2f|%.2f' % (int(cp[0]), float(cp[1]),
                                                float(cp[2]), float(cp[3])))
    lines.append('END')
    return '\n'.join(lines) + '\n'


def _point_segment_distance(point, a, b):
    ax, ay, az = a
    bx, by, bz = b
    px, py, pz = point
    vx, vy, vz = bx - ax, by - ay, bz - az
    wx, wy, wz = px - ax, py - ay, pz - az
    vv = vx * vx + vy * vy + vz * vz
    if vv <= 1e-12:
        return _dist3(point, a)
    t = (wx * vx + wy * vy + wz * vz) / vv
    if t <= 0:
        return _dist3(point, a)
    if t >= 1:
        return _dist3(point, b)
    cx = ax + vx * t
    cy = ay + vy * t
    cz = az + vz * t
    dx = px - cx
    dy = py - cy
    dz = pz - cz
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def _distance_to_polyline(point, polyline, closed=False):
    best = float('inf')
    count = len(polyline)
    if count == 1:
        return _dist3(point, polyline[0])
    last = count if closed else count - 1
    for i in range(last):
        a = polyline[i]
        b = polyline[(i + 1) % count]
        dist = _point_segment_distance(point, a, b)
        if dist < best:
            best = dist
    return best


def _percentile(values, fraction):
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, int(math.ceil(len(ordered) * fraction)))
    return ordered[min(rank - 1, len(ordered) - 1)]


def _symmetric_line_metrics(samples_a, poly_b, samples_b, poly_a, closed):
    dist_a = [_distance_to_polyline(p, poly_b, closed=closed) for p in samples_a]
    dist_b = [_distance_to_polyline(p, poly_a, closed=closed) for p in samples_b]
    p95 = max(_percentile(dist_a, 0.95), _percentile(dist_b, 0.95))
    maximum = max(max(dist_a), max(dist_b))
    return p95, maximum


def _similarity(p95, p95_limit):
    if p95_limit <= 0:
        return 0.0
    score = 1.0 - (p95 / (2.0 * p95_limit))
    return round(max(0.0, min(1.0, score)), 4)


def _track_bucket(track):
    return (
        str(track.get('map_path') or ''),
        str(track.get('map_fp') or ''),
        str(track.get('map_sig') or ''),
        str(track.get('algo_version') or ''),
        str(track.get('format') or ''),
        str(track.get('surface') or ''),
    )


def compare_tracks(first, second):
    """Compare two normalized tracks from the same bucket.

    Returns ``None`` when start/finish, length or bucket preconditions do not
    match.  Otherwise returns a dict with ``duplicate``, ``reversed``, ``p95``,
    ``max`` and ``similarity``.  Similar-but-not-duplicate tracks are returned
    with ``duplicate=False`` so callers can store an alias in ``track_seen``.
    """
    if _track_bucket(first) != _track_bucket(second):
        return None
    fmt = str(first.get('format') or '')
    length_a = float(first.get('length') or 0)
    length_b = float(second.get('length') or 0)
    if length_a <= 0 or length_b <= 0:
        return None
    abs_diff = abs(length_a - length_b)
    is_ring = fmt in RING_FORMATS
    if is_ring:
        if abs_diff > RING_LENGTH_REL * max(length_a, length_b):
            return None
        return _compare_ring(first, second)
    if abs_diff > max(OPEN_LENGTH_ABS, OPEN_LENGTH_REL * max(length_a, length_b)):
        return None
    return _compare_open(first, second)


def _compare_open(first, second):
    start_a = tuple(first['start'])
    finish_a = tuple(first['finish'])
    start_b = tuple(second['start'])
    finish_b = tuple(second['finish'])
    direct = (_dist3(start_a, start_b) <= OPEN_START_FINISH_LIMIT
              and _dist3(finish_a, finish_b) <= OPEN_START_FINISH_LIMIT)
    reversed_ok = (_dist3(start_a, finish_b) <= OPEN_START_FINISH_LIMIT
                   and _dist3(finish_a, start_b) <= OPEN_START_FINISH_LIMIT)
    if not direct and not reversed_ok:
        return None
    orientations = []
    route_b_forward = list(second['route'])
    if direct:
        orientations.append((False, route_b_forward))
    if reversed_ok:
        orientations.append((True, list(reversed(route_b_forward))))
    best = None
    samples_a = _sample_along(first['route'], OPEN_SAMPLE_POINTS, closed=False)
    poly_a = samples_a
    for reversed_flag, route_b in orientations:
        samples_b = _sample_along(route_b, OPEN_SAMPLE_POINTS, closed=False)
        p95, maximum = _symmetric_line_metrics(
            samples_a, samples_b, samples_b, poly_a, closed=False)
        candidate = (p95, maximum, reversed_flag)
        if best is None or candidate[:2] < best[:2]:
            best = candidate
    p95, maximum, reversed_flag = best
    return {
        'duplicate': p95 <= OPEN_P95_LIMIT and maximum <= OPEN_MAX_LIMIT,
        'reversed': bool(reversed_flag),
        'p95': round(p95, 3),
        'max': round(maximum, 3),
        'similarity': _similarity(p95, OPEN_P95_LIMIT),
    }


def _ring_metrics(samples_a, samples_b, poly_b, poly_a):
    """Best cyclic shift + symmetric metrics for two closed loops.

    ``samples_a`` and ``samples_b`` have the same length.  The cyclic shift
    is chosen by minimum RMS point-to-point distance, then the metric is the
    symmetric distance-to-polyline (plus an alignment sanity guard that allows
    a proportional length difference but rejects differently ordered loops).
    """
    count = len(samples_a)
    best_shift = 0
    best_cost = None
    for shift in range(count):
        cost = 0.0
        for i in range(count):
            dx = samples_a[i][0] - samples_b[(i + shift) % count][0]
            dy = samples_a[i][1] - samples_b[(i + shift) % count][1]
            dz = samples_a[i][2] - samples_b[(i + shift) % count][2]
            cost += dx * dx + dy * dy + dz * dz
            if best_cost is not None and cost >= best_cost:
                break
        if best_cost is None or cost < best_cost:
            best_cost = cost
            best_shift = shift
    aligned = [_dist3(samples_a[i], samples_b[(i + best_shift) % count])
               for i in range(count)]
    aligned_p95 = _percentile(aligned, 0.95)
    aligned_max = max(aligned)
    p95, maximum = _symmetric_line_metrics(
        samples_a, poly_b, samples_b, poly_a, closed=True)
    return {
        'shift': best_shift,
        'p95': p95,
        'max': maximum,
        'aligned_p95': aligned_p95,
        'aligned_max': aligned_max,
    }


def _compare_ring(first, second):
    samples_a = _sample_along(first['route'], RING_SAMPLE_POINTS, closed=True)
    poly_a = samples_a
    abs_diff = abs(float(first['length']) - float(second['length']))
    slack = 0.75 * abs_diff
    best = None
    for reversed_flag in (False, True):
        route = list(second['route'])
        if reversed_flag:
            route = list(reversed(route))
        samples_b = _sample_along(route, RING_SAMPLE_POINTS, closed=True)
        metrics = _ring_metrics(samples_a, samples_b, samples_b, poly_a)
        candidate = (metrics['p95'], metrics['max'], reversed_flag, metrics)
        if best is None or candidate[:2] < best[:2]:
            best = candidate
    p95, maximum, reversed_flag, metrics = best
    duplicate = (
        p95 <= RING_P95_LIMIT and maximum <= RING_MAX_LIMIT
        and metrics['aligned_p95'] <= RING_P95_LIMIT + slack
        and metrics['aligned_max'] <= RING_MAX_LIMIT + slack
    )
    return {
        'duplicate': bool(duplicate),
        'reversed': bool(reversed_flag),
        'p95': round(p95, 3),
        'max': round(maximum, 3),
        'aligned_p95': round(metrics['aligned_p95'], 3),
        'aligned_max': round(metrics['aligned_max'], 3),
        'similarity': _similarity(p95, RING_P95_LIMIT),
    }


def _track_from_row(row):
    data = dict(row)
    try:
        route = json.loads(data.get('route') or '[]')
    except (ValueError, TypeError):
        route = []
    try:
        checkpoints = json.loads(data.get('checkpoints') or '[]')
    except (ValueError, TypeError):
        checkpoints = []
    data['route'] = [tuple(point) for point in route if len(point) == 3]
    data['checkpoints'] = [tuple(cp) for cp in checkpoints if len(cp) == 4]
    data['start'] = (data.pop('start_x', 0) or 0,
                     data.pop('start_y', 0) or 0,
                     data.pop('start_z', 0) or 0)
    data['finish'] = (data.pop('finish_x', 0) or 0,
                      data.pop('finish_y', 0) or 0,
                      data.pop('finish_z', 0) or 0)
    data['favorite'] = bool(data.get('favorite'))
    data['enabled'] = bool(data.get('enabled'))
    return data


def track_to_public(track):
    """Metadata shape returned by the dashboard API (no route polyline)."""
    if 'start_x' in track:
        data = _track_from_row(track)
    else:
        data = dict(track)
    start = data.get('start') or (0, 0, 0)
    finish = data.get('finish') or (0, 0, 0)
    seen = int(data.get('seen_count') or 0)
    return {
        'id': int(data.get('id') or 0),
        'map_path': data.get('map_path') or '',
        'map_fp': data.get('map_fp') or '',
        'map_sig': data.get('map_sig') or '',
        'algo_version': data.get('algo_version') or TRACK_ALGO_VERSION,
        'format': data.get('format') or '',
        'surface': data.get('surface') or '',
        'name': data.get('name') or '',
        'length': round(float(data.get('length') or 0), 2),
        'radius': round(float(data.get('radius') or 15), 2),
        'start': {'x': round(float(start[0]), 2), 'y': round(float(start[1]), 2),
                  'z': round(float(start[2]), 2)},
        'finish': {'x': round(float(finish[0]), 2), 'y': round(float(finish[1]), 2),
                   'z': round(float(finish[2]), 2)},
        'points_count': len(data.get('route') or []),
        'checkpoints_count': len(data.get('checkpoints') or []),
        'route_hash': data.get('route_hash') or '',
        'favorite': bool(data.get('favorite')),
        'enabled': bool(data.get('enabled')),
        'source': data.get('source') or '',
        'created_at': data.get('created_at'),
        'updated_at': data.get('updated_at'),
        'last_used_at': data.get('last_used_at'),
        'times_used': int(data.get('times_used') or 0),
        'seen_count': seen,
        'dup_count': max(0, seen - 1),
        'race_id': data.get('race_id') or '',
        'client_build': data.get('client_build') or '',
        'likes': int(data.get('likes') or 0),
        'dislikes': int(data.get('dislikes') or 0),
        'rating_votes': int(data.get('rating_votes') or 0),
        'rating_percent': data.get('rating_percent'),
        'rating_new': bool(data.get('rating_new', True)),
    }


def _rating_score(likes, dislikes):
    """Smoothed track score for Lua with a small exploration bonus.

    ``base = (5 + likes) / (10 + likes + dislikes)`` shrinks toward 0.5 while
    there are few votes; ``explore`` adds up to 0.15 for tracks with fewer
    than 3 real votes so new tracks still get picked.  Skips (vote=0) are not
    passed here.
    """
    votes = max(0, likes) + max(0, dislikes)
    base = (TRACK_RATING_PRIOR_WEIGHT + max(0, likes)) / (
        TRACK_RATING_PRIOR_TOTAL + votes)
    explore = TRACK_RATING_EXPLORE_BONUS * max(
        0.0, 1.0 - votes / TRACK_RATING_EXPLORE_VOTES)
    return base + explore


def _rating_stat(likes, dislikes, skips=0):
    likes = max(0, int(likes))
    dislikes = max(0, int(dislikes))
    votes = likes + dislikes
    percent = int(round(100.0 * likes / votes)) if votes > 0 else None
    return {
        'likes': likes,
        'dislikes': dislikes,
        'skips': max(0, int(skips)),
        'rating_votes': votes,
        'rating_percent': percent,
        'rating_new': votes < TRACK_RATING_NEW_VOTES,
        'score': _rating_score(likes, dislikes),
    }


def _apply_rating_fields(data, stat):
    stat = stat or _rating_stat(0, 0)
    data['likes'] = int(stat.get('likes') or 0)
    data['dislikes'] = int(stat.get('dislikes') or 0)
    data['rating_votes'] = int(stat.get('rating_votes') or 0)
    data['rating_percent'] = stat.get('rating_percent')
    data['rating_new'] = bool(stat.get('rating_new'))
    return data


def _resolve_vote_track(conn, vote_ref_race_id='', race_id=''):
    """Resolve a generated/submitted track id through ``track_seen``."""
    refs = []
    for value in (vote_ref_race_id, race_id):
        text = str(value or '').strip()
        if text and text not in refs:
            refs.append(text)
    for ref in refs:
        row = conn.execute(
            'SELECT track_id FROM track_seen WHERE race_id=? '
            'ORDER BY id DESC LIMIT 1', (ref,)).fetchone()
        if row and row[0]:
            return int(row[0])
    for ref in refs:
        row = conn.execute(
            'SELECT id FROM tracks WHERE race_id=? ORDER BY id DESC LIMIT 1',
            (ref,)).fetchone()
        if row and row[0]:
            return int(row[0])
    return None


def _resolve_unresolved_votes(conn):
    rows = conn.execute(
        'SELECT id, vote_ref_race_id, race_id FROM track_votes '
        'WHERE track_id IS NULL').fetchall()
    resolved = 0
    for row in rows:
        track_id = _resolve_vote_track(
            conn, row['vote_ref_race_id'], row['race_id'])
        if track_id:
            conn.execute('UPDATE track_votes SET track_id=? WHERE id=?',
                         (track_id, row['id']))
            resolved += 1
    return resolved


def resolve_unresolved_track_votes(db_path):
    """Attach late-arriving ``track_seen`` rows to unresolved votes."""
    ensure_schema(db_path)
    with _DB_LOCK, _connect(db_path) as conn:
        resolved = _resolve_unresolved_votes(conn)
    if resolved:
        _invalidate_ratings_cache(db_path)
    return resolved


def _aggregate_track_ratings(conn):
    """Latest vote per (track_id, pid) aggregated in SQL, grouped by track."""
    rows = conn.execute(
        'SELECT track_id, '
        'SUM(CASE WHEN vote = 1 THEN 1 ELSE 0 END) AS likes, '
        'SUM(CASE WHEN vote = -1 THEN 1 ELSE 0 END) AS dislikes, '
        'SUM(CASE WHEN vote NOT IN (1, -1) THEN 1 ELSE 0 END) AS skips '
        'FROM ('
        ' SELECT track_id, vote, ROW_NUMBER() OVER ('
        '  PARTITION BY track_id, pid ORDER BY created DESC, id DESC'
        ' ) AS rn FROM track_votes WHERE track_id IS NOT NULL'
        ') WHERE rn = 1 GROUP BY track_id').fetchall()
    return {
        int(row['track_id']): _rating_stat(
            int(row['likes'] or 0), int(row['dislikes'] or 0),
            int(row['skips'] or 0))
        for row in rows
    }


def compute_track_ratings(db_path):
    """Return ``{track_id: stats}`` from the latest vote per (track_id, pid).

    Votes with ``track_id IS NULL`` are first resolved through ``track_seen``
    so a late ``ke_track_submit``/ingest is picked up on the next calculation.
    ``vote=0`` is stored and counted in ``skips`` only; it never enters
    ``rating_votes``, ``rating_percent`` or ``score``.

    The aggregate runs in SQLite and the result is cached by the DB file
    fingerprint, so repeated list/detail polls do not rescan all votes.
    """
    ensure_schema(db_path)
    key = os.path.abspath(db_path)
    signature = _db_file_signature(db_path)
    with _CACHE_LOCK:
        cached = _RATINGS_CACHE.get(key)
        if cached is not None and signature is not None and cached[0] == signature:
            return {track_id: dict(stat) for track_id, stat in cached[1].items()}
    with _DB_LOCK, _connect(db_path) as conn:
        resolved = _resolve_unresolved_votes(conn)
        if resolved:
            conn.commit()
        result = _aggregate_track_ratings(conn)
    new_signature = _db_file_signature(db_path)
    if signature is not None and new_signature == signature:
        with _CACHE_LOCK:
            _RATINGS_CACHE[key] = (signature, {k: dict(v) for k, v in result.items()})
    return result


def write_track_ratings(db_path, runtime_dir, map_path='', map_fp='',
                        map_sig='', algo=TRACK_ALGO_VERSION):
    """Atomically write ``tracks_rating.txt`` for the current map context.

    Header: ``KERATE|1|<algo>|<map_fp>|<map_sig>``; rows are
    ``<track_id>|<score>|<likes>|<dislikes>`` sorted by track id ascending.
    Tracks without likes/dislikes are omitted, so with no votes the file has
    only the header and Lua keeps its legacy ordering.
    """
    ensure_schema(db_path)
    ratings = compute_track_ratings(db_path)
    lines = ['KERATE|1|%s|%s|%s' % (
        _sanitize_field(algo, 32),
        _sanitize_field(map_fp, 64),
        _sanitize_field(map_sig, 64),
    )]
    if map_path:
        with _DB_LOCK, _connect(db_path) as conn:
            rows = conn.execute(
                'SELECT id FROM tracks WHERE map_path=? AND map_fp=? '
                'AND map_sig=? AND algo_version=? ORDER BY id ASC',
                (map_path, map_fp, map_sig, algo)).fetchall()
        for row in rows:
            track_id = int(row['id'])
            stat = ratings.get(track_id)
            if not stat or stat['rating_votes'] <= 0:
                continue
            lines.append('%d|%.4f|%d|%d' % (
                track_id, stat['score'], stat['likes'], stat['dislikes']))
    path = os.path.join(runtime_dir, 'tracks_rating.txt')
    _atomic_write_text(path, '\n'.join(lines) + '\n')
    return path


def add_track(db_path, track, dedupe=True, source='pending'):
    """Insert a normalized track, merging it into an existing duplicate.

    Returns ``{'id', 'duplicate', 'reversed', 'similarity', 'alias_track_id'}``.
    """
    if not isinstance(track, dict):
        track = normalize_track(track)
    ensure_schema(db_path)
    now = int(time.time())
    bucket = _track_bucket(track)
    race_id = str(track.get('race_id') or '')
    with _DB_LOCK, _connect(db_path) as conn:
        conn.execute('BEGIN IMMEDIATE')
        rows = conn.execute(
            'SELECT * FROM tracks WHERE map_path=? AND map_fp=? AND map_sig=? '
            'AND algo_version=? AND format=? AND surface=?', bucket).fetchall()
        duplicate = None
        alias = None
        for row in rows:
            existing = _track_from_row(row)
            result = compare_tracks(track, existing)
            if result is None:
                continue
            key = (result['p95'], result['max'])
            if result['duplicate']:
                if duplicate is None or key < duplicate[0]:
                    duplicate = (key, existing, result)
            elif duplicate is None and (alias is None or key < alias[0]):
                alias = (key, existing, result)
        if duplicate is not None and dedupe:
            existing = duplicate[1]
            result = duplicate[2]
            conn.execute(
                'UPDATE tracks SET seen_count=seen_count+1, updated_at=? WHERE id=?',
                (now, existing['id']))
            conn.execute(
                'INSERT INTO track_seen(track_id,race_id,map_path,map_fp,map_sig,'
                'alias_track_id,similarity,reversed,source,seen_at) '
                'VALUES(?,?,?,?,?,?,?,?,?,?)',
                (existing['id'], race_id, bucket[0], bucket[1], bucket[2],
                 None, round(float(result['similarity']), 4),
                 1 if result['reversed'] else 0, source, now))
            return {
                'id': int(existing['id']),
                'duplicate': True,
                'reversed': bool(result['reversed']),
                'similarity': round(float(result['similarity']), 4),
                'alias_track_id': None,
            }
        if duplicate is not None:
            alias = duplicate
        alias_id = int(alias[1]['id']) if alias else None
        similarity = round(float(alias[2]['similarity']), 4) if alias else None
        reversed_flag = 1 if (alias and alias[2]['reversed']) else 0
        name = _clean_text(track.get('name'), 80)
        if not name:
            used_names = {str(r[0]).strip().lower()
                          for r in conn.execute('SELECT name FROM tracks')
                          if r[0] and str(r[0]).strip()}
            name = generate_track_name(used_names)
        cursor = conn.execute(
            'INSERT INTO tracks(map_path,map_fp,map_sig,algo_version,format,surface,'
            'name,finish_x,finish_y,finish_z,start_x,start_y,start_z,radius,length,'
            'route,checkpoints,route_hash,favorite,enabled,source,created_at,'
            'updated_at,last_used_at,times_used,seen_count,race_id,client_build) '
            'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (
                bucket[0], bucket[1], bucket[2], bucket[3], bucket[4], bucket[5],
                name,
                float(track['finish'][0]), float(track['finish'][1]),
                float(track['finish'][2]),
                float(track['start'][0]), float(track['start'][1]),
                float(track['start'][2]),
                float(track.get('radius', 15)), float(track['length']),
                json.dumps([[round(v, 2) for v in p] for p in track['route']],
                           separators=(',', ':')),
                json.dumps([[int(cp[0])] + [round(float(v), 2) for v in cp[1:]]
                            for cp in track.get('checkpoints') or []],
                           separators=(',', ':')),
                track['route_hash'],
                0, 1, source, now, now, None, 0, 1, race_id,
                str(track.get('client_build') or '')[:80],
            ))
        new_id = int(cursor.lastrowid)
        conn.execute(
            'INSERT INTO track_seen(track_id,race_id,map_path,map_fp,map_sig,'
            'alias_track_id,similarity,reversed,source,seen_at) '
            'VALUES(?,?,?,?,?,?,?,?,?,?)',
            (new_id, race_id, bucket[0], bucket[1], bucket[2], alias_id,
             similarity, reversed_flag, source, now))
        return {
            'id': new_id,
            'duplicate': False,
            'reversed': bool(reversed_flag),
            'similarity': similarity,
            'alias_track_id': alias_id,
        }


def list_tracks(db_path, map_path=None, map_fp=None, map_sig=None,
                algo_version=None, formats=None, surface=None, enabled=None,
                favorite=None, limit=500):
    ensure_schema(db_path)
    clauses = []
    params = []
    if map_path is not None:
        clauses.append('map_path=?')
        params.append(map_path)
    if map_fp is not None:
        clauses.append('map_fp=?')
        params.append(map_fp)
    if map_sig is not None:
        clauses.append('map_sig=?')
        params.append(map_sig)
    if algo_version is not None:
        clauses.append('algo_version=?')
        params.append(algo_version)
    if formats:
        if isinstance(formats, str):
            formats = [formats]
        formats = [fmt for fmt in formats if fmt in TRACK_FORMATS]
        if not formats:
            return []
        clauses.append('format IN (%s)' % ','.join('?' * len(formats)))
        params.extend(formats)
    if surface:
        clauses.append('surface=?')
        params.append(surface)
    if enabled is not None:
        clauses.append('enabled=?')
        params.append(1 if enabled else 0)
    if favorite is not None:
        clauses.append('favorite=?')
        params.append(1 if favorite else 0)
    where = (' WHERE ' + ' AND '.join(clauses)) if clauses else ''
    sql = ('SELECT * FROM tracks' + where +
           ' ORDER BY favorite DESC, enabled DESC, COALESCE(last_used_at,0) DESC, '
           'times_used DESC, id ASC LIMIT ?')
    params.append(max(1, min(int(limit), 2000)))
    with _connect(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
    ratings = compute_track_ratings(db_path)
    result = []
    for row in rows:
        data = dict(row)
        _apply_rating_fields(data, ratings.get(int(row['id'])))
        result.append(track_to_public(data))
    return result


def get_track(db_path, track_id, full=False):
    ensure_schema(db_path)
    with _connect(db_path) as conn:
        row = conn.execute('SELECT * FROM tracks WHERE id=?', (int(track_id),)).fetchone()
    if row is None:
        return None
    ratings = compute_track_ratings(db_path)
    stat = ratings.get(int(track_id))
    if full:
        track = _track_from_row(row)
        _apply_rating_fields(track, stat)
        return track
    data = dict(row)
    _apply_rating_fields(data, stat)
    return track_to_public(data)


def set_track_flags(db_path, track_id, favorite=None, enabled=None):
    ensure_schema(db_path)
    updates = []
    params = []
    if favorite is not None:
        updates.append('favorite=?')
        params.append(1 if favorite else 0)
    if enabled is not None:
        updates.append('enabled=?')
        params.append(1 if enabled else 0)
    if not updates:
        return get_track(db_path, track_id)
    updates.append('updated_at=?')
    params.append(int(time.time()))
    params.append(int(track_id))
    with _DB_LOCK, _connect(db_path) as conn:
        cursor = conn.execute(
            'UPDATE tracks SET ' + ', '.join(updates) + ' WHERE id=?', params)
        if not cursor.rowcount:
            return None
    return get_track(db_path, track_id)


def _delete_votes_for_tracks(conn, track_ids, race_ids=(), map_path=None):
    """Remove votes of deleted tracks and unresolved votes of their races."""
    clauses = []
    params = []
    track_ids = [int(value) for value in track_ids]
    if track_ids:
        marks = ','.join('?' * len(track_ids))
        clauses.append('track_id IN (%s)' % marks)
        params.extend(track_ids)
    race_ids = sorted({str(value).strip() for value in race_ids
                       if str(value or '').strip()})
    if race_ids:
        marks = ','.join('?' * len(race_ids))
        clauses.append('vote_ref_race_id IN (%s)' % marks)
        params.extend(race_ids)
        clauses.append("(vote_ref_race_id='' AND race_id IN (%s))" % marks)
        params.extend(race_ids)
    if map_path is not None:
        clauses.append('(track_id IS NULL AND map_path=?)')
        params.append(map_path)
    if not clauses:
        return 0
    cursor = conn.execute(
        'DELETE FROM track_votes WHERE ' + ' OR '.join(clauses), params)
    return cursor.rowcount


def _seen_race_ids(conn, track_ids):
    ids = [int(value) for value in track_ids]
    if not ids:
        return []
    marks = ','.join('?' * len(ids))
    rows = conn.execute(
        "SELECT DISTINCT race_id FROM track_seen WHERE track_id IN (%s) "
        "AND race_id<>''" % marks, ids).fetchall()
    return [row['race_id'] for row in rows]


def delete_track(db_path, track_id):
    ensure_schema(db_path)
    with _DB_LOCK, _connect(db_path) as conn:
        row = conn.execute('SELECT * FROM tracks WHERE id=?', (int(track_id),)).fetchone()
        if row is None:
            return None
        seen_rows = conn.execute(
            'SELECT race_id FROM track_seen WHERE track_id=? OR alias_track_id=?',
            (int(track_id), int(track_id))).fetchall()
        race_ids = [seen['race_id'] for seen in seen_rows]
        _delete_votes_for_tracks(conn, [int(track_id)], race_ids)
        conn.execute('DELETE FROM track_seen WHERE track_id=? OR alias_track_id=?',
                     (int(track_id), int(track_id)))
        conn.execute('DELETE FROM tracks WHERE id=?', (int(track_id),))
    _invalidate_ratings_cache(db_path)
    return track_to_public(row)


def purge_tracks(db_path, map_path=None):
    ensure_schema(db_path)
    with _DB_LOCK, _connect(db_path) as conn:
        if map_path is None:
            ids = [row['id'] for row in conn.execute('SELECT id FROM tracks')]
            conn.execute('DELETE FROM track_votes')
            conn.execute('DELETE FROM track_seen')
            conn.execute('DELETE FROM tracks')
        else:
            ids = [row['id'] for row in conn.execute(
                'SELECT id FROM tracks WHERE map_path=?', (map_path,))]
            race_ids = _seen_race_ids(conn, ids)
            _delete_votes_for_tracks(conn, ids, race_ids, map_path=map_path)
            if ids:
                marks = ','.join('?' * len(ids))
                conn.execute('DELETE FROM track_seen WHERE track_id IN (%s)'
                             % marks, ids)
                conn.execute('DELETE FROM tracks WHERE map_path=?', (map_path,))
    _invalidate_ratings_cache(db_path)
    return len(ids)


def mark_used(db_path, track_id, race_id='', when=None):
    ensure_schema(db_path)
    stamp = int(when if when is not None else time.time())
    with _DB_LOCK, _connect(db_path) as conn:
        row = conn.execute('SELECT * FROM tracks WHERE id=?', (int(track_id),)).fetchone()
        if row is None:
            return None
        race_text = _clean_text(race_id, 64)
        conn.execute(
            "UPDATE tracks SET last_used_at=?, times_used=times_used+1, "
            "race_id=CASE WHEN ?<>'' THEN ? ELSE race_id END, updated_at=? "
            "WHERE id=?",
            (stamp, race_text, race_text, stamp, int(track_id)))
        conn.execute(
            'INSERT INTO track_seen(track_id,race_id,map_path,map_fp,map_sig,'
            'alias_track_id,similarity,reversed,source,seen_at) '
            'VALUES(?,?,?,?,?,?,?,?,?,?)',
            (int(track_id), race_text, row['map_path'], row['map_fp'],
             row['map_sig'], None, None, 0, 'used', stamp))
    return get_track(db_path, track_id)


def consume_track_used(db_path, runtime_dir):
    """Consume ``runtime/track_used.txt`` (one ``track_id|race_id|ts`` line)."""
    path = os.path.join(runtime_dir, 'track_used.txt')
    if not os.path.isfile(path):
        return 0
    processing = path + '.processing'
    try:
        os.replace(path, processing)
    except OSError:
        return 0
    count = 0
    try:
        with open(processing, 'r', encoding='utf-8', errors='replace') as handle:
            lines = handle.read(65536).splitlines()
        for line in lines:
            text = line.strip()
            if not text or text.startswith('#'):
                continue
            parts = text.split('|')
            try:
                track_id = int(parts[0])
            except (TypeError, ValueError):
                continue
            race_id = parts[1].strip() if len(parts) > 1 else ''
            stamp = None
            if len(parts) > 2:
                try:
                    stamp = int(float(parts[2]))
                except (TypeError, ValueError):
                    stamp = None
            try:
                if mark_used(db_path, track_id, race_id, stamp) is not None:
                    count += 1
            except Exception:
                log.exception('track_used entry failed')
    finally:
        try:
            os.remove(processing)
        except OSError:
            pass
    return count


def consume_track_votes(db_path, runtime_dir):
    """Consume ``runtime/track_votes.ndjson`` into the ``track_votes`` table.

    Each valid line is a JSON object::

        {"race_id": "...", "vote_ref_race_id": "...", "track_id": N,
         "pid": N, "name": "...", "vote": 1|-1|0, "map_path": "...",
         "created": UNIX}

    Malformed lines are ignored.  ``(race_id, pid)`` upserts so a changed vote
    inside one race replaces the previous choice; the rating aggregate later
    keeps the latest vote per ``(track_id, pid)``.
    """
    path = os.path.join(runtime_dir, 'track_votes.ndjson')
    if not os.path.isfile(path):
        return 0
    processing = path + '.processing'
    try:
        os.replace(path, processing)
    except OSError:
        return 0
    count = 0
    try:
        with open(processing, 'r', encoding='utf-8', errors='replace') as handle:
            raw_lines = handle.read().splitlines()
        entries = []
        now = int(time.time())
        for line in raw_lines:
            text = line.strip()
            if not text or text.startswith('#'):
                continue
            try:
                item = json.loads(text)
            except (ValueError, TypeError):
                continue
            if not isinstance(item, dict):
                continue
            race_id = _clean_text(item.get('race_id'), 64)
            if not race_id:
                continue
            ref_race_id = _clean_text(item.get('vote_ref_race_id'), 64)
            try:
                pid = int(item.get('pid'))
            except (TypeError, ValueError, OverflowError):
                continue
            if isinstance(item.get('pid'), bool) or pid < 0:
                continue
            vote_raw = item.get('vote')
            if isinstance(vote_raw, bool):
                continue
            try:
                vote = int(vote_raw)
            except (TypeError, ValueError, OverflowError):
                continue
            if vote not in (-1, 0, 1):
                continue
            track_id_raw = item.get('track_id')
            track_id = None
            if not isinstance(track_id_raw, bool):
                try:
                    candidate = int(track_id_raw)
                except (TypeError, ValueError, OverflowError):
                    candidate = 0
                if candidate > 0:
                    track_id = candidate
            created_raw = item.get('created')
            if isinstance(created_raw, bool):
                created = now
            else:
                try:
                    created = int(float(created_raw))
                except (TypeError, ValueError, OverflowError):
                    created = now
            entries.append({
                'race_id': race_id,
                'vote_ref_race_id': ref_race_id,
                'track_id': track_id,
                'pid': pid,
                'name': _clean_text(item.get('name'), 80),
                'vote': vote,
                'map_path': _clean_text(item.get('map_path'), 256),
                'created': created,
            })
        if not entries:
            return 0
        ensure_schema(db_path)
        with _DB_LOCK, _connect(db_path) as conn:
            conn.execute('BEGIN IMMEDIATE')
            for entry in entries:
                track_id = entry['track_id']
                if not track_id:
                    track_id = _resolve_vote_track(
                        conn, entry['vote_ref_race_id'], entry['race_id'])
                conn.execute(
                    'INSERT INTO track_votes(race_id, vote_ref_race_id, '
                    'track_id, pid, name, vote, map_path, created) '
                    'VALUES(?,?,?,?,?,?,?,?) '
                    'ON CONFLICT(race_id, pid) DO UPDATE SET '
                    'vote_ref_race_id=excluded.vote_ref_race_id, '
                    'track_id=COALESCE(excluded.track_id, track_votes.track_id), '
                    'name=excluded.name, vote=excluded.vote, '
                    'map_path=excluded.map_path, created=excluded.created',
                    (entry['race_id'], entry['vote_ref_race_id'], track_id,
                     entry['pid'], entry['name'], entry['vote'],
                     entry['map_path'], entry['created']))
                count += 1
        _invalidate_ratings_cache(db_path)
    except Exception:
        log.exception('track_votes ingest failed')
    finally:
        try:
            os.remove(processing)
        except OSError:
            pass
    return count


def ingest_pending_tracks(db_path, runtime_dir, dedupe=True,
                          mode=TRACK_MODE_DEFAULT):
    """Ingest ``runtime/track_pending/*.trk``; never raises per-file errors.

    In ``generate`` mode pending files are consumed without touching the
    library: the panel removes them and reports them in ``ignored``.
    """
    mode = normalize_track_mode(mode)
    pending_dir = os.path.join(runtime_dir, 'track_pending')
    summary = {'added': 0, 'duplicates': 0, 'rejected': 0, 'ignored': 0,
               'errors': [], 'mode': mode}
    if not os.path.isdir(pending_dir):
        return summary
    try:
        names = sorted(os.listdir(pending_dir))
    except OSError:
        return summary
    for name in names:
        if not name.endswith('.trk'):
            continue
        path = os.path.join(pending_dir, name)
        if not os.path.isfile(path):
            continue
        processing = path + '.processing'
        try:
            os.replace(path, processing)
        except OSError:
            continue
        if mode == 'generate':
            try:
                os.remove(processing)
            except OSError:
                pass
            summary['ignored'] += 1
            continue
        try:
            if os.path.getsize(processing) > MAX_TRK_BYTES:
                raise TrackFormatError('trk file is too large')
            with open(processing, 'r', encoding='utf-8') as handle:
                text = handle.read(MAX_TRK_BYTES + 1)
            parsed = normalize_track(parse_trk_text(text))
            if not parsed.get('race_id'):
                parsed['race_id'] = os.path.splitext(name)[0]
            result = add_track(db_path, parsed, dedupe=dedupe, source='pending')
            if result.get('duplicate'):
                summary['duplicates'] += 1
            else:
                summary['added'] += 1
            try:
                os.remove(processing)
            except OSError:
                pass
        except Exception as exc:
            summary['rejected'] += 1
            if len(summary['errors']) < 20:
                summary['errors'].append('%s: %s' % (name, str(exc)[:160]))
            try:
                os.replace(processing, path + '.bad')
            except OSError:
                try:
                    os.remove(processing)
                except OSError:
                    pass
    return summary


def write_current_map(runtime_dir, map_path='', map_fp='', map_sig='',
                      algo=TRACK_ALGO_VERSION, name=''):
    os.makedirs(runtime_dir, exist_ok=True)
    line = '|'.join([
        _sanitize_field(map_path, 256),
        _sanitize_field(map_fp, 64),
        _sanitize_field(map_sig, 64),
        _sanitize_field(algo, 32),
        _sanitize_field(name, 160),
    ])
    path = os.path.join(runtime_dir, 'current_map.txt')
    _atomic_write_text(path, line + '\n')
    return path


def _projection_priority(row):
    promoted = bool(row['favorite']) or str(row['source'] or '') == 'manual'
    last_used = row['last_used_at'] if row['last_used_at'] is not None else -1
    return (
        0 if promoted else 1,
        0 if bool(row['favorite']) else 1,
        0 if bool(row['enabled']) else 1,
        -int(last_used),
        -int(row['times_used'] or 0),
        int(row['id']),
    )


def select_projection_rows(rows, tracks_max):
    """Apply the per-bucket limit, preserving favourites and manual tracks.

    A bucket is the format (``rally`` is split by surface: gravel/asphalt).
    Ordinary rows above the limit are not part of the runtime projection but
    stay in SQLite; raising the limit brings them back.
    """
    limit = sanitize_tracks_max(tracks_max)
    by_bucket = {}
    for row in rows:
        key = track_bucket(row['format'], row['surface'])
        by_bucket.setdefault(key, []).append(row)
    selected = []
    for key in sorted(by_bucket):
        group = by_bucket[key]
        ordered = sorted(group, key=_projection_priority)
        promoted = [r for r in ordered if bool(r['favorite'])
                    or str(r['source'] or '') == 'manual']
        promoted_ids = {int(r['id']) for r in promoted}
        rest = [r for r in ordered if int(r['id']) not in promoted_ids]
        keep = promoted + rest[:max(0, limit - len(promoted))]
        selected.extend(keep)
    selected.sort(key=lambda row: (
        0 if bool(row['favorite']) else 1,
        row['format'],
        -(int(row['last_used_at']) if row['last_used_at'] is not None else 0),
        -int(row['times_used'] or 0),
        int(row['id']),
    ))
    return selected


def _select_projection_rows(rows, tracks_max):
    return select_projection_rows(rows, tracks_max)


def group_tracks(tracks, selected_ids, tracks_max):
    """Summarize tracks per limit bucket for the dashboard API/UI."""
    limit = sanitize_tracks_max(tracks_max)
    buckets = {}

    def ensure(key):
        if key not in buckets:
            fmt, surf = key
            buckets[key] = {
                'key': track_bucket_key(fmt, surf),
                'format': fmt,
                'surface': surf,
                'active': 0,
                'count': 0,
                'total': 0,
                'limit': limit,
                'hidden': 0,
            }
        return buckets[key]

    for track in tracks:
        key = track_bucket(track.get('format'), track.get('surface'))
        bucket = ensure(key)
        bucket['count'] += 1
        if int(track.get('id') or 0) in selected_ids:
            bucket['active'] += 1
    if any(key[0] == 'rally' for key in buckets):
        for surf in RALLY_BUCKET_SURFACES:
            ensure(('rally', surf))
    format_order = {fmt: index for index, fmt in enumerate(TRACK_FORMATS)}
    surface_order = {surf: index for index, surf in enumerate(RALLY_BUCKET_SURFACES)}

    def order(item):
        (fmt, surf), _bucket = item
        return (format_order.get(fmt, len(format_order)), fmt,
                surface_order.get(surf, len(surface_order)), surf)

    groups = []
    for _key, bucket in sorted(buckets.items(), key=order):
        bucket['total'] = bucket['count']
        bucket['hidden'] = max(0, bucket['count'] - bucket['active'])
        groups.append(bucket)
    return groups


def build_runtime_projection(db_path, runtime_dir, map_path='', map_fp='',
                             map_sig='', algo=TRACK_ALGO_VERSION,
                             tracks_max=TRACK_MAX_DEFAULT,
                             tracks_mode=TRACK_MODE_DEFAULT):
    """Atomically write ``tracks_index.txt`` and ``tracks/<id>.trk``.

    Only active rows (within the per-bucket limit plus promoted rows) reach
    the index and ``tracks/``; hidden rows remain untouched in SQLite.
    """
    tracks_mode = normalize_track_mode(tracks_mode)
    os.makedirs(runtime_dir, exist_ok=True)
    tracks_dir = os.path.join(runtime_dir, 'tracks')
    os.makedirs(tracks_dir, exist_ok=True)
    rows = []
    if map_path:
        ensure_schema(db_path)
        with _connect(db_path) as conn:
            rows = conn.execute(
                'SELECT * FROM tracks WHERE map_path=? AND map_fp=? AND map_sig=? '
                'AND algo_version=? ORDER BY id ASC',
                (map_path, map_fp, map_sig, algo)).fetchall()
    selected = select_projection_rows(rows, tracks_max)
    keep_ids = set()
    names = {}
    used_names = set()
    for row in selected:
        track = _track_from_row(row)
        name = _sanitize_field(track.get('name'), 80)
        if not name:
            name = generate_track_name(used_names)
        track['name'] = name
        used_names.add(name.lower())
        names[int(track['id'])] = name
        text = format_trk(track, track_id=track['id'])
        _atomic_write_text(os.path.join(tracks_dir, '%d.trk' % int(track['id'])), text)
        keep_ids.add(int(track['id']))
    lines = ['INDEX|1|%s|%s|%s' % (_sanitize_field(algo, 32),
                                    _sanitize_field(map_fp, 64),
                                    _sanitize_field(map_sig, 64))]
    for row in selected:
        name = names.get(int(row['id']), '')
        last_used = int(row['last_used_at']) if row['last_used_at'] is not None else 0
        lines.append('T|%d|%s|%s|%.2f|%d|%d|%d|%d|%s' % (
            int(row['id']),
            _sanitize_field(row['format'], 32),
            _sanitize_field(row['surface'], 32),
            float(row['length'] or 0),
            1 if bool(row['favorite']) else 0,
            1 if bool(row['enabled']) else 0,
            int(row['times_used'] or 0),
            last_used,
            name,
        ))
    _atomic_write_text(os.path.join(runtime_dir, 'tracks_index.txt'),
                       '\n'.join(lines) + '\n')
    write_track_ratings(db_path, runtime_dir, map_path=map_path,
                        map_fp=map_fp, map_sig=map_sig, algo=algo)
    # Remove stale per-track files after the new index is live.  A reader that
    # raced with the previous index falls back to local generation.
    try:
        for name in os.listdir(tracks_dir):
            if not name.endswith('.trk'):
                continue
            try:
                track_id = int(name[:-4])
            except ValueError:
                continue
            if track_id not in keep_ids:
                try:
                    os.remove(os.path.join(tracks_dir, name))
                except OSError:
                    pass
    except OSError:
        pass
    return len(selected)
