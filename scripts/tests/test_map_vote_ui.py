"""Client-side map vote: Lua extension protocol, Vue HUD and Lua harness."""

import importlib
import re
import unittest
from pathlib import Path

from scripts.hud_assets import hud_assets

ROOT = Path(__file__).resolve().parents[2]
LUA = ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'lua' / 'ge' / 'extensions' / 'kunetskaEvents.lua'
VUE = ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'ui' / 'modules' / 'apps' / 'KunetskaLeaderboard' / 'app.vue'
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'map_vote_client_harness.lua'


def _runtime():
    for name in ('lua54', 'lua53'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class MapVoteLuaStaticTests(unittest.TestCase):
    def setUp(self):
        self.lua = LUA.read_text(encoding='utf-8')

    def test_extension_has_protocol_handlers_and_bridges(self):
        for marker in (
            'function M.onMapOptions(raw)',
            'function M.onMapVote(raw)',
            'M._emitMapOptions = function(',
            'M._emitMapVote = function(',
            'guihooks.trigger("KunetskaMapOptions"',
            'guihooks.trigger("KunetskaMapVote"',
            'addSafeHandler("ke_map_options", M.onMapOptions)',
            'addSafeHandler("ke_map_proposal", M.onMapVote)',
            'M.ke_map_options = M.onMapOptions',
            'M.ke_map_proposal = M.onMapVote',
            'function M.requestMapVote()',
            'function M.proposeMapVote(mapPath)',
            'function M.voteMapVote(vote)',
            'function ke_map_vote_request()',
            'function ke_map_vote_propose(path)',
            'function ke_map_vote_vote(vote)',
            'M.ke_map_vote_request = ke_map_vote_request',
            'M.ke_map_vote_propose = ke_map_vote_propose',
            'M.ke_map_vote_vote = ke_map_vote_vote',
        ):
            self.assertIn(marker, self.lua)

    def test_extension_uses_server_contract(self):
        block_start = self.lua.index('PLAYER-PROPOSED MAP VOTE')
        block = self.lua[block_start:self.lua.index('function M.ke_repair_checkpoint()', block_start)]
        for marker in (
            'TriggerServerEvent("ke_map_options_req", "")',
            'TriggerServerEvent("ke_map_vote_state_req", "")',
            'TriggerServerEvent("ke_propose_map", path)',
            'TriggerServerEvent("ke_vote_map", isYes and "1" or "0")',
            '"/levels/"',
            'path:match("^[%w_%.%-/]+$")',
            '#path >= 120',
            'M._MAP_VOTE_MAX_OPTIONS = 200',
            'targetPath',
            'targetName',
            'online',
        ):
            self.assertIn(marker, block)

    def test_map_vote_hidden_on_stop_and_clear(self):
        self.assertIn('if M._emitMapVote then M._emitMapVote(false) end', self.lua)
        # clearMarkers, onStop and onClientEndMission all drop the overlay.
        self.assertGreaterEqual(self.lua.count('if M._emitMapVote then M._emitMapVote(false) end'), 3)

    def test_no_new_top_level_locals(self):
        count = sum(1 for line in self.lua.splitlines() if re.match(r'^local\s', line))
        # Existing baseline is 120; LuaJIT allows at most 200 per chunk.
        self.assertLessEqual(count, 200)

    def test_mod_script_has_early_map_vote_stubs(self):
        mod_script = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'scripts'
                      / 'KunetskaEvents' / 'modScript.lua').read_text(encoding='utf-8')
        for name in ('ke_map_vote_request', 'ke_map_vote_propose', 'ke_map_vote_vote'):
            self.assertIn(f'if not {name} then function {name}(', mod_script)


