"""P0 race history ingest, suspicion detection, player/season APIs."""
import re
import statistics
import time

from flask import jsonify, request, session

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
MISSION_PENALTIES_MAX_LENGTH = 200
MISSION_PENALTY_TOKEN_MAX_LENGTH = 64
_MISSION_PENALTY_TOKEN_RE = re.compile(r'[a-z][a-z_]*(?::\d+(?:\.\d+)?%?)?')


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
    conn.execute('''INSERT INTO race_results(race_id,pid,name,place,finish_time,penalty_sec,score,disq,dnf)
        VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(race_id,pid) DO UPDATE SET
        name=excluded.name,place=excluded.place,finish_time=excluded.finish_time,
        penalty_sec=excluded.penalty_sec,score=excluded.score,disq=excluded.disq,dnf=excluded.dnf''',
        (race_id, pid, core._name(item.get('name'), str(pid)), place, finish_time, penalty, score, disq, dnf))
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
    conn.execute('''INSERT INTO season_points(season_id,pid,name,points)
        SELECT ?,MAX(pid),name,COALESCE(SUM(score),0) FROM (
            SELECT COALESCE(NULLIF(TRIM(rr.name),''),CAST(rr.pid AS TEXT)) AS name,
                   rr.pid AS pid,rr.score AS score
              FROM race_results rr JOIN races r ON r.id=rr.race_id
             WHERE r.season_id=? AND rr.pid IS NOT NULL
            UNION ALL
            SELECT COALESCE(NULLIF(TRIM(mr.name),''),CAST(mr.pid AS TEXT)) AS name,
                   mr.pid AS pid,mr.score AS score
              FROM mission_results mr
             WHERE mr.season_id=? AND mr.pid IS NOT NULL
        ) GROUP BY name''', (season_id, season_id, season_id))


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
                        conn.execute('''INSERT INTO race_participants(race_id,pid,name) VALUES(?,?,?)
                            ON CONFLICT(race_id,pid) DO UPDATE SET name=excluded.name''',
                            (race_id, pid, core._name(participant.get('name'), str(pid))))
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
        conn.execute('''INSERT INTO mission_results(pid,name,format,tariff,score,stars,
                distance,time,reason,ts,season_id,penalties) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',
            (pid, core._name(data.get('name'), str(pid)),
             core._name(data.get('format')), core._name(data.get('tariff')),
             score, stars, distance, duration,
             core._name(data.get('reason')), ts, season_id, penalties))
        _touch_player(conn, pid, data.get('name'), ts)
        if season_id is not None:
            _rebuild_season_points(conn, season_id)
    elif kind in ('player_join', 'player_leave'):
        pid = core._pid(data.get('pid'))
        if pid is not None:
            _touch_player(conn, pid, data.get('name'), ts)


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
                where = ''
                params = []
                if season_id is not None:
                    where = ' WHERE season_id=?'
                    params = [season_id]
                row = conn.execute(
                    "SELECT COUNT(*) AS total, "
                    "SUM(CASE WHEN COALESCE(reason,'')='completed' THEN 1 ELSE 0 END) AS completed, "
                    "SUM(CASE WHEN COALESCE(reason,'')='completed' THEN 0 ELSE 1 END) AS failed, "
                    "COALESCE(SUM(score), 0) AS earned, "
                    # Average across all recorded missions (including failed),
                    # matching the driver profile in /api/p0/leaderboard.
                    "COALESCE(AVG(stars), 0) AS avg_stars, "
                    "COALESCE(AVG(distance), 0) AS avg_distance, "
                    "COUNT(DISTINCT COALESCE(NULLIF(TRIM(name),''),CAST(pid AS TEXT))) AS drivers "
                    "FROM mission_results" + where, params).fetchone()
                summary = {
                    'total': int(row['total'] or 0),
                    'completed': int(row['completed'] or 0),
                    'failed': int(row['failed'] or 0),
                    'earned': int(round(float(row['earned'] or 0))),
                    'avg_stars': round(float(row['avg_stars'] or 0), 1),
                    'avg_distance': round(float(row['avg_distance'] or 0), 1),
                    'drivers': int(row['drivers'] or 0),
                }
                mission_cols = {row['name'] for row in conn.execute(
                    'PRAGMA table_info(mission_results)')}
                penalties_sql = ("COALESCE(penalties, '')"
                                 if 'penalties' in mission_cols else "''")
                if summary['total']:
                    for item in conn.execute(
                            "SELECT MAX(pid) AS pid, "
                            "COALESCE(NULLIF(TRIM(name),''),CAST(pid AS TEXT)) AS driver_name, "
                            "COUNT(*) AS missions, COALESCE(SUM(score), 0) AS score, "
                            "COALESCE(AVG(stars), 0) AS avg_stars "
                            "FROM mission_results m" + where +
                            " GROUP BY COALESCE(NULLIF(TRIM(name),''),CAST(pid AS TEXT)) "
                            "ORDER BY SUM(score) DESC, COUNT(*) DESC, driver_name COLLATE NOCASE ASC "
                            "LIMIT 10", params):
                        top_drivers.append({
                            'pid': item['pid'],
                            'name': item['driver_name'] or str(item['pid']),
                            'missions': int(item['missions'] or 0),
                            'score': int(round(float(item['score'] or 0))),
                            'avg_stars': round(float(item['avg_stars'] or 0), 1),
                        })
                    missions = [dict(item) for item in conn.execute(
                        "SELECT id, ts, pid, name, format, tariff, score, stars, distance, time, reason, season_id, "
                        + penalties_sql + " AS penalties "
                        "FROM mission_results" + where + " ORDER BY ts DESC, id DESC LIMIT ?",
                        params + [limit])]
                    for mission in missions:
                        mission['penalties'] = _sanitize_mission_penalties(
                            mission.get('penalties'))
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
                rows = conn.execute('''SELECT p.pid,p.name,SUM(s.score) AS points
                    FROM players p JOIN (
                        SELECT pid,SUM(score) AS score FROM race_results
                         WHERE pid IS NOT NULL GROUP BY pid
                        UNION ALL
                        SELECT pid,SUM(score) AS score FROM mission_results
                         WHERE pid IS NOT NULL GROUP BY pid
                    ) s ON s.pid=p.pid
                    GROUP BY p.pid,p.name ORDER BY points DESC LIMIT 500''')
            else:
                rows = conn.execute('''SELECT sp.pid,
                    COALESCE(NULLIF(TRIM(sp.name),''),p.name,CAST(sp.pid AS TEXT)) AS name,
                    sp.points FROM season_points sp
                    LEFT JOIN players p ON p.pid=sp.pid WHERE sp.season_id=?
                    ORDER BY sp.points DESC,name LIMIT 500''', (season_id,))
            leaderboard = [dict(row) for row in rows]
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
