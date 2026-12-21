"""Mod manifest SHA-256 cache and integrity API timeouts."""

import io
import json
import os
import tempfile
import unittest
import zipfile
from unittest import mock

from flask import Flask

from dashboard import p0_backend as backend

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
P0_JS = os.path.join(ROOT, 'dashboard', 'static', 'js', 'p0.js')


def read(path):
    with io.open(path, encoding='utf-8') as handle:
        return handle.read()


def make_zip(path, payload='payload', version='1.0'):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with zipfile.ZipFile(path, 'w') as archive:
        archive.writestr('info.json', json.dumps({'version': version}))
        archive.writestr('data.bin', payload)


class ManifestCacheScanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.beammp = os.path.join(self.temp.name, 'beammp')
        self.client = os.path.join(self.beammp, 'Resources', 'Client')
        self.disabled = os.path.join(self.beammp, 'Resources', 'Client_Disabled')
        os.makedirs(self.client)
        os.makedirs(self.disabled)
        self.cache_path = os.path.join(self.temp.name, 'manifest_cache.json')
        self.env = mock.patch.dict(os.environ, {'KUNETSKA_MANIFEST_CACHE': self.cache_path})
        self.env.start()
        self.addCleanup(self.env.stop)
        saved = (backend._MANIFEST_HASH_CACHE, backend._MANIFEST_HASH_CACHE_LOADED,
                 backend._MANIFEST_HASH_CACHE_PATH)
        self.addCleanup(self._restore_cache, saved)
        backend._MANIFEST_HASH_CACHE = {}
        backend._MANIFEST_HASH_CACHE_LOADED = None
        backend._MANIFEST_HASH_CACHE_PATH = None
        self.original_sha = backend._zip_sha256

    @staticmethod
    def _restore_cache(saved):
        backend._MANIFEST_HASH_CACHE, backend._MANIFEST_HASH_CACHE_LOADED, \
            backend._MANIFEST_HASH_CACHE_PATH = saved

    def _scanner(self):
        calls = []

        def fake(path):
            calls.append(path)
            return self.original_sha(path)

        return calls, mock.patch.object(backend, '_zip_sha256', side_effect=fake)

    def test_second_scan_reuses_cached_hashes(self):
        make_zip(os.path.join(self.client, 'a.zip'))
        make_zip(os.path.join(self.client, 'b.zip'))
        calls, patch = self._scanner()
        with patch:
            items, total = backend._scan_manifest(self.beammp)
            self.assertEqual(2, len(items))
            self.assertEqual(2, len(calls))
            self.assertTrue(os.path.isfile(self.cache_path))
            with open(self.cache_path, encoding='utf-8') as handle:
                cached = json.load(handle)
            self.assertEqual(['Resources/Client/a.zip', 'Resources/Client/b.zip'],
                             sorted(cached['files']))
            self.assertEqual(2, len(cached['files']))
            again, total_again = backend._scan_manifest(self.beammp)
            self.assertEqual(total, total_again)
            self.assertEqual([item['sha256'] for item in items], [item['sha256'] for item in again])
            self.assertEqual(2, len(calls), 'unchanged archives must not be rehashed')
            self.assertEqual('1.0', again[0]['version'])

    def test_changed_archive_is_rehashed(self):
        path_a = os.path.join(self.client, 'a.zip')
        path_b = os.path.join(self.client, 'b.zip')
        make_zip(path_a)
        make_zip(path_b)
        calls, patch = self._scanner()
        with patch:
            first, _ = backend._scan_manifest(self.beammp)
            make_zip(path_b, payload='payload-changed')
            second, _ = backend._scan_manifest(self.beammp)
        self.assertEqual(3, len(calls), 'only the changed archive is hashed again')
        old = {item['name']: item for item in first}
        new = {item['name']: item for item in second}
        self.assertEqual(old['a.zip']['sha256'], new['a.zip']['sha256'])
        self.assertNotEqual(old['b.zip']['sha256'], new['b.zip']['sha256'])

    def test_removed_archive_is_pruned_from_cache(self):
        path_a = os.path.join(self.client, 'a.zip')
        path_b = os.path.join(self.client, 'b.zip')
        make_zip(path_a)
        make_zip(path_b)
        backend._scan_manifest(self.beammp)
        os.remove(path_b)
        items, _ = backend._scan_manifest(self.beammp)
        self.assertEqual(['a.zip'], [item['name'] for item in items])
        with open(self.cache_path, encoding='utf-8') as handle:
            files = json.load(handle)['files']
        self.assertEqual(['Resources/Client/a.zip'], sorted(files))

    def test_cache_persists_across_restart(self):
        make_zip(os.path.join(self.client, 'a.zip'))
        calls, patch = self._scanner()
        with patch:
            first, _ = backend._scan_manifest(self.beammp)
            self.assertEqual(1, len(calls))
            backend._MANIFEST_HASH_CACHE = {}
            backend._MANIFEST_HASH_CACHE_LOADED = None
            second, _ = backend._scan_manifest(self.beammp)
            self.assertEqual(1, len(calls), 'persistent cache must be reused after restart')
        self.assertEqual(first[0]['sha256'], second[0]['sha256'])

    def test_corrupt_cache_is_ignored_and_rewritten(self):
        make_zip(os.path.join(self.client, 'a.zip'))
        with open(self.cache_path, 'w', encoding='utf-8') as handle:
            handle.write('{broken')
        calls, patch = self._scanner()
        with patch:
            items, _ = backend._scan_manifest(self.beammp)
        self.assertEqual(1, len(items))
        self.assertEqual(1, len(calls))
        with open(self.cache_path, encoding='utf-8') as handle:
            data = json.load(handle)
        self.assertEqual(1, data['version'])
        self.assertIn('Resources/Client/a.zip', data['files'])

    def test_disabled_archive_is_hashed_and_cached(self):
        make_zip(os.path.join(self.disabled, 'off.zip'))
        calls, patch = self._scanner()
        with patch:
            items, _ = backend._scan_manifest(self.beammp)
            second, _ = backend._scan_manifest(self.beammp)
        self.assertEqual(1, len(calls))
        self.assertEqual('disabled', items[0]['status'])
        self.assertEqual('disabled', second[0]['status'])


class IntegrityApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db_path = os.path.join(self.temp.name, 'kunetska.db')
        self.beammp = os.path.join(self.temp.name, 'beammp')
        self.client = os.path.join(self.beammp, 'Resources', 'Client')
        self.disabled = os.path.join(self.beammp, 'Resources', 'Client_Disabled')
        os.makedirs(self.client)
        os.makedirs(self.disabled)
        self.env = mock.patch.dict(os.environ, {'KUNETSKA_DB_PATH': self.db_path})
        self.env.start()
        self.addCleanup(self.env.stop)
        saved = (backend._MANIFEST_HASH_CACHE, backend._MANIFEST_HASH_CACHE_LOADED,
                 backend._MANIFEST_HASH_CACHE_PATH)
        self.addCleanup(self._restore_cache, saved)
        backend._MANIFEST_HASH_CACHE = {}
        backend._MANIFEST_HASH_CACHE_LOADED = None
        backend._MANIFEST_HASH_CACHE_PATH = None
        app = Flask(__name__)
        app.secret_key = 'test-secret'
        backend.register_p0_routes(
            app, self.beammp, os.path.join(self.temp.name, 'settings.txt'),
            lambda *args, **kwargs: False, ['admin'],
            start_background=False,
            events_state_path=os.path.join(self.temp.name, 'state.json'),
            events_path=os.path.join(self.temp.name, 'events.ndjson'),
        )
        self.client_app = app.test_client()
        with self.client_app.session_transaction() as session:
            session['user'] = 'admin'

    @staticmethod
    def _restore_cache(saved):
        backend._MANIFEST_HASH_CACHE, backend._MANIFEST_HASH_CACHE_LOADED, \
            backend._MANIFEST_HASH_CACHE_PATH = saved

    def test_integrity_cache_and_baseline_statuses(self):
        make_zip(os.path.join(self.client, 'a.zip'))
        path_b = os.path.join(self.client, 'b.zip')
        path_c = os.path.join(self.disabled, 'c.zip')
        make_zip(path_b)
        make_zip(path_c)
        original = backend._zip_sha256
        calls = []

        def fake(path):
            calls.append(path)
            return original(path)

        with mock.patch.object(backend, '_zip_sha256', side_effect=fake):
            first = self.client_app.get('/api/p0/mods/integrity')
            self.assertEqual(200, first.status_code)
            data = first.get_json()
            self.assertEqual(3, data['total'])
            self.assertEqual(3, data['unknown'])
            self.assertEqual(3, len(calls))
            self.assertTrue(os.path.isfile(os.path.join(self.temp.name, 'mod_manifest_cache.json')))

            second = self.client_app.get('/api/p0/mods/integrity')
            self.assertEqual(200, second.status_code)
            self.assertEqual(3, len(calls), 'integrity endpoint must reuse cached hashes')

            baseline = self.client_app.post('/api/p0/mods/integrity/baseline', json={})
            self.assertEqual(200, baseline.status_code)
            self.assertEqual(3, baseline.get_json()['ok'])
            self.assertEqual(3, len(calls))

            make_zip(path_b, payload='changed-payload')
            changed = self.client_app.get('/api/p0/mods/integrity').get_json()
            self.assertEqual(1, changed['changed'])
            self.assertEqual(2, changed['ok'])
            self.assertEqual(4, len(calls), 'only the changed archive is rehashed')

            os.remove(path_c)
            missing = self.client_app.get('/api/p0/mods/integrity').get_json()
            self.assertEqual(3, missing['total'])
            self.assertEqual(1, missing['missing'])
            self.assertEqual(1, missing['changed'])
            self.assertEqual(1, missing['ok'])
            self.assertEqual(4, len(calls))

    def test_mods_manifest_endpoint_uses_cache(self):
        make_zip(os.path.join(self.client, 'a.zip'))
        original = backend._zip_sha256
        calls = []

        def fake(path):
            calls.append(path)
            return original(path)

        with mock.patch.object(backend, '_zip_sha256', side_effect=fake):
            with backend._MANIFEST_LOCK:
                backend._MANIFEST_CACHE.update(built_at=None, items=[], total_bytes=0)
            response = self.client_app.get('/api/p0/mods')
            self.assertEqual(200, response.status_code)
            self.assertEqual(1, len(response.get_json()['mods']))
            self.assertEqual(1, len(calls))
            refresh = self.client_app.post('/api/p0/mods/refresh', json={})
            self.assertEqual(200, refresh.status_code)
            self.assertEqual(1, len(calls), 'refresh reuses cached hashes for unchanged archives')
        with backend._MANIFEST_LOCK:
            backend._MANIFEST_CACHE.update(built_at=None, items=[], total_bytes=0)

    def test_frontend_uses_extended_timeouts_for_manifest_scans(self):
        source = read(P0_JS)
        for needle in (
            "p0Api('/api/p0/mods', { timeout: 60000 })",
            "p0Api('/api/p0/mods/integrity', { timeout: 60000 })",
            "p0Api('/api/p0/mods/integrity/baseline', Object.assign(p0JsonBody({}), { timeout: 60000 }))",
            "p0Api('/api/p0/mods/refresh', Object.assign(p0JsonBody({}), { timeout: 60000 }))",
            "p0Api('/api/p0/crash/scan', Object.assign(p0JsonBody({}), { timeout: 60000 }))",
        ):
            self.assertIn(needle, source)
        self.assertNotIn("p0Api('/api/p0/mods/integrity')", source)


if __name__ == '__main__':
    unittest.main()
