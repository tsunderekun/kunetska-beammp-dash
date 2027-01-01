"""Tests for scripts/game_smoke_missions.py (no Windows game or SSH needed)."""
import importlib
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
        config = server.writes[base_rel + "mission_config.txt"]
        for line in (
            "events_enabled=0",
            "no_show_chance=0",
            "address_change_chance=0",
            "multi_stop_enabled=0",
            "multi_stop_chance=0",
            "chaining_enabled=0",
            "loading_timeout=45",
            "pickup_grace=30",
            "taxi_damage_limit=90",
            "taxi_classes=passenger",
            "delivery_classes=pickup_van",
            "class_override=covet|passenger",
        ):
            self.assertIn(line + "\n", config)
        self.assertEqual(missions.render_mission_config(), config)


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
            "wait_limit": 30.0, "trip_limit": 60.0, "load_limit": 45.0,
        }
        missions.validate_active_mission(state)
        with self.assertRaises(game_smoke.SmokeError):
            missions.validate_active_mission(dict(state, tariff=""))
        with self.assertRaises(game_smoke.SmokeError):
            missions.validate_active_mission(dict(state, fare=0))
        with self.assertRaises(game_smoke.SmokeError):
            missions.validate_active_mission(dict(state, pickup=None))
        for field in ("wait_limit", "trip_limit", "load_limit"):
            with self.subTest(field=field):
                with self.assertRaises(game_smoke.SmokeError):
                    missions.validate_active_mission(dict(state, **{field: 0}))
                with self.assertRaises(game_smoke.SmokeError):
                    missions.validate_active_mission(dict(state, **{field: None}))

    def test_validate_active_mission_checks_offer_consistency(self):
        state = {
            "active": True, "format": "taxi", "tariff": "econom",
            "passenger": "Anna", "fare": 250.0,
            "pickup": {"x": 100.5, "y": 200.5, "z": 300.5},
            "dropoff": {"x": 900.0, "y": 200.0, "z": 300.0},
            "wait_limit": 30.0, "trip_limit": 60.0, "load_limit": 45.0,
        }
        offer = missions.parse_mission_offers(
            "offer|42|taxi|econom|Anna|Cafe|Airport|"
            "100.5|200.5|300.5|900.0|200.0|300.0|1000|120|250|0|1"
        )
        missions.validate_active_mission(state, offer)
        with self.assertRaises(game_smoke.SmokeError):
            missions.validate_active_mission(dict(state, format="delivery"), offer)
        with self.assertRaises(game_smoke.SmokeError):
            missions.validate_active_mission(dict(state, tariff="comfort"), offer)
        with self.assertRaises(game_smoke.SmokeError):
            missions.validate_active_mission(dict(state, passenger="Boris"), offer)
        with self.assertRaises(game_smoke.SmokeError):
            missions.validate_active_mission(
                dict(state, pickup={"x": 10.0, "y": 200.5, "z": 300.5}), offer)
        with self.assertRaises(game_smoke.SmokeError):
            missions.validate_active_mission(
                dict(state, dropoff={"x": 900.0, "y": 200.0, "z": 310.0}), offer)

    def test_find_new_mission_complete_handles_rotation_and_old_entries(self):
        old = {"ts": 0, "type": "mission_complete", "data": {"reason": "old"}}
        fresh = {"ts": 5, "type": "mission_complete", "data": {
            "reason": "completed", "score": 120}}
        baseline = missions.mission_complete_baseline(
            [{"ts": 1, "type": "race_start"}, old])
        self.assertEqual([missions.mission_complete_signature(old)], baseline)
        self.assertIsNone(missions.find_new_mission_complete([old], baseline))
        self.assertEqual(fresh, missions.find_new_mission_complete(
            [old, fresh], baseline))
        # Rotation removed the old journal: only the fresh event remains.
        self.assertEqual(fresh, missions.find_new_mission_complete([fresh], baseline))
        # Duplicate identical old entries are matched against a matching baseline.
        duplicate_baseline = missions.mission_complete_baseline([old, old])
        self.assertIsNone(missions.find_new_mission_complete([old, old], duplicate_baseline))
        self.assertEqual(fresh, missions.find_new_mission_complete(
            [old, old, fresh], duplicate_baseline))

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


