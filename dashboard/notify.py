"""Bounded, asynchronous outbound notifications; credentials stay local."""
import copy
import hashlib
import hmac
import html
import json
import math
import os
import queue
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
            'timeout': 10, 'min_interval': 2.0,
            'discord': {'username': 'Kunetska', 'avatar_url': '', 'thread_id': ''},
            'telegram': {'bot_token': '', 'chat_id': '', 'parse_mode': 'HTML',
                         'disable_notification': False, 'disable_web_page_preview': True},
            'events': {'server.start': True, 'server.stop': True, 'server.restart': True,
                       'server.crash': True, 'player.join': False, 'player.leave': False,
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
            if not (0 <= value <= 3600) or (key == 'timeout' and value < 1):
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
    if settings['telegram']['parse_mode'] not in ('HTML', ''):
        raise ValueError('Invalid Telegram parse mode')


def build_request(settings, event, data, text=None, test=False, server=None):
    timestamp = datetime.now(timezone.utc).isoformat()
    text = str(text if text is not None else event)
    headers = {'Content-Type': 'application/json'}
    mode = settings['mode']
    if mode == 'generic':
        url = settings['url']
        payload = {'event': event, 'timestamp': timestamp, 'server': server or {'name': 'Kunetska', 'version': ''},
                   'data': data, 'text': text}
    elif mode == 'discord':
        options = settings['discord']
        url = settings['url']
        query = {'wait': 'true' if test else 'false'}
        if options['thread_id']:
            query['thread_id'] = options['thread_id']
        url += ('&' if '?' in url else '?') + urlencode(query)
        payload = {'username': options['username'][:80], 'embeds': [{'title': event[:256],
                   'description': text[:4096]}], 'allowed_mentions': {'parse': []}}
        if options['avatar_url']:
            payload['avatar_url'] = options['avatar_url']
    else:
        options = settings['telegram']
        url = 'https://api.telegram.org/bot%s/sendMessage' % options['bot_token']
        # Escape before truncation, without leaving a partial entity.
        raw = text[:4096]
        escaped = html.escape(raw, quote=False) if options['parse_mode'] == 'HTML' else raw
        if len(escaped) > 4096:
            lo, hi = 0, len(raw)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                candidate = html.escape(raw[:mid], quote=False) if options['parse_mode'] == 'HTML' else raw[:mid]
                if len(candidate) <= 4096:
                    lo = mid
                else:
                    hi = mid - 1
            escaped = html.escape(raw[:lo], quote=False) if options['parse_mode'] == 'HTML' else raw[:lo]
        payload = {'chat_id': options['chat_id'], 'text': escaped, 'parse_mode': options['parse_mode'],
                   'disable_notification': options['disable_notification'],
                   'link_preview_options': {'is_disabled': options['disable_web_page_preview']}}
    body = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    if mode == 'generic' and settings['secret']:
        headers['X-Kunetska-Signature'] = 'sha256=' + hmac.new(settings['secret'].encode(), body, hashlib.sha256).hexdigest()
        headers['X-Kunetska-Event'] = event
    return url, headers, body


class Notifier:
    def __init__(self, path, server=None, start=True):
        self.path = path
        self.server = server or {'name': 'Kunetska', 'version': ''}
        self.lock = threading.RLock()
        self.send_lock = threading.Lock()
        self.queue = queue.Queue(maxsize=500)
        self.health = {'sent': 0, 'failed': 0, 'last_success': None, 'last_error': None}
        self.last_send = 0
        if start:
            threading.Thread(target=self._worker, daemon=True, name='notify-worker').start()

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
            return dict(self.health, queue_size=self.queue.qsize())

    def emit(self, event, data, text=None):
        try:
            with self.lock:
                settings = self._load()
            if not settings['enabled'] or not settings['events'].get(event, False):
                return False
            self.queue.put_nowait((event, copy.deepcopy(data), text))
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

    def _deliver(self, event, data, text):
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
