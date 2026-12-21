"""Ring HUD: client Lua KunetskaRing contract plus the KunetskaLeaderboard panel.

The Lua harness runs the real client extension with a mock BeamNG environment
and a deterministic clock, checking prepare/GO/lap/final/stop/DQ/endMission
packets. The Vue checks are static over the SFC plus `node --check` on the
extracted `<script setup>` block.
"""

import importlib
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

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
        cls.vue = VUE.read_text(encoding='utf-8')
        cls.script = cls.vue.split('<script setup>', 1)[1].split('</script>', 1)[0]
        cls.style = cls.vue.split('<style scoped lang="scss">', 1)[1]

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
            'class="kl-ring-time"',
            'fmtLapTime(ringTimeValue)',
            'class="kl-ring-best"',
            "t('ЛУЧШИЙ КРУГ', 'BEST LAP')",
            "ringBestLap !== null ? fmtLapTime(ringBestLap) : '—'",
            "t('ФИНИШ', 'FINISH')",
        ):
            self.assertIn(marker, self.vue)

    def test_panel_uses_hud_zoom_opacity_and_compact_styles(self):
        for marker in (
            '.kl-ring {',
            '.kl-ring-done',
            '.kl-ring-main',
            '.kl-ring-lap',
            '.kl-ring-time',
            '.kl-ring-best',
            'var(--kl-hud-opacity, 1)',
            '.kl-compact .kl-ring {',
            'tabular-nums',
        ):
            self.assertIn(marker, self.style)
        # The panel lives inside .kl-root, so the root zoom applies.
        self.assertIn('`kl-zoom-${hudPrefs.scale}`', self.vue)

    def test_script_setup_passes_node_check(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node is required')
        with tempfile.TemporaryDirectory(prefix='ke-ring-hud-') as tmp:
            path = Path(tmp) / 'app-script.mjs'
            path.write_text(self.script, encoding='utf-8')
            result = subprocess.run([node, '--check', str(path)],
                                    capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr + result.stdout)


if __name__ == '__main__':
    unittest.main()
