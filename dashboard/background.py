"""Single registry for dashboard background loops.

Every daemon loop is started through :func:`start_thread`, which keeps at
most one live thread per name.  Re-importing the app, registering routes
twice or running several dashboard instances in one process therefore cannot
create duplicate watchers/sweepers.
"""
import threading


_LOCK = threading.Lock()
_THREADS = {}


def find_thread(name):
    """Return the live thread named ``name`` (if any)."""
    for thread in threading.enumerate():
        if thread is None or getattr(thread, 'name', None) != name:
            continue
        try:
            alive = thread.is_alive()
        except Exception:
            alive = False
        if alive:
            _THREADS[name] = thread
            return thread
    _THREADS.pop(name, None)
    return None


def start_thread(name, target, args=(), kwargs=None, daemon=True):
    """Start one daemon thread per ``name``.

    Returns ``True`` when a new thread was started and ``False`` when a live
    thread with that name already exists.
    """
    with _LOCK:
        existing = find_thread(name)
        if existing is not None:
            return False
        try:
            thread = threading.Thread(
                target=target, args=tuple(args or ()), kwargs=dict(kwargs or {}),
                name=name, daemon=daemon)
            _THREADS[name] = thread
            thread.start()
        except Exception:
            _THREADS.pop(name, None)
            raise
        return True


def running_names():
    """Names of live registered threads (for diagnostics/tests)."""
    result = []
    for name in list(_THREADS):
        if find_thread(name) is not None:
            result.append(name)
    return sorted(result)
