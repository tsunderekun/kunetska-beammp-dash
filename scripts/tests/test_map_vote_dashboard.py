"""Dashboard side of the in-game map vote (v1.1.71).

The dashboard publishes map_options.txt for the HUD and consumes the
server plugin's map_request.json through the same map-change path as
POST /api/maps/set.
"""
import json
import os
import tempfile
import time
import unittest
from unittest import mock

from scripts.tests.dashboard_fixture import app as dashboard
from dashboard import map_vote

_REAL_PROCESS_MAP_VOTE_REQUEST = dashboard.process_map_vote_request


class FakeThread:
    def __init__(self, target=None, daemon=None, name=None):
        self.target = target
        self.daemon = daemon
        self.name = name
        self.started = False
        self.alive = False

    def start(self):
        self.started = True
        self.alive = True

    def is_alive(self):
        return self.alive


class MapVoteDashboardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.runtime = os.path.join(self.root, 'runtime')
        os.makedirs(self.runtime)
        self.config_path = os.path.join(self.root, 'ServerConfig.toml')
        with open(self.config_path, 'w', encoding='utf-8') as handle:
            handle.write('Map = "/levels/east_coast_usa/info.json"\n')
        self.req_path = os.path.join(self.runtime, 'map_request.json')
        self.result_path = os.path.join(self.runtime, 'map_request_result.json')
        self.options_path = os.path.join(self.runtime, 'map_options.txt')

        # Keep the real background watcher from racing tests against their
        # temporary runtime directory.
        quiet = mock.patch.object(dashboard, 'process_map_vote_request',
                                  return_value=None)
        quiet.start()
        self.addCleanup(quiet.stop)

        self.restarts = []
        self.restart_snapshot = {
            'active': True,
            'reason': 'map',
            'token': 'restart-token',
            'seconds_left': 30,
            'seconds_total': 30,
        }

        def begin_restart(reason):
            self.restarts.append(reason)
            return dict(self.restart_snapshot, reason=reason), None

        self.mod_maps = [
            {
                'name': 'Mod A | Bad\nName',
                'path': '/levels/mod_a/info.json',
                'type': 'mod',
                'enabled': True,
            },
            {
                'name': 'Duplicate Stock Mod',
                'path': '/levels/west_coast_usa/info.json',
                'type': 'mod',
                'enabled': True,
            },
            {
                'name': 'Duplicate Mod A',
                'path': '/levels/mod_a/info.json',
                'type': 'mod',
                'enabled': True,
            },
            {
                'name': 'Disabled Map',
                'path': '/levels/disabled/info.json',
                'type': 'mod',
                'enabled': False,
            },
        ]

        self.begin_patch = mock.patch.object(
            dashboard, '_begin_interactive_restart', side_effect=begin_restart)
        self.begin_patch.start()
        self.addCleanup(self.begin_patch.stop)

        self.clear_finish = mock.Mock(return_value=True)
        self.audit = mock.Mock()

        patchers = [
            mock.patch.multiple(
                dashboard,
                EVENTS_RUNTIME_DIR=self.runtime,
                CONFIG_PATH=self.config_path,
            ),
            mock.patch.object(dashboard, 'scan_mod_maps',
                              side_effect=lambda: list(self.mod_maps)),
            mock.patch.object(dashboard, '_sync_events_winter_settings',
                              return_value=True),
            mock.patch.object(dashboard, 'clear_events_finish', self.clear_finish),
            mock.patch.object(dashboard, 'audit_action', self.audit),
            mock.patch.object(dashboard, 'local_user_exists', return_value=False),
            mock.patch.object(dashboard, 'local_user_enabled', return_value=True),
            mock.patch.object(dashboard, 'user_role', return_value='admin'),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

        self.client = dashboard.app.test_client()
        with self.client.session_transaction() as session:
            session['user'] = 'admin'
            session['auth_type'] = 'local'

    def options_lines(self):
        with open(self.options_path, encoding='utf-8') as handle:
            return handle.read().splitlines()

    def config_map(self):
        with open(self.config_path, encoding='utf-8') as handle:
            for line in handle:
                if line.strip().startswith('Map'):
                    return line.split('=', 1)[1].strip().strip('"')
        return ''

    def write_request(self, data):
        tmp_path = self.req_path + '.tmp'
        with open(tmp_path, 'w', encoding='utf-8') as handle:
            handle.write(json.dumps(data, ensure_ascii=False))
        os.replace(tmp_path, self.req_path)

    def write_raw_request(self, raw):
        with open(self.req_path, 'w', encoding='utf-8') as handle:
            handle.write(raw)

    def request_payload(self, map_path, **overrides):
        payload = {
            'id': '1700000000-abcd',
            'map': map_path,
            'name': 'Mod A',
            'proposer': 'PlayerOne',
            'yes': 3,
            'total': 3,
            'created': int(time.time()),
        }
        payload.update(overrides)
        return payload

    def audit_actions(self):
        return [call.args[1] for call in self.audit.call_args_list]

    def read_result(self):
        if not os.path.exists(self.result_path):
            return None
        with open(self.result_path, encoding='utf-8') as handle:
            return json.load(handle)

    def assert_result(self, request_id, status, reason, map_path, created):
        result = self.read_result()
        self.assertEqual({
            'id': request_id,
            'status': status,
            'reason': reason,
            'map': map_path,
            'created': created,
        }, result)
        return result

    # -------------------- map_options.txt -------------------- #

    def test_map_options_format_stock_mod_dedupe_and_sanitize(self):
        self.assertTrue(dashboard.write_map_options())
        lines = self.options_lines()
        self.assertEqual(
            'CURRENT|/levels/east_coast_usa/info.json|East Coast, USA',
            lines[0],
        )
        map_lines = lines[1:]
        self.assertTrue(all(line.startswith('MAP|') for line in map_lines))

        entries = [line.split('|', 3) for line in map_lines]
        # Every field stays exactly four pipe-separated parts.
        self.assertTrue(all(len(parts) == 4 for parts in entries))
        paths = [parts[1] for parts in entries]
        self.assertEqual(len(paths), len(set(paths)))
        self.assertIn('/levels/west_coast_usa/info.json', paths)
        self.assertIn('/levels/mod_a/info.json', paths)
        self.assertNotIn('/levels/disabled/info.json', paths)
        # Stock order is preserved and stock comes before mod maps.
        self.assertLess(paths.index('/levels/west_coast_usa/info.json'),
                        paths.index('/levels/east_coast_usa/info.json'))
        self.assertLess(paths.index('/levels/glow_city/info.json'),
                        paths.index('/levels/mod_a/info.json'))
        mod_line = [line for line in map_lines
                    if line.startswith('MAP|/levels/mod_a/info.json|')][0]
        self.assertEqual('MAP|/levels/mod_a/info.json|Mod A Bad Name|mod',
                         mod_line)
        self.assertNotIn('\r', '\n'.join(lines))

    def test_map_options_current_name_falls_back_for_unknown_map(self):
        with open(self.config_path, 'w', encoding='utf-8') as handle:
            handle.write('Map = "/levels/unknown_custom/info.json"\n')
        self.assertTrue(dashboard.write_map_options())
        self.assertEqual(
            'CURRENT|/levels/unknown_custom/info.json|unknown_custom',
            self.options_lines()[0],
        )

    def test_map_options_survives_scan_errors_and_write_failures(self):
        with mock.patch.object(dashboard, 'scan_mod_maps',
                               side_effect=RuntimeError('boom')):
            self.assertTrue(dashboard.write_map_options())
        lines = self.options_lines()
        self.assertTrue(lines[0].startswith('CURRENT|'))
        self.assertTrue(any(line.startswith('MAP|/levels/west_coast_usa/info.json|')
                            for line in lines))

        with mock.patch.object(dashboard, '_atomic_write_text',
                               side_effect=OSError('read-only')):
            self.assertFalse(dashboard.write_map_options())

    # -------------------- /api/maps and /api/maps/set -------------------- #

    def test_api_maps_get_is_read_only(self):
        # GET must not write map_options.txt (CSRF/GET side effects).
        self.assertFalse(os.path.exists(self.options_path))
        response = self.client.get('/api/maps')
        self.assertEqual(200, response.status_code)
        body = response.get_json()
        self.assertEqual('/levels/east_coast_usa/info.json', body['current_map'])
        self.assertFalse(os.path.exists(self.options_path))
        # The map change POST still publishes map_options.txt.
        with mock.patch.object(dashboard, 'set_toml_key', return_value=True):
            response = self.client.post(
                '/api/maps/set', json={'map': '/levels/mod_a/info.json'})
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertEqual('CURRENT|/levels/mod_a/info.json|Mod A Bad Name',
                         self.options_lines()[0])

    def test_api_maps_set_updates_current_and_keeps_response_shape(self):
        response = self.client.post(
            '/api/maps/set', json={'map': '/levels/mod_a/info.json'})
        self.assertEqual(200, response.status_code, response.get_json())
        body = response.get_json()
        self.assertEqual({
            'success': True,
            'current_map': '/levels/mod_a/info.json',
            'restart': {
                'active': True,
                'reason': 'map',
                'token': 'restart-token',
                'seconds_left': 30,
                'seconds_total': 30,
            },
            'finish_cleared': True,
        }, body)
        self.assertEqual(['map'], self.restarts)
        self.clear_finish.assert_called_once_with()
        self.assertEqual('/levels/mod_a/info.json', self.config_map())
        self.assertEqual(
            'CURRENT|/levels/mod_a/info.json|Mod A Bad Name',
            self.options_lines()[0],
        )

    def test_api_maps_set_same_map_skips_finish_clear(self):
        response = self.client.post(
            '/api/maps/set', json={'map': '/levels/east_coast_usa/info.json'})
        self.assertEqual(200, response.status_code)
        body = response.get_json()
        self.assertTrue(body['success'])
        self.assertFalse(body['finish_cleared'])
        self.clear_finish.assert_not_called()

    def test_api_maps_set_rejects_invalid_and_disabled_maps(self):
        for bad in ('/etc/passwd', '/levels/disabled/info.json'):
            with self.subTest(map=bad):
                response = self.client.post('/api/maps/set', json={'map': bad})
                self.assertEqual(400, response.status_code)
                self.assertEqual('/levels/east_coast_usa/info.json',
                                 self.config_map())
                self.assertEqual([], self.restarts)
                self.clear_finish.assert_not_called()

    def test_api_maps_set_conflict_does_not_write_config(self):
        with mock.patch.object(
                dashboard, '_begin_interactive_restart',
                return_value=(None, ({'error': 'scheduled'}, 409))), \
                mock.patch.object(dashboard, 'set_toml_key') as set_key:
            response = self.client.post(
                '/api/maps/set', json={'map': '/levels/mod_a/info.json'})
        self.assertEqual(409, response.status_code)
        set_key.assert_not_called()
        self.clear_finish.assert_not_called()
        self.assertEqual('/levels/east_coast_usa/info.json', self.config_map())

    # -------------------- map_request.json watcher -------------------- #

    def test_watcher_applies_valid_request_once(self):
        payload = self.request_payload(
            '/levels/mod_a/info.json',
            proposer='Bad\r\nAdmin\tName',
        )
        self.write_request(payload)
        result = _REAL_PROCESS_MAP_VOTE_REQUEST(self.req_path)
        self.assertEqual('changed', result['status'])
        self.assertFalse(os.path.exists(self.req_path))
        self.assertFalse(os.path.exists(self.req_path + '.processing'))
        self.assertEqual('/levels/mod_a/info.json', self.config_map())
        self.assertEqual(['map'], self.restarts)
        self.clear_finish.assert_called_once_with()
        self.assertEqual(
            'CURRENT|/levels/mod_a/info.json|Mod A Bad Name',
            self.options_lines()[0],
        )
        self.assertEqual(['map.vote_change'], self.audit_actions())
        audit_call = self.audit.call_args
        self.assertEqual('map_vote', audit_call.args[0])
        self.assertEqual('/levels/mod_a/info.json', audit_call.args[2]['map'])
        self.assertEqual('Bad Admin Name', audit_call.args[2]['proposer'])
        self.assertEqual('1700000000-abcd', audit_call.args[2]['id'])
        self.assert_result(
            '1700000000-abcd', 'changed', '', '/levels/mod_a/info.json',
            payload['created'])

        # A second tick must not re-apply anything.
        self.assertIsNone(_REAL_PROCESS_MAP_VOTE_REQUEST(self.req_path))
        self.assertEqual(['map'], self.restarts)
        self.assertEqual(1, self.clear_finish.call_count)
        self.assertEqual(1, self.audit.call_count)

    def test_watcher_rejects_bad_paths_and_disabled_maps(self):
        cases = [
            ('/etc/passwd', 'invalid_map_path'),
            ('/levels/not_installed/info.json', 'unknown_map'),
            ('/levels/disabled/info.json', 'unknown_map'),
        ]
        for map_path, reason in cases:
            with self.subTest(map=map_path):
                self.audit.reset_mock()
                self.write_request(self.request_payload(map_path))
                result = _REAL_PROCESS_MAP_VOTE_REQUEST(self.req_path)
                self.assertEqual('rejected', result['status'])
                self.assertEqual(reason, result['reason'])
                self.assertFalse(os.path.exists(self.req_path))
                self.assertEqual('/levels/east_coast_usa/info.json',
                                 self.config_map())
                self.assertEqual([], self.restarts)
                self.clear_finish.assert_not_called()
                self.assertEqual(['map.vote_rejected'], self.audit_actions())
                result = self.read_result()
                self.assertEqual('rejected', result['status'])
                self.assertEqual(reason, result['reason'])
                self.assertEqual('1700000000-abcd', result['id'])
                self.assertEqual(map_path, result['map'])

    def test_watcher_rejects_stale_and_invalid_created(self):
        now = int(time.time())
        stale = self.request_payload(
            '/levels/mod_a/info.json', created=now - 61)
        self.write_request(stale)
        result = _REAL_PROCESS_MAP_VOTE_REQUEST(self.req_path)
        self.assertEqual('rejected', result['status'])
        self.assertEqual('stale_request', result['reason'])
        self.assertFalse(os.path.exists(self.req_path))
        self.assertEqual('/levels/east_coast_usa/info.json',
                         self.config_map())
        self.assertEqual([], self.restarts)
        self.clear_finish.assert_not_called()
        self.assertEqual(['map.vote_rejected'], self.audit_actions())
        self.assertEqual('stale_request', self.audit.call_args.args[2]['reason'])
        result = self.read_result()
        self.assertEqual('rejected', result['status'])
        self.assertEqual('stale_request', result['reason'])
        self.assertEqual('1700000000-abcd', result['id'])
        self.assertEqual(now - 61, result['created'])

        for bad in (None, 0, -5, 'not-a-number', True, '', now + 3600):
            with self.subTest(created=bad):
                self.audit.reset_mock()
                payload = self.request_payload('/levels/mod_a/info.json')
                if bad is None:
                    payload.pop('created', None)
                else:
                    payload['created'] = bad
                self.write_request(payload)
                result = _REAL_PROCESS_MAP_VOTE_REQUEST(self.req_path)
                self.assertEqual('rejected', result['status'])
                self.assertEqual('invalid_created', result['reason'])
                self.assertFalse(os.path.exists(self.req_path))
                self.assertEqual('/levels/east_coast_usa/info.json',
                                 self.config_map())
                self.assertEqual([], self.restarts)
                self.assertEqual(['map.vote_rejected'], self.audit_actions())
                self.assertEqual('invalid_created',
                                 self.audit.call_args.args[2]['reason'])
                result = self.read_result()
                self.assertEqual('rejected', result['status'])
                self.assertEqual('invalid_created', result['reason'])
                self.assertEqual('1700000000-abcd', result['id'])

    def test_watcher_accepts_fresh_created_window(self):
        self.write_request(self.request_payload(
            '/levels/mod_a/info.json', created=int(time.time()) - 30))
        result = _REAL_PROCESS_MAP_VOTE_REQUEST(self.req_path)
        self.assertEqual('changed', result['status'])
        self.assertEqual('/levels/mod_a/info.json', self.config_map())

    def test_watcher_skips_when_map_is_already_current(self):
        self.write_request(self.request_payload(
            '/levels/east_coast_usa/info.json'))
        result = _REAL_PROCESS_MAP_VOTE_REQUEST(self.req_path)
        self.assertEqual('skipped', result['status'])
        self.assertEqual('same_map', result['reason'])
        self.assertFalse(os.path.exists(self.req_path))
        self.assertEqual([], self.restarts)
        self.clear_finish.assert_not_called()
        self.assertEqual(['map.vote_skipped'], self.audit_actions())
        result = self.read_result()
        self.assertEqual('skipped', result['status'])
        self.assertEqual('same_map', result['reason'])
        self.assertEqual('/levels/east_coast_usa/info.json', result['map'])
        self.assertEqual('1700000000-abcd', result['id'])

    def test_watcher_consumes_broken_json_without_crashing(self):
        self.write_raw_request('{not json')
        result = _REAL_PROCESS_MAP_VOTE_REQUEST(self.req_path)
        self.assertEqual('rejected', result['status'])
        self.assertEqual('invalid_json', result['reason'])
        self.assertFalse(os.path.exists(self.req_path))
        self.assertFalse(os.path.exists(self.req_path + '.processing'))
        self.assertEqual('/levels/east_coast_usa/info.json', self.config_map())
        self.assertEqual([], self.restarts)
        self.clear_finish.assert_not_called()
        self.assertEqual(['map.vote_rejected'], self.audit_actions())
        result = self.read_result()
        self.assertEqual('rejected', result['status'])
        self.assertEqual('invalid_json', result['reason'])
        self.assertEqual('', result['id'])
        self.assertEqual('', result['map'])
        # And the next tick has nothing left to chew on.
        self.assertIsNone(_REAL_PROCESS_MAP_VOTE_REQUEST(self.req_path))

        self.write_raw_request('[]')
        result = _REAL_PROCESS_MAP_VOTE_REQUEST(self.req_path)
        self.assertEqual('rejected', result['status'])
        self.assertFalse(os.path.exists(self.req_path))
        self.assertEqual('invalid_json', self.read_result()['reason'])

        # A broken body still lets the server match the pending vote by id.
        self.write_raw_request('{"id":"1700000001-beef","created":123,"map":')
        result = _REAL_PROCESS_MAP_VOTE_REQUEST(self.req_path)
        self.assertEqual('rejected', result['status'])
        result = self.read_result()
        self.assertEqual('1700000001-beef', result['id'])
        self.assertEqual(123, result['created'])
        self.assertEqual('invalid_json', result['reason'])

    def test_watcher_conflict_keeps_config_and_consumes_request(self):
        self.write_request(self.request_payload('/levels/mod_a/info.json'))
        with mock.patch.object(
                dashboard, '_begin_interactive_restart',
                return_value=(None, ({'error': 'scheduled'}, 409))):
            result = _REAL_PROCESS_MAP_VOTE_REQUEST(self.req_path)
        self.assertEqual('rejected', result['status'])
        self.assertEqual('restart_scheduled', result['reason'])
        self.assertFalse(os.path.exists(self.req_path))
        self.assertEqual('/levels/east_coast_usa/info.json', self.config_map())
        self.clear_finish.assert_not_called()
        self.assertEqual(['map.vote_rejected'], self.audit_actions())
        result = self.read_result()
        self.assertEqual('rejected', result['status'])
        self.assertEqual('restart_scheduled', result['reason'])
        self.assertEqual('/levels/mod_a/info.json', result['map'])
        self.assertIsNone(_REAL_PROCESS_MAP_VOTE_REQUEST(self.req_path))

    def test_watcher_toml_failure_cancels_restart(self):
        self.write_request(self.request_payload('/levels/mod_a/info.json'))
        with mock.patch.object(dashboard, 'set_toml_key', return_value=False), \
                mock.patch.object(dashboard, 'cancel_server_restart') as cancel:
            result = _REAL_PROCESS_MAP_VOTE_REQUEST(self.req_path)
        self.assertEqual('rejected', result['status'])
        self.assertEqual('toml_write_failed', result['reason'])
        cancel.assert_called_once_with('restart-token')
        self.assertFalse(os.path.exists(self.req_path))
        self.assertEqual('/levels/east_coast_usa/info.json', self.config_map())
        self.clear_finish.assert_not_called()
        self.assertEqual(['map.vote_rejected'], self.audit_actions())
        result = self.read_result()
        self.assertEqual('rejected', result['status'])
        self.assertEqual('toml_write_failed', result['reason'])
        self.assertEqual('/levels/mod_a/info.json', result['map'])

    def test_watcher_apply_failure_publishes_rejected_result(self):
        self.write_request(self.request_payload('/levels/mod_a/info.json'))
        with mock.patch.object(dashboard, 'apply_map_change',
                               side_effect=RuntimeError('boom')):
            result = _REAL_PROCESS_MAP_VOTE_REQUEST(self.req_path)
        self.assertEqual('rejected', result['status'])
        self.assertEqual('apply_failed', result['reason'])
        result = self.read_result()
        self.assertEqual('rejected', result['status'])
        self.assertEqual('apply_failed', result['reason'])
        self.assertEqual('1700000000-abcd', result['id'])
        self.assertEqual('/levels/mod_a/info.json', result['map'])
        self.assertEqual(['map.vote_rejected'], self.audit_actions())

    def test_watcher_result_write_failure_keeps_status(self):
        self.write_request(self.request_payload('/levels/mod_a/info.json'))
        with mock.patch.object(dashboard, '_map_vote_write_result',
                               return_value=False):
            result = _REAL_PROCESS_MAP_VOTE_REQUEST(self.req_path)
        self.assertEqual('changed', result['status'])
        self.assertEqual('/levels/mod_a/info.json', self.config_map())
        self.assertIsNone(self.read_result())

    def test_watcher_thread_is_started_once(self):
        created = []

        def make_thread(target=None, daemon=None, name=None):
            thread = FakeThread(target=target, daemon=daemon, name=name)
            created.append(thread)
            return thread

        with mock.patch.multiple(
                map_vote,
                _map_vote_watch_thread=None,
                threading=mock.Mock(Thread=make_thread,
                                    enumerate=lambda: [])):
            self.assertTrue(dashboard._start_map_vote_watcher())
            self.assertFalse(dashboard._start_map_vote_watcher())
        self.assertEqual(1, len(created))
        self.assertTrue(created[0].started)
        self.assertTrue(created[0].daemon)
        self.assertEqual('map-vote-watcher', created[0].name)
        self.assertIs(dashboard._map_vote_watch, created[0].target)


if __name__ == '__main__':
    unittest.main()
