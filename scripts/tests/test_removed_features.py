"""Static and functional guards for the removed hot-potato and fun-tab features.

Hot potato and the free-roam "Pranks" layer (auto spheres, quick prank actions,
/api/fun/*) were removed from the project. Duels 1x1, race spheres/abilities,
the ??? mystery mode and the calendar free_roam kind must stay intact.
"""

import json
import unittest
from pathlib import Path
from unittest import mock

from dashboard import app as dashboard

ROOT = Path(__file__).resolve().parents[2]
INDEX_HTML = ROOT / 'dashboard' / 'templates' / 'index.html'
APP_PY = ROOT / 'dashboard' / 'app.py'
P0_JS = ROOT / 'dashboard' / 'static' / 'js' / 'p0.js'
P0_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'p0.css'
TOKENS_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'tokens.css'
I18N_DIR = ROOT / 'dashboard' / 'static' / 'i18n'
SERVER = ROOT / 'plugins' / 'server' / 'KunetskaEvents' / 'main.lua'
MODULES = ROOT / 'plugins' / 'server' / 'KunetskaEvents' / 'modules.json'
CLIENT = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'lua' / 'ge' /
          'extensions' / 'kunetskaEvents.lua')
LOCALES = ('en', 'ru', 'de', 'es', 'fr', 'pl', 'pt-br')


def read(path):
    return Path(path).read_text(encoding='utf-8')


class RemovedServerFeatureTests(unittest.TestCase):
    def setUp(self):
        self.server = read(SERVER)

    def test_potato_and_free_roam_layer_are_gone(self):
        for marker in (
            'potato', 'Potato', 'POTATO', 'state.froam', 'froam_enabled',
            'fun_settings', 'fun_state', 'FUN_SETTINGS_FILE', 'FUN_STATE_FILE',
            'loadFunSettings', 'saveFunSettings', 'funPayload',
            'writeFunStateJson', 'broadcastFreeRoam', 'ke_froam',
            'ke_fun_action', 'ke_onFreeRoamSabotage', 'ke_onFreeRoamTime',
            'FREE_ROAM_TARGETS', 'SET_FROAM', 'FUN_ACTION',
            'START_POTATO', 'STOP_POTATO', '/potato', '/hunt', '/stoppotato',
        ):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, self.server)

    def test_duels_and_race_powerups_remain(self):
        for marker in (
            'duelState', 'duelInvites', 'ke_onDuelFinish', 'ke_duel_finish',
            'ke_onDuelRequest', 'ke_onDuelChallenge', 'ke_onDuelRespond',
            'ke_duel_request', 'ke_duel_challenge', 'ke_duel_respond',
            'ke_duel_pick_route', '/duel', '/accept', '/decline', 'stopDuel',
            'ke_powerup_claim', 'ke_powerup', 'ke_onPowerupClaim',
            'ke_onUseAbility', 'ke_onAbilityStateReq', 'powerup_mode',
            '"mystery"', '"night"', '"dynasty"', 'ke_mystery_used',
            'ke_race_format',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.server)

    def test_module_manifest_drops_fun_state_files(self):
        modules = {m['id']: m for m in json.loads(read(MODULES))['modules']}
        self.assertEqual([], modules['powerups']['state_files'])
        self.assertIn('powerups', modules)
        self.assertIn('time', modules)
        self.assertIn('race', modules)


class RemovedClientFeatureTests(unittest.TestCase):
    def setUp(self):
        self.client = read(CLIENT)

    def test_potato_and_free_roam_handlers_are_gone(self):
        for marker in (
            'potato', 'Potato', 'POTATO', 'freeRoam', 'froam', 'ke_froam',
            'ke_fun_action', 'ke_potato', 'confetti_all', 'disco_all',
            'jump_all', 'FREE-ROAM FUN SPHERES',
        ):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, self.client)

    def test_race_powerups_mystery_and_duel_stay(self):
        for marker in (
            'applyPowerup', 'updatePowerups', 'ke_powerup', 'ke_powerup_granted',
            'M._mysteryEffects', 'M._mysteryDraw', '"mystery"', '"night"',
            '"dynasty"', 'ke_duel_pick_route', 'M.ke_duel_pick_route',
            'ke_duel_players', 'ke_duel_invite', 'ke_duel_status',
            'ke_duel_request', 'ke_duel_challenge', 'ke_duel_respond',
            'ke_duel_finish',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.client)


