#!/usr/bin/env python3
"""End-to-end game smoke test for KunetskaEvents (Windows BeamNG + remote test server).

The driver launches BeamMP Launcher and BeamNG.drive itself, joins the isolated
BeamMP test server through `MPCoreNetwork.connectToServer`, drives the client
over `-luastdin` (no window focus, clicks or clipboard), runs one `sprint` race
and checks every checkpoint plus the finish on the server.

Desktop app lifecycle goes through `agent-desktop`
(https://github.com/vercel-labs/agent-desktop, `npm install -g agent-desktop`)
and the test server through SSH.  It never touches the production server or
the shipped client zip.

Before the race the fixture disables cut penalties and allows repair: the
smoke deliberately teleports between checkpoints, so route-jump detection is
not part of this test and must not disqualify it.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REMOTE_DIR_DEFAULT = "ke_smoke_server"
PORT_DEFAULT = 30815
MAP_PATH_DEFAULT = "/levels/west_coast_usa/info.json"
SERVER_NAME = "Kunetska Smoke Test"
ACK_FILE = "ke_smoke_ack.txt"
AUTH_KEY_ENV = "KUNETSKA_SMOKE_AUTH_KEY"
CLIENT_ZIP_TARGETS = ("scripts", "lua", "art", "ui", "settings")
ACTIVE_RACE_PHASES = {"ready", "countdown", "racing", "intermission"}
LAUNCHER_PORT = 4444

# Teleport fixture: one fast stock car, no powerups, cut checks off and repair
# allowed so scripted teleports cannot disqualify the run.
FIXTURE_SETTINGS = """\
allow_repair=1
repair_mode=allow
race_format=sprint
ring_laps=3
reset_limit=5
dnf_broken=1
free_mech_repair=1
auto_dnf_delay=10
checkpoints_enabled=1
ready_check_enabled=0
balance_enabled=0
sabotage_target=top_self
random_start=1
bomzh_filter=0
collision_mode=off
collision_both=0
cut_mode=off
cut_penalty_sec=10
cut_limit=0
drag_mode=penalty
drag_penalty_sec=20
drag_limit=3
countdown_sec=5
finish_timeout=60
powerup_mode=off
finish_radius=15
language=en
winter_tires=0
tracks_mode=generate
tracks_max=25
tracks_dedupe=1
"""
FIXTURE_ACTIVE_POOL = """\
# model|display_name|comma_separated_configs
covet|Ibishu Covet|race
"""
FIXTURE_MODULES_RUNTIME = """\
core=1
race=1
time=1
powerups=1
hud=1
history=1
admin=1
"""


class SmokeError(RuntimeError):
    """A failed smoke assertion or environment precondition."""


def render_server_config(auth_key: str, port: int = PORT_DEFAULT,
                         map_path: str = MAP_PATH_DEFAULT) -> str:
    if not auth_key or not auth_key.strip():
        raise SmokeError("A non-empty BeamMP AuthKey is required for a new test server")
    key = json.dumps(auth_key.strip())
    name = json.dumps(SERVER_NAME)
    description = json.dumps("Disposable KunetskaEvents smoke test server")
    return (
        "[Misc]\n"
        'UpdateReminderTime = "30d"\n'
        "ImScaredOfUpdates = true\n\n"
        "[General]\n"
        f"Description = {description}\n"
        "MaxCars = 4\n"
        "LogChat = true\n"
        'ResourceFolder = "Resources"\n'
        'IP = "::"\n'
        f"Name = {name}\n"
        "Private = true\n"
        "InformationPacket = true\n"
        "AllowGuests = true\n"
        f"Port = {int(port)}\n"
        "Debug = false\n"
        'Tags = "SmokeTest"\n'
        "MaxPlayers = 4\n"
        f"Map = {json.dumps(map_path)}\n"
        f"AuthKey = {key}\n"
    )


def build_client_zip(output: Path) -> Path:
    """Build the client mod zip exactly like deploy/install.sh does."""
    base = ROOT / "plugins" / "client" / "KunetskaEvents"
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for name in CLIENT_ZIP_TARGETS:
            folder = base / name
            if not folder.is_dir():
                continue
            for path in sorted(folder.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(base).as_posix())
    return output


def read_beamng_ini() -> dict:
    """Read userFolder/installPath from BeamNG.drive.ini (usually LOCALAPPDATA)."""
    local = os.environ.get("LOCALAPPDATA", "")
    if not local:
        return {}
    ini = Path(local) / "BeamNG" / "BeamNG.drive.ini"
    if not ini.is_file():
        return {}
    try:
        text = ini.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    out = {}
    for key in ("userFolder", "installPath"):
        match = re.search(rf"(?m)^\s*{key}\s*=\s*(.+?)\s*$", text)
        if match:
            out[key] = match.group(1).strip().strip('"')
    return out


def read_beamng_user_folder() -> Path | None:
    value = read_beamng_ini().get("userFolder")
    return Path(value) if value else None


def find_game_exe() -> Path | None:
    install = read_beamng_ini().get("installPath")
    if install:
        candidate = Path(install) / "Bin64" / "BeamNG.drive.x64.exe"
        if candidate.is_file():
            return candidate
    return None


def find_launcher_exe() -> Path | None:
    env = os.environ.get("BEAMMP_LAUNCHER")
    candidates = [Path(env)] if env else []
    candidates += [
        Path(r"D:\BeamMP-Launcher\BeamMP-Launcher.exe"),
        Path(r"C:\BeamMP-Launcher\BeamMP-Launcher.exe"),
    ]
    if os.environ.get("LOCALAPPDATA"):
        candidates.append(Path(os.environ["LOCALAPPDATA"]) / "Programs" /
                          "BeamMP-Launcher" / "BeamMP-Launcher.exe")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def resolve_user_current(folder: Path) -> Path:
    folder = Path(folder)
    current = folder / "current"
    return current if current.is_dir() else folder


def lua_cp_teleport(index: int, before: bool) -> str:
    offset = "m.pos - m.dir*8" if before else "m.pos + m.dir*3"
    reset = " E._resetAfterTeleport(3);" if before else ""
    return (
        "local E=extensions.kunetskaEvents; "
        "local v=be:getPlayerVehicle(0); "
        f"assert(E and E._cpMeta and E._cpMeta[{int(index)}], 'no cp meta {int(index)}'); "
        f"local m=E._cpMeta[{int(index)}]; "
        f"local p={offset}; "
        "local rot=quatFromDir(m.dir, vec3(0,0,1)); "
        "local ok=pcall(spawn.safeTeleport, v, p, rot, nil,nil,nil,nil,false); "
        "if not ok then v:setPositionRotation(p.x,p.y,p.z+0.8,rot.x,rot.y,rot.z,rot.w) end;"
        f"{reset} return true"
    )


LUA_COUNT_META = (
    "local E=extensions.kunetskaEvents; "
    "return E and E._cpMeta and #E._cpMeta or 0"
)
LUA_FINISH_TELEPORT = (
    "local E=extensions.kunetskaEvents; "
    "local v=be:getPlayerVehicle(0); "
    "local rp=E._racePath; "
    "assert(rp and rp.route and #rp.route > 0, 'no race route'); "
    "local f=rp.route[#rp.route].pos; "
    "local n=rp.finishNormal or vec3(0,1,0); "
    "local p=vec3(f.x + n.x*2, f.y + n.y*2, f.z); "
    "local rot=quatFromDir(n, vec3(0,0,1)); "
    "local ok=pcall(spawn.safeTeleport, v, p, rot, nil,nil,nil,nil,false); "
    "if not ok then v:setPositionRotation(p.x,p.y,p.z+0.8,rot.x,rot.y,rot.z,rot.w) end; "
    "E._resetAfterTeleport(3); return true"
)


def _base64_write_command(remote_path: str, payload: bytes) -> str:
    encoded = base64.b64encode(payload).decode("ascii")
    return (
        f"mkdir -p \"$(dirname {remote_path})\"\n"
        f"printf '%s' '{encoded}' | base64 -d > {remote_path}\n"
    )


class SshServer:
    """Remote disposable BeamMP server driven over SSH."""

    def __init__(self, ssh_target: str, remote_dir: str = REMOTE_DIR_DEFAULT,
                 port: int = PORT_DEFAULT, map_path: str = MAP_PATH_DEFAULT,
                 ssh_timeout: int = 20):
        self.ssh_target = ssh_target
        self.remote_dir = remote_dir
        self.port = port
        self.map_path = map_path
        self.ssh_timeout = ssh_timeout

    def _dir_expr(self) -> str:
        directory = self.remote_dir
        if directory.startswith("~/"):
            return '"$HOME"/' + shlex.quote(directory[2:])
        if directory in ("~", ""):
            return '"$HOME"'
        return shlex.quote(directory)

    def _path_expr(self, relative: str) -> str:
        return f'{self._dir_expr()}/{shlex.quote(relative)}'

    def run(self, body: str, check: bool = True) -> subprocess.CompletedProcess:
        script = "set -euo pipefail\nD=" + self._dir_expr() + "\n" + body
        proc = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", self.ssh_target, "bash -s"],
            input=script.encode("utf-8"), capture_output=True,
        )
        if check and proc.returncode != 0:
            stderr = proc.stderr.decode("utf-8", "replace").strip()
            stdout = proc.stdout.decode("utf-8", "replace").strip()
            raise SmokeError(f"remote command failed ({proc.returncode}): {stderr or stdout}")
        return proc

    def write_bytes(self, relative: str, payload: bytes) -> None:
        self.run(_base64_write_command(self._path_expr(relative), payload))

    def write_text(self, relative: str, text: str) -> None:
        self.write_bytes(relative, text.encode("utf-8"))

    def read_text(self, relative: str) -> str:
        proc = self.run(f"cat {self._path_expr(relative)}")
        return proc.stdout.decode("utf-8", "replace")

    def exists(self, relative: str) -> bool:
        proc = self.run(f"test -f {self._path_expr(relative)}", check=False)
        return proc.returncode == 0

    def read_json(self, relative: str, default=None):
        try:
            return json.loads(self.read_text(relative))
        except (SmokeError, ValueError):
            return default

    def state(self) -> dict:
        return self.read_json("Resources/Server/KunetskaEvents/runtime/state.json", {}) or {}

    def players(self) -> dict:
        return self.read_json("Resources/Server/KunetskaEvents/runtime/players.json", {}) or {}

    def events(self) -> list[dict]:
        try:
            text = self.read_text("Resources/Server/KunetskaEvents/runtime/events.ndjson")
        except SmokeError:
            return []
        out = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                value = json.loads(line)
            except ValueError:
                continue
            if isinstance(value, dict):
                out.append(value)
        return out

    def append_cmd(self, line: str) -> None:
        cmd_rel = "Resources/Server/KunetskaEvents/runtime/cmd.txt"
        self.run(
            f"mkdir -p \"$(dirname {self._path_expr(cmd_rel)})\"\n"
            f"printf '%s\\n' {shlex.quote(line)} >> {self._path_expr(cmd_rel)}\n"
        )

    def read_log(self) -> str:
        try:
            return self.read_text("Server.log")
        except SmokeError:
            return ""

    def running(self) -> bool:
        proc = self.run(
            'if [ -f "$D/server.pid" ] && kill -0 "$(cat "$D/server.pid")" 2>/dev/null; '
            'then echo running; else echo stopped; fi\n',
            check=False,
        )
        return b"running" in proc.stdout

    def stop(self) -> None:
        self.run(
            'if [ -f "$D/server.pid" ]; then\n'
            '  pid="$(cat "$D/server.pid")"\n'
            '  kill "$pid" 2>/dev/null || true\n'
            '  for _ in 1 2 3 4 5 6 7 8 9 10; do kill -0 "$pid" 2>/dev/null || break; sleep 0.3; done\n'
            '  kill -9 "$pid" 2>/dev/null || true\n'
            '  rm -f "$D/server.pid"\n'
            'fi\n',
            check=False,
        )

    def start(self) -> None:
        self.run(
            'cd "$D"\n'
            'rm -f Server.log\n'
            'setsid nohup ./BeamMP-Server > server_stdout.log 2>&1 < /dev/null &\n'
            'echo $! > server.pid\n'
            'sleep 1\n'
        )

    def wait_plugin_ready(self, timeout: float = 20.0,
                          clock=time.monotonic, sleep=time.sleep) -> None:
        deadline = clock() + timeout
        while True:
            log = self.read_log()
            if "[KunetskaEvents] Server plugin initialized!" in log:
                return
            if clock() >= deadline:
                tail = "\n".join(log.splitlines()[-20:])
                raise SmokeError("test server did not initialize KunetskaEvents:\n" + tail)
            sleep(0.25)

    def write_fixture_files(self) -> None:
        server_rel = "Resources/Server/KunetskaEvents"
        self.run(f'mkdir -p "$D"/{shlex.quote(server_rel)} "$D"/Resources/Client\n')
        self.write_text(f"{server_rel}/settings.txt", FIXTURE_SETTINGS)
        self.write_text(f"{server_rel}/active_pool.txt", FIXTURE_ACTIVE_POOL)
        self.write_text(f"{server_rel}/modules.runtime", FIXTURE_MODULES_RUNTIME)

    def ensure_running(self) -> None:
        if self.running():
            return
        for rel in ("BeamMP-Server", "ServerConfig.toml",
                    "Resources/Server/KunetskaEvents/main.lua",
                    "Resources/Client/KunetskaEvents.zip"):
            if not self.exists(rel):
                raise SmokeError(
                    "test server fixture is incomplete; run with --setup-server "
                    "and a BeamMP AuthKey in " + AUTH_KEY_ENV
                )
        self.start()
        self.wait_plugin_ready()

    def setup(self, auth_key: str | None = None) -> None:
        """Upload the current repo mods and recreate a clean disposable server."""
        if not self.running() and not self.exists("ServerConfig.toml"):
            if not auth_key:
                raise SmokeError(
                    "new test server needs a BeamMP AuthKey; set " + AUTH_KEY_ENV
                )
        self.run('mkdir -p "$D"/Resources/Server/KunetskaEvents "$D"/Resources/Client\n')
        self.write_bytes(
            "Resources/Server/KunetskaEvents/main.lua",
            (ROOT / "plugins/server/KunetskaEvents/main.lua").read_bytes(),
        )
        self.write_bytes(
            "Resources/Server/KunetskaEvents/modules.json",
            (ROOT / "plugins/server/KunetskaEvents/modules.json").read_bytes(),
        )
        with tempfile.TemporaryDirectory() as tmp:
            client_zip = build_client_zip(Path(tmp) / "KunetskaEvents.zip")
            self.write_bytes("Resources/Client/KunetskaEvents.zip", client_zip.read_bytes())
        self.run(
            'if [ ! -x "$D/BeamMP-Server" ]; then\n'
            '  echo "BeamMP-Server binary is missing in $D" >&2; exit 1\n'
            'fi\n'
        )
        if auth_key:
            self.write_text("ServerConfig.toml", render_server_config(
                auth_key, self.port, self.map_path))
        elif not self.exists("ServerConfig.toml"):
            raise SmokeError("ServerConfig.toml is missing; pass an AuthKey")
        self.stop()
        self.run(
            'rm -rf "$D/Resources/Server/KunetskaEvents/runtime"\n'
            'rm -f "$D/Resources/Server/KunetskaEvents/finish_point.txt" '
            '"$D/Resources/Server/KunetskaEvents/leaderboard.txt"\n'
        )
        self.write_fixture_files()
        self.start()
        self.wait_plugin_ready()


def _tcp_open(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def wait_for(description: str, predicate, timeout: float = 30.0,
             clock=time.monotonic, sleep=time.sleep, poll: float = 0.25):
    deadline = clock() + timeout
    last_error = None
    while True:
        try:
            value = predicate()
            if value:
                return value
        except SmokeError as exc:
            last_error = exc
        if clock() >= deadline:
            if last_error:
                raise SmokeError(f"timeout waiting for {description}: {last_error}")
            raise SmokeError(f"timeout waiting for {description}")
        sleep(poll)


def resolve_agent_desktop(binary: str = "agent-desktop") -> str:
    """Resolve the npm shim to the bundled native executable when possible."""
    candidate = Path(binary)
    if candidate.is_file() and candidate.suffix.lower() == ".exe":
        return str(candidate)
    found = shutil.which(binary)
    paths = [Path(found)] if found else []
    if not found and os.environ.get("APPDATA"):
        paths.append(Path(os.environ["APPDATA"]) / "npm" / "agent-desktop.cmd")
    for path in paths:
        if path.suffix.lower() in (".cmd", ".bat", ".ps1"):
            bin_dir = path.parent / "node_modules" / "agent-desktop" / "bin"
            import platform
            arch = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x64"
            native = bin_dir / f"agent-desktop-win32-{arch}.exe"
            if native.is_file():
                return str(native)
        elif path.is_file():
            return str(path)
    if found:
        return found
    raise SmokeError("agent-desktop is not installed; run `npm install -g agent-desktop`")


class AgentDesktop:
    """Thin wrapper around the `agent-desktop` CLI (UI Automation, headless)."""

    def __init__(self, binary: str = "agent-desktop"):
        self.binary = resolve_agent_desktop(binary)
        self._run(["version"], timeout=10)

    def _run(self, args: list[str], timeout: float = 20.0) -> dict:
        # Agent-desktop may spawn a child that inherits stdout/stderr; use
        # independent temp files instead of pipes or TemporaryDirectory so
        # neither subprocess.run nor cleanup waits on that child's handles.
        fd_out, out_name = tempfile.mkstemp(prefix="ad_out_", suffix=".json")
        fd_err, err_name = tempfile.mkstemp(prefix="ad_err_", suffix=".txt")
        os.close(fd_out)
        os.close(fd_err)
        out_path = Path(out_name)
        err_path = Path(err_name)
        try:
            with open(out_path, "wb") as out, open(err_path, "wb") as err:
                try:
                    subprocess.run(
                        [self.binary] + list(args),
                        stdout=out, stderr=err, timeout=timeout,
                    )
                except FileNotFoundError as exc:
                    raise SmokeError(
                        "agent-desktop is not installed; run "
                        "`npm install -g agent-desktop`"
                    ) from exc
                except subprocess.TimeoutExpired as exc:
                    raise SmokeError(f"agent-desktop {' '.join(args)} timed out") from exc
            text = out_path.read_text(encoding="utf-8", errors="replace").strip()
            err_text = err_path.read_text(encoding="utf-8", errors="replace").strip()
        finally:
            for path in (out_path, err_path):
                try:
                    path.unlink()
                except OSError:
                    pass
        lines = [line for line in text.splitlines() if line.strip()]
        if not lines:
            raise SmokeError(f"agent-desktop {' '.join(args)} returned no output: {err_text}")
        try:
            value = json.loads(lines[-1])
        except ValueError as exc:
            raise SmokeError(
                f"agent-desktop {' '.join(args)} returned invalid JSON: {text[:300]}"
            ) from exc
        if not value.get("ok"):
            raise SmokeError(
                f"agent-desktop {' '.join(args)} failed: {json.dumps(value, ensure_ascii=False)}"
            )
        return value

    def status(self) -> dict:
        value = self._run(["status"])
        permissions = (value.get("data") or {}).get("permissions") or {}
        accessibility = permissions.get("accessibility") or {}
        if accessibility.get("state") != "granted":
            raise SmokeError("agent-desktop has no Windows UI Automation access")
        return value

    def close_beamng_windows(self) -> None:
        """Close leftover game windows before starting our own instance."""
        value = self._run(["list-windows"])
        windows = value.get("data") or []
        for window in windows:
            app_name = str(window.get("app_name") or "")
            title = str(window.get("title") or "")
            if "beamng" in app_name.lower() or "BeamNG.drive" in title:
                subprocess.run(
                    [self.binary, "close-app", "--window-id", str(window["id"]), "--force"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
                )

    def launch(self, app_path: Path, args: list[str], cwd: Path | None = None,
               timeout_ms: int = 5000) -> dict:
        cmd = ["launch", str(app_path), "--timeout", str(int(timeout_ms)), "--no-attach"]
        if cwd:
            cmd += ["--cwd", str(cwd)]
        for arg in args:
            cmd.append("--arg=" + str(arg))
        try:
            return self._run(cmd, timeout=max(10.0, timeout_ms / 1000.0 + 10.0))
        except SmokeError as exc:
            # A windowless launcher reports delivered_unverified (ok=true with
            # no window); a true error means the process did not start.
            raise SmokeError(str(exc)) from exc


class GameProcess:
    """BeamNG.drive launched directly with -luastdin; no focus/keyboard needed."""

    def __init__(self, exe: Path, user_path: Path, launcher=None,
                 extra_args: list[str] | None = None):
        self.exe = Path(exe)
        self.user_path = Path(user_path)
        self.current = resolve_user_current(self.user_path)
        self.ack_path = self.current / ACK_FILE
        self.log_path = self.current / "beamng.log"
        self.launcher = launcher
        self.extra_args = list(extra_args or [])
        self.process = None
        self._stdout = None
        self._stdout_path = None

    def launch(self) -> None:
        if not self.exe.is_file():
            raise SmokeError(f"BeamNG executable not found: {self.exe}")
        args = [
            str(self.exe),
            "-userpath", str(self.user_path),
            "-gfx", "d3d12",
            "-gfxfallback",
            "-luastdin",
            "-flushLogErrors",
            "-nosfx",
            "-batch",
            "-noninteractive",
        ] + self.extra_args
        fd, self._stdout_path = tempfile.mkstemp(prefix="ke_game_smoke_", suffix=".log")
        os.close(fd)
        self._stdout = open(self._stdout_path, "wb")
        self.process = subprocess.Popen(
            args, stdin=subprocess.PIPE, stdout=self._stdout,
            stderr=subprocess.STDOUT, cwd=str(self.exe.parent),
        )

    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def _send_line(self, code: str) -> None:
        if not self.running() or self.process.stdin is None:
            raise SmokeError("BeamNG process is not running")
        if "\n" in code:
            raise SmokeError("Lua stdin command must be single-line")
        try:
            self.process.stdin.write((code + "\n").encode("utf-8"))
            self.process.stdin.flush()
        except OSError as exc:
            raise SmokeError("BeamNG stdin closed (game exited)") from exc

    def lua(self, code: str, timeout: float = 3.0) -> str:
        """Run one GE Lua chunk over -luastdin and return its result string."""
        if "\n" in code:
            raise SmokeError("Lua chunk must be single-line")
        try:
            self.ack_path.unlink()
        except FileNotFoundError:
            pass
        wrapped = (
            "local ok,res=pcall(function() " + code + " end); "
            f"local f=io.open('{ACK_FILE}','w'); "
            "if f then f:write(ok and ('OK '..tostring(res)) or ('ERR '..tostring(res))); f:close() end"
        )
        self._send_line(wrapped)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not self.running():
                raise SmokeError(
                    "BeamNG exited during smoke; see " + str(self._stdout_path)
                )
            if self.ack_path.is_file():
                text = self.ack_path.read_text(encoding="utf-8", errors="replace")
                if text.startswith("OK "):
                    return text[3:]
                if text.startswith("ERR "):
                    raise SmokeError("client Lua error: " + text[4:])
            time.sleep(0.03)
        raise SmokeError("BeamNG Lua stdin did not acknowledge command")

    def wait_lua_ready(self, timeout: float = 40.0,
                       clock=time.monotonic, sleep=time.sleep) -> None:
        deadline = clock() + timeout
        last_error = None
        while clock() < deadline:
            if not self.running():
                raise SmokeError(
                    "BeamNG exited before Lua became ready; see " +
                    str(self._stdout_path)
                )
            try:
                if self.lua("return 'ready'", timeout=0.8) == "ready":
                    return
            except SmokeError as exc:
                last_error = exc
            sleep(0.4)
        raise SmokeError("BeamNG -luastdin did not become ready: " + str(last_error))

    def read_client_log(self) -> str:
        try:
            return self.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def connect(self, host: str, port: int, server_name: str,
                clock=time.monotonic, sleep=time.sleep) -> None:
        """Use BeamMP direct connect through the launcher proxy."""
        if self.launcher is not None:
            self.launcher.wait_ready()
        # Wait for the BeamMP Mod to finish its launcher handshake/login.
        wait_for(
            "BeamMP launcher login",
            lambda: "MPCoreNetwork.loginReceived" in self.read_client_log()
            and "Login successful" in self.read_client_log(),
            timeout=30.0, clock=clock, sleep=sleep, poll=0.4,
        )
        code = (
            "local M=extensions.MPCoreNetwork; "
            "assert(M and M.connectToServer, 'BeamMP MPCoreNetwork is not loaded'); "
            f"M.connectToServer({json.dumps(host)}, {int(port)}, {json.dumps(server_name)}, true); "
            "return 'connect_sent'"
        )
        if self.lua(code, timeout=5.0) != "connect_sent":
            raise SmokeError("BeamMP did not accept connectToServer")

    def wait_map_loaded(self, timeout: float = 60.0,
                        clock=time.monotonic, sleep=time.sleep) -> None:
        """Wait for the multiplayer map to finish loading (no car until race start)."""
        def loaded():
            try:
                path = self.lua("return (getMissionFilename() or '')", timeout=2.0).strip()
            except SmokeError:
                return None
            return path if path else None

        wait_for("client map load in multiplayer", loaded, timeout=timeout,
                 clock=clock, sleep=sleep, poll=1.0)

    def ensure_ready(self) -> None:
        if not self.running():
            raise SmokeError("BeamNG is not running")

    def close(self) -> None:
        proc = self.process
        if proc is not None:
            try:
                if proc.stdin:
                    proc.stdin.close()
            except OSError:
                pass
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        pass
        if self._stdout is not None:
            try:
                self._stdout.close()
            except OSError:
                pass
        try:
            self.ack_path.unlink()
        except FileNotFoundError:
            pass
        if self._stdout_path:
            try:
                Path(self._stdout_path).unlink()
            except OSError:
                pass


class LauncherProcess:
    """BeamMP Launcher started via agent-desktop with --no-launch."""

    def __init__(self, desktop: AgentDesktop, launcher_exe: Path, user_path: Path):
        self.desktop = desktop
        self.exe = Path(launcher_exe)
        self.user_path = Path(user_path)
        self.started = False
        self.pid = None

    def wait_ready(self, timeout: float = 15.0) -> None:
        if not _tcp_open("127.0.0.1", LAUNCHER_PORT):
            raise SmokeError("BeamMP Launcher is not listening on 127.0.0.1:4444")

    def ensure(self, timeout: float = 20.0) -> None:
        if _tcp_open("127.0.0.1", LAUNCHER_PORT):
            self.wait_ready()
            return
        if not self.exe.is_file():
            raise SmokeError(
                "BeamMP-Launcher.exe not found; pass --launcher-exe or set BEAMMP_LAUNCHER"
            )
        result = self.desktop.launch(
            self.exe,
            ["--no-launch", "--no-update", "--user-path", str(self.user_path)],
            cwd=self.exe.parent,
            timeout_ms=4000,
        )
        self.started = True
        self.pid = (result.get("data") or {}).get("pid")
        wait_for(
            "BeamMP Launcher port 4444",
            lambda: _tcp_open("127.0.0.1", LAUNCHER_PORT),
            timeout=timeout, poll=0.3,
        )

    def close(self) -> None:
        if not self.started:
            return
        try:
            self.desktop._run(["close-app", "BeamMP-Launcher.exe", "--force"], timeout=10)
        except SmokeError:
            pass
        if self.pid:
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(self.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
                )
            except Exception:
                pass
        self.started = False


def race_events(events: list[dict], kind: str, race_id: str) -> list[dict]:
    out = []
    for event in events:
        if event.get("type") != kind:
            continue
        data = event.get("data") or {}
        if str(data.get("race_id")) == str(race_id):
            out.append(event)
    return out


def race_start_events(events: list[dict]) -> list[dict]:
    return [e for e in events if e.get("type") == "race_start"]


def participant_for(state: dict, pid: int = 0) -> dict:
    participants = state.get("participants") or []
    if isinstance(participants, dict):
        participants = list(participants.values())
    for item in participants:
        if isinstance(item, dict) and item.get("pid") == pid:
            return item
    if participants and isinstance(participants[0], dict):
        return participants[0]
    return {}


def validate_smoke_result(race_id: str, events: list[dict], cp_total: int,
                          observed_progress: list[int]) -> dict:
    starts = race_events(events, "race_start", race_id)
    if not starts:
        raise SmokeError(f"race_start event missing for race {race_id}")
    finishes = race_events(events, "race_finish", race_id)
    if not finishes:
        raise SmokeError(f"race_finish event missing for race {race_id}")
    ends = race_events(events, "race_end", race_id)
    if not ends:
        raise SmokeError(f"race_end event missing for race {race_id}")
    dqs = [
        e for e in race_events(events, "incident", race_id)
        if (e.get("data") or {}).get("kind") == "dq"
    ]
    if dqs:
        raise SmokeError("unexpected DQ incident: " + json.dumps(dqs[-1], ensure_ascii=False))
    expected = list(range(1, int(cp_total) + 1))
    if observed_progress != expected:
        raise SmokeError(
            f"checkpoint progress mismatch: observed {observed_progress}, expected {expected}"
        )
    finish = finishes[-1].get("data") or {}
    if finish.get("disq") or finish.get("dnf"):
        raise SmokeError("race_finish is disqualified/DNF: " + json.dumps(finish, ensure_ascii=False))
    if finish.get("place") is None or int(finish.get("place") or 0) < 1:
        raise SmokeError("race_finish has no place: " + json.dumps(finish, ensure_ascii=False))
    if int(finish.get("cp_progress") or 0) != int(cp_total):
        raise SmokeError("race_finish checkpoint progress != total: " + json.dumps(finish, ensure_ascii=False))
    if int(finish.get("cp_total") or 0) != int(cp_total):
        raise SmokeError("race_finish cp_total mismatch: " + json.dumps(finish, ensure_ascii=False))
    end = ends[-1].get("data") or {}
    if end.get("reason") != "all_finished":
        raise SmokeError("unexpected race_end reason: " + json.dumps(end, ensure_ascii=False))
    start = starts[-1].get("data") or {}
    return {
        "race_id": str(race_id),
        "format": start.get("format") or "",
        "track": start.get("track") or finish.get("track") or "",
        "cp_total": int(cp_total),
        "place": int(finish.get("place")),
        "time": finish.get("time"),
        "penalty_sec": finish.get("penalty_sec", 0),
        "score": finish.get("score", 0),
        "reason": end.get("reason"),
        "observed_progress": observed_progress,
    }


def run_smoke(server, game, *, timeout: float = 60.0, cp_delay: float = 0.7,
              cp_timeout: float = 5.0, finish_timeout: float = 12.0,
              clock=time.monotonic, sleep=time.sleep, poll: float = 0.25) -> dict:
    """Run one sprint smoke against `server`/`game` adapters and return a report."""
    state = server.state()
    if str(state.get("phase") or "") in ACTIVE_RACE_PHASES:
        server.append_cmd("STOP_RACE")
        wait_for("idle/finished phase before start", lambda: (
            str(server.state().get("phase") or "") not in ACTIVE_RACE_PHASES
        ), timeout=10.0, clock=clock, sleep=sleep, poll=poll)

    game.ensure_ready()

    old_ids = {str((e.get("data") or {}).get("race_id")) for e in race_start_events(server.events())}
    server.append_cmd("START_RACE|1|15|1")

    def find_new_start():
        for event in reversed(race_start_events(server.events())):
            data = event.get("data") or {}
            race_id = str(data.get("race_id") or "")
            if race_id and race_id not in old_ids:
                return event
        return None

    start_event = wait_for("race_start event", find_new_start, timeout=15.0,
                           clock=clock, sleep=sleep, poll=poll)
    race_id = str((start_event.get("data") or {}).get("race_id"))

    def racing_state():
        current = server.state()
        if str(current.get("phase")) != "racing":
            return None
        participant = participant_for(current, 0)
        if int(participant.get("cp_total") or 0) <= 0:
            return None
        return current

    racing = wait_for("racing phase", racing_state, timeout=timeout,
                      clock=clock, sleep=sleep, poll=poll)
    participant = participant_for(racing, 0)
    cp_total = int(participant.get("cp_total"))
    if participant.get("disq"):
        raise SmokeError("participant is already disqualified at race start")

    wait_for("client checkpoint metadata", lambda: (
        int(str(game.lua(LUA_COUNT_META)).strip() or 0) >= cp_total
    ), timeout=10.0, clock=clock, sleep=sleep, poll=0.3)

    observed = []
    for index in range(1, cp_total + 1):
        game.lua(lua_cp_teleport(index, True))
        sleep(cp_delay)
        game.lua(lua_cp_teleport(index, False))

        def cp_seen(idx=index):
            current = server.state()
            pt = participant_for(current, 0)
            if pt.get("disq"):
                raise SmokeError(
                    f"participant disqualified at CP {idx}: " + json.dumps(pt, ensure_ascii=False)
                )
            progress = int(pt.get("cp_progress") or 0)
            if progress >= idx:
                return progress
            return None

        progress = wait_for(f"server cp_progress >= {index}", cp_seen,
                            timeout=cp_timeout, clock=clock, sleep=sleep, poll=poll)
        observed.append(int(progress))

    game.lua(LUA_FINISH_TELEPORT)
    wait_for(
        "race_finish event",
        lambda: (race_events(server.events(), "race_finish", race_id) or [None])[-1],
        timeout=finish_timeout, clock=clock, sleep=sleep, poll=poll,
    )
    wait_for(
        "race_end event",
        lambda: bool(race_events(server.events(), "race_end", race_id)),
        timeout=finish_timeout, clock=clock, sleep=sleep, poll=poll,
    )
    return validate_smoke_result(race_id, server.events(), cp_total, observed)


def format_report(report: dict) -> str:
    return (
        "GAME SMOKE PASS\n"
        "race_id: {race_id}  format: {format}  track: {track}\n"
        "checkpoints: {passed}/{total} passed  place: {place}  time: {time}s  "
        "penalty: {penalty_sec}s  score: {score}  end: {reason}".format(
            passed=len(report.get("observed_progress") or []),
            total=report.get("cp_total"),
            race_id=report.get("race_id", ""),
            format=report.get("format", ""),
            track=report.get("track", ""),
            place=report.get("place"),
            time=report.get("time"),
            penalty_sec=report.get("penalty_sec", 0),
            score=report.get("score", 0),
            reason=report.get("reason", ""),
        )
    )


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Run one end-to-end sprint smoke test on a disposable BeamMP test server.",
    )
    parser.add_argument("--ssh", required=True,
                        help="SSH target of the test server host, e.g. user@host")
    parser.add_argument("--remote-dir", default=REMOTE_DIR_DEFAULT,
                        help="test server directory on the remote host "
                             f"(default: ~/{REMOTE_DIR_DEFAULT})")
    parser.add_argument("--port", type=int, default=PORT_DEFAULT,
                        help=f"test server port (default: {PORT_DEFAULT}; never point this at the live server)")
    parser.add_argument("--map", default=MAP_PATH_DEFAULT,
                        help="stock BeamNG map for the test server")
    parser.add_argument("--game-host", default=None,
                        help="host/IP the BeamMP client connects to (default: host part of --ssh)")
    parser.add_argument("--setup-server", action="store_true",
                        help="upload current server/client mods, write ServerConfig and restart the test server")
    parser.add_argument("--auth-key-env", default=AUTH_KEY_ENV,
                        help="environment variable holding the disposable server AuthKey")
    parser.add_argument("--user-path", default=None,
                        help="BeamNG user folder (default: userFolder from BeamNG.drive.ini)")
    parser.add_argument("--game-exe", default=None,
                        help="BeamNG.drive.x64.exe (default: from BeamNG.drive.ini installPath)")
    parser.add_argument("--launcher-exe", default=None,
                        help="BeamMP-Launcher.exe (default: BEAMMP_LAUNCHER or common paths)")
    parser.add_argument("--timeout", type=float, default=60.0,
                        help="race start/countdown timeout in seconds")
    parser.add_argument("--connect-timeout", type=float, default=90.0,
                        help="seconds to wait for BeamMP map load/spawn after connect")
    parser.add_argument("--cp-delay", type=float, default=0.7,
                        help="wait after teleporting before a checkpoint plane")
    parser.add_argument("--no-desktop-cleanup", action="store_true",
                        help="do not close leftover BeamNG windows via agent-desktop")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    auth_key = os.environ.get(args.auth_key_env, "").strip() or None
    server = SshServer(args.ssh, args.remote_dir, args.port, args.map)
    game = None
    launcher = None
    desktop = None
    try:
        desktop = AgentDesktop()
        desktop.status()
        if not args.no_desktop_cleanup:
            desktop.close_beamng_windows()

        if args.setup_server:
            server.setup(auth_key)
        server.write_fixture_files()
        server.ensure_running()

        user_path = Path(args.user_path) if args.user_path else read_beamng_user_folder()
        if not user_path:
            raise SmokeError("BeamNG user folder not found; pass --user-path")
        game_exe = Path(args.game_exe) if args.game_exe else find_game_exe()
        if not game_exe or not game_exe.is_file():
            raise SmokeError("BeamNG executable not found; pass --game-exe")
        launcher_exe = Path(args.launcher_exe) if args.launcher_exe else find_launcher_exe()

        if launcher_exe:
            launcher = LauncherProcess(desktop, launcher_exe, user_path)
            launcher.ensure()
        else:
            if not _tcp_open("127.0.0.1", LAUNCHER_PORT):
                raise SmokeError(
                    "BeamMP-Launcher.exe not found; pass --launcher-exe or set BEAMMP_LAUNCHER"
                )

        game_host = args.game_host or args.ssh.split("@")[-1]
        sync_before = server.read_log().count("is now synced!")

        game = GameProcess(game_exe, user_path, launcher=launcher)
        game.launch()
        game.wait_lua_ready()
        game.connect(game_host, args.port, SERVER_NAME)

        wait_for(
            "server player sync",
            lambda: server.read_log().count("is now synced!") > sync_before,
            timeout=args.connect_timeout, poll=0.5,
        )
        game.wait_map_loaded(timeout=args.connect_timeout)
        report = run_smoke(
            server, game, timeout=args.timeout, cp_delay=args.cp_delay,
        )
        print(format_report(report))
        return 0
    except SmokeError as exc:
        print(f"SMOKE FAILED: {exc}", file=sys.stderr)
        try:
            state = server.state()
            if state:
                pt = participant_for(state, 0)
                print("state phase={phase} cp={cp}/{total} disq={disq} dq={dq}".format(
                    phase=state.get("phase"),
                    cp=pt.get("cp_progress"),
                    total=pt.get("cp_total"),
                    disq=pt.get("disq"),
                    dq=pt.get("dq_reason"),
                ), file=sys.stderr)
            log = server.read_log()
            if log:
                print("--- Server.log tail ---", file=sys.stderr)
                print("\n".join(log.splitlines()[-12:]), file=sys.stderr)
        except Exception:
            pass
        return 1
    finally:
        if game is not None:
            game.close()
        if launcher is not None:
            launcher.close()


if __name__ == "__main__":
    sys.exit(main())
