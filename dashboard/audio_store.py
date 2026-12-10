"""Local audio library and its separately built client archive."""
import hashlib
import json
import os
import re
import secrets
import tempfile
import threading
import zipfile
from datetime import datetime, timezone

MAX_FILE_BYTES = 60 * 1024 * 1024
MAX_TOTAL_BYTES = 400 * 1024 * 1024
TARGETS = ('race', 'night', 'dynasty', 'mystery')
_LOCK = threading.RLock()


class AudioError(Exception):
    def __init__(self, message, code, status=400):
        super().__init__(message)
        self.code, self.status = code, status


def size_str(size):
    for unit in ('B', 'KB', 'MB', 'GB'):
        if size < 1024 or unit == 'GB':
            return '%s %s' % (str(size) if unit == 'B' else '%.1f' % size, unit)
        size /= 1024


class AudioStore:
    def __init__(self, data_dir, client_dir):
        self.data_dir = os.path.abspath(data_dir)
        self.files_dir = os.path.join(self.data_dir, 'files')
        self.manifest = os.path.join(self.data_dir, 'manifest.json')
        self.client_dir = client_dir
        self.zip_path = os.path.join(client_dir, 'KunetskaMusic.zip')

    def _path(self, record):
        ident, ext, name = record.get('id'), record.get('ext'), record.get('stored_name')
        if not isinstance(ident, str) or not re.fullmatch(r'[a-f0-9]{32}', ident):
            return None
        if ext not in ('ogg', 'mp3', 'wav') or name != ident + '.' + ext:
            return None
        root = os.path.realpath(self.files_dir)
        if os.path.islink(self.files_dir) or os.path.commonpath((os.path.realpath(self.data_dir), root)) != os.path.realpath(self.data_dir):
            return None
        path = os.path.realpath(os.path.join(root, name))
        if os.path.commonpath((os.path.realpath(self.data_dir), path)) != os.path.realpath(self.data_dir):
            return None
        if os.path.dirname(path) != root or os.path.islink(os.path.join(root, name)):
            return None
        return path

    def _load(self):
        try:
            with open(self.manifest, encoding='utf-8') as f:
                records = json.load(f)
        except FileNotFoundError:
            return []
        if not isinstance(records, list):
            raise AudioError('Invalid audio manifest', 'invalid_manifest', 500)
        valid, ids, singular = [], set(), set()
        for record in records:
            if not isinstance(record, dict):
                continue
            target = record.get('target')
            if target not in TARGETS or (record.get('ext') == 'wav' and target != 'race'):
                continue
            path = self._path(record)
            if not path or not os.path.isfile(path) or record['id'] in ids or (target != 'race' and target in singular):
                continue
            if not isinstance(record.get('added_at'), str):
                continue
            record = dict(record, size=os.path.getsize(path))
            ids.add(record['id'])
            singular.add(target)
            valid.append(record)
        return valid

    def _save(self, tracks):
        os.makedirs(self.data_dir, exist_ok=True)
        fd, temp = tempfile.mkstemp(dir=self.data_dir, prefix='.manifest-')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump(tracks, f, ensure_ascii=False, indent=2)
            os.replace(temp, self.manifest)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)

    def zip_info(self):
        exists = os.path.isfile(self.zip_path)
        size = os.path.getsize(self.zip_path) if exists else 0
        return {'exists': exists, 'size': size, 'size_str': size_str(size)}

    def list(self):
        with _LOCK:
            tracks = self._load()
            total = sum(t['size'] for t in tracks)
            return {'tracks': [{k: v for k, v in t.items() if k != 'stored_name'} for t in tracks],
                    'totals': {'count': len(tracks), 'bytes': total, 'size_str': size_str(total)},
                    'zip': self.zip_info(),
                    'targets': {target: {'count': sum(t['target'] == target for t in tracks)} for target in TARGETS},
                    'max_file_bytes': MAX_FILE_BYTES, 'max_total_bytes': MAX_TOTAL_BYTES}

    def rebuild(self):
        with _LOCK:
            tracks = sorted(self._load(), key=lambda t: (t.get('order', 0), t['added_at'], t['id']))
            if not tracks:
                changed = os.path.exists(self.zip_path)
                if changed:
                    os.unlink(self.zip_path)
                return {'empty': True, 'changed': changed, 'zip': self.zip_info()}
            os.makedirs(self.client_dir, exist_ok=True)
            fd, temp = tempfile.mkstemp(dir=self.client_dir, prefix='.music-', suffix='.zip')
            os.close(fd)
            try:
                with zipfile.ZipFile(temp, 'w', compression=zipfile.ZIP_STORED) as archive:
                    number = 0
                    for track in tracks:
                        if track['target'] == 'race':
                            number += 1
                            name = 'art/sound/race/race_%02d.%s' % (number, track['ext'])
                        else:
                            name = 'art/sound/ke_%s.%s' % (track['target'], track['ext'])
                        # Fixed metadata makes rebuilds byte-for-byte reproducible.
                        info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
                        with archive.open(info, 'w') as dest, open(self._path(track), 'rb') as source:
                            while True:
                                chunk = source.read(1024 * 1024)
                                if not chunk:
                                    break
                                dest.write(chunk)
                def digest(path):
                    h = hashlib.sha256()
                    with open(path, 'rb') as f:
                        for chunk in iter(lambda: f.read(1024 * 1024), b''):
                            h.update(chunk)
                    return h.digest()
                changed = not os.path.isfile(self.zip_path) or digest(temp) != digest(self.zip_path)
                if changed:
                    os.replace(temp, self.zip_path)
                return {'empty': False, 'changed': changed, 'zip': self.zip_info()}
            finally:
                if os.path.exists(temp):
                    os.unlink(temp)

    def add(self, stream, filename, target, title='', replace=False):
        with _LOCK:
            if target not in TARGETS:
                raise AudioError('Invalid target', 'invalid_target')
            original = os.path.basename(str(filename or '').replace('\\', '/'))[:180]
            ext = os.path.splitext(original)[1].lower().lstrip('.')
            # The client only scans OGG and MP3. Accepting WAV here would look
            # fine in the panel and then play nothing in game.
            if ext not in ('ogg', 'mp3'):
                raise AudioError('Unsupported audio extension for target', 'invalid_extension')
            tracks = self._load()
            old = [t for t in tracks if target != 'race' and t['target'] == target]
            if old and not replace:
                raise AudioError('Target already has a track', 'target_exists', 409)
            retained = [t for t in tracks if t not in old]
            available = MAX_TOTAL_BYTES - sum(t['size'] for t in retained)
            ident = secrets.token_hex(16)
            os.makedirs(self.files_dir, exist_ok=True)
            path = os.path.join(self.files_dir, ident + '.' + ext)
            size = 0
            try:
                with open(path, 'xb') as dest:
                    while True:
                        chunk = stream.read(1024 * 1024)
                        if not chunk:
                            break
                        size += len(chunk)
                        if size > MAX_FILE_BYTES:
                            raise AudioError('File exceeds 60 MB limit', 'file_too_large')
                        if size > available:
                            raise AudioError('Library exceeds 400 MB limit', 'library_too_large')
                        dest.write(chunk)
                record = {'id': ident, 'title': (str(title or '').strip() or os.path.splitext(original)[0])[:120],
                          'target': target, 'stored_name': ident + '.' + ext, 'original_name': original,
                          'ext': ext, 'size': size, 'added_at': datetime.now(timezone.utc).isoformat(),
                          'order': max((t.get('order', 0) for t in tracks), default=0) + 1}
                self._save(retained + [record])
            except Exception:
                if os.path.exists(path):
                    os.unlink(path)
                raise
            for track in old:
                os.unlink(self._path(track))
            result = self.rebuild()
            return {k: v for k, v in record.items() if k != 'stored_name'}, result

    def delete(self, ident):
        with _LOCK:
            tracks = self._load()
            match = next((t for t in tracks if t['id'] == ident), None)
            if not match:
                raise AudioError('Track not found', 'not_found', 404)
            self._save([t for t in tracks if t is not match])
            os.unlink(self._path(match))
            return self.rebuild()

    def clear(self):
        with _LOCK:
            tracks = self._load()
            self._save([])
            for track in tracks:
                os.unlink(self._path(track))
            if os.path.isdir(self.files_dir) and not os.path.islink(self.files_dir):
                for name in os.listdir(self.files_dir):
                    path = os.path.join(self.files_dir, name)
                    if os.path.isfile(path) or os.path.islink(path):
                        os.unlink(path)
            return self.rebuild()
