import { ref } from 'vue'

export function createMusic(core) {
  const { engineLua, luaBool } = core

const musicVolume = ref(65)
const musicMuted = ref(false)
const musicAvailable = ref(false)
// Settled "empty playlist" state: probe budget spent, no local race playlist;
// one compact muted line instead of dead controls, never flashed during the probe.
const musicNoTracks = ref(false)
// Autoplay policy hint: shown only while the browser refuses to start the
// soundtrack before the first gesture. It never blocks game input.
const musicHintVisible = ref(false)
const radioAvailable = ref(false)
const radioPlaying = ref(false)

// Local mirror of what the race soundtrack should sound like. Lua is the
// source of truth (it persists the volume) and pushes it through KunetskaMusic,
// but the HUD updates the element immediately so the slider never feels laggy.
const musicGain = { volume: 0.65, muted: false, ducked: false }

let musicRetry = 0
let musicRetryTimer = null

// One HTMLAudioElement for the whole race soundtrack, created here and only
// started once a KunetskaMusic { action = "start" } arrives. Playback happens in
// the CEF layer, so the game's cabin audio filter never touches it.
let musicPlayer = null
let musicTracks = []
let musicIndex = -1
let musicSignature = ''
let musicBlobUrl = null, musicXhr = null
// Bumped whenever a load is superseded (new track, skip, stop, unmount); a
// response that lands afterwards knows it is stale and does nothing.
let musicLoadSeq = 0
// Every track may fail once (bad path, decoder); stop re-requesting after a
// full failed cycle instead of hammering the VFS.
let musicFailStreak = 0
let musicNeedsGesture = false
let musicGestureArmed = false
// The src whose failure was already handled, so a play() rejection and the
// element's own error event cannot skip two tracks for one bad file.
// Only the race soundtrack uses a server-seeded order; driver radio is a local
// playlist handed over by Lua on demand and never syncs with other players.
let musicSkippedSrc = ''
let radioMode = false
let radioTracks = []
let pendingRadioStart = false
let musicOwner = '', raceMusicActive = false

function resetMusicRetries() {
  // A late extension load (or a fresh KunetskaMusic start) proves the music
  // API exists now, so give the state probe a fresh budget instead of
  // leaving the volume/mute controls empty for the rest of the session.
  musicRetry = 0
  if (musicRetryTimer) {
    clearTimeout(musicRetryTimer)
    musicRetryTimer = null
  }
}
function loadMusicGain() {
  // Persisted volume/mute live in Lua even with an empty local playlist.
  engineLua('ke_uiGetMusicVolume()', (vol) => {
    const volume = Number(vol)
    if (!Number.isFinite(volume)) return
    musicGain.volume = clamp01(volume, musicGain.volume)
    musicVolume.value = Math.max(0, Math.min(100, Math.round(musicGain.volume * 100)))
    applyMusicGain()
  })
  engineLua('ke_uiIsMusicMuted()', (muted) => {
    musicGain.muted = luaBool(muted)
    musicMuted.value = musicGain.muted
    applyMusicGain()
  })
}
function loadMusicState() {
  // modScript defines safe stubs for these globals, so a direct call is safe
  // even while the Lua extension is still loading. engineLua only accepts a
  // simple function-call statement, not an `or` expression.
  loadMusicGain()
  engineLua('ke_uiHasRaceMusic()', (result) => {
    musicAvailable.value = luaBool(result)
    if (!musicAvailable.value) {
      if (musicRetry < 10) {
        musicRetry += 1
        musicRetryTimer = setTimeout(() => {
          musicRetryTimer = null
          loadMusicState()
        }, 1000)
      } else {
        // The probe budget is spent and the folder is still empty: this is the
        // settled no-tracks state, not a loading state. A later KunetskaMusic
        // start or remount re-probes and can turn it back off.
        musicNoTracks.value = true
      }
      return
    }
    musicRetry = 0
    musicNoTracks.value = false
    engineLua('ke_radio_request()')
  })
}
function setMusicHint(show) {
  const next = show === true
  if (musicHintVisible.value === next) return
  musicHintVisible.value = next
}

function onMusicHintClick() {
  // The click itself is the gesture that unlocks playback; the global
  // capture listener may already have handled it, so this is a safe retry.
  if (!musicNeedsGesture) {
    setMusicHint(false)
    return
  }
  onMusicGesture()
}

function onMusicVolume(event) {
  const value = Math.max(0, Math.min(100, Math.round(Number(event?.target?.value ?? musicVolume.value))))
  musicVolume.value = value
  if (value > 0 && musicMuted.value) {
    musicMuted.value = false
    engineLua('ke_uiSetMusicMuted(false)')
  }
  const fraction = value / 100
  // Playback lives here, so the element must follow the slider right away.
  // Lua still persists the value and replies with its own volume event.
  musicGain.volume = fraction
  musicGain.muted = musicMuted.value
  applyMusicGain()
  engineLua(`ke_uiSetMusicVolume(${fraction})`)
}

function toggleMusicMute() {
  musicMuted.value = !musicMuted.value
  const muted = musicMuted.value
  musicGain.muted = muted
  // Unmuting restores the level the slider shows; the mute echo itself never
  // rewrites the slider (see readMusicGain).
  syncMusicHud()
  applyMusicGain()
  engineLua(`ke_uiSetMusicMuted(${muted})`)
}

/* ===== Race soundtrack: HTML5 audio in the CEF layer ===== */
// Roadwave's approach: read the whole file over XHR, play it from a blob URL.
// A blob cannot be re-requested by the media element, so the game's local://
// handler never has to serve a range request mid-track (and the cabin audio
// filter, which only sees engine/cluster sounds, cannot muffle it).

function clamp01(value, fallback) {
  const n = Number(value)
  if (!Number.isFinite(n)) return fallback
  return Math.max(0, Math.min(1, n))
}

function applyMusicGain() {
  if (!musicPlayer) return
  const ducked = musicGain.ducked ? 0.25 : 1
  const level = musicGain.muted ? 0 : musicGain.volume * ducked
  try { musicPlayer.volume = Math.max(0, Math.min(1, level)) } catch (err) {
    // A detached element can reject an out-of-range write in some engines.
  }
}

function readMusicGain(payload) {
  if (!payload || typeof payload !== 'object') return
  const muted = payload.muted === undefined
    ? musicGain.muted
    : (payload.muted === true || payload.muted === 1 || payload.muted === '1')
  if (payload.volume !== undefined && payload.volume !== null && payload.volume !== '') {
    const next = clamp01(payload.volume, musicGain.volume)
    // A mute echo may carry volume 0 while the level the user picked is still
    // meaningful. Keep the level so unmuting is not silent and the slider
    // does not snap to 0 behind the user's back.
    if (!(muted && next === 0 && musicGain.volume > 0)) {
      musicGain.volume = next
    }
  }
  if (payload.muted !== undefined) {
    musicGain.muted = muted
  }
  if (payload.ducked !== undefined) {
    musicGain.ducked = payload.ducked === true || payload.ducked === 1 || payload.ducked === '1'
  }
}

function syncMusicHud() {
  // Lua persists these values and pushes them back, so the HUD follows it.
  musicVolume.value = Math.round(clamp01(musicGain.volume, musicVolume.value / 100) * 100)
  musicMuted.value = musicGain.muted
}

function revokeMusicBlob() {
  if (!musicBlobUrl) return
  try {
    URL.revokeObjectURL(musicBlobUrl)
  } catch (err) {
    // Already gone or the URL API is unavailable; nothing to clean up.
  }
  musicBlobUrl = null
}

function musicPathCandidates(path) {
  const raw = String(path || '').trim()
  if (!raw) return []
  // The VFS path normally arrives as "/art/sound/..."; the game's own UI asks
  // for that exact string. Try it as given first, then the leading-slash and
  // local:// forms so a different mount layout still works.
  const list = [raw]
  if (raw.charAt(0) !== '/') list.push(`/${raw}`)
  if (!raw.startsWith('local://')) {
    list.push(raw.startsWith('/') ? `local://local${raw}` : `local://local/${raw}`)
  }
  return list
}

function musicBlobType(path) {
  const lower = String(path || '').toLowerCase()
  if (lower.endsWith('.mp3')) return 'audio/mpeg'
  if (lower.endsWith('.wav')) return 'audio/wav'
  if (lower.endsWith('.flac')) return 'audio/flac'
  if (lower.endsWith('.m4a') || lower.endsWith('.aac')) return 'audio/mp4'
  // The optional local race playlist is normally ogg vorbis; mp3 also works.
  return 'audio/ogg'
}

function startMusicPlayback() {
  if (!musicPlayer) return
  const src = musicPlayer.getAttribute('src')
  if (!src) return
  // Remember which load asked for playback. A load that was superseded must
  // not skip anything: the element's own error event already advanced the
  // playlist for the failed file, and a second skip would jump two tracks.
  const seq = musicLoadSeq
  let result
  try {
    result = musicPlayer.play()
  } catch (err) {
    result = null
  }
  const onPlayed = () => {
    if (seq !== musicLoadSeq) return
    musicNeedsGesture = false
    setMusicHint(false)
  }
  const onFailed = (err) => {
    const name = err && err.name ? String(err.name) : ''
    // A load that was superseded by the next track aborts the old play().
    if (name === 'AbortError') return
    if (seq !== musicLoadSeq) return
    if (!musicPlayer || musicPlayer.getAttribute('src') !== src) return
    if (name === 'NotAllowedError' || name === 'SecurityError') {
      // Autoplay policy: the game UI has not seen a gesture yet. The track is
      // not lost; the next click or key starts it. Reported once, not looped.
      musicNeedsGesture = true
      setMusicHint(true)
      armMusicGesture()
      return
    }
    // Any other refusal means this file cannot play as attached; move on.
    musicNeedsGesture = false
    skipMusicTrack(seq)
  }
  if (!result) return
  if (typeof result.then === 'function') {
    result.then(onPlayed, onFailed)
  } else if (typeof result.catch === 'function') {
    result.catch(onFailed)
  }
}

function onMusicGesture() {
  disarmMusicGesture()
  if (!musicNeedsGesture) return
  musicNeedsGesture = false
  startMusicPlayback()
}

function onMusicPlaying() {
  // The element confirms audible playback: the gesture hint is obsolete and
  // the failed-track streak is broken only once a track actually plays.
  musicNeedsGesture = false
  musicFailStreak = 0
  setMusicHint(false)
  if (radioMode) radioPlaying.value = true
}

function requestRadioTracks() {
  engineLua('ke_radio_request()')
}

function startRadio(index = 0) {
  if (!radioTracks.length || raceMusicActive) return false
  stopRaceMusic()
  musicOwner = 'radio'
  radioMode = true
  musicSignature = 'radio|' + radioTracks.join('|')
  musicTracks = radioTracks.slice()
  musicFailStreak = 0
  radioPlaying.value = true
  playMusicTrack(Number.isFinite(index) ? index : 0)
  return true
}

function toggleRadio() {
  if (raceMusicActive) return
  if (radioMode && musicPlayer) {
    if (musicPlayer.paused) {
      radioPlaying.value = true
      startMusicPlayback()
    } else {
      radioPlaying.value = false
      try { musicPlayer.pause() } catch (err) {}
    }
    return
  }
  if (!radioTracks.length) {
    pendingRadioStart = true
    radioPlaying.value = true
    requestRadioTracks()
    return
  }
  radioPlaying.value = true
  startRadio(musicIndex >= 0 ? musicIndex : 0)
}

function radioStep(delta) {
  if (raceMusicActive) return
  if (!radioTracks.length) {
    pendingRadioStart = true
    radioPlaying.value = true
    requestRadioTracks()
    return
  }
  if (!radioMode) {
    radioPlaying.value = true
    const total = radioTracks.length
    startRadio(delta < 0 ? total - 1 : (total > 1 ? 1 : 0))
    return
  }
  if (!musicTracks.length || !musicPlayer) {
    radioPlaying.value = true
    startRadio(0)
    return
  }
  radioPlaying.value = true
  playMusicTrack(musicIndex + delta)
}

function applyRadioEvent(payload) {
  if (!payload || typeof payload !== 'object') return
  const list = Array.isArray(payload.tracks)
    ? payload.tracks.map(track => String(track ?? '').trim()).filter(Boolean)
    : []
  // Driver radio plays a fresh shuffle on every list; 0/1 tracks stay as-is.
  for (let i = list.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1)), tmp = list[i]; list[i] = list[j]; list[j] = tmp
  }
  radioTracks = list
  radioAvailable.value = radioTracks.length > 0
  if (pendingRadioStart) {
    pendingRadioStart = false
    if (radioTracks.length && !raceMusicActive) {
      radioPlaying.value = true
      startRadio(0)
    } else {
      radioPlaying.value = false
    }
  }
  // An empty rescan ends a running/paused radio session; never a race soundtrack.
  if (!radioTracks.length && radioMode && !raceMusicActive) stopRaceMusic()
}

