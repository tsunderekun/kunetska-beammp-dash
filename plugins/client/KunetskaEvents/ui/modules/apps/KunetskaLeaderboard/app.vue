<template>
  <div class="kl-root" :class="[`kl-mode-${mode}`, `kl-phase-${phase}`]">
    <header class="kl-header">
      <div class="kl-head-left">
        <span class="kl-mode">{{ modeLabel }}</span>
        <span class="kl-phase">{{ phaseLabel }}</span>
      </div>
      <span class="kl-elapsed">{{ fmtTime(elapsed) }}</span>
    </header>

    <div v-if="players.length" class="kl-table">
      <div class="kl-row kl-head" :class="rowModeClass">
        <span class="kl-cell kl-place">#</span>
        <span class="kl-cell kl-name">Пилот</span>
        <template v-if="isDerby">
          <span class="kl-cell kl-score">Очки</span>
        </template>
        <template v-else>
          <span class="kl-cell kl-dist">Дист.</span>
          <span class="kl-cell kl-time">Время</span>
          <span class="kl-cell kl-pen">Штр.</span>
        </template>
      </div>

      <div
        v-for="p in players"
        :key="p.key"
        class="kl-row kl-data"
        :class="[rowModeClass, rowClass(p)]"
      >
        <span class="kl-cell kl-place">{{ p.disq ? '—' : p.place }}</span>
        <span class="kl-cell kl-name" :title="p.name">
          <span class="kl-name-text">{{ p.name || '—' }}</span>
          <span v-if="p.finished" class="kl-flag kl-finish-mark">✓</span>
          <span v-else-if="p.disq" class="kl-flag kl-disq-mark">✕</span>
        </span>

        <template v-if="isDerby">
          <span class="kl-cell kl-score">{{ fmtScore(p.score) }}</span>
          <span class="kl-detail">
            урон {{ fmtScore(p.damage) }} · время {{ fmtScore(p.timePoints) }} · ремонт {{ fmtScore(p.repair) }}
          </span>
        </template>

        <template v-else>
          <span class="kl-cell kl-dist">{{ fmtDist(p.dist) }}</span>
          <span class="kl-cell kl-time">{{ p.finished ? fmtTime(p.finishTime) : '—' }}</span>
          <span class="kl-cell kl-pen" :class="{ 'kl-pen-active': p.penalty > 0 }">{{ fmtPenalty(p.penalty) }}</span>
        </template>
      </div>
    </div>

    <div v-else class="kl-empty">{{ emptyLabel }}</div>

    <div v-if="isDerby && players.length" class="kl-footnote">
      Очки = урон + время − ремонт
    </div>
  </div>

  <!-- Full-screen race intro: car name + Forza-style power class card. -->
  <Teleport to="body">
    <Transition name="ki-fade">
      <div v-if="introVisible && intro" class="ki-overlay">
        <div class="ki-panel">
          <div class="ki-mode">{{ intro.modeLabel }}</div>
          <div class="ki-name">{{ intro.name }}</div>
          <div class="ki-class" :class="`ki-class-${intro.classKey}`">
            <span class="ki-class-letter">{{ intro.classLabel }}</span>
            <span class="ki-class-power">{{ intro.hp != null ? `${intro.hp} л.с.` : 'мощность ?' }}</span>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useEvents } from '@/services/events'

const events = useEvents()

const mode = ref('race')
const phase = ref('idle')
const elapsed = ref(0)
const players = ref([])

const intro = ref(null)
const introVisible = ref(false)

let tickTimer = null

const isDerby = computed(() => mode.value === 'derby')
const rowModeClass = computed(() => (isDerby.value ? 'derby' : 'race'))

const modeLabel = computed(() => (isDerby.value ? 'ДЕРБИ' : 'ЗАЕЗД'))
const phaseLabel = computed(() => {
  switch (phase.value) {
    case 'countdown': return 'СТАРТ'
    case 'racing': return 'В ГОНКЕ'
    case 'finished': return 'ФИНИШ'
    case 'idle': return 'ОЖИДАНИЕ'
    default: return String(phase.value || '').toUpperCase()
  }
})
const emptyLabel = computed(() => {
  if (phase.value === 'countdown') return 'Старт...'
  if (phase.value === 'racing') return 'Нет данных о пилотах'
  if (phase.value === 'finished') return 'Заезд завершён'
  return 'Ожидание заезда'
})

