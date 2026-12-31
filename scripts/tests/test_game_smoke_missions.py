"""Tests for scripts/game_smoke_missions.py (no Windows game or SSH needed)."""
import subprocess
import unittest

from scripts import game_smoke
from scripts import game_smoke_missions as missions


class FixtureTests(unittest.TestCase):
    def test_fixture_settings_and_mission_config_are_safe(self):
        text = missions.render_fixture_settings()
        self.assertIn("race_format=sprint\n", text)
        self.assertIn("ready_check_enabled=0\n", text)
        self.assertIn("powerup_mode=off\n", text)
        self.assertIn("language=en\n", text)
        config = missions.render_mission_config()
        self.assertIn("events_enabled=0\n", config)
        self.assertIn("multi_stop_enabled=0\n", config)
        self.assertIn("chaining_enabled=0\n", config)
        self.assertIn("taxi_classes=passenger\n", config)
        self.assertIn("taxi_damage_limit=90\n", config)
        self.assertIn("class_override=covet|passenger\n", config)

    def test_modules_runtime_enables_missions(self):
        lines = missions.FIXTURE_MODULES_RUNTIME.splitlines()
        self.assertIn("missions=1", lines)
        self.assertEqual(len(game_smoke.FIXTURE_MODULES_RUNTIME.splitlines()) + 1,
                         len(lines))

    def test_ssh_fixture_writer_writes_mission_files(self):
        class RecordingServer(missions.MissionSshServer):
            def __init__(self):
                super().__init__("user@example")
                self.writes = {}

            def run(self, body, check=True):
                return subprocess.CompletedProcess(["ssh"], 0, b"", b"")

            def write_text(self, relative, text):
                self.writes[relative] = text

        server = RecordingServer()
        server.write_fixture_files()
        base_rel = "Resources/Server/KunetskaEvents/"
        self.assertIn("race_format=sprint\n", server.writes[base_rel + "settings.txt"])
        self.assertIn("covet|Ibishu Covet|race",
                      server.writes[base_rel + "active_pool.txt"])
        self.assertIn("missions=1",
                      server.writes[base_rel + "modules.runtime"])
        self.assertIn("events_enabled=0\n",
                      server.writes[base_rel + "mission_config.txt"])


