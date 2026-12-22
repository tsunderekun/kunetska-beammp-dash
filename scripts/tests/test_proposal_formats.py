"""Player race proposals with an explicit race type: server allowlist/launch,
client Lua protocol and the HUD picker + vote label."""

import importlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from scripts.hud_assets import hud_assets

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / 'plugins' / 'server' / 'KunetskaEvents'
SERVER = PLUGIN / 'main.lua'
CLIENT = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'lua' / 'ge'
          / 'extensions' / 'kunetskaEvents.lua')
VUE = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'ui' / 'modules'
       / 'apps' / 'KunetskaLeaderboard' / 'app.vue')
CLIENT_HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'map_vote_client_harness.lua'
SERVER_HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'proposal_formats_server_harness.lua'


def _runtime():
    for name in ('lua54', 'lua53'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class ProposalFormatStaticTests(unittest.TestCase):
    def setUp(self):
        self.server = SERVER.read_text(encoding='utf-8')
        self.client = CLIENT.read_text(encoding='utf-8')
        self.vue = hud_assets().vue

    def test_server_allowlist_and_protocol(self):
        for marker in (
            'KE_PROPOSAL_FORMATS = {',
            'random = true,',
            'sprint = true,',
            'derby = true,',
            'rally = true,',
            'ring = true,',
            'heat_final = true,',
            'drag = true,',
            'function keProposalFormatKey(raw)',
            'function keProposalFormatLabel(key)',
            'local format = keProposalFormatKey(data)',
            'format = format,',
            'return string.format("show|%s|%d|%d|%d|%s",',
            'local format = keProposalFormatKey(pr.format) or "random"',
            'if format == "drag" or format == "rally" or format == "ring" then',
            'local started = startRace(allowRepair, radius, true, false, false, format)',
            'race_format = format ~= "random" and format or nil,',
            'local function startRace(allowRepair, radiusOverride, useRandomStart, derby, skipFormatPick, formatOverride)',
            'race_format = configuredFormat,',
            'MP.TriggerClientEvent(-1, "ke_race_format", configuredFormat)',
            'pr.race_format and { raceFormat = pr.race_format } or nil',
        ):
            self.assertIn(marker, self.server)

    def test_server_rejects_unknown_before_rate_limit(self):
        start = self.server.index('function ke_propose_race(playerID, data)')
        end = self.server.index('function ke_vote_race(', start)
        block = self.server[start:end]
        format_check = block.index('if not format then')
        rate_limit = block.index('PROPOSE_RATE_LIMIT')
        self.assertLess(format_check, rate_limit)
        self.assertIn('Неизвестный формат заезда', block)
        self.assertNotIn('guardAdminCommand', block)

    def test_client_parses_and_sends_format(self):
        for marker in (
            'M._PROPOSAL_FORMATS = {',
            'heat_final = true,',
            'M._normalizeProposalFormat = function(raw)',
            'if key == "heat" or key == "heatfinal" then key = "heat_final" end',
            'M._emitRaceProposal = function(show, proposer, seconds, yes, no, format)',
            'format = M._normalizeProposalFormat(format) or "random",',
            'if (parts[1] or "") == "show" and #parts >= 6 then',
            'local parsedFormat = M._normalizeProposalFormat(parts[6])',
            'function M.proposeRace(format)',
            'key = "random"',
            'if not key then return false end',
            'TriggerServerEvent("ke_propose_race", key)',
            'function ke_propose_race(format)',
            'return M.proposeRace(format)',
        ):
            self.assertIn(marker, self.client)

    def test_hud_picker_and_vote_label(self):
        for marker in (
            'PROPOSAL_FORMAT_OPTIONS',
            "{ key: 'random', name: ['Случайный заезд', 'Random race']",
            "{ key: 'sprint', name: ['Спринт', 'Sprint']",
            "{ key: 'derby', name: ['Дерби', 'Derby']",
            "{ key: 'rally', name: ['Ралли', 'Rally']",
            "{ key: 'ring', name: ['Кольцо', 'Ring']",
            "{ key: 'heat_final', name: ['Хит + финал', 'Heat + final']",
            "{ key: 'drag', name: ['Драг', 'Drag']",
            'const proposalPickerOpen = ref(false)',
            'const proposalFormat = ref(\'random\')',
            'const proposalFormatLabel = computed',
            '@click="openProposalPicker"',
            'v-if="proposalPickerOpen"',
            'class="krp-overlay krmf-overlay"',
            'class="krp-panel krmf-panel"',
            'ТИП ЗАЕЗДА',
            'RACE TYPE',
            'class="krmf-list"',
            'class="krmf-option"',
            'krmf-option-active',
            '@click="selectProposalFormat(item.key)"',
            '@click="closeProposalPicker"',
            '@click="proposeRace(proposalPickerSelection)"',
            'class="krp-format"',
            '{{ proposalFormatLabel }}',
            'function openProposalPicker()',
            'function closeProposalPicker()',
            'function selectProposalFormat(key)',
            'proposalPickerOpen.value = false',
            "engineLua(`ke_propose_race('${key}')`)",
            'proposalFormat.value = normalizeProposalFormat(payload.format)',
            'else if (proposalPickerOpen.value) closeProposalPicker()',
            '.krp-format {',
            '.krmf-panel {',
            '.krmf-list {',
            '.krmf-option {',
            '.krmf-option-active {',
            '.krmf-option:focus-visible',
        ):
            self.assertIn(marker, self.vue)
        # Opening either picker closes the other one.
        self.assertIn('mapPickerOpen.value = false\n  proposalPickerSelection.value = \'random\'', self.vue)
        self.assertIn('proposalPickerOpen.value = false\n  mapPickerOpen.value = true', self.vue)

    def test_no_new_top_level_locals(self):
        import re
        count = sum(1 for line in self.client.splitlines() if re.match(r'^local\s', line))
        self.assertLessEqual(count, 200)
        count = sum(1 for line in self.server.splitlines() if re.match(r'^local\s', line))
        self.assertLessEqual(count, 200)


class ProposalClientHarnessTests(unittest.TestCase):
    def test_client_protocol_harness(self):
        runtime = _runtime()
        if runtime is None:
            self.skipTest('lupa with Lua 5.3 or 5.4 is required')
        previous = Path.cwd()
        try:
            os.chdir(ROOT)
            runtime.execute(CLIENT_HARNESS.read_text(encoding='utf-8'))
            text = str(runtime.globals().results_text)
            failures = int(runtime.globals().results_fail)
        finally:
            os.chdir(previous)
        for name in (
            'race_proposal_format_ring',
            'race_proposal_legacy_without_format_rejected',
            'race_proposal_format_alias_and_invalid_rejected',
            'propose_sends_format',
            'propose_empty_random_and_reject_unknown',
            'propose_global_bridge_passes_format',
        ):
            self.assertIn('PASS ' + name, text)
        self.assertEqual(0, failures, text)
        self.assertNotIn('FAIL', text)


class ProposalServerHarnessTests(unittest.TestCase):
    def test_server_proposal_formats(self):
        runtime = _runtime()
        if runtime is None:
            self.skipTest('lupa with Lua 5.3 or 5.4 is required')
        temp = tempfile.mkdtemp(prefix='ke-proposal-formats-')
        plugin = Path(temp) / 'Resources' / 'Server' / 'KunetskaEvents'
        (plugin / 'runtime').mkdir(parents=True)
        shutil.copy(PLUGIN / 'main.lua', plugin / 'main.lua')
        # Admin id belongs to nobody online: the proposer is an ordinary player.
        (plugin / 'admins.txt').write_text('999999\n', encoding='utf-8')
        (plugin / 'finish_point.txt').write_text('0.00|0.00|0.00|15.0|Test Finish\n', encoding='utf-8')
        (plugin / 'active_pool.txt').write_text('covet|Ibishu Covet|base_a\n', encoding='utf-8')
        # The panel format is rally on purpose: explicit proposals must override it.
        (plugin / 'settings.txt').write_text(
            'language=ru\n'
            'allow_repair=0\n'
            'repair_mode=disq\n'
            'race_format=rally\n'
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
            'reset_limit=2\n'
            'finish_radius=15\n',
            encoding='utf-8',
        )
        previous = os.getcwd()
        try:
            os.chdir(temp)
            runtime.execute(SERVER_HARNESS.read_text(encoding='utf-8'))
            text = str(runtime.globals().results_text)
            failures = int(runtime.globals().results_fail)
        finally:
            os.chdir(previous)
            shutil.rmtree(temp, ignore_errors=True)
        for name in (
            'invalid_formats_rejected',
            'empty_payload_is_random_format',
            'random_proposal_timeout_hides',
            'sprint_requests_finish_pick',
            'sprint_starts_with_chosen_format',
            'ring_requests_finish_only',
            'ring_starts_with_chosen_format',
            'derby_starts_with_chosen_format',
            'heat_final_starts_with_chosen_format',
            'drag_uses_straight_picker',
            'drag_starts_with_chosen_format',
            'rally_picks_surface_before_finish',
            'rally_starts_with_chosen_format',
        ):
            self.assertIn('PASS ' + name, text)
        self.assertEqual(0, failures, text)
        self.assertNotIn('FAIL', text)


if __name__ == '__main__':
    unittest.main()
