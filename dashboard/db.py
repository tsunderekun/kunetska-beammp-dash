"""Shared SQLite connection factory and process-wide lock for ``kunetska.db``.

Both the P0 persistence modules and ``track_library`` use the same database
file; a single re-entrant lock serialises their short write transactions so
they do not race each other until SQLite's busy timeout expires.
"""
import os
import sqlite3
import threading


DB_LOCK = threading.RLock()


class ClosingConnection(sqlite3.Connection):
    """Make ``with connection`` release the file handle as well as commit."""

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


def connect(db_path, *, wal=True, foreign_keys=True):
    """Open a configured SQLite connection to ``db_path``."""
    directory = os.path.dirname(os.path.abspath(db_path))
    if directory:
        os.makedirs(directory, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=15, factory=ClosingConnection)
    conn.row_factory = sqlite3.Row
    if wal:
        conn.execute('PRAGMA journal_mode=WAL')
    if foreign_keys:
        conn.execute('PRAGMA foreign_keys=ON')
    conn.execute('PRAGMA busy_timeout=15000')
    return conn
