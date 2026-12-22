"""In-game map vote request consumer and background watcher."""
import os
import re
import sys
import json
import math
import time
import hashlib
import secrets
import threading
import subprocess
import shutil
import zipfile
import tempfile
from datetime import datetime, timedelta
from email.utils import formatdate
from urllib.parse import urlparse, urlencode
from flask import (Flask, render_template, request, jsonify, send_from_directory,
                   Response, session, redirect, url_for)


class _RouteRegistry:
    """Collect @app.route rules at import time; register() binds them to Flask."""

    def __init__(self):
        self.rules = []

    def route(self, rule, **options):
        def decorator(view):
            self.rules.append((rule, options, view))
            return view
        return decorator

    def get(self, rule, **options):
        return self.route(rule, methods=['GET'], **options)


app = _RouteRegistry()
_dep = None

# ----------------- IN-GAME MAP VOTE (KunetskaEvents -> dashboard) ----------------- #
# The server plugin writes map_request.json after a unanimous map vote.  The
# dashboard consumes it atomically, re-validates everything and reuses the
# regular map-change path (TOML, 30s countdown, finish reset, winter sync).
def _map_vote_request_path():
    return _dep._events_runtime_path('map_request.json', 'map_request.json')


def _map_vote_result_path():
    return _dep._events_runtime_path('map_request_result.json', 'map_request_result.json')


def _map_vote_text(value, limit=80):
    if value is None:
        text = ''
    else:
        text = str(value)
    text = re.sub(r'[\x00-\x1f\x7f]+', ' ', text)
    text = re.sub(r'\s+', ' ', text).strip()
    return text[:limit]


def _map_vote_audit(action, detail):
    try:
        _dep.audit_action('map_vote', action, detail)
    except Exception:
        try:
            _dep.app.logger.warning('map vote audit failed: %s', action, exc_info=True)
        except Exception:
            pass


def _map_vote_write_result(request_id, status, reason='', map_path='', created=0):
    """Atomically publish the outcome of a map request for the server plugin.

    The plugin polls runtime/map_request_result.json after writing
    map_request.json and only announces success when id/created match.
    """
    payload = {
        'id': _map_vote_text(request_id, 64),
        'status': _map_vote_text(status, 32),
        'reason': _map_vote_text(reason, 120),
        'map': _map_vote_text(map_path, 200),
        'created': _dep._safe_int(created, 0, 0, 4102444800),
    }
    try:
        path = _map_vote_result_path()
        _dep._atomic_write_text(
            path, json.dumps(payload, ensure_ascii=False, separators=(',', ':')))
        return True
    except Exception:
        try:
            _dep.app.logger.warning('map vote result write failed', exc_info=True)
        except Exception:
            pass
        return False


def _map_vote_raw_field(raw, pattern):
    if not isinstance(raw, str):
        return ''
    match = re.search(pattern, raw)
    return match.group(1) if match else ''


def _consume_map_vote_request(request_path):
    """Atomically take map_request.json; returns parsed dict or an error code."""
    processing = request_path + '.processing'
    try:
        os.replace(request_path, processing)
    except FileNotFoundError:
        return None
    except OSError as exc:
        try:
            _dep.app.logger.warning('map vote request could not be consumed: %s', exc)
        except Exception:
            pass
        return None
    raw = None
    try:
        try:
            with open(processing, 'r', encoding='utf-8', errors='replace') as handle:
                raw = handle.read(65536)
        except OSError as exc:
            try:
                _dep.app.logger.warning('map vote request unreadable: %s', exc)
            except Exception:
                pass
            return {'error': 'unreadable', 'raw': None}
    finally:
        try:
            os.remove(processing)
        except OSError:
            pass
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return {'error': 'invalid_json', 'raw': raw}
    if not isinstance(data, dict):
        return {'error': 'invalid_json', 'raw': raw}
    return {'data': data}


_MAP_VOTE_REQUEST_MAX_AGE_SECONDS = 60


