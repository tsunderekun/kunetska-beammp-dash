"""P0 server backups, bundle snapshots and restore APIs."""
import hashlib
import json
import os
import re
import shutil
import tarfile
import tempfile
import threading
import time

from flask import jsonify, request, session

try:
    from . import p0_core as core
except ImportError:
    import p0_core as core


# Backups taken by the panel before a restart carry an `auto-` marker in the
# file name.  It keeps the automatic retention away from the copies the
# operator made by hand: the archive format itself stays the same.
_BACKUP_RE = re.compile(r'^kunetska-(auto-)?(\d{8}T\d{6}Z)-([a-f0-9]{8})\.tar\.gz$')
AUTO_BACKUP_RETENTION = 5
MANUAL_BACKUP_RETENTION = 10
_BUNDLE_LOCK = threading.RLock()
_BUNDLE_ID_RE = re.compile(r'^\d{8}T\d{6}Z-[a-f0-9]{8}$')
_BUNDLE_FILES = {
    'server_main': 'Resources/Server/KunetskaEvents/main.lua',
    'server_modules': 'Resources/Server/KunetskaEvents/modules.json',
    'server_settings': 'Resources/Server/KunetskaEvents/settings.txt',
    'client_zip': 'Resources/Client/KunetskaEvents.zip',
}
_BUNDLE_REQUIRED = frozenset({'server_main', 'server_modules', 'client_zip'})


def _safe_archive_name(name):
    if not name or '\\' in name or name.startswith('/') or re.match(r'^[A-Za-z]:', name):
        return False
    parts = name.rstrip('/').split('/')
    return all(part not in ('', '.', '..') for part in parts)


def _backup_kind(name):
    """``auto`` for panel-created backups, ``manual`` for operator backups.

    Returns ``None`` when the name is not a backup at all.
    """
    match = _BACKUP_RE.fullmatch(name)
    if not match:
        return None
    return 'auto' if match.group(1) else 'manual'


def backups_directory(dashboard_dir=None):
    """Directory that stores the server backups."""
    dashboard_dir = dashboard_dir or os.path.dirname(os.path.abspath(__file__))
    return os.environ.get('KUNETSKA_BACKUPS_DIR', os.path.join(dashboard_dir, 'backups'))


def _backup_create(beammp_dir, backups_dir, full=False, retention=MANUAL_BACKUP_RETENTION,
                   auto=False, reason=None):
    config = os.path.join(beammp_dir, 'ServerConfig.toml')
    server_dir = os.path.join(beammp_dir, 'Resources', 'Server')
    settings = os.path.join(server_dir, 'KunetskaEvents', 'settings.txt')
    if not os.path.isfile(config) or not os.path.isdir(server_dir) or not os.path.isfile(settings):
        raise ValueError('Required backup content missing: ServerConfig.toml, Resources/Server, or KunetskaEvents/settings.txt')
    os.makedirs(backups_dir, exist_ok=True)
    stamp = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())
    prefix = 'kunetska-auto-' if auto else 'kunetska-'
    name = '%s%s-%s.tar.gz' % (prefix, stamp, os.urandom(4).hex())
    target = os.path.join(backups_dir, name)
    temporary = target + '.tmp'
    try:
        with tarfile.open(temporary, 'w:gz') as archive:
            archive.add(config, arcname='ServerConfig.toml', recursive=False)
            archive.add(server_dir, arcname='Resources/Server', recursive=True)
            if full:
                for dirname in ('Client', 'Client_Disabled'):
                    directory = os.path.join(beammp_dir, 'Resources', dirname)
                    if not os.path.isdir(directory):
                        continue
                    for entry in sorted(os.listdir(directory)):
                        path = os.path.join(directory, entry)
                        if entry.lower().endswith('.zip') and os.path.isfile(path):
                            archive.add(path, arcname='Resources/%s/%s' % (dirname, entry), recursive=False)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)
    if auto:
        # An automatic backup never removes a manual one.
        _prune_auto_backups(backups_dir, AUTO_BACKUP_RETENTION)
    else:
        _prune_backups(backups_dir, retention)
    stat = os.stat(target)
    return {'name': name, 'size': stat.st_size, 'mtime': stat.st_mtime, 'full': bool(full),
            'kind': 'auto' if auto else 'manual', 'auto': bool(auto),
            'reason': str(reason)[:40] if reason else ''}


