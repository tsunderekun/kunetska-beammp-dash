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


DEFAULTS = {'enabled': False, 'proxy': '',
            'timeout': 10, 'min_interval': 2.0, 'language': 'en',
            'player_digest_seconds': 300, 'crash_dedup_seconds': 600,
            'targets': {'generic': {'enabled': False, 'url': '', 'secret': ''},
                        'discord': {'enabled': False, 'url': '', 'username': 'Kunetska', 'avatar_url': '', 'thread_id': ''},
                        'telegram': {'enabled': False, 'bot_token': '', 'chat_id': '', 'parse_mode': 'HTML',
                                     'disable_notification': False, 'disable_web_page_preview': True}},
            'events': {'server.start': True, 'server.stop': True, 'server.restart': True,
                       'server.crash': True, 'player.join': False, 'player.leave': False,
                       'player.digest': True, 'player.kick': False, 'player.ban': False,
                       'player.mute': False, 'player.unban': False, 'player.unmute': False,
                       'race.start': True, 'race.finish': True, 'backup': False, 'incident': False}}

# Empty strings and the display mask mean "keep the stored value" for these
# fields. Explicit clearing uses JSON null or one of the clear_* flags.
CLEARABLE_FIELDS = ('proxy', 'targets.generic.url', 'targets.generic.secret',
                    'targets.discord.url', 'targets.telegram.bot_token')
CLEAR_FLAGS = {
    'clear_proxy': 'proxy',
    'clear_generic_url': 'targets.generic.url',
    'clear_generic_secret': 'targets.generic.secret',
    'clear_discord_url': 'targets.discord.url',
    'clear_telegram_bot_token': 'targets.telegram.bot_token',
}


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
            if value is None:
                if path + key in CLEARABLE_FIELDS:
                    target[key] = ''
                    continue
                raise ValueError('Invalid string setting')
            if not isinstance(value, str) or len(value) > 4096 or any(ord(c) < 32 for c in value):
                raise ValueError('Invalid string setting')
            if path + key in CLEARABLE_FIELDS and value in ('', '••••••••'):
                continue
            target[key] = value


def _known_fields(template, values):
    if not isinstance(values, dict):
        return values
    return {key: _known_fields(template[key], value) if isinstance(template[key], dict) else value
            for key, value in values.items() if key in template}


def _validate(settings):
    targets = settings['targets']
    if settings['enabled'] and not any(t['enabled'] for t in targets.values()):
        raise ValueError('Enable at least one notification target')
    for name, fields in (('generic', ('url',)), ('discord', ('url',)), ('telegram', ('bot_token', 'chat_id'))):
        if targets[name]['enabled'] and any(not targets[name][field] for field in fields):
            raise ValueError('Missing required fields for ' + name)
    for key, value in (('url', targets['generic']['url']), ('url', targets['discord']['url']), ('proxy', settings['proxy'])):
        if value:
            parsed = urlsplit(value)
            schemes = ('http', 'https', 'socks5', 'socks5h') if key == 'proxy' else ('http', 'https')
            if parsed.scheme not in schemes or not parsed.hostname:
                raise ValueError('Invalid URL')
    if settings['language'] not in LANGUAGES:
        raise ValueError('Invalid language')
    if targets['telegram']['parse_mode'] not in ('HTML', 'MarkdownV2', ''):
        raise ValueError('Invalid Telegram parse mode')


LANGUAGES = ('en', 'ru', 'de', 'es', 'pt-br', 'fr', 'pl')
COLORS = {'critical': 0xE5484D, 'warning': 0xF5A524, 'success': 0x30A46C,
          'info': 0x3E63DD, 'muted': 0x6B7280, 'gold': 0xF2B632}
def _translations(*values):
    return dict(zip(LANGUAGES, values))


