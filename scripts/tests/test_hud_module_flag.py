"""Exercise the actual HUD setup script and modules with a minimal Vue bridge."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.hud_assets import hud_assets


class HudModuleFlagTests(unittest.TestCase):
    def test_only_required_prompts_are_outside_the_hud_gate(self):
        template = hud_assets().template
        self.assertIn('<div v-if="modulesHud" class="kl-root"', template)
        _, panels, settings = template.split('<template v-if="modulesHud">')
        panels, prompts = panels.split('\n  </template>', 1)
        self.assertIn('class="ki-overlay"', panels)
        self.assertIn('v-if="settingsOpen"', settings)
        self.assertIn('v-if="readyOpen"', prompts)
        self.assertIn('v-if="(carPickOpen || carVoteOpen) && !rouletteVisible"', prompts)
        self.assertIn('v-show="modulesMissions && profileOpen"', template)

    def test_disable_clears_work_and_profile_surfaces(self):
        (_, setup), *_ = hud_assets().script_sources
        start = setup.index('function applyModules(payload)')
        end = setup.index('const toggleGroups', start)
        self.assertIn('clearMissionUi()', setup[start:end])
        self.assertIn('clearBusUi()', setup[start:end])
        self.assertIn('modulesMissions', setup[start:end])

    def test_missions_flag_hides_work_actions_and_explains(self):
        assets = hud_assets()
        template, script = assets.template, assets.script
        self.assertIn("t('Соло-миссии отключены', 'Solo missions are disabled')", template)
        self.assertIn('<template v-if="modulesMissions && offersOpen && offersList.length > 0">', template)
        self.assertIn('<template v-else-if="modulesMissions && missionActive">', template)
        self.assertIn('<div v-if="modulesMissions && workActionsVisible" class="kl-work-actions">', template)
        self.assertNotIn('modulesMissions && !missionBrowsing', template)
        start = script.index('const workActionsVisible = computed(() => {')
        block = script[start:script.index('})', start)]
        self.assertIn('if (!modulesMissions.value || profileOpen.value) return false', block)

    @unittest.skipUnless(shutil.which('node'), 'node is required')
    def test_disable_keeps_active_prompts_and_drops_stale_overlays(self):
        (_, setup), *modules = hud_assets().script_sources
        self.assertIn("events.on('KunetskaModules', applyModules)", setup)
        self.assertIn("events.off('KunetskaModules', applyModules)", setup)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'package.json').write_text('{"type":"module"}', encoding='utf-8')
            (root / 'bridge.js').write_text("""
                export const ref = value => ({ value }), reactive = value => value
                export const computed = fn => ({ get value() { return fn() } })
                const noop = () => {}
                export const h = noop, watch = noop, nextTick = noop, onMounted = noop, onUnmounted = noop
                export const useEvents = () => ({}), useBridge = () => ({ api: { engineLua: noop } })
            """, encoding='utf-8')
            for name, source in modules:
                target = root / name
                target.parent.mkdir(exist_ok=True)
                target.write_text(source.replace("from 'vue'", "from '../bridge.js'"), encoding='utf-8')
            for dep in ('vue', '@/services/events', '@/bridge'):
                setup = setup.replace(f"from '{dep}'", "from './bridge.js'")
            (root / 'run.js').write_text(setup + """
                import assert from 'node:assert/strict'
                assert.equal(modulesHud.value, true)
                assert.equal(modulesMissions.value, true)
                applyModuleState({ missions: false })
                assert.equal(modulesMissions.value, false)
                assert.equal(modulesHud.value, true)
                applyModuleState({})
                assert.equal(modulesMissions.value, false)
                applyModuleState({ missions: '0' })
                assert.equal(modulesMissions.value, false)
                applyModuleState({ missions: '1' })
                assert.equal(modulesMissions.value, true)
                applyModuleState({ missions: 0 })
                assert.equal(modulesMissions.value, false)
                applyModuleState({ missions: true })
                assert.equal(modulesMissions.value, true)
                applyModules({ hud: true, missions: false })
                assert.equal(modulesHud.value, true)
                assert.equal(modulesMissions.value, false)
                assert.equal(missionActive.value, false)
                assert.equal(workActionsVisible.value, false)
                applyModules({ hud: true, missions: true })
                assert.equal(modulesMissions.value, true)
                assert.equal(workActionsVisible.value, true)
                applyMission({ active: false, browsing: true, format: 'taxi' })
                assert.equal(missionBrowsing.value, true)
                assert.equal(workActionsVisible.value, true)
                applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup' })
                assert.equal(workActionsVisible.value, false)
                applyMission({ active: false, ended: true, reason: 'completed', score: 10, stars: 5 })
                assert.equal(workActionsVisible.value, true)
                applyRaceFormat({ format: 'heat_final' })
                assert.equal(raceFormat.value, 'heatfinal')
                const prompts = [readyOpen, carPickOpen, carVoteOpen]
                const panels = [settingsOpen, rouletteVisible, introVisible, countdownVisible,
                                resultVisible, proposalOpen, mapVoteOpen, duelInviteOpen, trackVoteActive]
                for (const flag of [...panels, ...prompts]) flag.value = true
                players.value = [{ name: 'driver' }]
                applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_dropoff', distance_to_target: 100 })
                offersOpen.value = true
                offersList.value = [{ index: 1, passenger: 'A', distance: 10 }]
                missionPrompt.value = 'wait_loading'
                profileOpen.value = true
                applyModules({ hud: false })
                assert.equal(modulesHud.value, false)
                assert.deepEqual(players.value, [])
                assert.equal(raceFormat.value, '')
                assert.equal(profileOpen.value, false)
                assert.equal(missionActive.value, false)
                assert.equal(offersOpen.value, false)
                assert.deepEqual(offersList.value, [])
                assert.equal(missionPrompt.value, '')
                assert.ok(prompts.every(flag => flag.value))
                assert.ok(panels.every(flag => !flag.value))
                const check = { race_id: '123-4', total: 2, required: 2, seconds: 15 }
                applyReadyCheck({ ...check, ready: 1 })
                assert.equal(readyReached.value, false)
                voteReady(1)
                applyReadyCheck({ ...check, ready: 2 })
                assert.equal(readyReached.value, true)
                assert.equal(readyVote.value, 1)
                hideReadyCheck()
                applyUiCommand({ action: 'open' })
                assert.equal(settingsOpen.value, false)
                applyUiCommand({ action: 'lang', lang: 'ru' })
                assert.equal(hudPrefs.lang, 'ru')
                applyModules({ hud: true })
                assert.equal(modulesHud.value, true)
                assert.ok(panels.every(flag => !flag.value))
                applyUiCommand({ action: 'open' })
                assert.equal(settingsOpen.value, true)
            """, encoding='utf-8')
            result = subprocess.run(['node', str(root / 'run.js')], capture_output=True,
                                    encoding='utf-8', timeout=15)
            self.assertEqual(0, result.returncode, result.stderr)