class RemovedDashboardFeatureTests(unittest.TestCase):
    def test_dashboard_template_has_no_fun_tab_or_potato_controls(self):
        html = read(INDEX_HTML)
        for marker in (
            'nav-tab-fun', 'nav-fun-badge', 'data-tab="fun"',
            "switchNavTab('fun')", 'pane-fun', 'nav.fun', 'fetchFunStatus',
            'renderFunControls', 'saveFunConfig', 'triggerFunAction',
            'applyFunConfigToForm', 'funFormValues', 'funFormDirty',
            'funConfigLoaded', 'funStatusInFlight', 'funControlState',
            'ev-start-potato-btn', 'ev-stop-potato-btn', 'start_potato',
            'stop_potato', 'confetti_all', 'disco_all', 'jump_all',
            '/potato', 'Горячая картошка', 'Стоп картошки', 'Мини-игры для свободного круиза',
        ):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, html)
        # Duels description stays in the Races tab.
        self.assertIn('Дуэли 1×1', html)
        self.assertIn('/duel Ник', html)
        self.assertIn('/accept', html)

    def test_dashboard_python_and_css_have_no_fun_layer(self):
        app_py = read(APP_PY)
        for marker in (
            '/api/fun', 'api_fun_', 'FUN_CONFIG_PATH', 'FUN_SETTINGS_PATH',
            'FUN_STATE_PATH', 'FUN_DEFAULTS', '_sanitize_fun_config',
            'load_fun_config', 'write_fun_settings_file', '_read_fun_state',
            '_fun_spectators', '_status_fun_snapshot', 'start_potato',
            'stop_potato', 'START_POTATO', 'STOP_POTATO', 'fun_settings.txt',
            'fun_state.json', 'SET_FROAM', 'FUN_ACTION',
        ):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, app_py)
        self.assertNotIn('/api/fun', read(P0_JS))
        for css_path in (P0_CSS, TOKENS_CSS):
            css = read(css_path)
            self.assertNotIn('.fun-', css)
            self.assertNotIn('#pane-fun', css)

    def test_removed_action_endpoint_rejects_potato_actions(self):
        with mock.patch.object(dashboard, 'local_user_exists', return_value=False), \
             mock.patch.object(dashboard, 'user_role', side_effect=lambda user: user):
            app = dashboard.app
            app.config['TESTING'] = True
            client = app.test_client()
            with client.session_transaction() as session:
                session['user'] = 'admin'
            for action in ('start_potato', 'stop_potato'):
                with self.subTest(action=action):
                    response = client.post('/api/events/action', json={'action': action})
                    self.assertEqual(400, response.status_code)

    def test_fun_routes_are_not_registered(self):
        rules = {rule.rule for rule in dashboard.app.url_map.iter_rules()}
        self.assertFalse(any(rule.startswith('/api/fun') for rule in rules))

    def test_i18n_has_no_fun_or_potato_keys(self):
        for code in LOCALES:
            data = json.loads(read(I18N_DIR / (code + '.json')))
            for key in data:
                lowered = key.lower()
                for token in ('прикол', 'картош', 'автосфер', 'свободный рум',
                              'сферы в свободном руме', 'конфетти всем',
                              'дискотека всем', 'подбросить всех'):
                    with self.subTest(locale=code, key=key, token=token):
                        self.assertNotIn(token, lowered)
            # Calendar free_roam and race spheres keys stay.
            self.assertIn('Свободная езда', data)
            self.assertIn('Сферы на трассе', data)


if __name__ == '__main__':
    unittest.main()
