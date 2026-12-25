"""Backend architecture guards: shared helpers, background registry, DB lock."""
import json
import os
import stat
import tempfile
import threading
import time
import unittest
import uuid
from unittest import mock

from flask import Flask

from dashboard import background
from dashboard import db
from dashboard import fsutil
from dashboard import moderation
from dashboard import p0_core
from dashboard import track_library


class SharedDatabaseTests(unittest.TestCase):
    def test_one_lock_for_p0_core_and_track_library(self):
        self.assertIs(p0_core._DB_LOCK, track_library._DB_LOCK)
        self.assertIs(p0_core._DB_LOCK, db.DB_LOCK)
        self.assertIsInstance(db.DB_LOCK, type(threading.RLock()))

    def test_connect_enables_wal_foreign_keys_and_timeout(self):
        with tempfile.TemporaryDirectory() as temp:
            path = os.path.join(temp, 'nested', 'kunetska.db')
            with p0_core._connect(path) as conn:
                mode = conn.execute('PRAGMA journal_mode').fetchone()[0]
                fk = conn.execute('PRAGMA foreign_keys').fetchone()[0]
                timeout = conn.execute('PRAGMA busy_timeout').fetchone()[0]
            self.assertEqual('wal', str(mode).lower())
            self.assertEqual(1, int(fk))
            self.assertEqual(15000, int(timeout))
            # track_library shares the same factory; WAL is enabled by schema init.
            with track_library._connect(path) as conn:
                timeout = conn.execute('PRAGMA busy_timeout').fetchone()[0]
            self.assertEqual(15000, int(timeout))


class FilesystemUtilTests(unittest.TestCase):
    def test_atomic_write_text_and_json(self):
        with tempfile.TemporaryDirectory() as temp:
            text_path = os.path.join(temp, 'sub', 'a.txt')
            fsutil.atomic_write_text(text_path, 'hello\n', newline='')
            with open(text_path, 'rb') as handle:
                self.assertEqual(b'hello\n', handle.read())
            json_path = os.path.join(temp, 'sub', 'b.json')
            fsutil.atomic_write_json(json_path, {'ok': 'да'}, separators=(',', ':'))
            with open(json_path, encoding='utf-8') as handle:
                self.assertEqual('{"ok":"да"}', handle.read())
            self.assertEqual([name for name in os.listdir(os.path.dirname(text_path))
                              if name.startswith('.tmp-')], [])

    def test_private_write_uses_0600_and_cleans_temp(self):
        with tempfile.TemporaryDirectory() as temp:
            path = os.path.join(temp, 'state.json')
            fsutil.atomic_write_json(path, {'phase': 'idle'}, private=True)
            if os.name == 'posix':
                self.assertEqual(0o600, stat.S_IMODE(os.stat(path).st_mode))
            with open(path, encoding='utf-8') as handle:
                self.assertEqual({'phase': 'idle'}, json.load(handle))

    def test_module_and_moderation_writers_keep_old_entry_points(self):
        from dashboard import p0_modules
        with tempfile.TemporaryDirectory() as temp:
            module_path = os.path.join(temp, 'sub', 'modules.runtime')
            p0_modules._module_atomic_write(module_path, 'core=1\n')
            with open(module_path, encoding='utf-8', newline='') as handle:
                self.assertEqual('core=1\n', handle.read())
            store = moderation.ModerationStore(
                os.path.join(temp, 'mod', 'moderation.json'))
            store.change(lambda data: data['bans'].append(
                {'beammp': '1', 'ip': '', 'until': 0}))
            self.assertEqual([{'beammp': '1', 'ip': '', 'until': 0}],
                             store.read()['bans'])


