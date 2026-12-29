"""Reliability of state freshness, command queue, journal rotation and history."""
import importlib
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from flask import Flask

from dashboard import events_journal
from dashboard import events_api
from dashboard import events_state
from dashboard import p0_backend as backend
from dashboard import p0_calendar
from dashboard import p0_core
from dashboard import p0_history
from dashboard import race_proposal

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / 'plugins' / 'server' / 'KunetskaEvents'
LUA_HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'reliability_server_harness.lua'
APP_PY = ROOT / 'dashboard' / 'app.py'


def _write_json(path, data):
    with open(path, 'w', encoding='utf-8') as handle:
        json.dump(data, handle)


def _append_events(path, events):
    with open(path, 'a', encoding='utf-8') as handle:
        for item in events:
            handle.write(json.dumps(item, ensure_ascii=False) + '\n')


def _race_start(race_id, **extra):
    data = {
        'race_id': race_id, 'mode': 'race', 'format': 'sprint',
        'car': 'Covet', 'track': 'Test Track',
        'participants': [{'pid': 1, 'name': 'Ann'}],
    }
    data.update(extra)
    return {'ts': 100, 'type': 'race_start', 'data': data}


def _race_end(race_id, reason='all_finished', results=None):
    return {'ts': 200, 'type': 'race_end', 'data': {
        'race_id': race_id, 'reason': reason,
        'results': results if results is not None else [],
    }}


def _incident(race_id, kind='cut', detail='x'):
    return {'ts': 150, 'type': 'incident', 'data': {
        'race_id': race_id, 'pid': 1, 'name': 'Ann', 'kind': kind,
        'detail': detail, 'other_pid': None, 'other_name': '',
    }}


class CalendarAnnouncementTests(unittest.TestCase):
    def test_race_reminder_describes_start_mode(self):
        for auto, text in ((False, 'Старт даст организатор.'),
                           (True, 'Авто-старт при двух и более игроках.')):
            with self.subTest(auto_start=auto), mock.patch.object(events_api, '_dep') as deps:
                events_api.announce_calendar_event({'kind': 'race', 'title': 'Спринт', 'auto_start': auto})
                deps.send_screen_command.assert_called_once_with(f'say Запланирован заезд «Спринт». {text}')


class EventsStateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state_path = os.path.join(self.temp.name, 'state.json')
        self.running = True
        self.runtime = SimpleNamespace(
            events_state_path=self.state_path,
            process_state=lambda: {'running': self.running},
        )

    def _set(self, payload, age=0):
        _write_json(self.state_path, payload)
        if age:
            stamp = time.time() - age
            os.utime(self.state_path, (stamp, stamp))

    def test_fresh_idle_and_running(self):
        self._set({'phase': 'idle'})
        result = events_state.read_events_state(self.runtime)
        state, fresh, updated_at, running = result[:4]
        self.assertEqual('idle', state['phase'])
        self.assertTrue(fresh)
        self.assertIsNotNone(updated_at)
        self.assertTrue(running)
        self.assertEqual('idle', result.phase)
        self.assertFalse(result.stale_phase)

    def test_stale_active_phase_is_unknown_not_busy(self):
        self._set({'phase': 'racing'}, age=60)
        result = events_state.read_events_state(self.runtime)
        self.assertFalse(result.fresh)
        self.assertEqual('racing', result.raw_phase)
        self.assertEqual('unknown', result.phase)
        self.assertTrue(result.stale_phase)

    def test_stale_idle_phase_is_still_idle(self):
        self._set({'phase': 'idle'}, age=60)
        result = events_state.read_events_state(self.runtime)
        self.assertFalse(result.fresh)
        self.assertEqual('idle', result.phase)
        self.assertFalse(result.stale_phase)

    def test_server_process_flag(self):
        self._set({'phase': 'idle'})
        self.running = False
        result = events_state.read_events_state(self.runtime)
        self.assertTrue(result.fresh)
        self.assertFalse(result.server_running)

    def test_missing_process_checker_counts_as_running(self):
        self._set({'phase': 'idle'})
        runtime = SimpleNamespace(events_state_path=self.state_path)
        self.assertTrue(events_state.read_events_state(runtime).server_running)

    def test_missing_or_invalid_file(self):
        result = events_state.read_events_state(self.runtime)
        self.assertIsNone(result.phase)
        self.assertFalse(result.fresh)
        with open(self.state_path, 'w', encoding='utf-8') as handle:
            handle.write('{bad')
        result = events_state.read_events_state(self.runtime)
        self.assertIsNone(result.phase)
        self.assertFalse(result.fresh)


