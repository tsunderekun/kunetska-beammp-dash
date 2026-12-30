"""Driver radio HUD logic: local playlist, pause/next/prev, race override."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.hud_assets import HUD_DIR


class DriverRadioHudTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'node is required')
    def test_radio_stops_after_full_failed_cycle(self):
        source = (HUD_DIR / 'hud' / 'music.js').read_text(encoding='utf-8')
        with tempfile.TemporaryDirectory(prefix='ke-radio-fail-') as tmp:
            root = Path(tmp)
            (root / 'package.json').write_text('{"type":"module"}', encoding='utf-8')
            (root / 'bridge.js').write_text(
                'export const ref = value => ({ value })\n', encoding='utf-8')
            (root / 'music.js').write_text(
                source.replace("from 'vue'", "from './bridge.js'"), encoding='utf-8')
            (root / 'run.js').write_text(r"""
import assert from 'node:assert/strict'
import { createMusic } from './music.js'

let playMode = 'reject'
class FakeAudio {
  constructor() {
    this.paused = true
    this._src = null
    this.listeners = {}
    ;(globalThis.__audios ||= []).push(this)
  }
  addEventListener(name, fn) { (this.listeners[name] ||= []).push(fn) }
  removeEventListener() {}
  emit(name) { for (const fn of this.listeners[name] || []) fn() }
  getAttribute(name) { return name === 'src' ? this._src : null }
  set src(value) { this._src = value }
  get src() { return this._src }
  removeAttribute(name) { if (name === 'src') this._src = null }
  load() {}
  play() {
    this.paused = false
    if (playMode === 'reject') {
      this.paused = true
      const err = new Error('cannot decode')
      err.name = 'NotSupportedError'
      return Promise.reject(err)
    }
    if (playMode === 'error') {
      this.paused = true
      this.emit('error')
      return Promise.resolve()
    }
    this.emit('playing')
    return Promise.resolve()
  }
  pause() { this.paused = true; this.emit('pause') }
}
const requests = []
globalThis.Audio = FakeAudio
globalThis.XMLHttpRequest = class {
  open(method, path) { this.path = path }
  send() {
    requests.push(this.path)
    this.response = new ArrayBuffer(8)
    if (this.onload) this.onload()
  }
  abort() {}
}
URL.createObjectURL = () => { throw new Error('no blob') }
const tick = () => new Promise(resolve => setTimeout(resolve, 0))
const music = createMusic({ engineLua: () => {}, luaBool: v => v === true })
music.initRaceMusic()
const player = globalThis.__audios[0]
const tracks = ['/art/sound/race/bad1.ogg', '/art/sound/race/bad2.ogg']

// play() rejects with a decoder error for every track: one pass, then silent.
music.toggleRadio()
music.applyMusicEvent({ action: 'radio', tracks })
await tick()
await tick()
assert.deepEqual([...requests].sort(), [...tracks].sort(), 'each bad track is requested once')
assert.equal(player.paused, true, 'player must stop after a full failed cycle')
assert.equal(music.radioPlaying.value, false, 'radio mode must clear on full failure')
await tick()
assert.equal(requests.length, 2, 'no background retry loop is allowed')

// The media element's own error event gets the same stop after one cycle.
requests.length = 0
playMode = 'error'
music.toggleRadio()
await tick()
await tick()
assert.deepEqual([...requests].sort(), [...tracks].sort(), 'error events load each track once')
assert.equal(player.paused, true, 'player stops on error-event cycle')
assert.equal(music.radioPlaying.value, false, 'radioPlaying clears on error-event cycle')
await tick()
assert.equal(requests.length, 2, 'error events must not loop requests forever')
""", encoding='utf-8')
            result = subprocess.run(['node', str(root / 'run.js')], capture_output=True,
                                    encoding='utf-8', timeout=15)
            self.assertEqual(0, result.returncode, result.stderr + result.stdout)

    @unittest.skipUnless(shutil.which('node'), 'node is required')
    def test_radio_controls_share_music_player_and_stay_local(self):
        source = (HUD_DIR / 'hud' / 'music.js').read_text(encoding='utf-8')
        with tempfile.TemporaryDirectory(prefix='ke-radio-') as tmp:
            root = Path(tmp)
            (root / 'package.json').write_text('{"type":"module"}', encoding='utf-8')
            (root / 'bridge.js').write_text(
                'export const ref = value => ({ value })\n', encoding='utf-8')
            (root / 'music.js').write_text(
                source.replace("from 'vue'", "from './bridge.js'"), encoding='utf-8')
            (root / 'run.js').write_text(r"""
