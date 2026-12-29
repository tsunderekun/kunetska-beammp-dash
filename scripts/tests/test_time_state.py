"""Dashboard time availability: state.json freshness, idle phases and server process."""
import json
import os
import tempfile
import time
import unittest
from unittest import mock

from scripts.tests.dashboard_fixture import app as dashboard


class TimeStateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state_path = os.path.join(self.temp.name, 'state.json')
        self.running = True
        patches = [
            mock.patch.object(dashboard, 'EVENTS_STATE_PATH', self.state_path),
            mock.patch.object(dashboard, 'get_server_process',
                              side_effect=lambda *a, **k: {'running': self.running}),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def _set(self, payload, age=0):
        with open(self.state_path, 'w', encoding='utf-8') as handle:
            json.dump(payload, handle)
        if age:
            stamp = time.time() - age
            os.utime(self.state_path, (stamp, stamp))

    def _idle_state(self, **extra):
        state = {
            'phase': 'idle',
            'time': '11:37',
            'time_available': True,
            'time_module': True,
            'time_frozen': False,
            'time_day_length': 86400,
        }
        state.update(extra)
        return state

    def test_fresh_idle_time_is_available(self):
        self._set(self._idle_state())
        result = dashboard.get_time_state()
        self.assertTrue(result['available'])
        self.assertEqual('11:37', result['time'])
        self.assertFalse(result['stale'])

    def test_old_idle_state_with_running_server_stays_available(self):
        self._set(self._idle_state(), age=600)
        result = dashboard.get_time_state()
        self.assertTrue(result['available'])
        self.assertEqual('11:37', result['time'])
        self.assertTrue(result['stale'])

    def test_old_finished_state_with_running_server_stays_available(self):
        self._set(self._idle_state(phase='finished', time_frozen=True), age=600)
        result = dashboard.get_time_state()
        self.assertTrue(result['available'])
        self.assertTrue(result['time_frozen'])

    def test_old_idle_state_with_stopped_server_is_unavailable(self):
        self._set(self._idle_state(), age=600)
        self.running = False
        result = dashboard.get_time_state()
        self.assertFalse(result['available'])

    def test_fresh_idle_state_with_stopped_server_is_unavailable(self):
        self._set(self._idle_state())
        self.running = False
        self.assertFalse(dashboard.get_time_state()['available'])

    def test_old_active_phase_is_unavailable(self):
        for phase in ('ready', 'countdown', 'racing', 'intermission'):
            self._set(self._idle_state(phase=phase), age=60)
            result = dashboard.get_time_state()
            self.assertFalse(result['available'], phase)
            self.assertTrue(result['stale'], phase)

    def test_fresh_active_phase_is_available(self):
        self._set(self._idle_state(phase='racing'))
        self.assertTrue(dashboard.get_time_state()['available'])

    def test_explicitly_uninitialized_clock_is_unavailable(self):
        self._set(self._idle_state(time_available=False))
        self.assertFalse(dashboard.get_time_state()['available'])

    def test_missing_or_malformed_state_is_unavailable(self):
        self.assertFalse(dashboard.get_time_state()['available'])
        with open(self.state_path, 'w', encoding='utf-8') as handle:
            handle.write('{bad')
        self.assertFalse(dashboard.get_time_state()['available'])


if __name__ == '__main__':
    unittest.main()