class CalendarFreshnessTests(unittest.TestCase):
    def setUp(self):
        self._reset_pending()
        self.addCleanup(self._reset_pending)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db_path = os.path.join(self.temp.name, 'kunetska.db')
        self.state_path = os.path.join(self.temp.name, 'state.json')
        self.settings_path = os.path.join(self.temp.name, 'settings.txt')
        self.running = True
        self.applied = []
        self.started_actions = []
        self.start_result = None
        self.start_status = 200
        self.env = mock.patch.dict(os.environ, {'KUNETSKA_DB_PATH': self.db_path})
        self.env.start()
        self.addCleanup(self.env.stop)

        def fake_apply(config):
            self.applied.append(dict(config))
            return {'success': True, 'config': dict(config)}, 200

        def fake_start(action):
            self.started_actions.append(action)
            if self.start_result is not None:
                return self.start_result, self.start_status
            return {'success': True, 'action': action}, 200

        self.app = Flask(__name__)
        self.app.secret_key = 'test-secret'
        backend.register_p0_routes(
            self.app, os.path.join(self.temp.name, 'beammp'), self.settings_path,
            lambda *args, **kwargs: False, ['admin'],
            apply_race_preset_config=fake_apply,
            start_background=False,
            process_state=lambda: {'running': self.running},
            start_event_action=fake_start,
            events_state_path=self.state_path,
            events_path=os.path.join(self.temp.name, 'events.ndjson'),
            online_count=lambda: 2,
        )
        self.client = self.app.test_client()
        with self.client.session_transaction() as session:
            session['user'] = 'admin'

    def _reset_pending(self):
        backend._CALENDAR_START_PENDING_UNTIL = 0
        backend._CALENDAR_START_PENDING_SIGNATURE = None

    def _set_phase(self, phase, age=0):
        _write_json(self.state_path, {'phase': phase})
        if age:
            stamp = time.time() - age
            os.utime(self.state_path, (stamp, stamp))

    def _create(self, **payload):
        payload.setdefault('title', 'Race')
        payload.setdefault('config_id', 'builtin:sprint')
        payload.setdefault('starts_at', int(time.time()) + 3600)
        response = self.client.post('/api/p0/calendar', json=payload)
        self.assertEqual(201, response.status_code, response.json)
        return response.json['event']

    def _event(self, event_id):
        with backend._connect(self.db_path) as conn:
            row = conn.execute('SELECT * FROM race_events WHERE id=?', (event_id,)).fetchone()
        return dict(row)

    def _audit(self, action):
        with backend._connect(self.db_path) as conn:
            rows = [dict(row) for row in conn.execute(
                'SELECT * FROM audit WHERE action=? ORDER BY id', (action,))]
        for row in rows:
            row['detail'] = json.loads(row['detail'])
        return rows

    def test_manual_run_server_down_stays_pending(self):
        self._set_phase('idle')
        self.running = False
        event = self._create()
        response = self.client.post('/api/p0/calendar/%d/run' % event['id'])
        self.assertEqual(409, response.status_code, response.json)
        self.assertEqual('server_down', response.json['code'])
        self.assertEqual('pending', self._event(event['id'])['status'])
        self.assertEqual([], self.applied)
        self.assertEqual([], self.started_actions)
        audits = self._audit('calendar.run')
        self.assertEqual('server_down', audits[-1]['detail']['result'])

    def test_manual_run_stale_active_state_is_not_busy(self):
        self._set_phase('racing', age=60)
        event = self._create()
        response = self.client.post('/api/p0/calendar/%d/run' % event['id'])
        self.assertEqual(409, response.status_code, response.json)
        self.assertEqual('state_stale', response.json['code'])
        self.assertEqual('pending', self._event(event['id'])['status'])
        self.assertEqual([], self.started_actions)
        self.assertEqual('state_stale', self._audit('calendar.run')[-1]['detail']['result'])

    def test_manual_run_old_idle_state_is_fine(self):
        self._set_phase('idle', age=60)
        event = self._create()
        response = self.client.post('/api/p0/calendar/%d/run' % event['id'])
        self.assertEqual(200, response.status_code, response.json)
        self.assertEqual('started', self._event(event['id'])['status'])

    def test_manual_run_fresh_racing_is_busy(self):
        self._set_phase('racing')
        event = self._create()
        response = self.client.post('/api/p0/calendar/%d/run' % event['id'])
        self.assertEqual(409, response.status_code, response.json)
        self.assertIn('already active', response.json['error'])
        self.assertEqual('pending', self._event(event['id'])['status'])

    def test_tick_server_down_waits_instead_of_missing(self):
        now = int(time.time())
        self._set_phase('idle')
        self.running = False
        event = self._create(starts_at=now - 10, auto_start=True)
        self.app.extensions['p0_calendar_tick'](now)
        self.app.extensions['p0_calendar_tick'](now + 30)
        self.assertEqual('pending', self._event(event['id'])['status'])
        self.assertEqual([], self.started_actions)
        self.assertEqual([], self._audit('calendar.missed'))
        waits = self._audit('calendar.wait_server')
        self.assertEqual(1, len(waits))
        self.assertEqual('server_down', waits[0]['detail']['reason'])
        self.running = True
        self.app.extensions['p0_calendar_tick'](now + 60)
        self.assertEqual('started', self._event(event['id'])['status'])

    def test_tick_stale_active_state_waits_not_missed(self):
        now = int(time.time())
        self._set_phase('racing', age=60)
        event = self._create(starts_at=now - 10, auto_start=True)
        self.app.extensions['p0_calendar_tick'](now)
        self.assertEqual('pending', self._event(event['id'])['status'])
        self.assertEqual([], self._audit('calendar.missed'))
        waits = self._audit('calendar.wait_server')
        self.assertEqual(1, len(waits))
        self.assertEqual('state_stale', waits[0]['detail']['reason'])
        # A fresh racing snapshot still marks a due event missed as before.
        self._set_phase('racing')
        self.app.extensions['p0_calendar_tick'](now + 1)
        self.assertEqual('missed', self._event(event['id'])['status'])

    def test_transient_start_failure_keeps_event_pending(self):
        self._set_phase('idle')
        event = self._create()
        self.start_result = {'success': False, 'error': 'Server is not running',
                             'code': 'server_down'}
        self.start_status = 409
        response = self.client.post('/api/p0/calendar/%d/run' % event['id'])
        self.assertEqual(409, response.status_code, response.json)
        self.assertEqual('pending', self._event(event['id'])['status'])
        self.assertEqual('server_down', self._audit('calendar.run')[-1]['detail']['result'])


