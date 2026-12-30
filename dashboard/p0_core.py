"""P0 core: SQLite access, RBAC, audit trail and shared request helpers.

This module is the persistence base for the P0 domain modules.  The public
facade lives in ``dashboard/p0_backend.py`` and proxies attribute access and
monkeypatches back here.
"""
import json
import os
import sqlite3
import time

from flask import jsonify, request
from werkzeug.security import check_password_hash

try:
    from . import db as _db
    from . import track_library
    from . import race_configs
except ImportError:
    import db as _db
    import track_library
    import race_configs


ROLES = ('admin', 'operator', 'viewer')
ROLE_RANKS = {'viewer': 1, 'operator': 2, 'admin': 3}


def role_rank(role):
    """Return the numeric rank of a role; unknown roles rank as viewer."""
    if not isinstance(role, str):
        return ROLE_RANKS['viewer']
    return ROLE_RANKS.get(role.strip().lower(), ROLE_RANKS['viewer'])


def role_at_least(role, minimum):
    """True when `role` is at least as privileged as `minimum`."""
    return role_rank(role) >= role_rank(minimum)


# Shared with track_library (and any other dashboard module touching the same
# kunetska.db file) through dashboard.db.
_DB_LOCK = _db.DB_LOCK
_RBAC_DB_PATH = None
_ClosingConnection = _db.ClosingConnection


def _connect(db_path):
    return _db.connect(db_path)


