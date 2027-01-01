"""Bus driver HUD (KunetskaMissionBus) behaviour, markup and style checks."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.hud_assets import HUD_BUDGETS, HUD_DIR, hud_assets


class BusHudTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.assets = hud_assets()
        cls.vue = cls.assets.vue
        cls.template = cls.assets.template
        cls.script = cls.assets.script
        cls.style = cls.assets.style
        cls.bus_source = (HUD_DIR / 'hud' / 'bus.js').read_text(encoding='utf-8')

    @unittest.skipUnless(shutil.which('node'), 'node is required')
    def test_bus_module_behaviour_in_node(self):
        with tempfile.TemporaryDirectory(prefix='ke-bus-') as tmp:
            root = Path(tmp)
            (root / 'package.json').write_text('{"type":"module"}', encoding='utf-8')
            (root / 'bridge.js').write_text("""
                export const ref = value => ({ value })
                export const computed = fn => ({ get value() { return fn() } })
            """, encoding='utf-8')
            (root / 'bus.js').write_text(
                self.bus_source.replace("from 'vue'", "from './bridge.js'"),
                encoding='utf-8')
            (root / 'run.js').write_text(r"""
import assert from 'node:assert/strict'
import { createBus } from './bus.js'

const commands = []
let lang = 'en'
const modulesMissions = { value: true }
const core = {
  engineLua: cmd => commands.push(cmd),
  toNumber: (value, fallback = 0) => { const n = Number(value); return Number.isFinite(n) ? n : fallback },
  t: (ru, en) => (lang === 'ru' ? ru : en),
  modulesMissions,
}
const b = createBus(core)

const STOPS = [
  { id: 's1', index: 1, label: 'Вокзал', flags: '', state: 'passed' },
  { id: 's2', index: 2, label: 'Университет', flags: '', state: 'active' },
  { id: 's3', index: 3, label: 'Площадь', flags: '', state: 'future' },
  { id: 's4', index: 4, label: 'Рынок', flags: '', state: 'future' },
  { id: 's5', index: 5, label: 'Аэропорт', flags: '', state: 'future' },
]
function deepFreeze(obj) {
  if (!obj || typeof obj !== 'object') return obj
  for (const key of Object.keys(obj)) deepFreeze(obj[key])
  return Object.freeze(obj)
}
const activeSnapshot = deepFreeze({
  available: true, active: true, trip_id: 't1',
  route: { id: 'r1', line_no: 24, route_no: '24', direction: 'Центр', terminal: 'Аэропорт',
    kind: 'linear', reverse: false, approx: false, stops_total: 5, stops: STOPS },
  stop_index: 2, stops_total: 5, phase: 'to_stop', doors: 'closed',
  timer: { kind: 'trip', left: 65, limit: 120 },
  onboard: 18, capacity: 40, distance_next_m: 420, distance_end_m: 6200,
  stars: 4, score: 526, penalties: ['damage:5', 'missed_stop:2'], missed_stops: 2,
  offers: [], result: null, continuation: null, shift: { trips: 2, total: 1042 }, error: null,
})
b.applyBusMission(activeSnapshot)
assert.equal(b.busAvailable.value, true)
assert.equal(b.busActive.value, true)
assert.equal(b.busHeading.value, '№ 24 → Аэропорт')
assert.equal(b.busTypeLabel.value, 'Linear')
assert.equal(b.busPhaseLabel.value, 'Stop at the marker')
// Lua stop_index and stops[].index are 1-based; the internal index is 0-based.
assert.equal(b.busStopIndex.value, 1)
assert.equal(b.busStopIndex.value + 1, 2)
assert.equal(b.busStopsTotal.value, 5)
assert.equal(b.busNextStopLabel.value, 'Университет')
assert.equal(b.busStarsDisplay.value, '★★★★☆')
assert.equal(b.busOccupancyLabel.value, '18/40')
assert.equal(b.busDistanceNextLabel.value, '420 m')
assert.equal(b.busDistanceEndLabel.value, '6.2 km')
assert.equal(b.busTimerTitle.value, 'Until trip end')
assert.equal(b.busTimerLabel.value, '1:05')
assert.equal(b.busTimerLow.value, false)
assert.deepEqual(b.busPenaltyItems.value, ['Damage: 5', 'Missed stops: 2'])
// Clamping: out-of-range stop_index is normalized to 1..stops_total.
b.applyBusMission({ ...activeSnapshot, stop_index: 99 })
assert.equal(b.busStopIndex.value, 4)
b.applyBusMission({ ...activeSnapshot, stop_index: 0 })
assert.equal(b.busStopIndex.value, 0)
b.applyBusMission(activeSnapshot)
// Input is not mutated and repeated application is idempotent.
assert.deepEqual(STOPS[1], { id: 's2', index: 2, label: 'Университет', flags: '', state: 'active' })
const firstJson = JSON.stringify({ route: b.busRoute.value, stops: b.busStopsView.value })
b.applyBusMission(activeSnapshot)
assert.equal(JSON.stringify({ route: b.busRoute.value, stops: b.busStopsView.value }), firstJson)

// Stops view: 5 stops show both terminals and all intermediates in the 3-row window.
assert.equal(b.busStopsView.value.length, 5)
assert.equal(b.busStopsView.value[0].pinnedStart, true)
assert.equal(b.busStopsView.value[4].pinnedFinish, true)
assert.equal(b.busStopsView.value[1].isActive, true)
assert.equal(b.busStopsView.value[1].ariaCurrent, 'step')
assert.equal(b.busStopsView.value[1].statusLabel, 'Current')
assert.equal(b.busStopsPinnedStart.value.label, 'Вокзал')
assert.equal(b.busStopsPinnedFinish.value.label, 'Аэропорт')
assert.equal(b.busStopsWindowMode.value, false)
assert.deepEqual(b.busStopsWindowRows.value.map(row => row.pos), [1, 2, 3])
assert.equal(b.busStopsWindowRows.value[0].isActive, true)
assert.equal(b.busStopsWindowCenter.value, 0)
assert.equal(b.busStopsHiddenAbove.value, false)
assert.equal(b.busStopsHiddenBelow.value, false)
assert.equal(b.busStopsWindowStart.value, 0)

// 5 stops (3 intermediate): first/middle/last active keeps all rows in the fixed 3-row window.
for (const [activePos, expectedOffset] of [[1, 0], [2, 1], [3, 2]]) {
  const stops5 = Array.from({ length: 5 }, (_, i) => ({
    id: 'f' + i, index: i + 1, label: 'Stop ' + i, flags: '',
    state: i === activePos ? 'active' : i < activePos ? 'passed' : 'future',
  }))
  b.applyBusMission({
    ...activeSnapshot,
    route: { ...activeSnapshot.route, stops_total: 5, stops: stops5 },
    stop_index: activePos + 1, stops_total: 5,
  })
  assert.equal(b.busStopsWindowMode.value, false)
  assert.equal(b.busStopsWindowStart.value, 0)
  assert.deepEqual(b.busStopsWindowRows.value.map(row => row.pos), [1, 2, 3])
  assert.equal(b.busStopsWindowCenter.value, expectedOffset)
  assert.equal(b.busStopsWindowRows.value[expectedOffset].isActive, true)
  assert.equal(b.busStopsHiddenAbove.value, false)
  assert.equal(b.busStopsHiddenBelow.value, false)
  assert.equal(b.busStopsPinnedStart.value.pos, 0)
  assert.equal(b.busStopsPinnedFinish.value.pos, 4)
  assert.ok(b.busStopsWindowRows.value.every(row => !row.hiddenAbove && !row.hiddenBelow))
}