function toNumber(value, fallback = 0) {
  const n = Number(value)
  return Number.isFinite(n) ? n : fallback
}

function normalizePlayer(raw, index) {
  const entry = raw && typeof raw === 'object' ? raw : {}
  const name = String(entry.name ?? '')
  const place = Math.trunc(toNumber(entry.place, 0))
  return {
    key: `${place}-${index}-${name}`,
    place,
    name,
    score: toNumber(entry.score, 0),
    dist: entry.dist === null || entry.dist === undefined || entry.dist === '' ? null : toNumber(entry.dist, null),
    finished: entry.finished === true,
    disq: entry.disq === true,
    damage: toNumber(entry.damage, 0),
    timePoints: toNumber(entry.time_points ?? entry.time, 0),
    repair: toNumber(entry.repair, 0),
    penalty: toNumber(entry.penalty, 0),
    finishTime: toNumber(entry.finish_time, 0),
  }
}

function applyStandings(data) {
  if (!data || typeof data !== 'object') return
  mode.value = typeof data.mode === 'string' && data.mode !== '' ? data.mode : 'race'
  phase.value = typeof data.phase === 'string' && data.phase !== '' ? data.phase : 'idle'
  elapsed.value = Math.max(0, Math.trunc(toNumber(data.elapsed, 0)))
  const list = Array.isArray(data.players) ? data.players : []
  players.value = list.map(normalizePlayer)

  if (phase.value === 'racing' || phase.value === 'finished' || phase.value === 'idle') {
    introVisible.value = false
  }
}

function applyIntro(payload) {
  if (!payload || typeof payload !== 'object') return
  if (payload.show === false) {
    introVisible.value = false
    return
  }
  const hp = payload.hp === null || payload.hp === undefined ? null : Math.round(toNumber(payload.hp, 0))
  intro.value = {
    name: String(payload.name || ''),
    hp: hp && hp > 0 ? hp : null,
    classKey: String(payload.classKey || 'unknown').toLowerCase(),
    classLabel: String(payload.classLabel || '?'),
    modeLabel: String(payload.modeLabel || ''),
  }
  introVisible.value = true
}

function fmtTime(sec) {
  const total = Math.max(0, Math.trunc(toNumber(sec, 0)))
  const m = Math.floor(total / 60)
  const s = total % 60
  return `${m}:${String(s).padStart(2, '0')}`
}

function fmtDist(dist) {
  if (dist === null || !Number.isFinite(dist)) return '—'
  if (dist >= 1000) return `${(dist / 1000).toFixed(1)} км`
  return `${Math.round(dist)} м`
}

function fmtScore(value) {
  return String(Math.round(toNumber(value, 0)))
}

function fmtPenalty(value) {
  const pen = Math.round(toNumber(value, 0))
  if (pen > 0) return `+${pen}`
  if (pen < 0) return String(pen)
  return '—'
}

function rowClass(p) {
  const classes = []
  if (p.disq) classes.push('kl-disq')
  else if (p.finished) classes.push('kl-finished')
  if (!p.disq && p.place >= 1 && p.place <= 3) classes.push(`kl-top-${p.place}`)
  return classes
}

onMounted(() => {
  events.on('KunetskaLeaderboard', applyStandings)
  events.on('KunetskaRaceIntro', applyIntro)
  // Smooth the on-screen timer between the 1 Hz server packets.
  tickTimer = setInterval(() => {
    if (phase.value === 'racing') elapsed.value += 1
  }, 1000)
})

onUnmounted(() => {
  events.off('KunetskaLeaderboard', applyStandings)
  events.off('KunetskaRaceIntro', applyIntro)
  if (tickTimer) {
    clearInterval(tickTimer)
    tickTimer = null
  }
})
</script>

