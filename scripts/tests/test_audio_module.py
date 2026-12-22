"""Optional audio module: blueprint, RBAC, restart hooks, UI and core boundary."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from flask import Flask, session

from dashboard import audio_module
from dashboard import p0_backend

ROOT = Path(__file__).resolve().parents[2]
APP_PY = ROOT / 'dashboard' / 'app.py'
AUDIO_MODULE_PY = ROOT / 'dashboard' / 'audio_module.py'
INDEX_HTML = ROOT / 'dashboard' / 'templates' / 'index.html'
P0_JS = ROOT / 'dashboard' / 'static' / 'js' / 'p0.js'
AUDIO_JS = ROOT / 'dashboard' / 'static' / 'js' / 'audio.js'
INSTALL_SH = ROOT / 'deploy' / 'install.sh'
I18N_DIR = ROOT / 'dashboard' / 'static' / 'i18n'
LOCALES = ('en', 'ru', 'de', 'es', 'fr', 'pl', 'pt-br')


def read(path):
    return Path(path).read_text(encoding='utf-8')


class AudioModuleFlagTests(unittest.TestCase):
    def test_enabled_by_default_and_false_values_disable(self):
        self.assertTrue(audio_module.audio_module_enabled({}))
        for value in ('1', 'true', 'on', 'yes', ' 1 '):
            self.assertTrue(audio_module.audio_module_enabled({'KUNETSKA_AUDIO': value}))
        for value in ('0', 'false', 'off', 'no', ' 0 '):
            self.assertFalse(audio_module.audio_module_enabled({'KUNETSKA_AUDIO': value}))
        self.assertFalse(audio_module.audio_module_enabled({'KUNETSKA_AUDIO_MODULE': '0'}))


class AudioBlueprintTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.client_dir = os.path.join(self.tmp.name, 'client')
        os.makedirs(self.client_dir)
        self.app = Flask(__name__)
        self.app.secret_key = 'test-secret'
        self.roles = {'admin1': 'admin', 'operator1': 'operator', 'viewer1': 'viewer'}
        self.restart_calls = []
        self.cancel_calls = []
        self.conflict = None

        def role_allows(minimum):
            return p0_backend.role_at_least(self.roles.get(session.get('user'), 'viewer'), minimum)

        def begin_restart(reason):
            self.restart_calls.append(reason)
            if self.conflict is not None:
                return None, self.conflict
            return {'token': 'tok', 'active': True, 'reason': reason}, None

        def cancel_restart(token=None):
            self.cancel_calls.append(token)

        def as_bool(value, default=False):
            if isinstance(value, bool):
                return value
            if isinstance(value, str):
                return value.strip().lower() in ('1', 'true', 'on', 'yes')
            return value == 1 if isinstance(value, int) else default

        self.bp = audio_module.register_audio_module(
            self.app, self.tmp.name, self.client_dir,
            role_allows, begin_restart, cancel_restart, as_bool)
        self.client = self.app.test_client()
        self.zip_path = os.path.join(self.client_dir, 'KunetskaMusic.zip')

    def login(self, user):
        with self.client.session_transaction() as sess:
            sess['user'] = user

    def upload(self, name='song.ogg', target='race', data=b'abc', **form):
        payload = {'file': (io.BytesIO(data), name), 'target': target}
        payload.update(form)
        return self.client.post('/api/audio/tracks', data=payload,
                                content_type='multipart/form-data')

    def test_blueprint_auth_and_role_matrix(self):
        anon = self.client.get('/api/audio/tracks')
        self.assertEqual(401, anon.status_code)
        self.assertEqual('unauthorized', anon.get_json()['code'])

        self.login('viewer1')
        listing = self.client.get('/api/audio/tracks')
        self.assertEqual(200, listing.status_code)
        self.assertTrue(listing.get_json()['success'])
        self.assertEqual(403, self.upload().status_code)
        self.login('operator1')
        uploaded = self.upload()
        self.assertEqual(200, uploaded.status_code, uploaded.get_json())
        track = uploaded.get_json()['track']
        self.assertTrue(uploaded.get_json()['restart_required'])
        self.assertTrue(os.path.isfile(self.zip_path))
        self.assertEqual(200, self.client.post('/api/audio/library/rebuild', json={}).status_code)
        denied = self.client.post('/api/audio/tracks/delete', json={'id': track['id']})
        self.assertEqual(403, denied.status_code)
        self.assertEqual('Admin role required', denied.get_json()['error'])
        self.assertEqual(403, self.client.post('/api/audio/library/clear',
                                               json={'confirm': 'clear'}).status_code)

        self.login('admin1')
        self.assertEqual(400, self.client.post('/api/audio/library/clear',
                                               json={'confirm': 'nope'}).status_code)
        deleted = self.client.post('/api/audio/tracks/delete', json={'id': track['id']})
        self.assertEqual(200, deleted.status_code, deleted.get_json())
        self.assertFalse(os.path.exists(self.zip_path))
        cleared = self.client.post('/api/audio/library/clear', json={'confirm': 'clear'})
        self.assertEqual(200, cleared.status_code, cleared.get_json())

    def test_restart_schedule_and_rollback_on_failure(self):
        self.login('operator1')
        uploaded = self.upload(restart='1')
        self.assertEqual(200, uploaded.status_code, uploaded.get_json())
        self.assertEqual(['restart'], self.restart_calls)
        self.assertEqual('tok', uploaded.get_json()['restart']['token'])

        # A failed mutation cancels the reserved slot.
        failed = self.upload(name='song.txt', restart='1')
        self.assertEqual(400, failed.status_code)
        self.assertEqual('invalid_extension', failed.get_json()['code'])
        self.assertEqual(['tok'], self.cancel_calls)

        # A busy scheduler returns the shared 409 conflict before writing.
        self.conflict = ({'success': False, 'code': 'restart_scheduled'}, 409)
        conflict = self.upload(name='song.ogg', target='night', restart='1')
        self.assertEqual(409, conflict.status_code)
        self.assertEqual('restart_scheduled', conflict.get_json()['code'])
        listing = self.client.get('/api/audio/tracks').get_json()
        self.assertEqual(0, listing['targets']['night']['count'])

    def test_rebuild_without_body_respects_restart_flag(self):
        self.login('operator1')
        response = self.client.post('/api/audio/library/rebuild')
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertEqual([], self.restart_calls)
        response = self.client.post('/api/audio/library/rebuild', json={'restart': True})
        self.assertEqual(200, response.status_code)
        self.assertEqual(['restart'], self.restart_calls)


class AudioAppBoundaryTests(unittest.TestCase):
    def test_app_registers_blueprint_by_default_and_hides_card_when_disabled(self):
        from dashboard import app as dashboard
        client = dashboard.app.test_client()
        with client.session_transaction() as sess:
            sess['user'] = 'admin'
            sess['auth_type'] = 'local'
        with mock.patch.object(dashboard, 'local_user_enabled', return_value=True), \
                mock.patch.object(dashboard, 'local_user_exists', return_value=False), \
                mock.patch.object(dashboard, 'user_role', return_value='admin'):
            listed = client.get('/api/audio/tracks')
            self.assertEqual(200, listed.status_code)
            self.assertTrue(listed.get_json()['success'])
            html = client.get('/').get_data(as_text=True)
            self.assertIn('js/audio.js', html)
            self.assertIn('id="audio-module-card"', html)
            with mock.patch.object(dashboard, 'AUDIO_MODULE_ENABLED', False):
                disabled_html = client.get('/').get_data(as_text=True)
                self.assertIn('id="audio-module-card"', disabled_html)
                self.assertNotIn('js/audio.js', disabled_html)

    def test_unauthenticated_unknown_api_path_is_404(self):
        from dashboard import app as dashboard
        client = dashboard.app.test_client()
        response = client.get('/api/audio/not-a-real-route')
        self.assertEqual(404, response.status_code)
        self.assertEqual('http_error', response.get_json()['code'])

    def test_core_app_has_no_audio_store_or_routes(self):
        source = read(APP_PY)
        self.assertNotIn('/api/audio', source)
        self.assertNotIn('AudioStore', source)
        self.assertNotIn('audio_store', source)
        self.assertIn('audio_module', source)

    def test_disabled_env_in_fresh_app_process(self):
        code = (
            "import json, sys\n"
            "sys.path.insert(0, %r)\n"
            "from unittest import mock\n"
            "with mock.patch('threading.Thread.start'):\n"
            "    import dashboard.app as d\n"
            "c = d.app.test_client()\n"
            "anon = c.get('/api/audio/tracks').status_code\n"
            "with c.session_transaction() as s:\n"
            "    s['user'] = 'admin'; s['auth_type'] = 'local'\n"
            "with mock.patch.object(d, 'local_user_enabled', return_value=True), "
            "mock.patch.object(d, 'local_user_exists', return_value=False), "
            "mock.patch.object(d, 'user_role', return_value='admin'):\n"
            "    auth = c.get('/api/audio/tracks').status_code\n"
            "    home = c.get('/').get_data(as_text=True)\n"
            "print(json.dumps({'enabled': d.AUDIO_MODULE_ENABLED, 'anon': anon, "
            "'auth': auth, 'card': 'audio-module-card' in home, "
            "'script': 'js/audio.js' in home}))\n"
        ) % str(ROOT)
        with tempfile.TemporaryDirectory() as temp:
            env = dict(os.environ, KUNETSKA_AUDIO='0', BEAMMP_DIR=temp,
                       KUNETSKA_DB_PATH=os.path.join(temp, 'test.db'),
                       KUNETSKA_NOTIFY_PATH=os.path.join(temp, 'notify.json'),
                       DASHBOARD_SECRET='test-key')
            result = subprocess.run([sys.executable, '-c', code], capture_output=True,
                                    text=True, env=env, cwd=str(ROOT), timeout=60)
        self.assertEqual(0, result.returncode, result.stderr[-1000:])
        data = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertFalse(data['enabled'])
        self.assertEqual(404, data['anon'])
        self.assertEqual(404, data['auth'])
        self.assertTrue(data['card'])
        self.assertFalse(data['script'])

    def test_missing_module_import_falls_back_without_error(self):
        code = (
            "import importlib.abc, json, sys\n"
            "class Block(importlib.abc.MetaPathFinder):\n"
            "    def find_spec(self, fullname, path, target=None):\n"
            "        if fullname in ('dashboard.audio_module', 'audio_module'):\n"
            "            raise ImportError('blocked for test')\n"
            "        return None\n"
            "sys.meta_path.insert(0, Block())\n"
            "sys.path.insert(0, %r)\n"
            "from unittest import mock\n"
            "with mock.patch('threading.Thread.start'):\n"
            "    import dashboard.app as d\n"
            "status = d.app.test_client().get('/api/audio/tracks').status_code\n"
            "print(json.dumps({'enabled': d.AUDIO_MODULE_ENABLED, 'status': status}))\n"
        ) % str(ROOT)
        with tempfile.TemporaryDirectory() as temp:
            env = dict(os.environ, BEAMMP_DIR=temp,
                       KUNETSKA_DB_PATH=os.path.join(temp, 'test.db'),
                       KUNETSKA_NOTIFY_PATH=os.path.join(temp, 'notify.json'),
                       DASHBOARD_SECRET='test-key')
            result = subprocess.run([sys.executable, '-c', code], capture_output=True,
                                    text=True, env=env, cwd=str(ROOT), timeout=60)
        self.assertEqual(0, result.returncode, result.stderr[-1000:])
        data = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertFalse(data['enabled'])
        self.assertEqual(404, data['status'])


class AudioUiBoundaryTests(unittest.TestCase):
    def test_ui_assets_are_separate_and_optional(self):
        html = read(INDEX_HTML)
        p0 = read(P0_JS)
        audio = read(AUDIO_JS)
        self.assertIn('id="audio-module-card"', html)
        self.assertIn('data-audio-module hidden', html)
        self.assertIn("filename='js/audio.js'", html)
        self.assertNotIn('/api/audio', p0)
        self.assertNotIn('modsMusicTools', p0)
        self.assertNotIn('musicInit', p0)
        for path in ('/api/audio/tracks', '/api/audio/tracks/delete',
                     '/api/audio/library/rebuild', '/api/audio/library/clear'):
            self.assertIn(path, audio)
        self.assertIn('music-file', audio)
        self.assertIn('music-target', audio)
        self.assertIn('404', audio)
        self.assertIn('audio-module-card', audio)
        for target in ('race', 'night', 'dynasty', 'mystery'):
            self.assertIn(target, audio)

    def test_installer_copies_audio_module(self):
        install = read(INSTALL_SH)
        self.assertIn('audio_module.py', install)
        self.assertIn('audio_store.py', install)

    def test_locales_keep_music_strings(self):
        keys = ('Музыка заездов', 'локальная библиотека и музыкальный архив',
                'Треков:', 'Пересобрать', 'Назначение', 'Загрузить',
                'Очистить библиотеку', 'Пока нет треков', 'Удалить этот трек?')
        for code in LOCALES:
            with (I18N_DIR / (code + '.json')).open(encoding='utf-8') as handle:
                data = json.load(handle)
            for key in keys:
                with self.subTest(locale=code, key=key):
                    self.assertTrue(isinstance(data.get(key), str) and data[key].strip())


if __name__ == '__main__':
    unittest.main()