// 2..12 stops: fixed 3-row window never grows to 4-5 rows.
for (let total = 2; total <= 12; total++) {
  const stops = Array.from({ length: total }, (_, i) => ({
    id: 'k' + i, index: i + 1, label: 'Stop ' + i, flags: '',
    state: i === Math.min(1, total - 2) ? 'active' : 'future',
  }))
  b.applyBusMission({
    ...activeSnapshot,
    route: { ...activeSnapshot.route, stops_total: total, stops },
    stop_index: Math.min(1, total - 2) + 1, stops_total: total,
  })
  assert.equal(b.busStopsWindowMode.value, total > 5, 'mode ' + total)
  assert.ok(b.busStopsWindowRows.value.length <= 3, 'window rows ' + total)
  if (total <= 5) assert.equal(b.busStopsWindowRows.value.length, Math.max(0, total - 2), 'all intermediates ' + total)
  else assert.equal(b.busStopsWindowRows.value.length, 3, 'sliding window ' + total)
  assert.equal(b.busStopsPinnedStart.value.pos, 0, 'start ' + total)
  assert.equal(b.busStopsPinnedFinish.value.pos, total - 1, 'finish ' + total)
  assert.ok(b.busStopsWindowCenter.value >= 0 && b.busStopsWindowCenter.value <= 2, 'active idx ' + total)
  assert.equal(b.busStopsHiddenAbove.value, b.busStopsWindowStart.value > 0, 'above ' + total)
  assert.equal(b.busStopsHiddenBelow.value, b.busStopsWindowStart.value + 3 < total - 2, 'below ' + total)
  const activeRow = b.busStopsWindowRows.value.find(row => row.isActive)
  if (total >= 3) assert.ok(activeRow && activeRow.pos === 1, 'active visible ' + total)
}
// 6 stops use the window (not all 4 intermediates); 10 stops keep gaps dashed.
const stops6 = Array.from({ length: 6 }, (_, i) => ({
  id: 'k' + i, index: i + 1, label: 'Stop ' + i, flags: '',
  state: i === 2 ? 'active' : i < 2 ? 'passed' : 'future',
}))
b.applyBusMission({
  ...activeSnapshot,
  route: { ...activeSnapshot.route, stops_total: 6, stops: stops6 },
  stop_index: 3, stops_total: 6,
})
assert.equal(b.busStopsWindowMode.value, true)
assert.equal(b.busStopsWindowStart.value, 0)
assert.deepEqual(b.busStopsWindowRows.value.map(row => row.pos), [1, 2, 3])
assert.equal(b.busStopsWindowCenter.value, 1)
assert.equal(b.busStopsHiddenAbove.value, false)
assert.equal(b.busStopsHiddenBelow.value, true)
assert.equal(b.busStopsPinnedFinish.value.hiddenAbove, true)
const longStops = Array.from({ length: 10 }, (_, i) => ({
  id: 'l' + i, index: i + 1, label: 'Stop ' + i, flags: '',
  state: i < 4 ? 'passed' : i === 4 ? 'active' : 'future',
}))
b.applyBusMission({
  ...activeSnapshot,
  route: { ...activeSnapshot.route, stops_total: 10, stops: longStops },
  stop_index: 5, stops_total: 10,
})
assert.equal(b.busStopsWindowMode.value, true)
assert.equal(b.busStopsWindowStart.value, 2)
assert.equal(b.busStopsView.value.length, 5)
assert.equal(b.busStopsPinnedStart.value.label, 'Stop 0')
assert.equal(b.busStopsPinnedFinish.value.label, 'Stop 9')
assert.deepEqual(b.busStopsWindowRows.value.map(row => row.pos), [3, 4, 5])
assert.equal(b.busStopsWindowRows.value[0].hiddenAbove, true)
assert.equal(b.busStopsWindowRows.value[2].hiddenBelow, true)
assert.equal(b.busStopsView.value[0].hiddenBelow, true)
assert.equal(b.busStopsView.value[4].hiddenAbove, true)
assert.equal(b.busStopsHiddenAbove.value, true)
assert.equal(b.busStopsHiddenBelow.value, true)
assert.equal(b.busStopsWindowCenter.value, 1)
assert.equal(b.busStopsWindowRows.value[1].ariaCurrent, 'step')

// Ring headings and reverse/linear route directions are localized and deduplicated.
lang = 'ru'
b.applyBusMission(activeSnapshot)
assert.equal(b.busTypeLabel.value, 'Линейный')
assert.equal(b.busPhaseLabel.value, 'Остановитесь у маркера')
assert.equal(b.busDistanceNextLabel.value, '420 м')
assert.equal(b.busDistanceEndLabel.value, '6.2 км')
assert.equal(b.busTimerTitle.value, 'До конца рейса')
assert.deepEqual(b.busPenaltyItems.value, ['Урон: 5', 'Пропущено остановок: 2'])
// Localized late pickup fee and other penalty tokens never leak raw codes.
b.applyBusMission({ ...activeSnapshot, penalties: ['late_pickup:15%', 'harsh:2', 'damage:5', 'missed_stop:2'] })
assert.deepEqual(b.busPenaltyItems.value, ['Поздняя подача: 15%', 'Резкое вождение: 2', 'Урон: 5', 'Пропущено остановок: 2'])
lang = 'en'
assert.deepEqual(b.busPenaltyItems.value, ['Late pickup: 15%', 'Harsh driving: 2', 'Damage: 5', 'Missed stops: 2'])
assert.ok(!b.busPenaltyItems.value.join('|').includes('late_pickup'))
lang = 'ru'
assert.ok(!b.busPenaltyItems.value.join('|').includes('late_pickup'))
lang = 'en'
lang = 'ru'
// An empty Lua array arrives as {}: it must parse to [] and never render [object Object].
b.applyBusMission({ ...activeSnapshot, penalties: {} })
assert.deepEqual(b.busPenalties.value, [])
assert.deepEqual(b.busPenaltyItems.value, [])
assert.ok(!b.busPenaltyItems.value.join('|').includes('[object Object]'))
// Numeric-key objects from Lua still parse into penalty tokens.
b.applyBusMission({ ...activeSnapshot, penalties: { 1: 'damage:5', 2: 'harsh' } })
assert.deepEqual(b.busPenalties.value, ['damage:5', 'harsh'])
assert.deepEqual(b.busPenaltyItems.value, ['Урон: 5', 'Резкое вождение'])
// Named penalty objects become kind:value tokens; unsupported structures are dropped.
b.applyBusMission({ ...activeSnapshot, penalties: { damage: 5, harsh: '2' } })
assert.deepEqual(b.busPenalties.value, ['damage:5', 'harsh:2'])
assert.deepEqual(b.busPenaltyItems.value, ['Урон: 5', 'Резкое вождение: 2'])
lang = 'en'
assert.deepEqual(b.busPenaltyItems.value, ['Damage: 5', 'Harsh driving: 2'])
lang = 'ru'
assert.deepEqual(b.parsePenaltyTokens({ missed_stop: 2 }), ['missed_stop:2'])
assert.deepEqual(b.parsePenaltyTokens({ damage: { nested: 1 } }), [])
assert.deepEqual(b.parsePenaltyTokens({ foo: true }), [])
assert.deepEqual(b.parsePenaltyTokens({ foo: null }), [])
assert.deepEqual(b.parsePenaltyTokens('[object Object]'), [])
assert.deepEqual(b.parsePenaltyTokens('[object Array]'), [])
// Semicolon strings, arrays and primitives keep working.
b.applyBusMission({ ...activeSnapshot, penalties: 'damage:5; late_pickup:15%' })
assert.deepEqual(b.busPenaltyItems.value, ['Урон: 5', 'Поздняя подача: 15%'])
assert.deepEqual(b.parsePenaltyTokens(['damage:5', ['harsh:2']]), ['damage:5', 'harsh:2'])
assert.deepEqual(b.parsePenaltyTokens(null), [])
assert.deepEqual(b.parsePenaltyTokens(undefined), [])
assert.deepEqual(b.parsePenaltyTokens(false), [])
assert.deepEqual(b.parsePenaltyTokens({}), [])
assert.equal(b.formatPenaltyToken('[object Object]'), '')
assert.equal(b.formatPenaltyToken('[object Array]'), '')
// Result penalties use the same parser: empty {} yields no chips, keyed objects localize.
b.applyBusMission({
  ...activeSnapshot, penalties: {},
  result: { trip_id: 't1', line_no: 24, reason: 'completed', penalties: {} },
})
assert.deepEqual(b.busResultPenaltyItems.value, [])
b.applyBusMission({
  ...activeSnapshot, penalties: {},
  result: { trip_id: 't1', line_no: 24, reason: 'completed', penalties: { 1: 'harsh:2', 2: 'damage:5' } },
})
assert.deepEqual(b.busResultPenaltyItems.value, ['Резкое вождение: 2', 'Урон: 5'])
b.applyBusMission({
  ...activeSnapshot, penalties: {},
  result: { trip_id: 't1', line_no: 24, reason: 'completed', penalties: { damage: 5 } },
})
assert.deepEqual(b.busResultPenaltyItems.value, ['Урон: 5'])
b.applyBusMission({ ...activeSnapshot, phase: 'service', doors: 'open', onboard: 18, capacity: 40 })
assert.equal(b.busPhaseLabel.value, 'Обслуживание остановки')
lang = 'en'
assert.equal(b.busPhaseLabel.value, 'Stop service')
b.applyBusMission({ ...activeSnapshot, phase: 'service', onboard: 0, capacity: 40 })
assert.equal(b.busPhaseLabel.value, 'Stop service')
b.applyBusMission({ ...activeSnapshot, phase: 'service', onboard: 40, capacity: 40 })
assert.equal(b.busPhaseLabel.value, 'Stop service')
// Terminal stop always alights, even with a partially full bus.
b.applyBusMission({ ...activeSnapshot, phase: 'service', doors: 'open', stop_index: 5, stops_total: 5, onboard: 18, capacity: 40 })
assert.equal(b.busPhaseLabel.value, 'Alighting')
lang = 'ru'
assert.equal(b.busPhaseLabel.value, 'Высадка')
b.applyBusMission({ ...activeSnapshot, phase: 'to_stop', stop_index: 5, stops_total: 5 })
assert.equal(b.busPhaseLabel.value, 'Остановитесь у маркера')
lang = 'en'
b.applyBusMission({ ...activeSnapshot, capacity: 0 })
assert.equal(b.busOccupancyLabel.value, '18/40')
b.applyBusMission({ ...activeSnapshot, timer: { kind: 'wait', left: 10, limit: 30 } })
assert.equal(b.busTimerTitle.value, 'Waiting')
assert.equal(b.busTimerLabel.value, '0:10')
assert.equal(b.busTimerLow.value, true)
b.applyBusMission({ ...activeSnapshot, timer: { kind: 'grace', left: 20, limit: 30 } })
assert.equal(b.busTimerTitle.value, 'Grace period')
assert.equal(b.busTimerLow.value, false)
b.applyBusMission({ ...activeSnapshot, timer: { kind: 'dwell', left: 5, limit: 30 } })
assert.equal(b.busTimerTitle.value, 'Dwell')
assert.equal(b.busTimerLabel.value, '0:05')
b.applyBusMission({ ...activeSnapshot, timer: { kind: 'none', left: 0, limit: 0 } })
assert.equal(b.busTimerTitle.value, '')
const ringRoute = {
  ...activeSnapshot.route, line_no: 17, route_no: '17К', terminal: 'Кольцо',
  kind: 'ring', reverse: false, via_label: 'Парк', stops_total: 5,
}
b.applyBusMission({ ...activeSnapshot, route: ringRoute, stops_total: 5 })
lang = 'en'
assert.equal(b.busHeading.value, '№ 17К ↻ Ring via Парк')
assert.equal(b.busTypeLabel.value, 'Ring')
lang = 'ru'
assert.equal(b.busHeading.value, '№ 17К ↻ Кольцевой через Парк')
assert.equal(b.busTypeLabel.value, 'Кольцевой')
b.applyBusMission({ ...activeSnapshot, route: { ...ringRoute, reverse: true } })
assert.equal(b.busHeading.value, '№ 17К ↻ Обратное кольцо через Парк')
lang = 'en'
assert.equal(b.busHeading.value, '№ 17К ↻ Reverse ring via Парк')
assert.equal(b.busTypeLabel.value, 'Reverse ring')
// via_label missing falls back to stops[1].label (also for reverse).
b.applyBusMission({ ...activeSnapshot, route: { ...ringRoute, reverse: false, via_label: '' } })
assert.equal(b.busHeading.value, '№ 17К ↻ Ring via Университет')
b.applyBusMission({ ...activeSnapshot, route: { ...ringRoute, reverse: true, via_label: '' } })
assert.equal(b.busHeading.value, '№ 17К ↻ Reverse ring via Университет')
// A 2-stop ring has no intermediate stop: the finish is not used as via.
b.applyBusMission({
  ...activeSnapshot,
  route: { ...ringRoute, via_label: '', direction: '', stops_total: 2, stops: [
    { id: 'a', index: 1, label: 'Старт', flags: '', state: 'passed' },
    { id: 'b', index: 2, label: 'Финиш', flags: '', state: 'active' },
  ] },
  stop_index: 2, stops_total: 2,
})
assert.equal(b.busHeading.value, '№ 17К ↻ Ring')
b.applyBusMission({
  ...activeSnapshot,
  route: { ...ringRoute, via_label: '', direction: 'Кольцевой через Парк', stops_total: 2, stops: [
    { id: 'a', index: 1, label: 'Старт', flags: '', state: 'passed' },
    { id: 'b', index: 2, label: 'Финиш', flags: '', state: 'active' },
  ] },
  stop_index: 2, stops_total: 2,
})
assert.equal(b.busHeading.value, '№ 17К ↻ Ring via Парк')
// Linear route whose direction already contains an arrow is not duplicated.
b.applyBusMission({
  ...activeSnapshot,
  route: { ...activeSnapshot.route, direction: 'Вокзал → Аэропорт', terminal: 'Аэропорт', reverse: false },
})
assert.equal(b.busHeading.value, '№ 24 · Вокзал → Аэропорт')
b.applyBusMission({ ...activeSnapshot, route: { ...activeSnapshot.route, reverse: true } })
assert.equal(b.busHeading.value, '№ 24 ← Аэропорт')
assert.equal(b.busTypeLabel.value, 'Reverse')
lang = 'ru'
assert.equal(b.busTypeLabel.value, 'Обратный')
lang = 'en'

