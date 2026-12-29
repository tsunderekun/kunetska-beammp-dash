"""Opt-in calendar auto-start: migration, API, scheduler and UI/i18n."""

import io
import json
import os
import sqlite3
import tempfile
import time
import unittest
from unittest import mock

from flask import Flask

from dashboard import p0_backend as backend

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
I18N_DIR = os.path.join(ROOT, 'dashboard', 'static', 'i18n')
INDEX_HTML = os.path.join(ROOT, 'dashboard', 'templates', 'index.html')
P0_JS = os.path.join(ROOT, 'dashboard', 'static', 'js', 'p0.js')
P0_CSS = os.path.join(ROOT, 'dashboard', 'static', 'css', 'p0.css')
APP_PY = os.path.join(ROOT, 'dashboard', 'app.py')

NEW_I18N_KEYS = {
    'Запускать автоматически при ≥2 игроках': 'Auto-start with 2+ players',
    'Авто': 'Auto',
    'Авто-старт: вкл': 'Auto-start: on',
    'Авто-старт: выкл': 'Auto-start: off',
    'Авто-старт включён.': 'Auto-start enabled.',
    'Авто-старт выключен.': 'Auto-start disabled.',
    'Заезд запускается только вручную': 'Manual start only',
    'Без галочки заезд запускается только вручную кнопкой «Запустить».':
        'If unchecked, the race waits until you click Start.',
}

OLD_RACE_EVENTS_SQL = '''
CREATE TABLE race_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
  starts_at INTEGER NOT NULL, preset_id INTEGER, format TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'race', description TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending', announce_min INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL, created_by TEXT NOT NULL,
  started_at INTEGER, ends_at INTEGER, error TEXT
);
'''


def read(path):
    with io.open(path, encoding='utf-8') as handle:
        return handle.read()


class CalendarAutoStartMigrationTests(unittest.TestCase):
    def test_old_database_gains_auto_start_default_zero(self):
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
            self.assertIn('auto_start', columns)
            self.assertEqual(0, row['auto_start'])


