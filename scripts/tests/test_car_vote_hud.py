"""HUD car vote overlay: wiring, markup, live counters, budgets and JS syntax."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.hud_assets import (
    HUD_BUDGETS, HUD_DIR, check_node_syntax, hud_assets, read,
)


class CarVoteHudStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.assets = hud_assets()
        cls.vue = cls.assets.vue
        cls.template = cls.assets.template
        cls.script = cls.assets.script
        cls.style = cls.assets.style
        cls.car_vote_js = read(HUD_DIR / 'hud' / 'carVote.js')
        cls.car_pick_js = read(HUD_DIR / 'hud' / 'carPick.js')
        start = cls.template.index('v-if="(carPickOpen || carVoteOpen) && !rouletteVisible"')
        end = cls.template.index('<div v-else class="krp-panel kcp-panel"', start)
        cls.vote_block = cls.template[start:end]

    def test_hud_event_and_module_wiring(self):
        for marker in (
            "import { createCarVote } from './hud/carVote.js'",
            'const carVote = createCarVote(core)',
            "events.on('KunetskaCarVote', applyCarVote)",
            "events.off('KunetskaCarVote', applyCarVote)",
            'hideCarVote()',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.script)
        unmount = self.script[self.script.index('onUnmounted(('):]
        self.assertIn('hideCarVote()', unmount)
        # The server-owned vote dialog never steals focus.
        dialog_key = self.script[self.script.index('const localDialogKey'):self.script.index('let focusReturnEl')]
        self.assertNotIn('carVoteOpen', dialog_key)

    def test_car_vote_module_protocol_and_behaviour_markers(self):
        for marker in (
            'export function createCarVote(core) {',
            'function applyCarVote(payload)',
            'function voteCar(model)',
            'function hideCarVote()',
            'function clearCarVoteTimer()',
            "engineLua(`ke_vote_car('${escaped}')`, (ok) => {",
            "chosen.replace(/\\\\/g, '\\\\\\\\').replace(/'/g, \"\\\\'\")",
            'payload.show === false',
            'carVoteTimer = setInterval(',
            'if (!carVoteTimer) {',
            'clearInterval(carVoteTimer)',
            'function applyVoteAck(seq, chosen, ok)',
            'carPickModelsSignature(carVoteModels.value) === carPickModelsSignature(models)',
            'const carVoteBlind = ref(false)',
            'const carVoteMyVote = ref(\'\')',
            'const carVoteCounts = ref([])',
            'const carVoteGridCols = computed(() => Math.max(1, Math.min(3, carVoteModels.value.length || 1)))',
            'function normalizeCarVoteCounts(raw, length)',
            'function carVoteCount(index)',
            'function carVoteIsLeader(index)',
            'const carVoteLeaderCount = computed(',
            'function carVoteKeydown(event, index)',
            'payload.blind === true || payload.blind === 1 || payload.blind === \'1\'',
            'Math.max(0, Math.min(120, Math.round(toNumber(payload.seconds, 0))))',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.car_vote_js)
        # Reuses the pick card helpers and normalizers instead of a second copy.
        self.assertIn("from './carPick.js'", self.car_vote_js)
        for marker in (
            'export function normalizeCarPickModels(raw)',
            'export function cleanCarPickModel(value)',
            'export function carPickPreviewCandidates(item)',
        ):
            with self.subTest(car_pick_export=marker):
                self.assertIn(marker, self.car_pick_js)

    def test_vote_markup_reuses_the_kcp_overlay(self):
        self.assertEqual(1, self.template.count('class="krp-overlay kcp-overlay"'))
        for marker in (
            'v-if="carVoteOpen"',
            'class="krp-panel kcp-panel"',
            "'kcp-cols-' + carVoteGridCols",
            'role="dialog"',
            "t('Голосование за машину', 'Vote for the car')",
            "t('Выберите машину для заезда', 'Choose a car for this race')",
            'carVoteSeconds',
            'carVoteBarPct',
            'carVoteBarPercent',
            "carVoteRound > 1",
            "t('Раунд ' + carVoteRound + '/' + carVoteMaxRounds, 'Round ' + carVoteRound + '/' + carVoteMaxRounds)",
            "t('Проголосовало ' + carVoteVoted + ' из ' + carVoteTotal, 'Voted ' + carVoteVoted + ' of ' + carVoteTotal)",
            "t('Можно передумать до конца голосования', 'You can change your vote until it closes')",
            'v-for="(item, index) in carVoteModels"',
            'role="listbox"',
            'role="option"',
            "class=\"krm-option kcp-option\"",
            ":class=\"{ 'krm-option-active': item.model === carVoteMyVote, 'kcp-option-mine': true }\"",
            ":aria-selected=\"item.model === carVoteMyVote\"",
            '@click="voteCar(item.model)"',
            '@keydown="carVoteKeydown($event, index)"',
            "t('Голосов: ', 'Votes: ')",
            'carVoteCount(index)',
            "t('Лидер', 'Leading')",
            'carVoteIsLeader(index)',
            "t('Ваш голос', 'Your vote')",
            'v-if="!carVoteBlind"',
            'carVoteImageSrc(item)',
            'carVoteImageError(item)',
            'carPickCardLabel(item)',
            'class="krm-list kcp-list"',
            'class="kcp-card"',
            'class="kcp-class"',
            'carPickPowerClass(item.hp)',
            'kcp-stats-primary',
            'kcp-stats-secondary',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.vote_block)
        # Picker-only chrome must not leak into the vote panel.
        for forbidden in (
            'Ваш ход', 'Your turn', 'Ход: ', 'Turn: ', 'Окно мощности', 'Power window',
            'Выбор отправлен', 'Choice sent', 'pickCar(', 'ke_send_car', 'carPickChosen',
            ':disabled="!carPickCanPick"',
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.vote_block)
        # The existing pick panel stays intact next to the vote branch.
        for marker in (
            'v-else class="krp-panel kcp-panel"',
            ':aria-label="t(\'Выбери машину\', \'Choose car\')"',
            '@click="pickCar(item.model)"',
            ":aria-selected=\"item.model === carPickChosen\"",
        ):
            with self.subTest(pick_marker=marker):
                self.assertIn(marker, self.template)

    def test_styles_flat_and_budgets_hold(self):
        for forbidden in ('linear-gradient', 'box-shadow', 'filter:', 'backdrop-filter'):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.style)
                self.assertNotIn(forbidden, self.car_vote_js)
        # The shared car pick/vote section stays flat: no gradients/shadows/filters.
        start = self.style.index('/* ===== Car pick before the start ===== */')
        end = self.style.index('/* ===== Race proposal type picker ===== */', start)
        pick_style = self.style[start:end]
        for forbidden in ('gradient', 'box-shadow', 'filter:'):
            with self.subTest(pick_forbidden=forbidden):
                self.assertNotIn(forbidden, pick_style)
        # Vote badges reuse existing .kcp-window / .kcp-stat / .krm-option-active.
        for marker in (
            '.kcp-option.krm-option-active,',
            '.kcp-window {',
            '.kcp-option:focus-visible {',
            '.kcp-list {',
            '.kcp-stats-primary {',
            '.kcp-stats-secondary {',
            '.kcp-class {',
        ):
            with self.subTest(style=marker):
                self.assertIn(marker, self.style)
        self.assertLessEqual(len(self.assets.app_vue.splitlines()), HUD_BUDGETS['app_vue'])
        self.assertLessEqual(len(self.assets.template.splitlines()), HUD_BUDGETS['template'])
        self.assertLessEqual(len(self.style.splitlines()), HUD_BUDGETS['style'])
        self.assertLessEqual(len(self.car_vote_js.splitlines()), HUD_BUDGETS['module'])
        self.assertLessEqual(len(self.car_pick_js.splitlines()), HUD_BUDGETS['module'])

    def test_hud_scripts_pass_node_check(self):
        check_node_syntax(self, [
            ('hud/carVote.js', self.car_vote_js),
            ('hud/carPick.js', self.car_pick_js),
        ])

    def test_car_vote_logic_in_node(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node is required')
        with tempfile.TemporaryDirectory(prefix='ke-car-vote-') as tmp:
            root = Path(tmp)
            (root / 'vue.mjs').write_text(
                'export const ref = (value) => ({ value })\n'
                'export const computed = (fn) => ({ get value() { return fn() } })\n',
                encoding='utf-8')
            pick = self.car_pick_js.replace("from 'vue'", "from './vue.mjs'")
            (root / 'carPick.mjs').write_text(pick, encoding='utf-8')
            vote = self.car_vote_js.replace("from 'vue'", "from './vue.mjs'")
            vote = vote.replace("from './carPick.js'", "from './carPick.mjs'")
            (root / 'carVote.mjs').write_text(vote, encoding='utf-8')
            (root / 'run.mjs').write_text(
                "import { createCarVote } from './carVote.mjs'\n"
                "const calls = []\n"
                "const pending = []\n"
                "const vote = createCarVote({ engineLua: (src, cb) => { calls.push(src); "
                "if (cb) pending.push(cb) }, "
                "toNumber: (v, f = 0) => { const n = Number(v); return Number.isFinite(n) ? n : f } })\n"
                "const models = [\n"
                "  { model: 'a', name: 'Alpha', config: 'c1', hp: 100, preview: '' },\n"
                "  { model: 'b', name: 'Beta', config: 'c2', hp: 200, preview: '' },\n"
                "  { model: 'c', name: 'Gamma', config: 'c3', hp: 300, preview: '' },\n"
                "]\n"
                "vote.applyCarVote({ show: true, seq: '1', round: 1, maxRounds: 2, seconds: 20, "
                "blind: 0, voted: 2, total: 4, myVote: 'b', counts: [0, 2, 1], models })\n"
                "const ref1 = vote.carVoteModels.value\n"
                "const timer1 = vote.carVoteTimer\n"
                "console.log(JSON.stringify({ open: vote.carVoteOpen.value, grid: vote.carVoteGridCols.value, "
                "my: vote.carVoteMyVote.value, counts: vote.carVoteCounts.value, lead0: vote.carVoteIsLeader(0), "
                "lead1: vote.carVoteIsLeader(1), lead2: vote.carVoteIsLeader(2), count1: vote.carVoteCount(1), "
                "bar: vote.carVoteBarPercent.value, voted: vote.carVoteVoted.value, total: vote.carVoteTotal.value }))\n"
                "vote.applyCarVote({ show: true, seq: '1', round: 1, maxRounds: 2, seconds: 18, "
                "blind: 0, voted: 3, total: 4, myVote: 'c', counts: [1, 1, 2], models })\n"
                "console.log(JSON.stringify({ reused: vote.carVoteModels.value === ref1, "
                "timerSame: vote.carVoteTimer === timer1, my: vote.carVoteMyVote.value, "
                "counts: vote.carVoteCounts.value, voted: vote.carVoteVoted.value, "
                "secs: vote.carVoteSeconds.value }))\n"
                "vote.applyCarVote({ show: true, seq: '1', round: 2, maxRounds: 2, seconds: 15, "
                "blind: 0, voted: 1, total: 3, myVote: 'zzz', counts: { 1: 0, 2: 0, 3: 1 }, models })\n"
                "console.log(JSON.stringify({ round: vote.carVoteRound.value, max: vote.carVoteMaxRounds.value, "
                "my: vote.carVoteMyVote.value, counts: vote.carVoteCounts.value, lead2: vote.carVoteIsLeader(2), "
                "lead0: vote.carVoteIsLeader(0), reusedRound: vote.carVoteModels.value === ref1, "
                "timerSame: vote.carVoteTimer === timer1 }))\n"
                "vote.applyCarVote({ show: true, seq: '2', round: 1, maxRounds: 2, seconds: 20, "
                "blind: 1, voted: 1, total: 2, myVote: 'a', counts: [0, 1, 0], models })\n"
                "const ref2 = vote.carVoteModels.value\n"
                "console.log(JSON.stringify({ blind: vote.carVoteBlind.value, lead1: vote.carVoteIsLeader(1), "
                "voted: vote.carVoteVoted.value, total: vote.carVoteTotal.value, my: vote.carVoteMyVote.value }))\n"
                "vote.voteCar('c')\n"
                "const beforeAck = vote.carVoteMyVote.value\n"
                "const cbC = pending.shift()\n"
                "vote.voteCar('c')\n"
                "const cbDup = pending.shift()\n"
                "vote.voteCar('missing')\n"
                "const callsAfterClicks = calls.slice()\n"
                "cbC(true)\n"
                "const afterAck = vote.carVoteMyVote.value\n"
                "cbDup(false)\n"
                "const afterReject = vote.carVoteMyVote.value\n"
                "console.log(JSON.stringify({ calls: callsAfterClicks, beforeAck, "
                "afterAck, afterReject }))\n"
                "vote.voteCar('b')\n"
                "const cbStale = pending.shift()\n"
                "vote.applyCarVote({ show: true, seq: '3', round: 1, maxRounds: 2, seconds: 20, "
                "blind: 0, voted: 0, total: 2, myVote: '', counts: [0, 0, 0], models })\n"
                "const modelsReplaced = vote.carVoteModels.value !== ref2\n"
                "cbStale(true)\n"
                "console.log(JSON.stringify({ modelsReplaced, afterStale: vote.carVoteMyVote.value }))\n"
                "vote.applyCarVote({ show: false })\n"
                "console.log(JSON.stringify({ open: vote.carVoteOpen.value, timer: vote.carVoteTimer, "
                "my: vote.carVoteMyVote.value, models: vote.carVoteModels.value.length }))\n",
                encoding='utf-8')
            result = subprocess.run([node, str(root / 'run.mjs')],
                                    capture_output=True, text=True)
            self.assertEqual(0, result.returncode, result.stderr)
            out = [json.loads(line) for line in result.stdout.strip().splitlines()]
        self.assertEqual({
            'open': True, 'grid': 3, 'my': 'b', 'counts': [0, 2, 1],
            'lead0': False, 'lead1': True, 'lead2': False, 'count1': 2,
            'bar': 100, 'voted': 2, 'total': 4,
        }, out[0])
        self.assertEqual({
            'reused': True, 'timerSame': True, 'my': 'c',
            'counts': [1, 1, 2], 'voted': 3, 'secs': 18,
        }, out[1])
        self.assertEqual({
            'round': 2, 'max': 2, 'my': '', 'counts': [0, 0, 1],
            'lead2': True, 'lead0': False, 'reusedRound': False, 'timerSame': True,
        }, out[2])
        self.assertEqual({
            'blind': True, 'lead1': False, 'voted': 1, 'total': 2, 'my': 'a',
        }, out[3])
        self.assertEqual({
            'calls': ["ke_vote_car('c')", "ke_vote_car('c')"],
            'beforeAck': 'a', 'afterAck': 'c', 'afterReject': 'c',
        }, out[4])
        self.assertEqual({
            'modelsReplaced': True, 'afterStale': '',
        }, out[5])
        self.assertEqual({
            'open': False, 'timer': None, 'my': '', 'models': 0,
        }, out[6])


if __name__ == '__main__':
    unittest.main()
