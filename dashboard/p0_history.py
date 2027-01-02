"""P0 race history ingest, suspicion detection, player/season APIs."""
import re
import secrets
import statistics
import time

from flask import current_app, jsonify, request, session

try:
    from . import p0_core as core
    from . import events_api
except ImportError:
    import p0_core as core
    import events_api


SUSPICION_SHORT_FINISH_SECONDS = 5
SUSPICION_HISTORY_LIMIT = 20
SUSPICION_MIN_SAMPLES = 5
SUSPICION_MEDIAN_RATIO = 0.5
SUSPICION_MIN_PARTICIPANTS = 2
SUSPICION_CUTS = 2
SUSPICION_RESETS = 10
MAX_SEASON_ID = 9223372036854775807
BUS_ROUTES_SYNC_TIMEOUT = 2.0
BUS_ROUTES_SYNC_INTERVAL = 0.1
PLAYER_RESET_SYNC_TIMEOUT = 2.0
PLAYER_RESET_SYNC_INTERVAL = 0.1
PLAYER_RESET_ACK_FILE = 'player_reset_ack.txt'
MISSION_PENALTIES_MAX_LENGTH = 200
MISSION_PENALTY_TOKEN_MAX_LENGTH = 64
_MISSION_PENALTY_TOKEN_RE = re.compile(r'[a-z][a-z_]*(?::\d+(?:\.\d+)?%?)?')
_DRIVER_UID_RE = re.compile(r'(?:b:[0-9a-f]{16}|n:[0-9a-f]{16})')
_ASCII_LOWER_TABLE = str.maketrans(
    'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz')
_SQL_UID_HEX16 = '[0-9a-f]' * 16
_SQL_UID_B_GLOB = 'b:' + _SQL_UID_HEX16
_SQL_UID_N_GLOB = 'n:' + _SQL_UID_HEX16


def _sanitize_driver_uid(raw, pid=None):
    """Return a stable driver UID when valid, otherwise an empty string."""
    if not isinstance(raw, str) or len(raw) > 40:
        return ''
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        return ''
    if _DRIVER_UID_RE.fullmatch(raw) is None:
        return ''
    return raw


def _driver_key(uid, name, pid=None):
    if uid:
        return uid
    text = str(name).strip() if name is not None else ''
    if text:
        return 'legacy:name:' + text.translate(_ASCII_LOWER_TABLE)
    if pid is not None:
        return 'legacy:pid:' + str(pid)
    return 'legacy:pid:'


def _history_uid_sql(expr):
    value = 'COALESCE(%s, \'\')' % expr
    return ("(CASE WHEN %s GLOB '%s' OR %s GLOB '%s' THEN %s ELSE '' END)"
            % (value, _SQL_UID_B_GLOB, value, _SQL_UID_N_GLOB, value))


def _history_key_sql(uid_expr, name_expr, pid_expr):
    return (
        "CASE WHEN %s <> '' THEN %s "
        "WHEN TRIM(COALESCE(%s, '')) <> '' "
        "AND NOT %s "
        "THEN 'legacy:name:' || LOWER(TRIM(COALESCE(%s, ''))) "
        "ELSE 'legacy:pid:' || COALESCE(CAST(%s AS TEXT), '') END"
        % (uid_expr, uid_expr, name_expr,
           _is_pid_placeholder_sql(pid_expr, name_expr),
           name_expr, pid_expr))


def _is_pid_placeholder_sql(pid_expr='pid', name_expr='name'):
    return (
        '(%s IS NOT NULL AND TRIM(COALESCE(%s, \'\')) = CAST(%s AS TEXT))'
        % (pid_expr, name_expr, pid_expr))


def _uid_name_map_cte(base_cte='base', source_base=None):
    """CTE mapping a normalized name to its unique durable UID in ``base``."""
    having = 'HAVING COUNT(DISTINCT uid) = 1'
    if source_base:
        having += (
            ' AND MIN(uid) IN (SELECT DISTINCT uid FROM ' + source_base +
            " WHERE uid <> '')")
    return (
        'uid_names AS ('
        "SELECT LOWER(TRIM(COALESCE(name, ''))) AS name_norm, MIN(uid) AS uid "
        'FROM ' + base_cte + ' '
        "WHERE uid <> '' AND TRIM(COALESCE(name, '')) <> '' "
        'AND NOT ' + _is_pid_placeholder_sql() + ' '
        "GROUP BY LOWER(TRIM(COALESCE(name, ''))) "
        + having + ')')


def _canonical_uid_expr():
    """Resolve a legacy row's empty UID through an unambiguous durable name."""
    norm = "LOWER(TRIM(COALESCE(name, '')))"
    return (
        "CASE WHEN uid <> '' THEN uid "
        "WHEN TRIM(COALESCE(name, '')) <> '' "
        'AND NOT ' + _is_pid_placeholder_sql() + ' THEN COALESCE('
        '(SELECT m.uid FROM uid_names m WHERE m.name_norm = ' + norm + "), '') "
        "ELSE '' END")


def _normalize_driver_name(value):
    if value is None:
        return ''
    return str(value).strip().translate(_ASCII_LOWER_TABLE)


def _is_pid_placeholder_name(name, pid):
    return pid is not None and str(name).strip() == str(pid)


def _sql_literal(value):
    if value is None:
        return 'NULL'
    if isinstance(value, bool):
        return '1' if value else '0'
    if isinstance(value, (int, float)):
        return repr(value)
    return "'" + str(value).replace("'", "''") + "'"