<style scoped lang="scss">
.kl-root {
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  width: 100%;
  height: 100%;
  overflow: hidden;
  padding: 0.35rem;
  border-radius: 6px;
  border: 1px solid rgba(255, 255, 255, 0.09);
  background: rgba(10, 12, 16, 0.78);
  backdrop-filter: blur(6px);
  color: #e9edf3;
  font-family: "Overpass Mono", var(--fnt-mono), monospace;
  font-size: 0.82rem;
  text-shadow: 0 1px 2px rgba(0, 0, 0, 0.75);
  user-select: none;
}

.kl-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  padding: 0.15rem 0.25rem 0.4rem;
  border-bottom: 1px solid rgba(255, 255, 255, 0.1);
}

.kl-head-left {
  display: flex;
  align-items: baseline;
  gap: 0.45rem;
  min-width: 0;
}

.kl-mode {
  font-weight: 700;
  font-size: 0.9rem;
  letter-spacing: 0.06em;
  color: #ff9b3d;
}

.kl-mode-derby .kl-mode {
  color: #ff5f5f;
}

.kl-phase {
  font-size: 0.66rem;
  letter-spacing: 0.08em;
  color: rgba(255, 255, 255, 0.55);
}

.kl-elapsed {
  font-variant-numeric: tabular-nums;
  font-size: 1.05rem;
  font-weight: 700;
  color: #ffffff;
}

.kl-table {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  margin-top: 0.15rem;
}

.kl-table::-webkit-scrollbar {
  width: 4px;
}

.kl-table::-webkit-scrollbar-thumb {
  background: rgba(255, 255, 255, 0.18);
  border-radius: 2px;
}

.kl-row {
  display: grid;
  align-items: center;
  column-gap: 0.35rem;
  padding: 0.2rem 0.3rem;
  border-left: 2px solid transparent;
}

.kl-row.race {
  grid-template-columns: 1.5rem minmax(0, 1fr) 3.9rem 3.2rem 2.5rem;
}

.kl-row.derby {
  grid-template-columns: 1.5rem minmax(0, 1fr) auto;
  row-gap: 0.05rem;
  padding-top: 0.22rem;
  padding-bottom: 0.22rem;
}

.kl-head {
  position: sticky;
  top: 0;
  z-index: 1;
  background: rgba(10, 12, 16, 0.94);
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
  padding-top: 0.15rem;
  padding-bottom: 0.15rem;
  font-size: 0.64rem;
  letter-spacing: 0.05em;
  text-transform: uppercase;
  color: rgba(255, 255, 255, 0.45);
}

.kl-data:nth-child(even) {
  background: rgba(255, 255, 255, 0.035);
}

