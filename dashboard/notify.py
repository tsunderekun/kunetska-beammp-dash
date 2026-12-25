"""Bounded, asynchronous outbound notifications; credentials stay local."""
import copy
import hashlib
import hmac
import html
import ipaddress
import json
import logging
import math
import os
import queue
import re
import secrets
import socket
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


class UnsafeTargetError(ValueError):
    """Outbound notification target is blocked (SSRF protection)."""


_BLOCKED_HOSTNAMES = frozenset({
    'localhost', 'localhost.localdomain', 'ip6-localhost', 'ip6-loopback',
})


def _address_is_public(address):
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            address = address.ipv4_mapped
        elif address.sixtofour is not None:
            address = address.sixtofour
        elif address.teredo is not None:
            return False
    if not isinstance(address, (ipaddress.IPv4Address, ipaddress.IPv6Address)):
        return False
    return bool(address.is_global and not (
        address.is_private or address.is_loopback or address.is_link_local
        or address.is_multicast or address.is_unspecified or address.is_reserved))


def _validate_target_url(url):
    """Static target URL validation (no DNS): scheme, hostname, literal IP."""
    try:
        parsed = urlsplit(url)
        hostname = parsed.hostname
        _port = parsed.port
    except ValueError:
        raise ValueError('Invalid URL') from None
    if parsed.scheme not in ('http', 'https') or not hostname:
        raise ValueError('Invalid URL')
    if parsed.username is not None or parsed.password is not None:
        raise ValueError('Invalid URL')
    host = hostname.rstrip('.').lower()
    if host in _BLOCKED_HOSTNAMES or host.endswith('.localhost'):
        raise ValueError('URL host is not allowed')
    try:
        literal = ipaddress.ip_address(host.split('%', 1)[0])
    except ValueError:
        literal = None
    if literal is not None and not _address_is_public(literal):
        raise ValueError('URL host is not allowed')


def _resolve_host_ips(hostname, port):
    """Resolve a hostname to all IP strings (mockable in tests)."""
    infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    result = []
    for info in infos:
        sockaddr = info[4] if len(info) > 4 else None
        if not sockaddr:
            continue
        value = str(sockaddr[0]).split('%', 1)[0]
        if value and value not in result:
            result.append(value)
    if not result:
        raise socket.gaierror('No addresses for target host')
    return result


def _assert_public_url(url):
    """Full SSRF check before sending: resolve hostname to public IPs only."""
    try:
        parsed = urlsplit(url)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        raise UnsafeTargetError('Invalid URL') from None
    if parsed.scheme not in ('http', 'https') or not hostname:
        raise UnsafeTargetError('Invalid URL')
    if parsed.username is not None or parsed.password is not None:
        raise UnsafeTargetError('Invalid URL')
    host = hostname.rstrip('.').lower()
    if host in _BLOCKED_HOSTNAMES or host.endswith('.localhost'):
        raise UnsafeTargetError('Outbound target is not allowed')
    default_port = 443 if parsed.scheme == 'https' else 80
    port = port or default_port
    try:
        literal = ipaddress.ip_address(host.split('%', 1)[0])
    except ValueError:
        literal = None
    if literal is not None:
        addresses = [literal]
    else:
        try:
            resolved = _resolve_host_ips(host, port)
        except Exception:
            raise UnsafeTargetError('Target host could not be resolved') from None
        addresses = []
        for item in resolved:
            try:
                addresses.append(ipaddress.ip_address(str(item).split('%', 1)[0]))
            except ValueError:
                raise UnsafeTargetError('Target host could not be resolved') from None
        if not addresses:
            raise UnsafeTargetError('Target host could not be resolved')
    for address in addresses:
        if not _address_is_public(address):
            raise UnsafeTargetError('Outbound target is not allowed')
    return True


def _validate(settings):
    targets = settings['targets']
    if settings['enabled'] and not any(t['enabled'] for t in targets.values()):
        raise ValueError('Enable at least one notification target')
    for name, fields in (('generic', ('url',)), ('discord', ('url',)), ('telegram', ('bot_token', 'chat_id'))):
        if targets[name]['enabled'] and any(not targets[name][field] for field in fields):
            raise ValueError('Missing required fields for ' + name)
    # Only enabled targets can ever be sent; a disabled target may keep a
    # legacy/private URL saved earlier without breaking load, status or save.
    for name in ('generic', 'discord'):
        value = targets[name]['url']
        if targets[name]['enabled'] and value:
            _validate_target_url(value)
    proxy_value = settings['proxy']
    if proxy_value:
        try:
            parsed = urlsplit(proxy_value)
        except ValueError:
            raise ValueError('Invalid URL') from None
        if parsed.scheme not in ('http', 'https', 'socks5', 'socks5h') or not parsed.hostname:
            raise ValueError('Invalid URL')
    if settings['language'] not in LANGUAGES:
        raise ValueError('Invalid language')
    if targets['telegram']['parse_mode'] not in ('HTML', 'MarkdownV2', ''):
        raise ValueError('Invalid Telegram parse mode')


LANGUAGES = ('en', 'ru', 'de', 'es', 'pt-br', 'fr', 'pl')
COLORS = {'critical': 0xE5484D, 'warning': 0xF5A524, 'success': 0x30A46C,
          'info': 0x3E63DD, 'muted': 0x6B7280, 'gold': 0xF2B632}
TELEGRAM_BUDGET = 3900


def _translations(*values):
    return dict(zip(LANGUAGES, values))


