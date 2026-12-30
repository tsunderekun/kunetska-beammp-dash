"""P0 core: SQLite access, RBAC, audit trail and shared request helpers.

This module is the persistence base for the P0 domain modules.  The public
facade lives in ``dashboard/p0_backend.py`` and proxies attribute access and
monkeypatches back here.
"""
import json
import os
import re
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


_CORE_DRIVER_UID_RE = re.compile(r'(?:b:[0-9a-f]{16}|n:[0-9a-f]{16})')
_CORE_ASCII_LOWER_TABLE = str.maketrans(
    'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz')


def _core_valid_driver_uid(raw, pid=None):
    if not isinstance(raw, str) or len(raw) > 40:
        return ''
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        return ''
    if _CORE_DRIVER_UID_RE.fullmatch(raw) is None:
        return ''
    return raw


def _core_driver_key(uid, name, pid=None):
    if uid:
        return uid
    text = str(name).strip() if name is not None else ''
    if text:
        return 'legacy:name:' + text.translate(_CORE_ASCII_LOWER_TABLE)
    if pid is not None:
        return 'legacy:pid:' + str(pid)
    return 'legacy:pid:'


def _migrate_season_points(conn, old_cols):
    """Move legacy season_points (pid- or name-keyed) to the driver_key schema."""
    has_name_col = 'name' in old_cols
    source_points = {}
    season_pid_names = {}
    season_pid_source = {}
    season_pid_display = {}
    season_pid_rows = set()
    source_queries = (
        '''SELECT r.season_id AS season_id, rr.pid AS pid, rr.name AS name,
                  rr.score AS score, rr.driver_uid AS driver_uid,
                  COALESCE(r.ended_at, r.started_at, 0) AS ts, rr.id AS id
             FROM race_results rr JOIN races r ON r.id=rr.race_id
            WHERE r.season_id IS NOT NULL''',
        '''SELECT season_id, pid, name, score, driver_uid,
                  COALESCE(ts, 0) AS ts, id
             FROM mission_results WHERE season_id IS NOT NULL''',
    )
    source_rows = []
    for source_order, query in enumerate(source_queries):
        for row in conn.execute(query):
            order = (_number(row['ts'], 0, True) or 0,
                     _number(row['id'], 0, True) or 0,
                     source_order)
            source_rows.append((order, row))
    source_rows.sort(key=lambda item: item[0])
    for order, row in source_rows:
        raw_pid = row['pid']
        pid = _number(raw_pid, None, True)
        raw_name = row['name']
        name_text = str(raw_name).strip() if raw_name is not None else ''
        uid = _core_valid_driver_uid(row['driver_uid'], pid)
        key = _core_driver_key(uid, name_text, pid)
        slot = (row['season_id'], key)
        score = _number(row['score'], 0) or 0
        source_points[slot] = source_points.get(slot, 0) + score
        if row['season_id'] is not None and pid is not None:
            season_pid_rows.add((row['season_id'], pid))
            norm = name_text.translate(_CORE_ASCII_LOWER_TABLE)
            if norm:
                season_pid_names.setdefault((row['season_id'], pid), set()).add(norm)
                if name_text:
                    season_pid_display[(row['season_id'], pid)] = (order, name_text)
            pid_slot = (row['season_id'], pid)
            season_pid_source[pid_slot] = season_pid_source.get(pid_slot, 0) + score

    grouped = {}
    order_index = 0
    for row in conn.execute('SELECT * FROM season_points'):
        old = dict(row)
        order_index += 1
        season_id = old.get('season_id')
        pid = _number(old.get('pid'), None, True) if 'pid' in old_cols else None
        raw_uid = old.get('driver_uid') if 'driver_uid' in old_cols else ''
        uid = _core_valid_driver_uid(raw_uid, pid)
        raw_name = ''
        if has_name_col and old.get('name') is not None:
            raw_name = str(old.get('name')).strip()
        points = _number(old.get('points'), 0) or 0
        pid_source = (season_pid_source.get((season_id, pid), 0)
                      if pid is not None else 0)
        norm_names = (season_pid_names.get((season_id, pid), set())
                      if pid is not None else set())

        if not has_name_col:
            # Old PID-keyed table. Attribute by the results of this season only;
            # never borrow a name from another season or a reused PID.
            display_name = raw_name
            if not display_name and pid is not None:
                latest = season_pid_display.get((season_id, pid))
                if latest:
                    display_name = latest[1]
            if pid is not None and (season_id, pid) not in season_pid_rows:
                key = 'legacy:pid:' + str(pid)
                mode = 'carry_all'
                slot_source = 0
            elif not norm_names:
                key = 'legacy:pid:' + str(pid) if pid is not None else 'legacy:pid:'
                mode = 'normal'
                slot_source = source_points.get((season_id, key), 0) or 0
            elif len(norm_names) == 1:
                norm = next(iter(norm_names))
                legacy_key = 'legacy:name:' + norm
                if uid and (season_id, uid) in source_points and (
                        season_id, legacy_key) not in source_points:
                    key = uid
                else:
                    key = legacy_key
                mode = 'normal'
                slot_source = source_points.get((season_id, key), 0) or 0
            else:
                # Reused PID: results rebuild by their name keys. Keep only the
                # uncovered remainder in the non-overlapping PID bucket.
                key = 'legacy:pid:' + str(pid) if pid is not None else 'legacy:pid:'
                mode = 'remainder'
                slot_source = source_points.get((season_id, key), 0) or 0
                if pid is not None:
                    display_name = str(pid)
            if not display_name and pid is not None:
                display_name = str(pid)
        else:
            # Name-keyed legacy table (may also carry a pid column).
            effective_name = raw_name
            if not effective_name and pid is not None and len(norm_names) != 1:
                key = 'legacy:pid:' + str(pid) if pid is not None else 'legacy:pid:'
                mode = 'remainder'
                slot_source = source_points.get((season_id, key), 0) or 0
                display_name = str(pid)
            else:
                if not effective_name and pid is not None:
                    effective_name = next(iter(norm_names))
                    latest = season_pid_display.get((season_id, pid))
                    if latest:
                        effective_name = latest[1]
                if uid and (season_id, uid) in source_points:
                    key = uid
                else:
                    key = _core_driver_key('', effective_name, pid)
                mode = 'normal'
                slot_source = source_points.get((season_id, key), 0) or 0
                display_name = raw_name or effective_name

        if not display_name and pid is not None:
            display_name = str(pid)
        slot = (season_id, key)
        entry = grouped.get(slot)
        if entry is None:
            entry = {
                'uid': uid if not key.startswith('legacy:') else '',
                'name': display_name,
                'pid': pid,
                'old_points': 0,
                'carry': 0,
                'source': slot_source,
                'mode': mode,
                'order': order_index,
            }
            grouped[slot] = entry
        entry['old_points'] += points
        if not entry['name'] and display_name:
            entry['name'] = display_name
        if pid is not None and (entry['pid'] is None or pid > entry['pid']):
            entry['pid'] = pid
        if entry['mode'] != 'remainder':
            entry['source'] = max(entry['source'], slot_source)
        entry['pid_source'] = max(entry.get('pid_source', 0), pid_source)

    conn.execute('DROP TABLE IF EXISTS season_points_legacy')
    conn.execute('ALTER TABLE season_points RENAME TO season_points_legacy')
    conn.execute('''CREATE TABLE season_points (
        season_id INTEGER,
        driver_key TEXT NOT NULL,
        driver_uid TEXT NOT NULL DEFAULT '',
        pid INTEGER,
        name TEXT NOT NULL DEFAULT '',
        points INTEGER DEFAULT 0,
        legacy_carry INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (season_id, driver_key)
    )''')
    for (season_id, key), entry in grouped.items():
        mode = entry.get('mode')
        old_points = entry.get('old_points', 0) or 0
        if mode == 'remainder':
            carry = max(0, old_points - entry.get('pid_source', 0))
            if carry <= 0:
                continue
            points = carry
        elif mode == 'carry_all':
            carry = max(0, old_points)
            points = old_points
        else:
            source = entry.get('source', 0) or 0
            carry = max(0, old_points - source)
            points = old_points
        conn.execute('''INSERT INTO season_points(
                season_id,driver_key,driver_uid,pid,name,points,legacy_carry)
            VALUES(?,?,?,?,?,?,?)''',
            (season_id, key, entry['uid'], entry['pid'],
             entry['name'] or '', points, carry))
    conn.execute('DROP TABLE season_points_legacy')


