"""Static and functional guards for removed features.

Hot potato and the free-roam "Pranks" layer (auto spheres, quick prank actions,
/api/fun/*), the bot racer experiment, and the separate speed-radar subsystem
were removed from the project. Duels 1x1, race spheres/abilities, telemetry
and session statistics, the ??? mystery mode and the calendar free_roam kind
must stay intact.
"""

import json
import unittest
from pathlib import Path
from unittest import mock

from scripts.tests.dashboard_fixture import app as dashboard
from scripts.dashboard_assets import bundle_index
from scripts.hud_assets import hud_assets

ROOT = Path(__file__).resolve().parents[2]
INDEX_HTML = ROOT / 'dashboard' / 'templates' / 'index.html'
APP_PY = ROOT / 'dashboard' / 'app.py'
P0_JS = ROOT / 'dashboard' / 'static' / 'js' / 'p0.js'
P0_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'p0.css'
TOKENS_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'tokens.css'
APP_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'app.css'
I18N_DIR = ROOT / 'dashboard' / 'static' / 'i18n'
SERVER = ROOT / 'plugins' / 'server' / 'KunetskaEvents' / 'main.lua'
MODULES = ROOT / 'plugins' / 'server' / 'KunetskaEvents' / 'modules.json'
CLIENT = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'lua' / 'ge' /
          'extensions' / 'kunetskaEvents.lua')
LOCALES = ('en', 'ru', 'de', 'es', 'fr', 'pl', 'pt-br')


def read(path):
    return Path(path).read_text(encoding='utf-8')


DASHBOARD_PY = (
    APP_PY,
    ROOT / 'dashboard' / 'panel_api.py',
    ROOT / 'dashboard' / 'server_control.py',
    ROOT / 'dashboard' / 'mods_api.py',
    ROOT / 'dashboard' / 'events_api.py',
    ROOT / 'dashboard' / 'track_api.py',
    ROOT / 'dashboard' / 'map_vote.py',
)