def create_auto_backup(beammp_dir, backups_dir, reason='restart'):
    """Automatic backup taken before a panel-initiated restart.

    Same archive format as a manual backup, marked as ``auto`` so the
    automatic retention keeps it apart from the operator's own copies.
    """
    return _backup_create(beammp_dir, backups_dir, full=False, auto=True, reason=reason)


def _list_backups(backups_dir):
    entries = []
    try:
        names = os.listdir(backups_dir)
    except OSError:
        return entries
    for name in names:
        kind = _backup_kind(name)
        if not kind:
            continue
        path = os.path.join(backups_dir, name)
        if os.path.isfile(path):
            stat = os.stat(path)
            entries.append({'name': name, 'size': stat.st_size, 'mtime': stat.st_mtime,
                            'kind': kind, 'auto': kind == 'auto'})
    return sorted(entries, key=lambda item: item['mtime'], reverse=True)


def _remove_backup(backups_dir, name):
    try:
        os.remove(os.path.join(backups_dir, name))
    except OSError:
        pass


def _prune_backups(backups_dir, retention=MANUAL_BACKUP_RETENTION,
                   auto_retention=AUTO_BACKUP_RETENTION):
    """Keep the newest `retention` manual and `auto_retention` automatic backups.

    The two kinds have separate retention: a burst of restart backups must
    not delete a backup the operator created by hand.
    """
    entries = _list_backups(backups_dir)
    manual = [entry for entry in entries if entry['kind'] == 'manual']
    automatic = [entry for entry in entries if entry['kind'] == 'auto']
    for entry in manual[max(1, retention):]:
        _remove_backup(backups_dir, entry['name'])
    for entry in automatic[max(1, auto_retention):]:
        _remove_backup(backups_dir, entry['name'])


def _prune_auto_backups(backups_dir, retention=AUTO_BACKUP_RETENTION):
    """Keep only the newest automatic backups; manual ones stay untouched."""
    entries = [entry for entry in _list_backups(backups_dir) if entry['kind'] == 'auto']
    for entry in entries[max(1, retention):]:
        _remove_backup(backups_dir, entry['name'])


