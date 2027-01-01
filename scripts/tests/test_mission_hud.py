"""Solo mission HUD (Beam.Taxi / Beam.Delivery) behaviour and design checks."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.hud_assets import HUD_BUDGETS, HUD_DIR, hud_assets


class MissionHudTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.assets = hud_assets()
        cls.vue = cls.assets.vue
        cls.template = cls.assets.template
        cls.script = cls.assets.script
        cls.style = cls.assets.style
        cls.missions_source = (HUD_DIR / 'hud' / 'missions.js').read_text(encoding='utf-8')

    @unittest.skipUnless(shutil.which('node'), 'node is required')
    def test_missions_module_behaviour_in_node(self):
        with tempfile.TemporaryDirectory(prefix='ke-missions-') as tmp:
            root = Path(tmp)
            (root / 'package.json').write_text('{"type":"module"}', encoding='utf-8')
            (root / 'bridge.js').write_text("""
                export const ref = value => ({ value })
                export const computed = fn => ({ get value() { return fn() } })
            """, encoding='utf-8')
            (root / 'missions.js').write_text(
                self.missions_source.replace("from 'vue'", "from './bridge.js'"),
                encoding='utf-8')
            (root / 'run.js').write_text(r"""
import assert from 'node:assert/strict'
import { createMissions } from './missions.js'

const commands = []
let lang = 'en'
const core = {
  engineLua: (cmd) => commands.push(cmd),
  toNumber: (value, fallback = 0) => {
    const n = Number(value)
    return Number.isFinite(n) ? n : fallback
  },
  t: (ru, en) => (lang === 'ru' ? ru : en),
}
const m = createMissions(core)

// Active taxi mission: heading, passenger label, distance, timer and stable fare.
m.applyMission({
  active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup',
  passenger: 'Ivan', stars: 4, score: 10, distance_to_target: 250,
  route_distance: 1200, eta: 300, fare_estimate: 456, urgent: true,
  timer_kind: 'wait', timer_left: 42,
})
assert.equal(m.missionActive.value, true)
assert.equal(m.missionHeading.value, 'Taxi · Economy')
assert.equal(m.passengerLabel.value, 'Passenger')
assert.equal(m.distanceLabel.value, '250 m')
assert.equal(m.stageLabel.value, 'To passenger')
assert.equal(m.estimatedFare.value, 456)
assert.equal(m.fareAvailable.value, true)
assert.equal(m.missionUrgent.value, true)
assert.equal(m.timerTitle.value, 'Arrival time')
assert.equal(m.timerLabel.value, '0:42')
// Old payloads without weight_kg/wait_bonus stay clean.
assert.equal(m.missionWeightKg.value, 0)
assert.equal(m.missionWaitBonus.value, 0)
// The fare stays fixed while approaching the target.
m.applyMission({
  active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup',
  distance_to_target: 40, route_distance: 1200, eta: 300, fare_estimate: 456,
  timer_kind: 'wait', timer_left: 12,
})
assert.equal(m.estimatedFare.value, 456)
assert.equal(m.timerLabel.value, '0:12')
m.applyMission({
  active: true, format: 'taxi', tariff: 'econom', stage: 'to_dropoff',
  distance_to_target: 400, route_distance: 1200, fare_estimate: 456,
  timer_kind: 'trip', timer_left: 55,
})
assert.equal(m.timerTitle.value, 'Transport time')
assert.equal(m.timerLabel.value, '0:55')
lang = 'ru'
assert.equal(m.timerTitle.value, 'Время на перевозку')
lang = 'en'
// Unloading has no trip timer; without a load timer nothing is shown.
m.applyMission({
  active: true, format: 'taxi', tariff: 'econom', stage: 'unloading',
  prompt: 'wait_loading', route_distance: 1200, fare_estimate: 456,
  timer_kind: '', timer_left: 0,
})
assert.equal(m.timerTitle.value, '')
m.applyMission({
  active: true, format: 'taxi', tariff: 'econom', stage: 'loading',
  prompt: 'wait_loading', route_distance: 1200, fare_estimate: 456,
  timer_kind: 'load', timer_left: 25,
})
assert.equal(m.stageLabel.value, 'Loading')
assert.equal(m.promptLabel.value, 'Passenger boarding…')
assert.equal(m.timerTitle.value, 'Loading')
assert.equal(m.timerLabel.value, '0:25')
lang = 'ru'
assert.equal(m.timerTitle.value, 'Погрузка/выгрузка')
assert.equal(m.stageLabel.value, 'Погрузка')
lang = 'en'
m.applyMission({
  active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup',
  timer_kind: 'wait', timer_left: 30,
})
lang = 'ru'
assert.equal(m.timerTitle.value, 'Время на прибытие')
lang = 'en'

// Grace timer, cargo weight and wait bonus payload fields.
m.applyMission({
  active: true, format: 'delivery', tariff: 'cargo', stage: 'to_pickup',
  weight_kg: '850', wait_bonus: 35, timer_kind: 'grace', timer_left: 20,
})
assert.equal(m.timerTitle.value, 'Grace period')
assert.equal(m.missionWeightKg.value, 850)
assert.equal(m.missionWaitBonus.value, 35)
lang = 'ru'
assert.equal(m.timerTitle.value, 'Льготное время')
lang = 'en'
m.applyMission({
  active: true, format: 'delivery', tariff: 'cargo', stage: 'to_pickup',
  weight_kg: -5, wait_bonus: 'bad',
})
assert.equal(m.missionWeightKg.value, 0)
assert.equal(m.missionWaitBonus.value, 0)
m.applyMission({
  active: true, format: 'delivery', tariff: 'cargo', stage: 'to_pickup',
  weight_kg: 600, wait_bonus: 15,
})
m.applyMission({ active: false, ended: true, reason: 'completed' })
assert.equal(m.missionWeightKg.value, 0)
assert.equal(m.missionWaitBonus.value, 0)

// Offers carry format/tariff, both points, ETA, fare, weight and urgency.
m.profileOpen.value = true
m.applyMissionOffers({
  format: 'delivery', tariff: 'cargo',
  offers: [
    { order_id: '101', passenger: 'Cargo A', pickup_label: 'Start', destination: 'End',
      distance: 1000, eta: 120, fare: 420, urgent: true, weight_kg: 1200,
      x: 1, y: 2, z: 3, dx: 4, dy: 5, dz: 6 },
    { passenger: 'Cargo B', distance: 1450 },
  ],
})
assert.equal(m.missionFormat.value, 'delivery')
assert.equal(m.missionTariff.value, 'cargo')
assert.equal(m.offersOpen.value, true)
assert.equal(m.profileOpen.value, false)
assert.equal(m.offersList.value.length, 2)
assert.equal(m.offersList.value[0].index, 1)
assert.equal(m.offersList.value[0].orderId, '101')
assert.equal(m.offersList.value[0].pickupLabel, 'Start')
assert.equal(m.offersList.value[0].destination, 'End')
assert.equal(m.offersList.value[0].eta, 120)
assert.equal(m.offersList.value[0].fare, 420)
assert.equal(m.offersList.value[0].urgent, true)
assert.equal(m.offersList.value[0].dx, 4)
assert.equal(m.offersList.value[0].distance, 1000)
assert.equal(m.offersList.value[0].weightKg, 1200)
assert.equal(m.offersList.value[1].urgent, false)
assert.equal(m.offersList.value[1].weightKg, 0)
assert.equal(m.missionWeightKg.value, 0)
assert.equal(m.missionWaitBonus.value, 0)
assert.equal(m.missionActive.value, false)
assert.equal(m.passengerLabel.value, 'Cargo')
assert.equal(m.missionHeading.value, 'Delivery · Cargo')
assert.equal(m.formatOfferDistance(1000), '1 km')
assert.equal(m.formatOfferDistance(2000), '2 km')
assert.equal(m.formatOfferDistance(1450), '1.5 km')
assert.equal(m.formatOfferDistance(999), '999 m')
assert.equal(m.formatOfferDistance(0), '0 m')
assert.equal(m.formatOfferEta(120), '2 min')
assert.equal(m.formatOfferEta(30), '30 s')
assert.equal(m.formatOfferEta(0), '')
lang = 'ru'
assert.equal(m.formatOfferDistance(1000), '1 км')
assert.equal(m.formatOfferDistance(0), '0 м')
assert.equal(m.formatOfferEta(120), '2 мин')
assert.equal(m.missionHeading.value, 'Доставка · Груз')
assert.equal(m.passengerLabel.value, 'Груз')
lang = 'en'

// Abandoned/ended/timeout missions clear offers and prompts.
m.applyMission({ active: false, abandoned: true })
assert.equal(m.missionActive.value, false)
assert.equal(m.offersOpen.value, false)
assert.deepEqual(m.offersList.value, [])
assert.equal(m.missionPrompt.value, '')
m.applyMissionOffers({ format: 'taxi', tariff: 'econom', offers: [{ passenger: 'A', distance: 10 }] })
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_dropoff', prompt: 'wait_loading' })
assert.equal(m.offersOpen.value, false)
assert.equal(m.missionPrompt.value, 'wait_loading')
m.applyMission({ active: false, ended: true })
assert.equal(m.missionPrompt.value, '')