import assert from 'node:assert/strict'
import { createMusic } from './music.js'

class FakeAudio {
  constructor() {
    this.paused = true
    this._src = null
    this.listeners = {}
    ;(globalThis.__audios ||= []).push(this)
  }
  addEventListener(name, fn) { (this.listeners[name] ||= []).push(fn) }
  removeEventListener(name, fn) {
    this.listeners[name] = (this.listeners[name] || []).filter(item => item !== fn)
  }
  emit(name) { for (const fn of this.listeners[name] || []) fn() }
  getAttribute(name) { return name === 'src' ? this._src : null }
  set src(value) { this._src = value }
  get src() { return this._src }
  removeAttribute(name) { if (name === 'src') this._src = null }
  load() {}
  play() {
    this.paused = false
    this.emit('playing')
    return Promise.resolve()
  }
  pause() {
    this.paused = true
    this.emit('pause')
  }
}
globalThis.Audio = FakeAudio
globalThis.XMLHttpRequest = class {
  open() {}
  send() {
    this.response = new ArrayBuffer(8)
    if (this.onload) this.onload()
  }
  abort() {}
}

let randomSeed = 0
Math.random = () => randomSeed
const commands = []
const music = createMusic({ engineLua: cmd => commands.push(cmd), luaBool: v => v === true })
URL.createObjectURL = () => { throw new Error('no blob') }
const tick = () => new Promise(resolve => setTimeout(resolve, 0))

music.initRaceMusic()
const player = globalThis.__audios[0]
music.toggleRadio()
assert.equal(music.radioAvailable.value, false)
assert.equal(music.radioPlaying.value, true)
assert.deepEqual(commands, ['ke_radio_request()'])

// With random === 0 the two-track Fisher-Yates shuffle swaps the pair.
music.applyMusicEvent({ action: 'radio', tracks: ['/art/sound/race/a.ogg', '/art/sound/race/b.ogg'] })
await tick()
assert.equal(music.radioAvailable.value, true)
assert.equal(music.radioPlaying.value, true)
assert.equal(player.getAttribute('src'), '/art/sound/race/b.ogg')
assert.equal(player.paused, false)

music.radioStep(1)
await tick()
assert.equal(player.getAttribute('src'), '/art/sound/race/a.ogg')
music.radioStep(1)
await tick()
assert.equal(player.getAttribute('src'), '/art/sound/race/b.ogg')
music.radioStep(-1)
await tick()
assert.equal(player.getAttribute('src'), '/art/sound/race/a.ogg')

// A different random value now would produce the original order if the list
// were shuffled again; pause/resume must keep the already shuffled order.
randomSeed = 0.99
music.toggleRadio()
assert.equal(player.paused, true)
assert.equal(music.radioPlaying.value, false)
music.toggleRadio()
await tick()
assert.equal(player.paused, false)
assert.equal(music.radioPlaying.value, true)
assert.equal(player.getAttribute('src'), '/art/sound/race/a.ogg')

// A race soundtrack takes the single player; the radio must not hijack it.
music.applyMusicEvent({ action: 'start', tracks: ['/art/sound/race/race.ogg'], volume: 0.65, muted: false })
await tick()
assert.equal(player.getAttribute('src'), '/art/sound/race/race.ogg')
assert.equal(music.radioPlaying.value, false)
music.toggleRadio()
music.radioStep(1)
await tick()
assert.equal(music.radioPlaying.value, false)
assert.equal(player.getAttribute('src'), '/art/sound/race/race.ogg')

// The server stop ends the race soundtrack and leaves the radio stopped too.
music.applyMusicEvent({ action: 'stop' })
assert.equal(music.radioPlaying.value, false)
assert.equal(player.getAttribute('src'), null)
assert.equal(music.radioAvailable.value, true)

// Radio resumes after the race on the existing shuffled list (not reshuffled
// with the new random value) and a late race stop must not silence it.
music.toggleRadio()
await tick()
assert.equal(music.radioPlaying.value, true)
assert.equal(player.getAttribute('src'), '/art/sound/race/b.ogg')
music.applyMusicEvent({ action: 'stop' })
await tick()
assert.equal(music.radioPlaying.value, true)
assert.equal(player.getAttribute('src'), '/art/sound/race/b.ogg')
assert.equal(player.paused, false)

