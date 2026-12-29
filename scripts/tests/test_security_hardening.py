"""Security hardening: XFF/login limit, SSRF target checks, CSRF, runtime fallback."""
import copy
import json
import os
import shutil
import stat
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from scripts.tests.dashboard_fixture import app as dashboard
from dashboard import notify
from dashboard import p0_runtime
from dashboard import panel_api
from dashboard import proxy

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class ClientIpAndLoginLimitTests(unittest.TestCase):
    def setUp(self):
        self._old_proxies = set(dashboard.DASHBOARD_TRUSTED_PROXIES)
        dashboard._login_failures.clear()
        self.addCleanup(self._restore)

    def _restore(self):
        dashboard.DASHBOARD_TRUSTED_PROXIES = self._old_proxies
        dashboard._login_failures.clear()

    def _client_ip(self, remote, forwarded=None):
        headers = {}
        if forwarded is not None:
            headers['X-Forwarded-For'] = forwarded
        with dashboard.app.test_request_context(
                '/', environ_base={'REMOTE_ADDR': remote}, headers=headers):
            return dashboard._client_ip()

    def test_xff_uses_rightmost_untrusted_hop(self):
        with mock.patch.object(dashboard, 'DASHBOARD_TRUSTED_PROXIES', {'10.0.0.1', '10.0.0.2'}):
            self.assertEqual('203.0.113.5',
                             self._client_ip('10.0.0.1', '198.51.100.1, 203.0.113.5'))
            # Trusted proxy chain: skip configured proxies from the right.
            self.assertEqual('203.0.113.5',
                             self._client_ip('10.0.0.1', '198.51.100.9, 203.0.113.5, 10.0.0.2'))
            # Malformed right-most hop: fall back to the peer, not an earlier
            # attacker-controlled value.
            self.assertEqual('10.0.0.1',
                             self._client_ip('10.0.0.1', '198.51.100.1, not-an-ip'))
            # Untrusted direct peer ignores the header completely.
            self.assertEqual('192.0.2.9',
                             self._client_ip('192.0.2.9', '203.0.113.5'))
            self.assertEqual('10.0.0.1', self._client_ip('10.0.0.1', ''))

    def test_spoofed_first_xff_cannot_bypass_login_lock(self):
        client = dashboard.app.test_client()
        with mock.patch.object(dashboard, 'DASHBOARD_TRUSTED_PROXIES', {'10.0.0.1'}), \
                mock.patch.object(dashboard, 'local_authenticate', return_value=None), \
                mock.patch.object(dashboard, '_pam_authenticate', return_value=False), \
                mock.patch.object(panel_api, 'time') as fake_time:
            fake_time.sleep = lambda *_a, **_k: None
            for index in range(dashboard.LOGIN_MAX_FAILURES):
                response = client.post(
                    '/login', data={'username': 'ladmin', 'password': 'bad'},
                    headers={'X-Forwarded-For': '198.51.100.%d, 203.0.113.9' % index},
                    environ_base={'REMOTE_ADDR': '10.0.0.1'})
                self.assertEqual(200, response.status_code)
            with mock.patch.object(dashboard, '_pam_authenticate', return_value=True) as pam:
                response = client.post(
                    '/login', data={'username': 'ladmin', 'password': 'ok'},
                    headers={'X-Forwarded-For': '203.0.113.200, 203.0.113.9'},
                    environ_base={'REMOTE_ADDR': '10.0.0.1'})
                self.assertIn('Слишком много попыток', response.get_data(as_text=True))
                pam.assert_not_called()

    def test_login_failures_are_bounded_and_expired_entries_pruned(self):
        with mock.patch.object(dashboard, 'LOGIN_FAILURES_MAX', 32):
            for index in range(200):
                dashboard._record_login_failure('198.51.100.%d' % index)
            self.assertLessEqual(len(dashboard._login_failures), 32)
        dashboard._login_failures.clear()
        now = dashboard.time.time()
        dashboard._login_failures['old'] = {
            'count': 1,
            'window_start': now - dashboard.LOGIN_FAILURE_TTL_SECONDS - 10,
            'until': 0,
        }
        dashboard._record_login_failure('new')
        self.assertNotIn('old', dashboard._login_failures)
        self.assertIn('new', dashboard._login_failures)