TITLES = {
    'server.start': _translations('Server started', 'Сервер запущен', 'Server gestartet', 'Servidor iniciado', 'Servidor iniciado', 'Serveur démarré', 'Serwer uruchomiony'),
    'server.stop': _translations('Server stopped', 'Сервер остановлен', 'Server gestoppt', 'Servidor detenido', 'Servidor parado', 'Serveur arrêté', 'Serwer zatrzymany'),
    'server.restart': _translations('Server restarted', 'Сервер перезапущен', 'Server neugestartet', 'Servidor reiniciado', 'Servidor reiniciado', 'Serveur redémarré', 'Serwer uruchomiony ponownie'),
    'server.crash': _translations('Server crash', 'Сбой сервера', 'Serverabsturz', 'Fallo del servidor', 'Falha do servidor', 'Panne du serveur', 'Awaria serwera'),
    'player.join': _translations('Player joined', 'Игрок подключился', 'Spieler beigetreten', 'Jugador conectado', 'Jogador entrou', 'Joueur connecté', 'Gracz dołączył'),
    'player.leave': _translations('Player left', 'Игрок вышел', 'Spieler gegangen', 'Jugador desconectado', 'Jogador saiu', 'Joueur déconnecté', 'Gracz wyszedł'),
    'player.kick': _translations('Player kicked', 'Игрок исключён', 'Spieler entfernt', 'Jugador expulsado', 'Jogador expulso', 'Joueur expulsé', 'Gracz wyrzucony'),
    'player.ban': _translations('Player banned', 'Игрок заблокирован', 'Spieler gesperrt', 'Jugador bloqueado', 'Jogador banido', 'Joueur banni', 'Gracz zbanowany'),
    'player.mute': _translations('Player muted', 'Игроку запрещён чат', 'Spieler stummgeschaltet', 'Jugador silenciado', 'Jogador silenciado', 'Joueur réduit au silence', 'Gracz wyciszony'),
    'player.unban': _translations('Player unbanned', 'Игрок разблокирован', 'Spieler entsperrt', 'Jugador desbloqueado', 'Jogador desbanido', 'Joueur débanni', 'Gracz odbanowany'),
    'player.unmute': _translations('Player unmuted', 'Игроку разрешён чат', 'Spieler freigeschaltet', 'Jugador reactivado', 'Jogador reativado', 'Joueur rétabli', 'Gracz odciszony'),
    'player.digest': _translations('Player activity', 'Активность игроков', 'Spieleraktivität', 'Actividad de jugadores', 'Atividade de jogadores', 'Activité des joueurs', 'Aktywność graczy'),
    'race.start': _translations('Race started', 'Заезд начался', 'Rennen gestartet', 'Carrera iniciada', 'Corrida iniciada', 'Course commencée', 'Wyścig rozpoczęty'),
    'race.finish': _translations('Race finished', 'Заезд завершён', 'Rennen beendet', 'Carrera terminada', 'Corrida concluída', 'Course terminée', 'Wyścig zakończony'),
    'backup': _translations('Backup', 'Резервная копия', 'Sicherung', 'Copia de seguridad', 'Cópia de segurança', 'Sauvegarde', 'Kopia zapasowa'),
    'incident': _translations('Incident', 'Инцидент', 'Vorfall', 'Incidente', 'Incidente', 'Incident', 'Incydent'),
    'test': _translations('Notification test', 'Проверка уведомлений', 'Benachrichtigungstest', 'Prueba de notificación', 'Teste de notificação', 'Test de notification', 'Test powiadomień')}
SEVERITIES = dict(zip(TITLES, ('success', 'muted', 'info', 'critical', 'info', 'muted', 'warning',
                               'critical', 'warning', 'success', 'success', 'info', 'info', 'gold',
                               'success', 'warning', 'info')))
