import json
import tempfile
import time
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
            MP = {
                GetPlayers = function() return players end,
                GetPlayerIdentifiers = function() return {beammp="123", ip="192.0.2.1"} end,
                DropPlayer = function(pid, reason) drops[#drops+1] = {pid, reason} end,
            }
        ''')
        source = SOURCE.read_text(encoding="utf-8")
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
        self.assertEqual(self.auth(), 0)

    def test_bans_and_matching_precedence(self):
        self.save(bans=[{"beammp": "123", "ip": "192.0.2.1", "reason": "grief", "until": 0}])
        self.assertEqual(self.auth({"beammp": "123"}), "Banned: grief")
        self.assertEqual(self.auth({"beammp": "456", "ip": "192.0.2.1"}), 0)
        self.assertEqual(self.auth({"ip": "192.0.2.1"}), "Banned: grief")

    def test_temporary_and_expired(self):
        self.save(bans=[{"ip": "192.0.2.1", "reason": "test", "until": int(time.time()) + 600}])
        self.assertRegex(self.auth({"ip": "192.0.2.1"}), r"^Banned: test \(until .* UTC\)$")
        self.save(bans=[{"ip": "192.0.2.1", "until": 1}])
        self.assertEqual(self.auth({"ip": "192.0.2.1"}), 0)

    def test_whitelist_and_admin(self):
        self.save(whitelist_enabled=False)
        self.assertEqual(self.auth(), 0)
        self.save(whitelist_enabled=True, whitelist=[{"beammp": "123"}])
        self.assertEqual(self.auth(), "Whitelist only")
        self.assertEqual(self.auth({"beammp": "123"}), 0)
        for role in ("ADMIN", "Moderator", "owner"):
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


if __name__ == "__main__":
    unittest.main()