class ProposalFreshnessTests(unittest.TestCase):
    def setUp(self):
        self._reset_pending()
        self.addCleanup(self._reset_pending)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db_path = os.path.join(self.temp.name, 'kunetska.db')
        p0_core._init_db(self.db_path)
        self.state_path = os.path.join(self.temp.name, 'state.json')
        self.running = True
        self.applied = []
        self.started = []
        self.app = Flask(__name__)
        self.app.secret_key = 'test'

        def apply(config):
            self.applied.append(dict(config))
            return {'success': True, 'config': dict(config)}, 200

        def start(action):
            self.started.append(action)
            return {'success': True, 'action': action}, 200

        self.runtime = SimpleNamespace(
            db_path=self.db_path,
            runtime_dir=self.temp.name,
            events_state_path=self.state_path,
            process_state=lambda: {'running': self.running},
            apply_race_preset_config=apply,
            start_event_action=start,
            app=self.app,
            runtime_path=lambda name: os.path.join(self.temp.name, name),
        )

    def _reset_pending(self):
        p0_calendar._CALENDAR_START_PENDING_UNTIL = 0
        p0_calendar._CALENDAR_START_PENDING_SIGNATURE = None

    def _set_phase(self, phase, age=0):
        _write_json(self.state_path, {'phase': phase})
        if age:
            stamp = time.time() - age
            os.utime(self.state_path, (stamp, stamp))

    def _request(self, request_id='req-1'):
        path = os.path.join(self.temp.name, 'race_request.json')
        with open(path, 'w', encoding='utf-8') as handle:
            json.dump({'id': request_id, 'config_id': 'builtin:sprint',
                       'created': int(time.time()), 'proposer': 'Player'}, handle)
        return race_proposal.process_race_proposal_request(self.runtime)

    def test_server_down_rejected_with_server_down(self):
        self._set_phase('idle')
        self.running = False
        result = self._request()
        self.assertEqual('rejected', result['status'])
        self.assertEqual('server_down', result['reason'])
        self.assertEqual([], self.applied)
        self.assertEqual([], self.started)

    def test_stale_active_state_rejected_as_state_stale(self):
        self._set_phase('racing', age=60)
        result = self._request()
        self.assertEqual('rejected', result['status'])
        self.assertEqual('state_stale', result['reason'])
        self.assertEqual([], self.started)

    def test_old_idle_state_is_accepted(self):
        self._set_phase('idle', age=60)
        result = self._request()
        self.assertEqual('started', result['status'], result)
        self.assertEqual(['start_race'], self.started)

    def test_fresh_racing_is_busy(self):
        self._set_phase('racing')
        result = self._request()
        self.assertEqual('busy', result['reason'])
        self.assertEqual([], self.started)