function armMusicGesture() {
  if (musicGestureArmed) return
  musicGestureArmed = true
  // mousedown alone does not always grant activation; pointerdown and keydown
  // do, and click is a harmless extra net for engines that only count that.
  document.addEventListener('pointerdown', onMusicGesture, true)
  document.addEventListener('keydown', onMusicGesture, true)
  document.addEventListener('click', onMusicGesture, true)
}

function disarmMusicGesture() {
  if (!musicGestureArmed) return
  musicGestureArmed = false
  document.removeEventListener('pointerdown', onMusicGesture, true)
  document.removeEventListener('keydown', onMusicGesture, true)
  document.removeEventListener('click', onMusicGesture, true)
}

function attachMusicBuffer(buffer, path) {
  if (!musicPlayer) return
  musicNeedsGesture = false
  musicSkippedSrc = ''
  const previous = musicBlobUrl
  let nextUrl = null
  try {
    nextUrl = URL.createObjectURL(new Blob([buffer], { type: musicBlobType(path) }))
  } catch (err) {
    nextUrl = null
  }
  musicBlobUrl = nextUrl
  try {
    // A blob is preferred; streaming the path is the fallback when the browser
    // refuses to wrap the bytes (rare) so one bad read cannot mute the race.
    musicPlayer.src = nextUrl || path
  } catch (err) {
    revokeMusicBlob()
    if (previous) {
      try {
        URL.revokeObjectURL(previous)
      } catch (revokeErr) {
        // Nothing left to revoke.
      }
    }
    skipMusicTrack()
    return
  }
  // Attach first, revoke second: revoking the URL the element already holds
  // can fault the load that is running.
  if (previous) {
    try {
      URL.revokeObjectURL(previous)
    } catch (err) {
      // Nothing left to revoke.
    }
  }
  applyMusicGain()
  startMusicPlayback()
}