LABELS = {
    'Version': _translations('Version', 'Версия', 'Version', 'Versión', 'Versão', 'Version', 'Wersja'),
    'Players': _translations('Players', 'Игроки', 'Spieler', 'Jugadores', 'Jogadores', 'Joueurs', 'Gracze'),
    'Format': _translations('Format', 'Формат', 'Format', 'Formato', 'Formato', 'Format', 'Format'),
    'Track': _translations('Track', 'Трасса', 'Strecke', 'Pista', 'Pista', 'Circuit', 'Trasa'),
    'Car': _translations('Car', 'Машина', 'Auto', 'Coche', 'Carro', 'Voiture', 'Samochód'),
    'Winner': _translations('Winner', 'Победитель', 'Sieger', 'Ganador', 'Vencedor', 'Gagnant', 'Zwycięzca'),
    'Participants': _translations('Participants', 'Участники', 'Teilnehmer', 'Participantes', 'Participantes', 'Participants', 'Uczestnicy'),
    'Reason': _translations('Reason', 'Причина', 'Grund', 'Motivo', 'Motivo', 'Raison', 'Powód'),
    'Size': _translations('Size', 'Размер', 'Größe', 'Tamaño', 'Tamanho', 'Taille', 'Rozmiar'),
    'Player': _translations('Player', 'Игрок', 'Spieler', 'Jugador', 'Jogador', 'Joueur', 'Gracz'),
    'Kind': _translations('Kind', 'Тип', 'Art', 'Tipo', 'Tipo', 'Type', 'Rodzaj'),
    'Action': _translations('Action', 'Действие', 'Aktion', 'Acción', 'Ação', 'Action', 'Działanie'),
    'Recent count': _translations('Recent count', 'Недавние сбои', 'Abstürze', 'Fallos', 'Falhas', 'Pannes', 'Awarie'),
    'Name': _translations('Name', 'Имя', 'Name', 'Nombre', 'Nome', 'Nom', 'Nazwa'),
    'Error': _translations('Error', 'Ошибка', 'Fehler', 'Error', 'Erro', 'Erreur', 'Błąd'),
    'Race': _translations('Race', 'Заезд', 'Rennen', 'Carrera', 'Corrida', 'Course', 'Wyścig'),
    'Until': _translations('Until', 'До', 'Bis', 'Hasta', 'Até', 'Jusqu’à', 'Do'),
    'Duration': _translations('Duration', 'Длительность', 'Dauer', 'Duración', 'Duração', 'Durée', 'Czas'),
    'By': _translations('By', 'Модератор', 'Moderator', 'Moderador', 'Moderador', 'Modérateur', 'Moderator')}
FORMAT_LABELS = {
    'sprint': _translations('Sprint', 'Спринт', 'Sprint', 'Esprint', 'Corrida curta', 'Sprint', 'Sprint'),
    'rally': _translations('Rally', 'Ралли', 'Rallye', 'Rali', 'Rali', 'Rallye', 'Rajd'),
    'drag': _translations('Drag', 'Драг', 'Beschleunigungsrennen', 'Carrera de aceleración', 'Corrida de arrancada', 'Course d’accélération', 'Wyścig równoległy'),
    'derby': _translations('Derby', 'Дерби', 'Crashrennen', 'Derbi de demolición', 'Derby de demolição', 'Derby de démolition', 'Derby zniszczenia'),
    'heat_final': _translations('Heat final', 'Хит+финал', 'Vorlauf und Finale', 'Serie y final', 'Bateria e final', 'Manche et finale', 'Bieg i finał'),
    'figure8': _translations('Figure 8', 'Восьмёрка', 'Achterstrecke', 'Circuito en ocho', 'Circuito em oito', 'Circuit en huit', 'Tor ósemkowy')}
REASON_LABELS = {
    'all finished': _translations('All finished', 'Все финишировали', 'Alle im Ziel', 'Todos terminaron', 'Todos concluíram', 'Tous ont terminé', 'Wszyscy ukończyli'),
    'finished': _translations('Finished', 'Финиш', 'Beendet', 'Terminado', 'Concluído', 'Terminé', 'Ukończono'),
    'timeout': _translations('Timeout', 'Таймаут', 'Zeitüberschreitung', 'Tiempo agotado', 'Tempo esgotado', 'Temps écoulé', 'Czas minął'),
    'stopped': _translations('Stopped', 'Остановлен', 'Gestoppt', 'Detenido', 'Interrompido', 'Arrêté', 'Zatrzymano')}