// Offers: 17-field snapshot shape, via_label, direction fallback and seconds-based ETA.
const offersSnapshot = {
  available: true, active: false, route: null, stop_index: 0, stops_total: 0,
  phase: 'to_stop', doors: 'closed', timer: { kind: 'none', left: 0, limit: 0 },
  onboard: 0, capacity: 0, distance_next_m: 0, distance_end_m: 0, stars: 0, score: 0,
  penalties: [], missed_stops: 0,
  offers: [
    { offer_id: 'o1', line_id: 'l1', line_no: 24, route_no: '24', kind: 'linear', reverse: false,
      direction: 'Вокзал', terminal: 'Аэропорт', stops_total: 12, distance: 6200, eta: 600,
      fare: 540, approx: true, first_label: 'Вокзал', via_label: '' },
    { offer_id: 'o2', line_id: 'l2', line_no: 17, route_no: '17К', kind: 'linear', reverse: true,
      direction: 'Аэропорт → Вокзал', terminal: 'Вокзал', stops_total: 8, distance: 410, eta: 12,
      fare: 120, approx: false, first_label: 'Аэропорт', via_label: '' },
    { offer_id: 'o3', line_id: 'l3', line_no: 3, route_no: '3', kind: 'linear', reverse: false,
      direction: '', terminal: 'Рынок', stops_total: 4, distance: 900, eta: 45,
      fare: 80, approx: false, first_label: 'Вокзал', via_label: '' },
    { offer_id: 'o4', line_id: 'l4', line_no: 4, route_no: '4', kind: 'ring', reverse: false,
      direction: 'Центр', terminal: 'Кольцо', stops_total: 6, distance: 3100, eta: 30,
      fare: 200, approx: false, first_label: 'Вокзал', via_label: 'Парк' },
    { offer_id: 'o5', line_id: 'l5', line_no: 5, route_no: '5', kind: 'ring', reverse: true,
      direction: 'Кольцо', terminal: 'Старт', stops_total: 5, distance: 2000, eta: 59,
      fare: 150, approx: true, first_label: 'Старт', via_label: '' },
  ],
  result: null, continuation: null, shift: { trips: 0, total: 0 }, error: null,
}
b.applyBusMission(offersSnapshot)
assert.equal(b.busOffers.value.length, 5)
const offers = b.busOfferItems.value
assert.equal(offers[0].heading, '№ 24')
assert.equal(offers[0].typeLabel, 'Linear')
assert.equal(offers[0].routeLabel, 'Вокзал → Аэропорт')
assert.equal(offers[0].stopsLabel, 'Stops: 12')
assert.equal(offers[0].distanceLabel, '≈ 6.2 km')
assert.equal(offers[0].etaLabel, '≈ 10 min')
assert.equal(offers[0].fareLabel, '≈ 540 ₽')
assert.equal(offers[0].approx, true)
assert.equal(offers[0].approxLabel, '≈ estimate')
assert.ok(offers[0].ariaLabel.includes('№ 24'))
assert.ok(offers[0].ariaLabel.includes('Вокзал → Аэропорт'))
assert.ok(offers[0].ariaLabel.includes('Stops: 12'))
assert.ok(offers[0].ariaLabel.includes('≈ 6.2 km'))
assert.ok(offers[0].ariaLabel.includes('≈ 10 min'))
assert.ok(offers[0].ariaLabel.includes('≈ 540 ₽'))
assert.ok(offers[0].ariaLabel.includes('≈ estimate'))
assert.equal(offers[1].heading, '№ 17К')
assert.equal(offers[1].typeLabel, 'Reverse')
assert.equal(offers[1].routeLabel, 'Аэропорт → Вокзал')
assert.equal(offers[1].distanceLabel, '≈ 410 m')
assert.equal(offers[1].etaLabel, '≈ 1 min')
assert.equal(offers[1].approxLabel, '')
assert.equal(offers[2].routeLabel, 'Вокзал → Рынок')
assert.equal(offers[2].etaLabel, '≈ 1 min')
assert.equal(offers[3].routeLabel, 'Ring via Парк')
assert.equal(offers[4].routeLabel, 'Reverse ring')
lang = 'ru'
assert.equal(b.busOfferItems.value[0].direction, 'Вокзал')
assert.equal(b.busOfferItems.value[0].typeLabel, 'Линейный')
assert.equal(b.busOfferItems.value[0].stopsLabel, 'Остановок: 12')
assert.equal(b.busOfferItems.value[0].distanceLabel, '≈ 6.2 км')
assert.equal(b.busOfferItems.value[0].etaLabel, '≈ 10 мин')
assert.equal(b.busOfferItems.value[0].approxLabel, '≈ оценка')
assert.equal(b.busOfferItems.value[1].typeLabel, 'Обратный')
assert.equal(b.busOfferItems.value[3].routeLabel, 'Кольцевой через Парк')
assert.equal(b.busOfferItems.value[4].routeLabel, 'Обратное кольцо')
assert.ok(b.busOfferItems.value[0].ariaLabel.includes('≈ оценка'))
// Old 16-field ring offers without via_label never reuse direction as via.
const oldRingOffer = { offer_id: 'o6', line_id: 'l6', line_no: 6, route_no: '6', kind: 'ring', reverse: false,
  direction: 'Кольцевой', terminal: 'Кольцо', stops_total: 5, distance: 1000, eta: 60, fare: 100,
  approx: false, first_label: 'Старт' }