function skipMusicTrack(seq) {
  if (seq !== undefined && seq !== musicLoadSeq) return
  if (!musicTracks.length) return
  musicSkippedSrc = musicPlayer ? (musicPlayer.getAttribute('src') || '') : ''
  musicFailStreak += 1
  if (musicFailStreak >= musicTracks.length) {
    musicFailStreak = 0
    // Every track failed once. Stay quiet instead of re-requesting forever;
    // a new start event retries the playlist.
    try { if (musicPlayer) musicPlayer.pause() } catch (err) {
      // Element already detached.
    }
    if (radioMode) {
      radioPlaying.value = false
      radioMode = false
      musicOwner = ''
    }
    return
  }
  playMusicTrack(musicIndex + 1)
}

function loadMusicTrack(seq, index, attempt) {
  if (seq !== musicLoadSeq || !musicTracks.length) return
  const paths = musicPathCandidates(musicTracks[index])
  if (!paths.length || attempt >= paths.length) {
    skipMusicTrack(seq)
    return
  }
  const path = paths[attempt]
  let xhr = null
  const fail = () => {
    if (seq !== musicLoadSeq) return
    if (xhr && musicXhr === xhr) musicXhr = null
    try { console.warn('[KunetskaMusic] track load failed:', path) } catch (err) {}
    if (attempt + 1 < paths.length) {
      loadMusicTrack(seq, index, attempt + 1)
    } else {
      skipMusicTrack(seq)
    }
  }

  try {
    xhr = new XMLHttpRequest()
    xhr.open('GET', path, true)
  } catch (err) {
    fail()
    return
  }

  xhr.responseType = 'arraybuffer'
  xhr.timeout = 15000
  xhr.onload = () => {
    if (seq !== musicLoadSeq) return
    if (musicXhr === xhr) musicXhr = null
    const buffer = xhr.response
    // A custom scheme need not report 200; the bytes are the real test.
    if (!buffer || !buffer.byteLength) {
      fail()
      return
    }
    attachMusicBuffer(buffer, path)
  }
  xhr.onerror = fail
  xhr.ontimeout = fail
  xhr.onabort = () => {
    // stop()/the next track already bumped the sequence; just drop the handle.
    if (musicXhr === xhr) musicXhr = null
  }

  musicXhr = xhr
  try {
    xhr.send()
  } catch (err) {
    fail()
  }
}