def _bundle_sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as source:
        for chunk in iter(lambda: source.read(262144), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _bundle_checked_path(root, relative, allow_missing_leaf=True):
    if relative not in _BUNDLE_FILES.values():
        raise ValueError('Invalid bundle path')
    root = os.path.abspath(root)
    path = root
    parts = relative.split('/')
    for index, part in enumerate(parts):
        path = os.path.join(path, part)
        if os.path.islink(path):
            raise ValueError('Bundle path contains a symbolic link')
        if index < len(parts) - 1 and os.path.lexists(path) and not os.path.isdir(path):
            raise ValueError('Bundle path is occupied')
    if not allow_missing_leaf and not os.path.isfile(path):
        raise FileNotFoundError('Bundle file is missing')
    return path


def _bundle_version(modules_path):
    try:
        with open(modules_path, 'r', encoding='utf-8') as source:
            manifest = json.load(source)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    version = manifest.get('bundle_version') if isinstance(manifest, dict) else None
    return version if isinstance(version, str) and len(version) <= 80 else None


def _bundle_current(beammp_dir):
    files = {}
    for key, relative in _BUNDLE_FILES.items():
        try:
            path = _bundle_checked_path(beammp_dir, relative)
        except ValueError:
            files[key] = {'path': relative, 'sha256': None, 'size': None, 'present': False}
            continue
        try:
            if not os.path.isfile(path) or os.path.islink(path):
                files[key] = {'path': relative, 'sha256': None, 'size': None, 'present': False}
                continue
            stat = os.stat(path)
            files[key] = {'path': relative, 'sha256': _bundle_sha256(path),
                          'size': stat.st_size, 'present': True}
        except OSError:
            files[key] = {'path': relative, 'sha256': None, 'size': None, 'present': False}
    try:
        version_path = _bundle_checked_path(beammp_dir, _BUNDLE_FILES['server_modules'])
        version = _bundle_version(version_path)
    except ValueError:
        version = None
    return {'version': version, 'files': files,
            'size': sum(item['size'] or 0 for item in files.values())}


def _bundle_snapshot_meta(snapshot_dir, snapshot_id):
    if not isinstance(snapshot_id, str) or not _BUNDLE_ID_RE.fullmatch(snapshot_id):
        raise ValueError('Invalid snapshot id')
    meta_path = os.path.join(snapshot_dir, snapshot_id, 'meta.json')
    root = os.path.realpath(snapshot_dir)
    target = os.path.realpath(os.path.dirname(meta_path))
    if os.path.commonpath((root, target)) != root or os.path.islink(os.path.dirname(meta_path)):
        raise ValueError('Invalid snapshot path')
    try:
        with open(meta_path, 'r', encoding='utf-8') as source:
            meta = json.load(source)
    except FileNotFoundError:
        raise FileNotFoundError('Snapshot not found')
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError('Snapshot metadata is invalid')
    if (not isinstance(meta, dict) or set(meta) != {'id', 'created_at', 'version', 'size', 'files'}
            or meta.get('id') != snapshot_id or not isinstance(meta.get('created_at'), str)
            or not isinstance(meta.get('version'), str) or not isinstance(meta.get('size'), int)
            or meta['size'] < 0 or not isinstance(meta.get('files'), dict)):
        raise ValueError('Snapshot metadata is invalid')
    files = meta['files']
    if set(files) - set(_BUNDLE_FILES) or not _BUNDLE_REQUIRED.issubset(files):
        raise ValueError('Snapshot file list is invalid')
    if meta['size'] != sum(info.get('size', -1) for info in files.values() if isinstance(info, dict)):
        raise ValueError('Snapshot total size is invalid')
    for key, info in files.items():
        if (not isinstance(info, dict) or set(info) != {'path', 'sha256', 'size'}
                or info.get('path') != _BUNDLE_FILES[key]
                or not isinstance(info.get('size'), int) or info['size'] < 0
                or not isinstance(info.get('sha256'), str)
                or not re.fullmatch(r'[a-f0-9]{64}', info['sha256'])):
            raise ValueError('Snapshot file metadata is invalid')
        file_path = os.path.join(snapshot_dir, snapshot_id, *info['path'].split('/'))
        # Snapshots store payload under fixed, normalized relative paths.
        if os.path.commonpath((os.path.realpath(os.path.join(snapshot_dir, snapshot_id)),
                               os.path.realpath(file_path))) != os.path.realpath(os.path.join(snapshot_dir, snapshot_id)):
            raise ValueError('Snapshot file path is invalid')
        if not os.path.isfile(file_path) or os.path.islink(file_path):
            raise ValueError('Snapshot file is missing')
        if os.path.getsize(file_path) != info['size'] or _bundle_sha256(file_path) != info['sha256']:
            raise ValueError('Snapshot file failed integrity validation')
    return meta


def _bundle_list_snapshots(snapshot_dir):
    snapshots = []
    try:
        names = os.listdir(snapshot_dir)
    except FileNotFoundError:
        return snapshots
    for name in names:
        if not _BUNDLE_ID_RE.fullmatch(name):
            continue
        try:
            meta = _bundle_snapshot_meta(snapshot_dir, name)
        except (ValueError, FileNotFoundError, OSError):
            continue
        snapshots.append({key: meta.get(key) for key in ('id', 'created_at', 'version', 'size', 'files')})
    return sorted(snapshots, key=lambda item: (item.get('created_at') or '', item['id']), reverse=True)


def _bundle_prune(snapshot_dir, keep=10):
    for item in _bundle_list_snapshots(snapshot_dir)[keep:]:
        shutil.rmtree(os.path.join(snapshot_dir, item['id']))


def _bundle_restore(snapshot_dir, beammp_dir, snapshot_id):
    meta = _bundle_snapshot_meta(snapshot_dir, snapshot_id)
    replacements = []
    for key, info in meta['files'].items():
        destination = _bundle_checked_path(beammp_dir, info['path'])
        parent = os.path.dirname(destination)
        os.makedirs(parent, exist_ok=True)
        if os.path.islink(destination) or (os.path.exists(destination) and not os.path.isfile(destination)):
            raise ValueError('Bundle destination is occupied')
        source = os.path.join(snapshot_dir, snapshot_id, *info['path'].split('/'))
        replacements.append((destination, source))

    # Stage every new file and every previous value before replacing any target.
    staged, originals = [], []
    preserve_originals = False
    try:
        for destination, source in replacements:
            parent = os.path.dirname(destination)
            fd, temporary = tempfile.mkstemp(prefix='.bundle-restore-', suffix='.tmp', dir=parent)
            staged.append((destination, temporary))
            with os.fdopen(fd, 'wb') as out, open(source, 'rb') as inp:
                shutil.copyfileobj(inp, out)
                out.flush()
                os.fsync(out.fileno())
            if os.path.isfile(destination):
                fd, backup = tempfile.mkstemp(prefix='.bundle-before-', suffix='.tmp', dir=parent)
                originals.append((destination, backup))
                with os.fdopen(fd, 'wb') as out, open(destination, 'rb') as inp:
                    shutil.copyfileobj(inp, out)
                    out.flush()
                    os.fsync(out.fileno())
            else:
                originals.append((destination, None))

        applied = []
        try:
            for destination, temporary in staged:
                os.replace(temporary, destination)
                applied.append(destination)
        except Exception:
            recovery_errors = []
            original_map = dict(originals)
            for destination in reversed(applied):
                backup = original_map[destination]
                try:
                    if backup:
                        os.replace(backup, destination)
                    elif os.path.exists(destination):
                        os.remove(destination)
                except OSError:
                    recovery_errors.append(destination)
            if recovery_errors:
                preserve_originals = True
                raise OSError('Restore failed and rollback needs manual recovery')
            raise
    finally:
        for _destination, path in staged + ([] if preserve_originals else originals):
            if path:
                try:
                    if os.path.exists(path):
                        os.remove(path)
                except OSError:
                    pass
    return meta


def _backup_restore(archive_path, beammp_dir, backups_dir):
    required = {'ServerConfig.toml', 'Resources/Server',
                'Resources/Server/KunetskaEvents/settings.txt'}
    temp_root = tempfile.mkdtemp(prefix='restore-', dir=backups_dir)
    try:
        with tarfile.open(archive_path, 'r:gz') as archive:
            members = archive.getmembers()
            if len(members) > 100000:
                raise ValueError('Archive contains too many entries')
            seen = set()
            for member in members:
                if not _safe_archive_name(member.name):
                    raise ValueError('Archive contains an unsafe path')
                if member.issym() or member.islnk() or not (member.isfile() or member.isdir()):
                    raise ValueError('Archive contains unsupported links or file types')
                seen.add(member.name.rstrip('/'))
            if not required.issubset(seen):
                raise ValueError('Archive is missing required backup paths')
            total = sum(member.size for member in members if member.isfile())
            if total > 4 * 1024 * 1024 * 1024:
                raise ValueError('Archive expands beyond the 4 GiB safety limit')
            for member in members:
                destination = os.path.abspath(os.path.join(temp_root, member.name))
                if os.path.commonpath((os.path.abspath(temp_root), destination)) != os.path.abspath(temp_root):
                    raise ValueError('Archive contains an unsafe path')
            archive.extractall(temp_root, members=members)
        config_src = os.path.join(temp_root, 'ServerConfig.toml')
        server_src = os.path.join(temp_root, 'Resources', 'Server')
        settings_src = os.path.join(server_src, 'KunetskaEvents', 'settings.txt')
        if not os.path.isfile(config_src) or not os.path.isdir(server_src) or not os.path.isfile(settings_src):
            raise ValueError('Archive content failed validation')
        os.makedirs(beammp_dir, exist_ok=True)
        shutil.copy2(config_src, os.path.join(beammp_dir, 'ServerConfig.toml'))
        shutil.copytree(server_src, os.path.join(beammp_dir, 'Resources', 'Server'), dirs_exist_ok=True)
        for rel in ('Client', 'Client_Disabled'):
            client_src = os.path.join(temp_root, 'Resources', rel)
            if os.path.isdir(client_src):
                shutil.copytree(client_src, os.path.join(beammp_dir, 'Resources', rel), dirs_exist_ok=True)
        return 'Restore completed. Restart the BeamMP server manually to apply changes.'
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)