b.applyBusMission({ ...offersSnapshot, offers: [oldRingOffer] })
assert.equal(b.busOfferItems.value[0].routeLabel, 'Кольцевой')
lang = 'en'
assert.equal(b.busOfferItems.value[0].routeLabel, 'Ring')
b.applyBusMission({ ...offersSnapshot, offers: [{ ...oldRingOffer, reverse: true, direction: 'Обратное кольцо' }] })
assert.equal(b.busOfferItems.value[0].routeLabel, 'Reverse ring')
b.applyBusMission({ ...offersSnapshot, offers: [{ ...oldRingOffer, reverse: true, direction: 'Обратное кольцо через Склад' }] })
assert.equal(b.busOfferItems.value[0].routeLabel, 'Reverse ring via Склад')
assert.ok(!b.busOfferItems.value[0].routeLabel.includes('через Обратное'))
// Offers and a start_far error can be present together in the same snapshot.
b.applyBusMission({ ...offersSnapshot, error: { code: 'start_far', detail: '' } })
assert.equal(b.busOffers.value.length, 5)
assert.equal(b.busError.value.code, 'start_far')
assert.equal(b.busErrorLabel.value, 'Action failed')
b.applyBusMission({ ...offersSnapshot, error: null })
assert.equal(b.busError.value, null)
assert.equal(b.busOffers.value.length, 5)
lang = 'ru'
b.applyBusMission({ ...offersSnapshot })
lang = 'en'

// Result and continuation summary plus localized reason labels / fail state.
b.applyBusMission({
  available: true, active: false, route: null, stop_index: 0, stops_total: 0,
  phase: 'to_stop', doors: 'closed', timer: { kind: 'none', left: 0, limit: 0 },
  onboard: 0, capacity: 0, distance_next_m: 0, distance_end_m: 0, stars: 0, score: 0,
  penalties: [], missed_stops: 0, offers: [],
  result: { trip_id: 't1', line_id: 'l1', line_no: 24, route_no: '24', kind: 'linear', reverse: false,
    direction: 'Вокзал', terminal: 'Аэропорт', reason: 'completed', score: 526, stars: 4,
    stops_done: 5, stops_total: 5, passengers: 31, missed_stops: 0, penalties: ['harsh:2'],
    shift_trips: 2, shift_total: 1042 },
  continuation: { offer_id: 'o2', line_id: 'l1', line_no: 24, route_no: '24', kind: 'linear', reverse: true,
    direction: 'Аэропорт', terminal: 'Вокзал', stops_total: 12, distance: 5000, eta: 400, fare: 510,
    approx: false, first_label: 'Аэропорт', via_label: '', seconds_left: 12, shift_trips: 2, shift_total: 1042 },
  shift: { trips: 2, total: 1042 }, error: null,
})
assert.equal(b.busResultFailed.value, false)
assert.equal(b.busResultCompleted.value, true)
assert.equal(b.busResultLabel.value, '№ 24 · Trip completed')
assert.equal(b.busResultScoreLine.value, '+526 ₽ · ★★★★☆')
assert.equal(b.busResultTripLine.value, 'Stops: 5/5 · Passengers: 31')
assert.equal(b.busShiftLabel.value, 'Shift: 2 trips · 1 042 ₽')
assert.ok(b.busResultSummary.value.includes('+526 ₽'))
assert.ok(b.busResultSummary.value.includes('Stops: 5/5'))
assert.ok(b.busResultSummary.value.includes('Shift: 2 trips'))
assert.deepEqual(b.busResultPenaltyItems.value, ['Harsh driving: 2'])
assert.equal(b.busContinueTitle.value, 'Next: № 24 · Reverse')
assert.equal(b.busContinueRoute.value, 'Аэропорт → Вокзал · ≈ 510 ₽')
assert.equal(b.busContinueTimerLabel.value, '12 s left')
assert.equal(b.busContinueTimerLow.value, true)
assert.ok(b.busContinueLabel.value.includes('Аэропорт → Вокзал'))
assert.ok(b.busContinueLabel.value.includes('≈ 510 ₽'))
assert.ok(b.busContinueLabel.value.includes('12 s left'))
lang = 'ru'
assert.equal(b.busResultLabel.value, '№ 24 · Рейс завершён')
assert.equal(b.busResultTripLine.value, 'Остановки: 5/5 · Пассажиры: 31')
assert.equal(b.busShiftLabel.value, 'Смена: 2 рейса · 1 042 ₽')
assert.equal(b.busResultScoreLine.value, '+526 ₽ · ★★★★☆')
assert.equal(b.busContinueTitle.value, 'Далее: № 24 · Обратный')
assert.equal(b.busContinueRoute.value, 'Аэропорт → Вокзал · ≈ 510 ₽')
assert.equal(b.busContinueTimerLabel.value, 'осталось 12 с')
assert.ok(b.busContinueLabel.value.includes('осталось 12 с'))
lang = 'en'

const reasons = {
  completed: ['Рейс завершён', 'Trip completed', false],
  wait_timeout: ['Клиент не дождался', 'Client waited too long', true],
  bus_disabled: ['Автобус повреждён', 'Bus damaged', true],
  abandoned: ['Рейс отменён', 'Trip cancelled', true],
  timeout: ['Время вышло', 'Time is up', true],
  load_timeout: ['Погрузка/выгрузка затянулась', 'Loading/unloading timed out', true],
  no_show: ['Пассажир не пришёл', 'Passenger no-show', true],
  passenger_left: ['Пассажир ушёл', 'Passenger left', true],
  failed: ['Рейс не выполнен', 'Trip failed', true],
  mystery: ['Рейс завершён', 'Trip finished', false],
}
for (const [reason, [ru, en, failed]] of Object.entries(reasons)) {
  b.applyBusMission({ available: true, result: { trip_id: 'r-' + reason, line_no: 24, reason } })
  assert.equal(b.busResultFailed.value, failed, 'failed ' + reason)
  assert.equal(b.busResultCompleted.value, reason === 'completed', 'completed ' + reason)
  lang = 'ru'
  assert.equal(b.busResultLabel.value, '№ 24 · ' + ru, 'ru ' + reason)
  lang = 'en'
  assert.equal(b.busResultLabel.value, '№ 24 · ' + en, 'en ' + reason)
}

// Continuation without result still exposes its route/timer.
b.applyBusMission({
  available: true, active: false, offers: [], result: null,
  continuation: { offer_id: 'o9', line_no: 24, route_no: '24', kind: 'linear', reverse: true,
    direction: 'Аэропорт → Вокзал', terminal: 'Вокзал', fare: 510, seconds_left: 10,
    first_label: 'Аэропорт', via_label: '' },
  shift: { trips: 2, total: 1042 }, error: null,
})
assert.equal(b.busResult.value, null)
assert.ok(b.busContinuation.value)
assert.equal(b.busContinueRoute.value, 'Аэропорт → Вокзал · ≈ 510 ₽')
assert.ok(b.busContinueLabel.value.includes('10 s left'))

// Ring continuation: via_label is normalized when present; without it title has no "via".
const ringCont = { offer_id: 'rc1', line_id: 'l12', line_no: 12, route_no: '12К', kind: 'ring', reverse: true,
  direction: 'Обратное кольцо', terminal: 'Вокзал', stops_total: 5, distance: 2400, eta: 240, fare: 300,
  approx: false, first_label: 'Вокзал', via_label: 'Склад', seconds_left: 45, shift_trips: 1, shift_total: 10 }
