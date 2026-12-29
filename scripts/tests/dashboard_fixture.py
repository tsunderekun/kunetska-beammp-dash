"""Isolated ``dashboard.app`` import for the test suite.

Creates a process-lifetime temporary directory, overrides every dashboard
filesystem path (including any values inherited from the user's shell), turns
off the app's startup background threads, and imports the app module once.
Tests should use ``from scripts.tests.dashboard_fixture import app as dashboard``
instead of importing ``dashboard.app`` directly.
"""
import os
import tempfile

_TEMP = tempfile.TemporaryDirectory(prefix='kunetska-dashboard-test-')
ROOT = _TEMP.name
_DATA = os.path.join(ROOT, 'data')
_BEAMMP = os.path.join(ROOT, 'beammp')
# Let each test's database, notify file and BeamMP root determine related paths.
for key in ('KUNETSKA_NOTIFY_SPOOL', 'KUNETSKA_MANIFEST_CACHE', 'KUNETSKA_MODULES_MANIFEST',
            'KUNETSKA_EVENTS_NDJSON', 'KUNETSKA_EVENTS_STATE', 'DASHBOARD_SECRET'):
    os.environ.pop(key, None)
os.environ.update({
    'BEAMMP_DIR': _BEAMMP,
    'DASHBOARD_HOST': '127.0.0.1',
    'DASHBOARD_SECRET_FILE': os.path.join(ROOT, '.dashboard_secret'),
    'KUNETSKA_DB_PATH': os.path.join(_DATA, 'kunetska.db'),
    'KUNETSKA_NOTIFY_PATH': os.path.join(_DATA, 'notify.json'),
    'KUNETSKA_DATA_DIR': _DATA,
    'KUNETSKA_BRAND_LOGO_DIR': _DATA,
    'KUNETSKA_BACKUPS_DIR': os.path.join(ROOT, 'backups'),
    'KUNETSKA_CRASH_SNAPSHOTS_DIR': os.path.join(_DATA, 'crash_snapshots'),
    'KUNETSKA_BUNDLE_SNAPSHOTS_DIR': os.path.join(_DATA, 'bundle_snapshots'),
    'KUNETSKA_TEST_ROOT': ROOT,
})

from dashboard import app as app  # noqa: E402