// Abnormal completion reasons are shown; normal completion clears the notice.
m.applyMission({ active: false, ended: true, reason: 'passenger_left' })
assert.equal(m.missionResultLabel.value, 'Passenger left: the car is too damaged')
lang = 'ru'
assert.equal(m.missionResultLabel.value, 'Пассажир ушёл: машина слишком повреждена')
lang = 'en'
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup' })
assert.equal(m.missionResultLabel.value, '')
m.applyMission({ active: false, ended: true, reason: 'timeout' })
assert.equal(m.missionResultLabel.value, 'Time is up — order cancelled')
m.applyMission({ active: false, ended: true, reason: 'wait_timeout' })
assert.equal(m.missionResultLabel.value, 'Client gave up waiting — order cancelled')
m.applyMission({ active: false, ended: true, reason: 'load_timeout' })
assert.equal(m.missionResultLabel.value, 'Loading time expired')
lang = 'ru'
assert.equal(m.missionResultLabel.value, 'Время на погрузку/выгрузку истекло')
lang = 'en'
m.applyMission({ active: false, abandoned: true, reason: 'cargo_destroyed' })
assert.equal(m.missionResultLabel.value, 'Cargo was damaged')
// No-show abandonment shows its label, clears mission state and penalties.
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', penalties: 'damage:5' })
assert.equal(m.missionPenalties.value.length, 1)
m.applyMission({ active: false, abandoned: true, reason: 'no_show' })
assert.equal(m.missionResultLabel.value, 'Passenger no-show')
assert.equal(m.missionActive.value, false)
assert.deepEqual(m.missionPenalties.value, [])
assert.equal(m.offersOpen.value, false)
lang = 'ru'
assert.equal(m.missionResultLabel.value, 'Пассажир не явился')
lang = 'en'
m.applyMission({ active: false, ended: true, reason: 'completed' })
assert.equal(m.missionResultLabel.value, '')
m.applyMission({ active: false, abandoned: true, reason: 'weird' })
assert.equal(m.missionResultLabel.value, 'Order failed')
m.applyMission({ active: false, abandoned: true })
assert.equal(m.missionResultLabel.value, 'Order failed')
// Client cancellation during pickup: localized by tax/delivery format, reason only.
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', score: 12, stars: 3 })
m.applyMission({ active: false, abandoned: true, reason: 'client_cancel', browsing: false, format: 'taxi' })
assert.equal(m.missionActive.value, false)
assert.equal(m.missionBrowsing.value, false)
assert.equal(m.missionResultLabel.value, 'Passenger cancelled the order')
assert.equal(m.missionResultSummary.value, '')
assert.equal(m.missionResultRecorded.value, false)
lang = 'ru'
assert.equal(m.missionResultLabel.value, 'Пассажир отменил заказ')
lang = 'en'
m.applyMission({ active: true, format: 'delivery', tariff: 'cargo', stage: 'to_pickup' })
m.applyMission({ active: false, abandoned: true, reason: 'client_cancel', format: 'delivery' })
assert.equal(m.missionActive.value, false)
assert.equal(m.missionBrowsing.value, false)
assert.equal(m.missionResultLabel.value, 'Client cancelled the order')
assert.equal(m.missionResultSummary.value, '')
lang = 'ru'
assert.equal(m.missionResultLabel.value, 'Клиент отменил заказ')
lang = 'en'
m.applyMissionOffers({ format: 'taxi', tariff: 'econom', offers: [{ passenger: 'A', distance: 10 }] })
assert.equal(m.missionResultLabel.value, '')

// Unknown format is not labelled as delivery.
m.applyMission({ active: true, format: '', tariff: '', stage: 'to_pickup' })
assert.equal(m.missionHeading.value, '')
assert.equal(m.stageLabel.value, '')
assert.equal(m.promptLabel.value, '')
m.applyMission({ active: true, format: 'delivery', tariff: 'cargo', stage: 'to_pickup', prompt: 'wait_loading' })
assert.equal(m.promptLabel.value, 'Cargo loading…')
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'unloading', prompt: 'wait_loading' })
assert.equal(m.promptLabel.value, 'Passenger exiting…')

// Penalties are parsed from payload.penalties/penalties_list and localized;
// unknown tokens and malformed values stay safe.
m.applyMission({
  active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup',
  penalties: 'damage:5;harsh:0.5;late;wait;weird:7',
})
assert.deepEqual(m.missionPenalties.value, ['damage:5', 'harsh:0.5', 'late', 'wait', 'weird:7'])
assert.deepEqual(m.missionPenaltyItems.value,
  ['Damage: 5', 'Harsh driving: 0.5', 'Late', 'Waiting', 'weird:7'])
lang = 'ru'
assert.deepEqual(m.missionPenaltyItems.value,
  ['Урон: 5', 'Резкое вождение: 0.5', 'Опоздание', 'Ожидание', 'weird:7'])
lang = 'en'
assert.equal(m.formatPenaltyToken('damage:5'), 'Damage: 5')
assert.equal(m.formatPenaltyToken(''), '')
assert.equal(m.formatPenaltyToken(null), '')
assert.equal(m.formatPenaltyToken('unknown:x'), 'unknown:x')
m.applyMission({
  active: true, format: 'taxi', tariff: 'econom', stage: 'to_dropoff',
  penalties: 'late_pickup:10%;late_pickup:2;late_pickup',
})
assert.deepEqual(m.missionPenaltyItems.value,
  ['Late pickup: 10%', 'Late pickup: 2', 'Late pickup'])
lang = 'ru'
assert.deepEqual(m.missionPenaltyItems.value,
  ['Опоздание к подаче: 10%', 'Опоздание к подаче: 2', 'Опоздание к подаче'])
lang = 'en'
m.applyMission({
  active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup',
  penalties_list: ['damage:2', ' ; ', 'late:1'],
})
assert.deepEqual(m.missionPenaltyItems.value, ['Damage: 2', 'Late: 1'])
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', penalties: 'harsh:1' })
assert.deepEqual(m.missionPenalties.value, ['harsh:1'])
m.applyMission({ active: false, ended: true, reason: 'completed', penalties: 'damage:5' })
assert.deepEqual(m.missionPenalties.value, [])
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', penalties: 'damage:5' })
assert.equal(m.missionPenalties.value.length, 1)
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup' })
assert.deepEqual(m.missionPenalties.value, [])
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', penalties: 'damage:5' })
m.applyMissionOffers({ format: 'taxi', tariff: 'econom', offers: [{ passenger: 'A', distance: 10 }] })
assert.deepEqual(m.missionPenalties.value, [])
m.applyMissionOffers({ format: 'taxi', tariff: 'econom', offers: [] })

// Zero damage tokens from old/foreign payloads are filtered out in the HUD.
m.applyMission({
  active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup',
  penalties: 'damage:0;damage:2.19;damage:0.0;damage:0.00;damage:0.5;harsh',
})
assert.deepEqual(m.missionPenalties.value, ['damage:2.19', 'damage:0.5', 'harsh'])
assert.deepEqual(m.missionPenaltyItems.value, ['Damage: 2.69', 'Harsh driving'])
lang = 'ru'
assert.deepEqual(m.missionPenaltyItems.value, ['Урон: 2.69', 'Резкое вождение'])
lang = 'en'
assert.equal(m.missionPenaltyItems.value.includes('Damage: 0'), false)
assert.equal(m.missionPenalties.value.includes('damage:0'), false)
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', penalties: 'damage:0' })
assert.deepEqual(m.missionPenalties.value, [])
assert.deepEqual(m.missionPenaltyItems.value, [])
assert.equal(m.formatPenaltyToken('damage:0'), '')
assert.equal(m.formatPenaltyToken('damage:0.00'), '')
assert.equal(m.formatPenaltyToken('damage:0.02'), '')
assert.equal(m.formatPenaltyToken('damage:0.5'), '')
assert.equal(m.formatPenaltyToken('damage:0.99'), '')
assert.equal(m.formatPenaltyToken('damage:0.995'), '')
assert.equal(m.formatPenaltyToken('damage:1'), 'Damage: 1')
assert.equal(m.formatPenaltyToken('damage:0.9999999995'), 'Damage: 1')
assert.equal(m.formatPenaltyToken('damage:2.675'), 'Damage: 2.68')
assert.equal(m.formatPenaltyToken('damage:5'), 'Damage: 5')
assert.equal(m.formatPenaltyToken('damage:bad'), 'Damage: bad')
assert.equal(m.formatPenaltyToken('damage'), 'Damage')
// Damage below 1% is hidden entirely; sums reaching 1% are shown.
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', penalties: 'damage:0.5' })
assert.deepEqual(m.missionPenalties.value, ['damage:0.5'])
assert.deepEqual(m.missionPenaltyItems.value, [])
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', penalties: 'damage:0.995' })
assert.deepEqual(m.missionPenaltyItems.value, [])
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', penalties: 'damage:0.5;damage:0.496' })
assert.deepEqual(m.missionPenaltyItems.value, [])
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', penalties: 'damage:0.9999999995' })
assert.deepEqual(m.missionPenaltyItems.value, ['Damage: 1'])
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', penalties: 'damage:0.5;damage:0.5' })
assert.deepEqual(m.missionPenaltyItems.value, ['Damage: 1'])
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', penalties: 'damage:1.2;damage:0.5' })
assert.deepEqual(m.missionPenaltyItems.value, ['Damage: 1.7'])
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', penalties: 'damage:0.02;damage:0.5' })
assert.deepEqual(m.missionPenaltyItems.value, [])
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', penalties: 'damage:0.02;damage:1.2' })
assert.deepEqual(m.missionPenaltyItems.value, ['Damage: 1.22'])
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', penalties: 'damage:1;damage:0.5' })
assert.deepEqual(m.missionPenaltyItems.value, ['Damage: 1.5'])
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', penalties: 'damage:2.19;damage:0.5;harsh' })
assert.deepEqual(m.missionPenaltyItems.value, ['Damage: 2.69', 'Harsh driving'])
lang = 'ru'
assert.deepEqual(m.missionPenaltyItems.value, ['Урон: 2.69', 'Резкое вождение'])
lang = 'en'
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', penalties: 'damage:0.5;harsh;harsh' })
assert.deepEqual(m.missionPenaltyItems.value, ['Harsh driving: 2'])