b.applyBusMission({ available: true, active: false, offers: [], result: null, continuation: ringCont, error: null })
assert.equal(b.busContinuation.value.via_label, 'Склад')
assert.equal(b.busContinueRoute.value, 'Reverse ring via Склад · ≈ 300 ₽')
lang = 'ru'
assert.equal(b.busContinueRoute.value, 'Обратное кольцо через Склад · ≈ 300 ₽')
lang = 'en'
const ringContNoVia = { ...ringCont }
delete ringContNoVia.via_label
b.applyBusMission({ available: true, active: false, offers: [], result: null, continuation: ringContNoVia, error: null })
assert.equal(b.busContinuation.value.via_label, '')
assert.equal(b.busContinueRoute.value, 'Reverse ring · ≈ 300 ₽')
assert.ok(!b.busContinueRoute.value.includes('через Обратное'))
lang = 'ru'
assert.equal(b.busContinueRoute.value, 'Обратное кольцо · ≈ 300 ₽')
assert.ok(!b.busContinueRoute.value.includes('через Обратное'))
lang = 'en'
// Legacy direction containing an explicit delimiter still yields the via after it.
b.applyBusMission({ available: true, active: false, offers: [], result: null,
  continuation: { ...ringContNoVia, direction: 'Обратное кольцо через Склад' }, error: null })
assert.equal(b.busContinuation.value.via_label, '')
assert.equal(b.busContinueRoute.value, 'Reverse ring via Склад · ≈ 300 ₽')
b.applyBusMission({
  available: true, active: false, offers: [], result: null,
  continuation: { offer_id: 'rc2', line_id: 'l12', line_no: 12, route_no: '12К', kind: 'ring', reverse: true,
    direction: 'Reverse ring via Warehouse', terminal: 'Station', stops_total: 5, distance: 2400, eta: 240,
    fare: 300, approx: false, first_label: 'Station', seconds_left: 45 },
  error: null,
})
assert.equal(b.busContinueRoute.value, 'Reverse ring via Warehouse · ≈ 300 ₽')

// Error code localization (RU/EN): no technical codes or detail leakage.
const errorLabels = {
  no_vehicle: ['Сядьте в автобус', 'Get into a bus'],
  wrong_class: ['Нужен автобус или фургон', 'A bus or van is required'],
  no_model: ['Нужен автобус или фургон', 'A bus or van is required'],
  class_unknown: ['Нужен автобус или фургон', 'A bus or van is required'],
  not_enough_pois: ['На карте недостаточно остановок для маршрута', 'Not enough stops on the map for a route'],
  no_graph_no_pois: ['На карте нет дорожной сети и подходящих остановок', 'No road network or suitable stops on the map'],
  route_failed: ['Не удалось построить маршрут. Попробуйте ещё раз', 'Could not build the route. Try again'],
  route_limit: ['Слишком много маршрутов за поиск. Попробуйте ещё раз', 'Too many routes in one search. Try again'],
  offer_expired: ['Предложение истекло. Найдите новый рейс', 'The offer has expired. Find a new trip'],
  already_active: ['Рейс уже активен', 'A trip is already active'],
  duel_active: ['Автобус недоступен во время дуэли', 'Bus work is unavailable during a duel'],
  race_active: ['Автобус недоступен во время заезда', 'Bus work is unavailable during a race'],
  invalid_power: ['Неподходящая мощность двигателя для автобуса', 'Invalid engine power for the bus'],
  no_position: ['Не удалось определить позицию автомобиля', 'Could not determine the vehicle position'],
  invalid_format: ['Неизвестный тип рейса', 'Unknown trip type'],
  start_failed: ['Не удалось начать рейс', 'Could not start the trip'],
  route_invalid: ['Не удалось построить маршрут', 'Could not build the route'],
  offer_invalid: ['Предложение недоступно', 'The offer is no longer available'],
  not_browsing: ['Поиск маршрута не активен', 'Route search is not active'],
  skip_invalid: ['Нельзя пропустить эту остановку', 'This stop cannot be skipped'],
  no_continuation: ['Продолжение смены недоступно', 'No shift continuation is available'],
  continuation_invalid: ['Продолжение смены недоступно', 'The shift continuation is invalid'],
  continuation_expired: ['Время на продолжение смены истекло', 'The continuation offer has expired'],
  shift_limit: ['Достигнут лимит рейсов за смену', 'Shift trip limit reached'],
  map_changed: ['Карта изменилась — маршрут недоступен', 'The map changed — the route is no longer available'],
  not_found: ['Маршрут или рейс не найден', 'Route or trip not found'],
  stage: ['Действие недоступно на этом этапе', 'Action is unavailable at this stage'],
  trips: ['Недопустимое число рейсов смены', 'Invalid shift trip count'],
  timeout: ['Время вышло', 'Time is up'],
  server_timeout: ['Сервер не ответил — повторите действие', 'Server did not respond — try again'],
}
for (const [code, [ru, en]] of Object.entries(errorLabels)) {
  b.applyBusMission({ available: true, error: { code, detail: 'technical_detail' } })
  assert.deepEqual(b.busError.value, { code, detail: 'technical_detail' })
  lang = 'ru'
  assert.equal(b.busErrorLabel.value, ru, code)
  lang = 'en'
  assert.equal(b.busErrorLabel.value, en, code)
  assert.ok(!b.busErrorLabel.value.includes('technical_detail'))
}
b.applyBusMission({ available: true, error: { code: 'mystery', detail: 'Custom detail' } })
lang = 'en'
assert.equal(b.busErrorLabel.value, 'Action failed')
assert.ok(!b.busErrorLabel.value.includes('Custom detail'))
lang = 'ru'
assert.equal(b.busErrorLabel.value, 'Не удалось выполнить действие')
lang = 'en'
b.applyBusMission({ available: true, error: null })
assert.equal(b.busErrorLabel.value, '')

// Actions, busy confirmations, 4s timeout and cleanup.
b.clearBusUi()
const savedSetTimeout = globalThis.setTimeout
const savedClearTimeout = globalThis.clearTimeout
let timers = []
let nextTimer = 1
globalThis.setTimeout = (fn, ms) => { const id = nextTimer++; timers.push({ id, fn, ms }); return id }
globalThis.clearTimeout = id => { timers = timers.filter(t => t.id !== id) }
function fireTimer() {
  assert.equal(timers.length, 1)
  const timer = timers.shift()
  assert.equal(timer.ms, 4000)
  timer.fn()
}
function idleSnapshot(extra = {}) {
  return {
    available: true, active: false, offers: [], result: null, continuation: null,
    shift: { trips: 0, total: 0 }, error: null,
    timer: { kind: 'none', left: 0, limit: 0 }, ...extra,
  }
}

// Start timeout clears busy and browsing; periodic snapshots do not confirm it.
commands.length = 0
b.startBus()
assert.equal(commands.at(-1), 'ke_bus_start()')
assert.equal(b.busBusy.value, true)
assert.equal(b.busBrowsing.value, true)
b.applyBusMission(idleSnapshot({ timer: { kind: 'trip', left: 3, limit: 90 } }))
assert.equal(b.busBusy.value, true)
assert.equal(b.busBrowsing.value, true)
assert.equal(timers.length, 1)
fireTimer()
assert.equal(b.busBusy.value, false)
assert.equal(b.busBrowsing.value, false)
assert.equal(b.busError.value.code, 'server_timeout')
assert.equal(b.busErrorLabel.value, 'Server did not respond — try again')
lang = 'ru'
assert.equal(b.busErrorLabel.value, 'Сервер не ответил — повторите действие')
lang = 'en'
assert.equal(timers.length, 0)
// A periodic idle snapshot keeps the local timeout error and does not restart search.
b.applyBusMission(idleSnapshot())
assert.equal(b.busError.value.code, 'server_timeout')
assert.equal(b.busBrowsing.value, false)
assert.equal(b.busBusy.value, false)
// A confirming start transition (offers arrived) clears the timeout error.
b.applyBusMission({ ...offersSnapshot, error: null })
assert.equal(b.busError.value, null)
assert.equal(b.busOffers.value.length, 5)
b.clearBusUi()

// Start confirmation by offers, result, active, error or browsing=false.
b.startBus()
b.applyBusMission({ ...offersSnapshot, error: null })
assert.equal(b.busBusy.value, false)
assert.equal(b.busBrowsing.value, false)
assert.equal(b.busError.value, null)
assert.equal(timers.length, 0)
b.startBus()
b.applyBusMission(idleSnapshot({ browsing: false }))
assert.equal(b.busBusy.value, false)
assert.equal(b.busBrowsing.value, false)
assert.equal(timers.length, 0)
b.startBus()
b.applyBusMission(activeSnapshot)
assert.equal(b.busBusy.value, false)
assert.equal(b.busBrowsing.value, false)
assert.equal(timers.length, 0)

