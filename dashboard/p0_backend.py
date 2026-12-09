"""P0 persistence and operational API for the Kunetska dashboard.

This module deliberately uses only the Python standard library plus Flask,
which is already the dashboard's web framework.
"""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import tarfile
import tempfile
import threading
import time
import zipfile

from flask import jsonify, request, session


ROLES = ('admin', 'operator', 'viewer')
_DB_LOCK = threading.RLock()
_MANIFEST_LOCK = threading.Lock()
_MANIFEST_CACHE = {'built_at': None, 'items': [], 'total_bytes': 0}
_SCHEDULER_STARTED = False
_SCHEDULER_LOCK = threading.Lock()
_RBAC_DB_PATH = None
_BACKUP_RE = re.compile(r'^kunetska-(\d{8}T\d{6}Z)-([a-f0-9]{8})\.tar\.gz$')


def _connect(db_path):
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=15, factory=_ClosingConnection)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA journal_mode=WAL')
    conn.execute('PRAGMA foreign_keys=ON')
    conn.execute('PRAGMA busy_timeout=15000')
    return conn


class _ClosingConnection(sqlite3.Connection):
    """Make ``with connection`` release the file handle as well as commit."""
    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


def _init_db(db_path):
    with _DB_LOCK, _connect(db_path) as conn:
        conn.executescript('''
            CREATE TABLE IF NOT EXISTS races (
              id TEXT PRIMARY KEY, mode TEXT, format TEXT, car TEXT, track TEXT,
              started_at INTEGER, ended_at INTEGER, reason TEXT, season_id INTEGER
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
              season_id INTEGER, pid INTEGER, points INTEGER DEFAULT 0,
              PRIMARY KEY (season_id, pid)
            );
            CREATE TABLE IF NOT EXISTS audit (
              id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, user TEXT,
              action TEXT, detail TEXT
            );
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE IF NOT EXISTS schedules (
              id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
              action TEXT NOT NULL, interval_seconds INTEGER NOT NULL,
              next_run INTEGER NOT NULL, enabled INTEGER DEFAULT 1
            );
        ''')
        # Older development databases may have been created before optional
        # race season assignment was introduced.
        cols = {row['name'] for row in conn.execute('PRAGMA table_info(races)')}
        if 'season_id' not in cols:
            conn.execute('ALTER TABLE races ADD COLUMN season_id INTEGER')


def _setting(conn, key, default=None):
    row = conn.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
    return row['value'] if row else default