MANUAL_FINISH = _translations('finish set manually', 'финиш задан вручную', 'Ziel manuell gesetzt', 'meta fijada manualmente', 'meta definida manualmente', 'arrivée définie manuellement', 'meta ustawiona ręcznie')
PERMANENT = _translations('Permanent', 'Навсегда', 'Dauerhaft', 'Permanente', 'Permanente', 'Permanent', 'Na stałe')
PENALTY = _translations('+%s s', '+%s с', '+%s s', '+%s s', '+%s s', '+%s s', '+%s s')
SCORE = _translations('%s pts', '%s очк.', '%s pts', '%s pts', '%s pts', '%s pts', '%s pts')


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


def _pick(table, language):
    return table.get(language) or table['en']


def event_payload(item):
    """Unwrap the NDJSON envelope ``{type, data}`` used by the server log."""
    if not isinstance(item, dict):
        return {}
    data = item.get('data')
    return data if isinstance(data, dict) else item


def _label(mapping, raw, language):
    key = str(raw or '').lower()
    translations = mapping.get(key)
    if translations:
        return _pick(translations, language)
    return str(raw or '')


def _track_text(raw, language):
    """Turn the internal manual-finish marker into readable text."""
    value = str(raw or '').strip()
    if not value:
        return value
    # heat_final appends a stage (" · отбор" / " · финал") to the finish label.
    base, sep, rest = value.partition(' · ')
    if base.lower() in ('вручную', 'manual', 'manual finish'):
        return _pick(MANUAL_FINISH, language) + (sep + rest if sep else '')
    return value


