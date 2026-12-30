"""Check that Russian and English user docs stay in sync.

The test does not compare prose formatting. It guards against drift where a
feature, protocol token or diagram is documented in only one language: key
markers must appear in both files of a pair, the section structure (level-2
headings and code fences) must match, and bundled diagrams must be listed.
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RU_DIR = ROOT / 'docs'
EN_DIR = ROOT / 'docs' / 'en'

# Stable tokens (mostly wire fields, commands, endpoints and file names) that
# must be mentioned in both versions of each user-facing document pair.
PAIR_MARKERS = {
    'events': (
        'car_pick_mode',
        'SET_CAR_PICK_MODE',
        'car_pick_mode=player',
        'car_pick_mode=vote',
        'ke_car_vote',
        'ke_vote_car',
        'ke_prepare',
        'heat_final',
        'powerup_mode',
        'events.ndjson',
        'race_amend',
        'server_down',
        'state_stale',
        'calendar.wait_server',
        'diagrams/02_race-lifecycle',
        'diagrams/03_car-vote-flow',
        'ke_mission_route',
        'browse_timeout',
        'order_id',
        'mission_routes.txt',
    ),
    'dashboard': (
        'car_pick_mode',
        'SET_CAR_PICK_MODE|random|player|vote',
        '/api/events/tracks',
        '/api/events/status',
        'rating_percent',
        'rating_new',
        'calendar.wait_players',
        'calendar.wait_server',
        'server_down',
        'state_stale',
        'events.ndjson',
        'cmd.txt.append',
        'cmd_dropped',
        'X-Forwarded-For',
        'Sec-Fetch-Site',
        'DASHBOARD_ALLOWED_USERS',
        'KUNETSKA_AUDIO=0',
        'KUNETSKA_BRAND_LOGO_DIR',
    ),
    'client-mod': (
        'car_pick_mode=player',
        'car_pick_mode=vote',
        'ke_car_pick',
        'KunetskaCarPick',
        'ke_send_car',
        'ke_car_vote',
        'KunetskaCarVote',
        'ke_vote_car',
        'os.clock',
        'os.time',
        'KunetskaRaceRoulette',
        'ke_roulette',
        'ke_uiHudReady',
        'ke_prepare',
        'ke_radio_request()',
        'browse_timeout',
        'order_id',
    ),
    'installation': (
        'DASHBOARD_ALLOWED_USERS',
        'DASHBOARD_TRUSTED_PROXIES',
        'DASHBOARD_SECRET',
        'KUNETSKA_AUDIO',
        'deploy/install.sh',
        'modules.runtime',
        'time_state.json',
        'kunetska.db',
    ),
    'notifications': (
        'player.kick',
        'player.ban',
        'player.mute',
        'player.unban',
        'player.unmute',
        'race.start',
        'race.finish',
        'X-Kunetska-Event',
        'notify.json',
        'MarkdownV2',
        'socks5h://host:port',
    ),
    'taxi-algorithms': (
        'TaxiDriver Reloaded',
        'runtime/mission_routes.txt',
        '5★',
        '0★',
    ),
    'game-smoke': (
        '--setup-server',
        'KUNETSKA_SMOKE_AUTH_KEY',
        'MPCoreNetwork.connectToServer',
        'scripts/game_smoke.py',
        'scripts/game_smoke_vote.py',
        'car_pick_mode=vote',
        'ke_car_vote',
        'runtime/cmd.txt',
        'active_pool.txt',
        'vanilla_stats.json',
    ),
}

DIAGRAMS = (
    '01_runtime-files',
    '02_race-lifecycle',
    '03_car-vote-flow',
)


def read(path):
    return path.read_text(encoding='utf-8')


def structure(text):
    """Return (level-2 heading count, code fence count) for a markdown file."""
    lines = text.splitlines()
    headings = sum(1 for line in lines if line.startswith('## '))
    fences = sum(1 for line in lines if line.lstrip().startswith('```'))
    return headings, fences


class DocsSyncTests(unittest.TestCase):
    def test_doc_pairs_exist(self):
        for name in PAIR_MARKERS:
            with self.subTest(doc=name):
                self.assertTrue((RU_DIR / (name + '.md')).is_file(), name)
                self.assertTrue((EN_DIR / (name + '.md')).is_file(), name)

    def test_pair_markers_present_in_both_languages(self):
        failures = []
        for name, markers in PAIR_MARKERS.items():
            ru = read(RU_DIR / (name + '.md'))
            en = read(EN_DIR / (name + '.md'))
            for marker in markers:
                if marker not in ru:
                    failures.append('docs/%s.md missing %r' % (name, marker))
                if marker not in en:
                    failures.append('docs/en/%s.md missing %r' % (name, marker))
        self.assertEqual([], failures, 'RU/EN docs drift:\n' + '\n'.join(failures))

    def test_pair_structure_matches(self):
        failures = []
        for name in PAIR_MARKERS:
            ru = structure(read(RU_DIR / (name + '.md')))
            en = structure(read(EN_DIR / (name + '.md')))
            if ru != en:
                failures.append('%s: RU %r != EN %r (h2, fences)' % (name, ru, en))
        self.assertEqual([], failures, 'RU/EN structure drift:\n' + '\n'.join(failures))

    def test_diagrams_exist_and_are_referenced(self):
        diagrams_dir = RU_DIR / 'diagrams'
        all_docs = {}
        for path in sorted(RU_DIR.rglob('*.md')):
            all_docs[path] = read(path)
        for name in ('README.md', 'README.ru.md'):
            path = ROOT / name
            if path.is_file():
                all_docs[path] = read(path)
        for name in DIAGRAMS:
            for lang in ('ru', 'en'):
                asset = diagrams_dir / ('%s.%s.png' % (name, lang))
                with self.subTest(asset=asset.name):
                    self.assertTrue(asset.is_file(), asset.name)
                    self.assertTrue(
                        any(asset.name in text for text in all_docs.values()),
                        '%s is not referenced in docs/' % asset.name)
        readme_en = read(ROOT / 'README.md')
        readme_ru = read(ROOT / 'README.ru.md')
        self.assertIn('docs/diagrams/01_runtime-files.en.png', readme_en)
        self.assertIn('docs/diagrams/01_runtime-files.ru.png', readme_ru)
        self.assertIn('diagrams/', read(RU_DIR / 'README.md'))
        self.assertIn('diagrams/02_race-lifecycle.ru.png', read(RU_DIR / 'events.md'))
        self.assertIn('diagrams/02_race-lifecycle.en.png', read(EN_DIR / 'events.md'))
        self.assertIn('diagrams/03_car-vote-flow.ru.png', read(RU_DIR / 'events.md'))
        self.assertIn('diagrams/03_car-vote-flow.en.png', read(EN_DIR / 'events.md'))


if __name__ == '__main__':
    unittest.main()
