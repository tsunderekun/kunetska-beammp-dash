import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SERVER = ROOT / 'plugins/server/KunetskaEvents/main.lua'
CLIENT = ROOT / 'plugins/client/KunetskaEvents/lua/ge/extensions/kunetskaEvents.lua'
MANIFEST = ROOT / 'plugins/server/KunetskaEvents/modules.json'


class ModuleFlagsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = SERVER.read_text(encoding='utf-8')
        cls.client = CLIENT.read_text(encoding='utf-8')
        cls.modules = {m['id']: m for m in json.loads(MANIFEST.read_text(encoding='utf-8'))['modules']}

    def test_manifest(self):
        for name in ('time', 'hud', 'missions'):
            with self.subTest(module=name):
                module = self.modules[name]
                self.assertIs(module['optional'], True)
                self.assertIs(module['enabled'], True)
                self.assertIs(module['server'], True)
                self.assertIs(module['client'], True)
                self.assertNotIn('runtime gating not implemented yet', module.get('note', ''))

    def test_missions_manifest_state_and_settings(self):
        module = self.modules['missions']
        self.assertIsInstance(module['settings'], dict)
        self.assertNotIn('missions_enabled', module['settings'])
        self.assertIn('runtime/mission_stats.json', module['state_files'])

    def test_server_guards_and_handshake(self):
        defaults = self.server.split('local moduleFlags = {', 1)[1].split('}', 1)[0]
        self.assertIn('time = true', defaults)
        self.assertIn('hud = true', defaults)
        self.assertIn('missions = true', defaults)
        self.assertIn('"ke_modules"', self.server)
        self.assertIn('moduleFlags.time', self.server.split('KE.time.broadcastTime = function', 1)[1].split('KE.time.setClockTime = function', 1)[0])
        self.assertIn('moduleFlags.time', self.server.split('KE.writeStateJson = function()', 1)[1].split('local function', 1)[0])
        self.assertGreater(self.server.count('moduleFlags.time'), 5)
        self.assertGreater(self.server.count('moduleFlags.hud'), 0)
        self.assertGreater(self.server.count('moduleFlags.missions'), 0)
        self.assertIn('if not moduleFlags.missions then return end', self.server)
        self.assertNotIn('state.missions_enabled', self.server)

    def test_client_guards(self):
        self.assertIn('addSafeHandler("ke_modules", M.ke_modules)', self.client)
        self.assertIn('modulesHud', self.client.split('local function queueLeaderboardHud', 1)[1].split('local function updateLeaderboardHud', 1)[0])
        self.assertIn('modulesHud', self.client.split('local function onStandings', 1)[1].split('local function updateTelemetry', 1)[0])


if __name__ == '__main__':
    unittest.main()
