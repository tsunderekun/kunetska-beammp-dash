"""Regression tests for the P2 dashboard/backend fixes."""
import io
import json
import os
import re
import tempfile
import time
import unittest
import zipfile
from unittest import mock

from flask import Flask

from dashboard import app as dashboard
from dashboard import p0_backend as backend
from scripts.dashboard_assets import bundle_index, inline_script as _asset_inline_script

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
INDEX_HTML = os.path.join(ROOT, 'dashboard', 'templates', 'index.html')
P0_JS = os.path.join(ROOT, 'dashboard', 'static', 'js', 'p0.js')
I18N_DIR = os.path.join(ROOT, 'dashboard', 'static', 'i18n')


def read(path):
    with open(path, encoding='utf-8') as handle:
        return handle.read()


def inline_script(html):
    return _asset_inline_script(html)


class ReadyPhaseUiTests(unittest.TestCase):
    def setUp(self):
        self.html = bundle_index()
        self.script = inline_script(self.html)

    def test_phase_dictionaries_and_styles_include_ready(self):
        for marker in (
                "ready: 'Проверка готовности'", "ready: 'Готовность'",
                "ready: 'Подтвердите готовность в игре — отсчёт до старта'",
                '.ev-phase[data-phase="ready"]',
                '.tower-row--race[data-phase="ready"]'):
            self.assertIn(marker, self.html)
        self.assertIn("phase === 'ready' || phase === 'countdown'", self.script)
        self.assertIn("phase === 'ready' || phase === 'countdown'\n        || phase === 'racing' || phase === 'intermission'", self.script)

    def test_ready_phase_blocks_starts_and_allows_stop(self):
        start = self.script.index('function applyEventsControlState()')
        end = self.script.index('function applyRepairModeDependentControls()', start)
        body = self.script[start:end]
        self.assertIn("phase === 'ready'", body)
        self.assertIn('const phaseBusy', body)
        self.assertIn('const stopReady', body)
        self.assertIn("phase === 'ready' ? 'Идёт проверка готовности перед стартом.'", body)

        start = self.script.index('async function triggerEventAction(action, btn)')
        end = self.script.index('async function dnfParticipant', start)
        body = self.script[start:end]
        self.assertIn("const phaseBusy = phase === 'ready'", body)
        self.assertIn("const stopReady = (phase === 'ready'", body)

        # Manual finish controls are gone: the finish is picked automatically.
        self.assertNotIn('setFinishManual', self.script)
        self.assertNotIn('ev-manual-xyz', self.html)

    def test_ready_timer_uses_state_fields(self):
        status_start = self.script.index('function updateStatusRace(race, serverNow)')
        status_end = self.script.index('function applyFeatureAvailability', status_start)
        status_body = self.script[status_start:status_end]
        for marker in ("phase === 'ready'", 'st.ready_deadline', 'st.ready_total', 'st.ready_count'):
            self.assertIn(marker, status_body)

        events_start = self.script.index('async function fetchEventsStatus()')
        events_end = self.script.index('setInterval(', events_start)
        events_body = self.script[events_start:events_end]
        for marker in ("phase === 'ready'", 'st.ready_deadline', 'st.ready_count', 'st.ready_total', 'd.server_time'):
            self.assertIn(marker, events_body)

    def test_en_and_ru_cover_ready_phase_strings(self):
        en = json.loads(read(os.path.join(I18N_DIR, 'en.json')))
        ru = json.loads(read(os.path.join(I18N_DIR, 'ru.json')))
        self.assertEqual(set(en), set(ru))
        for key in (
                'Проверка готовности', 'Готовность',
                'Подтвердите готовность в игре — отсчёт до старта',
                'Проверка готовности перед стартом', 'Готовы: {count}/{total}',
                'До старта', 'Идёт проверка готовности перед стартом.',
                'как в текущих правилах'):
            with self.subTest(key=key):
                self.assertIn(key, en)
                self.assertTrue(en[key].strip())
                self.assertNotEqual(key, en[key])
                self.assertIn(key, ru)
                self.assertEqual(key, ru[key])

    def test_status_snapshot_exposes_ready_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = os.path.join(tmp, 'state.json')
            with open(state_path, 'w', encoding='utf-8') as handle:
                json.dump({
                    'phase': 'ready', 'ready_count': 1, 'ready_total': 3,
                    'ready_deadline': 123456, 'ready_required': 3,
                }, handle)
            with mock.patch.object(dashboard, 'EVENTS_STATE_PATH', state_path):
                snapshot = dashboard._status_race_snapshot()
        self.assertEqual('ready', snapshot['phase'])
        self.assertEqual(1, snapshot['ready_count'])
        self.assertEqual(3, snapshot['ready_total'])
        self.assertEqual(123456, snapshot['ready_deadline'])
        self.assertEqual(3, snapshot['ready_required'])


