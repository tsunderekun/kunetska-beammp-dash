"""File-backed moderation API. Enforcement is handled by the server plugin."""
import json
import math
import os
import tempfile
import threading
import time
import unicodedata
from collections import deque

from flask import jsonify, request, session

try:
    from .p0_backend import role_at_least
except ImportError:
    from p0_backend import role_at_least


def clean(value, limit):
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        return ''
    return ''.join(c for c in str(value) if not unicodedata.category(c).startswith('C')).strip()[:limit]


def matches(entry, beammp, ip):
    if beammp and entry.get('beammp'):
        return entry['beammp'] == beammp
    return bool(ip and entry.get('ip') == ip)


class ModerationStore:
    def __init__(self, path):
        self.path = os.path.abspath(path)
        self.lock = threading.Lock()
        self.expired = {'bans': [], 'mutes': []}
        self.last_identity_poll_write = 0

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

    def _read(self, now=None):
        empty = {'version': 3, 'whitelist_enabled': False, 'bans': [], 'mutes': [], 'whitelist': [], 'identities': []}
        try:
            with open(self.path, encoding='utf-8') as f:
                data = json.load(f)
            if (not isinstance(data, dict) or data.get('version') not in (1, 2, 3) or
                    not isinstance(data.get('whitelist_enabled'), bool) or
                    not all(isinstance(data.get(k), list) and all(isinstance(e, dict) for e in data[k])
                            for k in ('bans', 'whitelist')) or
                    (data['version'] >= 2 and (not isinstance(data.get('mutes'), list) or
                     not all(isinstance(e, dict) for e in data['mutes']))) or
                    (data['version'] == 3 and (not isinstance(data.get('identities'), list) or
                     not all(isinstance(e, dict) for e in data['identities'])))):
                return empty
            changed = data['version'] != 3
            data['version'] = 3
            data.setdefault('mutes', [])
            data.setdefault('identities', [])
            now = time.time() if now is None else now
            for key in ('bans', 'mutes'):
                kept = []
                for entry in data[key]:
                    until = entry.get('until')
                    if isinstance(until, (int, float)) and (until == 0 or until > now):
                        kept.append(entry)
                    else:
                        self.expired[key].append(entry)
                        changed = True
                data[key] = kept
            if changed:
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

    @staticmethod
    def record(data, players, now, force=False):
        identities = data['identities']
        changed = False
        for player in players:
            beammp, ip = clean(player.get('beammp'), 64), clean(player.get('ip'), 64)
            if not (beammp or ip):
                continue
            name = clean(player.get('name'), 64)
            found = next((e for e in identities if e.get('beammp') == beammp and e.get('ip') == ip), None)
            if found is None:
                identities.append({'beammp': beammp, 'ip': ip, 'name': name, 'first_seen': now, 'last_seen': now})
                changed = True
            elif force or now - (found.get('last_seen') or 0) >= 60:
                found.update(name=name, last_seen=now)
                changed = True
        if len(identities) > 1000:
            identities.sort(key=lambda e: e.get('last_seen') or 0, reverse=True)
            del identities[1000:]
            changed = True
        return changed

    def record_poll(self, players):
        with self.lock:
            now = time.time()
            if now - self.last_identity_poll_write < 60:
                return
            self.last_identity_poll_write = now
            data = self._read(now)
            if self.record(data, players, now):
                self._write(data)

    def add_mute(self, entry):
        def add(data):
            if len(data['mutes']) >= 500:
                raise ValueError('limit_reached')
            data['mutes'].append(entry)
            return entry
        return self.change(add)

    def remove_mute(self, beammp='', ip=''):
        def remove(data):
            old = len(data['mutes'])
            data['mutes'] = [e for e in data['mutes'] if not matches(e, beammp, ip)]
            return old - len(data['mutes'])
        return self.change(remove)

    def sweep_expired(self, now=None):
        with self.lock:
            self._read(now)
            result = self.expired
            self.expired = {'bans': [], 'mutes': []}
            return result


