import { h } from 'vue'

// Isolated clock widgets: the 10 Hz ring lap clock and the 1 Hz race elapsed
// timer are read only inside these tiny render functions, so their updates do
// not re-render the root HUD component (header, table, overlays).
// The plain `source` object must not be reactive: if the parent read the ref
// directly, the parent render effect would track it again.
export function createClocks() {
  const RingClock = {
    name: 'RingClock',
    props: ['source'],
    setup(props) {
      return () => h('span', { class: 'kl-ring-time' },
        props.source.fmt(props.source.time.value))
    },
  }
  const ElapsedClock = {
    name: 'ElapsedClock',
    props: ['source'],
    setup(props) {
      return () => h('span', { class: 'kl-elapsed' },
        props.source.fmt(props.source.time.value))
    },
  }
  return { RingClock, ElapsedClock }
}
