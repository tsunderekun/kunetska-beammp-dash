import io
import json
import os
import tempfile
import unittest
import zipfile
from unittest import mock

from dashboard import mod_versions as versions
from dashboard import app as dashboard


class ModVersionsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name

    def archive(self, entries):
        path = os.path.join(self.root, 'test.zip')
        with zipfile.ZipFile(path, 'w') as zf:
            for name, data in entries.items():
                zf.writestr(name, data)
        return path

    def test_locations_and_priority(self):
        for location in ('info.json', 'mod_info/info.json', 'vehicles/car/info.json', 'levels/map/info.json'):
            with self.subTest(location=location):
                path = self.archive({location: json.dumps({'Version': '1.2.0', 'Name': 'car', 'Authors': 'someone'})})
                self.assertEqual(versions.read_zip_info(path), {'version': '1.2.0', 'title': 'car', 'author': 'someone'})
        path = self.archive({'levels/map/info.json': '{"version":"2"}', 'info.json': '{"version":"1"}'})
        self.assertEqual(versions.read_zip_info(path)['version'], '1')

    def test_invalid_missing_and_bounded(self):
        for entries in ({}, {'info.json': 'bad'}, {'info.json': 'x' * (256 * 1024 + 1)},
                        {'info.json': '[]'}, {'info.json': '{}', 'levels/a/info.json': '{"version":"1"}'}):
            self.assertEqual(versions.read_zip_info(self.archive(entries)), {'version': '', 'title': '', 'author': ''})
        self.assertEqual(versions.read_zip_info(os.path.join(self.root, 'absent.zip'))['version'], '')
        path = self.archive({'info.json': json.dumps({'version': 12, 'author': 'a' * 100})})
        self.assertEqual(versions.read_zip_info(path)['version'], '12')
        self.assertEqual(len(versions.read_zip_info(path)['author']), 80)

    def test_fallback(self):
        server = os.path.join(self.root, 'server')
        os.makedirs(os.path.join(server, 'KunetskaEvents'))
        with open(os.path.join(server, 'KunetskaEvents', 'modules.json'), 'w') as f:
            json.dump({'bundle_version': 'v1.1.3'}, f)
        self.archive({})
        os.rename(os.path.join(self.root, 'test.zip'), os.path.join(self.root, 'KunetskaEvents.zip'))
        with mock.patch.object(dashboard, 'SERVER_MODS_DIR', server):
            self.assertEqual(dashboard.list_mods_in_dir(self.root)[0]['version'], 'v1.1.3')

    def test_semver(self):
        self.assertGreater(versions.parse_version('v1.1.4'), versions.parse_version('v1.1.3'))
        self.assertEqual(versions.parse_version('1.2.0'), (1, 2, 0))
        for invalid in ('1.2', 'v1.2.0-beta', '1.02.3', '', None):
            self.assertIsNone(versions.parse_version(invalid))

    def test_release_cache_refresh_and_failure(self):
        cache = os.path.join(self.root, 'cache.json')
        def response(tag):
            return io.BytesIO(json.dumps({'tag_name': tag}).encode())
        with mock.patch('urllib.request.urlopen', side_effect=[response('v1.1.4'), response('1.2.0')]) as urlopen:
            result = versions.check_updates('v1.1.3', cache)
            self.assertTrue(result['update_available'])
            self.assertEqual(urlopen.call_args.kwargs['timeout'], 5)
            self.assertEqual(versions.check_updates('1.2.0', cache)['latest'], 'v1.1.4')
            self.assertEqual(urlopen.call_count, 1)
            self.assertEqual(versions.check_updates('invalid', cache, refresh=True)['latest'], '1.2.0')
            self.assertEqual(urlopen.call_count, 2)
        with mock.patch('urllib.request.urlopen', side_effect=OSError):
            result = versions.check_updates('v1.1.3', cache, refresh=True)
            self.assertTrue(result['success'])
            self.assertIsNone(result['latest'])
            self.assertEqual(result['error'], 'unavailable')

    def test_api_roles_and_viewer_list(self):
        self.archive({'info.json': '{"version":"1.0.0"}'})
        server = os.path.join(self.root, 'server')
        os.makedirs(server)
        app = dashboard.app
        app.config['TESTING'] = True
        with mock.patch.object(dashboard, 'MODS_DIR', self.root), \
             mock.patch.object(dashboard, 'DISABLED_MODS_DIR', os.path.join(self.root, 'disabled')), \
             mock.patch.object(dashboard, 'BACKUP_DIR', os.path.join(self.root, 'backups')), \
             mock.patch.object(dashboard, 'SERVER_MODS_DIR', server), \
             mock.patch.object(dashboard, 'local_user_exists', return_value=False), \
             mock.patch.object(dashboard, 'user_role', side_effect=lambda user: user), \
             mock.patch.object(versions, 'check_updates', return_value={'success': True}):
            client = app.test_client()
            for role in ('viewer', 'operator', 'admin'):
                with client.session_transaction() as session:
                    session['user'] = role
                self.assertEqual(client.get('/api/mods/updates').status_code, 403 if role == 'viewer' else 200)
            with client.session_transaction() as session:
                session['user'] = 'viewer'
            mod = client.get('/api/mods').get_json()['active_mods'][0]
            self.assertEqual(mod['version'], '1.0.0')
            self.assertIn('author', mod)
            self.assertIn('title', mod)


if __name__ == '__main__':
    unittest.main()
