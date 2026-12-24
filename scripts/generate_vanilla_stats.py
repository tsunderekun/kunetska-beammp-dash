#!/usr/bin/env python3
"""Generate dashboard/vanilla_stats.json from a BeamNG install.

BeamNG ships per-config vehicle stats in `info_<config>.json` inside
`content/vehicles/<pack>.zip`, next to `<config>.<jpg|jpeg|png|webp>` preview
images.  The BeamMP server does not have the game content, so this script
extracts the values once and commits them next to the dashboard.

Output shape:
    {model: {config: {
        "hp": float|None,       # Power (PS) * 0.98632, 1 decimal
        "weight": int|None,     # Weight, kg
        "drive": str,           # Drivetrain, e.g. RWD/FWD/AWD
        "trans": str,           # normalized automatic/manual/cvt/dct/sequential/other
        "top": int|None,        # Top Speed (m/s) * 3.6, km/h
        "accel": float|None,    # 0-100 km/h, seconds, 1 decimal
        "torque": int|None,     # Torque, Nm
        "induction": str,       # Induction Type
        "preview": str,         # /vehicles/<model>/<file> or ""
    }}}

Preview selection is case-insensitive: an exact `<config>.<ext>` file wins,
otherwise `default.<ext>` from the same vehicle folder, otherwise empty.

Usage:
    python scripts/generate_vanilla_stats.py --game-dir "D:/SteamLibrary/steamapps/common/BeamNG.drive"
"""

import argparse
import json
import math
import os
import re
import sys
import zipfile


PS_TO_HP = 0.98632
TRANSMISSION_TYPES = ('automatic', 'manual', 'cvt', 'dct', 'sequential', 'other')
PREVIEW_EXTENSIONS = ('.jpg', '.jpeg', '.png', '.webp')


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


def sanitize_text(value, limit=120):
    if value is None:
        return ""
    text = re.sub(r"[\x00-\x1f\x7f|,;~]+", " ", str(value))
    text = re.sub(r"\s{2,}", " ", text).strip()
    return text[:limit]


def normalize_transmission(value):
    """Case-insensitive normalization to a known type, else None."""
    if not isinstance(value, str):
        return None
    key = value.strip().lower()
    return key if key in TRANSMISSION_TYPES else None


