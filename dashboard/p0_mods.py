"""P0 mod list and mod integrity APIs."""
import time

from flask import jsonify, session

try:
    from . import p0_core as core
    from . import p0_manifest as manifest
except ImportError:
    import p0_core as core
    import p0_manifest as manifest


def integrity_report(runtime):
    current, _total = manifest._scan_manifest(runtime.beammp_dir)
    current_by_name = {item['name']: item for item in current}
    with core._connect(runtime.db_path) as conn:
        baseline = {row['name']: dict(row) for row in conn.execute(
            'SELECT name,sha256,size,updated_at FROM mod_integrity')}
    names = sorted(set(current_by_name) | set(baseline), key=str.casefold)
    mods = []
    counts = {'ok': 0, 'changed': 0, 'missing': 0, 'unknown': 0}
    for name in names:
        present = current_by_name.get(name)
        expected = baseline.get(name)
        if not present:
            status = 'missing'
            sha = ''
            size = None
        elif not expected:
            status = 'unknown'
            sha = present['sha256'][:12]
            size = present['size']
        elif present['sha256'] != expected['sha256'] or present['size'] != expected['size']:
            status = 'changed'
            sha = present['sha256'][:12]
            size = present['size']
        else:
            status = 'ok'
            sha = present['sha256'][:12]
            size = present['size']
        counts[status] += 1
        mods.append({'name': name, 'sha256': sha,
                     'expected_sha256': expected['sha256'] if expected else '',
                     'size': size, 'expected_size': expected['size'] if expected else None,
                     'status': status, 'updated_at': expected['updated_at'] if expected else None,
                     'mod_status': present['status'] if present else 'missing'})
    return {'success': True, 'total': len(mods), **counts, 'mods': mods}


def register_mod_routes(app, runtime):
    db_path = runtime.db_path
    beammp_dir = runtime.beammp_dir

    @app.get('/api/p0/mods/integrity')
    @runtime.p0_endpoint(do_ingest=False)
    def p0_mods_integrity():
        return jsonify(integrity_report(runtime))

    @app.post('/api/p0/mods/integrity/baseline')
    @runtime.p0_endpoint(admin=True, mutate=True, do_ingest=False)
    def p0_mods_integrity_baseline():
        current, _total = manifest._scan_manifest(beammp_dir)
        now = int(time.time())
        with core._DB_LOCK, core._connect(db_path) as conn:
            conn.execute('DELETE FROM mod_integrity')
            conn.executemany('INSERT INTO mod_integrity(name,sha256,size,updated_at) VALUES(?,?,?,?)',
                             [(item['name'], item['sha256'], item['size'], now) for item in current])
            core._audit(conn, session['user'], 'mods.integrity.baseline',
                        {'count': len(current), 'result': 'updated'})
        return jsonify(integrity_report(runtime))

    @app.get('/api/p0/mods')
    @runtime.p0_endpoint
    def p0_mods():
        with manifest._MANIFEST_LOCK:
            if manifest._MANIFEST_CACHE['built_at'] is None:
                items, total = manifest._scan_manifest(beammp_dir)
                manifest._MANIFEST_CACHE.update(built_at=int(time.time()), items=items, total_bytes=total)
            snapshot = dict(manifest._MANIFEST_CACHE)
        return jsonify({'success': True, 'mods': snapshot['items'], 'total_bytes': snapshot['total_bytes'],
                        'warning': snapshot['total_bytes'] > 500 * 1024 * 1024,
                        'built_at': snapshot['built_at']})

    @app.post('/api/p0/mods/refresh')
    @runtime.p0_endpoint(mutate=True)
    def p0_mods_refresh():
        items, total = manifest._scan_manifest(beammp_dir)
        with manifest._MANIFEST_LOCK:
            manifest._MANIFEST_CACHE.update(built_at=int(time.time()), items=items, total_bytes=total)
        runtime.audited('mods.refresh', {'count': len(items), 'total_bytes': total})
        return jsonify({'success': True, 'mods': items, 'total_bytes': total,
                        'warning': total > 500 * 1024 * 1024})
