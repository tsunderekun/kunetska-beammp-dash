"""Sphere / powerup sound volume: Lua harness, HUD wiring and budgets."""

import importlib
import os
import subprocess
import sys
import unittest
from pathlib import Path

from scripts.hud_assets import (
    HUD_BUDGETS, HUD_DIR, check_node_syntax, hud_assets, read,
)

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'sphere_sound_volume_harness.lua'
CLIENT_LUA = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'lua' / 'ge' /
              'extensions' / 'kunetskaEvents.lua')
MODSCRIPT = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'scripts' /
             'KunetskaEvents' / 'modScript.lua')

HARNESS_PASSES = (
    'sphere_default_volume',
    'sphere_set_get_clamp',
    'sphere_bridge_fraction_and_percent',
    'sphere_persists_json',
    'sphere_load_persisted_and_clamps',
    'powerup_raw_uses_sphere_volume',
    'powerup_fallback_uses_sphere_volume',
    'other_sounds_ignore_sphere_volume',
    'other_fallback_volume_one',
    'powerup_zero_skips_playback',
    'go_still_plays_at_sphere_zero',
    'play_raw_sound_volume_argument',
    'modscript_sphere_stubs_safe',
)


def _runtime():
    for name in ('lua54', 'lua53'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class SphereSoundHarnessTests(unittest.TestCase):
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
            cls.prints = str(runtime.globals().prints_text)
        finally:
            os.chdir(previous)

    def test_required_harness_passes(self):
        for name in HARNESS_PASSES:
            with self.subTest(name=name):
                self.assertIn('PASS ' + name, self.text)

    def test_harness_has_no_failures(self):
        self.assertEqual(0, self.failures,
                         self.text + '\n--- prints ---\n' + self.prints)
        self.assertNotIn('FAIL', self.text)


class SphereSoundStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = CLIENT_LUA.read_text(encoding='utf-8')
        cls.modscript = MODSCRIPT.read_text(encoding='utf-8')
        cls.assets = hud_assets()
        cls.vue = cls.assets.vue
        cls.template = cls.assets.template
        cls.script = cls.assets.script
        cls.style = cls.assets.style
        cls.sounds_js = read(HUD_DIR / 'hud' / 'sounds.js')

    def test_client_lua_sphere_volume_api(self):
        for marker in (
            'M._audio.sphereVolume = 1.0',
            'M._audio.soundsSettingsPath = "/settings/kunetskaEvents_sounds.json"',
            'sphereVolume = M._audio.sphereVolume',
            'M._audio.loadSphereVolume()',
            'M._audio.saveSphereVolume()',
            'function M.setSphereVolume(value)',
            'function M.getSphereVolume()',
            'function ke_uiGetSphereVolume()',
            'function ke_uiSetSphereVolume(value)',
            'M._audio.soundVolumeFor = function(kind)',
            'if kind == "powerup" then',
            'local vol = M._audio.soundVolumeFor(kind)',
            'if vol <= 0 then return end',
            'M._audio.playRawSound(M._const.SOUND_FILES[kind], vol)',
            '{ volume = vol }',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.client)
        on_loaded = self.client[self.client.index('function M.onExtensionLoaded()'):]
        on_loaded = on_loaded[:on_loaded.index('addSafeHandler("ke_modules"')]
        self.assertIn('M._audio.loadSphereVolume()', on_loaded)

    def test_mod_script_has_early_sphere_stubs(self):
        self.assertIn(
            'if not ke_uiGetSphereVolume then function ke_uiGetSphereVolume() return 1.0 end end',
            self.modscript)
        self.assertIn(
            'if not ke_uiSetSphereVolume then function ke_uiSetSphereVolume(value) end end',
            self.modscript)

    def test_hud_settings_markup(self):
        for marker in (
            'class="kst-panel"',
            "t('Громкость звуков сфер', 'Sphere sounds volume')",
            'class="kst-slider"',
            'class="kst-range" type="range" min="0" max="100" step="5"',
            ':value="sphereVolume"',
            ":aria-label=\"t('Звуки сфер', 'Sphere sounds')\"",
            ':aria-valuetext="`${sphereVolume}%`"',
            '@input="onSphereVolumeInput"',
            '<span class="kst-slider-val">{{ sphereVolume }}%</span>',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.template)

    def test_hud_module_wiring(self):
        for marker in (
            "import { createSounds } from './hud/sounds.js'",
            'const sounds = createSounds(core)',
            'sphereVolume, loadSphereVolume, reloadSphereVolume, onSphereVolumeInput,',
            'loadSphereVolume()',
            'reloadSphereVolume()',
            'clearSphereRetry()',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.script)
        unmount = self.script[self.script.index('onUnmounted(('):]
        self.assertIn('clearSphereRetry()', unmount)
        for marker in (
            'export function createSounds(core) {',
            "engineLua('ke_uiGetSphereVolume()'",
            'const sphereVolume = ref(100)',
            'function loadSphereVolume()',
            'function reloadSphereVolume()',
            'function onSphereVolumeInput(event)',
            'function clearSphereRetry()',
            'clearTimeout(sphereRetryTimer)',
            'engineLua(`ke_uiSetSphereVolume(${value / 100})`)',
            'sphereRetryTimer = setTimeout(',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.sounds_js)
        self.assertNotIn('ke_uiSetMusicVolume', self.sounds_js)
        self.assertLessEqual(len(self.sounds_js.splitlines()), 200)

    def test_hud_budgets_and_styles(self):
        self.assertLessEqual(len(self.assets.app_vue.splitlines()), HUD_BUDGETS['app_vue'])
        self.assertLessEqual(len(self.assets.template.splitlines()), HUD_BUDGETS['template'])
        self.assertLessEqual(len(self.style.splitlines()), HUD_BUDGETS['style'])
        self.assertNotIn('linear-gradient', self.style)
        self.assertNotIn('box-shadow', self.style)
        self.assertNotIn('filter:', self.style)

    def test_hud_scripts_pass_node_check(self):
        check_node_syntax(self, [('hud/sounds.js', self.sounds_js)])

    def test_lua_limits_check_passes(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / 'scripts' / 'check_lua_limits.py')],
            cwd=str(ROOT), capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