TITLES = {
    'server.start': _translations('🟢 Server started', '🟢 Сервер запущен', '🟢 Server gestartet', '🟢 Servidor iniciado', '🟢 Servidor iniciado', '🟢 Serveur démarré', '🟢 Serwer uruchomiony'),
    'server.stop': _translations('🔴 Server stopped', '🔴 Сервер остановлен', '🔴 Server gestoppt', '🔴 Servidor detenido', '🔴 Servidor parado', '🔴 Serveur arrêté', '🔴 Serwer zatrzymany'),
    'server.restart': _translations('🔄 Server restarted', '🔄 Сервер перезапущен', '🔄 Server neugestartet', '🔄 Servidor reiniciado', '🔄 Servidor reiniciado', '🔄 Serveur redémarré', '🔄 Serwer uruchomiony ponownie'),
    'server.crash': _translations('💥 Server crashed', '💥 Сервер упал', '💥 Serverabsturz', '💥 Fallo del servidor', '💥 Falha do servidor', '💥 Panne du serveur', '💥 Awaria serwera'),
    'player.join': _translations('👋 Player joined', '👋 Игрок зашёл', '👋 Spieler beigetreten', '👋 Jugador conectado', '👋 Jogador entrou', '👋 Joueur connecté', '👋 Gracz dołączył'),
    'player.leave': _translations('👋 Player left', '👋 Игрок вышел', '👋 Spieler gegangen', '👋 Jugador desconectado', '👋 Jogador saiu', '👋 Joueur déconnecté', '👋 Gracz wyszedł'),
    'player.kick': _translations('🚪 Player kicked', '🚪 Игрок исключён', '🚪 Spieler entfernt', '🚪 Jugador expulsado', '🚪 Jogador expulso', '🚪 Joueur expulsé', '🚪 Gracz wyrzucony'),
    'player.ban': _translations('⛔ Player banned', '⛔ Игрок заблокирован', '⛔ Spieler gesperrt', '⛔ Jugador bloqueado', '⛔ Jogador banido', '⛔ Joueur banni', '⛔ Gracz zbanowany'),
    'player.mute': _translations('🔇 Player muted', '🔇 Игроку запрещён чат', '🔇 Spieler stummgeschaltet', '🔇 Jugador silenciado', '🔇 Jogador silenciado', '🔇 Joueur réduit au silence', '🔇 Gracz wyciszony'),
    'player.unban': _translations('✅ Player unbanned', '✅ Игрок разблокирован', '✅ Spieler entsperrt', '✅ Jugador desbloqueado', '✅ Jogador desbanido', '✅ Joueur débanni', '✅ Gracz odbanowany'),
    'player.unmute': _translations('🔊 Player unmuted', '🔊 Игроку разрешён чат', '🔊 Spieler freigeschaltet', '🔊 Jugador reactivado', '🔊 Jogador reativado', '🔊 Joueur rétabli', '🔊 Gracz odciszony'),
    'player.digest': _translations('👥 Player activity', '👥 Активность игроков', '👥 Spieleraktivität', '👥 Actividad de jugadores', '👥 Atividade de jogadores', '👥 Activité des joueurs', '👥 Aktywność graczy'),
    'race.start': _translations('🏁 Race started', '🏁 Заезд начался', '🏁 Rennen gestartet', '🏁 Carrera iniciada', '🏁 Corrida iniciada', '🏁 Course commencée', '🏁 Wyścig rozpoczęty'),
    'race.finish': _translations('🏁 Race finished', '🏁 Заезд завершён', '🏁 Rennen beendet', '🏁 Carrera terminada', '🏁 Corrida concluída', '🏁 Course terminée', '🏁 Wyścig zakończony'),
    'backup': _translations('💾 Backup', '💾 Резервная копия', '💾 Sicherung', '💾 Copia de seguridad', '💾 Cópia de segurança', '💾 Sauvegarde', '💾 Kopia zapasowa'),
    'incident': _translations('⚠️ Incident', '⚠️ Инцидент', '⚠️ Vorfall', '⚠️ Incidente', '⚠️ Incidente', '⚠️ Incident', '⚠️ Incydent'),
    'test': _translations('🔔 Notification test', '🔔 Проверка уведомлений', '🔔 Benachrichtigungstest', '🔔 Prueba de notificación', '🔔 Teste de notificação', '🔔 Test de notification', '🔔 Test powiadomień')}
SEVERITIES = dict(zip(TITLES, ('success', 'muted', 'info', 'critical', 'info', 'muted', 'warning',
                               'critical', 'warning', 'success', 'success', 'info', 'info', 'gold',
                               'success', 'warning', 'info')))
BACKUP_OK = _translations('💾 Backup created', '💾 Резервная копия создана', '💾 Sicherung erstellt',
                          '💾 Copia de seguridad creada', '💾 Cópia de segurança criada',
                          '💾 Sauvegarde créée', '💾 Kopia zapasowa utworzona')
BACKUP_FAIL = _translations('❌ Backup failed', '❌ Резервная копия не создана', '❌ Sicherung fehlgeschlagen',
                            '❌ No se creó la copia de seguridad', '❌ Cópia de segurança não criada',
                            '❌ Sauvegarde non créée', '❌ Nie utworzono kopii zapasowej')
BACKUP_TYPES = {
    'auto': _translations('Automatic', 'Автоматическая', 'Automatisch', 'Automática', 'Automática', 'Automatique', 'Automatyczna'),
    'manual': _translations('Manual', 'Вручную', 'Manuell', 'Manual', 'Manual', 'Manuelle', 'Ręczna')}
LABELS = {
    'Version': _translations('Version', 'Версия', 'Version', 'Versión', 'Versão', 'Version', 'Wersja'),
    'Players': _translations('Players', 'Игроки', 'Spieler', 'Jugadores', 'Jogadores', 'Joueurs', 'Gracze'),
    'Format': _translations('Format', 'Формат', 'Format', 'Formato', 'Formato', 'Format', 'Format'),
    'Track': _translations('Track', 'Трасса', 'Strecke', 'Pista', 'Pista', 'Circuit', 'Trasa'),
    'Car': _translations('Car', 'Машина', 'Auto', 'Coche', 'Carro', 'Voiture', 'Samochód'),
    'Participants': _translations('Participants', 'Участники', 'Teilnehmer', 'Participantes', 'Participantes', 'Participants', 'Uczestnicy'),
    'Reason': _translations('Reason', 'Причина', 'Grund', 'Motivo', 'Motivo', 'Raison', 'Powód'),
    'Size': _translations('Size', 'Размер', 'Größe', 'Tamaño', 'Tamanho', 'Taille', 'Rozmiar'),
    'Player': _translations('Player', 'Игрок', 'Spieler', 'Jugador', 'Jogador', 'Joueur', 'Gracz'),
    'Kind': _translations('Kind', 'Тип', 'Art', 'Tipo', 'Tipo', 'Type', 'Rodzaj'),
    'Action': _translations('Action', 'Действие', 'Aktion', 'Acción', 'Ação', 'Action', 'Działanie'),
    'Name': _translations('Name', 'Имя', 'Name', 'Nombre', 'Nome', 'Nom', 'Nazwa'),
    'File': _translations('File', 'Файл', 'Datei', 'Archivo', 'Arquivo', 'Fichier', 'Plik'),
    'Error': _translations('Error', 'Ошибка', 'Fehler', 'Error', 'Erro', 'Erreur', 'Błąd'),
    'Until': _translations('Until', 'До', 'Bis', 'Hasta', 'Até', 'Jusqu’à', 'Do'),
    'Duration': _translations('Duration', 'Длительность', 'Dauer', 'Duración', 'Duração', 'Durée', 'Czas'),
    'By': _translations('By', 'Модератор', 'Moderator', 'Moderador', 'Moderador', 'Modérateur', 'Moderator'),
    'Online': _translations('Online', 'Онлайн', 'Online', 'En línea', 'Online', 'En ligne', 'Online'),
    'Type': _translations('Type', 'Тип', 'Typ', 'Tipo', 'Tipo', 'Type', 'Typ'),
    'Other player': _translations('Other player', 'Другой игрок', 'Anderer Spieler', 'Otro jugador', 'Outro jogador', 'Autre joueur', 'Inny gracz'),
    'Suppressed': _translations('Suppressed crashes', 'Подавлено сбоев', 'Unterdrückte Abstürze', 'Fallos suprimidos', 'Falhas suprimidas', 'Pannes supprimées', 'Pominięte awarie'),
    'Delayed': _translations('Delayed', 'С задержкой', 'Verzögert', 'Con retraso', 'Atrasado', 'Différé', 'Opóźniony')}