class CalendarAutoStartApiTests(unittest.TestCase):
    def setUp(self):
        self._reset_pending()
        self.addCleanup(self._reset_pending)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db_path = os.path.join(self.temp.name, 'kunetska.db')
        self.beammp_dir = os.path.join(self.temp.name, 'beammp')
        os.makedirs(self.beammp_dir, exist_ok=True)
        self.state_path = os.path.join(self.temp.name, 'state.json')
        self.settings_path = os.path.join(self.temp.name, 'settings.txt')
        self.online = 2
        self.online_error = None
        self.online_hook = None
        self.applied = []
        self.started_actions = []
        self.announced = []
        self.announce_hook = None
        self.patch = mock.patch.dict(os.environ, {'KUNETSKA_DB_PATH': self.db_path})
        self.patch.start()
        self.addCleanup(self.patch.stop)

        def fake_apply(config):
            self.applied.append(dict(config))
            return {'success': True, 'config': config}, 200

        def fake_start_action(action):
            self.started_actions.append(action)
            return {'success': True, 'action': action}, 200

        def fake_announce(event):
            if self.announce_hook:
                self.announce_hook(event)
            self.announced.append(dict(event))

        def fake_online():
            if self.online_hook:
                self.online_hook()
            if self.online_error:
                raise self.online_error
            return self.online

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
            online_count=fake_online,
        )
        self.client = self.app.test_client()
        with self.client.session_transaction() as session:
            session['user'] = 'admin'

    def _reset_pending(self):
        backend._CALENDAR_START_PENDING_UNTIL = 0
        backend._CALENDAR_START_PENDING_SIGNATURE = None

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
        if (payload.get('kind', 'race') == 'race'
                and 'config_id' not in payload and 'preset_id' not in payload):
            payload['config_id'] = 'builtin:sprint'
        return self.client.post('/api/p0/calendar', json=payload)

    def _audit(self, action=None):
        with backend._connect(self.db_path) as conn:
            query = 'SELECT * FROM audit'
            params = ()
            if action is not None:
                query += ' WHERE action=?'
                params = (action,)
            rows = [dict(row) for row in conn.execute(query + ' ORDER BY id', params)]
        for row in rows:
            try:
                row['detail'] = json.loads(row['detail'])
            except (TypeError, ValueError):
                pass
        return rows

    def _set_role(self, username, role):
        with backend._connect(self.db_path) as conn:
            conn.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                         "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                         ('role:' + username, role))

    def test_create_accepts_auto_start_and_defaults_off(self):
        default = self._create(title='Default', format='sprint')
        self.assertEqual(201, default.status_code, default.json)
        self.assertIs(False, default.json['event']['auto_start'])
        self.assertEqual(0, self._event(default.json['event']['id'])['auto_start'])

        enabled = self._create(title='Auto', format='sprint', auto_start=True)
        self.assertEqual(201, enabled.status_code, enabled.json)
        self.assertIs(True, enabled.json['event']['auto_start'])
        self.assertEqual(1, self._event(enabled.json['event']['id'])['auto_start'])

        numeric = self._create(title='Numeric', format='sprint', auto_start=1)
        self.assertEqual(201, numeric.status_code, numeric.json)
        self.assertIs(True, numeric.json['event']['auto_start'])

        zero = self._create(title='Zero', format='sprint', auto_start=0)
        self.assertEqual(201, zero.status_code, zero.json)
        self.assertIs(False, zero.json['event']['auto_start'])

        listing = self.client.get('/api/p0/calendar')
        self.assertEqual(200, listing.status_code)
        flags = {item['title']: item['auto_start'] for item in listing.json['events']}
        self.assertEqual({'Default': False, 'Auto': True, 'Numeric': True, 'Zero': False}, flags)
        creates = [row['detail'] for row in self._audit('calendar.create')]
        self.assertIn(True, [detail.get('auto_start') for detail in creates])

    def test_create_validates_auto_start_values(self):
        for bad in ('yes', 2, -1, None, 1.0):
            with self.subTest(bad=bad):
                response = self._create(format='sprint', auto_start=bad)
                self.assertEqual(400, response.status_code, response.json)
                self.assertIn('auto_start must be a boolean', response.json['error'])

    def test_non_race_event_ignores_auto_start(self):
        for kind in ('free_roam', 'custom'):
            with self.subTest(kind=kind):
                response = self._create(kind=kind, auto_start=True)
                self.assertEqual(201, response.status_code, response.json)
                event = response.json['event']
                self.assertIs(False, event['auto_start'])
                self.assertEqual(0, self._event(event['id'])['auto_start'])

    def test_toggle_endpoint_updates_pending_race_and_audits(self):
        event = self._create(title='Race', format='sprint', auto_start=False).json['event']
        url = '/api/p0/calendar/%d/auto-start' % event['id']

        on = self.client.post(url, json={'auto_start': True})
        self.assertEqual(200, on.status_code, on.json)
        self.assertEqual({'success': True, 'id': event['id'], 'auto_start': True}, on.json)
        self.assertEqual(1, self._event(event['id'])['auto_start'])
        listing = self.client.get('/api/p0/calendar').json['events']
        self.assertTrue(listing[0]['auto_start'])

        off = self.client.post(url, json={'auto_start': 0})
        self.assertEqual(200, off.status_code, off.json)
        self.assertIs(False, off.json['auto_start'])
        self.assertEqual(0, self._event(event['id'])['auto_start'])

        details = [row['detail'] for row in self._audit('calendar.auto_start')]
        self.assertEqual([True, False], [detail['auto_start'] for detail in details])

    def test_toggle_endpoint_validation_and_roles(self):
        event = self._create(title='Race', format='sprint').json['event']
        url = '/api/p0/calendar/%d/auto-start' % event['id']
        self.assertEqual(400, self.client.post(url, json={}).status_code)
        for bad in ('yes', 2, None):
            self.assertEqual(400, self.client.post(url, json={'auto_start': bad}).status_code)

        missing = self.client.post('/api/p0/calendar/99999/auto-start', json={'auto_start': True})
        self.assertEqual(404, missing.status_code)

        for kind in ('free_roam', 'custom'):
            other = self._create(title='Info', kind=kind).json['event']
            response = self.client.post('/api/p0/calendar/%d/auto-start' % other['id'],
                                        json={'auto_start': True})
            self.assertEqual(409, response.status_code)
            self.assertIn('only available for race events', response.json['error'])

        cancelled = self._create(title='Cancelled', format='sprint').json['event']
        self.assertEqual(200, self.client.post('/api/p0/calendar/%d/cancel' % cancelled['id']).status_code)
        response = self.client.post('/api/p0/calendar/%d/auto-start' % cancelled['id'],
                                    json={'auto_start': True})
        self.assertEqual(409, response.status_code)

        self._set_role('viewer1', 'viewer')
        self._set_role('op1', 'operator')
        with self.client.session_transaction() as session:
            session['user'] = 'viewer1'
        denied = self.client.post(url, json={'auto_start': True})
        self.assertEqual(403, denied.status_code)
        with self.client.session_transaction() as session:
            session['user'] = 'op1'
        allowed = self.client.post(url, json={'auto_start': True})
        self.assertEqual(200, allowed.status_code, allowed.json)

    def test_tick_auto_start_waits_below_two_players_and_audits_once(self):
        self._set_phase('idle')
        now = int(time.time())
        event = self._create(title='Auto', format='sprint',
                             starts_at=now - 30, auto_start=True).json['event']
        self.online = 1

        self.app.extensions['p0_calendar_tick'](now)
        self.app.extensions['p0_calendar_tick'](now + 30)

        row = self._event(event['id'])
        self.assertEqual('pending', row['status'])
        self.assertIsNone(row['error'])
        self.assertEqual([], self.applied)
        waits = self._audit('calendar.wait_players')
        self.assertEqual(1, len(waits))
        self.assertEqual(event['id'], waits[0]['detail']['id'])
        self.assertEqual(1, waits[0]['detail']['online'])
        self.assertEqual(2, waits[0]['detail']['min'])
        self.assertEqual([], self._audit('calendar.missed'))

        self.online = 2
        self.app.extensions['p0_calendar_tick'](now + 60)
        self.assertEqual('started', self._event(event['id'])['status'])
        self.assertEqual(1, len(self.applied))
        self.assertEqual(['start_race'], self.started_actions)
        starts = self._audit('calendar.start')
        self.assertEqual(1, len(starts))
        self.assertIs(True, starts[0]['detail']['auto'])
        self.assertEqual('started', starts[0]['detail']['result'])
        self.assertEqual(1, len(self._audit('calendar.wait_players')))

    def test_tick_auto_start_treats_unknown_online_as_zero(self):
        self._set_phase('idle')
        now = int(time.time())
        event = self._create(title='Auto', format='sprint',
                             starts_at=now - 10, auto_start=True).json['event']

        self.online = None
        self.app.extensions['p0_calendar_tick'](now)
        self.assertEqual('pending', self._event(event['id'])['status'])
        self.assertEqual([], self.applied)

        self.online_error = OSError('players file unreadable')
        self.app.extensions['p0_calendar_tick'](now + 30)
        self.assertEqual('pending', self._event(event['id'])['status'])
        self.assertEqual([], self.applied)
        waits = self._audit('calendar.wait_players')
        self.assertEqual(1, len(waits))
        self.assertEqual(0, waits[0]['detail']['online'])

        self.online_error = None
        self.online = 2
        self.app.extensions['p0_calendar_tick'](now + 60)
        self.assertEqual('started', self._event(event['id'])['status'])

    def test_tick_manual_race_stays_pending_until_manual_run(self):
        self._set_phase('idle')
        now = int(time.time())
        self.online = 5
        event = self._create(title='Manual', format='sprint',
                             starts_at=now - 30, auto_start=False).json['event']
        self.app.extensions['p0_calendar_tick'](now)
        self.app.extensions['p0_calendar_tick'](now + 120)
        row = self._event(event['id'])
        self.assertEqual('pending', row['status'])
        self.assertIsNone(row['error'])
        self.assertEqual([], self.applied)
        self.assertEqual([], self.started_actions)
        self.assertEqual([], self._audit('calendar.start'))
        self.assertEqual([], self._audit('calendar.missed'))
        self.assertEqual([], self._audit('calendar.wait_players'))
        self.assertEqual([], self._audit('calendar.wait_server'))

        run = self.client.post('/api/p0/calendar/%d/run' % event['id'])
        self.assertEqual(200, run.status_code, run.json)
        self.assertEqual('started', self._event(event['id'])['status'])
        self.assertEqual(1, len(self.applied))
        self.assertEqual(['start_race'], self.started_actions)
        runs = self._audit('calendar.run')
        self.assertEqual(1, len(runs))
        self.assertIs(False, runs[-1]['detail']['auto'])

    def test_tick_manual_due_event_does_not_block_due_auto_event(self):
        self._set_phase('idle')
        now = int(time.time())
        self.online = 2
        manual = self._create(title='Manual first', format='sprint',
                              starts_at=now - 40, auto_start=False).json['event']
        auto = self._create(title='Auto second', format='sprint',
                            starts_at=now - 30, auto_start=True).json['event']
        self.app.extensions['p0_calendar_tick'](now)
        self.assertEqual('pending', self._event(manual['id'])['status'])
        self.assertEqual('started', self._event(auto['id'])['status'])
        self.assertEqual(1, len(self.applied))
        starts = self._audit('calendar.start')
        self.assertEqual(1, len(starts))
        self.assertEqual(auto['id'], starts[0]['detail']['id'])
        self.assertIs(True, starts[0]['detail']['auto'])

        self._reset_pending()
        self.app.extensions['p0_calendar_tick'](now + 30)
        self.assertEqual('pending', self._event(manual['id'])['status'])
        self.assertEqual(1, len(self.applied))

    def test_tick_skips_auto_event_toggled_off_mid_tick(self):
        self._set_phase('idle')
        now = int(time.time())
        self.online = 2
        event = self._create(title='Toggle mid tick', format='sprint',
                             starts_at=now - 30, announce_min=10,
                             auto_start=True).json['event']
        statuses = []

        def toggle_off(_event):
            response = self.client.post(
                '/api/p0/calendar/%d/auto-start' % event['id'],
                json={'auto_start': False})
            statuses.append(response.status_code)

        self.announce_hook = toggle_off
        self.app.extensions['p0_calendar_tick'](now)
        self.assertEqual([200], statuses)
        row = self._event(event['id'])
        self.assertEqual('pending', row['status'])
        self.assertEqual(0, row['auto_start'])
        self.assertIsNone(row['error'])
        self.assertEqual([], self.applied)
        self.assertEqual([], self.started_actions)
        self.assertEqual([], self._audit('calendar.start'))

    def test_tick_skips_auto_event_toggled_off_during_online_check(self):
        self._set_phase('idle')
        now = int(time.time())
        self.online = 1
        event = self._create(title='Toggle on players', format='sprint',
                             starts_at=now - 30, auto_start=True).json['event']
        statuses = []

        def toggle_off():
            response = self.client.post(
                '/api/p0/calendar/%d/auto-start' % event['id'],
                json={'auto_start': False})
            statuses.append(response.status_code)

        self.online_hook = toggle_off
        self.app.extensions['p0_calendar_tick'](now)
        self.assertEqual([200], statuses)
        row = self._event(event['id'])
        self.assertEqual('pending', row['status'])
        self.assertEqual(0, row['auto_start'])
        self.assertEqual([], self.applied)
        self.assertEqual([], self._audit('calendar.start'))
        self.assertEqual([], self._audit('calendar.missed'))
        self.assertEqual([], self._audit('calendar.wait_players'))

    def test_tick_busy_toggled_off_mid_tick_is_not_missed(self):
        self._set_phase('racing')
        now = int(time.time())
        event = self._create(title='Toggle busy', format='sprint',
                             starts_at=now - 30, announce_min=10,
                             auto_start=True).json['event']
        statuses = []

        def toggle_off(_event):
            response = self.client.post(
                '/api/p0/calendar/%d/auto-start' % event['id'],
                json={'auto_start': False})
            statuses.append(response.status_code)

        self.announce_hook = toggle_off
        self.app.extensions['p0_calendar_tick'](now)
        self.assertEqual([200], statuses)
        row = self._event(event['id'])
        self.assertEqual('pending', row['status'])
        self.assertEqual(0, row['auto_start'])
        self.assertIsNone(row['error'])
        self.assertEqual([], self.applied)
        self.assertEqual([], self._audit('calendar.missed'))

    def test_toggle_does_not_block_on_calendar_run_lock(self):
        event = self._create(title='Toggle lock', format='sprint',
                             auto_start=True).json['event']
        acquired = backend._CALENDAR_RUN_LOCK.acquire(blocking=False)
        self.assertTrue(acquired)
        try:
            response = self.client.post(
                '/api/p0/calendar/%d/auto-start' % event['id'],
                json={'auto_start': False})
        finally:
            backend._CALENDAR_RUN_LOCK.release()
        self.assertEqual(200, response.status_code, response.json)
        self.assertEqual(0, self._event(event['id'])['auto_start'])

    def test_tick_busy_phase_skips_manual_and_marks_due_auto_missed(self):
        self._set_phase('racing')
        now = int(time.time())
        manual = self._create(title='Manual busy', format='sprint',
                              starts_at=now - 40, auto_start=False).json['event']
        auto = self._create(title='Auto busy', format='sprint',
                            starts_at=now - 30, auto_start=True).json['event']
        self.app.extensions['p0_calendar_tick'](now)
        self.assertEqual('pending', self._event(manual['id'])['status'])
        self.assertIsNone(self._event(manual['id'])['error'])
        self.assertEqual('missed', self._event(auto['id'])['status'])
        missed = self._audit('calendar.missed')
        self.assertEqual(1, len(missed))
        self.assertEqual(auto['id'], missed[0]['detail']['id'])
        self.assertEqual([], self.applied)

    def test_tick_due_manual_event_still_preannounces_once(self):
        self._set_phase('idle')
        now = int(time.time())
        event = self._create(title='Manual soon', format='sprint',
                             starts_at=now + 300, announce_min=10,
                             auto_start=False).json['event']
        self.app.extensions['p0_calendar_tick'](now)
        self.app.extensions['p0_calendar_tick'](now)
        self.assertEqual(1, len(self.announced))
        self.assertEqual(event['id'], self.announced[0]['id'])
        self.assertEqual('pending', self._event(event['id'])['status'])

    def test_tick_busy_phase_marks_due_auto_event_missed(self):
        self._set_phase('racing')
        now = int(time.time())
        self.online = 0
        event = self._create(title='Auto busy', format='sprint',
                             starts_at=now - 10, auto_start=True).json['event']
        self.app.extensions['p0_calendar_tick'](now)
        row = self._event(event['id'])
        self.assertEqual('missed', row['status'])
        self.assertIn('Server busy at scheduled start', row['error'])
        self.assertIn('racing', row['error'])
        missed = self._audit('calendar.missed')
        self.assertEqual(1, len(missed))
        self.assertEqual('racing', missed[0]['detail']['phase'])
        self.assertEqual([], self.applied)
        self.assertEqual([], self._audit('calendar.wait_players'))

    def test_tick_auto_start_waits_for_future_event(self):
        self._set_phase('idle')
        now = int(time.time())
        self.online = 2
        event = self._create(title='Future', format='sprint',
                             starts_at=now + 300, auto_start=True).json['event']
        self.app.extensions['p0_calendar_tick'](now)
        self.assertEqual('pending', self._event(event['id'])['status'])
        self.assertEqual([], self.applied)
        self.assertEqual([], self._audit('calendar.wait_players'))

    def test_tick_starts_at_most_one_auto_event_per_tick(self):
        self._set_phase('idle')
        now = int(time.time())
        self.online = 2
        first = self._create(title='First', format='sprint',
                             starts_at=now - 40, auto_start=True).json['event']
        second = self._create(title='Second', format='sprint',
                              starts_at=now - 30, auto_start=True).json['event']
        self.app.extensions['p0_calendar_tick'](now)
        self.assertEqual('started', self._event(first['id'])['status'])
        self.assertEqual('pending', self._event(second['id'])['status'])
        self.assertEqual(1, len(self.applied))

        self._reset_pending()
        self.app.extensions['p0_calendar_tick'](now + 1)
        self.assertEqual('started', self._event(second['id'])['status'])
        self.assertEqual(2, len(self.applied))

    def test_tick_queued_start_blocks_auto_start_without_missing(self):
        self._set_phase('idle')
        now = int(time.time())
        self.online = 2
        event = self._create(title='Queued', format='sprint',
                             starts_at=now - 10, auto_start=True).json['event']
        backend._CALENDAR_START_PENDING_UNTIL = now + 120
        backend._CALENDAR_START_PENDING_SIGNATURE = None
        self.app.extensions['p0_calendar_tick'](now)
        self.assertEqual('pending', self._event(event['id'])['status'])
        self.assertEqual([], self.applied)
        self.assertEqual([], self._audit('calendar.missed'))

        self._reset_pending()
        self.app.extensions['p0_calendar_tick'](now + 1)
        self.assertEqual('started', self._event(event['id'])['status'])

    def test_tick_auto_event_preannounces_once(self):
        self._set_phase('idle')
        now = int(time.time())
        self.online = 0
        event = self._create(title='Soon', format='sprint',
                             starts_at=now + 300, announce_min=10, auto_start=True).json['event']
        self.app.extensions['p0_calendar_tick'](now)
        self.app.extensions['p0_calendar_tick'](now)
        self.assertEqual(1, len(self.announced))
        self.assertEqual(event['id'], self.announced[0]['id'])
        self.assertEqual('pending', self._event(event['id'])['status'])

    def test_toggle_resets_wait_audit_once_flag(self):
        self._set_phase('idle')
        now = int(time.time())
        self.online = 1
        event = self._create(title='Wait', format='sprint',
                             starts_at=now - 10, auto_start=True).json['event']
        url = '/api/p0/calendar/%d/auto-start' % event['id']
        self.app.extensions['p0_calendar_tick'](now)
        self.assertEqual(1, len(self._audit('calendar.wait_players')))
        self.assertEqual(200, self.client.post(url, json={'auto_start': False}).status_code)
        self.assertEqual(200, self.client.post(url, json={'auto_start': True}).status_code)
        self.app.extensions['p0_calendar_tick'](now + 30)
        self.assertEqual(2, len(self._audit('calendar.wait_players')))


