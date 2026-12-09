#!/usr/bin/env python3
"""Merge module enabled flags across a KunetskaEvents update.

The dashboard stores the desired flags in modules.json and the server reads
modules.runtime. A plain file copy during install would reset user toggles, so
this helper keeps enabled flags by module id and rewrites the runtime projection.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile


def load(path):
    try:
        with open(path, "r", encoding="utf-8-sig") as source:
            value = json.load(source)
        return value if isinstance(value, dict) else None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None


def atomic_write(path, text):
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".modules-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as target:
            target.write(text)
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def runtime_text(modules):
    flags = {"core": True}
    for module in modules:
        if isinstance(module, dict) and isinstance(module.get("id"), str):
            flags[module["id"]] = module.get("enabled", True) is True
    flags["core"] = True
    return "\n".join(f"{module_id}={1 if enabled else 0}" for module_id, enabled in flags.items()) + "\n"


def main(argv):
    if len(argv) != 4:
        print("usage: merge_modules_manifest.py OLD_MANIFEST NEW_MANIFEST RUNTIME_FILE", file=sys.stderr)
        return 2
    old_path, new_path, runtime_path = argv[1], argv[2], argv[3]
    old = load(old_path) if old_path else None
    new = load(new_path)
    if not new or not isinstance(new.get("modules"), list):
        print("new modules.json is missing or invalid; keeping it as is", file=sys.stderr)
        return 1
    old_flags = {}
    if old and isinstance(old.get("modules"), list):
        for module in old["modules"]:
            if isinstance(module, dict) and isinstance(module.get("id"), str):
                old_flags[module["id"]] = module.get("enabled", True) is True
    for module in new["modules"]:
        if isinstance(module, dict) and module.get("id") in old_flags:
            module["enabled"] = old_flags[module["id"]]
    atomic_write(new_path, json.dumps(new, ensure_ascii=False, indent=2) + "\n")
    atomic_write(runtime_path, runtime_text(new["modules"]))
    print("module flags merged; runtime projection rewritten")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
