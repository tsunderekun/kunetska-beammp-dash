"""Small filesystem helpers shared by the dashboard modules.

All writers use a temporary file in the target directory plus ``os.replace``
so readers never observe a truncated file.  Runtime files can opt into the
private ``0600``/``O_NOFOLLOW`` mode used for the KunetskaEvents runtime
directory.
"""
import json
import os
import secrets


def _temp_path(path, directory, prefix, suffix):
    if prefix == '.tmp-':
        return os.path.join(
            directory, '.tmp-%s-%s%s' % (os.path.basename(path), secrets.token_hex(6), suffix or ''))
    return os.path.join(directory, '%s%s%s' % (prefix, secrets.token_hex(6), suffix or ''))


def atomic_write_text(path, text, *, private=False, newline=None,
                      prefix='.tmp-', suffix=''):
    """Atomically replace ``path`` with ``text`` (UTF-8).

    ``private=True`` creates the temp file with mode 0600 (and O_NOFOLLOW where
    supported) and applies 0600 after the replace.  ``prefix``/``suffix`` let
    callers keep their historical temp-file naming.
    """
    directory = os.path.dirname(path) or '.'
    os.makedirs(directory, exist_ok=True)
    tmp = _temp_path(path, directory, prefix, suffix)
    try:
        if private:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
            if hasattr(os, 'O_NOFOLLOW'):
                flags |= os.O_NOFOLLOW
            fd = os.open(tmp, flags, 0o600)
            handle = os.fdopen(fd, 'w', encoding='utf-8', newline=newline)
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
        else:
            handle = open(tmp, 'w', encoding='utf-8', newline=newline)
        with handle:
            handle.write(text)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        os.replace(tmp, path)
        if private:
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass


def atomic_write_json(path, data, *, private=False, indent=2, separators=None,
                      prefix='.tmp-', suffix=''):
    """Atomically write JSON; ``separators`` overrides the indented format."""
    kwargs = {'ensure_ascii': False}
    if separators is not None:
        kwargs['separators'] = separators
        kwargs['indent'] = None
    else:
        kwargs['indent'] = indent
    text = json.dumps(data, **kwargs)
    return atomic_write_text(path, text, private=private, prefix=prefix, suffix=suffix)
