import { computed, ref } from 'vue'

export function createAbilities(core, state) {
  const { engineLua, t, toNumber } = core
  const { phase } = state

// Class abilities: roster and cooldowns pushed by Lua through KunetskaAbilities.
// The server roster is the source of truth; the HUD only ticks the displayed
// seconds down between roster packets. Slots are also bound to Alt+1..Alt+5
// input actions in Lua, so the panel only needs clicks.
const ABILITY_INFO = {
  nitro: {
    name: ['Форсаж', 'Nitro'],
    desc: ['Рывок вперёд (+55 км/ч)', 'Forward burst (+55 km/h)'],
  },
  shield: {
    name: ['Щит', 'Shield'],
    desc: ['10 с: блокирует саботаж и первый таран', '10 s: blocks sabotage and the first ram'],
  },
  freeze_rival: {
    name: ['Стоп-соперник', 'Freeze Rival'],
    desc: ['Замораживает лучшего соперника на 2 с', 'Freezes the top rival for 2 s'],
  },
  misfire: {
    name: ['Троит двигатель', 'Engine Misfire'],
    desc: ['Двигатель соперника троит 10 с', 'Rival engine misfires for 10 s'],
  },
  fuel_leak: {
    name: ['Течь топлива', 'Fuel Leak'],
    desc: ['У соперника утекает топливо 15 с', 'Rival leaks fuel for 15 s'],
  },
  flat_tire: {
    name: ['Прокол колеса', 'Flat Tire'],
    desc: ['Пробивает сопернику колесо', 'Flattens a rival tire'],
  },
  trampoline: {
    name: ['Трамплин', 'Trampoline'],
    desc: ['Подбрасывает машину трамплином на 25°', 'Launches the car off a 25° ramp'],
  },
}
const abilityShow = ref(false)
const abilityList = ref([])
const abilitiesVisible = computed(() => abilityShow.value && phase.value === 'racing' && abilityList.value.length > 0)

let abilityTimer = null

/* ===== Class abilities ===== */
function abilityInfo(id) {
  return Object.prototype.hasOwnProperty.call(ABILITY_INFO, id) ? ABILITY_INFO[id] : null
}

function abilityName(id) {
  const info = abilityInfo(id)
  return info ? t(info.name[0], info.name[1]) : String(id || '')
}

function abilityDesc(id) {
  const info = abilityInfo(id)
  return info ? t(info.desc[0], info.desc[1]) : ''
}

function abilityTone(id) {
  return (id === 'nitro' || id === 'shield' || id === 'trampoline') ? 'buff' : 'attack'
}

// 0..1 share of the cooldown still remaining, used by the conic-gradient ring
// that darkens only the outer arc while the icon stays visible.
function abilityCoolPct(item) {
  if (!item) return 0
  const remaining = Math.max(0, toNumber(item.remaining, 0))
  const cooldown = Math.max(0, toNumber(item.cooldown, 0))
  if (remaining <= 0 || cooldown <= 0) return 0
  return Math.max(0, Math.min(1, remaining / cooldown))
}

function abilityTitle(item) {
  if (!item) return ''
  const parts = []
  const name = abilityName(item.id)
  if (name) parts.push(name)
  const desc = abilityDesc(item.id)
  if (desc) parts.push(desc)
  const cooldown = Math.max(0, Math.round(toNumber(item.cooldown, 0)))
  // A zero cooldown means "no recharge": omit it instead of announcing 0 s.
  if (cooldown > 0) parts.push(`${t('Кулдаун', 'Cooldown')} ${cooldown} ${t('с', 's')}`)
  parts.push(`Alt+${item.slot}`)
  if (item.remaining > 0) {
    parts.push(t(`перезарядка ${item.remaining} с`, `cooldown ${item.remaining} s`))
  }
  return parts.join(' · ')
}

function clearAbilityTimer() {
  if (!abilityTimer) return
  clearInterval(abilityTimer)
  abilityTimer = null
}

function hideAbilities() {
  clearAbilityTimer()
  abilityShow.value = false
  abilityList.value = []
}

function startAbilityTimer() {
  if (abilityTimer) return
  abilityTimer = setInterval(() => {
    let any = false
    for (const item of abilityList.value) {
      if (item.remaining > 0) {
        item.remaining = Math.max(0, item.remaining - 1)
        if (item.remaining > 0) any = true
      }
    }
    if (!any) clearAbilityTimer()
  }, 1000)
}

function applyAbilities(payload) {
  if (!payload || typeof payload !== 'object' || payload.show === false) {
    hideAbilities()
    return
  }
  const raw = Array.isArray(payload.abilities) ? payload.abilities : []
  const list = []
  for (const entry of raw) {
    if (!entry || typeof entry !== 'object') continue
    const id = String(entry.id || '')
    if (!abilityInfo(id)) continue
    const slot = Math.max(1, Math.min(5, Math.round(toNumber(entry.slot, list.length + 1))))
    const cooldown = Math.max(0, Math.min(3600, Math.round(toNumber(entry.cooldown, 0))))
    // No cooldown means the slot is always ready: drop any stale remaining
    // value instead of clamping it to an hour-long virtual recharge.
    const remaining = cooldown > 0
      ? Math.max(0, Math.min(cooldown, Math.round(toNumber(entry.remaining, 0))))
      : 0
    list.push({ id, slot, cooldown, remaining })
    if (list.length >= 5) break
  }
  if (!list.length) {
    hideAbilities()
    return
  }
  abilityShow.value = true
  abilityList.value = list
  if (list.some(item => item.remaining > 0)) startAbilityTimer()
  else clearAbilityTimer()
}

function useAbility(item) {
  if (!item || item.remaining > 0) return
  if (phase.value !== 'racing') return
  const slot = Math.round(toNumber(item.slot, 0))
  if (slot < 1 || slot > 5) return
  // modScript keeps a no-op stub, so an early click is never fatal.
  engineLua(`ke_use_ability(${slot})`)
}

function hideAbilitiesIfActive() {
  if (abilityShow.value || abilityList.value.length || abilityTimer) hideAbilities()
}

  return { ABILITY_INFO, abilityShow, abilityList, abilitiesVisible, abilityTimer, abilityInfo,
    abilityName, abilityDesc, abilityTone, abilityCoolPct, abilityTitle, clearAbilityTimer, hideAbilities,
    startAbilityTimer, applyAbilities, useAbility, hideAbilitiesIfActive }
}
