import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from dashboard import game_admins


class GameAdminsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'admins.txt'

    def test_normalize(self):
        self.assertEqual(game_admins.normalize_id(' 12345 '), '12345')
        self.assertEqual(game_admins.normalize_id('1' * 20), '1' * 20)
        for value in ('12', 'abc', '1e3', ' 123 ', '1' * 21, None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                game_admins.normalize_id(value)

    def test_read_filters_and_limits(self):
        self.assertEqual(game_admins.read_ids(self.path), [])
        self.path.write_text('# comment\n\n12345\n12345\nabc\n' + ''.join(f'{n}\n' for n in range(20000, 20110)), encoding='utf-8')
        result = game_admins.read_ids(self.path)
        self.assertEqual(result[:2], ['12345', '20000'])
        self.assertEqual(len(result), 100)

    def test_atomic_write_and_idempotent_operations(self):
        with patch.object(game_admins, 'os', wraps=os) as replace_proxy:
            game_admins.write_ids(self.path, ['12345', '12345', '67890'])
        replace = replace_proxy.replace
        replace.assert_called_once()
        self.assertEqual(Path(replace.call_args.args[0]).parent, self.path.parent)
        self.assertEqual(replace.call_args.args[1], self.path)
        self.assertEqual(self.path.read_bytes(), b'12345\n67890\n')
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        with self.assertRaises(ValueError):
            game_admins.write_ids(self.path, ['bad'])
        self.assertEqual(game_admins.read_ids(self.path), ['12345', '67890'])
        game_admins.write_ids(self.path, [x for x in game_admins.read_ids(self.path) if x != '12345'])
        game_admins.write_ids(self.path, [x for x in game_admins.read_ids(self.path) if x != '12345'])
        self.assertEqual(game_admins.read_ids(self.path), ['67890'])

    def test_wiring(self):
        root = Path(__file__).resolve().parents[2]
        app = (root / 'dashboard/panel_api.py').read_text(encoding='utf-8')
        lua = (root / 'plugins/server/KunetskaEvents/main.lua').read_text(encoding='utf-8')
        self.assertIn("@app.route('/api/p0/game-admins', methods=['GET', 'POST'])", app)
        self.assertIn("@app.route('/api/p0/game-admins/<admin_id>', methods=['DELETE'])", app)
        self.assertIn('admins.txt', lua)
        self.assertIn('MP.GetPlayerIdentifiers', lua)


class DashboardFixtureSafeImportTests(unittest.TestCase):
    def test_fixture_overrides_user_paths_and_starts_no_background_threads(self):
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as temp:
            sentinel = Path(temp)
            beammp = sentinel / 'user-beammp'
            data = sentinel / 'user-data'
            env = dict(os.environ, BEAMMP_DIR=str(beammp),
                       DASHBOARD_SECRET_FILE=str(sentinel / 'secret'),
                       KUNETSKA_DB_PATH=str(data / 'kunetska.db'),
                       KUNETSKA_NOTIFY_PATH=str(data / 'notify.json'),
                       KUNETSKA_NOTIFY_SPOOL=str(data / 'spool.ndjson'),
                       KUNETSKA_DATA_DIR=str(data),
                       KUNETSKA_BRAND_LOGO_DIR=str(data),
                       KUNETSKA_BACKUPS_DIR=str(sentinel / 'backups'),
                       KUNETSKA_CRASH_SNAPSHOTS_DIR=str(data / 'crash'),
                       KUNETSKA_BUNDLE_SNAPSHOTS_DIR=str(data / 'bundle'),
                       KUNETSKA_MANIFEST_CACHE=str(data / 'cache.json'),
                       KUNETSKA_MODULES_MANIFEST=str(beammp / 'modules.json'),
                       KUNETSKA_EVENTS_NDJSON=str(beammp / 'events.ndjson'),
                       KUNETSKA_EVENTS_STATE=str(beammp / 'state.json'))
            code = (
                "import json, threading\n"
                "from scripts.tests import dashboard_fixture\n"
                "from scripts.tests.dashboard_fixture import app as dashboard\n"
                "from dashboard import background, p0_core\n"
                "print(json.dumps({\n"
                "  'root': dashboard_fixture.ROOT,\n"
                "  'beammp': dashboard.BEAMMP_DIR,\n"
                "  'data': dashboard._DATA_DIR,\n"
                "  'db': p0_core._RBAC_DB_PATH,\n"
                "  'bg': background.running_names(),\n"
                "  'threads': [t.name for t in threading.enumerate()\n"
                "              if t is not threading.main_thread()],\n"
                "}))\n"
            )
            result = subprocess.run([sys.executable, '-c', code], cwd=str(root),
                                    env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(0, result.returncode, result.stderr[-1000:])
            info = json.loads(result.stdout.strip().splitlines()[-1])
            self.assertEqual([], list(sentinel.iterdir()))
        fixture_root = os.path.abspath(info['root'])
        self.assertEqual(os.path.abspath(info['beammp']),
                         os.path.join(fixture_root, 'beammp'))
        self.assertEqual(os.path.abspath(info['data']),
                         os.path.join(fixture_root, 'data'))
        self.assertEqual(os.path.abspath(info['db']),
                         os.path.join(fixture_root, 'data', 'kunetska.db'))
        self.assertEqual([], info['bg'])
        self.assertEqual([], info['threads'])


if __name__ == '__main__':
    unittest.main()