function playMusicTrack(index) {
  if (!musicPlayer || !musicTracks.length) return
  const total = musicTracks.length
  musicIndex = ((Math.trunc(index) % total) + total) % total
  if (musicXhr) {
    try {
      musicXhr.abort()
    } catch (err) {
      // Request already settled.
    }
    musicXhr = null
  }
  const seq = ++musicLoadSeq
  loadMusicTrack(seq, musicIndex, 0)
}

function stopRaceMusic() {
  // Invalidate every in-flight load before tearing the element down.
  musicLoadSeq += 1
  radioMode = false
  radioPlaying.value = false
  musicOwner = ''
  raceMusicActive = false
  if (musicXhr) {
    try {
      musicXhr.abort()
    } catch (err) {
      // Request already settled.
    }
    musicXhr = null
  }
  musicTracks = []
  musicIndex = -1
  musicSignature = ''
  musicFailStreak = 0
  musicNeedsGesture = false
  musicSkippedSrc = ''
  setMusicHint(false)
  disarmMusicGesture()
  if (musicPlayer) {
    try {
      musicPlayer.pause()
    } catch (err) {
      // Element already detached.
    }
    try {
      musicPlayer.removeAttribute('src')
    } catch (err) {
      // Nothing attached.
    }
    try {
      // Dropping the source releases the media; rewinding is pointless
      // because every track attaches a fresh src.
      musicPlayer.load()
    } catch (err) {
      // Loading an empty element is allowed to fail quietly.
    }
  }
  revokeMusicBlob()
}