class LuaTeleportTests(unittest.TestCase):
    SETUP_LUA = r"""
calls = { safe = 0, fallback = 0 }
pos = { x = 0, y = 0, z = 0 }
leave_fallback_wrong = false
function vec3(x, y, z) return { x = x, y = y, z = z } end
function quatFromDir(dir, up) return { x = 0, y = 0, z = 0, w = 1 } end
vehicle = {}
function vehicle:getPosition()
  return { x = pos.x, y = pos.y, z = pos.z }
end
function vehicle:setPositionRotation(x, y, z, qx, qy, qz, qw)
  calls.fallback = calls.fallback + 1
  calls.fallbackPos = { x = x, y = y, z = z }
  if not leave_fallback_wrong then
    pos.x = x; pos.y = y; pos.z = z
  end
end
function vehicle:queueLuaCommand(cmd) calls.velocity = cmd end
function vehicle:getRefNodeId() return 0 end
function vehicle:applyClusterVelocityScaleAdd(a, b, c, d, e) end
be = { getPlayerVehicle = function(i) return vehicle end }
spawn = {}
extensions = { kunetskaEvents = { _mission = {
  active = true,
  stage = "to_pickup",
  pickup = { x = 100.5, y = 200.5, z = 300.5 },
  dropoff = { x = 900.0, y = 200.0, z = 300.0 },
} } }
"""

    def _runtime(self):
        runtime = None
        for name in ("lua53", "lua54"):
            try:
                module = importlib.import_module("lupa." + name)
                runtime = module.LuaRuntime(unpack_returned_tuples=True)
                break
            except Exception:
                continue
        if runtime is None:
            self.skipTest("lupa with Lua 5.3 or 5.4 is required")
        runtime.execute(self.SETUP_LUA)
        return runtime

    def _run(self, runtime):
        runtime.execute(
            "teleport_ok, teleport_result = pcall(function() "
            + missions.LUA_MISSION_TELEPORT + " end)"
        )
        return (bool(runtime.globals().teleport_ok),
                str(runtime.globals().teleport_result))

    def test_teleport_success_moves_to_target_without_fallback(self):
        runtime = self._runtime()
        runtime.execute("""
function spawn.safeTeleport(v, p, rot)
  calls.safe = calls.safe + 1
  calls.safePos = { x = p.x, y = p.y, z = p.z }
  pos.x = p.x; pos.y = p.y; pos.z = p.z
  return true
end
""")
        ok, result = self._run(runtime)
        self.assertTrue(ok, result)
        calls = runtime.globals().calls
        self.assertEqual(1, calls.safe)
        self.assertEqual(0, calls.fallback)
        self.assertAlmostEqual(301.3, calls.safePos.z, places=3)
        self.assertEqual("100.50|200.50|301.30", result)
        self.assertIn("setVelocity", calls.velocity)

    def test_teleport_false_or_wrong_position_uses_fallback_on_target_z(self):
        for case, body in (
            ("false", "return false"),
            ("nil", "return nil"),
            ("true_wrong_z", "return true"),
            ("raises", "error('teleport exploded')"),
        ):
            with self.subTest(case=case):
                runtime = self._runtime()
                runtime.execute("""
function spawn.safeTeleport(v, p, rot)
  calls.safe = calls.safe + 1
  calls.safePos = { x = p.x, y = p.y, z = p.z }
  pos.x = 100.5; pos.y = 200.5; pos.z = 290.0
  %s
end
""" % body)
                ok, result = self._run(runtime)
                self.assertTrue(ok, result)
                calls = runtime.globals().calls
                self.assertEqual(1, calls.safe)
                self.assertEqual(1, calls.fallback)
                self.assertAlmostEqual(301.3, calls.safePos.z, places=3)
                # Fallback must receive p.z (already t.z+0.8), not +0.8 again.
                self.assertAlmostEqual(301.3, calls.fallbackPos.z, places=3)
                self.assertNotAlmostEqual(302.1, calls.fallbackPos.z, places=3)
                self.assertEqual("100.50|200.50|301.30", result)

    def test_teleport_fails_when_fallback_also_misses_target(self):
        runtime = self._runtime()
        runtime.execute("""
leave_fallback_wrong = true
function spawn.safeTeleport(v, p, rot)
  calls.safe = calls.safe + 1
  pos.x = 100.5; pos.y = 200.5; pos.z = 290.0
  return false
end
""")
        ok, result = self._run(runtime)
        self.assertFalse(ok)
        self.assertIn("teleport failed:", result)
        self.assertEqual(1, runtime.globals().calls.fallback)

    def test_teleport_fails_when_only_xy_matches_but_z_is_wrong(self):
        runtime = self._runtime()
        runtime.execute("""
leave_fallback_wrong = true
function spawn.safeTeleport(v, p, rot)
  calls.safe = calls.safe + 1
  pos.x = 100.5; pos.y = 200.5; pos.z = 290.0
  return true
end
""")
        ok, result = self._run(runtime)
        self.assertFalse(ok)
        self.assertIn("teleport failed:", result)


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.now += max(0.0, float(seconds))


