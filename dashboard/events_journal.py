"""Crash-safe reader for the KunetskaEvents NDJSON journal.

The server rotates ``events.ndjson`` when it exceeds 8 MB.  New plugins rename
the full file to a unique ``events.ndjson.<epoch>-<seq>`` generation and never
overwrite or delete an older generation; the legacy ``events.ndjson.1`` is
still read (oldest first) so upgrades do not lose its unread tail.

History keeps a persistent byte cursor in SQLite settings (file name + offset +
stat identity), so a rotation is followed by inode identity or by the newest
generation and the old file is drained before the new one.  Notifications use
an in-memory cursor owned by ``JournalNotifications``: on start it initialises
at the end of the newest file (so old events are not re-notified) while scanning
existing records only to restore race context across a dashboard restart.

``pump`` is the single entry point guarded by one module lock; it advances both
cursors and removes generations that both sides have passed.  It is called on
P0 requests (through ``p0_history._ingest``) and periodically by the dashboard
watcher thread.
"""
import hashlib
import json
import os
import re
import threading

_JOURNAL_LOCK = threading.RLock()
_ROTATION_RE = re.compile(r'^(\d+)-(\d+)$')
_NOTIFY_STATES = {}

_INCIDENT_KINDS = ('contact', 'reset', 'dq', 'cut', 'drag', 'incident')


def _journal_key(name, base):
    if name == base:
        return (2, 0, 0)
    if name == base + '.1':
        return (0, 0, 0)
    if name.startswith(base + '.'):
        match = _ROTATION_RE.match(name[len(base) + 1:])
        if match:
            return (1, int(match.group(1)), int(match.group(2)))
    return None


def _stat_identity(stat):
    # On all supported Python builds st_ino is non-zero where the OS exposes a
    # stable file index; treat a zero inode as "no identity" instead of letting
    # every file collide as 0:0.
    if not getattr(stat, 'st_ino', 0):
        return ''
    return '%s:%s' % (stat.st_dev, stat.st_ino)


def journal_files(events_path):
    """Existing journal files in chronological order (oldest -> newest)."""
    absolute = os.path.abspath(events_path)
    directory = os.path.dirname(absolute) or '.'
    base = os.path.basename(absolute)
    prefix = base + '.'
    records = []
    try:
        names = os.listdir(directory)
    except OSError:
        return records
    for name in names:
        key = _journal_key(name, base)
        if key is None:
            continue
        path = os.path.join(directory, name)
        try:
            if not os.path.isfile(path):
                continue
            stat = os.stat(path)
        except OSError:
            continue
        kind = 'current' if key[0] == 2 else ('legacy' if key[0] == 0 else 'rotation')
        records.append({
            'path': path,
            'name': name,
            'key': key,
            'kind': kind,
            'size': stat.st_size,
            'mtime': stat.st_mtime,
            'identity': _stat_identity(stat),
        })
    records.sort(key=lambda item: item['key'])
    return records


def _trust_identity(identity):
    if not isinstance(identity, str) or ':' not in identity:
        return False
    try:
        dev, ino = identity.split(':', 1)
        return bool(int(dev) or int(ino)) and int(ino) != 0
    except (TypeError, ValueError):
        return False


def _fit_offset(record, offset):
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        return 0
    return offset if offset <= record['size'] else 0


_ANCHOR_BYTES = 64


def _tail_anchor(record, offset):
    """Hash of the bytes just before ``offset`` (empty at offset 0).

    An OS may reuse an inode number right after remove+create (Linux tmpfs does
    this), so ``st_dev:st_ino`` alone cannot tell a recreated file from the
    same file after a rename.  The bytes before the cursor stay identical on
    append and on rotation (rename), but differ when a file is recreated with
    new content.  ``None`` means the file could not be read for verification.
    """
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        return None
    if offset == 0:
        return ''
    if offset > record['size']:
        return None
    start = max(0, offset - _ANCHOR_BYTES)
    try:
        with open(record['path'], 'rb') as source:
            source.seek(start)
            data = source.read(offset - start)
    except OSError:
        return None
    if len(data) != offset - start:
        return None
    return hashlib.sha1(data).hexdigest()


def _anchor_matches(record, offset, anchor):
    if not anchor:
        return True
    current = _tail_anchor(record, offset)
    if current is None:
        # Cannot verify right now; do not risk re-reading the whole journal.
        return True
    return current == anchor