class CalendarAutoStartIntegrationTests(unittest.TestCase):
    def test_app_passes_fresh_online_count_to_p0(self):
        app_source = (read(APP_PY)
                      + read(os.path.join(ROOT, 'dashboard', 'events_api.py')))
        self.assertIn('def _fresh_online_count():', app_source)
        self.assertIn('ids = _fresh_online_ids()', app_source)
        self.assertIn('return None if ids is None else len(ids)', app_source)
        self.assertIn('online_count=_fresh_online_count', app_source)
        backend_source = read(os.path.join(ROOT, 'dashboard', 'p0_backend.py'))
        self.assertIn('online_count=None', backend_source)

    def test_html_has_auto_start_checkbox_in_race_fields(self):
        html = read(INDEX_HTML)
        start = html.index('<section id="pane-calendar"')
        end = html.index('</section>', start)
        pane = html[start:end]
        race_start = pane.index('id="p0-calendar-race-fields"')
        race_end = pane.index('</div>', race_start)
        race_fields = pane[race_start:race_end]
        self.assertIn('id="p0-calendar-auto-start"', race_fields)
        self.assertIn('type="checkbox"', race_fields)
        self.assertIn('Запускать автоматически при ≥2 игроках', race_fields)
        self.assertIn('id="p0-calendar-auto-start-hint"', race_fields)
        self.assertIn('Без галочки заезд запускается только вручную кнопкой «Запустить».',
                      race_fields)
        self.assertIn('onchange="p0CalendarKindChanged()"', pane)

    def test_js_wires_auto_start_payload_toggle_and_badge(self):
        script = read(P0_JS)
        start = script.index('function p0CalendarKindChanged()')
        end = script.index('window.p0CalendarKindChanged =', start)
        kind_body = script[start:end]
        self.assertIn("autoStart.disabled = kind !== 'race'", kind_body)
        self.assertIn('autoStart.checked = false', kind_body)

        start = script.index('function p0CreateCalendarEvent(form)')
        end = script.index('function p0CalendarAction(', start)
        payload_body = script[start:end]
        self.assertIn("var autoStartEl = $('p0-calendar-auto-start')", payload_body)
        self.assertIn("auto_start: !!(kind === 'race' && autoStartEl && autoStartEl.checked)", payload_body)
        self.assertIn('autoStartEl.checked = false', payload_body)

        start = script.index('function p0RenderCalendarCard(item)')
        end = script.index('function p0CalendarSortMs(', start)
        card_body = script[start:end]
        self.assertIn('data-p0-action="calendar-auto-start"', card_body)
        self.assertNotIn('p0-calendar-auto-badge', card_body)
        self.assertIn("'Авто-старт: вкл'", card_body)
        self.assertIn("'Авто-старт: выкл'", card_body)
        self.assertIn("'Заезд запускается только вручную'", card_body)
        self.assertIn("'Запускать автоматически при ≥2 игроках'", card_body)
        self.assertIn('autoStartTitle', card_body)

        self.assertIn('function p0CalendarToggleAutoStart(id, button)', script)
        toggle_start = script.index('function p0CalendarToggleAutoStart(id, button)')
        toggle_end = script.index('function p0FillTimelineRaceFilter()', toggle_start)
        toggle_body = script[toggle_start:toggle_end]
        self.assertIn("'/auto-start'", toggle_body)
        self.assertIn('p0JsonBody({ auto_start: next })', toggle_body)
        self.assertIn('p0LoadCalendar()', toggle_body)
        self.assertIn("action === 'calendar-auto-start'", script)
        self.assertIn("p0CalendarToggleAutoStart(el.getAttribute('data-id'), el)", script)

    def test_css_has_auto_start_styles(self):
        css = read(P0_CSS)
        self.assertIn('.p0-calendar-auto-start-field', css)
        self.assertIn('.p0-calendar-auto-badge', css)

    def test_all_locales_have_auto_start_keys(self):
        for name in ('en.json', 'ru.json', 'de.json', 'es.json', 'fr.json', 'pl.json', 'pt-br.json'):
            with self.subTest(locale=name):
                data = json.loads(read(os.path.join(I18N_DIR, name)))
                for key in NEW_I18N_KEYS:
                    self.assertIn(key, data)
                    self.assertIsInstance(data[key], str)
                    self.assertTrue(data[key].strip())
        ru = json.loads(read(os.path.join(I18N_DIR, 'ru.json')))
        en = json.loads(read(os.path.join(I18N_DIR, 'en.json')))
        for key in NEW_I18N_KEYS:
            self.assertEqual(key, ru[key])
        for key, value in NEW_I18N_KEYS.items():
            self.assertEqual(value, en[key])


if __name__ == '__main__':
    unittest.main()
