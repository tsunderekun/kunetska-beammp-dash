"""Bounded, asynchronous outbound notifications; credentials stay local."""
import copy
import hashlib
import hmac
import html
import json
import logging
import math
import os
import queue
import re
import secrets
import tempfile
import threading
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlencode

try:
    from . import proxy
except ImportError:
    import proxy


DEFAULTS = {'enabled': False, 'mode': 'generic', 'url': '', 'secret': '', 'proxy': '',
            'timeout': 10, 'min_interval': 2.0, 'language': 'en',
            'player_digest_seconds': 300, 'crash_dedup_seconds': 600,
            'discord': {'username': 'Kunetska', 'avatar_url': '', 'thread_id': ''},
            'telegram': {'bot_token': '', 'chat_id': '', 'parse_mode': 'HTML',
                         'disable_notification': False, 'disable_web_page_preview': True},
            'events': {'server.start': True, 'server.stop': True, 'server.restart': True,
                       'server.crash': True, 'player.join': False, 'player.leave': False,
                       'player.digest': True, 'player.kick': False, 'player.ban': False,
                       'player.mute': False, 'player.unban': False, 'player.unmute': False,
                       'race.start': True, 'race.finish': True, 'backup': False, 'incident': False}}


def _merge(target, changes, path=''):
    if not isinstance(changes, dict) or set(changes) - set(target):
        raise ValueError('Invalid settings fields')
    for key, value in changes.items():
        old = target[key]
        if isinstance(old, dict):
            _merge(old, value, path + key + '.')
        elif isinstance(old, bool):
            if not isinstance(value, bool):
                raise ValueError('Invalid boolean setting')
            target[key] = value
        elif isinstance(old, (int, float)):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError('Invalid numeric setting')
            if key in ('player_digest_seconds', 'crash_dedup_seconds') and not isinstance(value, int):
                raise ValueError('Expected integer setting')
            if not (0 <= value <= (86400 if key == 'crash_dedup_seconds' else 3600)) or (key == 'timeout' and value < 1):
                raise ValueError('Numeric setting out of range')
            target[key] = value
        else:
            if not isinstance(value, str) or len(value) > 4096 or any(ord(c) < 32 for c in value):
                raise ValueError('Invalid string setting')
            if value or path + key not in ('url', 'secret', 'proxy', 'telegram.bot_token'):
                target[key] = value


def _validate(settings):
    if settings['mode'] not in ('generic', 'discord', 'telegram'):
        raise ValueError('Invalid mode')
    for key in ('url', 'proxy'):
        value = settings[key]
        if value:
            parsed = urlsplit(value)
            schemes = ('http', 'https', 'socks5', 'socks5h') if key == 'proxy' else ('http', 'https')
            if parsed.scheme not in schemes or not parsed.hostname:
                raise ValueError('Invalid URL')
    if settings['language'] not in ('en', 'ru'):
        raise ValueError('Invalid language')
    if settings['telegram']['parse_mode'] not in ('HTML', 'MarkdownV2', ''):
        raise ValueError('Invalid Telegram parse mode')


COLORS = {'critical': 0xE5484D, 'warning': 0xF5A524, 'success': 0x30A46C,
          'info': 0x3E63DD, 'muted': 0x6B7280, 'gold': 0xF2B632}
TITLES = {
    'server.start': ('Server started', 'Сервер запущен', 'success'),
    'server.stop': ('Server stopped', 'Сервер остановлен', 'muted'),
    'server.restart': ('Server restarted', 'Сервер перезапущен', 'info'),
    'server.crash': ('Server crash', 'Сбой сервера', 'critical'),
    'player.join': ('Player joined', 'Игрок подключился', 'info'),
    'player.leave': ('Player left', 'Игрок вышел', 'muted'),
    'player.kick': ('Player kicked', 'Игрок исключён', 'warning'),
    'player.ban': ('Player banned', 'Игрок заблокирован', 'critical'),
    'player.mute': ('Player muted', 'Игроку запрещён чат', 'warning'),
    'player.unban': ('Player unbanned', 'Игрок разблокирован', 'success'),
    'player.unmute': ('Player unmuted', 'Игроку разрешён чат', 'success'),
    'player.digest': ('Player activity', 'Активность игроков', 'info'),
    'race.start': ('Race started', 'Заезд начался', 'info'),
    'race.finish': ('Race finished', 'Заезд завершён', 'gold'),
    'backup': ('Backup', 'Резервная копия', 'success'),
    'incident': ('Incident', 'Инцидент', 'warning'),
    'test': ('Notification test', 'Проверка уведомлений', 'info')}
