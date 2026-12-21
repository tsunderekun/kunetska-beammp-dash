"""Night and Dynasty spheres are back in the race pools.

Static checks cover the client pools, the server's existing effect/token
support and the docs; the Lua harness loads the real extension with mocks and
checks the claim-token flow for race and mystery pickups.
"""
import importlib
import os
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLIENT = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'lua' / 'ge' /
          'extensions' / 'kunetskaEvents.lua')
SERVER = ROOT / 'plugins' / 'server' / 'KunetskaEvents' / 'main.lua'
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'night_dynasty_harness.lua'

REQUIRED_PASSES = (
    'mystery_bag_has_night_dynasty',
    'race_night_forwards_claim_token',
    'race_dynasty_forwards_claim_token',
    'mystery_night_uses_mystery_token',
    'mystery_dynasty_uses_mystery_token',
)


def _runtime():
    for name in ('lua54', 'lua53'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


def _table_items(source, declaration):
    """Return the quoted items of a flat `name = { ... }` Lua table."""
    match = re.search(re.escape(declaration) + r'\s*=\s*\{([^}]*)\}', source)
    if not match:
        raise AssertionError('missing table: ' + declaration)
    return re.findall(r'"([^"]+)"', match.group(1))


def _integrity_kinds(source, field):
    lines = source.splitlines()
    for index, line in enumerate(lines):
        if 'integrity.' + field + '[kind]' in line and index > 0:
            match = re.search(r'for kind in \("([^"]*)"\):gmatch', lines[index - 1])
            if match:
                return match.group(1).split()
    raise AssertionError('missing integrity list: ' + field)


class NightDynastyStaticTests(unittest.TestCase):
    def setUp(self):
        self.client = CLIENT.read_text(encoding='utf-8')
        self.server = SERVER.read_text(encoding='utf-8')

    def test_race_pools_restored(self):
        hardcore = _table_items(self.client, 'local HARDCORE_PICKUPS')
        buffs = _table_items(self.client, 'local BUFF_TYPES')
        self.assertIn('night', hardcore)
        self.assertNotIn('dynasty', hardcore)
        self.assertIn('dynasty', buffs)
        self.assertNotIn('night', buffs)

    def test_free_roam_and_mystery_pools(self):
        pickups = _table_items(self.client, 'pickups')
        arcade = _table_items(self.client, 'arcade')
        hardcore_roam = _table_items(self.client, 'hardcore')
        mystery = _table_items(self.client, 'M._mysteryEffects')
        for items, name in ((pickups, 'freeRoam.pickups'),
                            (mystery, 'M._mysteryEffects')):
            self.assertIn('night', items, name)
            self.assertIn('dynasty', items, name)
        self.assertIn('dynasty', arcade)
        self.assertNotIn('night', arcade)
        self.assertNotIn('night', hardcore_roam)

    def test_server_support_exists(self):
        powerups = _integrity_kinds(self.server, 'powerups')
        effects = _integrity_kinds(self.server, 'effects')
        for kind in ('night', 'dynasty'):
            self.assertIn(kind, powerups)
            self.assertIn(kind, effects)
        self.assertIn('elseif kind == "night" then', self.server)
        self.assertIn('startNightEvent(math.random(20, 30))', self.server)
        self.assertIn('elseif kind == "dynasty" then', self.server)
        self.assertIn('startEveningEvent(22)', self.server)
        self.assertIn('if not pending or not currentClockTime() then return false end',
                      self.server)

    def test_docs_no_longer_say_spheres_do_not_spawn_in_races(self):
        ru = (ROOT / 'docs' / 'events.md').read_text(encoding='utf-8')
        en = (ROOT / 'docs' / 'en' / 'events.md').read_text(encoding='utf-8')
        self.assertNotIn('В заездах сфера не спавнится', ru)
        self.assertNotIn('В заездах не спавнится', ru)
        self.assertNotIn('does not spawn in races', en)
        self.assertIn('«Ночь»', ru)
        self.assertIn('«Династия»', ru)
        self.assertIn('хардкоре', ru)
        self.assertIn('аркаде', ru)
        self.assertIn('«Аркаде» — «Династия»', ru)
        self.assertIn('"Night"', en)
        self.assertIn('"Dynasty"', en)
        self.assertIn('hardcore', en.lower())
        self.assertIn('arcade', en.lower())
        self.assertIn('"Arcade" pool includes "Dynasty"', en)
        ru_events = (ROOT / 'docs' / 'events.md').read_text(encoding='utf-8')
        en_events = (ROOT / 'docs' / 'en' / 'events.md').read_text(encoding='utf-8')
        for text, marker in (
            (ru_events, 'В свободном выгуле «Ночь» и «Династия» тоже идут через серверный time sync'),
            (ru_events, '`ke_froam_time`'),
            (en_events, 'In free roam "Night" and "Dynasty" also go through the server time sync'),
            (en_events, '`ke_froam_time`'),
        ):
            self.assertIn(marker, text)
        for text, forbidden in (
            (ru_events, 'только проигрывают локальный трек'),
            (ru_events, 'небо и время суток не меняются'),
            (en_events, 'only play the local track'),
            (en_events, 'the sky and time of day do not change'),
        ):
            self.assertNotIn(forbidden, text)

    def test_docs_describe_free_roam_time_sync_and_time_module(self):
        ru = (ROOT / 'docs' / 'client-mod.md').read_text(encoding='utf-8')
        en = (ROOT / 'docs' / 'en' / 'client-mod.md').read_text(encoding='utf-8')
        for text, marker in (
            (ru, 'В заезде и в свободном выгуле серверный time sync'),
            (ru, '`ke_froam_time`'),
            (ru, 'сервер проверяет фазу, включённые сферы и троттлинг'),
            (ru, 'При выключенном модуле `time`'),
            (ru, 'в том числе из `???`'),
            (en, 'In a race and in free roam the server time sync'),
            (en, '`ke_froam_time`'),
            (en, 'the server checks the phase, enabled spheres and the throttle'),
            (en, 'With the `time` module off'),
            (en, 'including from `???`'),
        ):
            self.assertIn(marker, text)
        for text, forbidden in (
            (ru, 'только проигрывают локальный трек'),
            (ru, 'небо и время не меняются'),
            (en, 'only play the local track'),
            (en, 'the sky and time do not change'),
        ):
            self.assertNotIn(forbidden, text)


class NightDynastyLuaHarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')
        previous = Path.cwd()
        try:
            os.chdir(ROOT)
            runtime.execute(HARNESS.read_text(encoding='utf-8'))
            cls.text = str(runtime.globals().results_text)
            cls.failures = int(runtime.globals().results_fail)
            cls.prints = str(runtime.globals().prints_text)
        finally:
            os.chdir(previous)

    def test_required_passes(self):
        for name in REQUIRED_PASSES:
            self.assertIn('PASS ' + name, self.text)
        self.assertEqual(0, self.failures,
                         self.text + '\n--- prints ---\n' + self.prints)
        self.assertNotIn('FAIL', self.text)


if __name__ == '__main__':
    unittest.main()
