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
import statistics
import tarfile
import tempfile
import threading
import time
import zipfile
from datetime import datetime

from flask import jsonify, request, session
from werkzeug.security import generate_password_hash, check_password_hash

try:
    from . import track_library
except ImportError:
    import track_library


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


SUSPICION_SHORT_FINISH_SECONDS = 5
SUSPICION_HISTORY_LIMIT = 20
SUSPICION_MIN_SAMPLES = 5
SUSPICION_MEDIAN_RATIO = 0.5
SUSPICION_MIN_PARTICIPANTS = 2
SUSPICION_CUTS = 2
SUSPICION_RESETS = 10
_DB_LOCK = threading.RLock()
_MANIFEST_LOCK = threading.Lock()
_MANIFEST_CACHE = {'built_at': None, 'items': [], 'total_bytes': 0}
_MANIFEST_HASH_LOCK = threading.RLock()
_MANIFEST_HASH_CACHE = {}
_MANIFEST_HASH_CACHE_PATH = None
_MANIFEST_HASH_CACHE_LOADED = None
_MANIFEST_WARM_STARTED = False
_SCHEDULER_STARTED = False
_SCHEDULER_LOCK = threading.Lock()
_RBAC_DB_PATH = None
# Backups taken by the panel before a restart carry an `auto-` marker in the
# file name.  It keeps the automatic retention away from the copies the
# operator made by hand: the archive format itself stays the same.
_BACKUP_RE = re.compile(r'^kunetska-(auto-)?(\d{8}T\d{6}Z)-([a-f0-9]{8})\.tar\.gz$')
AUTO_BACKUP_RETENTION = 5
MANUAL_BACKUP_RETENTION = 10
_MODULE_ID_RE = re.compile(r'^[a-z][a-z0-9_]{0,31}$')
_MODULE_VERSION_RE = re.compile(r'^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$')
_MODULE_LOCK = threading.RLock()
_BUNDLE_LOCK = threading.RLock()
_BUNDLE_ID_RE = re.compile(r'^\d{8}T\d{6}Z-[a-f0-9]{8}$')
_CALENDAR_RUN_LOCK = threading.Lock()
_CALENDAR_START_PENDING_UNTIL = 0
_CALENDAR_START_PENDING_SIGNATURE = None
_CALENDAR_FORMATS = ('sprint', 'drag', 'rally', 'ring', 'derby', 'heat_final')
_CALENDAR_KINDS = ('race', 'free_roam', 'custom')
_BUNDLE_FILES = {
    'server_main': 'Resources/Server/KunetskaEvents/main.lua',
    'server_modules': 'Resources/Server/KunetskaEvents/modules.json',
    'server_settings': 'Resources/Server/KunetskaEvents/settings.txt',
    'client_zip': 'Resources/Client/KunetskaEvents.zip',
}
_BUNDLE_REQUIRED = frozenset({'server_main', 'server_modules', 'client_zip'})
_CRASH_SCAN_LOCK = threading.Lock()
_DIAGNOSTICS_STARTED = False
_CRASH_MARKERS = (
    ('segfault', re.compile(r'segfault', re.I)),
    ('aborted', re.compile(r'\baborted\b', re.I)),
    ('terminate', re.compile(r'terminate called', re.I)),
    ('lua_error', re.compile(r'lua error', re.I)),
    ('exception', re.compile(r'exception', re.I)),
    ('fatal', re.compile(r'fatal', re.I)),
    ('crash', re.compile(r'crash', re.I)),
    ('restart', re.compile(r'restart', re.I)),
)


class _ModuleError(Exception):
    def __init__(self, message, status=400, code='invalid_request', details=None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.details = details or {}


def _module_error_response(exc):
    return jsonify({'success': False, 'error': str(exc), 'code': exc.code,
                    'details': exc.details}), exc.status


def _module_revision(raw):
    return 'sha256:' + hashlib.sha256(raw).hexdigest()


def _module_atomic_write(path, text):
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.modules-', suffix='.tmp', dir=directory)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='') as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        try:
            if os.path.exists(temporary):
                os.remove(temporary)
        except OSError:
            pass


def _module_runtime_path(manifest_path):
    return os.path.join(os.path.dirname(os.path.abspath(manifest_path)), 'modules.runtime')


def _module_runtime_text(manifest):
    """Project desired flags to the tolerant line-based Lua runtime format."""
    flags = {'core': '1'}
    modules = manifest.get('modules') if isinstance(manifest, dict) else None
    if isinstance(modules, list):
        for module in modules:
            if not isinstance(module, dict):
                continue
            module_id = module.get('id')
            if not isinstance(module_id, str) or not _MODULE_ID_RE.fullmatch(module_id) or module_id == 'core':
                continue
            enabled = module.get('enabled')
            # Invalid records default on, matching the server's missing-file
            # behavior; valid records project their explicit desired flag.
            flags[module_id] = '0' if enabled is False else '1'
    order = ['core'] + [module_id for module_id in flags if module_id != 'core']
    return ''.join(module_id + '=' + flags[module_id] + '\n' for module_id in order)


def _module_write_runtime(manifest_path, manifest):
    _module_atomic_write(_module_runtime_path(manifest_path), _module_runtime_text(manifest))


def _module_runtime_flags(manifest_path):
    """Read the tolerant line-based runtime projection next to the manifest.

    A missing, unreadable or malformed file means "all modules enabled", which
    matches the Lua bootstrap. Invalid lines are ignored one by one.
    """
    flags = {}
    try:
        with open(_module_runtime_path(manifest_path), 'r', encoding='utf-8', errors='replace') as source:
            lines = source.read(65536).splitlines()
    except OSError:
        return flags
    for line in lines:
        text = line.strip()
        if not text or text.startswith('#') or '=' not in text:
            continue
        module_id, _separator, value = text.partition('=')
        module_id, value = module_id.strip(), value.strip()
        if not _MODULE_ID_RE.fullmatch(module_id) or value not in ('0', '1'):
            continue
        flags[module_id] = value == '1'
    return flags


def _module_flag_enabled(manifest_path, module_id):
    """Resolve one runtime flag. Missing or invalid values default to enabled."""
    return _module_runtime_flags(manifest_path).get(module_id, True)


def _module_version(value):
    if (not isinstance(value, str) or len(value) > 80 or not _MODULE_VERSION_RE.fullmatch(value)
            or any(len(part) > 18 for part in value.split('+', 1)[0].split('-', 1)[0].split('.'))):
        raise _ModuleError('Invalid module version', 422, 'manifest_invalid', {'version': value})
    core, separator, prerelease = value.split('+', 1)[0].partition('-')
    numbers = tuple(int(part) for part in core.split('.'))
    if not separator:
        return numbers + ((1, ()),)
    identifiers = []
    for item in prerelease.split('.'):
        if not item:
            raise _ModuleError('Invalid module version', 422, 'manifest_invalid', {'version': value})
        identifiers.append((0, int(item)) if item.isdigit() else (1, item))
    return numbers + ((0, tuple(identifiers)),)


def _module_range_matches(version, version_range):
    """Small, strict semver range evaluator for comma-separated comparators."""
    if not isinstance(version_range, str) or not version_range or len(version_range) > 120:
        raise _ModuleError('Invalid dependency version range', 422, 'manifest_invalid', {'range': version_range})
    found = _module_version(version)
    for term in version_range.split(','):
        match = re.fullmatch(r'\s*(>=|<=|>|<|=)?\s*(\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?)\s*', term)
        if not match:
            raise _ModuleError('Unsupported dependency version range', 422, 'manifest_invalid', {'range': version_range})
        op = match.group(1) or '='
        expected = _module_version(match.group(2))
        if not {'>=': found >= expected, '<=': found <= expected, '>': found > expected,
                '<': found < expected, '=': found == expected}[op]:
            return False
    return True


def _validate_module_manifest(manifest):
    if not isinstance(manifest, dict) or manifest.get('schema_version') != 1:
        raise _ModuleError('Unsupported or invalid module manifest schema', 422, 'manifest_invalid')
    if not isinstance(manifest.get('bundle_version'), str):
        raise _ModuleError('bundle_version is required', 422, 'manifest_invalid')
    _module_version(manifest['bundle_version'])
    modules = manifest.get('modules')
    if not isinstance(modules, list) or not modules:
        raise _ModuleError('modules must be a non-empty array', 422, 'manifest_invalid')
    by_id = {}
    for module in modules:
        if not isinstance(module, dict):
            raise _ModuleError('Each module must be an object', 422, 'manifest_invalid')
        module_id = module.get('id')
        if not isinstance(module_id, str) or not _MODULE_ID_RE.fullmatch(module_id):
            raise _ModuleError('Invalid module ID', 422, 'manifest_invalid', {'id': module_id})
        if module_id in by_id:
            raise _ModuleError('Duplicate module ID', 422, 'manifest_invalid', {'id': module_id})
        by_id[module_id] = module
        _module_version(module.get('version'))
        if not isinstance(module.get('name'), str) or not module['name'] or len(module['name']) > 100:
            raise _ModuleError('Invalid module name', 422, 'manifest_invalid', {'id': module_id})
        for flag in ('server', 'client', 'enabled', 'optional'):
            if not isinstance(module.get(flag), bool):
                raise _ModuleError('Invalid module flag', 422, 'manifest_invalid', {'id': module_id, 'field': flag})
        if not isinstance(module.get('settings'), dict) or not isinstance(module.get('state_files'), list):
            raise _ModuleError('settings and state_files have invalid types', 422, 'manifest_invalid', {'id': module_id})
        for path in module['state_files']:
            if (not isinstance(path, str) or not path or len(path) > 240 or '\x00' in path
                    or '\\' in path or ':' in path or path.startswith('//')
                    or path.strip() != path or (path.startswith('/') and not path.startswith('/tmp/'))
                    or any(ord(ch) < 32 or ord(ch) == 127 for ch in path)
                    or any(part in ('', '.', '..') for part in (path[1:].split('/') if path.startswith('/') else path.split('/')))):
                raise _ModuleError('Unsafe state file reference', 422, 'manifest_invalid', {'id': module_id, 'path': path})
        requires = module.get('requires')
        if not isinstance(requires, list):
            raise _ModuleError('requires must be an array', 422, 'manifest_invalid', {'id': module_id})
        seen_requires = set()
        for req in requires:
            if not isinstance(req, dict) or not isinstance(req.get('id'), str) or not _MODULE_ID_RE.fullmatch(req['id']):
                raise _ModuleError('Invalid dependency reference', 422, 'manifest_invalid', {'id': module_id})
            if req['id'] in seen_requires:
                raise _ModuleError('Duplicate dependency reference', 422, 'manifest_invalid', {'id': module_id, 'required': req['id']})
            seen_requires.add(req['id'])
            if not isinstance(req.get('version'), str):
                raise _ModuleError('Dependency version range is required', 422, 'manifest_invalid', {'id': module_id, 'required': req['id']})
            _module_range_matches('0.0.0', req['version'])
        if not isinstance(module.get('restart_policy'), str) or not module['restart_policy']:
            raise _ModuleError('restart_policy is required', 422, 'manifest_invalid', {'id': module_id})
    if 'core' not in by_id or by_id['core'].get('optional') is not False or by_id['core'].get('enabled') is not True:
        raise _ModuleError('core must exist, be required, and remain enabled', 422, 'manifest_invalid', {'id': 'core'})
    graph = {key: [req['id'] for req in module['requires']] for key, module in by_id.items()}
    for module_id, deps in graph.items():
        for dep in deps:
            if dep not in by_id:
                raise _ModuleError('Unknown required module', 422, 'manifest_invalid', {'module': module_id, 'required': dep})
    visiting, visited = [], set()
    def visit(module_id):
        if module_id in visiting:
            cycle = visiting[visiting.index(module_id):] + [module_id]
            raise _ModuleError('Module dependency cycle', 422, 'dependency_cycle', {'path': cycle})
        if module_id in visited:
            return
        visiting.append(module_id)
        for dep in graph[module_id]:
            visit(dep)
        visiting.pop()
        visited.add(module_id)
    for module_id in graph:
        visit(module_id)
    return by_id


def _module_describe(manifest, by_id, module_id, pending_restart=False):
    module = dict(by_id[module_id])
    requirements = []
    dependency_problem = ''
    for req in module['requires']:
        dependency = by_id[req['id']]
        compatible = _module_range_matches(dependency['version'], req['version'])
        state = 'satisfied' if dependency['enabled'] and compatible else ('version_mismatch' if dependency['enabled'] else 'missing')
        if module['enabled'] and state != 'satisfied':
            dependency_problem = state
        requirements.append(dict(req, range=req['version'], state=state))
    module['requires'] = requirements
    module['dependents'] = [item['id'] for item in manifest['modules']
                            if any(req['id'] == module_id for req in item.get('requires', []))]
    module['health'] = ('pending_restart' if pending_restart else
                        dependency_problem or ('enabled' if module['enabled'] else 'disabled'))
    return module


def _module_preflight(by_id):
    for module_id, module in by_id.items():
        if not module['enabled']:
            continue
        for req in module['requires']:
            dependency = by_id[req['id']]
            if not dependency['enabled']:
                raise _ModuleError('Enabled module has a disabled dependency', 409, 'dependency_missing',
                                   {'module': module_id, 'required': req['id']})
            if not _module_range_matches(dependency['version'], req['version']):
                raise _ModuleError('Dependency version does not satisfy range', 409, 'version_mismatch',
                                   {'module': module_id, 'required': req['id'], 'range': req['version'], 'found': dependency['version']})


def _module_pending(db_path):
    with _connect(db_path) as conn:
        return _setting(conn, 'modules_pending_restart', '0') == '1'


def _module_recovery(db_path):
    with _connect(db_path) as conn:
        status = _setting(conn, 'modules_recovery_status', 'clean')
        journal = _setting(conn, 'modules_recovery_journal')
    try:
        journal = json.loads(journal) if journal else None
    except json.JSONDecodeError:
        status, journal = 'recovery_required', {'error': 'invalid_recovery_journal'}
    return status, journal


def _recover_module_transaction(db_path, manifest_path):
    """Conservatively recover a prepared/committed manifest replacement at startup."""
    with _MODULE_LOCK:
        status, journal = _module_recovery(db_path)
        if status == 'clean':
            return status
        if status != 'prepared' or not isinstance(journal, dict):
            return 'recovery_required'
        try:
            with open(manifest_path, 'rb') as source:
                current_raw = source.read()
            current_revision = _module_revision(current_raw)
        except OSError:
            current_revision = None
        if current_revision == journal.get('new_revision'):
            current_manifest = json.loads(current_raw.decode('utf-8'))
            _validate_module_manifest(current_manifest)
            _module_write_runtime(manifest_path, current_manifest)
            with _DB_LOCK, _connect(db_path) as conn:
                _set_setting(conn, 'modules_pending_restart', '1')
                _set_setting(conn, 'modules_applied_revision', journal.get('old_revision', ''))
                _set_setting(conn, 'modules_recovery_status', 'clean')
                _set_setting(conn, 'modules_recovery_journal', '')
                _audit(conn, 'system', 'module.recovery', {'result': 'committed', 'revision': current_revision})
            return 'clean'
        if current_revision == journal.get('old_revision'):
            current_manifest = json.loads(current_raw.decode('utf-8'))
            _validate_module_manifest(current_manifest)
            _module_write_runtime(manifest_path, current_manifest)
            with _DB_LOCK, _connect(db_path) as conn:
                _set_setting(conn, 'modules_recovery_status', 'clean')
                _set_setting(conn, 'modules_recovery_journal', '')
                _audit(conn, 'system', 'module.recovery', {'result': 'rolled_back', 'revision': current_revision})
            return 'clean'
        return 'recovery_required'


def clear_modules_pending_restart():
    """Clear the dashboard's pending marker after an explicit successful restart."""
    db_path = _RBAC_DB_PATH
    if not db_path:
        return
    with _DB_LOCK, _connect(db_path) as conn:
        _set_setting(conn, 'modules_pending_restart', '0')
        _set_setting(conn, 'modules_applied_revision', '')
        _set_setting(conn, 'modules_recovery_status', 'clean')
        _set_setting(conn, 'modules_recovery_journal', '')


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
        event_cols = {row['name'] for row in conn.execute('PRAGMA table_info(race_events)')}
        if 'kind' not in event_cols:
            conn.execute("ALTER TABLE race_events ADD COLUMN kind TEXT NOT NULL DEFAULT 'race'")
        if 'description' not in event_cols:
            conn.execute("ALTER TABLE race_events ADD COLUMN description TEXT NOT NULL DEFAULT ''")
        if 'ends_at' not in event_cols:
            conn.execute("ALTER TABLE race_events ADD COLUMN ends_at INTEGER")
        if 'auto_start' not in event_cols:
            conn.execute("ALTER TABLE race_events ADD COLUMN auto_start INTEGER NOT NULL DEFAULT 0")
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
    owner = 'ladmin' if 'ladmin' in allowed_users else (allowed_users[0] if allowed_users else 'ladmin')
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


def _update_suspicion(conn, race_id):
    race = conn.execute('SELECT rowid, * FROM races WHERE id=?', (race_id,)).fetchone()
    winner = conn.execute('''SELECT finish_time FROM race_results
        WHERE race_id=? AND place=1 AND COALESCE(disq,0)=0 AND COALESCE(dnf,0)=0
        ORDER BY id LIMIT 1''', (race_id,)).fetchone()
    reasons = []
    if winner:
        finish = winner['finish_time'] or 0
        if 0 < finish < SUSPICION_SHORT_FINISH_SECONDS:
            reasons.append('short_finish')
        participants = conn.execute('''SELECT COUNT(*) FROM (
            SELECT pid FROM race_participants WHERE race_id=?
            UNION SELECT pid FROM race_results WHERE race_id=? AND pid IS NOT NULL
        )''', (race_id, race_id)).fetchone()[0]
        if finish > 0 and participants >= SUSPICION_MIN_PARTICIPANTS and race['track'] and race['format']:
            samples = conn.execute('''SELECT rr.finish_time FROM races r
                JOIN race_results rr ON rr.race_id=r.id
                WHERE r.id<>? AND r.track=? AND r.format=? AND r.ended_at IS NOT NULL
                  AND (r.ended_at<? OR (r.ended_at=? AND r.rowid<?))
                  AND rr.place=1 AND COALESCE(rr.disq,0)=0 AND COALESCE(rr.dnf,0)=0
                  AND rr.finish_time>0
                ORDER BY r.ended_at DESC, r.rowid DESC LIMIT ?''',
                (race_id, race['track'], race['format'], race['ended_at'], race['ended_at'],
                 race['rowid'], SUSPICION_HISTORY_LIMIT)).fetchall()
            # statistics.median averages the two middle values for even samples.
            if len(samples) >= SUSPICION_MIN_SAMPLES and finish < SUSPICION_MEDIAN_RATIO * statistics.median(row[0] for row in samples):
                reasons.append('fast_vs_median')
        counts = {row['kind']: row['count'] for row in conn.execute('''
            SELECT kind,COUNT(*) AS count FROM incidents WHERE race_id=?
            AND kind IN ('cut','reset') GROUP BY kind''', (race_id,))}
        if counts.get('cut', 0) >= SUSPICION_CUTS:
            reasons.append('many_cuts')
        if counts.get('reset', 0) >= SUSPICION_RESETS:
            reasons.append('many_resets')
    conn.execute('UPDATE races SET suspicious=?,suspicion=? WHERE id=?',
                 (int(bool(reasons)), ','.join(reasons), race_id))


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
        _update_suspicion(conn, race_id)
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
            marker = events_path + '.migrated'
            if os.path.isfile(marker):
                # A cross-filesystem copy changes inode; retain the last committed offset.
                old_identity = identity
                _set_setting(conn, 'events_file_identity', identity)
                conn.commit()
                os.remove(marker)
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


def _zip_sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as source:
        for chunk in iter(lambda: source.read(262144), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _manifest_hash_cache_path():
    return os.environ.get('KUNETSKA_MANIFEST_CACHE') or _MANIFEST_HASH_CACHE_PATH


def _load_hash_cache(path):
    if not path:
        return {}
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            data = json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError):
        return {}
    files = data.get('files') if isinstance(data, dict) else None
    return files if isinstance(files, dict) else {}


def _save_hash_cache(path, files):
    if not path:
        return
    try:
        directory = os.path.dirname(path)
        if directory and not os.path.isdir(directory):
            return
        temporary = path + '.tmp'
        with open(temporary, 'w', encoding='utf-8') as handle:
            json.dump({'version': 1, 'files': files}, handle, ensure_ascii=False,
                      separators=(',', ':'))
        os.replace(temporary, path)
    except OSError:
        pass


def _scan_manifest(beammp_dir):
    # Hashing every mod archive is slow (2+ GB of zips can take longer than
    # the HTTP timeout), so SHA-256 and zip metadata are cached by size and
    # mtime. The cache persists across dashboard restarts next to the DB.
    cache_path = _manifest_hash_cache_path()
    with _MANIFEST_HASH_LOCK:
        global _MANIFEST_HASH_CACHE, _MANIFEST_HASH_CACHE_LOADED
        if _MANIFEST_HASH_CACHE_LOADED != cache_path:
            _MANIFEST_HASH_CACHE = _load_hash_cache(cache_path)
            _MANIFEST_HASH_CACHE_LOADED = cache_path
        cache = _MANIFEST_HASH_CACHE
        items = []
        seen = set()
        dirty = False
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
                rel_path = 'Resources/%s/%s' % (dirname, name)
                try:
                    stat = os.stat(path)
                    mtime_ns = getattr(stat, 'st_mtime_ns', int(stat.st_mtime * 1000000000))
                    cached = cache.get(rel_path)
                    if (isinstance(cached, dict) and cached.get('size') == stat.st_size
                            and cached.get('mtime_ns') == mtime_ns and cached.get('sha256')):
                        sha256 = cached['sha256']
                        version = cached.get('version')
                    else:
                        sha256 = _zip_sha256(path)
                        version = _version_from_zip(path)
                        cache[rel_path] = {'size': stat.st_size, 'mtime_ns': mtime_ns,
                                           'sha256': sha256, 'version': version}
                        dirty = True
                    seen.add(rel_path)
                    items.append({'name': name, 'path': os.path.relpath(path, beammp_dir).replace('\\', '/'),
                                  'size': stat.st_size, 'mtime': stat.st_mtime,
                                  'sha256': sha256, 'status': status, 'version': version})
                except OSError:
                    continue
        stale = [key for key in cache if key not in seen]
        if stale:
            for key in stale:
                cache.pop(key, None)
            dirty = True
        if dirty and cache_path:
            _save_hash_cache(cache_path, cache)
    return items, sum(item['size'] for item in items)


def _safe_archive_name(name):
    if not name or '\\' in name or name.startswith('/') or re.match(r'^[A-Za-z]:', name):
        return False
    parts = name.rstrip('/').split('/')
    return all(part not in ('', '.', '..') for part in parts)


def _backup_kind(name):
    """``auto`` for panel-created backups, ``manual`` for operator backups.

    Returns ``None`` when the name is not a backup at all.
    """
    match = _BACKUP_RE.fullmatch(name)
    if not match:
        return None
    return 'auto' if match.group(1) else 'manual'


def backups_directory(dashboard_dir=None):
    """Directory that stores the server backups."""
    dashboard_dir = dashboard_dir or os.path.dirname(os.path.abspath(__file__))
    return os.environ.get('KUNETSKA_BACKUPS_DIR', os.path.join(dashboard_dir, 'backups'))


def _backup_create(beammp_dir, backups_dir, full=False, retention=MANUAL_BACKUP_RETENTION,
                   auto=False, reason=None):
    config = os.path.join(beammp_dir, 'ServerConfig.toml')
    server_dir = os.path.join(beammp_dir, 'Resources', 'Server')
    settings = os.path.join(server_dir, 'KunetskaEvents', 'settings.txt')
    if not os.path.isfile(config) or not os.path.isdir(server_dir) or not os.path.isfile(settings):
        raise ValueError('Required backup content missing: ServerConfig.toml, Resources/Server, or KunetskaEvents/settings.txt')
    os.makedirs(backups_dir, exist_ok=True)
    stamp = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())
    prefix = 'kunetska-auto-' if auto else 'kunetska-'
    name = '%s%s-%s.tar.gz' % (prefix, stamp, os.urandom(4).hex())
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
    if auto:
        # An automatic backup never removes a manual one.
        _prune_auto_backups(backups_dir, AUTO_BACKUP_RETENTION)
    else:
        _prune_backups(backups_dir, retention)
    stat = os.stat(target)
    return {'name': name, 'size': stat.st_size, 'mtime': stat.st_mtime, 'full': bool(full),
            'kind': 'auto' if auto else 'manual', 'auto': bool(auto),
            'reason': str(reason)[:40] if reason else ''}


