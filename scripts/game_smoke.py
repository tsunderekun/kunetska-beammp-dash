#!/usr/bin/env python3
"""End-to-end game smoke test for KunetskaEvents (Windows BeamNG + remote test server).

The driver runs a single `sprint` race on an isolated BeamMP test server and
checks the whole chain: server race start, countdown/GO, client `ke_cp`
evidence for every checkpoint, and `ke_arrived` finish -> `race_finish` /
`race_end` events.  It never touches the production server or the shipped
client zip.

The client is controlled through the in-game GE Lua console (``~``) because
the built-in BeamNG MCP HTTP server in 0.41.0 hangs on ``/mcp`` requests.
Lua writes a tiny acknowledgement file into the BeamNG user folder; the test
server is driven over SSH (``cmd.txt``, ``state.json``, ``events.ndjson``).

Requirements:
  * Windows machine with BeamNG.drive + BeamMP Launcher installed.
  * SSH access to a disposable BeamMP test server directory.
  * The game connected to that test server (the script prints the address and
    waits for the player if ``--wait-player`` > 0).

Before the race the fixture disables cut penalties and allows repair: the
smoke deliberately teleports between checkpoints, so route-jump detection is
not part of this test and must not disqualify it.
"""
from __future__ import annotations

import argparse
import base64
import ctypes
import json
import os
import re
import shlex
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
SERVER_MOD_DIR = "Resources/Server/KunetskaEvents"
ACTIVE_RACE_PHASES = {"ready", "countdown", "racing", "intermission"}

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


def read_beamng_user_folder() -> Path | None:
    local = os.environ.get("LOCALAPPDATA", "")
    if not local:
        return None
    ini = Path(local) / "BeamNG" / "BeamNG.drive.ini"
    if not ini.is_file():
        return None
    try:
        text = ini.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = re.search(r"(?m)^\s*userFolder\s*=\s*(.+?)\s*$", text)
    if not match:
        return None
    return Path(match.group(1).strip().strip('"'))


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

    def wait_for_player(self, timeout: float = 120.0, hint: str = "",
                        clock=time.monotonic, sleep=time.sleep) -> None:
        printed = False
        deadline = clock() + timeout
        while True:
            players = self.players().get("players") or []
            if players:
                return
            if not printed and hint:
                print(hint, flush=True)
                printed = True
            if timeout <= 0 or clock() >= deadline:
                raise SmokeError(
                    "no BeamNG/BeamMP player connected to the test server"
                    + (f" ({hint})" if hint else "")
                )
            sleep(0.5)


