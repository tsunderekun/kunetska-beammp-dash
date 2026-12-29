"""Automatic backups before a panel-initiated restart.

The panel takes an automatic backup before every restart it plans and keeps
the five newest automatic copies.  Manual backups and bundle snapshots are
never touched by that retention.
"""
import io
import os
import tarfile
import tempfile
import unittest
import zipfile
from unittest import mock

from scripts.tests.dashboard_fixture import app as dashboard
from dashboard import p0_backend
from dashboard import server_control


class FakeTimer:
    """Records the delay instead of spawning a real thread."""

    instances = []

    def __init__(self, delay, function, args=(), kwargs=None):
        self.delay = delay
        self.function = function
        self.daemon = False
        self.started = False
        self.cancelled = False
        FakeTimer.instances.append(self)

    def start(self):
        self.started = True

    def cancel(self):
        self.cancelled = True


def _make_server_tree(root):
    """Minimal BeamMP layout that the backup format requires."""
    server = os.path.join(root, 'Resources', 'Server', 'KunetskaEvents')
    os.makedirs(server, exist_ok=True)
    with open(os.path.join(root, 'ServerConfig.toml'), 'w', encoding='utf-8') as handle:
        handle.write('[General]\nAuthKey = "secret-123"\nPort = 30814\n')
    with open(os.path.join(server, 'settings.txt'), 'w', encoding='utf-8') as handle:
        handle.write('language=ru\n')
    return root


