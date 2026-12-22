"""P0 race presets: saved race configs, apply and start APIs."""
import json
import time

from flask import jsonify, session

try:
    from . import p0_core as core
    from . import p0_calendar as calendar
except ImportError:
    import p0_core as core
    import p0_calendar as calendar


def register_preset_routes(app, runtime):
    db_path = runtime.db_path

    def race_preset_config_by_id(preset_id):
        with core._connect(db_path) as conn:
            row = conn.execute('SELECT name,config FROM race_presets WHERE id=?', (preset_id,)).fetchone()
        if not row:
            return None, None, core._response_error('Preset not found', 404)
        try:
            config = json.loads(row['config'])
        except (TypeError, json.JSONDecodeError):
            return None, None, core._response_error('Preset config is invalid', 422)
        if not isinstance(config, dict) or set(config) - core.RACE_PRESET_FIELDS:
            return None, None, core._response_error('Preset config is invalid', 422)
        return row, config, None

    @app.get('/api/p0/presets')
    @runtime.p0_endpoint
    def p0_race_presets():
        with core._connect(db_path) as conn:
            rows = [dict(row) for row in conn.execute(
                'SELECT id,name,config,updated_at,updated_by FROM race_presets ORDER BY name')]
        for row in rows:
            try:
                row['config'] = json.loads(row['config'])
            except (TypeError, json.JSONDecodeError):
                row['config'] = {}
        return jsonify({'success': True, 'presets': rows})

    @app.post('/api/p0/presets')
    @runtime.p0_endpoint(mutate=True)
    def p0_race_preset_save():
        data = core._json_body()
        name = data.get('name')
        config = data.get('config')
        if (not isinstance(name, str) or not name.strip() or len(name.strip()) > 80
                or any(ord(ch) < 32 or ord(ch) == 127 for ch in name)):
            raise ValueError('A preset name of 1–80 characters is required')
        if not isinstance(config, dict) or not config:
            raise ValueError('A config object is required')
        unknown = set(config) - core.RACE_PRESET_FIELDS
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
        if 'race_format' in config and config['race_format'] not in calendar._CALENDAR_FORMATS:
            raise ValueError('race_format must be one of: ' + ', '.join(calendar._CALENDAR_FORMATS))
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
        clean_config = {key: config[key] for key in core.RACE_PRESET_FIELDS if key in config}
        now = int(time.time())
        username = session['user']
        with core._DB_LOCK, core._connect(db_path) as conn:
            existing = conn.execute('SELECT id,created_at,created_by FROM race_presets WHERE name=?',
                                    (name.strip(),)).fetchone()
            conn.execute('''INSERT INTO race_presets(name,config,created_at,updated_at,created_by,updated_by)
                VALUES(?,?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET
                config=excluded.config,updated_at=excluded.updated_at,updated_by=excluded.updated_by''',
                (name.strip(), json.dumps(clean_config, ensure_ascii=False, separators=(',', ':')),
                 now, now, username, username))
            row = conn.execute('''SELECT id,name,config,created_at,updated_at,created_by,updated_by
                                  FROM race_presets WHERE name=?''', (name.strip(),)).fetchone()
            core._audit(conn, username, 'race.preset.save', {'id': row['id'], 'name': row['name']})
        result = dict(row)
        result['config'] = json.loads(result['config'])
        return jsonify({'success': True, 'preset': result}), (200 if existing else 201)

    @app.delete('/api/p0/presets/<int:preset_id>')
    @runtime.p0_endpoint(admin=True, mutate=True)
    def p0_race_preset_delete(preset_id):
        with core._DB_LOCK, core._connect(db_path) as conn:
            row = conn.execute('SELECT name FROM race_presets WHERE id=?', (preset_id,)).fetchone()
            if not row:
                return core._response_error('Preset not found', 404)
            conn.execute('DELETE FROM race_presets WHERE id=?', (preset_id,))
            core._audit(conn, session['user'], 'race.preset.delete', {'id': preset_id, 'name': row['name']})
        return jsonify({'success': True, 'id': preset_id})

    @app.post('/api/p0/presets/<int:preset_id>/apply')
    @runtime.p0_endpoint(mutate=True)
    def p0_race_preset_apply(preset_id):
        if runtime.apply_race_preset_config is None:
            return core._response_error('Race preset apply is unavailable', 503)
        row, config, error = race_preset_config_by_id(preset_id)
        if error:
            return error
        result, status = runtime.apply_race_preset_config(config)
        with core._DB_LOCK, core._connect(db_path) as conn:
            core._audit(conn, session['user'], 'race.preset.apply', {
                'id': preset_id, 'name': row['name'],
                'result': 'applied' if status < 400 else 'failed',
            })
        if status >= 400:
            message = result.get('error', 'Preset apply failed') if isinstance(result, dict) else 'Preset apply failed'
            return jsonify({'success': False, 'error': message, 'result': result}), status
        return jsonify({'success': True, 'preset': {'id': preset_id, 'name': row['name'],
            'config': config}, 'config': result.get('config', config)}), status

    @app.post('/api/p0/presets/<int:preset_id>/start')
    @runtime.p0_endpoint(mutate=True)
    def p0_race_preset_start(preset_id):
        if runtime.apply_race_preset_config is None or runtime.start_event_action is None:
            return core._response_error('Race start is unavailable', 503)
        row, config, error = race_preset_config_by_id(preset_id)
        if error:
            return error
        race_format = config.get('race_format', 'sprint')
        if race_format not in calendar._CALENDAR_FORMATS:
            return core._response_error('race_format must be one of: ' + ', '.join(calendar._CALENDAR_FORMATS), 400)
        username = session['user']
        if not calendar._CALENDAR_RUN_LOCK.acquire(blocking=False):
            with core._DB_LOCK, core._connect(db_path) as conn:
                core._audit(conn, username, 'race.preset.start',
                            {'id': preset_id, 'name': row['name'], 'result': 'busy'})
            return jsonify({'success': False, 'error': 'Another event is being started'}), 409
        try:
            phase = calendar.calendar_phase(runtime)
            pending_start = calendar.calendar_start_is_pending(runtime)
            if phase not in ('idle', 'finished') or pending_start:
                message = ('A race start is already queued' if pending_start else
                    'A race is already active (phase: %s)' % (phase or 'unknown'))
                with core._DB_LOCK, core._connect(db_path) as conn:
                    core._audit(conn, username, 'race.preset.start',
                                {'id': preset_id, 'name': row['name'], 'result': 'busy', 'phase': phase})
                return jsonify({'success': False, 'error': message}), 409
            result, status = calendar.calendar_apply_and_start(runtime, config, preset_id)
            with core._DB_LOCK, core._connect(db_path) as conn:
                core._audit(conn, username, 'race.preset.start', {
                    'id': preset_id, 'name': row['name'], 'format': race_format,
                    'result': 'queued' if status < 400 else 'failed',
                    'error': result.get('error')})
            return jsonify(result), status
        finally:
            calendar._CALENDAR_RUN_LOCK.release()