class GameConsole:
    """Drive the in-game GE Lua console on Windows via clipboard + key events."""

    def __init__(self, user_current: Path, ack_file: str = ACK_FILE):
        if os.name != "nt":
            raise SmokeError("the in-game console driver requires Windows")
        self.user_current = Path(user_current)
        self.ack_path = self.user_current / ack_file
        self.console_open = False
        self._user32 = ctypes.windll.user32
        self._kernel32 = ctypes.windll.kernel32
        self._configure_ctypes()

    def _configure_ctypes(self):
        from ctypes import wintypes
        self._EnumWindowsProc = ctypes.WINFUNCTYPE(
            ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        self._user32.EnumWindows.argtypes = [self._EnumWindowsProc, wintypes.LPARAM]
        self._user32.IsWindowVisible.argtypes = [wintypes.HWND]
        self._user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        self._user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        self._user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(self._Rect)]
        self._user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        self._user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        self._user32.GetForegroundWindow.restype = wintypes.HWND
        self._user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        self._user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        self._user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
        self._user32.BringWindowToTop.argtypes = [wintypes.HWND]
        self._user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_void_p]
        self._kernel32.GetCurrentThreadId.restype = wintypes.DWORD
        self._user32.OpenClipboard.argtypes = [wintypes.HWND]
        self._user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
        self._user32.SetClipboardData.restype = wintypes.HANDLE
        self._kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        self._kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
        self._kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
        self._kernel32.GlobalLock.restype = ctypes.c_void_p
        self._kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]

    class _Rect(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                    ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    def find_window(self):
        windows = []

        def callback(hwnd, _lparam):
            if not self._user32.IsWindowVisible(hwnd):
                return True
            cls = ctypes.create_unicode_buffer(128)
            title = ctypes.create_unicode_buffer(256)
            self._user32.GetClassNameW(hwnd, cls, 128)
            self._user32.GetWindowTextW(hwnd, title, 256)
            if cls.value == "GameEngineMainWindow" and "BeamNG.drive" in title.value:
                rect = self._Rect()
                self._user32.GetWindowRect(hwnd, ctypes.byref(rect))
                area = max(0, rect.right - rect.left) * max(0, rect.bottom - rect.top)
                windows.append((area, hwnd))
            return True

        self._user32.EnumWindows(self._EnumWindowsProc(callback), 0)
        if not windows:
            raise SmokeError("BeamNG window not found; start BeamNG and connect to the test server")
        windows.sort(reverse=True)
        return windows[0][1]

    def _key(self, vk: int, up: bool = False):
        self._user32.keybd_event(vk, 0, 2 if up else 0, ctypes.c_void_p(0))
        time.sleep(0.04)

    def _tap(self, vk: int):
        self._key(vk)
        self._key(vk, up=True)

    def _foreground(self):
        return self._user32.GetForegroundWindow()

    def _focus(self, hwnd) -> None:
        """Bring the game window to foreground and refuse to type into anything else."""
        for _ in range(4):
            if self._foreground() == hwnd:
                return
            self._key(0x12)  # ALT unlocks SetForegroundWindow restrictions
            self._user32.ShowWindow(hwnd, 9)
            self._user32.SetForegroundWindow(hwnd)
            self._key(0x12, up=True)
            time.sleep(0.15)
            if self._foreground() == hwnd:
                return
            # Focus stealing is sometimes blocked across threads; attach to the
            # current foreground thread and try once more.
            fg = self._foreground()
            fg_pid = ctypes.c_ulong(0)
            fg_thread = self._user32.GetWindowThreadProcessId(fg, ctypes.byref(fg_pid))
            cur_thread = self._kernel32.GetCurrentThreadId()
            self._user32.AttachThreadInput(cur_thread, fg_thread, True)
            try:
                self._user32.BringWindowToTop(hwnd)
                self._user32.SetForegroundWindow(hwnd)
            finally:
                self._user32.AttachThreadInput(cur_thread, fg_thread, False)
            time.sleep(0.15)
            if self._foreground() == hwnd:
                return
        raise SmokeError("could not focus the BeamNG window (another window has focus)")

    def _set_clipboard(self, text: str) -> None:
        data = (text + "\0").encode("utf-16-le")
        self._user32.OpenClipboard(None)
        try:
            self._user32.EmptyClipboard()
            handle = self._kernel32.GlobalAlloc(0x0002, len(data))
            ptr = self._kernel32.GlobalLock(handle)
            ctypes.memmove(ptr, data, len(data))
            self._kernel32.GlobalUnlock(handle)
            self._user32.SetClipboardData(13, handle)  # CF_UNICODETEXT
        finally:
            self._user32.CloseClipboard()

    def _paste_enter(self) -> None:
        self._key(0x11)
        self._key(0x56)
        self._key(0x56, up=True)
        self._key(0x11, up=True)
        time.sleep(0.12)
        self._tap(0x0D)
        time.sleep(0.08)

    def _toggle_console(self):
        hwnd = self.find_window()
        self._focus(hwnd)
        self._tap(0xC0)  # tilde
        time.sleep(0.35)

    def _clear_ack(self):
        try:
            self.ack_path.unlink()
        except FileNotFoundError:
            pass

    def lua(self, code: str, timeout: float = 2.0) -> str:
        """Execute one single-line Lua chunk and return its result string."""
        if "\n" in code:
            raise SmokeError("Lua console chunk must be single-line")
        self._clear_ack()
        wrapped = (
            "local ok,res=pcall(function() " + code + " end); "
            f"local f=io.open('{ACK_FILE}','w'); "
            "if f then f:write(ok and ('OK '..tostring(res)) or ('ERR '..tostring(res))); f:close() end"
        )
        hwnd = self.find_window()
        self._focus(hwnd)
        self._set_clipboard(wrapped)
        if self._foreground() != hwnd:
            raise SmokeError("BeamNG lost focus before Lua paste; aborting to avoid typing elsewhere")
        self._paste_enter()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.ack_path.is_file():
                text = self.ack_path.read_text(encoding="utf-8", errors="replace")
                if text.startswith("OK "):
                    return text[3:]
                if text.startswith("ERR "):
                    raise SmokeError("client Lua error: " + text[4:])
            time.sleep(0.03)
        raise SmokeError("Lua console did not acknowledge; is the BEAMNG console usable?")

    def ensure_ready(self) -> None:
        """Use an already-open console first, otherwise toggle it open."""
        # Probe without toggling: if the console is already open, pressing
        # tilde would close it (and the pause menu may swallow the next key).
        try:
            if self.lua("return 'ready'", timeout=0.45) == "ready":
                self.console_open = True
                return
        except SmokeError:
            pass
        for _ in range(2):
            self._toggle_console()
            try:
                if self.lua("return 'ready'", timeout=1.2) == "ready":
                    self.console_open = True
                    return
            except SmokeError:
                continue
        raise SmokeError("could not open/use the BeamNG GE Lua console (tilde)")

    def close(self) -> None:
        if not self.console_open:
            return
        try:
            self._toggle_console()
        except Exception:
            pass
        self.console_open = False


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
    finish_event = wait_for(
        "race_finish event",
        lambda: (race_events(server.events(), "race_finish", race_id) or [None])[-1],
        timeout=finish_timeout, clock=clock, sleep=sleep, poll=poll,
    )
    del finish_event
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
    parser.add_argument("--setup-server", action="store_true",
                        help="upload current server/client mods, write ServerConfig and restart the test server")
    parser.add_argument("--auth-key-env", default=AUTH_KEY_ENV,
                        help="environment variable holding the disposable server AuthKey")
    parser.add_argument("--user-folder", default=None,
                        help="BeamNG user folder (default: read userFolder from BeamNG.drive.ini)")
    parser.add_argument("--wait-player", type=float, default=120.0,
                        help="seconds to wait for a player to connect (0 = fail immediately)")
    parser.add_argument("--timeout", type=float, default=60.0,
                        help="race start/countdown timeout in seconds")
    parser.add_argument("--cp-delay", type=float, default=0.7,
                        help="wait after teleporting before a checkpoint plane")
    parser.add_argument("--keep-console", action="store_true",
                        help="leave the in-game console open after the run")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    auth_key = os.environ.get(args.auth_key_env, "").strip() or None
    server = SshServer(args.ssh, args.remote_dir, args.port, args.map)
    try:
        if args.setup_server:
            server.setup(auth_key)
        server.write_fixture_files()
        server.ensure_running()
        hint = (
            f"Connect BeamNG/BeamMP to {SERVER_NAME} at "
            f"{args.ssh.split('@')[-1]}:{args.port} and wait for the spawn..."
        )
        server.wait_for_player(args.wait_player, hint=hint)

        user_folder = Path(args.user_folder) if args.user_folder else read_beamng_user_folder()
        if not user_folder:
            raise SmokeError("BeamNG user folder not found; pass --user-folder")
        current = resolve_user_current(user_folder)
        game = GameConsole(current)
        try:
            report = run_smoke(
                server, game, timeout=args.timeout, cp_delay=args.cp_delay,
            )
        finally:
            if not args.keep_console:
                game.close()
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

    print(format_report(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