class AutoBackupArchiveTests(unittest.TestCase):
    """Archive format, naming and retention of the automatic backups."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.beammp = _make_server_tree(os.path.join(self.tmp.name, 'beammp'))
        self.backups = os.path.join(self.tmp.name, 'backups')

    def _auto(self, reason='restart'):
        return p0_backend.create_auto_backup(self.beammp, self.backups, reason)

    def _manual(self):
        return p0_backend._backup_create(self.beammp, self.backups)

    def _auto_names(self):
        return [name for name in os.listdir(self.backups) if name.startswith('kunetska-auto-')]

    def test_auto_backup_uses_the_manual_archive_format(self):
        result = self._auto()
        self.assertTrue(result['name'].startswith('kunetska-auto-'), result['name'])
        self.assertEqual('auto', result['kind'])
        self.assertTrue(result['auto'])
        self.assertEqual('restart', result['reason'])
        path = os.path.join(self.backups, result['name'])
        self.assertTrue(os.path.isfile(path))
        with tarfile.open(path) as archive:
            names = archive.getnames()
        self.assertIn('ServerConfig.toml', names)
        self.assertIn('Resources/Server/KunetskaEvents/settings.txt', names)

    def test_list_marks_the_kind_of_every_backup(self):
        self._auto()
        self._manual()
        entries = p0_backend._list_backups(self.backups)
        kinds = sorted(entry['kind'] for entry in entries)
        self.assertEqual(['auto', 'manual'], kinds)
        for entry in entries:
            self.assertEqual(entry['kind'] == 'auto', entry['auto'])

    def test_retention_keeps_five_automatic_backups(self):
        created = []
        for index in range(7):
            result = self._auto()
            path = os.path.join(self.backups, result['name'])
            stamp = 1_700_000_000 + index
            os.utime(path, (stamp, stamp))
            created.append(result['name'])
        entries = p0_backend._list_backups(self.backups)
        self.assertEqual(5, len(entries))
        self.assertTrue(all(entry['kind'] == 'auto' for entry in entries))
        # The newest five survive, the two oldest are gone.
        self.assertEqual(sorted(created[2:]), sorted(self._auto_names()))

    def test_retention_keeps_manual_backups_and_unrelated_files(self):
        manual = self._manual()
        snapshot = os.path.join(self.backups, '20260101T000000Z-deadbeef')
        with open(snapshot, 'w', encoding='utf-8') as handle:
            handle.write('bundle snapshot')
        for _ in range(7):
            self._auto()
        names = os.listdir(self.backups)
        self.assertIn(manual['name'], names)
        self.assertIn('20260101T000000Z-deadbeef', names)
        self.assertEqual(5, len(self._auto_names()))

    def test_manual_backup_keeps_its_own_retention(self):
        for index in range(12):
            result = self._manual()
            path = os.path.join(self.backups, result['name'])
            stamp = 1_700_000_000 + index
            os.utime(path, (stamp, stamp))
        manual = [name for name in os.listdir(self.backups)
                  if name.startswith('kunetska-') and not name.startswith('kunetska-auto-')]
        self.assertEqual(p0_backend.MANUAL_BACKUP_RETENTION, len(manual))

    def test_backup_reports_missing_content(self):
        empty = os.path.join(self.tmp.name, 'empty')
        os.makedirs(empty, exist_ok=True)
        with self.assertRaises(ValueError):
            p0_backend.create_auto_backup(empty, self.backups, 'restart')


class AutoBackupBeforeRestartTests(unittest.TestCase):
    """Every panel path that plans a restart takes the automatic backup."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.beammp = _make_server_tree(os.path.join(self.tmp.name, 'beammp'))
        self.backups = os.path.join(self.tmp.name, 'backups')
        self.client_mods = os.path.join(self.tmp.name, 'client')
        self.disabled_mods = os.path.join(self.tmp.name, 'client_disabled')
        self.backup_mods = os.path.join(self.tmp.name, 'mods_backup')
        for path in (self.client_mods, self.disabled_mods, self.backup_mods):
            os.makedirs(path, exist_ok=True)

        FakeTimer.instances = []
        self.audit = mock.Mock()
        self.emit = mock.Mock()
        patchers = [
            mock.patch.object(dashboard, 'BEAMMP_DIR', self.beammp),
            mock.patch.object(dashboard, '_auto_backup_dir', return_value=self.backups),
            mock.patch.object(dashboard, 'CONFIG_PATH', os.path.join(self.beammp, 'ServerConfig.toml')),
            mock.patch.object(dashboard, 'MODS_DIR', self.client_mods),
            mock.patch.object(dashboard, 'DISABLED_MODS_DIR', self.disabled_mods),
            mock.patch.object(dashboard, 'BACKUP_DIR', self.backup_mods),
            mock.patch.object(dashboard.threading, 'Timer', FakeTimer),
            mock.patch.object(dashboard, 'get_server_process', return_value={'running': False}),
            mock.patch.object(dashboard, '_read_players_file', return_value=([], None, False)),
            mock.patch.object(dashboard, 'audit_action', self.audit),
            mock.patch.object(dashboard.notifier, 'emit', self.emit),
            mock.patch.object(dashboard, 'local_user_enabled', return_value=True),
            mock.patch.object(dashboard, 'local_user_exists', return_value=False),
        ]
        self.role = mock.patch.object(dashboard, 'user_role', return_value='admin')
        patchers.append(self.role)
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

        self.client = dashboard.app.test_client()
        with self.client.session_transaction() as session:
            session['user'] = 'admin1'
            session['auth_type'] = 'local'

        self.addCleanup(self._release_restart)

    def _release_restart(self):
        with server_control._RESTART_LOCK:
            server_control._RESTART_JOB = None
            server_control._RESTART_TIMER = None
            server_control._RESTART_LAST_FAILURE = None

    def _auto_names(self):
        if not os.path.isdir(self.backups):
            return []
        return [name for name in os.listdir(self.backups) if name.startswith('kunetska-auto-')]

    def _audit_actions(self):
        return [call[0][1] for call in self.audit.call_args_list]

    def test_server_action_restart_creates_an_auto_backup(self):
        response = self.client.post('/api/server/action', json={'action': 'restart'})
        self.assertEqual(200, response.status_code, response.get_data(as_text=True)[:200])
        self.assertTrue(response.json['restart']['active'])
        self.assertEqual(1, len(self._auto_names()))

    def test_restart_schedule_creates_an_auto_backup(self):
        response = self.client.post('/api/server/restart-schedule', json={'reason': 'deploy'})
        self.assertEqual(200, response.status_code, response.get_data(as_text=True)[:200])
        self.assertEqual(1, len(self._auto_names()))

    def test_config_save_with_restart_creates_an_auto_backup(self):
        response = self.client.post('/api/config', json={'content': '[General]\n', 'restart': True})
        self.assertEqual(200, response.status_code, response.get_data(as_text=True)[:200])
        self.assertEqual(1, len(self._auto_names()))

    def test_config_save_without_restart_creates_no_backup(self):
        response = self.client.post('/api/config', json={'content': '[General]\n'})
        self.assertEqual(200, response.status_code, response.get_data(as_text=True)[:200])
        self.assertEqual([], self._auto_names())

    def test_mod_upload_with_restart_creates_an_auto_backup(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as archive:
            archive.writestr('Helper/config.lua', '-- helper\n')
        buffer.seek(0)
        response = self.client.post(
            '/api/mods/upload',
            data={'file': (buffer, 'Helper.zip'), 'restart': 'true'},
            content_type='multipart/form-data')
        self.assertEqual(200, response.status_code, response.get_data(as_text=True)[:200])
        self.assertEqual(1, len(self._auto_names()))

    def test_backup_is_taken_before_the_countdown_starts(self):
        seen = {}

        def spy(*args, **kwargs):
            seen['state'] = dashboard.restart_countdown_state()
            return {'name': 'kunetska-auto-20260101T000000Z-deadbeef.tar.gz',
                    'size': 1, 'kind': 'auto'}

        with mock.patch.object(dashboard, 'create_auto_backup', side_effect=spy):
            response = self.client.post('/api/server/action', json={'action': 'restart'})
        self.assertEqual(200, response.status_code)
        self.assertIsNone(seen['state'])

    def test_failed_backup_does_not_block_the_restart(self):
        with mock.patch.object(dashboard, 'create_auto_backup',
                               side_effect=OSError('no space left on device')):
            response = self.client.post('/api/server/action', json={'action': 'restart'})
        self.assertEqual(200, response.status_code, response.get_data(as_text=True)[:200])
        self.assertTrue(response.json['restart']['active'])
        self.assertIn('backup.auto_failed', self._audit_actions())
        failures = [call for call in self.emit.call_args_list if call[0][0] == 'backup']
        self.assertTrue(failures)
        self.assertFalse(failures[0][0][1]['ok'])

    def test_successful_backup_is_audited_and_notified(self):
        response = self.client.post('/api/server/action', json={'action': 'restart'})
        self.assertEqual(200, response.status_code)
        self.assertIn('backup.auto_created', self._audit_actions())
        events = [call for call in self.emit.call_args_list if call[0][0] == 'backup']
        self.assertTrue(events)
        self.assertTrue(events[0][0][1]['ok'])

    def test_unusable_backup_directory_does_not_block_the_restart(self):
        blocker = os.path.join(self.tmp.name, 'blocker')
        with open(blocker, 'w', encoding='utf-8') as handle:
            handle.write('not a directory')
        with mock.patch.object(dashboard, '_auto_backup_dir',
                               return_value=os.path.join(blocker, 'backups')):
            response = self.client.post('/api/server/action', json={'action': 'restart'})
        self.assertEqual(200, response.status_code, response.get_data(as_text=True)[:200])
        self.assertTrue(response.json['restart']['active'])
        self.assertIn('backup.auto_failed', self._audit_actions())

    def test_operator_cannot_trigger_an_auto_backup(self):
        self.role.stop()
        operator = mock.patch.object(dashboard, 'user_role', return_value='operator')
        operator.start()
        self.addCleanup(operator.stop)
        response = self.client.post('/api/server/action', json={'action': 'restart'})
        self.assertEqual(403, response.status_code)
        self.assertEqual([], self._auto_names())

    def test_scheduled_restart_keeps_the_five_newest_auto_backups(self):
        for _ in range(7):
            response = self.client.post('/api/server/restart-schedule', json={'reason': 'deploy'})
            self.assertEqual(200, response.status_code)
            with server_control._RESTART_LOCK:
                server_control._RESTART_JOB = None
                server_control._RESTART_TIMER = None
        self.assertEqual(5, len(self._auto_names()))


if __name__ == '__main__':
    unittest.main()