// Penalty chips aggregate: damage sums, harsh counts, first-occurrence order.
m.applyMission({
  active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup',
  penalties: 'damage:2;damage:0.5;harsh;harsh;harsh',
})
assert.deepEqual(m.missionPenalties.value, ['damage:2', 'damage:0.5', 'harsh', 'harsh', 'harsh'])
assert.deepEqual(m.missionPenaltyItems.value, ['Damage: 2.5', 'Harsh driving: 3'])
lang = 'ru'
assert.deepEqual(m.missionPenaltyItems.value, ['Урон: 2.5', 'Резкое вождение: 3'])
lang = 'en'
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', penalties: 'harsh' })
assert.deepEqual(m.missionPenaltyItems.value, ['Harsh driving'])
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', penalties: 'harsh:2' })
assert.deepEqual(m.missionPenaltyItems.value, ['Harsh driving: 2'])
m.applyMission({
  active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup',
  penalties: 'harsh;damage:5;harsh;damage:1',
})
assert.deepEqual(m.missionPenaltyItems.value, ['Harsh driving: 2', 'Damage: 6'])
lang = 'ru'
assert.deepEqual(m.missionPenaltyItems.value, ['Резкое вождение: 2', 'Урон: 6'])
lang = 'en'
m.applyMission({
  active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup',
  penalties: 'damage:0.1;damage:0.2',
})
assert.deepEqual(m.missionPenaltyItems.value, [])
m.applyMission({
  active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup',
  penalties: 'damage:3.19;harsh:2',
})
assert.deepEqual(m.missionPenalties.value, ['damage:3.19', 'harsh:2'])
assert.deepEqual(m.missionPenaltyItems.value, ['Damage: 3.19', 'Harsh driving: 2'])
m.applyMission({
  active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup',
  penalties: 'damage:2;damage;damage:bad;damage:2',
})
assert.deepEqual(m.missionPenaltyItems.value, ['Damage: 4', 'Damage', 'Damage: bad'])
// Unified rounding and harsh counter rules match the panel.
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', penalties: 'damage:2.675' })
assert.deepEqual(m.missionPenaltyItems.value, ['Damage: 2.68'])
lang = 'ru'
assert.deepEqual(m.missionPenaltyItems.value, ['Урон: 2.68'])
lang = 'en'
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', penalties: 'damage:0.004' })
assert.deepEqual(m.missionPenaltyItems.value, [])
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', penalties: 'damage:0;damage:0.004' })
assert.deepEqual(m.missionPenaltyItems.value, [])
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', penalties: 'damage:0.004;damage:0.004' })
assert.deepEqual(m.missionPenaltyItems.value, [])
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', penalties: 'harsh:2.0;harsh' })
assert.deepEqual(m.missionPenaltyItems.value, ['Harsh driving: 3'])
lang = 'ru'
assert.deepEqual(m.missionPenaltyItems.value, ['Резкое вождение: 3'])
lang = 'en'
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', penalties: 'harsh:0.5;harsh' })
assert.deepEqual(m.missionPenaltyItems.value, ['Harsh driving: 0.5', 'Harsh driving'])
lang = 'ru'
assert.deepEqual(m.missionPenaltyItems.value, ['Резкое вождение: 0.5', 'Резкое вождение'])
lang = 'en'
// Mission result summary uses the same aggregation and relocalizes live.
m.applyMission({
  active: false, ended: true, reason: 'completed', score: 128, stars: 5,
  penalties: 'damage:2;damage:0.5;harsh;harsh',
})
assert.deepEqual(m.missionResultPenalties.value, ['damage:2', 'damage:0.5', 'harsh', 'harsh'])
assert.equal(m.missionResultSummary.value, '128 ₽ · 5★ · penalties: Damage: 2.5, Harsh driving: 2')
lang = 'ru'
assert.equal(m.missionResultSummary.value, '128 ₽ · 5★ · штрафы: Урон: 2.5, Резкое вождение: 2')
lang = 'en'
assert.equal(m.missionResultSummary.value, '128 ₽ · 5★ · penalties: Damage: 2.5, Harsh driving: 2')
m.applyMission({
  active: false, ended: true, reason: 'completed', score: 100, stars: 4,
  penalties: 'damage:0;damage:5;damage:0.00',
})
assert.deepEqual(m.missionResultPenalties.value, ['damage:5'])
assert.equal(m.missionResultSummary.value, '100 ₽ · 4★ · penalties: Damage: 5')
lang = 'ru'
assert.equal(m.missionResultSummary.value, '100 ₽ · 4★ · штрафы: Урон: 5')
lang = 'en'
m.applyMission({
  active: false, ended: true, reason: 'completed', score: 100, stars: 4,
  penalties: 'damage:0.02',
})
assert.equal(m.missionResultSummary.value, '100 ₽ · 4★')
m.applyMission({
  active: false, ended: true, reason: 'completed', score: 100, stars: 4,
  penalties: 'damage:0.5',
})
assert.equal(m.missionResultSummary.value, '100 ₽ · 4★')
m.applyMission({
  active: false, ended: true, reason: 'completed', score: 100, stars: 4,
  penalties: 'damage:0.995',
})
assert.equal(m.missionResultSummary.value, '100 ₽ · 4★')
m.applyMission({
  active: false, ended: true, reason: 'completed', score: 100, stars: 4,
  penalties: 'damage:0.5;damage:0.496',
})
assert.equal(m.missionResultSummary.value, '100 ₽ · 4★')

// Fare fallback uses the full route distance and stays stable while driving;
// a server fare_estimate always wins.
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', distance_to_target: 3000, route_distance: 3000 })
assert.equal(m.fareAvailable.value, true)
assert.equal(m.estimatedFare.value, 125)
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_dropoff', distance_to_target: 500, route_distance: 3000 })
assert.equal(m.estimatedFare.value, 125)
m.applyMission({ active: true, format: 'taxi', tariff: 'unknown', stage: 'to_dropoff', distance_to_target: 3000, route_distance: 3000 })
assert.equal(m.fareAvailable.value, false)
assert.equal(m.estimatedFare.value, 0)
m.applyMission({
  active: true, format: 'delivery', tariff: 'cargo', stage: 'to_pickup',
  distance_to_target: 1000, route_distance: 2000, fare_estimate: 777,
})
assert.equal(m.fareAvailable.value, true)
assert.equal(m.estimatedFare.value, 777)

// Profile data supports snake_case/camelCase and is cached without opening
// the panel on its own; only the user's click expands it.
m.applyMissionProfile({
  total: '4', score: '120.4', avg_stars: 4.86, best_streak: '3',
  failures: 1, tariff: 'econom',
})
assert.equal(m.profileOpen.value, false)
assert.equal(m.profileData.value.total, 4)
assert.equal(m.profileData.value.score, 120)
assert.equal(m.profileData.value.avgStars, 4.9)
assert.equal(m.profileData.value.bestStreak, 3)
assert.equal(m.profileData.value.failures, 1)
m.applyMissionProfile({ avgStars: 9, bestStreak: 2 })
assert.equal(m.profileData.value.avgStars, 5)
assert.equal(m.profileData.value.bestStreak, 2)
assert.equal(m.profileData.value.total, 0)
m.applyMissionProfile({ avgStars: -2 })
assert.equal(m.profileData.value.avgStars, 0)
m.applyMissionProfile({})
assert.equal(m.profileData.value.avgStars, 0)
assert.equal(m.profileData.value.bestStreak, 0)
assert.equal(m.profileData.value.total, 0)
assert.equal(m.profileData.value.window, 0)
assert.deepEqual(m.profileData.value.history, [])
assert.deepEqual(m.profileHistory.value, [])
assert.equal(m.profileData.value.acceptance_rate, 0)
assert.equal(m.profileData.value.cancellation_rate, 0)
assert.equal(m.profileData.value.priority, 50)
assert.equal(m.profileRatesLabel.value, 'Accepted 0% · Cancelled 0% · Priority 50')

// Profile rates and priority: fields 10-12, clamped and localized.
m.applyMissionProfile({
  total: 12, score: 300, avg_stars: 4.5, best_streak: 4, failures: 2,
  tariff: 'comfort', window: 25,
  acceptance_rate: '80', cancellation_rate: 5, priority: 90,
})
assert.equal(m.profileData.value.acceptance_rate, 80)
assert.equal(m.profileData.value.cancellation_rate, 5)
assert.equal(m.profileData.value.priority, 90)
assert.equal(m.profileRatesLabel.value, 'Accepted 80% · Cancelled 5% · Priority 90')
m.applyMissionProfile({ acceptance_rate: 80, cancellation_rate: 0, priority: 90 })
assert.equal(m.profileRatesLabel.value, 'Accepted 80% · Cancelled 0% · Priority 90')
lang = 'ru'
assert.equal(m.profileRatesLabel.value, 'Принятие 80% · Отмены 0% · Приоритет 90')
lang = 'en'
m.applyMissionProfile({ acceptance_rate: 'bad', cancellation_rate: -20, priority: 999 })
assert.equal(m.profileData.value.acceptance_rate, 0)
assert.equal(m.profileData.value.cancellation_rate, 0)
assert.equal(m.profileData.value.priority, 100)
assert.equal(m.profileRatesLabel.value, 'Accepted 0% · Cancelled 0% · Priority 100')
m.applyMissionProfile({ acceptanceRate: 70, cancellationRate: 10, priority: 60 })
assert.equal(m.profileData.value.acceptance_rate, 70)
assert.equal(m.profileData.value.cancellation_rate, 10)
assert.equal(m.profileData.value.priority, 60)
assert.equal(m.profileRatesLabel.value, 'Accepted 70% · Cancelled 10% · Priority 60')