// Accept stays busy on periodic snapshots, clears on active/result/error.
b.applyBusMission({ ...offersSnapshot, error: null })
b.acceptBusOffer(b.busOfferItems.value[0])
assert.equal(commands.at(-1), "ke_bus_accept('o1')")
assert.equal(b.busAcceptBusy.value, true)
assert.equal(b.pendingOfferId.value, 'o1')
assert.equal(timers.length, 1)
b.applyBusMission({ ...offersSnapshot, timer: { kind: 'trip', left: 2, limit: 9 }, distance_end_m: 999 })
assert.equal(b.busAcceptBusy.value, true)
assert.equal(timers.length, 1)
b.applyBusMission(activeSnapshot)
assert.equal(b.busAcceptBusy.value, false)
assert.equal(b.pendingOfferId.value, '')
assert.equal(timers.length, 0)
// accept timeout clears busy and shows error.
b.applyBusMission({ ...offersSnapshot, error: null })
b.acceptBusOffer(b.busOfferItems.value[0])
fireTimer()
assert.equal(b.busAcceptBusy.value, false)
assert.equal(b.busError.value.code, 'server_timeout')
assert.equal(b.pendingOfferId.value, '')
// Same offers snapshot does not erase server_timeout; a refreshed non-empty offer list does not either.
b.applyBusMission({ ...offersSnapshot, error: null })
assert.equal(b.busError.value.code, 'server_timeout')
assert.equal(b.busOffers.value.length, 5)
const changedOffers = offersSnapshot.offers.map((offer, i) => (i === 0 ? { ...offer, offer_id: 'o1-new' } : offer))
b.applyBusMission({ ...offersSnapshot, offers: changedOffers, error: null })
assert.equal(b.busOffers.value[0].offer_id, 'o1-new')
assert.equal(b.busActive.value, false)
assert.equal(b.busResult.value, null)
assert.equal(b.busError.value.code, 'server_timeout')
// A confirmed result clears the accept timeout.
b.applyBusMission({
  available: true, active: false, offers: [], result: { trip_id: 't-acc', line_no: 24, reason: 'completed' },
  continuation: null, error: null,
})
assert.equal(b.busError.value, null)
assert.ok(b.busResult.value)

// Continue stays busy while continuation is unchanged; clears when id changes or active.
b.applyBusMission({
  available: true, active: false, offers: [], result: null,
  continuation: { offer_id: 'o2', line_no: 24, kind: 'linear', reverse: true, direction: 'Аэропорт', terminal: 'Вокзал', fare: 510, seconds_left: 10 },
  error: null,
})
b.continueShift()
assert.equal(commands.at(-1), "ke_bus_continue('o2')")
assert.equal(b.busAcceptBusy.value, true)
b.applyBusMission({
  available: true, active: false, offers: [], result: null,
  continuation: { offer_id: 'o2', line_no: 24, kind: 'linear', reverse: true, direction: 'Аэропорт', terminal: 'Вокзал', fare: 510, seconds_left: 8 },
  error: null,
})
assert.equal(b.busAcceptBusy.value, true)
b.applyBusMission({
  available: true, active: false, offers: [], result: null,
  continuation: { offer_id: 'o3', line_no: 24, kind: 'linear', reverse: true, direction: 'Аэропорт', terminal: 'Вокзал', fare: 510, seconds_left: 9 },
  error: null,
})
assert.equal(b.busAcceptBusy.value, false)
assert.equal(timers.length, 0)
// Continue timeout.
b.applyBusMission({
  available: true, active: false, offers: [], result: null,
  continuation: { offer_id: 'o4', line_no: 24, kind: 'linear', reverse: true, direction: 'Аэропорт', terminal: 'Вокзал', fare: 510, seconds_left: 10 },
  error: null,
})
b.continueShift()
fireTimer()
assert.equal(b.busAcceptBusy.value, false)
assert.equal(b.busError.value.code, 'server_timeout')
// Same continuation snapshot keeps timeout; changed continuation confirms and clears.
b.applyBusMission({
  available: true, active: false, offers: [], result: null,
  continuation: { offer_id: 'o4', line_no: 24, kind: 'linear', reverse: true, direction: 'Аэропорт', terminal: 'Вокзал', fare: 510, seconds_left: 9 },
  error: null,
})
assert.equal(b.busError.value.code, 'server_timeout')
b.applyBusMission({
  available: true, active: false, offers: [], result: null,
  continuation: { offer_id: 'o5', line_no: 24, kind: 'linear', reverse: true, direction: 'Аэропорт', terminal: 'Вокзал', fare: 510, seconds_left: 9 },
  error: null,
})
assert.equal(b.busError.value, null)

// Decline clears when continuation changes/disappears and on timeout.
b.applyBusMission({
  available: true, active: false, offers: [], result: null,
  continuation: { offer_id: 'o5', line_no: 24, kind: 'linear', reverse: true, direction: 'Аэропорт', terminal: 'Вокзал', fare: 510, seconds_left: 10 },
  error: null,
})
b.declineShift()
assert.equal(commands.at(-1), "ke_bus_decline('o5')")
assert.equal(b.busCancelBusy.value, true)
b.applyBusMission({
  available: true, active: false, offers: [], result: null,
  continuation: { offer_id: 'o5', line_no: 24, kind: 'linear', reverse: true, direction: 'Аэропорт', terminal: 'Вокзал', fare: 510, seconds_left: 6 },
  error: null,
})
assert.equal(b.busCancelBusy.value, true)
b.applyBusMission(idleSnapshot())
assert.equal(b.busCancelBusy.value, false)
assert.equal(timers.length, 0)
b.applyBusMission({
  available: true, active: false, offers: [], result: null,
  continuation: { offer_id: 'o6', line_no: 24, kind: 'linear', reverse: true, direction: 'Аэропорт', terminal: 'Вокзал', fare: 510, seconds_left: 10 },
  error: null,
})
b.declineShift()
fireTimer()
assert.equal(b.busCancelBusy.value, false)
assert.equal(b.busError.value.code, 'server_timeout')
// Same continuation keeps decline timeout; changed continuation clears it.
b.applyBusMission({
  available: true, active: false, offers: [], result: null,
  continuation: { offer_id: 'o6', line_no: 24, kind: 'linear', reverse: true, direction: 'Аэропорт', terminal: 'Вокзал', fare: 510, seconds_left: 9 },
  error: null,
})
assert.equal(b.busError.value.code, 'server_timeout')
b.applyBusMission({
  available: true, active: false, offers: [], result: null,
  continuation: { offer_id: 'o7', line_no: 24, kind: 'linear', reverse: true, direction: 'Аэропорт', terminal: 'Вокзал', fare: 510, seconds_left: 9 },
  error: null,
})
assert.equal(b.busError.value, null)

// Cancel active trip clears when active drops; periodic active snapshots keep busy.
b.applyBusMission(activeSnapshot)
b.cancelBus()
assert.equal(commands.at(-1), 'ke_bus_cancel()')
assert.equal(b.busCancelBusy.value, true)
b.applyBusMission({ ...activeSnapshot, distance_next_m: 100 })
assert.equal(b.busCancelBusy.value, true)
b.applyBusMission({ ...activeSnapshot, active: false, route: null, offers: [], result: null, continuation: null, error: null })
assert.equal(b.busCancelBusy.value, false)
assert.equal(timers.length, 0)
// Cancel timeout keeps server_timeout on the same active snapshot until active drops.
b.applyBusMission(activeSnapshot)
b.cancelBus()
fireTimer()
assert.equal(b.busCancelBusy.value, false)
assert.equal(b.busError.value.code, 'server_timeout')
b.applyBusMission({ ...activeSnapshot, distance_next_m: 250, timer: { kind: 'trip', left: 60, limit: 120 } })
assert.equal(b.busError.value.code, 'server_timeout')
assert.equal(b.busActive.value, true)
b.applyBusMission({ ...activeSnapshot, active: false, route: null, offers: [], result: null, continuation: null, error: null })
assert.equal(b.busError.value, null)
assert.equal(b.busActive.value, false)
// Bus cancel refused by race/duel shows localized error, drops active state and clears on start.
for (const [code, ru, en] of [['race_active', 'Автобус недоступен во время заезда', 'Bus work is unavailable during a race'],
  ['duel_active', 'Автобус недоступен во время дуэли', 'Bus work is unavailable during a duel']]) {
  b.applyBusMission(activeSnapshot)
  b.cancelBus()
  b.applyBusMission({ ...idleSnapshot(), error: { code, detail: 'server_state' } })
  assert.equal(b.busActive.value, false, code)
  assert.equal(b.busRoute.value, null, code)
  assert.deepEqual(b.busOffers.value, [], code)
  assert.equal(b.busResult.value, null, code)
  assert.equal(b.busCancelBusy.value, false, code)
  assert.equal(b.busError.value.code, code)
  lang = 'ru'
  assert.equal(b.busErrorLabel.value, ru)
  lang = 'en'
  assert.equal(b.busErrorLabel.value, en)
  assert.ok(!b.busErrorLabel.value.includes('server_state'))
  commands.length = 0
  b.startBus()
  assert.equal(b.busError.value, null, code)
  assert.equal(commands.at(-1), 'ke_bus_start()')
  b.clearBusUi()
  assert.equal(timers.length, 0)
}
// Cancel from offers/browsing waits for idle confirmation.
b.applyBusMission({ ...offersSnapshot, error: null })
b.declineBusOffer()
assert.equal(commands.at(-1), 'ke_bus_cancel()')
assert.equal(b.busCancelBusy.value, true)
b.applyBusMission({ ...offersSnapshot })
assert.equal(b.busCancelBusy.value, true)
b.applyBusMission(idleSnapshot())
assert.equal(b.busCancelBusy.value, false)