def _normalize_season_points_keys(conn):
    """Reclassify legacy PID keys that actually carry a driver name."""
    cols = {row['name'] for row in conn.execute('PRAGMA table_info(season_points)')}
    if 'driver_key' not in cols:
        return
    carry_sql = 'legacy_carry' if 'legacy_carry' in cols else '0'
    uid_sql = 'driver_uid' if 'driver_uid' in cols else "''"
    rows = [dict(row) for row in conn.execute(
        'SELECT rowid AS rid, season_id, driver_key, ' + uid_sql +
        ' AS driver_uid, pid, name, points, ' + carry_sql +
        ' AS legacy_carry FROM season_points')]
    for row in rows:
        key = row.get('driver_key')
        if not isinstance(key, str) or not key.startswith('legacy:'):
            continue
        if key.startswith('legacy:name:'):
            continue
        display = str(row.get('name')).strip() if row.get('name') is not None else ''
        if key.startswith('legacy:pid:'):
            pid_suffix = key[len('legacy:pid:'):]
            if not display or display == pid_suffix:
                continue
            new_key = 'legacy:name:' + display.translate(_CORE_ASCII_LOWER_TABLE)
        else:
            # Pre-separation legacy keys were 'legacy:' + lowercase(name).
            suffix = key[len('legacy:'):]
            norm = (display or suffix).translate(_CORE_ASCII_LOWER_TABLE)
            if not norm:
                continue
            new_key = 'legacy:name:' + norm
        if new_key == key:
            continue
        target = conn.execute(
            'SELECT rowid FROM season_points WHERE season_id=? AND driver_key=?',
            (row['season_id'], new_key)).fetchone()
        points = _number(row.get('points'), 0) or 0
        carry = max(0, _number(row.get('legacy_carry'), 0) or 0)
        if target:
            conn.execute(
                'UPDATE season_points SET points=points+?, '
                'legacy_carry=legacy_carry+? WHERE rowid=?',
                (points, carry, target['rowid']))
            conn.execute('DELETE FROM season_points WHERE rowid=?', (row['rid'],))
        else:
            conn.execute(
                "UPDATE season_points SET driver_key=?, driver_uid='' WHERE rowid=?",
                (new_key, row['rid']))


