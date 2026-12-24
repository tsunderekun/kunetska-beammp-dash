"""Client-side track rating protocol: Lua harness plus HUD wiring checks."""

import importlib
import os
import unittest
from pathlib import Path

from scripts.hud_assets import hud_assets

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'track_ratings_client_harness.lua'
CLIENT_LUA = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'lua' / 'ge' /
              'extensions' / 'kunetskaEvents.lua')
MODSCRIPT = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'scripts' /
             'KunetskaEvents' / 'modScript.lua')

CLIENT_PASSES = (
    'track_vote_show_payload',
    'track_vote_clamps_and_invalid_hides',
    'track_vote_wire_payloads',
    'track_vote_state_and_hide',
    'track_vote_expiry',
    'track_vote_hud_ready_reemits_active',
    'track_vote_global_bridge',
    'track_vote_handler_present',
)


def _runtime():
    for name in ('lua54', 'lua53'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class TrackRatingsClientHarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')
        previous = Path.cwd()
        try:
            os.chdir(ROOT)
            runtime.execute(HARNESS.read_text(encoding='utf-8'))
            cls.text = str(runtime.globals().results_text)
            cls.failures = int(runtime.globals().results_fail)
        finally:
            os.chdir(previous)

    def test_required_client_passes(self):
        for name in CLIENT_PASSES:
            with self.subTest(name=name):
                self.assertIn('PASS ' + name, self.text)

    def test_client_harness_has_no_failures(self):
        self.assertEqual(0, self.failures, self.text)
        self.assertNotIn('FAIL', self.text)


class TrackRatingsClientStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = CLIENT_LUA.read_text(encoding='utf-8')
        cls.modscript = MODSCRIPT.read_text(encoding='utf-8')
        cls.assets = hud_assets()
        cls.vue = cls.assets.vue
        cls.template = cls.assets.template
        cls.script = cls.assets.script
        cls.style = cls.assets.style

    def test_client_registers_handler_and_bridges(self):
        for marker in (
            'addSafeHandler("ke_track_vote", M.ke_track_vote)',
            'guihooks.trigger("KunetskaTrackVote", payload)',
            'TriggerServerEvent("ke_vote_track"',
            'M.ke_vote_track = ke_vote_track',
            'M._trackVoteTick()',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.client)
        self.assertIn('M.ke_track_vote(raw)', self.client)

    def test_client_clears_vote_on_prepare_end_mission_and_hud_ready(self):
        prepare = self.client[self.client.index('local function onPrepare(rawData)'):]
        prepare = prepare[:prepare.index('\nlocal function onCountdown')]
        self.assertIn('M._hideTrackVote()', prepare)
        end_mission = self.client[self.client.index('function M.onClientEndMission()'):]
        end_mission = end_mission[:end_mission.index('-- ================= RACE FORMAT HUD')]
        self.assertIn('M._hideTrackVote()', end_mission)
        hud_ready = self.client[self.client.index('function ke_uiHudReady()'):]
        hud_ready = hud_ready[:hud_ready.index('M.ke_uiHudReady')]
        self.assertIn('M._emitTrackVote(M._trackVote)', hud_ready)
        # ke_stop must not drop an active/just-opened vote.
        on_stop = self.client[self.client.index('local function onStop(reason)'):]
        on_stop = on_stop[:on_stop.index('local function onDisq')]
        self.assertNotIn('_hideTrackVote', on_stop)
        self.assertNotIn('_emitTrackVote', on_stop)

    def test_client_has_no_new_top_level_locals_for_track_vote(self):
        block = self.client[self.client.index('-- ================= TRACK RATING VOTE'):]
        block = block[:block.index('function M.ke_modules(raw)')]
        for line in block.splitlines():
            self.assertFalse(line.startswith('local '), line)

    def test_hud_footer_has_compact_vote_row(self):
        for marker in (
            'v-if="trackVoteActive" class="kr-rate"',
            'role="group"',
            ':aria-label="t(\'Оценка трассы\', \'Track rating\')"',
            "t('Оцените трассу', 'Rate this track')",
            "t('Нравится', 'Like')",
            "t('Не нравится', 'Dislike')",
            "t('Пропустить', 'Skip')",
            '@click="voteTrack(1)"',
            '@click="voteTrack(-1)"',
            '@click="voteTrack(0)"',
            ':aria-pressed="trackVoteChoice === 1"',
            ':aria-pressed="trackVoteChoice === -1"',
            ':aria-pressed="trackVoteChoice === 0"',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.template)
        footer = self.template[self.template.index('class="kr-foot"'):]
        self.assertIn('class="kr-rate"', footer)

    def test_hud_subscription_and_reopen_for_dnf_dq(self):
        for marker in (
            "events.on('KunetskaTrackVote', applyTrackVote)",
            "events.off('KunetskaTrackVote', applyTrackVote)",
            'function applyTrackVote(payload)',
            'function voteTrack(vote)',
            'function hideTrackVote()',
            'ke_vote_track(${value})',
            '(resultActive.value || trackVoteActive.value)',
            'if (!resultActive.value && !trackVoteActive.value) return',
            'hideTrackVote()',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.script)

    def test_hud_vote_row_styles_and_palette(self):
        for marker in ('.kr-rate {', '.kr-rate-label {', '.krp-btn-skip {',
                       '.krp-btn-skip.krp-btn-on {'):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.style)
        self.assertNotIn('linear-gradient', self.style)
        self.assertNotIn('box-shadow', self.style)


if __name__ == '__main__':
    unittest.main()