class PresetFairnessTests(unittest.TestCase):
    FAIRNESS = {
        'cut_mode': 'disq',
        'cut_penalty_sec': 15,
        'cut_limit': 2,
        'drag_mode': 'off',
        'drag_penalty_sec': 45,
        'drag_limit': 4,
        'free_mech_repair': False,
        'auto_dnf_delay': '15',
    }

    def setUp(self):
        backend._CALENDAR_START_PENDING_UNTIL = 0
        backend._CALENDAR_START_PENDING_SIGNATURE = None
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

        def fake_apply(config):
            self.applied.append(dict(config))
            merged = dict(config)
            return {'success': True, 'config': merged}, 200

        def fake_start_action(action):
            self.started_actions.append(action)
            return {'success': True, 'action': action}, 200

        self.app = Flask(__name__)
        self.app.secret_key = 'test-secret'
        backend.register_p0_routes(
            self.app, self.beammp_dir, self.settings_path,
            lambda *args, **kwargs: False, ['admin'],
            apply_race_preset_config=fake_apply,
            start_background=False,
            start_event_action=fake_start_action,
            events_state_path=self.state_path,
            events_path=os.path.join(self.temp.name, 'events.ndjson'),
        )
        self.client = self.app.test_client()
        with self.client.session_transaction() as session:
            session['user'] = 'admin'

    def _save_preset(self, name, config):
        return self.client.post('/api/p0/presets', json={'name': name, 'config': config})

    def test_preset_saves_validates_and_applies_fairness_fields(self):
        config = {'race_format': 'sprint'}
        config.update(self.FAIRNESS)
        response = self._save_preset('Fairness', config)
        self.assertEqual(201, response.status_code, response.json)
        preset = response.json['preset']
        for key, value in self.FAIRNESS.items():
            self.assertEqual(value, preset['config'][key], key)
        preset_id = preset['id']

        applied = self.client.post('/api/p0/presets/%d/apply' % preset_id, json={})
        self.assertEqual(200, applied.status_code, applied.json)
        self.assertEqual(1, len(self.applied))
        for key, value in self.FAIRNESS.items():
            self.assertEqual(value, self.applied[0][key], key)
            self.assertEqual(value, applied.json['config'][key], key)

    def test_preset_rejects_invalid_fairness_values(self):
        bad_configs = [
            {'cut_mode': 'bogus'},
            {'drag_mode': 1},
            {'cut_penalty_sec': 61},
            {'cut_penalty_sec': 4},
            {'cut_penalty_sec': True},
            {'cut_limit': -1},
            {'cut_limit': 11},
            {'drag_penalty_sec': 121},
            {'drag_limit': 11},
            {'drag_limit': 2.5},
            {'free_mech_repair': 'yes'},
            {'free_mech_repair': 1},
            {'auto_dnf_delay': '12'},
            {'auto_dnf_delay': 10},
        ]
        for extra in bad_configs:
            with self.subTest(extra=extra):
                response = self._save_preset('Bad', dict({'race_format': 'sprint'}, **extra))
                self.assertEqual(400, response.status_code, response.json)
        listing = self.client.get('/api/p0/presets').json['presets']
        self.assertEqual(7, len([item for item in listing if item.get('builtin')]))
        self.assertEqual([], [item for item in listing if not item.get('builtin')])

    def test_old_preset_without_fairness_keys_is_still_accepted(self):
        response = self._save_preset('Legacy', {'race_format': 'rally', 'reset_limit': 2})
        self.assertEqual(201, response.status_code, response.json)
        config = response.json['preset']['config']
        self.assertNotIn('cut_mode', config)
        self.assertNotIn('drag_mode', config)

    def test_calendar_accepts_preset_with_fairness_fields(self):
        preset = self._save_preset('Fairness', dict({'race_format': 'sprint'}, **self.FAIRNESS)).json['preset']
        response = self.client.post('/api/p0/calendar', json={
            'title': 'Fair race', 'starts_at': int(time.time()) + 3600,
            'preset_id': preset['id'],
        })
        self.assertEqual(201, response.status_code, response.json)

    def test_frontend_saves_fairness_fields_and_shows_missing_as_current(self):
        js = read(P0_JS)
        start = js.index('function p0RacePresetFormConfig()')
        end = js.index('function p0LoadModules()', start)
        body = js[start:end]
        for key, control in (
                ('cut_mode', "value('ev-cut-mode')"),
                ('cut_penalty_sec', "Number(value('ev-cut-penalty'))"),
                ('cut_limit', "Number(value('ev-cut-limit'))"),
                ('drag_mode', "value('ev-drag-mode')"),
                ('drag_penalty_sec', "Number(value('ev-drag-penalty'))"),
                ('drag_limit', "Number(value('ev-drag-limit'))"),
                ('free_mech_repair', "checked('ev-free-mech-repair')"),
                ('auto_dnf_delay', "value('ev-auto-dnf-delay') || '10'")):
            with self.subTest(field=key):
                self.assertIn("%s: %s" % (key, control), body)
        self.assertIn("return p0T('как в текущих правилах');", js)

    def test_preset_form_config_maps_select_values(self):
        js = read(P0_JS)
        start = js.index('function p0RacePresetFormConfig()')
        end = js.index('function p0LoadModules()', start)
        form = js[start:end]
        values = {
            'ev-cut-mode': 'disq', 'ev-cut-penalty': '15', 'ev-cut-limit': '2',
            'ev-drag-mode': 'off', 'ev-drag-penalty': '45', 'ev-drag-limit': '4',
        }
        harness = '\n'.join((
            'var values = ' + json.dumps(values) + ';',
            'var document = { querySelectorAll: function () { return []; } };',
            'function $(id) { return { value: values[id] }; }',
            form,
            'var cfg = p0RacePresetFormConfig();',
            'if (cfg.cut_mode !== "disq" || cfg.cut_penalty_sec !== 15 || cfg.cut_limit !== 2'
            ' || cfg.drag_mode !== "off" || cfg.drag_penalty_sec !== 45 || cfg.drag_limit !== 4) {'
            ' throw new Error(JSON.stringify(cfg)); }',
        ))
        import subprocess
        import shutil
        node = shutil.which('node')
        if not node:
            self.skipTest('node is required for the runtime check')
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'check.js')
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write(harness)
            result = subprocess.run([node, path], capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)


