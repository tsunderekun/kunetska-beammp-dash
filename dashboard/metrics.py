"""Independent, short-lived server resource samples."""
import os
import sqlite3
import time
from contextlib import closing

RETENTION_SECONDS = 86400
MAX_POINTS = 360


class MetricsStore:
    def __init__(self, path):
        self.path = os.path.abspath(path)

    def _connect(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=2)
        conn.row_factory = sqlite3.Row
        conn.execute('CREATE TABLE IF NOT EXISTS samples (ts INTEGER PRIMARY KEY, cpu REAL, mem_mb REAL, players INTEGER)')
        return conn

    def add(self, cpu, mem_mb, players, now=None):
        ts = int(time.time() if now is None else now)
        with closing(self._connect()) as conn, conn:
            conn.execute('INSERT OR REPLACE INTO samples VALUES (?, ?, ?, ?)', (ts, cpu, mem_mb, players))
            conn.execute('DELETE FROM samples WHERE ts < ?', (ts - RETENTION_SECONDS,))

    def read(self, minutes=30, now=None):
        if isinstance(minutes, bool) or not isinstance(minutes, int) or not 5 <= minutes <= 1440:
            raise ValueError('minutes must be an integer from 5 to 1440')
        now = int(time.time() if now is None else now)
        with closing(self._connect()) as conn:
            rows = [dict(row) for row in conn.execute(
                'SELECT ts, cpu, mem_mb, players FROM samples WHERE ts >= ? AND ts <= ? ORDER BY ts',
                (now - minutes * 60, now))]
        latest = rows[-1] if rows else None
        maxima = {key: max((row[key] for row in rows), default=0) for key in ('cpu', 'mem_mb', 'players')}
        if len(rows) > MAX_POINTS:
            # Evenly spaced indices include both endpoints, especially the latest.
            rows = [rows[i * (len(rows) - 1) // (MAX_POINTS - 1)] for i in range(MAX_POINTS)]
        return {'window_minutes': minutes, 'samples': rows, 'latest': latest, 'max': maxima}