FORMAT_LABELS = {
    'sprint': _translations('Sprint', 'Спринт', 'Sprint', 'Esprint', 'Corrida curta', 'Sprint', 'Sprint'),
    'rally': _translations('Rally', 'Ралли', 'Rallye', 'Rali', 'Rali', 'Rallye', 'Rajd'),
    'drag': _translations('Drag', 'Драг', 'Beschleunigungsrennen', 'Carrera de aceleración', 'Corrida de arrancada', 'Course d’accélération', 'Wyścig równoległy'),
    'derby': _translations('Derby', 'Дерби', 'Crashrennen', 'Derbi de demolición', 'Derby de demolição', 'Derby de démolition', 'Derby zniszczenia'),
    'ring': _translations('Ring', 'Кольцо', 'Ring', 'Circuito', 'Circuito', 'Boucle', 'Pętla'),
    'heat_final': _translations('Heat final', 'Хит+финал', 'Vorlauf und Finale', 'Serie y final', 'Bateria e final', 'Manche et finale', 'Bieg i finał')}
REASON_LABELS = {
    'all finished': _translations('All finished', 'Все финишировали', 'Alle im Ziel', 'Todos terminaron', 'Todos concluíram', 'Tous ont terminé', 'Wszyscy ukończyli'),
    'finished': _translations('Finished', 'Финиш', 'Beendet', 'Terminado', 'Concluído', 'Terminé', 'Ukończono'),
    'timeout': _translations('Timeout', 'Таймаут', 'Zeitüberschreitung', 'Tiempo agotado', 'Tempo esgotado', 'Temps écoulé', 'Czas minął'),
    'stopped': _translations('Stopped', 'Остановлен', 'Gestoppt', 'Detenido', 'Interrompido', 'Arrêté', 'Zatrzymano')}
RESTART_REASONS = {
    'restart': _translations('restart', 'перезапуск', 'Neustart', 'reinicio', 'reinício', 'redémarrage', 'ponowny start'),
    'map': _translations('map change', 'смена карты', 'Kartenwechsel', 'cambio de mapa', 'troca de mapa', 'changement de carte', 'zmiana mapy'),
    'config': _translations('new configuration', 'новая конфигурация', 'neue Konfiguration', 'nueva configuración', 'nova configuração', 'nouvelle configuration', 'nowa konfiguracja'),
    'mods': _translations('mod update', 'обновление модов', 'Mod-Update', 'actualización de mods', 'atualização de mods', 'mise à jour des mods', 'aktualizacja modów'),
    'plugins': _translations('plugin update', 'обновление плагинов', 'Plugin-Update', 'actualización de plugins', 'atualização de plugins', 'mise à jour des plugins', 'aktualizacja wtyczek'),
    'scheduled': _translations('scheduled restart', 'плановый перезапуск', 'geplanter Neustart', 'reinicio programado', 'reinício agendado', 'redémarrage planifié', 'zaplanowany restart')}
STAGE_LABELS = {
    'heat': _translations('qualifier', 'отбор', 'Qualifikation', 'clasificación', 'eliminatória', 'qualification', 'eliminacje'),
    'final': _translations('final', 'финал', 'Finale', 'final', 'final', 'finale', 'finał'),
    'single': _translations('race', 'заезд', 'Lauf', 'carrera', 'corrida', 'course', 'bieg')}
MANUAL_FINISH = _translations('finish set manually', 'финиш задан вручную', 'Ziel manuell gesetzt', 'meta fijada manualmente', 'meta definida manualmente', 'arrivée définie manuellement', 'meta ustawiona ręcznie')
RANDOM_ROAD = _translations('random road (~%s m)', 'случайная дорога (~%s м)', 'Zufallsstraße (~%s m)',
                            'carretera aleatoria (~%s m)', 'estrada aleatória (~%s m)',
                            'route aléatoire (~%s m)', 'losowa droga (~%s m)')
PLACE_TRACK = _translations('place: %s (~%s m)', 'место: %s (~%s м)', 'Ort: %s (~%s m)',
                            'lugar: %s (~%s m)', 'local: %s (~%s m)', 'lieu : %s (~%s m)', 'miejsce: %s (~%s m)')
PERMANENT = _translations('Permanent', 'Навсегда', 'Dauerhaft', 'Permanente', 'Permanente', 'Permanent', 'Na stałe')
PENALTY = _translations('+%s s', '+%s с', '+%s s', '+%s s', '+%s s', '+%s s', '+%s s')
SCORE = _translations('%s pts', '%s очк.', '%s pts', '%s pts', '%s pts', '%s pts', '%s pts')
UNTIL_WORD = _translations('until', 'до', 'bis', 'hasta', 'até', 'jusqu’au', 'do')
DELAYED_YES = _translations('yes', 'да', 'ja', 'sí', 'sim', 'oui', 'tak')
DURATION_UNITS = {
    'd': _translations('d', 'д', 'T', 'd', 'd', 'j', 'd'),
    'h': _translations('h', 'ч', 'Std.', 'h', 'h', 'h', 'godz.'),
    'min': _translations('min', 'мин', 'Min.', 'min', 'min', 'min', 'min'),
    's': _translations('s', 'с', 's', 's', 's', 's', 's')}
SIZE_UNITS = {
    'B': _translations('B', 'Б', 'B', 'B', 'B', 'o', 'B'),
    'KB': _translations('KB', 'КБ', 'KB', 'KB', 'KB', 'Ko', 'KB'),
    'MB': _translations('MB', 'МБ', 'MB', 'MB', 'MB', 'Mo', 'MB'),
    'GB': _translations('GB', 'ГБ', 'GB', 'GB', 'GB', 'Go', 'GB')}
MORE = _translations('… and %s more', '… и ещё %s', '… und %s weitere', '… y %s más',
                     '… e mais %s', '… et %s de plus', '… i jeszcze %s')
