"""HUD-driven 1x1 duels: server/client Lua harnesses and static HUD checks."""

import importlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from scripts.hud_assets import hud_assets

ROOT = Path(__file__).resolve().parents[2]
SERVER_HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'duel_hud_server_harness.lua'
CLIENT_HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'duel_hud_client_harness.lua'
PLUGIN = ROOT / 'plugins' / 'server' / 'KunetskaEvents'
SERVER_LUA = PLUGIN / 'main.lua'
CLIENT_LUA = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'lua' / 'ge' /
              'extensions' / 'kunetskaEvents.lua')
MODSCRIPT = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'scripts' /
             'KunetskaEvents' / 'modScript.lua')
APP_VUE = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'ui' / 'modules' /
           'apps' / 'KunetskaLeaderboard' / 'app.vue')

SERVER_PASSES = (
    'duel_hud_events_registered',
    'duel_players_list_excludes_self_and_sanitizes',
    'duel_challenge_protocol_and_validation',
    'duel_challenge_replacement_notifies_old',
    'duel_decline_protocol',
    'duel_cancel_protocol',
    'duel_invite_expires_after_30s',
    'duel_disconnect_target_cancels_invite',
    'duel_disconnect_challenger_cancels_invite',
    'duel_old_chat_commands_share_flow',
    'duel_busy_rejects_second_challenge',
    'duel_challenge_rejected_during_proposal',
    'duel_new_race_clears_invites',
    'duel_pick_route_timeout_stops',
    'duel_invalid_routes_stop_cleanly',
    'duel_route_only_from_challenger',
    'duel_valid_route_builds_shared_grid_prepare',
    'duel_race_track_cleared',
    'duel_countdown_3_2_1_go_on_both_clients',
    'duel_racing_anticheat_win_and_no_top',
    'duel_repair_and_reset_freeze_5s',
    'duel_dnf_stops_duel',
    'duel_chat_dnf_surrenders',
    'duel_disconnect_stops_duel',
    'duel_timeout_20min_without_winner',
    'duel_accept_pending_keeps_invite',
    'duel_standings_clear_on_duel_start',
    'duel_pick_route_seq_stale_ignored',
    'duel_pick_route_none_seq_accepted',
)

CLIENT_PASSES = (
    'duel_route_picker_picks_straight_402m',
    'duel_route_picker_falls_back_to_201m',
    'duel_route_picker_rejects_steep_and_empty',
    'duel_prepare_slot0_teleport_freeze_no_track_or_cp',
    'duel_prepare_slot1_teleport',
    'duel_countdown_go_unfreezes_and_finish_plane_works',
    'duel_finish_suppresses_race_result_overlay',
    'duel_finish_normal_uses_start_direction_not_reversed_tail',
    'duel_client_event_payloads_to_hud',
    'duel_client_bridges_to_server',
    'duel_hud_ready_reemits_cached_invite',
    'old_duel_finish_picker_removed',
    'duel_picker_caches_adj_per_tier',
    'duel_picker_deadline_aborts_early',
)