def _set_setting(conn, key, value):
    conn.execute('INSERT INTO settings(key,value) VALUES(?,?) '
                 'ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                 (key, str(value)))


def _ensure_bootstrap_roles(db_path, allowed_users):
    owner = 'ladmin' if 'ladmin' in allowed_users else (allowed_users[0] if allowed_users else 'ladmin')
    with _DB_LOCK, _connect(db_path) as conn:
        if _setting(conn, 'rbac_bootstrapped') == '1':
            return
        if _setting(conn, 'role:' + owner) is None:
            _set_setting(conn, 'role:' + owner, 'admin')
        _set_setting(conn, 'rbac_owner', owner)
        _set_setting(conn, 'rbac_bootstrapped', '1')


def _role(conn, username):
    value = _setting(conn, 'role:' + username, 'viewer')
    return value if value in ROLES else 'viewer'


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
    conn.execute('INSERT INTO audit(ts,user,action,detail) VALUES(?,?,?,?)',
                 (int(time.time()), username, action,
                  json.dumps(detail, ensure_ascii=False, separators=(',', ':'))
                  if not isinstance(detail, str) else detail))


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


def _refresh_player_stats(conn, pid):
    row = conn.execute('''
        SELECT COUNT(*) AS races,
               SUM(CASE WHEN place=1 AND dnf=0 AND disq=0 THEN 1 ELSE 0 END) AS wins,
               SUM(CASE WHEN place BETWEEN 1 AND 3 AND dnf=0 AND disq=0 THEN 1 ELSE 0 END) AS podiums,
               MIN(CASE WHEN dnf=0 AND disq=0 AND finish_time>0 THEN finish_time END) AS best_time,
               MIN(r.started_at) AS first_seen, MAX(COALESCE(r.ended_at,r.started_at)) AS last_seen,
               MAX(rr.name) AS name
          FROM race_results rr JOIN races r ON r.id=rr.race_id WHERE rr.pid=?
    ''', (pid,)).fetchone()
    join_leave = conn.execute('SELECT MIN(ts),MAX(ts),MAX(name) FROM player_presence WHERE pid=?', (pid,)).fetchone() if _has_presence(conn) else None
    first_seen = row['first_seen']
    last_seen = row['last_seen']
    name = row['name']
    if join_leave:
        first_seen = min([v for v in (first_seen, join_leave[0]) if v is not None], default=None)
        last_seen = max([v for v in (last_seen, join_leave[1]) if v is not None], default=None)
        name = name or join_leave[2]
    conn.execute('''INSERT INTO players(pid,name,first_seen,last_seen,races,wins,podiums,best_time)
        VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(pid) DO UPDATE SET
        name=COALESCE(excluded.name,players.name), first_seen=excluded.first_seen,
        last_seen=excluded.last_seen,races=excluded.races,wins=excluded.wins,
        podiums=excluded.podiums,best_time=excluded.best_time''',
        (pid, name, first_seen, last_seen, row['races'] or 0, row['wins'] or 0,
         row['podiums'] or 0, row['best_time']))


def _has_presence(conn):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='player_presence'").fetchone() is not None


def _upsert_result(conn, race_id, item):
    if not isinstance(item, dict):
        return None
    pid = _pid(item.get('pid'))
    if pid is None:
        return None
    place = _number(item.get('place'), None, True)
    finish_time = _number(item.get('time'), None)
    penalty = _number(item.get('penalty_sec'), 0) or 0
    score = _number(item.get('score'), 0, True) or 0
    disq = 1 if item.get('disq') is True else 0
    dnf = 1 if item.get('dnf') is True else 0
    conn.execute('''INSERT INTO race_results(race_id,pid,name,place,finish_time,penalty_sec,score,disq,dnf)
        VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(race_id,pid) DO UPDATE SET
        name=excluded.name,place=excluded.place,finish_time=excluded.finish_time,
        penalty_sec=excluded.penalty_sec,score=excluded.score,disq=excluded.disq,dnf=excluded.dnf''',
        (race_id, pid, _name(item.get('name'), str(pid)), place, finish_time, penalty, score, disq, dnf))
    return pid


def _rebuild_season_points(conn, season_id):
    conn.execute('DELETE FROM season_points WHERE season_id=?', (season_id,))
    conn.execute('''INSERT INTO season_points(season_id,pid,points)
        SELECT ?,rr.pid,COALESCE(SUM(rr.score),0)
        FROM race_results rr JOIN races r ON r.id=rr.race_id
        WHERE r.season_id=? AND rr.pid IS NOT NULL GROUP BY rr.pid''', (season_id, season_id))


def _process_event(conn, event):
    ts = _number(event.get('ts'), int(time.time()), True)
    kind = event.get('type')
    data = event.get('data')
    if not isinstance(data, dict):
        return
    if kind == 'race_start':
        race_id = _name(data.get('race_id'))
        if not race_id:
            return
        active = conn.execute('SELECT id FROM seasons WHERE active=1').fetchone()
        conn.execute('''INSERT INTO races(id,mode,format,car,track,started_at,season_id)
            VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
            mode=excluded.mode,format=excluded.format,car=excluded.car,track=excluded.track,
            started_at=COALESCE(races.started_at,excluded.started_at),
            season_id=COALESCE(races.season_id,excluded.season_id)''',
            (race_id, _name(data.get('mode')), _name(data.get('format')),
             _name(data.get('car')), _name(data.get('track')), ts,
             active['id'] if active else None))
        participants = data.get('participants')
        if isinstance(participants, list):
            for participant in participants:
                if isinstance(participant, dict):
                    pid = _pid(participant.get('pid'))
                    if pid is not None:
                        _touch_player(conn, pid, participant.get('name'), ts)
                        conn.execute('''INSERT INTO race_participants(race_id,pid,name) VALUES(?,?,?)
                            ON CONFLICT(race_id,pid) DO UPDATE SET name=excluded.name''',
                            (race_id, pid, _name(participant.get('name'), str(pid))))
    elif kind == 'race_finish':
        race_id = _name(data.get('race_id'))
        if not race_id:
            return
        conn.execute('INSERT OR IGNORE INTO races(id,started_at) VALUES(?,?)', (race_id, ts))
        pid = _upsert_result(conn, race_id, data)
        if pid is not None:
            _touch_player(conn, pid, data.get('name'), ts)
            _refresh_player_stats(conn, pid)
    elif kind == 'race_end':
        race_id = _name(data.get('race_id'))
        if not race_id:
            return
        conn.execute('INSERT OR IGNORE INTO races(id,started_at) VALUES(?,?)', (race_id, ts))
        conn.execute('UPDATE races SET ended_at=?,reason=? WHERE id=?',
                     (ts, _name(data.get('reason')), race_id))
        results = data.get('results')
        touched = set()
        if isinstance(results, list):
            for item in results:
                pid = _upsert_result(conn, race_id, item)
                if pid is not None:
                    touched.add(pid)
                    _touch_player(conn, pid, item.get('name'), ts)
        for row in conn.execute('SELECT pid FROM race_results WHERE race_id=?', (race_id,)):
            if row['pid'] is not None:
                touched.add(row['pid'])
        race = conn.execute('SELECT season_id FROM races WHERE id=?', (race_id,)).fetchone()
        if race and race['season_id'] is not None:
            _rebuild_season_points(conn, race['season_id'])
        for pid in touched:
            _refresh_player_stats(conn, pid)
    elif kind == 'incident':
        conn.execute('''INSERT INTO incidents(race_id,ts,pid,name,kind,detail,other_pid,other_name)
            VALUES(?,?,?,?,?,?,?,?)''',
            (_name(data.get('race_id')) or None, ts, _pid(data.get('pid')),
             _name(data.get('name')), _name(data.get('kind')), _name(data.get('detail')),
             _pid(data.get('other_pid')), _name(data.get('other_name'))))
        pid = _pid(data.get('pid'))
        if pid is not None:
            _touch_player(conn, pid, data.get('name'), ts)
    elif kind in ('player_join', 'player_leave'):
        pid = _pid(data.get('pid'))
        if pid is not None:
            _touch_player(conn, pid, data.get('name'), ts)


def _touch_player(conn, pid, name, ts):
    conn.execute('''CREATE TABLE IF NOT EXISTS player_presence(
        pid INTEGER NOT NULL, ts INTEGER NOT NULL, name TEXT)''')
    conn.execute('INSERT INTO player_presence(pid,ts,name) VALUES(?,?,?)',
                 (pid, ts, _name(name, str(pid))))
    row = conn.execute('SELECT MIN(ts),MAX(ts),MAX(name) FROM player_presence WHERE pid=?', (pid,)).fetchone()
    conn.execute('''INSERT INTO players(pid,name,first_seen,last_seen) VALUES(?,?,?,?)
        ON CONFLICT(pid) DO UPDATE SET name=excluded.name,first_seen=MIN(players.first_seen,excluded.first_seen),
        last_seen=MAX(players.last_seen,excluded.last_seen)''',
        (pid, _name(name, str(pid)), row[0], row[1]))


def _ingest(db_path, events_path):
    """Consume only complete lines, retaining an unfinished line's byte offset."""
    if not os.path.isfile(events_path):
        return {'read': 0, 'offset': None}
    with _DB_LOCK, _connect(db_path) as conn:
        offset = _number(_setting(conn, 'events_offset', '0'), 0, True) or 0
        try:
            size = os.path.getsize(events_path)
            stat = os.stat(events_path)
            identity = '%s:%s' % (stat.st_dev, stat.st_ino)
            old_identity = _setting(conn, 'events_file_identity')
            if size < offset or (old_identity and old_identity != identity):
                offset = 0
        except OSError:
            return {'read': 0, 'offset': offset}
        processed = 0
        try:
            with open(events_path, 'rb') as source:
                source.seek(offset)
                while True:
                    line_start = source.tell()
                    raw = source.readline()
                    if not raw:
                        break
                    if not raw.endswith(b'\n'):
                        source.seek(line_start)
                        break
                    offset = source.tell()
                    try:
                        event = json.loads(raw.decode('utf-8'))
                        if isinstance(event, dict) and isinstance(event.get('type'), str):
                            _process_event(conn, event)
                            processed += 1
                    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, TypeError):
                        # Completed malformed records are skipped once, never retried.
                        continue
            _set_setting(conn, 'events_offset', offset)
            _set_setting(conn, 'events_file_identity', identity)
        except OSError:
            return {'read': processed, 'offset': offset}
        return {'read': processed, 'offset': offset}