def _resolve_cursor(records, base, cursor_file, cursor_identity, offset,
                    cursor_anchor=''):
    """Map a stored cursor to ``(record_index, offset)`` or ``None``.

    ``record_index == len(records)`` means the cursor is past every available
    file (nothing new to read yet).
    """
    if not records:
        return None
    trusted = _trust_identity(cursor_identity)
    if trusted:
        matches = [index for index, record in enumerate(records)
                   if record['identity'] == cursor_identity]
        if matches:
            # The file may have been renamed (current -> rotated generation):
            # follow the inode first, before matching the reused file name.
            for index in matches:
                if 0 <= offset <= records[index]['size']:
                    if _anchor_matches(records[index], offset, cursor_anchor):
                        return index, offset
                    # Same inode reused by a recreated file: read it from 0.
                    return index, 0
            return matches[0], 0
    if cursor_file:
        for index, record in enumerate(records):
            if record['name'] == cursor_file:
                # Same file name, different inode: the file was recreated or
                # truncated externally; start over at the beginning.
                if (trusted and record['identity']
                        and record['identity'] != cursor_identity):
                    return index, 0
                fitted = _fit_offset(record, offset)
                if fitted != offset or not _anchor_matches(record, fitted, cursor_anchor):
                    return index, 0
                return index, fitted
    if cursor_file == base:
        rotations = [index for index, record in enumerate(records)
                     if record['kind'] == 'rotation']
        if rotations:
            index = rotations[-1]
            return index, _fit_offset(records[index], offset)
        legacy = [index for index, record in enumerate(records)
                  if record['kind'] == 'legacy']
        if legacy:
            index = legacy[0]
            return index, _fit_offset(records[index], offset)
    if cursor_file:
        cursor_key = _journal_key(cursor_file, base)
        if cursor_key is not None:
            for index, record in enumerate(records):
                if record['key'] > cursor_key:
                    return index, 0
            return len(records), 0
    return 0, 0


def _read_events(path, offset):
    """Read complete NDJSON lines from ``offset``; malformed lines are skipped."""
    events = []
    processed = 0
    new_offset = offset
    try:
        with open(path, 'rb') as source:
            source.seek(offset)
            while True:
                start = source.tell()
                raw = source.readline()
                if not raw:
                    break
                if not raw.endswith(b'\n'):
                    source.seek(start)
                    break
                new_offset = source.tell()
                try:
                    event = json.loads(raw.decode('utf-8'))
                except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
                    continue
                if isinstance(event, dict) and isinstance(event.get('type'), str):
                    events.append(event)
                    processed += 1
    except OSError:
        return [], offset, 0
    return events, new_offset, processed


def _load_history_cursor(conn, core):
    cursor_file = core._setting(conn, 'events_cursor_file') or None
    offset = core._number(core._setting(conn, 'events_offset', '0'), 0, True) or 0
    identity = core._setting(conn, 'events_file_identity') or ''
    anchor = core._setting(conn, 'events_anchor') or ''
    return cursor_file, offset, identity, anchor


def _save_history_cursor(conn, core, record, offset):
    core._set_setting(conn, 'events_cursor_file', record['name'])
    core._set_setting(conn, 'events_offset', offset)
    core._set_setting(conn, 'events_file_identity', record['identity'] or '')
    core._set_setting(conn, 'events_anchor', _tail_anchor(record, offset) or '')


def _cursor_key(records, cursor_file):
    for record in records:
        if record['name'] == cursor_file:
            return record['key']
    return None


def _cleanup_generations(events_path, records, history_file, notify_file):
    if history_file is None or notify_file is None:
        return []
    keys = [value for value in (
        _cursor_key(records, history_file),
        _cursor_key(records, notify_file),
    ) if value is not None]
    if len(keys) < 2:
        return []
    threshold = min(keys)
    current_path = os.path.abspath(events_path)
    removed = []
    for record in records:
        if record['kind'] == 'current':
            continue
        if record['path'] == current_path:
            continue
        if record['key'] < threshold:
            try:
                os.remove(record['path'])
                removed.append(record['name'])
            except OSError:
                pass
    return removed


def _default_event_payload(item):
    if not isinstance(item, dict):
        return {}
    data = item.get('data')
    return data if isinstance(data, dict) else item


