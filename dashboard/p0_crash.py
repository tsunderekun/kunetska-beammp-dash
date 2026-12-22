"""P0 crash diagnostics: log scanning, events, health and snapshots."""
import hashlib
import json
import os
import re
import time
import threading

from flask import jsonify

try:
    from . import p0_core as core
    from . import p0_manifest as manifest
except ImportError:
    import p0_core as core
    import p0_manifest as manifest


_CRASH_SCAN_LOCK = threading.Lock()
_CRASH_MARKERS = (
    ('segfault', re.compile(r'segfault', re.I)),
    ('aborted', re.compile(r'\baborted\b', re.I)),
    ('terminate', re.compile(r'terminate called', re.I)),
    ('lua_error', re.compile(r'lua error', re.I)),
    ('exception', re.compile(r'exception', re.I)),
    ('fatal', re.compile(r'fatal', re.I)),
    ('crash', re.compile(r'crash', re.I)),
    ('restart', re.compile(r'restart', re.I)),
)


def safe_crash_detail(value):
    value = re.sub(r'[\x00-\x1f\x7f]', ' ', str(value))
    value = re.sub(r'(?i)(authkey|password|token|secret)\s*[=:]\s*[^\s,;]+', r'\1=[redacted]', value)
    value = re.sub(r'\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b', '[address]', value)
    return value[:240]


def safe_snapshot_line(value):
    value = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', ' ', str(value))
    value = re.sub(r'(?i)(authkey|password|token|secret)\s*[=:]\s*[^\s,;]+', r'\1=[redacted]', value)
    return re.sub(r'\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b', '[address]', value)


def crash_process_state(process_state):
    try:
        value = process_state() if callable(process_state) else {'running': None, 'pid': None}
    except Exception:
        value = {'running': None, 'pid': None}
    if not isinstance(value, dict):
        value = {}
    return {'running': value.get('running') is True,
            'pid': value.get('pid') if isinstance(value.get('pid'), int) else None}


