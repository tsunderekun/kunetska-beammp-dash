"""Automatic finish/start UX, derby-as-format and no-saved-finish launches."""

import importlib
import json
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts.tests.dashboard_fixture import app as dashboard
from scripts.dashboard_assets import bundle_index

ROOT = Path(__file__).resolve().parents[2]
INDEX_HTML = ROOT / 'dashboard' / 'templates' / 'index.html'
P0_JS = ROOT / 'dashboard' / 'static' / 'js' / 'p0.js'
I18N_DIR = ROOT / 'dashboard' / 'static' / 'i18n'
PLUGIN = ROOT / 'plugins' / 'server' / 'KunetskaEvents'
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'auto_finish_start_harness.lua'

FORBIDDEN_UI_IDS = (
    'ev-manual-xyz', 'ev-set-finish-btn', 'ev-random-finish-btn',
    'ev-rf-mode', 'ev-random-start', 'ev-start-mode',
)
FORBIDDEN_UI_VALUES = (
    'start_random_race', 'start_random_derby', 'start_derby',
    'setFinishManual', "triggerEventAction('random_finish'",
    "triggerEventAction('set_finish'",
)


class AutoFinishUiTests(unittest.TestCase):
    def setUp(self):
        self.html = bundle_index()
        self.p0 = P0_JS.read_text(encoding='utf-8')

    def test_manual_finish_and_start_controls_are_removed(self):
        for marker in FORBIDDEN_UI_IDS + FORBIDDEN_UI_VALUES:
            with self.subTest(marker=marker):
                self.assertNotIn(marker, self.html)
        self.assertNotIn('ev-start-mode', self.p0)
        self.assertNotIn('ev-random-start', self.p0)
        self.assertNotIn('ev-manual-xyz', self.p0)

    def test_derby_is_a_race_format(self):
        match = re.search(
            r'<select id="ev-race-format"[^>]*>(.*?)</select>', self.html, re.S)
        self.assertIsNotNone(match)
        options = match.group(1)
        for value in ('sprint', 'drag', 'rally', 'ring', 'derby', 'heat_final'):
            self.assertIn('<option value="%s">' % value, options)
        self.assertIn('<option value="derby">Дерби</option>', options)
        self.assertIn("format === 'derby' ? 'Старт дерби' : 'Старт заезда'", self.html)

    def test_finish_card_is_informational_only(self):
        self.assertIn('Финиш (выбирается автоматически)', self.html)
        self.assertIn('Выбирается автоматически', self.html)
        self.assertIn('ev-finish-text', self.html)
        end = self.html.index('id="ev-start-hint"')
        start = self.html.rindex('ev-action-group', 0, end)
        action_bar = self.html[start:end]
        for marker in ('ev-start-btn', 'ev-auto-btn', 'ev-roll-car-btn'):
            self.assertIn(marker, action_bar)

    def test_preset_form_keeps_random_start_always_on(self):
        self.assertIn('random_start: true,', self.p0)
        self.assertIn("race_format: value('ev-race-format'),", self.p0)
        self.assertIn('id="ev-race-format"', self.html)
        self.assertNotIn('ev-random-start', self.html)

    def test_new_i18n_keys_cover_all_locales(self):
        keys = (
            'Старт дерби',
            'Финиш (выбирается автоматически)',
            'Выбирается автоматически',
        )
        for code in ('en', 'ru', 'de', 'es', 'fr', 'pl', 'pt-br'):
            with self.subTest(locale=code):
                data = json.loads((I18N_DIR / (code + '.json')).read_text(encoding='utf-8'))
                for key in keys:
                    self.assertIn(key, data)
                    self.assertTrue(data[key].strip())
                if code != 'ru':
                    self.assertNotEqual(data['Старт дерби'], 'Старт дерби')