function startRaceMusic(payload) {
  pendingRadioStart = false
  const tracks = Array.isArray(payload?.tracks)
    ? payload.tracks.map(track => String(track ?? '').trim()).filter(Boolean)
    : []
  if (!tracks.length) {
    stopRaceMusic()
    return
  }

  raceMusicActive = true
  musicOwner = 'race'
  radioMode = false
  radioPlaying.value = false
  readMusicGain(payload)
  if (musicAvailable.value === false) musicAvailable.value = true
  musicNoTracks.value = false
  syncMusicHud()
  applyMusicGain()

  const signature = tracks.join('|')
  // A repeated start for the list already playing (Lua safety re-sends) must
  // not restart the song that is halfway through.
  if (signature === musicSignature
      && musicPlayer
      && musicPlayer.getAttribute('src')
      && (!musicPlayer.paused || musicNeedsGesture)) {
    return
  }

  musicSignature = signature
  musicTracks = tracks
  musicIndex = 0
  musicFailStreak = 0
  playMusicTrack(0)
}

function onMusicEnded() {
  if (!musicTracks.length) return
  // Wrap at the end of the list, so a single track loops on itself.
  if (radioMode) radioPlaying.value = true
  playMusicTrack(musicIndex + 1)
}

function onMusicError() {
  if (!musicPlayer) return
  // stop() deliberately clears the source; the element complaining about an
  // empty src is not a broken track and must not advance the playlist.
  const src = musicPlayer.getAttribute('src')
  if (!src) return
  // One bad file is one skip, whether play() or the media pipeline noticed it.
  if (src === musicSkippedSrc) return
  skipMusicTrack()
}

