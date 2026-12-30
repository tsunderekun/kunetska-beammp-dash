"""P0 race configs and mission configs: built-ins, user presets and apply APIs."""
import copy
import json
import sqlite3
import time

from flask import jsonify, session

try:
    from . import events_api
    from . import p0_core as core
    from . import p0_calendar as calendar
    from . import race_configs
except ImportError:
    import events_api
    import p0_core as core
    import p0_calendar as calendar
    import race_configs


MISSION_BASE_CONFIG = {
    'taxi_classes': ['passenger'],
    'delivery_classes': ['pickup_van'],
    'offer_timeout': 90,
    'active_timeout': 1200,
    'tariff_scale': 1.0,
    'taxi_damage_limit': 50,
    'harsh_cooldown': 2,
    'loading_timeout': 45,
    'trip_extra_time': 0,
    'rating_window': 100,
    'pickup_grace': 30,
    'pickup_late_fee': 15,
    'waiting_free_seconds': 10,
    'waiting_pay_per_sec': 2,
    'rating_bonus_max': 10,
    'cargo_weight_bonus_max': 10,
    'events_enabled': 0,
    'no_show_chance': 10,
    'address_change_chance': 15,
    'multi_stop_enabled': 0,
    'multi_stop_chance': 25,
    'chaining_enabled': 0,
}


def _mission_builtin(identifier, name, name_en, **fields):
    config = copy.deepcopy(MISSION_BASE_CONFIG)
    config.update(copy.deepcopy(fields))
    return {
        'id': 'builtin:' + identifier,
        'name': name,
        'name_en': name_en,
        'config': config,
        'builtin': True,
        'created_by': 'system',
        'updated_by': 'system',
        'updated_at': 0,
    }


MISSION_BUILTIN_PRESETS = [
    _mission_builtin('standard', 'Стандарт', 'Standard'),
    _mission_builtin(
        'quick', 'Быстрая смена', 'Quick shift',
        offer_timeout=45, active_timeout=600, loading_timeout=30,
        pickup_grace=15, pickup_late_fee=25, waiting_free_seconds=5,
        rating_window=50,
    ),
    _mission_builtin(
        'relaxed', 'Спокойная работа', 'Relaxed work',
        offer_timeout=150, active_timeout=2400, loading_timeout=90,
        trip_extra_time=120, pickup_grace=60, pickup_late_fee=5,
        waiting_free_seconds=20, waiting_pay_per_sec=1, rating_window=200,
        rating_bonus_max=15, cargo_weight_bonus_max=15, harsh_cooldown=3,
        taxi_damage_limit=60,
    ),
    _mission_builtin(
        'events', 'События и цепочки', 'Events & chaining',
        loading_timeout=60, events_enabled=1, no_show_chance=10,
        address_change_chance=20, multi_stop_enabled=1, multi_stop_chance=25,
        chaining_enabled=1,
    ),
    _mission_builtin(
        'hardcore', 'Хардкор', 'Hardcore',
        tariff_scale=0.8, taxi_damage_limit=35, harsh_cooldown=1,
        offer_timeout=30, active_timeout=600, loading_timeout=25,
        pickup_grace=10, pickup_late_fee=30, waiting_free_seconds=0,
        waiting_pay_per_sec=1, rating_window=50, events_enabled=1,
        no_show_chance=15, address_change_chance=25, multi_stop_enabled=1,
        multi_stop_chance=30, chaining_enabled=0,
    ),
]


def _mission_summary(config, lang):
    merged = events_api.default_mission_config()
    if isinstance(config, dict):
        for key, value in config.items():
            if key in merged and key != 'class_overrides':
                merged[key] = value
    scale = merged['tariff_scale']
    if lang == 'ru':
        parts = [
            f"Оффер {merged['offer_timeout']} с",
            f"заказ {merged['active_timeout']} с",
            f"тариф ×{scale:g}",
        ]
        if merged['events_enabled']:
            parts.append('события')
        if merged['chaining_enabled']:
            parts.append('цепочки')
    else:
        parts = [
            f"Offer {merged['offer_timeout']}s",
            f"active {merged['active_timeout']}s",
            f"rate ×{scale:g}",
        ]
        if merged['events_enabled']:
            parts.append('events')
        if merged['chaining_enabled']:
            parts.append('chaining')
    return ' · '.join(parts)