def _version_from_zip(path):
    try:
        with zipfile.ZipFile(path, 'r') as archive:
            candidates = [item for item in archive.infolist()
                          if not item.is_dir() and os.path.basename(item.filename).lower()
                          in ('mod_info.json', 'manifest.json', 'mod.json', 'info.json')]
            candidates.sort(key=lambda item: (os.path.basename(item.filename).lower() != 'mod_info.json', item.filename))
            for info in candidates[:20]:
                if info.file_size > 1024 * 1024:
                    continue
                try:
                    meta = json.loads(archive.read(info).decode('utf-8'))
                except (UnicodeDecodeError, json.JSONDecodeError, OSError):
                    continue
                if isinstance(meta, dict) and isinstance(meta.get('version'), (str, int, float)):
                    return str(meta['version'])
    except (OSError, zipfile.BadZipFile):
        pass
    return None


def _scan_manifest(beammp_dir):
    items = []
    for dirname, status in (('Client', 'active'), ('Client_Disabled', 'disabled')):
        directory = os.path.join(beammp_dir, 'Resources', dirname)
        try:
            names = sorted(os.listdir(directory))
        except OSError:
            continue
        for name in names:
            if not name.lower().endswith('.zip'):
                continue
            path = os.path.join(directory, name)
            if not os.path.isfile(path):
                continue
            try:
                stat = os.stat(path)
                digest = hashlib.sha256()
                with open(path, 'rb') as source:
                    for chunk in iter(lambda: source.read(262144), b''):
                        digest.update(chunk)
                items.append({'name': name, 'path': os.path.relpath(path, beammp_dir).replace('\\', '/'),
                              'size': stat.st_size, 'mtime': stat.st_mtime,
                              'sha256': digest.hexdigest(), 'status': status,
                              'version': _version_from_zip(path)})
            except OSError:
                continue
    return items, sum(item['size'] for item in items)


