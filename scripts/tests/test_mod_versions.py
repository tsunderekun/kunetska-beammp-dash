import json
import os
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from dashboard import mod_versions as versions
from scripts.tests.dashboard_fixture import app as dashboard


class ModVersionsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name

    def archive(self, entries, name='test.zip'):
        path = os.path.join(self.root, name)
        with zipfile.ZipFile(path, 'w') as zf:
            for member, data in entries.items():
                zf.writestr(member, data)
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

    def test_kunetska_events_uses_archive_metadata_only(self):
        server = os.path.join(self.root, 'server')
        os.makedirs(os.path.join(server, 'KunetskaEvents'))
        with open(os.path.join(server, 'KunetskaEvents', 'modules.json'), 'w') as f:
            json.dump({'bundle_version': 'v1.1.3'}, f)
        # Legacy archives without metadata keep an empty version; the server
        # bundle version is exposed separately, never copied into 'version'.
        self.archive({}, 'KunetskaEvents.zip')
        with mock.patch.object(dashboard, 'SERVER_MODS_DIR', server):
            item = dashboard.list_mods_in_dir(self.root)[0]
            self.assertEqual(item['version'], '')
            self.assertEqual(item['bundle_version'], 'v1.1.3')
            self.assertFalse(item['version_mismatch'])
            # Matching metadata (with or without a v prefix) is not a mismatch.
            self.archive({'info.json': '{"version":"1.1.3"}'}, 'KunetskaEvents.zip')
            item = dashboard.list_mods_in_dir(self.root)[0]
            self.assertEqual(item['version'], '1.1.3')
            self.assertFalse(item['version_mismatch'])
            self.archive({'info.json': '{"version":"1.8.6"}'}, 'KunetskaEvents.zip')
            item = dashboard.list_mods_in_dir(self.root)[0]
            self.assertEqual(item['version'], '1.8.6')
            self.assertEqual(item['bundle_version'], 'v1.1.3')
            self.assertTrue(item['version_mismatch'])

    def test_version_mismatch_only_for_explicit_difference(self):
        self.assertFalse(versions.version_mismatch('', '1.2.3'))
        self.assertFalse(versions.version_mismatch('1.2.3', ''))
        self.assertFalse(versions.version_mismatch(None, '1.2.3'))
        self.assertFalse(versions.version_mismatch('v1.2.3', '1.2.3'))
        self.assertTrue(versions.version_mismatch('1.2.3', '1.2.4'))
        self.assertTrue(versions.version_mismatch('custom-a', 'custom-b'))
        self.assertFalse(versions.version_mismatch('custom-a', 'custom-a'))

    def test_built_client_zip_metadata_and_mismatch_api(self):
        from scripts import build_client_zip as builder
        source = os.path.join(self.root, 'client')
        os.makedirs(os.path.join(source, 'scripts', 'KunetskaEvents'))
        os.makedirs(os.path.join(source, 'lua', 'ge', 'extensions'))
        with open(os.path.join(source, 'scripts', 'KunetskaEvents', 'modScript.lua'), 'w') as f:
            f.write('-- client\n')
        with open(os.path.join(source, 'lua', 'ge', 'extensions', 'kunetskaEvents.lua'), 'w') as f:
            f.write('-- extension\n')
        modules = os.path.join(self.root, 'modules.json')
        with open(modules, 'w') as f:
            json.dump({'bundle_version': '2.3.4'}, f)
        mods_dir = os.path.join(self.root, 'mods')
        os.makedirs(mods_dir)
        output = os.path.join(mods_dir, 'KunetskaEvents.zip')
        builder.build_client_zip(output, source_dir=source, modules_path=modules)
        self.assertFalse(os.path.exists(os.path.join(source, 'info.json')))
        self.assertEqual(versions.read_zip_info(output),
                         {'version': '2.3.4', 'author': '', 'title': 'KunetskaEvents'})
        server = os.path.join(self.root, 'server')
        os.makedirs(os.path.join(server, 'KunetskaEvents'))
        with open(os.path.join(server, 'KunetskaEvents', 'modules.json'), 'w') as f:
            json.dump({'bundle_version': '2.3.5'}, f)
        with mock.patch.object(dashboard, 'MODS_DIR', mods_dir), \
             mock.patch.object(dashboard, 'DISABLED_MODS_DIR', os.path.join(self.root, 'disabled')), \
             mock.patch.object(dashboard, 'BACKUP_DIR', os.path.join(self.root, 'backups')), \
             mock.patch.object(dashboard, 'SERVER_MODS_DIR', server), \
             mock.patch.object(dashboard, 'local_user_exists', return_value=False), \
             mock.patch.object(dashboard, 'user_role', side_effect=lambda user: user):
            app = dashboard.app
            app.config['TESTING'] = True
            with app.test_client() as client:
                with client.session_transaction() as session:
                    session['user'] = 'viewer'
                item = client.get('/api/mods').get_json()['active_mods'][0]
        self.assertEqual(item['version'], '2.3.4')
        self.assertEqual(item['bundle_version'], '2.3.5')
        self.assertTrue(item['version_mismatch'])

    @unittest.skipUnless(shutil.which('node'), 'node is required')
    def test_mod_list_displays_version_warning_only_for_known_mismatch(self):
        static = Path(__file__).resolve().parents[2] / 'dashboard/static'
        logs = (static / 'js/app-logs.js').read_text(encoding='utf-8')
        mods = (static / 'js/app-mods.js').read_text(encoding='utf-8')
        source = 'const translations = ' + (static / 'i18n/en.json').read_text(encoding='utf-8') + ';\n'
        source += logs[logs.index('function escapeHtml'):logs.index('\n    }', logs.index('function escapeJs')) + 6]
        source += mods[mods.index('function getFilteredModsList'):mods.index('// Selection Logic')]
        source += """
            const tbody = {}, selectedMods = new Set(), currentFilter = 'all', rawDisabledMods = [];
            const document = { getElementById: name => name === 'modsTableBody' ? tbody : { value: '' } };
            const window = { ki18n: { t: key => translations[key] || key } };
            const hasRole = () => false, updateSelectionUI = () => {};
            const mod = { name: 'KunetskaEvents.zip', version: '1.2.0',
                          bundle_version: '1.2.1<test>', version_mismatch: true };
            const rawActiveMods = [mod];
            renderCurrentModsView();
            const mismatch = tbody.innerHTML;
            mod.version_mismatch = false;
            mod.version = '';
            renderCurrentModsView();
            console.log(JSON.stringify([mismatch, tbody.innerHTML]));
        """
        result = subprocess.run(['node'], input=source, capture_output=True, encoding='utf-8')
        self.assertEqual(result.returncode, 0, result.stderr)
        mismatch, unknown = json.loads(result.stdout)
        self.assertIn('Version mismatch', mismatch)
        self.assertIn('Server: 1.2.1&lt;test&gt;', mismatch)
        self.assertIn('>1.2.0<', mismatch)
        self.assertNotIn('Version mismatch', unknown)
        self.assertNotIn('1.2.1', unknown)
        self.assertIn('>—<', unknown)

    def test_semver(self):
        self.assertGreater(versions.parse_version('v1.1.4'), versions.parse_version('v1.1.3'))
        self.assertEqual(versions.parse_version('1.2.0'), (1, 2, 0))
        for invalid in ('1.2', 'v1.2.0-beta', '1.02.3', '', None):
            self.assertIsNone(versions.parse_version(invalid))

    def test_release_cache_refresh_and_failure(self):
        cache = os.path.join(self.root, 'cache.json')
        proxy_url = 'socks5h://user:password@localhost:1080'
        def response(tag):
            return 200, {}, json.dumps({'tag_name': tag}).encode()
        with mock.patch('dashboard.mod_versions.proxy.request', side_effect=[response('v1.1.4'), response('1.2.0')]) as request:
            result = versions.check_updates('v1.1.3', cache, proxy=proxy_url)
            self.assertTrue(result['update_available'])
            self.assertEqual(request.call_args.kwargs['timeout'], 5)
            self.assertEqual(request.call_args.kwargs['proxy'], proxy_url)
            self.assertEqual(versions.check_updates('1.2.0', cache)['latest'], 'v1.1.4')
            self.assertEqual(request.call_count, 1)
            self.assertEqual(versions.check_updates('invalid', cache, refresh=True, proxy=proxy_url)['latest'], '1.2.0')
            self.assertEqual(request.call_count, 2)
            self.assertEqual(request.call_args.kwargs['proxy'], proxy_url)
        for response_value in ((404, {}, b''), (403, {}, b''), (500, {}, b''),
                               (200, {}, b'invalid'), TimeoutError()):
            with self.subTest(response=response_value), mock.patch('dashboard.mod_versions.proxy.request') as request:
                if isinstance(response_value, Exception):
                    request.side_effect = response_value
                else:
                    request.return_value = response_value
                result = versions.check_updates('v1.1.3', cache, refresh=True, proxy=proxy_url)
                self.assertTrue(result['success'])
                self.assertIsNone(result['latest'])
                self.assertEqual(result['error'], 'unavailable')
                self.assertEqual(request.call_args.kwargs['proxy'], proxy_url)
                with open(cache, encoding='utf-8') as f:
                    self.assertEqual(json.load(f)['latest'], '1.2.0')

    def test_notifier_proxy_unmasked(self):
        notifier = dashboard.Notifier(os.path.join(self.root, 'notify.json'), start=False)
        proxy_url = 'http://user:password@localhost:8080'
        notifier.save({'proxy': proxy_url})
        self.assertEqual(notifier.settings()['proxy'], '')
        self.assertEqual(notifier.proxy(), proxy_url)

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
             mock.patch.object(dashboard.notifier, 'proxy', return_value='http://user:pass@localhost:8080') as get_proxy, \
             mock.patch.object(versions, 'check_updates', return_value={'success': True}) as check:
            client = app.test_client()
            for role in ('viewer', 'operator', 'admin'):
                with client.session_transaction() as session:
                    session['user'] = role
                self.assertEqual(client.get('/api/mods/updates').status_code, 403 if role == 'viewer' else 200)
            self.assertEqual(get_proxy.call_count, 2)
            self.assertEqual(check.call_args.kwargs['proxy'], 'http://user:pass@localhost:8080')
            client.get('/api/mods/updates?refresh=1')
            self.assertTrue(check.call_args.kwargs['refresh'])
            with client.session_transaction() as session:
                session['user'] = 'viewer'
            mod = client.get('/api/mods').get_json()['active_mods'][0]
            self.assertEqual(mod['version'], '1.0.0')
            self.assertIn('author', mod)
            self.assertIn('title', mod)


if __name__ == '__main__':
    unittest.main()
