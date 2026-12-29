"""Ring race format: dashboard settings/UI, server lap logic, client loop route."""

import importlib
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from flask import Flask

from scripts.tests.dashboard_fixture import app as dashboard
from dashboard import p0_backend as backend
from scripts.dashboard_assets import bundle_index

ROOT = Path(__file__).resolve().parents[2]
SERVER_HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'ring_server_harness.lua'
CLIENT_HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'ring_client_harness.lua'
PLUGIN = ROOT / 'plugins' / 'server' / 'KunetskaEvents'
INDEX_HTML = ROOT / 'dashboard' / 'templates' / 'index.html'
P0_JS = ROOT / 'dashboard' / 'static' / 'js' / 'p0.js'
I18N_DIR = ROOT / 'dashboard' / 'static' / 'i18n'


def _runtime():
    for name in ('lua53', 'lua54'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class RingServerHarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')
        temp = tempfile.mkdtemp(prefix='ke-ring-server-')
        plugin = Path(temp) / 'Resources' / 'Server' / 'KunetskaEvents'
        (plugin / 'runtime').mkdir(parents=True)
        shutil.copy(PLUGIN / 'main.lua', plugin / 'main.lua')
        (plugin / 'admins.txt').write_text('111111\n', encoding='utf-8')
        (plugin / 'finish_point.txt').write_text(
            '0.00|0.00|0.00|15.0|Test Finish\n', encoding='utf-8')
        (plugin / 'settings.txt').write_text(
            'language=ru\nallow_repair=0\nrepair_mode=disq\nrace_format=ring\n'
            'ring_laps=3\nrandom_start=1\nready_check_enabled=0\n'
            'countdown_sec=3\nfinish_timeout=30\ncheckpoints_enabled=0\n'
            'dnf_broken=0\npowerup_mode=off\nbalance_enabled=0\nfinish_radius=15\n',
            encoding='utf-8')
        previous = os.getcwd()
        try:
            os.chdir(temp)
            runtime.execute(SERVER_HARNESS.read_text(encoding='utf-8'))
            cls.text = str(runtime.globals().results_text)
            cls.failures = int(runtime.globals().results_fail)
            cls.prints = str(runtime.globals().prints_text)
        finally:
            os.chdir(previous)
            shutil.rmtree(temp, ignore_errors=True)

    def _passes(self, *names):
        for name in names:
            self.assertIn('PASS ' + name, self.text)

    def test_ring_start_and_payload(self):
        self._passes(
            'ring_no_random_start_picker',
            'ring_prepare_payload_26',
            'ring_prepare_checkpoints_on',
            'ring_prepare_start_is_finish',
            'ring_state_running',
        )

    def test_ring_lap_validation_and_reset(self):
        self._passes(
            'ring_lap_rejected_no_cp',
            'ring_lap_rejected_partial_cp',
            'ring_arrived_ignored',
            'ring_intermediate_lap',
            'ring_lap_rejected_after_reset',
            'ring_lap_two',
            'ring_next_lap_sends_only_next_lap_taken_ids',
        )

    def test_ring_finish_results_and_history(self):
        self._passes(
            'ring_final_lap_finishes',
            'ring_final_lap_event',
            'ring_finished_ignores_lap',
            'ring_all_finished',
            'ring_order_points',
            'ring_history_events',
        )

    def test_ring_laps_command_and_settings(self):
        self._passes(
            'ring_laps_command_clamp',
            'ring_laps_from_settings',
            'ring_two_lap_race_finishes',
        )

    def test_harness_has_no_failures(self):
        self.assertEqual(0, self.failures, self.text + '\n--- prints ---\n' + self.prints)
        self.assertNotIn('FAIL', self.text)


class RingClientHarnessTests(unittest.TestCase):
    def test_client_ring_loop_and_laps(self):
        runtime = _runtime()
        if runtime is None:
            self.skipTest('lupa with Lua 5.3 or 5.4 is required')
        previous = Path.cwd()
        try:
            os.chdir(ROOT)
            runtime.execute(CLIENT_HARNESS.read_text(encoding='utf-8'))
            text = str(runtime.globals().results_text)
            failures = int(runtime.globals().results_fail)
            prints = str(runtime.globals().prints_text)
        finally:
            os.chdir(previous)
        for name in (
            'ring_route_closed_square',
            'ring_route_is_circuit_not_out_and_back',
            'ring_prepare_active',
            'ring_checkpoints_generated',
            'ring_no_lap_without_checkpoints',
            'ring_lap_one_sent',
            'ring_lap_two_sent',
            'ring_final_lap_finishes_locally',
            'ring_distance_monotonic_across_laps',
            'ring_compact_loop_checkpoints_from_grid',
            'ring_checkpoint_accepts_lagged_progress',
            'ring_laps_payload_parse',
            'ring_server_lap_event',
            'ring_ordinary_format_not_active',
            'ring_lap_powerups_refresh_new_layout',
            'ring_lap_powerups_lap3_and_no_final_refresh',
        ):
            self.assertIn('PASS ' + name, text)
        self.assertEqual(0, failures, text + '\n--- prints ---\n' + prints)
        self.assertNotIn('FAIL', text)


class RingDashboardConstantsTests(unittest.TestCase):
    def test_formats_and_sanitizer(self):
        self.assertIn('ring', dashboard.EVENTS_RACE_FORMATS)
        self.assertIn('ring', backend._CALENDAR_FORMATS)
        self.assertEqual(3, dashboard._sanitize_ring_laps(None))
        self.assertEqual(3, dashboard._sanitize_ring_laps('oops'))
        self.assertEqual(3, dashboard._sanitize_ring_laps(True))
        self.assertEqual(2, dashboard._sanitize_ring_laps(0))
        self.assertEqual(5, dashboard._sanitize_ring_laps(99))
        self.assertEqual(4, dashboard._sanitize_ring_laps('4'))

    def test_ui_markup_and_locales(self):
        html = bundle_index()
        self.assertIn('<option value="ring">Кольцо</option>', html)
        self.assertEqual(2, html.count('<option value="ring">Кольцо</option>'))
        self.assertIn('id="ev-ring-laps"', html)
        self.assertIn("case 'ring'", html)
        js = P0_JS.read_text(encoding='utf-8')
        self.assertIn("ring: 'Кольцо'", js)
        self.assertIn("ring_laps: Number(value('ev-ring-laps'))", js)
        for name in ('en.json', 'ru.json', 'de.json', 'es.json', 'fr.json',
                     'pl.json', 'pt-br.json'):
            data = json.loads((I18N_DIR / name).read_text(encoding='utf-8'))
            for key in ('Кольцо', 'Круги (кольцо)'):
                self.assertIn(key, data, name)
                self.assertTrue(data[key].strip(), name)
        en = json.loads((I18N_DIR / 'en.json').read_text(encoding='utf-8'))
        self.assertEqual('Ring', en['Кольцо'])
        self.assertEqual('Laps (ring)', en['Круги (кольцо)'])


class RingDashboardSettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.settings = os.path.join(self.tmp.name, 'settings.txt')
        self.pool = os.path.join(self.tmp.name, 'pool_config.json')
        self.active_pool = os.path.join(self.tmp.name, 'active_pool.txt')
        self.commands = []

        def fake_cmd(command):
            self.commands.append(command)
            return True

        for patcher in (
                mock.patch.object(dashboard, 'EVENTS_SETTINGS_PATH', self.settings),
                mock.patch.object(dashboard, 'EVENTS_POOL_CFG_PATH', self.pool),
                mock.patch.object(dashboard, 'EVENTS_ACTIVE_POOL_PATH', self.active_pool),
                mock.patch.object(dashboard, 'get_server_config',
                                  side_effect=lambda: {'Map': '/levels/utah/info.json'}),
                mock.patch.object(dashboard, 'local_user_enabled', return_value=True),
                mock.patch.object(dashboard, 'user_role', return_value='admin'),
                mock.patch.object(dashboard, 'audit_action', return_value=None),
                mock.patch.object(dashboard, 'build_active_pool_entries',
                                  return_value=(['pickup|Gavril D-Series|base'],
                                                {'active_count': 1})),
                mock.patch.object(dashboard, 'send_events_cmd', side_effect=fake_cmd),
                mock.patch.object(dashboard, 'invalidate_events_pool_cache',
                                  return_value=None),
                mock.patch.object(dashboard, '_load_vanilla_power_ps', return_value={}),
                mock.patch.object(dashboard, '_load_vanilla_transmission', return_value={}),
                mock.patch.object(dashboard, '_vanilla_config_overlay', return_value={}),
                mock.patch.object(
                    dashboard, 'load_events_pool_config',
                    side_effect=lambda: dashboard._build_events_pool_config([])),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

        self.client = dashboard.app.test_client()
        with self.client.session_transaction() as session:
            session['user'] = 'admin'
            session['auth_type'] = 'local'

    def body(self, **extra):
        data = {
            'enabled_vanilla': ['pickup'],
            'enabled_mods': [],
            'vehicle_classes': list(dashboard.EVENTS_CLASS_KEYS),
            'transmissions': list(dashboard.EVENTS_TRANSMISSION_KEYS),
            'language': 'en',
        }
        data.update(extra)
        return data

    def test_get_defaults_ring_laps(self):
        data = self.client.get('/api/events/pool').get_json()
        self.assertEqual(3, data['ring_laps'])
        self.assertIn('ring', dashboard.EVENTS_RACE_FORMATS)

    def test_post_ring_saves_settings_and_sends_commands(self):
        response = self.client.post('/api/events/pool', json=self.body(
            race_format='ring', ring_laps=4, checkpoints_enabled=False))
        self.assertEqual(200, response.status_code, response.get_json())
        config = response.get_json()['config']
        self.assertEqual('ring', config['race_format'])
        self.assertEqual(4, config['ring_laps'])
        self.assertIs(True, config['checkpoints_enabled'])
        for command in ('SET_RACE_FORMAT|ring', 'SET_RING_LAPS|4', 'SET_CHECKPOINTS|1'):
            self.assertIn(command, self.commands)
        lines = Path(self.settings).read_text(encoding='utf-8').splitlines()
        self.assertIn('race_format=ring', lines)
        self.assertIn('ring_laps=4', lines)
        self.assertIn('checkpoints_enabled=1', lines)
        saved = json.loads(Path(self.pool).read_text(encoding='utf-8'))
        self.assertEqual('ring', saved['race_format'])
        self.assertEqual(4, saved['ring_laps'])

    def test_partial_post_preserves_ring_laps_and_clamps(self):
        response = self.client.post('/api/events/pool', json=self.body(
            race_format='ring', ring_laps=5))
        self.assertEqual(200, response.status_code, response.get_json())
        revision = response.get_json()['revision']
        self.commands.clear()
        response = self.client.post('/api/events/pool', json={
            'language': 'en', 'revision': revision})
        self.assertEqual(200, response.status_code, response.get_json())
        config = response.get_json()['config']
        self.assertEqual('ring', config['race_format'])
        self.assertEqual(5, config['ring_laps'])
        self.assertIn('SET_RING_LAPS|5', self.commands)
        response = self.client.post('/api/events/pool', json=self.body(
            race_format='ring', ring_laps=99))
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertEqual(5, response.get_json()['config']['ring_laps'])
        response = self.client.post('/api/events/pool', json=self.body(
            race_format='ring', ring_laps=1))
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertEqual(2, response.get_json()['config']['ring_laps'])

    def test_write_settings_file_ring_lines(self):
        with mock.patch.object(dashboard, 'EVENTS_SETTINGS_PATH', self.settings):
            dashboard.write_events_settings_file({
                'language': 'en', 'race_format': 'ring', 'ring_laps': 5,
                'checkpoints_enabled': False,
            })
            lines = Path(self.settings).read_text(encoding='utf-8').splitlines()
            self.assertIn('race_format=ring', lines)
            self.assertIn('ring_laps=5', lines)
            self.assertIn('checkpoints_enabled=1', lines)
            dashboard.write_events_settings_file({'language': 'en'})
            lines = Path(self.settings).read_text(encoding='utf-8').splitlines()
            self.assertIn('ring_laps=3', lines)
            self.assertIn('race_format=sprint', lines)


class RingPresetTests(unittest.TestCase):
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
        env = mock.patch.dict(os.environ, {'KUNETSKA_DB_PATH': self.db_path})
        env.start()
        self.addCleanup(env.stop)
        self.app = Flask(__name__)
        self.app.secret_key = 'test-secret'
        backend.register_p0_routes(
            self.app, self.beammp_dir, self.settings_path,
            lambda *args, **kwargs: False, ['admin'],
            apply_race_preset_config=lambda config: ({'success': True, 'config': dict(config)}, 200),
            start_background=False,
            start_event_action=lambda action: ({'success': True, 'action': action}, 200),
            events_state_path=self.state_path,
            events_path=os.path.join(self.temp.name, 'events.ndjson'),
        )
        self.client = self.app.test_client()
        with self.client.session_transaction() as session:
            session['user'] = 'admin'

    def test_preset_accepts_ring_and_validates_laps(self):
        response = self.client.post('/api/p0/presets', json={
            'name': 'Ring custom', 'config': {'race_format': 'ring', 'ring_laps': 5}})
        self.assertEqual(201, response.status_code, response.json)
        self.assertEqual(5, response.json['preset']['config']['ring_laps'])
        for bad in (1, 6, 2.5, True, '3'):
            with self.subTest(bad=bad):
                response = self.client.post('/api/p0/presets', json={
                    'name': 'Bad ring', 'config': {'race_format': 'ring', 'ring_laps': bad}})
                self.assertEqual(400, response.status_code, response.json)


if __name__ == '__main__':
    unittest.main()