class BackgroundRegistryTests(unittest.TestCase):
    def test_start_thread_is_idempotent_by_name(self):
        name = 'test-background-' + uuid.uuid4().hex
        ready = threading.Event()
        release = threading.Event()

        def worker():
            ready.set()
            release.wait(5)

        try:
            self.assertTrue(background.start_thread(name, worker))
            self.assertTrue(ready.wait(2))
            self.assertFalse(background.start_thread(name, worker))
            alive = [thread for thread in threading.enumerate()
                     if thread.name == name and thread.is_alive()]
            self.assertEqual(1, len(alive))
            self.assertIn(name, background.running_names())
        finally:
            release.set()
        deadline = time.time() + 2
        while any(t.name == name and t.is_alive() for t in threading.enumerate()):
            if time.time() > deadline:
                break
            time.sleep(0.01)

    def test_existing_foreign_thread_with_same_name_blocks_new_one(self):
        name = 'test-existing-' + uuid.uuid4().hex
        release = threading.Event()
        existing = threading.Thread(target=lambda: release.wait(5), name=name,
                                    daemon=True)
        existing.start()
        try:
            started = background.start_thread(name, lambda: None)
            self.assertFalse(started)
            alive = [t for t in threading.enumerate()
                     if t.name == name and t.is_alive()]
            self.assertEqual(1, len(alive))
        finally:
            release.set()
            existing.join(2)

    def test_moderation_sweeper_registration_is_idempotent(self):
        with tempfile.TemporaryDirectory() as temp:
            path = os.path.join(temp, 'moderation.json')
            before = [t for t in threading.enumerate()
                      if t.name == 'moderation-sweeper' and t.is_alive()]
            app1 = Flask(__name__)
            app2 = Flask(__name__)
            for app in (app1, app2):
                moderation.register_moderation_routes(
                    app, path, lambda: ([], 0, True),
                    lambda: 'admin', lambda cmd: True, lambda *args: None)
            after = [t for t in threading.enumerate()
                     if t.name == 'moderation-sweeper' and t.is_alive()]
            self.assertEqual(1, len(after))
            self.assertLessEqual(len(after), max(1, len(before)))
            self.assertEqual(1, len(after))


class PresetStartStateTests(unittest.TestCase):
    """preset /start must not mistake a stale active state for busy."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state_path = os.path.join(self.temp.name, 'state.json')
        from dashboard import p0_backend as backend
        from dashboard import p0_calendar
        self.backend = backend
        self.calendar = p0_calendar
        self._reset_pending()
        self.addCleanup(self._reset_pending)
        self.running = True
        self.applied = []
        self.started = []
        self.db_path = os.path.join(self.temp.name, 'kunetska.db')
        self.app = Flask(__name__)
        self.app.secret_key = 'test'
        env = mock.patch.dict(os.environ, {'KUNETSKA_DB_PATH': self.db_path})
        env.start()
        self.addCleanup(env.stop)
        beammp = os.path.join(self.temp.name, 'beammp')
        os.makedirs(beammp)
        backend.register_p0_routes(
            self.app, beammp, os.path.join(self.temp.name, 'settings.txt'),
            lambda *args, **kwargs: False, ['admin'],
            apply_race_preset_config=lambda config: (
                self.applied.append(dict(config)) or
                {'success': True, 'config': dict(config)}, 200),
            start_background=False,
            start_event_action=lambda action: (
                self.started.append(action) or
                {'success': True, 'action': action}, 200),
            process_state=lambda: {'running': self.running},
            events_state_path=self.state_path,
            events_path=os.path.join(self.temp.name, 'events.ndjson'))
        self.client = self.app.test_client()
        with self.client.session_transaction() as session:
            session['user'] = 'admin'

    def _reset_pending(self):
        self.calendar._CALENDAR_START_PENDING_UNTIL = 0
        self.calendar._CALENDAR_START_PENDING_SIGNATURE = None

    def _preset(self):
        response = self.client.post('/api/p0/presets', json={
            'name': 'Stale check', 'config': {'race_format': 'sprint'}})
        self.assertEqual(201, response.status_code, response.json)
        return response.json['preset']['id']

    def _state(self, phase, age=0):
        with open(self.state_path, 'w', encoding='utf-8') as handle:
            json.dump({'phase': phase}, handle)
        if age:
            stamp = time.time() - age
            os.utime(self.state_path, (stamp, stamp))

    def test_stale_active_state_rejected_as_state_stale(self):
        preset_id = self._preset()
        self._state('racing', age=60)
        response = self.client.post('/api/p0/presets/%d/start' % preset_id, json={})
        self.assertEqual(409, response.status_code, response.json)
        self.assertEqual('state_stale', response.json['code'])
        self.assertEqual([], self.applied)
        self.assertEqual([], self.started)

    def test_server_down_rejected_as_server_down(self):
        preset_id = self._preset()
        self._state('idle')
        self.running = False
        response = self.client.post('/api/p0/presets/%d/start' % preset_id, json={})
        self.assertEqual(409, response.status_code, response.json)
        self.assertEqual('server_down', response.json['code'])
        self.assertEqual([], self.applied)
        self.assertEqual([], self.started)

    def test_old_idle_state_still_starts(self):
        preset_id = self._preset()
        self._state('idle', age=60)
        response = self.client.post('/api/p0/presets/%d/start' % preset_id, json={})
        self.assertEqual(200, response.status_code, response.json)
        self.assertEqual(['start_race'], self.started)


if __name__ == '__main__':
    unittest.main()