class MapVoteVueTests(unittest.TestCase):
    def setUp(self):
        self.vue = hud_assets().vue

    def test_map_button_and_picker_markup(self):
        for marker in (
            'class="kl-lobby-actions"',
            'class="kl-propose kl-propose-map"',
            'v-if="proposeVisible"',
            ':disabled="proposalOpen || mapVoteOpen || mapPickerOpen || proposalPickerOpen || duelPickerOpen"',
            ':aria-label="t(\'Карта\', \'Map\')"',
            'class="kl-icon"',
            '</svg></button>',
            '@click="openMapPicker"',
            'v-if="mapPickerOpen"',
            'СМЕНА КАРТЫ',
            'CHANGE MAP',
            'class="krm-list"',
            'class="krm-option"',
            'krm-option-active',
            '@click="selectMapOption(item.path)"',
            'mapOptionMeta(item)',
            'Список карт недоступен',
            'Map list is unavailable',
            '@click="closeMapPicker"',
            'Отмена',
            'Cancel',
            '@click="proposeMapChange"',
            'Предложить смену карты',
            'Propose map change',
        ):
            self.assertIn(marker, self.vue)

    def test_map_button_is_icon_only_with_aria_label(self):
        start = self.vue.index('class="kl-propose kl-propose-map"')
        btn_start = self.vue.rindex('<button', 0, start)
        btn_end = self.vue.index('</button>', start)
        button = self.vue[btn_start:btn_end + len('</button>')]
        self.assertIn(':aria-label="t(\'Карта\', \'Map\')"', button)
        self.assertIn('<svg viewBox="0 0 24 24" class="kl-icon" aria-hidden="true">', button)
        self.assertIn('</svg></button>', button)
        body_after_svg = button[button.index('</svg>') + len('</svg>'):button.index('</button>')]
        self.assertEqual('', body_after_svg.strip())
        self.assertNotIn('t(\'Карта\', \'Map\') }}</', button)

    def test_map_button_css_is_square(self):
        for marker in (
            '.kl-lobby-actions .kl-propose-map {',
            'width: 34px;',
            'min-width: 34px;',
            '.kl-compact .kl-lobby-actions .kl-propose-map {',
            'width: 30px;',
            'min-width: 30px;',
        ):
            self.assertIn(marker, self.vue)
        for selector in ('.kl-lobby-actions .kl-propose-map {',
                         '.kl-compact .kl-lobby-actions .kl-propose-map {'):
            start = self.vue.index(selector)
            block = self.vue[start:self.vue.index('}', start) + 1]
            for marker in ('padding: 0;', 'flex: 0 0 auto;'):
                self.assertIn(marker, block)

    def test_lobby_action_order_puts_map_icon_last(self):
        template = hud_assets().template
        start = template.index('class="kl-lobby-actions"')
        end = template.index('</div>', start)
        row = template[start:end]
        propose_pos = row.index('class="kl-propose"')
        duel_pos = row.index('class="kl-propose kl-propose-duel"')
        map_pos = row.index('class="kl-propose kl-propose-map"')
        self.assertLess(propose_pos, duel_pos)
        self.assertLess(duel_pos, map_pos)

    def test_map_vote_overlay_markup(self):
        for marker in (
            'v-if="mapVoteOpen"',
            'ГОЛОСОВАНИЕ ЗА КАРТУ',
            'MAP VOTE',
            'mapVoteTargetName',
            'mapVoteTargetPath',
            'mapVoteProposer',
            'mapVoteSeconds',
            'mapVoteYes',
            'mapVoteNo',
            'mapVoteOnline',
            'Нужно 100%',
            'All players:',
            '@click="voteMap(1)"',
            '@click="voteMap(0)"',
            "mapVoteChoice === 1",
            "mapVoteChoice === 0",
            'krp-overlay krmv-overlay',
            'krp-panel krmv-panel',
        ):
            self.assertIn(marker, self.vue)

    def test_lua_bridge_events_and_engine_calls(self):
        for marker in (
            "events.on('KunetskaMapOptions', applyMapOptions)",
            "events.on('KunetskaMapVote', applyMapVote)",
            "events.off('KunetskaMapOptions', applyMapOptions)",
            "events.off('KunetskaMapVote', applyMapVote)",
            "engineLua('ke_map_vote_request()')",
            "ke_map_vote_propose('${escaped}')",
            "ke_map_vote_vote(1)",
            "ke_map_vote_vote(0)",
            'provideMapOptions: undefined',
        ):
            if marker == 'provideMapOptions: undefined':
                self.assertNotIn('provideMapOptions', self.vue)
            else:
                self.assertIn(marker, self.vue)

    def test_map_vote_closes_on_phase_change_and_clears_timer(self):
        for marker in (
            'function hideMapVote()',
            'clearMapVoteTimer()',
            'function clearMapVoteTimer()',
            'if (mapVoteOpen.value) hideMapVote()',
            'if (mapPickerOpen.value) closeMapPicker()',
            'mapVoteOpen.value = false',
            'mapVoteChoice.value = null',
            'clearInterval(mapVoteTimer)',
            'if (mapVoteSeconds.value > 0) mapVoteSeconds.value -= 1',
            'hideMapVote()',
        ):
            self.assertIn(marker, self.vue)

    def test_map_panel_css_keeps_hud_layout(self):
        for marker in (
            '.kl-lobby-actions',
            '.kl-lobby-actions .kl-propose-map',
            '.kl-compact .kl-lobby-actions',
            '.krm-panel',
            '.krm-list',
            '.krm-option',
            '.krm-option-active',
            '.krmv-panel',
            '.krmv-rule',
            '.krp-btn-yes.krp-btn-on',
            '.krp-btn-no.krp-btn-on',
            'flex-wrap: wrap',
            'pointer-events: auto',
            '.krp-overlay',
            'pointer-events: none',
        ):
            self.assertIn(marker, self.vue)


class MapVoteLuaHarnessTests(unittest.TestCase):
    def test_map_vote_client_harness(self):
        runtime = _runtime()
        if runtime is None:
            self.skipTest('lupa with Lua 5.3 or 5.4 is required')
        import os
        previous = Path.cwd()
        try:
            os.chdir(ROOT)
            runtime.execute(HARNESS.read_text(encoding='utf-8'))
            text = str(runtime.globals().results_text)
            failures = int(runtime.globals().results_fail)
            expected = [
                'PASS options_parse_basic',
                'PASS options_parse_fields',
                'PASS options_empty_list',
                'PASS options_garbage_tolerated',
                'PASS options_capped',
                'PASS proposal_show_fields',
                'PASS proposal_numbers_clamped',
                'PASS proposal_hide_and_invalid',
                'PASS request_sends_options_and_state',
                'PASS propose_valid_path',
                'PASS propose_rejects_invalid_paths',
                'PASS vote_normalized',
                'PASS global_bridges_present',
                'PASS global_bridges_dispatch',
                'PASS handlers_registered_after_load',
            ]
            for name in expected:
                self.assertIn(name, text)
            self.assertEqual(0, failures, text)
            self.assertNotIn('FAIL', text)
        finally:
            os.chdir(previous)


if __name__ == '__main__':
    unittest.main()