// End shift calls ke_bus_end_shift (not decline) and waits for idle or error.
b.applyBusMission({
  available: true, active: false, offers: [], result: { trip_id: 't9', line_no: 24, reason: 'completed', stops_total: 5, stops_done: 5 },
  continuation: null, error: null,
})
b.endShift()
assert.equal(commands.at(-1), 'ke_bus_end_shift()')
assert.equal(b.busCancelBusy.value, true)
b.applyBusMission({
  available: true, active: false, offers: [], result: { trip_id: 't9', line_no: 24, reason: 'completed', stops_total: 5, stops_done: 5 },
  continuation: null, error: null, timer: { kind: 'none', left: 0, limit: 0 },
})
assert.equal(b.busCancelBusy.value, true)
b.applyBusMission(idleSnapshot())
assert.equal(b.busCancelBusy.value, false)
assert.equal(timers.length, 0)
// End shift timeout.
b.applyBusMission({
  available: true, active: false, offers: [], result: { trip_id: 't9', line_no: 24, reason: 'completed' },
  continuation: null, error: null,
})
b.endShift()
fireTimer()
assert.equal(b.busCancelBusy.value, false)
assert.equal(b.busError.value.code, 'server_timeout')
// Same result snapshot keeps endShift timeout; idle transition clears it.
b.applyBusMission({
  available: true, active: false, offers: [], result: { trip_id: 't9', line_no: 24, reason: 'completed', stops_total: 5, stops_done: 5 },
  continuation: null, error: null,
})
assert.equal(b.busError.value.code, 'server_timeout')
b.applyBusMission(idleSnapshot())
assert.equal(b.busError.value, null)
// Error snapshot confirms pending actions.
b.applyBusMission({ ...offersSnapshot, error: null })
b.acceptBusOffer(b.busOfferItems.value[0])
b.applyBusMission({ available: true, error: { code: 'offer_invalid', detail: 'not_found' } })
assert.equal(b.busAcceptBusy.value, false)
assert.equal(b.busError.value.code, 'offer_invalid')
assert.equal(b.busErrorLabel.value, 'The offer is no longer available')
assert.equal(timers.length, 0)