class JournalNotifications:
    """Notification cursor and race context for the shared journal reader."""

    def __init__(self, emit, event_payload=None, events_path=None):
        self.emit = emit
        self.event_payload = event_payload or _default_event_payload
        self.events_path = events_path
        self.initialized = False
        self.cursor_file = None
        self.cursor_identity = ''
        self.cursor_offset = 0
        self.cursor_anchor = ''
        self.races = {}

    def _observe(self, item, deliver=True):
        kind = item.get('type') or item.get('event')
        payload = self.event_payload(item)
        if kind == 'race_start':
            race_id = payload.get('race_id')
            self.races[race_id] = {
                key: payload.get(key)
                for key in ('track', 'format', 'participants', 'car', 'stage')
            }
            # A heat_final heat is a qualifier, not an event result; only the
            # final is worth a notification.
            if deliver and payload.get('stage') != 'heat':
                self.emit('race.start', dict(payload, race_id=race_id))
        elif kind == 'race_end':
            race_id = payload.get('race_id')
            info = self.races.pop(race_id, {})
            if deliver and info.get('stage') != 'heat':
                self.emit('race.finish', dict(
                    info, race_id=race_id, reason=payload.get('reason'),
                    results=payload.get('results', [])))
        elif kind in _INCIDENT_KINDS and deliver:
            incident = dict(payload)
            race = self.races.get(incident.get('race_id')) or {}
            if race.get('format'):
                incident['race_format'] = race['format']
            if race.get('track'):
                incident['race_track'] = race['track']
            self.emit('incident', incident)

    def initialize(self, base, records):
        if self.initialized:
            return
        # Rebuild open race context without re-notifying old events.
        for record in records:
            events, _offset, _count = _read_events(record['path'], 0)
            for event in events:
                self._observe(event, deliver=False)
        if records:
            latest = records[-1]
            self.cursor_file = latest['name']
            self.cursor_identity = latest['identity']
            self.cursor_offset = latest['size']
            self.cursor_anchor = _tail_anchor(latest, latest['size']) or ''
        self.initialized = True

    def process(self, base, records):
        if not records:
            return 0
        if not self.initialized:
            self.initialize(base, records)
            return 0
        resolved = _resolve_cursor(
            records, base, self.cursor_file, self.cursor_identity,
            self.cursor_offset, self.cursor_anchor)
        if resolved is None:
            return 0
        index, offset = resolved
        handled = 0
        while index < len(records):
            record = records[index]
            events, new_offset, count = _read_events(record['path'], offset)
            for event in events:
                self._observe(event, deliver=True)
            handled += count
            self.cursor_file = record['name']
            self.cursor_identity = record['identity']
            self.cursor_offset = new_offset
            self.cursor_anchor = _tail_anchor(record, new_offset) or ''
            if new_offset < record['size']:
                # Only a partial trailing line is left; wait for its newline
                # and do not skip ahead to the next generation.
                break
            index += 1
            offset = 0
        return handled


def _path_key(events_path):
    return os.path.normcase(os.path.abspath(events_path))


def register_notifications(events_path, journal):
    with _JOURNAL_LOCK:
        _NOTIFY_STATES[_path_key(events_path)] = journal
    return journal


def forget_notifications(events_path):
    with _JOURNAL_LOCK:
        _NOTIFY_STATES.pop(_path_key(events_path), None)


def _get_notifications(events_path):
    return _NOTIFY_STATES.get(_path_key(events_path))


def pump(db_path, events_path, process_event=None, notify_journal=None,
         history=True):
    """Advance history and notification cursors over available journal files."""
    with _JOURNAL_LOCK:
        if notify_journal is not None:
            register_notifications(events_path, notify_journal)
        else:
            notify_journal = _get_notifications(events_path)
        records = journal_files(events_path)
        if not records:
            return {'read': 0, 'offset': None}
        base = os.path.basename(os.path.abspath(events_path))
        core = None
        history_file = None
        history_offset = None
        processed_total = 0
        if history:
            try:
                from . import p0_core as core
            except ImportError:
                import p0_core as core
            if process_event is None:
                try:
                    from . import p0_history as history_module
                except ImportError:
                    import p0_history as history_module
                process_event = history_module._process_event
            with core._DB_LOCK, core._connect(db_path) as conn:
                cursor_file, offset, identity, anchor = _load_history_cursor(conn, core)
                resolved = _resolve_cursor(
                    records, base, cursor_file, identity, offset, anchor)
                marker = events_path + '.migrated'
                if os.path.isfile(marker):
                    current = next((i for i, rec in enumerate(records)
                                    if rec['kind'] == 'current'), None)
                    if current is not None:
                        resolved = (current, _fit_offset(records[current], offset))
                    try:
                        os.remove(marker)
                    except OSError:
                        pass
                if resolved is None:
                    resolved = (len(records), 0)
                index, file_offset = resolved
                for position in range(index, len(records)):
                    record = records[position]
                    events, new_offset, count = _read_events(
                        record['path'], file_offset)
                    for event in events:
                        process_event(conn, event)
                    processed_total += count
                    _save_history_cursor(conn, core, record, new_offset)
                    history_file = record['name']
                    history_offset = new_offset
                    if new_offset < record['size']:
                        break
                    file_offset = 0
                if history_file is None:
                    # Keep the old cursor when there is nothing new to read.
                    history_file = cursor_file
                    history_offset = offset
        if notify_journal is not None:
            notify_journal.process(base, records)
        removed = _cleanup_generations(
            events_path, records,
            history_file if history else None,
            notify_journal.cursor_file if notify_journal is not None else None)
        return {
            'read': processed_total,
            'offset': history_offset,
            'file': history_file,
            'removed': removed,
        }
