#!/usr/bin/env python3
"""Generate dashboard/vanilla_transmission.json from a BeamNG install.

BeamNG ships per-config vehicle stats in `info_<config>.json` inside
`content/vehicles/<pack>.zip`.  The `Transmission` field is one of
`Automatic`, `Manual`, `CVT`, `DCT`, `Sequential` or `Other` (sometimes
missing).  The BeamMP server does not have the game content, so this script
extracts the vanilla values once and commits them next to the dashboard.

Output shape:
    {model: {config: "automatic"|"manual"|"cvt"|"dct"|"sequential"|"other"}}

Unknown or missing values are omitted so the dashboard can keep those
configs in the pool instead of guessing.

Usage:
    python scripts/generate_vanilla_transmission.py --game-dir "D:/SteamLibrary/steamapps/common/BeamNG.drive"
"""

import argparse
import json
import os
import re
import sys
import zipfile

TRANSMISSION_TYPES = ('automatic', 'manual', 'cvt', 'dct', 'sequential', 'other')


def tolerant_json(raw):
    raw = raw.lstrip("\ufeff")
    try:
        return json.loads(raw)
    except Exception:
        pass

    out = []
    i = 0
    n = len(raw)
    in_str = False
    esc = False
    while i < n:
        c = raw[i]
        if in_str:
            out.append(c)
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
            out.append(c)
            i += 1
            continue
        if c == "/" and i + 1 < n and raw[i + 1] == "/":
            while i < n and raw[i] != "\n":
                i += 1
            continue
        if c == "/" and i + 1 < n and raw[i + 1] == "*":
            i += 2
            while i + 1 < n and not (raw[i] == "*" and raw[i + 1] == "/"):
                i += 1
            i += 2
            continue
        out.append(c)
        i += 1

    cleaned = re.sub(r",\s*([}\]])", r"\1", "".join(out))
    try:
        return json.loads(cleaned)
    except Exception:
        return None


def normalize_transmission(value):
    """Case-insensitive normalization to a known type, else None."""
    if not isinstance(value, str):
        return None
    key = value.strip().lower()
    return key if key in TRANSMISSION_TYPES else None


def scan_pack(path):
    """Return {model: {config: transmission}} for one vehicle pack zip."""
    found = {}
    try:
        with zipfile.ZipFile(path) as z:
            for name in z.namelist():
                parts = name.split("/")
                if len(parts) != 3 or parts[0].lower() != "vehicles":
                    continue
                filename = parts[2]
                low = filename.lower()
                if not low.startswith("info_") or not low.endswith(".json"):
                    continue
                model = parts[1]
                config = filename[5:-5]
                try:
                    data = tolerant_json(z.read(name).decode("utf-8", errors="ignore"))
                except Exception:
                    continue
                if not isinstance(data, dict):
                    continue
                transmission = normalize_transmission(data.get("Transmission"))
                if transmission:
                    found.setdefault(model, {})[config] = transmission
    except Exception as exc:
        print(f"[warn] {path}: {exc}", file=sys.stderr)
    return found


def main():
    default_game = os.environ.get("BEAMNG_GAME_DIR", "")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game-dir", default=default_game,
                        help="BeamNG.drive install folder (contains content/vehicles)")
    parser.add_argument("--out", default=os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "dashboard", "vanilla_transmission.json"))
    args = parser.parse_args()

    if not args.game_dir:
        parser.error("--game-dir is required (or set BEAMNG_GAME_DIR)")

    content = os.path.join(args.game_dir, "content", "vehicles")
    if not os.path.isdir(content):
        parser.error(f"not a BeamNG install (missing {content})")

    vanilla = {}
    for name in sorted(os.listdir(content)):
        if not name.lower().endswith(".zip"):
            continue
        pack = scan_pack(os.path.join(content, name))
        for model, configs in pack.items():
            vanilla.setdefault(model, {}).update(configs)

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(vanilla, f, ensure_ascii=False, indent=1, sort_keys=True)

    total = sum(len(v) for v in vanilla.values())
    counts = {}
    for configs in vanilla.values():
        for transmission in configs.values():
            counts[transmission] = counts.get(transmission, 0) + 1
    summary = ", ".join(f"{key}={counts[key]}" for key in TRANSMISSION_TYPES if key in counts)
    print(f"wrote {args.out}: {len(vanilla)} models, {total} configs ({summary})")


if __name__ == "__main__":
    main()
