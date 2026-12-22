import { computed, ref } from 'vue'

export function createFairness(core) {
  const { t, toNumber } = core

// Fairness reset limit, pushed by Lua through KunetskaFairnessReset as
// { resets, limit, action }. limit 0 hides the counter; warn/dq also raises a
// compact notice. The values survive a HUD reload via ke_fairnessResetHudReady.
const fairnessResets = ref(0)
const fairnessLimit = ref(0)
const fairnessNotice = ref(null)
// Fairness cut/drag violation counter, pushed by Lua through
// KunetskaFairnessViolation as { kind, count, limit, penalty_sec, mode }.
const fairnessViolation = ref(null)
const fairnessViolationText = computed(() => {
  const v = fairnessViolation.value
  if (!v || !v.kind) return ''
  const label = v.kind === 'cut' ? t('срез', 'cut') : t('ctrl-драг', 'ctrl drag')
  const counter = v.limit > 0 ? `${v.count}/${v.limit}` : `${v.count}`
  return `${label} ${counter}`
})
const fairnessViolationTitle = computed(() => {
  const v = fairnessViolation.value
  if (!v || !v.kind) return ''
  const label = v.kind === 'cut' ? t('Срез трассы', 'Track cut') : t('Ctrl-драг', 'Ctrl drag')
  const counter = v.limit > 0 ? `${v.count}/${v.limit}` : `${v.count}`
  return `${label}: ${counter}`
})

let fairnessTimer = null

/* ===== Fairness reset limit ===== */
// Payload from Lua: { resets, limit, action }. action is "warn" (near the
// limit) or "dq" (limit exceeded). limit 0 disables the rule and hides both
// the counter and the notice.
function clearFairnessTimer() {
  if (!fairnessTimer) return
  clearTimeout(fairnessTimer)
  fairnessTimer = null
}

function hideFairnessNotice() {
  clearFairnessTimer()
  fairnessNotice.value = null
}

function showFairnessNotice(text, kind) {
  clearFairnessTimer()
  fairnessNotice.value = { text, kind }
  // A warning is a glance; a DQ must stay readable but never become a banner
  // that blocks the race view.
  fairnessTimer = setTimeout(() => {
    fairnessTimer = null
    fairnessNotice.value = null
  }, kind === 'dq' ? 8000 : 4000)
}

function resetFairnessHud() {
  clearFairnessTimer()
  fairnessResets.value = 0
  fairnessLimit.value = 0
  fairnessNotice.value = null
}

function resetFairnessViolation() {
  fairnessViolation.value = null
}

function applyFairnessViolation(payload) {
  if (!payload || typeof payload !== 'object' || !payload.kind) {
    resetFairnessViolation()
    hideFairnessNotice()
    return
  }
  const kind = String(payload.kind || '').toLowerCase()
  if (kind !== 'cut' && kind !== 'drag') {
    resetFairnessViolation()
    return
  }
  const count = Math.max(0, Math.round(toNumber(payload.count, 0)))
  const limit = Math.max(0, Math.min(10, Math.round(toNumber(payload.limit, 0))))
  const penalty = Math.max(0, Math.round(toNumber(payload.penalty_sec, 0)))
  const mode = String(payload.mode || 'penalty').toLowerCase() === 'disq' ? 'disq' : 'penalty'
  fairnessViolation.value = { kind, count, limit, penalty, mode }
  const label = kind === 'cut' ? t('Срез трассы', 'Track cut') : t('Ctrl-драг', 'Ctrl drag')
  const counter = limit > 0 ? `${count}/${limit}` : `${count}`
  if (mode === 'disq') {
    showFairnessNotice(t(`ДИСКВАЛИФИКАЦИЯ: ${label} (${counter})`,
      `DISQUALIFIED: ${label} (${counter})`), 'dq')
  } else {
    const pen = penalty > 0 ? t(` (+${penalty} с)`, ` (+${penalty} s)`) : ''
    showFairnessNotice(`${label}: ${counter}${pen}`, 'warn')
  }
}

function applyFairnessReset(payload) {
  if (!payload || typeof payload !== 'object') return
  const limit = Math.max(0, Math.min(5, Math.round(toNumber(payload.limit, 0))))
  if (limit <= 0) {
    resetFairnessHud()
    return
  }
  const resets = Math.max(0, Math.round(toNumber(payload.resets, 0)))
  const action = String(payload.action || '').toLowerCase()
  fairnessResets.value = resets
  fairnessLimit.value = limit
  if (action === 'dq') {
    showFairnessNotice(t(`ДИСКВАЛИФИКАЦИЯ: превышен лимит ресетов (${resets}/${limit})`,
      `DISQUALIFIED: reset limit exceeded (${resets}/${limit})`), 'dq')
  } else if (action === 'warn') {
    showFairnessNotice(t(`Лимит ресетов: ${resets}/${limit}`, `Reset limit: ${resets}/${limit}`), 'warn')
  } else if (fairnessNotice.value && fairnessNotice.value.kind === 'warn') {
    // A plain counter update must not leave an old warning hanging.
    hideFairnessNotice()
  }
}

  return { fairnessResets, fairnessLimit, fairnessNotice, fairnessViolation,
    fairnessViolationText, fairnessViolationTitle, fairnessTimer, clearFairnessTimer,
    hideFairnessNotice, showFairnessNotice, resetFairnessHud, resetFairnessViolation,
    applyFairnessViolation, applyFairnessReset }
}
