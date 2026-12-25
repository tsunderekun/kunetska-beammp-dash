"""Check that every dashboard locale keeps full key parity with en.json.

Secondary locales (de/es/fr/pl/pt-br) must not contain Cyrillic and must not
silently keep English text for translatable keys. Genuinely identical values
(units, tokens, brands, international words and legacy English copy) live in
an explicit whitelist so a forgotten translation fails instead of passing.
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
I18N_DIR = ROOT / 'dashboard' / 'static' / 'i18n'
PRIMARY = ('en.json', 'ru.json')
SECONDARY = ('de.json', 'es.json', 'fr.json', 'pl.json', 'pt-br.json')
CYRILLIC_RE = re.compile(r'[\u0400-\u04ff]')

# English values allowed to stay identical in a secondary locale: units and
# technical tokens, brand and theme names, placeholders with variables,
# international/loan words (OK, Start, Status, Duel, ...) and legacy English
# copy that predates strict secondary translation. A new key must not be
# added here without a reason; everything else must differ from en.json.
ALLOWED_IDENTICAL_EN = {
    'B',
    's',
    'DQ',
    'GB',
    'KB',
    'MB',
    'No',
    'OK',
    'km',
    '0 s',
    '5 s',
    'Ban',
    'CPU',
    'ID:',
    'Mod',
    'mod',
    'pts',
    '10 s',
    '15 s',
    'Auto',
    'Bans',
    'Chat',
    'Date',
    'Drag',
    'Duel',
    'Feed',
    'Kick',
    'Logs',
    'Mod:',
    'Mode',
    'Mute',
    'Name',
    'Ring',
    'Stop',
    'Type',
    'Vote',
    'auto',
    'km/h',
    'mods',
    '-hash',
    'Audit',
    'Derby',
    'Error',
    'Mutes',
    'Ocean',
    'Pause',
    'Place',
    'Proxy',
    'Rally',
    'Reset',
    'Sedan',
    'Start',
    'Total',
    'stale',
    'Action',
    'Backup',
    'Format',
    'Manual',
    'Marker',
    'Module',
    'Normal',
    'Online',
    'Place:',
    'Points',
    'Preset',
    'Server',
    'Sprint',
    'Status',
    'System',
    'Total:',
    'Unmute',
    'Update',
    'Violet',
    'client',
    'manual',
    'normal',
    '+15 min',
    'Action:',
    'Actions',
    'Asphalt',
    'Backups',
    'Contact',
    'Detail:',
    'Details',
    'Dynasty',
    'Format:',
    'Formats',
    'General',
    'Marker:',
    'Maximum',
    'Module:',
    'Modules',
    'Offline',
    'Podiums',
    'Points:',
    'Problem',
    'Restart',
    'Russian',
    'Status:',
    'Tracks:',
    'Updates',
    'Version',
    '−15 min',
    'Details:',
    'Distance',
    'Fairness',
    'Graphite',
    'Hardcore',
    'Incident',
    'Off-road',
    'Optional',
    'Podiums:',
    'Releases',
    'SHA-256:',
    'Snapshot',
    'Standard',
    'Version:',
    'Backups (',
    'Countdown',
    'Exception',
    'Hatchback',
    'Incidents',
    'Interface',
    'Snapshot:',
    'Snapshots',
    '/duel Name',
    'Collisions',
    'Countdown…',
    'Moderation',
    'Motorsport',
    'port 30814',
    'Description',
    'Format: {v}',
    'Player left',
    'Preset: {v}',
    'Race finish',
    'Resets: {v}',
    'Server stop',
    'Start derby',
    'from 100 hp',
    'from 200 hp',
    'from 300 hp',
    'from 500 hp',
    'from 700 hp',
    'from 900 hp',
    'Add selected',
    'Classes: {n}',
    'Confirmation',
    'Liquid Glass',
    'Participants',
    'Server crash',
    'Server start',
    'port {value}',
    'up to 100 hp',
    'up to 200 hp',
    'up to 300 hp',
    'up to 500 hp',
    '0 mods · 0 MB',
    '1800 — normal',
    'BeamNG Legacy',
    'BeamNG Modern',
    'Collapse chat',
    'Configuration',
    'Notifications',
    'Player joined',
    'in the HUD or',
    'Material You 3',
    'Open game chat',
    'Players online',
    'Server offline',
    '(in game: button',
    'Checkpoints: {v}',
    'Disqualification',
    'Restart in 1 min',
    'Restart in 5 min',
    'disqualification',
    'In-game permissions',
    'loading server.log…',
    'up to 700 hp (D–S1)',
    'up to 900 hp (D–S2)',
    'Notification timings',
    'Greeting in game chat',
    '{count} mods · {size}',
    'Change map and restart',
    'Loading configuration…',
    '{count} {unit} · {size}',
    '{value} mods · {size} MB',
    '{percent}% · {count} votes',
    'No players with a BeamMP ID',
    'Return to the last checkpoint',
    'Could not load the configuration.',
    'Save and restart (30 s countdown)',
    'Restart server: 30-second countdown, can be cancelled',
    'Restart the server after changing the map (30 s countdown)',
    'The power filter is off — all selected vehicles enter the pool.',
    'Chat announcement: restart in 1 minute. The server is not restarted.',
    'Chat announcement: restart in 5 minutes. The server is not restarted.',
    'Scrolls the log down when new lines arrive. Paused while updates are stopped.',
    'Allows saving an empty pool. Starting without cars requires a separate confirmation.',
    'The race filter is sent to the server; player and type filter the already loaded list.',
    'Deselect all participants. Starting with an empty list is blocked — pick at least one player.',
    'While the list is empty, commands work with a cooldown. Once at least one ID is added, only the list and ADM/ADMIN/OWNER roles apply.',
    'Changes wait for a server restart. Apply them with the explicit “Restart” action in the panel.\n            This toggle does not change the client archive; no reconnect is needed to refresh the ZIP.',
    'While the per-format limit is not full, the server generates new tracks and fills the library; afterwards it serves ready routes in rotation. Similar tracks are merged, the limit applies per format (per surface for rally); favourites and manual tracks are never evicted.',
}

# Russian values that are intentionally identical to English (names/tokens).
ALLOWED_RU_IDENTICAL_EN = {
    'BeamMP ID',
    'DQ',
    'ID:',
    'Liquid Glass',
    'Material You 3',
    'SHA-256:',
    '{count} {unit} · {size}',
}

# (locale stem, key) pairs allowed to contain Cyrillic in a secondary locale.
ALLOWED_CYRILLIC = set()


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

    def test_secondary_locales_have_no_cyrillic(self):
        for name in SECONDARY:
            data = load_locale(I18N_DIR / name)
            for key, value in data.items():
                if (Path(name).stem, key) in ALLOWED_CYRILLIC:
                    continue
                self.assertIsNone(
                    CYRILLIC_RE.search(value),
                    '%s: %r contains Cyrillic: %r' % (name, key, value))

    def test_secondary_locales_translate_english(self):
        en = load_locale(I18N_DIR / 'en.json')
        for name in SECONDARY:
            data = load_locale(I18N_DIR / name)
            untranslated = sorted(
                key for key, value in data.items()
                if value == en[key] and value not in ALLOWED_IDENTICAL_EN
            )
            self.assertEqual(
                [], untranslated,
                '%s keeps English for: %r' % (name, untranslated[:15]))

    def test_russian_translates_english(self):
        en = load_locale(I18N_DIR / 'en.json')
        ru = load_locale(I18N_DIR / 'ru.json')
        untranslated = sorted(
            key for key, value in ru.items()
            if value == en[key] and value not in ALLOWED_RU_IDENTICAL_EN
        )
        self.assertEqual(
            [], untranslated,
            'ru keeps English for: %r' % (untranslated[:15],))


if __name__ == '__main__':
    unittest.main()