class HelperTests(unittest.TestCase):
    def test_parse_mission_offers(self):
        raw = ("offer|42|taxi|econom|Anna|Cafe|Airport|"
               "100.5|200.5|300.5|900.0|200.0|300.0|1000|120|250|1|2")
        parsed = missions.parse_mission_offers(raw)
        self.assertEqual("42", parsed["order_id"])
        self.assertEqual("taxi", parsed["format"])
        self.assertEqual("econom", parsed["tariff"])
        self.assertEqual("Anna", parsed["passenger"])
        self.assertEqual("Cafe", parsed["pickup_label"])
        self.assertEqual("Airport", parsed["destination"])
        self.assertEqual({"x": 100.5, "y": 200.5, "z": 300.5}, parsed["pickup"])
        self.assertEqual({"x": 900.0, "y": 200.0, "z": 300.0}, parsed["dropoff"])
        self.assertEqual(1000.0, parsed["distance"])
        self.assertEqual(120.0, parsed["eta"])
        self.assertEqual(250.0, parsed["fare"])
        self.assertTrue(parsed["urgent"])
        self.assertEqual(2, parsed["offers_count"])
        self.assertIsNone(missions.parse_mission_offers("none"))
        self.assertIsNone(missions.parse_mission_offers(""))
        self.assertIsNone(missions.parse_mission_offers("broken"))

    def test_parse_mission_state_active_and_reset(self):
        raw = ("state|1|taxi|econom|Anna|to_pickup||100.5|200.5|300.5|"
               "900.0|200.0|300.0|Airport|250||120|30|60|45|5|0||12.3")
        parsed = missions.parse_mission_state(raw)
        self.assertTrue(parsed["active"])
        self.assertEqual("to_pickup", parsed["stage"])
        self.assertEqual("taxi", parsed["format"])
        self.assertEqual("econom", parsed["tariff"])
        self.assertEqual("Anna", parsed["passenger"])
        self.assertEqual({"x": 100.5, "y": 200.5, "z": 300.5}, parsed["pickup"])
        self.assertEqual({"x": 900.0, "y": 200.0, "z": 300.0}, parsed["dropoff"])
        self.assertEqual(250.0, parsed["fare"])
        self.assertEqual(120.0, parsed["eta"])
        self.assertEqual(30.0, parsed["wait_limit"])
        self.assertEqual(12.3, parsed["distance_to_target"])
        reset = "|".join(["state", "0"] + [""] * 21 + ["0"])
        reset_state = missions.parse_mission_state(reset)
        self.assertFalse(reset_state["active"])
        self.assertIsNone(reset_state["pickup"])
        self.assertIsNone(reset_state["fare"])
        self.assertIsNone(missions.parse_mission_state("none"))

    def test_parse_vehicle_info(self):
        info = missions.parse_vehicle_info("17|covet|10.50|20.00|30.25")
        self.assertEqual("17", info["id"])
        self.assertEqual("covet", info["model"])
        self.assertEqual({"x": 10.5, "y": 20.0, "z": 30.25}, info["position"])
        no_pos = missions.parse_vehicle_info("17|covet|||")
        self.assertEqual("covet", no_pos["model"])
        self.assertIsNone(no_pos["position"])
        self.assertIsNone(missions.parse_vehicle_info("none"))

    def test_lua_snippets_are_single_line_and_use_bridges(self):
        self.assertIn("ke_mission_start", missions.LUA_MISSION_START)
        self.assertIn("E._mission", missions.LUA_MISSION_STATE)
        self.assertIn("safeTeleport", missions.LUA_MISSION_TELEPORT)
        self.assertIn("setVelocity", missions.LUA_MISSION_TELEPORT)
        self.assertIn('"42"', missions.lua_accept_snippet("42"))
        for code in (
            missions.LUA_MISSION_READY,
            missions.LUA_MISSION_START,
            missions.LUA_MISSION_OFFERS,
            missions.LUA_MISSION_STATE,
            missions.LUA_VEHICLE_INFO,
            missions.LUA_SPAWN_COVET,
            missions.LUA_MISSION_TELEPORT,
            missions.lua_accept_snippet("42"),
        ):
            self.assertNotIn("\n", code)

    def test_validate_mission_complete(self):
        data = {
            "pid": 0, "name": "tester", "format": "taxi", "tariff": "econom",
            "score": 120, "stars": 5, "distance": 1000.0, "time": 20,
            "reason": "completed", "penalties": "",
        }
        result = missions.validate_mission_complete(
            data, expected_format="taxi", expected_tariff="econom")
        self.assertEqual(120, result["score"])
        self.assertEqual(5, result["stars"])
        self.assertEqual("", result["penalties"])
        with self.assertRaises(game_smoke.SmokeError):
            missions.validate_mission_complete(dict(data, reason="timeout"))
        with self.assertRaises(game_smoke.SmokeError):
            missions.validate_mission_complete(dict(data, score=0))
        with self.assertRaises(game_smoke.SmokeError):
            missions.validate_mission_complete(dict(data, stars=0))
        with self.assertRaises(game_smoke.SmokeError):
            missions.validate_mission_complete(dict(data, penalties=None))

    def test_validate_active_mission_requires_identity_and_points(self):
        state = {
            "active": True, "format": "taxi", "tariff": "econom",
            "passenger": "Anna", "fare": 250.0,
            "pickup": {"x": 1.0, "y": 2.0, "z": 3.0},
            "dropoff": {"x": 4.0, "y": 5.0, "z": 6.0},
        }
        missions.validate_active_mission(state)
        with self.assertRaises(game_smoke.SmokeError):
            missions.validate_active_mission(dict(state, tariff=""))
        with self.assertRaises(game_smoke.SmokeError):
            missions.validate_active_mission(dict(state, fare=0))
        with self.assertRaises(game_smoke.SmokeError):
            missions.validate_active_mission(dict(state, pickup=None))

    def test_format_mission_report(self):
        report = {
            "order_id": "42", "format": "taxi", "passenger": "Anna",
            "tariff": "econom", "fare": 250,
            "pickup_label": "Cafe",
            "pickup": {"x": 100.5, "y": 200.5, "z": 300.5},
            "destination": "Airport",
            "dropoff": {"x": 900.0, "y": 200.0, "z": 300.0},
            "distance": 1000.0, "score": 120, "stars": 5,
            "reason": "completed", "penalties": "",
        }
        text = missions.format_mission_report(report)
        self.assertTrue(text.startswith("GAME MISSION SMOKE PASS\n"))
        self.assertIn("order: 42", text)
        self.assertIn("format: taxi", text)
        self.assertIn("pickup: Cafe (100.5, 200.5, 300.5)", text)
        self.assertIn("dropoff: Airport (900.0, 200.0, 300.0)", text)
        self.assertIn("distance: 1000m", text)
        self.assertIn("score: 120", text)
        self.assertIn("stars: 5", text)
        self.assertIn("reason: completed", text)


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.now += max(0.0, float(seconds))


def _state_raw(active, stage, *, completed=False, score=0):
    if not active:
        values = [""] * 22
    else:
        values = [
            "taxi", "econom", "Anna", stage, "wait_loading",
            "100.0", "200.0", "300.0", "900.0", "200.0", "300.0",
            "Airport", "250", "1000", "120", "30", "60", "45",
            "5", str(score),
            "", "0",
        ]
    # values fill tokens 3..24 (22 tokens); add active + marker at token 2? No:
    # tokens: state, active, then 22 values listed above (format..distance_to_target).
    return "|".join(["state", "1" if active else "0"] + values)