def _state_raw(active, stage, *, score=0):
    if not active:
        values = [""] * 22
    else:
        values = [
            "taxi", "econom", "Anna", stage, "wait_loading",
            "100.5", "200.5", "300.5", "900.0", "200.0", "300.0",
            "Airport", "250", "1000", "120", "30", "60", "45",
            "5", str(score),
            "", "0",
        ]
    # values fill tokens 3..24 (22 tokens); add active at token 2.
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

    def test_run_mission_smoke_survives_skipped_loading_stage(self):
        class SkipLoadingServer(FakeMissionServer):
            def state_raw(self):
                if not self.mission_active:
                    return _state_raw(False, "")
                if self.stage == "loading":
                    self.stage = "to_dropoff"
                    return _state_raw(True, "to_dropoff", score=0)
                if self.stage == "unloading" and self.saw_unloading:
                    return _state_raw(False, "")
                if self.stage == "unloading":
                    self.saw_unloading = True
                    return _state_raw(True, "unloading", score=120)
                return _state_raw(True, self.stage, score=0)

        class RecordingGame(FakeMissionGame):
            def __init__(self, server):
                super().__init__(server)
                self.teleports = []

            def lua(self, code, timeout=2.0):
                if code == missions.LUA_MISSION_TELEPORT:
                    self.teleports.append(self.server.stage)
                return super().lua(code, timeout)

        clk = FakeClock()
        server = SkipLoadingServer()
        game = RecordingGame(server)
        report = missions.run_mission_smoke(
            server, game, timeout=10.0, clock=clk.clock, sleep=clk.sleep, poll=0.1)
        self.assertEqual("completed", report["reason"])
        self.assertEqual(["to_pickup", "to_dropoff"], game.teleports)
        self.assertNotIn("loading", game.teleports)
        self.assertIsNotNone(report["dropoff"])

    def test_run_mission_smoke_survives_skipped_unloading_stage(self):
        class SkipUnloadingServer(FakeMissionServer):
            def state_raw(self):
                if not self.mission_active:
                    return _state_raw(False, "")
                if self.stage == "loading":
                    self.stage = "to_dropoff"
                    return _state_raw(True, "to_dropoff", score=0)
                if self.stage == "unloading":
                    self.mission_active = False
                    return _state_raw(False, "")
                return _state_raw(True, self.stage, score=0)

        class RecordingGame(FakeMissionGame):
            def __init__(self, server):
                super().__init__(server)
                self.teleports = []

            def lua(self, code, timeout=2.0):
                if code == missions.LUA_MISSION_TELEPORT:
                    self.teleports.append(self.server.stage)
                return super().lua(code, timeout)

        clk = FakeClock()
        server = SkipUnloadingServer()
        game = RecordingGame(server)
        report = missions.run_mission_smoke(
            server, game, timeout=10.0, clock=clk.clock, sleep=clk.sleep, poll=0.1)
        self.assertEqual("completed", report["reason"])
        self.assertEqual(["to_pickup", "to_dropoff"], game.teleports)

    def test_run_mission_smoke_allows_mission_ending_before_loading_poll(self):
        class ImmediateCompleteGame(FakeMissionGame):
            def lua(self, code, timeout=2.0):
                if (code == missions.LUA_MISSION_TELEPORT
                        and self.server.stage == "to_pickup"):
                    self.server.mission_active = False
                    self.server.complete()
                    return "100.50|200.50|301.30"
                return super().lua(code, timeout)

        clk = FakeClock()
        server = FakeMissionServer()
        game = ImmediateCompleteGame(server)
        report = missions.run_mission_smoke(
            server, game, timeout=10.0, clock=clk.clock, sleep=clk.sleep, poll=0.1)
        self.assertEqual("completed", report["reason"])
        self.assertEqual({"x": 900.0, "y": 200.0, "z": 300.0}, report["dropoff"])

    def test_run_mission_smoke_fails_on_initial_events_read_error(self):
        class BrokenEventsServer(FakeMissionServer):
            def events(self):
                raise game_smoke.SmokeError("ssh down")

        clk = FakeClock()
        server = BrokenEventsServer()
        game = FakeMissionGame(server)
        with self.assertRaises(game_smoke.SmokeError) as ctx:
            missions.run_mission_smoke(
                server, game, timeout=1.0, clock=clk.clock,
                sleep=clk.sleep, poll=0.1)
        self.assertIn("ssh down", str(ctx.exception))
        self.assertEqual([], server.commands)

    def test_run_mission_smoke_retries_transient_initial_events_error(self):
        class FlakyEventsServer(FakeMissionServer):
            def __init__(self):
                super().__init__()
                self.failures = 1

            def events(self):
                if self.failures:
                    self.failures -= 1
                    raise game_smoke.SmokeError("ssh glitch")
                return super().events()

        clk = FakeClock()
        server = FlakyEventsServer()
        game = FakeMissionGame(server)
        report = missions.run_mission_smoke(
            server, game, timeout=10.0, clock=clk.clock, sleep=clk.sleep, poll=0.1)
        self.assertEqual("completed", report["reason"])
        self.assertEqual(0, server.failures)

    def test_run_mission_smoke_finds_completion_after_journal_rotation(self):
        class RotatingEventsServer(FakeMissionServer):
            def complete(self):
                self.event_log = [{
                    "ts": 5, "type": "mission_complete", "data": {
                        "pid": 0, "name": "tester", "format": "taxi",
                        "tariff": "econom", "score": 120, "stars": 5,
                        "distance": 1000.0, "time": 20,
                        "reason": "completed", "penalties": "",
                    },
                }]

        clk = FakeClock()
        server = RotatingEventsServer()
        game = FakeMissionGame(server)
        report = missions.run_mission_smoke(
            server, game, timeout=10.0, clock=clk.clock, sleep=clk.sleep, poll=0.1)
        self.assertEqual("completed", report["reason"])
        self.assertEqual(1, len(server.event_log))

    def test_run_mission_smoke_rejects_stale_completion(self):
        class StaleEventsServer(FakeMissionServer):
            def complete(self):
                pass

        clk = FakeClock()
        server = StaleEventsServer()
        game = FakeMissionGame(server)
        with self.assertRaises(game_smoke.SmokeError) as ctx:
            missions.run_mission_smoke(
                server, game, timeout=1.0, clock=clk.clock,
                sleep=clk.sleep, poll=0.1)
        self.assertIn("mission_complete", str(ctx.exception))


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