def process_map_vote_request(request_path=None):
    """Process at most one pending map_request.json.  Safe to call in tests.

    Returns ``None`` when there is no request, otherwise a small status dict:
    ``changed``, ``skipped`` or ``rejected`` (with a ``reason``).
    """
    if request_path is None:
        request_path = _map_vote_request_path()
    consumed = _consume_map_vote_request(request_path)
    if consumed is None:
        return None
    if 'error' in consumed:
        reason = consumed['error']
        raw = consumed.get('raw')
        raw_id = _map_vote_text(_map_vote_raw_field(
            raw, r'"id"\s*:\s*"([^"]{1,64})"'), 64)
        raw_created = _dep._safe_int(_map_vote_raw_field(
            raw, r'"created"\s*:\s*(\d+)'), 0, 0, 4102444800)
        try:
            _dep.app.logger.warning('map vote request rejected: %s', reason)
        except Exception:
            pass
        _map_vote_audit('map.vote_rejected', {'reason': reason})
        _dep._map_vote_write_result(raw_id, 'rejected', reason, '', raw_created)
        return {'status': 'rejected', 'reason': reason}

    data = consumed['data']
    request_id = _map_vote_text(data.get('id'), 64)
    proposer = _map_vote_text(data.get('proposer'), 80)
    vote_name = _map_vote_text(data.get('name'), 120)
    yes = _dep._safe_int(data.get('yes'), 0, 0, 10000)
    total = _dep._safe_int(data.get('total'), 0, 0, 10000)
    raw_created = data.get('created')
    created = _dep._safe_int(raw_created, 0, 0, 4102444800)
    audit_base = {
        'id': request_id,
        'proposer': proposer,
        'name': vote_name,
        'yes': yes,
        'total': total,
        'created': created,
    }

    raw_map_value = data.get('map')
    result_map = raw_map_value if isinstance(raw_map_value, str) else ''

    def reject(reason, message=None):
        try:
            _dep.app.logger.warning('map vote request rejected (%s): %s', reason, message or '')
        except Exception:
            pass
        detail = dict(audit_base, reason=reason)
        _map_vote_audit('map.vote_rejected', detail)
        _dep._map_vote_write_result(request_id, 'rejected', reason, result_map, created)
        return {'status': 'rejected', 'reason': reason}

    if (raw_created is None or isinstance(raw_created, bool)
            or (isinstance(raw_created, str) and not raw_created.strip())
            or (isinstance(raw_created, (int, float)) and raw_created <= 0)
            or created <= 0):
        return reject('invalid_created', 'invalid or missing created timestamp')
    now = int(time.time())
    if created > now + _MAP_VOTE_REQUEST_MAX_AGE_SECONDS:
        return reject('invalid_created', 'created timestamp is in the future')
    age = now - created
    if age > _MAP_VOTE_REQUEST_MAX_AGE_SECONDS:
        return reject('stale_request', 'created %d seconds ago (limit %d)' % (
            age, _MAP_VOTE_REQUEST_MAX_AGE_SECONDS))

    raw_map = data.get('map')
    if not isinstance(raw_map, str) or not _dep._is_safe_map_path(raw_map):
        return reject('invalid_map_path', 'unsafe map path')
    map_path = raw_map.strip()
    try:
        known = _dep._known_enabled_map_paths()
    except Exception:
        known = set()
    if map_path not in known:
        return reject('unknown_map', map_path)
    try:
        current_map = str(_dep.get_server_config().get('Map', '') or '').strip()
    except Exception:
        current_map = ''
    if map_path == current_map:
        try:
            _dep.app.logger.info('map vote request skipped: map is already active (%s)', map_path)
        except Exception:
            pass
        detail = dict(audit_base, map=map_path, reason='same_map')
        _map_vote_audit('map.vote_skipped', detail)
        _dep._map_vote_write_result(request_id, 'skipped', 'same_map', map_path, created)
        return {'status': 'skipped', 'reason': 'same_map'}

    try:
        with _dep.app.app_context():
            result = _dep.apply_map_change(map_path, restart=True, reason='map')
    except Exception:
        try:
            _dep.app.logger.exception('map vote request failed while applying map change')
        except Exception:
            pass
        _map_vote_audit('map.vote_rejected',
                        dict(audit_base, map=map_path, reason='apply_failed'))
        _dep._map_vote_write_result(request_id, 'rejected', 'apply_failed', map_path, created)
        return {'status': 'rejected', 'reason': 'apply_failed'}

    if result.get('ok'):
        scheduled = result.get('restart') or {}
        detail = dict(
            audit_base,
            map=map_path,
            previous_map=result.get('previous_map') or '',
            finish_cleared=bool(result.get('finish_cleared')),
            restart_token=scheduled.get('token') if isinstance(scheduled, dict) else None,
        )
        _map_vote_audit('map.vote_change', detail)
        _dep._map_vote_write_result(request_id, 'changed', '', map_path, created)
        try:
            _dep.app.logger.info('map vote changed map to %s (id=%s)', map_path, request_id)
        except Exception:
            pass
        return {
            'status': 'changed',
            'map': map_path,
            'finish_cleared': bool(result.get('finish_cleared')),
            'restart': result.get('restart'),
        }
    if result.get('stage') == 'conflict':
        return reject('restart_scheduled', 'another restart is already scheduled')
    return reject('toml_write_failed', result.get('error') or '')


def _map_vote_watch():
    try:
        _dep.write_map_options()
    except Exception:
        try:
            _dep.app.logger.warning('initial map options write failed', exc_info=True)
        except Exception:
            pass
    try:
        _dep.write_vehicle_classes()
    except Exception:
        try:
            _dep.app.logger.warning('initial vehicle classes write failed', exc_info=True)
        except Exception:
            pass
    # Capture the production runtime/database once: tests patch the module
    # globals with temporary directories and must not race the background
    # watcher.
    watch_runtime = _dep._track_runtime_dir()
    try:
        watch_db = _dep._track_db_path()
    except Exception:
        watch_db = ''
    while True:
        try:
            _dep.process_map_vote_request()
        except Exception:
            try:
                _dep.app.logger.exception('map vote watcher iteration failed')
            except Exception:
                pass
        if _dep._TRACK_WATCH_ENABLED and watch_db:
            try:
                _dep._track_watch_tick(runtime_dir=watch_runtime, db_path=watch_db)
            except Exception:
                try:
                    _dep.app.logger.exception('track watcher iteration failed')
                except Exception:
                    pass
        time.sleep(1)


_map_vote_watch_lock = threading.Lock()
_map_vote_watch_thread = None


def _start_map_vote_watcher():
    global _map_vote_watch_thread
    with _map_vote_watch_lock:
        if _map_vote_watch_thread is not None and _map_vote_watch_thread.is_alive():
            return False
        try:
            existing_threads = list(threading.enumerate() or [])
        except Exception:
            existing_threads = []
        for existing in existing_threads:
            try:
                if (getattr(existing, 'name', '') == 'map-vote-watcher'
                        and existing.is_alive()):
                    _map_vote_watch_thread = existing
                    return False
            except Exception:
                continue
        thread = threading.Thread(
            target=_map_vote_watch, daemon=True, name='map-vote-watcher')
        _map_vote_watch_thread = thread
        thread.start()
        return True


def register(flask_app, deps):
    global _dep
    _dep = deps
    for rule, options, view in app.rules:
        flask_app.add_url_rule(rule, endpoint=view.__name__, view_func=view, **options)
