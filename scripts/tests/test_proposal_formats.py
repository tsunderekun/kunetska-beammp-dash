"""Player race proposals based on race configs: server config list/handoff,
client Lua protocol and the HUD config picker + vote summary."""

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
MOD_SCRIPT = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'scripts'
              / 'KunetskaEvents' / 'modScript.lua')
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
        self.mod_script = MOD_SCRIPT.read_text(encoding='utf-8')
        self.vue = hud_assets().vue

    def test_server_config_protocol_and_handoff(self):
        for marker in (
            'KE.proposal.keProposalReadConfigs = function()',
            'runtimePath("race_configs.json", "race_configs.json")',
            'KE.proposal.keProposalConfigsPayload = function()',
            'function ke_onProposalConfigsReq(playerID, data)',
            'MP.TriggerClientEvent(playerID, "ke_proposal_configs", KE.proposal.keProposalConfigsPayload())',
            'MP.RegisterEvent("ke_proposal_configs_req", "ke_onProposalConfigsReq")',
            'KE.proposal.keProposalPickConfig = function(rawId)',
            'if id == "" or low == "auto" or low == "random" then',
            'local pool = #builtins > 0 and builtins or configs',
            'KE.proposal.proposalSanitizeText = function(value, maxLen)',
            'KE.proposal.proposalSanitizeText(pr.config_id, 80),',
            'KE.proposal.proposalSanitizeText(pr.summary, 240),',
            'KE.proposal.proposalWriteRequest = function(pr, total, now)',
            'runtimePath("race_request.json", "race_request.json")',
            'runtimePath("race_request_result.json", "race_request_result.json")',
            'state.race_proposal_pending = {',
            'expires_at = now + 15,',
            'KE.proposal.proposalPendingResolve = function()',
            'KE.proposal.proposalPendingTick = function()',
            'proposalPendingTick()',
            'T("случайный заезд: ", "random race: ")',
            'T("Заезд не запущен: дашборд не ответил.", "Race was not started: the dashboard did not respond.")',
            'and not state.race_proposal_pending',
        ):
            self.assertIn(marker, self.server)
        for gone in (
            'KE_PROPOSAL_FORMATS',
            'KE_PROPOSAL_FORMAT_LABELS',
            'function keProposalFormatKey',
            'function keProposalFormatLabel',
        ):
            self.assertNotIn(gone, self.server)
        # startProposalRace must only write the request and wait for the
        # dashboard, never launch a race or ask for a finish picker itself.
        start = self.server.index('KE.proposal.startProposalRace = function()')
        end = self.server.index('function ke_propose_race(playerID, data)', start)
        block = self.server[start:end]
        self.assertIn('proposalWriteRequest(', block)
        self.assertNotIn('requestRandomFinish', block)
        self.assertNotIn('startRace(', block)
        self.assertNotIn('ke_pick_random_finish', block)

    def test_server_rejects_unknown_before_rate_limit(self):
        start = self.server.index('function ke_propose_race(playerID, data)')
        end = self.server.index('function ke_vote_race(', start)
        block = self.server[start:end]
        config_check = block.index('keProposalPickConfig(data)')
        rate_limit = block.index('PROPOSE_RATE_LIMIT')
        self.assertLess(config_check, rate_limit)
        self.assertIn('Неизвестный конфиг заезда', block)
        self.assertIn('Список конфигов заезда пуст', block)
        self.assertNotIn('guardAdminCommand', block)

    def test_client_parses_configs_and_sends_ids(self):
        for marker in (
            'M._PROPOSAL_MAX_CONFIGS = 100',
            'M._PROPOSAL_FORMATS = {',
            'heat_final = true,',
            'function M.onProposalConfigs(raw)',
            'guihooks.trigger("KunetskaProposalConfigs", { configs = configs or {} })',
            'function M.requestProposalConfigs()',
            'TriggerServerEvent("ke_proposal_configs_req", "")',
            'function ke_proposal_configs_request()',
            'M.ke_proposal_configs_request = ke_proposal_configs_request',
            'function M._emitRaceProposal(show, proposer, seconds, yes, no, format,',
            'configId = tostring(configId or ""),',
            'summaryEn = tostring(summaryEn or ""),',
            'if (parts[1] or "") == "show" and #parts >= 11 then',
            'configId = tostring(parts[7] or "")',
            'configName = tostring(parts[8] or "")',
            'configNameEn = tostring(parts[9] or "")',
            'summary = tostring(parts[10] or "")',
            'summaryEn = tostring(parts[11] or "")',
            'function M.proposeRace(configId)',
            'if #id > 80 then return false end',
            'if not id:match("^[%w_:%.%-]+$") then return false end',
            'TriggerServerEvent("ke_propose_race", id)',
            'function ke_propose_race(configId)',
            'addSafeHandler("ke_proposal_configs", M.onProposalConfigs)',
            'M.ke_proposal_configs = M.onProposalConfigs',
        ):
            self.assertIn(marker, self.client)
        for gone in (
            'M._normalizeProposalFormat',
            'if key == "heat" or key == "heatfinal" then key = "heat_final" end',
        ):
            self.assertNotIn(gone, self.client)

    def test_mod_script_has_early_config_stub(self):
        self.assertIn(
            'if not ke_proposal_configs_request then function ke_proposal_configs_request(',
            self.mod_script)

    def test_hud_config_picker_and_vote_summary(self):
        for marker in (
            'const proposalConfigs = ref([])',
            'function applyProposalConfigs(payload)',
            'proposalConfigs.value = cleaned',
            'item.id === proposalPickerSelection.value',
            'Случайный заезд',
            'Случайный встроенный конфиг',
            'Random built-in preset',
            'const proposalFormatOptions = computed',
            'const proposalFormatLabel = computed',
            'const proposalSummaryLabel = computed',
            'const proposalConfigId = ref(\'\')',
            'const proposalConfigName = ref(\'\')',
            'const proposalConfigNameEn = ref(\'\')',
            'const proposalSummary = ref(\'\')',
            'const proposalSummaryEn = ref(\'\')',
            'proposalConfigId.value = String(payload.configId || \'\')',
            'proposalSummary.value = String(payload.summary || \'\')',
            'proposalSummaryEn.value = String(payload.summaryEn || \'\')',
            'const proposalPickerOpen = ref(false)',
            'const proposalFormat = ref(\'random\')',
            '@click="openProposalPicker"',
            'v-if="proposalPickerOpen"',
            'class="krp-overlay krmf-overlay"',
            'class="krp-panel krmf-panel"',
            'КОНФИГ ЗАЕЗДА',
            'RACE CONFIG',
            'class="krmf-list"',
            'class="krmf-option"',
            'krmf-option-active',
            '@click="selectProposalConfig(item.key)"',
            '@click="closeProposalPicker"',
            '@click="proposeRace(proposalPickerSelection)"',
            'class="krp-format"',
            'class="krp-summary"',
            '{{ proposalFormatLabel }}',
            '{{ proposalSummaryLabel }}',
            'function openProposalPicker()',
            'function closeProposalPicker()',
            'function selectProposalConfig(key)',
            'proposalPickerOpen.value = false',
            "engineLua('ke_proposal_configs_request()')",
            "engineLua(`ke_propose_race('${safe}')`)",
            "events.on('KunetskaProposalConfigs', applyProposalConfigs)",
            "events.off('KunetskaProposalConfigs', applyProposalConfigs)",
            'else if (proposalPickerOpen.value) closeProposalPicker()',
            '.krp-format {',
            '.krp-summary {',
            '.krmf-panel {',
            '.krmf-list {',
            '.krmf-option {',
            '.krmf-option-active {',
            '.krmf-option:focus-visible',
        ):
            self.assertIn(marker, self.vue)
        self.assertNotIn('PROPOSAL_FORMAT_OPTIONS', self.vue)
        self.assertNotIn('PROPOSAL_FORMAT_MAP', self.vue)
        self.assertNotIn('ТИП ЗАЕЗДА', self.vue)
        # Opening either picker closes the other one.
        self.assertIn('mapPickerOpen.value = false\n  proposalPickerSelection.value = \'random\'', self.vue)
        self.assertIn('proposalPickerOpen.value = false\n  mapPickerOpen.value = true', self.vue)

    def test_hud_proposal_vote_can_be_changed(self):
        for marker in (
            'const proposalChoice = ref(null)',
            'function voteRace(vote) {',
            "proposalChoice.value = value",
            "engineLua(value === 1 ? 'ke_vote_race(1)' : 'ke_vote_race(0)')",
            "const key = `${proposer}|${String(payload.configId || '')}|${format}`",
            'if (key !== proposalKey) {',
            "proposalChoice.value = null",
            ':class="{ \'krp-btn-on\': proposalChoice === 1 }"',
            ':class="{ \'krp-btn-on\': proposalChoice === 0 }"',
            ':aria-pressed="proposalChoice === 1"',
            ':aria-pressed="proposalChoice === 0"',
            "Можно передумать до конца голосования",
            "You can change your vote until it closes",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.vue)
        # The Yes/No buttons are never disabled by a previous vote.
        self.assertNotIn(':disabled="proposalVoted"', self.vue)
        self.assertIn('.krp-btn-yes.krp-btn-on {', self.vue)
        self.assertIn('.krp-btn-no.krp-btn-on {', self.vue)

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
            'proposal_configs_parse',
            'proposal_configs_capped_and_invalid_skipped',
            'configs_request_sends_event',
            'configs_request_global_bridge',
            'race_proposal_show_11_fields',
            'race_proposal_empty_summary_still_show',
            'race_proposal_short_legacy_rejected',
            'race_proposal_invalid_or_alias_format_rejected',
            'propose_sends_config_id',
            'propose_empty_is_random_and_auto_kept',
            'propose_rejects_invalid_config_id',
            'propose_global_bridge_passes_config_id',
            'proposal_configs_handler_registered',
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
            'missing_configs_no_crash',
            'empty_configs_rejected',
            'configs_payload_protocol',
            'configs_payload_sanitized',
            'unknown_id_rejected_before_rate_limit',
            'direct_config_show_11_fields',
            'rate_limit_after_valid_proposal',
            'random_selects_builtin_empty',
            'random_proposal_timeout_hides_empty',
            'random_selects_builtin_random',
            'random_proposal_timeout_hides_random',
            'random_selects_builtin_auto',
            'random_proposal_timeout_hides_auto',
            'custom_config_proposal_show',
            'vote_writes_race_request',
            'vote_does_not_launch_race_itself',
            'pending_blocks_proposal_and_map_vote',
            'pending_ignores_mismatched_id_and_created',
            'started_result_clears_pending_silently',
            'rejected_result_reports_reason',
            'rejected_reason_codes_localized',
            'pending_timeout_reports_dashboard_silent',
            'clear_finish_clears_pending_request',
            'rally_proposal_show',
            'proposal_timeout_fails_without_votes',
            'cooldown_blocks_after_vote_closed',
            'cooldown_expires',
        ):
            self.assertIn('PASS ' + name, text)
        self.assertEqual(0, failures, text)
        self.assertNotIn('FAIL', text)


if __name__ == '__main__':
    unittest.main()