DIGEST_JOINED = _translations('Joined (%s): %s', 'Вошли (%s): %s', 'Beigetreten (%s): %s',
                              'Entraron (%s): %s', 'Entraram (%s): %s', 'Arrivés (%s) : %s', 'Weszli (%s): %s')
DIGEST_LEFT = _translations('Left (%s): %s', 'Вышли (%s): %s', 'Verlassen (%s): %s',
                            'Salieron (%s): %s', 'Saíram (%s): %s', 'Partis (%s) : %s', 'Wyszli (%s): %s')
DIGEST_ONLINE = _translations('Online now: %s', 'Сейчас онлайн: %s', 'Jetzt online: %s',
                              'Ahora en línea: %s', 'Online agora: %s', 'En ligne : %s', 'Teraz online: %s')
TEST_BODY = _translations('Notifications work: panel events will arrive here.',
                          'Уведомления работают: события из панели будут приходить сюда.',
                          'Benachrichtigungen funktionieren: Ereignisse aus dem Panel kommen hier an.',
                          'Las notificaciones funcionan: los eventos del panel llegarán aquí.',
                          'As notificações funcionam: os eventos do painel chegarão aqui.',
                          'Les notifications fonctionnent : les événements du panneau arriveront ici.',
                          'Powiadomienia działają: zdarzenia z panelu będą przychodzić tutaj.')
INCIDENT_KINDS = {
    'contact': _translations('💥 Contact', '💥 Контакт', '💥 Kontakt', '💥 Contacto', '💥 Contato', '💥 Contact', '💥 Kontakt'),
    'reset': _translations('🔧 Reset/repair', '🔧 Сброс/ремонт', '🔧 Reset/Reparatur', '🔧 Reinicio/reparación', '🔧 Reinício/reparo', '🔧 Réinitialisation/réparation', '🔧 Reset/naprawa'),
    'dq': _translations('⛔ Disqualification', '⛔ Дисквалификация', '⛔ Disqualifikation', '⛔ Descalificación', '⛔ Desclassificação', '⛔ Disqualification', '⛔ Dyskwalifikacja'),
    'cut': _translations('✂️ Track cut', '✂️ Срез трассы', '✂️ Streckenabkürzung', '✂️ Atajo de pista', '✂️ Corte de trajeto', '✂️ Coupe de circuit', '✂️ Skrót trasy'),
    'drag': _translations('🪝 Car pull (Ctrl)', '🪝 Перетягивание (Ctrl)', '🪝 Fahrzeugziehen (Strg)', '🪝 Arrastre del coche (Ctrl)', '🪝 Puxar o carro (Ctrl)', '🪝 Tirage du véhicule (Ctrl)', '🪝 Ciągnięcie auta (Ctrl)'),
    'incident': _translations('⚠️ Incident', '⚠️ Инцидент', '⚠️ Vorfall', '⚠️ Incidente', '⚠️ Incidente', '⚠️ Incident', '⚠️ Incydent')}
DETAIL_FIXED = {
    'vehicle reset/repair': _translations('vehicle reset/repair', 'сброс/ремонт машины', 'Fahrzeug-Reset/Reparatur', 'reinicio/reparación del coche', 'reinício/reparo do carro', 'réinitialisation/réparation du véhicule', 'reset/naprawa auta'),
    'finish timeout': _translations('finish timeout', 'время на финиш истекло', 'Zeitlimit fürs Ziel abgelaufen', 'tiempo de meta agotado', 'tempo para a chegada esgotado', 'délai d’arrivée écoulé', 'koniec czasu na metę'),
    'cut disqualification': _translations('disqualified for cutting the track', 'дисквалификация за срез трассы', 'Disqualifikation wegen Streckenabkürzung', 'descalificado por atajo de pista', 'desclassificado por corte de trajeto', 'disqualifié pour coupe de circuit', 'dyskwalifikacja za skrót trasy'),
    'cut limit exceeded': _translations('track cut limit exceeded', 'превышен лимит срезов', 'Limit für Streckenabkürzungen überschritten', 'límite de atajos superado', 'limite de cortes excedido', 'limite de coupes dépassée', 'przekroczono limit skrótów'),
    'nodegrabber drag disqualification': _translations('disqualified for pulling the car (Ctrl)', 'дисквалификация за перетягивание машины (Ctrl)', 'Disqualifikation wegen Fahrzeugziehen (Strg)', 'descalificado por arrastrar el coche (Ctrl)', 'desclassificado por puxar o carro (Ctrl)', 'disqualifié pour tirage du véhicule (Ctrl)', 'dyskwalifikacja za ciągnięcie auta (Ctrl)'),
    'nodegrabber drag limit exceeded': _translations('car pull (Ctrl) limit exceeded', 'превышен лимит перетягиваний (Ctrl)', 'Limit für Fahrzeugziehen (Strg) überschritten', 'límite de arrastre del coche (Ctrl) superado', 'limite de puxar o carro (Ctrl) excedido', 'limite de tirage du véhicule (Ctrl) dépassée', 'przekroczono limit ciągnięcia auta (Ctrl)'),
    'nodegrabber drag': _translations('car pull (Ctrl)', 'перетягивание машины (Ctrl)', 'Fahrzeugziehen (Strg)', 'arrastre del coche (Ctrl)', 'puxar o carro (Ctrl)', 'tirage du véhicule (Ctrl)', 'ciągnięcie auta (Ctrl)'),
    'reset limit exceeded': _translations('reset limit exceeded', 'превышен лимит ресетов', 'Reset-Limit überschritten', 'límite de reinicios superado', 'limite de reinícios excedido', 'limite de réinitialisations dépassée', 'przekroczono limit resetów'),
    'repair before first checkpoint': _translations('repair before first checkpoint', 'ремонт до первого чекпоинта', 'Reparatur vor dem ersten Checkpoint', 'reparación antes del primer punto de control', 'reparo antes do primeiro checkpoint', 'réparation avant le premier point de contrôle', 'naprawa przed pierwszym punktem kontrolnym'),
    'player DNF': _translations('player DNF', 'игрок выбыл (DNF)', 'Spieler DNF', 'jugador DNF', 'jogador DNF', 'joueur DNF', 'gracz DNF'),
    'administrator disqualification': _translations('disqualified by an administrator', 'дисквалификация администратором', 'vom Administrator disqualifiziert', 'descalificado por un administrador', 'desclassificado por um administrador', 'disqualifié par un administrateur', 'dyskwalifikacja przez administratora'),
    'client telemetry timeout': _translations('client telemetry timeout', 'нет телеметрии клиента', 'Client-Telemetrie-Zeitüberschreitung', 'tiempo de telemetría del cliente agotado', 'tempo de telemetria do cliente esgotado', 'délai de télémétrie du client écoulé', 'przekroczono czas telemetrii klienta'),
    'collision disqualification': _translations('disqualified for collision', 'дисквалификация за столкновение', 'Disqualifikation wegen Kollision', 'descalificado por colisión', 'desclassificado por colisão', 'disqualifié pour collision', 'dyskwalifikacja za kolizję'),
    'vehicle reset disqualification': _translations('disqualified for repair/reset', 'дисквалификация за ремонт/ресет', 'Disqualifikation wegen Reparatur/Reset', 'descalificado por reparación/reinicio', 'desclassificado por reparo/reinício', 'disqualifié pour réparation/réinitialisation', 'dyskwalifikacja za naprawę/reset'),
    'vehicle edit disqualification': _translations('disqualified for vehicle edit', 'дисквалификация за изменение машины', 'Disqualifikation wegen Fahrzeugänderung', 'descalificado por modificar el coche', 'desclassificado por editar o carro', 'disqualifié pour modification du véhicule', 'dyskwalifikacja za edycję auta'),
    'offroute shortcut': _translations('off-route shortcut', 'срез вне трассы', 'Abkürzung abseits der Strecke', 'atajo fuera de ruta', 'atalho fora do trajeto', 'raccourci hors parcours', 'skrót poza trasą')}