def _season_source_rows(conn, season_id):
    tables = {row[0] for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    rows = []
    if 'mission_results' in tables:
        cols = _table_columns(conn, 'mission_results')
        if {'season_id', 'driver_uid', 'name', 'pid'} <= cols:
            score_sql = 'COALESCE(score, 0)' if 'score' in cols else '0'
            for row in conn.execute(
                    'SELECT driver_uid, name, pid, ' + score_sql + ' AS score '
                    'FROM mission_results WHERE season_id=?', (season_id,)):
                rows.append({
                    'uid': _sanitize_driver_uid(row['driver_uid'], row['pid']),
                    'name': row['name'],
                    'pid': row['pid'],
                    'score': core._number(row['score'], 0) or 0,
                })
    if 'race_results' in tables and 'races' in tables:
        cols = _table_columns(conn, 'race_results')
        race_cols = _table_columns(conn, 'races')
        if ({'driver_uid', 'name', 'pid', 'race_id'} <= cols
                and {'id', 'season_id'} <= race_cols):
            score_sql = 'COALESCE(rr.score, 0)' if 'score' in cols else '0'
            for row in conn.execute(
                    'SELECT rr.driver_uid AS driver_uid, rr.name AS name, '
                    'rr.pid AS pid, ' + score_sql + ' AS score '
                    'FROM race_results rr JOIN races r ON r.id=rr.race_id '
                    'WHERE r.season_id=?', (season_id,)):
                rows.append({
                    'uid': _sanitize_driver_uid(row['driver_uid'], row['pid']),
                    'name': row['name'],
                    'pid': row['pid'],
                    'score': core._number(row['score'], 0) or 0,
                })
    return rows


def _season_uid_name_map(conn, season_id, season_rows, source_rows=None):
    if source_rows is None:
        source_rows = _season_source_rows(conn, season_id)
    source_uids = set()
    uids_by_name = {}

    def add_name(uid, name, pid):
        text = str(name).strip() if name is not None else ''
        if not text or _is_pid_placeholder_name(text, pid):
            return
        norm = text.translate(_ASCII_LOWER_TABLE)
        if norm:
            uids_by_name.setdefault(norm, set()).add(uid)

    for row in source_rows:
        uid = row['uid']
        if not uid:
            continue
        source_uids.add(uid)
        add_name(uid, row['name'], row['pid'])
    for row in season_rows:
        pid = row['pid']
        uid = _sanitize_driver_uid(row['uid'], pid)
        if not uid or uid in source_uids:
            continue
        add_name(uid, row['stored_name'], pid)
    return {
        norm: next(iter(uids))
        for norm, uids in uids_by_name.items() if len(uids) == 1
    }


def _season_leaderboard(conn, season_id):
    sp_cols = _table_columns(conn, 'season_points')
    if not sp_cols:
        return []
    uid_sql = ("COALESCE(sp.driver_uid, '')"
               if 'driver_uid' in sp_cols else "''")
    key_sql = 'sp.driver_key' if 'driver_key' in sp_cols else 'NULL'
    carry_sql = 'sp.legacy_carry' if 'legacy_carry' in sp_cols else '0'
    rows = conn.execute(
        'SELECT sp.pid AS pid, ' + uid_sql + ' AS uid, '
        'sp.name AS stored_name, '
        "COALESCE(NULLIF(TRIM(sp.name),''),p.name,CAST(sp.pid AS TEXT)) AS display_name, "
        'sp.points AS points, ' + key_sql + ' AS driver_key, '
        + carry_sql + ' AS legacy_carry '
        'FROM season_points sp '
        'LEFT JOIN players p ON p.pid=sp.pid WHERE sp.season_id=?',
        (season_id,)).fetchall()
    source_rows = _season_source_rows(conn, season_id)
    name_to_uid = _season_uid_name_map(
        conn, season_id, rows, source_rows)
    season_legacy_keys = {
        row['driver_key'] for row in rows
        if row['driver_key'] and str(row['driver_key']).startswith('legacy:')
    }
    legacy_sources_by_name = {}
    for source in source_rows:
        if source['uid']:
            continue
        text = (str(source['name']).strip()
                if source['name'] is not None else '')
        if text:
            legacy_sources_by_name.setdefault(
                text.translate(_ASCII_LOWER_TABLE), []).append(source)

    def target_for(name, pid):
        text = str(name).strip() if name is not None else ''
        if text and not _is_pid_placeholder_name(text, pid):
            norm = text.translate(_ASCII_LOWER_TABLE)
            matched = name_to_uid.get(norm, '')
            if matched:
                return ('uid', matched)
            return ('legacy', 'legacy:name:' + norm)
        if pid is not None:
            return ('legacy', 'legacy:pid:' + str(pid))
        return ('legacy', 'legacy:pid:')

    groups = {}

    def add_group(target, pid, name, points, durable=False):
        group = groups.get(target)
        if group is None:
            groups[target] = {
                'uid': target[1] if target[0] == 'uid' else '',
                'pid': pid,
                'name': name or '',
                'points': points,
                'durable': durable,
            }
            return
        group['points'] += points
        if durable and not group['durable']:
            group['durable'] = True
            group['pid'] = pid
            group['name'] = name or ''

    for row in rows:
        pid = row['pid']
        uid = _sanitize_driver_uid(row['uid'], pid)
        stored_name = row['stored_name'] or ''
        display_name = row['display_name'] or ''
        points = core._number(row['points'], 0) or 0
        if uid:
            add_group(('uid', uid), pid, display_name, points, durable=True)
            continue
        driver_key = row['driver_key'] or ''
        carry = max(0, core._number(row['legacy_carry'], 0) or 0)
        if driver_key.startswith('legacy:pid:'):
            add_group(('legacy', driver_key), pid, display_name, points)
            continue
        if driver_key.startswith('legacy:name:'):
            carry_amount = min(carry, max(points, 0))
            source_amount = points - carry_amount
            if source_amount > 0:
                suffix = driver_key[len('legacy:name:'):]
                candidates = legacy_sources_by_name.get(suffix)
                if candidates:
                    filtered = []
                    for item in candidates:
                        target = target_for(item['name'], item['pid'])
                        if (target[0] == 'legacy' and target[1] != driver_key
                                and target[1] in season_legacy_keys):
                            continue
                        filtered.append((item, target))
                else:
                    filtered = []
                if filtered:
                    scores = [core._number(item['score'], 0) or 0
                              for item, _target in filtered]
                    total_score = sum(scores)
                    if total_score > 0:
                        if len(filtered) == 1:
                            shares = [(filtered[0], source_amount)]
                        elif source_amount == total_score:
                            shares = list(zip(filtered, scores))
                        else:
                            shares = [
                                (entry, source_amount * score / total_score)
                                for entry, score in zip(filtered, scores)
                            ]
                        for (item, target), share in shares:
                            source_name = (str(item['name']).strip()
                                           if item['name'] is not None else '')
                            add_group(target, item['pid'], source_name, share)
                        if carry_amount > 0:
                            target = target_for(stored_name, pid)
                            add_group(target, pid, display_name, carry_amount)
                        continue
                target = target_for(stored_name, pid)
                add_group(target, pid, display_name, source_amount)
                if carry_amount > 0:
                    add_group(target, pid, display_name, carry_amount)
                continue
            target = target_for(stored_name, pid)
            add_group(target, pid, display_name, points)
            continue
        target = target_for(stored_name, pid)
        add_group(target, pid, display_name, points)
    leaderboard = sorted(
        groups.values(), key=lambda item: (-item['points'], item['name']))
    return [{
        'uid': item['uid'],
        'pid': item['pid'],
        'name': item['name'] or '',
        'points': item['points'],
    } for item in leaderboard[:500]]


def _table_columns(conn, table):
    return {row['name'] for row in conn.execute('PRAGMA table_info(%s)' % table)}


def _sanitize_mission_penalties(raw):
    """Keep only short ``name``/``name:number`` tokens joined with ``;``."""
    if not isinstance(raw, str):
        return ''
    tokens = []
    for part in raw.split(';'):
        token = part.strip()
        if not token or len(token) > MISSION_PENALTY_TOKEN_MAX_LENGTH:
            continue
        if _MISSION_PENALTY_TOKEN_RE.fullmatch(token) is None:
            continue
        tokens.append(token)
    value = ';'.join(tokens)
    if len(value) > MISSION_PENALTIES_MAX_LENGTH:
        return ''
    return value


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
    join_leave = conn.execute('SELECT MIN(ts),MAX(ts),MAX(name) FROM player_presence WHERE pid=?', (pid,)).fetchone() if core._has_presence(conn) else None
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


def _driver_match_where(cols, uid):
    if 'driver_uid' not in cols:
        return None, []
    return 'driver_uid = ?', [uid]


def _season_points_match_where(cols, uid):
    if not cols:
        return None, []
    clauses = []
    params = []
    if 'driver_key' in cols:
        clauses.append('driver_key = ?')
        params.append(uid)
    if 'driver_uid' in cols:
        clauses.append('driver_uid = ?')
        params.append(uid)
    if not clauses:
        return None, []
    return '(' + ' OR '.join(clauses) + ')', params


def _reset_player_stats_db(conn, uid):
    """Delete a durable UID's stats rows inside the caller's transaction."""
    pids = set()
    where_by_table = {}
    for table in ('mission_results', 'race_results', 'race_participants'):
        cols = _table_columns(conn, table)
        if not cols:
            continue
        where, params = _driver_match_where(cols, uid)
        if not where:
            continue
        where_by_table[table] = (where, params)
        if 'pid' in cols:
            rows = conn.execute(
                'SELECT DISTINCT pid FROM %s WHERE %s AND pid IS NOT NULL' % (table, where),
                params).fetchall()
            for row in rows:
                try:
                    pids.add(int(row[0]))
                except (TypeError, ValueError):
                    pass

    sp_cols = _table_columns(conn, 'season_points')
    sp_where, sp_params = _season_points_match_where(sp_cols, uid)

    affected_seasons = set()
    mission_cols = _table_columns(conn, 'mission_results')
    if 'driver_uid' in mission_cols and 'season_id' in mission_cols:
        for row in conn.execute(
                'SELECT DISTINCT season_id FROM mission_results '
                'WHERE driver_uid=? AND season_id IS NOT NULL', (uid,)):
            affected_seasons.add(row[0])
    race_cols = _table_columns(conn, 'race_results')
    races_cols = _table_columns(conn, 'races')
    if ('driver_uid' in race_cols and 'race_id' in race_cols
            and races_cols and 'id' in races_cols and 'season_id' in races_cols):
        for row in conn.execute(
                'SELECT DISTINCT r.season_id FROM race_results rr '
                'JOIN races r ON r.id=rr.race_id '
                'WHERE rr.driver_uid=? AND r.season_id IS NOT NULL', (uid,)):
            affected_seasons.add(row[0])

    incident_cols = _table_columns(conn, 'incidents')
    incident_ids = []
    if ('id' in incident_cols and 'race_id' in incident_cols
            and 'pid' in incident_cols):
        ownership = {}
        for table in ('race_results', 'race_participants'):
            cols = _table_columns(conn, table)
            if {'race_id', 'pid', 'driver_uid'} <= cols:
                for row in conn.execute(
                        'SELECT race_id, pid, driver_uid FROM ' + table +
                        ' WHERE race_id IS NOT NULL AND pid IS NOT NULL'):
                    try:
                        key = (str(row['race_id']), int(row['pid']))
                    except (TypeError, ValueError):
                        continue
                    ownership.setdefault(key, set()).add(str(row['driver_uid'] or ''))

        def side_owned(race_id, pid):
            if pid is None or race_id is None:
                return False
            try:
                key = (str(race_id), int(pid))
            except (TypeError, ValueError):
                return False
            values = ownership.get(key)
            return bool(values) and len(values) == 1 and next(iter(values)) == uid

        other_sql = ', other_pid' if 'other_pid' in incident_cols else ', NULL AS other_pid'
        for row in conn.execute(
                'SELECT id, race_id, pid' + other_sql + ' FROM incidents'):
            if (side_owned(row['race_id'], row['pid'])
                    or side_owned(row['race_id'], row['other_pid'])):
                incident_ids.append(row['id'])

    players_cols = _table_columns(conn, 'players')
    players_before = {}
    if 'pid' in players_cols:
        keep_cols = [column for column in ('name', 'first_seen', 'last_seen')
                     if column in players_cols]
        if keep_cols:
            for pid in pids:
                row = conn.execute(
                    'SELECT ' + ', '.join(keep_cols) + ' FROM players WHERE pid=?',
                    (pid,)).fetchone()
                if row:
                    players_before[pid] = {column: row[column] for column in keep_cols}

    removed = {
        'missions': 0, 'races': 0, 'season_points': 0,
        'incidents': 0, 'participants': 0,
    }
    for table, key in (('mission_results', 'missions'),
                       ('race_results', 'races'),
                       ('race_participants', 'participants')):
        if table not in where_by_table:
            continue
        where, params = where_by_table[table]
        cursor = conn.execute('DELETE FROM %s WHERE %s' % (table, where), params)
        removed[key] = max(0, cursor.rowcount or 0)

    if sp_where:
        cursor = conn.execute('DELETE FROM season_points WHERE ' + sp_where, sp_params)
        removed['season_points'] = max(0, cursor.rowcount or 0)

    if incident_ids:
        placeholders = ','.join('?' for _ in incident_ids)
        cursor = conn.execute(
            'DELETE FROM incidents WHERE id IN (' + placeholders + ')', incident_ids)
        removed['incidents'] = max(0, cursor.rowcount or 0)

    for season_id in sorted(affected_seasons, key=str):
        _rebuild_season_points(conn, season_id)

    refreshed = 0
    for pid in sorted(pids):
        _refresh_player_stats(conn, pid)
        if pid in players_before:
            updates = []
            params = []
            for column in ('name', 'first_seen', 'last_seen'):
                if column in players_before[pid]:
                    updates.append(column + '=?')
                    params.append(players_before[pid][column])
            if updates:
                params.append(pid)
                conn.execute('UPDATE players SET ' + ', '.join(updates) +
                             ' WHERE pid=?', params)
        refreshed += 1
    return removed, refreshed


def _latest_driver_name_by_uid(conn, uid):
    candidates = []
    mission_cols = _table_columns(conn, 'mission_results')
    if 'driver_uid' in mission_cols and 'name' in mission_cols:
        ts_sql = 'COALESCE(ts, 0)' if 'ts' in mission_cols else '0'
        order = ts_sql + ' DESC' + (', id DESC' if 'id' in mission_cols else '')
        row = conn.execute(
            'SELECT name, ' + ts_sql + ' AS ts FROM mission_results '
            "WHERE driver_uid=? AND TRIM(COALESCE(name, '')) <> '' "
            'ORDER BY ' + order + ' LIMIT 1', (uid,)).fetchone()
        if row:
            candidates.append((row['ts'] or 0, str(row['name'])))
    race_cols = _table_columns(conn, 'race_results')
    races_cols = _table_columns(conn, 'races')
    if ('driver_uid' in race_cols and 'name' in race_cols and 'race_id' in race_cols
            and races_cols and 'id' in races_cols):
        ts_parts = []
        if 'ended_at' in races_cols:
            ts_parts.append('r.ended_at')
        if 'started_at' in races_cols:
            ts_parts.append('r.started_at')
        ts_sql = 'COALESCE(' + ', '.join(ts_parts) + ', 0)' if ts_parts else '0'
        order = ts_sql + ' DESC' + (', rr.id DESC' if 'id' in race_cols else '')
        row = conn.execute(
            'SELECT rr.name AS name, ' + ts_sql + ' AS ts FROM race_results rr '
            'LEFT JOIN races r ON r.id=rr.race_id '
            "WHERE rr.driver_uid=? AND TRIM(COALESCE(rr.name, '')) <> '' "
            'ORDER BY ' + order + ' LIMIT 1', (uid,)).fetchone()
        if row:
            candidates.append((row['ts'] or 0, str(row['name'])))
    part_cols = _table_columns(conn, 'race_participants')
    if ('driver_uid' in part_cols and 'name' in part_cols and 'race_id' in part_cols
            and races_cols and 'id' in races_cols):
        ts_parts = []
        if 'ended_at' in races_cols:
            ts_parts.append('r.ended_at')
        if 'started_at' in races_cols:
            ts_parts.append('r.started_at')
        ts_sql = 'COALESCE(' + ', '.join(ts_parts) + ', 0)' if ts_parts else '0'
        order = ts_sql + ' DESC' + (', rp.pid DESC' if 'pid' in part_cols else '')
        row = conn.execute(
            'SELECT rp.name AS name, ' + ts_sql + ' AS ts FROM race_participants rp '
            'LEFT JOIN races r ON r.id=rp.race_id '
            "WHERE rp.driver_uid=? AND TRIM(COALESCE(rp.name, '')) <> '' "
            'ORDER BY ' + order + ' LIMIT 1', (uid,)).fetchone()
        if row:
            candidates.append((row['ts'] or 0, str(row['name'])))
    if not candidates:
        return ''
    return max(candidates, key=lambda item: item[0])[1]


def _uid_has_any_stats(conn, uid):
    for table in ('mission_results', 'race_results', 'race_participants'):
        cols = _table_columns(conn, table)
        if 'driver_uid' in cols and conn.execute(
                'SELECT 1 FROM %s WHERE driver_uid=? LIMIT 1' % table,
                (uid,)).fetchone():
            return True
    sp_cols = _table_columns(conn, 'season_points')
    if 'driver_uid' in sp_cols and conn.execute(
            'SELECT 1 FROM season_points WHERE driver_uid=? LIMIT 1',
            (uid,)).fetchone():
        return True
    if 'driver_key' in sp_cols and conn.execute(
            'SELECT 1 FROM season_points WHERE driver_key=? LIMIT 1',
            (uid,)).fetchone():
        return True
    return False


def _uid_reset_identity(conn, uid):
    """Return reset identity for a durable UID, or None when it has no stats."""
    if not _uid_has_any_stats(conn, uid):
        return None
    name = _latest_driver_name_by_uid(conn, uid)
    name_hex = ''
    if name:
        try:
            encoded = name.encode('utf-8')
        except (AttributeError, UnicodeEncodeError):
            encoded = b''
        if 0 < len(encoded) <= 120:
            name_hex = encoded.hex()
    return {'name': name, 'name_hex': name_hex}


def _upsert_result(conn, race_id, item):
    if not isinstance(item, dict):
        return None
    pid = core._pid(item.get('pid'))
    if pid is None:
        return None
    place = core._number(item.get('place'), None, True)
    finish_time = core._number(item.get('time'), None)
    penalty = core._number(item.get('penalty_sec'), 0) or 0
    score = core._number(item.get('score'), 0, True) or 0
    disq = 1 if item.get('disq') is True else 0
    dnf = 1 if item.get('dnf') is True else 0
    uid = _sanitize_driver_uid(item.get('uid'), pid)
    if not uid and 'driver_uid' in _table_columns(conn, 'race_participants'):
        row = conn.execute(
            'SELECT driver_uid FROM race_participants WHERE race_id=? AND pid=?',
            (race_id, pid)).fetchone()
        if row:
            uid = _sanitize_driver_uid(row['driver_uid'], pid)
    conn.execute('''INSERT INTO race_results(race_id,pid,name,place,finish_time,penalty_sec,score,disq,dnf,driver_uid)
        VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(race_id,pid) DO UPDATE SET
        name=excluded.name,place=excluded.place,finish_time=excluded.finish_time,
        penalty_sec=excluded.penalty_sec,score=excluded.score,disq=excluded.disq,dnf=excluded.dnf,
        driver_uid=CASE WHEN excluded.driver_uid<>'' THEN excluded.driver_uid ELSE race_results.driver_uid END''',
        (race_id, pid, core._name(item.get('name'), str(pid)), place, finish_time, penalty, score,
         disq, dnf, uid))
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
    core._normalize_season_points_keys(conn)
    race_cols = _table_columns(conn, 'race_results')
    mission_cols = _table_columns(conn, 'mission_results')
    carry_cols = _table_columns(conn, 'season_points')
    race_uid_sql = ('rr.driver_uid' if 'driver_uid' in race_cols else "''")
    mission_uid_sql = ('mr.driver_uid' if 'driver_uid' in mission_cols else "''")
    race_uid_sql = _history_uid_sql(race_uid_sql)
    mission_uid_sql = _history_uid_sql(mission_uid_sql)
    carry_sql = 'legacy_carry' if 'legacy_carry' in carry_cols else '0'

    existing = {}
    if 'driver_key' in carry_cols:
        for row in conn.execute(
                'SELECT driver_key,driver_uid,pid,name,points,'
                + carry_sql + ' AS legacy_carry FROM season_points WHERE season_id=?',
                (season_id,)):
            existing[row['driver_key']] = {
                'uid': _sanitize_driver_uid(row['driver_uid'], row['pid']),
                'pid': row['pid'],
                'name': row['name'] or '',
                'points': core._number(row['points'], 0) or 0,
                'carry': max(0, core._number(row['legacy_carry'], 0) or 0),
            }

    race_select = (
        'SELECT rr.pid AS pid, rr.name AS name, rr.score AS score, '
        + race_uid_sql + ' AS uid, rr.id AS id, '
        'COALESCE(r.ended_at, r.started_at, 0) AS ts, 0 AS src '
        'FROM race_results rr JOIN races r ON r.id=rr.race_id '
        'WHERE r.season_id=? AND rr.pid IS NOT NULL')
    mission_select = (
        'SELECT mr.pid AS pid, mr.name AS name, mr.score AS score, '
        + mission_uid_sql + ' AS uid, mr.id AS id, '
        'COALESCE(mr.ts, 0) AS ts, 1 AS src '
        'FROM mission_results mr '
        'WHERE mr.season_id=? AND mr.pid IS NOT NULL')
    base_sql = 'WITH base AS (' + race_select + ' UNION ALL ' + mission_select + '), '
    saved_parts = []
    for key, old in existing.items():
        if key.startswith('legacy:') or not old['uid'] or old['uid'] != key:
            continue
        saved_parts.append('(%s,%s,%s)' % (
            _sql_literal(old['name']), _sql_literal(old['pid']),
            _sql_literal(old['uid'])))
    if saved_parts:
        saved_cte = (
            'saved_durable(name,pid,uid) AS (VALUES '
            + ', '.join(saved_parts) + '), '
            'name_source AS ('
            'SELECT name, pid, uid FROM base '
            'UNION ALL '
            'SELECT s.name, s.pid, s.uid FROM saved_durable s '
            'WHERE NOT EXISTS (SELECT 1 FROM base b '
            "WHERE b.uid <> '' AND b.uid = s.uid)), ")
    else:
        saved_cte = 'name_source AS (SELECT name, pid, uid FROM base), '
    old_source_keys = set()
    for row in conn.execute(
            'SELECT pid, name, uid FROM ('
            + race_select + ' UNION ALL ' + mission_select + ')',
            (season_id, season_id)):
        if row['uid']:
            continue
        text = str(row['name']).strip() if row['name'] is not None else ''
        if text:
            old_source_keys.add(
                'legacy:name:' + text.translate(_ASCII_LOWER_TABLE))
        else:
            old_source_keys.add(
                'legacy:pid:' + (str(row['pid'])
                                 if row['pid'] is not None else ''))
    key_sql = _history_key_sql('canon_uid', 'name', 'pid')
    query = (
        base_sql + saved_cte + _uid_name_map_cte('name_source', 'base') + ', '
        'resolved AS (SELECT base.*, ' + _canonical_uid_expr()
        + ' AS canon_uid FROM base), '
        'keyed AS (SELECT pid, name, score, ts, id, src, canon_uid AS uid, '
        + key_sql + ' AS driver_key FROM resolved), '
        'agg AS (SELECT driver_key, SUM(COALESCE(score, 0)) AS score, '
        'MAX(pid) AS max_pid, MAX(uid) AS uid '
        'FROM keyed GROUP BY driver_key), '
        'lname AS (SELECT driver_key, TRIM(name) AS name FROM ('
        'SELECT driver_key, name, ROW_NUMBER() OVER (PARTITION BY driver_key '
        'ORDER BY ts DESC, id DESC, src DESC) AS rn '
        "FROM keyed WHERE TRIM(COALESCE(name, '')) <> '') WHERE rn=1), "
        'lpid AS (SELECT driver_key, pid FROM ('
        'SELECT driver_key, pid, ROW_NUMBER() OVER (PARTITION BY driver_key '
        'ORDER BY ts DESC, id DESC, src DESC) AS rn '
        'FROM keyed WHERE pid IS NOT NULL) WHERE rn=1) '
        'SELECT a.driver_key, a.score, a.max_pid, a.uid, '
        "COALESCE(ln.name, '') AS last_name, lp.pid AS last_pid "
        'FROM agg a LEFT JOIN lname ln ON ln.driver_key=a.driver_key '
        'LEFT JOIN lpid lp ON lp.driver_key=a.driver_key')
    rows_to_insert = {}
    for row in conn.execute(query, (season_id, season_id)):
        key = row['driver_key']
        uid = row['uid'] or ''
        score = core._number(row['score'], 0) or 0
        last_pid = core._number(row['last_pid'], None, True)
        max_pid = core._number(row['max_pid'], None, True)
        if key.startswith('legacy:'):
            pid = max_pid if max_pid is not None else last_pid
        else:
            pid = last_pid
        name = row['last_name'] or (str(pid) if pid is not None else '')
        carry = existing.get(key, {}).get('carry', 0)
        rows_to_insert[key] = {
            'uid': uid,
            'pid': pid,
            'name': name,
            'points': score + carry,
            'carry': carry,
        }
    # Keep migrated points whose source rows are no longer present; saved
    # durable UID rows survive intact and legacy carry stays under its original
    # legacy key even when source rows merge into a durable UID.
    for key, old in existing.items():
        if key in rows_to_insert:
            continue
        pid = old['pid']
        durable_uid = (old['uid'] if (
            not key.startswith('legacy:') and old['uid'] and old['uid'] == key)
            else '')
        if durable_uid:
            rows_to_insert[key] = {
                'uid': durable_uid,
                'pid': pid,
                'name': old['name'] or (str(pid) if pid is not None else ''),
                'points': (old['points'] if old['points'] >= old['carry']
                           else old['carry']),
                'carry': old['carry'],
            }
            continue
        key_has_source = key in old_source_keys
        if not key_has_source:
            rows_to_insert[key] = {
                'uid': '',
                'pid': pid,
                'name': old['name'] or (str(pid) if pid is not None else ''),
                'points': (old['points'] if old['points'] >= old['carry']
                           else old['carry']),
                'carry': old['carry'],
            }
            continue
        if old['carry'] <= 0:
            continue
        rows_to_insert[key] = {
            'uid': '',
            'pid': pid,
            'name': old['name'] or (str(pid) if pid is not None else ''),
            'points': old['carry'],
            'carry': old['carry'],
        }

    conn.execute('DELETE FROM season_points WHERE season_id=?', (season_id,))
    conn.executemany('''INSERT INTO season_points(
            season_id,driver_key,driver_uid,pid,name,points,legacy_carry)
        VALUES(?,?,?,?,?,?,?)''',
        [(season_id, key, item['uid'], item['pid'], item['name'],
          item['points'], item['carry'])
         for key, item in rows_to_insert.items()])


def _touch_player(conn, pid, name, ts):
    conn.execute('''CREATE TABLE IF NOT EXISTS player_presence(
        pid INTEGER NOT NULL, ts INTEGER NOT NULL, name TEXT)''')
    conn.execute('INSERT INTO player_presence(pid,ts,name) VALUES(?,?,?)',
                 (pid, ts, core._name(name, str(pid))))
    row = conn.execute('SELECT MIN(ts),MAX(ts),MAX(name) FROM player_presence WHERE pid=?', (pid,)).fetchone()
    conn.execute('''INSERT INTO players(pid,name,first_seen,last_seen) VALUES(?,?,?,?)
        ON CONFLICT(pid) DO UPDATE SET name=excluded.name,first_seen=MIN(players.first_seen,excluded.first_seen),
        last_seen=MAX(players.last_seen,excluded.last_seen)''',
        (pid, core._name(name, str(pid)), row[0], row[1]))


def _process_event(conn, event):
    ts = core._number(event.get('ts'), int(time.time()), True)
    kind = event.get('type')
    data = event.get('data')
    if not isinstance(data, dict):
        return
    if kind == 'race_start':
        race_id = core._name(data.get('race_id'))
        if not race_id:
            return
        active = conn.execute('SELECT id FROM seasons WHERE active=1').fetchone()
        conn.execute('''INSERT INTO races(id,mode,format,car,track,started_at,season_id)
            VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
            mode=excluded.mode,format=excluded.format,car=excluded.car,track=excluded.track,
            started_at=COALESCE(races.started_at,excluded.started_at),
            season_id=COALESCE(races.season_id,excluded.season_id)''',
            (race_id, core._name(data.get('mode')), core._name(data.get('format')),
             core._name(data.get('car')), core._name(data.get('track')), ts,
             active['id'] if active else None))
        participants = data.get('participants')
        if isinstance(participants, list):
            for participant in participants:
                if isinstance(participant, dict):
                    pid = core._pid(participant.get('pid'))
                    if pid is not None:
                        _touch_player(conn, pid, participant.get('name'), ts)
                        participant_uid = _sanitize_driver_uid(
                            participant.get('uid'), pid)
                        conn.execute('''INSERT INTO race_participants(
                                race_id,pid,name,driver_uid) VALUES(?,?,?,?)
                            ON CONFLICT(race_id,pid) DO UPDATE SET
                            name=excluded.name,
                            driver_uid=CASE WHEN excluded.driver_uid<>''
                                THEN excluded.driver_uid
                                ELSE race_participants.driver_uid END''',
                            (race_id, pid,
                             core._name(participant.get('name'), str(pid)),
                             participant_uid))
    elif kind == 'race_finish':
        race_id = core._name(data.get('race_id'))
        if not race_id:
            return
        conn.execute('INSERT OR IGNORE INTO races(id,started_at) VALUES(?,?)', (race_id, ts))
        pid = _upsert_result(conn, race_id, data)
        if pid is not None:
            _touch_player(conn, pid, data.get('name'), ts)
            _refresh_player_stats(conn, pid)
    elif kind == 'race_end':
        race_id = core._name(data.get('race_id'))
        if not race_id:
            return
        conn.execute('INSERT OR IGNORE INTO races(id,started_at) VALUES(?,?)', (race_id, ts))
        conn.execute('UPDATE races SET ended_at=?,reason=? WHERE id=?',
                     (ts, core._name(data.get('reason')), race_id))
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
    elif kind == 'race_amend':
        race_id = core._name(data.get('race_id'))
        if not race_id:
            return
        results = data.get('results')
        touched = set()
        if isinstance(results, list):
            for item in results:
                pid = _upsert_result(conn, race_id, item)
                if pid is not None:
                    touched.add(pid)
                    _touch_player(conn, pid, item.get('name'), ts)
        race = conn.execute('SELECT season_id FROM races WHERE id=?', (race_id,)).fetchone()
        if race and race['season_id'] is not None:
            _rebuild_season_points(conn, race['season_id'])
        for row in conn.execute('SELECT pid FROM race_results WHERE race_id=?', (race_id,)):
            if row['pid'] is not None:
                touched.add(row['pid'])
        for pid in touched:
            _refresh_player_stats(conn, pid)
    elif kind == 'incident':
        conn.execute('''INSERT INTO incidents(race_id,ts,pid,name,kind,detail,other_pid,other_name)
            VALUES(?,?,?,?,?,?,?,?)''',
            (core._name(data.get('race_id')) or None, ts, core._pid(data.get('pid')),
             core._name(data.get('name')), core._name(data.get('kind')), core._name(data.get('detail')),
             core._pid(data.get('other_pid')), core._name(data.get('other_name'))))
        pid = core._pid(data.get('pid'))
        if pid is not None:
            _touch_player(conn, pid, data.get('name'), ts)
    elif kind == 'mission_complete':
        pid = core._pid(data.get('pid'))
        if pid is None:
            return
        raw_score = data.get('score')
        if isinstance(raw_score, float) and not raw_score.is_integer():
            return
        score = core._number(raw_score, None, True)
        if score is None or score < 0 or score > 5000:
            return
        stars = 0
        if 'stars' in data:
            raw_stars = data.get('stars')
            if isinstance(raw_stars, float) and not raw_stars.is_integer():
                return
            stars = core._number(raw_stars, None, True)
            if stars is None or stars < 0 or stars > 5:
                return
        distance = 0
        if 'distance' in data:
            distance = core._number(data.get('distance'), None)
            if distance is None or distance < 0 or distance > 50000:
                return
        duration = 0
        if 'time' in data:
            duration = core._number(data.get('time'), None)
            if duration is None or duration < 0:
                return
        active = conn.execute('SELECT id FROM seasons WHERE active=1').fetchone()
        season_id = active['id'] if active else None
        penalties = _sanitize_mission_penalties(data.get('penalties'))
        uid = _sanitize_driver_uid(data.get('uid'), pid)
        conn.execute('''INSERT INTO mission_results(pid,name,format,tariff,score,stars,
                distance,time,reason,ts,season_id,penalties,driver_uid)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            (pid, core._name(data.get('name'), str(pid)),
             core._name(data.get('format')), core._name(data.get('tariff')),
             score, stars, distance, duration,
             core._name(data.get('reason')), ts, season_id, penalties, uid))
        _touch_player(conn, pid, data.get('name'), ts)
        if season_id is not None:
            _rebuild_season_points(conn, season_id)
    elif kind in ('player_join', 'player_leave'):
        pid = core._pid(data.get('pid'))
        if pid is not None:
            _touch_player(conn, pid, data.get('name'), ts)


def _mission_select_sql(columns):
    penalties = ("COALESCE(penalties, '')"
                 if 'penalties' in columns else "''")
    uid = ("COALESCE(driver_uid, '')"
           if 'driver_uid' in columns else "''")
    return ("SELECT id, ts, pid, name, format, tariff, score, stars, distance, time, "
            "reason, season_id, " + penalties + " AS penalties, " + uid +
            " AS driver_uid FROM mission_results")


def _mission_output(row):
    item = {
        'id': row['id'], 'ts': row['ts'], 'pid': row['pid'], 'name': row['name'],
        'format': row['format'], 'tariff': row['tariff'], 'score': row['score'],
        'stars': row['stars'], 'distance': row['distance'], 'time': row['time'],
        'reason': row['reason'], 'season_id': row['season_id'],
        'penalties': _sanitize_mission_penalties(row.get('penalties')),
        'uid': _sanitize_driver_uid(row.get('driver_uid'), row.get('pid')),
    }
    return item


def _mission_stats(rows):
    total = len(rows)
    completed = 0
    earned = 0
    stars_values = []
    distance_values = []
    for row in rows:
        if (row.get('reason') or '') == 'completed':
            completed += 1
        earned += core._number(row.get('score'), 0) or 0
        stars = core._number(row.get('stars'), None)
        if stars is not None and stars > 0:
            stars_values.append(stars)
        distance = core._number(row.get('distance'), None)
        if distance is not None:
            distance_values.append(distance)
    avg_stars = sum(stars_values) / len(stars_values) if stars_values else 0
    avg_distance = sum(distance_values) / len(distance_values) if distance_values else 0
    return {
        'total': total,
        'completed': completed,
        'failed': total - completed,
        'earned': int(round(float(earned))),
        'avg_stars': round(float(avg_stars), 1),
        'avg_distance': round(float(avg_distance), 1),
    }


def _all_time_leaderboard(conn):
    tables = {row[0] for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    selects = []
    if 'race_results' in tables:
        race_cols = _table_columns(conn, 'race_results')
        race_uid = ('rr.driver_uid' if 'driver_uid' in race_cols else "''")
        selects.append(
            'SELECT COALESCE(rr.score, 0) AS score, rr.pid AS pid, '
            'rr.name AS name, ' + _history_uid_sql(race_uid) + ' AS uid, '
            'COALESCE(r.ended_at, r.started_at, 0) AS ts, rr.id AS id, '
            '0 AS src FROM race_results rr '
            'LEFT JOIN races r ON r.id=rr.race_id')
    if 'mission_results' in tables:
        mission_cols = _table_columns(conn, 'mission_results')
        mission_uid = ('driver_uid' if 'driver_uid' in mission_cols else "''")
        selects.append(
            'SELECT COALESCE(score, 0) AS score, pid AS pid, name AS name, '
            + _history_uid_sql(mission_uid) + ' AS uid, '
            'COALESCE(ts, 0) AS ts, id AS id, 1 AS src '
            'FROM mission_results')
    if not selects:
        return []
    key_sql = _history_key_sql('canon_uid', 'name', 'pid')
    query = (
        'WITH unified AS (' + ' UNION ALL '.join(selects) + '), '
        "base AS (SELECT score, pid, name, ts, id, src, uid FROM unified "
        "WHERE uid <> '' OR TRIM(COALESCE(name, '')) <> '' OR pid IS NOT NULL), "
        + _uid_name_map_cte() + ', '
        'resolved AS (SELECT base.*, ' + _canonical_uid_expr()
        + ' AS canon_uid FROM base), '
        'keyed AS (SELECT score, pid, name, ts, id, src, canon_uid AS uid, '
        + key_sql + ' AS driver_key FROM resolved), '
        'agg AS (SELECT driver_key, SUM(COALESCE(score, 0)) AS score, '
        'MAX(pid) AS max_pid, MAX(uid) AS uid '
        'FROM keyed GROUP BY driver_key), '
        'lname AS (SELECT driver_key, TRIM(name) AS name FROM ('
        'SELECT driver_key, name, ROW_NUMBER() OVER (PARTITION BY driver_key '
        'ORDER BY ts DESC, id DESC, src DESC) AS rn '
        "FROM keyed WHERE TRIM(COALESCE(name, '')) <> '') WHERE rn=1), "
        'lpid AS (SELECT driver_key, pid FROM ('
        'SELECT driver_key, pid, ROW_NUMBER() OVER (PARTITION BY driver_key '
        'ORDER BY ts DESC, id DESC, src DESC) AS rn '
        'FROM keyed WHERE pid IS NOT NULL) WHERE rn=1), '
        'result AS (SELECT a.driver_key, a.score, a.uid, '
        "COALESCE(CAST(CASE WHEN a.uid <> '' THEN lp.pid "
        'WHEN a.max_pid IS NOT NULL THEN a.max_pid ELSE lp.pid END AS TEXT), \'\') '
        'AS pid_text, '
        'CASE WHEN a.uid <> \'\' THEN lp.pid '
        'WHEN a.max_pid IS NOT NULL THEN a.max_pid ELSE lp.pid END AS pid, '
        "COALESCE(ln.name, '') AS latest_name "
        'FROM agg a LEFT JOIN lname ln ON ln.driver_key=a.driver_key '
        'LEFT JOIN lpid lp ON lp.driver_key=a.driver_key), '
        'named AS (SELECT driver_key, score, uid, pid, '
        "CASE WHEN latest_name <> '' THEN latest_name "
        "ELSE pid_text END AS name FROM result) "
        'SELECT driver_key, score, uid, pid, name FROM named '
        'ORDER BY score DESC, LOWER(name) ASC, driver_key ASC LIMIT 500')
    leaderboard = []
    for row in conn.execute(query):
        leaderboard.append({
            'uid': row['uid'] or '',
            'pid': row['pid'],
            'name': row['name'] or '',
            'points': int(round(float(core._number(row['score'], 0) or 0))),
        })
    return leaderboard


def _missions_module_enabled(runtime):
    manifest_path = getattr(runtime, 'module_manifest_path', None)
    if not manifest_path:
        return True
    try:
        from . import p0_modules
    except ImportError:
        import p0_modules
    return p0_modules._module_flag_enabled(manifest_path, 'missions')


def _missions_pending_restart(db_path):
    try:
        from . import p0_modules
    except ImportError:
        import p0_modules
    try:
        return bool(p0_modules._module_pending(db_path))
    except Exception:
        return False


def _ingest(db_path, events_path):
    """Consume only complete lines, retaining an unfinished line's byte offset.

    Rotation-aware: a renamed generation (new or legacy ``.1``) is drained
    from the saved cursor before the new current file is read, and the same
    pass advances the registered notification cursor.  See ``events_journal``.
    """
    try:
        from . import events_journal
    except ImportError:
        import events_journal
    return events_journal.pump(db_path, events_path, _process_event)


def _bus_routes_error(message, status, code):
    return jsonify({'success': False, 'error': message, 'code': code}), status


def _wait_bus_route_ack(req):
    """Poll bus_routes_ack.txt until an ack for ``req`` arrives or timeout."""
    deadline = time.monotonic() + BUS_ROUTES_SYNC_TIMEOUT
    while True:
        try:
            ack = events_api.load_bus_route_ack(req)
            if ack is not None:
                return ack
        except OSError:
            pass
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        delay = BUS_ROUTES_SYNC_INTERVAL
        if delay > remaining:
            delay = remaining
        if delay > 0:
            time.sleep(delay)


def _wait_player_reset_ack(req):
    """Poll player_reset_ack.txt until an ack for ``req`` arrives or timeout."""
    deadline = time.monotonic() + PLAYER_RESET_SYNC_TIMEOUT
    while True:
        try:
            ack = events_api.load_player_reset_ack(req)
            if ack is not None:
                return ack
        except OSError:
            pass
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        delay = PLAYER_RESET_SYNC_INTERVAL
        if delay > remaining:
            delay = remaining
        if delay > 0:
            time.sleep(delay)


def register_history_routes(app, runtime):
    db_path = runtime.db_path

    @app.get('/api/p0/history')
    @runtime.p0_endpoint(requires_history=True)
    def p0_history():
        limit = core._int_arg('limit', 50, 1, 200)
        with core._connect(db_path) as conn:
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

    @app.get('/api/p0/missions')
    @runtime.p0_endpoint()
    def p0_missions():
        limit = core._int_arg('limit', 50, 1, 200)
        raw_season = request.args.get('season_id')
        if raw_season is None:
            season_id = None
        else:
            try:
                season_id = int(raw_season)
            except (TypeError, ValueError, OverflowError):
                return core._response_error('season_id must be a positive integer', 400)
            if season_id < 1 or season_id > MAX_SEASON_ID:
                return core._response_error('season_id must be a positive integer', 400)
        summary = {'total': 0, 'completed': 0, 'failed': 0,
                   'earned': 0, 'avg_stars': 0, 'avg_distance': 0, 'drivers': 0}
        top_drivers = []
        missions = []
        with core._connect(db_path) as conn:
            table = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='mission_results'").fetchone()
            if table:
                mission_cols = _table_columns(conn, 'mission_results')
                where = ''
                params = []
                if season_id is not None:
                    where = ' WHERE season_id=?'
                    params = [season_id]
                uid_raw = ('driver_uid' if 'driver_uid' in mission_cols else "''")
                uid_expr = _history_uid_sql(uid_raw)
                base_sql = (
                    'WITH base AS (SELECT COALESCE(score, 0) AS score, '
                    'stars, distance, reason, pid, name, ' + uid_expr +
                    ' AS uid FROM mission_results' + where + '), ')
                key_sql = _history_key_sql('canon_uid', 'name', 'pid')
                summary_row = conn.execute(
                    base_sql + _uid_name_map_cte() + ', '
                    'resolved AS (SELECT base.*, ' + _canonical_uid_expr()
                    + ' AS canon_uid FROM base), '
                    'keyed AS (SELECT *, ' + key_sql + ' AS driver_key FROM resolved) '
                    'SELECT COUNT(*) AS total, '
                    "COALESCE(SUM(CASE WHEN COALESCE(reason, '')='completed' "
                    'THEN 1 ELSE 0 END), 0) AS completed, '
                    'COALESCE(SUM(score), 0) AS score, '
                    'AVG(CASE WHEN stars > 0 THEN stars END) AS avg_stars, '
                    'AVG(distance) AS avg_distance, '
                    'COUNT(DISTINCT driver_key) AS drivers FROM keyed',
                    params).fetchone()
                total = int(summary_row['total'] or 0)
                completed = int(summary_row['completed'] or 0)
                summary.update({
                    'total': total,
                    'completed': completed,
                    'failed': total - completed,
                    'earned': int(round(float(summary_row['score'] or 0))),
                    'avg_stars': round(float(summary_row['avg_stars'] or 0), 1),
                    'avg_distance': round(float(summary_row['avg_distance'] or 0), 1),
                    'drivers': int(summary_row['drivers'] or 0),
                })
                if total:
                    top_rows = conn.execute(
                        'WITH base AS (SELECT id, ts, pid, name, '
                        'COALESCE(score, 0) AS score, stars, ' + uid_expr +
                        ' AS uid FROM mission_results' + where + '), '
                        + _uid_name_map_cte() + ', '
                        'resolved AS (SELECT base.*, ' + _canonical_uid_expr()
                        + ' AS canon_uid FROM base), '
                        'keyed AS (SELECT id, ts, pid, name, score, stars, '
                        'canon_uid AS uid, '
                        + key_sql + ' AS driver_key FROM resolved), '
                        'agg AS (SELECT driver_key, COUNT(*) AS missions, '
                        'SUM(score) AS score, '
                        'AVG(CASE WHEN stars > 0 THEN stars END) AS avg_stars, '
                        'MAX(pid) AS max_pid, MAX(uid) AS uid '
                        'FROM keyed GROUP BY driver_key), '
                        'lname AS (SELECT driver_key, TRIM(name) AS name FROM ('
                        'SELECT driver_key, name, ROW_NUMBER() OVER ('
                        'PARTITION BY driver_key ORDER BY ts DESC, id DESC) AS rn '
                        "FROM keyed WHERE TRIM(COALESCE(name, '')) <> '') "
                        'WHERE rn=1), '
                        'lpid AS (SELECT driver_key, pid FROM ('
                        'SELECT driver_key, pid, ROW_NUMBER() OVER ('
                        'PARTITION BY driver_key ORDER BY ts DESC, id DESC) AS rn '
                        'FROM keyed WHERE pid IS NOT NULL) WHERE rn=1), '
                        'merged AS (SELECT a.driver_key, a.missions, a.score, '
                        'COALESCE(a.avg_stars, 0) AS avg_stars, a.uid, '
                        "CASE WHEN a.uid <> '' THEN lp.pid "
                        'WHEN a.max_pid IS NOT NULL THEN a.max_pid ELSE lp.pid END AS pid, '
                        "COALESCE(ln.name, '') AS latest_name "
                        'FROM agg a LEFT JOIN lname ln ON ln.driver_key=a.driver_key '
                        'LEFT JOIN lpid lp ON lp.driver_key=a.driver_key), '
                        'named AS (SELECT driver_key, missions, score, avg_stars, '
                        'uid, pid, '
                        "CASE WHEN latest_name <> '' THEN latest_name "
                        "ELSE COALESCE(CAST(pid AS TEXT), '') END AS name "
                        'FROM merged) '
                        'SELECT driver_key, missions, score, avg_stars, uid, pid, name '
                        'FROM named ORDER BY score DESC, missions DESC, '
                        'LOWER(name) ASC, driver_key ASC LIMIT 10',
                        params).fetchall()
                    for row in top_rows:
                        top_drivers.append({
                            'pid': row['pid'],
                            'name': row['name'] or '',
                            'missions': int(row['missions']),
                            'score': int(round(float(row['score'] or 0))),
                            'avg_stars': round(float(row['avg_stars'] or 0), 1),
                            'uid': row['uid'] or '',
                        })
                    mission_rows = conn.execute(
                        _mission_select_sql(mission_cols) + where +
                        ' ORDER BY ts DESC, id DESC LIMIT ?',
                        params + [limit]).fetchall()
                    missions = [_mission_output(dict(item)) for item in mission_rows]
        return jsonify({'success': True,
                        'module_enabled': _missions_module_enabled(runtime),
                        'pending_restart': _missions_pending_restart(db_path),
                        'summary': summary, 'top_drivers': top_drivers,
                        'missions': missions, 'season_id': season_id})

    @app.get('/api/p0/missions/config')
    @runtime.p0_endpoint()
    def p0_missions_config_get():
        return jsonify({'success': True, **events_api.mission_config_payload()})

    @app.post('/api/p0/missions/config')
    @runtime.p0_endpoint(mutate=True)
    def p0_missions_config_save():
        data = core._json_body()
        with events_api._EVENTS_POOL_LOCK:
            cfg = events_api.save_mission_config(data)
        if hasattr(runtime, 'audited'):
            runtime.audited('missions.config.save', {
                'taxi_classes': cfg['taxi_classes'],
                'delivery_classes': cfg['delivery_classes'],
                'offer_timeout': cfg['offer_timeout'],
                'active_timeout': cfg['active_timeout'],
                'class_overrides': len(cfg['class_overrides']),
                'tariff_scale': cfg['tariff_scale'],
                'taxi_damage_limit': cfg['taxi_damage_limit'],
                'harsh_cooldown': cfg['harsh_cooldown'],
                'loading_timeout': cfg['loading_timeout'],
                'trip_extra_time': cfg['trip_extra_time'],
                'rating_window': cfg['rating_window'],
                'pickup_grace': cfg['pickup_grace'],
                'pickup_late_fee': cfg['pickup_late_fee'],
                'waiting_free_seconds': cfg['waiting_free_seconds'],
                'waiting_pay_per_sec': cfg['waiting_pay_per_sec'],
                'rating_bonus_max': cfg['rating_bonus_max'],
                'cargo_weight_bonus_max': cfg['cargo_weight_bonus_max'],
                'events_enabled': cfg['events_enabled'],
                'no_show_chance': cfg['no_show_chance'],
                'address_change_chance': cfg['address_change_chance'],
                'multi_stop_enabled': cfg['multi_stop_enabled'],
                'multi_stop_chance': cfg['multi_stop_chance'],
                'chaining_enabled': cfg['chaining_enabled'],
            })
        return jsonify({'success': True, **events_api.mission_config_payload(cfg)})

    @app.get('/api/p0/missions/bus-routes')
    @runtime.p0_endpoint()
    def p0_bus_routes():
        try:
            routes = events_api.load_bus_routes()
        except OSError:
            return _bus_routes_error(
                'Unable to read bus routes', 503, 'bus_routes_read_failed')
        maps = sorted({route['map_key'] for route in routes})
        return jsonify({'success': True, 'routes': routes,
                        'count': len(routes), 'maps': maps})

    @app.delete('/api/p0/missions/bus-routes/<int:route_id>')
    @runtime.p0_endpoint(mutate=True)
    def p0_bus_route_delete(route_id):
        if route_id < 1 or route_id > 1000000000:
            return core._response_error('Bus route not found', 404)
        try:
            routes = events_api.load_bus_routes()
        except OSError:
            return _bus_routes_error(
                'Unable to read bus routes', 503, 'bus_routes_read_failed')
        route = next((item for item in routes if item['id'] == route_id), None)
        if route is None:
            return core._response_error('Bus route not found', 404)
        if hasattr(runtime, 'audited'):
            try:
                runtime.audited('missions.bus_route.delete.requested', {
                    'id': route_id,
                    'map_key': route.get('map_key'),
                    'route_no': route.get('route_no'),
                    'removed': 1,
                })
            except Exception:
                current_app.logger.warning(
                    'Failed to audit bus route delete request for id %s',
                    route_id, exc_info=True)
                return _bus_routes_error(
                    'Unable to record bus route audit', 503,
                    'bus_routes_audit_failed')
        req = secrets.token_hex(8)
        try:
            sent = bool(events_api.send_events_cmd(
                'BUS_ROUTE_DELETE|%d|%s' % (route_id, req)))
        except Exception:
            sent = False
        if not sent:
            return _bus_routes_error(
                'Bus route command could not be sent', 503, 'bus_routes_cmd_failed')

        ack = _wait_bus_route_ack(req)
        if ack is None:
            return _bus_routes_error(
                'Server did not confirm bus route deletion', 503,
                'bus_routes_sync_timeout')
        if ack['status'] == 'missing':
            return _bus_routes_error(
                'Bus route not found', 404, 'bus_route_not_found')
        if ack['status'] != 'ok':
            return _bus_routes_error(
                'Server could not apply bus route deletion', 503,
                'bus_routes_apply_failed')
        if hasattr(runtime, 'audited'):
            try:
                runtime.audited('missions.bus_route.delete', {
                    'id': route_id,
                    'map_key': route.get('map_key'),
                    'route_no': route.get('route_no'),
                    'removed': ack.get('removed', 1),
                })
            except Exception:
                current_app.logger.warning(
                    'Failed to write bus route delete audit for id %s',
                    route_id, exc_info=True)
        try:
            latest = events_api.load_bus_routes()
        except OSError:
            return jsonify({'success': True, 'ok': True, 'id': route_id,
                            'routes': None, 'refresh_failed': True})
        return jsonify({'success': True, 'ok': True, 'id': route_id,
                        'routes': latest, 'count': len(latest)})

    @app.delete('/api/p0/missions/bus-routes')
    @runtime.p0_endpoint(mutate=True)
    def p0_bus_routes_clear():
        try:
            routes = events_api.load_bus_routes()
        except OSError:
            return _bus_routes_error(
                'Unable to read bus routes', 503, 'bus_routes_read_failed')
        if not routes:
            return jsonify({'success': True, 'ok': True, 'routes': [],
                            'count': 0, 'removed': 0})
        current_max_id = max(route['id'] for route in routes)
        raw_snapshot = request.args.get('snapshot_max_id')
        requested_snapshot = None
        if raw_snapshot is not None:
            try:
                parsed_snapshot = int(str(raw_snapshot).strip())
            except (TypeError, ValueError, OverflowError):
                parsed_snapshot = None
            if parsed_snapshot is not None and 1 <= parsed_snapshot <= 1000000000:
                requested_snapshot = parsed_snapshot
        snapshot_max_id = (current_max_id if requested_snapshot is None
                           else min(requested_snapshot, current_max_id))
        confirmed_count = sum(1 for route in routes
                              if route['id'] <= snapshot_max_id)
        if hasattr(runtime, 'audited'):
            try:
                runtime.audited('missions.bus_routes.clear.requested', {
                    'removed': confirmed_count,
                    'snapshot_max_id': snapshot_max_id,
                })
            except Exception:
                current_app.logger.warning(
                    'Failed to audit bus routes clear request', exc_info=True)
                return _bus_routes_error(
                    'Unable to record bus routes audit', 503,
                    'bus_routes_audit_failed')
        req = secrets.token_hex(8)
        try:
            sent = bool(events_api.send_events_cmd(
                'BUS_ROUTES_CLEAR|%s|%d' % (req, snapshot_max_id)))
        except Exception:
            sent = False
        if not sent:
            return _bus_routes_error(
                'Bus route command could not be sent', 503, 'bus_routes_cmd_failed')

        ack = _wait_bus_route_ack(req)
        if ack is None:
            return _bus_routes_error(
                'Server did not confirm bus route clearing', 503,
                'bus_routes_sync_timeout')
        if ack['status'] != 'ok':
            return _bus_routes_error(
                'Server could not apply bus routes clear', 503,
                'bus_routes_apply_failed')
        removed = ack.get('removed', 0)
        if hasattr(runtime, 'audited'):
            try:
                runtime.audited('missions.bus_routes.clear', {
                    'removed': removed,
                })
            except Exception:
                current_app.logger.warning(
                    'Failed to write bus routes clear audit', exc_info=True)
        try:
            latest = events_api.load_bus_routes()
        except OSError:
            return jsonify({'success': True, 'ok': True, 'routes': None,
                            'removed': removed, 'refresh_failed': True})
        return jsonify({'success': True, 'ok': True, 'routes': latest,
                        'count': len(latest), 'removed': removed})

    @app.get('/api/p0/players')
    @runtime.p0_endpoint(requires_history=True)
    def p0_players():
        limit = core._int_arg('limit', 100, 1, 500)
        with core._connect(db_path) as conn:
            players = [dict(row) for row in conn.execute(
                'SELECT * FROM players ORDER BY wins DESC,podiums DESC,races DESC,name LIMIT ?', (limit,))]
        return jsonify({'success': True, 'players': players})

    @app.get('/api/p0/players/<int:pid>')
    @runtime.p0_endpoint(requires_history=True)
    def p0_player(pid):
        with core._connect(db_path) as conn:
            player = conn.execute('SELECT * FROM players WHERE pid=?', (pid,)).fetchone()
            if not player:
                return core._response_error('Player not found', 404)
            results = [dict(row) for row in conn.execute('''SELECT rr.*,r.mode,r.format,r.track,r.started_at,r.ended_at
                FROM race_results rr JOIN races r ON r.id=rr.race_id WHERE rr.pid=?
                ORDER BY COALESCE(r.ended_at,r.started_at) DESC LIMIT 50''', (pid,))]
            incidents = [dict(row) for row in conn.execute(
                'SELECT * FROM incidents WHERE pid=? OR other_pid=? ORDER BY ts DESC LIMIT 100', (pid, pid))]
        return jsonify({'success': True, 'player': dict(player), 'results': results, 'incidents': incidents})

    @app.get('/api/p0/players/uid/<uid>')
    @runtime.p0_endpoint(requires_history=True)
    def p0_player_uid(uid):
        clean_uid = _sanitize_driver_uid(uid)
        if not clean_uid:
            return core._response_error('Invalid driver UID', 400)
        with core._connect(db_path) as conn:
            tables = {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            mission_cols = (_table_columns(conn, 'mission_results')
                            if 'mission_results' in tables else set())
            race_cols = (_table_columns(conn, 'race_results')
                         if 'race_results' in tables else set())
            participant_cols = (_table_columns(conn, 'race_participants')
                                if 'race_participants' in tables else set())
            mission_ok = 'driver_uid' in mission_cols
            race_ok = 'driver_uid' in race_cols
            participant_ok = 'driver_uid' in participant_cols

            mission_total = 0
            mission_completed = 0
            mission_score = 0
            avg_stars = 0
            avg_distance = 0
            missions = []
            name_candidates = []
            pid_candidates = []
            timestamps = []

            if mission_ok:
                agg = conn.execute('''
                    SELECT COUNT(*) AS total,
                           COALESCE(SUM(CASE WHEN COALESCE(reason,'')='completed'
                                THEN 1 ELSE 0 END), 0) AS completed,
                           COALESCE(SUM(COALESCE(score, 0)), 0) AS score,
                           AVG(CASE WHEN stars > 0 THEN stars END) AS avg_stars,
                           AVG(distance) AS avg_distance
                      FROM mission_results WHERE driver_uid=?''',
                    (clean_uid,)).fetchone()
                mission_total = int(agg['total'] or 0)
                mission_completed = int(agg['completed'] or 0)
                mission_score = int(round(float(agg['score'] or 0)))
                avg_stars = round(float(agg['avg_stars'] or 0), 1)
                avg_distance = round(float(agg['avg_distance'] or 0), 1)
                mission_rows = conn.execute(
                    _mission_select_sql(mission_cols) +
                    ' WHERE driver_uid=? ORDER BY ts DESC, id DESC LIMIT 50',
                    (clean_uid,)).fetchall()
                missions = [_mission_output(dict(item)) for item in mission_rows]
                if mission_total:
                    last_ts = conn.execute(
                        'SELECT COALESCE(MAX(ts), 0) FROM mission_results '
                        'WHERE driver_uid=?', (clean_uid,)).fetchone()[0]
                    timestamps.append(int(last_ts or 0))
                latest_name = conn.execute(
                    "SELECT TRIM(name) AS name, ts, id FROM mission_results "
                    "WHERE driver_uid=? AND TRIM(COALESCE(name, '')) <> '' "
                    "ORDER BY ts DESC, id DESC LIMIT 1",
                    (clean_uid,)).fetchone()
                if latest_name:
                    name_candidates.append((
                        core._number(latest_name['ts'], 0, True) or 0,
                        core._number(latest_name['id'], 0, True) or 0,
                        1, latest_name['name']))
                latest_pid = conn.execute(
                    'SELECT pid, ts, id FROM mission_results '
                    'WHERE driver_uid=? AND pid IS NOT NULL '
                    'ORDER BY ts DESC, id DESC LIMIT 1',
                    (clean_uid,)).fetchone()
                if latest_pid:
                    pid_candidates.append((
                        core._number(latest_pid['ts'], 0, True) or 0,
                        core._number(latest_pid['id'], 0, True) or 0,
                        1, core._number(latest_pid['pid'], None, True)))

            races = 0
            race_score = 0
            if race_ok:
                agg = conn.execute(
                    'SELECT COUNT(*) AS races, '
                    'COALESCE(SUM(COALESCE(rr.score, 0)), 0) AS race_score '
                    'FROM race_results rr WHERE rr.driver_uid=?',
                    (clean_uid,)).fetchone()
                races = int(agg['races'] or 0)
                race_score = int(round(float(agg['race_score'] or 0)))
                if races:
                    last_ts = conn.execute(
                        'SELECT COALESCE(MAX(COALESCE(r.ended_at, r.started_at, 0)), 0) '
                        'FROM race_results rr LEFT JOIN races r ON r.id=rr.race_id '
                        'WHERE rr.driver_uid=?', (clean_uid,)).fetchone()[0]
                    timestamps.append(int(last_ts or 0))
                latest_name = conn.execute(
                    'SELECT TRIM(rr.name) AS name, '
                    'COALESCE(r.ended_at, r.started_at, 0) AS ts, rr.id AS id '
                    'FROM race_results rr LEFT JOIN races r ON r.id=rr.race_id '
                    "WHERE rr.driver_uid=? AND TRIM(COALESCE(rr.name, '')) <> '' "
                    'ORDER BY ts DESC, rr.id DESC LIMIT 1',
                    (clean_uid,)).fetchone()
                if latest_name:
                    name_candidates.append((
                        core._number(latest_name['ts'], 0, True) or 0,
                        core._number(latest_name['id'], 0, True) or 0,
                        0, latest_name['name']))
                latest_pid = conn.execute(
                    'SELECT rr.pid AS pid, '
                    'COALESCE(r.ended_at, r.started_at, 0) AS ts, rr.id AS id '
                    'FROM race_results rr LEFT JOIN races r ON r.id=rr.race_id '
                    'WHERE rr.driver_uid=? AND rr.pid IS NOT NULL '
                    'ORDER BY ts DESC, rr.id DESC LIMIT 1',
                    (clean_uid,)).fetchone()
                if latest_pid:
                    pid_candidates.append((
                        core._number(latest_pid['ts'], 0, True) or 0,
                        core._number(latest_pid['id'], 0, True) or 0,
                        0, core._number(latest_pid['pid'], None, True)))

            participant_found = False
            if participant_ok and not mission_total and not races:
                row = conn.execute(
                    'SELECT rp.pid AS pid, TRIM(rp.name) AS name, '
                    'COALESCE(r.ended_at, r.started_at, 0) AS ts '
                    'FROM race_participants rp '
                    'LEFT JOIN races r ON r.id=rp.race_id '
                    'WHERE rp.driver_uid=? ORDER BY ts DESC, rp.pid DESC LIMIT 1',
                    (clean_uid,)).fetchone()
                if row:
                    participant_found = True
                    ts = core._number(row['ts'], 0, True) or 0
                    timestamps.append(int(ts))
                    pid = core._number(row['pid'], None, True)
                    if pid is not None:
                        pid_candidates.append((int(ts), 0, 0, pid))
                    if row['name']:
                        name_candidates.append((int(ts), 0, 0, row['name']))

            if not mission_total and not races and not participant_found:
                return core._response_error('Driver not found', 404)

            name = ''
            if name_candidates:
                name = max(name_candidates, key=lambda item: item[:3])[3] or ''
            last_pid = None
            if pid_candidates:
                last_pid = max(pid_candidates, key=lambda item: item[:3])[3]
            last_seen = max(timestamps) if timestamps else 0
            player = {
                'name': name or (str(last_pid) if last_pid is not None else ''),
                'pid': last_pid,
                'uid': clean_uid,
                'last_seen': last_seen,
                'missions': mission_total,
                'completed': mission_completed,
                'failures': mission_total - mission_completed,
                'score': mission_score,
                'avg_stars': avg_stars,
                'avg_distance': avg_distance,
                'races': races,
                'race_score': race_score,
            }
        return jsonify({'success': True, 'uid': clean_uid,
                        'player': player, 'missions': missions})

    def _run_player_reset(uid, identity):
        name = identity['name']
        name_hex = identity['name_hex']
        requested = {'uid': uid, 'name': name}
        if hasattr(runtime, 'audited'):
            try:
                runtime.audited('player.stats.reset.requested', requested)
            except Exception:
                current_app.logger.warning(
                    'Failed to audit player stats reset request for uid %s',
                    uid, exc_info=True)
                return _bus_routes_error(
                    'Unable to record player stats reset audit', 503,
                    'player_reset_audit_failed')
        req = secrets.token_hex(8)
        command = 'RESET_PLAYER_STATS|%s|%s|%s' % (req, uid, name_hex)
        if len(command) > 300:
            name_hex = ''
            command = 'RESET_PLAYER_STATS|%s|%s|' % (req, uid)
        try:
            sent = bool(events_api.send_events_cmd(command))
        except Exception:
            current_app.logger.warning(
                'Failed to queue RESET_PLAYER_STATS for uid %s', uid,
                exc_info=True)
            sent = False
        if not sent:
            current_app.logger.warning(
                'RESET_PLAYER_STATS was not queued for uid %s', uid)
            return _bus_routes_error(
                'Player stats reset command could not be sent', 503,
                'player_reset_cmd_failed')
        ack = _wait_player_reset_ack(req)
        if ack is None:
            return _bus_routes_error(
                'Server did not confirm player stats reset', 503,
                'player_reset_sync_timeout')
        if ack.get('status') == 'partial':
            return jsonify({
                'success': False, 'ok': False,
                'error': 'Server partially applied player stats reset',
                'code': 'player_reset_apply_failed',
                'server_partial': True,
            }), 503
        if ack.get('status') != 'ok':
            return _bus_routes_error(
                'Server could not apply player stats reset', 503,
                'player_reset_apply_failed')
        try:
            with core._DB_LOCK, core._connect(db_path) as conn:
                removed, refreshed = _reset_player_stats_db(conn, uid)
        except Exception:
            current_app.logger.exception(
                'Failed to delete player stats after server ack for uid %s', uid)
            return jsonify({
                'success': False, 'ok': False,
                'error': 'Failed to update player stats database',
                'code': 'player_reset_db_failed',
                'uid': uid, 'name': name, 'server_reset': True,
            }), 503
        if hasattr(runtime, 'audited'):
            try:
                runtime.audited('player.stats.reset', {
                    'uid': uid,
                    'name': name,
                    'removed': removed,
                    'players_refreshed': refreshed,
                    'req': req,
                })
            except Exception:
                current_app.logger.warning(
                    'Failed to write player stats reset audit for uid %s',
                    uid, exc_info=True)
        return jsonify({
            'success': True, 'ok': True, 'uid': uid, 'name': name,
            'removed': removed, 'players_refreshed': refreshed,
            'server_reset': True,
        })

    @app.post('/api/p0/players/uid/<uid>/reset-stats')
    @runtime.p0_endpoint(mutate=True)
    def p0_player_uid_reset_stats(uid):
        clean_uid = _sanitize_driver_uid(uid)
        if not clean_uid:
            return core._response_error('Invalid driver UID', 400)
        with core._connect(db_path) as conn:
            identity = _uid_reset_identity(conn, clean_uid)
        if identity is None:
            return core._response_error('Driver not found', 404)
        return _run_player_reset(clean_uid, identity)

    @app.get('/api/p0/leaderboard')
    @runtime.p0_endpoint(requires_history=True)
    def p0_leaderboard():
        season_id = request.args.get('season_id', type=int)
        if season_id is not None and (season_id < 1 or season_id > MAX_SEASON_ID):
            return core._response_error('season_id must be a positive integer', 400)
        with core._connect(db_path) as conn:
            if season_id is None:
                active = conn.execute('SELECT id FROM seasons WHERE active=1').fetchone()
                season_id = active['id'] if active else None
            if season_id is None:
                leaderboard = _all_time_leaderboard(conn)
            else:
                leaderboard = _season_leaderboard(conn, season_id)
        return jsonify({'success': True, 'season_id': season_id, 'leaderboard': leaderboard})

    @app.get('/api/p0/seasons')
    @runtime.p0_endpoint(requires_history=True)
    def p0_seasons():
        with core._connect(db_path) as conn:
            seasons = [dict(row) for row in conn.execute('SELECT * FROM seasons ORDER BY starts_at DESC,id DESC')]
        return jsonify({'success': True, 'seasons': seasons})

    @app.post('/api/p0/seasons')
    @runtime.p0_endpoint(mutate=True, requires_history=True)
    def p0_season_create():
        data = core._json_body()
        name = core._name(data.get('name'))
        if not name or len(name) > 100:
            raise ValueError('Season name is required (maximum 100 characters)')
        starts = core._number(data.get('starts_at'), int(time.time()), True)
        ends = core._number(data.get('ends_at'), None, True)
        if ends is not None and ends < starts:
            raise ValueError('ends_at must not be before starts_at')
        with core._DB_LOCK, core._connect(db_path) as conn:
            cur = conn.execute('INSERT INTO seasons(name,starts_at,ends_at) VALUES(?,?,?)', (name, starts, ends))
            season_id = cur.lastrowid
            core._audit(conn, session['user'], 'season.create', {'id': season_id, 'name': name})
        return jsonify({'success': True, 'id': season_id}), 201

    @app.post('/api/p0/seasons/<int:season_id>/activate')
    @runtime.p0_endpoint(mutate=True, requires_history=True)
    def p0_season_activate(season_id):
        with core._DB_LOCK, core._connect(db_path) as conn:
            if not conn.execute('SELECT 1 FROM seasons WHERE id=?', (season_id,)).fetchone():
                return core._response_error('Season not found', 404)
            conn.execute('UPDATE seasons SET active=0')
            conn.execute('UPDATE seasons SET active=1 WHERE id=?', (season_id,))
            core._audit(conn, session['user'], 'season.activate', {'id': season_id})
        return jsonify({'success': True, 'season_id': season_id})

    @app.get('/api/p0/incidents')
    @runtime.p0_endpoint(requires_history=True)
    def p0_incidents():
        limit = core._int_arg('limit', 100, 1, 500)
        race_id = request.args.get('race_id')
        with core._connect(db_path) as conn:
            if race_id:
                rows = conn.execute('SELECT * FROM incidents WHERE race_id=? ORDER BY ts DESC LIMIT ?', (race_id, limit))
            else:
                rows = conn.execute('SELECT * FROM incidents ORDER BY ts DESC LIMIT ?', (limit,))
            incidents = [dict(row) for row in rows]
        return jsonify({'success': True, 'incidents': incidents})

    @app.get('/api/p0/incidents/timeline')
    @runtime.p0_endpoint(requires_history=True)
    def p0_incidents_timeline():
        limit = core._int_arg('limit', 100, 1, 500)
        race_id = request.args.get('race_id')
        with core._connect(db_path) as conn:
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
