"""File-backed moderation API. Enforcement is handled by the server plugin."""
import json
import os
import tempfile
import threading
import time
import unicodedata

from flask import jsonify, request, session


def clean(value, limit):
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        return ''
    return ''.join(c for c in str(value) if not unicodedata.category(c).startswith('C')).strip()[:limit]


def matches(entry, beammp, ip):
    return bool((beammp and entry.get('beammp') == beammp) or (ip and entry.get('ip') == ip))


class ModerationStore:
    def __init__(self, path):
        self.path = os.path.abspath(path)
        self.lock = threading.Lock()

    def _write(self, data):
        directory = os.path.dirname(self.path)
        os.makedirs(directory, exist_ok=True)
        fd, temp = tempfile.mkstemp(prefix='.moderation-', suffix='.tmp', dir=directory)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, separators=(',', ':'))
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp, self.path)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)

    def _read(self):
        empty = {'version': 1, 'whitelist_enabled': False, 'bans': [], 'whitelist': []}
        try:
            with open(self.path, encoding='utf-8') as f:
                data = json.load(f)
            if (not isinstance(data, dict) or data.get('version') != 1 or
                    not isinstance(data.get('whitelist_enabled'), bool) or
                    not all(isinstance(data.get(k), list) and all(isinstance(e, dict) for e in data[k])
                            for k in ('bans', 'whitelist'))):
                return empty
            now = time.time()
            bans = [e for e in data['bans'] if isinstance(e.get('until'), (int, float))
                    and (e['until'] == 0 or e['until'] > now)]
            if len(bans) != len(data['bans']):
                data['bans'] = bans
                self._write(data)
            return data
        except (OSError, ValueError, TypeError):
            return empty

    def read(self):
        with self.lock:
            return self._read()

    def change(self, fn):
        with self.lock:
            data = self._read()
            result = fn(data)
            self._write(data)
            return result


def register_moderation_routes(app, path, players_reader, role_reader, send_cmd, audit):
    store = ModerationStore(path)

    def error(message, code, status=400):
        return jsonify(success=False, error=message, code=code), status

    def body():
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else None

    def current_players():
        players, updated, fresh = players_reader()
        return (players if fresh else []), updated, fresh

    def public(entry):
        return {k: v for k, v in entry.items() if k != 'ip' or role_reader() == 'admin'}

    def resolve(pid, players):
        if isinstance(pid, bool) or not str(pid).isdigit():
            return None
        return next((p for p in players if p['id'] == int(pid)), None)

    def reason(value):
        return clean(value, 120).replace('|', '')

    @app.route('/api/players')
    def moderation_players():
        players, updated, fresh = current_players()
        result = [public({'id': p['id'], 'name': clean(p.get('name'), 64),
                          'beammp': clean(p.get('beammp'), 64), 'ip': clean(p.get('ip'), 64)})
                  for p in players]
        result.sort(key=lambda p: p['name'].casefold())
        return jsonify(success=True, players=result, updated=updated, fresh=fresh, count=len(result))

    @app.route('/api/moderation')
    def moderation_get():
        data = store.read()
        return jsonify(success=True, whitelist_enabled=data['whitelist_enabled'],
                       bans=[public(e) for e in data['bans']], whitelist=[public(e) for e in data['whitelist']])

    @app.route('/api/moderation/kick', methods=['POST'])
    def moderation_kick():
        if role_reader() not in ('operator', 'admin'):
            return error('Operator role required', 'forbidden', 403)
        data = body()
        if data is None:
            return error('JSON object required', 'invalid_request')
        player = resolve(data.get('pid'), current_players()[0])
        if player is None:
            return error('Player not found', 'player_not_found')
        why = reason(data.get('reason', ''))
        if not send_cmd('ADMIN|KICK|%s|%s' % (player['id'], why)):
            return error('Could not queue command', 'queue_failed', 500)
        audit(session.get('user'), 'moderation.kick', {'pid': player['id'], 'reason': why})
        return jsonify(success=True, queued=True)

    @app.route('/api/moderation/<operation>', methods=['POST'])
    def moderation_change(operation):
        if operation not in ('ban', 'unban', 'whitelist'):
            return error('Not found', 'not_found', 404)
        if role_reader() != 'admin':
            return error('Admin role required', 'admin_required', 403)
        data = body()
        if data is None:
            return error('JSON object required', 'invalid_request')
        beammp, ip = clean(data.get('beammp', ''), 64), clean(data.get('ip', ''), 64)
        player = None
        if operation == 'ban' and 'pid' in data:
            player = resolve(data['pid'], current_players()[0])
            if player is None:
                return error('Player not found', 'player_not_found')
            beammp, ip = clean(player.get('beammp', ''), 64), clean(player.get('ip', ''), 64)
        action = data.get('action') if operation == 'whitelist' else operation
        if operation == 'whitelist' and action not in ('add', 'remove', 'enable', 'disable'):
            return error('Invalid action', 'invalid_action')
        if action not in ('enable', 'disable') and not (beammp or ip):
            return error('BeamMP ID or IP required', 'missing_identifier')
        if operation == 'ban':
            if player is None:
                player = next((p for p in current_players()[0] if matches(
                    {'beammp': clean(p.get('beammp', ''), 64), 'ip': clean(p.get('ip', ''), 64)},
                    beammp, ip)), None)
            if matches({'beammp': beammp, 'ip': ip}, clean(session.get('beammp', ''), 64), clean(session.get('ip', ''), 64)):
                return error('Cannot ban yourself', 'self_ban', 403)
            minutes = data.get('minutes', 0)
            if isinstance(minutes, bool) or not isinstance(minutes, int) or minutes < 0 or minutes > 52560000:
                return error('Invalid duration', 'invalid_minutes')
        now = int(time.time())
        name = clean(player.get('name') if player else data.get('name', ''), 64)
        entry = {'beammp': beammp, 'ip': ip, 'name': name, 'by': clean(session.get('user', ''), 64), 'created_at': now}
        if operation == 'ban':
            entry.update(reason=clean(data.get('reason', ''), 160), until=now + minutes * 60 if minutes else 0)
        if operation == 'whitelist':
            entry['note'] = clean(data.get('note', ''), 200)

        def mutate(state):
            if operation == 'ban' or action == 'add':
                key = 'bans' if operation == 'ban' else 'whitelist'
                if len(state[key]) >= 500:
                    raise ValueError('limit_reached')
                state[key].append(entry)
                return entry
            if action in ('enable', 'disable'):
                state['whitelist_enabled'] = action == 'enable'
                return None
            key = 'bans' if operation == 'unban' else 'whitelist'
            old = len(state[key])
            state[key] = [e for e in state[key] if not matches(e, beammp, ip)]
            return old - len(state[key])
        try:
            result = store.change(mutate)
        except ValueError:
            return error('Entry limit reached', 'limit_reached', 409)
        queued = None
        if operation == 'ban' and player:
            queued = send_cmd('ADMIN|KICK|%s|%s' % (player['id'], reason(data.get('reason', ''))))
        audit(session.get('user'), 'moderation.' + operation,
              {'action': action, 'beammp': beammp, 'ip': ip, 'pid': player['id'] if player else None})
        response = {'success': True}
        if operation == 'ban':
            response.update(entry=result, queued=queued)
        elif isinstance(result, int) and not isinstance(result, bool):
            response['removed'] = result
        return jsonify(response)
