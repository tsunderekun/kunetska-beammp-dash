"""P0 admin APIs: local users, RBAC, audit log and schedules."""
import re
import time

from flask import jsonify, request, session
from werkzeug.security import generate_password_hash

try:
    from . import p0_core as core
except ImportError:
    import p0_core as core


def register_admin_routes(app, runtime):
    db_path = runtime.db_path
    allowed_users = runtime.allowed_users

    owner_fallback = allowed_users[0] if allowed_users else 'admin'

    def users_error(message, status, code):
        return jsonify({'success': False, 'error': message, 'code': code}), status

    @app.route('/api/p0/users', methods=['GET', 'POST'])
    @app.route('/api/p0/users/<username>', methods=['PATCH', 'DELETE'])
    def p0_users(username=None):
        actor = session.get('user', '')
        if core.user_role(actor) != 'admin':
            return users_error('Admin role required', 403, 'admin_required')
        if request.method == 'GET':
            with core._connect(db_path) as conn:
                users = [dict(row) for row in conn.execute('SELECT username,role,enabled,created_at,updated_at,created_by FROM dashboard_users ORDER BY username')]
                local_names = {row['username'] for row in users}
                for row in users:
                    row['type'] = 'local'
                    row['enabled'] = bool(row['enabled'])
                names = set(allowed_users)
                names.update(row['key'][5:] for row in conn.execute("SELECT key FROM settings WHERE key LIKE 'role:%'"))
                users.extend({'username': name, 'role': core._role(conn, name), 'type': 'pam', 'enabled': name in allowed_users}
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
        if 'role' in data and (not isinstance(data['role'], str) or data['role'] not in core.ROLES):
            return users_error('Invalid role', 400, 'invalid_role')
        if 'enabled' in data and not isinstance(data['enabled'], bool):
            return users_error('Enabled must be a boolean', 400, 'invalid_enabled')
        if 'password' in data and (not isinstance(data['password'], str) or len(data['password']) < 8):
            return users_error('Password must contain at least 8 characters', 400, 'invalid_password')
        password_hash = generate_password_hash(data['password']) if 'password' in data else None
        with core._DB_LOCK, core._connect(db_path) as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT * FROM dashboard_users WHERE username=?', (username,)).fetchone()
            if request.method == 'POST' and row:
                return users_error('User already exists', 409, 'duplicate_user')
            if request.method != 'POST' and not row:
                return users_error('User not found', 404, 'not_found')
            if request.method == 'DELETE' and username == actor:
                return users_error('Cannot delete yourself', 403, 'self_delete')
            old_admin = core._role(conn, username) == 'admin' and (username in allowed_users or (row and row['enabled']))
            new_admin = (data.get('role', row['role'] if row else 'viewer') == 'admin' and
                         data.get('enabled', bool(row['enabled']) if row else True))
            if request.method == 'DELETE':
                new_admin = username in allowed_users and core._setting(conn, 'role:' + username, 'viewer') == 'admin'
            if old_admin and not new_admin and core._enabled_admin_count(conn, allowed_users) <= 1:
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
            core._audit(conn, actor, action, {'username': username, 'fields': sorted(k for k in data if k != 'password'), 'password_changed': password_hash is not None})
        return jsonify({'success': True, 'username': username})

    @app.get('/api/p0/rbac')
    @runtime.p0_endpoint
    def p0_rbac():
        with core._connect(db_path) as conn:
            owner = core._setting(conn, 'rbac_owner', owner_fallback)
            roles = {key[5:]: value for key, value in
                     ((row['key'], row['value']) for row in conn.execute("SELECT key,value FROM settings WHERE key LIKE 'role:%'"))}
            current_role = core._role(conn, session['user'])
        # The user -> role map is management data: only admin sees it. Everyone
        # else still learns their own role so the UI can gate its controls.
        if not core.role_at_least(current_role, 'admin'):
            return jsonify({'success': True, 'me': current_role, 'role': current_role})
        return jsonify({'success': True, 'owner': owner, 'roles': roles,
                        'me': current_role, 'role': current_role})

    @app.post('/api/p0/rbac')
    @runtime.p0_endpoint(admin=True, mutate=True)
    def p0_rbac_set():
        data = core._json_body()
        username, role = data.get('user'), data.get('role')
        if not isinstance(username, str) or not username.strip() or len(username) > 128 or role not in core.ROLES:
            raise ValueError('A valid user and role (admin, operator, viewer) are required')
        username = username.strip()
        with core._DB_LOCK, core._connect(db_path) as conn:
            conn.execute('BEGIN IMMEDIATE')
            if conn.execute('SELECT 1 FROM dashboard_users WHERE username=?', (username,)).fetchone():
                return core._response_error('Use the local users API for this account', 409)
            owner = core._setting(conn, 'rbac_owner', owner_fallback)
            if username == owner and role != 'admin':
                return core._response_error('The bootstrap owner must remain admin', 400)
            if role != 'admin' and core._role(conn, username) == 'admin':
                count = core._enabled_admin_count(conn, allowed_users)
                if count <= 1:
                    return core._response_error('At least one admin must remain', 400)
            core._set_setting(conn, 'role:' + username, role)
            core._audit(conn, session['user'], 'rbac.set', {'user': username, 'role': role})
        return jsonify({'success': True, 'user': username, 'role': role})

    @app.get('/api/p0/audit')
    @runtime.p0_endpoint(admin=True)
    def p0_audit():
        # The audit trail carries moderator names, addresses and role changes:
        # admin-only.
        limit = core._int_arg('limit', 100, 1, 500)
        with core._connect(db_path) as conn:
            entries = [dict(row) for row in conn.execute('SELECT * FROM audit ORDER BY id DESC LIMIT ?', (limit,))]
        return jsonify({'success': True, 'audit': entries})

    @app.get('/api/p0/schedules')
    @runtime.p0_endpoint(admin=True)
    def p0_schedules():
        with core._connect(db_path) as conn:
            schedules = [dict(row) for row in conn.execute('SELECT * FROM schedules ORDER BY id')]
        return jsonify({'success': True, 'schedules': schedules})

    @app.post('/api/p0/schedules')
    @runtime.p0_endpoint(admin=True, mutate=True)
    def p0_schedule_create():
        data = core._json_body()
        name, action = core._name(data.get('name')), data.get('action')
        if not name or action not in ('restart', 'backup'):
            raise ValueError('Name and action (restart or backup) are required')
        interval = core._number(data.get('interval_seconds'), None, True)
        if interval is None or interval < 60 or interval > 31536000:
            raise ValueError('interval_seconds must be between 60 and 31536000')
        next_run = core._number(data.get('next_run'), int(time.time()) + interval, True)
        with core._DB_LOCK, core._connect(db_path) as conn:
            cur = conn.execute('INSERT INTO schedules(name,action,interval_seconds,next_run) VALUES(?,?,?,?)',
                               (name, action, interval, next_run))
            schedule_id = cur.lastrowid
            core._audit(conn, session['user'], 'schedule.create', {'id': schedule_id, 'action': action})
        return jsonify({'success': True, 'id': schedule_id}), 201

    @app.delete('/api/p0/schedules/<int:schedule_id>')
    @runtime.p0_endpoint(admin=True, mutate=True)
    def p0_schedule_delete(schedule_id):
        with core._DB_LOCK, core._connect(db_path) as conn:
            cur = conn.execute('DELETE FROM schedules WHERE id=?', (schedule_id,))
            if not cur.rowcount:
                return core._response_error('Schedule not found', 404)
            core._audit(conn, session['user'], 'schedule.delete', {'id': schedule_id})
        return jsonify({'success': True, 'id': schedule_id})
