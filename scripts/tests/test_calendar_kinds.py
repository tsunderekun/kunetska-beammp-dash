import json
import os
import sqlite3
import tempfile
import time
import unittest
from unittest import mock

from flask import Flask

from dashboard import p0_backend as backend


OLD_RACE_EVENTS_SQL = '''
CREATE TABLE race_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
  starts_at INTEGER NOT NULL, preset_id INTEGER, format TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending', announce_min INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL, created_by TEXT NOT NULL,
  started_at INTEGER, error TEXT
);
'''


class CalendarMigrationTests(unittest.TestCase):
    def test_old_database_gains_kind_and_description(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'history.db')
            conn = sqlite3.connect(db)
            try:
                conn.executescript(OLD_RACE_EVENTS_SQL)
                conn.execute(
                    "INSERT INTO race_events(title,starts_at,preset_id,format,status,announce_min,created_at,created_by) "
                    "VALUES('Old race',1000,NULL,'sprint','pending',0,999,'admin')")
                conn.commit()
            finally:
                conn.close()

            backend._init_db(db)

            with backend._connect(db) as conn:
                columns = {row['name'] for row in conn.execute('PRAGMA table_info(race_events)')}
                row = dict(conn.execute('SELECT * FROM race_events WHERE title=?', ('Old race',)).fetchone())
            self.assertIn('kind', columns)
            self.assertIn('description', columns)
            self.assertEqual('race', row['kind'])
            self.assertEqual('', row['description'])