class FakeMissionServer:
    def __init__(self):
        self.phase = "idle"
        self.vehicle_exists = False
        self.mission_active = False
        self.stage = ""
        self.saw_unloading = False
        self.event_log = [
            {"ts": 0, "type": "mission_complete", "data": {"reason": "old"}},
        ]
        self.commands = []
        self.offer_text = (
            "offer|42|taxi|econom|Anna|Cafe|Airport|"
            "100.5|200.5|300.5|900.0|200.0|300.0|1000|120|250|0|1"
        )

    def append_cmd(self, line):
        self.commands.append(line)
        if line == "START_RACE|1|15|1":
            self.phase = "racing"
            self.vehicle_exists = True
        elif line == "STOP_RACE":
            self.phase = "idle"

    def state(self):
        return {"phase": self.phase, "race_format": "sprint"}

    def events(self):
        return list(self.event_log)

    def complete(self):
        self.event_log.append({"ts": 5, "type": "mission_complete", "data": {
            "pid": 0, "name": "tester", "format": "taxi", "tariff": "econom",
            "score": 120, "stars": 5, "distance": 1000.0, "time": 20,
            "reason": "completed", "penalties": "",
        }})

    def state_raw(self):
        if not self.mission_active:
            return _state_raw(False, "")
        if self.stage == "unloading" and self.saw_unloading:
            return _state_raw(False, "")
        if self.stage == "unloading":
            self.saw_unloading = True
            return _state_raw(True, "unloading", score=120)
        if self.stage == "loading":
            self.stage = "to_dropoff"
            return _state_raw(True, "loading", score=0)
        return _state_raw(True, self.stage, score=0)


class FakeMissionGame:
    def __init__(self, server, drop_vehicle_on_stop=False):
        self.server = server
        self.drop_vehicle_on_stop = drop_vehicle_on_stop
        self.offers_ready = False
        self.ready = False

    def ensure_ready(self):
        self.ready = True

    def lua(self, code, timeout=2.0):
        server = self.server
        if code == missions.LUA_MISSION_READY:
            return "ready"
        if code == missions.LUA_VEHICLE_INFO:
            if server.vehicle_exists:
                return "17|covet|10.00|20.00|30.00"
            return "none"
        if code == missions.LUA_SPAWN_COVET:
            server.vehicle_exists = True
            return "spawned"
        if code == missions.LUA_MISSION_START:
            self.offers_ready = True
            return "started"
        if code == missions.LUA_MISSION_OFFERS:
            return server.offer_text if self.offers_ready else "none"
        if "ke_mission_accept" in code:
            self.offers_ready = False
            server.mission_active = True
            server.stage = "to_pickup"
            return "accepted"
        if code == missions.LUA_MISSION_STATE:
            return server.state_raw()
        if code == missions.LUA_MISSION_TELEPORT:
            if server.stage == "to_pickup":
                server.stage = "loading"
            elif server.stage == "to_dropoff":
                server.stage = "unloading"
                server.complete()
            return "100.00|200.00|300.00"
        return "true"


class RunMissionSmokeTests(unittest.TestCase):
    def test_run_mission_smoke_success(self):
        clk = FakeClock()
        server = FakeMissionServer()
        game = FakeMissionGame(server)
        report = missions.run_mission_smoke(
            server, game, timeout=10.0, clock=clk.clock, sleep=clk.sleep, poll=0.1)
        self.assertTrue(game.ready)
        self.assertEqual(["START_RACE|1|15|1", "STOP_RACE"], server.commands)
        self.assertEqual("42", report["order_id"])
        self.assertEqual("taxi", report["format"])
        self.assertEqual("econom", report["tariff"])
        self.assertEqual(120, report["score"])
        self.assertEqual(5, report["stars"])
        self.assertEqual("completed", report["reason"])
        text = missions.format_mission_report(report)
        self.assertTrue(text.startswith("GAME MISSION SMOKE PASS\n"))

    def test_run_mission_smoke_spawns_fallback_vehicle(self):
        clk = FakeClock()
        server = FakeMissionServer()
        game = FakeMissionGame(server)

        def state_with_drop():
            current = FakeMissionServer.state(server)
            if current["phase"] == "idle" and server.vehicle_exists:
                server.vehicle_exists = False
            return current

        server.state = state_with_drop
        report = missions.run_mission_smoke(
            server, game, timeout=10.0, clock=clk.clock, sleep=clk.sleep, poll=0.1)
        self.assertTrue(server.vehicle_exists)
        self.assertEqual("completed", report["reason"])


class CliTests(unittest.TestCase):
    def test_defaults_target_disposable_mission_server(self):
        args = missions.parse_args(["--ssh", "user@example"])
        self.assertEqual("~/ke_smoke_missions_server", args.remote_dir)
        self.assertEqual(30816, args.port)
        self.assertEqual(game_smoke.MAP_PATH_DEFAULT, args.map)
        self.assertFalse(args.setup_server)
        self.assertEqual(game_smoke.AUTH_KEY_ENV, args.auth_key_env)
        self.assertEqual(60.0, args.timeout)
        self.assertEqual(90.0, args.connect_timeout)

    def test_ssh_requires_target(self):
        with self.assertRaises(SystemExit):
            missions.parse_args([])


if __name__ == "__main__":
    unittest.main()