class CalendarPendingTests(unittest.TestCase):
    def setUp(self):
        backend._CALENDAR_START_PENDING_UNTIL = 0
        backend._CALENDAR_START_PENDING_SIGNATURE = None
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

        def fake_apply(config):
            self.applied.append(dict(config))
            return {'success': True, 'config': dict(config)}, 200

        def fake_start_action(action):
            self.started_actions.append(action)
            return {'success': True, 'action': action}, 200

        self.app = Flask(__name__)
        self.app.secret_key = 'test-secret'
        backend.register_p0_routes(
            self.app, self.beammp_dir, self.settings_path,
            lambda *args, **kwargs: False, ['admin'],
            apply_race_preset_config=fake_apply,
            start_background=False,
            start_event_action=fake_start_action,
            events_state_path=self.state_path,
            events_path=os.path.join(self.temp.name, 'events.ndjson'),
        )
        self.client = self.app.test_client()
        with self.client.session_transaction() as session:
            session['user'] = 'admin'

    def _set_phase(self, phase, **extra):
        payload = {'phase': phase}
        payload.update(extra)
        with open(self.state_path, 'w', encoding='utf-8') as handle:
            json.dump(payload, handle)

    def test_pending_start_clears_after_short_race_transition(self):
        self._set_phase('idle')
        created = self.client.post('/api/p0/presets', json={
            'name': 'Sprint scenario', 'config': {'race_format': 'sprint'},
        })
        self.assertEqual(201, created.status_code, created.json)
        preset = created.json['preset']
        event_response = self.client.post('/api/p0/calendar', json={
            'title': 'Race', 'config_id': preset['id'],
            'starts_at': int(time.time()) + 3600,
        })
        self.assertEqual(201, event_response.status_code, event_response.json)
        event = event_response.json['event']

        first = self.client.post('/api/p0/calendar/%d/run' % event['id'])
        self.assertEqual(200, first.status_code, first.json)

        # Still pending until the server reflects the queued start.
        busy = self.client.post('/api/p0/presets/%d/start' % preset['id'], json={})
        self.assertEqual(409, busy.status_code, busy.json)
        self.assertIn('queued', busy.json['error'])

        # A short race starts and stops between polls: state.json changes but
        # returns to idle. The queue flag must clear so a scenario start is not 409.
        self._set_phase('racing', elapsed=0)
        self._set_phase('idle')
        rerun = self.client.post('/api/p0/presets/%d/start' % preset['id'], json={})
        self.assertEqual(200, rerun.status_code, rerun.json)
        self.assertTrue(rerun.json['queued'])

        # Same for a calendar rerun after a short race ending in finished.
        self._set_phase('racing', elapsed=1)
        self._set_phase('finished', elapsed=2)
        again = self.client.post('/api/p0/calendar/%d/run' % event['id'])
        self.assertEqual(200, again.status_code, again.json)