def scan_crashes(runtime):
    db_path = runtime.db_path
    beammp_dir = runtime.beammp_dir
    crash_log_path = runtime.crash_log_path
    snapshots_dir = runtime.snapshots_dir
    events_settings_path = runtime.events_settings_path
    if not _CRASH_SCAN_LOCK.acquire(blocking=False):
        return {'success': True, 'busy': True, 'health': 'scanning', 'events_added': 0}
    try:
        now = int(time.time())
        log_identity, log_size, lines = None, 0, []
        try:
            stat = os.stat(crash_log_path)
            log_identity = '%s:%s' % (stat.st_dev, stat.st_ino)
            log_size = stat.st_size
            with core._connect(db_path) as conn:
                old_identity = core._setting(conn, 'crash_log_identity')
                old_offset = core._number(core._setting(conn, 'crash_log_offset', '0'), 0, True) or 0
            start = old_offset if old_identity == log_identity and old_offset <= log_size else max(0, log_size - 4 * 1024 * 1024)
            # Bound work even if the log grows substantially between scans.
            start = max(start, log_size - 8 * 1024 * 1024)
            with open(crash_log_path, 'rb') as source:
                source.seek(start)
                raw = source.read()
            lines = raw.decode('utf-8', 'replace').splitlines()[-20000:]
        except OSError:
            pass
        found = {}
        for line in lines:
            text = line.strip()
            if not text:
                continue
            for marker, pattern in _CRASH_MARKERS:
                if pattern.search(text):
                    signature = hashlib.sha256((marker + '\0' + text[:1000]).encode('utf-8', 'replace')).hexdigest()[:32]
                    found.setdefault(signature, {'signature': signature, 'level': marker,
                                                 'detail': safe_crash_detail(text)})
                    break
        proc = crash_process_state(runtime.process_state)
        with core._connect(db_path) as conn:
            previous_running = core._setting(conn, 'crash_process_running')
            previous_pid = core._setting(conn, 'crash_process_pid')
        if previous_running == '1' and not proc['running']:
            signature = hashlib.sha256(b'process_stop').hexdigest()[:32]
            found.setdefault(signature, {'signature': signature, 'level': 'process_stop',
                                         'detail': 'BeamMP process stopped'})
        if (previous_running == '1' and proc['running'] and previous_pid
                and proc['pid'] is not None and previous_pid != str(proc['pid'])):
            signature = hashlib.sha256(('process_restart:' + str(proc['pid'])).encode()).hexdigest()[:32]
            found.setdefault(signature, {'signature': signature, 'level': 'process_restart',
                                         'detail': 'BeamMP process PID changed'})
        added = 0
        snapshot = None
        with core._DB_LOCK, core._connect(db_path) as conn:
            if log_identity is not None:
                core._set_setting(conn, 'crash_log_identity', log_identity)
                core._set_setting(conn, 'crash_log_offset', log_size)
            core._set_setting(conn, 'crash_process_running', '1' if proc['running'] else '0')
            core._set_setting(conn, 'crash_process_pid', str(proc['pid']) if proc['pid'] is not None else '')
            cutoff = now - 600
            for item in found.values():
                exists = conn.execute('SELECT id FROM crash_events WHERE signature=? AND ts>=?',
                                      (item['signature'], cutoff)).fetchone()
                if exists:
                    continue
                conn.execute('INSERT INTO crash_events(ts,signature,level,detail,snapshot_dir) VALUES(?,?,?,?,NULL)',
                             (now, item['signature'], item['level'], item['detail']))
                added += 1
            recent = [dict(row) for row in conn.execute(
                'SELECT id,ts,signature,level,detail,snapshot_dir FROM crash_events WHERE ts>=? ORDER BY ts DESC,id DESC LIMIT 100',
                (cutoff,))]
            loop = len(recent) >= 3
            if loop:
                newest = recent[0]
                duplicate_snapshot = conn.execute(
                    'SELECT snapshot_dir FROM crash_events WHERE signature=? AND ts>=? AND snapshot_dir IS NOT NULL LIMIT 1',
                    (newest['signature'], cutoff)).fetchone()
                if not duplicate_snapshot:
                    stamp = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(now))
                    target = os.path.join(snapshots_dir, stamp)
                    suffix = 1
                    while os.path.exists(target):
                        target = os.path.join(snapshots_dir, stamp + '-' + str(suffix))
                        suffix += 1
                    os.makedirs(target, exist_ok=False)
                    snapshot_files = {
                        'ServerConfig.toml': os.path.join(beammp_dir, 'ServerConfig.toml'),
                        'settings.txt': events_settings_path,
                        'modules.json': os.path.join(beammp_dir, 'Resources', 'Server', 'KunetskaEvents', 'modules.json'),
                    }
                    for dest_name, source_path in snapshot_files.items():
                        try:
                            if os.path.isfile(source_path) and os.path.getsize(source_path) <= 2 * 1024 * 1024:
                                with open(source_path, 'r', encoding='utf-8', errors='replace') as source:
                                    content = source.read(2 * 1024 * 1024)
                                content = re.sub(r'(?im)^\s*([^#\n]*(?:authkey|password|token|secret)[^=\n]*=)\s*.*$',
                                                 r'\1 [redacted]', content)
                                content = re.sub(r'(?i)([\"\']?(?:authkey|password|token|secret)[\"\']?\s*:\s*)[\"\'][^\"\']*[\"\']',
                                                 r'\1\"[redacted]\"', content)
                                with open(os.path.join(target, dest_name), 'w', encoding='utf-8') as output:
                                    output.write(content)
                        except OSError:
                            continue
                    try:
                        manifest_items, _total = manifest._scan_manifest(beammp_dir)
                        with open(os.path.join(target, 'client_mod_manifest.json'), 'w', encoding='utf-8') as handle:
                            json.dump({'mods': [{'name': row['name'], 'sha256': row['sha256'],
                                                 'size': row['size'], 'status': row['status']}
                                                for row in manifest_items]}, handle, ensure_ascii=False)
                    except Exception:
                        runtime.app.logger.exception('Crash snapshot client manifest failed')
                    try:
                        with open(os.path.join(target, 'last_300.log'), 'w', encoding='utf-8') as handle:
                            with open(crash_log_path, 'rb') as log_source:
                                log_source.seek(max(0, os.path.getsize(crash_log_path) - 1024 * 1024))
                                tail = log_source.read().decode('utf-8', 'replace').splitlines()[-300:]
                            handle.write('\n'.join(safe_snapshot_line(line) for line in tail) + ('\n' if tail else ''))
                    except OSError:
                        pass
                    meta = {'time': now, 'signature': newest['signature'], 'process': proc}
                    with open(os.path.join(target, 'meta.json'), 'w', encoding='utf-8') as handle:
                        json.dump(meta, handle, ensure_ascii=False, separators=(',', ':'))
                    rel_target = os.path.basename(target)
                    conn.execute('UPDATE crash_events SET snapshot_dir=? WHERE id=?',
                                 (rel_target, newest['id']))
                    snapshot = rel_target
            conn.execute('DELETE FROM crash_events WHERE ts<?', (now - 30 * 86400,))
        if loop and added:
            runtime.notify('server.crash', {'recent_count': len(recent)})
        return {'success': True, 'busy': False, 'events_added': added,
                'health': 'crash_loop' if len(recent) >= 3 else 'ok',
                'recent_count': len(recent), 'snapshot': snapshot}
    finally:
        _CRASH_SCAN_LOCK.release()


