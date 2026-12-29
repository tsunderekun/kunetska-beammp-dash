"""Bounded local mod metadata and explicitly requested release checks."""
import json
import os
import re
import time
import zipfile
from datetime import datetime, timezone

try:
    from . import proxy
except ImportError:
    import proxy

_proxy = proxy

MAX_INFO_BYTES = 256 * 1024
CACHE_SECONDS = 6 * 60 * 60
DEFAULT_REPO = 'tsunderekun/kunetska-beammp-dash'


def _short(value):
    return '' if value is None else str(value)[:80]


def extract_info(zf):
    empty = {'version': '', 'author': '', 'title': ''}
    try:
        candidates = []
        for info in zf.infolist():
            parts = info.filename.split('/')
            if info.is_dir() or any(part in ('', '.', '..') for part in parts):
                continue
            low = [part.lower() for part in parts]
            rank = (0 if low == ['info.json'] else
                    1 if low == ['mod_info', 'info.json'] else
                    2 if len(low) == 3 and low[0] == 'vehicles' and low[2] == 'info.json' else
                    3 if len(low) == 3 and low[0] == 'levels' and low[2] == 'info.json' else None)
            if rank is not None:
                candidates.append((rank, info.filename.lower(), info))
        if not candidates:
            return empty
        info = min(candidates, key=lambda item: item[:2])[2]
        if info.file_size > MAX_INFO_BYTES:
            return empty
        with zf.open(info) as member:
            raw = member.read(MAX_INFO_BYTES + 1)
        if len(raw) > MAX_INFO_BYTES:
            return empty
        data = json.loads(raw.decode('utf-8-sig'))
        if not isinstance(data, dict):
            return empty
        return {'version': _short(data.get('version', data.get('Version'))),
                'author': _short(data.get('author', data.get('Authors'))),
                'title': _short(data.get('name', data.get('Name')))}
    except Exception:
        return empty


def read_zip_info(path):
    try:
        with zipfile.ZipFile(path) as zf:
            return extract_info(zf)
    except Exception:
        return {'version': '', 'author': '', 'title': ''}


def bundle_version(server_mods_dir):
    try:
        with open(os.path.join(server_mods_dir, 'KunetskaEvents', 'modules.json'), encoding='utf-8') as f:
            value = json.load(f).get('bundle_version')
        return value if isinstance(value, str) and len(value) <= 80 else ''
    except (OSError, ValueError, AttributeError):
        return ''


def parse_version(value):
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r'v?(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', value)
    return tuple(map(int, match.groups())) if match else None


def version_mismatch(archive_version, bundle_version):
    """Return True only when both versions are explicit and differ."""
    archive = archive_version.strip() if isinstance(archive_version, str) else ''
    bundle = bundle_version.strip() if isinstance(bundle_version, str) else ''
    if not archive or not bundle:
        return False
    archive_parsed, bundle_parsed = parse_version(archive), parse_version(bundle)
    if archive_parsed is not None and bundle_parsed is not None:
        return archive_parsed != bundle_parsed
    return archive != bundle


def check_updates(local, cache_path, refresh=False, proxy=''):
    now = time.time()
    result = None
    if not refresh:
        try:
            with open(cache_path, encoding='utf-8') as f:
                cached = json.load(f)
            if (isinstance(cached, dict) and cached.get('source') == DEFAULT_REPO
                    and isinstance(cached.get('timestamp'), (int, float))
                    and 0 <= now - cached['timestamp'] < CACHE_SECONDS
                    and isinstance(cached.get('latest'), str)
                    and isinstance(cached.get('checked_at'), str)):
                result = cached
        except (OSError, ValueError, TypeError):
            pass
    if result is None:
        checked_at = datetime.fromtimestamp(now, timezone.utc).isoformat()
        try:
            status, _, body = _proxy.request(
                'https://api.github.com/repos/' + DEFAULT_REPO + '/releases/latest',
                headers={'User-Agent': 'KunetskaBeamMPDashboard', 'Accept': 'application/vnd.github+json'},
                timeout=5, proxy=proxy)
            if status != 200 or len(body) > MAX_INFO_BYTES:
                raise ValueError('unavailable release')
            payload = json.loads(body.decode('utf-8'))
            latest = payload.get('tag_name')
            if not isinstance(latest, str) or not latest or len(latest) > 80:
                raise ValueError('invalid release tag')
            result = {'latest': latest, 'checked_at': checked_at, 'source': DEFAULT_REPO, 'timestamp': now}
            try:
                os.makedirs(os.path.dirname(cache_path), exist_ok=True)
                with open(cache_path, 'w', encoding='utf-8') as f:
                    json.dump(result, f)
            except OSError:
                pass
        except Exception:
            return {'success': True, 'local': local, 'latest': None, 'update_available': False,
                    'source': DEFAULT_REPO, 'checked_at': checked_at, 'error': 'unavailable'}
    local_ver, latest_ver = parse_version(local), parse_version(result['latest'])
    return {'success': True, 'local': local, 'latest': result['latest'],
            'update_available': bool(local_ver and latest_ver and latest_ver > local_ver),
            'source': DEFAULT_REPO, 'checked_at': result['checked_at']}
