"""Ring HUD: client Lua KunetskaRing contract plus the KunetskaLeaderboard panel.

The Lua harness runs the real client extension with a mock BeamNG environment
and a deterministic clock, checking prepare/GO/lap/final/stop/DQ/endMission
packets. The Vue checks are static over the HUD SFC and its modules plus
`node --check` on each JS module.
"""

import importlib
import os
import unittest
from pathlib import Path

from scripts.hud_assets import check_node_syntax, hud_assets

ROOT = Path(__file__).resolve().parents[2]
LUA = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'lua' / 'ge'
       / 'extensions' / 'kunetskaEvents.lua')
VUE = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'ui' / 'modules'
       / 'apps' / 'KunetskaLeaderboard' / 'app.vue')
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'ring_hud_harness.lua'


def _runtime():
    for name in ('lua54', 'lua53'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class RingHudLuaHarnessTests(unittest.TestCase):
    def test_ring_hud_event_contract(self):
        runtime = _runtime()
        if runtime is None:
            self.skipTest('lupa with Lua 5.3 or 5.4 is required')
        previous = Path.cwd()
        try:
            os.chdir(ROOT)
            runtime.execute(HARNESS.read_text(encoding='utf-8'))
            text = str(runtime.globals().results_text)
            failures = int(runtime.globals().results_fail)
            prints = str(runtime.globals().prints_text)
        finally:
            os.chdir(previous)
        for name in (
            'ring_hud_prepare_event',
            'ring_hud_go_event',
            'ring_hud_lap_one_event',
            'ring_hud_lap_two_best',
            'ring_hud_final_lap_event',
            'ring_hud_stop_hides',
            'ring_hud_midrace_stop_hides',
            'ring_hud_disq_hides',
            'ring_hud_end_mission_hides',
            'ring_hud_nonring_prepare_hides',
            'ring_hud_server_lap_untouched',
        ):
            self.assertIn('PASS ' + name, text)
        self.assertEqual(0, failures, text + '\n--- prints ---\n' + prints)
        self.assertNotIn('FAIL', text)


class RingHudLuaStaticTests(unittest.TestCase):
    def setUp(self):
        self.lua = LUA.read_text(encoding='utf-8')

    def test_lua_emits_ring_events_and_hides_on_clear(self):
        for marker in (
            'guihooks.trigger("KunetskaRing", data)',
            'M._ringHudPayload = function(',
            'M._emitRingHud({ show = false })',
            'M._emitRingHud(M._ringHudPayload(1, ringLaps, 0, nil, nil, false, false))',
            'M._ringLapStart = os.clock()',
            'M._ringBestLap = bestLap',
            'M._emitRingHud(M._ringHudPayload(lapsTotal, lapsTotal, lapTime, lapTime, bestLap, true, false))',
        ):
            self.assertIn(marker, self.lua)
        # clearMarkers hides the ring panel and drops the lap clock.
        start = self.lua.index('clearMarkers = function()')
        block = self.lua[start:self.lua.index('M._configDisplayName', start)]
        for marker in (
            'M._ringLapStart = nil',
            'M._ringLastLap = nil',
            'M._ringBestLap = nil',
            'M._emitRingHud({ show = false })',
        ):
            self.assertIn(marker, block)


class RingHudVueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assets = hud_assets()
        cls.vue = assets.vue
        cls.script = assets.script
        cls.style = assets.style

    def test_format_label_knows_ring(self):
        self.assertIn("ring: ['КОЛЬЦО', 'RING'],", self.script)

    def test_event_subscription_and_timer_cleanup(self):
        for marker in (
            "events.on('KunetskaRing', applyRing)",
            "events.off('KunetskaRing', applyRing)",
            'function applyRing(payload)',
            'function hideRing()',
            'function clearRingTimer()',
            'function startRingTimer()',
            'ringTimer = setInterval(',
            'clearInterval(ringTimer)',
            'if (payload.show === false)',
            'hideRing()',
            'ringVisible.value = false',
            'payload.finished === true',
            'payload.running === true',
        ):
            self.assertIn(marker, self.script)
        # Unmount tears down the ring panel and interval.
        unmount = self.script[self.script.index('onUnmounted(('):]
        self.assertIn('hideRing()', unmount)
        # A fallback reset on idle phase.
        self.assertIn("if (ringVisible.value || ringTimer) hideRing()", self.script)

    def test_lap_clock_format_and_panel_markup(self):
        for marker in (
            'function fmtLapTime(sec)',
            'String(s).padStart(2, \'0\')',
            'const ringPanelVisible = computed(',
            'const ringAriaLabel = computed(',
            'class="kl-ring"',
            'v-if="ringPanelVisible"',
            ':class="{ \'kl-ring-done\': ringFinished }"',
            'role="group"',
            ':aria-label="ringAriaLabel"',
            'class="kl-ring-lap"',
            "t(`КРУГ ${ringLap}/${ringTotal}`, `LAP ${ringLap}/${ringTotal}`)",
            'class="kl-ring-best"',
            "t('ЛУЧШИЙ КРУГ', 'BEST LAP')",
            "ringBestLap !== null ? fmtLapTime(ringBestLap) : '—'",
            "t('ФИНИШ', 'FINISH')",
            'v-if="ringLastLap !== null" class="kl-ring-best kl-ring-last"',
            "t('ПОСЛЕДНИЙ КРУГ', 'LAST LAP')",
            'fmtLapTime(ringLastLap)',
        ):
            self.assertIn(marker, self.vue)

    def test_lap_clock_is_isolated_from_root_rerender(self):
        # The 10 Hz clock lives in a tiny child render function; the root
        # template/script never reads the ticking value directly.
        self.assertIn("class: 'kl-ring-time'", self.script)
        self.assertIn('RingClock', self.vue)
        self.assertIn('<RingClock :source="ringClockSource" />', self.vue)
        self.assertIn('const ringClockSource = { time: ringTimeValue, fmt: fmtLapTime }',
                      self.script)
        self.assertNotIn('fmtLapTime(ringTimeValue)', self.vue)
        # The aria-label is static: no running time, so it does not re-render
        # the root HUD ten times a second.
        start = self.script.index('const ringAriaLabel = computed(')
        block = self.script[start:self.script.index('let ringTimer', start)]
        self.assertNotIn('ringTimeValue', block)
        self.assertIn('ringBestLap', block)
        self.assertIn('ringLastLap', block)

    def test_panel_uses_hud_zoom_opacity_and_compact_styles(self):
        for marker in (
            '.kl-ring {',
            '.kl-ring-done',
            '.kl-ring-main',
            '.kl-ring-lap',
            '.kl-ring-time',
            '.kl-ring-best',
            '.kl-ring-last',
            '.kl-ring-last-val',
            'var(--kl-hud-opacity, 1)',
            '.kl-compact .kl-ring {',
            '.kl-compact .kl-ring-last',
            'tabular-nums',
        ):
            self.assertIn(marker, self.style)
        # The panel lives inside .kl-root, so the root zoom applies.
        self.assertIn('`kl-zoom-${hudPrefs.scale}`', self.vue)

    def test_script_setup_passes_node_check(self):
        check_node_syntax(self)


if __name__ == '__main__':
    unittest.main()