def _init_db(db_path):
    with _DB_LOCK, _connect(db_path) as conn:
        conn.executescript('''
            CREATE TABLE IF NOT EXISTS races (
              id TEXT PRIMARY KEY, mode TEXT, format TEXT, car TEXT, track TEXT,
              started_at INTEGER, ended_at INTEGER, reason TEXT, season_id INTEGER,
              suspicious INTEGER DEFAULT 0, suspicion TEXT DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS race_results (
              id INTEGER PRIMARY KEY AUTOINCREMENT, race_id TEXT NOT NULL,
              pid INTEGER, name TEXT, place INTEGER, finish_time REAL,
              penalty_sec REAL DEFAULT 0, score INTEGER DEFAULT 0,
              disq INTEGER DEFAULT 0, dnf INTEGER DEFAULT 0,
              UNIQUE(race_id, pid)
            );
            CREATE INDEX IF NOT EXISTS race_results_race_idx ON race_results(race_id);
            CREATE INDEX IF NOT EXISTS race_results_pid_idx ON race_results(pid);
            CREATE TABLE IF NOT EXISTS race_participants (
              race_id TEXT NOT NULL, pid INTEGER NOT NULL, name TEXT,
              PRIMARY KEY (race_id, pid)
            );
            CREATE INDEX IF NOT EXISTS race_participants_race_idx ON race_participants(race_id);
            CREATE TABLE IF NOT EXISTS mission_results (
              id INTEGER PRIMARY KEY AUTOINCREMENT, pid INTEGER NOT NULL, name TEXT,
              format TEXT, tariff TEXT, score INTEGER DEFAULT 0, stars INTEGER DEFAULT 0,
              distance REAL DEFAULT 0, time REAL, reason TEXT, ts INTEGER,
              season_id INTEGER, penalties TEXT DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS mission_results_pid_idx ON mission_results(pid);
            CREATE INDEX IF NOT EXISTS mission_results_season_idx ON mission_results(season_id);
            CREATE INDEX IF NOT EXISTS mission_results_ts_idx ON mission_results(ts);
            CREATE TABLE IF NOT EXISTS players (
              pid INTEGER PRIMARY KEY, name TEXT, first_seen INTEGER, last_seen INTEGER,
              races INTEGER DEFAULT 0, wins INTEGER DEFAULT 0, podiums INTEGER DEFAULT 0,
              best_time REAL
            );
            CREATE TABLE IF NOT EXISTS incidents (
              id INTEGER PRIMARY KEY AUTOINCREMENT, race_id TEXT, ts INTEGER,
              pid INTEGER, name TEXT, kind TEXT, detail TEXT,
              other_pid INTEGER, other_name TEXT
            );
            CREATE INDEX IF NOT EXISTS incidents_race_idx ON incidents(race_id);
            CREATE INDEX IF NOT EXISTS incidents_pid_idx ON incidents(pid);
            CREATE TABLE IF NOT EXISTS seasons (
              id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE,
              starts_at INTEGER, ends_at INTEGER, active INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS season_points (
              season_id INTEGER, pid INTEGER, name TEXT NOT NULL DEFAULT '',
              points INTEGER DEFAULT 0,
              PRIMARY KEY (season_id, name)
            );
            CREATE TABLE IF NOT EXISTS audit (
              id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, user TEXT,
              action TEXT, detail TEXT
            );
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE IF NOT EXISTS dashboard_users (
              username TEXT PRIMARY KEY, password_hash TEXT NOT NULL,
              role TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
              created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
              created_by TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS schedules (
              id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
              action TEXT NOT NULL, interval_seconds INTEGER NOT NULL,
              next_run INTEGER NOT NULL, enabled INTEGER DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS module_presets (
              name TEXT PRIMARY KEY, flags TEXT NOT NULL, updated_at INTEGER NOT NULL,
              updated_by TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS race_presets (
              id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, config TEXT NOT NULL,
              created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
              created_by TEXT NOT NULL, updated_by TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS race_events (
              id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
              starts_at INTEGER NOT NULL, preset_id INTEGER, format TEXT NOT NULL,
              kind TEXT NOT NULL DEFAULT 'race', description TEXT NOT NULL DEFAULT '',
              status TEXT NOT NULL DEFAULT 'pending', announce_min INTEGER NOT NULL DEFAULT 0,
              auto_start INTEGER NOT NULL DEFAULT 0,
              config_id TEXT, config_name TEXT, config_json TEXT,
              created_at INTEGER NOT NULL, created_by TEXT NOT NULL,
              started_at INTEGER, ends_at INTEGER, error TEXT
            );
            CREATE INDEX IF NOT EXISTS race_events_schedule_idx ON race_events(status,starts_at);
            CREATE TABLE IF NOT EXISTS crash_events (
              id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL,
              signature TEXT NOT NULL, level TEXT NOT NULL, detail TEXT NOT NULL,
              snapshot_dir TEXT
            );
            CREATE INDEX IF NOT EXISTS crash_events_ts_idx ON crash_events(ts DESC);
            CREATE INDEX IF NOT EXISTS crash_events_signature_ts_idx ON crash_events(signature,ts DESC);
            CREATE TABLE IF NOT EXISTS mod_integrity (
              name TEXT PRIMARY KEY, sha256 TEXT NOT NULL, size INTEGER NOT NULL,
              updated_at INTEGER NOT NULL
            );
        ''')
        # Older development databases may have been created before optional
        # race season assignment was introduced.
        cols = {row['name'] for row in conn.execute('PRAGMA table_info(races)')}
        if 'season_id' not in cols:
            conn.execute('ALTER TABLE races ADD COLUMN season_id INTEGER')
        if 'suspicious' not in cols:
            conn.execute('ALTER TABLE races ADD COLUMN suspicious INTEGER DEFAULT 0')
        if 'suspicion' not in cols:
            conn.execute("ALTER TABLE races ADD COLUMN suspicion TEXT DEFAULT ''")
        mission_cols = {row['name'] for row in conn.execute('PRAGMA table_info(mission_results)')}
        if 'penalties' not in mission_cols:
            conn.execute("ALTER TABLE mission_results ADD COLUMN penalties TEXT DEFAULT ''")
        season_point_cols = {row['name'] for row in conn.execute(
            'PRAGMA table_info(season_points)')}
        if 'name' not in season_point_cols:
            # Season points are keyed by the stable driver name, not the
            # reusable BeamMP pid. Migrate legacy pid-keyed rows and keep
            # their points; fall back to the latest known mission/player name
            # or the pid string.
            conn.execute('ALTER TABLE season_points RENAME TO season_points_legacy')
            conn.execute('''CREATE TABLE season_points (
                season_id INTEGER, pid INTEGER, name TEXT NOT NULL DEFAULT '',
                points INTEGER DEFAULT 0,
                PRIMARY KEY (season_id, name)
            )''')
            conn.execute('''INSERT OR REPLACE INTO season_points(season_id,pid,name,points)
                SELECT sp.season_id, sp.pid,
                       COALESCE(
                         NULLIF(TRIM((SELECT mr.name FROM mission_results mr
                           WHERE mr.pid=sp.pid AND mr.name IS NOT NULL
                             AND TRIM(mr.name)<>''
                           ORDER BY mr.ts DESC, mr.id DESC LIMIT 1)), ''),
                         NULLIF(TRIM((SELECT pl.name FROM players pl
                           WHERE pl.pid=sp.pid AND pl.name IS NOT NULL
                             AND TRIM(pl.name)<>'')), ''),
                         CAST(sp.pid AS TEXT)),
                       sp.points
                  FROM season_points_legacy sp''')
            conn.execute('DROP TABLE season_points_legacy')
        event_cols = {row['name'] for row in conn.execute('PRAGMA table_info(race_events)')}
        if 'kind' not in event_cols:
            conn.execute("ALTER TABLE race_events ADD COLUMN kind TEXT NOT NULL DEFAULT 'race'")
        if 'description' not in event_cols:
            conn.execute("ALTER TABLE race_events ADD COLUMN description TEXT NOT NULL DEFAULT ''")
        if 'ends_at' not in event_cols:
            conn.execute('ALTER TABLE race_events ADD COLUMN ends_at INTEGER')
        if 'auto_start' not in event_cols:
            conn.execute('ALTER TABLE race_events ADD COLUMN auto_start INTEGER NOT NULL DEFAULT 0')
        for column in ('config_id', 'config_name', 'config_json'):
            if column not in event_cols:
                conn.execute(f'ALTER TABLE race_events ADD COLUMN {column} TEXT')
        # Old "Мои сценарии" become user race configs; the model lists used to
        # live inside their JSON and are no longer part of a config.
        try:
            for row in conn.execute('SELECT id,config FROM race_presets').fetchall():
                try:
                    raw = json.loads(row['config'])
                except (TypeError, json.JSONDecodeError):
                    continue
                if not isinstance(raw, dict):
                    continue
                if any(key in raw for key in race_configs.LEGACY_PRESET_FIELDS):
                    cleaned = race_configs.clean_legacy_config(raw)
                    conn.execute(
                        'UPDATE race_presets SET config=? WHERE id=?',
                        (json.dumps(cleaned, ensure_ascii=False, separators=(',', ':')),
                         row['id']))
        except Exception:
            pass
        # Backfill calendar race events created before config snapshots existed.
        try:
            legacy_events = conn.execute(
                'SELECT id,preset_id FROM race_events '
                'WHERE config_json IS NULL AND preset_id IS NOT NULL').fetchall()
            for event in legacy_events:
                preset = conn.execute(
                    'SELECT name,config FROM race_presets WHERE id=?',
                    (event['preset_id'],)).fetchone()
                if not preset:
                    continue
                try:
                    raw = json.loads(preset['config'])
                except (TypeError, json.JSONDecodeError):
                    continue
                if not isinstance(raw, dict):
                    continue
                cleaned = race_configs.clean_legacy_config(raw)
                conn.execute(
                    'UPDATE race_events SET config_id=?,config_name=?,config_json=? '
                    'WHERE id=? AND config_json IS NULL',
                    (str(event['preset_id']), preset['name'],
                     json.dumps(cleaned, ensure_ascii=False, separators=(',', ':')),
                     event['id']))
        except Exception:
            pass
        track_library.init_track_tables(conn)