// Module flag disables actions; clearBusUi wipes all state and timers.
b.applyBusMission({ ...offersSnapshot, error: null })
b.acceptBusOffer(b.busOfferItems.value[0])
assert.equal(b.busAcceptBusy.value, true)
b.clearBusUi()
assert.equal(timers.length, 0)
modulesMissions.value = false
const beforeDisabled = commands.length
b.startBus()
b.cancelBus()
b.endShift()
assert.equal(commands.length, beforeDisabled)
modulesMissions.value = true
b.applyBusMission(activeSnapshot)
b.clearBusUi()
assert.equal(b.busActive.value, false)
assert.equal(b.busRoute.value, null)
assert.deepEqual(b.busOffers.value, [])
assert.equal(b.busResult.value, null)
assert.equal(b.busContinuation.value, null)
assert.equal(b.busError.value, null)
assert.equal(b.busBrowsing.value, false)
assert.deepEqual(b.busTimer.value, { kind: 'none', left: 0, limit: 0 })
for (const flag of ['busBusy', 'busAcceptBusy', 'busCancelBusy']) {
  assert.equal(b[flag].value, false, flag)
}
globalThis.setTimeout = savedSetTimeout
globalThis.clearTimeout = savedClearTimeout
""", encoding='utf-8')
            result = subprocess.run(['node', str(root / 'run.js')], capture_output=True,
                                    encoding='utf-8', timeout=20)
            self.assertEqual(0, result.returncode, result.stderr + result.stdout)

    def test_bus_script_wiring_and_bridge_calls(self):
        for marker in (
            "import { createBus } from './hud/bus.js'",
            'const bus = createBus(core)',
            "events.on('KunetskaMissionBus', applyBusMission)",
            "events.off('KunetskaMissionBus', applyBusMission)",
            'applyBusMission, clearBusUi, startBus, acceptBusOffer',
            "watch(() => busResult.value?.trip_id || ''",
            'const busPriority = computed(',
            'function startBusWork()',
            'clearMissionUi()',
            'focusIfLost(',
            'nextTick(',
        ):
            with self.subTest(script=marker):
                self.assertIn(marker, self.script)
        self.assertNotIn('watch(busResult,', self.script)
        self.assertIn('const busPriority = computed(() => busActive.value || busOffers.value.length > 0', self.script)
        start_bus_fn = self.script[self.script.index('function startBusWork()'):self.script.index('function startBusWork()') + 220]
        self.assertIn('clearMissionUi()', start_bus_fn)
        self.assertIn('startBus()', start_bus_fn)
        for marker in (
            'export function createBus(core)',
            'busStopsView', 'busStopsWindowRows', 'busStopsWindowStart', 'busStopsHiddenAbove', 'busStopsHiddenBelow',
            'busTimerTitle', 'busTimerLabel', 'busTimerLow', 'busDistanceNextLabel', 'busDistanceEndLabel',
            'busOccupancyLabel', 'busPenaltyItems', 'busOfferItems', 'busResultLabel', 'busResultSummary',
            'busResultFailed', 'busResultCompleted', 'busContinueLabel', 'busErrorLabel', 'busHeading',
            'busTypeLabel', 'busPhaseLabel', 'ke_bus_start()', 'ke_bus_accept(', 'ke_bus_continue(',
            'ke_bus_decline(', 'ke_bus_cancel()', 'ke_bus_end_shift()', 'missed_stop',
            'formatOfferEta', 'ringTitle', 'linearPath', 'viaFromText',
            'busSnapshot', 'timeoutConfirmed', 'timeoutGuard', 'route_limit', 'late_pickup',
        ):
            with self.subTest(bus=marker):
                self.assertIn(marker, self.bus_source)
        start = self.script.index('function applyModules(payload)')
        end = self.script.index('const toggleGroups', start)
        self.assertIn('clearBusUi()', self.script[start:end])

    def test_bus_template_markup_and_accessibility(self):
        for marker in (
            'class="km-active km-bus"', 'class="km-title km-bus-title"', 'class="km-bus-badges"',
            'class="km-bus-badge km-bus-badge--approx"', 'class="km-sat"', 'class="km-stars"',
            'class="km-stops"', 'class="km-stops-window"', 'class="km-stops-track"',
            'class="km-stop km-stop--start"', 'class="km-stop km-stop--finish"',
            'class="km-stop-node"', 'class="km-stop-name"', 'class="km-stop-meta"',
            'km-stops-window--above', 'km-stops-window--below',
            ":style=\"{ '--km-active': String(busStopsWindowCenter) }\"",
            ':aria-current="s.ariaCurrent || undefined"',
            ':aria-current="busStopsPinnedStart.ariaCurrent || undefined"',
            'class="km-prompt" role="status" aria-live="polite"',
            'class="km-active km-bus km-bus-result"',
            'class="km-body" role="status" aria-live="polite"',
            ':class="{ \'km-bus-result--fail\': busResultFailed }"',
            'class="km-continue"', 'class="km-continue-title"',
            'class="km-continue-route"', 'class="km-continue-timer"',
            'class="km-btn km-btn--primary"', 'class="km-btn"',
            "t('Продолжить смену', 'Continue shift')",
            "t('Завершить смену', 'End shift')",
            "t('Отменить рейс', 'Cancel trip')",
            "t('Поиск маршрута…', 'Searching for a route…')",
            "t('Следующая', 'Next stop')", "t('В салоне', 'Onboard')",
            'role="timer"', 'role="list"', 'role="listitem"',
            'class="km-action-error" role="status">{{ busErrorLabel }}',
            'v-if="busError && !missionActive && !missionBrowsing && !missionResultLabel && !missionResultSummary"',
            'class="kl-work-tile kl-work-tile--bus" :disabled="busBusy"',
            '@click="startBusWork"', '@click="cancelBus"', '@click="acceptBusOffer(offer)"',
            '@click="declineBusOffer()"', '@click="continueShift"', '@click="endShift"',
            'modulesMissions && (busResult || busContinuation || busOffers.length > 0',
            '{{ busStopIndex + 1 }}/{{ busStopsTotal }}',
            ':aria-label="offer.ariaLabel"',
        ):
            with self.subTest(template=marker):
                self.assertIn(marker, self.template)
        self.assertNotIn('@click="declineShift"', self.template)
        self.assertNotIn('v-if="busStopsWindowRows.length" class="km-stops-window"', self.template)
        # Bus state (active/offers/result/continuation/error/browsing) outranks stale taxi result.
        bus_branch = self.template[self.template.index('<template v-else-if="modulesMissions && (busResult || busContinuation'):]
        bus_branch = bus_branch[:bus_branch.index('<template v-else>')]
        self.assertNotIn('missionResultLabel', bus_branch)
        self.assertIn('!!busError.value && !missionActive.value && !missionBrowsing.value && !missionResultLabel.value && !missionResultSummary.value', self.script)
        self.assertIn('<template v-if="!busPriority">', self.template)
        priority_pos = self.template.index('<template v-if="!busPriority">')
        result_pos = self.template.index('<p v-if="missionResultLabel || missionResultSummary"')
        hint_pos = self.template.index("t('Выберите тип заказа', 'Choose an order type')")
        self.assertLess(priority_pos, result_pos)
        self.assertLess(result_pos, hint_pos)
        self.assertIn('<template v-if="!busPriority">', self.template[:self.template.index('<p v-if="missionResultLabel || missionResultSummary"')])
        # Bus error paragraph is outside content branches and yields to a solo result/offers.
        err_line = 'v-if="busError && !missionActive && !missionBrowsing && !missionResultLabel && !missionResultSummary"'
        self.assertIn(err_line, self.template)
        self.assertNotIn('offersOpen', err_line)
        self.assertNotIn('offersList', err_line)
        self.assertNotIn('busOffers', err_line)
        err_pos = self.template.index(err_line)
        content_pos = self.template.index('<div class="kl-work-content">')
        bus_offers_pos = self.template.index('<section v-else-if="busOffers.length > 0"')
        self.assertLess(err_pos, content_pos)
        self.assertLess(content_pos, bus_offers_pos)
        # The continuation End shift button calls endShift, not declineShift.
        continue_start = self.template.index('class="km-continue-actions"')
        continue_block = self.template[continue_start:self.template.index('</div>', continue_start)]
        self.assertIn('@click="continueShift"', continue_block)
        self.assertIn('@click="endShift"', continue_block)
        self.assertNotIn('declineShift', continue_block)
        # Taxi/delivery markup and ordering remain intact.
        for marker in (
            '<template v-if="modulesMissions && offersOpen && offersList.length > 0">',
            '<template v-else-if="modulesMissions && missionActive">',
            '<div v-if="modulesMissions && workActionsVisible" class="kl-work-actions">',
            '<p v-if="missionActionError" class="km-action-error" role="status">',
            'class="km-radio"', "startMission('taxi')", "startMission('delivery')",
            'class="kl-work-tile kl-work-tile--taxi"', 'class="kl-work-tile kl-work-tile--delivery"',
        ):
            with self.subTest(taxi=marker):
                self.assertIn(marker, self.template)
        taxi_pos = self.template.index('<template v-if="modulesMissions && offersOpen && offersList.length > 0">')
        bus_pos = self.template.index('<template v-else-if="modulesMissions && (busResult || busContinuation')
        self.assertLess(taxi_pos, bus_pos)
        radio_start = self.template.index('class="km-radio"')
        radio_end = self.template.index('<p v-if="missionActionError"', radio_start)
        radio_block = self.template[radio_start:radio_end]
        self.assertNotIn('bus', radio_block)

    def test_bus_styles_are_flat_accessible_and_scoped(self):
        style = self.style
        for marker in (
            '.km-bus', '.km-bus-title', '.km-bus-badges', '.km-stops', '.km-stops-window',
            '.km-stops-track', '.km-stop', '.km-stop-node', '.km-stop-name', '.km-stop-meta',
            '.km-stop--start', '.km-stop--finish', '.km-stop--active', '.km-stop--next',
            '.km-stop--done', '.km-stop--passed', '.km-stop--missed',
            '.km-stops-window--above', '.km-stops-window--below',
            '.km-bus-result', '.km-bus-result--fail', '.km-dot--fail', '.km-dot--ok',
            '.km-continue', '--km-row-h', '--km-rows: 3', '--km-center: 1', '--km-active',
            '.km-btn:focus-visible',
            'outline: 2px solid #ffa64d;', '.km-bus .km-cancel:focus-visible',
            '.km-bus-offers .km-cancel:focus-visible', 'outline-offset: -2px;',
            'transition: none !important;', '@media (prefers-reduced-motion: reduce)',
            '@media (pointer: coarse)', '.km-bus .km-cancel',
            '.kl-compact .km-bus', '.kl-root.kl-zoom-120 .km-bus',
            '#ff6600', '#ffa64d', '#5fd68a', '#ff9a9a',
        ):
            with self.subTest(style=marker):
                self.assertIn(marker, style)
        for forbidden in ('backdrop-filter', 'filter:', 'linear-gradient', 'box-shadow'):
            with self.subTest(css=forbidden):
                self.assertNotIn(forbidden, style)
        # The stop window always reserves 3 rows and is never auto-sized.
        self.assertNotIn('.km-stops-window--all', style)
        win = style[style.index('.km-stops-window {'):style.index('}', style.index('.km-stops-window {')) + 1]
        self.assertIn('height: calc(var(--km-rows) * var(--km-row-h));', win)
        self.assertIn('overflow: hidden;', win)
        # Rows are sliced in JS; the track must not translate and clip edge rows.
        self.assertNotIn('transform: translateY(calc(', style)
        track = style[style.index('.km-stops-track {'):style.index('}', style.index('.km-stops-track {')) + 1]
        self.assertIn('display: flex;', track)
        self.assertNotIn('transform:', track)
        # Focus outlines inside overflow cards stay inset.
        focus_start = style.index('.km-btn:focus-visible, .km-bus .km-cancel:focus-visible, .km-bus-offers .km-cancel:focus-visible {')
        focus_block = style[focus_start:style.index('}', focus_start) + 1]
        self.assertIn('outline-offset: -2px;', focus_block)
        sizes = [float(m.group(1)) for m in re.finditer(r'font-size\s*:\s*([0-9.]+)rem', style)]
        self.assertTrue(sizes)
        self.assertGreaterEqual(min(sizes), 0.7)
        coarse = style[style.index('@media (pointer: coarse)'):]
        self.assertIn('.km-bus-offers .km-cancel', coarse)
        coarse_bus = coarse[coarse.index('.km-bus-offer,'):]
        self.assertIn('min-height: 44px;', coarse_bus)

    def test_work_screen_auto_height_without_inner_scroll(self):
        self.assertIn('class="kl-root"', self.template)
        self.assertIn("'kl-work': hudScreen === 'work'", self.template)
        style = self.style
        root = style[style.index('.kl-root {'):style.index('}', style.index('.kl-root {')) + 1]
        self.assertIn('height: 100%;', root)
        work_root = style[style.index('.kl-root.kl-work {'):style.index('}', style.index('.kl-root.kl-work {')) + 1]
        self.assertIn('height: auto;', work_root)
        self.assertIn('overflow: visible;', work_root)
        self.assertIn('.kl-root.kl-work.kl-zoom-120 { height: auto; }', style)
        self.assertIn('.kl-root.kl-work .kl-work-content, .kl-root.kl-work .kl-work-idle { flex: 0 0 auto; }', style)
        work_screen = style[style.index('.kl-screen--work {'):style.index('}', style.index('.kl-screen--work {')) + 1]
        self.assertIn('gap: 0.4rem;', work_screen)
        self.assertIn('overflow: visible;', work_screen)
        self.assertNotIn('overflow-y: auto', work_screen)
        for selector in ('.kl-table {', '.kr-table {', '.krm-list {', '.kcp-panel {', '.kcp-list { display: grid; grid-template-columns: repeat(3'):
            block = style[style.index(selector):style.index('}', style.index(selector)) + 1]
            self.assertIn('overflow-y: auto;', block, selector)

    def test_profile_button_disabled_outside_work_idle(self):
        self.assertIn(
            ':disabled="missionActive || (offersOpen && offersList.length > 0) || busViewKey !== \'idle\' || busBusy"',
            self.template)
        self.assertIn('@click="profileOpen ? closeProfile() : requestProfile()"', self.template)
        # Profile panel only shows in the idle branch; bus views and the profile stay mutually exclusive.
        self.assertIn('<div v-if="!(modulesMissions && profileOpen)" class="kl-work-idle">', self.template)
        self.assertIn('<section v-show="modulesMissions && profileOpen" id="km-profile-panel"', self.template)

    def test_bus_budgets(self):
        self.assertLessEqual(len(self.assets.app_vue.splitlines()), HUD_BUDGETS['app_vue'])
        self.assertLessEqual(len(self.assets.template.splitlines()), HUD_BUDGETS['template'])
        self.assertLessEqual(len(self.assets.style.splitlines()), HUD_BUDGETS['style'])
        self.assertLessEqual(len(self.bus_source.splitlines()), HUD_BUDGETS['module'])
        total = sum(len(path.read_text(encoding='utf-8').splitlines())
                    for path in (HUD_DIR / 'hud').glob('*.js'))
        self.assertLessEqual(total, HUD_BUDGETS['hud_js_total'])
        self.assertEqual(3000, HUD_BUDGETS['style'])


if __name__ == '__main__':
    unittest.main()