class CommandQueueTests(unittest.TestCase):
    def setUp(self):
        from scripts.tests.dashboard_fixture import app as dashboard
        self.dashboard = dashboard
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.mods = os.path.join(self.temp.name, 'Server')
        os.makedirs(os.path.join(self.mods, 'KunetskaEvents'))
        with open(os.path.join(self.mods, 'KunetskaEvents', 'main.lua'), 'w',
                  encoding='utf-8') as handle:
            handle.write('-- plugin\n')
        self.cmd_path = os.path.join(self.temp.name, 'cmd.txt')

    def test_queue_refuses_when_server_down(self):
        with mock.patch.object(self.dashboard, 'SERVER_MODS_DIR', self.mods), \
             mock.patch.object(self.dashboard, 'EVENTS_CMD_PATH', self.cmd_path), \
             mock.patch.object(self.dashboard, 'get_server_process',
                               return_value={'running': False}), \
             self.dashboard.app.test_request_context('/api/events/action'):
            result = events_api._queue_events_command('STOP_RACE')
            response, status = result if isinstance(result, tuple) else (result, result.status_code)
            self.assertEqual(409, status)
            self.assertEqual('server_down', response.get_json()['code'])
            self.assertFalse(os.path.exists(self.cmd_path))
            error = events_api.queue_race_selection({'player_ids': [1]})
            self.assertIn('остановлен', error)
            self.assertFalse(os.path.exists(self.cmd_path))

    def test_append_marker_and_command_file(self):
        with mock.patch.object(self.dashboard, 'EVENTS_CMD_PATH', self.cmd_path):
            self.assertTrue(events_api.send_events_cmd('SET_TIME|12:00'))
            self.assertTrue(events_api.send_events_cmd('STOP_RACE'))
            marker = self.cmd_path + '.append'
            self.assertTrue(os.path.isfile(marker))
            with open(self.cmd_path, encoding='utf-8') as handle:
                self.assertEqual('SET_TIME|12:00\nSTOP_RACE\n', handle.read())

    def test_queue_returns_queued_when_server_running(self):
        with mock.patch.object(self.dashboard, 'SERVER_MODS_DIR', self.mods), \
             mock.patch.object(self.dashboard, 'EVENTS_CMD_PATH', self.cmd_path), \
             mock.patch.object(self.dashboard, 'get_server_process',
                               return_value={'running': True}), \
             self.dashboard.app.test_request_context('/api/events/action'):
            result = events_api._queue_events_command('STOP_RACE')
            response, status = result if isinstance(result, tuple) else (result, result.status_code)
            self.assertEqual(200, status)
            payload = response.get_json()
            self.assertTrue(payload['success'])
            self.assertTrue(payload['queued'])
            with open(self.cmd_path, encoding='utf-8') as handle:
                self.assertEqual('STOP_RACE\n', handle.read())
            self.assertTrue(os.path.isfile(self.cmd_path + '.append'))


class JournalIngestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db_path = os.path.join(self.temp.name, 'kunetska.db')
        p0_core._init_db(self.db_path)
        self.events_path = os.path.join(self.temp.name, 'events.ndjson')
        events_journal.forget_notifications(self.events_path)
        self.addCleanup(events_journal.forget_notifications, self.events_path)

    def _incidents(self):
        with p0_core._connect(self.db_path) as conn:
            return [dict(row) for row in conn.execute(
                'SELECT race_id,kind,detail FROM incidents ORDER BY id')]

    def _races(self):
        with p0_core._connect(self.db_path) as conn:
            return {row['id']: dict(row) for row in conn.execute('SELECT * FROM races')}

    def test_partial_line_retains_offset_and_no_duplicates(self):
        _append_events(self.events_path, [_race_start('r1')])
        partial = '{"ts":2,"type":"incident","data":{"race_id":"r1","pid":1,"name":"Ann","kind":"cut","detail":"a"}}\n'
        half = partial[:25]
        with open(self.events_path, 'a', encoding='utf-8') as handle:
            handle.write(half)
        result = p0_history._ingest(self.db_path, self.events_path)
        self.assertEqual(1, result['read'])
        self.assertEqual([], self._incidents())
        with p0_core._connect(self.db_path) as conn:
            saved = int(p0_core._setting(conn, 'events_offset'))
        with open(self.events_path, 'rb') as handle:
            first_line = handle.readline()
        self.assertEqual(len(first_line), saved)
        with open(self.events_path, 'a', encoding='utf-8') as handle:
            handle.write(partial[len(half):])
        result = p0_history._ingest(self.db_path, self.events_path)
        self.assertEqual(1, result['read'])
        self.assertEqual(1, len(self._incidents()))
        result = p0_history._ingest(self.db_path, self.events_path)
        self.assertEqual(0, result['read'])
        self.assertEqual(1, len(self._incidents()))

    def test_rotation_drains_old_generation_before_new_current(self):
        _append_events(self.events_path, [_race_start('r1'), _incident('r1', detail='first')])
        p0_history._ingest(self.db_path, self.events_path)
        # Tail written before rotation and not yet read.
        _append_events(self.events_path, [_incident('r1', detail='tail')])
        generation = self.events_path + '.1700000000-1'
        os.rename(self.events_path, generation)
        _append_events(self.events_path, [
            _race_end('r1'),
            _race_start('r2'),
            _incident('r2', detail='current'),
        ])
        result = p0_history._ingest(self.db_path, self.events_path)
        self.assertEqual(4, result['read'])
        incidents = [row['detail'] for row in self._incidents()]
        self.assertEqual(['first', 'tail', 'current'], incidents)
        races = self._races()
        self.assertIsNotNone(races['r1']['ended_at'])
        self.assertIn('r2', races)
        self.assertEqual(0, p0_history._ingest(self.db_path, self.events_path)['read'])
        self.assertEqual(3, len(self._incidents()))

    def test_legacy_dot_one_is_read_before_current(self):
        with open(self.events_path + '.1', 'w', encoding='utf-8') as handle:
            for item in (_race_start('old'), _race_end('old')):
                handle.write(json.dumps(item) + '\n')
        _append_events(self.events_path, [_race_start('new')])
        result = p0_history._ingest(self.db_path, self.events_path)
        self.assertEqual(3, result['read'])
        races = self._races()
        self.assertIn('old', races)
        self.assertIn('new', races)
        self.assertIsNotNone(races['old']['ended_at'])
        self.assertIsNone(races['new']['ended_at'])

    def test_recreated_file_resets_offset_by_identity(self):
        _append_events(self.events_path, [_race_start('first')])
        p0_history._ingest(self.db_path, self.events_path)
        os.remove(self.events_path)
        _append_events(self.events_path, [
            _race_start('second'), _race_end('second'), _incident('second', detail='fresh'),
        ])
        result = p0_history._ingest(self.db_path, self.events_path)
        self.assertEqual(3, result['read'])
        races = self._races()
        self.assertIn('second', races)
        self.assertIsNotNone(races['second']['ended_at'])
        self.assertEqual(['fresh'], [row['detail'] for row in self._incidents()])

    def test_recreated_file_with_reused_inode_resets_by_anchor(self):
        # Linux tmpfs often reuses the inode immediately after remove+create,
        # so st_dev:st_ino can match the previous file; the tail anchor must
        # still detect the new content and read it from the beginning.
        with mock.patch.object(events_journal, '_stat_identity', return_value='1:1'):
            _append_events(self.events_path, [_race_start('first')])
            p0_history._ingest(self.db_path, self.events_path)
            os.remove(self.events_path)
            _append_events(self.events_path, [
                _race_start('second'), _race_end('second'),
                _incident('second', detail='fresh'),
            ])
            result = p0_history._ingest(self.db_path, self.events_path)
        self.assertEqual(3, result['read'])
        races = self._races()
        self.assertIn('second', races)
        self.assertIsNotNone(races['second']['ended_at'])
        self.assertEqual(['fresh'], [row['detail'] for row in self._incidents()])

    def test_rotation_with_notifications_no_duplicates_and_context(self):
        emitted = []
        journal = events_journal.JournalNotifications(
            lambda event, data: emitted.append((event, data)),
            events_path=self.events_path)
        events_journal.register_notifications(self.events_path, journal)
        with open(self.events_path, 'w', encoding='utf-8') as handle:
            handle.write('')
        events_journal.pump(self.db_path, self.events_path, notify_journal=journal)
        _append_events(self.events_path, [_race_start('r1')])
        events_journal.pump(self.db_path, self.events_path, notify_journal=journal)
        self.assertEqual(1, len(emitted))
        self.assertEqual('race.start', emitted[0][0])
        # Rotate after the cursor; append the finish to the new current file.
        generation = self.events_path + '.1700000000-1'
        os.rename(self.events_path, generation)
        _append_events(self.events_path, [_race_end('r1', results=[])])
        events_journal.pump(self.db_path, self.events_path, notify_journal=journal)
        finishes = [item for item in emitted if item[0] == 'race.finish']
        self.assertEqual(1, len(finishes))
        data = finishes[0][1]
        self.assertEqual('r1', data['race_id'])
        self.assertEqual('Test Track', data['track'])
        self.assertEqual('sprint', data['format'])
        self.assertEqual([{'pid': 1, 'name': 'Ann'}], data['participants'])
        # Both cursors passed the generation: it is cleaned up.
        self.assertFalse(os.path.exists(generation))
        # Repeated pump never duplicates notifications or rows.
        events_journal.pump(self.db_path, self.events_path, notify_journal=journal)
        self.assertEqual(1, len([item for item in emitted if item[0] == 'race.finish']))
        self.assertEqual(1, len(self._races()))

    def test_notifications_after_panel_restart_keep_race_context(self):
        with open(self.events_path, 'w', encoding='utf-8') as handle:
            handle.write('')
        old_emitted = []
        old_journal = events_journal.JournalNotifications(
            lambda event, data: old_emitted.append((event, data)),
            events_path=self.events_path)
        events_journal.pump(self.db_path, self.events_path, notify_journal=old_journal)
        _append_events(self.events_path, [_race_start('r1')])
        events_journal.pump(self.db_path, self.events_path, notify_journal=old_journal)
        self.assertEqual(1, len(old_emitted))
        # Panel restarts: a fresh notification cursor must not re-emit the
        # start, but must recover its context for the coming finish.
        events_journal.forget_notifications(self.events_path)
        emitted = []
        journal = events_journal.JournalNotifications(
            lambda event, data: emitted.append((event, data)),
            events_path=self.events_path)
        events_journal.pump(self.db_path, self.events_path, notify_journal=journal)
        self.assertEqual([], emitted)
        _append_events(self.events_path, [_race_end('r1', results=[])])
        events_journal.pump(self.db_path, self.events_path, notify_journal=journal)
        self.assertEqual(['race.finish'], [item[0] for item in emitted])
        data = emitted[0][1]
        self.assertEqual('Test Track', data['track'])
        self.assertEqual('sprint', data['format'])
        self.assertEqual('all_finished', data['reason'])
        events_journal.pump(self.db_path, self.events_path, notify_journal=journal)
        self.assertEqual(1, len(emitted))

    def test_notify_watcher_uses_shared_pump(self):
        source = APP_PY.read_text(encoding='utf-8')
        self.assertIn('def _notify_watch():', source)
        self.assertIn('_events_journal.pump(', source)
        self.assertIn('notify_journal=journal', source)
        self.assertIn('history=history_enabled', source)
        self.assertNotIn('race_start', source)
        journal_source = (ROOT / 'dashboard' / 'events_journal.py').read_text(encoding='utf-8')
        self.assertIn('def pump(', journal_source)