def _mission_name_key(name):
    """Case-folded Unicode key used to keep preset names unique."""
    return str(name or '').strip().casefold()


def _migrate_mission_presets(conn):
    """Ensure ``mission_presets`` uses AUTOINCREMENT and a unique ``name_key``."""
    table = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='mission_presets'"
    ).fetchone()
    if table is not None and 'AUTOINCREMENT' not in (table['sql'] or '').upper():
        old_cols = [row['name'] for row in conn.execute(
            'PRAGMA table_info(mission_presets)')]
        conn.execute('ALTER TABLE mission_presets RENAME TO mission_presets_legacy')
        conn.execute('''
            CREATE TABLE mission_presets (
              id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL,
              name_key TEXT NOT NULL DEFAULT '', config TEXT NOT NULL,
              created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
              created_by TEXT NOT NULL, updated_by TEXT NOT NULL
            )
        ''')
        new_cols = [row['name'] for row in conn.execute(
            'PRAGMA table_info(mission_presets)')]
        shared = [col for col in new_cols if col in old_cols]
        column_list = ','.join('"' + col.replace('"', '""') + '"' for col in shared)
        conn.execute(
            f'INSERT INTO mission_presets ({column_list}) '
            f'SELECT {column_list} FROM mission_presets_legacy')
        conn.execute('DROP TABLE mission_presets_legacy')
    preset_cols = {row['name'] for row in conn.execute(
        'PRAGMA table_info(mission_presets)')}
    if 'name_key' not in preset_cols:
        conn.execute(
            "ALTER TABLE mission_presets ADD COLUMN name_key TEXT NOT NULL DEFAULT ''")
    conn.execute('DROP INDEX IF EXISTS mission_presets_name_key_idx')
    used = set()
    rows = conn.execute(
        'SELECT id,name FROM mission_presets ORDER BY id').fetchall()
    for row in rows:
        base = _mission_name_key(row['name'])
        key = base
        if key in used:
            key = f'{base}#{int(row["id"])}'
            counter = 1
            while key in used:
                key = f'{base}#{int(row["id"])}-{counter}'
                counter += 1
        used.add(key)
        conn.execute('UPDATE mission_presets SET name_key=? WHERE id=?',
                     (key, row['id']))
    conn.execute(
        'CREATE UNIQUE INDEX IF NOT EXISTS mission_presets_name_key_idx '
        'ON mission_presets(name_key)')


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
              driver_uid TEXT NOT NULL DEFAULT '',
              UNIQUE(race_id, pid)
            );
            CREATE INDEX IF NOT EXISTS race_results_race_idx ON race_results(race_id);
            CREATE INDEX IF NOT EXISTS race_results_pid_idx ON race_results(pid);
            CREATE TABLE IF NOT EXISTS race_participants (
              race_id TEXT NOT NULL, pid INTEGER NOT NULL, name TEXT,
              driver_uid TEXT NOT NULL DEFAULT '',
              PRIMARY KEY (race_id, pid)
            );
            CREATE INDEX IF NOT EXISTS race_participants_race_idx ON race_participants(race_id);
            CREATE TABLE IF NOT EXISTS mission_results (
              id INTEGER PRIMARY KEY AUTOINCREMENT, pid INTEGER NOT NULL, name TEXT,
              format TEXT, tariff TEXT, score INTEGER DEFAULT 0, stars INTEGER DEFAULT 0,
              distance REAL DEFAULT 0, time REAL, reason TEXT, ts INTEGER,
              season_id INTEGER, penalties TEXT DEFAULT '',
              driver_uid TEXT NOT NULL DEFAULT ''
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
              season_id INTEGER,
              driver_key TEXT NOT NULL,
              driver_uid TEXT NOT NULL DEFAULT '',
              pid INTEGER,
              name TEXT NOT NULL DEFAULT '',
              points INTEGER DEFAULT 0,
              legacy_carry INTEGER NOT NULL DEFAULT 0,
              PRIMARY KEY (season_id, driver_key)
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
            CREATE TABLE IF NOT EXISTS mission_presets (
              id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL,
              name_key TEXT NOT NULL DEFAULT '', config TEXT NOT NULL,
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
        race_cols = {row['name'] for row in conn.execute('PRAGMA table_info(race_results)')}
        if 'driver_uid' not in race_cols:
            conn.execute(
                "ALTER TABLE race_results ADD COLUMN driver_uid TEXT NOT NULL DEFAULT ''")
        mission_cols = {row['name'] for row in conn.execute('PRAGMA table_info(mission_results)')}
        if 'penalties' not in mission_cols:
            conn.execute("ALTER TABLE mission_results ADD COLUMN penalties TEXT DEFAULT ''")
        if 'driver_uid' not in mission_cols:
            conn.execute(
                "ALTER TABLE mission_results ADD COLUMN driver_uid TEXT NOT NULL DEFAULT ''")
        conn.execute('CREATE INDEX IF NOT EXISTS race_results_driver_uid_idx '
                     'ON race_results(driver_uid)')
        conn.execute('CREATE INDEX IF NOT EXISTS mission_results_driver_uid_idx '
                     'ON mission_results(driver_uid)')
        participant_cols = {row['name'] for row in conn.execute(
            'PRAGMA table_info(race_participants)')}
        if 'driver_uid' not in participant_cols:
            conn.execute(
                "ALTER TABLE race_participants ADD COLUMN driver_uid TEXT NOT NULL DEFAULT ''")
        conn.execute('CREATE INDEX IF NOT EXISTS race_participants_driver_uid_idx '
                     'ON race_participants(driver_uid)')
        _migrate_mission_presets(conn)
        season_point_cols = {row['name'] for row in conn.execute(
            'PRAGMA table_info(season_points)')}
        if 'driver_key' not in season_point_cols:
            _migrate_season_points(conn, season_point_cols)
        current_season_cols = {row['name'] for row in conn.execute(
            'PRAGMA table_info(season_points)')}
        if 'driver_key' in current_season_cols:
            _normalize_season_points_keys(conn)
        if 'driver_uid' in current_season_cols:
            conn.execute('CREATE INDEX IF NOT EXISTS season_points_driver_uid_idx '
                         'ON season_points(driver_uid)')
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