class CsrfTests(unittest.TestCase):
    def setUp(self):
        dashboard._login_failures.clear()
        self.addCleanup(dashboard._login_failures.clear)

    def _client(self, role='admin'):
        client = dashboard.app.test_client()
        with client.session_transaction() as session:
            session['user'] = 'tester'
            session['auth_type'] = 'local'
        return client

    def test_login_post_rejects_cross_site_metadata(self):
        client = dashboard.app.test_client()
        with mock.patch.object(dashboard, 'local_authenticate', return_value=None), \
                mock.patch.object(dashboard, '_pam_authenticate', return_value=False), \
                mock.patch.object(panel_api, 'time') as fake_time:
            fake_time.sleep = lambda *_a, **_k: None
            for headers, expected in (
                    ({'Origin': 'https://evil.example'}, 403),
                    ({'Origin': 'null'}, 403),
                    ({'Sec-Fetch-Site': 'cross-site'}, 403),
                    ({'Sec-Fetch-Site': 'same-site'}, 403),
                    ({'Origin': 'https://localhost:8443'}, 403),
                    ({'Origin': 'http://localhost'}, 200),
                    ({'Sec-Fetch-Site': 'same-origin'}, 200),
                    ({}, 200)):
                with self.subTest(headers=headers):
                    dashboard._login_failures.clear()
                    response = client.post(
                        '/login', data={'username': 'ladmin', 'password': 'bad'},
                        headers=headers, environ_base={'REMOTE_ADDR': '192.0.2.44'})
                    self.assertEqual(expected, response.status_code)
                    if expected == 403:
                        self.assertEqual('Cross-origin request rejected',
                                         response.get_json()['error'])

    def test_mutations_block_cross_origin_and_allow_same_origin(self):
        client = self._client()
        with mock.patch.object(dashboard, 'local_user_enabled', return_value=True), \
                mock.patch.object(dashboard, 'local_user_exists', return_value=False), \
                mock.patch.object(dashboard, 'user_role', return_value='admin'), \
                mock.patch.object(dashboard, 'audit_action'), \
                mock.patch.object(dashboard, '_begin_interactive_restart',
                                  return_value=({'token': 't', 'reason': 'restart',
                                                 'seconds_total': 30}, None)):
            for headers in ({'Origin': 'https://evil.example'},
                            {'Sec-Fetch-Site': 'cross-site'},
                            {'Sec-Fetch-Site': 'same-site'}):
                with self.subTest(headers=headers):
                    response = client.post('/api/server/restart-schedule',
                                           json={'reason': 'restart'}, headers=headers)
                    self.assertEqual(403, response.status_code)
                    self.assertEqual('cross_origin', response.get_json()['code'])
            response = client.post('/api/server/restart-schedule', json={'reason': 'restart'},
                                   headers={'Origin': 'http://localhost',
                                            'Sec-Fetch-Site': 'same-origin'})
            self.assertEqual(200, response.status_code)
            # GET is not rejected by CSRF.
            response = client.get('/api/status', headers={'Sec-Fetch-Site': 'cross-site'})
            self.assertEqual(200, response.status_code)

    def test_logout_and_p0_error_shape(self):
        client = self._client()
        bad = client.post('/logout', headers={'Origin': 'https://evil.example'})
        self.assertEqual(403, bad.status_code)
        self.assertEqual('Cross-origin request rejected', bad.get_json()['error'])
        # CSRF runs before auth for /api/p0/* and keeps the P0 error shape.
        anon = dashboard.app.test_client()
        bad_p0 = anon.post('/api/p0/seasons', json={},
                           headers={'Sec-Fetch-Site': 'cross-site'})
        self.assertEqual(403, bad_p0.status_code)
        body = bad_p0.get_json()
        self.assertEqual('cross_origin', body['code'])
        self.assertFalse(body['success'])
        self.assertEqual({}, body['details'])
        with mock.patch.object(dashboard, 'local_user_enabled', return_value=True), \
                mock.patch.object(dashboard, 'local_user_exists', return_value=False):
            ok = client.post('/logout', headers={'Origin': 'http://localhost'})
        self.assertEqual(302, ok.status_code)

    def test_p0_ingest_skipped_for_cross_site_get_metadata(self):
        with dashboard.app.test_request_context(
                '/api/p0/history', headers={'Sec-Fetch-Site': 'cross-site'}):
            self.assertTrue(p0_runtime._cross_site_request())
        with dashboard.app.test_request_context(
                '/api/p0/history', headers={'Origin': 'https://evil.example'}):
            self.assertTrue(p0_runtime._cross_site_request())
        with dashboard.app.test_request_context(
                '/api/p0/history', headers={'Sec-Fetch-Site': 'same-origin'}):
            self.assertFalse(p0_runtime._cross_site_request())
        with dashboard.app.test_request_context(
                '/api/p0/history', headers={'Origin': 'http://localhost'}):
            self.assertFalse(p0_runtime._cross_site_request())
        with dashboard.app.test_request_context('/api/p0/history'):
            self.assertFalse(p0_runtime._cross_site_request())


