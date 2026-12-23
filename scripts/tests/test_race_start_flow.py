"""One launch path for scenarios and the calendar: apply config + start_race."""

import json
import os
import tempfile
import time
import unittest
from unittest import mock

from flask import Flask

from dashboard import p0_backend as backend
from scripts.dashboard_assets import bundle_index

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
INDEX_HTML = os.path.join(ROOT, 'dashboard', 'templates', 'index.html')
P0_JS = os.path.join(ROOT, 'dashboard', 'static', 'js', 'p0.js')
I18N_DIR = os.path.join(ROOT, 'dashboard', 'static', 'i18n')
LOCALES = ('en', 'ru', 'de', 'es', 'fr', 'pl', 'pt-br')


def read(path):
    with open(path, encoding='utf-8') as handle:
        return handle.read()


class RaceStartFlowTests(unittest.TestCase):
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
        self.applied = []
        self.started_actions = []
        self.patch = mock.patch.dict(os.environ, {'KUNETSKA_DB_PATH': self.db_path})
        self.patch.start()
        self.addCleanup(self.patch.stop)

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
            online_count=lambda: self.online,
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

    def _set_role(self, username, role):
        with backend._connect(self.db_path) as conn:
            conn.execute(
                "INSERT INTO settings(key,value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                ('role:' + username, role))

    def _save_preset(self, name, config):
        response = self.client.post('/api/p0/presets', json={'name': name, 'config': config})
        self.assertEqual(201, response.status_code, response.json)
        return response.json['preset']

    def _audit(self, action):
        with backend._connect(self.db_path) as conn:
            rows = [dict(row) for row in conn.execute(
                'SELECT * FROM audit WHERE action=? ORDER BY id', (action,))]
        for row in rows:
            row['detail'] = json.loads(row['detail'])
        return rows

    def test_race_now_route_is_gone(self):
        rules = {rule.rule for rule in self.app.url_map.iter_rules()}
        self.assertNotIn('/api/p0/race-now', rules)
        response = self.client.post('/api/p0/race-now', json={'preset_id': 1})
        self.assertEqual(404, response.status_code)

    def test_preset_start_applies_and_queues_start_once(self):
        self._set_phase('idle')
        preset = self._save_preset('Rally scenario', {
            'race_format': 'rally', 'checkpoints_enabled': True, 'reset_limit': 3,
        })
        response = self.client.post('/api/p0/presets/%d/start' % preset['id'], json={})
        self.assertEqual(200, response.status_code, response.json)
        self.assertTrue(response.json['success'])
        self.assertTrue(response.json['queued'])
        self.assertEqual('start_race', response.json['action'])
        self.assertEqual(preset['id'], response.json['preset_id'])
        self.assertEqual('rally', response.json['config']['race_format'])
        self.assertEqual(3, response.json['config']['reset_limit'])
        self.assertEqual(1, len(self.applied))
        self.assertEqual('rally', self.applied[0]['race_format'])
        self.assertTrue(self.applied[0]['checkpoints_enabled'])
        self.assertEqual(['start_race'], self.started_actions)
        rows = self._audit('race.preset.start')
        self.assertEqual(1, len(rows))
        self.assertEqual(preset['id'], rows[0]['detail']['id'])
        self.assertEqual('rally', rows[0]['detail']['format'])
        self.assertEqual('queued', rows[0]['detail']['result'])

    def test_preset_start_rejects_busy_phase_and_pending_queue(self):
        self._set_phase('racing')
        preset = self._save_preset('Sprint scenario', {'race_format': 'sprint'})
        busy = self.client.post('/api/p0/presets/%d/start' % preset['id'], json={})
        self.assertEqual(409, busy.status_code, busy.json)
        self.assertIn('already active', busy.json['error'])
        self.assertEqual([], self.applied)
        self.assertEqual([], self.started_actions)

        self._set_phase('idle')
        backend._CALENDAR_START_PENDING_UNTIL = int(time.time()) + 120
        backend._CALENDAR_START_PENDING_SIGNATURE = None
        queued = self.client.post('/api/p0/presets/%d/start' % preset['id'], json={})
        self.assertEqual(409, queued.status_code, queued.json)
        self.assertIn('queued', queued.json['error'])
        self.assertEqual([], self.applied)
        self.assertEqual([], self.started_actions)
        busy_rows = self._audit('race.preset.start')
        self.assertEqual(2, len(busy_rows))
        self.assertEqual({'busy'}, {row['detail']['result'] for row in busy_rows})

    def test_preset_start_roles_and_missing_preset(self):
        self._set_phase('idle')
        preset = self._save_preset('Sprint scenario', {'race_format': 'sprint'})
        missing = self.client.post('/api/p0/presets/99999/start', json={})
        self.assertEqual(404, missing.status_code)

        self._set_role('viewer1', 'viewer')
        self._set_role('op1', 'operator')
        with self.client.session_transaction() as session:
            session['user'] = 'viewer1'
        denied = self.client.post('/api/p0/presets/%d/start' % preset['id'], json={})
        self.assertEqual(403, denied.status_code)
        self.assertEqual([], self.applied)
        with self.client.session_transaction() as session:
            session['user'] = 'op1'
        allowed = self.client.post('/api/p0/presets/%d/start' % preset['id'], json={})
        self.assertEqual(200, allowed.status_code, allowed.json)
        self.assertEqual(1, len(self.applied))
        self.assertEqual(['start_race'], self.started_actions)

    def test_calendar_manual_and_auto_start_use_preset_start_path(self):
        self._set_phase('idle')
        preset = self._save_preset('Rally scenario', {
            'race_format': 'rally', 'checkpoints_enabled': True, 'reset_limit': 3,
        })
        event = self.client.post('/api/p0/calendar', json={
            'title': 'Rally night', 'preset_id': preset['id'],
            'starts_at': int(time.time()) + 3600,
        }).json['event']
        self.assertEqual('rally', event['format'])
        self.assertEqual(preset['id'], event['preset_id'])

        manual = self.client.post('/api/p0/calendar/%d/run' % event['id'])
        self.assertEqual(200, manual.status_code, manual.json)
        self.assertEqual(1, len(self.applied))
        self.assertEqual('rally', self.applied[0]['race_format'])
        self.assertEqual(3, self.applied[0]['reset_limit'])
        self.assertEqual(['start_race'], self.started_actions)

        self._reset_pending()
        self._set_phase('idle')
        scenario = self.client.post('/api/p0/presets/%d/start' % preset['id'], json={})
        self.assertEqual(200, scenario.status_code, scenario.json)
        self.assertEqual(self.applied[0], self.applied[1])
        self.assertEqual(['start_race', 'start_race'], self.started_actions)

        self._reset_pending()
        self._set_phase('idle')
        now = int(time.time())
        auto = self.client.post('/api/p0/calendar', json={
            'title': 'Auto rally', 'preset_id': preset['id'],
            'starts_at': now - 10, 'auto_start': True,
        }).json['event']
        self.app.extensions['p0_calendar_tick'](now)
        self.assertEqual('started', self._calendar_status(auto['id']))
        self.assertEqual(3, len(self.applied))
        self.assertEqual(self.applied[0], self.applied[2])
        self.assertEqual(['start_race', 'start_race', 'start_race'], self.started_actions)
        starts = self._audit('calendar.start')
        self.assertTrue(any(row['detail'].get('auto') is True for row in starts))
        runs = self._audit('calendar.run')
        self.assertEqual(1, len(runs))
        self.assertEqual('start_race', runs[0]['detail']['action'])

    def test_calendar_format_without_config_is_rejected(self):
        self._set_phase('idle')
        response = self.client.post('/api/p0/calendar', json={
            'title': 'Drag', 'format': 'drag',
            'starts_at': int(time.time()) + 3600,
        })
        self.assertEqual(400, response.status_code, response.json)
        self.assertIn('config_id', response.json['error'])
        self.assertEqual([], self.applied)
        self.assertEqual([], self.started_actions)

    def test_builtin_apply_and_start(self):
        self._set_phase('idle')
        applied = self.client.post('/api/p0/presets/builtin:rally/apply', json={})
        self.assertEqual(200, applied.status_code, applied.json)
        self.assertTrue(applied.json['preset']['builtin'])
        self.assertEqual('builtin:rally', applied.json['preset']['id'])
        self.assertEqual('Ралли', applied.json['preset']['name'])
        self.assertEqual('rally', applied.json['config']['race_format'])
        self.assertEqual(1, len(self.applied))

        started = self.client.post('/api/p0/presets/builtin:sprint/start', json={})
        self.assertEqual(200, started.status_code, started.json)
        self.assertTrue(started.json['success'])
        self.assertTrue(started.json['queued'])
        self.assertEqual('builtin:sprint', started.json['preset']['id'])
        self.assertEqual('sprint', started.json['config']['race_format'])
        self.assertEqual(['start_race'], self.started_actions)
        rows = self._audit('race.preset.start')
        self.assertEqual('builtin:sprint', rows[-1]['detail']['id'])
        self.assertEqual('sprint', rows[-1]['detail']['format'])

    def test_calendar_snapshot_survives_preset_edit_and_delete(self):
        self._set_phase('idle')
        preset = self._save_preset('Rally snapshot', {
            'race_format': 'rally', 'checkpoints_enabled': True, 'reset_limit': 3,
        })
        event = self.client.post('/api/p0/calendar', json={
            'title': 'Snap', 'config_id': preset['id'],
            'starts_at': int(time.time()) + 3600,
        }).json['event']
        self.assertEqual(str(preset['id']), event['config_id'])
        self.assertEqual('Rally snapshot', event['config_name'])
        self.assertEqual(preset['id'], event['preset_id'])
        updated = self.client.post('/api/p0/presets', json={
            'id': preset['id'], 'name': 'Rally snapshot',
            'config': {'race_format': 'rally', 'reset_limit': 5},
        })
        self.assertEqual(200, updated.status_code, updated.json)
        removed = self.client.delete('/api/p0/presets/%d' % preset['id'])
        self.assertEqual(200, removed.status_code, removed.json)
        run = self.client.post('/api/p0/calendar/%d/run' % event['id'])
        self.assertEqual(200, run.status_code, run.json)
        self.assertEqual(1, len(self.applied))
        self.assertEqual(3, self.applied[0]['reset_limit'])
        self.assertEqual('rally', self.applied[0]['race_format'])

    def _calendar_status(self, event_id):
        with backend._connect(self.db_path) as conn:
            row = conn.execute('SELECT status FROM race_events WHERE id=?', (event_id,)).fetchone()
        return row['status'] if row else None


class RaceStartUiTests(unittest.TestCase):
    def test_scenario_card_has_apply_and_start_only(self):
        js = read(P0_JS)
        start = js.index('function p0RenderRacePresetCard(')
        end = js.index('function p0RenderRacePresets(', start)
        card = js[start:end]
        self.assertIn('data-p0-action="preset-apply"', card)
        self.assertIn('data-p0-action="preset-apply-start"', card)
        self.assertNotIn('preset-run', card)
        self.assertNotIn('На сервере', card)
        self.assertIn("p0T('Применить')", card)
        self.assertIn("p0T('Запустить')", card)

    def test_start_button_uses_single_backend_start_endpoint(self):
        js = read(P0_JS)
        start = js.index('function p0ApplyRacePresetById(')
        end = js.index('function p0DeleteRacePresetById(', start)
        body = js[start:end]
        self.assertIn("(start ? '/start' : '/apply')", body)
        self.assertIn('window.applyRacePresetFormConfig(data.config)', body)
        self.assertNotIn('startRacePresetAction', body)
        self.assertNotIn('/api/p0/race-now', body)
        html = bundle_index()
        self.assertNotIn('startRacePresetAction', html)
        start = html.index('function applyRacePresetFormConfig(cfg)')
        end = html.index('window.applyRacePresetFormConfig = applyRacePresetFormConfig;', start)
        form_body = html[start:end]
        self.assertNotIn('saveEventsPool', form_body)
        self.assertNotIn('ensureEventsPoolSaved', form_body)
        self.assertIn('fetchEventsPool()', form_body)

    def test_removed_race_now_i18n_keys_absent_in_all_locales(self):
        removed = (
            'На сервере',
            'Отправить сценарий на сервер для немедленного запуска',
            'Настройки применены, команда старта поставлена в очередь.',
            'Команда старта отправлена на сервер',
        )
        sets = {}
        for code in LOCALES:
            data = json.loads(read(os.path.join(I18N_DIR, code + '.json')))
            sets[code] = set(data)
            for key in removed:
                self.assertNotIn(key, data, code)
        for code in LOCALES[1:]:
            self.assertEqual(sets['en'], sets[code], code)


if __name__ == '__main__':
    unittest.main()