def register_crash_routes(app, runtime):
    db_path = runtime.db_path

    @app.get('/api/p0/crash/events')
    @runtime.p0_endpoint(do_ingest=False)
    def p0_crash_events():
        limit = core._int_arg('limit', 50, 1, 200)
        with core._connect(db_path) as conn:
            rows = [dict(row) for row in conn.execute(
                'SELECT id,ts,signature,level,detail,snapshot_dir FROM crash_events ORDER BY ts DESC,id DESC LIMIT ?',
                (limit,))]
        return jsonify({'success': True, 'events': rows})

    @app.get('/api/p0/crash/snapshots')
    @runtime.p0_endpoint(do_ingest=False)
    def p0_crash_snapshots():
        with core._connect(db_path) as conn:
            rows = [dict(row) for row in conn.execute(
                'SELECT ts,signature,level,snapshot_dir FROM crash_events '
                'WHERE snapshot_dir IS NOT NULL ORDER BY ts DESC LIMIT 50')]
        return jsonify({'success': True, 'snapshots': rows})

    @app.get('/api/p0/crash/health')
    @runtime.p0_endpoint(do_ingest=False)
    def p0_crash_health():
        cutoff = int(time.time()) - 600
        with core._connect(db_path) as conn:
            count = conn.execute('SELECT COUNT(*) FROM crash_events WHERE ts>=?', (cutoff,)).fetchone()[0]
            last = conn.execute('SELECT MAX(ts) FROM crash_events WHERE ts>=?', (cutoff,)).fetchone()[0]
        return jsonify({'success': True, 'status': 'crash_loop' if count >= 3 else 'ok',
                        'crash_loop': count >= 3, 'window_seconds': 600,
                        'recent_count': count, 'last_event': last,
                        'process': crash_process_state(runtime.process_state)})

    @app.post('/api/p0/crash/scan')
    @runtime.p0_endpoint(mutate=True, do_ingest=False)
    def p0_crash_scan():
        result = scan_crashes(runtime)
        runtime.audited('crash.scan', {'events_added': result.get('events_added', 0),
                                       'health': result.get('health'), 'busy': result.get('busy', False)})
        return jsonify(result)
