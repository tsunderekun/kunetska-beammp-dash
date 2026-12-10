"""Prometheus text exposition for the dashboard.

The panel already stores 24 hours of samples in `metrics.db`. This module adds
a standard scrape endpoint on top, without Prometheus or Grafana in the stack:
any external scraper can read `GET /metrics`.

Only aggregates leave this module: no player names, IPs, chat, race ids or
webhook URLs. The endpoint is LAN-facing and public, so keep it that way.
"""
import json
import math


CONTENT_TYPE = 'text/plain; version=0.0.4; charset=utf-8'


def _number(value):
    if isinstance(value, bool):
        return '1' if value else '0'
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    if number == int(number) and abs(number) < 1e15:
        return str(int(number))
    return ('%.3f' % number).rstrip('0').rstrip('.')


def _label(value):
    text = str(value)
    return text.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n')


def _labels(pairs):
    items = [(key, value) for key, value in pairs if value is not None]
    if not items:
        return ''
    return '{' + ','.join('%s="%s"' % (key, _label(value)) for key, value in items) + '}'


def _metric(lines, name, kind, help_text, samples):
    rows = []
    for labels, value in samples:
        number = _number(value)
        if number is not None:
            rows.append((labels, number))
    if not rows:
        return
    lines.append('# HELP %s %s' % (name, help_text))
    lines.append('# TYPE %s %s' % (name, kind))
    for labels, number in rows:
        lines.append('%s%s %s' % (name, _labels(labels), number))


def render(snapshot):
    """Render a snapshot dict as Prometheus text exposition format."""
    lines = []
    build = snapshot.get('build') or {}
    server = snapshot.get('server') or {}
    time_state = snapshot.get('time') or {}
    race = snapshot.get('race') or {}
    notifications = snapshot.get('notifications') or {}
    disk = snapshot.get('disk') or {}

    _metric(lines, 'ke_up', 'gauge', 'Dashboard is serving metrics.', [([], snapshot.get('up', True))])
    _metric(lines, 'ke_build_info', 'gauge', 'Dashboard build information.',
            [([('version', build.get('version')), ('python', build.get('python'))], 1)])

    _metric(lines, 'ke_server_running', 'gauge', 'BeamMP server process is running.', [([], server.get('running'))])
    _metric(lines, 'ke_cpu_cores', 'gauge', 'CPU cores visible to the dashboard process.', [([], server.get('cores'))])
    _metric(lines, 'ke_server_cpu_percent', 'gauge', 'BeamMP server CPU usage in percent of one core.',
            [([], server.get('cpu'))])
    _metric(lines, 'ke_server_cpu_normalized_percent', 'gauge', 'BeamMP server CPU usage across all cores, 0-100.',
            [([], server.get('cpu_normalized'))])
    _metric(lines, 'ke_server_memory_mb', 'gauge', 'BeamMP server resident memory in MiB.', [([], server.get('memory_mb'))])
    _metric(lines, 'ke_server_uptime_seconds', 'gauge', 'BeamMP server process uptime in seconds.',
            [([], server.get('uptime_seconds'))])
    _metric(lines, 'ke_players_online', 'gauge', 'Players currently on the server.', [([], server.get('players'))])
    _metric(lines, 'ke_players_max', 'gauge', 'Configured maximum players.', [([], server.get('max_players'))])

    _metric(lines, 'ke_time_module_enabled', 'gauge', 'Time module flag from modules.runtime.', [([], time_state.get('module'))])
    _metric(lines, 'ke_time_available', 'gauge', 'The plugin reports an initialised clock.', [([], time_state.get('available'))])
    _metric(lines, 'ke_time_frozen', 'gauge', 'Time of day is frozen.', [([], time_state.get('frozen'))])
    _metric(lines, 'ke_time_day_length_seconds', 'gauge', 'Configured day length in seconds.',
            [([], time_state.get('day_length_seconds'))])

    _metric(lines, 'ke_race_active', 'gauge', 'A race or derby is not idle.', [([], race.get('active'))])
    _metric(lines, 'ke_race_elapsed_seconds', 'gauge', 'Elapsed seconds of the current race.', [([], race.get('elapsed_seconds'))])

    modules = snapshot.get('modules') or {}
    _metric(lines, 'ke_module_enabled', 'gauge', 'Runtime module flag, 1 when enabled.',
            [([('module', name)], modules[name]) for name in sorted(modules)])

    _metric(lines, 'ke_notifications_enabled', 'gauge', 'Notification delivery is enabled.', [([], notifications.get('enabled'))])
    _metric(lines, 'ke_notify_queue', 'gauge', 'Events waiting in the delivery queue.', [([], notifications.get('queue'))])
    _metric(lines, 'ke_notify_spooled', 'gauge', 'Events persisted for the next restart.', [([], notifications.get('spooled'))])
    _metric(lines, 'ke_notify_sent_total', 'counter', 'Events delivered since the dashboard started.', [([], notifications.get('sent'))])
    _metric(lines, 'ke_notify_failed_total', 'counter', 'Events that failed since the dashboard started.', [([], notifications.get('failed'))])
    _metric(lines, 'ke_notify_last_success_timestamp_seconds', 'gauge', 'Unix time of the last successful delivery.',
            [([], notifications.get('last_success_epoch'))])

    _metric(lines, 'ke_disk_used_percent', 'gauge', 'Disk usage of the BeamMP directory in percent.', [([], disk.get('used_percent'))])
    _metric(lines, 'ke_disk_free_bytes', 'gauge', 'Free bytes where BeamMP stores data.', [([], disk.get('free_bytes'))])
    _metric(lines, 'ke_disk_total_bytes', 'gauge', 'Total bytes of the BeamMP filesystem.', [([], disk.get('total_bytes'))])

    return '\n'.join(lines) + '\n'


def module_flags(runtime_path, manifest_path):
    """Read modules.runtime, falling back to the manifest defaults.

    A malformed value for a known flag means enabled, matching the Lua reader.
    """
    flags = {}
    try:
        with open(runtime_path, 'r', encoding='utf-8', errors='ignore') as handle:
            for line in handle:
                if '=' not in line:
                    continue
                key, raw = line.split('=', 1)
                key = key.strip()
                if not key:
                    continue
                flags[key] = raw.strip() != '0'
        if flags:
            return flags
    except OSError:
        pass
    try:
        with open(manifest_path, 'r', encoding='utf-8') as handle:
            manifest = json.load(handle)
        for module in manifest.get('modules', []):
            if isinstance(module, dict) and isinstance(module.get('id'), str):
                flags[module['id']] = module.get('enabled', True) is not False
    except (OSError, ValueError, TypeError):
        pass
    return flags