def _lua_runtime():
    for name in ('lua53', 'lua54'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class ReliabilityLuaHarnessTests(unittest.TestCase):
    def test_server_reliability_harness(self):
        runtime = _lua_runtime()
        if runtime is None:
            self.skipTest('lupa with Lua 5.3 or 5.4 is required')
        temp = tempfile.mkdtemp(prefix='ke-reliability-')
        try:
            plugin = Path(temp) / 'Resources' / 'Server' / 'KunetskaEvents'
            runtime_dir = plugin / 'runtime'
            runtime_dir.mkdir(parents=True)
            shutil.copy(PLUGIN / 'main.lua', plugin / 'main.lua')
            (plugin / 'admins.txt').write_text('111111\n', encoding='utf-8')
            (plugin / 'finish_point.txt').write_text(
                '0.00|0.00|0.00|15.0|Test Finish\n', encoding='utf-8')
            (plugin / 'active_pool.txt').write_text(
                'covet|Ibishu Covet|base_a\n', encoding='utf-8')
            (plugin / 'settings.txt').write_text(
                'language=ru\nallow_repair=0\nrepair_mode=disq\nrace_format=sprint\n'
                'random_start=0\nbomzh_filter=1\nwinter_tires=0\n'
                'ready_check_enabled=0\ncountdown_sec=3\nfinish_timeout=30\n'
                'checkpoints_enabled=0\ndnf_broken=0\npowerup_mode=off\n'
                'balance_enabled=0\nfinish_radius=15\n',
                encoding='utf-8')
            # Dirty previous run: an open race_start, a closed pair, a dirty
            # state snapshot and leftover legacy commands.
            with open(runtime_dir / 'events.ndjson', 'w', encoding='utf-8') as handle:
                handle.write(json.dumps(_race_start('closed-race')) + '\n')
                handle.write(json.dumps(_race_end('closed-race')) + '\n')
                handle.write(json.dumps(_race_start(
                    'open-final', format='heat_final', stage='final',
                    track='Test · финал')) + '\n')
            _write_json(runtime_dir / 'state.json', {
                'phase': 'racing', 'race_id': 'open-final', 'race_format': 'heat_final',
            })
            (runtime_dir / 'cmd.txt').write_text('SET_RACE_FORMAT|rally\n', encoding='utf-8')
            (runtime_dir / 'cmd.txt.processing').write_text('STOP_RACE\n', encoding='utf-8')
            previous = os.getcwd()
            try:
                os.chdir(temp)
                if os.name == 'nt':
                    runtime.execute('os.execute = function() return true end')
                runtime.execute(LUA_HARNESS.read_text(encoding='utf-8'))
                text = str(runtime.globals().results_text)
                failures = int(runtime.globals().results_fail)
                prints = str(runtime.globals().prints_text)
            finally:
                os.chdir(previous)
            self.assertEqual(0, failures, text + '\n--- prints ---\n' + prints)
            self.assertIn('PASS init_closes_orphan_race', text)
            self.assertIn('PASS init_archives_leftover_commands', text)
            self.assertIn('PASS init_state_is_idle', text)
            self.assertIn('PASS append_mode_processes_commands', text)
            self.assertIn('PASS append_mode_partial_line_waits', text)
            self.assertIn('PASS append_mode_multiple_commands', text)
            self.assertIn('PASS append_mode_does_not_reprocess', text)
            self.assertIn('PASS rotation_keeps_generations', text)
            self.assertIn('PASS rotation_unique_names', text)
        finally:
            shutil.rmtree(temp, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