def register_backup_routes(app, runtime):
    db_path = runtime.db_path
    beammp_dir = runtime.beammp_dir
    backups_dir = runtime.backups_dir
    bundle_snapshots_dir = runtime.bundle_snapshots_dir

    def bundle_audit(action, result, snapshot_id=None, code=None):
        detail = {'result': result}
        if snapshot_id and _BUNDLE_ID_RE.fullmatch(snapshot_id):
            detail['id'] = snapshot_id
        if code:
            detail['code'] = str(code)[:64]
        with core._DB_LOCK, core._connect(db_path) as conn:
            core._audit(conn, session.get('user', ''), action, detail)

    def bundle_mutation(action, operation):
        username = session.get('user', '')
        role = core.user_role(username)
        if role != 'admin':
            try:
                bundle_audit(action, 'denied', code='admin_required')
            except Exception:
                app.logger.exception('Failed to audit denied bundle mutation')
            return core._response_error('Admin role required', 403)
        snapshot_id = None
        try:
            result = operation()
            snapshot_id = result.get('id') if isinstance(result, dict) else None
            bundle_audit(action, 'success', snapshot_id=snapshot_id)
            return jsonify({'success': True, **result})
        except FileNotFoundError as exc:
            code, status, message = 'not_found', 404, str(exc) or 'Snapshot not found'
        except ValueError as exc:
            code, status, message = 'invalid_request', 400, str(exc)
        except OSError:
            app.logger.exception('Bundle mutation I/O failed: %s', action)
            code, status, message = 'io_error', 500, 'Bundle file operation failed'
        except Exception:
            app.logger.exception('Bundle mutation failed: %s', action)
            code, status, message = 'internal_error', 500, 'Bundle operation failed'
        try:
            bundle_audit(action, 'failed', snapshot_id=snapshot_id, code=code)
        except Exception:
            app.logger.exception('Failed to audit bundle mutation failure')
        return jsonify({'success': False, 'error': message, 'code': code}), status

    @app.get('/api/p0/bundle/status')
    def p0_bundle_status():
        denied = runtime.guard(admin=True)
        if denied:
            return denied
        current = _bundle_current(beammp_dir)
        return jsonify({'success': True, **current,
                        'snapshot_count': len(_bundle_list_snapshots(bundle_snapshots_dir))})

    @app.get('/api/p0/bundle/snapshots')
    def p0_bundle_snapshots():
        denied = runtime.guard(admin=True)
        if denied:
            return denied
        return jsonify({'success': True, 'snapshots': _bundle_list_snapshots(bundle_snapshots_dir)})

    @app.post('/api/p0/bundle/snapshot')
    def p0_bundle_snapshot():
        def create_snapshot():
            with _BUNDLE_LOCK:
                current = _bundle_current(beammp_dir)
                missing = [key for key in _BUNDLE_REQUIRED if not current['files'][key]['present']]
                if missing or not current['version']:
                    raise ValueError('Required bundle files or bundle_version are missing')
                stamp = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())
                fingerprint = hashlib.sha256(json.dumps(current['files'], sort_keys=True).encode()).hexdigest()
                snapshot_id = stamp + '-' + hashlib.sha256(
                    (stamp + fingerprint + os.urandom(16).hex()).encode()).hexdigest()[:8]
                os.makedirs(bundle_snapshots_dir, exist_ok=True)
                target = os.path.join(bundle_snapshots_dir, snapshot_id)
                if os.path.lexists(target):
                    raise ValueError('Snapshot destination already exists')
                temporary = tempfile.mkdtemp(prefix='.bundle-snapshot-', dir=bundle_snapshots_dir)
                try:
                    files = {}
                    for key, info in current['files'].items():
                        if not info['present']:
                            if key == 'server_settings':
                                continue
                            raise ValueError('Required bundle file is missing')
                        relative = info['path']
                        output = os.path.join(temporary, *relative.split('/'))
                        os.makedirs(os.path.dirname(output), exist_ok=True)
                        shutil.copy2(os.path.join(beammp_dir, *relative.split('/')), output)
                        if os.path.getsize(output) != info['size'] or _bundle_sha256(output) != info['sha256']:
                            raise ValueError('Bundle changed while snapshot was being created')
                        files[key] = {k: info[k] for k in ('path', 'sha256', 'size')}
                    if _bundle_version(os.path.join(temporary, *_BUNDLE_FILES['server_modules'].split('/'))) != current['version']:
                        raise ValueError('Bundle manifest changed while snapshot was being created')
                    now_ns = time.time_ns()
                    meta = {'id': snapshot_id,
                            'created_at': time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(now_ns / 1e9)) +
                                '.%06dZ' % ((now_ns % 1_000_000_000) // 1000),
                            'version': current['version'], 'size': sum(item['size'] for item in files.values()),
                            'files': files}
                    with open(os.path.join(temporary, 'meta.json'), 'w', encoding='utf-8') as output:
                        json.dump(meta, output, ensure_ascii=False, indent=2)
                        output.flush()
                        os.fsync(output.fileno())
                    os.replace(temporary, target)
                    _bundle_prune(bundle_snapshots_dir, 10)
                    return meta
                finally:
                    if os.path.isdir(temporary):
                        shutil.rmtree(temporary, ignore_errors=True)
        return bundle_mutation('bundle.snapshot', create_snapshot)

    @app.post('/api/p0/bundle/rollback')
    def p0_bundle_rollback():
        def rollback():
            data = core._json_body()
            snapshot_id = data.get('id')
            if not isinstance(snapshot_id, str) or not _BUNDLE_ID_RE.fullmatch(snapshot_id):
                raise ValueError('Invalid snapshot id')
            # A rollback replaces the live bundle: keep an automatic copy so
            # the operator can undo the rollback itself.
            runtime.auto_backup('bundle-rollback')
            with _BUNDLE_LOCK:
                meta = _bundle_restore(bundle_snapshots_dir, beammp_dir, snapshot_id)
            return {'id': snapshot_id, 'version': meta.get('version'),
                    'restart_required': True, 'reconnect_required': True}
        return bundle_mutation('bundle.rollback', rollback)

    @app.delete('/api/p0/bundle/snapshots/<snapshot_id>')
    def p0_bundle_snapshot_delete(snapshot_id):
        def delete_snapshot():
            if not _BUNDLE_ID_RE.fullmatch(snapshot_id):
                raise ValueError('Invalid snapshot id')
            with _BUNDLE_LOCK:
                _bundle_snapshot_meta(bundle_snapshots_dir, snapshot_id)
                target = os.path.join(bundle_snapshots_dir, snapshot_id)
                shutil.rmtree(target)
            return {'id': snapshot_id}
        return bundle_mutation('bundle.delete', delete_snapshot)

    p0_endpoint = runtime.p0_endpoint

    @app.get('/api/p0/backups')
    @p0_endpoint(admin=True)
    def p0_backups():
        return jsonify({'success': True, 'backups': _list_backups(backups_dir)})

    @app.post('/api/p0/backups/run')
    @p0_endpoint(admin=True, mutate=True)
    def p0_backup_run():
        data = core._json_body()
        try:
            result = _backup_create(beammp_dir, backups_dir, full=data.get('full') is True)
        except Exception as exc:
            runtime.notify('backup', {'ok': False, 'error': str(exc)[:300]})
            raise
        runtime.notify('backup', dict(result, ok=True))
        runtime.audited('backup.create', result)
        return jsonify({'success': True, 'backup': result}), 201

    @app.delete('/api/p0/backups/<name>')
    @p0_endpoint(admin=True, mutate=True)
    def p0_backup_delete(name):
        if not _BACKUP_RE.fullmatch(name):
            raise ValueError('Invalid backup name')
        target = os.path.join(backups_dir, name)
        if not os.path.isfile(target):
            return core._response_error('Backup not found', 404)
        os.remove(target)
        runtime.audited('backup.delete', {'name': name})
        return jsonify({'success': True, 'name': name})

    @app.post('/api/p0/backups/restore')
    @p0_endpoint(admin=True, mutate=True)
    def p0_backup_restore():
        data = core._json_body()
        name = data.get('name')
        if not isinstance(name, str) or not _BACKUP_RE.fullmatch(name):
            raise ValueError('Valid backup name is required')
        archive_path = os.path.join(backups_dir, name)
        if not os.path.isfile(archive_path):
            return core._response_error('Backup not found', 404)
        message = _backup_restore(archive_path, beammp_dir, backups_dir)
        runtime.audited('backup.restore', {'name': name})
        return jsonify({'success': True, 'message': message, 'restarted': False})