def read_dashboard():
    return ''.join(read(path) for path in DASHBOARD_PY)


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

    def test_bot_racer_removed_from_server(self):
        for marker in (
            'botRacer', 'BOT_RACER_MAX', 'seedRaceBots', 'state.bots',
            'BOT RACERS', 'ke_onBotStart', 'ke_onBotStop', 'ke_onBotState',
            'ke_onBotFail', 'ke_onBotTeleport', 'ke_onBotProgress',
            'ke_onBotFinished', 'ke_bot_start', 'ke_bot_stop', 'ke_bot_state',
            'ke_bot_fail', 'ke_bot_tp', 'ke_bot_progress', 'ke_bot_finished',
            'BOT_START', 'BOT_STOP', '/kebot', '/kebotstop', '"bot":',
            'Бот-соперник', 'Ботов нет', 'бот убран', 'бота сейчас нет',
        ):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, self.server)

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

    def test_bot_racer_removed_from_client(self):
        for marker in (
            'BOT RACERS', 'M._bots', '_botLog', '_botTeleportPing',
            '_botClearAll', '_botPath', '_botNearest', '_botSpawnSpot',
            '_botSpawn', '_botGridSlot', '_botGridPos', '_botDrive',
            '_botWatch', 'ke_bots', 'ke_bot_state', '_botApplySphere',
            '_botPickup', '_routeRemaining', '_botReport', '_botGo',
            '_botHalt', '_botToGrid', '_botTick', 'ke_bot_tp',
            'ke_bot_progress', 'ke_bot_finished', 'ke_bot_fail',
            'ke_bot_start', 'ke_bot_stop',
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
        html = bundle_index()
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
        app_py = read_dashboard()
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
        for css_path in (P0_CSS, TOKENS_CSS, APP_CSS):
            css = read(css_path)
            self.assertNotIn('.fun-', css)
            self.assertNotIn('#pane-fun', css)

    def test_dashboard_bot_racer_removed(self):
        html = bundle_index()
        for marker in (
            'ev-bot-', 'ev-bot-hint', 'ev-bot-start-btn', 'ev-bot-stop-btn',
            'bot_start', 'bot_stop', 'BOT_START', 'BOT_STOP',
            'ev-action-group--bot', '--bot-on-text', 'ev-bot-on',
            'Бот-соперник', 'Добавить бота', 'Убрать бота', 'Ботов нет',
            'botHint', 'st.bot',
        ):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, html)
        app_py = read_dashboard()
        for marker in ('bot_start', 'bot_stop', 'BOT_START', 'BOT_STOP',
                       'botRacer', 'ke_bot_'):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, app_py)
        for css_path in (TOKENS_CSS,):
            css = read(css_path)
            self.assertNotIn('--bot-on-text', css)

    def test_docs_have_no_bot_racer(self):
        docs = [
            ROOT / 'AGENTS.md',
            ROOT / 'README.md', ROOT / 'README.ru.md', ROOT / 'README.de.md',
            ROOT / 'README.es.md', ROOT / 'README.fr.md', ROOT / 'README.pl.md',
            ROOT / 'README.pt-BR.md',
        ] + [
            ROOT / 'docs' / name for name in (
                'events.md', 'client-mod.md', 'commands.md', 'dashboard.md',
                'roadmap.md', 'contracts/race-formats.md',
            )
        ] + [
            ROOT / 'docs' / 'en' / name for name in (
                'events.md', 'client-mod.md', 'commands.md', 'dashboard.md',
                'roadmap.md',
            )
        ]
        markers = (
            'botRacer', 'ke_bot', '_bot', 'BOT_START', 'BOT_STOP', '/kebot',
            'Бот-соперник', 'Добавить бота', 'Убрать бота', 'Ботов нет',
            'после шести слотов', 'after six player slots',
            'боты в зачёт', 'bots are not classified',
            'сферы, бот', 'spheres, bot',
            'Бот использует ту же', 'the bot uses the same',
        )
        for path in docs:
            text = read(path)
            for marker in markers:
                with self.subTest(path=str(path.relative_to(ROOT)), marker=marker):
                    self.assertNotIn(marker, text)

    def test_removed_action_endpoint_rejects_potato_actions(self):
        with mock.patch.object(dashboard, 'local_user_exists', return_value=False), \
             mock.patch.object(dashboard, 'user_role', side_effect=lambda user: user):
            app = dashboard.app
            app.config['TESTING'] = True
            client = app.test_client()
            with client.session_transaction() as session:
                session['user'] = 'admin'
            for action in ('start_potato', 'stop_potato', 'bot_start', 'bot_stop'):
                with self.subTest(action=action):
                    response = client.post('/api/events/action', json={'action': action})
                    self.assertEqual(400, response.status_code)

    def test_race_now_endpoint_and_server_button_are_removed(self):
        rules = {rule.rule for rule in dashboard.app.url_map.iter_rules()}
        self.assertNotIn('/api/p0/race-now', rules)
        p0_files = sorted((ROOT / 'dashboard').glob('p0_*.py'))
        self.assertIn(ROOT / 'dashboard' / 'p0_backend.py', p0_files)
        for p0_path in p0_files:
            backend_src = read(p0_path)
            for marker in ('/api/p0/race-now', 'p0_race_now', 'race.now'):
                with self.subTest(file=p0_path.name, marker=marker):
                    self.assertNotIn(marker, backend_src)
        for name, path in (('index.html', None), ('p0.js', P0_JS)):
            text = bundle_index() if path is None else read(path)
            for marker in ('p0-race-now-note', 'race-now', 'p0RaceNowById',
                           'preset-run', 'На сервере'):
                with self.subTest(file=name, marker=marker):
                    self.assertNotIn(marker, text)
        for code in LOCALES:
            data = json.loads(read(I18N_DIR / (code + '.json')))
            for key in ('На сервере',
                        'Отправить сценарий на сервер для немедленного запуска',
                        'Настройки применены, команда старта поставлена в очередь.',
                        'Команда старта отправлена на сервер'):
                with self.subTest(locale=code, key=key):
                    self.assertNotIn(key, data)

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
            for key in data:
                for token in ('бот-соперник', 'добавить бота', 'убрать бота', 'ботов нет'):
                    with self.subTest(locale=code, key=key, token=token):
                        self.assertNotIn(token, key.lower())