DETAIL_TEMPLATES = {
    'checkpoint': _translations('checkpoint %s/%s', 'чекпоинт %s/%s', 'Checkpoint %s/%s', 'punto de control %s/%s', 'checkpoint %s/%s', 'point de contrôle %s/%s', 'punkt kontrolny %s/%s'),
    'collision_penalty': _translations('collision, +%s sec penalty', 'столкновение, штраф +%s с', 'Kollision, +%s s Strafe', 'colisión, penalización +%s s', 'colisão, penalidade +%s s', 'collision, pénalité +%s s', 'kolizja, kara +%s s'),
    'derby_contact': _translations('derby contact at %s km/h', 'удар в дерби на %s км/ч', 'Derby-Kontakt mit %s km/h', 'contacto de derby a %s km/h', 'contato de derby a %s km/h', 'contact de derby à %s km/h', 'kontakt w derby przy %s km/h'),
    'route_jump': _translations('route jump -%s m', 'скачок по маршруту -%s м', 'Routensprung -%s m', 'salto de ruta -%s m', 'salto de rota -%s m', 'saut de parcours -%s m', 'skok na trasie -%s m'),
    'nodegrabber_drag_m': _translations('car pull (Ctrl) %s m', 'перетягивание машины (Ctrl) на %s м', 'Fahrzeugziehen (Strg) %s m', 'arrastre del coche (Ctrl) %s m', 'puxar o carro (Ctrl) %s m', 'tirage du véhicule (Ctrl) %s m', 'ciągnięcie auta (Ctrl) %s m'),
    'sector_too_fast': _translations('sector too fast: %s m in %s s', 'слишком быстрый участок: %s м за %s с', 'Abschnitt zu schnell: %s m in %s s', 'tramo demasiado rápido: %s m en %s s', 'trecho rápido demais: %s m em %s s', 'section trop rapide : %s m en %s s', 'odcinek zbyt szybki: %s m w %s s'),
    'dnf': _translations('DNF: %s', 'DNF: %s', 'DNF: %s', 'DNF: %s', 'DNF: %s', 'DNF: %s', 'DNF: %s')}
DNF_REASONS = {
    'engine': _translations('engine failure', 'отказ двигателя', 'Motorschaden', 'fallo de motor', 'falha do motor', 'panne moteur', 'awaria silnika'),
    'driveshaft': _translations('driveshaft failure', 'отрыв кардана', 'Kardanwellenschaden', 'fallo del eje de transmisión', 'falha do cardã', 'panne d’arbre de transmission', 'awaria wału napędowego'),
    'powertrain': _translations('powertrain failure', 'поломка трансмиссии', 'Antriebsstrangschaden', 'fallo del tren motriz', 'falha do trem de força', 'panne de chaîne cinématique', 'awaria układu napędowego'),
    'unknown': _translations('breakdown', 'поломка', 'Panne', 'avería', 'quebra', 'panne', 'awaria')}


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


def _format_number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if math.isfinite(number) and number == int(number):
        return str(int(number))
    return '%g' % number if math.isfinite(number) else str(value)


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


def _more(count, language):
    return _pick(MORE, language) % count


def _count_text(online, maximum=None):
    if online is None or online == '' or online == '?':
        return ''
    online_text = _format_number(online)
    if maximum is None or maximum == '' or maximum == '?':
        return online_text
    return online_text + '/' + _format_number(maximum)


def _stage_key(raw):
    value = str(raw or '').strip().lower()
    if not value:
        return None
    for key, translations in STAGE_LABELS.items():
        if value == key or value in (translations['ru'].lower(), translations['en'].lower()):
            return key
    return None


def _track_base(base, language):
    value = str(base or '').strip()
    if not value:
        return ''
    if value.lower() in ('вручную', 'manual', 'manual finish'):
        return _pick(MANUAL_FINISH, language)
    match = re.fullmatch(r'(?:случайная дорога|random road)\s*\(~?\s*([0-9]+)\s*(?:м|m)?\)', value, re.IGNORECASE)
    if match:
        return _pick(RANDOM_ROAD, language) % match.group(1)
    match = re.fullmatch(r'(?:место|place)\s*:\s*(.+?)\s*\(~?\s*([0-9]+)\s*(?:м|m)?\)', value, re.IGNORECASE)
    if match:
        return _pick(PLACE_TRACK, language) % (match.group(1).strip(), match.group(2))
    stage = _stage_key(value)
    if stage:
        return _pick(STAGE_LABELS[stage], language)
    return value


def _track_text(raw, language, stage=None):
    """Turn track markers and heat_final stage suffixes into readable text."""
    value = str(raw or '').strip()
    text = ''
    if value:
        base, sep, rest = value.partition(' · ')
        text = _track_base(base, language)
        if sep:
            stage_key = _stage_key(rest)
            tail = _pick(STAGE_LABELS[stage_key], language) if stage_key else rest.strip()
            if tail:
                text = (text + ' · ' + tail) if text else tail
    stage_key = str(stage or '').strip().lower()
    if stage_key in STAGE_LABELS:
        stage_text = _pick(STAGE_LABELS[stage_key], language)
        if not text:
            text = stage_text
        elif not text.lower().endswith(stage_text.lower()):
            text = text + ' · ' + stage_text
    return text