class CalendarKindsApiTests(unittest.TestCase):
    def setUp(self):
        backend._CALENDAR_START_PENDING_UNTIL = 0
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db_path = os.path.join(self.temp.name, 'kunetska.db')
        self.beammp_dir = os.path.join(self.temp.name, 'beammp')
        os.makedirs(self.beammp_dir, exist_ok=True)
        self.state_path = os.path.join(self.temp.name, 'state.json')
        self.settings_path = os.path.join(self.temp.name, 'settings.txt')
        self.env = mock.patch.dict(os.environ, {'KUNETSKA_DB_PATH': self.db_path})
        self.env.start()
        self.addCleanup(self.env.stop)

        self.applied = []
        self.started_actions = []
        self.announced = []
        self.announce_error = None

        def fake_apply(config):
            self.applied.append(config)
            return {'success': True, 'config': config}, 200

        def fake_start_action(action):
            self.started_actions.append(action)
            return {'success': True, 'action': action}, 200

        def fake_announce(event):
            if self.announce_error:
                raise self.announce_error
            self.announced.append(dict(event))

        self.app = Flask(__name__)
        self.app.secret_key = 'test-secret'
        backend.register_p0_routes(
            self.app, self.beammp_dir, self.settings_path,
            lambda *args, **kwargs: False, ['admin'],
            apply_race_preset_config=fake_apply,
            start_background=False,
            start_event_action=fake_start_action,
            events_state_path=self.state_path,
            announce_event=fake_announce,
            events_path=os.path.join(self.temp.name, 'events.ndjson'),
        )
        self.client = self.app.test_client()
        with self.client.session_transaction() as session:
            session['user'] = 'admin'

    def _set_phase(self, phase):
        with open(self.state_path, 'w', encoding='utf-8') as handle:
            json.dump({'phase': phase}, handle)

    def _event(self, event_id):
        with backend._connect(self.db_path) as conn:
            row = conn.execute('SELECT * FROM race_events WHERE id=?', (event_id,)).fetchone()
        return dict(row) if row else None

    def _create(self, **payload):
        payload.setdefault('title', 'Event')
        payload.setdefault('starts_at', int(time.time()) + 3600)
        return self.client.post('/api/p0/calendar', json=payload)

    def test_create_race_with_format_and_with_preset(self):
        response = self._create(format='sprint')
        self.assertEqual(201, response.status_code)
        event = response.json['event']
        self.assertEqual('race', event['kind'])
        self.assertEqual('', event['description'])
        self.assertEqual('sprint', event['format'])
        self.assertIsNone(event['preset_id'])
        self.assertEqual('pending', event['status'])

        preset = self.client.post('/api/p0/presets', json={
            'name': 'Rally preset', 'config': {'race_format': 'rally'}})
        self.assertEqual(201, preset.status_code)
        preset_id = preset.json['preset']['id']
        response = self._create(title='Preset race', preset_id=preset_id)
        self.assertEqual(201, response.status_code)
        event = response.json['event']
        self.assertEqual('race', event['kind'])
        self.assertEqual('rally', event['format'])
        self.assertEqual(preset_id, event['preset_id'])

    def test_create_free_roam_and_custom_ignore_preset_and_format(self):
        response = self._create(title='Roam', kind='free_roam',
                                description='  Line one\r\nLine\ttwo  ',
                                preset_id=999, format='sprint')
        self.assertEqual(201, response.status_code)
        event = response.json['event']
        self.assertEqual('free_roam', event['kind'])
        self.assertEqual('free_roam', event['format'])
        self.assertIsNone(event['preset_id'])
        self.assertEqual('Line one Line two', event['description'])
        self.assertEqual('pending', event['status'])

        response = self._create(title='Custom', kind='custom')
        self.assertEqual(201, response.status_code)
        event = response.json['event']
        self.assertEqual('custom', event['kind'])
        self.assertEqual('custom', event['format'])
        self.assertIsNone(event['preset_id'])
        self.assertEqual('', event['description'])

        listing = self.client.get('/api/p0/calendar')
        self.assertEqual(200, listing.status_code)
        kinds = {item['title']: item['kind'] for item in listing.json['events']}
        self.assertEqual({'Roam': 'free_roam', 'Custom': 'custom'}, kinds)

    def test_create_accepts_iso_datetime(self):
        # The browser sends datetime-local values as ISO strings via toISOString().
        response = self._create(title='ISO event', format='sprint',
                                starts_at='2026-12-18T11:35:00.000Z')
        self.assertEqual(201, response.status_code, response.json)
        event = response.json['event']
        self.assertEqual('ISO event', event['title'])
        self.assertIsInstance(event['starts_at'], int)
        self.assertGreater(event['starts_at'], 0)

    def test_create_validation(self):
        bad_kind = self._create(kind='concert')
        self.assertEqual(400, bad_kind.status_code)
        self.assertIn('kind must be one of', bad_kind.json['error'])

        bad_description = self._create(kind='custom', description=123)
        self.assertEqual(400, bad_description.status_code)

        too_long = self._create(kind='custom', description='x' * 501)
        self.assertEqual(400, too_long.status_code)

        exact = self._create(kind='custom', description='x' * 500)
        self.assertEqual(201, exact.status_code)

        race_without_format = self._create()
        self.assertEqual(400, race_without_format.status_code)

        missing_preset = self._create(preset_id=12345)
        self.assertEqual(400, missing_preset.status_code)

        bad_preset_id = self._create(kind='race', preset_id=0)
        self.assertEqual(400, bad_preset_id.status_code)

    def test_manual_run_non_race_skips_race_pipeline_and_announces(self):
        self._set_phase('racing')
        response = self._create(kind='custom', description='Info')
        event_id = response.json['event']['id']

        acquired = backend._CALENDAR_RUN_LOCK.acquire(blocking=False)
        self.assertTrue(acquired)
        try:
            run = self.client.post('/api/p0/calendar/%d/run' % event_id)
        finally:
            if acquired:
                backend._CALENDAR_RUN_LOCK.release()
        self.assertEqual(200, run.status_code)
        self.assertEqual({'success': True, 'kind': 'custom', 'started': True,
                          'announced': True}, run.json)
        self.assertEqual([], self.applied)
        self.assertEqual([], self.started_actions)
        self.assertEqual(1, len(self.announced))
        self.assertEqual('custom', self.announced[0]['kind'])
        row = self._event(event_id)
        self.assertEqual('started', row['status'])
        self.assertIsNotNone(row['started_at'])
        self.assertIsNone(row['error'])

    def test_manual_run_non_race_announce_failure_still_starts(self):
        self.announce_error = OSError('no console')
        response = self._create(kind='free_roam')
        event_id = response.json['event']['id']
        run = self.client.post('/api/p0/calendar/%d/run' % event_id)
        self.assertEqual(200, run.status_code)
        self.assertFalse(run.json['announced'])
        self.assertTrue(run.json['started'])
        self.assertEqual('started', self._event(event_id)['status'])
        with backend._connect(self.db_path) as conn:
            actions = [row['action'] for row in conn.execute('SELECT action FROM audit')]
        self.assertIn('calendar.announce_error', actions)
        self.assertIn('calendar.run', actions)

    def test_manual_run_race_still_uses_lock(self):
        response = self._create(format='sprint')
        event_id = response.json['event']['id']
        response = self._create(kind='custom')
        custom_id = response.json['event']['id']
        acquired = backend._CALENDAR_RUN_LOCK.acquire(blocking=False)
        try:
            busy = self.client.post('/api/p0/calendar/%d/run' % event_id)
            # The custom event is independent of the race start lock.
            custom_run = self.client.post('/api/p0/calendar/%d/run' % custom_id)
        finally:
            backend._CALENDAR_RUN_LOCK.release()
        self.assertEqual(409, busy.status_code)
        self.assertEqual(200, custom_run.status_code)
        self.assertEqual('pending', self._event(event_id)['status'])

    def test_tick_starts_due_non_race_during_active_race_and_marks_race_missed(self):
        self._set_phase('racing')
        now = int(time.time())
        race = self._create(title='Race', format='sprint', starts_at=now - 30).json['event']
        roam = self._create(title='Roam', kind='free_roam', starts_at=now - 20).json['event']
        custom = self._create(title='Custom', kind='custom', starts_at=now - 10).json['event']

        self.app.extensions['p0_calendar_tick'](now)

        self.assertEqual('missed', self._event(race['id'])['status'])
        self.assertIn('racing', self._event(race['id'])['error'])
        self.assertEqual('started', self._event(roam['id'])['status'])
        self.assertEqual('started', self._event(custom['id'])['status'])
        self.assertEqual([], self.applied)
        self.assertEqual([], self.started_actions)
        # announce_min defaults to 0, so both non-race starts announce.
        self.assertEqual({'Roam', 'Custom'}, {item['title'] for item in self.announced})

    def test_tick_starts_race_and_non_race_when_idle(self):
        self._set_phase('idle')
        now = int(time.time())
        race = self._create(title='Race', format='sprint', starts_at=now - 30).json['event']
        roam = self._create(title='Roam', kind='free_roam', starts_at=now - 20).json['event']

        self.app.extensions['p0_calendar_tick'](now)

        self.assertEqual('started', self._event(race['id'])['status'])
        self.assertEqual('started', self._event(roam['id'])['status'])
        self.assertEqual(1, len(self.applied))
        self.assertEqual(['start_race'], self.started_actions)

    def test_tick_preannounces_all_kinds_once(self):
        self._set_phase('idle')
        now = int(time.time())
        event = self._create(title='Soon', kind='free_roam', starts_at=now + 300,
                             announce_min=10).json['event']
        self.app.extensions['p0_calendar_tick'](now)
        self.app.extensions['p0_calendar_tick'](now)
        self.assertEqual(1, len(self.announced))
        self.assertEqual('soon', self.announced[0]['title'].lower())
        self.assertEqual('pending', self._event(event['id'])['status'])

    def test_cancel_and_delete_work_for_non_race(self):
        first = self._create(kind='free_roam').json['event']
        cancel = self.client.post('/api/p0/calendar/%d/cancel' % first['id'])
        self.assertEqual(200, cancel.status_code)
        self.assertEqual('cancelled', self._event(first['id'])['status'])
        run_cancelled = self.client.post('/api/p0/calendar/%d/run' % first['id'])
        self.assertEqual(409, run_cancelled.status_code)

        second = self._create(kind='custom').json['event']
        delete = self.client.delete('/api/p0/calendar/%d' % second['id'])
        self.assertEqual(200, delete.status_code)
        self.assertIsNone(self._event(second['id']))


if __name__ == '__main__':
    unittest.main()