def create_auto_backup(beammp_dir, backups_dir, reason='restart'):
    """Automatic backup taken before a panel-initiated restart.

    Same archive format as a manual backup, marked as ``auto`` so the
    automatic retention keeps it apart from the operator's own copies.
    """
    return _backup_create(beammp_dir, backups_dir, full=False, auto=True, reason=reason)


def _list_backups(backups_dir):
    entries = []
    try:
        names = os.listdir(backups_dir)
    except OSError:
        return entries
    for name in names:
        kind = _backup_kind(name)
        if not kind:
            continue
        path = os.path.join(backups_dir, name)
        if os.path.isfile(path):
            stat = os.stat(path)
            entries.append({'name': name, 'size': stat.st_size, 'mtime': stat.st_mtime,
                            'kind': kind, 'auto': kind == 'auto'})
    return sorted(entries, key=lambda item: item['mtime'], reverse=True)


def _remove_backup(backups_dir, name):
    try:
        os.remove(os.path.join(backups_dir, name))
    except OSError:
        pass


def _prune_backups(backups_dir, retention=MANUAL_BACKUP_RETENTION,
                   auto_retention=AUTO_BACKUP_RETENTION):
    """Keep the newest `retention` manual and `auto_retention` automatic backups.

    The two kinds have separate retention: a burst of restart backups must
    not delete a backup the operator created by hand.
    """
    entries = _list_backups(backups_dir)
    manual = [entry for entry in entries if entry['kind'] == 'manual']
    automatic = [entry for entry in entries if entry['kind'] == 'auto']
    for entry in manual[max(1, retention):]:
        _remove_backup(backups_dir, entry['name'])
    for entry in automatic[max(1, auto_retention):]:
        _remove_backup(backups_dir, entry['name'])


def _prune_auto_backups(backups_dir, retention=AUTO_BACKUP_RETENTION):
    """Keep only the newest automatic backups; manual ones stay untouched."""
    entries = [entry for entry in _list_backups(backups_dir) if entry['kind'] == 'auto']
    for entry in entries[max(1, retention):]:
        _remove_backup(backups_dir, entry['name'])