class RuntimeFallbackTests(unittest.TestCase):
    def test_no_legacy_tmp_fallback_in_sources(self):
        with open(os.path.join(ROOT, 'dashboard', 'app.py'), encoding='utf-8') as handle:
            app_source = handle.read()
        with open(os.path.join(ROOT, 'plugins', 'server', 'KunetskaEvents', 'main.lua'),
                  encoding='utf-8') as handle:
            lua_source = handle.read()
        self.assertNotIn('/tmp/kunetska_', app_source)
        self.assertNotIn('/tmp/kunetska_', lua_source)
        self.assertIn('XDG_RUNTIME_DIR', app_source)
        self.assertIn('kunetska_events_runtime', app_source)
        self.assertIn('XDG_RUNTIME_DIR', lua_source)
        self.assertIn('kunetska_events_runtime', lua_source)
        self.assertIn('runtimeFallback', lua_source)
        # Fallback players.json must not persist client IPs, and legacy /tmp
        # migration must be gone.
        self.assertIn('\'{"id":%d,"name":"%s","beammp":"%s"}\'', lua_source)
        self.assertNotIn('migrateRuntime', lua_source)
        self.assertNotIn('/tmp/kunetska_', lua_source)

    def test_events_runtime_uses_private_xdg_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            events_dir = os.path.join(tmp, 'events')
            os.makedirs(events_dir)
            # A file where runtime/ should be forces the primary path to fail.
            with open(os.path.join(events_dir, 'runtime'), 'w', encoding='utf-8') as handle:
                handle.write('not a directory')
            xdg = os.path.join(tmp, 'xdg')
            os.makedirs(xdg)
            with mock.patch.object(dashboard, 'EVENTS_DIR', events_dir), \
                    mock.patch.dict(os.environ, {'XDG_RUNTIME_DIR': xdg}):
                result = dashboard._events_runtime_dir()
                self.assertEqual(os.path.join(xdg, 'kunetska_events_runtime'), result)
                self.assertTrue(os.path.isdir(result))
                if os.name == 'posix':
                    self.assertEqual(0o700, stat.S_IMODE(os.stat(result).st_mode))

    def test_events_runtime_private_temp_fallback_without_xdg(self):
        with tempfile.TemporaryDirectory() as tmp:
            events_dir = os.path.join(tmp, 'events')
            os.makedirs(events_dir)
            with open(os.path.join(events_dir, 'runtime'), 'w', encoding='utf-8') as handle:
                handle.write('not a directory')
            xdg_file = os.path.join(tmp, 'xdg-file')
            with open(xdg_file, 'w', encoding='utf-8') as handle:
                handle.write('not a directory')
            with mock.patch.object(dashboard, 'EVENTS_DIR', events_dir), \
                    mock.patch.dict(os.environ, {'XDG_RUNTIME_DIR': xdg_file}):
                result = dashboard._events_runtime_dir()
                try:
                    self.assertIsNotNone(result)
                    self.assertTrue(os.path.isdir(result))
                    basename = os.path.basename(result)
                    self.assertTrue(basename.startswith('kunetska_events_runtime_'))
                    # mkdtemp appends a random suffix; it must not be the fixed
                    # predictable legacy path name.
                    self.assertGreater(len(basename), len('kunetska_events_runtime_'))
                    self.assertNotEqual(
                        os.path.join(tempfile.gettempdir(), 'kunetska_events_runtime'),
                        result)
                    if os.name == 'posix':
                        self.assertEqual(0o700, stat.S_IMODE(os.stat(result).st_mode))
                finally:
                    if result and os.path.isdir(result):
                        shutil.rmtree(result, ignore_errors=True)

    def test_events_runtime_path_never_uses_predictable_tmp(self):
        with mock.patch.object(dashboard, 'EVENTS_RUNTIME_DIR', None):
            path = dashboard._events_runtime_path('state.json', 'events_state.json')
            norm = path.replace('\\', '/')
            # Legacy predictable names must stay unused; an unavailable runtime
            # may only fall back to a random per-process private directory.
            for legacy in ('/tmp/kunetska_events_state.json', '/tmp/kunetska_state.json',
                           '/tmp/kunetska_cmd.txt', '/tmp/kunetska_players.json'):
                self.assertNotIn(legacy, norm)
            parent = os.path.basename(os.path.dirname(path))
            self.assertRegex(parent, r'^kunetska_unavailable_[0-9a-f]{16}$')
            self.assertTrue(path.endswith('state.json'))


class NotifySsrfTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.notifier = notify.Notifier(os.path.join(self.temp.name, 'notify.json'), start=False)

    def _settings_with_url(self, url):
        settings = copy.deepcopy(notify.DEFAULTS)
        settings['targets']['generic'].update(enabled=True, url=url)
        return settings

    def test_validate_rejects_private_and_local_targets(self):
        blocked = (
            'http://127.0.0.1/hook', 'http://127.0.0.2:8080/hook',
            'http://10.0.0.5/hook', 'http://172.16.0.1/hook',
            'http://192.168.1.1/hook', 'http://169.254.169.254/latest',
            'http://0.0.0.0/hook', 'http://224.0.0.1/hook',
            'http://[::1]/hook', 'http://[::]/hook', 'http://[::ffff:127.0.0.1]/hook',
            'http://[fe80::1]/hook', 'http://[fc00::1]/hook', 'http://[ff02::1]/hook',
            'http://localhost/hook', 'http://foo.localhost/hook',
            'https://user:pass@example.test/hook',
        )
        for url in blocked:
            with self.subTest(url=url), self.assertRaises(ValueError):
                notify._validate(self._settings_with_url(url))
        for url in ('https://example.test/hook', 'https://93.184.216.34/hook'):
            with self.subTest(url=url):
                notify._validate(self._settings_with_url(url))
        with self.assertRaises(ValueError):
            self.notifier.save({'targets': {'generic': {'enabled': True,
                                                          'url': 'http://127.0.0.1/x'}}})

    def test_disabled_legacy_private_url_does_not_break_load_or_status(self):
        settings = copy.deepcopy(notify.DEFAULTS)
        settings['enabled'] = True
        settings['targets']['generic'].update(enabled=False, url='http://127.0.0.1/legacy')
        settings['targets']['discord'].update(enabled=True, url='https://discord.com/api/webhooks/1/x')
        with open(self.notifier.path, 'w', encoding='utf-8') as handle:
            json.dump(settings, handle)
        loaded = self.notifier._load()
        self.assertFalse(loaded['targets']['generic']['enabled'])
        status = self.notifier.status()
        self.assertIn('discord', status['targets'])
        with self.assertRaises(ValueError):
            self.notifier.save({'targets': {'generic': {'enabled': True,
                                                       'url': 'http://127.0.0.1/legacy'}}})

    def test_send_blocks_private_resolution_without_request(self):
        self.notifier.save({'targets': {
            'generic': {'enabled': True, 'url': 'https://evil.example/hook'}}})
        for resolved in (['127.0.0.1'], ['93.184.216.34', '10.0.0.1'],
                         ['::1'], ['::ffff:192.168.1.1'], ['169.254.169.254']):
            with self.subTest(resolved=resolved), \
                    mock.patch.object(notify, '_resolve_host_ips', return_value=resolved), \
                    mock.patch.object(notify.proxy, 'request') as request:
                result = self.notifier.test()
                self.assertFalse(result['success'])
                request.assert_not_called()
        with mock.patch.object(notify, '_resolve_host_ips', side_effect=OSError('dns down')), \
                mock.patch.object(notify.proxy, 'request') as request:
            result = self.notifier.test()
            self.assertFalse(result['success'])
            request.assert_not_called()

    def test_send_allows_public_target_and_disables_redirects(self):
        self.notifier.save({'targets': {
            'discord': {'enabled': True, 'url': 'https://discord.example/hook'}}})
        with mock.patch.object(notify, '_resolve_host_ips', return_value=['93.184.216.34']) as resolve, \
                mock.patch.object(notify.proxy, 'request', return_value=(200, {}, b'{}')) as request:
            result = self.notifier.test()
        self.assertTrue(result['success'])
        resolve.assert_called_once()
        request.assert_called_once()
        self.assertIs(False, request.call_args.kwargs['follow_redirects'])

    def test_proxy_request_does_not_follow_redirects_when_disabled(self):
        hits = []

        class RedirectHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.path)
                if self.path == '/start':
                    self.send_response(302)
                    self.send_header('Location', '/target')
                    self.end_headers()
                else:
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b'ok')

            def log_message(self, *_args):
                pass

        server = ThreadingHTTPServer(('127.0.0.1', 0), RedirectHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = 'http://127.0.0.1:%d/start' % server.server_port
        status, _headers, _body = proxy.request(url, follow_redirects=False)
        self.assertEqual(302, status)
        self.assertEqual(['/start'], hits)
        hits.clear()
        status, _headers, body = proxy.request(url, follow_redirects=True)
        self.assertEqual(200, status)
        self.assertEqual(b'ok', body)
        self.assertEqual(['/start', '/target'], hits)


if __name__ == '__main__':
    unittest.main()
