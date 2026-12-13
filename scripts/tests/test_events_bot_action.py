"""The dashboard bot buttons must reach the plugin as BOT_* commands."""
import unittest
from unittest import mock

from dashboard import app as dashboard


class EventsBotActionTests(unittest.TestCase):
    def post(self, payload):
        app = dashboard.app
        app.config['TESTING'] = True
        with mock.patch.object(dashboard, '_queue_events_command', return_value=('ok', 200)) as queue, \
             mock.patch.object(dashboard, 'local_user_exists', return_value=False), \
             mock.patch.object(dashboard, 'user_role', side_effect=lambda user: user):
            client = app.test_client()
            with client.session_transaction() as session:
                session['user'] = 'admin'
            response = client.post('/api/events/action', json=payload)
            return response, queue

    def test_bot_start_without_owner(self):
        response, queue = self.post({'action': 'bot_start'})
        self.assertEqual(200, response.status_code)
        self.assertEqual('BOT_START', queue.call_args.args[0])

    def test_bot_start_with_owner(self):
        response, queue = self.post({'action': 'bot_start', 'pid': 7})
        self.assertEqual(200, response.status_code)
        self.assertEqual('BOT_START|7', queue.call_args.args[0])

    def test_bot_start_rejects_bad_pid(self):
        response, queue = self.post({'action': 'bot_start', 'pid': 'abc'})
        self.assertEqual(400, response.status_code)
        queue.assert_not_called()

    def test_bot_stop(self):
        response, queue = self.post({'action': 'bot_stop'})
        self.assertEqual(200, response.status_code)
        self.assertEqual('BOT_STOP', queue.call_args.args[0])


if __name__ == '__main__':
    unittest.main()