def _bundle_sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as source:
        for chunk in iter(lambda: source.read(262144), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _bundle_checked_path(root, relative, allow_missing_leaf=True):
    if relative not in _BUNDLE_FILES.values():
        raise ValueError('Invalid bundle path')
    root = os.path.abspath(root)
    path = root
    parts = relative.split('/')
    for index, part in enumerate(parts):
        path = os.path.join(path, part)
        if os.path.islink(path):
            raise ValueError('Bundle path contains a symbolic link')
        if index < len(parts) - 1 and os.path.lexists(path) and not os.path.isdir(path):
            raise ValueError('Bundle path is occupied')
    if not allow_missing_leaf and not os.path.isfile(path):
        raise FileNotFoundError('Bundle file is missing')
    return path


def _bundle_version(modules_path):
    try:
        with open(modules_path, 'r', encoding='utf-8') as source:
            manifest = json.load(source)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    version = manifest.get('bundle_version') if isinstance(manifest, dict) else None
    return version if isinstance(version, str) and len(version) <= 80 else None


def _bundle_current(beammp_dir):
    files = {}
    for key, relative in _BUNDLE_FILES.items():
        try:
            path = _bundle_checked_path(beammp_dir, relative)
        except ValueError:
            files[key] = {'path': relative, 'sha256': None, 'size': None, 'present': False}
            continue
        try:
            if not os.path.isfile(path) or os.path.islink(path):
                files[key] = {'path': relative, 'sha256': None, 'size': None, 'present': False}
                continue
            stat = os.stat(path)
            files[key] = {'path': relative, 'sha256': _bundle_sha256(path),
                          'size': stat.st_size, 'present': True}
        except OSError:
            files[key] = {'path': relative, 'sha256': None, 'size': None, 'present': False}
    try:
        version_path = _bundle_checked_path(beammp_dir, _BUNDLE_FILES['server_modules'])
        version = _bundle_version(version_path)
    except ValueError:
        version = None
    return {'version': version, 'files': files,
            'size': sum(item['size'] or 0 for item in files.values())}


def _bundle_snapshot_meta(snapshot_dir, snapshot_id):
    if not isinstance(snapshot_id, str) or not _BUNDLE_ID_RE.fullmatch(snapshot_id):
        raise ValueError('Invalid snapshot id')
    meta_path = os.path.join(snapshot_dir, snapshot_id, 'meta.json')
    root = os.path.realpath(snapshot_dir)
    target = os.path.realpath(os.path.dirname(meta_path))
    if os.path.commonpath((root, target)) != root or os.path.islink(os.path.dirname(meta_path)):
        raise ValueError('Invalid snapshot path')
    try:
        with open(meta_path, 'r', encoding='utf-8') as source:
            meta = json.load(source)
    except FileNotFoundError:
        raise FileNotFoundError('Snapshot not found')
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError('Snapshot metadata is invalid')
    if (not isinstance(meta, dict) or set(meta) != {'id', 'created_at', 'version', 'size', 'files'}
            or meta.get('id') != snapshot_id or not isinstance(meta.get('created_at'), str)
            or not isinstance(meta.get('version'), str) or not isinstance(meta.get('size'), int)
            or meta['size'] < 0 or not isinstance(meta.get('files'), dict)):
        raise ValueError('Snapshot metadata is invalid')
    files = meta['files']
    if set(files) - set(_BUNDLE_FILES) or not _BUNDLE_REQUIRED.issubset(files):
        raise ValueError('Snapshot file list is invalid')
    if meta['size'] != sum(info.get('size', -1) for info in files.values() if isinstance(info, dict)):
        raise ValueError('Snapshot total size is invalid')
    for key, info in files.items():
        if (not isinstance(info, dict) or set(info) != {'path', 'sha256', 'size'}
                or info.get('path') != _BUNDLE_FILES[key]
                or not isinstance(info.get('size'), int) or info['size'] < 0
                or not isinstance(info.get('sha256'), str)
                or not re.fullmatch(r'[a-f0-9]{64}', info['sha256'])):
            raise ValueError('Snapshot file metadata is invalid')
        file_path = os.path.join(snapshot_dir, snapshot_id, *info['path'].split('/'))
        # Snapshots store payload under fixed, normalized relative paths.
        if os.path.commonpath((os.path.realpath(os.path.join(snapshot_dir, snapshot_id)),
                               os.path.realpath(file_path))) != os.path.realpath(os.path.join(snapshot_dir, snapshot_id)):
            raise ValueError('Snapshot file path is invalid')
        if not os.path.isfile(file_path) or os.path.islink(file_path):
            raise ValueError('Snapshot file is missing')
        if os.path.getsize(file_path) != info['size'] or _bundle_sha256(file_path) != info['sha256']:
            raise ValueError('Snapshot file failed integrity validation')
    return meta


def _bundle_list_snapshots(snapshot_dir):
    snapshots = []
    try:
        names = os.listdir(snapshot_dir)
    except FileNotFoundError:
        return snapshots
    for name in names:
        if not _BUNDLE_ID_RE.fullmatch(name):
            continue
        try:
            meta = _bundle_snapshot_meta(snapshot_dir, name)
        except (ValueError, FileNotFoundError, OSError):
            continue
        snapshots.append({key: meta.get(key) for key in ('id', 'created_at', 'version', 'size', 'files')})
    return sorted(snapshots, key=lambda item: (item.get('created_at') or '', item['id']), reverse=True)


def _bundle_prune(snapshot_dir, keep=10):
    for item in _bundle_list_snapshots(snapshot_dir)[keep:]:
        shutil.rmtree(os.path.join(snapshot_dir, item['id']))


def _bundle_restore(snapshot_dir, beammp_dir, snapshot_id):
    meta = _bundle_snapshot_meta(snapshot_dir, snapshot_id)
    replacements = []
    for key, info in meta['files'].items():
        destination = _bundle_checked_path(beammp_dir, info['path'])
        parent = os.path.dirname(destination)
        os.makedirs(parent, exist_ok=True)
        if os.path.islink(destination) or (os.path.exists(destination) and not os.path.isfile(destination)):
            raise ValueError('Bundle destination is occupied')
        source = os.path.join(snapshot_dir, snapshot_id, *info['path'].split('/'))
        replacements.append((destination, source))

    # Stage every new file and every previous value before replacing any target.
    staged, originals = [], []
    preserve_originals = False
    try:
        for destination, source in replacements:
            parent = os.path.dirname(destination)
            fd, temporary = tempfile.mkstemp(prefix='.bundle-restore-', suffix='.tmp', dir=parent)
            staged.append((destination, temporary))
            with os.fdopen(fd, 'wb') as out, open(source, 'rb') as inp:
                shutil.copyfileobj(inp, out)
                out.flush()
                os.fsync(out.fileno())
            if os.path.isfile(destination):
                fd, backup = tempfile.mkstemp(prefix='.bundle-before-', suffix='.tmp', dir=parent)
                originals.append((destination, backup))
                with os.fdopen(fd, 'wb') as out, open(destination, 'rb') as inp:
                    shutil.copyfileobj(inp, out)
                    out.flush()
                    os.fsync(out.fileno())
            else:
                originals.append((destination, None))

        applied = []
        try:
            for destination, temporary in staged:
                os.replace(temporary, destination)
                applied.append(destination)
        except Exception:
            recovery_errors = []
            original_map = dict(originals)
            for destination in reversed(applied):
                backup = original_map[destination]
                try:
                    if backup:
                        os.replace(backup, destination)
                    elif os.path.exists(destination):
                        os.remove(destination)
                except OSError:
                    recovery_errors.append(destination)
            if recovery_errors:
                preserve_originals = True
                raise OSError('Restore failed and rollback needs manual recovery')
            raise
    finally:
        for _destination, path in staged + ([] if preserve_originals else originals):
            if path:
                try:
                    if os.path.exists(path):
                        os.remove(path)
                except OSError:
                    pass
    return meta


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


def register_p0_routes(app, beammp_dir, events_settings_path, run_service, allowed_users,
                       apply_race_preset_config=None, crash_log_path=None,
                       process_state=None, snapshots_dir=None, start_background=True,
                       start_event_action=None, send_events_cmd=None, events_state_path=None,
                       announce_event=None, notify_emit=None, events_path=None,
                       restart_scheduler=None, online_count=None):
    global _RBAC_DB_PATH, _MANIFEST_HASH_CACHE_PATH
    dashboard_dir = os.path.dirname(os.path.abspath(__file__))
    db_path = os.environ.get('KUNETSKA_DB_PATH', os.path.join(dashboard_dir, 'data', 'kunetska.db'))
    _RBAC_DB_PATH = db_path
    _MANIFEST_HASH_CACHE_PATH = os.path.join(os.path.dirname(db_path), 'mod_manifest_cache.json')
    module_manifest_path = os.environ.get(
        'KUNETSKA_MODULES_MANIFEST',
        os.path.join(beammp_dir, 'Resources', 'Server', 'KunetskaEvents', 'modules.json'))
    events_path = events_path or os.environ.get('KUNETSKA_EVENTS_NDJSON', os.path.join(
        beammp_dir, 'Resources', 'Server', 'KunetskaEvents', 'runtime', 'events.ndjson'))
    events_state_path = events_state_path or os.environ.get(
        'KUNETSKA_EVENTS_STATE', os.path.join(beammp_dir, 'Resources', 'Server', 'KunetskaEvents', 'runtime', 'state.json'))
    backups_dir = backups_directory(dashboard_dir)
    crash_log_path = crash_log_path or os.path.join(beammp_dir, 'Server.log')
    snapshots_dir = snapshots_dir or os.environ.get(
        'KUNETSKA_CRASH_SNAPSHOTS_DIR', os.path.join(dashboard_dir, 'data', 'crash_snapshots'))
    bundle_snapshots_dir = os.environ.get(
        'KUNETSKA_BUNDLE_SNAPSHOTS_DIR', os.path.join(dashboard_dir, 'data', 'bundle_snapshots'))
    _init_db(db_path)
    _ensure_bootstrap_roles(db_path, list(allowed_users))

    def notify(event, data):
        try:
            if notify_emit:
                notify_emit(event, data)
        except Exception:
            pass

    def ingest():
        return _ingest(db_path, events_path)

    def auto_backup(reason):
        """Automatic backup that never blocks the caller.

        A full disk must not stop a restart or a rollback, so failures are
        logged and reported to the notifier instead of raised.
        """
        try:
            result = create_auto_backup(beammp_dir, backups_dir, reason)
        except Exception as exc:
            message = str(exc)[:300] or exc.__class__.__name__
            app.logger.warning('Automatic backup failed (reason=%s): %s', reason, message)
            notify('backup', {'ok': False, 'auto': True, 'error': message})
            return None
        app.logger.info('Automatic backup created: %s (reason=%s)', result.get('name'), reason)
        notify('backup', dict(result, ok=True, auto=True))
        return result

    def history_module_enabled():
        """Dashboard-side runtime flag for the history module."""
        return _module_flag_enabled(module_manifest_path, 'history')

    def guard(admin=False, mutate=False):
        username = session.get('user')
        if not username:
            return _response_error('Unauthorized', 401)
        with _connect(db_path) as conn:
            role = _role(conn, username)
        if admin and not role_at_least(role, 'admin'):
            return _response_error('Admin role required', 403)
        if mutate and not role_at_least(role, 'operator'):
            return _response_error('Operator or admin role required', 403)
        return None

    def audited(action, detail):
        with _DB_LOCK, _connect(db_path) as conn:
            _audit(conn, session.get('user', ''), action, detail)

    def users_error(message, status, code):
        return jsonify({'success': False, 'error': message, 'code': code}), status

    @app.route('/api/p0/users', methods=['GET', 'POST'])
    @app.route('/api/p0/users/<username>', methods=['PATCH', 'DELETE'])
    def p0_users(username=None):
        actor = session.get('user', '')
        if user_role(actor) != 'admin':
            return users_error('Admin role required', 403, 'admin_required')
        if request.method == 'GET':
            with _connect(db_path) as conn:
                users = [dict(row) for row in conn.execute('SELECT username,role,enabled,created_at,updated_at,created_by FROM dashboard_users ORDER BY username')]
                local_names = {row['username'] for row in users}
                for row in users:
                    row['type'] = 'local'
                    row['enabled'] = bool(row['enabled'])
                names = set(allowed_users)
                names.update(row['key'][5:] for row in conn.execute("SELECT key FROM settings WHERE key LIKE 'role:%'"))
                users.extend({'username': name, 'role': _role(conn, name), 'type': 'pam', 'enabled': name in allowed_users}
                             for name in sorted(names - local_names))
            return jsonify({'success': True, 'users': users})
        data = request.get_json(silent=True) if request.method != 'DELETE' else {}
        if not isinstance(data, dict):
            return users_error('JSON body must be an object', 400, 'invalid_request')
        if request.method == 'POST':
            username = data.get('username')
            if not isinstance(username, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{3,32}', username):
                return users_error('Invalid username', 400, 'invalid_username')
        fields = {'username', 'password', 'role'} if request.method == 'POST' else {'password', 'role', 'enabled'}
        if set(data) - fields or (request.method == 'PATCH' and not data):
            return users_error('Invalid fields', 400, 'invalid_request')
        if request.method == 'POST' and ('password' not in data or 'role' not in data):
            return users_error('Password and role are required', 400, 'invalid_request')
        if 'role' in data and (not isinstance(data['role'], str) or data['role'] not in ROLES):
            return users_error('Invalid role', 400, 'invalid_role')
        if 'enabled' in data and not isinstance(data['enabled'], bool):
            return users_error('Enabled must be a boolean', 400, 'invalid_enabled')
        if 'password' in data and (not isinstance(data['password'], str) or len(data['password']) < 8):
            return users_error('Password must contain at least 8 characters', 400, 'invalid_password')
        password_hash = generate_password_hash(data['password']) if 'password' in data else None
        with _DB_LOCK, _connect(db_path) as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT * FROM dashboard_users WHERE username=?', (username,)).fetchone()
            if request.method == 'POST' and row:
                return users_error('User already exists', 409, 'duplicate_user')
            if request.method != 'POST' and not row:
                return users_error('User not found', 404, 'not_found')
            if request.method == 'DELETE' and username == actor:
                return users_error('Cannot delete yourself', 403, 'self_delete')
            old_admin = _role(conn, username) == 'admin' and (username in allowed_users or (row and row['enabled']))
            new_admin = (data.get('role', row['role'] if row else 'viewer') == 'admin' and
                         data.get('enabled', bool(row['enabled']) if row else True))
            if request.method == 'DELETE':
                new_admin = username in allowed_users and _setting(conn, 'role:' + username, 'viewer') == 'admin'
            if old_admin and not new_admin and _enabled_admin_count(conn, allowed_users) <= 1:
                return users_error('At least one enabled admin must remain', 409, 'last_admin')
            now = int(time.time())
            if request.method == 'POST':
                conn.execute('INSERT INTO dashboard_users VALUES(?,?,?,?,?,?,?)', (username, password_hash, data['role'], 1, now, now, actor))
                action = 'user.create'
            elif request.method == 'PATCH':
                conn.execute('UPDATE dashboard_users SET role=?,enabled=?,password_hash=?,updated_at=? WHERE username=?',
                             (data.get('role', row['role']), int(data.get('enabled', bool(row['enabled']))), password_hash or row['password_hash'], now, username))
                action = 'user.update'
            else:
                conn.execute('DELETE FROM dashboard_users WHERE username=?', (username,))
                action = 'user.delete'
            _audit(conn, actor, action, {'username': username, 'fields': sorted(k for k in data if k != 'password'), 'password_changed': password_hash is not None})
        return jsonify({'success': True, 'username': username})

    def bundle_audit(action, result, snapshot_id=None, code=None):
        detail = {'result': result}
        if snapshot_id and _BUNDLE_ID_RE.fullmatch(snapshot_id):
            detail['id'] = snapshot_id
        if code:
            detail['code'] = str(code)[:64]
        with _DB_LOCK, _connect(db_path) as conn:
            _audit(conn, session.get('user', ''), action, detail)

    def bundle_mutation(action, operation):
        username = session.get('user', '')
        role = user_role(username)
        if role != 'admin':
            try:
                bundle_audit(action, 'denied', code='admin_required')
            except Exception:
                app.logger.exception('Failed to audit denied bundle mutation')
            return _response_error('Admin role required', 403)
        snapshot_id = None
        try:
            result = operation()
            snapshot_id = result.get('id') if isinstance(result, dict) else None
            bundle_audit(action, 'success', snapshot_id=snapshot_id)
            return jsonify({'success': True, **result})
        except FileNotFoundError as exc:
            code, status, message = 'not_found', 404, str(exc) or 'Snapshot not found'
        except ValueError as exc:
            code, status, message = 'invalid_request', 400, str(exc)
        except OSError:
            app.logger.exception('Bundle mutation I/O failed: %s', action)
            code, status, message = 'io_error', 500, 'Bundle file operation failed'
        except Exception:
            app.logger.exception('Bundle mutation failed: %s', action)
            code, status, message = 'internal_error', 500, 'Bundle operation failed'
        try:
            bundle_audit(action, 'failed', snapshot_id=snapshot_id, code=code)
        except Exception:
            app.logger.exception('Failed to audit bundle mutation failure')
        return jsonify({'success': False, 'error': message, 'code': code}), status

    @app.get('/api/p0/bundle/status')
    def p0_bundle_status():
        denied = guard(admin=True)
        if denied:
            return denied
        current = _bundle_current(beammp_dir)
        return jsonify({'success': True, **current,
                        'snapshot_count': len(_bundle_list_snapshots(bundle_snapshots_dir))})

    @app.get('/api/p0/bundle/snapshots')
    def p0_bundle_snapshots():
        denied = guard(admin=True)
        if denied:
            return denied
        return jsonify({'success': True, 'snapshots': _bundle_list_snapshots(bundle_snapshots_dir)})

    @app.post('/api/p0/bundle/snapshot')
    def p0_bundle_snapshot():
        def create_snapshot():
            with _BUNDLE_LOCK:
                current = _bundle_current(beammp_dir)
                missing = [key for key in _BUNDLE_REQUIRED if not current['files'][key]['present']]
                if missing or not current['version']:
                    raise ValueError('Required bundle files or bundle_version are missing')
                stamp = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())
                fingerprint = hashlib.sha256(json.dumps(current['files'], sort_keys=True).encode()).hexdigest()
                snapshot_id = stamp + '-' + hashlib.sha256(
                    (stamp + fingerprint + os.urandom(16).hex()).encode()).hexdigest()[:8]
                os.makedirs(bundle_snapshots_dir, exist_ok=True)
                target = os.path.join(bundle_snapshots_dir, snapshot_id)
                if os.path.lexists(target):
                    raise ValueError('Snapshot destination already exists')
                temporary = tempfile.mkdtemp(prefix='.bundle-snapshot-', dir=bundle_snapshots_dir)
                try:
                    files = {}
                    for key, info in current['files'].items():
                        if not info['present']:
                            if key == 'server_settings':
                                continue
                            raise ValueError('Required bundle file is missing')
                        relative = info['path']
                        output = os.path.join(temporary, *relative.split('/'))
                        os.makedirs(os.path.dirname(output), exist_ok=True)
                        shutil.copy2(os.path.join(beammp_dir, *relative.split('/')), output)
                        if os.path.getsize(output) != info['size'] or _bundle_sha256(output) != info['sha256']:
                            raise ValueError('Bundle changed while snapshot was being created')
                        files[key] = {k: info[k] for k in ('path', 'sha256', 'size')}
                    if _bundle_version(os.path.join(temporary, *_BUNDLE_FILES['server_modules'].split('/'))) != current['version']:
                        raise ValueError('Bundle manifest changed while snapshot was being created')
                    now_ns = time.time_ns()
                    meta = {'id': snapshot_id,
                            'created_at': time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(now_ns / 1e9)) +
                                '.%06dZ' % ((now_ns % 1_000_000_000) // 1000),
                            'version': current['version'], 'size': sum(item['size'] for item in files.values()),
                            'files': files}
                    with open(os.path.join(temporary, 'meta.json'), 'w', encoding='utf-8') as output:
                        json.dump(meta, output, ensure_ascii=False, indent=2)
                        output.flush()
                        os.fsync(output.fileno())
                    os.replace(temporary, target)
                    _bundle_prune(bundle_snapshots_dir, 10)
                    return meta
                finally:
                    if os.path.isdir(temporary):
                        shutil.rmtree(temporary, ignore_errors=True)
        return bundle_mutation('bundle.snapshot', create_snapshot)

    @app.post('/api/p0/bundle/rollback')
    def p0_bundle_rollback():
        def rollback():
            data = _json_body()
            snapshot_id = data.get('id')
            if not isinstance(snapshot_id, str) or not _BUNDLE_ID_RE.fullmatch(snapshot_id):
                raise ValueError('Invalid snapshot id')
            # A rollback replaces the live bundle: keep an automatic copy so
            # the operator can undo the rollback itself.
            auto_backup('bundle-rollback')
            with _BUNDLE_LOCK:
                meta = _bundle_restore(bundle_snapshots_dir, beammp_dir, snapshot_id)
            return {'id': snapshot_id, 'version': meta.get('version'),
                    'restart_required': True, 'reconnect_required': True}
        return bundle_mutation('bundle.rollback', rollback)

    @app.delete('/api/p0/bundle/snapshots/<snapshot_id>')
    def p0_bundle_snapshot_delete(snapshot_id):
        def delete_snapshot():
            if not _BUNDLE_ID_RE.fullmatch(snapshot_id):
                raise ValueError('Invalid snapshot id')
            with _BUNDLE_LOCK:
                _bundle_snapshot_meta(bundle_snapshots_dir, snapshot_id)
                target = os.path.join(bundle_snapshots_dir, snapshot_id)
                shutil.rmtree(target)
            return {'id': snapshot_id}
        return bundle_mutation('bundle.delete', delete_snapshot)

    def p0_endpoint(fn=None, *, admin=False, mutate=False, do_ingest=True, requires_history=False):
        if fn is None:
            return lambda endpoint: p0_endpoint(endpoint, admin=admin, mutate=mutate,
                                                do_ingest=do_ingest,
                                                requires_history=requires_history)
        def wrapped(*args, **kwargs):
            denied = guard(admin=admin, mutate=mutate)
            if denied:
                if request.method == 'POST' and request.path in (
                        '/api/p0/crash/scan', '/api/p0/mods/integrity/baseline'):
                    try:
                        with _DB_LOCK, _connect(db_path) as conn:
                            _audit(conn, session.get('user', ''),
                                   'crash.scan' if request.path.endswith('/crash/scan')
                                   else 'mods.integrity.baseline',
                                   {'result': 'denied', 'role': user_role(session.get('user', ''))})
                    except Exception:
                        app.logger.exception('Failed to audit denied diagnostics mutation')
                return denied
            history_enabled = True
            if requires_history or do_ingest:
                history_enabled = history_module_enabled()
            if requires_history and not history_enabled:
                return jsonify({'success': False, 'error': 'History module is disabled',
                                'code': 'module_disabled'}), 409
            if do_ingest and history_enabled:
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

    def safe_crash_detail(value):
        value = re.sub(r'[\x00-\x1f\x7f]', ' ', str(value))
        value = re.sub(r'(?i)(authkey|password|token|secret)\s*[=:]\s*[^\s,;]+', r'\1=[redacted]', value)
        value = re.sub(r'\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b', '[address]', value)
        return value[:240]

    def safe_snapshot_line(value):
        value = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', ' ', str(value))
        value = re.sub(r'(?i)(authkey|password|token|secret)\s*[=:]\s*[^\s,;]+', r'\1=[redacted]', value)
        return re.sub(r'\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b', '[address]', value)

    def crash_process_state():
        try:
            value = process_state() if callable(process_state) else {'running': None, 'pid': None}
        except Exception:
            value = {'running': None, 'pid': None}
        if not isinstance(value, dict):
            value = {}
        return {'running': value.get('running') is True,
                'pid': value.get('pid') if isinstance(value.get('pid'), int) else None}

    def scan_crashes():
        if not _CRASH_SCAN_LOCK.acquire(blocking=False):
            return {'success': True, 'busy': True, 'health': 'scanning', 'events_added': 0}
        try:
            now = int(time.time())
            log_identity, log_size, lines = None, 0, []
            try:
                stat = os.stat(crash_log_path)
                log_identity = '%s:%s' % (stat.st_dev, stat.st_ino)
                log_size = stat.st_size
                with _connect(db_path) as conn:
                    old_identity = _setting(conn, 'crash_log_identity')
                    old_offset = _number(_setting(conn, 'crash_log_offset', '0'), 0, True) or 0
                start = old_offset if old_identity == log_identity and old_offset <= log_size else max(0, log_size - 4 * 1024 * 1024)
                # Bound work even if the log grows substantially between scans.
                start = max(start, log_size - 8 * 1024 * 1024)
                with open(crash_log_path, 'rb') as source:
                    source.seek(start)
                    raw = source.read()
                lines = raw.decode('utf-8', 'replace').splitlines()[-20000:]
            except OSError:
                pass
            found = {}
            for line in lines:
                text = line.strip()
                if not text:
                    continue
                for marker, pattern in _CRASH_MARKERS:
                    if pattern.search(text):
                        signature = hashlib.sha256((marker + '\0' + text[:1000]).encode('utf-8', 'replace')).hexdigest()[:32]
                        found.setdefault(signature, {'signature': signature, 'level': marker,
                                                     'detail': safe_crash_detail(text)})
                        break
            proc = crash_process_state()
            with _connect(db_path) as conn:
                previous_running = _setting(conn, 'crash_process_running')
                previous_pid = _setting(conn, 'crash_process_pid')
            if previous_running == '1' and not proc['running']:
                signature = hashlib.sha256(b'process_stop').hexdigest()[:32]
                found.setdefault(signature, {'signature': signature, 'level': 'process_stop',
                                             'detail': 'BeamMP process stopped'})
            if (previous_running == '1' and proc['running'] and previous_pid
                    and proc['pid'] is not None and previous_pid != str(proc['pid'])):
                signature = hashlib.sha256(('process_restart:' + str(proc['pid'])).encode()).hexdigest()[:32]
                found.setdefault(signature, {'signature': signature, 'level': 'process_restart',
                                             'detail': 'BeamMP process PID changed'})
            added = 0
            snapshot = None
            with _DB_LOCK, _connect(db_path) as conn:
                if log_identity is not None:
                    _set_setting(conn, 'crash_log_identity', log_identity)
                    _set_setting(conn, 'crash_log_offset', log_size)
                _set_setting(conn, 'crash_process_running', '1' if proc['running'] else '0')
                _set_setting(conn, 'crash_process_pid', str(proc['pid']) if proc['pid'] is not None else '')
                cutoff = now - 600
                for item in found.values():
                    exists = conn.execute('SELECT id FROM crash_events WHERE signature=? AND ts>=?',
                                          (item['signature'], cutoff)).fetchone()
                    if exists:
                        continue
                    conn.execute('INSERT INTO crash_events(ts,signature,level,detail,snapshot_dir) VALUES(?,?,?,?,NULL)',
                                 (now, item['signature'], item['level'], item['detail']))
                    added += 1
                recent = [dict(row) for row in conn.execute(
                    'SELECT id,ts,signature,level,detail,snapshot_dir FROM crash_events WHERE ts>=? ORDER BY ts DESC,id DESC LIMIT 100',
                    (cutoff,))]
                loop = len(recent) >= 3
                if loop:
                    newest = recent[0]
                    duplicate_snapshot = conn.execute(
                        'SELECT snapshot_dir FROM crash_events WHERE signature=? AND ts>=? AND snapshot_dir IS NOT NULL LIMIT 1',
                        (newest['signature'], cutoff)).fetchone()
                    if not duplicate_snapshot:
                        stamp = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(now))
                        target = os.path.join(snapshots_dir, stamp)
                        suffix = 1
                        while os.path.exists(target):
                            target = os.path.join(snapshots_dir, stamp + '-' + str(suffix))
                            suffix += 1
                        os.makedirs(target, exist_ok=False)
                        snapshot_files = {
                            'ServerConfig.toml': os.path.join(beammp_dir, 'ServerConfig.toml'),
                            'settings.txt': events_settings_path,
                            'modules.json': os.path.join(beammp_dir, 'Resources', 'Server', 'KunetskaEvents', 'modules.json'),
                        }
                        for dest_name, source_path in snapshot_files.items():
                            try:
                                if os.path.isfile(source_path) and os.path.getsize(source_path) <= 2 * 1024 * 1024:
                                    with open(source_path, 'r', encoding='utf-8', errors='replace') as source:
                                        content = source.read(2 * 1024 * 1024)
                                    content = re.sub(r'(?im)^\s*([^#\n]*(?:authkey|password|token|secret)[^=\n]*=)\s*.*$',
                                                     r'\1 [redacted]', content)
                                    content = re.sub(r'(?i)([\"\']?(?:authkey|password|token|secret)[\"\']?\s*:\s*)[\"\'][^\"\']*[\"\']',
                                                     r'\1\"[redacted]\"', content)
                                    with open(os.path.join(target, dest_name), 'w', encoding='utf-8') as output:
                                        output.write(content)
                            except OSError:
                                continue
                        try:
                            manifest, _total = _scan_manifest(beammp_dir)
                            with open(os.path.join(target, 'client_mod_manifest.json'), 'w', encoding='utf-8') as handle:
                                json.dump({'mods': [{'name': row['name'], 'sha256': row['sha256'],
                                                     'size': row['size'], 'status': row['status']}
                                                    for row in manifest]}, handle, ensure_ascii=False)
                        except Exception:
                            app.logger.exception('Crash snapshot client manifest failed')
                        try:
                            with open(os.path.join(target, 'last_300.log'), 'w', encoding='utf-8') as handle:
                                with open(crash_log_path, 'rb') as log_source:
                                    log_source.seek(max(0, os.path.getsize(crash_log_path) - 1024 * 1024))
                                    tail = log_source.read().decode('utf-8', 'replace').splitlines()[-300:]
                                handle.write('\n'.join(safe_snapshot_line(line) for line in tail) + ('\n' if tail else ''))
                        except OSError:
                            pass
                        meta = {'time': now, 'signature': newest['signature'], 'process': proc}
                        with open(os.path.join(target, 'meta.json'), 'w', encoding='utf-8') as handle:
                            json.dump(meta, handle, ensure_ascii=False, separators=(',', ':'))
                        rel_target = os.path.basename(target)
                        conn.execute('UPDATE crash_events SET snapshot_dir=? WHERE id=?',
                                     (rel_target, newest['id']))
                        snapshot = rel_target
                conn.execute('DELETE FROM crash_events WHERE ts<?', (now - 30 * 86400,))
            if loop and added:
                notify('server.crash', {'recent_count': len(recent)})
            return {'success': True, 'busy': False, 'events_added': added,
                    'health': 'crash_loop' if len(recent) >= 3 else 'ok',
                    'recent_count': len(recent), 'snapshot': snapshot}
        finally:
            _CRASH_SCAN_LOCK.release()

    @app.get('/api/p0/crash/events')
    @p0_endpoint(do_ingest=False)
    def p0_crash_events():
        limit = _int_arg('limit', 50, 1, 200)
        with _connect(db_path) as conn:
            rows = [dict(row) for row in conn.execute(
                'SELECT id,ts,signature,level,detail,snapshot_dir FROM crash_events ORDER BY ts DESC,id DESC LIMIT ?',
                (limit,))]
        return jsonify({'success': True, 'events': rows})

    @app.get('/api/p0/crash/snapshots')
    @p0_endpoint(do_ingest=False)
    def p0_crash_snapshots():
        with _connect(db_path) as conn:
            rows = [dict(row) for row in conn.execute(
                'SELECT ts,signature,level,snapshot_dir FROM crash_events '
                'WHERE snapshot_dir IS NOT NULL ORDER BY ts DESC LIMIT 50')]
        return jsonify({'success': True, 'snapshots': rows})

    @app.get('/api/p0/crash/health')
    @p0_endpoint(do_ingest=False)
    def p0_crash_health():
        cutoff = int(time.time()) - 600
        with _connect(db_path) as conn:
            count = conn.execute('SELECT COUNT(*) FROM crash_events WHERE ts>=?', (cutoff,)).fetchone()[0]
            last = conn.execute('SELECT MAX(ts) FROM crash_events WHERE ts>=?', (cutoff,)).fetchone()[0]
        return jsonify({'success': True, 'status': 'crash_loop' if count >= 3 else 'ok',
                        'crash_loop': count >= 3, 'window_seconds': 600,
                        'recent_count': count, 'last_event': last,
                        'process': crash_process_state()})

    @app.post('/api/p0/crash/scan')
    @p0_endpoint(mutate=True, do_ingest=False)
    def p0_crash_scan():
        result = scan_crashes()
        audited('crash.scan', {'events_added': result.get('events_added', 0),
                               'health': result.get('health'), 'busy': result.get('busy', False)})
        return jsonify(result)

    def integrity_report():
        current, _total = _scan_manifest(beammp_dir)
        current_by_name = {item['name']: item for item in current}
        with _connect(db_path) as conn:
            baseline = {row['name']: dict(row) for row in conn.execute(
                'SELECT name,sha256,size,updated_at FROM mod_integrity')}
        names = sorted(set(current_by_name) | set(baseline), key=str.casefold)
        mods = []
        counts = {'ok': 0, 'changed': 0, 'missing': 0, 'unknown': 0}
        for name in names:
            present = current_by_name.get(name)
            expected = baseline.get(name)
            if not present:
                status = 'missing'
                sha = ''
                size = None
            elif not expected:
                status = 'unknown'
                sha = present['sha256'][:12]
                size = present['size']
            elif present['sha256'] != expected['sha256'] or present['size'] != expected['size']:
                status = 'changed'
                sha = present['sha256'][:12]
                size = present['size']
            else:
                status = 'ok'
                sha = present['sha256'][:12]
                size = present['size']
            counts[status] += 1
            mods.append({'name': name, 'sha256': sha,
                         'expected_sha256': expected['sha256'] if expected else '',
                         'size': size, 'expected_size': expected['size'] if expected else None,
                         'status': status, 'updated_at': expected['updated_at'] if expected else None,
                         'mod_status': present['status'] if present else 'missing'})
        return {'success': True, 'total': len(mods), **counts, 'mods': mods}

    @app.get('/api/p0/mods/integrity')
    @p0_endpoint(do_ingest=False)
    def p0_mods_integrity():
        return jsonify(integrity_report())

    @app.post('/api/p0/mods/integrity/baseline')
    @p0_endpoint(admin=True, mutate=True, do_ingest=False)
    def p0_mods_integrity_baseline():
        current, _total = _scan_manifest(beammp_dir)
        now = int(time.time())
        with _DB_LOCK, _connect(db_path) as conn:
            conn.execute('DELETE FROM mod_integrity')
            conn.executemany('INSERT INTO mod_integrity(name,sha256,size,updated_at) VALUES(?,?,?,?)',
                             [(item['name'], item['sha256'], item['size'], now) for item in current])
            _audit(conn, session['user'], 'mods.integrity.baseline',
                   {'count': len(current), 'result': 'updated'})
        return jsonify(integrity_report())

    try:
        _recover_module_transaction(db_path, module_manifest_path)
    except Exception:
        app.logger.exception('Module manifest recovery failed')

    def module_endpoint(fn=None, *, admin=False):
        if fn is None:
            return lambda endpoint: module_endpoint(endpoint, admin=admin)
        def wrapped(*args, **kwargs):
            denied = guard(admin=admin)
            if denied:
                _response, status = denied
                if admin and status == 403 and request.method != 'GET':
                    try:
                        audited(module_audit_action(), {'path': request.path,
                            'role': user_role(session.get('user', '')), 'result': 'denied'})
                    except Exception:
                        app.logger.exception('Failed to audit denied module mutation')
                message = 'Unauthorized' if status == 401 else 'Admin role required'
                return jsonify({'success': False, 'error': message,
                                'code': 'unauthorized' if status == 401 else 'admin_required',
                                'details': {}}), status
            try:
                return fn(*args, **kwargs)
            except _ModuleError as exc:
                audit_module_failure(exc)
                return _module_error_response(exc)
            except ValueError as exc:
                audit_module_failure(exc)
                return jsonify({'success': False, 'error': str(exc), 'code': 'invalid_request', 'details': {}}), 400
            except OSError:
                app.logger.exception('Module manifest write/read failed')
                audit_module_failure('write_failed')
                return jsonify({'success': False, 'error': 'Module manifest I/O failed', 'code': 'write_failed', 'details': {}}), 500
            except Exception as exc:
                app.logger.exception('Module endpoint failed: %s', request.path)
                audit_module_failure(exc)
                return jsonify({'success': False, 'error': 'Internal server error', 'code': 'internal_error', 'details': {}}), 500
        wrapped.__name__ = fn.__name__
        return wrapped

    def module_audit_action():
        path = request.path
        if path.endswith('/bulk'):
            return 'module.bulk'
        if '/presets/' in path and path.endswith('/apply'):
            return 'module.preset.apply'
        if path.endswith('/presets'):
            return 'module.preset.save'
        if path.endswith('/enable'):
            return 'module.enable'
        if path.endswith('/disable'):
            return 'module.disable'
        return 'module.mutation'

    def audit_module_failure(exc):
        if request.method != 'POST':
            return
        try:
            detail = {'path': request.path, 'result': 'rejected',
                      'error': str(exc)[:240]}
            if isinstance(exc, _ModuleError):
                detail['code'] = exc.code
                detail['details'] = exc.details
            audited(module_audit_action(), detail)
        except Exception:
            app.logger.exception('Failed to audit rejected module mutation')

    def read_module_manifest():
        try:
            with open(module_manifest_path, 'rb') as source:
                raw = source.read()
            manifest = json.loads(raw.decode('utf-8'))
        except FileNotFoundError:
            raise _ModuleError('Module manifest not found', 503, 'manifest_error', {'path': module_manifest_path})
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise _ModuleError('Module manifest is invalid JSON', 503, 'manifest_error', {'path': module_manifest_path})
        try:
            by_id = _validate_module_manifest(manifest)
        except _ModuleError as exc:
            if exc.code != 'dependency_cycle':
                exc.status = 503
            raise
        return manifest, by_id, raw, _module_revision(raw)

    def commit_module_flags(flags, action, action_detail):
        with _MODULE_LOCK:
            recovery_status, _journal = _module_recovery(db_path)
            if recovery_status != 'clean':
                raise _ModuleError('Module recovery requires administrator review', 503,
                                   'recovery_required', {'recovery': recovery_status})
            manifest, by_id, old_raw, old_revision = read_module_manifest()
            for module_id, enabled in flags.items():
                if not isinstance(module_id, str) or not _MODULE_ID_RE.fullmatch(module_id):
                    raise _ModuleError('Invalid module ID', 400, 'invalid_id', {'id': module_id})
                if module_id not in by_id:
                    raise _ModuleError('Unknown module ID', 404, 'module_not_found', {'id': module_id})
                if not isinstance(enabled, bool):
                    raise _ModuleError('enabled must be boolean', 400, 'invalid_request', {'id': module_id})
                if module_id == 'core' and not enabled:
                    raise _ModuleError('core cannot be disabled', 400, 'core_required', {'id': 'core'})
                if not enabled and not by_id[module_id].get('optional', False):
                    raise _ModuleError('Module is always enabled', 400, 'module_not_optional',
                                       {'id': module_id})
            proposed = json.loads(json.dumps(manifest))
            proposed_by_id = {item['id']: item for item in proposed['modules']}
            changed = []
            for module_id, enabled in flags.items():
                if proposed_by_id[module_id]['enabled'] != enabled:
                    proposed_by_id[module_id]['enabled'] = enabled
                    changed.append(module_id)
            next_by_id = _validate_module_manifest(proposed)
            for module_id, enabled in flags.items():
                if enabled:
                    for req in next_by_id[module_id]['requires']:
                        dependency = next_by_id[req['id']]
                        if not dependency['enabled']:
                            raise _ModuleError('Dependency is disabled; enable it explicitly first', 409,
                                'dependency_missing', {'module': module_id, 'required': req['id']})
                        if not _module_range_matches(dependency['version'], req['version']):
                            raise _ModuleError('Dependency version does not satisfy range', 409,
                                'version_mismatch', {'module': module_id, 'required': req['id'],
                                                     'range': req['version'], 'found': dependency['version']})
                else:
                    dependents = [item['id'] for item in proposed['modules'] if item['enabled'] and
                                  any(req['id'] == module_id for req in item['requires'])]
                    if dependents:
                        raise _ModuleError('Enabled modules require this module', 409, 'required_by_enabled',
                                           {'module': module_id, 'dependents': dependents})
            _module_preflight(next_by_id)
            # Dashboard-only modules apply immediately; only modules with a
            # launch-time restart policy leave the server restart pending.
            server_restart_changed = [module_id for module_id in changed
                                      if by_id[module_id].get('restart_policy') != 'dashboard_reload']
            new_raw = (json.dumps(proposed, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
            new_revision = _module_revision(new_raw)
            if changed:
                journal = {'status': 'prepared', 'old_revision': old_revision,
                           'new_revision': new_revision, 'ids': changed,
                           'started_at': int(time.time()), 'actor': session.get('user', '')}
                with _DB_LOCK, _connect(db_path) as conn:
                    _set_setting(conn, 'modules_recovery_status', 'prepared')
                    _set_setting(conn, 'modules_recovery_journal', json.dumps(journal, separators=(',', ':')))
                try:
                    _module_atomic_write(module_manifest_path, new_raw.decode('utf-8'))
                    _module_write_runtime(module_manifest_path, proposed)
                except Exception:
                    try:
                        _module_atomic_write(module_manifest_path, old_raw.decode('utf-8'))
                        _module_write_runtime(module_manifest_path, manifest)
                    except Exception:
                        with _DB_LOCK, _connect(db_path) as conn:
                            _set_setting(conn, 'modules_recovery_status', 'recovery_required')
                        raise _ModuleError('Module/runtime write failed and rollback needs review', 500,
                                           'recovery_required', {'manifest_revision': old_revision})
                    with _DB_LOCK, _connect(db_path) as conn:
                        _set_setting(conn, 'modules_recovery_status', 'clean')
                        _set_setting(conn, 'modules_recovery_journal', '')
                    raise
            try:
                with _DB_LOCK, _connect(db_path) as conn:
                    if changed:
                        if server_restart_changed:
                            _set_setting(conn, 'modules_pending_restart', '1')
                            _set_setting(conn, 'modules_applied_revision', old_revision)
                        _set_setting(conn, 'modules_recovery_status', 'clean')
                        _set_setting(conn, 'modules_recovery_journal', '')
                    _audit(conn, session.get('user', ''), action, dict(action_detail, changed=changed,
                        old_revision=old_revision, revision=new_revision, result='committed'))
            except Exception:
                if changed:
                    try:
                        _module_atomic_write(module_manifest_path, old_raw.decode('utf-8'))
                        _module_write_runtime(module_manifest_path, manifest)
                    except Exception:
                        with _DB_LOCK, _connect(db_path) as conn:
                            _set_setting(conn, 'modules_recovery_status', 'recovery_required')
                        raise _ModuleError('Module transaction rollback needs review', 500,
                                           'recovery_required', {'manifest_revision': old_revision})
                    with _DB_LOCK, _connect(db_path) as conn:
                        _set_setting(conn, 'modules_recovery_status', 'clean')
                        _set_setting(conn, 'modules_recovery_journal', '')
                raise
            pending_restart = _module_pending(db_path)
            return {'success': True, 'revision': new_revision if changed else old_revision,
                    'changed': changed, 'pending_restart': pending_restart,
                    'server_restart_required': pending_restart,
                    'client_bundle_changed': False, 'reconnect_required': False,
                    'modules': proposed['modules']}

    @app.get('/api/p0/modules')
    @module_endpoint
    def p0_modules():
        manifest, by_id, raw, revision = read_module_manifest()
        pending = _module_pending(db_path)
        modules = [_module_describe(manifest, by_id, item['id'], pending) for item in manifest['modules']]
        dependency_errors = []
        try:
            _module_preflight(by_id)
        except _ModuleError as exc:
            dependency_errors.append({'code': exc.code, 'error': str(exc), 'details': exc.details})
        return jsonify({'success': True, 'registry': manifest, 'modules': modules,
                        'flags': {item['id']: item['enabled'] for item in modules},
                        'health': 'pending_restart' if pending else ('degraded' if dependency_errors else 'ok'),
                        'health_errors': dependency_errors, 'revision': revision,
                        'pending_restart': pending})

    @app.get('/api/p0/modules/<module_id>')
    @module_endpoint
    def p0_module_detail(module_id):
        if not _MODULE_ID_RE.fullmatch(module_id):
            raise _ModuleError('Invalid module ID', 400, 'invalid_id', {'id': module_id})
        manifest, by_id, _raw, revision = read_module_manifest()
        if module_id not in by_id:
            raise _ModuleError('Unknown module ID', 404, 'module_not_found', {'id': module_id})
        module = _module_describe(manifest, by_id, module_id, _module_pending(db_path))
        return jsonify({'success': True, 'module': module, 'dependencies': module['requires'],
                        'dependents': module['dependents'], 'revision': revision})

    @app.post('/api/p0/modules/<module_id>/enable')
    @module_endpoint(admin=True)
    def p0_module_enable(module_id):
        result = commit_module_flags({module_id: True}, 'module.enable', {'ids': [module_id]})
        return jsonify(result)

    @app.post('/api/p0/modules/<module_id>/disable')
    @module_endpoint(admin=True)
    def p0_module_disable(module_id):
        result = commit_module_flags({module_id: False}, 'module.disable', {'ids': [module_id]})
        return jsonify(result)

    @app.post('/api/p0/modules/bulk')
    @module_endpoint(admin=True)
    def p0_modules_bulk():
        data = _json_body()
        action = data.get('action')
        ids = data.get('ids')
        if action not in ('enable', 'disable') or not isinstance(ids, list) or not ids:
            raise _ModuleError('action and non-empty ids are required', 400, 'invalid_request')
        if len(ids) > 32 or any(not isinstance(item, str) for item in ids):
            raise _ModuleError('Invalid or duplicate module IDs', 400, 'invalid_request')
        if len(set(ids)) != len(ids):
            raise _ModuleError('Invalid or duplicate module IDs', 400, 'invalid_request')
        result = commit_module_flags({module_id: action == 'enable' for module_id in ids},
                                     'module.bulk', {'ids': ids, 'action': action})
        return jsonify(result)

    @app.get('/api/p0/modules/presets')
    @module_endpoint
    def p0_module_presets():
        with _connect(db_path) as conn:
            presets = [dict(row) for row in conn.execute(
                'SELECT name,flags,updated_at,updated_by FROM module_presets ORDER BY name')]
        for preset in presets:
            preset['flags'] = json.loads(preset['flags'])
        return jsonify({'success': True, 'presets': presets})

    @app.post('/api/p0/modules/presets')
    @module_endpoint(admin=True)
    def p0_module_preset_save():
        data = _json_body()
        name = data.get('name')
        flags = data.get('flags')
        if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 _-]{0,39}', name) or not isinstance(flags, dict):
            raise _ModuleError('Valid preset name and flags object are required', 400, 'invalid_request')
        manifest, by_id, _raw, _revision = read_module_manifest()
        if len(flags) > len(by_id):
            raise _ModuleError('Preset has too many module flags', 400, 'invalid_request')
        for module_id, enabled in flags.items():
            if (not isinstance(module_id, str) or not _MODULE_ID_RE.fullmatch(module_id)
                    or module_id not in by_id or not isinstance(enabled, bool)):
                raise _ModuleError('Preset contains invalid module flags', 400, 'invalid_request', {'id': module_id})
        if flags.get('core') is False:
            raise _ModuleError('core cannot be disabled', 400, 'core_required', {'id': 'core'})
        for module_id, enabled in flags.items():
            if not enabled and not by_id[module_id].get('optional', False):
                raise _ModuleError('Module is always enabled', 400, 'module_not_optional', {'id': module_id})
        try:
            with _DB_LOCK, _connect(db_path) as conn:
                conn.execute('''INSERT INTO module_presets(name,flags,updated_at,updated_by) VALUES(?,?,?,?)
                    ON CONFLICT(name) DO UPDATE SET flags=excluded.flags,updated_at=excluded.updated_at,updated_by=excluded.updated_by''',
                    (name, json.dumps(flags, separators=(',', ':')), int(time.time()), session['user']))
                _audit(conn, session['user'], 'module.preset.save', {'name': name, 'ids': sorted(flags), 'result': 'saved'})
        except Exception:
            audit_module_failure('preset_save_failed')
            raise
        return jsonify({'success': True, 'name': name, 'flags': flags}), 201

    @app.post('/api/p0/modules/presets/<name>/apply')
    @module_endpoint(admin=True)
    def p0_module_preset_apply(name):
        with _connect(db_path) as conn:
            row = conn.execute('SELECT flags FROM module_presets WHERE name=?', (name,)).fetchone()
        if not row:
            raise _ModuleError('Preset not found', 404, 'preset_not_found', {'name': name})
        flags = json.loads(row['flags'])
        if not isinstance(flags, dict):
            raise _ModuleError('Preset data is invalid', 422, 'preset_invalid', {'name': name})
        result = commit_module_flags(flags, 'module.preset.apply', {'name': name, 'ids': sorted(flags)})
        return jsonify(result)

    @app.get('/api/p0/modules/health')
    @module_endpoint
    def p0_modules_health():
        warnings = []
        try:
            manifest, by_id, _raw, revision = read_module_manifest()
            _module_preflight(by_id)
            status, errors = ('pending_restart' if _module_pending(db_path) else 'ok'), []
        except _ModuleError as exc:
            try:
                manifest, by_id, _raw, revision = read_module_manifest()
            except _ModuleError:
                revision = None
            status = 'degraded' if exc.code in ('dependency_missing', 'version_mismatch') else 'manifest_error'
            errors = [{'code': exc.code, 'error': str(exc), 'details': exc.details}]
        recovery, journal = _module_recovery(db_path)
        if recovery != 'clean':
            status = 'recovery_required'
        runtime_path = _module_runtime_path(module_manifest_path)
        runtime_missing = not os.path.isfile(runtime_path)
        if runtime_missing:
            warnings.append({'code': 'runtime_projection_missing',
                             'warning': 'modules.runtime отсутствует; сервер считает все модули включёнными.'})
        return jsonify({'success': True, 'status': status, 'revision': revision,
                        'schema_version': 1 if revision else None, 'errors': errors,
                        'warnings': warnings, 'runtime_projection_missing': runtime_missing,
                        'recovery': recovery, 'recovery_journal': journal,
                        'recovery_instruction': ('Проверьте revision manifest и последнюю audit-запись; новые переключения заблокированы.'
                            if recovery != 'clean' else '')})

    @app.get('/api/p0/history')
    @p0_endpoint(requires_history=True)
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

    def analytics_period_arg():
        raw = request.args.get('days', '30')
        if raw not in ('7', '30', '90'):
            raise ValueError('days must be one of 7, 30 or 90')
        return int(raw)

    def analytics_limit_arg():
        raw = request.args.get('limit', '50')
        if not raw or not raw.isdigit() or not 1 <= int(raw) <= 100:
            raise ValueError('limit must be between 1 and 100')
        return int(raw)

    def analytics_data(days, limit=None):
        now = int(time.time())
        since = now - days * 86400
        presence_available = False
        with _connect(db_path) as conn:
            presence_available = _has_presence(conn)
            races = [dict(row) for row in conn.execute('''
                SELECT id,format,started_at,ended_at,reason FROM races
                 WHERE COALESCE(ended_at,started_at)>=? AND COALESCE(ended_at,started_at)<=?
            ''', (since, now))]
            result_rows = [dict(row) for row in conn.execute('''
                SELECT rr.pid,rr.name,rr.place,rr.finish_time,rr.disq,rr.dnf,r.id AS race_id
                  FROM race_results rr JOIN races r ON r.id=rr.race_id
                 WHERE COALESCE(r.ended_at,r.started_at)>=? AND COALESCE(r.ended_at,r.started_at)<=?
            ''', (since, now))]
            participant_rows = [dict(row) for row in conn.execute('''
                SELECT rp.pid,rp.name,r.id AS race_id FROM race_participants rp
                  JOIN races r ON r.id=rp.race_id
                 WHERE COALESCE(r.ended_at,r.started_at)>=? AND COALESCE(r.ended_at,r.started_at)<=?
            ''', (since, now))]
            incident_rows = [dict(row) for row in conn.execute('''
                SELECT i.race_id,i.ts,i.pid,i.name,i.kind FROM incidents i
                  JOIN races r ON r.id=i.race_id
                 WHERE COALESCE(r.ended_at,r.started_at)>=? AND COALESCE(r.ended_at,r.started_at)<=?
            ''', (since, now))]
            presence_rows = []
            retention_sets = {}
            if presence_available:
                presence_rows = [dict(row) for row in conn.execute(
                    'SELECT pid,ts FROM player_presence WHERE ts>=? AND ts<=? ORDER BY pid,ts',
                    (since - 1800, now))]
                for window in (7, 30):
                    prior = {row['pid'] for row in conn.execute(
                        'SELECT DISTINCT pid FROM player_presence WHERE ts>=? AND ts<?',
                        (now - 2 * window * 86400, now - window * 86400))}
                    recent = {row['pid'] for row in conn.execute(
                        'SELECT DISTINCT pid FROM player_presence WHERE ts>=? AND ts<=?',
                        (now - window * 86400, now))}
                    retention_sets[window] = (prior, recent)

        durations = [row['ended_at'] - row['started_at'] for row in races
                     if row['started_at'] is not None and row['ended_at'] is not None
                     and row['ended_at'] > row['started_at']]
        reasons = [str(row['reason'] or '').lower() for row in races]
        finished_count = sum(reason in ('all_finished', 'finished', 'complete', 'completed') for reason in reasons)
        stopped_count = sum(reason in ('stopped', 'stop', 'cancelled', 'canceled') for reason in reasons)
        timeout_count = sum(reason == 'timeout' for reason in reasons)

        unique_players = len(
            {row['pid'] for row in presence_rows if row['ts'] >= since} |
            {row['pid'] for row in participant_rows if row['pid'] is not None} |
            {result['pid'] for result in result_rows if result['pid'] is not None})

        kind_counts = {}
        races_with_incidents = set()
        incidents_by_player = {}
        for incident in incident_rows:
            kind = str(incident.get('kind') or 'unknown').lower()
            kind_counts[kind] = kind_counts.get(kind, 0) + 1
            races_with_incidents.add(incident.get('race_id'))
            pid = incident.get('pid')
            if pid is not None:
                incidents_by_player[pid] = incidents_by_player.get(pid, 0) + 1

        players = {}
        player_races = {}
        for participant in participant_rows:
            pid = participant.get('pid')
            if pid is None:
                continue
            player = players.setdefault(pid, {'pid': pid, 'name': participant.get('name') or str(pid),
                                               'races': 0, 'wins': 0, 'podiums': 0,
                                               'results': 0, 'dnf': 0, 'disq': 0})
            player['name'] = participant.get('name') or player['name']
            player_races.setdefault(pid, set()).add(participant['race_id'])
        for result in result_rows:
            pid = result.get('pid')
            if pid is None:
                continue
            player = players.setdefault(pid, {'pid': pid, 'name': result.get('name') or str(pid),
                                               'races': 0, 'wins': 0, 'podiums': 0,
                                               'results': 0, 'dnf': 0, 'disq': 0})
            player['name'] = result.get('name') or player['name']
            player['results'] += 1
            player_races.setdefault(pid, set()).add(result['race_id'])
            player['dnf'] += int(bool(result.get('dnf')))
            player['disq'] += int(bool(result.get('disq')))
            valid = not result.get('dnf') and not result.get('disq')
            if valid and result.get('place') == 1:
                player['wins'] += 1
            if valid and result.get('place') is not None and 1 <= result['place'] <= 3:
                player['podiums'] += 1
        for player in players.values():
            player['races'] = len(player_races.get(player['pid'], set()))
            player['win_rate'] = round(player['wins'] / player['races'], 4) if player['races'] else 0
            player['podium_rate'] = (round(player['podiums'] / player['races'], 4)
                                     if player['races'] else 0)
            player['incidents'] = incidents_by_player.get(player['pid'], 0)
            player['incident_rate'] = (round(player['incidents'] / player['races'], 4)
                                       if player['races'] else 0)
            player['incident_context'] = ('Записей: %d · заездов: %d · доля: %d%%' %
                                          (player['incidents'], player['races'],
                                           round(player['incident_rate'] * 100)))

        formats = {}
        for race in races:
            key = str(race.get('format') or 'unknown').lower()
            formats.setdefault(key, {'format': key, 'races': 0, 'finish_times': []})['races'] += 1
        race_formats = {race['id']: str(race.get('format') or 'unknown').lower() for race in races}
        for result in result_rows:
            duration = result.get('finish_time')
            if (duration is not None and duration > 0 and not result.get('dnf') and not result.get('disq')
                    and result['race_id'] in race_formats):
                formats[race_formats[result['race_id']]]['finish_times'].append(duration)
        format_stats = []
        for item in formats.values():
            times = item.pop('finish_times')
            item['average_finish_time'] = round(sum(times) / len(times), 3) if times else None
            format_stats.append(item)
        format_stats.sort(key=lambda item: item['format'])

        # player_presence records observations, not explicit join/leave labels.
        # Group observations into inferred sessions separated by a 30-minute gap.
        grouped = {}
        for row in presence_rows:
            grouped.setdefault(row['pid'], []).append(row['ts'])
        session_count, session_durations = 0, []
        for stamps in grouped.values():
            cluster = []
            for stamp in stamps:
                if cluster and stamp - cluster[-1] > 1800:
                    if cluster[-1] >= since:
                        session_count += 1
                        if len(cluster) > 1:
                            session_durations.append(cluster[-1] - cluster[0])
                    cluster = []
                cluster.append(stamp)
            if cluster and cluster[-1] >= since:
                session_count += 1
                if len(cluster) > 1:
                    session_durations.append(cluster[-1] - cluster[0])

        retention = {}
        for window in (7, 30):
            if presence_available:
                prior, recent = retention_sets[window]
                retained = len(prior & recent)
                retention[str(window)] = {'players': retained, 'cohort': len(prior),
                                          'rate': round(retained / len(prior), 4) if prior else None}
            else:
                retention[str(window)] = None

        denominator = len(result_rows)
        dnf_count = sum(bool(row.get('dnf')) for row in result_rows)
        dq_count = sum(bool(row.get('disq')) for row in result_rows)
        bad_results = sum(bool(row.get('dnf')) or bool(row.get('disq')) for row in result_rows)
        return {
            'success': True, 'days': days, 'since': since, 'until': now,
            'races': {'total': len(races), 'finished': finished_count, 'stopped': stopped_count,
                      'timeout': timeout_count, 'average_duration_seconds':
                      round(sum(durations) / len(durations), 2) if durations else None},
            'players': {'unique': unique_players},
            'sessions': {'count': session_count,
                         'average_length_seconds': round(sum(session_durations) / len(session_durations), 2)
                         if session_durations else None},
            'retention': retention,
            'incidents': {'total': len(incident_rows),
                          'per_race': round(len(incident_rows) / len(races), 3) if races else None,
                          'by_kind': [{'kind': kind, 'count': count} for kind, count in
                                      sorted(kind_counts.items(), key=lambda item: (-item[1], item[0]))],
                          'clean_races': sum(race['id'] not in races_with_incidents for race in races)},
            'results': {'total': denominator, 'dnf': dnf_count, 'dq': dq_count,
                        'dnf_rate': round(dnf_count / denominator, 4) if denominator else None,
                        'dq_rate': round(dq_count / denominator, 4) if denominator else None,
                        'dnf_dq_rate': round(bad_results / denominator, 4) if denominator else None},
            'formats': format_stats,
            'players_list': sorted(players.values(), key=lambda item: (-item['wins'], -item['podiums'],
                                                                       -item['races'], item['name'].lower()))[:limit]
            if limit is not None else sorted(players.values(), key=lambda item: (-item['wins'], -item['podiums'],
                                                                                 -item['races'], item['name'].lower())),
            'leaders': {
                'wins': sorted(players.values(), key=lambda item: (-item['wins'], -item['races'], item['name'].lower()))[:10],
                'podiums': sorted(players.values(), key=lambda item: (-item['podiums'], -item['races'], item['name'].lower()))[:10],
                'incidents': sorted((item for item in players.values() if item['incidents']),
                                    key=lambda item: (-item['incidents'], -item['incident_rate'],
                                                      -item['races'], item['name'].lower()))[:10]
            },
            'limitations': [
                'Период определяется по времени завершения заезда (ended_at), иначе по started_at.',
                'Уникальные игроки — объединение player_presence, race_participants и race_results за период.',
                'Сессии — кластеры наблюдений player_presence с разрывом не больше 30 минут; средняя длина считается только по кластерам минимум с двумя наблюдениями.',
                'Retention 7 и 30 дней считается от текущего момента в окнах фиксированной длины и не зависит от выбранного периода; нужна player_presence.',
                'Win rate и podium rate — доля побед и подиумов от числа заездов игрока; DNF/DQ rate — по строкам race_results, участники без результата не входят в знаменатель.',
                'Среднее время заезда — по записям, где ended_at больше started_at; среднее время финиша — по валидным положительным finish_time.',
                'Инциденты учитываются только для заездов выбранного периода с заполненным race_id.',
                'Статусы заездов классифицируются по races.reason; пустые и неизвестные причины не входят в finished/stopped/timeout.'
            ] + ([] if presence_available else ['Таблица player_presence недоступна; уникальные игроки взяты из участников и результатов, сессии и retention не рассчитывались.'])
        }

    @app.get('/api/p0/analytics/summary')
    @p0_endpoint(requires_history=True)
    def p0_analytics_summary():
        days = analytics_period_arg()
        return jsonify(analytics_data(days, 10))

    @app.get('/api/p0/analytics/players')
    @p0_endpoint(requires_history=True)
    def p0_analytics_players():
        days = analytics_period_arg()
        limit = analytics_limit_arg()
        data = analytics_data(days, limit)
        return jsonify({'success': True, 'days': days, 'limit': limit,
                        'players': data['players_list'], 'leaders': data['leaders'],
                        'limitations': data['limitations']})

    race_preset_fields = frozenset({
        'race_format', 'checkpoints_enabled', 'repair_mode', 'collision_mode',
        'collision_both', 'dnf_broken', 'free_mech_repair', 'auto_dnf_delay',
        'balance_enabled', 'powerup_mode',
        'ready_check_enabled',
        'cut_mode', 'cut_penalty_sec', 'cut_limit',
        'drag_mode', 'drag_penalty_sec', 'drag_limit', 'ring_laps',
        'reset_limit',
        'finish_timeout_sec', 'countdown_sec', 'finish_radius', 'random_start',
        'bomzh_filter', 'sabotage_target', 'enabled_mods', 'enabled_vanilla',
        'vehicle_classes', 'transmissions', 'min_power_hp', 'max_power_hp',
    })

    def calendar_online_count():
        """Fresh online player count for opt-in calendar auto-start.

        Unknown or unusable data counts as zero so the event waits instead of
        starting on a stale players snapshot.
        """
        if online_count is None:
            return 0
        try:
            value = online_count()
        except Exception:
            return 0
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return 0
        return value

    def calendar_phase():
        try:
            with open(events_state_path, 'r', encoding='utf-8') as source:
                state = json.load(source)
            return state.get('phase') if isinstance(state, dict) else None
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return None

    def calendar_state_signature():
        try:
            stat = os.stat(events_state_path)
            return (stat.st_mtime_ns, stat.st_size)
        except OSError:
            return None

    def clear_calendar_start_pending():
        global _CALENDAR_START_PENDING_UNTIL, _CALENDAR_START_PENDING_SIGNATURE
        _CALENDAR_START_PENDING_UNTIL = 0
        _CALENDAR_START_PENDING_SIGNATURE = None

    def calendar_start_is_pending(now=None):
        global _CALENDAR_START_PENDING_UNTIL, _CALENDAR_START_PENDING_SIGNATURE
        now = int(time.time()) if now is None else int(now)
        if not _CALENDAR_START_PENDING_UNTIL:
            return False
        if _CALENDAR_START_PENDING_UNTIL <= now:
            clear_calendar_start_pending()
            return False
        phase = calendar_phase()
        if phase not in ('idle', 'finished'):
            clear_calendar_start_pending()
            return False
        # The queued start may already have run (including a very short race
        # that started and stopped between polls). A phase change or a rewrite
        # of state.json while the phase is idle/finished means the pending
        # transition has completed, so the queue flag must not keep rejecting
        # Race now / calendar starts for the full two-minute window.
        signature = _CALENDAR_START_PENDING_SIGNATURE
        if isinstance(signature, tuple) and len(signature) == 2:
            baseline_phase, baseline_stat = signature
            if baseline_phase is not None and phase is not None and phase != baseline_phase:
                clear_calendar_start_pending()
                return False
            current_stat = calendar_state_signature()
            if baseline_stat is not None and current_stat is not None and current_stat != baseline_stat:
                clear_calendar_start_pending()
                return False
        return True

    def calendar_apply_and_start(config, preset_id=None):
        global _CALENDAR_START_PENDING_UNTIL, _CALENDAR_START_PENDING_SIGNATURE
        if apply_race_preset_config is None or start_event_action is None:
            return {'success': False, 'error': 'Race start is unavailable'}, 503
        result, status = apply_race_preset_config(config)
        if status >= 400:
            return {'success': False, 'error': (result or {}).get('error', 'Preset apply failed')}, status
        applied_config = result.get('config', config) if isinstance(result, dict) else config
        # Derby is a race format now: one start action covers every format and
        # the plugin picks the mode from race_format.
        action = 'start_race'
        start_result, start_status = start_event_action(action)
        if start_status >= 400:
            return {'success': False, 'error': (start_result or {}).get('error', 'Race start failed'),
                    'applied': True, 'config': applied_config}, start_status
        _CALENDAR_START_PENDING_UNTIL = int(time.time()) + 120
        _CALENDAR_START_PENDING_SIGNATURE = (calendar_phase(), calendar_state_signature())
        return {'success': True, 'queued': True, 'action': action,
                'preset_id': preset_id, 'config': applied_config}, start_status

    def calendar_config_for_event(event):
        if (event.get('kind') or 'race') != 'race':
            raise ValueError('Only race calendar events have a race config')
        if event.get('preset_id') is not None:
            with _connect(db_path) as conn:
                preset = conn.execute('SELECT config FROM race_presets WHERE id=?',
                                      (event['preset_id'],)).fetchone()
            if not preset:
                raise LookupError('Selected race preset no longer exists')
            try:
                config = json.loads(preset['config'])
            except (TypeError, json.JSONDecodeError):
                raise ValueError('Race preset config is invalid')
            if not isinstance(config, dict) or set(config) - race_preset_fields:
                raise ValueError('Race preset config is invalid')
        else:
            config = {'race_format': event['format']}
        # Calendar's format is the event's mode contract; keep it authoritative
        # if a preset was edited after the calendar entry was created.
        config = dict(config)
        config['race_format'] = event['format']
        return config

    def calendar_start_event(event, username, source):
        kind = event.get('kind') or 'race'
        action_name = 'calendar.' + ('run' if source == 'manual' else 'start')
        if kind != 'race':
            # Informational events never touch the race pipeline or its phase
            # checks; they only flip to started and optionally announce.
            with _DB_LOCK, _connect(db_path) as conn:
                conn.execute("UPDATE race_events SET status='started',started_at=?,error=NULL WHERE id=?",
                             (int(time.time()), event['id']))
            announce_min = _number(event.get('announce_min'), 0, True) or 0
            should_announce = (source == 'manual' or
                               (source == 'scheduler' and announce_min == 0))
            announced = False
            announce_error = None
            if should_announce and announce_event:
                try:
                    announce_event(event)
                    announced = True
                except Exception as exc:
                    announce_error = str(exc)[:200]
            with _DB_LOCK, _connect(db_path) as conn:
                if announce_error:
                    _audit(conn, username, 'calendar.announce_error',
                           {'id': event['id'], 'error': announce_error})
                detail = {'id': event['id'], 'result': 'started', 'kind': kind,
                          'announced': announced}
                if announce_error:
                    detail['error'] = announce_error
                _audit(conn, username, action_name, detail)
            return {'success': True, 'kind': kind, 'started': True,
                    'announced': announced}, 200
        if calendar_start_is_pending():
            message = 'A race start is already queued'
            with _DB_LOCK, _connect(db_path) as conn:
                _audit(conn, username, 'calendar.' + ('run' if source == 'manual' else 'start'),
                       {'id': event['id'], 'result': 'busy', 'error': message})
            return {'success': False, 'error': message}, 409
        phase = calendar_phase()
        if phase not in ('idle', 'finished'):
            message = 'A race is already active (phase: %s)' % (phase or 'unknown')
            with _DB_LOCK, _connect(db_path) as conn:
                _audit(conn, username, 'calendar.' + ('run' if source == 'manual' else 'start'),
                       {'id': event['id'], 'result': 'busy', 'phase': phase})
            return {'success': False, 'error': message}, 409
        try:
            config = calendar_config_for_event(event)
        except LookupError as exc:
            with _DB_LOCK, _connect(db_path) as conn:
                conn.execute("UPDATE race_events SET status='error',error=? WHERE id=?",
                             (str(exc)[:300], event['id']))
                _audit(conn, username, 'calendar.error', {'id': event['id'], 'error': str(exc)[:200]})
            return {'success': False, 'error': str(exc)}, 404
        except ValueError as exc:
            with _DB_LOCK, _connect(db_path) as conn:
                conn.execute("UPDATE race_events SET status='error',error=? WHERE id=?",
                             (str(exc)[:300], event['id']))
                _audit(conn, username, 'calendar.error', {'id': event['id'], 'error': str(exc)[:200]})
            return {'success': False, 'error': str(exc)}, 422
        result, status = calendar_apply_and_start(config, event.get('preset_id'))
        with _DB_LOCK, _connect(db_path) as conn:
            if status < 400:
                conn.execute("UPDATE race_events SET status='started',started_at=COALESCE(started_at,?),error=NULL WHERE id=?",
                             (int(time.time()), event['id']))
            else:
                conn.execute("UPDATE race_events SET status='error',error=? WHERE id=?",
                             (str(result.get('error', 'Race start failed'))[:300], event['id']))
            _audit(conn, username, 'calendar.' + ('run' if source == 'manual' else 'start'),
                   {'id': event['id'], 'result': 'started' if status < 400 else 'error',
                    'action': result.get('action'), 'error': result.get('error'),
                    'auto': bool(event.get('auto_start'))})
        return result, status

    @app.get('/api/p0/presets')
    @p0_endpoint
    def p0_race_presets():
        with _connect(db_path) as conn:
            rows = [dict(row) for row in conn.execute(
                'SELECT id,name,config,updated_at,updated_by FROM race_presets ORDER BY name')]
        for row in rows:
            try:
                row['config'] = json.loads(row['config'])
            except (TypeError, json.JSONDecodeError):
                row['config'] = {}
        return jsonify({'success': True, 'presets': rows})

    @app.post('/api/p0/presets')
    @p0_endpoint(mutate=True)
    def p0_race_preset_save():
        data = _json_body()
        name = data.get('name')
        config = data.get('config')
        if (not isinstance(name, str) or not name.strip() or len(name.strip()) > 80
                or any(ord(ch) < 32 or ord(ch) == 127 for ch in name)):
            raise ValueError('A preset name of 1–80 characters is required')
        if not isinstance(config, dict) or not config:
            raise ValueError('A config object is required')
        unknown = set(config) - race_preset_fields
        if unknown:
            raise ValueError('Unsupported preset config field: ' + ', '.join(sorted(unknown)))
        if 'reset_limit' in config:
            reset_limit = config['reset_limit']
            if isinstance(reset_limit, bool):
                reset_limit = 2
            elif isinstance(reset_limit, float) and reset_limit.is_integer():
                reset_limit = int(reset_limit)
            if not isinstance(reset_limit, int) or reset_limit not in (0, 1, 2, 3, 5):
                reset_limit = 2
            config['reset_limit'] = reset_limit
        if 'race_format' in config and config['race_format'] not in _CALENDAR_FORMATS:
            raise ValueError('race_format must be one of: ' + ', '.join(_CALENDAR_FORMATS))
        for key in ('cut_mode', 'drag_mode'):
            if key in config and config[key] not in ('off', 'penalty', 'disq'):
                raise ValueError(f'{key} must be one of: off, penalty, disq')
        for key, low, high in (
                ('cut_penalty_sec', 5, 60), ('cut_limit', 0, 10),
                ('drag_penalty_sec', 5, 120), ('drag_limit', 0, 10),
                ('ring_laps', 2, 5)):
            if key in config and (isinstance(config[key], bool)
                                  or not isinstance(config[key], int)
                                  or not low <= config[key] <= high):
                raise ValueError(f'{key} must be an integer between {low} and {high}')
        for key in ('enabled_mods', 'enabled_vanilla', 'vehicle_classes', 'transmissions'):
            if key in config and (not isinstance(config[key], list)
                                  or any(not isinstance(item, str) for item in config[key])):
                raise ValueError(f'{key} must be a list of strings')
        for key in ('checkpoints_enabled', 'collision_both', 'dnf_broken', 'balance_enabled',
                    'random_start', 'bomzh_filter', 'ready_check_enabled',
                    'free_mech_repair'):
            if key in config and not isinstance(config[key], bool):
                raise ValueError(f'{key} must be boolean')
        if 'auto_dnf_delay' in config:
            delay = config['auto_dnf_delay']
            if not isinstance(delay, str) or delay not in ('0', '5', '10', '15', 'off'):
                raise ValueError('auto_dnf_delay must be one of: 0, 5, 10, 15, off')
        for key in ('finish_timeout_sec', 'countdown_sec', 'finish_radius',
                    'min_power_hp', 'max_power_hp'):
            if key in config and (isinstance(config[key], bool) or not isinstance(config[key], int)):
                raise ValueError(f'{key} must be an integer')
        clean_config = {key: config[key] for key in race_preset_fields if key in config}
        now = int(time.time())
        username = session['user']
        with _DB_LOCK, _connect(db_path) as conn:
            existing = conn.execute('SELECT id,created_at,created_by FROM race_presets WHERE name=?',
                                    (name.strip(),)).fetchone()
            conn.execute('''INSERT INTO race_presets(name,config,created_at,updated_at,created_by,updated_by)
                VALUES(?,?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET
                config=excluded.config,updated_at=excluded.updated_at,updated_by=excluded.updated_by''',
                (name.strip(), json.dumps(clean_config, ensure_ascii=False, separators=(',', ':')),
                 now, now, username, username))
            row = conn.execute('''SELECT id,name,config,created_at,updated_at,created_by,updated_by
                                  FROM race_presets WHERE name=?''', (name.strip(),)).fetchone()
            _audit(conn, username, 'race.preset.save', {'id': row['id'], 'name': row['name']})
        result = dict(row)
        result['config'] = json.loads(result['config'])
        return jsonify({'success': True, 'preset': result}), (200 if existing else 201)

    @app.delete('/api/p0/presets/<int:preset_id>')
    @p0_endpoint(admin=True, mutate=True)
    def p0_race_preset_delete(preset_id):
        with _DB_LOCK, _connect(db_path) as conn:
            row = conn.execute('SELECT name FROM race_presets WHERE id=?', (preset_id,)).fetchone()
            if not row:
                return _response_error('Preset not found', 404)
            conn.execute('DELETE FROM race_presets WHERE id=?', (preset_id,))
            _audit(conn, session['user'], 'race.preset.delete', {'id': preset_id, 'name': row['name']})
        return jsonify({'success': True, 'id': preset_id})

    @app.post('/api/p0/presets/<int:preset_id>/apply')
    @p0_endpoint(mutate=True)
    def p0_race_preset_apply(preset_id):
        if apply_race_preset_config is None:
            return _response_error('Race preset apply is unavailable', 503)
        data = _json_body()
        with _connect(db_path) as conn:
            row = conn.execute('SELECT name,config FROM race_presets WHERE id=?', (preset_id,)).fetchone()
        if not row:
            return _response_error('Preset not found', 404)
        try:
            config = json.loads(row['config'])
        except (TypeError, json.JSONDecodeError):
            return _response_error('Preset config is invalid', 422)
        if not isinstance(config, dict) or set(config) - race_preset_fields:
            return _response_error('Preset config is invalid', 422)
        result, status = apply_race_preset_config(config)
        with _DB_LOCK, _connect(db_path) as conn:
            _audit(conn, session['user'], 'race.preset.apply', {
                'id': preset_id, 'name': row['name'],
                'result': 'applied' if status < 400 else 'failed',
            })
        if status >= 400:
            message = result.get('error', 'Preset apply failed') if isinstance(result, dict) else 'Preset apply failed'
            return jsonify({'success': False, 'error': message, 'result': result}), status
        return jsonify({'success': True, 'preset': {'id': preset_id, 'name': row['name'],
            'config': config}, 'config': result.get('config', config)}), status

    @app.post('/api/p0/race-now')
    @p0_endpoint(mutate=True)
    def p0_race_now():
        data = _json_body()
        preset_id = data.get('preset_id')
        if preset_id is not None:
            preset_id = _number(preset_id, None, True)
            if preset_id is None or preset_id < 1:
                raise ValueError('preset_id must be a positive integer')
            with _connect(db_path) as conn:
                preset = conn.execute('SELECT name,config FROM race_presets WHERE id=?', (preset_id,)).fetchone()
            if not preset:
                return _response_error('Preset not found', 404)
            try:
                config = json.loads(preset['config'])
            except (TypeError, json.JSONDecodeError):
                return _response_error('Preset config is invalid', 422)
        else:
            config = data.get('config')
        if not isinstance(config, dict) or set(config) - race_preset_fields:
            return _response_error('A valid preset_id or config object is required', 400)
        race_format = config.get('race_format', 'sprint')
        if race_format not in _CALENDAR_FORMATS:
            return _response_error('race_format must be one of: ' + ', '.join(_CALENDAR_FORMATS), 400)
        if not _CALENDAR_RUN_LOCK.acquire(blocking=False):
            result = {'success': False, 'error': 'Another event is being started'}
            with _DB_LOCK, _connect(db_path) as conn:
                _audit(conn, session['user'], 'race.now', {'preset_id': preset_id, 'result': 'busy'})
            return jsonify(result), 409
        try:
            phase = calendar_phase()
            pending_start = calendar_start_is_pending()
            if phase not in ('idle', 'finished') or pending_start:
                result = {'success': False, 'error': ('A race start is already queued' if pending_start else
                    'A race is already active (phase: %s)' % (phase or 'unknown'))}
                with _DB_LOCK, _connect(db_path) as conn:
                    _audit(conn, session['user'], 'race.now', {'preset_id': preset_id, 'result': 'busy', 'phase': phase})
                return jsonify(result), 409
            result, status = calendar_apply_and_start(config, preset_id)
            with _DB_LOCK, _connect(db_path) as conn:
                _audit(conn, session['user'], 'race.now', {'preset_id': preset_id,
                    'format': race_format, 'result': 'queued' if status < 400 else 'failed',
                    'error': result.get('error')})
            return jsonify(result), status
        finally:
            _CALENDAR_RUN_LOCK.release()

    def calendar_record(row):
        item = dict(row)
        item['preset_id'] = int(item['preset_id']) if item.get('preset_id') is not None else None
        item['kind'] = item.get('kind') or 'race'
        description = item.get('description')
        item['description'] = description if isinstance(description, str) else ''
        item['ends_at'] = int(item['ends_at']) if item.get('ends_at') is not None else None
        item['auto_start'] = bool(int(item.get('auto_start') or 0))
        return item

    def _calendar_time(value):
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return None
            try:
                parsed = datetime.fromisoformat(text.replace('Z', '+00:00'))
                return int(parsed.timestamp())
            except ValueError:
                return _number(value, None, True)
        return _number(value, None, True)

    @app.get('/api/p0/calendar')
    @p0_endpoint
    def p0_calendar_list():
        with _connect(db_path) as conn:
            rows = [calendar_record(row) for row in conn.execute(
                'SELECT * FROM race_events ORDER BY starts_at,id')]
        return jsonify({'success': True, 'events': rows})

    @app.post('/api/p0/calendar')
    @p0_endpoint(mutate=True)
    def p0_calendar_create():
        data = _json_body()
        title = _name(data.get('title'))
        starts_at = _calendar_time(data.get('starts_at'))
        raw_ends_at = data.get('ends_at')
        ends_at = None
        if raw_ends_at is not None:
            ends_at = _calendar_time(raw_ends_at)
            if ends_at is None or ends_at <= 0:
                raise ValueError('ends_at must be a valid timestamp or ISO date/time')
        kind = data.get('kind')
        if kind is None:
            kind = 'race'
        raw_description = data.get('description')
        if raw_description is None:
            description = ''
        elif not isinstance(raw_description, str):
            raise ValueError('description must be a string')
        else:
            description = re.sub(r'\s+', ' ', raw_description).strip()
        raw_auto_start = data.get('auto_start', False)
        if isinstance(raw_auto_start, bool):
            auto_start = raw_auto_start
        elif isinstance(raw_auto_start, int) and raw_auto_start in (0, 1):
            auto_start = bool(raw_auto_start)
        else:
            raise ValueError('auto_start must be a boolean')
        announce_min = _number(data.get('announce_min', 0), None, True)
        if not isinstance(kind, str) or kind not in _CALENDAR_KINDS:
            raise ValueError('kind must be one of: ' + ', '.join(_CALENDAR_KINDS))
        if kind != 'race':
            # Auto-start is a race-only option; informational events ignore it
            # the same way they already ignore preset_id and format.
            auto_start = False
        if not title or len(title) > 120:
            raise ValueError('title must be 1–120 characters')
        if starts_at is None or starts_at <= 0:
            raise ValueError('starts_at must be a valid timestamp or ISO date/time')
        if ends_at is not None and ends_at <= starts_at:
            raise ValueError('ends_at must be after starts_at')
        if announce_min is None or announce_min < 0 or announce_min > 10080:
            raise ValueError('announce_min must be between 0 and 10080')
        if len(description) > 500:
            raise ValueError('description must be 500 characters or fewer')
        if kind == 'race':
            preset_id = _number(data.get('preset_id'), None, True)
            event_format = data.get('format')
            if preset_id is not None and preset_id < 1:
                raise ValueError('preset_id must be a positive integer')
            if preset_id is not None:
                with _connect(db_path) as conn:
                    preset = conn.execute('SELECT config FROM race_presets WHERE id=?', (preset_id,)).fetchone()
                if not preset:
                    raise ValueError('Preset not found')
                if event_format is None:
                    try:
                        event_format = json.loads(preset['config']).get('race_format', 'sprint')
                    except (TypeError, json.JSONDecodeError, AttributeError):
                        raise ValueError('Preset config is invalid')
            elif event_format is None:
                raise ValueError('format is required when no preset is selected')
            if event_format is None:
                event_format = 'sprint'
            if event_format not in _CALENDAR_FORMATS:
                raise ValueError('format must be one of: ' + ', '.join(_CALENDAR_FORMATS))
        else:
            # Free roam and custom events are informational: preset/format
            # inputs are ignored and the format mirrors the kind.
            preset_id = None
            event_format = kind

        now = int(time.time())
        with _DB_LOCK, _connect(db_path) as conn:
            cursor = conn.execute('''INSERT INTO race_events
                (title,starts_at,ends_at,preset_id,format,kind,description,status,announce_min,auto_start,created_at,created_by)
                VALUES(?,?,?,?,?,?,?,'pending',?,?,?,?)''',
                (title, starts_at, ends_at, preset_id, event_format, kind, description,
                 announce_min, 1 if auto_start else 0, now, session['user']))
            event_id = cursor.lastrowid
            row = conn.execute('SELECT * FROM race_events WHERE id=?', (event_id,)).fetchone()
            _audit(conn, session['user'], 'calendar.create', {'id': event_id, 'preset_id': preset_id,
                'format': event_format, 'kind': kind, 'description': description,
                'starts_at': starts_at, 'ends_at': ends_at, 'auto_start': auto_start})
        return jsonify({'success': True, 'event': calendar_record(row)}), 201

    @app.delete('/api/p0/calendar/<int:event_id>')
    @p0_endpoint(admin=True, mutate=True)
    def p0_calendar_delete(event_id):
        with _DB_LOCK, _connect(db_path) as conn:
            row = conn.execute('SELECT title,status FROM race_events WHERE id=?', (event_id,)).fetchone()
            if not row:
                return _response_error('Calendar event not found', 404)
            conn.execute('DELETE FROM race_events WHERE id=?', (event_id,))
            conn.execute('DELETE FROM settings WHERE key IN (?,?)',
                         ('calendar_announced:' + str(event_id), 'calendar_wait_players:' + str(event_id)))
            _audit(conn, session['user'], 'calendar.delete', {'id': event_id, 'title': row['title']})
        return jsonify({'success': True, 'id': event_id})

    @app.post('/api/p0/calendar/<int:event_id>/cancel')
    @p0_endpoint(mutate=True)
    def p0_calendar_cancel(event_id):
        with _DB_LOCK, _connect(db_path) as conn:
            row = conn.execute('SELECT status FROM race_events WHERE id=?', (event_id,)).fetchone()
            if not row:
                return _response_error('Calendar event not found', 404)
            if row['status'] != 'pending':
                return _response_error('Only pending calendar events can be cancelled', 409)
            conn.execute("UPDATE race_events SET status='cancelled',error=NULL WHERE id=?", (event_id,))
            conn.execute('DELETE FROM settings WHERE key IN (?,?)',
                         ('calendar_announced:' + str(event_id), 'calendar_wait_players:' + str(event_id)))
            _audit(conn, session['user'], 'calendar.cancel', {'id': event_id})
        return jsonify({'success': True, 'id': event_id, 'status': 'cancelled'})

    @app.post('/api/p0/calendar/<int:event_id>/auto-start')
    @p0_endpoint(mutate=True)
    def p0_calendar_auto_start(event_id):
        data = _json_body()
        if 'auto_start' not in data:
            raise ValueError('auto_start is required')
        raw = data.get('auto_start')
        if isinstance(raw, bool):
            auto_start = raw
        elif isinstance(raw, int) and raw in (0, 1):
            auto_start = bool(raw)
        else:
            raise ValueError('auto_start must be a boolean')
        with _DB_LOCK, _connect(db_path) as conn:
            row = conn.execute('SELECT status,kind FROM race_events WHERE id=?', (event_id,)).fetchone()
            if not row:
                return _response_error('Calendar event not found', 404)
            if (row['kind'] or 'race') != 'race':
                return _response_error('Auto-start is only available for race events', 409)
            if row['status'] != 'pending':
                return _response_error('Only pending calendar events can be changed', 409)
            conn.execute('UPDATE race_events SET auto_start=? WHERE id=?',
                         (1 if auto_start else 0, event_id))
            if auto_start:
                conn.execute('DELETE FROM settings WHERE key=?',
                             ('calendar_wait_players:' + str(event_id),))
            _audit(conn, session['user'], 'calendar.auto_start',
                   {'id': event_id, 'auto_start': auto_start})
        return jsonify({'success': True, 'id': event_id, 'auto_start': auto_start})

    @app.post('/api/p0/calendar/<int:event_id>/finish')
    @p0_endpoint(mutate=True)
    def p0_calendar_finish(event_id):
        with _DB_LOCK, _connect(db_path) as conn:
            row = conn.execute('SELECT status,kind FROM race_events WHERE id=?', (event_id,)).fetchone()
            if not row:
                return _response_error('Calendar event not found', 404)
            if row['status'] != 'started':
                return _response_error('Only started calendar events can be ended', 409)
            conn.execute("UPDATE race_events SET status='ended',error=NULL WHERE id=?", (event_id,))
            _audit(conn, session['user'], 'calendar.finish',
                   {'id': event_id, 'kind': row['kind'] or 'race'})
        return jsonify({'success': True, 'id': event_id, 'status': 'ended'})

    @app.post('/api/p0/calendar/<int:event_id>/run')
    @p0_endpoint(mutate=True)
    def p0_calendar_run_event(event_id):
        # Informational events do not need the race start lock: they must be
        # startable even while a race is being queued or is active.
        with _connect(db_path) as conn:
            probe = conn.execute('SELECT * FROM race_events WHERE id=?', (event_id,)).fetchone()
        if probe is not None:
            probe_event = calendar_record(probe)
            if probe_event['kind'] != 'race':
                if probe_event['status'] != 'pending':
                    return _response_error('Only pending calendar events can be started', 409)
                result, status = calendar_start_event(probe_event, session['user'], 'manual')
                return jsonify(result), status
        if not _CALENDAR_RUN_LOCK.acquire(blocking=False):
            return _response_error('Another calendar event is being started', 409)
        try:
            with _connect(db_path) as conn:
                row = conn.execute('SELECT * FROM race_events WHERE id=?', (event_id,)).fetchone()
            if not row:
                return _response_error('Calendar event not found', 404)
            if row['status'] == 'started' and row['ends_at'] is not None and int(time.time()) >= int(row['ends_at']):
                with _DB_LOCK, _connect(db_path) as conn:
                    conn.execute("UPDATE race_events SET status='ended',error=NULL WHERE id=? AND status='started'",
                                 (event_id,))
                    _audit(conn, session['user'], 'calendar.end',
                           {'id': event_id, 'kind': row['kind'] or 'race'})
                return _response_error('Event has ended', 409)
            if row['status'] not in ('pending', 'started'):
                return _response_error('Only pending or active calendar events can be started', 409)
            result, status = calendar_start_event(calendar_record(row), session['user'], 'manual')
            return jsonify(result), status
        finally:
            _CALENDAR_RUN_LOCK.release()

    def calendar_tick(now):
        if not _CALENDAR_RUN_LOCK.acquire(blocking=False):
            return
        try:
            with _DB_LOCK, _connect(db_path) as conn:
                expired = [dict(row) for row in conn.execute(
                    "SELECT id,kind FROM race_events WHERE status='started' "
                    "AND ends_at IS NOT NULL AND ends_at<=? ORDER BY id", (int(now),))]
                for event in expired:
                    updated = conn.execute(
                        "UPDATE race_events SET status='ended',error=NULL WHERE id=? AND status='started'",
                        (event['id'],)).rowcount
                    if updated:
                        _audit(conn, 'scheduler', 'calendar.end',
                               {'id': event['id'], 'kind': event['kind'] or 'race'})
                pending = [calendar_record(row) for row in conn.execute(
                    "SELECT * FROM race_events WHERE status='pending' ORDER BY starts_at,id")]
            # Advance announcements for every pending event, regardless of kind.
            for event in pending:
                event_id = event['id']
                announce_at = event['starts_at'] - event['announce_min'] * 60
                announcement_key = 'calendar_announced:' + str(event_id)
                if event['announce_min'] > 0 and announce_at <= now:
                    with _DB_LOCK, _connect(db_path) as conn:
                        already = _setting(conn, announcement_key) == '1'
                    if not already and announce_event:
                        try:
                            announce_event(event)
                            with _DB_LOCK, _connect(db_path) as conn:
                                _set_setting(conn, announcement_key, '1')
                                _audit(conn, 'scheduler', 'calendar.announce', {'id': event_id})
                        except Exception as exc:
                            with _DB_LOCK, _connect(db_path) as conn:
                                _audit(conn, 'scheduler', 'calendar.announce_error',
                                       {'id': event_id, 'error': str(exc)[:200]})
            # Informational events start independently of race phase/pending
            # start, and several may start in the same tick.
            for event in pending:
                if event['starts_at'] > now or event['kind'] == 'race':
                    continue
                calendar_start_event(event, 'scheduler', 'scheduler')
            # Race events keep the original single-start-per-tick semantics.
            for event in pending:
                if event['starts_at'] > now or event['kind'] != 'race':
                    continue
                event_id = event['id']
                phase = calendar_phase()
                if phase not in ('idle', 'finished'):
                    with _DB_LOCK, _connect(db_path) as conn:
                        conn.execute("UPDATE race_events SET status='missed',error=? WHERE id=? AND status='pending'",
                                     ('Server busy at scheduled start (phase: %s)' % (phase or 'unknown'), event_id))
                        _audit(conn, 'scheduler', 'calendar.missed', {'id': event_id, 'phase': phase})
                    break
                if event.get('auto_start'):
                    online = calendar_online_count()
                    if online < 2:
                        # Opt-in auto-start waits for enough players instead of
                        # expiring; audit the wait once per event, not per tick.
                        wait_key = 'calendar_wait_players:' + str(event_id)
                        with _DB_LOCK, _connect(db_path) as conn:
                            if _setting(conn, wait_key) != '1':
                                _set_setting(conn, wait_key, '1')
                                _audit(conn, 'scheduler', 'calendar.wait_players',
                                       {'id': event_id, 'online': online, 'min': 2})
                        continue
                if calendar_start_is_pending(now):
                    break
                calendar_start_event(event, 'scheduler', 'scheduler')
                # At most one due race start is queued per scheduler tick.
                break
        finally:
            _CALENDAR_RUN_LOCK.release()

    @app.get('/api/p0/players')
    @p0_endpoint(requires_history=True)
    def p0_players():
        limit = _int_arg('limit', 100, 1, 500)
        with _connect(db_path) as conn:
            players = [dict(row) for row in conn.execute(
                'SELECT * FROM players ORDER BY wins DESC,podiums DESC,races DESC,name LIMIT ?', (limit,))]
        return jsonify({'success': True, 'players': players})

    @app.get('/api/p0/players/<int:pid>')
    @p0_endpoint(requires_history=True)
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
    @p0_endpoint(requires_history=True)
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
    @p0_endpoint(requires_history=True)
    def p0_seasons():
        with _connect(db_path) as conn:
            seasons = [dict(row) for row in conn.execute('SELECT * FROM seasons ORDER BY starts_at DESC,id DESC')]
        return jsonify({'success': True, 'seasons': seasons})

    @app.post('/api/p0/seasons')
    @p0_endpoint(mutate=True, requires_history=True)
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
    @p0_endpoint(mutate=True, requires_history=True)
    def p0_season_activate(season_id):
        with _DB_LOCK, _connect(db_path) as conn:
            if not conn.execute('SELECT 1 FROM seasons WHERE id=?', (season_id,)).fetchone():
                return _response_error('Season not found', 404)
            conn.execute('UPDATE seasons SET active=0')
            conn.execute('UPDATE seasons SET active=1 WHERE id=?', (season_id,))
            _audit(conn, session['user'], 'season.activate', {'id': season_id})
        return jsonify({'success': True, 'season_id': season_id})

    @app.get('/api/p0/incidents')
    @p0_endpoint(requires_history=True)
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

    @app.get('/api/p0/incidents/timeline')
    @p0_endpoint(requires_history=True)
    def p0_incidents_timeline():
        limit = _int_arg('limit', 100, 1, 500)
        race_id = request.args.get('race_id')
        with _connect(db_path) as conn:
            query = '''SELECT i.ts,i.race_id,i.name AS player,i.kind,i.detail,
                              COALESCE(i.other_name, CASE WHEN i.other_pid IS NOT NULL
                                THEN CAST(i.other_pid AS TEXT) ELSE '' END) AS other_player,
                              i.pid,i.other_pid,r.format,r.mode
                         FROM incidents i LEFT JOIN races r ON r.id=i.race_id'''
            if race_id:
                rows = conn.execute(query + ' WHERE i.race_id=? ORDER BY i.ts DESC,i.id DESC LIMIT ?',
                                    (race_id, limit))
            else:
                rows = conn.execute(query + ' ORDER BY i.ts DESC,i.id DESC LIMIT ?', (limit,))
            timeline = [dict(row) for row in rows]
        return jsonify({'success': True, 'timeline': timeline})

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
    @p0_endpoint(admin=True)
    def p0_backups():
        return jsonify({'success': True, 'backups': _list_backups(backups_dir)})

    @app.post('/api/p0/backups/run')
    @p0_endpoint(admin=True, mutate=True)
    def p0_backup_run():
        data = _json_body()
        try:
            result = _backup_create(beammp_dir, backups_dir, full=data.get('full') is True)
        except Exception as exc:
            notify('backup', {'ok': False, 'error': str(exc)[:300]})
            raise
        notify('backup', dict(result, ok=True))
        audited('backup.create', result)
        return jsonify({'success': True, 'backup': result}), 201

    @app.delete('/api/p0/backups/<name>')
    @p0_endpoint(admin=True, mutate=True)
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
    @p0_endpoint(admin=True)
    def p0_schedules():
        with _connect(db_path) as conn:
            schedules = [dict(row) for row in conn.execute('SELECT * FROM schedules ORDER BY id')]
        return jsonify({'success': True, 'schedules': schedules})

    @app.post('/api/p0/schedules')
    @p0_endpoint(admin=True, mutate=True)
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
    @p0_endpoint(admin=True, mutate=True)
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
        # The user -> role map is management data: only admin sees it. Everyone
        # else still learns their own role so the UI can gate its controls.
        if not role_at_least(current_role, 'admin'):
            return jsonify({'success': True, 'me': current_role, 'role': current_role})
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
            conn.execute('BEGIN IMMEDIATE')
            if conn.execute('SELECT 1 FROM dashboard_users WHERE username=?', (username,)).fetchone():
                return _response_error('Use the local users API for this account', 409)
            owner = _setting(conn, 'rbac_owner', 'ladmin')
            if username == owner and role != 'admin':
                return _response_error('The bootstrap owner must remain admin', 400)
            if role != 'admin' and _role(conn, username) == 'admin':
                count = _enabled_admin_count(conn, allowed_users)
                if count <= 1:
                    return _response_error('At least one admin must remain', 400)
            _set_setting(conn, 'role:' + username, role)
            _audit(conn, session['user'], 'rbac.set', {'user': username, 'role': role})
        return jsonify({'success': True, 'user': username, 'role': role})

    @app.get('/api/p0/audit')
    @p0_endpoint(admin=True)
    def p0_audit():
        # The audit trail carries moderator names, addresses and role changes:
        # admin-only.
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
                            notify('backup', result)
                        elif job['action'] == 'restart':
                            if restart_scheduler is not None:
                                # Scheduled restarts share the panel countdown
                                # so players get the same 30-second warning.
                                snapshot = restart_scheduler('scheduled')
                                if snapshot:
                                    result = {'action': 'restart', 'scheduled': True,
                                              'seconds': snapshot.get('seconds_total')}
                                else:
                                    result = {'action': 'restart',
                                              'skipped': 'restart_already_scheduled'}
                            else:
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
                calendar_tick(now)
            except Exception:
                app.logger.exception('P0 scheduler loop failed')
            time.sleep(30)

    global _SCHEDULER_STARTED, _DIAGNOSTICS_STARTED, _MANIFEST_WARM_STARTED
    if start_background:
        with _SCHEDULER_LOCK:
            if not _MANIFEST_WARM_STARTED:
                def manifest_warmup():
                    try:
                        items, total = _scan_manifest(beammp_dir)
                        with _MANIFEST_LOCK:
                            _MANIFEST_CACHE.update(built_at=int(time.time()), items=items,
                                                   total_bytes=total)
                    except Exception:
                        app.logger.exception('Mod manifest warm-up failed')
                threading.Thread(target=manifest_warmup, name='kunetska-mod-manifest',
                                 daemon=True).start()
                _MANIFEST_WARM_STARTED = True
            if not _SCHEDULER_STARTED:
                threading.Thread(target=scheduler_loop, name='kunetska-p0-scheduler', daemon=True).start()
                _SCHEDULER_STARTED = True
            if not _DIAGNOSTICS_STARTED:
                def diagnostics_loop():
                    while True:
                        time.sleep(60)
                        try:
                            scan_crashes()
                        except Exception:
                            app.logger.exception('Crash diagnostics scan failed')
                threading.Thread(target=diagnostics_loop, name='kunetska-crash-diagnostics', daemon=True).start()
                _DIAGNOSTICS_STARTED = True

    app.extensions['p0_calendar_tick'] = calendar_tick