// An 'empty' scan clears the local playlist and stops the player.
music.applyMusicEvent({ action: 'empty' })
assert.equal(music.radioAvailable.value, false)
assert.equal(music.radioPlaying.value, false)
assert.equal(player.getAttribute('src'), null)
assert.ok(commands.every(cmd => cmd === 'ke_radio_request()' || cmd === 'ke_uiHasRaceMusic()'
    || cmd === 'ke_uiGetMusicVolume()' || cmd === 'ke_uiIsMusicMuted()'),
  'radio must never send server sync commands: ' + JSON.stringify(commands))
""", encoding='utf-8')
            result = subprocess.run(['node', str(root / 'run.js')], capture_output=True,
                                    encoding='utf-8', timeout=15)
            self.assertEqual(0, result.returncode, result.stderr + result.stdout)


    @unittest.skipUnless(shutil.which('node'), 'node is required')
    def test_radio_shuffles_by_default_without_toggle(self):
        app_vue = (HUD_DIR / 'app.vue').read_text(encoding='utf-8')
        start = app_vue.find('class="km-radio"')
        self.assertNotEqual(-1, start, 'driver radio controls must exist in app.vue')
        end = app_vue.find('<p v-if="missionActionError"', start)
        self.assertNotEqual(-1, end, 'driver radio block must end before mission action error')
        block = app_vue[start:end]
        self.assertEqual(3, block.count('km-radio-btn'),
                         'driver radio keeps exactly prev/play-pause/next buttons')
        for forbidden in ('km-radio-volume', 'km-radio-range', 'km-radio-mute',
                          'musicVolume', 'onMusicVolume', 'toggleMusicMute'):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, block)
        for marker in (
            'km-radio-volume', 'km-radio-range', 'km-radio-mute',
        ):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, app_vue)
        for marker in (
            'class="kst-range" type="range" min="0" max="100" step="1"',
            'class="kst-music-mute"',
            ':value="musicVolume"',
            '@input="onMusicVolume"',
            '@click="toggleMusicMute"',
        ):
            with self.subTest(settings_marker=marker):
                self.assertIn(marker, app_vue)
        self.assertNotIn('shuffle', block.lower())
        self.assertNotIn('shuffle', app_vue.lower())
        self.assertNotIn('перемеш', block.lower())
        self.assertNotIn('kl-music', app_vue)

        source = (HUD_DIR / 'hud' / 'music.js').read_text(encoding='utf-8')
        with tempfile.TemporaryDirectory(prefix='ke-radio-shuffle-') as tmp:
            root = Path(tmp)
            (root / 'package.json').write_text('{"type":"module"}', encoding='utf-8')
            (root / 'bridge.js').write_text(
                'export const ref = value => ({ value })\n', encoding='utf-8')
            (root / 'music.js').write_text(
                source.replace("from 'vue'", "from './bridge.js'"), encoding='utf-8')
            (root / 'run.js').write_text(r"""
import assert from 'node:assert/strict'
import { createMusic } from './music.js'

class FakeAudio {
  constructor() {
    this.paused = true
    this._src = null
    this.listeners = {}
    ;(globalThis.__audios ||= []).push(this)
  }
  addEventListener(name, fn) { (this.listeners[name] ||= []).push(fn) }
  removeEventListener(name, fn) {
    this.listeners[name] = (this.listeners[name] || []).filter(item => item !== fn)
  }
  emit(name) { for (const fn of this.listeners[name] || []) fn() }
  getAttribute(name) { return name === 'src' ? this._src : null }
  set src(value) { this._src = value }
  get src() { return this._src }
  removeAttribute(name) { if (name === 'src') this._src = null }
  load() {}
  play() {
    this.paused = false
    this.emit('playing')
    return Promise.resolve()
  }
  pause() { this.paused = true; this.emit('pause') }
}
globalThis.Audio = FakeAudio
globalThis.XMLHttpRequest = class {
  open(method, path) { this.path = path }
  send() {
    requests.push(this.path)
    this.response = new ArrayBuffer(8)
    if (this.onload) this.onload()
  }
  abort() {}
}
URL.createObjectURL = () => { throw new Error('no blob') }

