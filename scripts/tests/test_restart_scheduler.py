"""Restart scheduler, token-bound cancel and KE language source tests."""

import importlib
import json
import os
import tempfile
import time
import unittest
from unittest import mock

with mock.patch('threading.Thread.start'):
    dashboard = importlib.import_module('dashboard.app')
    p0_backend = importlib.import_module('dashboard.p0_backend')
    server_control = importlib.import_module('dashboard.server_control')


class FakeTimer:
    """Records the delay instead of spawning a real thread."""

    instances = []

    def __init__(self, delay, function, args=(), kwargs=None):
        self.delay = delay
        self.function = function
        self.args = args
        self.daemon = False
        self.started = False
        self.cancelled = False
        FakeTimer.instances.append(self)

    def start(self):
        self.started = True

    def cancel(self):
        self.cancelled = True


class RestartSchedulerTests(unittest.TestCase):
    def setUp(self):
        layout = mock.patch.multiple(
            server_control,
            _RESTART_JOB=None,
            _RESTART_TIMER=None,
            _RESTART_LAST_FAILURE=None,
        )
        layout.start()
        self.addCleanup(layout.stop)
        FakeTimer.instances = []
        self.timer_patch = mock.patch.object(dashboard.threading, 'Timer', FakeTimer)
        self.timer_patch.start()
        self.addCleanup(self.timer_patch.stop)
        self.running = mock.patch.object(
            dashboard, 'get_server_process', return_value={'running': True})
        self.running.start()
        self.addCleanup(self.running.stop)
        self.players = mock.patch.object(
            dashboard, '_read_players_file', return_value=([], None, False))
        self.players.start()
        self.addCleanup(self.players.stop)
        # The automatic pre-restart backup is covered by test_auto_backups.py.
        self.backup = mock.patch.object(
            dashboard, '_auto_backup_before_restart', return_value=None)
        self.backup.start()
        self.addCleanup(self.backup.stop)

    def tearDown(self):
        with server_control._RESTART_LOCK:
            job = server_control._RESTART_JOB
            server_control._RESTART_JOB = None
            server_control._RESTART_TIMER = None
            server_control._RESTART_LAST_FAILURE = None
        if job:
            for timer in FakeTimer.instances:
                timer.cancelled = True

    def test_schedule_uses_one_deadline_and_token_cancel(self):
        with mock.patch.object(dashboard, 'send_screen_command', return_value=True) as chat:
            snapshot = dashboard.schedule_server_restart('map')

        self.assertTrue(snapshot['active'])
        self.assertEqual('map', snapshot['reason'])
        self.assertTrue(snapshot['token'])
        self.assertEqual(1, len(FakeTimer.instances))
        timer = FakeTimer.instances[0]
        self.assertTrue(timer.started)
        self.assertAlmostEqual(30, timer.delay, delta=2)
        # API deadline and the timer are derived from the same reservation.
        self.assertAlmostEqual(snapshot['deadline'] - time.time(), timer.delay, delta=1.5)
        self.assertIn('say ', chat.call_args[0][0])

        with self.assertRaises(dashboard.RestartScheduled) as ctx:
            dashboard.schedule_server_restart('restart')
        self.assertEqual(snapshot['token'], ctx.exception.snapshot['token'])

        cancelled, state = dashboard.cancel_server_restart('wrong-token')
        self.assertFalse(cancelled)
        self.assertEqual(snapshot['token'], state['token'])
        self.assertFalse(timer.cancelled)

        cancelled, state = dashboard.cancel_server_restart(snapshot['token'])
        self.assertTrue(cancelled)
        self.assertIsNone(state)
        self.assertTrue(timer.cancelled)
        self.assertIsNone(dashboard.restart_countdown_state())

    def test_announce_failure_cancels_the_slot(self):
        with mock.patch.object(dashboard, 'send_screen_command', return_value=False):
            with self.assertRaises(dashboard.RestartAnnounceError):
                dashboard.schedule_server_restart('mods')
        self.assertIsNone(dashboard.restart_countdown_state())
        self.assertEqual([], [t for t in FakeTimer.instances if t.started])

    def test_cancel_during_announce_does_not_start_a_timer(self):
        def announce(_message):
            with server_control._RESTART_LOCK:
                token = server_control._RESTART_JOB['token']
            dashboard.cancel_server_restart(token)
            return True

        with mock.patch.object(dashboard, 'send_screen_command', side_effect=announce):
            with self.assertRaises(dashboard.RestartCancelled):
                dashboard.schedule_server_restart('restart')
        self.assertIsNone(dashboard.restart_countdown_state())
        self.assertEqual([], [t for t in FakeTimer.instances if t.started])

    def test_stopped_server_does_not_require_a_chat_warning(self):
        with mock.patch.object(dashboard, 'get_server_process', return_value={'running': False}), \
                mock.patch.object(dashboard, 'send_screen_command') as chat:
            snapshot = dashboard.schedule_server_restart('config')
        self.assertTrue(snapshot['active'])
        chat.assert_not_called()
        dashboard.cancel_server_restart(snapshot['token'])

    def test_failed_fire_records_error_and_keeps_slot_free(self):
        with mock.patch.object(dashboard, 'send_screen_command', return_value=True):
            snapshot = dashboard.schedule_server_restart('restart')
        emit = mock.Mock()
        clear = mock.Mock()
        with mock.patch.object(dashboard, 'run_beammp_service', side_effect=RuntimeError('boom')), \
                mock.patch.object(dashboard.notifier, 'emit', emit), \
                mock.patch.object(p0_backend, 'clear_modules_pending_restart', clear):
            dashboard._restart_fire(snapshot['token'])

        self.assertIsNone(dashboard.restart_countdown_state())
        failure = dashboard.restart_last_error()
        self.assertIsNotNone(failure)
        self.assertIn('boom', failure['error'])
        emit.assert_not_called()
        clear.assert_not_called()
        # The slot is free for a retry.
        with mock.patch.object(dashboard, 'send_screen_command', return_value=True):
            retry = dashboard.schedule_server_restart('restart')
        self.assertTrue(retry['active'])
        dashboard.cancel_server_restart(retry['token'])

    def test_successful_fire_notifies_and_clears_pending(self):
        with mock.patch.object(dashboard, 'send_screen_command', return_value=True):
            snapshot = dashboard.schedule_server_restart('restart')
        emit = mock.Mock()
        clear = mock.Mock()
        with mock.patch.object(dashboard, 'run_beammp_service', return_value=0), \
                mock.patch.object(dashboard.notifier, 'emit', emit), \
                mock.patch.object(p0_backend, 'clear_modules_pending_restart', clear):
            dashboard._restart_fire(snapshot['token'])

        self.assertIsNone(dashboard.restart_countdown_state())
        self.assertIsNone(dashboard.restart_last_error())
        clear.assert_called_once_with()
        emit.assert_called_once()
        self.assertEqual('server.restart', emit.call_args[0][0])