def format_event(event, data, language='en', server=None, text=None):
    data = data if isinstance(data, dict) else {}
    title = _pick(TITLES[event], language) if event in TITLES else event
    color = COLORS['critical' if event == 'backup' and data.get('ok') is False else SEVERITIES.get(event, 'info')]
    fields = []
    def add(label, value):
        if value is None or value == '':
            return
        if isinstance(value, list):
            value = ', '.join(str(v.get('name', '')) if isinstance(v, dict) else str(v) for v in value)
        if value != '':
            fields.append({'name': _pick(LABELS[label], language) if label in LABELS else label,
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
            add('Duration', _pick(PERMANENT, language))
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
        track = _track_text(data.get('track'), language)
        if event == 'race.finish' and (fmt or track):
            title = ' · '.join(x for x in (fmt, track) if x)
        add('Format', fmt)
        add('Track', track)
        add('Car', data.get('car'))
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
                        details.append(_pick(PENALTY, language) % penalty)
                    score = r.get('score') or 0
                    if score:
                        details.append(_pick(SCORE, language) % score)
                lines.append(marker + ' ' + ' · '.join(x for x in details if x))
            body = '\n'.join(lines)
            winner = next((r for r in results if r.get('place') == 1 and not r.get('disq') and not r.get('dsq')), None)
            add('Winner', winner.get('name') if winner else None)
        add('Participants', data.get('participants'))
        if event == 'race.finish':
            add('Reason', _label(REASON_LABELS, str(data.get('reason') or '').replace('_', ' '), language))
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


def _build_target(settings, mode, event, data, text=None, test=False, server=None):
    timestamp = datetime.now(timezone.utc).isoformat()
    rich = format_event(event, data, settings.get('language', 'en'), server, text)
    headers = {'Content-Type': 'application/json'}
    options = settings['targets'][mode]
    if mode == 'generic':
        url = options['url']
        payload = {'event': event, 'timestamp': timestamp, 'server': server or {'name': 'Kunetska', 'version': ''},
                   'data': data, **rich}
    elif mode == 'discord':
        url = options['url']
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
        url = 'https://api.telegram.org/bot%s/sendMessage' % options['bot_token']
        payload = {'chat_id': options['chat_id'], 'text': _telegram_text(rich, options['parse_mode']), 'parse_mode': options['parse_mode'],
                   'disable_notification': options['disable_notification'],
                   'link_preview_options': {'is_disabled': options['disable_web_page_preview']}}
    body = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    if mode == 'generic' and options['secret']:
        headers['X-Kunetska-Signature'] = 'sha256=' + hmac.new(options['secret'].encode(), body, hashlib.sha256).hexdigest()
        headers['X-Kunetska-Event'] = event
    return url, headers, body


def build_requests(settings, event, data, text=None, test=False, server=None):
    requests = []
    for name in ('generic', 'discord', 'telegram'):
        if settings['targets'][name]['enabled']:
            url, headers, body = _build_target(settings, name, event, data, text, test, server)
            requests.append({'target': name, 'url': url, 'body': body, 'headers': headers})
    return requests


def build_request(settings, event, data, text=None, test=False, server=None):
    requests = build_requests(settings, event, data, text, test, server)
    if not requests:
        return None
    request = requests[0]
    return request['url'], request['headers'], request['body']


class Notifier:
    def __init__(self, path, server=None, start=True, spool_path=None):
        self.path = path
        self.spool_path = spool_path or os.environ.get('KUNETSKA_NOTIFY_SPOOL') or os.path.join(os.path.dirname(path), 'notify_spool.ndjson')
        self.server = server or {'name': 'Kunetska', 'version': ''}
        self.lock = threading.RLock()
        self.send_lock = threading.Lock()
        self.queue = queue.Queue(maxsize=500)
        self.health = {'sent': 0, 'failed': 0, 'last_success': None, 'last_error': None}
        self.target_health = {name: {'sent': 0, 'failed': 0, 'last_success': None, 'last_error': None}
                              for name in DEFAULTS['targets']}
        self.last_send = 0
        self.last_crash = None
        self.crash_count = 0
        self.spool = self._read_spool()
        if start:
            with self.lock:
                try:
                    settings = self._load()
                    enabled = {name for name, target in settings['targets'].items() if target['enabled']}
                    pending = [item for item in self.spool if enabled - set(item['done']) and settings['enabled']
                               and self._allowed(settings, item['event'])]
                    if pending != self.spool:
                        self._write_spool(pending)
                    for item in pending:
                        self.queue.put_nowait((item['event'], item['data'], item['text'], item['id'], item['done']))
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
                        if (not isinstance(item, dict) or not {'id', 'event', 'data', 'text'} <= set(item) or set(item) - {'id', 'event', 'data', 'text', 'done'}
                                or not isinstance(item['id'], str) or not re.fullmatch(r'[0-9a-f]{16}', item['id'])
                                or not isinstance(item['event'], str) or not isinstance(item['data'], dict)
                                or not (item['text'] is None or isinstance(item['text'], str))
                                or not isinstance(item.get('done', []), list)
                                or any(name not in DEFAULTS['targets'] for name in item.get('done', []))
                                or item['id'] in ids):
                            raise ValueError('Invalid spool entry')
                        item.setdefault('done', [])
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
                raw = json.load(source)
                if not isinstance(raw, dict):
                    raise ValueError('Invalid settings')
                if 'targets' not in raw and any(k in raw for k in ('mode', 'url', 'secret', 'discord', 'telegram')):
                    mode = raw.get('mode', 'generic')
                    if mode not in DEFAULTS['targets']:
                        raise ValueError('Invalid mode')
                    targets = copy.deepcopy(DEFAULTS['targets'])
                    targets[mode]['enabled'] = True
                    for name in ('discord', 'telegram'):
                        if isinstance(raw.get(name), dict):
                            targets[name].update({k: v for k, v in raw[name].items() if k in targets[name]})
                    targets['generic']['secret'] = raw.get('secret', '')
                    if mode in ('generic', 'discord'):
                        targets[mode]['url'] = raw.get('url', '')
                    else:
                        targets['generic']['url'] = raw.get('url', '')
                    raw = {k: v for k, v in raw.items() if k in DEFAULTS and k != 'targets'}
                    raw['targets'] = targets
                else:
                    raw = _known_fields(DEFAULTS, raw)
                _merge(settings, raw)
            _validate(settings)
        except FileNotFoundError:
            pass
        return settings

    def settings(self):
        with self.lock:
            result = self._load()
        for name, fields in (('generic', ('url', 'secret')), ('discord', ('url',)), ('telegram', ('bot_token',))):
            for field in fields:
                result['targets'][name][field] = '••••••••' if result['targets'][name][field] else ''
        # Proxy URLs can contain passwords too.
        result['proxy_set'] = bool(result['proxy'])
        result['proxy'] = '' if '@' in result['proxy'] else result['proxy']
        return result

    def save(self, changes):
        with self.lock:
            if not isinstance(changes, dict):
                raise ValueError('Invalid settings')
            changes = copy.deepcopy(changes)
            changes.pop('proxy_set', None)
            clear = set()
            for flag, field in CLEAR_FLAGS.items():
                if flag not in changes:
                    continue
                value = changes.pop(flag)
                if not isinstance(value, bool):
                    raise ValueError('Invalid clear flag')
                if value:
                    clear.add(field)
            settings = self._load()
            _merge(settings, changes)
            for field in clear:
                node = settings
                parts = field.split('.')
                for part in parts[:-1]:
                    node = node[part]
                node[parts[-1]] = ''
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
            settings = self._load()
            targets = {name: copy.deepcopy(self.target_health[name]) for name, target in settings['targets'].items() if target['enabled']}
            return dict(self.health, queue_size=self.queue.qsize(), spooled=len(self.spool), targets=targets)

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
                item = {'id': secrets.token_hex(8), 'event': event, 'data': data, 'text': text, 'done': []}
                self._append_spool(item)
                if event == 'server.crash':
                    self.last_crash, self.crash_count = now, 0
                self.queue.put_nowait((event, data, text, item['id'], []))
            return True
        except (queue.Full, OSError, ValueError, TypeError):
            return False

    def _send(self, request, settings):
        url, headers, body = request['url'], request['headers'], request['body']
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
        if request['target'] == 'telegram':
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

    def _record(self, health, success, error):
        health['sent' if success else 'failed'] += 1
        if success:
            health['last_success'] = datetime.now(timezone.utc).isoformat()
        else:
            health['last_error'] = error

    def test(self):
        with self.lock:
            settings = self._load()
        requests = build_requests(settings, 'test', {}, 'Kunetska notification test', True, self.server)
        results = {}
        for request in requests:
            success, status, error, _ = self._send(request, settings)
            results[request['target']] = {'success': success, 'status': status, 'error': error}
            with self.lock:
                self._record(self.target_health[request['target']], success, error)
        success = bool(results) and all(result['success'] for result in results.values())
        with self.lock:
            self._record(self.health, success, next((r['error'] for r in results.values() if r['error']), 'No enabled targets'))
        return {'success': success, 'results': results}

    def _deliver(self, event, data, text, item_id=None, done=None):
        with self.lock:
            settings = self._load()
        done = set(done or [])
        requests = build_requests(settings, event, data, text, server=self.server)
        errors = []
        for request in requests:
            name = request['target']
            if name in done:
                continue
            for attempt in range(4):
                success, status, error, retry = self._send(request, settings)
                if success or status in (400, 401, 403, 404) or attempt == 3:
                    break
                try:
                    delay = max(0, min(3600, float(retry))) if status == 429 and retry is not None else (2, 10, 30)[attempt]
                except (ValueError, TypeError):
                    delay = (2, 10, 30)[attempt]
                time.sleep(delay)
            with self.lock:
                self._record(self.target_health[name], success, error)
                if success or status in (400, 401, 403, 404):
                    done.add(name)
                    if item_id:
                        items = copy.deepcopy(self.spool)
                        for item in items:
                            if item['id'] == item_id:
                                item['done'] = [n for n in DEFAULTS['targets'] if n in done]
                        self._write_spool(items)
            if not success:
                errors.append(error)
        complete = all(request['target'] in done for request in requests)
        with self.lock:
            if item_id and complete:
                self._write_spool([item for item in self.spool if item['id'] != item_id])
            self._record(self.health, complete and not errors, next(iter(errors), None))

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