def _format_size(value, language):
    if value is None or value == '':
        return ''
    try:
        size = max(0.0, float(value))
    except (TypeError, ValueError):
        return str(value)
    if size < 1024:
        return '%d %s' % (int(size), _pick(SIZE_UNITS['B'], language))
    for key, divisor in (('GB', 1024 ** 3), ('MB', 1024 ** 2), ('KB', 1024)):
        if size >= divisor:
            amount = ('%.1f' % (size / divisor)).rstrip('0').rstrip('.')
            return '%s %s' % (amount, _pick(SIZE_UNITS[key], language))
    return '%d %s' % (int(size), _pick(SIZE_UNITS['B'], language))


def _duration_text(minutes, language):
    try:
        total = int(round(float(minutes)))
    except (TypeError, ValueError):
        return ''
    if total <= 0:
        return ''
    days, rest = divmod(total, 1440)
    hours, mins = divmod(rest, 60)
    parts = []
    if days:
        parts.append('%d %s' % (days, _pick(DURATION_UNITS['d'], language)))
    if hours:
        parts.append('%d %s' % (hours, _pick(DURATION_UNITS['h'], language)))
    if mins:
        parts.append('%d %s' % (mins, _pick(DURATION_UNITS['min'], language)))
    return ' '.join(parts)


def _short_duration(seconds, language):
    try:
        total = float(seconds)
    except (TypeError, ValueError):
        return ''
    if not math.isfinite(total) or total <= 0:
        return ''
    if total < 60:
        amount, key = total, 's'
    elif total < 3600:
        amount, key = total / 60.0, 'min'
    else:
        amount, key = total / 3600.0, 'h'
    number = ('%.1f' % amount).rstrip('0').rstrip('.')
    return number + ' ' + _pick(DURATION_UNITS[key], language)


def _until_text(value):
    if value is None or value == '' or value is True or value is False:
        return ''
    try:
        stamp = float(value)
        if not math.isfinite(stamp) or stamp <= 0:
            return ''
        return datetime.fromtimestamp(stamp, timezone.utc).strftime('%d.%m %H:%M UTC')
    except (TypeError, ValueError, OSError, OverflowError):
        return ''


def _moderation_duration(data, language):
    until_raw = data.get('until')
    minutes = data.get('minutes')
    until = None
    if until_raw is not None and until_raw != '' and not isinstance(until_raw, bool):
        try:
            until = float(until_raw)
        except (TypeError, ValueError):
            until = None
    if until == 0 or (minutes == 0 and not until):
        return _pick(PERMANENT, language)
    if not minutes and until and data.get('created_at') is not None:
        try:
            minutes = max(1, int(round((until - float(data['created_at'])) / 60.0)))
        except (TypeError, ValueError):
            pass
    duration = _duration_text(minutes, language) if minutes else ''
    until_text = _until_text(until)
    if until_text:
        return ' · '.join(x for x in (duration, _pick(UNTIL_WORD, language) + ' ' + until_text) if x)
    return duration


def _incident_detail(raw, language):
    text = str(raw or '').strip()
    if not text:
        return ''
    lower = text.lower()
    if lower in DETAIL_FIXED:
        return _pick(DETAIL_FIXED[lower], language)
    match = re.fullmatch(r'checkpoint\s+(\d+)\s*/\s*(\d+)', lower)
    if match:
        return _pick(DETAIL_TEMPLATES['checkpoint'], language) % (match.group(1), match.group(2))
    match = re.fullmatch(r'collision penalty\s*\+?\s*([0-9.]+)\s*sec', lower)
    if match:
        return _pick(DETAIL_TEMPLATES['collision_penalty'], language) % _format_number(match.group(1))
    match = re.fullmatch(r'derby contact at\s+([0-9.]+)\s*km/h', lower)
    if match:
        return _pick(DETAIL_TEMPLATES['derby_contact'], language) % _format_number(match.group(1))
    match = re.fullmatch(r'route jump\s*-?\s*([0-9.]+)\s*m', lower)
    if match:
        return _pick(DETAIL_TEMPLATES['route_jump'], language) % _format_number(match.group(1))
    match = re.fullmatch(r'nodegrabber drag\s+([0-9.]+)\s*m', lower)
    if match:
        return _pick(DETAIL_TEMPLATES['nodegrabber_drag_m'], language) % _format_number(match.group(1))
    match = re.fullmatch(r'sector too fast\s+([0-9.]+)\s*m\s+in\s+([0-9.]+)\s*s', lower)
    if match:
        return _pick(DETAIL_TEMPLATES['sector_too_fast'], language) % (
            _format_number(match.group(1)), _format_number(match.group(2)))
    match = re.fullmatch(r'offroute shortcut(?:\s+.*)?', lower)
    if match:
        return _pick(DETAIL_FIXED['offroute shortcut'], language)
    match = re.fullmatch(r'DNF:\s*(.*)', text, re.IGNORECASE)
    if match:
        code = match.group(1).strip()
        reason = _label(DNF_REASONS, code, language) if code.lower() in DNF_REASONS else code
        return _pick(DETAIL_TEMPLATES['dnf'], language) % reason
    return text


def _names_list(values, language, limit=20):
    names = []
    for value in values or []:
        name = str(value.get('name', '')) if isinstance(value, dict) else str(value)
        name = name.strip()
        if name:
            names.append(name)
    if not names:
        return ''
    shown = names[:limit]
    text = ', '.join(shown)
    if len(names) > limit:
        text += ' ' + _more(len(names) - limit, language)
    return text