// Profile window and recent history are parsed safely; broken entries are
// skipped, unknown reasons stay readable and localization works.
m.applyMissionProfile({
  total: 7, score: 500, avg_stars: 4.5, best_streak: 2, failures: 1, tariff: 'econom',
  window: '30',
  history: [
    { reason: 'completed', stars: 5, score: 120, ts: 1700000000 },
    { reason: 'timeout', stars: 2, score: 30, ts: 1700000100 },
    { reason: 'weird_reason', stars: 9, score: '15', ts: 5 },
    { reason: '', stars: 4, score: 10 },
    { reason: 'completed', stars: 'bad', score: 10 },
    null,
    { reason: 'cargo_destroyed', stars: 1, score: 0, ts: 'x' },
  ],
})
assert.equal(m.profileData.value.window, 30)
assert.equal(m.profileData.value.history.length, 4)
assert.equal(m.profileData.value.history[0].reason, 'completed')
assert.equal(m.profileData.value.history[0].stars, 5)
assert.equal(m.profileData.value.history[0].score, 120)
assert.equal(m.profileHistory.value.length, 4)
assert.equal(m.profileHistory.value[0].label, 'Completed')
assert.equal(m.profileHistory.value[1].label, 'Time is up — order cancelled')
assert.equal(m.profileHistory.value[2].label, 'weird_reason')
assert.equal(m.profileHistory.value[2].stars, 5)
assert.equal(m.profileHistory.value[2].score, 15)
assert.equal(m.profileHistory.value[3].label, 'Cargo was damaged')
lang = 'ru'
assert.equal(m.profileHistory.value[0].label, 'Выполнено')
assert.equal(m.profileHistory.value[1].label, 'Время вышло — заказ отменён')
assert.equal(m.profileHistory.value[3].label, 'Груз повреждён')
lang = 'en'
m.applyMissionProfile({
  window: 10,
  history: [
    { reason: 'legacy', stars: 3, score: 40, ts: 1 },
    { reason: 'other', stars: 4, score: 80, ts: 2 },
    { reason: 'load_timeout', stars: 1, score: 0, ts: 3 },
    { reason: 'weird_reason', stars: 2, score: 5, ts: 4 },
  ],
})
assert.equal(m.profileHistory.value[0].label, 'Older data')
assert.equal(m.profileHistory.value[1].label, 'Other')
assert.equal(m.profileHistory.value[2].label, 'Loading time expired')
assert.equal(m.profileHistory.value[3].label, 'weird_reason')
lang = 'ru'
assert.equal(m.profileHistory.value[0].label, 'Старые данные')
assert.equal(m.profileHistory.value[1].label, 'Другое')
assert.equal(m.profileHistory.value[2].label, 'Время на погрузку/выгрузку истекло')
lang = 'en'
m.applyMissionProfile({
  window: 10,
  history: [1, 2, 3, 4, 5, 6].map(n => ({ reason: 'completed', stars: 5, score: n, ts: n })),
})
assert.equal(m.profileData.value.window, 10)
assert.equal(m.profileHistory.value.length, 5)
assert.deepEqual(m.profileHistory.value.map(h => h.score), [1, 2, 3, 4, 5])
// Zero-star records are filtered from profile history; server avg stays as is.
m.applyMissionProfile({
  total: 12, score: 300, avg_stars: 4.2, best_streak: 4, failures: 2, tariff: 'econom',
  window: 25,
  history: [
    { reason: 'completed', stars: 5, score: 100, ts: 1 },
    { reason: 'abandoned', stars: 0, score: 0, ts: 2 },
    { reason: 'completed', stars: 4, score: 80, ts: 3 },
    { reason: 'legacy', stars: '0', score: 0, ts: 4 },
    { reason: 'completed', stars: -1, score: 5, ts: 5 },
  ],
})
assert.equal(m.profileData.value.avgStars, 4.2)
assert.equal(m.profileData.value.failures, 2)
assert.equal(m.profileData.value.history.length, 2)
assert.deepEqual(m.profileData.value.history.map(h => [h.stars, h.score]), [[5, 100], [4, 80]])
assert.equal(m.profileHistory.value.length, 2)
assert.equal(m.profileHistory.value[0].label, 'Completed')
assert.equal(m.profileHistory.value[0].stars, 5)
assert.equal(m.profileHistory.value[1].stars, 4)
assert.equal(m.profileHistory.value.some(h => h.stars <= 0), false)
m.profileData.value.history.unshift({ reason: 'completed', stars: 0, score: 50, ts: 0 })
assert.equal(m.profileHistory.value.length, 2)
assert.equal(m.profileHistory.value[0].stars, 5)
m.applyMissionProfile({ total: 2 })
assert.equal(m.profileData.value.window, 0)
assert.deepEqual(m.profileData.value.history, [])
assert.deepEqual(m.profileHistory.value, [])

// Busy guards stop double clicks and release on the next server event.
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup', penalties: 'damage:5' })
m.profileOpen.value = true
m.startMission('taxi')
assert.deepEqual(commands, ["ke_mission_start('taxi')"])
assert.equal(m.missionBusy.value, true)
assert.equal(m.pendingFormat.value, 'taxi')
assert.equal(m.profileOpen.value, false)
assert.deepEqual(m.missionPenalties.value, [])
m.startMission('delivery')
assert.equal(commands.length, 1)
m.applyMissionOffers({ format: 'taxi', tariff: 'econom', offers: [{ order_id: 7, passenger: 'A', distance: 100 }] })
assert.equal(m.missionBusy.value, false)
assert.equal(m.pendingFormat.value, '')
assert.equal(m.offersList.value[0].orderId, '7')
m.acceptOffer('7')
assert.equal(commands.at(-1), "ke_mission_accept('7')")
assert.equal(m.acceptBusy.value, true)
// Cards stay visible until the server confirms; a stale card click cannot send twice.
assert.equal(m.offersOpen.value, true)
m.acceptOffer('7')
assert.equal(commands.filter(c => c.startsWith('ke_mission_accept')).length, 1)
// Decline is ignored while an accept is pending.
m.declineOffers()
assert.equal(commands.some(c => c === 'ke_mission_cancel()'), false)
// A routine refresh that still contains our order keeps the accept lock.
m.applyMissionOffers({ format: 'taxi', tariff: 'econom', offers: [
  { order_id: 7, passenger: 'A', distance: 100 },
  { order_id: 8, passenger: 'B', distance: 200 },
] })
assert.equal(m.acceptBusy.value, true)
m.acceptOffer('7')
assert.equal(commands.filter(c => c.startsWith('ke_mission_accept')).length, 1)
// Once our order disappears (stale), the refreshed list unlocks the cards.
m.applyMissionOffers({ format: 'taxi', tariff: 'econom', offers: [
  { order_id: 8, passenger: 'B', distance: 200 },
] })
assert.equal(m.acceptBusy.value, false)
assert.equal(m.pendingAcceptId.value, '')
m.applyMissionOffers({ format: 'taxi', tariff: 'econom', offers: [
  { order_id: 7, passenger: 'A', distance: 100 },
] })
m.acceptOffer('7')
assert.equal(m.acceptBusy.value, true)
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup' })
assert.equal(m.acceptBusy.value, false)
assert.equal(m.offersOpen.value, false)
m.applyMissionOffers({ format: 'taxi', tariff: 'econom', offers: [{ order_id: '1', passenger: 'A', distance: 100 }] })
m.declineOffers()
// Decline sends the cancel but keeps offers clickable-blocked until the server answers.
assert.equal(m.offersOpen.value, true)
assert.equal(m.offersList.value.length, 1)
assert.equal(commands.at(-1), 'ke_mission_cancel()')
assert.equal(m.cancelBusy.value, true)
const acceptsBeforeCancel = commands.filter(c => c.startsWith('ke_mission_accept')).length
m.acceptOffer('1')
assert.equal(commands.filter(c => c.startsWith('ke_mission_accept')).length, acceptsBeforeCancel)
m.declineOffers()
m.cancelMission()
assert.equal(commands.filter(c => c === 'ke_mission_cancel()').length, 1)
m.applyMission({ active: false, abandoned: true })
assert.equal(m.cancelBusy.value, false)
assert.equal(m.offersOpen.value, false)
assert.deepEqual(m.offersList.value, [])
m.requestProfile()
assert.equal(commands.at(-1), 'ke_mission_profile()')
assert.equal(m.profileBusy.value, true)
assert.equal(m.profileOpen.value, true)
m.requestProfile()
assert.equal(commands.filter(c => c === 'ke_mission_profile()').length, 1)
m.closeProfile()
m.applyMissionProfile({ total: 1 })
assert.equal(m.profileBusy.value, false)
assert.equal(m.profileOpen.value, false)
assert.equal(m.profileData.value.total, 1)
m.profileOpen.value = true
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup' })
assert.equal(m.profileOpen.value, false)

