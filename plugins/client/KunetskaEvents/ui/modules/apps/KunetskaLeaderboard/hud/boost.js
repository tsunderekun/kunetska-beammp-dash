import { computed, ref } from 'vue'

export function createBoost(core, state) {
  const { engineLua, luaBool, toNumber } = core
  const { recoverCooldown } = state

// Accumulated catch-up boost panel. Lua owns the numbers and pushes them via
// the KunetskaBoost event; the bar/pips are pure presentation.
const boostVisible = ref(false)
const boostCharges = ref(0)
const boostMax = ref(3)
const boostProgress = ref(0)
const boostLevel = ref(0)
// 0..1 scale factor; the bar animates with transform: scaleX() instead of width.
const boostBarPct = computed(() => Math.max(0, Math.min(1, boostProgress.value)))

let recoverTimer = null

/* ===== Accumulated catch-up boost ===== */
// Payload from Lua: { charges, max, progress, level, active }.
function applyBoost(payload) {
  if (!payload || typeof payload !== 'object') return
  const active = luaBool(payload.active)
  const max = Math.max(1, Math.round(toNumber(payload.max, 3)))
  const charges = Math.max(0, Math.min(max, Math.round(toNumber(payload.charges, 0))))
  boostMax.value = max
  boostCharges.value = charges
  boostProgress.value = Math.max(0, Math.min(1, toNumber(payload.progress, 0)))
  boostLevel.value = Math.max(0, Math.round(toNumber(payload.level, 0)))
  boostVisible.value = active
  if (!active) {
    // A stop/reset sends active=false: clear the counters so the next race
    // starts clean even if the panel was mid-animation.
    boostCharges.value = 0
    boostProgress.value = 0
    boostLevel.value = 0
  }
}

function resetBoostPanel() {
  boostVisible.value = false
  boostCharges.value = 0
  boostProgress.value = 0
  boostLevel.value = 0
}

function useBoost() {
  // modScript defines a no-op stub, so this is safe before the extension
  // finishes loading. engineLua accepts only a plain function-call statement.
  engineLua('ke_use_boost()')
}

/* ===== Stuck recovery (server-mediated) ===== */
function clearRecoverTimer() {
  if (!recoverTimer) return
  clearInterval(recoverTimer)
  recoverTimer = null
}

function clearRecoverCooldown() {
  recoverCooldown.value = 0
  clearRecoverTimer()
}

function startRecoverCooldown() {
  clearRecoverTimer()
  recoverCooldown.value = 5
  recoverTimer = setInterval(() => {
    if (recoverCooldown.value <= 1) {
      recoverCooldown.value = 0
      clearRecoverTimer()
    } else {
      recoverCooldown.value -= 1
    }
  }, 1000)
}

function useRecover() {
  if (recoverCooldown.value > 0) return
  // modScript defines a no-op stub, safe before the extension finishes loading.
  engineLua('ke_recover_car()')
  startRecoverCooldown()
}

  return { boostVisible, boostCharges, boostMax, boostProgress, boostLevel, boostBarPct,
    recoverTimer, applyBoost, resetBoostPanel, useBoost, clearRecoverTimer,
    clearRecoverCooldown, startRecoverCooldown, useRecover }
}
