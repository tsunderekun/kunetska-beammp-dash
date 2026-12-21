"""Check that every dashboard locale keeps full key parity with en.json."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
I18N_DIR = ROOT / 'dashboard' / 'static' / 'i18n'
PRIMARY = ('en.json', 'ru.json')
SECONDARY = ('de.json', 'es.json', 'fr.json', 'pl.json', 'pt-br.json')


def load_locale(path):
    with path.open(encoding='utf-8') as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise AssertionError('%s must contain a JSON object' % path.name)
    return data


class I18nLocalesTests(unittest.TestCase):
    def test_required_locale_files_exist(self):
        names = sorted(p.name for p in I18N_DIR.glob('*.json'))
        for name in PRIMARY + SECONDARY:
            self.assertIn(name, names)

    def test_primary_locales_have_same_keys(self):
        en = load_locale(I18N_DIR / 'en.json')
        ru = load_locale(I18N_DIR / 'ru.json')
        self.assertEqual(set(en), set(ru))
        self.assertGreater(len(en), 0)

    def test_all_locales_match_en_key_set(self):
        en = load_locale(I18N_DIR / 'en.json')
        en_keys = set(en)
        for path in sorted(I18N_DIR.glob('*.json')):
            with self.subTest(locale=path.name):
                data = load_locale(path)
                missing = sorted(en_keys - set(data))
                stale = sorted(set(data) - en_keys)
                self.assertEqual([], missing, 'missing keys in %s: %r' % (path.name, missing[:10]))
                self.assertEqual([], stale, 'stale keys in %s: %r' % (path.name, stale[:10]))
                self.assertEqual(en_keys, set(data))

    def test_all_locale_values_are_non_empty_strings(self):
        for path in sorted(I18N_DIR.glob('*.json')):
            with self.subTest(locale=path.name):
                data = load_locale(path)
                for key, value in data.items():
                    self.assertIsInstance(value, str, '%s: %r is not a string' % (path.name, key))
                    self.assertTrue(value.strip(), '%s: %r is empty' % (path.name, key))


if __name__ == '__main__':
    unittest.main()