def format_event(event, data, language='en', server=None, text=None):
    data = data if isinstance(data, dict) else {}
    title = _pick(TITLES[event], language) if event in TITLES else str(event)
    color = COLORS['critical' if event == 'backup' and data.get('ok') is False else SEVERITIES.get(event, 'info')]
    fields = []

    def add(label, value, inline=True, code=False):
        if value is None or value == '' or value is False:
            return
        if isinstance(value, list):
            value = _names_list(value, language)
        if value == '':
            return
        field = {'name': _pick(LABELS[label], language) if label in LABELS else label,
                 'value': str(value), 'inline': bool(inline)}
        if code:
            field['code'] = True
        fields.append(field)

    body = '' if text is None else str(text)
    if event == 'server.start':
        add('Version', data.get('version') or (server or {}).get('version'), code=True)
        add('Players', _count_text(data.get('players', data.get('online')), data.get('max')))
    elif event in ('server.stop', 'server.restart'):
        add('Players', _count_text(data.get('players', data.get('online')), data.get('max')))
        reason = data.get('reason')
        if reason:
            reason_text = _label(RESTART_REASONS, reason, language)
            add('Reason', reason_text)
        if data.get('delayed'):
            add('Delayed', _pick(DELAYED_YES, language))
    elif event == 'server.crash':
        suppressed = data.get('suppressed')
        if suppressed is None and data.get('recent_count') is not None:
            try:
                suppressed = max(0, int(data['recent_count']) - 1)
            except (TypeError, ValueError):
                suppressed = None
        if suppressed:
            add('Suppressed', _format_number(suppressed))
        add('Action', data.get('action'))
    elif event in ('player.join', 'player.leave'):
        name = str(data.get('name') or '').strip()
        if name:
            title = title + ' — ' + name
        online = _count_text(data.get('online'), data.get('max'))
        if online:
            add('Online', online)
    elif event in ('player.kick', 'player.ban', 'player.mute', 'player.unban', 'player.unmute'):
        name = str(data.get('name') or data.get('player') or data.get('beammp') or '').strip()
        if name:
            title = title + ' — ' + name
        add('Reason', data.get('reason'))
        if event in ('player.ban', 'player.mute') and ('until' in data or 'minutes' in data):
            until_raw = data.get('until')
            minutes = data.get('minutes')
            permanent = until_raw in (0, '0') or (minutes in (0, '0') and not until_raw)
            if permanent:
                add('Duration', _pick(PERMANENT, language))
            else:
                duration = _moderation_duration(data, language)
                if duration:
                    has_duration = bool(minutes) or data.get('created_at') is not None
                    if has_duration:
                        add('Duration', duration)
                    else:
                        add('Until', _until_text(until_raw) or duration)
        add('By', data.get('by'))
    elif event == 'player.digest':
        window = data.get('window_seconds')
        if window not in (None, '', 0):
            short = _short_duration(window, language)
            if short:
                title = title + ' · ' + short
        lines = []
        joins = data.get('joins') or []
        leaves = data.get('leaves') or []
        if joins:
            lines.append(_pick(DIGEST_JOINED, language) % (len(joins), _names_list(joins, language)))
        if leaves:
            lines.append(_pick(DIGEST_LEFT, language) % (len(leaves), _names_list(leaves, language)))
        online = _count_text(data.get('online'), data.get('max'))
        if online:
            lines.append(_pick(DIGEST_ONLINE, language) % online)
        body = '\n'.join(lines)
    elif event in ('race.start', 'race.finish'):
        fmt = _label(FORMAT_LABELS, data.get('format'), language) if data.get('format') else ''
        if fmt:
            title = title + ' — ' + fmt
        track = _track_text(data.get('track'), language, data.get('stage'))
        add('Track', track)
        add('Car', data.get('car'))
        if event == 'race.finish':
            results = [r for r in data.get('results', []) if isinstance(r, dict)]
            results.sort(key=lambda r: (not isinstance(r.get('place'), (int, float)), r.get('place') or 999999))
            lines = []
            for result in results[:10]:
                place = result.get('place')
                marker = {1: '🥇', 2: '🥈', 3: '🥉'}.get(place, str(place) + '.' if place else '•')
                name = str(result.get('name', ''))
                disq = result.get('disq') or result.get('dsq')
                if disq:
                    details = [name, 'DSQ']
                elif result.get('dnf') or not place:
                    details = [name, 'DNF']
                else:
                    details = [name]
                    time_text = _format_seconds(result.get('time'))
                    if time_text:
                        details.append(time_text)
                    penalty = result.get('penalty_sec') or 0
                    if penalty:
                        details.append(_pick(PENALTY, language) % _format_number(penalty))
                    score = result.get('score') or 0
                    if score:
                        details.append(_pick(SCORE, language) % _format_number(score))
                lines.append(marker + ' ' + ' · '.join(x for x in details if x))
            if len(results) > 10:
                lines.append(_more(len(results) - 10, language))
            body = '\n'.join(lines)
            add('Reason', _label(REASON_LABELS, str(data.get('reason') or '').replace('_', ' '), language))
        add('Participants', _names_list(data.get('participants'), language), inline=False)
    elif event == 'backup':
        ok = data.get('ok') is not False
        title = _pick(BACKUP_OK if ok else BACKUP_FAIL, language)
        if data.get('auto') is True or data.get('kind') == 'auto':
            add('Type', _pick(BACKUP_TYPES['auto'], language))
        elif data.get('auto') is False or data.get('kind') == 'manual' or not ok:
            add('Type', _pick(BACKUP_TYPES['manual'], language))
        if ok:
            add('File', data.get('name'), inline=False, code=True)
            if data.get('size') is not None and data.get('size') != '':
                add('Size', _format_size(data.get('size'), language))
            if data.get('reason'):
                add('Reason', _label(RESTART_REASONS, data.get('reason'), language))
        else:
            add('Error', data.get('error'), inline=False, code=True)
            if data.get('name'):
                add('File', data.get('name'), inline=False, code=True)
    elif event == 'incident':
        kind = str(data.get('kind') or 'incident').lower()
        kind_table = INCIDENT_KINDS.get(kind, INCIDENT_KINDS['incident'])
        title = _pick(kind_table, language)
        color = COLORS['critical' if kind == 'dq' else 'warning']
        name = str(data.get('name') or data.get('player') or '').strip()
        if name:
            title = title + ' — ' + name
        body = _incident_detail(data.get('detail'), language)
        add('Other player', data.get('other_name'))
        race_format = data.get('race_format') or data.get('format')
        race_track = data.get('race_track') or data.get('track')
        if race_format:
            add('Format', _label(FORMAT_LABELS, race_format, language))
        if race_track:
            add('Track', _track_text(race_track, language))
    elif event == 'test':
        if text in (None, ''):
            body = _pick(TEST_BODY, language)
    return {'title': str(title), 'text': body, 'fields': fields, 'color': color}


def _utf16_len(value):
    return len(str(value).encode('utf-16-le')) // 2


def _escape_telegram(value, mode, code=False):
    value = str(value)
    if mode == 'HTML':
        return html.escape(value, quote=False)
    if mode == 'MarkdownV2':
        if code:
            return re.sub(r'([`\\])', r'\\\1', value)
        return re.sub(r'([_*\[\]()~`>#+\-=|{}.!\\])', r'\\\1', value)
    return value


def _tg_title(value, mode):
    if mode == 'HTML':
        return '<b>' + _escape_telegram(value, mode) + '</b>'
    if mode == 'MarkdownV2':
        return '*' + _escape_telegram(value, mode) + '*'
    return str(value)


def _tg_field_line(field, value, mode):
    label = _escape_telegram(field['name'], mode)
    if field.get('code') and mode in ('HTML', 'MarkdownV2'):
        escaped = _escape_telegram(value, mode, True)
        rendered = ('<code>' + escaped + '</code>') if mode == 'HTML' else ('`' + escaped + '`')
    else:
        rendered = _escape_telegram(value, mode)
    return label + ': ' + rendered


