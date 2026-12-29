#!/usr/bin/env python3
"""Build the KunetskaEvents client zip with generated version metadata.

The installer, Docker image and game smoke all call this module so the client
archive always carries an ``info.json`` root entry with the bundle version from
``plugins/server/KunetskaEvents/modules.json``.  Source folders are never
modified: metadata is written directly into the archive.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = ROOT / "plugins" / "client" / "KunetskaEvents"
DEFAULT_MODULES = ROOT / "plugins" / "server" / "KunetskaEvents" / "modules.json"
CLIENT_ZIP_TARGETS = ("scripts", "lua", "art", "ui", "settings")


def read_bundle_version(modules_path=None) -> str:
    path = Path(modules_path or DEFAULT_MODULES)
    try:
        with path.open("r", encoding="utf-8-sig") as source:
            data = json.load(source)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read modules manifest: {path}") from exc
    version = data.get("bundle_version") if isinstance(data, dict) else None
    if (not isinstance(version, str) or not version.strip() or len(version) > 80
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in version)):
        raise ValueError("modules.json bundle_version must be a non-empty string up to 80 chars")
    return version


def build_client_zip(output, source_dir=None, modules_path=None) -> Path:
    """Atomically build the client archive; keep the old file on failure."""
    source = Path(source_dir or DEFAULT_SOURCE)
    output = Path(output)
    version = read_bundle_version(modules_path)
    for entry in ("scripts/KunetskaEvents/modScript.lua", "lua/ge/extensions/kunetskaEvents.lua"):
        if not (source / entry).is_file():
            raise ValueError(f"missing client entry point: {entry}")
    if any(output.resolve().is_relative_to((source / name).resolve()) for name in CLIENT_ZIP_TARGETS):
        raise ValueError("output must be outside the packaged folders")
    info = json.dumps({"name": "KunetskaEvents", "version": version},
                      ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(
        prefix=f".{output.name}.", suffix=".tmp", dir=str(output.parent))
    os.close(fd)
    try:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            # Keep rebuilds of the same source stable for the mod integrity check.
            archive.writestr(zipfile.ZipInfo("info.json"), info, compress_type=zipfile.ZIP_DEFLATED)
            for name in CLIENT_ZIP_TARGETS:
                folder = source / name
                if not folder.is_dir():
                    continue
                for path in sorted(folder.rglob("*")):
                    if path.is_file():
                        archive.write(path, path.relative_to(source).as_posix())
        if os.name == "posix":
            # mkstemp uses 0600; the BeamMP service may run as a separate user.
            os.chmod(temporary, 0o644)
        os.replace(temporary, output)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return output


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", help="Target KunetskaEvents.zip path")
    parser.add_argument("--source", default=str(DEFAULT_SOURCE))
    parser.add_argument("--modules", default=str(DEFAULT_MODULES))
    args = parser.parse_args(argv)
    try:
        build_client_zip(args.output, source_dir=args.source, modules_path=args.modules)
    except (OSError, ValueError) as exc:
        print(f"build_client_zip: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