def _mission_summaries(config):
    return _mission_summary(config, 'ru'), _mission_summary(config, 'en')


def _mission_builtin_presets():
    items = []
    for item in MISSION_BUILTIN_PRESETS:
        entry = copy.deepcopy(item)
        entry['summary'], entry['summary_en'] = _mission_summaries(entry['config'])
        items.append(entry)
    return items


def _mission_builtin_names_lower():
    names = set()
    for item in MISSION_BUILTIN_PRESETS:
        names.add(item['name'].strip().casefold())
        names.add(item['name_en'].strip().casefold())
    return names


def _mission_user_record(row):
    raw = row['config']
    invalid = False
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (TypeError, ValueError):
            raw = None
            invalid = True
    if not isinstance(raw, dict):
        raw = {}
        invalid = True
    if invalid:
        clean = {}
        summary, summary_en = '', ''
    else:
        try:
            clean = events_api.normalize_mission_config(
                raw, base=events_api.default_mission_config())
        except ValueError:
            invalid = True
            clean = {}
            summary, summary_en = '', ''
        else:
            summary, summary_en = _mission_summaries(clean)
    return {
        'id': int(row['id']),
        'name': row['name'],
        'name_en': row['name'],
        'config': clean,
        'builtin': False,
        'invalid': invalid,
        'created_by': row['created_by'],
        'updated_by': row['updated_by'],
        'updated_at': int(row['updated_at'] or 0),
        'summary': summary,
        'summary_en': summary_en,
    }


def _serialize_mission(record, username, role):
    builtin = bool(record.get('builtin'))
    invalid = bool(record.get('invalid'))
    admin = core.role_at_least(role, 'admin')
    can_mutate = core.role_at_least(role, 'operator')
    owner = record.get('created_by') == username
    can_change = (not builtin) and can_mutate and (admin or owner)
    summary = record.get('summary')
    summary_en = record.get('summary_en')
    if not invalid and (not summary or not summary_en):
        summary, summary_en = _mission_summaries(record.get('config') or {})
    return {
        'id': record['id'] if builtin else int(record['id']),
        'name': record['name'],
        'name_en': record.get('name_en') or record['name'],
        'config': record.get('config') or {},
        'builtin': builtin,
        'invalid': invalid,
        'created_by': record.get('created_by') or 'system',
        'updated_by': record.get('updated_by') or ('system' if builtin else ''),
        'updated_at': 0 if builtin else int(record.get('updated_at') or 0),
        'summary': summary,
        'summary_en': summary_en,
        'can_edit': can_change,
        'can_delete': can_change,
    }


def _mission_preset_ref(record):
    return {
        'id': record['id'] if record.get('builtin') else int(record['id']),
        'name': record['name'],
        'builtin': bool(record.get('builtin')),
        'config': record.get('config') or {},
    }


def _user_record(row):
    raw = race_configs.stored_config(row['config'])
    try:
        clean = race_configs.normalize_config(raw)
    except ValueError:
        clean = raw if isinstance(raw, dict) else {}
    summary, summary_en = race_configs.config_summaries(clean)
    return {
        'id': int(row['id']),
        'name': row['name'],
        'name_en': row['name'],
        'config': clean,
        'builtin': False,
        'created_by': row['created_by'],
        'updated_by': row['updated_by'],
        'updated_at': int(row['updated_at'] or 0),
        'summary': summary,
        'summary_en': summary_en,
    }


