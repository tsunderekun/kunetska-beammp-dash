"""Freshness and server-process view of the KunetskaEvents runtime state.

``state.json`` is written atomically by the server plugin roughly every second,
in every phase (the tick writes it every second).  A stale snapshot is only a
reliability problem while a race transition is in flight: in ``idle`` or
``finished`` the file can be old because nothing changed, while ``ready``,
``countdown`` and ``racing`` with an old mtime mean the plugin stopped writing
(hung server, killed process, broken tick).  A stale active phase is reported
as ``unknown``, never as ``busy``, so calendar and race proposals do not record
false ``missed``/``started`` outcomes.

The same helper also checks whether the server process is running through the
dashboard's cached process lookup.  When no process checker is configured
(unit tests, standalone tools) the running state is treated as unknown/true so
existing callers without a process probe keep working.
"""
import json
import os
import time
from collections import namedtuple


EVENTS_STATE_STALE_SECONDS = 15.0
ACTIVE_PHASES = ('ready', 'countdown', 'racing')
IDLE_PHASES = ('idle', 'finished')

EventsRuntimeState = namedtuple(
    'EventsRuntimeState',
    'state fresh updated_at server_running raw_phase phase stale_phase',
)


def _process_running(runtime):
    checker = getattr(runtime, 'process_state', None)
    if checker is None:
        return True
    try:
        info = checker()
    except Exception:
        return False
    if isinstance(info, dict):
        return bool(info.get('running'))
    return bool(info)


def read_events_state(runtime, now=None):
    """Read ``state.json`` with mtime freshness and process liveness.

    Returns ``EventsRuntimeState``; it unpacks as
    ``(state, fresh, updated_at, server_running, raw_phase, phase, stale_phase)``.
    ``phase`` is the effective phase: a stale active phase becomes ``unknown``.
    """
    now = time.time() if now is None else float(now)
    path = getattr(runtime, 'events_state_path', None)
    state = {}
    updated_at = None
    fresh = False
    loaded_ok = False
    if path:
        try:
            stat = os.stat(path)
            updated_at = stat.st_mtime
            with open(path, 'r', encoding='utf-8') as source:
                loaded = json.load(source)
            if isinstance(loaded, dict):
                state = loaded
                loaded_ok = True
                fresh = (now - updated_at) <= EVENTS_STATE_STALE_SECONDS
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            state = {}
            fresh = False
            loaded_ok = False
    raw_phase = state.get('phase') if loaded_ok else None
    if not isinstance(raw_phase, str) or not raw_phase:
        raw_phase = None
    stale_phase = bool(raw_phase in ACTIVE_PHASES and not fresh)
    phase = 'unknown' if stale_phase else raw_phase
    return EventsRuntimeState(
        state=state,
        fresh=fresh,
        updated_at=updated_at,
        server_running=_process_running(runtime),
        raw_phase=raw_phase,
        phase=phase,
        stale_phase=stale_phase,
    )
