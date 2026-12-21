import json
import tempfile
import unittest
from pathlib import Path

from lupa.luajit21 import LuaRuntime


SOURCE = Path(__file__).resolve().parents[2] / "plugins/server/KunetskaEvents/main.lua"


class ModerationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.file = Path(self.tmp.name) / "moderation.json"
        self.lua = LuaRuntime(unpack_returned_tuples=True)

        def decode(text):
            try:
                value = json.loads(text)
                return self.lua.table_from(value, recursive=True) if isinstance(value, (dict, list)) else value
            except ValueError:
                return None

        g = self.lua.globals()
        g.decode_json = decode
        g.moderation_path = str(self.file).replace("\\", "/")
        self.lua.execute('''
            local real_open = io.open
            io.open = function(path, mode)
                if path == "Resources/Server/KunetskaEvents/moderation.json" then
                    return real_open(moderation_path, mode)
                end
                return nil
            end
            Util = {JsonDecode = function(text) return decode_json(text) end}
            players = {[2] = "Player"}
            drops = {}
            notices = {}
            client_events = {}
            identifiers = {beammp="123", ip="192.0.2.1"}
            now = 1760000000
            os.time = function() return now end
            MP = {
                GetPlayers = function() return players end,
                GetPlayerIdentifiers = function() return identifiers end,
                DropPlayer = function(pid, reason) drops[#drops+1] = {pid, reason} end,
                SendChatMessage = function(pid, text) notices[#notices+1] = {pid, text} end,
                TriggerClientEvent = function(...) client_events[#client_events+1] = {...} end,
            }
        ''')
        source = SOURCE.read_text(encoding="utf-8")
        # The assertions below use the Russian chat text; pin the language so
        # the English default does not change what this test covers.
        source = source.replace('language = "en"', 'language = "ru"', 1)
        source = source.rsplit("ke_onInit()", 1)[0]
        self.lua.execute(source + "\ntest_command = processCommandLine\ntest_players = writePlayersJson")

    def save(self, **data):
        self.file.write_text(json.dumps(data), encoding="utf-8")

    def auth(self, ids=None, role="user"):
        return self.lua.globals().ke_onPlayerAuth("Player", role, False,
            self.lua.table_from(ids) if ids is not None else None)

    def test_no_file_and_missing_identifiers(self):
        self.assertEqual(self.auth(), 0)
        self.save(bans=[{"beammp": "123", "until": 0}], whitelist_enabled=False)
        # Missing identifiers fall back to MP.GetPlayerIdentifiers by name.
        self.assertEqual(self.auth(), "Banned: ")
        self.assertEqual(self.lua.globals().ke_onPlayerAuth("Ghost", "user", False, None), 0)

    def test_bans_and_matching_precedence(self):
        self.save(bans=[{"beammp": "123", "ip": "192.0.2.1", "reason": "grief", "until": 0}])
        self.assertEqual(self.auth({"beammp": "123"}), "Banned: grief")
        self.assertEqual(self.auth({"beammp": "456", "ip": "192.0.2.1"}), 0)
        self.assertEqual(self.auth({"ip": "192.0.2.1"}), "Banned: grief")

    def test_temporary_and_expired(self):
        self.save(bans=[{"ip": "192.0.2.1", "reason": "test", "until": 1760000600}])
        self.assertRegex(self.auth({"ip": "192.0.2.1"}), r"^Banned: test \(until .* UTC\)$")
        self.save(bans=[{"ip": "192.0.2.1", "until": 1}])
        self.assertEqual(self.auth({"ip": "192.0.2.1"}), 0)

    def test_whitelist_and_admin(self):
        self.save(whitelist_enabled=False)
        self.assertEqual(self.auth(), 0)
        self.save(whitelist_enabled=True, whitelist=[{"beammp": "123"}])
        self.assertEqual(self.lua.globals().ke_onPlayerAuth("Ghost", "user", False, None), "Whitelist only")
        self.assertEqual(self.auth(), 0)
        self.assertEqual(self.auth({"beammp": "123"}), 0)
        for role in ("ADMIN", "Moderator", "owner", "adm", "mod", "OWNER"):
            self.assertEqual(self.auth(role=role), 0)
        self.save(whitelist_enabled=True, bans=[{"beammp": "123", "until": 0, "reason": "x"}])
        self.assertEqual(self.auth({"beammp": "123"}, "admin"), "Banned: x")

    def test_malformed_and_reload(self):
        self.file.write_text("{broken", encoding="utf-8")
        self.assertEqual(self.auth(), 0)
        self.save(whitelist_enabled=True)
        self.assertEqual(self.auth(), "Whitelist only")

    def test_kick(self):
        command = self.lua.globals().test_command
        for line in ("ADMIN|KICK|-1|bad", "ADMIN|KICK|3|bad", "ADMIN|KICK|x|bad"):
            command(line)
        self.assertEqual(len(self.lua.globals().drops), 0)
        command("ADMIN|KICK|2|bad|reason\x01" + "x" * 150)
        drop = self.lua.globals().drops[1]
        self.assertEqual(drop[1], 2)
        self.assertEqual(drop[2], "badreason" + "x" * 111)

    def test_permanent_mute_blocks_text_and_commands_with_rate_limit(self):
        self.save(version=2, mutes=[{"beammp": "123", "reason": "spam", "until": 0}])
        g = self.lua.globals()
        self.assertEqual(g.ke_onChatMessage(2, "Player", "hello"), 1)
        self.assertEqual(g.ke_onChatMessage(2, "Player", "/setfinish"), 1)
        self.assertEqual(len(g.client_events), 0)
        self.assertEqual(len(g.notices), 1)
        self.assertEqual(g.notices[1][1], 2)
        self.assertIn("Мут: spam", g.notices[1][2])
        g.now += 9
        g.ke_onChatMessage(2, "Player", "hello")
        self.assertEqual(len(g.notices), 1)
        g.now += 1
        g.ke_onChatMessage(2, "Player", "hello")
        self.assertEqual(len(g.notices), 2)
        g.test_command("ADMIN|KICK|2|test")
        self.assertEqual(len(g.drops), 1)

    def test_temp_mute_expires_and_reload(self):
        self.save(mutes=[{"beammp": "123", "reason": "test", "until": 1760000005}])
        g = self.lua.globals()
        self.assertEqual(g.ke_onChatMessage(2, "Player", "hello"), 1)
        self.assertIn("until 2025-10-09 08:53:25 UTC", g.notices[1][2])
        g.now += 5
        self.assertIsNone(g.ke_onChatMessage(2, "Player", "hello"))
        self.save(mutes=[{"beammp": "123", "until": 0}])
        self.assertEqual(g.ke_onChatMessage(2, "Player", "hello"), 1)

    def test_mute_identifier_matching(self):
        g = self.lua.globals()
        self.save(mutes=[{"beammp": "456", "ip": "192.0.2.1", "name": "Player", "until": 0}])
        self.assertIsNone(g.ke_onChatMessage(2, "Player", "hello"))
        g.identifiers = self.lua.table_from({"ip": "192.0.2.1"})
        self.assertEqual(g.ke_onChatMessage(2, "Player", "hello"), 1)
        self.save(mutes=[{"name": "Player", "until": 0}])
        self.assertIsNone(g.ke_onChatMessage(2, "Player", "hello"))

    def test_missing_malformed_and_v1_allow_commands(self):
        g = self.lua.globals()
        for content in (None, "{broken", json.dumps({"version": 1, "bans": []}),
                        json.dumps({"mutes": "invalid"})):
            if content is not None:
                self.file.write_text(content, encoding="utf-8")
            self.assertEqual(g.ke_onChatMessage(2, "Player", "/setfinish"), 1)
        self.assertEqual(len(g.client_events), 4)
        self.assertEqual(len(g.notices), 0)


if __name__ == "__main__":
    unittest.main()
