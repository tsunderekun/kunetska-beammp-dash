"""Driver radio HUD logic: local playlist, pause/next/prev, race override."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.hud_assets import HUD_DIR


class DriverRadioHudTests(unittest.TestCase):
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

music.applyMusicEvent({ action: 'radio', tracks: ['/art/sound/race/a.ogg', '/art/sound/race/b.ogg'] })
await tick()
assert.equal(music.radioAvailable.value, true)
assert.equal(music.radioPlaying.value, true)
assert.equal(player.getAttribute('src'), '/art/sound/race/a.ogg')
assert.equal(player.paused, false)

music.radioStep(1)
await tick()
assert.equal(player.getAttribute('src'), '/art/sound/race/b.ogg')
music.radioStep(1)
await tick()
assert.equal(player.getAttribute('src'), '/art/sound/race/a.ogg')
music.radioStep(-1)
await tick()
assert.equal(player.getAttribute('src'), '/art/sound/race/b.ogg')

music.toggleRadio()
assert.equal(player.paused, true)
assert.equal(music.radioPlaying.value, false)
music.toggleRadio()
await tick()
assert.equal(player.paused, false)
assert.equal(music.radioPlaying.value, true)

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

// Radio resumes after the race and a late race stop must not silence it.
music.toggleRadio()
await tick()
assert.equal(music.radioPlaying.value, true)
assert.equal(player.getAttribute('src'), '/art/sound/race/a.ogg')
music.applyMusicEvent({ action: 'stop' })
await tick()
assert.equal(music.radioPlaying.value, true)
assert.equal(player.getAttribute('src'), '/art/sound/race/a.ogg')
assert.equal(player.paused, false)

// An 'empty' scan clears the local playlist and stops the player.
music.applyMusicEvent({ action: 'empty' })
assert.equal(music.radioAvailable.value, false)
assert.equal(music.radioPlaying.value, false)
assert.equal(player.getAttribute('src'), null)
assert.ok(commands.every(cmd => cmd === 'ke_radio_request()' || cmd === 'ke_uiHasRaceMusic()'),
  'radio must never send server sync commands: ' + JSON.stringify(commands))
""", encoding='utf-8')
            result = subprocess.run(['node', str(root / 'run.js')], capture_output=True,
                                    encoding='utf-8', timeout=15)
            self.assertEqual(0, result.returncode, result.stderr + result.stdout)


if __name__ == '__main__':
    unittest.main()