let randomSeed = 0
Math.random = () => randomSeed
const requests = []
const music = createMusic({ engineLua: () => {}, luaBool: v => v === true })
const tick = () => new Promise(resolve => setTimeout(resolve, 0))
music.initRaceMusic()
const player = globalThis.__audios[0]
const original = [
  '/art/sound/race/a.ogg',
  '/art/sound/race/b.ogg',
  '/art/sound/race/c.ogg',
  '/art/sound/race/d.ogg',
]
const tracks = original.slice()
// Fisher-Yates with random() === 0 rotates left by one: b, c, d, a.
const shuffled = [
  '/art/sound/race/b.ogg',
  '/art/sound/race/c.ogg',
  '/art/sound/race/d.ogg',
  '/art/sound/race/a.ogg',
]

music.toggleRadio()
music.applyMusicEvent({ action: 'radio', tracks })
await tick()
assert.deepEqual(tracks, original, 'received payload list must not be mutated')
assert.notDeepEqual(shuffled, original, 'fixture shuffle differs from source order')
assert.equal(music.radioPlaying.value, true)
assert.equal(player.getAttribute('src'), shuffled[0], 'radio starts on shuffled first track')

const played = [player.getAttribute('src')]
for (let i = 1; i < shuffled.length; i += 1) {
  music.radioStep(1)
  await tick()
  played.push(player.getAttribute('src'))
}
assert.deepEqual(played, shuffled, 'next walks the shuffled permutation')
assert.equal(new Set(played).size, shuffled.length, 'every track plays once per cycle')

music.radioStep(1)
await tick()
assert.equal(player.getAttribute('src'), shuffled[0], 'next wraps back to shuffled first')
music.radioStep(-1)
await tick()
assert.equal(player.getAttribute('src'), shuffled[shuffled.length - 1],
  'prev from first wraps to the last shuffled track')
player.emit('ended')
await tick()
assert.equal(player.getAttribute('src'), shuffled[0], 'ended wraps around the shuffled circle')

// Changing the random source must not reshuffle on pause/resume or restart.
randomSeed = 0.5
music.toggleRadio()
assert.equal(player.paused, true)
music.toggleRadio()
await tick()
assert.equal(player.getAttribute('src'), shuffled[0], 'resume keeps the shuffled order')

// Race soundtrack start keeps the server-seeded order and never shuffles.
// random() === 0 would swap the pair if the race list went through the shuffle.
randomSeed = 0
requests.length = 0
music.applyMusicEvent({
  action: 'start',
  tracks: ['/art/sound/race/r1.ogg', '/art/sound/race/r2.ogg'],
  volume: 0.65,
  muted: false,
})
await tick()
assert.equal(player.getAttribute('src'), '/art/sound/race/r1.ogg')
assert.deepEqual(requests, ['/art/sound/race/r1.ogg'], 'race requests source order')
player.emit('ended')
await tick()
assert.equal(player.getAttribute('src'), '/art/sound/race/r2.ogg',
  'race soundtrack keeps source order')
assert.deepEqual(requests, ['/art/sound/race/r1.ogg', '/art/sound/race/r2.ogg'],
  'race requests source order across tracks')

// After the race stop the radio restarts on the existing shuffled list.
music.applyMusicEvent({ action: 'stop' })
await tick()
music.toggleRadio()
await tick()
assert.equal(player.getAttribute('src'), shuffled[0],
  'radio restart after race stop must not reshuffle')
""", encoding='utf-8')
            result = subprocess.run(['node', str(root / 'run.js')], capture_output=True,
                                    encoding='utf-8', timeout=15)
            self.assertEqual(0, result.returncode, result.stderr + result.stdout)


    @unittest.skipUnless(shutil.which('node'), 'node is required')
    def test_radio_empty_update_and_pending_start_reset(self):
        source = (HUD_DIR / 'hud' / 'music.js').read_text(encoding='utf-8')
        with tempfile.TemporaryDirectory(prefix='ke-radio-empty-') as tmp:
            root = Path(tmp)
            (root / 'package.json').write_text('{"type":"module"}', encoding='utf-8')
            (root / 'bridge.js').write_text(
                'export const ref = value => ({ value })\n', encoding='utf-8')
            (root / 'music.js').write_text(
                source.replace("from 'vue'", "from './bridge.js'"), encoding='utf-8')
            (root / 'run.js').write_text(r"""
import assert from 'node:assert/strict'
import { createMusic } from './music.js'

