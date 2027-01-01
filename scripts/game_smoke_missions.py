#!/usr/bin/env python3
"""End-to-end game smoke test for solo missions (Windows BeamNG + test server).

Reuses the transport/fixture helpers from scripts/game_smoke.py: launches
BeamMP Launcher and BeamNG.drive with -luastdin, joins a disposable BeamMP
test server over SSH, spawns one stock car through a short race prepare/stop
cycle, then drives a full taxi mission over the client Lua bridge:
`ke_mission_start('taxi')` -> offers/routes -> `ke_mission_accept(order_id)` ->
teleport to pickup -> loading/doors -> teleport to dropoff -> unloading/doors
-> `mission_complete` with reason=completed.  It never touches the live
server; the default disposable server directory and port are separate from
the race smoke scripts.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shlex
import sys
import time
from pathlib import Path

try:
    from scripts import game_smoke as base
except ImportError:  # executed directly: python scripts/game_smoke_missions.py
    import game_smoke as base

REMOTE_DIR_DEFAULT = "~/ke_smoke_missions_server"
PORT_DEFAULT = 30816
MISSION_FORMAT = "taxi"
OFFER_RETRY_SECONDS = 8.0
FIXTURE_MODULES_RUNTIME = (
    base.FIXTURE_MODULES_RUNTIME.rstrip("\n") + "\nmissions=1\n"
)

LUA_MISSION_READY = (
    "local E=extensions.kunetskaEvents; "
    "if E and E._mission and E.ke_mission_start and E.ke_mission_accept "
    "and E.modulesMissions ~= false then return 'ready' end; "
    "return 'wait'"
)
LUA_MISSION_START = (
    "local E=extensions.kunetskaEvents; "
    "assert(E and E.ke_mission_start, 'ke_mission_start bridge is missing'); "
    "local ok=E.ke_mission_start('taxi'); "
    "assert(ok==true, 'ke_mission_start returned '..tostring(ok)); "
    "return 'started'"
)
LUA_MISSION_OFFERS = (
    "local E=extensions.kunetskaEvents; "
    "local m=E and E._mission; "
    "if not m or type(m.offers)~='table' or #m.offers==0 then return 'none' end; "
    "local o=m.offers[1]; "
    "if type(o)~='table' then return 'none' end; "
    "local function clean(v) return (tostring(v or ''):gsub('[|\\r\\n]', ' ')) end; "
    "return table.concat({'offer', clean(o.order_id), clean(m.format), clean(m.tariff), "
    "clean(o.passenger), clean(o.pickup_label), clean(o.destination), "
    "tostring(o.x or 0), tostring(o.y or 0), tostring(o.z or 0), "
    "tostring(o.dx or 0), tostring(o.dy or 0), tostring(o.dz or 0), "
    "tostring(o.distance or 0), tostring(o.eta or 0), tostring(o.fare or 0), "
    "o.urgent and '1' or '0', tostring(#m.offers)}, '|')"
)
LUA_MISSION_STATE = (
    "local E=extensions.kunetskaEvents; "
    "local m=E and E._mission; "
    "if not m then return 'none' end; "
    "local p=m.pickup or {}; "
    "local d=m.dropoff or {}; "
    "local function clean(v) return (tostring(v or ''):gsub('[|\\r\\n]', ' ')) end; "
    "return table.concat({'state', m.active and '1' or '0', clean(m.format), clean(m.tariff), "
    "clean(m.passenger), clean(m.stage), clean(m.prompt), "
    "tostring(p.x or ''), tostring(p.y or ''), tostring(p.z or ''), "
    "tostring(d.x or ''), tostring(d.y or ''), tostring(d.z or ''), "
    "clean(m.destination), tostring(m.fare or ''), tostring(m.routeDistance or 0), "
    "tostring(m.eta or 0), tostring(m.waitLimit or 0), tostring(m.tripLimit or 0), "
    "tostring(m.loadLimit or 0), tostring(m.stars or 5), tostring(m.score or 0), "
    "clean(m.penalties), tostring(m.distance_to_target or 0)}, '|')"
)
LUA_VEHICLE_INFO = (
    "local v=be and be:getPlayerVehicle(0); "
    "if not v then return 'none' end; "
    "local id=''; "
    "pcall(function() if v.getId then id=tostring(v:getId() or '') end end); "
    "if id=='' then pcall(function() "
    "if be.getPlayerVehicleID then id=tostring(be:getPlayerVehicleID(0) or '') end end) end; "
    "local model=''; "
    "pcall(function() "
    "if v.getJBeamFilename then model=tostring(v:getJBeamFilename() or '') "
    "elseif v.getModelName then model=tostring(v:getModelName() or '') end end); "
    "local px,py,pz='','',''; "
    "local pos=v:getPosition(); "
    "if pos then px=string.format('%.2f',pos.x); py=string.format('%.2f',pos.y); "
    "pz=string.format('%.2f',pos.z) end; "
    "return table.concat({id, model, px, py, pz}, '|')"
)
LUA_SPAWN_COVET = (
    "local cv=core_vehicles; "
    "assert(cv and cv.spawnNewVehicle, 'core_vehicles.spawnNewVehicle is unavailable'); "
    "cv.spawnNewVehicle('covet', {config='race'}); "
    "return 'spawned'"
)
LUA_MISSION_TELEPORT = (
    "local E=extensions.kunetskaEvents; "
    "local m=E and E._mission; "
    "assert(m and m.active, 'mission is not active'); "
    "local v=be:getPlayerVehicle(0); "
    "assert(v, 'no player vehicle'); "
    "local t=m.target or ((m.stage=='to_pickup' or m.stage=='loading') "
    "and m.pickup or m.dropoff); "
    "assert(t and tonumber(t.x) and tonumber(t.y) and tonumber(t.z), "
    "'mission target is missing'); "
    "local p=vec3(t.x,t.y,t.z+0.8); "
    "local rot=quatFromDir(vec3(0,1,0), vec3(0,0,1)); "
    "local function check() "
    "local pos=v:getPosition(); "
    "if not pos then return false, 'no position' end; "
    "local text=string.format('%.2f|%.2f|%.2f', pos.x, pos.y, pos.z); "
    "local dx=pos.x-t.x; local dy=pos.y-t.y; local dz=pos.z-(t.z+0.8); "
    "if dx*dx+dy*dy > 9 or dz*dz > 9 then return false, text end; "
    "return true, text end; "
    "local ok, res=pcall(spawn.safeTeleport, v, p, rot, nil,nil,nil,nil,false); "
    "local at, info=check(); "
    "if not (ok and res ~= false and res ~= nil and at) then "
    "pcall(function() v:setPositionRotation(p.x,p.y,p.z,rot.x,rot.y,rot.z,rot.w) end); "
    "at, info=check(); "
    "end; "
    "if not at then error('teleport failed: '..tostring(info)) end; "
    "pcall(function() if v.queueLuaCommand then "
    "v:queueLuaCommand(\"if v and v.setVelocity then v:setVelocity(vec3(0,0,0)) end\") "
    "end end); "
    "pcall(function() local ref=v.getRefNodeId and v:getRefNodeId() or 0; "
    "if v.applyClusterVelocityScaleAdd then "
    "v:applyClusterVelocityScaleAdd(ref,0,0,0,0) end end); "
    "return info"
)


def render_fixture_settings() -> str:
    """Sprint race fixture plus the global rules the mission smoke needs."""
    return base.render_fixture_settings("sprint")


FIXTURE_SETTINGS = render_fixture_settings()


def render_mission_config() -> str:
    """Explicit safe mission config: no random events, stops or chaining."""
    return (
        "events_enabled=0\n"
        "no_show_chance=0\n"
        "address_change_chance=0\n"
        "multi_stop_enabled=0\n"
        "multi_stop_chance=0\n"
        "chaining_enabled=0\n"
        "loading_timeout=45\n"
        "pickup_grace=30\n"
        "taxi_damage_limit=90\n"
        "taxi_classes=passenger\n"
        "delivery_classes=pickup_van\n"
        "class_override=covet|passenger\n"
    )


class MissionSshServer(base.SshServer):
    """Disposable test server whose fixture enables the missions module."""

    def __init__(self, ssh_target: str, remote_dir: str = REMOTE_DIR_DEFAULT,
                 port: int = PORT_DEFAULT,
                 map_path: str = base.MAP_PATH_DEFAULT,
                 ssh_timeout: int = 20):
        super().__init__(ssh_target, remote_dir, port, map_path, ssh_timeout)

    def write_fixture_files(self, *args, **kwargs) -> None:
        server_rel = "Resources/Server/KunetskaEvents"
        self.run(f'mkdir -p "$D"/{shlex.quote(server_rel)} "$D"/Resources/Client\n')
        self.write_text(f"{server_rel}/settings.txt", FIXTURE_SETTINGS)
        self.write_text(f"{server_rel}/active_pool.txt", base.FIXTURE_ACTIVE_POOL)
        self.write_text(f"{server_rel}/modules.runtime", FIXTURE_MODULES_RUNTIME)
        self.write_text(f"{server_rel}/mission_config.txt", render_mission_config())


def _finite_number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _optional_float(value):
    text = str(value).strip()
    if not text:
        return None
    number = _finite_number(text)
    if number is None:
        raise ValueError("invalid number %r" % (value,))
    return number


def _optional_int(value):
    text = str(value).strip()
    if not text:
        return None
    number = _finite_number(text)
    if number is None:
        raise ValueError("invalid integer %r" % (value,))
    return int(number)


def _parse_point(parts) -> dict | None:
    values = [str(item).strip() for item in parts]
    if not all(values):
        return None
    x, y, z = (_finite_number(item) for item in values)
    if x is None or y is None or z is None:
        raise ValueError("invalid point")
    return {"x": x, "y": y, "z": z}


def parse_mission_offers(raw: str) -> dict | None:
    """Parse the compact Lua reply for the first mission offer."""
    text = str(raw or "").strip()
    if not text or text == "none":
        return None
    parts = text.split("|")
    if len(parts) != 18 or parts[0] != "offer":
        return None
    try:
        pickup = _parse_point(parts[7:10])
        dropoff = _parse_point(parts[10:13])
        if pickup is None or dropoff is None:
            return None
        distance = _finite_number(parts[13])
        eta = _finite_number(parts[14])
        fare = _finite_number(parts[15])
        count = _optional_int(parts[17])
    except ValueError:
        return None
    if not parts[1] or distance is None or eta is None or fare is None or count is None:
        return None
    return {
        "order_id": parts[1],
        "format": parts[2],
        "tariff": parts[3],
        "passenger": parts[4],
        "pickup_label": parts[5],
        "destination": parts[6],
        "pickup": pickup,
        "dropoff": dropoff,
        "distance": distance,
        "eta": eta,
        "fare": fare,
        "urgent": parts[16] == "1",
        "offers_count": count,
    }


def parse_mission_state(raw: str) -> dict | None:
    """Parse the compact Lua reply for the local mission state table."""
    text = str(raw or "").strip()
    if not text or text == "none":
        return None
    parts = text.split("|")
    if len(parts) != 24 or parts[0] != "state":
        return None
    try:
        pickup = _parse_point(parts[7:10])
        dropoff = _parse_point(parts[10:13])
        fare = _optional_float(parts[14])
        route_distance = _optional_float(parts[15]) or 0.0
        eta = _optional_float(parts[16]) or 0.0
        wait_limit = _optional_float(parts[17]) or 0.0
        trip_limit = _optional_float(parts[18]) or 0.0
        load_limit = _optional_float(parts[19]) or 0.0
        stars = _optional_int(parts[20])
        score = _optional_int(parts[21])
        distance_to_target = _optional_float(parts[23]) or 0.0
    except ValueError:
        return None
    return {
        "active": parts[1] == "1",
        "format": parts[2],
        "tariff": parts[3],
        "passenger": parts[4],
        "stage": parts[5],
        "prompt": parts[6],
        "pickup": pickup,
        "dropoff": dropoff,
        "destination": parts[13],
        "fare": fare,
        "route_distance": route_distance,
        "eta": eta,
        "wait_limit": wait_limit,
        "trip_limit": trip_limit,
        "load_limit": load_limit,
        "stars": stars if stars is not None else 0,
        "score": score if score is not None else 0,
        "penalties": parts[22],
        "distance_to_target": distance_to_target,
    }


def parse_vehicle_info(raw: str) -> dict | None:
    """Parse the compact reply from LUA_VEHICLE_INFO (None without a car)."""
    text = str(raw or "").strip()
    if not text or text == "none":
        return None
    parts = text.split("|", 4)
    if len(parts) < 2:
        return None
    position = None
    if len(parts) == 5 and all(parts[2:5]):
        coords = [_finite_number(item) for item in parts[2:5]]
        if all(item is not None for item in coords):
            position = {"x": coords[0], "y": coords[1], "z": coords[2]}
    return {"id": parts[0], "model": parts[1], "position": position}


def lua_accept_snippet(order_id: str) -> str:
    return (
        "local E=extensions.kunetskaEvents; "
        "assert(E and E.ke_mission_accept, 'ke_mission_accept bridge is missing'); "
        f"local ok=E.ke_mission_accept({json.dumps(str(order_id))}); "
        "assert(ok==true, 'ke_mission_accept returned '..tostring(ok)); "
        "return 'accepted'"
    )


def _valid_point(point) -> bool:
    if not isinstance(point, dict):
        return False
    return all(_finite_number(point.get(axis)) is not None for axis in ("x", "y", "z"))


def _points_match(left, right, tolerance: float = 0.1) -> bool:
    if not _valid_point(left) or not _valid_point(right):
        return False
    for axis in ("x", "y", "z"):
        if abs(_finite_number(left.get(axis)) - _finite_number(right.get(axis))) > tolerance:
            return False
    return True


def validate_active_mission(state: dict | None, offer: dict | None = None) -> dict:
    """Check the accepted mission has identity, tariff, fare and coordinates."""
    if not isinstance(state, dict) or not state.get("active"):
        raise base.SmokeError("mission is not active: %s" % _state_summary(state))
    if state.get("format") != MISSION_FORMAT:
        raise base.SmokeError(
            "mission format mismatch: got %r, expected %r"
            % (state.get("format"), MISSION_FORMAT)
        )
    if offer is not None and state.get("format") != offer.get("format"):
        raise base.SmokeError(
            "mission format differs from offer: state=%r offer=%r"
            % (state.get("format"), offer.get("format"))
        )
    if not str(state.get("tariff") or "").strip():
        raise base.SmokeError("mission tariff is empty: %s" % _state_summary(state))
    if not str(state.get("passenger") or "").strip():
        raise base.SmokeError("mission passenger is empty: %s" % _state_summary(state))
    fare = _finite_number(state.get("fare"))
    if fare is None or fare <= 0:
        raise base.SmokeError(
            "mission fare is not positive: %s" % _state_summary(state)
        )
    if not _valid_point(state.get("pickup")):
        raise base.SmokeError("mission pickup is missing: %s" % _state_summary(state))
    if not _valid_point(state.get("dropoff")):
        raise base.SmokeError("mission dropoff is missing: %s" % _state_summary(state))
    for field in ("wait_limit", "trip_limit", "load_limit"):
        limit = _finite_number(state.get(field))
        if limit is None or limit <= 0:
            raise base.SmokeError(
                "mission %s is not positive: %s" % (field, _state_summary(state))
            )
    if offer is not None:
        if str(state.get("tariff") or "") != str(offer.get("tariff") or ""):
            raise base.SmokeError(
                "mission tariff differs from offer: state=%r offer=%r"
                % (state.get("tariff"), offer.get("tariff"))
            )
        if str(state.get("passenger") or "") != str(offer.get("passenger") or ""):
            raise base.SmokeError(
                "mission passenger differs from offer: state=%r offer=%r"
                % (state.get("passenger"), offer.get("passenger"))
            )
        for key in ("pickup", "dropoff"):
            if not _points_match(state.get(key), offer.get(key)):
                raise base.SmokeError(
                    "mission %s differs from offer: state=%s offer=%s"
                    % (key, state.get(key), offer.get(key))
                )
    return state


def validate_mission_complete(data: dict | None, *,
                              expected_format: str = MISSION_FORMAT,
                              expected_tariff: str | None = None) -> dict:
    """Validate the server mission_complete event data payload."""
    if not isinstance(data, dict):
        raise base.SmokeError("mission_complete event has no data object")
    reason = data.get("reason")
    if reason != "completed":
        raise base.SmokeError(
            "mission_complete reason mismatch: got %r, expected 'completed'" % (reason,)
        )
    actual_format = str(data.get("format") or "")
    if expected_format and actual_format != expected_format:
        raise base.SmokeError(
            "mission_complete format mismatch: got %r, expected %r"
            % (actual_format, expected_format)
        )
    if expected_tariff is not None and str(data.get("tariff") or "") != str(expected_tariff):
        raise base.SmokeError(
            "mission_complete tariff mismatch: got %r, expected %r"
            % (data.get("tariff"), expected_tariff)
        )
    score = _finite_number(data.get("score"))
    if score is None or score <= 0:
        raise base.SmokeError(
            "mission_complete score must be > 0: %s" % json.dumps(data, ensure_ascii=False)
        )
    stars = _finite_number(data.get("stars"))
    if stars is None or stars < 1:
        raise base.SmokeError(
            "mission_complete stars must be >= 1: %s" % json.dumps(data, ensure_ascii=False)
        )
    distance = _finite_number(data.get("distance"))
    if distance is None or distance <= 0:
        raise base.SmokeError(
            "mission_complete distance must be > 0: %s"
            % json.dumps(data, ensure_ascii=False)
        )
    penalties = data.get("penalties")
    if not isinstance(penalties, str):
        raise base.SmokeError(
            "mission_complete penalties must be a string: %r" % (penalties,)
        )
    return {
        "score": int(score),
        "stars": int(stars),
        "distance": distance,
        "penalties": penalties,
        "time": _finite_number(data.get("time")),
    }


def _mission_complete_events(events: list[dict] | None) -> list[dict]:
    return [
        event for event in (events or [])
        if isinstance(event, dict) and event.get("type") == "mission_complete"
    ]


def mission_complete_signature(event: dict) -> str:
    """Identity of one journal event, stable across journal rotation."""
    return json.dumps(event, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def mission_complete_baseline(events: list[dict] | None) -> list[str]:
    return [mission_complete_signature(event) for event in _mission_complete_events(events)]


def count_mission_complete(events: list[dict] | None) -> int:
    return len(_mission_complete_events(events))


def find_new_mission_complete(events: list[dict] | None,
                              baseline: list[str] | list[dict] | int) -> dict | None:
    """Find a mission_complete event not present in the pre-run baseline.

    The baseline is a list of event signatures (or events), so a rotated
    journal that only contains a fresh completion still matches, while a
    leftover old completion is never mistaken for a new one.
    """
    completes = _mission_complete_events(events)
    if isinstance(baseline, int):
        return completes[-1] if len(completes) > baseline else None
    remaining = {}
    for item in baseline or []:
        signature = (item if isinstance(item, str)
                     else mission_complete_signature(item))
        remaining[signature] = remaining.get(signature, 0) + 1
    newest = None
    for event in completes:
        signature = mission_complete_signature(event)
        if remaining.get(signature, 0) > 0:
            remaining[signature] -= 1
            continue
        newest = event
    return newest


def _state_summary(state: dict | None) -> str:
    if not isinstance(state, dict):
        return "none"
    return (
        "active=%s stage=%s prompt=%s format=%s tariff=%s fare=%s "
        "pickup=%s dropoff=%s" % (
            state.get("active"), state.get("stage"), state.get("prompt"),
            state.get("format"), state.get("tariff"), state.get("fare"),
            state.get("pickup"), state.get("dropoff"),
        )
    )


def _active_at_stage(game, stage: str) -> dict | None:
    state = parse_mission_state(game.lua(LUA_MISSION_STATE))
    if state is not None and state.get("active") and state.get("stage") == stage:
        return state
    return None


def _inactive_mission_state(game) -> dict | None:
    state = parse_mission_state(game.lua(LUA_MISSION_STATE))
    if state is not None and not state.get("active"):
        return state
    return None


def _wait_mission_offers(game, *, timeout: float, clock, sleep, poll: float) -> dict:
    deadline = clock() + timeout
    next_start_at = None
    last_error = None
    while True:
        try:
            offers = parse_mission_offers(game.lua(LUA_MISSION_OFFERS))
            if offers is not None:
                return offers
        except base.SmokeError as exc:
            last_error = exc
        now = clock()
        if next_start_at is None or now >= next_start_at:
            try:
                game.lua(LUA_MISSION_START)
            except base.SmokeError as exc:
                last_error = exc
            next_start_at = clock() + OFFER_RETRY_SECONDS
        if clock() >= deadline:
            message = "timeout waiting for mission offers"
            if last_error is not None:
                message += ": " + str(last_error)
            raise base.SmokeError(message)
        remaining = deadline - clock()
        sleep(min(poll, max(0.0, remaining)))


STAGE_ORDER = {"to_pickup": 0, "loading": 1, "to_dropoff": 2, "unloading": 3}
_STAGE_TELEPORT_SOURCE = {"loading": "to_pickup", "unloading": "to_dropoff"}


def _stage_rank(stage) -> int | None:
    return STAGE_ORDER.get(str(stage or ""))


def _wait_mission_stage(game, stage: str, *, timeout: float, clock, sleep, poll: float,
                        teleport_every: float = 0.0) -> dict:
    """Wait until `stage` or any later stage is reached.

    Short stages (`loading`, `unloading`) can elapse between polls; a state
    at a later stage or an already finished/reset mission is accepted instead
    of timing out or failing. Teleports only nudge the current transition
    (`to_pickup` -> `loading`, `to_dropoff` -> `unloading`) so a missed stage
    never triggers an extra teleport to the wrong target.
    """
    target_rank = _stage_rank(stage)
    if target_rank is None:
        raise base.SmokeError("unknown mission stage %r" % (stage,))
    teleport_source = _STAGE_TELEPORT_SOURCE.get(stage)
    deadline = clock() + timeout
    last_teleport = None
    last_state = None
    last_error = None
    while True:
        try:
            raw = game.lua(LUA_MISSION_STATE)
        except base.SmokeError as exc:
            last_error = exc
        else:
            state = parse_mission_state(raw)
            if state is not None:
                last_state = state
                if not state.get("active"):
                    return state
                current_rank = _stage_rank(state.get("stage"))
                if current_rank is not None and current_rank >= target_rank:
                    return state
        now = clock()
        if (
            teleport_every > 0
            and teleport_source is not None
            and last_state is not None
            and last_state.get("active")
            and last_state.get("stage") == teleport_source
            and (last_teleport is None or (now - last_teleport) >= teleport_every)
        ):
            try:
                game.lua(LUA_MISSION_TELEPORT)
                last_teleport = clock()
            except base.SmokeError as exc:
                last_error = exc
        if clock() >= deadline:
            message = "timeout waiting for mission stage %s" % stage
            if last_state is not None:
                message += " (last state: %s)" % _state_summary(last_state)
            if last_error is not None:
                message += ": " + str(last_error)
            raise base.SmokeError(message)
        remaining = deadline - clock()
        sleep(min(poll, max(0.0, remaining)))


def run_mission_smoke(server, game, *, timeout: float = 60.0,
                      clock=time.monotonic, sleep=time.sleep,
                      poll: float = 0.25) -> dict:
    """Run one taxi mission against server/game adapters."""
    state = server.state()
    if str(state.get("phase") or "") in base.ACTIVE_RACE_PHASES:
        server.append_cmd("STOP_RACE")
        base.wait_for("idle/finished phase before vehicle fixture", lambda: (
            str(server.state().get("phase") or "") not in base.ACTIVE_RACE_PHASES
        ), timeout=10.0, clock=clock, sleep=sleep, poll=poll)

    game.ensure_ready()
    base.wait_for("kunetskaEvents extension with missions module", lambda: (
        str(game.lua(LUA_MISSION_READY)).strip() == "ready"
    ), timeout=min(20.0, timeout), clock=clock, sleep=sleep, poll=poll)

    baseline_completes = mission_complete_baseline(base.read_events_retry(
        server, timeout=min(10.0, timeout), clock=clock, sleep=sleep, poll=poll))

    # The smoke fixture has no car in free roam: start a short sprint race so
    # the standard prepare path spawns the Covet, then stop the race again.
    server.append_cmd("START_RACE|1|15|1")

    def racing_with_vehicle():
        current = server.state()
        if str(current.get("phase") or "") != "racing":
            return None
        info = parse_vehicle_info(game.lua(LUA_VEHICLE_INFO))
        if info is None:
            return None
        return {"state": current, "vehicle": info}

    race_info = base.wait_for(
        "racing phase with spawned mission vehicle", racing_with_vehicle,
        timeout=timeout, clock=clock, sleep=sleep, poll=poll,
    )
    server.append_cmd("STOP_RACE")
    base.wait_for("idle/finished phase after STOP_RACE", lambda: (
        str(server.state().get("phase") or "") not in base.ACTIVE_RACE_PHASES
    ), timeout=10.0, clock=clock, sleep=sleep, poll=poll)
    if poll > 0:
        sleep(poll)
    vehicle = parse_vehicle_info(game.lua(LUA_VEHICLE_INFO))
    if vehicle is None:
        # Some server/client combinations may clean up the prepared car on
        # ke_stop; fall back to a direct client spawn in free roam.
        game.lua(LUA_SPAWN_COVET)
        vehicle = base.wait_for(
            "fallback mission vehicle spawn",
            lambda: parse_vehicle_info(game.lua(LUA_VEHICLE_INFO)),
            timeout=min(15.0, timeout), clock=clock, sleep=sleep, poll=poll,
        )

    offer = _wait_mission_offers(game, timeout=timeout, clock=clock, sleep=sleep, poll=poll)
    if offer.get("format") != MISSION_FORMAT:
        raise base.SmokeError(
            "mission offer format mismatch: got %r, expected %r"
            % (offer.get("format"), MISSION_FORMAT)
        )
    order_id = str(offer.get("order_id") or "")
    if not order_id:
        raise base.SmokeError("mission offer has no order_id: %r" % (offer,))

    if game.lua(lua_accept_snippet(order_id)) != "accepted":
        raise base.SmokeError("ke_mission_accept did not acknowledge order %s" % order_id)

    active = base.wait_for(
        "active mission in to_pickup", lambda: _active_at_stage(game, "to_pickup"),
        timeout=timeout, clock=clock, sleep=sleep, poll=poll,
    )
    validate_active_mission(active, offer)

    _wait_mission_stage(
        game, "loading", timeout=timeout, clock=clock, sleep=sleep, poll=poll,
        teleport_every=6.0,
    )
    loaded_state = _wait_mission_stage(
        game, "to_dropoff", timeout=timeout, clock=clock, sleep=sleep, poll=poll,
    )
    loaded = None
    if loaded_state.get("active"):
        validate_active_mission(loaded_state, offer)
        if not _valid_point(loaded_state.get("dropoff")):
            raise base.SmokeError(
                "mission loaded state has no dropoff: %s" % _state_summary(loaded_state)
            )
        loaded = loaded_state

    _wait_mission_stage(
        game, "unloading", timeout=timeout, clock=clock, sleep=sleep, poll=poll,
        teleport_every=6.0,
    )

    complete_event = base.wait_for(
        "mission_complete event",
        lambda: find_new_mission_complete(server.events(), baseline_completes),
        timeout=timeout, clock=clock, sleep=sleep, poll=poll,
    )
    complete_data = complete_event.get("data") or {}
    complete = validate_mission_complete(
        complete_data, expected_format=MISSION_FORMAT,
        expected_tariff=active.get("tariff"),
    )
    base.wait_for(
        "client mission reset after completion",
        lambda: _inactive_mission_state(game),
        timeout=min(15.0, timeout), clock=clock, sleep=sleep, poll=poll,
    )

    return {
        "order_id": order_id,
        "format": active.get("format") or offer.get("format") or "",
        "tariff": active.get("tariff") or offer.get("tariff") or "",
        "passenger": active.get("passenger") or offer.get("passenger") or "",
        "pickup_label": offer.get("pickup_label") or "",
        "destination": ((loaded or active).get("destination")
                        or offer.get("destination") or ""),
        "pickup": active.get("pickup"),
        "dropoff": (loaded or active).get("dropoff"),
        "distance": complete["distance"],
        "offer_distance": offer.get("distance"),
        "eta": offer.get("eta"),
        "fare": active.get("fare") or offer.get("fare"),
        "urgent": bool(offer.get("urgent")),
        "route_distance": active.get("route_distance"),
        "score": complete["score"],
        "stars": complete["stars"],
        "reason": complete_data.get("reason"),
        "penalties": complete["penalties"],
        "time": complete["time"],
        "offers_count": offer.get("offers_count", 1),
        "vehicle": vehicle,
        "race_format": (race_info.get("state") or {}).get("race_format"),
    }


def _format_number(value, pattern: str = "%.1f") -> str:
    number = _finite_number(value)
    if number is None:
        return "?"
    return pattern % number


def format_point(point) -> str:
    if not _valid_point(point):
        return "?"
    return "(%s, %s, %s)" % (
        _format_number(point.get("x")),
        _format_number(point.get("y")),
        _format_number(point.get("z")),
    )


def format_mission_report(report: dict) -> str:
    lines = ["GAME MISSION SMOKE PASS"]
    lines.append(
        "order: {order}  format: {fmt}  passenger: {pax}  tariff: {tariff}  "
        "fare: {fare}".format(
            order=report.get("order_id", ""),
            fmt=report.get("format", ""),
            pax=report.get("passenger", ""),
            tariff=report.get("tariff", ""),
            fare=_format_number(report.get("fare"), "%.0f"),
        )
    )
    lines.append(
        "pickup: {plabel} {ppoint}  dropoff: {dest} {dpoint}".format(
            plabel=report.get("pickup_label", "") or "-",
            ppoint=format_point(report.get("pickup")),
            dest=report.get("destination", "") or "-",
            dpoint=format_point(report.get("dropoff")),
        )
    )
    lines.append(
        "distance: {dist}m  score: {score}  stars: {stars}  reason: {reason}  "
        "penalties: {penalties}".format(
            dist=_format_number(report.get("distance"), "%.0f"),
            score=_format_number(report.get("score"), "%.0f"),
            stars=_format_number(report.get("stars"), "%.0f"),
            reason=report.get("reason", ""),
            penalties=report.get("penalties") or "-",
        )
    )
    return "\n".join(lines)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Run the solo mission (taxi) game smoke on a disposable "
                    "BeamMP test server.",
    )
    parser.add_argument("--ssh", required=True,
                        help="SSH target of the test server host, e.g. user@host")
    parser.add_argument("--remote-dir", default=REMOTE_DIR_DEFAULT,
                        help="test server directory on the remote host "
                             f"(default: {REMOTE_DIR_DEFAULT})")
    parser.add_argument("--port", type=int, default=PORT_DEFAULT,
                        help=f"test server port (default: {PORT_DEFAULT}; "
                             "never point this at the live server)")
    parser.add_argument("--map", default=base.MAP_PATH_DEFAULT,
                        help="stock BeamNG map for the test server")
    parser.add_argument("--game-host", default=None,
                        help="host/IP the BeamMP client connects to "
                             "(default: host part of --ssh)")
    parser.add_argument("--setup-server", action="store_true",
                        help="upload current server/client mods, write ServerConfig "
                             "and restart the test server")
    parser.add_argument("--auth-key-env", default=base.AUTH_KEY_ENV,
                        help="environment variable holding the disposable server AuthKey")
    parser.add_argument("--user-path", default=None,
                        help="BeamNG user folder (default: userFolder from BeamNG.drive.ini)")
    parser.add_argument("--game-exe", default=None,
                        help="BeamNG.drive.x64.exe (default: from BeamNG.drive.ini installPath)")
    parser.add_argument("--launcher-exe", default=None,
                        help="BeamMP-Launcher.exe (default: BEAMMP_LAUNCHER or common paths)")
    parser.add_argument("--timeout", type=float, default=60.0,
                        help="mission phase timeout in seconds")
    parser.add_argument("--connect-timeout", type=float, default=90.0,
                        help="seconds to wait for BeamMP map load after connect")
    parser.add_argument("--no-desktop-cleanup", action="store_true",
                        help="do not close leftover BeamNG windows via agent-desktop")
    return parser.parse_args(argv)


def _print_log_tail(title: str, text: str, lines: int = 15) -> None:
    if not text:
        return
    print(title, file=sys.stderr)
    print("\n".join(text.splitlines()[-lines:]), file=sys.stderr)


def _print_diagnostics(server, game) -> None:
    try:
        state = server.state()
        if state:
            print(
                "state.json: " + json.dumps(state, ensure_ascii=False)[:2000],
                file=sys.stderr,
            )
    except Exception:
        pass
    if game is not None:
        for label, code in (
            ("client mission", LUA_MISSION_STATE),
            ("client offers", LUA_MISSION_OFFERS),
            ("client vehicle", LUA_VEHICLE_INFO),
        ):
            try:
                print("%s: %s" % (label, game.lua(code)), file=sys.stderr)
            except Exception:
                pass
        try:
            _print_log_tail("--- client beamng.log tail ---", game.read_client_log())
        except Exception:
            pass
    try:
        _print_log_tail("--- Server.log tail ---", server.read_log())
    except Exception:
        pass


def main(argv=None) -> int:
    args = parse_args(argv)
    auth_key = os.environ.get(args.auth_key_env, "").strip() or None
    server = MissionSshServer(args.ssh, args.remote_dir, args.port, args.map)
    game = None
    launcher = None
    desktop = None
    try:
        desktop = base.AgentDesktop()
        desktop.status()
        if not args.no_desktop_cleanup:
            desktop.close_beamng_windows()

        if args.setup_server:
            server.setup(auth_key)
        server.write_fixture_files()
        server.ensure_running()

        user_path = Path(args.user_path) if args.user_path else base.read_beamng_user_folder()
        if not user_path:
            raise base.SmokeError("BeamNG user folder not found; pass --user-path")
        game_exe = Path(args.game_exe) if args.game_exe else base.find_game_exe()
        if not game_exe or not game_exe.is_file():
            raise base.SmokeError("BeamNG executable not found; pass --game-exe")
        launcher_exe = (Path(args.launcher_exe) if args.launcher_exe
                        else base.find_launcher_exe())

        if launcher_exe:
            launcher = base.LauncherProcess(desktop, launcher_exe, user_path)
            launcher.ensure()
        else:
            if not base._tcp_open("127.0.0.1", base.LAUNCHER_PORT):
                raise base.SmokeError(
                    "BeamMP-Launcher.exe not found; pass --launcher-exe or set "
                    "BEAMMP_LAUNCHER"
                )

        game_host = args.game_host or args.ssh.split("@")[-1]
        sync_before = server.read_log().count("is now synced!")

        game = base.GameProcess(game_exe, user_path, launcher=launcher)
        game.launch()
        game.wait_lua_ready()
        game.connect(game_host, args.port, base.SERVER_NAME)

        base.wait_for(
            "server player sync",
            lambda: server.read_log().count("is now synced!") > sync_before,
            timeout=args.connect_timeout, poll=0.5,
        )
        game.wait_map_loaded(timeout=args.connect_timeout)
        report = run_mission_smoke(server, game, timeout=args.timeout)
        print(format_mission_report(report))
        sys.stdout.flush()
        return 0
    except base.SmokeError as exc:
        print("MISSION SMOKE FAILED: {}".format(exc), file=sys.stderr)
        _print_diagnostics(server, game)
        return 1
    finally:
        if game is not None:
            game.close()
        if launcher is not None:
            launcher.close()


if __name__ == "__main__":
    sys.exit(main())
