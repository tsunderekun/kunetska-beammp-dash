"""Optional race-music module: local audio library API and client zip builder.

The core panel works without this file. Set KUNETSKA_AUDIO=0 to disable it
while the file is still installed; /api/audio/* then returns 404.
"""
import os

from flask import Blueprint, jsonify, request, session

try:
    from .audio_store import AudioError, AudioStore
except ImportError:
    from audio_store import AudioError, AudioStore

ENV_FLAG = 'KUNETSKA_AUDIO'
_ENV_FLAGS = (ENV_FLAG, 'KUNETSKA_AUDIO_MODULE')
_DISABLED_VALUES = frozenset({'0', 'false', 'off', 'no'})


def audio_module_enabled(environ=None):
    """True unless KUNETSKA_AUDIO (or the legacy alias) is set to a false value."""
    environ = os.environ if environ is None else environ
    for flag in _ENV_FLAGS:
        if flag in environ:
            return str(environ.get(flag, '')).strip().lower() not in _DISABLED_VALUES
    return True


def _audio_error(exc):
    return jsonify({'success': False, 'error': str(exc), 'code': exc.code}), exc.status


def _audio_json():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise AudioError('Expected a JSON object', 'invalid_request')
    return data


def register_audio_module(app, dashboard_dir, mods_dir, role_allows,
                          begin_interactive_restart, cancel_server_restart, as_bool):
    """Register the /api/audio blueprint on ``app`` and return it."""
    store = AudioStore(os.path.join(dashboard_dir, 'data', 'audio'), mods_dir)
    bp = Blueprint('audio', __name__, url_prefix='/api/audio')

    def audio_admin():
        if not role_allows('admin'):
            raise AudioError('Admin role required', 'forbidden', 403)

    def audio_schedule(value):
        """Reserve the shared countdown for an interactive audio mutation."""
        if not as_bool(value):
            return None, None
        return begin_interactive_restart('restart')

    @bp.before_request
    def audio_guard():
        if not session.get('user'):
            return jsonify({'success': False, 'error': 'Unauthorized',
                            'code': 'unauthorized'}), 401
        if request.method != 'GET' and not role_allows('operator'):
            return jsonify({'success': False, 'error': 'Operator or admin role required',
                            'code': 'forbidden'}), 403
        return None

    @bp.route('/tracks', methods=['GET', 'POST'])
    def api_audio_tracks():
        try:
            if request.method == 'GET':
                return jsonify(success=True, **store.list())
            upload = request.files.get('file')
            if upload is None or not upload.filename:
                raise AudioError('File is required', 'missing_file')
            scheduled, conflict = audio_schedule(request.form.get('restart'))
            if conflict:
                return conflict
            try:
                record, result = store.add(upload.stream, upload.filename, request.form.get('target'),
                                           request.form.get('title', ''),
                                           as_bool(request.form.get('replace')))
            except Exception:
                if scheduled:
                    cancel_server_restart(scheduled.get('token'))
                raise
            return jsonify(success=True, track=record, empty=result['empty'],
                           restart_required=result['changed'], restart=scheduled)
        except AudioError as exc:
            return _audio_error(exc)

    @bp.post('/tracks/delete')
    def api_audio_delete():
        try:
            audio_admin()
            data = _audio_json()
            scheduled, conflict = audio_schedule(data.get('restart'))
            if conflict:
                return conflict
            try:
                result = store.delete(data.get('id'))
            except Exception:
                if scheduled:
                    cancel_server_restart(scheduled.get('token'))
                raise
            return jsonify(success=True, empty=result['empty'], restart=scheduled)
        except AudioError as exc:
            return _audio_error(exc)

    @bp.post('/library/rebuild')
    def api_audio_rebuild():
        try:
            data = _audio_json() if request.data else {}
            scheduled, conflict = audio_schedule(data.get('restart'))
            if conflict:
                return conflict
            try:
                result = store.rebuild()
            except Exception:
                if scheduled:
                    cancel_server_restart(scheduled.get('token'))
                raise
            return jsonify(success=True, empty=result['empty'], zip=result['zip'],
                           restart_required=result['changed'], restart=scheduled)
        except AudioError as exc:
            return _audio_error(exc)

    @bp.post('/library/clear')
    def api_audio_clear():
        try:
            audio_admin()
            data = _audio_json()
            if data.get('confirm') != 'clear':
                raise AudioError('Confirmation must be clear', 'confirmation_required')
            scheduled, conflict = audio_schedule(data.get('restart'))
            if conflict:
                return conflict
            try:
                result = store.clear()
            except Exception:
                if scheduled:
                    cancel_server_restart(scheduled.get('token'))
                raise
            return jsonify(success=True, empty=result['empty'], restart=scheduled)
        except AudioError as exc:
            return _audio_error(exc)

    app.register_blueprint(bp)
    return bp