def register_moderation_routes(app, path, players_reader, role_reader, send_cmd, audit, emit=None, start_sweeper=True):
    store = ModerationStore(path)
    emit = emit or (lambda event, data: None)
    rate_lock = threading.Lock()
    actions = {}

    def sweep():
        while True:
            time.sleep(60)
            try:
                removed = store.sweep_expired()
                if removed['bans'] or removed['mutes']:
                    audit('system', 'moderation.expire', removed)
            except Exception:
                app.logger.exception('Moderation expiration sweep failed')

    if start_sweeper:
        threading.Thread(target=sweep, daemon=True, name='moderation-sweeper').start()

    @app.before_request
    def moderation_rate_limit():
        if request.method != 'POST' or request.path not in {
                '/api/moderation/' + op for op in ('kick', 'ban', 'unban', 'mute', 'unmute', 'whitelist')}:
            return None
        actor = session.get('user') or request.remote_addr or 'unknown'
        now = time.monotonic()
        with rate_lock:
            for key in list(actions):
                while actions[key] and actions[key][0] <= now - 60:
                    actions[key].popleft()
                if not actions[key]:
                    del actions[key]
            window = actions.setdefault(actor, deque())
            if len(window) >= 30:
                response = jsonify(success=False, error='Too many moderation actions', code='rate_limited')
                response.status_code = 429
                response.headers['Retry-After'] = str(max(1, math.ceil(60 - (now - window[0]))))
                return response
            window.append(now)

    def error(message, code, status=400):
        return jsonify(success=False, error=message, code=code), status

    def body():
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else None

    def current_players():
        players, updated, fresh = players_reader()
        return (players if fresh else []), updated, fresh

    def public(entry):
        result = {k: v for k, v in entry.items() if k != 'ip' or role_reader() == 'admin'}
        result['kind'] = 'beammp' if entry.get('beammp') else 'ip'
        return result

    def resolve(pid, players):
        if isinstance(pid, bool) or not str(pid).isdigit():
            return None
        return next((p for p in players if p['id'] == int(pid)), None)

    def reason(value):
        return clean(value, 120).replace('|', '')

    @app.route('/api/players')
    def moderation_players():
        players, updated, fresh = current_players()
        if fresh:
            store.record_poll(players)
        result = [public({'id': p['id'], 'name': clean(p.get('name'), 64),
                          'beammp': clean(p.get('beammp'), 64), 'ip': clean(p.get('ip'), 64)})
                  for p in players]
        result.sort(key=lambda p: p['name'].casefold())
        return jsonify(success=True, players=result, updated=updated, fresh=fresh, count=len(result))

    @app.route('/api/moderation')
    def moderation_get():
        data = store.read()
        return jsonify(success=True, whitelist_enabled=data['whitelist_enabled'],
                       bans=[public(e) for e in data['bans']], mutes=[public(e) for e in data['mutes']],
                       whitelist=[public(e) for e in data['whitelist']])

    @app.route('/api/moderation/identities')
    def moderation_identities():
        if not role_at_least(role_reader(), 'admin'):
            return error('Admin role required', 'admin_required', 403)
        query = clean(request.args.get('q', ''), 64).casefold()
        identities = sorted(store.read()['identities'], key=lambda e: e.get('last_seen') or 0, reverse=True)
        filtered = [e for e in identities if any(query in str(e.get(k, '')).casefold() for k in ('name', 'beammp', 'ip'))]
        groups = {}
        for entry in identities:
            if entry.get('ip') and entry.get('beammp'):
                groups.setdefault(entry['ip'], []).append(entry)
        shared = [{'ip': ip, 'identities': entries} for ip, entries in groups.items()
                  if len({e['beammp'] for e in entries}) > 1 and
                  any(e in filtered for e in entries)][:50]
        return jsonify(success=True, identities=filtered[:200], shared=shared)

    @app.route('/api/moderation/kick', methods=['POST'])
    def moderation_kick():
        if not role_at_least(role_reader(), 'operator'):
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
        store.change(lambda state: store.record(state, [player], time.time(), force=True))
        details = {'pid': player['id'], 'name': clean(player.get('name'), 64),
                   'beammp': clean(player.get('beammp'), 64), 'reason': why,
                   'by': session.get('user') or request.remote_addr}
        audit(session.get('user') or request.remote_addr, 'moderation.kick', details)
        emit('player.kick', details)
        return jsonify(success=True, queued=True)

    @app.route('/api/moderation/<operation>', methods=['POST'])
    def moderation_change(operation):
        if operation not in ('ban', 'unban', 'mute', 'unmute', 'whitelist'):
            return error('Not found', 'not_found', 404)
        # Player moderation (ban, unban, mute, unmute) is an operator action.
        # The whitelist is a server-wide access switch and stays admin-only.
        if operation == 'whitelist' and not role_at_least(role_reader(), 'admin'):
            return error('Admin role required', 'admin_required', 403)
        if operation != 'whitelist' and not role_at_least(role_reader(), 'operator'):
            return error('Operator role required', 'forbidden', 403)
        data = body()
        if data is None:
            return error('JSON object required', 'invalid_request')
        beammp, ip = clean(data.get('beammp', ''), 64), clean(data.get('ip', ''), 64)
        player = None
        if operation in ('ban', 'mute', 'unban', 'unmute') and 'pid' in data:
            player = resolve(data['pid'], current_players()[0])
            if player is None:
                return error('Player not found', 'player_not_found')
            beammp, ip = clean(player.get('beammp', ''), 64), clean(player.get('ip', ''), 64)
        action = data.get('action') if operation == 'whitelist' else operation
        if operation == 'whitelist' and action not in ('add', 'remove', 'enable', 'disable'):
            return error('Invalid action', 'invalid_action')
        if action not in ('enable', 'disable') and not (beammp or ip):
            return error('BeamMP ID or IP required', 'missing_identifier')
        if operation in ('ban', 'mute', 'unban', 'unmute'):
            if player is None:
                player = next((p for p in current_players()[0] if matches(
                    {'beammp': clean(p.get('beammp', ''), 64), 'ip': clean(p.get('ip', ''), 64)},
                    beammp, ip)), None)
        if operation in ('ban', 'mute'):
            minutes = data.get('minutes', 0)
            if isinstance(minutes, bool) or not isinstance(minutes, int) or minutes < 0 or minutes > 52560000:
                return error('Invalid duration', 'invalid_minutes')
        now = int(time.time())
        name = clean(player.get('name') if player else data.get('name', ''), 64)
        actor = session.get('user') or request.remote_addr
        entry = {'beammp': beammp, 'ip': ip, 'name': name, 'by': clean(actor, 64), 'created_at': now, 'kind': 'beammp' if beammp else 'ip'}
        if operation in ('ban', 'mute'):
            entry.update(reason=clean(data.get('reason', ''), 160), until=now + minutes * 60 if minutes else 0)
        if operation == 'whitelist':
            entry['note'] = clean(data.get('note', ''), 200)

        related = []
        def mutate(state):
            if operation in ('ban', 'mute') or action == 'add':
                key = {'ban': 'bans', 'mute': 'mutes'}.get(operation, 'whitelist')
                if len(state[key]) >= 500:
                    raise ValueError('limit_reached')
                if player and operation in ('ban', 'mute'):
                    store.record(state, [player], now, force=True)
                if operation in ('ban', 'mute'):
                    target_beammp = clean(player.get('beammp'), 64) if player else beammp
                    target_ip = clean(player.get('ip'), 64) if player else ip
                    target = (target_beammp, target_ip)
                    seen = set()
                    for identity in sorted(state['identities'], key=lambda e: e.get('last_seen') or 0, reverse=True):
                        pair = (identity.get('beammp', ''), identity.get('ip', ''))
                        if pair != target and pair not in seen and ((target_beammp and pair[0] == target_beammp) or (target_ip and pair[1] == target_ip)):
                            related.append(identity)
                            seen.add(pair)
                            if len(related) == 10:
                                break
                state[key].append(entry)
                return entry
            if action in ('enable', 'disable'):
                if action == 'enable' and not state['whitelist']:
                    raise ValueError('whitelist_empty')
                state['whitelist_enabled'] = action == 'enable'
                return None
            key = {'unban': 'bans', 'unmute': 'mutes'}.get(operation, 'whitelist')
            if player and operation in ('unban', 'unmute'):
                store.record(state, [player], now, force=True)
            old = len(state[key])
            state[key] = [e for e in state[key] if not matches(e, beammp, ip)]
            return old - len(state[key])
        try:
            result = store.change(mutate)
        except ValueError as exc:
            code = str(exc)
            return error('Whitelist is empty' if code == 'whitelist_empty' else 'Entry limit reached', code, 409)
        queued = None
        if operation == 'ban' and player:
            queued = send_cmd('ADMIN|KICK|%s|%s' % (player['id'], reason(data.get('reason', ''))))
        details = dict(entry, action=action, pid=player['id'] if player else None,
                       reason=clean(data.get('reason', ''), 160),
                       minutes=minutes if operation in ('ban', 'mute') else None,
                       until=entry.get('until'), removed=result if operation in ('unban', 'unmute') else None)
        audit(actor, 'moderation.' + operation, details)
        if operation != 'whitelist':
            emit('player.' + operation, {k: v for k, v in details.items() if k != 'ip'})
        response = {'success': True}
        if operation in ('ban', 'mute'):
            response['entry'] = public(result)
            response['related'] = [public(e) for e in related]
            if operation == 'ban':
                response['queued'] = queued
                response['evasion'] = bool(related)
        elif isinstance(result, int) and not isinstance(result, bool):
            response['removed'] = result
        return jsonify(response)

    return store