def _safe_archive_name(name):
    if not name or '\\' in name or name.startswith('/') or re.match(r'^[A-Za-z]:', name):
        return False
    parts = name.rstrip('/').split('/')
    return all(part not in ('', '.', '..') for part in parts)


def _backup_create(beammp_dir, backups_dir, full=False, retention=10):
    config = os.path.join(beammp_dir, 'ServerConfig.toml')
    server_dir = os.path.join(beammp_dir, 'Resources', 'Server')
    settings = os.path.join(server_dir, 'KunetskaEvents', 'settings.txt')
    if not os.path.isfile(config) or not os.path.isdir(server_dir) or not os.path.isfile(settings):
        raise ValueError('Required backup content missing: ServerConfig.toml, Resources/Server, or KunetskaEvents/settings.txt')
    os.makedirs(backups_dir, exist_ok=True)
    stamp = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())
    name = 'kunetska-%s-%s.tar.gz' % (stamp, os.urandom(4).hex())
    target = os.path.join(backups_dir, name)
    temporary = target + '.tmp'
    try:
        with tarfile.open(temporary, 'w:gz') as archive:
            archive.add(config, arcname='ServerConfig.toml', recursive=False)
            archive.add(server_dir, arcname='Resources/Server', recursive=True)
            if full:
                for dirname in ('Client', 'Client_Disabled'):
                    directory = os.path.join(beammp_dir, 'Resources', dirname)
                    if not os.path.isdir(directory):
                        continue
                    for entry in sorted(os.listdir(directory)):
                        path = os.path.join(directory, entry)
                        if entry.lower().endswith('.zip') and os.path.isfile(path):
                            archive.add(path, arcname='Resources/%s/%s' % (dirname, entry), recursive=False)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)
    _prune_backups(backups_dir, retention)
    stat = os.stat(target)
    return {'name': name, 'size': stat.st_size, 'mtime': stat.st_mtime, 'full': bool(full)}


def _list_backups(backups_dir):
    entries = []
    try:
        names = os.listdir(backups_dir)
    except OSError:
        return entries
    for name in names:
        if not _BACKUP_RE.fullmatch(name):
            continue
        path = os.path.join(backups_dir, name)
        if os.path.isfile(path):
            stat = os.stat(path)
            entries.append({'name': name, 'size': stat.st_size, 'mtime': stat.st_mtime})
    return sorted(entries, key=lambda item: item['mtime'], reverse=True)


def _prune_backups(backups_dir, retention):
    for entry in _list_backups(backups_dir)[max(1, retention):]:
        try:
            os.remove(os.path.join(backups_dir, entry['name']))
        except OSError:
            pass