class FakeAudio {
  constructor() {
    this.paused = true
    this._src = null
    this.listeners = {}
    ;(globalThis.__audios ||= []).push(this)
  }
  addEventListener(name, fn) { (this.listeners[name] ||= []).push(fn) }
  removeEventListener(name, fn) {
    this.listeners[name] = (this.listeners[name] || []).filter(item => item !== fn)
  }
  emit(name) { for (const fn of this.listeners[name] || []) fn() }
  getAttribute(name) { return name === 'src' ? this._src : null }
  set src(value) { this._src = value }
  get src() { return this._src }
  removeAttribute(name) { if (name === 'src') this._src = null }
  load() {}
  play() {
    this.paused = false
    this.emit('playing')
    return Promise.resolve()
  }
  pause() { this.paused = true; this.emit('pause') }
}
globalThis.Audio = FakeAudio
globalThis.XMLHttpRequest = class {
  open() {}
  send() {
    this.response = new ArrayBuffer(8)
    if (this.onload) this.onload()
  }
  abort() {}
}
URL.createObjectURL = () => { throw new Error('no blob') }

let randomSeed = 0
Math.random = () => randomSeed
const music = createMusic({ engineLua: () => {}, luaBool: v => v === true })
const tick = () => new Promise(resolve => setTimeout(resolve, 0))
music.initRaceMusic()
const player = globalThis.__audios[0]

// Playing radio + empty rescan: stop the player and hide the radio controls.
music.toggleRadio()
music.applyMusicEvent({
  action: 'radio',
  tracks: ['/art/sound/race/a.ogg', '/art/sound/race/b.ogg'],
})
await tick()
assert.equal(music.radioPlaying.value, true)
assert.equal(player.paused, false)
music.applyMusicEvent({ action: 'radio', tracks: [] })
assert.equal(music.radioAvailable.value, false)
assert.equal(music.radioPlaying.value, false)
assert.equal(player.paused, true, 'empty radio stops playback')
assert.equal(player.getAttribute('src'), null, 'empty radio clears the active track')
player.emit('ended')
await tick()
assert.equal(player.getAttribute('src'), null, 'cleared playlist must not advance')

// An empty radio rescan during a race must not silence the race soundtrack.
music.applyMusicEvent({
  action: 'start',
  tracks: ['/art/sound/race/race.ogg'],
  volume: 0.65,
  muted: false,
})
await tick()
assert.equal(player.getAttribute('src'), '/art/sound/race/race.ogg')
assert.equal(player.paused, false)
music.applyMusicEvent({ action: 'radio', tracks: [] })
await tick()
assert.equal(music.radioAvailable.value, false)
assert.equal(music.radioPlaying.value, false)
assert.equal(player.getAttribute('src'), '/art/sound/race/race.ogg')
assert.equal(player.paused, false, 'empty radio must not stop the race soundtrack')
music.applyMusicEvent({ action: 'stop' })
await tick()
assert.equal(player.getAttribute('src'), null)

// A pending radio request is cancelled by a race start and cannot fire after stop.
music.toggleRadio()
await tick()
assert.equal(player.getAttribute('src'), null, 'pending toggle waits for tracks')
music.applyMusicEvent({
  action: 'start',
  tracks: ['/art/sound/race/race.ogg'],
  volume: 0.65,
  muted: false,
})
await tick()
assert.equal(player.getAttribute('src'), '/art/sound/race/race.ogg')
assert.equal(music.radioPlaying.value, false)
music.applyMusicEvent({ action: 'stop' })
await tick()
assert.equal(player.getAttribute('src'), null)
randomSeed = 0
music.applyMusicEvent({
  action: 'radio',
  tracks: ['/art/sound/race/a.ogg', '/art/sound/race/b.ogg'],
})
await tick()
assert.equal(music.radioAvailable.value, true)
assert.equal(music.radioPlaying.value, false, 'late radio event must not start playback')
assert.equal(player.paused, true)
assert.equal(player.getAttribute('src'), null, 'late radio event leaves player stopped')
""", encoding='utf-8')
            result = subprocess.run(['node', str(root / 'run.js')], capture_output=True,
                                    encoding='utf-8', timeout=15)
            self.assertEqual(0, result.returncode, result.stderr + result.stdout)

    @unittest.skipUnless(shutil.which('node'), 'node is required')
    def test_radio_repeat_event_preserves_current_cycle(self):
        source = (HUD_DIR / 'hud' / 'music.js').read_text(encoding='utf-8')
        with tempfile.TemporaryDirectory(prefix='ke-radio-repeat-') as tmp:
            root = Path(tmp)
            (root / 'package.json').write_text('{"type":"module"}', encoding='utf-8')
            (root / 'bridge.js').write_text(
                'export const ref = value => ({ value })\n', encoding='utf-8')
            (root / 'music.js').write_text(
                source.replace("from 'vue'", "from './bridge.js'"), encoding='utf-8')
            (root / 'run.js').write_text(r"""