class DnfDisplayTests(unittest.TestCase):
    def test_backend_persists_dnf_flag_and_js_prefers_dnf_over_dq(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, 'history.db')
            backend._init_db(db_path)
            with backend._connect(db_path) as conn:
                backend._process_event(conn, {
                    'ts': 1000, 'type': 'race_end',
                    'data': {'race_id': 'r1', 'reason': 'finished', 'results': [
                        {'pid': 1, 'name': 'A', 'place': 1, 'dnf': True, 'disq': False},
                        {'pid': 2, 'name': 'B', 'place': 2, 'dnf': True, 'disq': True},
                    ]},
                })
                rows = {
                    row['pid']: dict(row)
                    for row in conn.execute('SELECT * FROM race_results WHERE race_id=?', ('r1',))
                }
        self.assertEqual(1, rows[1]['dnf'])
        self.assertEqual(0, rows[1]['disq'])
        self.assertEqual(1, rows[2]['dnf'])
        self.assertEqual(1, rows[2]['disq'])

        js = read(P0_JS)
        self.assertIn("var status = dnf ? 'DNF' : disq ? 'DQ' : 'Финиш';", js)


class ServerPluginUploadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.server_mods = os.path.join(self.tmp.name, 'Resources', 'Server')
        self.disabled_mods = os.path.join(self.tmp.name, 'Resources', 'Server_Disabled')
        os.makedirs(self.server_mods)
        os.makedirs(self.disabled_mods)
        roles = {'admin1': 'admin', 'operator1': 'operator', 'viewer1': 'viewer'}
        patchers = [
            mock.patch.object(dashboard, 'SERVER_MODS_DIR', self.server_mods),
            mock.patch.object(dashboard, 'DISABLED_SERVER_MODS_DIR', self.disabled_mods),
            mock.patch.object(dashboard, 'user_role',
                              side_effect=lambda user: roles.get(user)),
            mock.patch.object(dashboard, 'local_user_exists', return_value=False),
            mock.patch.object(dashboard, 'local_user_enabled', return_value=True),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = dashboard.app.test_client()

    def _zip(self, entries):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as zf:
            for name, text in entries.items():
                zf.writestr(name, text)
        buf.seek(0)
        return buf

    def _upload(self, username, filename, entries):
        with self.client.session_transaction() as session:
            session['user'] = username
            session['auth_type'] = 'local'
        data = {
            'file': (self._zip(entries), filename),
            'restart': 'false',
        }
        return self.client.post(
            '/api/server-plugins/upload', data=data,
            content_type='multipart/form-data')

    def test_admin_can_upload_kunetskaevents_zip(self):
        response = self._upload('admin1', 'KunetskaEvents.zip', {
            'KunetskaEvents/main.lua': '-- main\n',
            'KunetskaEvents/config.lua': '-- config\n',
        })
        self.assertEqual(200, response.status_code, response.json)
        self.assertEqual('KunetskaEvents', response.json['name'])
        self.assertTrue(os.path.isfile(os.path.join(
            self.server_mods, 'KunetskaEvents', 'main.lua')))

    def test_non_admin_cannot_upload_kunetskaevents_zip(self):
        direct = self._upload('operator1', 'Kunetskaevents.zip', {
            'KunetskaEvents/main.lua': '-- main\n',
        })
        self.assertEqual(403, direct.status_code, direct.json)

        # A differently named archive whose top folder is KunetskaEvents is
        # protected too: server plugin uploads are admin-only.
        disguised = self._upload('operator1', 'renamed.zip', {
            'KunetskaEvents/main.lua': '-- main\n',
        })
        self.assertEqual(403, disguised.status_code, disguised.json)
        self.assertFalse(os.path.exists(os.path.join(
            self.server_mods, 'KunetskaEvents')))

    def test_admin_can_upload_disguised_kunetskaevents_and_others_still_work(self):
        disguised = self._upload('admin1', 'renamed.zip', {
            'KunetskaEvents/main.lua': '-- admin main\n',
        })
        self.assertEqual(200, disguised.status_code, disguised.json)
        self.assertEqual('KunetskaEvents', disguised.json['name'])

        other = self._upload('admin1', 'Helper.zip', {
            'Helper/main.lua': '-- helper\n',
        })
        self.assertEqual(200, other.status_code, other.json)
        self.assertEqual('Helper', other.json['name'])
        self.assertTrue(os.path.isfile(os.path.join(
            self.server_mods, 'Helper', 'main.lua')))

    def test_extract_helper_protects_by_default(self):
        path = os.path.join(self.tmp.name, 'protected.zip')
        with zipfile.ZipFile(path, 'w') as zf:
            zf.writestr('KunetskaEvents/main.lua', '-- main\n')
        with self.assertRaises(ValueError):
            dashboard.extract_server_plugin_zip(path, 'KunetskaEvents')
        self.assertEqual(
            'KunetskaEvents',
            dashboard.extract_server_plugin_zip(path, 'KunetskaEvents', allow_protected=True))


class SmallP2UiTests(unittest.TestCase):
    def test_load_plugin_file_shows_toast_and_modal_error(self):
        script = inline_script(read(INDEX_HTML))
        start = script.index('async function loadPluginFile(filename)')
        end = script.index('async function saveCurrentPluginFile()', start)
        body = script[start:end]
        self.assertIn('Ошибка загрузки файла плагина', body)
        self.assertIn('toast(', body)
        self.assertIn('modalEditorPath', body)
        self.assertNotIn('console.error(e);\n      }', body)

    def test_no_empty_p0_toolbar_remains(self):
        html = read(INDEX_HTML)
        self.assertNotRegex(html, r'<div class="p0-toolbar">\s*</div>')


if __name__ == '__main__':
    unittest.main()