def _number(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(num):
        return None
    return num


def stats_from_info(info):
    """Extract per-config stats from one info_<config>.json dict."""
    stats = {
        "hp": None,
        "weight": None,
        "drive": "",
        "trans": "",
        "top": None,
        "accel": None,
        "torque": None,
        "induction": "",
        "preview": "",
    }
    if not isinstance(info, dict):
        return stats
    lowered = {str(key).strip().lower(): value for key, value in info.items()}

    power = _number(lowered.get("power"))
    if power is not None and power > 0:
        hp = power * PS_TO_HP
        if 20 <= hp <= 4000:
            stats["hp"] = round(hp, 1)

    weight = _number(lowered.get("weight"))
    if weight is not None and weight > 0:
        weight_int = int(round(weight))
        if 1 <= weight_int <= 100000:
            stats["weight"] = weight_int

    drive = sanitize_text(lowered.get("drivetrain"), 24).upper()
    if drive:
        stats["drive"] = drive

    trans = normalize_transmission(lowered.get("transmission"))
    if trans:
        stats["trans"] = trans

    top_ms = _number(lowered.get("top speed"))
    if top_ms is not None and top_ms > 0:
        top = int(round(top_ms * 3.6))
        if 1 <= top <= 1000:
            stats["top"] = top

    accel = _number(lowered.get("0-100 km/h"))
    if accel is not None and accel > 0:
        accel_r = round(accel, 1)
        if 0.1 <= accel_r <= 200:
            stats["accel"] = accel_r

    torque = _number(lowered.get("torque"))
    if torque is not None and torque > 0:
        torque_int = int(round(torque))
        if 1 <= torque_int <= 100000:
            stats["torque"] = torque_int

    induction = sanitize_text(lowered.get("induction type"), 48)
    if induction:
        stats["induction"] = induction
    return stats


def _preview_rank(filename):
    ext = os.path.splitext(str(filename or ""))[1].lower()
    try:
        return PREVIEW_EXTENSIONS.index(ext)
    except ValueError:
        return len(PREVIEW_EXTENSIONS)


def _remember_preview(previews, filename):
    if not isinstance(filename, str) or not filename or filename.startswith("."):
        return
    ext = os.path.splitext(filename)[1].lower()
    if ext not in PREVIEW_EXTENSIONS:
        return
    stem = os.path.splitext(filename)[0].lower()
    if not stem:
        return
    current = previews.get(stem)
    if current is None or _preview_rank(filename) < _preview_rank(current):
        previews[stem] = filename


def pick_preview(previews, config_name):
    """Exact <config>.<ext> preview (case-insensitive), else default, else ''."""
    if not isinstance(previews, dict):
        return ""
    name = str(config_name or "").lower()
    return previews.get(name) or previews.get("default") or ""


def scan_pack(path):
    """Return (configs, previews) for one vehicle pack zip.

    configs: {model: {config: stats_without_preview}}
    previews: {model: {stem_lower: filename}}
    """
    configs = {}
    previews = {}
    try:
        with zipfile.ZipFile(path) as z:
            for name in z.namelist():
                parts = name.replace("\\", "/").split("/")
                if len(parts) != 3 or parts[0].lower() != "vehicles":
                    continue
                model = parts[1]
                filename = parts[2]
                if not model or not filename:
                    continue
                low = filename.lower()
                if low.startswith("info_") and low.endswith(".json"):
                    config = filename[5:-5]
                    if not config:
                        continue
                    try:
                        data = tolerant_json(
                            z.read(name).decode("utf-8", errors="ignore"))
                    except Exception:
                        continue
                    if isinstance(data, dict):
                        configs.setdefault(model, {})[config] = stats_from_info(data)
                    continue
                if filename.startswith("."):
                    continue
                ext = os.path.splitext(filename)[1].lower()
                if ext in PREVIEW_EXTENSIONS:
                    _remember_preview(previews.setdefault(model, {}), filename)
    except Exception as exc:
        print(f"[warn] {path}: {exc}", file=sys.stderr)
    return configs, previews


def build_vanilla_stats(content_vehicles_dir):
    """Scan content/vehicles/*.zip and return the vanilla_stats mapping."""
    all_configs = {}
    all_previews = {}
    for name in sorted(os.listdir(content_vehicles_dir)):
        if not name.lower().endswith(".zip"):
            continue
        pack_configs, pack_previews = scan_pack(
            os.path.join(content_vehicles_dir, name))
        for model, configs in pack_configs.items():
            all_configs.setdefault(model, {}).update(configs)
        for model, previews in pack_previews.items():
            dest = all_previews.setdefault(model, {})
            for stem, filename in previews.items():
                current = dest.get(stem)
                if current is None or _preview_rank(filename) < _preview_rank(current):
                    dest[stem] = filename

    vanilla = {}
    for model, configs in all_configs.items():
        model_previews = all_previews.get(model) or {}
        model_out = {}
        safe_model = sanitize_text(model, 64)
        for config_name, stats in configs.items():
            entry = dict(stats)
            filename = pick_preview(model_previews, config_name)
            entry["preview"] = (
                f"/vehicles/{safe_model}/{sanitize_text(filename, 160)}"
                if filename and safe_model else ""
            )
            model_out[config_name] = entry
        if model_out:
            vanilla[model] = model_out
    return vanilla


def main():
    default_game = os.environ.get("BEAMNG_GAME_DIR", "")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game-dir", default=default_game,
                        help="BeamNG.drive install folder (contains content/vehicles)")
    parser.add_argument("--out", default=os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "dashboard", "vanilla_stats.json"))
    args = parser.parse_args()

    if not args.game_dir:
        parser.error("--game-dir is required (or set BEAMNG_GAME_DIR)")

    content = os.path.join(args.game_dir, "content", "vehicles")
    if not os.path.isdir(content):
        parser.error(f"not a BeamNG install (missing {content})")

    vanilla = build_vanilla_stats(content)

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(vanilla, f, ensure_ascii=False, indent=1, sort_keys=True)

    total = sum(len(v) for v in vanilla.values())
    with_preview = sum(
        1 for configs in vanilla.values()
        for stats in configs.values() if stats.get("preview"))
    with_hp = sum(
        1 for configs in vanilla.values()
        for stats in configs.values() if stats.get("hp"))
    print(f"wrote {args.out}: {len(vanilla)} models, {total} configs "
          f"(hp={with_hp}, preview={with_preview})")


if __name__ == "__main__":
    main()