import assert from 'node:assert/strict'
import { createMusic } from './music.js'

class FakeAudio {
  constructor() {
    this.paused = true
    this._src = null
    this.listeners = {}
    ;(globalThis.__audios ||= []).push(this)
  }
  addEventListener(name, fn) { (this.listeners[name] ||= []).push(fn) }
  removeEventListener(name, fn) {
    this.listeners[name] = (this.listeners[name] || []).filter(item => item !== fn)
  }
  emit(name) { for (const fn of this.listeners[name] || []) fn() }
  getAttribute(name) { return name === 'src' ? this._src : null }
  set src(value) { this._src = value }
  get src() { return this._src }
  removeAttribute(name) { if (name === 'src') this._src = null }
  load() {}
  play() {
    this.paused = false
    this.emit('playing')
    return Promise.resolve()
  }
  pause() { this.paused = true; this.emit('pause') }
}
globalThis.Audio = FakeAudio
globalThis.XMLHttpRequest = class {
  open() {}
  send() {
    this.response = new ArrayBuffer(8)
    if (this.onload) this.onload()
  }
  abort() {}
}
URL.createObjectURL = () => { throw new Error('no blob') }

let randomSeed = 0
Math.random = () => randomSeed
const music = createMusic({ engineLua: () => {}, luaBool: v => v === true })
const tick = () => new Promise(resolve => setTimeout(resolve, 0))
music.initRaceMusic()
const player = globalThis.__audios[0]
const original = [
  '/art/sound/race/a.ogg',
  '/art/sound/race/b.ogg',
  '/art/sound/race/c.ogg',
  '/art/sound/race/d.ogg',
]
const shuffled = [
  '/art/sound/race/b.ogg',
  '/art/sound/race/c.ogg',
  '/art/sound/race/d.ogg',
  '/art/sound/race/a.ogg',
]

music.toggleRadio()
music.applyMusicEvent({ action: 'radio', tracks: original.slice() })
await tick()
assert.equal(player.getAttribute('src'), shuffled[0])

// Repeated non-empty radio while playing keeps src/state and the active cycle.
randomSeed = 0.9
music.applyMusicEvent({ action: 'radio', tracks: original.slice() })
await tick()
assert.equal(player.getAttribute('src'), shuffled[0],
  'repeat radio keeps current src while playing')
assert.equal(player.paused, false, 'repeat radio keeps playback running')
assert.equal(music.radioPlaying.value, true)
music.radioStep(1)
await tick()
assert.equal(player.getAttribute('src'), shuffled[1],
  'next follows the pre-repeat cycle while playing')
music.radioStep(-1)
await tick()
assert.equal(player.getAttribute('src'), shuffled[0])

// Repeated non-empty radio while paused keeps src and paused state.
randomSeed = 0.7
music.toggleRadio()
assert.equal(player.paused, true)
assert.equal(music.radioPlaying.value, false)
music.applyMusicEvent({ action: 'radio', tracks: original.slice() })
await tick()
assert.equal(player.paused, true, 'repeat radio keeps paused state')
assert.equal(player.getAttribute('src'), shuffled[0], 'repeat radio keeps paused src')
assert.equal(music.radioPlaying.value, false)
music.toggleRadio()
await tick()
assert.equal(player.paused, false)
assert.equal(player.getAttribute('src'), shuffled[0])
music.radioStep(1)
await tick()
assert.equal(player.getAttribute('src'), shuffled[1],
  'next follows the pre-repeat cycle after resume')
""", encoding='utf-8')
            result = subprocess.run(['node', str(root / 'run.js')], capture_output=True,
                                    encoding='utf-8', timeout=15)
            self.assertEqual(0, result.returncode, result.stderr + result.stdout)


if __name__ == '__main__':
    unittest.main()