def _backup_restore(archive_path, beammp_dir, backups_dir):
    required = {'ServerConfig.toml', 'Resources/Server',
                'Resources/Server/KunetskaEvents/settings.txt'}
    temp_root = tempfile.mkdtemp(prefix='restore-', dir=backups_dir)
    try:
        with tarfile.open(archive_path, 'r:gz') as archive:
            members = archive.getmembers()
            if len(members) > 100000:
                raise ValueError('Archive contains too many entries')
            seen = set()
            for member in members:
                if not _safe_archive_name(member.name):
                    raise ValueError('Archive contains an unsafe path')
                if member.issym() or member.islnk() or not (member.isfile() or member.isdir()):
                    raise ValueError('Archive contains unsupported links or file types')
                seen.add(member.name.rstrip('/'))
            if not required.issubset(seen):
                raise ValueError('Archive is missing required backup paths')
            total = sum(member.size for member in members if member.isfile())
            if total > 4 * 1024 * 1024 * 1024:
                raise ValueError('Archive expands beyond the 4 GiB safety limit')
            for member in members:
                destination = os.path.abspath(os.path.join(temp_root, member.name))
                if os.path.commonpath((os.path.abspath(temp_root), destination)) != os.path.abspath(temp_root):
                    raise ValueError('Archive contains an unsafe path')
            archive.extractall(temp_root, members=members)
        config_src = os.path.join(temp_root, 'ServerConfig.toml')
        server_src = os.path.join(temp_root, 'Resources', 'Server')
        settings_src = os.path.join(server_src, 'KunetskaEvents', 'settings.txt')
        if not os.path.isfile(config_src) or not os.path.isdir(server_src) or not os.path.isfile(settings_src):
            raise ValueError('Archive content failed validation')
        os.makedirs(beammp_dir, exist_ok=True)
        shutil.copy2(config_src, os.path.join(beammp_dir, 'ServerConfig.toml'))
        shutil.copytree(server_src, os.path.join(beammp_dir, 'Resources', 'Server'), dirs_exist_ok=True)
        for rel in ('Client', 'Client_Disabled'):
            client_src = os.path.join(temp_root, 'Resources', rel)
            if os.path.isdir(client_src):
                shutil.copytree(client_src, os.path.join(beammp_dir, 'Resources', rel), dirs_exist_ok=True)
        return 'Restore completed. Restart the BeamMP server manually to apply changes.'
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)