class RemovedRadarFeatureTests(unittest.TestCase):
    def test_server_has_no_radar_subsystem_but_keeps_telemetry_stats(self):
        server = read(SERVER)
        for marker in (
            'radar', 'Radar', 'RADAR', '/addradar', '/delradar', '/radars',
            'ADD_RADAR', 'DEL_RADAR', 'ke_onAddRadarPos', 'ke_onRadarHit',
            'ke_radars_sync', 'ke_req_radar_pos', 'radars.txt',
        ):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, server)
        for marker in (
            'sessionStats', 'eventFeed', 'writeTelemetryStatsJson',
            'ke_onTelemetry', 'ke_onCrash', 'ke_telemetry', 'ke_crash',
            'RESET_STATS', '/stats', 'telemetry_stats.json',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, server)

    def test_client_has_no_radar_subsystem_but_keeps_telemetry(self):
        client = read(CLIENT)
        self.assertNotIn('radar', client.lower())
        for marker in (
            'updateTelemetry', 'ke_crash', 'ke_telemetry',
            'M._resetCrashSampler',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, client)
        self.assertFalse((
            ROOT / 'plugins' / 'client' / 'KunetskaEvents' /
            'art' / 'sound' / 'ke_radar.wav'
        ).exists())

    def test_dashboard_has_no_radar_ui_or_api(self):
        app_py = read_dashboard()
        html = bundle_index()
        for name, text in (
            ('app.py', app_py), ('index.html', html),
            ('p0.js', read(P0_JS)), ('p0.css', read(P0_CSS)),
        ):
            with self.subTest(file=name):
                self.assertNotIn('radar', text.lower())
                self.assertNotIn('радар', text.lower())
        for marker in (
            "'/api/telemetry/stats'", 'reset_stats',
            'telemetry_stats.json',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, app_py)
        for marker in ('add_radar', 'del_radar', 'ADD_RADAR', 'DEL_RADAR'):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, app_py)
        for marker in ('Телеметрия', 'tel-feed-list', 'resetTelemetryStats'):
            with self.subTest(marker=marker):
                self.assertIn(marker, html)
        for marker in (
            'tel-radars-list', 'tel-radar-name', 'tel-add',
            'addRadarManual', 'deleteRadar',
        ):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, html)

    def test_i18n_has_no_radar_keys(self):
        for code in LOCALES:
            data = json.loads(read(I18N_DIR / (code + '.json')))
            for key, value in data.items():
                lowered = (key + ' ' + value).lower()
                for token in ('радар', 'radar', '/addradar'):
                    with self.subTest(locale=code, key=key, token=token):
                        self.assertNotIn(token, lowered)
            self.assertIn('Телеметрия', data)
            self.assertIn('Килл-фид аварий', data)

    def test_active_docs_have_no_radars(self):
        docs = [
            ROOT / 'AGENTS.md',
            ROOT / 'README.md', ROOT / 'README.ru.md', ROOT / 'README.de.md',
            ROOT / 'README.es.md', ROOT / 'README.fr.md', ROOT / 'README.pl.md',
            ROOT / 'README.pt-BR.md', ROOT / 'docs' / 'README.md',
        ] + [
            ROOT / 'docs' / name for name in (
                'events.md', 'client-mod.md', 'commands.md', 'dashboard.md',
                'roadmap.md',
            )
        ] + [
            ROOT / 'docs' / 'en' / name for name in (
                'events.md', 'client-mod.md', 'commands.md', 'dashboard.md',
                'roadmap.md',
            )
        ] + [
            ROOT / 'docs' / 'architecture' / name for name in (
                'modules.md', 'module-manager.md',
            )
        ]
        for path in docs:
            text = read(path)
            for marker in ('radar', 'радар'):
                with self.subTest(path=str(path.relative_to(ROOT)), marker=marker):
                    self.assertNotIn(marker, text.lower())

    def test_telemetry_endpoints_keep_stats_and_reject_radar_actions(self):
        import tempfile
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'telemetry_stats.json'
            path.write_text(json.dumps({
                'stats': [{'name': 'Player1', 'dist_km': 1.5,
                           'max_speed': 120, 'crashes': 2}],
                'feed': [{'ts': '12:00:00', 'type': 'crash',
                          'text': 'Player1 crashed'}],
            }), encoding='utf-8')
            with mock.patch.object(dashboard, 'local_user_exists', return_value=False), \
                 mock.patch.object(dashboard, 'user_role', side_effect=lambda user: user), \
                 mock.patch.object(dashboard, 'TELEMETRY_STATS_PATH', str(path)), \
                 mock.patch.object(dashboard, 'send_events_cmd') as send_mock:
                app = dashboard.app
                app.config['TESTING'] = True
                client = app.test_client()
                with client.session_transaction() as session:
                    session['user'] = 'admin'
                response = client.get('/api/telemetry/stats')
                self.assertEqual(200, response.status_code)
                data = response.get_json()
                self.assertEqual(1, len(data['stats']))
                self.assertEqual(1, len(data['feed']))
                self.assertNotIn('radars', data)
                for action in ('add_radar', 'del_radar'):
                    with self.subTest(action=action):
                        response = client.post(
                            '/api/telemetry/action', json={'action': action})
                        self.assertEqual(400, response.status_code)
                send_mock.assert_not_called()
                response = client.post(
                    '/api/telemetry/action', json={'action': 'reset_stats'})
                self.assertEqual(200, response.status_code)
                send_mock.assert_called_once_with('RESET_STATS')