// Action timeout: 4 s unlocks, sets localized error; new action/event clears it.
m.clearMissionUi()
const realSetTimeout = globalThis.setTimeout
const realClearTimeout = globalThis.clearTimeout
let timeoutFn = null
let timeoutMs = 0
globalThis.setTimeout = (fn, ms) => { timeoutFn = fn; timeoutMs = ms; return 123 }
globalThis.clearTimeout = () => {}
lang = 'en'
m.applyMissionOffers({ format: 'taxi', tariff: 'econom', offers: [{ order_id: '9', passenger: 'A', distance: 100 }] })
m.acceptOffer('9')
assert.equal(timeoutMs, 4000)
timeoutFn()
assert.equal(m.acceptBusy.value, false)
assert.equal(m.pendingAcceptId.value, '')
assert.equal(m.missionActionError.value, 'Server did not respond — try again')
// A server event clears the error.
m.applyMissionOffers({ format: 'taxi', tariff: 'econom', offers: [{ order_id: '9', passenger: 'A', distance: 100 }] })
assert.equal(m.missionActionError.value, '')
m.declineOffers()
timeoutFn()
assert.equal(m.cancelBusy.value, false)
assert.equal(m.missionActionError.value, 'Server did not respond — try again')
lang = 'ru'
m.startMission('taxi')
assert.equal(m.missionActionError.value, '')
timeoutFn()
assert.equal(m.missionBusy.value, false)
assert.equal(m.missionActionError.value, 'Сервер не ответил — повторите действие')
m.clearMissionUi()
assert.equal(m.missionActionError.value, '')
lang = 'en'
globalThis.setTimeout = realSetTimeout
globalThis.clearTimeout = realClearTimeout

// Browsing state and completed-trip summary.
m.clearMissionUi()
assert.equal(m.missionBrowsing.value, false)
m.startMission('taxi')
assert.equal(m.missionBrowsing.value, true)
m.applyMissionOffers({ format: 'taxi', tariff: 'econom', offers: [] })
assert.equal(m.missionBrowsing.value, true)
assert.equal(m.offersOpen.value, false)
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup' })
assert.equal(m.missionBrowsing.value, false)
m.applyMission({ active: false, ended: true, reason: 'completed', score: 128, stars: 5, penalties: 'damage:5;late:1' })
assert.equal(m.missionBrowsing.value, false)
assert.equal(m.missionResultScore.value, 128)
assert.equal(m.missionResultStars.value, 5)
assert.deepEqual(m.missionResultPenalties.value, ['damage:5', 'late:1'])
assert.equal(m.missionResultLabel.value, '')
assert.equal(m.missionResultSummary.value, '128 ₽ · 5★ · penalties: Damage: 5, Late: 1')
lang = 'ru'
assert.equal(m.missionResultSummary.value, '128 ₽ · 5★ · штрафы: Урон: 5, Опоздание: 1')
lang = 'en'
// New offers/start clear the previous result and resume browsing.
m.applyMissionOffers({ format: 'taxi', tariff: 'econom', offers: [] })
assert.equal(m.missionResultSummary.value, '')
assert.equal(m.missionBrowsing.value, true)
m.applyMission({ active: false, abandoned: true, reason: 'timeout' })
assert.equal(m.missionBrowsing.value, false)
assert.equal(m.missionResultSummary.value, '0 ₽ · 0★')
m.startMission('taxi')
assert.equal(m.missionBrowsing.value, true)
assert.equal(m.missionResultSummary.value, '')
m.applyMissionOffers({ format: 'taxi', tariff: 'econom', offers: [] })
m.applyMission({ active: false, ended: true, reason: 'failed', score: 0, stars: 0 })
assert.equal(m.missionResultSummary.value, '0 ₽ · 0★')
m.applyMissionOffers({ format: 'taxi', tariff: 'econom', offers: [] })
assert.equal(m.missionResultSummary.value, '')

// clearMissionUi wipes every mission surface and pending flag.
m.applyMission({
  active: true, format: 'taxi', tariff: 'econom', stage: 'to_dropoff',
  prompt: 'wait_loading', distance_to_target: 100, penalties: 'damage:5',
})
m.offersOpen.value = true
m.offersList.value = [{ index: 1, passenger: 'A', distance: 10 }]
m.profileOpen.value = true
m.startMission('delivery')
m.applyMission({
  active: true, format: 'delivery', tariff: 'cargo', stage: 'to_dropoff',
  penalties: 'damage:5', weight_kg: 500, wait_bonus: 20,
})
m.clearMissionUi()
assert.equal(m.missionWeightKg.value, 0)
assert.equal(m.missionWaitBonus.value, 0)
assert.equal(m.missionActive.value, false)
assert.equal(m.offersOpen.value, false)
assert.deepEqual(m.offersList.value, [])
assert.equal(m.missionPrompt.value, '')
assert.deepEqual(m.missionPenalties.value, [])
assert.equal(m.profileOpen.value, false)
assert.equal(m.pendingFormat.value, '')
assert.equal(m.missionBrowsing.value, false)
assert.equal(m.missionActionError.value, '')
assert.equal(m.missionResultSummary.value, '')
for (const flag of ['missionBusy', 'acceptBusy', 'cancelBusy', 'profileBusy']) {
  assert.equal(m[flag].value, false, flag)
}

// Start errors: localized, reset active/browsing/busy/offers, no trip result.
const errorLabels = {
  no_vehicle: ['Сядьте в автомобиль, чтобы начать работу', 'Get into a vehicle to start work'],
  no_model: ['Не удалось определить модель автомобиля', 'Could not determine the vehicle model'],
  class_unknown: ['Модель автомобиля не найдена в списке классов для миссий', 'The vehicle model is not listed in the mission class list'],
  duel_active: ['Соло-миссии недоступны во время дуэли', 'Solo missions are unavailable during a duel'],
  race_active: ['Соло-миссии недоступны во время заезда', 'Solo missions are unavailable during a race'],
  invalid_power: ['Некорректная мощность двигателя для миссии', 'Invalid engine power for the mission'],
  already_active: ['Миссия уже активна', 'A mission is already active'],
  no_position: ['Не удалось определить позицию автомобиля', 'Could not determine the vehicle position'],
  invalid_format: ['Неизвестный тип заказа', 'Unknown order type'],
  start_failed: ['Не удалось начать работу', 'Could not start work'],
}
for (const [code, [ru, en]] of Object.entries(errorLabels)) {
  lang = 'ru'
  m.applyMission({ active: false, failed: true, error_code: code, format: 'taxi' })
  assert.equal(m.missionActionError.value, ru, code)
  assert.equal(m.missionActive.value, false, code)
  assert.equal(m.missionResultLabel.value, '', code)
  assert.equal(m.missionResultSummary.value, '', code)
  lang = 'en'
  m.applyMission({ active: false, failed: true, error_code: code, format: 'taxi' })
  assert.equal(m.missionActionError.value, en, code)
}
// wrong_class depends on format; unknown/empty format uses the generic text.
lang = 'en'
m.applyMission({ active: false, failed: true, error_code: 'wrong_class', format: 'taxi' })
assert.equal(m.missionActionError.value, 'This vehicle is not allowed for taxi')
m.applyMission({ active: false, failed: true, error_code: 'wrong_class', format: 'delivery' })
assert.equal(m.missionActionError.value, 'This vehicle is not allowed for delivery')
m.applyMission({ active: false, failed: true, error_code: 'wrong_class', format: '' })
assert.equal(m.missionActionError.value, 'This vehicle is not allowed for this order')
m.applyMission({ active: false, failed: true, error_code: 'wrong_class' })
assert.equal(m.missionActionError.value, 'This vehicle is not allowed for this order')
lang = 'ru'
m.applyMission({ active: false, failed: true, error_code: 'wrong_class', format: 'taxi' })
assert.equal(m.missionActionError.value, 'Этот автомобиль не подходит для такси')
m.applyMission({ active: false, failed: true, error_code: 'wrong_class', format: 'delivery' })
assert.equal(m.missionActionError.value, 'Этот автомобиль не подходит для доставки')
m.applyMission({ active: false, failed: true, error_code: 'wrong_class', format: '' })
assert.equal(m.missionActionError.value, 'Этот автомобиль не подходит для выбранного заказа')
// Unknown code and payload.error fall back to start_failed.
lang = 'en'
m.applyMission({ active: false, failed: true, error_code: 'mystery' })
assert.equal(m.missionActionError.value, 'Could not start work')
m.applyMission({ active: false, error: 'no_vehicle' })
assert.equal(m.missionActionError.value, 'Get into a vehicle to start work')
m.applyMission({ active: false, error: true })
assert.equal(m.missionActionError.value, 'Could not start work')
// Empty/whitespace error_code with failed:true falls back to start_failed.
lang = 'en'
m.applyMission({ active: false, failed: true, error_code: '' })
assert.equal(m.missionActionError.value, 'Could not start work')
m.applyMission({ active: false, failed: true, error_code: '   ' })
assert.equal(m.missionActionError.value, 'Could not start work')
lang = 'ru'
assert.equal(m.missionActionError.value, 'Не удалось начать работу')
m.applyMission({ active: false, failed: true, error_code: '' })
assert.equal(m.missionActionError.value, 'Не удалось начать работу')
m.applyMission({ active: false, failed: true, error_code: '   ' })
assert.equal(m.missionActionError.value, 'Не удалось начать работу')
// Prototype keys are not treated as label entries.
for (const badKey of ['constructor', 'toString', '__proto__']) {
  lang = 'en'
  m.applyMission({ active: false, failed: true, error_code: badKey })
  assert.equal(m.missionActionError.value, 'Could not start work', badKey)
  lang = 'ru'
  assert.equal(m.missionActionError.value, 'Не удалось начать работу', badKey)
}
// Changing the language re-renders the stored error without a new server event.
lang = 'en'
m.applyMission({ active: false, failed: true, error_code: 'wrong_class', format: 'taxi' })
assert.equal(m.missionActionError.value, 'This vehicle is not allowed for taxi')
lang = 'ru'
assert.equal(m.missionActionError.value, 'Этот автомобиль не подходит для такси')
lang = 'en'
assert.equal(m.missionActionError.value, 'This vehicle is not allowed for taxi')

