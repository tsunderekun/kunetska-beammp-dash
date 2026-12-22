"""P0 module registry: manifest validation, runtime projection and APIs."""
import hashlib
import json
import os
import re
import tempfile
import threading
import time

from flask import jsonify, request, session

try:
    from . import p0_core as core
except ImportError:
    import p0_core as core


_MODULE_ID_RE = re.compile(r'^[a-z][a-z0-9_]{0,31}$')
_MODULE_VERSION_RE = re.compile(r'^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$')
_MODULE_LOCK = threading.RLock()


class _ModuleError(Exception):
    def __init__(self, message, status=400, code='invalid_request', details=None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.details = details or {}


def _module_error_response(exc):
    return jsonify({'success': False, 'error': str(exc), 'code': exc.code,
                    'details': exc.details}), exc.status


def _module_revision(raw):
    return 'sha256:' + hashlib.sha256(raw).hexdigest()


def _module_atomic_write(path, text):
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.modules-', suffix='.tmp', dir=directory)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='') as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        try:
            if os.path.exists(temporary):
                os.remove(temporary)
        except OSError:
            pass


def _module_runtime_path(manifest_path):
    return os.path.join(os.path.dirname(os.path.abspath(manifest_path)), 'modules.runtime')


def _module_runtime_text(manifest):
    """Project desired flags to the tolerant line-based Lua runtime format."""
    flags = {'core': '1'}
    modules = manifest.get('modules') if isinstance(manifest, dict) else None
    if isinstance(modules, list):
        for module in modules:
            if not isinstance(module, dict):
                continue
            module_id = module.get('id')
            if not isinstance(module_id, str) or not _MODULE_ID_RE.fullmatch(module_id) or module_id == 'core':
                continue
            enabled = module.get('enabled')
            # Invalid records default on, matching the server's missing-file
            # behavior; valid records project their explicit desired flag.
            flags[module_id] = '0' if enabled is False else '1'
    order = ['core'] + [module_id for module_id in flags if module_id != 'core']
    return ''.join(module_id + '=' + flags[module_id] + '\n' for module_id in order)


def _module_write_runtime(manifest_path, manifest):
    _module_atomic_write(_module_runtime_path(manifest_path), _module_runtime_text(manifest))


def _module_runtime_flags(manifest_path):
    """Read the tolerant line-based runtime projection next to the manifest.

    A missing, unreadable or malformed file means "all modules enabled", which
    matches the Lua bootstrap. Invalid lines are ignored one by one.
    """
    flags = {}
    try:
        with open(_module_runtime_path(manifest_path), 'r', encoding='utf-8', errors='replace') as source:
            lines = source.read(65536).splitlines()
    except OSError:
        return flags
    for line in lines:
        text = line.strip()
        if not text or text.startswith('#') or '=' not in text:
            continue
        module_id, _separator, value = text.partition('=')
        module_id, value = module_id.strip(), value.strip()
        if not _MODULE_ID_RE.fullmatch(module_id) or value not in ('0', '1'):
            continue
        flags[module_id] = value == '1'
    return flags


def _module_flag_enabled(manifest_path, module_id):
    """Resolve one runtime flag. Missing or invalid values default to enabled."""
    return _module_runtime_flags(manifest_path).get(module_id, True)


def _module_version(value):
    if (not isinstance(value, str) or len(value) > 80 or not _MODULE_VERSION_RE.fullmatch(value)
            or any(len(part) > 18 for part in value.split('+', 1)[0].split('-', 1)[0].split('.'))):
        raise _ModuleError('Invalid module version', 422, 'manifest_invalid', {'version': value})
    core_part, separator, prerelease = value.split('+', 1)[0].partition('-')
    numbers = tuple(int(part) for part in core_part.split('.'))
    if not separator:
        return numbers + ((1, ()),)
    identifiers = []
    for item in prerelease.split('.'):
        if not item:
            raise _ModuleError('Invalid module version', 422, 'manifest_invalid', {'version': value})
        identifiers.append((0, int(item)) if item.isdigit() else (1, item))
    return numbers + ((0, tuple(identifiers)),)


def _module_range_matches(version, version_range):
    """Small, strict semver range evaluator for comma-separated comparators."""
    if not isinstance(version_range, str) or not version_range or len(version_range) > 120:
        raise _ModuleError('Invalid dependency version range', 422, 'manifest_invalid', {'range': version_range})
    found = _module_version(version)
    for term in version_range.split(','):
        match = re.fullmatch(r'\s*(>=|<=|>|<|=)?\s*(\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?)\s*', term)
        if not match:
            raise _ModuleError('Unsupported dependency version range', 422, 'manifest_invalid', {'range': version_range})
        op = match.group(1) or '='
        expected = _module_version(match.group(2))
        if not {'>=': found >= expected, '<=': found <= expected, '>': found > expected,
                '<': found < expected, '=': found == expected}[op]:
            return False
    return True


def _validate_module_manifest(manifest):
    if not isinstance(manifest, dict) or manifest.get('schema_version') != 1:
        raise _ModuleError('Unsupported or invalid module manifest schema', 422, 'manifest_invalid')
    if not isinstance(manifest.get('bundle_version'), str):
        raise _ModuleError('bundle_version is required', 422, 'manifest_invalid')
    _module_version(manifest['bundle_version'])
    modules = manifest.get('modules')
    if not isinstance(modules, list) or not modules:
        raise _ModuleError('modules must be a non-empty array', 422, 'manifest_invalid')
    by_id = {}
    for module in modules:
        if not isinstance(module, dict):
            raise _ModuleError('Each module must be an object', 422, 'manifest_invalid')
        module_id = module.get('id')
        if not isinstance(module_id, str) or not _MODULE_ID_RE.fullmatch(module_id):
            raise _ModuleError('Invalid module ID', 422, 'manifest_invalid', {'id': module_id})
        if module_id in by_id:
            raise _ModuleError('Duplicate module ID', 422, 'manifest_invalid', {'id': module_id})
        by_id[module_id] = module
        _module_version(module.get('version'))
        if not isinstance(module.get('name'), str) or not module['name'] or len(module['name']) > 100:
            raise _ModuleError('Invalid module name', 422, 'manifest_invalid', {'id': module_id})
        for flag in ('server', 'client', 'enabled', 'optional'):
            if not isinstance(module.get(flag), bool):
                raise _ModuleError('Invalid module flag', 422, 'manifest_invalid', {'id': module_id, 'field': flag})
        if not isinstance(module.get('settings'), dict) or not isinstance(module.get('state_files'), list):
            raise _ModuleError('settings and state_files have invalid types', 422, 'manifest_invalid', {'id': module_id})
        for path in module['state_files']:
            if (not isinstance(path, str) or not path or len(path) > 240 or '\x00' in path
                    or '\\' in path or ':' in path or path.startswith('//')
                    or path.strip() != path or (path.startswith('/') and not path.startswith('/tmp/'))
                    or any(ord(ch) < 32 or ord(ch) == 127 for ch in path)
                    or any(part in ('', '.', '..') for part in (path[1:].split('/') if path.startswith('/') else path.split('/')))):
                raise _ModuleError('Unsafe state file reference', 422, 'manifest_invalid', {'id': module_id, 'path': path})
        requires = module.get('requires')
        if not isinstance(requires, list):
            raise _ModuleError('requires must be an array', 422, 'manifest_invalid', {'id': module_id})
        seen_requires = set()
        for req in requires:
            if not isinstance(req, dict) or not isinstance(req.get('id'), str) or not _MODULE_ID_RE.fullmatch(req['id']):
                raise _ModuleError('Invalid dependency reference', 422, 'manifest_invalid', {'id': module_id})
            if req['id'] in seen_requires:
                raise _ModuleError('Duplicate dependency reference', 422, 'manifest_invalid', {'id': module_id, 'required': req['id']})
            seen_requires.add(req['id'])
            if not isinstance(req.get('version'), str):
                raise _ModuleError('Dependency version range is required', 422, 'manifest_invalid', {'id': module_id, 'required': req['id']})
            _module_range_matches('0.0.0', req['version'])
        if not isinstance(module.get('restart_policy'), str) or not module['restart_policy']:
            raise _ModuleError('restart_policy is required', 422, 'manifest_invalid', {'id': module_id})
    if 'core' not in by_id or by_id['core'].get('optional') is not False or by_id['core'].get('enabled') is not True:
        raise _ModuleError('core must exist, be required, and remain enabled', 422, 'manifest_invalid', {'id': 'core'})
    graph = {key: [req['id'] for req in module['requires']] for key, module in by_id.items()}
    for module_id, deps in graph.items():
        for dep in deps:
            if dep not in by_id:
                raise _ModuleError('Unknown required module', 422, 'manifest_invalid', {'module': module_id, 'required': dep})
    visiting, visited = [], set()
    def visit(module_id):
        if module_id in visiting:
            cycle = visiting[visiting.index(module_id):] + [module_id]
            raise _ModuleError('Module dependency cycle', 422, 'dependency_cycle', {'path': cycle})
        if module_id in visited:
            return
        visiting.append(module_id)
        for dep in graph[module_id]:
            visit(dep)
        visiting.pop()
        visited.add(module_id)
    for module_id in graph:
        visit(module_id)
    return by_id


def _module_describe(manifest, by_id, module_id, pending_restart=False):
    module = dict(by_id[module_id])
    requirements = []
    dependency_problem = ''
    for req in module['requires']:
        dependency = by_id[req['id']]
        compatible = _module_range_matches(dependency['version'], req['version'])
        state = 'satisfied' if dependency['enabled'] and compatible else ('version_mismatch' if dependency['enabled'] else 'missing')
        if module['enabled'] and state != 'satisfied':
            dependency_problem = state
        requirements.append(dict(req, range=req['version'], state=state))
    module['requires'] = requirements
    module['dependents'] = [item['id'] for item in manifest['modules']
                            if any(req['id'] == module_id for req in item.get('requires', []))]
    module['health'] = ('pending_restart' if pending_restart else
                        dependency_problem or ('enabled' if module['enabled'] else 'disabled'))
    return module


def _module_preflight(by_id):
    for module_id, module in by_id.items():
        if not module['enabled']:
            continue
        for req in module['requires']:
            dependency = by_id[req['id']]
            if not dependency['enabled']:
                raise _ModuleError('Enabled module has a disabled dependency', 409, 'dependency_missing',
                                   {'module': module_id, 'required': req['id']})
            if not _module_range_matches(dependency['version'], req['version']):
                raise _ModuleError('Dependency version does not satisfy range', 409, 'version_mismatch',
                                   {'module': module_id, 'required': req['id'], 'range': req['version'], 'found': dependency['version']})


def _module_pending(db_path):
    with core._connect(db_path) as conn:
        return core._setting(conn, 'modules_pending_restart', '0') == '1'


def _module_recovery(db_path):
    with core._connect(db_path) as conn:
        status = core._setting(conn, 'modules_recovery_status', 'clean')
        journal = core._setting(conn, 'modules_recovery_journal')
    try:
        journal = json.loads(journal) if journal else None
    except json.JSONDecodeError:
        status, journal = 'recovery_required', {'error': 'invalid_recovery_journal'}
    return status, journal


def _recover_module_transaction(db_path, manifest_path):
    """Conservatively recover a prepared/committed manifest replacement at startup."""
    with _MODULE_LOCK:
        status, journal = _module_recovery(db_path)
        if status == 'clean':
            return status
        if status != 'prepared' or not isinstance(journal, dict):
            return 'recovery_required'
        try:
            with open(manifest_path, 'rb') as source:
                current_raw = source.read()
            current_revision = _module_revision(current_raw)
        except OSError:
            current_revision = None
        if current_revision == journal.get('new_revision'):
            current_manifest = json.loads(current_raw.decode('utf-8'))
            _validate_module_manifest(current_manifest)
            _module_write_runtime(manifest_path, current_manifest)
            with core._DB_LOCK, core._connect(db_path) as conn:
                core._set_setting(conn, 'modules_pending_restart', '1')
                core._set_setting(conn, 'modules_applied_revision', journal.get('old_revision', ''))
                core._set_setting(conn, 'modules_recovery_status', 'clean')
                core._set_setting(conn, 'modules_recovery_journal', '')
                core._audit(conn, 'system', 'module.recovery', {'result': 'committed', 'revision': current_revision})
            return 'clean'
        if current_revision == journal.get('old_revision'):
            current_manifest = json.loads(current_raw.decode('utf-8'))
            _validate_module_manifest(current_manifest)
            _module_write_runtime(manifest_path, current_manifest)
            with core._DB_LOCK, core._connect(db_path) as conn:
                core._set_setting(conn, 'modules_recovery_status', 'clean')
                core._set_setting(conn, 'modules_recovery_journal', '')
                core._audit(conn, 'system', 'module.recovery', {'result': 'rolled_back', 'revision': current_revision})
            return 'clean'
        return 'recovery_required'


def clear_modules_pending_restart():
    """Clear the dashboard's pending marker after an explicit successful restart."""
    db_path = core._RBAC_DB_PATH
    if not db_path:
        return
    with core._DB_LOCK, core._connect(db_path) as conn:
        core._set_setting(conn, 'modules_pending_restart', '0')
        core._set_setting(conn, 'modules_applied_revision', '')
        core._set_setting(conn, 'modules_recovery_status', 'clean')
        core._set_setting(conn, 'modules_recovery_journal', '')


def register_module_routes(app, runtime):
    db_path = runtime.db_path
    module_manifest_path = runtime.module_manifest_path

    def module_endpoint(fn=None, *, admin=False):
        if fn is None:
            return lambda endpoint: module_endpoint(endpoint, admin=admin)
        def wrapped(*args, **kwargs):
            denied = runtime.guard(admin=admin)
            if denied:
                _response, status = denied
                if admin and status == 403 and request.method != 'GET':
                    try:
                        runtime.audited(module_audit_action(), {'path': request.path,
                            'role': core.user_role(session.get('user', '')), 'result': 'denied'})
                    except Exception:
                        app.logger.exception('Failed to audit denied module mutation')
                message = 'Unauthorized' if status == 401 else 'Admin role required'
                return jsonify({'success': False, 'error': message,
                                'code': 'unauthorized' if status == 401 else 'admin_required',
                                'details': {}}), status
            try:
                return fn(*args, **kwargs)
            except _ModuleError as exc:
                audit_module_failure(exc)
                return _module_error_response(exc)
            except ValueError as exc:
                audit_module_failure(exc)
                return jsonify({'success': False, 'error': str(exc), 'code': 'invalid_request', 'details': {}}), 400
            except OSError:
                app.logger.exception('Module manifest write/read failed')
                audit_module_failure('write_failed')
                return jsonify({'success': False, 'error': 'Module manifest I/O failed', 'code': 'write_failed', 'details': {}}), 500
            except Exception as exc:
                app.logger.exception('Module endpoint failed: %s', request.path)
                audit_module_failure(exc)
                return jsonify({'success': False, 'error': 'Internal server error', 'code': 'internal_error', 'details': {}}), 500
        wrapped.__name__ = fn.__name__
        return wrapped

    def module_audit_action():
        path = request.path
        if path.endswith('/bulk'):
            return 'module.bulk'
        if '/presets/' in path and path.endswith('/apply'):
            return 'module.preset.apply'
        if path.endswith('/presets'):
            return 'module.preset.save'
        if path.endswith('/enable'):
            return 'module.enable'
        if path.endswith('/disable'):
            return 'module.disable'
        return 'module.mutation'

    def audit_module_failure(exc):
        if request.method != 'POST':
            return
        try:
            detail = {'path': request.path, 'result': 'rejected',
                      'error': str(exc)[:240]}
            if isinstance(exc, _ModuleError):
                detail['code'] = exc.code
                detail['details'] = exc.details
            runtime.audited(module_audit_action(), detail)
        except Exception:
            app.logger.exception('Failed to audit rejected module mutation')

    def read_module_manifest():
        try:
            with open(module_manifest_path, 'rb') as source:
                raw = source.read()
            manifest = json.loads(raw.decode('utf-8'))
        except FileNotFoundError:
            raise _ModuleError('Module manifest not found', 503, 'manifest_error', {'path': module_manifest_path})
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise _ModuleError('Module manifest is invalid JSON', 503, 'manifest_error', {'path': module_manifest_path})
        try:
            by_id = _validate_module_manifest(manifest)
        except _ModuleError as exc:
            if exc.code != 'dependency_cycle':
                exc.status = 503
            raise
        return manifest, by_id, raw, _module_revision(raw)

    def commit_module_flags(flags, action, action_detail):
        with _MODULE_LOCK:
            recovery_status, _journal = _module_recovery(db_path)
            if recovery_status != 'clean':
                raise _ModuleError('Module recovery requires administrator review', 503,
                                   'recovery_required', {'recovery': recovery_status})
            manifest, by_id, old_raw, old_revision = read_module_manifest()
            for module_id, enabled in flags.items():
                if not isinstance(module_id, str) or not _MODULE_ID_RE.fullmatch(module_id):
                    raise _ModuleError('Invalid module ID', 400, 'invalid_id', {'id': module_id})
                if module_id not in by_id:
                    raise _ModuleError('Unknown module ID', 404, 'module_not_found', {'id': module_id})
                if not isinstance(enabled, bool):
                    raise _ModuleError('enabled must be boolean', 400, 'invalid_request', {'id': module_id})
                if module_id == 'core' and not enabled:
                    raise _ModuleError('core cannot be disabled', 400, 'core_required', {'id': 'core'})
                if not enabled and not by_id[module_id].get('optional', False):
                    raise _ModuleError('Module is always enabled', 400, 'module_not_optional',
                                       {'id': module_id})
            proposed = json.loads(json.dumps(manifest))
            proposed_by_id = {item['id']: item for item in proposed['modules']}
            changed = []
            for module_id, enabled in flags.items():
                if proposed_by_id[module_id]['enabled'] != enabled:
                    proposed_by_id[module_id]['enabled'] = enabled
                    changed.append(module_id)
            next_by_id = _validate_module_manifest(proposed)
            for module_id, enabled in flags.items():
                if enabled:
                    for req in next_by_id[module_id]['requires']:
                        dependency = next_by_id[req['id']]
                        if not dependency['enabled']:
                            raise _ModuleError('Dependency is disabled; enable it explicitly first', 409,
                                 'dependency_missing', {'module': module_id, 'required': req['id']})
                        if not _module_range_matches(dependency['version'], req['version']):
                            raise _ModuleError('Dependency version does not satisfy range', 409,
                                'version_mismatch', {'module': module_id, 'required': req['id'],
                                                     'range': req['version'], 'found': dependency['version']})
                else:
                    dependents = [item['id'] for item in proposed['modules'] if item['enabled'] and
                                  any(req['id'] == module_id for req in item['requires'])]
                    if dependents:
                        raise _ModuleError('Enabled modules require this module', 409, 'required_by_enabled',
                                           {'module': module_id, 'dependents': dependents})
            _module_preflight(next_by_id)
            # Dashboard-only modules apply immediately; only modules with a
            # launch-time restart policy leave the server restart pending.
            server_restart_changed = [module_id for module_id in changed
                                      if by_id[module_id].get('restart_policy') != 'dashboard_reload']
            new_raw = (json.dumps(proposed, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
            new_revision = _module_revision(new_raw)
            if changed:
                journal = {'status': 'prepared', 'old_revision': old_revision,
                           'new_revision': new_revision, 'ids': changed,
                           'started_at': int(time.time()), 'actor': session.get('user', '')}
                with core._DB_LOCK, core._connect(db_path) as conn:
                    core._set_setting(conn, 'modules_recovery_status', 'prepared')
                    core._set_setting(conn, 'modules_recovery_journal', json.dumps(journal, separators=(',', ':')))
                try:
                    _module_atomic_write(module_manifest_path, new_raw.decode('utf-8'))
                    _module_write_runtime(module_manifest_path, proposed)
                except Exception:
                    try:
                        _module_atomic_write(module_manifest_path, old_raw.decode('utf-8'))
                        _module_write_runtime(module_manifest_path, manifest)
                    except Exception:
                        with core._DB_LOCK, core._connect(db_path) as conn:
                            core._set_setting(conn, 'modules_recovery_status', 'recovery_required')
                        raise _ModuleError('Module/runtime write failed and rollback needs review', 500,
                                           'recovery_required', {'manifest_revision': old_revision})
                    with core._DB_LOCK, core._connect(db_path) as conn:
                        core._set_setting(conn, 'modules_recovery_status', 'clean')
                        core._set_setting(conn, 'modules_recovery_journal', '')
                    raise
            try:
                with core._DB_LOCK, core._connect(db_path) as conn:
                    if changed:
                        if server_restart_changed:
                            core._set_setting(conn, 'modules_pending_restart', '1')
                            core._set_setting(conn, 'modules_applied_revision', old_revision)
                        core._set_setting(conn, 'modules_recovery_status', 'clean')
                        core._set_setting(conn, 'modules_recovery_journal', '')
                    core._audit(conn, session.get('user', ''), action, dict(action_detail, changed=changed,
                        old_revision=old_revision, revision=new_revision, result='committed'))
            except Exception:
                if changed:
                    try:
                        _module_atomic_write(module_manifest_path, old_raw.decode('utf-8'))
                        _module_write_runtime(module_manifest_path, manifest)
                    except Exception:
                        with core._DB_LOCK, core._connect(db_path) as conn:
                            core._set_setting(conn, 'modules_recovery_status', 'recovery_required')
                        raise _ModuleError('Module transaction rollback needs review', 500,
                                           'recovery_required', {'manifest_revision': old_revision})
                    with core._DB_LOCK, core._connect(db_path) as conn:
                        core._set_setting(conn, 'modules_recovery_status', 'clean')
                        core._set_setting(conn, 'modules_recovery_journal', '')
                raise
            pending_restart = _module_pending(db_path)
            return {'success': True, 'revision': new_revision if changed else old_revision,
                    'changed': changed, 'pending_restart': pending_restart,
                    'server_restart_required': pending_restart,
                    'client_bundle_changed': False, 'reconnect_required': False,
                    'modules': proposed['modules']}

    @app.get('/api/p0/modules')
    @module_endpoint
    def p0_modules():
        manifest, by_id, raw, revision = read_module_manifest()
        pending = _module_pending(db_path)
        modules = [_module_describe(manifest, by_id, item['id'], pending) for item in manifest['modules']]
        dependency_errors = []
        try:
            _module_preflight(by_id)
        except _ModuleError as exc:
            dependency_errors.append({'code': exc.code, 'error': str(exc), 'details': exc.details})
        return jsonify({'success': True, 'registry': manifest, 'modules': modules,
                        'flags': {item['id']: item['enabled'] for item in modules},
                        'health': 'pending_restart' if pending else ('degraded' if dependency_errors else 'ok'),
                        'health_errors': dependency_errors, 'revision': revision,
                        'pending_restart': pending})

    @app.get('/api/p0/modules/<module_id>')
    @module_endpoint
    def p0_module_detail(module_id):
        if not _MODULE_ID_RE.fullmatch(module_id):
            raise _ModuleError('Invalid module ID', 400, 'invalid_id', {'id': module_id})
        manifest, by_id, _raw, revision = read_module_manifest()
        if module_id not in by_id:
            raise _ModuleError('Unknown module ID', 404, 'module_not_found', {'id': module_id})
        module = _module_describe(manifest, by_id, module_id, _module_pending(db_path))
        return jsonify({'success': True, 'module': module, 'dependencies': module['requires'],
                        'dependents': module['dependents'], 'revision': revision})

    @app.post('/api/p0/modules/<module_id>/enable')
    @module_endpoint(admin=True)
    def p0_module_enable(module_id):
        result = commit_module_flags({module_id: True}, 'module.enable', {'ids': [module_id]})
        return jsonify(result)

    @app.post('/api/p0/modules/<module_id>/disable')
    @module_endpoint(admin=True)
    def p0_module_disable(module_id):
        result = commit_module_flags({module_id: False}, 'module.disable', {'ids': [module_id]})
        return jsonify(result)

    @app.post('/api/p0/modules/bulk')
    @module_endpoint(admin=True)
    def p0_modules_bulk():
        data = core._json_body()
        action = data.get('action')
        ids = data.get('ids')
        if action not in ('enable', 'disable') or not isinstance(ids, list) or not ids:
            raise _ModuleError('action and non-empty ids are required', 400, 'invalid_request')
        if len(ids) > 32 or any(not isinstance(item, str) for item in ids):
            raise _ModuleError('Invalid or duplicate module IDs', 400, 'invalid_request')
        if len(set(ids)) != len(ids):
            raise _ModuleError('Invalid or duplicate module IDs', 400, 'invalid_request')
        result = commit_module_flags({module_id: action == 'enable' for module_id in ids},
                                     'module.bulk', {'ids': ids, 'action': action})
        return jsonify(result)

    @app.get('/api/p0/modules/presets')
    @module_endpoint
    def p0_module_presets():
        with core._connect(db_path) as conn:
            presets = [dict(row) for row in conn.execute(
                'SELECT name,flags,updated_at,updated_by FROM module_presets ORDER BY name')]
        for preset in presets:
            preset['flags'] = json.loads(preset['flags'])
        return jsonify({'success': True, 'presets': presets})

    @app.post('/api/p0/modules/presets')
    @module_endpoint(admin=True)
    def p0_module_preset_save():
        data = core._json_body()
        name = data.get('name')
        flags = data.get('flags')
        if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 _-]{0,39}', name) or not isinstance(flags, dict):
            raise _ModuleError('Valid preset name and flags object are required', 400, 'invalid_request')
        manifest, by_id, _raw, _revision = read_module_manifest()
        if len(flags) > len(by_id):
            raise _ModuleError('Preset has too many module flags', 400, 'invalid_request')
        for module_id, enabled in flags.items():
            if (not isinstance(module_id, str) or not _MODULE_ID_RE.fullmatch(module_id)
                    or module_id not in by_id or not isinstance(enabled, bool)):
                raise _ModuleError('Preset contains invalid module flags', 400, 'invalid_request', {'id': module_id})
        if flags.get('core') is False:
            raise _ModuleError('core cannot be disabled', 400, 'core_required', {'id': 'core'})
        for module_id, enabled in flags.items():
            if not enabled and not by_id[module_id].get('optional', False):
                raise _ModuleError('Module is always enabled', 400, 'module_not_optional', {'id': module_id})
        try:
            with core._DB_LOCK, core._connect(db_path) as conn:
                conn.execute('''INSERT INTO module_presets(name,flags,updated_at,updated_by) VALUES(?,?,?,?)
                    ON CONFLICT(name) DO UPDATE SET flags=excluded.flags,updated_at=excluded.updated_at,updated_by=excluded.updated_by''',
                    (name, json.dumps(flags, separators=(',', ':')), int(time.time()), session['user']))
                core._audit(conn, session['user'], 'module.preset.save', {'name': name, 'ids': sorted(flags), 'result': 'saved'})
        except Exception:
            audit_module_failure('preset_save_failed')
            raise
        return jsonify({'success': True, 'name': name, 'flags': flags}), 201

    @app.post('/api/p0/modules/presets/<name>/apply')
    @module_endpoint(admin=True)
    def p0_module_preset_apply(name):
        with core._connect(db_path) as conn:
            row = conn.execute('SELECT flags FROM module_presets WHERE name=?', (name,)).fetchone()
        if not row:
            raise _ModuleError('Preset not found', 404, 'preset_not_found', {'name': name})
        flags = json.loads(row['flags'])
        if not isinstance(flags, dict):
            raise _ModuleError('Preset data is invalid', 422, 'preset_invalid', {'name': name})
        result = commit_module_flags(flags, 'module.preset.apply', {'name': name, 'ids': sorted(flags)})
        return jsonify(result)

    @app.get('/api/p0/modules/health')
    @module_endpoint
    def p0_modules_health():
        warnings = []
        try:
            manifest, by_id, _raw, revision = read_module_manifest()
            _module_preflight(by_id)
            status, errors = ('pending_restart' if _module_pending(db_path) else 'ok'), []
        except _ModuleError as exc:
            try:
                manifest, by_id, _raw, revision = read_module_manifest()
            except _ModuleError:
                revision = None
            status = 'degraded' if exc.code in ('dependency_missing', 'version_mismatch') else 'manifest_error'
            errors = [{'code': exc.code, 'error': str(exc), 'details': exc.details}]
        recovery, journal = _module_recovery(db_path)
        if recovery != 'clean':
            status = 'recovery_required'
        runtime_path = _module_runtime_path(module_manifest_path)
        runtime_missing = not os.path.isfile(runtime_path)
        if runtime_missing:
            warnings.append({'code': 'runtime_projection_missing',
                             'warning': 'modules.runtime отсутствует; сервер считает все модули включёнными.'})
        return jsonify({'success': True, 'status': status, 'revision': revision,
                        'schema_version': 1 if revision else None, 'errors': errors,
                        'warnings': warnings, 'runtime_projection_missing': runtime_missing,
                        'recovery': recovery, 'recovery_journal': journal,
                        'recovery_instruction': ('Проверьте revision manifest и последнюю audit-запись; новые переключения заблокированы.'
                            if recovery != 'clean' else '')})