def _serialize(record, username, role):
    builtin = bool(record.get('builtin'))
    admin = core.role_at_least(role, 'admin')
    owner = record.get('created_by') == username
    can_change = (not builtin) and (admin or owner)
    summary = record.get('summary')
    summary_en = record.get('summary_en')
    if not summary or not summary_en:
        summary, summary_en = race_configs.config_summaries(record.get('config') or {})
    return {
        'id': record['id'] if builtin else int(record['id']),
        'name': record['name'],
        'name_en': record.get('name_en') or record['name'],
        'config': record.get('config') or {},
        'builtin': builtin,
        'created_by': record.get('created_by') or 'system',
        'updated_by': record.get('updated_by') or ('system' if builtin else ''),
        'updated_at': 0 if builtin else int(record.get('updated_at') or 0),
        'summary': summary,
        'summary_en': summary_en,
        'can_edit': can_change,
        'can_delete': can_change,
    }


def _preset_ref(record):
    return {
        'id': record['id'] if record.get('builtin') else int(record['id']),
        'name': record['name'],
        'builtin': bool(record.get('builtin')),
        'config': record.get('config') or {},
    }


def register_preset_routes(app, runtime):
    db_path = runtime.db_path

    def publish_configs():
        try:
            race_configs.publish_runtime_configs(
                db_path, runtime.runtime_path('race_configs.json'))
        except Exception:
            try:
                runtime.app.logger.warning('Failed to publish race_configs.json', exc_info=True)
            except Exception:
                pass

    def resolve_preset(reference):
        record, error = race_configs.resolve_config(db_path, reference)
        if error == 'invalid_config':
            return None, core._response_error('Preset config is invalid', 422)
        if error or record is None:
            return None, core._response_error('Preset not found', 404)
        return record, None

    def resolve_mission_preset(reference):
        text = str(reference)
        if text.startswith('builtin:'):
            for item in _mission_builtin_presets():
                if item['id'] == text:
                    return item, None
            return None, core._response_error('Preset not found', 404)
        try:
            target = int(text)
        except (TypeError, ValueError, OverflowError):
            return None, core._response_error('Preset not found', 404)
        if target < 1 or target > 9223372036854775807:
            return None, core._response_error('Preset not found', 404)
        with core._connect(db_path) as conn:
            row = conn.execute(
                'SELECT id,name,config,created_at,updated_at,created_by,updated_by '
                'FROM mission_presets WHERE id=?', (target,)).fetchone()
        if not row:
            return None, core._response_error('Preset not found', 404)
        return _mission_user_record(dict(row)), None

    @app.get('/api/p0/presets')
    @runtime.p0_endpoint
    def p0_race_presets():
        username = session['user']
        with core._connect(db_path) as conn:
            role = core._role(conn, username)
            rows = [dict(row) for row in conn.execute(
                'SELECT id,name,config,created_at,updated_at,created_by,updated_by '
                'FROM race_presets ORDER BY name COLLATE NOCASE, name')]
        items = [_serialize(item, username, role)
                 for item in race_configs.builtin_presets()]
        for row in rows:
            items.append(_serialize(_user_record(row), username, role))
        return jsonify({'success': True, 'presets': items})

    @app.post('/api/p0/presets')
    @runtime.p0_endpoint(mutate=True)
    def p0_race_preset_save():
        data = core._json_body()
        name = race_configs.validate_preset_name(data.get('name'))
        config = data.get('config')
        clean_config = race_configs.normalize_config(config)
        config_text = json.dumps(clean_config, ensure_ascii=False, separators=(',', ':'))
        now = int(time.time())
        username = session['user']
        raw_id = data.get('id')
        preset_id = None
        if raw_id is not None:
            if isinstance(raw_id, bool):
                raise ValueError('Preset id is invalid')
            if isinstance(raw_id, str) and raw_id.strip().startswith('builtin:'):
                return core._response_error('Built-in configs are read-only', 403)
            if isinstance(raw_id, int):
                preset_id = raw_id
            elif isinstance(raw_id, str) and raw_id.strip().isdigit():
                preset_id = int(raw_id.strip())
            else:
                raise ValueError('Preset id is invalid')
            if preset_id is not None and preset_id < 1:
                raise ValueError('Preset id is invalid')

        builtin_names = race_configs.builtin_names_lower()
        folded = name.casefold()
        updated_existing = False
        with core._DB_LOCK, core._connect(db_path) as conn:
            role = core._role(conn, username)
            admin = core.role_at_least(role, 'admin')
            if folded in builtin_names:
                return core._response_error(
                    'A config with this name already exists (built-in)', 409)
            if preset_id is not None:
                existing = conn.execute(
                    'SELECT id,name,created_by FROM race_presets WHERE id=?',
                    (preset_id,)).fetchone()
                if not existing:
                    return core._response_error('Preset not found', 404)
                if not admin and existing['created_by'] != username:
                    return core._response_error(
                        'Only the owner or an admin can edit this config', 403)
                conflict = conn.execute(
                    'SELECT id FROM race_presets WHERE lower(name)=lower(?) AND id<>?',
                    (name, preset_id)).fetchone()
                if conflict:
                    return core._response_error(
                        'A config with this name already exists', 409)
                try:
                    conn.execute(
                        'UPDATE race_presets SET name=?,config=?,updated_at=?,updated_by=? '
                        'WHERE id=?',
                        (name, config_text, now, username, preset_id))
                except sqlite3.IntegrityError:
                    return core._response_error(
                        'A config with this name already exists', 409)
                updated_existing = True
            else:
                existing = conn.execute(
                    'SELECT id,name,created_by FROM race_presets '
                    'WHERE lower(name)=lower(?) ORDER BY id LIMIT 1',
                    (name,)).fetchone()
                if existing is not None:
                    if existing['created_by'] != username:
                        return core._response_error(
                            'A config with this name already exists', 409)
                    preset_id = int(existing['id'])
                    try:
                        conn.execute(
                            'UPDATE race_presets SET name=?,config=?,updated_at=?,updated_by=? '
                            'WHERE id=?',
                            (name, config_text, now, username, preset_id))
                    except sqlite3.IntegrityError:
                        return core._response_error(
                            'A config with this name already exists', 409)
                    updated_existing = True
                else:
                    try:
                        cursor = conn.execute(
                            'INSERT INTO race_presets(name,config,created_at,updated_at,'
                            'created_by,updated_by) VALUES(?,?,?,?,?,?)',
                            (name, config_text, now, now, username, username))
                    except sqlite3.IntegrityError:
                        return core._response_error(
                            'A config with this name already exists', 409)
                    preset_id = cursor.lastrowid
            row = conn.execute(
                'SELECT id,name,config,created_at,updated_at,created_by,updated_by '
                'FROM race_presets WHERE id=?', (preset_id,)).fetchone()
            core._audit(conn, username, 'race.preset.save', {
                'id': int(row['id']), 'name': row['name'],
                'format': clean_config.get('race_format', 'sprint'),
            })
        publish_configs()
        preset = _serialize(_user_record(dict(row)), username, role)
        return jsonify({'success': True, 'preset': preset}), (200 if updated_existing else 201)

    @app.delete('/api/p0/presets/<preset_id>')
    @runtime.p0_endpoint(mutate=True)
    def p0_race_preset_delete(preset_id):
        if isinstance(preset_id, str) and preset_id.startswith('builtin:'):
            return core._response_error('Built-in configs are read-only', 403)
        try:
            target = int(preset_id)
        except (TypeError, ValueError):
            return core._response_error('Preset not found', 404)
        if target < 1:
            return core._response_error('Preset not found', 404)
        username = session['user']
        with core._DB_LOCK, core._connect(db_path) as conn:
            row = conn.execute(
                'SELECT id,name,created_by FROM race_presets WHERE id=?',
                (target,)).fetchone()
            if not row:
                return core._response_error('Preset not found', 404)
            role = core._role(conn, username)
            if not core.role_at_least(role, 'admin') and row['created_by'] != username:
                return core._response_error(
                    'Only the owner or an admin can delete this config', 403)
            conn.execute('DELETE FROM race_presets WHERE id=?', (target,))
            core._audit(conn, username, 'race.preset.delete', {
                'id': target, 'name': row['name'],
            })
        publish_configs()
        return jsonify({'success': True, 'id': target})

    @app.post('/api/p0/presets/<preset_id>/apply')
    @runtime.p0_endpoint(mutate=True)
    def p0_race_preset_apply(preset_id):
        if runtime.apply_race_preset_config is None:
            return core._response_error('Race preset apply is unavailable', 503)
        record, error = resolve_preset(preset_id)
        if error:
            return error
        config = record['config']
        result, status = runtime.apply_race_preset_config(config)
        username = session['user']
        with core._DB_LOCK, core._connect(db_path) as conn:
            core._audit(conn, username, 'race.preset.apply', {
                'id': record['id'], 'name': record['name'],
                'format': config.get('race_format', 'sprint'),
                'result': 'applied' if status < 400 else 'failed',
            })
        if status >= 400:
            message = (result.get('error', 'Preset apply failed')
                       if isinstance(result, dict) else 'Preset apply failed')
            return jsonify({'success': False, 'error': message, 'result': result}), status
        applied = result.get('config', config) if isinstance(result, dict) else config
        return jsonify({
            'success': True,
            'preset': _preset_ref(record),
            'config': applied,
        }), status

    @app.post('/api/p0/presets/<preset_id>/start')
    @runtime.p0_endpoint(mutate=True)
    def p0_race_preset_start(preset_id):
        if runtime.apply_race_preset_config is None or runtime.start_event_action is None:
            return core._response_error('Race start is unavailable', 503)
        record, error = resolve_preset(preset_id)
        if error:
            return error
        config = record['config']
        race_format = config.get('race_format', 'sprint')
        if race_format not in calendar._CALENDAR_FORMATS:
            return core._response_error(
                'race_format must be one of: ' + ', '.join(calendar._CALENDAR_FORMATS), 400)
        username = session['user']
        if not calendar._CALENDAR_RUN_LOCK.acquire(blocking=False):
            with core._DB_LOCK, core._connect(db_path) as conn:
                core._audit(conn, username, 'race.preset.start', {
                    'id': record['id'], 'name': record['name'],
                    'format': race_format, 'result': 'busy'})
            return jsonify({'success': False, 'error': 'Another event is being started'}), 409
        try:
            events = calendar.calendar_events_state(runtime)
            phase = events.phase
            pending_start = calendar.calendar_start_is_pending(runtime)
            if not events.server_running:
                with core._DB_LOCK, core._connect(db_path) as conn:
                    core._audit(conn, username, 'race.preset.start', {
                        'id': record['id'], 'name': record['name'],
                        'format': race_format, 'result': 'server_down',
                        'phase': events.raw_phase})
                return jsonify({'success': False, 'code': 'server_down',
                                'error': 'The server is not running'}), 409
            if events.stale_phase:
                with core._DB_LOCK, core._connect(db_path) as conn:
                    core._audit(conn, username, 'race.preset.start', {
                        'id': record['id'], 'name': record['name'],
                        'format': race_format, 'result': 'state_stale',
                        'phase': events.raw_phase})
                return jsonify({'success': False, 'code': 'state_stale',
                                'error': 'The server state is stale'}), 409
            if phase not in ('idle', 'finished') or pending_start:
                message = ('A race start is already queued' if pending_start else
                           'A race is already active (phase: %s)' % (phase or 'unknown'))
                with core._DB_LOCK, core._connect(db_path) as conn:
                    core._audit(conn, username, 'race.preset.start', {
                        'id': record['id'], 'name': record['name'],
                        'format': race_format, 'result': 'busy', 'phase': phase})
                return jsonify({'success': False, 'error': message}), 409
            preset_id_value = race_configs.preset_id_int(record)
            result, status = calendar.calendar_apply_and_start(
                runtime, config, preset_id_value)
            with core._DB_LOCK, core._connect(db_path) as conn:
                core._audit(conn, username, 'race.preset.start', {
                    'id': record['id'], 'name': record['name'],
                    'format': race_format,
                    'result': 'queued' if status < 400 else 'failed',
                    'error': result.get('error') if isinstance(result, dict) else None,
                })
            if isinstance(result, dict) and status < 400:
                result['preset'] = _preset_ref(record)
            return jsonify(result), status
        finally:
            calendar._CALENDAR_RUN_LOCK.release()

    @app.get('/api/p0/missions/presets')
    @runtime.p0_endpoint
    def p0_mission_presets():
        username = session['user']
        with core._connect(db_path) as conn:
            role = core._role(conn, username)
            rows = [dict(row) for row in conn.execute(
                'SELECT id,name,config,created_at,updated_at,created_by,updated_by '
                'FROM mission_presets ORDER BY name COLLATE NOCASE, name')]
        items = [_serialize_mission(item, username, role)
                 for item in _mission_builtin_presets()]
        for row in rows:
            items.append(_serialize_mission(_mission_user_record(row), username, role))
        return jsonify({'success': True, 'presets': items})

    @app.post('/api/p0/missions/presets')
    @runtime.p0_endpoint(mutate=True)
    def p0_mission_preset_save():
        data = core._json_body()
        try:
            name = race_configs.validate_preset_name(data.get('name'))
        except ValueError as exc:
            return core._response_error(str(exc), 400)
        try:
            clean_config = events_api.normalize_mission_config(
                data.get('config'), base=events_api.default_mission_config())
        except ValueError as exc:
            return core._response_error(str(exc), 400)
        config_text = json.dumps(clean_config, ensure_ascii=False, separators=(',', ':'))
        now = int(time.time())
        username = session['user']
        raw_id = data.get('id')
        preset_id = None
        if raw_id is not None:
            if isinstance(raw_id, bool):
                return core._response_error('Preset id is invalid', 400)
            if isinstance(raw_id, str) and raw_id.strip().startswith('builtin:'):
                return core._response_error('Built-in configs are read-only', 403)
            if isinstance(raw_id, int):
                preset_id = raw_id
            elif isinstance(raw_id, str) and raw_id.strip().isdigit():
                preset_id = int(raw_id.strip())
            else:
                return core._response_error('Preset id is invalid', 400)
            if preset_id < 1 or preset_id > 9223372036854775807:
                return core._response_error('Preset id is invalid', 400)

        builtin_names = _mission_builtin_names_lower()
        name_key = name.strip().casefold()
        updated_existing = False
        with core._DB_LOCK, core._connect(db_path) as conn:
            role = core._role(conn, username)
            admin = core.role_at_least(role, 'admin')
            if name_key in builtin_names:
                return core._response_error(
                    'A config with this name already exists (built-in)', 409)
            if preset_id is not None:
                existing = conn.execute(
                    'SELECT id,name,created_by FROM mission_presets WHERE id=?',
                    (preset_id,)).fetchone()
                if not existing:
                    return core._response_error('Preset not found', 404)
                if not admin and existing['created_by'] != username:
                    return core._response_error(
                        'Only the owner or an admin can edit this config', 403)
                conflict = conn.execute(
                    'SELECT id FROM mission_presets WHERE name_key=? AND id<>?',
                    (name_key, preset_id)).fetchone()
                if conflict:
                    return core._response_error(
                        'A config with this name already exists', 409)
                try:
                    conn.execute(
                        'UPDATE mission_presets SET name=?,name_key=?,config=?,'
                        'updated_at=?,updated_by=? WHERE id=?',
                        (name, name_key, config_text, now, username, preset_id))
                except sqlite3.IntegrityError:
                    return core._response_error(
                        'A config with this name already exists', 409)
                updated_existing = True
            else:
                existing = conn.execute(
                    'SELECT id,name,created_by FROM mission_presets '
                    'WHERE name_key=? ORDER BY id LIMIT 1',
                    (name_key,)).fetchone()
                if existing is not None:
                    if existing['created_by'] != username:
                        return core._response_error(
                            'A config with this name already exists', 409)
                    preset_id = int(existing['id'])
                    try:
                        conn.execute(
                            'UPDATE mission_presets SET name=?,name_key=?,config=?,'
                            'updated_at=?,updated_by=? WHERE id=?',
                            (name, name_key, config_text, now, username, preset_id))
                    except sqlite3.IntegrityError:
                        return core._response_error(
                            'A config with this name already exists', 409)
                    updated_existing = True
                else:
                    try:
                        cursor = conn.execute(
                            'INSERT INTO mission_presets(name,name_key,config,'
                            'created_at,updated_at,created_by,updated_by) '
                            'VALUES(?,?,?,?,?,?,?)',
                            (name, name_key, config_text, now, now,
                             username, username))
                    except sqlite3.IntegrityError:
                        return core._response_error(
                            'A config with this name already exists', 409)
                    preset_id = cursor.lastrowid
            row = conn.execute(
                'SELECT id,name,config,created_at,updated_at,created_by,updated_by '
                'FROM mission_presets WHERE id=?', (preset_id,)).fetchone()
            core._audit(conn, username, 'mission.preset.save', {
                'id': int(row['id']), 'name': row['name'],
            })
        preset = _serialize_mission(
            _mission_user_record(dict(row)), username, role)
        return jsonify({'success': True, 'preset': preset}), (
            200 if updated_existing else 201)

    @app.delete('/api/p0/missions/presets/<preset_id>')
    @runtime.p0_endpoint(mutate=True)
    def p0_mission_preset_delete(preset_id):
        if isinstance(preset_id, str) and preset_id.startswith('builtin:'):
            return core._response_error('Built-in configs are read-only', 403)
        try:
            target = int(preset_id)
        except (TypeError, ValueError, OverflowError):
            return core._response_error('Preset not found', 404)
        if target < 1 or target > 9223372036854775807:
            return core._response_error('Preset not found', 404)
        username = session['user']
        with core._DB_LOCK, core._connect(db_path) as conn:
            row = conn.execute(
                'SELECT id,name,created_by FROM mission_presets WHERE id=?',
                (target,)).fetchone()
            if not row:
                return core._response_error('Preset not found', 404)
            role = core._role(conn, username)
            if not core.role_at_least(role, 'admin') and row['created_by'] != username:
                return core._response_error(
                    'Only the owner or an admin can delete this config', 403)
            conn.execute('DELETE FROM mission_presets WHERE id=?', (target,))
            core._audit(conn, username, 'mission.preset.delete', {
                'id': target, 'name': row['name'],
            })
        return jsonify({'success': True, 'id': target})

    @app.post('/api/p0/missions/presets/<preset_id>/apply')
    @runtime.p0_endpoint(mutate=True)
    def p0_mission_preset_apply(preset_id):
        username = session['user']
        record, error = resolve_mission_preset(preset_id)
        if error:
            return error
        if record.get('invalid'):
            return core._response_error('Preset config is invalid', 422)
        with core._DB_LOCK, core._connect(db_path) as conn:
            core._audit(conn, username, 'mission.preset.apply', {
                'id': record['id'], 'name': record['name'],
                'result': 'requested',
            })
        with events_api._EVENTS_POOL_LOCK:
            saved = events_api.save_mission_config(record['config'])
        try:
            with core._DB_LOCK, core._connect(db_path) as conn:
                core._audit(conn, username, 'mission.preset.apply', {
                    'id': record['id'], 'name': record['name'],
                    'result': 'applied',
                })
        except Exception:
            try:
                runtime.app.logger.warning(
                    'Failed to audit mission preset apply', exc_info=True)
            except Exception:
                pass
        payload = events_api.mission_config_payload(saved)
        return jsonify({
            'success': True,
            'preset': _mission_preset_ref(record),
            **payload,
        }), 200