def database_path():
    """Path to the dashboard SQLite database initialized at startup."""
    if _RBAC_DB_PATH:
        return _RBAC_DB_PATH
    dashboard_dir = os.path.dirname(os.path.abspath(__file__))
    return os.environ.get('KUNETSKA_DB_PATH',
                          os.path.join(dashboard_dir, 'data', 'kunetska.db'))


def _setting(conn, key, default=None):
    row = conn.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
    return row['value'] if row else default


def _set_setting(conn, key, value):
    conn.execute('INSERT INTO settings(key,value) VALUES(?,?) '
                 'ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                 (key, str(value)))


def _ensure_bootstrap_roles(db_path, allowed_users):
    owner = allowed_users[0] if allowed_users else 'admin'
    with _DB_LOCK, _connect(db_path) as conn:
        if _setting(conn, 'rbac_bootstrapped') == '1':
            return
        if _setting(conn, 'role:' + owner) is None:
            _set_setting(conn, 'role:' + owner, 'admin')
        _set_setting(conn, 'rbac_owner', owner)
        _set_setting(conn, 'rbac_bootstrapped', '1')


def _role(conn, username):
    local = conn.execute('SELECT role,enabled FROM dashboard_users WHERE username=?', (username,)).fetchone()
    if local:
        return local['role'] if local['enabled'] and local['role'] in ROLES else 'viewer'
    value = _setting(conn, 'role:' + username, 'viewer')
    return value if value in ROLES else 'viewer'


def local_authenticate(username, password):
    """Return None for a PAM identity, otherwise the local authentication result."""
    with _connect(_RBAC_DB_PATH) as conn:
        row = conn.execute('SELECT password_hash,enabled FROM dashboard_users WHERE username=?', (username,)).fetchone()
    if row is None:
        return None
    return bool(row['enabled'] and check_password_hash(row['password_hash'], password))


def local_user_enabled(username):
    with _connect(_RBAC_DB_PATH) as conn:
        row = conn.execute('SELECT enabled FROM dashboard_users WHERE username=?', (username,)).fetchone()
    return bool(row and row['enabled'])


def local_user_exists(username):
    with _connect(_RBAC_DB_PATH) as conn:
        return conn.execute('SELECT 1 FROM dashboard_users WHERE username=?', (username,)).fetchone() is not None


def _enabled_admin_count(conn, allowed_users):
    names = set(allowed_users)
    names.update(row['key'][5:] for row in conn.execute("SELECT key FROM settings WHERE key LIKE 'role:%'"))
    names.update(row['username'] for row in conn.execute('SELECT username FROM dashboard_users'))
    return sum(1 for name in names if _role(conn, name) == 'admin' and
               (name in allowed_users or conn.execute('SELECT 1 FROM dashboard_users WHERE username=? AND enabled=1', (name,)).fetchone()))


def user_role(username):
    """Return a user's persisted role from the database initialized at startup."""
    if not isinstance(username, str) or not username:
        return 'viewer'
    db_path = _RBAC_DB_PATH
    if not db_path:
        return 'viewer'
    with _connect(db_path) as conn:
        return _role(conn, username)


def _audit(conn, username, action, detail):
    """Write one audit row on an already-open transaction."""
    conn.execute('INSERT INTO audit(ts,user,action,detail) VALUES(?,?,?,?)',
                 (int(time.time()), username, action,
                  json.dumps(detail, ensure_ascii=False, separators=(',', ':'))
                  if not isinstance(detail, str) else detail))


def audit_action(username, action, detail):
    with _DB_LOCK, _connect(_RBAC_DB_PATH) as conn:
        conn.execute('CREATE TABLE IF NOT EXISTS audit ('
                     'id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, user TEXT, '
                     'action TEXT, detail TEXT)')
        _audit(conn, username, action, detail)


def _response_error(message, status=400):
    return jsonify({'success': False, 'error': str(message)}), status


def _json_body():
    value = request.get_json(silent=True)
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError('JSON body must be an object')
    return value


def _int_arg(name, default, low, high):
    try:
        value = int(request.args.get(name, default))
    except (TypeError, ValueError, OverflowError):
        value = default
    return max(low, min(high, value))


def _number(value, default=None, integer=False):
    if isinstance(value, bool) or value is None:
        return default
    try:
        number = int(value) if integer else float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if not isinstance(number, (int, float)) or (isinstance(number, float) and not (number == number and abs(number) != float('inf'))):
        return default
    return number


def _pid(value):
    return _number(value, None, True)


def _name(value, fallback=''):
    if value is None:
        return fallback
    return str(value).strip()[:128] or fallback


def _has_presence(conn):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='player_presence'").fetchone() is not None
