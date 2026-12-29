"""Repair settings: free mech repair toggle and auto-DNF delay.

Covers pool_config.json defaults/validation, settings.txt lines, server
commands, the /api/events/pool GET/POST flow, presets/partial saves, the
dashboard UI and locale parity.
"""

import json
import os
import re
import tempfile
import unittest
from unittest import mock

from scripts.tests.dashboard_fixture import app as dashboard
from scripts.dashboard_assets import inline_script as _asset_inline_script

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
INDEX_HTML = os.path.join(ROOT, 'dashboard', 'templates', 'index.html')
P0_JS = os.path.join(ROOT, 'dashboard', 'static', 'js', 'p0.js')
I18N_DIR = os.path.join(ROOT, 'dashboard', 'static', 'i18n')

NEW_KEYS = (
    'Бесплатный ремонт при механической поломке',
    'Задержка авто-DNF',
    '0 с',
    '5 с',
    '10 с',
    '15 с',
    '0 с — DNF сразу; Выкл — только ручной /dnf.',
)


def read_text(path):
    with open(path, encoding='utf-8') as handle:
        return handle.read()


def inline_script(html):
    return _asset_inline_script(html)


class RepairSettingsSanitizerTests(unittest.TestCase):
    def test_defaults_without_pool_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = os.path.join(tmp, 'settings.txt')
            pool = os.path.join(tmp, 'pool_config.json')
            with mock.patch.object(dashboard, 'EVENTS_SETTINGS_PATH', settings), \
                    mock.patch.object(dashboard, 'EVENTS_POOL_CFG_PATH', pool):
                cfg, _vehicles = dashboard._build_events_pool_config([])
        self.assertIs(True, cfg['free_mech_repair'])
        self.assertEqual('10', cfg['auto_dnf_delay'])

    def test_old_config_without_new_keys_uses_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = os.path.join(tmp, 'settings.txt')
            pool = os.path.join(tmp, 'pool_config.json')
            with open(pool, 'w', encoding='utf-8') as handle:
                json.dump({'repair_mode': 'penalty', 'dnf_broken': False}, handle)
            with mock.patch.object(dashboard, 'EVENTS_SETTINGS_PATH', settings), \
                    mock.patch.object(dashboard, 'EVENTS_POOL_CFG_PATH', pool):
                cfg, _vehicles = dashboard._build_events_pool_config([])
        self.assertEqual('penalty', cfg['repair_mode'])
        self.assertIs(False, cfg['dnf_broken'])
        self.assertIs(True, cfg['free_mech_repair'])
        self.assertEqual('10', cfg['auto_dnf_delay'])

    def test_saved_values_are_read_and_invalid_values_normalized(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = os.path.join(tmp, 'settings.txt')
            pool = os.path.join(tmp, 'pool_config.json')
            with open(pool, 'w', encoding='utf-8') as handle:
                json.dump({'free_mech_repair': False, 'auto_dnf_delay': '15'}, handle)
            with mock.patch.object(dashboard, 'EVENTS_SETTINGS_PATH', settings), \
                    mock.patch.object(dashboard, 'EVENTS_POOL_CFG_PATH', pool):
                cfg, _vehicles = dashboard._build_events_pool_config([])
                self.assertIs(False, cfg['free_mech_repair'])
                self.assertEqual('15', cfg['auto_dnf_delay'])

            with open(pool, 'w', encoding='utf-8') as handle:
                json.dump({'free_mech_repair': 'oops', 'auto_dnf_delay': 'oops'}, handle)
            with mock.patch.object(dashboard, 'EVENTS_SETTINGS_PATH', settings), \
                    mock.patch.object(dashboard, 'EVENTS_POOL_CFG_PATH', pool):
                cfg, _vehicles = dashboard._build_events_pool_config([])
        self.assertIs(True, cfg['free_mech_repair'])
        self.assertEqual('10', cfg['auto_dnf_delay'])

    def test_delay_sanitizer_accepts_only_allowed_choices(self):
        for value in ('0', '5', '10', '15', 'off', 0, 5, 10, 15):
            with self.subTest(value=value):
                self.assertIn(dashboard._sanitize_auto_dnf_delay(value),
                              dashboard.EVENTS_AUTO_DNF_DELAYS)
        self.assertEqual('off', dashboard._sanitize_auto_dnf_delay(' OFF '))
        for bad in (None, True, '', '3', '12', 'bogus', 2.5, 99):
            with self.subTest(bad=bad):
                self.assertEqual('10', dashboard._sanitize_auto_dnf_delay(bad))

    def test_free_mech_repair_sanitizer(self):
        for value in (True, 1, '1', 'true', 'on', 'yes'):
            self.assertIs(True, dashboard._sanitize_free_mech_repair(value))
        for value in (False, 0, '0', 'false', 'off', 'no'):
            self.assertIs(False, dashboard._sanitize_free_mech_repair(value))
        for bad in (None, 'oops', '', 2, 1.5):
            with self.subTest(bad=bad):
                self.assertIs(True, dashboard._sanitize_free_mech_repair(bad))

    def test_write_settings_contains_new_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = os.path.join(tmp, 'settings.txt')
            with mock.patch.object(dashboard, 'EVENTS_SETTINGS_PATH', settings):
                dashboard.write_events_settings_file({
                    'language': 'en',
                    'free_mech_repair': False,
                    'auto_dnf_delay': 'off',
                })
                lines = read_text(settings).splitlines()
                self.assertIn('free_mech_repair=0', lines)
                self.assertIn('auto_dnf_delay=off', lines)

                dashboard.write_events_settings_file({'language': 'en'})
                lines = read_text(settings).splitlines()
                self.assertIn('free_mech_repair=1', lines)
                self.assertIn('auto_dnf_delay=10', lines)

                dashboard.write_events_settings_file({
                    'language': 'en', 'free_mech_repair': True, 'auto_dnf_delay': '5',
                })
                lines = read_text(settings).splitlines()
                self.assertIn('free_mech_repair=1', lines)
                self.assertIn('auto_dnf_delay=5', lines)


class RepairSettingsApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.settings = os.path.join(self.tmp.name, 'settings.txt')
        self.pool = os.path.join(self.tmp.name, 'pool_config.json')
        self.active_pool = os.path.join(self.tmp.name, 'active_pool.txt')
        self.state = {'Map': '/levels/utah/info.json'}
        self.commands = []

        def fake_cmd(command):
            self.commands.append(command)
            return True

        for patcher in (
                mock.patch.object(dashboard, 'EVENTS_SETTINGS_PATH', self.settings),
                mock.patch.object(dashboard, 'EVENTS_POOL_CFG_PATH', self.pool),
                mock.patch.object(dashboard, 'EVENTS_ACTIVE_POOL_PATH', self.active_pool),
                mock.patch.object(dashboard, 'get_server_config',
                                  side_effect=lambda: dict(self.state)),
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

    def test_get_reports_new_defaults_and_saved_values(self):
        data = self.client.get('/api/events/pool').get_json()
        self.assertIs(True, data['free_mech_repair'])
        self.assertEqual('10', data['auto_dnf_delay'])

        with open(self.pool, 'w', encoding='utf-8') as handle:
            json.dump({'free_mech_repair': False, 'auto_dnf_delay': 'off'}, handle)
        data = self.client.get('/api/events/pool').get_json()
        self.assertIs(False, data['free_mech_repair'])
        self.assertEqual('off', data['auto_dnf_delay'])

    def test_post_saves_settings_sends_commands_and_returns_config(self):
        response = self.client.post('/api/events/pool', json=self.body(
            free_mech_repair=False, auto_dnf_delay='5'))
        self.assertEqual(200, response.status_code, response.get_json())
        config = response.get_json()['config']
        self.assertIs(False, config['free_mech_repair'])
        self.assertEqual('5', config['auto_dnf_delay'])
        self.assertIn('SET_FREE_MECH_REPAIR|0', self.commands)
        self.assertIn('SET_AUTO_DNF_DELAY|5', self.commands)

        with open(self.pool, encoding='utf-8') as handle:
            saved = json.load(handle)
        self.assertIs(False, saved['free_mech_repair'])
        self.assertEqual('5', saved['auto_dnf_delay'])
        lines = read_text(self.settings).splitlines()
        self.assertIn('free_mech_repair=0', lines)
        self.assertIn('auto_dnf_delay=5', lines)

    def test_partial_post_and_preset_apply_preserve_new_settings(self):
        response = self.client.post('/api/events/pool', json=self.body(
            free_mech_repair=False, auto_dnf_delay='15'))
        self.assertEqual(200, response.status_code, response.get_json())
        revision = response.get_json()['revision']

        self.commands.clear()
        response = self.client.post('/api/events/pool', json={
            'language': 'en', 'revision': revision,
        })
        self.assertEqual(200, response.status_code, response.get_json())
        config = response.get_json()['config']
        self.assertIs(False, config['free_mech_repair'])
        self.assertEqual('15', config['auto_dnf_delay'])
        self.assertIn('SET_FREE_MECH_REPAIR|0', self.commands)
        self.assertIn('SET_AUTO_DNF_DELAY|15', self.commands)

        self.commands.clear()
        result, status = dashboard.apply_race_preset_config({
            'reset_limit': 1, 'language': 'en',
        })
        self.assertEqual(200, status, result)
        config = result['config']
        self.assertEqual(1, config['reset_limit'])
        self.assertIs(False, config['free_mech_repair'])
        self.assertEqual('15', config['auto_dnf_delay'])
        self.assertIn('SET_FREE_MECH_REPAIR|0', self.commands)
        self.assertIn('SET_AUTO_DNF_DELAY|15', self.commands)

        self.commands.clear()
        result, status = dashboard.apply_race_preset_config({
            'free_mech_repair': True, 'auto_dnf_delay': 'off', 'language': 'en',
        })
        self.assertEqual(200, status, result)
        config = result['config']
        self.assertIs(True, config['free_mech_repair'])
        self.assertEqual('off', config['auto_dnf_delay'])
        self.assertIn('SET_FREE_MECH_REPAIR|1', self.commands)
        self.assertIn('SET_AUTO_DNF_DELAY|off', self.commands)

    def test_post_normalizes_invalid_values(self):
        self.client.post('/api/events/pool', json=self.body(
            free_mech_repair=False, auto_dnf_delay='5'))
        response = self.client.post('/api/events/pool', json=self.body(
            free_mech_repair='oops', auto_dnf_delay='99'))
        self.assertEqual(200, response.status_code, response.get_json())
        config = response.get_json()['config']
        self.assertIs(True, config['free_mech_repair'])
        self.assertEqual('10', config['auto_dnf_delay'])
        self.assertIn('SET_FREE_MECH_REPAIR|1', self.commands)
        self.assertIn('SET_AUTO_DNF_DELAY|10', self.commands)


class RepairSettingsUiTests(unittest.TestCase):
    def setUp(self):
        self.html = read_text(INDEX_HTML)
        self.script = inline_script(self.html)
        self.p0_js = read_text(P0_JS)

    def test_markup_has_new_controls(self):
        self.assertIn(
            '<input type="checkbox" id="ev-free-mech-repair" class="custom-check" '
            'checked onchange="saveEventsPool(true)">', self.html)
        select = re.search(
            r'<select id="ev-auto-dnf-delay"[^>]*onchange="saveEventsPool\(true\)"[^>]*>'
            r'(.*?)</select>', self.html, re.S)
        self.assertIsNotNone(select)
        options = select.group(1)
        for value, label in (
                ('0', '0 с'), ('5', '5 с'), ('10', '10 с'),
                ('15', '15 с'), ('off', 'Выкл')):
            self.assertRegex(
                options, r'<option value="%s"( selected)?>%s</option>' % (
                    re.escape(value), re.escape(label)))
        self.assertIn('Бесплатный ремонт при механической поломке', self.html)
        self.assertIn('Задержка авто-DNF', self.html)

    def test_script_reads_and_persists_new_controls(self):
        self.assertIn("setChecked('ev-free-mech-repair', d.free_mech_repair !== false)", self.script)
        self.assertIn("setValue('ev-auto-dnf-delay', autoDnfDelay)", self.script)
        self.assertIn("const free_mech_repair = document.getElementById('ev-free-mech-repair').checked", self.script)
        self.assertIn("const autoDnfEl = document.getElementById('ev-auto-dnf-delay')", self.script)
        self.assertIn('free_mech_repair, auto_dnf_delay,', self.script)
        for control_id in ('ev-free-mech-repair', 'ev-auto-dnf-delay', 'ev-ring-laps'):
            self.assertIn('id="%s"' % control_id, self.html)
        # Built-in presets now come from GET /api/p0/presets; the form still
        # persists repair settings and exposes them in the preset config.
        self.assertIn("p0Api('/api/p0/presets')", self.p0_js)
        self.assertNotIn('EV_RACE_PRESETS', self.script)
        self.assertNotIn('EV_RACE_PRESET_CONTROLS', self.script)
        start = self.p0_js.index('function p0RacePresetFormConfig()')
        end = self.p0_js.index('function p0LoadModules()', start)
        body = self.p0_js[start:end]
        for marker in (
                "free_mech_repair: checked('ev-free-mech-repair')",
                "auto_dnf_delay: value('ev-auto-dnf-delay') || '10'",
                "ring_laps: Number(value('ev-ring-laps'))",
                "reset_limit: Number(value('ev-reset-limit'))"):
            self.assertIn(marker, body)
        self.assertNotIn('ready_check_enabled', body)
        self.assertNotIn('ev-ready-check', body)

    def test_p0_js_preset_form_includes_new_fields(self):
        start = self.p0_js.index('function p0RacePresetFormConfig()')
        end = self.p0_js.index('function p0LoadModules()', start)
        body = self.p0_js[start:end]
        self.assertIn("free_mech_repair: checked('ev-free-mech-repair')", body)
        self.assertIn("auto_dnf_delay: value('ev-auto-dnf-delay') || '10'", body)

    def test_all_locales_cover_new_keys(self):
        en = json.loads(read_text(os.path.join(I18N_DIR, 'en.json')))
        for locale in ('ru', 'de', 'es', 'fr', 'pl', 'pt-br'):
            data = json.loads(read_text(os.path.join(I18N_DIR, locale + '.json')))
            for key in NEW_KEYS:
                with self.subTest(locale=locale, key=key):
                    self.assertIn(key, data)
                    self.assertTrue(data[key].strip())
        for key in NEW_KEYS:
            self.assertTrue(en[key].strip(), key)
        ru = json.loads(read_text(os.path.join(I18N_DIR, 'ru.json')))
        for key in NEW_KEYS:
            self.assertEqual(key, ru[key])
        self.assertNotEqual(en['Бесплатный ремонт при механической поломке'],
                            'Бесплатный ремонт при механической поломке')


if __name__ == '__main__':
    unittest.main()
