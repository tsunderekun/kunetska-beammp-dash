import os
from pathlib import Path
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
        with patch('dashboard.game_admins.os.replace', wraps=os.replace) as replace:
            game_admins.write_ids(self.path, ['12345', '12345', '67890'])
            self.assertEqual(Path(replace.call_args.args[0]).parent, self.path.parent)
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


if __name__ == '__main__':
    unittest.main()
