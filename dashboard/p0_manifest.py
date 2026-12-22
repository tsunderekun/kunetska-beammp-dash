"""P0 mod manifest scanning and hash cache."""
import hashlib
import json
import os
import threading
import zipfile


_MANIFEST_LOCK = threading.Lock()
_MANIFEST_CACHE = {'built_at': None, 'items': [], 'total_bytes': 0}
_MANIFEST_HASH_LOCK = threading.RLock()
_MANIFEST_HASH_CACHE = {}
_MANIFEST_HASH_CACHE_PATH = None
_MANIFEST_HASH_CACHE_LOADED = None


def _version_from_zip(path):
    try:
        with zipfile.ZipFile(path, 'r') as archive:
            candidates = [item for item in archive.infolist()
                          if not item.is_dir() and os.path.basename(item.filename).lower()
                          in ('mod_info.json', 'manifest.json', 'mod.json', 'info.json')]
            candidates.sort(key=lambda item: (os.path.basename(item.filename).lower() != 'mod_info.json', item.filename))
            for info in candidates[:20]:
                if info.file_size > 1024 * 1024:
                    continue
                try:
                    meta = json.loads(archive.read(info).decode('utf-8'))
                except (UnicodeDecodeError, json.JSONDecodeError, OSError):
                    continue
                if isinstance(meta, dict) and isinstance(meta.get('version'), (str, int, float)):
                    return str(meta['version'])
    except (OSError, zipfile.BadZipFile):
        pass
    return None


def _zip_sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as source:
        for chunk in iter(lambda: source.read(262144), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _manifest_hash_cache_path():
    return os.environ.get('KUNETSKA_MANIFEST_CACHE') or _MANIFEST_HASH_CACHE_PATH


def _load_hash_cache(path):
    if not path:
        return {}
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            data = json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError):
        return {}
    files = data.get('files') if isinstance(data, dict) else None
    return files if isinstance(files, dict) else {}


def _save_hash_cache(path, files):
    if not path:
        return
    try:
        directory = os.path.dirname(path)
        if directory and not os.path.isdir(directory):
            return
        temporary = path + '.tmp'
        with open(temporary, 'w', encoding='utf-8') as handle:
            json.dump({'version': 1, 'files': files}, handle, ensure_ascii=False,
                      separators=(',', ':'))
        os.replace(temporary, path)
    except OSError:
        pass


def _scan_manifest(beammp_dir):
    # Hashing every mod archive is slow (2+ GB of zips can take longer than
    # the HTTP timeout), so SHA-256 and zip metadata are cached by size and
    # mtime. The cache persists across dashboard restarts next to the DB.
    cache_path = _manifest_hash_cache_path()
    with _MANIFEST_HASH_LOCK:
        global _MANIFEST_HASH_CACHE, _MANIFEST_HASH_CACHE_LOADED
        if _MANIFEST_HASH_CACHE_LOADED != cache_path:
            _MANIFEST_HASH_CACHE = _load_hash_cache(cache_path)
            _MANIFEST_HASH_CACHE_LOADED = cache_path
        cache = _MANIFEST_HASH_CACHE
        items = []
        seen = set()
        dirty = False
        for dirname, status in (('Client', 'active'), ('Client_Disabled', 'disabled')):
            directory = os.path.join(beammp_dir, 'Resources', dirname)
            try:
                names = sorted(os.listdir(directory))
            except OSError:
                continue
            for name in names:
                if not name.lower().endswith('.zip'):
                    continue
                path = os.path.join(directory, name)
                if not os.path.isfile(path):
                    continue
                rel_path = 'Resources/%s/%s' % (dirname, name)
                try:
                    stat = os.stat(path)
                    mtime_ns = getattr(stat, 'st_mtime_ns', int(stat.st_mtime * 1000000000))
                    cached = cache.get(rel_path)
                    if (isinstance(cached, dict) and cached.get('size') == stat.st_size
                            and cached.get('mtime_ns') == mtime_ns and cached.get('sha256')):
                        sha256 = cached['sha256']
                        version = cached.get('version')
                    else:
                        sha256 = _zip_sha256(path)
                        version = _version_from_zip(path)
                        cache[rel_path] = {'size': stat.st_size, 'mtime_ns': mtime_ns,
                                           'sha256': sha256, 'version': version}
                        dirty = True
                    seen.add(rel_path)
                    items.append({'name': name, 'path': os.path.relpath(path, beammp_dir).replace('\\', '/'),
                                  'size': stat.st_size, 'mtime': stat.st_mtime,
                                  'sha256': sha256, 'status': status, 'version': version})
                except OSError:
                    continue
        stale = [key for key in cache if key not in seen]
        if stale:
            for key in stale:
                cache.pop(key, None)
            dirty = True
        if dirty and cache_path:
            _save_hash_cache(cache_path, cache)
    return items, sum(item['size'] for item in items)