class LegacyCompatibilityRemovalTests(unittest.TestCase):
    def setUp(self):
        self.server = read(SERVER)
        self.client = read(CLIENT)
        self.app_py = read_dashboard()
        self.html = bundle_index()
        self.p0_js = read(P0_JS)

    def test_server_legacy_commands_and_short_payloads_are_gone(self):
        for marker in (
            '"/setfinish"', '"/randomfinish"', '"/rf"', '"/randomderby"',
            '"/derby"', '"/roulette"', 'RANDOM_FINISH', 'SET_FINISH|',
            'START_DERBY', 'START_RANDOM_DERBY', 'figure8',
            'pending_finish_pick', 'keAdvanceFinishPick',
            'requestRandomFinish(playerID', 'ke_req_pos',
        ):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, self.server)

    def test_server_current_commands_and_formats_remain(self):
        for marker in (
            '"/race"', '"/auto"', '"/roll"', '^/duel%s+(.+)$',
            '"/accept"', '"/decline"', '"/top"', '"/stats"',
            '"/stoprace"', '"/dnf"', 'START_AUTO', 'START_RACE',
            'START_RANDOM_RACE', 'ROLL_CAR',
            'v == "sprint"', 'v == "rally"', 'v == "ring"',
            'v == "drag"', 'v == "derby"', 'v == "heat_final"',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.server)
        # START_RANDOM_RACE requires the format before the random-start flag.
        self.assertIn('local rep, rad, m, mn, mx, fmt, rs = parts[2], parts[3], parts[4], parts[5], parts[6], parts[7], parts[8]', self.server)
        # Old slash commands are not handled anymore.
        for cmd in ('/setfinish', '/randomfinish', '/rf', '/randomderby',
                    '/derby', '/roulette'):
            with self.subTest(cmd=cmd):
                self.assertNotIn('low == %s' % repr(cmd).replace("'", '"'), self.server)

    def test_client_requires_current_wire_payloads(self):
        for marker in (
            'if not model or model == "" or #parts < 26 then return end',
            'if (parts[1] or "") == "show" and #parts >= 11 then',
            'local parsedFormat = tostring(parts[6] or ""):lower()',
            'configId = tostring(parts[7] or "")',
            'M.RACE_FORMAT_LABELS = {',
            'derby = "ДЕРБИ"',
            'TriggerServerEvent("ke_send_drag", payload)',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.client)
        for marker in (
            'figure8', 'ВОСЬМЁРКА', '#parts < 10',
            'M._normalizeProposalFormat',
            'parts[24] or ""', 'parts[23] or ""',
            'repairMode == nil', 'older payload',
            'ke_req_pos', 'onReqPos', 'вручную',
        ):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, self.client)
        # ke_send_drag always formats 10 fields.
        self.assertIn('"%.2f|%.2f|%.2f|%.2f|%.2f|%.2f|%.3f|%.3f|%.1f|%s"',
                      self.client)

    def test_dashboard_and_hud_remove_legacy_actions_and_figure8(self):
        for marker in (
            'EVENTS_TRACKS_LEGACY_MODES', 'prefer_library',
            'start_derby', 'start_random_derby', 'start_random_race',
            'START_DERBY', 'START_RANDOM_DERBY', 'RANDOM_FINISH', 'figure8',
        ):
            with self.subTest(file='app.py', marker=marker):
                self.assertNotIn(marker, self.app_py)
        self.assertIn("if action == 'start_race':", self.app_py)
        self.assertIn("if action == 'start_auto':", self.app_py)
        self.assertIn("if action == 'roll_car':", self.app_py)
        self.assertIn('f"START_RANDOM_RACE|{rep}|{rad}|{mode}|{mn}|{mx}|{race_format}|1"',
                      self.app_py)
        library = read(ROOT / 'dashboard' / 'track_library.py')
        for marker in ('TRACK_MODE_LEGACY', 'prefer_library', "'off': 'generate'"):
            with self.subTest(file='track_library.py', marker=marker):
                self.assertNotIn(marker, library)
        for name, text in (
            ('index.html', self.html), ('p0.js', self.p0_js),
            ('notify.py', read(ROOT / 'dashboard' / 'notify.py')),
            ('app.vue', hud_assets().vue),
        ):
            for marker in ('figure8', 'FIGURE 8', 'ВОСЬМЁРКА',
                           '/setfinish', '/randomfinish'):
                with self.subTest(file=name, marker=marker):
                    self.assertNotIn(marker, text)
        self.assertNotIn("d.tracks_mode === 'off' ? 'generate' : 'library'", self.html)
        for code in LOCALES:
            data = json.loads(read(I18N_DIR / (code + '.json')))
            for key in data:
                with self.subTest(locale=code, key=key):
                    self.assertNotIn('/setfinish', key)
                    self.assertNotIn('figure8', key.lower())

    def test_old_tracks_modes_fall_back_to_library(self):
        from dashboard import track_library as tl
        for value in ('off', 'prefer_library', 'collect', 'random', ' OFF ',
                      'weird', '', None):
            with self.subTest(value=value):
                self.assertEqual('library', tl.normalize_track_mode(value))
        self.assertEqual('generate', tl.normalize_track_mode('generate'))
        self.assertEqual('library', dashboard._sanitize_tracks_mode('off'))
        self.assertEqual('library', dashboard._sanitize_tracks_mode('prefer_library'))
        self.assertEqual('library', dashboard._sanitize_tracks_mode('collect'))
        self.assertEqual('library', dashboard._sanitize_tracks_mode('random'))
        self.assertEqual('generate', dashboard._sanitize_tracks_mode('generate'))

    def test_active_docs_have_no_legacy_commands_or_mapping(self):
        docs = [
            ROOT / 'AGENTS.md',
            ROOT / 'README.md', ROOT / 'README.ru.md', ROOT / 'README.de.md',
            ROOT / 'README.es.md', ROOT / 'README.fr.md', ROOT / 'README.pl.md',
            ROOT / 'README.pt-BR.md', ROOT / 'docs' / 'README.md',
        ] + [
            ROOT / 'docs' / name for name in (
                'commands.md', 'events.md', 'client-mod.md', 'dashboard.md',
                'notifications.md', 'roadmap.md',
                'contracts/race-formats.md', 'contracts/track-cache.md',
                'contracts/checkpoint-evidence.md', 'contracts/p0.md',
            )
        ] + [
            ROOT / 'docs' / 'en' / name for name in (
                'commands.md', 'events.md', 'client-mod.md', 'dashboard.md',
                'notifications.md', 'roadmap.md',
            )
        ]
        markers = (
            '/setfinish', '/randomfinish', '/randomderby', '/roulette',
            '`/derby`', 'figure8', 'Figure 8', 'prefer_library',
            'старый пятипольный', 'old five-field',
            'старые клиенты', 'old clients', 'старые серверы', 'old servers',
            'older payloads', 'старые payload',
        )
        for path in docs:
            text = read(path)
            for marker in markers:
                with self.subTest(path=str(path.relative_to(ROOT)), marker=marker):
                    self.assertNotIn(marker, text)
        ru_commands = read(ROOT / 'docs' / 'commands.md')
        en_commands = read(ROOT / 'docs' / 'en' / 'commands.md')
        for marker in ('/race', '/auto', '/roll', '/duel', '/accept',
                       '/decline', '/top', '/stats', '/stoprace', '/dnf'):
            with self.subTest(doc='commands.md', marker=marker):
                self.assertIn(marker, ru_commands)
                self.assertIn(marker, en_commands)


if __name__ == '__main__':
    unittest.main()