class AutoStartBackendActionTests(unittest.TestCase):
    def setUp(self):
        self.cfg = {
            'allow_repair': False,
            'finish_radius': 15,
            'race_format': 'sprint',
            'random_start': False,
        }

    def post(self, payload, race_format='sprint'):
        cfg = dict(self.cfg, race_format=race_format)
        with mock.patch.object(dashboard, 'load_events_pool_config',
                               return_value=(cfg, [])), \
             mock.patch.object(dashboard, 'write_active_pool_file', return_value=None), \
             mock.patch.object(dashboard, 'queue_race_selection', return_value=None), \
             mock.patch.object(dashboard, '_queue_events_command',
                               return_value=('ok', 200)) as queue, \
             mock.patch.object(dashboard, 'local_user_exists', return_value=False), \
             mock.patch.object(dashboard, 'user_role', side_effect=lambda user: user):
            app = dashboard.app
            app.config['TESTING'] = True
            client = app.test_client()
            with client.session_transaction() as session:
                session['user'] = 'admin'
            response = client.post('/api/events/action', json=payload)
            return response, queue

    def test_start_race_without_saved_finish_requests_random_finish_and_start(self):
        response, queue = self.post({'action': 'start_race'})
        self.assertEqual(200, response.status_code, response.get_json())
        command = queue.call_args.args[0]
        self.assertEqual('START_RANDOM_RACE|0|15|auto|700|3200|sprint|1', command)

    def test_start_race_passes_derby_format(self):
        response, queue = self.post({'action': 'start_race'}, race_format='derby')
        self.assertEqual(200, response.status_code, response.get_json())
        command = queue.call_args.args[0]
        self.assertEqual('START_RANDOM_RACE|0|15|auto|700|3200|derby|1', command)

    def test_start_race_drag_and_rally_use_own_road_pickers(self):
        for race_format in ('drag', 'rally'):
            with self.subTest(format=race_format):
                response, queue = self.post({'action': 'start_race'}, race_format=race_format)
                self.assertEqual(200, response.status_code, response.get_json())
                self.assertEqual('START_RACE|0|15|1', queue.call_args.args[0])

    def test_start_auto_forces_random_start(self):
        response, queue = self.post({'action': 'start_auto', 'random_start': False})
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertEqual('START_AUTO|0|15|1', queue.call_args.args[0])

    def test_legacy_actions_are_gone(self):
        for payload in ({'action': 'set_finish', 'x': 1, 'y': 2, 'z': 3},
                        {'action': 'random_finish'},
                        {'action': 'start_derby'},
                        {'action': 'start_random_derby'},
                        {'action': 'start_random_race'}):
            with self.subTest(action=payload['action']):
                response, queue = self.post(payload)
                self.assertEqual(400, response.status_code)
                queue.assert_not_called()


def _lua_runtime():
    for name in ('lua53', 'lua54'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class AutoFinishServerLuaTests(unittest.TestCase):
    REQUIRED_PASSES = (
        'no_finish_race_picks_finish_and_start',
        'derby_format_without_finish_starts_derby',
        'ring_without_finish_starts_from_finish',
        'drag_without_finish_uses_straight_picker',
        'drag_finish_saved_without_drag_label',
        'drag_to_derby_start_pick_sent',
        'drag_label_cleared_for_derby',
        'rally_without_finish_picks_finish_and_start',
        'random_race_command_carries_derby_format',
        'picker_seq_roundtrip_and_stale_ignored',
    )

    @classmethod
    def setUpClass(cls):
        runtime = _lua_runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')
        cls.temp = tempfile.mkdtemp(prefix='ke-auto-finish-')
        plugin = Path(cls.temp) / 'Resources' / 'Server' / 'KunetskaEvents'
        (plugin / 'runtime').mkdir(parents=True)
        shutil.copy(PLUGIN / 'main.lua', plugin / 'main.lua')
        (plugin / 'admins.txt').write_text('111111\n', encoding='utf-8')
        (plugin / 'active_pool.txt').write_text('covet|Ibishu Covet|base_a\n', encoding='utf-8')
        (plugin / 'settings.txt').write_text(
            'language=ru\n'
            'allow_repair=0\n'
            'repair_mode=disq\n'
            'race_format=sprint\n'
            'random_start=0\n'
            'bomzh_filter=0\n'
            'winter_tires=0\n'
            'ready_check_enabled=0\n'
            'countdown_sec=3\n'
            'finish_timeout=30\n'
            'checkpoints_enabled=0\n'
            'dnf_broken=0\n'
            'powerup_mode=off\n'
            'balance_enabled=0\n'
            'finish_radius=15\n',
            encoding='utf-8',
        )
        # Deliberately no finish_point.txt: launch must pick a random finish.
        previous = os.getcwd()
        try:
            os.chdir(cls.temp)
            runtime.execute(HARNESS.read_text(encoding='utf-8'))
            cls.text = str(runtime.globals().results_text)
            cls.failures = int(runtime.globals().results_fail)
            cls.prints = str(runtime.globals().prints_text)
        finally:
            os.chdir(previous)
            shutil.rmtree(cls.temp, ignore_errors=True)

    def test_required_passes(self):
        for name in self.REQUIRED_PASSES:
            with self.subTest(name=name):
                self.assertIn('PASS ' + name, self.text)

    def test_harness_has_no_failures(self):
        self.assertEqual(0, self.failures, self.text + '\n--- prints ---\n' + self.prints)
        self.assertNotIn('FAIL', self.text)


if __name__ == '__main__':
    unittest.main()