def register_p0_routes(app, beammp_dir, events_settings_path, run_service, allowed_users):
    global _RBAC_DB_PATH
    dashboard_dir = os.path.dirname(os.path.abspath(__file__))
    db_path = os.environ.get('KUNETSKA_DB_PATH', os.path.join(dashboard_dir, 'data', 'kunetska.db'))
    _RBAC_DB_PATH = db_path
    events_path = os.environ.get('KUNETSKA_EVENTS_NDJSON', '/tmp/kunetska_events.ndjson')
    backups_dir = os.environ.get('KUNETSKA_BACKUPS_DIR', os.path.join(dashboard_dir, 'backups'))
    _init_db(db_path)
    _ensure_bootstrap_roles(db_path, list(allowed_users))

    def ingest():
        return _ingest(db_path, events_path)

    def guard(admin=False, mutate=False):
        username = session.get('user')
        if not username:
            return _response_error('Unauthorized', 401)
        with _connect(db_path) as conn:
            role = _role(conn, username)
        if admin and role != 'admin':
            return _response_error('Admin role required', 403)
        if mutate and role not in ('admin', 'operator'):
            return _response_error('Operator or admin role required', 403)
        return None

    def audited(action, detail):
        with _DB_LOCK, _connect(db_path) as conn:
            _audit(conn, session.get('user', ''), action, detail)

    def p0_endpoint(fn=None, *, admin=False, mutate=False, do_ingest=True):
        if fn is None:
            return lambda endpoint: p0_endpoint(endpoint, admin=admin, mutate=mutate,
                                                do_ingest=do_ingest)
        def wrapped(*args, **kwargs):
            denied = guard(admin=admin, mutate=mutate)
            if denied:
                return denied
            if do_ingest:
                ingest()
            try:
                return fn(*args, **kwargs)
            except ValueError as exc:
                return _response_error(exc, 400)
            except FileNotFoundError:
                return _response_error('Not found', 404)
            except Exception:
                app.logger.exception('P0 endpoint failed: %s', request.path)
                return _response_error('Internal server error', 500)
        wrapped.__name__ = fn.__name__
        return wrapped

    @app.get('/api/p0/history')
    @p0_endpoint
    def p0_history():
        limit = _int_arg('limit', 50, 1, 200)
        with _connect(db_path) as conn:
            races = [dict(row) for row in conn.execute(
                'SELECT * FROM races ORDER BY COALESCE(ended_at,started_at) DESC LIMIT ?', (limit,))]
            for race in races:
                race['participants'] = [dict(row) for row in conn.execute(
                    'SELECT pid,name FROM race_participants WHERE race_id=? ORDER BY name,pid',
                    (race['id'],))]
                race['participant_count'] = len(race['participants'])
                race['results'] = [dict(row) for row in conn.execute(
                    'SELECT pid,name,place,finish_time,penalty_sec,score,disq,dnf FROM race_results WHERE race_id=? ORDER BY place IS NULL,place',
                    (race['id'],))]
        return jsonify({'success': True, 'races': races})

    @app.get('/api/p0/players')
    @p0_endpoint
    def p0_players():
        limit = _int_arg('limit', 100, 1, 500)
        with _connect(db_path) as conn:
            players = [dict(row) for row in conn.execute(
                'SELECT * FROM players ORDER BY wins DESC,podiums DESC,races DESC,name LIMIT ?', (limit,))]
        return jsonify({'success': True, 'players': players})

    @app.get('/api/p0/players/<int:pid>')
    @p0_endpoint
    def p0_player(pid):
        with _connect(db_path) as conn:
            player = conn.execute('SELECT * FROM players WHERE pid=?', (pid,)).fetchone()
            if not player:
                return _response_error('Player not found', 404)
            results = [dict(row) for row in conn.execute('''SELECT rr.*,r.mode,r.format,r.track,r.started_at,r.ended_at
                FROM race_results rr JOIN races r ON r.id=rr.race_id WHERE rr.pid=?
                ORDER BY COALESCE(r.ended_at,r.started_at) DESC LIMIT 50''', (pid,))]
            incidents = [dict(row) for row in conn.execute(
                'SELECT * FROM incidents WHERE pid=? OR other_pid=? ORDER BY ts DESC LIMIT 100', (pid, pid))]
        return jsonify({'success': True, 'player': dict(player), 'results': results, 'incidents': incidents})

    @app.get('/api/p0/leaderboard')
    @p0_endpoint
    def p0_leaderboard():
        season_id = request.args.get('season_id', type=int)
        with _connect(db_path) as conn:
            if season_id is None:
                active = conn.execute('SELECT id FROM seasons WHERE active=1').fetchone()
                season_id = active['id'] if active else None
            if season_id is None:
                rows = conn.execute('SELECT pid,name,score AS points FROM players JOIN (SELECT pid,SUM(score) score FROM race_results GROUP BY pid) USING(pid) ORDER BY points DESC LIMIT 500')
            else:
                rows = conn.execute('''SELECT sp.pid,p.name,sp.points FROM season_points sp
                    LEFT JOIN players p ON p.pid=sp.pid WHERE sp.season_id=? ORDER BY sp.points DESC,p.name LIMIT 500''', (season_id,))
            leaderboard = [dict(row) for row in rows]
        return jsonify({'success': True, 'season_id': season_id, 'leaderboard': leaderboard})

    @app.get('/api/p0/seasons')
    @p0_endpoint
    def p0_seasons():
        with _connect(db_path) as conn:
            seasons = [dict(row) for row in conn.execute('SELECT * FROM seasons ORDER BY starts_at DESC,id DESC')]
        return jsonify({'success': True, 'seasons': seasons})

    @app.post('/api/p0/seasons')
    @p0_endpoint(mutate=True)
    def p0_season_create():
        data = _json_body()
        name = _name(data.get('name'))
        if not name or len(name) > 100:
            raise ValueError('Season name is required (maximum 100 characters)')
        starts = _number(data.get('starts_at'), int(time.time()), True)
        ends = _number(data.get('ends_at'), None, True)
        if ends is not None and ends < starts:
            raise ValueError('ends_at must not be before starts_at')
        with _DB_LOCK, _connect(db_path) as conn:
            cur = conn.execute('INSERT INTO seasons(name,starts_at,ends_at) VALUES(?,?,?)', (name, starts, ends))
            season_id = cur.lastrowid
            _audit(conn, session['user'], 'season.create', {'id': season_id, 'name': name})
        return jsonify({'success': True, 'id': season_id}), 201

    @app.post('/api/p0/seasons/<int:season_id>/activate')
    @p0_endpoint(mutate=True)
    def p0_season_activate(season_id):
        with _DB_LOCK, _connect(db_path) as conn:
            if not conn.execute('SELECT 1 FROM seasons WHERE id=?', (season_id,)).fetchone():
                return _response_error('Season not found', 404)
            conn.execute('UPDATE seasons SET active=0')
            conn.execute('UPDATE seasons SET active=1 WHERE id=?', (season_id,))
            _audit(conn, session['user'], 'season.activate', {'id': season_id})
        return jsonify({'success': True, 'season_id': season_id})

    @app.get('/api/p0/incidents')
    @p0_endpoint
    def p0_incidents():
        limit = _int_arg('limit', 100, 1, 500)
        race_id = request.args.get('race_id')
        with _connect(db_path) as conn:
            if race_id:
                rows = conn.execute('SELECT * FROM incidents WHERE race_id=? ORDER BY ts DESC LIMIT ?', (race_id, limit))
            else:
                rows = conn.execute('SELECT * FROM incidents ORDER BY ts DESC LIMIT ?', (limit,))
            incidents = [dict(row) for row in rows]
        return jsonify({'success': True, 'incidents': incidents})

    @app.get('/api/p0/mods')
    @p0_endpoint
    def p0_mods():
        with _MANIFEST_LOCK:
            if _MANIFEST_CACHE['built_at'] is None:
                items, total = _scan_manifest(beammp_dir)
                _MANIFEST_CACHE.update(built_at=int(time.time()), items=items, total_bytes=total)
            snapshot = dict(_MANIFEST_CACHE)
        return jsonify({'success': True, 'mods': snapshot['items'], 'total_bytes': snapshot['total_bytes'],
                        'warning': snapshot['total_bytes'] > 500 * 1024 * 1024,
                        'built_at': snapshot['built_at']})

    @app.post('/api/p0/mods/refresh')
    @p0_endpoint(mutate=True)
    def p0_mods_refresh():
        items, total = _scan_manifest(beammp_dir)
        with _MANIFEST_LOCK:
            _MANIFEST_CACHE.update(built_at=int(time.time()), items=items, total_bytes=total)
        audited('mods.refresh', {'count': len(items), 'total_bytes': total})
        return jsonify({'success': True, 'mods': items, 'total_bytes': total,
                        'warning': total > 500 * 1024 * 1024})

    @app.get('/api/p0/backups')
    @p0_endpoint
    def p0_backups():
        return jsonify({'success': True, 'backups': _list_backups(backups_dir)})

    @app.post('/api/p0/backups/run')
    @p0_endpoint(mutate=True)
    def p0_backup_run():
        data = _json_body()
        result = _backup_create(beammp_dir, backups_dir, full=data.get('full') is True)
        audited('backup.create', result)
        return jsonify({'success': True, 'backup': result}), 201

    @app.delete('/api/p0/backups/<name>')
    @p0_endpoint(mutate=True)
    def p0_backup_delete(name):
        if not _BACKUP_RE.fullmatch(name):
            raise ValueError('Invalid backup name')
        target = os.path.join(backups_dir, name)
        if not os.path.isfile(target):
            return _response_error('Backup not found', 404)
        os.remove(target)
        audited('backup.delete', {'name': name})
        return jsonify({'success': True, 'name': name})

    @app.post('/api/p0/backups/restore')
    @p0_endpoint(admin=True, mutate=True)
    def p0_backup_restore():
        data = _json_body()
        name = data.get('name')
        if not isinstance(name, str) or not _BACKUP_RE.fullmatch(name):
            raise ValueError('Valid backup name is required')
        archive_path = os.path.join(backups_dir, name)
        if not os.path.isfile(archive_path):
            return _response_error('Backup not found', 404)
        message = _backup_restore(archive_path, beammp_dir, backups_dir)
        audited('backup.restore', {'name': name})
        return jsonify({'success': True, 'message': message, 'restarted': False})

    @app.get('/api/p0/schedules')
    @p0_endpoint
    def p0_schedules():
        with _connect(db_path) as conn:
            schedules = [dict(row) for row in conn.execute('SELECT * FROM schedules ORDER BY id')]
        return jsonify({'success': True, 'schedules': schedules})

    @app.post('/api/p0/schedules')
    @p0_endpoint(mutate=True)
    def p0_schedule_create():
        data = _json_body()
        name, action = _name(data.get('name')), data.get('action')
        if not name or action not in ('restart', 'backup'):
            raise ValueError('Name and action (restart or backup) are required')
        interval = _number(data.get('interval_seconds'), None, True)
        if interval is None or interval < 60 or interval > 31536000:
            raise ValueError('interval_seconds must be between 60 and 31536000')
        next_run = _number(data.get('next_run'), int(time.time()) + interval, True)
        with _DB_LOCK, _connect(db_path) as conn:
            cur = conn.execute('INSERT INTO schedules(name,action,interval_seconds,next_run) VALUES(?,?,?,?)',
                               (name, action, interval, next_run))
            schedule_id = cur.lastrowid
            _audit(conn, session['user'], 'schedule.create', {'id': schedule_id, 'action': action})
        return jsonify({'success': True, 'id': schedule_id}), 201

    @app.delete('/api/p0/schedules/<int:schedule_id>')
    @p0_endpoint(mutate=True)
    def p0_schedule_delete(schedule_id):
        with _DB_LOCK, _connect(db_path) as conn:
            cur = conn.execute('DELETE FROM schedules WHERE id=?', (schedule_id,))
            if not cur.rowcount:
                return _response_error('Schedule not found', 404)
            _audit(conn, session['user'], 'schedule.delete', {'id': schedule_id})
        return jsonify({'success': True, 'id': schedule_id})

    @app.get('/api/p0/rbac')
    @p0_endpoint
    def p0_rbac():
        with _connect(db_path) as conn:
            owner = _setting(conn, 'rbac_owner', 'ladmin')
            roles = {key[5:]: value for key, value in
                     ((row['key'], row['value']) for row in conn.execute("SELECT key,value FROM settings WHERE key LIKE 'role:%'"))}
            current_role = _role(conn, session['user'])
        return jsonify({'success': True, 'owner': owner, 'roles': roles,
                        'me': current_role, 'role': current_role})

    @app.post('/api/p0/rbac')
    @p0_endpoint(admin=True, mutate=True)
    def p0_rbac_set():
        data = _json_body()
        username, role = data.get('user'), data.get('role')
        if not isinstance(username, str) or not username.strip() or len(username) > 128 or role not in ROLES:
            raise ValueError('A valid user and role (admin, operator, viewer) are required')
        username = username.strip()
        with _DB_LOCK, _connect(db_path) as conn:
            owner = _setting(conn, 'rbac_owner', 'ladmin')
            if username == owner and role != 'admin':
                return _response_error('The bootstrap owner must remain admin', 400)
            if role != 'admin' and _role(conn, username) == 'admin':
                count = conn.execute("SELECT COUNT(*) FROM settings WHERE key LIKE 'role:%' AND value='admin'").fetchone()[0]
                if count <= 1:
                    return _response_error('At least one admin must remain', 400)
            _set_setting(conn, 'role:' + username, role)
            _audit(conn, session['user'], 'rbac.set', {'user': username, 'role': role})
        return jsonify({'success': True, 'user': username, 'role': role})

    @app.get('/api/p0/audit')
    @p0_endpoint
    def p0_audit():
        limit = _int_arg('limit', 100, 1, 500)
        with _connect(db_path) as conn:
            entries = [dict(row) for row in conn.execute('SELECT * FROM audit ORDER BY id DESC LIMIT ?', (limit,))]
        return jsonify({'success': True, 'audit': entries})

    def scheduler_loop():
        while True:
            try:
                now = int(time.time())
                with _DB_LOCK, _connect(db_path) as conn:
                    due = [dict(row) for row in conn.execute(
                        'SELECT * FROM schedules WHERE enabled=1 AND next_run<=?', (now,))]
                    for job in due:
                        conn.execute('UPDATE schedules SET next_run=? WHERE id=?',
                                     (now + job['interval_seconds'], job['id']))
                for job in due:
                    try:
                        if job['action'] == 'backup':
                            result = _backup_create(beammp_dir, backups_dir, False)
                        elif job['action'] == 'restart':
                            run_service('restart', check=True)
                            result = {'action': 'restart'}
                        else:
                            continue
                        with _DB_LOCK, _connect(db_path) as conn:
                            _audit(conn, 'scheduler', 'schedule.execute',
                                   {'id': job['id'], 'action': job['action'], 'result': result})
                    except Exception as exc:
                        app.logger.exception('Scheduled P0 action failed: %s', job['id'])
                        with _DB_LOCK, _connect(db_path) as conn:
                            _audit(conn, 'scheduler', 'schedule.error',
                                   {'id': job['id'], 'action': job['action'], 'error': str(exc)[:300]})
            except Exception:
                app.logger.exception('P0 scheduler loop failed')
            time.sleep(30)

    global _SCHEDULER_STARTED
    with _SCHEDULER_LOCK:
        if not _SCHEDULER_STARTED:
            threading.Thread(target=scheduler_loop, name='kunetska-p0-scheduler', daemon=True).start()
            _SCHEDULER_STARTED = True
