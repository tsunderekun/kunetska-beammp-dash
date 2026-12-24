import { ref } from 'vue'

// Sphere / powerup sound volume. The value is a percentage in the HUD and a
// 0..1 fraction in Lua, which persists it in /settings/kunetskaEvents_sounds.json.
export function createSounds(core) {
  const { engineLua } = core

  const sphereVolume = ref(100)
  let sphereRetry = 0
  let sphereRetryTimer = null
  let sphereTouched = false

  function clearSphereRetry() {
    if (sphereRetryTimer) {
      clearTimeout(sphereRetryTimer)
      sphereRetryTimer = null
    }
  }

  function applySphereValue(value) {
    const n = Number(value)
    if (!Number.isFinite(n)) return false
    const fraction = Math.max(0, Math.min(1, n > 1 ? n / 100 : n))
    sphereVolume.value = Math.max(0, Math.min(100, Math.round(fraction * 100)))
    return true
  }

  function loadSphereVolume() {
    // modScript defines a returning stub (1.0), so a direct call is safe while
    // the Lua extension is still loading. Retry until the persisted value
    // arrives or the budget is spent, without overwriting a user drag.
    if (sphereTouched) return
    engineLua('ke_uiGetSphereVolume()', (vol) => {
      if (sphereTouched) return
      const ok = applySphereValue(vol)
      if (ok && sphereVolume.value !== 100) {
        sphereRetry = 0
        clearSphereRetry()
        return
      }
      if (sphereRetry < 5) {
        sphereRetry += 1
        clearSphereRetry()
        sphereRetryTimer = setTimeout(() => {
          sphereRetryTimer = null
          loadSphereVolume()
        }, 1000)
      }
    })
  }

  function reloadSphereVolume() {
    sphereRetry = 0
    clearSphereRetry()
    loadSphereVolume()
  }

  function onSphereVolumeInput(event) {
    const raw = Number(event?.target?.value ?? sphereVolume.value)
    const value = Number.isFinite(raw)
      ? Math.max(0, Math.min(100, Math.round(raw)))
      : sphereVolume.value
    sphereVolume.value = value
    sphereTouched = true
    clearSphereRetry()
    engineLua(`ke_uiSetSphereVolume(${value / 100})`)
  }

  return { sphereVolume, loadSphereVolume, reloadSphereVolume, onSphereVolumeInput,
    clearSphereRetry, applySphereValue }
}