function applyMusicEvent(payload) {
  if (!payload || typeof payload !== 'object') return
  const action = String(payload.action || '')
  // Any KunetskaMusic event proves the extension is loaded now, even if the
  // initial state probe already exhausted its retries.
  resetMusicRetries()
  switch (action) {
    case 'start': {
      const stateMissing = !musicAvailable.value
      startRaceMusic(payload)
      // Controls may still be empty after a probe that gave up before the
      // extension loaded; fetch the persisted volume/mute once it is here.
      if (stateMissing) loadMusicState()
      break
    }
    case 'stop':
      // Server stop/empty events belong to the race soundtrack only; a local
      // radio session playing instead of the race must keep playing.
      if (raceMusicActive || musicOwner === 'race') stopRaceMusic()
      break
    case 'radio':
      applyRadioEvent(payload)
      break
    case 'empty':
      // Lua rescanned and the optional playlist is gone: drop the player and
      // swap the controls for the compact no-tracks state instead of leaving
      // a dead slider on screen. A later start brings everything back.
      stopRaceMusic()
      radioTracks = []
      radioAvailable.value = false
      pendingRadioStart = false
      musicAvailable.value = false
      musicNoTracks.value = true
      break
    case 'volume':
      readMusicGain(payload)
      syncMusicHud()
      applyMusicGain()
      break
    case 'duck':
      readMusicGain(payload)
      applyMusicGain()
      break
    default:
      // Unknown actions are ignored so a newer Lua client cannot break the UI.
      break
  }
}

function initRaceMusic() {
  if (musicPlayer) return
  try {
    musicPlayer = new Audio()
  } catch (err) {
    musicPlayer = null
    return
  }
  musicPlayer.preload = 'auto'
  musicPlayer.addEventListener('ended', onMusicEnded)
  musicPlayer.addEventListener('error', onMusicError)
  musicPlayer.addEventListener('playing', onMusicPlaying)
  applyMusicGain()
}

function disposeRaceMusic() {
  stopRaceMusic()
  radioTracks = []
  radioAvailable.value = false
  pendingRadioStart = false
  if (musicPlayer) {
    musicPlayer.removeEventListener('ended', onMusicEnded)
    musicPlayer.removeEventListener('error', onMusicError)
    musicPlayer.removeEventListener('playing', onMusicPlaying)
  }
  musicPlayer = null
}

  return { musicVolume, musicMuted, musicAvailable, musicNoTracks, musicHintVisible, radioAvailable, radioPlaying,
    musicGain, musicRetry, musicRetryTimer, musicPlayer, musicTracks, musicIndex, musicSignature,
    musicBlobUrl, musicXhr, musicLoadSeq, musicFailStreak, musicNeedsGesture, musicGestureArmed,
    musicSkippedSrc, resetMusicRetries, loadMusicGain, loadMusicState, setMusicHint, onMusicHintClick,
    onMusicVolume, toggleMusicMute, clamp01, applyMusicGain, readMusicGain, syncMusicHud,
    revokeMusicBlob, musicPathCandidates, musicBlobType, startMusicPlayback, onMusicGesture,
    onMusicPlaying, armMusicGesture, disarmMusicGesture, attachMusicBuffer, skipMusicTrack,
    loadMusicTrack, playMusicTrack, stopRaceMusic, startRaceMusic, onMusicEnded, onMusicError,
    requestRadioTracks, startRadio, toggleRadio, radioStep, applyRadioEvent,
    applyMusicEvent, initRaceMusic, disposeRaceMusic }
}