// Error event wipes active mission state, browsing, offers, busy locks and result.
m.clearMissionUi()
m.applyMission({
  active: true, format: 'delivery', tariff: 'cargo', stage: 'to_dropoff',
  passenger: 'Cargo A', destination: 'End', prompt: 'wait_loading',
  distance_to_target: 500, route_distance: 1200, fare_estimate: 456,
  eta: 120, urgent: true, timer_kind: 'load', timer_left: 30,
  weight_kg: 700, wait_bonus: 20, penalties: 'damage:5',
})
m.applyMissionOffers({ format: 'delivery', tariff: 'cargo', offers: [
  { order_id: '55', passenger: 'Cargo B', distance: 100 },
] })
m.acceptOffer('55')
m.startMission('delivery')
lang = 'en'
m.applyMission({ active: false, failed: true, error_code: 'wrong_class', format: 'delivery' })
assert.equal(m.missionActive.value, false)
assert.equal(m.missionFormat.value, 'delivery')
assert.equal(m.missionTariff.value, '')
assert.equal(m.missionStage.value, '')
assert.equal(m.missionPassenger.value, '')
assert.equal(m.missionDestination.value, '')
assert.equal(m.missionPrompt.value, '')
assert.equal(m.missionDistance.value, 0)
assert.equal(m.distanceLabel.value, '0 m')
assert.equal(m.estimatedFare.value, 0)
assert.equal(m.missionTimerKind.value, '')
assert.equal(m.missionTimeLeft.value, 0)
assert.equal(m.missionWeightKg.value, 0)
assert.equal(m.missionWaitBonus.value, 0)
assert.deepEqual(m.missionPenalties.value, [])
assert.equal(m.missionUrgent.value, false)
assert.equal(m.offersOpen.value, false)
assert.deepEqual(m.offersList.value, [])
assert.equal(m.missionBrowsing.value, false)
assert.equal(m.missionResultLabel.value, '')
assert.equal(m.missionResultSummary.value, '')
assert.equal(m.missionResultScore.value, 0)
assert.equal(m.missionResultStars.value, 0)
assert.deepEqual(m.missionResultPenalties.value, [])
assert.equal(m.missionActionError.value, 'This vehicle is not allowed for delivery')
assert.equal(m.pendingFormat.value, '')
assert.equal(m.pendingAcceptId.value, '')
for (const flag of ['missionBusy', 'acceptBusy', 'cancelBusy', 'profileBusy']) {
  assert.equal(m[flag].value, false, flag)
}
// After an error the work tiles can be pressed again and send a new command.
const startsBeforeRetry = commands.filter(c => c.startsWith('ke_mission_start')).length
m.startMission('taxi')
assert.equal(commands.filter(c => c.startsWith('ke_mission_start')).length, startsBeforeRetry + 1)
assert.equal(commands.at(-1), "ke_mission_start('taxi')")
assert.equal(m.missionBrowsing.value, true)
assert.equal(m.missionBusy.value, true)
// A successful response after that error clears the error text and lists offers.
m.applyMissionOffers({ format: 'taxi', tariff: 'econom', offers: [{ order_id: '77', passenger: 'A', distance: 50 }] })
assert.equal(m.missionActionError.value, '')
assert.equal(m.missionBusy.value, false)
assert.equal(m.offersOpen.value, true)

// Start error does not unlock a pending profile request or its timer.
m.clearMissionUi()
const savedSetTimeout = globalThis.setTimeout
const savedClearTimeout = globalThis.clearTimeout
const pendingTimers = new Map()
let nextTimerId = 1
globalThis.setTimeout = (fn, ms) => {
  const id = nextTimerId++
  pendingTimers.set(id, { fn, ms })
  return id
}
globalThis.clearTimeout = (id) => { pendingTimers.delete(id) }
lang = 'en'
m.requestProfile()
assert.equal(m.profileBusy.value, true)
assert.equal(pendingTimers.size, 1)
m.startMission('taxi')
assert.equal(m.missionBusy.value, true)
assert.equal(pendingTimers.size, 2)
m.applyMission({ active: false, failed: true, error_code: 'wrong_class', format: 'taxi' })
assert.equal(m.missionBusy.value, false)
assert.equal(m.missionBrowsing.value, false)
assert.equal(m.missionActionError.value, 'This vehicle is not allowed for taxi')
assert.equal(m.profileBusy.value, true)
assert.equal(pendingTimers.size, 1)
const profileTimer = [...pendingTimers.values()][0]
assert.equal(profileTimer.ms, 4000)
profileTimer.fn()
assert.equal(m.profileBusy.value, false)
assert.equal(m.profileError.value, true)
assert.equal(m.missionActionError.value, 'This vehicle is not allowed for taxi')
m.applyMissionProfile({ total: 3 })
assert.equal(m.profileError.value, false)
assert.equal(m.profileBusy.value, false)
m.clearMissionUi()
globalThis.setTimeout = savedSetTimeout
globalThis.clearTimeout = savedClearTimeout

// Start timeout (4 s) keeps browsing; cancel sends the command, and a cancel
// answer that never started a trip unlocks the screen without a 0 ₽ · 0★ result.
m.clearMissionUi()
let startTimeoutFn = null
let startTimeoutMs = 0
globalThis.setTimeout = (fn, ms) => { startTimeoutFn = fn; startTimeoutMs = ms; return 321 }
globalThis.clearTimeout = () => {}
lang = 'ru'
m.startMission('taxi')
assert.equal(m.missionBrowsing.value, true)
assert.equal(m.missionBusy.value, true)
assert.equal(startTimeoutMs, 4000)
startTimeoutFn()
assert.equal(m.missionBusy.value, false)
assert.equal(m.missionBrowsing.value, true)
assert.equal(m.missionActionError.value, 'Сервер не ответил — повторите действие')
const cancelsBeforeSearchCancel = commands.filter(c => c === 'ke_mission_cancel()').length
m.cancelMission()
assert.equal(commands.filter(c => c === 'ke_mission_cancel()').length, cancelsBeforeSearchCancel + 1)
assert.equal(commands.at(-1), 'ke_mission_cancel()')
assert.equal(m.cancelBusy.value, true)
m.applyMission({ active: false, abandoned: true, reason: 'abandoned', browsing: true })
assert.equal(m.missionBrowsing.value, false)
assert.equal(m.missionActionError.value, '')
assert.equal(m.missionActive.value, false)
assert.equal(m.offersOpen.value, false)
assert.deepEqual(m.offersList.value, [])
assert.equal(m.pendingFormat.value, '')
assert.equal(m.cancelBusy.value, false)
assert.equal(m.acceptBusy.value, false)
assert.equal(m.missionBusy.value, false)
assert.equal(m.missionResultLabel.value, 'Заказ отменён')
assert.equal(m.missionResultSummary.value, '')
lang = 'en'
assert.equal(m.missionResultLabel.value, 'Order cancelled')
lang = 'ru'
// The driver can start browsing again right after the abandoned answer.
m.startMission('taxi')
assert.equal(m.missionBrowsing.value, true)
assert.equal(m.missionBusy.value, true)
assert.equal(commands.at(-1), "ke_mission_start('taxi')")

// Accept flow: a cancelled search after accepting an offer also stays quiet.
m.clearMissionUi()
m.applyMissionOffers({ format: 'taxi', tariff: 'econom', offers: [{ order_id: '9', passenger: 'A', distance: 100 }] })
m.acceptOffer('9')
assert.equal(m.acceptBusy.value, true)
m.applyMission({ active: false, abandoned: true, reason: 'abandoned', browsing: true })
assert.equal(m.acceptBusy.value, false)
assert.equal(m.missionBrowsing.value, false)
assert.equal(m.offersOpen.value, false)
assert.deepEqual(m.offersList.value, [])
assert.equal(m.missionResultLabel.value, 'Заказ отменён')
assert.equal(m.missionResultSummary.value, '')
globalThis.setTimeout = savedSetTimeout
globalThis.clearTimeout = savedClearTimeout
m.clearMissionUi()
lang = 'en'

// Clearing browsing keeps a previous trip result and drops browsing/busy/offers.
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup' })
m.applyMission({ active: false, ended: true, reason: 'completed', score: 128, stars: 5 })
assert.equal(m.missionResultSummary.value, '128 ₽ · 5★')
m.missionBrowsing.value = true
m.offersOpen.value = true
m.offersList.value = [{ index: 1, orderId: '1', passenger: 'A', distance: 10 }]
m.cancelMission()
assert.equal(m.cancelBusy.value, true)
m.applyMission({ active: false, cleared: true })
assert.equal(m.missionBrowsing.value, false)
assert.equal(m.missionBusy.value, false)
assert.equal(m.cancelBusy.value, false)
assert.equal(m.acceptBusy.value, false)
assert.equal(m.offersOpen.value, false)
assert.deepEqual(m.offersList.value, [])
assert.equal(m.missionActive.value, false)
assert.equal(m.missionResultSummary.value, '128 ₽ · 5★')
assert.equal(m.missionResultLabel.value, '')
m.clearMissionUi()
m.startMission('taxi')
m.applyMission({ active: false, cleared: true })
assert.equal(m.missionBrowsing.value, false)
assert.equal(m.missionBusy.value, false)
assert.equal(m.missionResultSummary.value, '')
assert.equal(m.missionResultLabel.value, '')

