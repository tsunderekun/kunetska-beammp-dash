"""P0 history analytics aggregates."""
import time

from flask import jsonify, request

try:
    from . import p0_core as core
except ImportError:
    import p0_core as core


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


def analytics_data(db_path, days, limit=None):
    now = int(time.time())
    since = now - days * 86400
    presence_available = False
    with core._connect(db_path) as conn:
        presence_available = core._has_presence(conn)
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


def register_analytics_routes(app, runtime):
    db_path = runtime.db_path

    @app.get('/api/p0/analytics/summary')
    @runtime.p0_endpoint(requires_history=True)
    def p0_analytics_summary():
        days = analytics_period_arg()
        return jsonify(analytics_data(db_path, days, 10))

    @app.get('/api/p0/analytics/players')
    @runtime.p0_endpoint(requires_history=True)
    def p0_analytics_players():
        days = analytics_period_arg()
        limit = analytics_limit_arg()
        data = analytics_data(db_path, days, limit)
        return jsonify({'success': True, 'days': days, 'limit': limit,
                        'players': data['players_list'], 'leaders': data['leaders'],
                        'limitations': data['limitations']})
