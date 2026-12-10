"""File format shared with the KunetskaEvents server plugin."""
import os
import re
import tempfile


def normalize_id(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]{5,20}', value.strip()):
        raise ValueError('BeamMP ID must contain 5–20 digits')
    return value.strip()


def read_ids(path):
    result = []
    seen = set()
    try:
        with open(path, encoding='utf-8') as source:
            for line in source:
                try:
                    value = normalize_id(line)
                except ValueError:
                    continue
                if value not in seen:
                    seen.add(value)
                    result.append(value)
                    if len(result) == 100:
                        break
    except FileNotFoundError:
        pass
    return result


def write_ids(path, ids):
    values = list(dict.fromkeys(normalize_id(value) for value in ids))
    if len(values) > 100:
        raise ValueError('At most 100 IDs are allowed')
    directory = os.path.dirname(os.path.abspath(path))
    fd, temp = tempfile.mkstemp(prefix='.admins-', dir=directory)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as target:
            target.write(''.join(value + '\n' for value in values))
            target.flush()
            os.chmod(temp, 0o644)
            os.fsync(target.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