def _runtime():
    for name in ('lua53', 'lua54'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class DuelServerHarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')
        cls.temp = tempfile.mkdtemp(prefix='ke-duel-server-')
        plugin = Path(cls.temp) / 'Resources' / 'Server' / 'KunetskaEvents'
        (plugin / 'runtime').mkdir(parents=True)
        shutil.copy(SERVER_LUA, plugin / 'main.lua')
        (plugin / 'admins.txt').write_text('111111\n', encoding='utf-8')
        (plugin / 'finish_point.txt').write_text('0.00|0.00|0.00|15.0|Test Finish\n', encoding='utf-8')
        (plugin / 'active_pool.txt').write_text('covet|Ibishu Covet|base_a\n', encoding='utf-8')
        (plugin / 'settings.txt').write_text(
            'language=ru\nallow_repair=0\nrepair_mode=disq\nrace_format=sprint\n'
            'random_start=0\nbomzh_filter=0\nwinter_tires=0\nready_check_enabled=0\n'
            'countdown_sec=3\nfinish_timeout=30\ncheckpoints_enabled=0\n'
            'dnf_broken=0\npowerup_mode=off\nbalance_enabled=0\nreset_limit=2\n'
            'finish_radius=15\n',
            encoding='utf-8',
        )
        previous = os.getcwd()
        try:
            os.chdir(cls.temp)
            if os.name == 'nt':
                runtime.execute('os.execute = function() return true end')
            runtime.execute(SERVER_HARNESS.read_text(encoding='utf-8'))
            cls.text = str(runtime.globals().results_text)
            cls.failures = int(runtime.globals().results_fail)
            cls.prints = str(runtime.globals().prints_text)
        finally:
            os.chdir(previous)
            shutil.rmtree(cls.temp, ignore_errors=True)

    def test_required_server_passes(self):
        for name in SERVER_PASSES:
            self.assertIn('PASS ' + name, self.text)

    def test_server_harness_has_no_failures(self):
        self.assertEqual(0, self.failures, self.text + '\n--- prints ---\n' + self.prints)
        self.assertNotIn('FAIL', self.text)


class DuelClientHarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')
        previous = os.getcwd()
        try:
            os.chdir(ROOT)
            if os.name == 'nt':
                runtime.execute('os.execute = function() return true end')
            runtime.execute(CLIENT_HARNESS.read_text(encoding='utf-8'))
            cls.text = str(runtime.globals().results_text)
            cls.failures = int(runtime.globals().results_fail)
            cls.prints = str(runtime.globals().prints_text)
        finally:
            os.chdir(previous)

    def test_required_client_passes(self):
        for name in CLIENT_PASSES:
            self.assertIn('PASS ' + name, self.text)

    def test_client_harness_has_no_failures(self):
        self.assertEqual(0, self.failures, self.text + '\n--- prints ---\n' + self.prints)
        self.assertNotIn('FAIL', self.text)


class DuelHudStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assets = hud_assets()
        cls.vue = assets.vue
        cls.script = assets.script
        cls.style = assets.style
        cls.template = assets.template
        cls.client = CLIENT_LUA.read_text(encoding='utf-8')
        cls.server = SERVER_LUA.read_text(encoding='utf-8')
        cls.modscript = MODSCRIPT.read_text(encoding='utf-8')

    def test_lobby_duel_button_opens_picker(self):
        for marker in (
            'class="kl-propose kl-propose-duel"',
            '@click="openDuelPicker"',
            "t('Дуэль', 'Duel')",
            'ke_duel_request()',
            'ke_duel_challenge(',
            'ke_duel_respond(',
            'ke_duel_cancel(',
            'ke_duelHudReady()',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.vue)

    def test_duel_overlays_and_pointer_transparency(self):
        for marker in (
            'v-if="duelPickerOpen" class="krp-overlay kduel-overlay"',
            'v-if="duelWaitingOpen" class="krp-overlay kduel-overlay"',
            'v-if="duelInviteOpen" class="krp-overlay kduel-overlay"',
            'role="dialog"',
            'role="listbox"',
            'aria-selected',
            'kduel-option:focus-visible',
            '.kduel-option',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.vue)
        overlay = self.style[self.style.index('.krp-overlay {'):]
        overlay_block = overlay[:overlay.index('}') + 1]
        self.assertIn('pointer-events: none;', overlay_block)
        panel = self.style[self.style.index('.krp-panel {'):]
        panel_block = panel[:panel.index('}') + 1]
        self.assertIn('pointer-events: auto;', panel_block)
        self.assertIn('min(20rem, 88vw)', self.style)

    def test_pickers_are_exclusive_and_have_loading_states(self):
        for marker in (
            'v-if="duelPlayersLoading"',
            'v-else-if="duelPlayersError"',
            'v-else-if="duelPlayers.length"',
            "t('Ищем игроков…', 'Looking for players…')",
            "t('Не удалось получить список игроков', 'Could not load the player list')",
            'v-if="mapOptionsLoading"',
            'v-if="proposalConfigsLoading"',
            'proposalFormatOptions',
            'mapPickerKeydown',
            'duelPickerKeydown',
            'proposalPickerKeydown',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.vue)
        lobby_start = self.script.index('function openProposalPicker() {')
        lobby_end = self.script.index('function proposeRace(', lobby_start)
        proposal_picker = self.script[lobby_start:lobby_end]
        self.assertIn('closeDuelPicker()', proposal_picker)
        map_start = self.script.index('function openMapPicker() {')
        map_end = self.script.index('function closeMapPicker()', map_start)
        self.assertIn('closeDuelPicker()', self.script[map_start:map_end])
        duel_start = self.script.index('function openDuelPicker() {')
        duel_end = self.script.index('function selectDuelPlayer(', duel_start)
        duel_picker = self.script[duel_start:duel_end]
        self.assertIn('proposalPickerOpen.value = false', duel_picker)
        self.assertIn('mapPickerOpen.value = false', duel_picker)
        self.assertIn('duelPlayersLoading.value = true', duel_picker)
        # Lobby buttons stay disabled while any picker is open.
        self.assertIn('proposalOpen || mapVoteOpen || proposalPickerOpen || mapPickerOpen || duelPickerOpen',
                      self.vue)
        self.assertIn('proposalOpen || mapVoteOpen || mapPickerOpen || proposalPickerOpen || duelPickerOpen',
                      self.vue)

    def test_duel_events_subscribed_and_unsubscribed(self):
        for name in ('KunetskaDuelPlayers', 'KunetskaDuelInvite', 'KunetskaDuelStatus'):
            with self.subTest(event=name):
                self.assertIn("events.on('%s'" % name, self.script)
                self.assertIn("events.off('%s'" % name, self.script)
        for fn in ('applyDuelPlayers', 'applyDuelInvite', 'applyDuelStatus'):
            self.assertIn('function %s(' % fn, self.script)

    def test_duel_overlays_close_on_countdown_race_and_stop(self):
        self.assertIn('closeDuelOverlays()', self.script)
        countdown = self.script[self.script.index('function applyCountdown(payload) {'):]
        countdown = countdown[:countdown.index('\n}\n')]
        self.assertIn('closeDuelOverlays()', countdown)
        standings = self.script[self.script.index('function applyStandings(data) {'):]
        standings = standings[:standings.index('\n}\n')]
        self.assertIn('closeDuelOverlays()', standings)
        result = self.script[self.script.index('function applyResult(payload) {'):]
        result = result[:result.index('\n}\n')]
        self.assertIn('closeDuelOverlays()', result)

    def test_escape_closes_picker_but_not_server_invite(self):
        start = self.script.index('hudKeydownHandler = (event) => {')
        end = self.script.index("document.addEventListener('keydown', hudKeydownHandler, true)", start)
        handler = self.script[start:end]
        self.assertIn('closeDuelPicker()', handler)
        for forbidden in ('hideDuelInvite()', 'duelInviteOpen.value = false',
                          'respondDuelInvite(', 'closeDuelOverlays()'):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, handler)

    def test_client_protocol_and_old_picker_removed(self):
        for marker in (
            'addSafeHandler("ke_duel_pick_route", M.ke_duel_pick_route)',
            'addSafeHandler("ke_duel_players", M.ke_duel_players)',
            'addSafeHandler("ke_duel_invite", M.ke_duel_invite)',
            'addSafeHandler("ke_duel_status", M.ke_duel_status)',
            'M.ke_duel_pick_route = function(rawData)',
            'M.ke_duel_players = function(raw)',
            'M.ke_duel_invite = function(raw)',
            'M.ke_duel_status = function(raw)',
            'function ke_duel_request()',
            'function ke_duel_challenge(targetPid)',
            'function ke_duel_respond(fromPid, accept)',
            'function ke_duel_cancel(targetPid)',
            'KunetskaDuelPlayers',
            'KunetskaDuelInvite',
            'KunetskaDuelStatus',
            'TriggerServerEvent("ke_duel_finish", payload)',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.client)
        for marker in ('ke_duel_pick_finish', 'onDuelPickFinish'):
            with self.subTest(removed=marker):
                self.assertNotIn(marker, self.client)
                self.assertNotIn(marker, self.server)
        for marker in (
            'if not ke_duel_request then',
            'if not ke_duel_challenge then',
            'if not ke_duel_respond then',
            'if not ke_duel_cancel then',
            'if not ke_duelHudReady then',
        ):
            with self.subTest(stub=marker):
                self.assertIn(marker, self.modscript)

    def test_server_protocol_markers(self):
        for marker in (
            'ke_duel_players',
            'ke_duel_invite',
            'ke_duel_status',
            'ke_duel_pick_route',
            'ke_duel_request',
            'ke_duel_challenge',
            'ke_duel_respond',
            'ke_duel_cancel',
            'duelPreparePayload',
            'duelTickInvites',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.server)


if __name__ == '__main__':
    unittest.main()
