import io
import json
import os
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from dashboard.audio_store import AudioError, AudioStore


class AudioStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = AudioStore(os.path.join(self.temp.name, 'audio'), os.path.join(self.temp.name, 'client'))

    def add(self, name='song.ogg', target='race', data=b'abc', **kwargs):
        return self.store.add(io.BytesIO(data), name, target, **kwargs)[0]

    def test_add_list_delete_and_empty(self):
        track = self.add()
        self.assertEqual(self.store.list()['totals']['bytes'], 3)
        self.assertNotIn('stored_name', self.store.list()['tracks'][0])
        self.assertTrue(self.store.delete(track['id'])['empty'])
        self.assertFalse(os.path.exists(self.store.zip_path))
        with self.assertRaises(AudioError) as err:
            self.store.delete(track['id'])
        self.assertEqual(err.exception.status, 404)

    def test_singular_replace(self):
        first = self.add(target='night')
        with self.assertRaises(AudioError) as err:
            self.add(target='night')
        self.assertEqual(err.exception.status, 409)
        second = self.add(target='night', replace=True)
        self.assertNotEqual(first['id'], second['id'])
        self.assertEqual(self.store.list()['totals']['count'], 1)

    def test_extensions_and_sizes(self):
        for name, target in [('x.wav', 'race'), ('x.wav', 'night'), ('x.exe', 'race'), ('x.txt', 'mystery')]:
            with self.assertRaises(AudioError):
                self.add(name, target)
        with patch('dashboard.audio_store.MAX_FILE_BYTES', 2):
            with self.assertRaises(AudioError) as err:
                self.add()
            self.assertEqual(err.exception.code, 'file_too_large')
        with patch('dashboard.audio_store.MAX_TOTAL_BYTES', 5):
            with self.assertRaises(AudioError) as err:
                self.add(data=b'123456')
            self.assertEqual(err.exception.code, 'library_too_large')

    def test_layout_and_idempotent_rebuild(self):
        self.add('a.ogg', data=b'a')
        self.add('b.mp3', data=b'b')
        for target in ('night', 'dynasty', 'mystery'):
            self.add('x.ogg', target)
        with zipfile.ZipFile(self.store.zip_path) as archive:
            self.assertEqual(set(archive.namelist()), {'art/sound/race/race_01.ogg',
                'art/sound/race/race_02.mp3', 'art/sound/ke_night.ogg',
                'art/sound/ke_dynasty.ogg', 'art/sound/ke_mystery.ogg'})
        self.assertFalse(self.store.rebuild()['changed'])

    def test_traversal_ignored_and_clear(self):
        self.add()
        with open(self.store.manifest, encoding='utf-8') as f:
            tracks = json.load(f)
        bad = dict(tracks[0], id='f' * 32, stored_name='../outside.ogg')
        tracks.append(bad)
        with open(self.store.manifest, 'w', encoding='utf-8') as f:
            json.dump(tracks, f)
        self.assertEqual(self.store.list()['totals']['count'], 1)
        self.assertTrue(self.store.clear()['empty'])
        self.assertEqual(self.store.list()['totals']['count'], 0)
        self.assertFalse(os.path.exists(self.store.zip_path))


if __name__ == '__main__':
    unittest.main()