// Active cancel (not browsing) still records the trip result, including zero.
m.startMission('taxi')
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup' })
m.applyMission({ active: false, abandoned: true, reason: 'abandoned', browsing: false })
assert.equal(m.missionResultLabel.value, 'Order cancelled')
assert.equal(m.missionResultSummary.value, '0 ₽ · 0★')
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup' })
m.applyMission({ active: false, abandoned: true, reason: 'abandoned' })
assert.equal(m.missionResultSummary.value, '0 ₽ · 0★')
m.clearMissionUi()
// request_route restores browsing/search UI after abandoned|idle.
m.applyMission({ active: false, cleared: true })
assert.equal(m.missionBrowsing.value, false)
m.applyMission({ active: false, browsing: true, format: 'delivery' })
assert.equal(m.missionBrowsing.value, true)
assert.equal(m.missionActive.value, false)
assert.equal(m.offersOpen.value, false)
assert.deepEqual(m.offersList.value, [])
assert.equal(m.missionResultSummary.value, '')
assert.equal(m.missionActionError.value, '')
assert.equal(m.missionBusy.value, false)
assert.equal(m.pendingFormat.value, '')
m.applyMissionOffers({ format: 'delivery', tariff: 'cargo', offers: [{ order_id: '5', passenger: 'Cargo', distance: 100 }] })
assert.equal(m.missionBrowsing.value, true)
assert.equal(m.offersOpen.value, true)
assert.equal(m.missionFormat.value, 'delivery')
m.applyMission({ active: true, format: 'delivery', tariff: 'cargo', stage: 'to_pickup' })
assert.equal(m.missionActive.value, true)
assert.equal(m.missionBrowsing.value, false)
m.applyMission({ active: false, browsing: true, format: '' })
assert.equal(m.missionActive.value, true)
assert.equal(m.missionStage.value, 'to_pickup')
assert.equal(m.missionBrowsing.value, false)
m.clearMissionUi()
m.applyMission({ active: false, browsing: true })
assert.equal(m.missionBrowsing.value, true)
m.applyMission({ active: false, abandoned: true, reason: 'browse_timeout', browsing: true })
assert.equal(m.missionBrowsing.value, false)
assert.equal(m.missionResultLabel.value, 'Search timed out \u2014 no order chosen')