def _fit_tg_raw(raw, render, max_units):
    raw = str(raw)
    if max_units <= 0:
        return ''
    if _utf16_len(render(raw)) <= max_units:
        return render(raw)
    lo, hi = 0, len(raw)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _utf16_len(render(raw[:mid] + '…')) <= max_units:
            lo = mid
        else:
            hi = mid - 1
    cut = lo
    if cut < len(raw):
        space = raw.rfind(' ', 0, cut)
        if space > cut // 2 and raw[:space].strip():
            trimmed = raw[:space].rstrip()
            candidate = render(trimmed + '…')
            if _utf16_len(candidate) <= max_units:
                return candidate
    candidate = render(raw[:cut].rstrip() + '…')
    if _utf16_len(candidate) <= max_units:
        return candidate
    only = render('…')
    return only if _utf16_len(only) <= max_units else ''


def _telegram_text(rich, mode, language='en'):
    mode = mode or ''
    limit = TELEGRAM_BUDGET
    title_line = _tg_title(rich.get('title', ''), mode)
    if _utf16_len(title_line) > limit:
        title_line = _fit_tg_raw(rich.get('title', ''), lambda s: _tg_title(s, mode), limit)
    items = []
    body = str(rich.get('text') or '')
    if body:
        for line in body.split('\n'):
            items.append(('text', line))
    for field in rich.get('fields', []):
        items.append(('field', field))
    if not items:
        return title_line

    def render_item(kind, payload, override=None):
        if kind == 'text':
            return _escape_telegram(payload if override is None else override, mode)
        field = payload
        value = field['value'] if override is None else override
        return _tg_field_line(field, value, mode)

    full_lines = [title_line] + [render_item(kind, payload) for kind, payload in items]
    if _utf16_len('\n'.join(full_lines)) <= limit:
        return '\n'.join(full_lines)

    suffix_space = _utf16_len('\n' + _more(len(items), language))
    result = [title_line]
    used = _utf16_len(title_line)
    kept = 0
    for kind, payload in items:
        rendered = render_item(kind, payload)
        sep = 1
        if used + sep + _utf16_len(rendered) <= limit - suffix_space:
            result.append(rendered)
            used += sep + _utf16_len(rendered)
            kept += 1
            continue
        if kept == 0:
            available = limit - suffix_space - used - sep
            raw = payload if kind == 'text' else payload['value']
            fitted = _fit_tg_raw(raw, lambda s: render_item(kind, payload, s), available)
            if fitted:
                result.append(fitted)
                used += sep + _utf16_len(fitted)
                kept = 1
        break
    omitted = len(items) - kept
    if omitted > 0:
        more_line = _more(omitted, language)
        while len(result) > 1 and used + 1 + _utf16_len(more_line) > limit:
            removed = result.pop()
            used -= _utf16_len(removed) + 1
            omitted += 1
            more_line = _more(omitted, language)
        if used + 1 + _utf16_len(more_line) <= limit:
            result.append(more_line)
    return '\n'.join(result)


def _build_target(settings, mode, event, data, text=None, test=False, server=None):
    timestamp = datetime.now(timezone.utc).isoformat()
    language = settings.get('language', 'en')
    rich = format_event(event, data, language, server, text)
    headers = {'Content-Type': 'application/json'}
    options = settings['targets'][mode]
    plain_body = None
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
                embed['fields'].append({'name': name, 'value': value, 'inline': bool(field.get('inline', True))})
        payload = {'username': options['username'][:80], 'embeds': [embed], 'allowed_mentions': {'parse': []}}
        if options['avatar_url']:
            payload['avatar_url'] = options['avatar_url']
    else:
        url = 'https://api.telegram.org/bot%s/sendMessage' % options['bot_token']
        parse_mode = options.get('parse_mode') or ''
        payload = {'chat_id': options['chat_id'], 'text': _telegram_text(rich, parse_mode, language),
                   'disable_notification': options['disable_notification'],
                   'link_preview_options': {'is_disabled': options['disable_web_page_preview']}}
        if parse_mode:
            payload['parse_mode'] = parse_mode
            plain_payload = dict(payload)
            plain_payload.pop('parse_mode', None)
            plain_payload['text'] = _telegram_text(rich, '', language)
            plain_body = json.dumps(plain_payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    body = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    if mode == 'generic' and options['secret']:
        headers['X-Kunetska-Signature'] = 'sha256=' + hmac.new(options['secret'].encode(), body, hashlib.sha256).hexdigest()
        headers['X-Kunetska-Event'] = event
    return url, headers, body, plain_body


def build_requests(settings, event, data, text=None, test=False, server=None):
    requests = []
    for name in ('generic', 'discord', 'telegram'):
        if settings['targets'][name]['enabled']:
            url, headers, body, plain_body = _build_target(settings, name, event, data, text, test, server)
            request = {'target': name, 'url': url, 'body': body, 'headers': headers}
            if plain_body is not None:
                request['plain_body'] = plain_body
            requests.append(request)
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
            _assert_public_url(url)
        except UnsafeTargetError:
            # Terminal status (403) so the delivery loop does not retry a
            # blocked target; no request is attempted.
            return False, 403, 'Outbound target blocked', None
        plain_body = request.get('plain_body')
        retried_plain = False
        while True:
            try:
                with self.send_lock:
                    delay = settings['min_interval'] - (time.monotonic() - self.last_send)
                    if delay > 0:
                        time.sleep(delay)
                    try:
                        status, response_headers, response = proxy.request(
                            url, method='POST', data=body, headers=headers,
                            timeout=settings['timeout'], proxy=settings['proxy'],
                            follow_redirects=False)
                    finally:
                        self.last_send = time.monotonic()
            except Exception:
                return False, 0, 'Request failed', None
            retry = None
            if request['target'] == 'telegram':
                parsed = True
                try:
                    result = json.loads(response)
                    if not result.get('ok'):
                        status = int(result.get('error_code') or status)
                        retry = result.get('parameters', {}).get('retry_after')
                    elif 200 <= status < 300:
                        return True, status, None, None
                except (ValueError, TypeError, AttributeError):
                    parsed = False
                if not parsed:
                    if (status == 400 and plain_body is not None and not retried_plain
                            and body != plain_body):
                        body = plain_body
                        plain_body = None
                        retried_plain = True
                        continue
                    return False, status, 'Invalid Telegram response', None
            elif 200 <= status < 300:
                return True, status, None, None
            if (request['target'] == 'telegram' and status == 400 and plain_body is not None
                    and not retried_plain and body != plain_body):
                # Broken markup: retry once as plain text without parse_mode.
                body = plain_body
                plain_body = None
                retried_plain = True
                continue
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
        requests = build_requests(settings, 'test', {}, None, True, self.server)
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