.kl-cell {
  min-width: 0;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.kl-place {
  text-align: center;
  font-variant-numeric: tabular-nums;
  color: rgba(255, 255, 255, 0.7);
}

.kl-name {
  display: flex;
  align-items: center;
  gap: 0.25rem;
  min-width: 0;
}

.kl-name-text {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.kl-flag {
  flex: 0 0 auto;
  font-size: 0.72rem;
}

.kl-finish-mark {
  color: #4be38a;
}

.kl-disq-mark {
  color: #ff5f5f;
}

.kl-dist,
.kl-time,
.kl-pen,
.kl-score {
  text-align: right;
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.02em;
}

.kl-pen {
  color: rgba(255, 255, 255, 0.4);
}

.kl-pen-active {
  color: #ff8a4a;
  font-weight: 700;
}

.kl-score {
  font-weight: 700;
  color: #ffd46a;
}

.kl-detail {
  grid-column: 1 / -1;
  padding-left: 1.85rem;
  font-size: 0.66rem;
  color: rgba(255, 255, 255, 0.45);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.kl-row.kl-top-1 {
  border-left-color: #ffd24a;
  background: linear-gradient(90deg, rgba(255, 210, 74, 0.16), rgba(255, 210, 74, 0.02) 70%);
}

.kl-row.kl-top-1 .kl-place {
  color: #ffd24a;
  font-weight: 700;
}

.kl-row.kl-top-2 {
  border-left-color: #cdd3da;
  background: linear-gradient(90deg, rgba(205, 211, 218, 0.13), rgba(205, 211, 218, 0.02) 70%);
}

.kl-row.kl-top-2 .kl-place {
  color: #dfe5ec;
  font-weight: 700;
}

.kl-row.kl-top-3 {
  border-left-color: #d08a4e;
  background: linear-gradient(90deg, rgba(208, 138, 78, 0.14), rgba(208, 138, 78, 0.02) 70%);
}

.kl-row.kl-top-3 .kl-place {
  color: #e2a06b;
  font-weight: 700;
}

.kl-disq {
  opacity: 0.5;
}

.kl-disq .kl-name-text {
  text-decoration: line-through;
}

.kl-finished .kl-place {
  color: #4be38a;
}

.kl-empty {
  flex: 1 1 auto;
  display: flex;
  align-items: center;
  justify-content: center;
  text-align: center;
  padding: 0.75rem;
  color: rgba(255, 255, 255, 0.42);
  font-size: 0.78rem;
  letter-spacing: 0.04em;
}

.kl-footnote {
  flex: 0 0 auto;
  padding: 0.3rem 0.25rem 0.05rem;
  border-top: 1px solid rgba(255, 255, 255, 0.08);
  margin-top: 0.15rem;
  font-size: 0.62rem;
  color: rgba(255, 255, 255, 0.38);
  text-align: center;
}

/* ===== Race intro: centred car name + Forza-style class card ===== */
.ki-overlay {
  position: fixed;
  inset: 0;
  z-index: 9000;
  display: flex;
  align-items: center;
  justify-content: center;
  pointer-events: none;
  background: radial-gradient(ellipse at center, rgba(0, 0, 0, 0.16) 0%, rgba(0, 0, 0, 0.55) 72%);
}

.ki-panel {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 0.55rem;
  min-width: 20rem;
  max-width: 34rem;
  padding: 1.2rem 2.2rem 1.4rem;
  border-radius: 14px;
  border: 1px solid rgba(255, 255, 255, 0.14);
  background: rgba(10, 12, 16, 0.86);
  box-shadow: 0 18px 60px rgba(0, 0, 0, 0.6);
  backdrop-filter: blur(8px);
  text-align: center;
}

.ki-mode {
  font-size: 0.72rem;
  font-weight: 700;
  letter-spacing: 0.22em;
  color: #ff9b3d;
  text-transform: uppercase;
}

.ki-name {
  font-size: 1.85rem;
  font-weight: 800;
  line-height: 1.15;
  color: #ffffff;
  text-shadow: 0 2px 10px rgba(0, 0, 0, 0.65);
}

.ki-class {
  --ki-color: #7a8797;
  display: inline-flex;
  align-items: stretch;
  overflow: hidden;
  border-radius: 7px;
  margin-top: 0.15rem;
  background: #ffffff;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.35);
}

.ki-class-letter {
  display: flex;
  align-items: center;
  justify-content: center;
  min-width: 4.4rem;
  padding: 0.35rem 0.9rem;
  background: var(--ki-color);
  color: #ffffff;
  font-size: 2rem;
  font-weight: 900;
  letter-spacing: 0.02em;
}

.ki-class-power {
  display: flex;
  align-items: center;
  padding: 0.35rem 1rem;
  background: #ffffff;
  color: #12151a;
  font-size: 1.35rem;
  font-weight: 800;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.ki-class-d { --ki-color: #4aa3df; }
.ki-class-c { --ki-color: #d9a916; }
.ki-class-b { --ki-color: #f2994a; }
.ki-class-a { --ki-color: #eb5757; }
.ki-class-s1 { --ki-color: #bb6bd9; }
.ki-class-s2 { --ki-color: #2d9cdb; }
.ki-class-x { --ki-color: #6fcf97; }
.ki-class-unknown { --ki-color: #4b5563; }

.ki-class-c .ki-class-letter { color: #1a1608; }
.ki-class-x .ki-class-letter { color: #0f2417; }

.ki-fade-enter-active,
.ki-fade-leave-active {
  transition: opacity 0.28s ease, transform 0.28s ease;
}

.ki-fade-enter-from,
.ki-fade-leave-to {
  opacity: 0;
  transform: translateY(8px) scale(0.98);
}
</style>