class RestartRoutesTests(unittest.TestCase):
    def setUp(self):
        layout = mock.patch.multiple(
            server_control,
            _RESTART_JOB=None,
            _RESTART_TIMER=None,
            _RESTART_LAST_FAILURE=None,
        )
        layout.start()
        self.addCleanup(layout.stop)
        FakeTimer.instances = []
        for patcher in (
                mock.patch.object(dashboard.threading, 'Timer', FakeTimer),
                mock.patch.object(dashboard, 'get_server_process', return_value={'running': False}),
                mock.patch.object(dashboard, '_read_players_file', return_value=([], None, False)),
                mock.patch.object(dashboard, 'local_user_enabled', return_value=True),
                mock.patch.object(dashboard, 'user_role', return_value='admin'),
                mock.patch.object(dashboard, 'audit_action', return_value=None),
                mock.patch.object(dashboard, '_auto_backup_before_restart', return_value=None),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = dashboard.app.test_client()
        with self.client.session_transaction() as session:
            session['user'] = 'admin'
            session['auth_type'] = 'local'

    def tearDown(self):
        with server_control._RESTART_LOCK:
            server_control._RESTART_JOB = None
            server_control._RESTART_TIMER = None
            server_control._RESTART_LAST_FAILURE = None

    def test_conflict_and_token_bound_cancel(self):
        first = self.client.post('/api/server/restart-schedule', json={'reason': 'test'})
        self.assertEqual(200, first.status_code)
        token = first.json['restart']['token']
        self.assertTrue(token)

        second = self.client.post('/api/server/restart-schedule', json={'reason': 'test'})
        self.assertEqual(409, second.status_code)
        self.assertEqual('restart_scheduled', second.json['code'])
        self.assertEqual(token, second.json['restart']['token'])

        mismatch = self.client.post('/api/server/restart-schedule/cancel', json={'token': 'nope'})
        self.assertEqual(409, mismatch.status_code)
        self.assertEqual('restart_token_mismatch', mismatch.json['code'])
        self.assertEqual(token, mismatch.json['restart']['token'])

        cancelled = self.client.post('/api/server/restart-schedule/cancel', json={'token': token})
        self.assertEqual(200, cancelled.status_code)
        self.assertTrue(cancelled.json['cancelled'])
        self.assertIsNone(self.client.get('/api/server/restart-schedule').json['restart'])

    def test_get_reports_last_failure(self):
        with server_control._RESTART_LOCK:
            server_control._RESTART_LAST_FAILURE = {
                'token': 'deadbeef', 'reason': 'restart',
                'error': 'systemctl failed', 'at': int(time.time()),
            }
        payload = self.client.get('/api/server/restart-schedule').json
        self.assertIsNone(payload['restart'])
        self.assertIn('systemctl', payload['last_error']['error'])


class EventsLanguageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.settings = os.path.join(self.temp.name, 'settings.txt')
        self.pool = os.path.join(self.temp.name, 'pool_config.json')
        for patcher in (
                mock.patch.object(dashboard, 'EVENTS_SETTINGS_PATH', self.settings),
                mock.patch.object(dashboard, 'EVENTS_POOL_CFG_PATH', self.pool),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def write(self, path, text):
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(text)

    def test_settings_is_the_only_language_source(self):
        self.write(self.pool, json.dumps({'language': 'ru'}))
        self.write(self.settings, 'language=en\n')
        cfg, _vehicles = dashboard._build_events_pool_config([])
        self.assertEqual('en', cfg['language'])

        self.write(self.pool, json.dumps({'language': 'en'}))
        self.write(self.settings, 'language=ru\n')
        cfg, _vehicles = dashboard._build_events_pool_config([])
        self.assertEqual('ru', cfg['language'])

    def test_pool_config_does_not_persist_language(self):
        persisted = dashboard._persistable_events_pool_config(
            {'enabled_vanilla': ['pickup'], 'language': 'ru', '_warnings': ['x']})
        self.assertEqual({'enabled_vanilla': ['pickup']}, persisted)

    def test_set_language_only_on_change(self):
        self.assertEqual('SET_LANGUAGE|ru', dashboard._events_language_command(
            {'language': 'ru'}, 'en'))
        self.assertIsNone(dashboard._events_language_command(
            {'language': 'ru'}, 'ru'))
        self.assertIsNone(dashboard._events_language_command(
            {'language': 'en'}, None))

    def test_settings_written_before_set_language(self):
        base = {'language': 'en', 'ready_check_enabled': False}
        sequence = []

        def fake_write_settings(cfg):
            sequence.append(('settings', dashboard._sanitize_language(cfg.get('language'))))

        def fake_cmd(command):
            sequence.append(('cmd', command))
            return True

        client = dashboard.app.test_client()
        for patcher in (
                mock.patch.object(dashboard, 'local_user_enabled', return_value=True),
                mock.patch.object(dashboard, 'user_role', return_value='admin'),
                mock.patch.object(dashboard, 'load_events_pool_config',
                                  side_effect=lambda: (dict(base), [])),
                mock.patch.object(dashboard, 'build_active_pool_entries',
                                  return_value=(['pickup|Gavril D-Series|base'], {'active_count': 1})),
                mock.patch.object(dashboard, '_atomic_write_json', return_value=None),
                mock.patch.object(dashboard, 'write_active_pool_lines', return_value=None),
                mock.patch.object(dashboard, 'write_events_settings_file', side_effect=fake_write_settings),
                mock.patch.object(dashboard, 'send_events_cmd', side_effect=fake_cmd),
                mock.patch.object(dashboard, 'invalidate_events_pool_cache', return_value=None),
                mock.patch.object(dashboard, 'audit_action', return_value=None),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
            pass

        with client.session_transaction() as session:
            session['user'] = 'admin'
            session['auth_type'] = 'local'

        body = {
            'enabled_vanilla': ['pickup'],
            'enabled_mods': [],
            'vehicle_classes': list(dashboard.EVENTS_CLASS_KEYS),
            'transmissions': list(dashboard.EVENTS_TRANSMISSION_KEYS),
            'language': 'ru',
        }
        response = client.post('/api/events/pool', json=body)
        self.assertEqual(200, response.status_code, response.json)
        self.assertEqual('ru', response.json['config']['language'])
        self.assertIn('SET_LANGUAGE|ru', [item[1] for item in sequence if item[0] == 'cmd'])
        settings_index = [item[0] for item in sequence].index('settings')
        language_index = [item[1] for item in sequence].index('SET_LANGUAGE|ru')
        self.assertLess(settings_index, language_index)

        # The same language again must not queue a second command.
        base['language'] = 'ru'
        sequence.clear()
        response = client.post('/api/events/pool', json=body)
        self.assertEqual(200, response.status_code, response.json)
        self.assertNotIn('SET_LANGUAGE|ru', [item[1] for item in sequence if item[0] == 'cmd'])


if __name__ == '__main__':
    unittest.main()