LABELS = {'Version': 'Версия', 'Players': 'Игроки', 'Format': 'Формат', 'Track': 'Трасса',
          'Winner': 'Победитель', 'Participants': 'Участники', 'Reason': 'Причина',
          'Size': 'Размер', 'Player': 'Игрок', 'Kind': 'Тип', 'Action': 'Действие',
          'Recent count': 'Недавние сбои', 'Name': 'Имя', 'Error': 'Ошибка', 'Race': 'Заезд',
          'Until': 'До', 'Duration': 'Длительность', 'By': 'Модератор'}
FORMAT_LABELS = {
    'sprint': ('Sprint', 'Спринт'), 'rally': ('Rally', 'Ралли'), 'drag': ('Drag', 'Драг'),
    'derby': ('Derby', 'Дерби'), 'heat_final': ('Heat final', 'Хит+финал'),
    'figure8': ('Figure 8', 'Восьмёрка')}
REASON_LABELS = {
    'all finished': ('All finished', 'Все финишировали'),
    'finished': ('Finished', 'Финиш'), 'timeout': ('Timeout', 'Таймаут'),
    'stopped': ('Stopped', 'Остановлен')}


def _format_seconds(value):
    try:
        total = float(value)
    except (TypeError, ValueError):
        return ''
    if total <= 0:
        return ''
    minutes = int(total // 60)
    seconds = total - minutes * 60
    return ('%d:%04.1f' % (minutes, seconds)) if minutes else ('%.1f' % seconds)


def _label(mapping, raw, language):
    key = str(raw or '').lower()
    pair = mapping.get(key)
    if pair:
        return pair[1 if language == 'ru' else 0]
    return str(raw or '')


def format_event(event, data, language='en', server=None, text=None):
    data = data if isinstance(data, dict) else {}
    entry = TITLES.get(event, (event, event, 'info'))
    title = entry[1 if language == 'ru' else 0]
    color = COLORS['critical' if event == 'backup' and data.get('ok') is False else entry[2]]
    fields = []
    def add(label, value):
        if value is None or value == '':
            return
        if isinstance(value, list):
            value = ', '.join(str(v.get('name', '')) if isinstance(v, dict) else str(v) for v in value)
        if value != '':
            fields.append({'name': LABELS.get(label, label) if language == 'ru' else label,
                           'value': str(value), 'inline': True})
    body = '' if text is None else str(text)
    if event == 'server.start':
        add('Version', data.get('version') or (server or {}).get('version'))
        add('Players', data.get('players', data.get('online')))
    elif event == 'server.crash':
        add('Recent count', data.get('recent_count', data.get('count')))
        add('Action', data.get('action'))
    elif event in ('player.join', 'player.leave'):
        add('Player', data.get('name'))
        add('Players', '%s/%s' % (data['online'], data['max']) if data.get('max') is not None and data.get('online') is not None else data.get('online'))
    elif event in ('player.kick', 'player.ban', 'player.mute', 'player.unban', 'player.unmute'):
        add('Player', data.get('name') or data.get('beammp') or data.get('player'))
        add('Reason', data.get('reason'))
        if data.get('until'):
            add('Until', datetime.fromtimestamp(data['until'], timezone.utc).isoformat())
        elif event in ('player.ban', 'player.mute') and data.get('until') == 0:
            add('Duration', 'Навсегда' if language == 'ru' else 'Permanent')
        add('By', data.get('by'))
    elif event == 'player.digest':
        lines = []
        for key, sign in (('joins', '+'), ('leaves', '-')):
            for player in data.get(key, []):
                player = player if isinstance(player, dict) else {'name': player}
                online = player.get('online', data.get('online', '?'))
                maximum = player.get('max', data.get('max', '?'))
                lines.append('%s %s (%s/%s)' % (sign, player.get('name', ''), online, maximum))
        body = '\n'.join(lines)
    elif event in ('race.start', 'race.finish'):
        fmt = _label(FORMAT_LABELS, data.get('format'), language)
        track = str(data.get('track') or '')
        if event == 'race.finish' and (fmt or track):
            title = ' · '.join(x for x in (fmt, track) if x)
        add('Format', fmt)
        add('Track', track)
        if event == 'race.finish':
            results = [r for r in data.get('results', []) if isinstance(r, dict)]
            results.sort(key=lambda r: (not isinstance(r.get('place'), (int, float)), r.get('place') or 999999))
            lines = []
            for r in results:
                place = r.get('place')
                marker = {1: '🥇', 2: '🥈', 3: '🥉'}.get(place, str(place) + '.' if place else '•')
                status = 'DSQ' if r.get('disq') or r.get('dsq') else ('DNF' if not place or r.get('dnf') else '')
                if status:
                    details = [str(r.get('name', '')), status]
                else:
                    details = [str(r.get('name', ''))]
                    time_text = _format_seconds(r.get('time'))
                    if time_text:
                        details.append(time_text)
                    penalty = r.get('penalty_sec') or 0
                    if penalty:
                        details.append(('+%ss' if language == 'en' else '+%sс') % penalty)
                    score = r.get('score') or 0
                    if score:
                        details.append(('%s pts' if language == 'en' else '%s очк.') % score)
                lines.append(marker + ' ' + ' · '.join(x for x in details if x))
            body = '\n'.join(lines)
            winner = next((r for r in results if r.get('place') == 1 and not r.get('disq') and not r.get('dsq')), None)
            add('Winner', winner.get('name') if winner else None)
        add('Participants', data.get('participants'))
        if event == 'race.finish':
            add('Reason', _label(REASON_LABELS, data.get('reason'), language))
    elif event == 'backup':
        add('Name', data.get('name'))
        add('Size', data.get('size'))
        add('Error', data.get('error'))
    elif event == 'incident':
        add('Kind', data.get('kind'))
        add('Player', data.get('name') or data.get('player'))
        add('Race', data.get('race_id'))
    return {'title': str(title), 'text': body, 'fields': fields, 'color': color}


def _telegram_text(rich, mode):
    def escape(value, code=False):
        value = str(value)
        if mode == 'HTML':
            return html.escape(value, quote=False)
        if mode == 'MarkdownV2':
            return re.sub(r'([`\\])' if code else r'([_\*\[\]()~`>#+\-=|{}.!\\])', r'\\\1', value)
        return value
    def render(limit):
        remaining = limit
        def part(value, code=False):
            nonlocal remaining
            value = str(value)[:remaining]
            remaining -= len(value)
            return escape(value, code)
        title = part(rich['title'])
        result = ('<b>' + title + '</b>' if mode == 'HTML' else '*' + title + '*' if mode == 'MarkdownV2' else title)
        if rich['text'] and remaining:
            result += '\n' + part(rich['text'])
        for field in rich['fields']:
            if not remaining:
                break
            name, value = part(field['name']), part(field['value'], True)
            result += '\n' + name + ': ' + ('<code>' + value + '</code>' if mode == 'HTML' else '`' + value + '`' if mode == 'MarkdownV2' else value)
        return result
    lo, hi = 0, 4096
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if len(render(mid)) <= 4096:
            lo = mid
        else:
            hi = mid - 1
    return render(lo)


def build_request(settings, event, data, text=None, test=False, server=None):
    timestamp = datetime.now(timezone.utc).isoformat()
    rich = format_event(event, data, settings.get('language', 'en'), server, text)
    headers = {'Content-Type': 'application/json'}
    mode = settings['mode']
    if mode == 'generic':
        url = settings['url']
        payload = {'event': event, 'timestamp': timestamp, 'server': server or {'name': 'Kunetska', 'version': ''},
                   'data': data, **rich}
    elif mode == 'discord':
        options = settings['discord']
        url = settings['url']
        query = {'wait': 'true' if test else 'false'}
        if options['thread_id']:
            query['thread_id'] = options['thread_id']
        url += ('&' if '?' in url else '?') + urlencode(query)
        embed = {'title': rich['title'][:256], 'description': rich['text'][:4096],
                 'color': rich['color'], 'fields': [], 'footer': {'text': str((server or {}).get('name', 'Kunetska'))[:2048]},
                 'timestamp': timestamp}
        embed['footer']['text'] = embed['footer']['text'][:max(0, 6000 - len(embed['title']) - len(embed['description']))]
        remaining = max(0, 6000 - len(embed['title']) - len(embed['description']) - len(embed['footer']['text']))
        for field in rich['fields'][:25]:
            name = field['name'][:min(256, remaining)]
            remaining -= len(name)
            value = field['value'][:min(1024, remaining)]
            remaining -= len(value)
            if name and value:
                embed['fields'].append({'name': name, 'value': value, 'inline': field['inline']})
        payload = {'username': options['username'][:80], 'embeds': [embed], 'allowed_mentions': {'parse': []}}
        if options['avatar_url']:
            payload['avatar_url'] = options['avatar_url']
    else:
        options = settings['telegram']
        url = 'https://api.telegram.org/bot%s/sendMessage' % options['bot_token']
        payload = {'chat_id': options['chat_id'], 'text': _telegram_text(rich, options['parse_mode']), 'parse_mode': options['parse_mode'],
                   'disable_notification': options['disable_notification'],
                   'link_preview_options': {'is_disabled': options['disable_web_page_preview']}}
    body = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    if mode == 'generic' and settings['secret']:
        headers['X-Kunetska-Signature'] = 'sha256=' + hmac.new(settings['secret'].encode(), body, hashlib.sha256).hexdigest()
        headers['X-Kunetska-Event'] = event
    return url, headers, body


class Notifier:
    def __init__(self, path, server=None, start=True, spool_path=None):
        self.path = path
        self.spool_path = spool_path or os.environ.get('KUNETSKA_NOTIFY_SPOOL') or os.path.join(os.path.dirname(path), 'notify_spool.ndjson')
        self.server = server or {'name': 'Kunetska', 'version': ''}
        self.lock = threading.RLock()
        self.send_lock = threading.Lock()
        self.queue = queue.Queue(maxsize=500)
        self.health = {'sent': 0, 'failed': 0, 'last_success': None, 'last_error': None}
        self.last_send = 0
        self.last_crash = None
        self.crash_count = 0
        self.spool = self._read_spool()
        if start:
            with self.lock:
                try:
                    settings = self._load()
                    destination = (bool(settings['telegram']['bot_token'] and settings['telegram']['chat_id'])
                                   if settings['mode'] == 'telegram' else bool(settings['url']))
                    pending = [item for item in self.spool if destination and settings['enabled']
                               and self._allowed(settings, item['event'])]
                    if pending != self.spool:
                        self._write_spool(pending)
                    for item in pending:
                        self.queue.put_nowait((item['event'], item['data'], item['text'], item['id']))
                except (OSError, ValueError, TypeError):
                    logging.getLogger(__name__).warning('Could not restore notification spool')
            threading.Thread(target=self._worker, daemon=True, name='notify-worker').start()

    @staticmethod
    def _allowed(settings, event):
        if event == 'player.digest':
            return settings['events'].get('player.join') or settings['events'].get('player.leave')
        return settings['events'].get(event, False)

    def _read_spool(self):
        items, ids = [], set()
        corrupt = False
        try:
            with open(self.spool_path, encoding='utf-8') as source:
                for line in source:
                    try:
                        item = json.loads(line)
                        if (not isinstance(item, dict) or set(item) != {'id', 'event', 'data', 'text'}
                                or not isinstance(item['id'], str) or not re.fullmatch(r'[0-9a-f]{16}', item['id'])
                                or not isinstance(item['event'], str) or not isinstance(item['data'], dict)
                                or not (item['text'] is None or isinstance(item['text'], str))
                                or item['id'] in ids):
                            raise ValueError('Invalid spool entry')
                        ids.add(item['id'])
                        items.append(item)
                        if len(items) > 500:
                            ids.remove(items.pop(0)['id'])
                            corrupt = True
                    except (ValueError, TypeError):
                        corrupt = True
        except FileNotFoundError:
            pass
        except (OSError, UnicodeError):
            corrupt = True
        if corrupt:
            logging.getLogger(__name__).warning('Invalid or oversized notification spool; entries skipped')
            try:
                self._write_spool(items)
            except OSError:
                pass
        return items

    def _write_spool(self, items):
        directory = os.path.dirname(os.path.abspath(self.spool_path))
        os.makedirs(directory, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=directory, prefix='.notify-spool-')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as output:
                for item in items:
                    output.write(json.dumps(item, ensure_ascii=False, separators=(',', ':')) + '\n')
            os.replace(tmp, self.spool_path)
            self.spool = items
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def _append_spool(self, item):
        line = json.dumps(item, ensure_ascii=False, separators=(',', ':')) + '\n'
        if len(self.spool) >= 500:
            logging.getLogger(__name__).warning('Notification spool full; dropping oldest entry')
            self._write_spool(self.spool[-499:] + [item])
        else:
            os.makedirs(os.path.dirname(os.path.abspath(self.spool_path)), exist_ok=True)
            with open(self.spool_path, 'a', encoding='utf-8') as output:
                output.write(line)
            self.spool.append(item)

    def _load(self):
        settings = copy.deepcopy(DEFAULTS)
        try:
            with open(self.path, encoding='utf-8') as source:
                _merge(settings, json.load(source))
            _validate(settings)
        except FileNotFoundError:
            pass
        return settings

    def settings(self):
        with self.lock:
            result = self._load()
        url = result.pop('url')
        result['url_set'] = bool(url)
        # Host only; webhook paths, query strings and credentials are secrets.
        result['url_hint'] = (urlsplit(url).hostname or '') if url else ''
        result['secret_set'] = bool(result.pop('secret'))
        result['telegram']['token_set'] = bool(result['telegram'].pop('bot_token'))
        # Proxy URLs can contain passwords too.
        result['proxy_set'] = bool(result['proxy'])
        result['proxy'] = '' if '@' in result['proxy'] else result['proxy']
        return result

    def save(self, changes):
        with self.lock:
            if not isinstance(changes, dict):
                raise ValueError('Invalid settings')
            changes = copy.deepcopy(changes)
            for key in ('url_set', 'url_hint', 'secret_set', 'proxy_set'):
                changes.pop(key, None)
            if isinstance(changes.get('telegram'), dict):
                changes['telegram'].pop('token_set', None)
                if 'token' in changes['telegram']:
                    if 'bot_token' in changes['telegram']:
                        raise ValueError('Duplicate Telegram token')
                    changes['telegram']['bot_token'] = changes['telegram'].pop('token')
            settings = self._load()
            _merge(settings, changes)
            _validate(settings)
            directory = os.path.dirname(os.path.abspath(self.path))
            os.makedirs(directory, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=directory, prefix='.notify-')
            try:
                with os.fdopen(fd, 'w', encoding='utf-8') as output:
                    json.dump(settings, output, ensure_ascii=False, indent=2)
                os.replace(tmp, self.path)
            finally:
                if os.path.exists(tmp):
                    os.unlink(tmp)
        return self.settings()

    def status(self):
        with self.lock:
            return dict(self.health, queue_size=self.queue.qsize(), spooled=len(self.spool))

    def proxy(self):
        with self.lock:
            return self._load().get('proxy', '')

    def emit(self, event, data, text=None):
        try:
            with self.lock:
                settings = self._load()
                allowed = self._allowed(settings, event)
                if not settings['enabled'] or not allowed:
                    return False
                data = copy.deepcopy(data)
                if event == 'server.crash':
                    now = time.monotonic()
                    if self.last_crash is not None and now - self.last_crash < settings['crash_dedup_seconds']:
                        self.crash_count += 1
                        return False
                    data.setdefault('recent_count', self.crash_count + 1)
                item = {'id': secrets.token_hex(8), 'event': event, 'data': data, 'text': text}
                self._append_spool(item)
                if event == 'server.crash':
                    self.last_crash, self.crash_count = now, 0
                self.queue.put_nowait((event, data, text, item['id']))
            return True
        except (queue.Full, OSError, ValueError, TypeError):
            return False

    def _send(self, event, data, text=None, test=False):
        with self.lock:
            settings = self._load()
        url, headers, body = build_request(settings, event, data, text, test, self.server)
        if (settings['mode'] != 'telegram' and not settings['url']) or (settings['mode'] == 'telegram' and not settings['telegram']['bot_token']):
            return False, 0, 'Destination not configured', None
        try:
            with self.send_lock:
                delay = settings['min_interval'] - (time.monotonic() - self.last_send)
                if delay > 0:
                    time.sleep(delay)
                try:
                    status, response_headers, response = proxy.request(url, method='POST', data=body, headers=headers,
                                                                       timeout=settings['timeout'], proxy=settings['proxy'])
                finally:
                    self.last_send = time.monotonic()
        except Exception:
            return False, 0, 'Request failed', None
        retry = None
        if settings['mode'] == 'telegram':
            try:
                result = json.loads(response)
                if not result.get('ok'):
                    status = int(result.get('error_code') or status)
                    retry = result.get('parameters', {}).get('retry_after')
                elif 200 <= status < 300:
                    return True, status, None, None
            except (ValueError, TypeError, AttributeError):
                return False, status, 'Invalid Telegram response', None
        elif 200 <= status < 300:
            return True, status, None, None
        if status == 429 and retry is None:
            try:
                retry = float(next((v for k, v in response_headers.items() if k.lower() == 'retry-after'), 2))
            except (TypeError, ValueError):
                retry = 2
        return False, status, 'HTTP %s' % status, retry

    def test(self):
        success, status, error, _ = self._send('test', {}, 'Kunetska notification test', True)
        with self.lock:
            self.health['sent' if success else 'failed'] += 1
            if success:
                self.health['last_success'] = datetime.now(timezone.utc).isoformat()
            else:
                self.health['last_error'] = error
        result = {'success': success, 'status': status}
        if error:
            result['error'] = error
        return result

    def _deliver(self, event, data, text, item_id=None):
        for attempt in range(4):
            success, status, error, retry = self._send(event, data, text)
            if success or status not in (0, 429) and status < 500 or attempt == 3:
                break
            try:
                delay = max(0, min(3600, float(retry))) if status == 429 and retry is not None else (2, 10, 30)[attempt]
            except (ValueError, TypeError):
                delay = (2, 10, 30)[attempt]
            time.sleep(delay)
        with self.lock:
            if item_id and (success or status not in (0, 429) and status < 500):
                self._write_spool([item for item in self.spool if item['id'] != item_id])
            self.health['sent' if success else 'failed'] += 1
            if success:
                self.health['last_success'] = datetime.now(timezone.utc).isoformat()
            else:
                self.health['last_error'] = error

    def _worker(self):
        while True:
            item = self.queue.get()
            try:
                self._deliver(*item)
            except Exception:
                with self.lock:
                    self.health['failed'] += 1
                    self.health['last_error'] = 'Notification failed'
            finally:
                self.queue.task_done()