// client_cancel followed by idle clear keeps the saved format and label.
m.clearMissionUi()
lang = 'en'
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup' })
m.applyMission({ active: false, abandoned: true, reason: 'client_cancel', format: 'taxi' })
assert.equal(m.missionFormat.value, 'taxi')
assert.equal(m.missionResultLabel.value, 'Passenger cancelled the order')
m.applyMission({ active: false, cleared: true })
assert.equal(m.missionFormat.value, 'taxi')
assert.equal(m.missionResultLabel.value, 'Passenger cancelled the order')
lang = 'ru'
assert.equal(m.missionResultLabel.value, 'Пассажир отменил заказ')
lang = 'en'
m.applyMission({ active: true, format: 'delivery', tariff: 'cargo', stage: 'to_pickup' })
m.applyMission({ active: false, abandoned: true, reason: 'client_cancel', format: 'delivery' })
m.applyMission({ active: false, cleared: true })
assert.equal(m.missionFormat.value, 'delivery')
assert.equal(m.missionResultLabel.value, 'Client cancelled the order')
lang = 'ru'
assert.equal(m.missionResultLabel.value, 'Клиент отменил заказ')
lang = 'en'
// A new search/order clears the old result and updates the format.
m.applyMission({ active: false, browsing: true, format: 'taxi' })
assert.equal(m.missionFormat.value, 'taxi')
assert.equal(m.missionResultLabel.value, '')
assert.equal(m.missionResultSummary.value, '')
m.applyMission({ active: false, cleared: true })
assert.equal(m.missionFormat.value, '')
m.applyMissionOffers({ format: 'delivery', tariff: 'cargo', offers: [{ order_id: '8', passenger: 'A', distance: 10 }] })
assert.equal(m.missionFormat.value, 'delivery')
m.applyMission({ active: true, format: 'delivery', tariff: 'cargo', stage: 'to_pickup' })
assert.equal(m.missionFormat.value, 'delivery')
m.applyMission({ active: true, format: 'taxi', tariff: 'econom', stage: 'to_pickup' })
assert.equal(m.missionFormat.value, 'taxi')
m.clearMissionUi()
assert.equal(m.missionFormat.value, '')
""", encoding='utf-8')
            result = subprocess.run(['node', str(root / 'run.js')], capture_output=True,
                                    encoding='utf-8', timeout=15)
            self.assertEqual(0, result.returncode, result.stderr + result.stdout)

    def test_load_timer_labels_use_localized_t(self):
        self.assertIn("kind === 'load'", self.missions_source)
        self.assertIn("t('Погрузка/выгрузка', 'Loading')", self.missions_source)

    def test_arrival_and_transport_timer_titles(self):
        for marker in ("t('Время на прибытие', 'Arrival time')",
                       "t('Время на перевозку', 'Transport time')"):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.missions_source)
        ui_root = HUD_DIR.parents[3]
        for path in ui_root.rglob('*'):
            if path.suffix.lower() not in ('.js', '.vue', '.html', '.css', '.scss', '.json'):
                continue
            text = path.read_text(encoding='utf-8')
            for banned in ('Время маршрута', 'Trip time'):
                with self.subTest(path=path.name, banned=banned):
                    self.assertNotIn(banned, text)

    def test_mission_weight_wait_bonus_and_grace_markers(self):
        for marker in ("kind === 'grace'", "t('Льготное время', 'Grace period')",
                       'missionWeightKg', 'missionWaitBonus', 'weight_kg', 'wait_bonus'):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.missions_source)
        for marker in ('missionWeightKg', 'missionWaitBonus', 'offer.weightKg',
                       "t('кг', 'kg')", "t('Ожидание', 'Waiting')",
                       'class="km-offer-weight"', 'class="km-row km-wait-bonus"'):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.template)
        for marker in ('missionWeightKg', 'missionWaitBonus'):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.script)
        for marker in ('.km-offer-weight', '.km-wait-bonus'):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.style)

    def test_stale_bus_error_does_not_hide_solo_mission_result(self):
        self.assertIn('<p v-if="busError && !missionActive && !missionBrowsing && !missionResultLabel && !missionResultSummary" class="km-action-error" role="status">{{ busErrorLabel }}</p>', self.template)
        self.assertIn("const busPriority = computed(() => busActive.value || busOffers.value.length > 0 || !!busResult.value || !!busContinuation.value || (!!busError.value && !missionActive.value && !missionBrowsing.value && !missionResultLabel.value && !missionResultSummary.value) || busBrowsing.value || (busBusy.value && !busActive.value))", self.script)
        for marker in ('busOffers.value.length > 0', '!!busResult.value', '!!busContinuation.value', 'busActive.value'):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.script)

    def test_mission_penalties_and_profile_history_markup(self):
        for marker in (
            'v-if="missionPenaltyItems.length"',
            'class="km-penalties"',
            ':aria-label="t(\'Штрафы\', \'Penalties\')"',
            'v-for="(p, i) in missionPenaltyItems"',
            'class="km-profile-value">{{ profileData.window }}',
            'class="km-history" role="group"',
            ':aria-label="t(\'Последние оценки\', \'Recent ratings\')"',
            'v-for="(h, i) in profileHistory"',
            '{{ h.label }}',
            '{{ h.stars }}/5 ★',
            '{{ h.score }}',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.template)
        for marker in (
            'missionPenalties',
            'missionPenaltyItems',
            'profileHistory',
            'formatPenaltyToken',
            'PENALTY_LABELS',
            'PROFILE_REASON_LABELS',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.script)
        for marker in ('.km-penalties', '.km-penalty', '.km-history', '.km-history-row'):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.style)

    def test_profile_rates_no_show_late_pickup_markers(self):
        self.assertIn('profileRatesLabel', self.template)
        self.assertIn('profileRatesLabel', self.script)
        self.assertIn('class="km-profile-rates"', self.template)
        self.assertIn('.km-profile-rates', self.style)
        for marker in ('profileRatesLabel', 'no_show', 'late_pickup',
                       'acceptance_rate', 'cancellation_rate', 'priority'):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.missions_source)

    def test_hud_line_budgets(self):
        self.assertLessEqual(len(self.assets.app_vue.splitlines()), HUD_BUDGETS['app_vue'])
        self.assertLessEqual(len(self.assets.template.splitlines()), HUD_BUDGETS['template'])
        self.assertLessEqual(len(self.style.splitlines()), HUD_BUDGETS['style'])
        self.assertLessEqual(len(self.missions_source.splitlines()), HUD_BUDGETS['module'])

    def test_profile_panel_is_inline_and_keyboard_accessible(self):
        self.assertNotIn("profile: '.km-profile'", self.script)
        self.assertNotIn("if (profileOpen.value) return 'profile'", self.script)
        start = self.script.index('hudKeydownHandler = (event) => {')
        end = self.script.index("document.addEventListener('keydown', hudKeydownHandler, true)", start)
        self.assertIn('else if (profileOpen.value) closeProfileFromUi()', self.script[start:end])
        self.assertIn('function closeProfileFromUi()', self.script)
        self.assertNotIn('aria-modal="true"', self.template)
        self.assertNotIn('class="km-overlay"', self.template)
        self.assertIn('<section v-show="modulesMissions && profileOpen" id="km-profile-panel" class="km-active km-profile" role="region" aria-labelledby="km-profile-title" :aria-busy="profileBusy && !profileData">', self.template)
        self.assertIn(':aria-expanded="profileOpen" aria-controls="km-profile-panel"', self.template)
        self.assertIn('watch(hudScreen', self.script)

    def test_mission_semantics_labels_and_controls(self):
        for marker in (
            "role=\"group\" :aria-label=\"t('Экран HUD', 'HUD screen')\"",
            'class="kl-screen-label" aria-live="polite"',
            '<section class="km-active" role="region" aria-labelledby="km-mission-title">',
            'id="km-mission-title" class="km-title"',
            ':aria-label="t(`Оценка ${missionStars} из 5`, `${missionStars} of 5 stars`)"',
            'class="km-prompt" role="status" aria-live="polite"',
            '{{ passengerLabel }}',
            ':title="offer.passenger"',
            'v-if="fareAvailable"',
            '<p v-if="missionResultLabel || missionResultSummary" class="km-result" role="status">',
            '{{ missionResultSummary }}',
            "{{ profileData.total > 0 ? profileData.avgStars.toFixed(1) : '—' }} / 5 ★",
            'class="km-urgent"',
            'class="km-sat"',
            'class="km-sat-label"',
            'class="km-timer"',
            'class="km-offer-route"',
            'class="km-offer-fare"',
            'offer.pickupLabel',
            'offer.destination',
            'formatOfferEta(offer.eta)',
            'v-if="timerTitle"',
            "t('Выберите заказ', 'Choose an order')",
            "t('Выберите тип заказа', 'Choose an order type')",
            "{{ t('Профиль водителя', 'Driver profile') }}",
            ':disabled="missionBusy" :aria-busy="pendingFormat === \'taxi\'" @click="startMission(\'taxi\')"',
            ':disabled="missionBusy" :aria-busy="pendingFormat === \'delivery\'" @click="startMission(\'delivery\')"',
            '@click="profileOpen ? closeProfile() : requestProfile()"',
            'class="kl-work-tile kl-work-tile--taxi"',
            'class="kl-work-tile kl-work-tile--delivery"',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.template)
        self.assertNotIn('role="tablist"', self.template)
        self.assertNotIn('v-if="promptLabel"', self.template)
        self.assertNotIn('ВЫБЕРИТЕ ЗАКАЗ', self.vue)
        self.assertNotIn('ПРОФИЛЬ ТАКСИСТА', self.vue)

    def test_work_tiles_available_while_browsing(self):
        self.assertEqual(1, self.template.count('class="kl-work-actions"'))
        self.assertEqual(1, self.template.count('v-if="modulesMissions && workActionsVisible"'))
        self.assertIn('</template>\n        <div v-if="modulesMissions && workActionsVisible" class="kl-work-actions">', self.template)
        self.assertNotIn('modulesMissions && !missionBrowsing', self.template)
        start = self.template.index('<div v-if="modulesMissions && workActionsVisible" class="kl-work-actions">')
        actions = self.template[start:self.template.index('</div>', start)]
        for marker in ("startMission('taxi')", "startMission('delivery')", 'startBusWork',
                       ':disabled="missionBusy"', ':disabled="busBusy"',
                       'class="kl-work-tile kl-work-tile--taxi"',
                       'class="kl-work-tile kl-work-tile--delivery"',
                       'class="kl-work-tile kl-work-tile--bus"'):
            with self.subTest(marker=marker):
                self.assertIn(marker, actions)
        block_start = self.script.index('const workActionsVisible = computed(() => {')
        block = self.script[block_start:self.script.index('})', block_start)]
        for marker in ('modulesMissions.value', 'profileOpen.value',
                       'missionActive.value', 'busActive.value',
                       'busResult.value', 'busContinuation.value', 'return true'):
            with self.subTest(script=marker):
                self.assertIn(marker, block)
        for marker in ('missionBrowsing', 'busBrowsing', 'offersOpen'):
            with self.subTest(browsing=marker):
                self.assertNotIn(marker, block)
        # Taxi/delivery results intentionally keep the format tiles visible.
        self.assertNotIn('missionResult', block)
        self.assertIn('Taxi/delivery results keep the format tiles visible', self.script)

    def test_browsing_timeout_and_accessibility_markup(self):
        for marker in (
            'class="km-action-error" role="status"',
            "t('Поиск заказа…', 'Searching for an order…')",
            'class="km-browse-status" role="status"',
            ':disabled="cancelBusy || acceptBusy" :aria-busy="cancelBusy" @click="cancelMission"',
            ':key="offer.orderId || offer.index"',
            ':disabled="acceptBusy || cancelBusy"',
            'class="km-history-stars" role="img"',
            ':aria-label="t(`${h.stars} из 5 звёзд`, `${h.stars} of 5 stars`)"',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.template)
        for marker in ('missionBrowsing', 'missionActionError', 'missionResultSummary',
                       "t('Сервер не ответил — повторите действие', 'Server did not respond — try again')"):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.missions_source)
        for marker in ('.km-action-error', '.km-browse-status', '.km-result-sum'):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.style)

    def test_touch_targets_and_wrapped_offer_route(self):
        radio = self._block(self.style, '.km-radio-btn')
        self.assertIn('min-width: 44px;', radio)
        self.assertIn('min-height: 44px;', radio)
        route = self._block(self.style, '.km-offer-route')
        self.assertIn('overflow-wrap: anywhere;', route)
        self.assertIn('-webkit-line-clamp: 2;', route)
        self.assertNotIn('white-space: nowrap;', route)

    def test_apply_modules_and_watch_guard(self):
        start = self.script.index('function applyModules(payload)')
        end = self.script.index('const toggleGroups', start)
        self.assertIn('clearMissionUi()', self.script[start:end])
        watch_start = self.script.index('watch(phase')
        watch_end = self.script.index('watch(missionActive')
        self.assertIn('!missionActive.value', self.script[watch_start:watch_end])

    @staticmethod
    def _block(style, selector):
        start = style.index(selector + ' {')
        return style[start:style.index('}', start) + 1]

    def test_style_design_and_motion_regressions(self):
        style = self.style
        for forbidden in ('border-left: 3px solid #f5c518', 'border-left: 3px solid #3b82f6',
                          '#f5c518', '#3b82f6'):
            self.assertNotIn(forbidden, style)
        cap = self._block(style, '.km-stat-cap')
        self.assertNotIn('text-transform', cap)
        self.assertNotIn('letter-spacing', cap)
        self.assertIn('rgba(255, 255, 255, 0.72)', cap)
        self.assertIn('rgba(255, 255, 255, 0.78)', self._block(style, '.kl-work-hint'))
        cancel = self._block(style, '.km-cancel')
        self.assertIn('color: #ff9a9a;', cancel)
        self.assertIn('min-height: 36px;', cancel)
        self.assertIn('outline-offset: -2px;', style)
        profile = self._block(style[style.index('/* ===== Solo missions'):], '.km-profile')
        self.assertIn('animation: km-profile-in 160ms', profile)
        self.assertIn('km-profile-in', style)
        self.assertNotIn('.km-profile.kl-zoom-120', style)
        self.assertNotIn('100dvh', style)
        profile_row = self._block(style, '.km-profile-row')
        self.assertIn('grid-template-columns: minmax(0, 1fr) auto;', profile_row)
        offer = self._block(style, '.km-offer-card')
        self.assertIn('background: rgba(255, 255, 255, 0.06);', offer)
        self.assertNotIn('border: 1px', offer)
        self.assertIn('transform 140ms cubic-bezier(0.23, 1, 0.32, 1), '
                      'opacity 140ms cubic-bezier(0.23, 1, 0.32, 1);', offer)
        self.assertNotIn('background-color', offer)
        self.assertIn('.km-offer-card:active:not(:disabled) { transform: scale(0.985);', style)
        self.assertNotIn('.km-offer-card::after', style)
        self.assertIn('border-left: 3px solid #b388ff;', self._block(style, '.km-offer-card--urgent'))
        self.assertIn('color: #d7b8ff;', self._block(style, '.km-urgent'))
        self.assertIn('Overpass Mono', self._block(style, '.km-timer-val'))
        hover_start = style.index('@media (hover: hover) and (pointer: fine) {')
        hover = style[hover_start:]
        self.assertIn('.km-offer-card:hover:not(:disabled)', hover)
        self.assertIn('.km-cancel:hover:not(:disabled)', hover)
        self.assertIn('.kl-work-tile:hover:not(:disabled)', hover)
        self.assertIn('.kl-profile-btn:hover:not(:disabled)', hover)
        motion = style[style.index('@media (prefers-reduced-motion: reduce)'):]
        motion = motion[:motion.index('/* ===== Solo missions')]
        for selector in ('.km-offer-card', '.km-cancel',
                         '.kl-work-tile', '.kl-profile-btn', '.km-profile'):
            with self.subTest(motion=selector):
                self.assertIn(selector, motion)
        self.assertIn('font-family: "Overpass", system-ui', style)
        self.assertNotIn('font-family', self._block(style, '.km-active'))
        for selector in ('.km-stat-num', '.km-offer-dist', '.km-profile-value'):
            self.assertIn('Overpass Mono', self._block(style, selector))


if __name__ == '__main__':
    unittest.main()
