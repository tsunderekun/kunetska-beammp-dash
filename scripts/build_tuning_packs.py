#!/usr/bin/env python3
"""Build tuning config packs for BeamNG / BeamMP.

The generator reads stock BeamNG vehicle packs and the active client mods,
then adds two new configs to every requested model in the server pool:

* ``ke_tune_gt.pc`` - a road/GT build based on a clean civil/sporty config;
* ``ke_tune_race.pc`` - a race build based on the best non-trash config.

Each new ``.pc`` is a valid UTF-8 JSON copy of its base config.  Safe chassis,
brake, wheel, aero and cooling parts (see ``SAFE_PART_TOKENS``) are copied
from the best-scoring donor config when the slot exists in both configs.
Engine, transmission, turbo and body parts are never touched, so power and
compatibility stay tied to the base config's ``info_<config>.json``.

For every config the generator writes ``info_<config>.json`` (metadata
rewritten, Power/Transmission/etc. preserved from the base) and reuses the
preview image with a small GT/RACE badge (Pillow is optional: without it the
original preview bytes are copied as-is).

The output is two deterministic config-pack zips with a root
``ke_config_pack.json`` marker::

    KunetskaTuningStock.zip  {"schema":1,"kind":"ke_config_pack","target":"stock"}
    KunetskaTuningMods.zip   {"schema":1,"kind":"ke_config_pack","target":"mods"}

Usage::

    python scripts/build_tuning_packs.py \\
        --game-dir "D:/SteamLibrary/steamapps/common/BeamNG.drive" \\
        --client-dir "D:/BeamMP/Resources/Client" \\
        --out-dir plugins/client/tuning
"""

import argparse
import copy
import io
import json
import math
import os
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts import build_winter_packs as bw  # noqa: E402


# ---------------------------------------------------------------------------
# Tunables
# ---------------------------------------------------------------------------

TUNING_PREFIX = "ke_tune_"
GT_CONFIG = TUNING_PREFIX + "gt"
RACE_CONFIG = TUNING_PREFIX + "race"
TUNING_ZIP_PREFIX = "kunetskatuning"
STOCK_PACK_NAME = "KunetskaTuningStock.zip"
MODS_PACK_NAME = "KunetskaTuningMods.zip"
PACK_MARKER_NAME = bw.PACK_MARKER_NAME

DEFAULT_STOCK_MODELS = (
    "autobello bastion bolide bx covet etk800 etkc etki hopper lansdale "
    "midsize miramar pessima pickup roamer sbr scintilla sunburst2 "
    "starlander van vivace wendover percheron citybus"
).split()
DEFAULT_MOD_MODELS = (
    "citybus2 citybus3 citybus5 citybus6 citybus7 1GazNexKV bete86 "
    "cxseven ariahatch kajzercolt mir baikal"
).split()

VARIANTS = (
    {
        "key": "gt",
        "config": GT_CONFIG,
        "label": "Kunetska GT",
        "badge": "GT",
        "badge_color": (24, 90, 170, 230),
        "description": (
            "Kunetska tuning pack: GT-настройка на базе {base}. "
            "Улучшены шины, тормоза и подвеска."
        ),
    },
    {
        "key": "race",
        "config": RACE_CONFIG,
        "label": "Kunetska Race",
        "badge": "RACE",
        "badge_color": (185, 32, 32, 230),
        "description": (
            "Kunetska tuning pack: Race-настройка на базе {base}. "
            "Улучшены шины, тормоза, подвеска, аэродинамика и охлаждение."
        ),
    },
)

# Safe part-slot tokens copied from the donor config.  The match is done on
# the lowercased slot key.  Engine/transmission/turbo/body slots are blocked
# by UNSAFE_PART_TOKENS even if a safe token happens to appear in the key.
SAFE_PART_TOKENS = (
    "tire", "wheel", "brakepad", "brake", "coilover", "suspension", "shock",
    "spring", "swaybar", "differential", "diff_", "driveshaft", "radiator",
    "exhaust", "intake", "ecu", "battery", "clutch", "flywheel", "steering",
    "spoiler", "wing", "rollcage", "seats", "abs", "esc", "tcs",
)
UNSAFE_PART_TOKENS = (
    "engine", "transmission", "gearbox", "turbo", "body",
)

# Scoring keywords.  Names are lowercased config names; words of one/two
# characters (gt, rs, m3) only match at a word boundary to avoid random hits
# inside other words (for example "corse" must not count as "rs").
SPORTY_WORDS = (
    "race", "track", "rally", "drift", "sport", "gt", "turbo", "club",
    "tsr", "proto", "corse", "m3", "gts", "gtx", "rs", "ttsport", "tuned",
    "sleeper", "tuning",
)
PENALTY_WORDS = (
    "derby", "traffic", "police", "taxi", "bus", "ambulance", "school",
    "tutorial", "beater", "junk", "fleet", "worker", "security", "cargo",
    "delivery", "sheriff", "gendarmerie", "carabinieri", "polizei",
    "polizia", "fire", "uni_v16", "uni_w16",
)
# Configs excluded from the GT base when a civil/sporty alternative exists.
GT_AVOID_WORDS = tuple(dict.fromkeys(
    PENALTY_WORDS
    + ("race", "track", "rally", "drag", "drift", "offroad", "off-road",
       "crawler", "derby", "dirt", "hillclimb", "trackday", "track_attack",
       "time_attack", "timeattack", "baja", "buggy")
))
SPORTY_BONUS = 0.05
PENALTY_FINE = 0.08

DEFAULT_POWER_PS = 150.0
GAZ_MODEL_KEY = "1gaznexkv"
GAZ_DEFAULT_WEIGHT = 2600.0
GENERIC_DEFAULT_WEIGHT = 1500.0
PREVIEW_FORMATS = {
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".png": "PNG",
    ".webp": "WEBP",
}
PREVIEW_JPEG_QUALITY = 88
DESCRIPTION_MAX_LEN = 200


# Reuse the winter-pack error type so callers/tests can catch one exception.
BuildError = bw.BuildError


# ---------------------------------------------------------------------------
# Tolerant JSON parsing (comments, trailing commas, missing commas)
# ---------------------------------------------------------------------------

def _parse_value_at(text, masked, start, end, context):
    start = bw._skip_ws(masked, start, end)
    if start >= end:
        raise bw.BuildError(f"{context}: unexpected end of JSON value")
    char = masked[start]
    if char == "{":
        close = bw._find_matching(masked, start, "{", "}")
        obj = {}
        for key, value_start, value_end in bw.iterate_object_members(
                masked, start, close):
            obj[key] = _parse_value_at(
                text, masked, value_start, value_end, context
            )[0]
        return obj, close + 1
    if char == "[":
        close = bw._find_matching(masked, start, "[", "]")
        items = []
        for item_start, item_end in bw._split_array_elements(
                masked, start, close):
            items.append(_parse_value_at(
                text, masked, item_start, item_end, context
            )[0])
        return items, close + 1
    if char == '"':
        after = bw._skip_string(masked, start, end)
        try:
            return json.loads(masked[start:after]), after
        except Exception as exc:
            raise bw.BuildError(
                f"{context}: bad string literal at offset {start}: {exc}"
            ) from exc
    pos = start
    while pos < end and masked[pos] not in ",}]" and not masked[pos].isspace():
        pos += 1
    raw = text[start:pos].strip()
    try:
        return json.loads(raw), pos
    except Exception:
        low = raw.lower()
        if low == "true":
            return True, pos
        if low == "false":
            return False, pos
        if low == "null":
            return None, pos
        raise bw.BuildError(
            f"{context}: bad JSON value {raw[:40]!r} at offset {start}"
        )


def parse_tolerant_json(raw, context="json"):
    """Parse BeamNG-style JSON tolerantly.

    Uses ``build_winter_packs._clean_tolerant_json`` first (fast path).  When
    that fails because of missing commas between object members (common in
    stock ``.pc`` files and mod info JSON), falls back to the structural
    scanner from ``build_winter_packs`` which tolerates trailing/missing commas
    and stray tokens.
    """
    if isinstance(raw, (bytes, bytearray)):
        raw = bytes(raw).decode("utf-8", errors="replace")
    if not isinstance(raw, str):
        raise bw.BuildError(f"{context}: expected text input")
    try:
        return bw._clean_tolerant_json(raw, context)
    except bw.BuildError:
        pass
    masked = bw.mask_comments(raw)
    start = bw._skip_ws(masked, 0)
    if start >= len(masked):
        raise bw.BuildError(f"{context}: empty JSON")
    try:
        value, after = _parse_value_at(raw, masked, start, len(masked), context)
        after = bw._skip_ws(masked, after)
        while after < len(masked) and masked[after] in ",;":
            after = bw._skip_ws(masked, after + 1)
        if after < len(masked):
            raise bw.BuildError(
                f"{context}: unexpected trailing content at offset {after}"
            )
        return value
    except bw.BuildError:
        raise
    except Exception as exc:
        raise bw.BuildError(f"{context}: cannot parse JSON: {exc}") from exc


# ---------------------------------------------------------------------------
# Model lists / input scanning
# ---------------------------------------------------------------------------

def _dedupe_models(values):
    models = []
    seen = set()
    for value in values or ():
        for chunk in re.split(r"[\s,;]+", str(value)):
            name = chunk.strip()
            if not name:
                continue
            key = name.lower()
            if key in seen:
                continue
            seen.add(key)
            models.append(name)
    return models


def parse_models_arg(values, flag_name):
    """Parse a CLI comma/space model list; None stays None (use defaults)."""
    if values is None:
        return None
    if isinstance(values, str):
        values = [values]
    models = _dedupe_models(values)
    if not models:
        raise BuildError(f"{flag_name} is empty")
    return models


def load_pool_config_models(path):
    """Read enabled_vanilla / enabled_mods model names from a pool JSON."""
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise BuildError(f"cannot read pool config {path!r}: {exc}") from exc
    try:
        data = json.loads(raw)
    except Exception as exc:
        raise BuildError(f"pool config {path!r}: invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise BuildError(f"pool config {path!r}: expected a JSON object")
    stock = _dedupe_models(data.get("enabled_vanilla") or ())
    mods = []
    for item in data.get("enabled_mods") or ():
        name = str(item)
        if "::" in name:
            name = name.split("::", 1)[1]
        mods.append(name)
    mods = _dedupe_models(mods)
    return stock, mods


def is_ignored_tuning_zip(name):
    """True for client zips that must not be scanned as vehicle content."""
    low = str(name).lower()
    if low.startswith(TUNING_ZIP_PREFIX) and low.endswith(".zip"):
        return True
    if low == "beammp.zip":
        return True
    return bw.is_ignored_client_zip(name)


def _is_excluded_config_name(config):
    low = str(config).lower()
    return (
        not low
        or low.startswith(bw.WINTER_PREFIX)
        or low.startswith(TUNING_PREFIX)
        or low.startswith(".")
        or low.startswith("_")
    )


def scan_vehicle_configs(game_vehicles_dir, client_dir, stock_lower):
    """Scan game zips then client mod zips into stock/mod record dicts."""
    stock_records = {}
    mod_records = {}
    preview_fallbacks = []

    for name in bw._list_zips(game_vehicles_dir):
        if name.lower() == "common.zip":
            continue
        if is_ignored_tuning_zip(name):
            continue
        path = os.path.join(game_vehicles_dir, name)
        try:
            with zipfile.ZipFile(path, "r") as z:
                has_stock = any(
                    n.count("/") == 2
                    and n.split("/")[0].lower() == "vehicles"
                    and n.split("/")[1].lower() in stock_lower
                    and not n.endswith("/")
                    for n in z.namelist()
                )
        except zipfile.BadZipFile:
            continue
        if not has_stock:
            continue
        bw._scan_config_zip(
            path, name, False, stock_lower, stock_records, mod_records,
            preview_fallbacks=preview_fallbacks,
        )

    if client_dir:
        if not os.path.isdir(client_dir):
            raise BuildError(f"client dir not found: {client_dir!r}")
        for name in bw._list_zips(client_dir):
            if is_ignored_tuning_zip(name):
                continue
            path = os.path.join(client_dir, name)
            bw._scan_config_zip(
                path, name, True, stock_lower, stock_records, mod_records,
                preview_fallbacks=preview_fallbacks,
            )

    for records in (stock_records, mod_records):
        for key in list(records):
            if _is_excluded_config_name(records[key]["config"]):
                del records[key]

    return stock_records, mod_records


# ---------------------------------------------------------------------------
# Candidate scoring / selection
# ---------------------------------------------------------------------------

def _positive_number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        try:
            number = float(value.strip().replace(",", "."))
        except ValueError:
            return None
    else:
        return None
    if not math.isfinite(number) or number <= 0:
        return None
    return number


def heuristic_power_ps(config_name):
    """Approximate PS for configs without info JSON (1GazNexKV & friends)."""
    low = str(config_name).lower()
    if "g51a" in low or "diesel" in low:
        return 120.0
    if "evotech" in low:
        return 150.0
    return DEFAULT_POWER_PS


def default_profile(model_key, model_dir):
    """Sensible metadata for models without info_<config>.json."""
    if str(model_key).lower() == GAZ_MODEL_KEY:
        return {
            "Brand": "GAZ",
            "Type": "Car",
            "Config Type": "Factory",
            "Weight": GAZ_DEFAULT_WEIGHT,
            "Transmission": "Manual",
            "Name": "GAZelle Next NN",
        }
    return {
        "Brand": str(model_dir),
        "Type": "Car",
        "Config Type": "Factory",
        "Weight": GENERIC_DEFAULT_WEIGHT,
        "Transmission": "Manual",
        "Name": str(model_dir),
    }


def _word_hit(low_name, word):
    if len(word) <= 2:
        return re.search(
            r"(?:^|[^a-z])" + re.escape(word), low_name
        ) is not None
    return word in low_name


def score_config(power, weight, config):
    """Return (score, sporty_hits, penalty_hits) for one config."""
    low = str(config).lower()
    sporty = sum(1 for word in SPORTY_WORDS if _word_hit(low, word))
    penalties = sum(1 for word in PENALTY_WORDS if _word_hit(low, word))
    ratio = float(power) / max(float(weight), 500.0)
    score = ratio + SPORTY_BONUS * sporty - PENALTY_FINE * penalties
    return score, sporty, penalties


def _candidate_error(rec):
    """Validate one record as a usable tuning base; return (candidate, error)."""
    context = rec["source"]
    try:
        pc = parse_tolerant_json(rec["pc_text"], context)
    except bw.BuildError as exc:
        return None, str(exc)
    if not isinstance(pc, dict):
        return None, "config is not a JSON object"
    if not isinstance(pc.get("parts"), dict):
        return None, "config has no 'parts' object"
    if "format" not in pc:
        return None, "config has no 'format' field"

    info = None
    info_error = None
    if rec.get("info") is not None:
        try:
            parsed = parse_tolerant_json(rec["info"], context + " (info)")
            if isinstance(parsed, dict):
                info = parsed
            else:
                info_error = "info JSON is not an object"
        except bw.BuildError as exc:
            info_error = str(exc)

    model_key = rec["model_key"]
    profile = default_profile(model_key, rec["model_dir"])
    power = _positive_number(info.get("Power")) if info else None
    power_source = "info"
    if power is None:
        power = heuristic_power_ps(rec["config"])
        power_source = "heuristic"
    weight = _positive_number(info.get("Weight")) if info else None
    if weight is None:
        weight = profile["Weight"]
    transmission = None
    if info and isinstance(info.get("Transmission"), str):
        transmission = info["Transmission"].strip() or None
    if transmission is None:
        transmission = profile["Transmission"]

    score, sporty, penalties = score_config(power, weight, rec["config"])
    return {
        "rec": rec,
        "config": rec["config"],
        "model_key": model_key,
        "model_dir": rec["model_dir"],
        "pc": pc,
        "info": info,
        "info_error": info_error,
        "power": power,
        "power_source": power_source,
        "weight": weight,
        "transmission": transmission,
        "score": score,
        "sporty": sporty,
        "penalties": penalties,
    }, None


def _candidate_sort_key(candidate):
    return (
        -candidate["score"],
        -candidate["sporty"],
        candidate["penalties"],
        candidate["config"].lower(),
        candidate["config"],
    )


def select_bases(candidates):
    """Pick gt_base, race_base and donor from scored candidates.

    Returns a dict with ``gt``, ``race``, ``donor`` candidates and the ranked
    overall list.  ``candidates`` must be non-empty.
    """
    ordered = sorted(candidates, key=_candidate_sort_key)
    clean = [c for c in ordered if c["penalties"] == 0]
    overall_pool = clean or ordered
    donor = overall_pool[0]

    gt_pool = [
        c for c in ordered
        if not any(_word_hit(c["config"].lower(), word)
                   for word in GT_AVOID_WORDS)
    ]
    if not gt_pool:
        gt_pool = overall_pool
    gt_base = gt_pool[0]

    race_base = overall_pool[0]
    if race_base["config"].lower() == gt_base["config"].lower():
        alternative = next(
            (c for c in overall_pool
             if c["config"].lower() != gt_base["config"].lower()),
            None,
        )
        if alternative is not None:
            race_base = alternative
    return {
        "gt": gt_base,
        "race": race_base,
        "donor": donor,
        "ranked": ordered,
        "overall": overall_pool,
    }


# ---------------------------------------------------------------------------
# Config / metadata / preview generation
# ---------------------------------------------------------------------------

def is_safe_part_key(key):
    low = str(key).lower()
    if any(token in low for token in UNSAFE_PART_TOKENS):
        return False
    return any(token in low for token in SAFE_PART_TOKENS)


def apply_donor_parts(base_pc, donor_pc):
    """Copy safe part slot values from donor into a deep copy of base.

    Returns (new_pc, changed_slot_names).  Only slots present in both
    ``parts`` objects are touched, and only when the donor value is a
    non-empty string that differs from the base value.
    """
    pc = copy.deepcopy(base_pc)
    changed = []
    donor_parts = (donor_pc or {}).get("parts")
    if not isinstance(parts := pc.get("parts"), dict):
        return pc, changed
    if not isinstance(donor_parts, dict):
        return pc, changed
    for key in list(parts.keys()):
        if not is_safe_part_key(key):
            continue
        if key not in donor_parts:
            continue
        donor_value = donor_parts[key]
        base_value = parts[key]
        if not isinstance(donor_value, str) or not donor_value.strip():
            continue
        if donor_value == base_value:
            continue
        parts[key] = donor_value
        changed.append(key)
    return pc, changed


def build_variant_info(candidate, variant, base_config_name):
    """Return metadata dict for one tuning variant."""
    info = copy.deepcopy(candidate["info"]) if candidate["info"] else {}
    profile = default_profile(
        candidate["model_key"], candidate["rec"]["model_dir"]
    )
    if _positive_number(info.get("Power")) is None:
        info["Power"] = candidate["power"]
    if _positive_number(info.get("Weight")) is None:
        info["Weight"] = candidate["weight"]
    transmission = info.get("Transmission")
    if not isinstance(transmission, str) or not transmission.strip():
        info["Transmission"] = candidate["transmission"]
    for field in ("Brand", "Type", "Config Type", "Name"):
        if not isinstance(info.get(field), str) or not info.get(field).strip():
            info[field] = profile[field]
    description = variant["description"].format(base=base_config_name)
    if len(description) > DESCRIPTION_MAX_LEN:
        description = description[:DESCRIPTION_MAX_LEN - 1].rstrip() + "…"
    info["Author"] = "Kunetska"
    info["Configuration"] = variant["label"]
    info["Description"] = description
    return info


def dump_json_bytes(data):
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _load_bold_font(size):
    from PIL import ImageFont
    candidates = []
    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot")
    if windir:
        candidates.append(os.path.join(windir, "Fonts", "arialbd.ttf"))
    candidates.extend([
        "arialbd.ttf",
        "DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    ])
    for name in candidates:
        try:
            return ImageFont.truetype(name, int(size))
        except Exception:
            continue
    try:
        return ImageFont.load_default(size=int(size))
    except Exception:
        return ImageFont.load_default()


def apply_tuning_badge(image_bytes, ext, label, color):
    """Return preview bytes with a small colored corner badge.

    Best effort: if Pillow is missing or anything fails, the original bytes
    are returned untouched so the preview never breaks.
    """
    try:
        from PIL import Image, ImageDraw
    except Exception:
        return image_bytes
    ext = (str(ext or "")).lower()
    fmt = PREVIEW_FORMATS.get(ext)
    if not fmt or not image_bytes:
        return image_bytes
    try:
        img = Image.open(io.BytesIO(image_bytes))
        img.load()
        width, height = img.size
        if width < 24 or height < 16:
            return image_bytes
        base = img.convert("RGBA")
        font_size = max(11, int(round(min(width, height) * 0.17)))
        font = _load_bold_font(font_size)
        probe = ImageDraw.Draw(base)
        bbox = probe.textbbox((0, 0), label, font=font)
        text_w = max(1, bbox[2] - bbox[0])
        text_h = max(1, bbox[3] - bbox[1])
        pad_x = max(3, int(round(font_size * 0.45)))
        pad_y = max(2, int(round(font_size * 0.22)))
        box_w = int(text_w + 2 * pad_x)
        box_h = int(text_h + 2 * pad_y)
        margin = max(2, int(round(min(width, height) * 0.04)))
        left = margin
        top = max(0, height - box_h - margin)
        if left + box_w > width:
            box_w = max(1, width - left)
        if top + box_h > height:
            box_h = max(1, height - top)
        overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        draw.rounded_rectangle(
            [left, top, left + box_w, top + box_h],
            radius=max(2, box_h // 4),
            fill=tuple(color),
        )
        draw.text(
            (left + pad_x - bbox[0], top + pad_y - bbox[1]),
            label, font=font, fill=(255, 255, 255, 255),
        )
        result = Image.alpha_composite(base, overlay)
        if fmt == "JPEG":
            result = result.convert("RGB")
        out = io.BytesIO()
        if fmt == "JPEG":
            result.save(out, format="JPEG", quality=PREVIEW_JPEG_QUALITY)
        elif fmt == "WEBP":
            result.save(out, format="WEBP", quality=90, method=4)
        else:
            result.save(out, format="PNG", optimize=True)
        return out.getvalue()
    except Exception:
        return image_bytes


def pick_preview(base_candidate, donor_candidate, model_records):
    """Return (preview_bytes, ext) from base, donor or any model config."""
    ordered = [base_candidate, donor_candidate]
    ordered.extend(model_records)
    for item in ordered:
        rec = item["rec"] if isinstance(item, dict) and "rec" in item else item
        if rec.get("preview"):
            ext = (rec.get("preview_ext") or ".jpg").lower()
            if ext not in PREVIEW_FORMATS:
                ext = ".jpg"
            return rec["preview"], ext
    return None, None


def _pick_model_dir(records, fallback):
    counts = Counter(
        rec["model_dir"] for rec in records if rec.get("model_dir")
    )
    if not counts:
        return str(fallback)
    return sorted(
        counts, key=lambda name: (-counts[name], name.lower(), name)
    )[0]


def build_model_entries(model_name, records, model_records):
    """Build tuning files for one model.

    ``records`` is the candidate record list for the model; ``model_records``
    is the full list from which previews may be borrowed.  Returns a dict
    with ``entries`` ({path: bytes}), ``details`` and ``warnings``.  Returns
    None if no usable base config exists.
    """
    model_key = model_name.lower()
    model_dir = _pick_model_dir(model_records or records, model_name)
    candidates = []
    warnings = []
    for rec in sorted(
            records,
            key=lambda r: (r["config"].lower(), r["config"], r["source"])):
        candidate, error = _candidate_error(rec)
        if error:
            warnings.append(
                f"{model_dir}/{rec['config']}: skipped ({error})"
            )
            continue
        if candidate["info_error"]:
            warnings.append(
                f"{model_dir}/{rec['config']}: bad info JSON, "
                f"using synthesized metadata ({candidate['info_error']})"
            )
        candidates.append(candidate)
    if not candidates:
        return None, warnings

    selected = select_bases(candidates)
    entries = {}
    variant_details = {}
    for variant in VARIANTS:
        base = selected[variant["key"]]
        donor = selected["donor"]
        new_pc, changed_parts = apply_donor_parts(base["pc"], donor["pc"])
        # Config-pack files live under vehicles/<model>/; keep the model field
        # in sync with that folder (some stock/mod source configs omit it or
        # carry an old model name copied inside a mod, e.g. citybus5).
        new_pc["model"] = model_dir
        info = build_variant_info(base, variant, base["config"])
        config_name = variant["config"]
        prefix = f"vehicles/{model_dir}/"
        entries[prefix + config_name + ".pc"] = dump_json_bytes(new_pc)
        entries[prefix + "info_" + config_name + ".json"] = dump_json_bytes(info)
        preview_bytes, preview_ext = pick_preview(base, donor, model_records)
        if preview_bytes:
            entries[prefix + config_name + preview_ext] = apply_tuning_badge(
                preview_bytes, preview_ext,
                variant["badge"], variant["badge_color"],
            )
        variant_details[variant["key"]] = {
            "config": config_name,
            "base": base["config"],
            "base_score": round(base["score"], 4),
            "donor": donor["config"],
            "donor_changed_parts": changed_parts,
            "power": info.get("Power"),
            "transmission": info.get("Transmission"),
            "info_synthesized": base["info"] is None,
            "preview": bool(preview_bytes),
        }
    details = {
        "model": model_dir,
        "variants": variant_details,
        "configs": 2,
        "previews": sum(1 for v in variant_details.values() if v["preview"]),
    }
    return (entries, details), warnings


def build_pack_for_models(model_names, model_key_records, pack_kind):
    """Build entries + summary for one pack (stock or mods)."""
    entries = {PACK_MARKER_NAME: bw._marker_bytes(pack_kind)}
    models = []
    skipped = []
    warnings = []
    config_count = 0
    preview_count = 0
    for model_name in model_names:
        model_key = model_name.lower()
        all_model_records = [
            rec for rec in model_key_records.values()
            if rec["model_key"] == model_key
        ]
        if not all_model_records:
            skipped.append({
                "model": model_name,
                "reason": "no configs found in game or client zips",
            })
            continue
        built, model_warnings = build_model_entries(
            model_name, all_model_records, all_model_records
        )
        warnings.extend(model_warnings)
        if built is None:
            skipped.append({
                "model": model_name,
                "reason": "no valid .pc base config",
            })
            continue
        files, details = built
        collisions = sorted(set(entries) & set(files))
        if collisions:
            warnings.append(
                f"{model_name}: skipped duplicate output path(s): "
                + ", ".join(collisions[:3])
            )
            skipped.append({
                "model": model_name,
                "reason": "duplicate output path",
            })
            continue
        entries.update(files)
        models.append(details)
        config_count += details["configs"]
        preview_count += details["previews"]
    return {
        "entries": entries,
        "summary": {
            "models": models,
            "skipped": skipped,
            "warnings": warnings,
            "configs": config_count,
            "previews": preview_count,
            "model_count": len(models),
        },
    }


# ---------------------------------------------------------------------------
# Build / CLI
# ---------------------------------------------------------------------------

def _remove_stale_tuning_packs(out_dir, keep_names):
    keep_lower = {name.lower() for name in keep_names}
    try:
        names = sorted(os.listdir(out_dir))
    except OSError:
        return []
    removed = []
    for name in names:
        low = name.lower()
        if not (low.startswith(TUNING_ZIP_PREFIX) and low.endswith(".zip")):
            continue
        if low in keep_lower:
            continue
        path = os.path.join(out_dir, name)
        if not os.path.isfile(path):
            continue
        os.remove(path)
        removed.append(path)
    return removed


def build_tuning_packs(game_dir, out_dir, client_dir=None, stock_models=None,
                       mod_models=None, dry_run=False):
    """Build tuning stock/mods packs; return a summary dict."""
    if stock_models is None:
        stock_models = list(DEFAULT_STOCK_MODELS)
    if mod_models is None:
        mod_models = list(DEFAULT_MOD_MODELS)
    if isinstance(stock_models, str):
        stock_models = parse_models_arg([stock_models], "--stock-models")
    if isinstance(mod_models, str):
        mod_models = parse_models_arg([mod_models], "--mod-models")
    stock_models = _dedupe_models(stock_models)
    mod_models = _dedupe_models(mod_models)
    if not stock_models and not mod_models:
        raise BuildError("model lists are empty")
    if not out_dir:
        raise BuildError("--out-dir is required")

    game_vehicles_dir = bw.resolve_vehicles_dir(game_dir)
    stock_lower = {m.lower() for m in stock_models}
    stock_records, mod_records = scan_vehicle_configs(
        game_vehicles_dir, client_dir, stock_lower
    )

    # A model requested in both lists is emitted once (stock pack wins).
    stock_lower_set = {m.lower() for m in stock_models}
    mod_models = [m for m in mod_models if m.lower() not in stock_lower_set]

    stock_pack = build_pack_for_models(
        stock_models, stock_records, "stock"
    )
    mods_pack = build_pack_for_models(
        mod_models, mod_records, "mods"
    )
    stock_bytes = bw._zip_bytes(stock_pack["entries"])
    mods_bytes = bw._zip_bytes(mods_pack["entries"])

    stock_zip = os.path.join(out_dir, STOCK_PACK_NAME)
    mods_zip = os.path.join(out_dir, MODS_PACK_NAME)
    removed = []
    if not dry_run:
        os.makedirs(out_dir, exist_ok=True)
        bw._write_bytes_atomic(stock_zip, stock_bytes)
        bw._write_bytes_atomic(mods_zip, mods_bytes)
        removed = _remove_stale_tuning_packs(
            out_dir, [STOCK_PACK_NAME, MODS_PACK_NAME]
        )

    stock_summary = stock_pack["summary"]
    mods_summary = mods_pack["summary"]
    return {
        "stock_zip": stock_zip,
        "mods_zip": mods_zip,
        "stock": stock_summary,
        "mods": mods_summary,
        "stock_configs": stock_summary["configs"],
        "mod_configs": mods_summary["configs"],
        "configs": stock_summary["configs"] + mods_summary["configs"],
        "stock_models": [m["model"] for m in stock_summary["models"]],
        "mod_models": [m["model"] for m in mods_summary["models"]],
        "previews": stock_summary["previews"] + mods_summary["previews"],
        "stock_zip_bytes": len(stock_bytes),
        "mods_zip_bytes": len(mods_bytes),
        "removed_stale": removed,
        "skipped_models": (
            [dict(item, pack="stock") for item in stock_summary["skipped"]]
            + [dict(item, pack="mods") for item in mods_summary["skipped"]]
        ),
        "warnings": stock_summary["warnings"] + mods_summary["warnings"],
        "dry_run": bool(dry_run),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=(
            "Build KunetskaTuningStock.zip and KunetskaTuningMods.zip with "
            "new GT/Race tuning configs for the server vehicle pool"
        )
    )
    parser.add_argument(
        "--game-dir", default=os.environ.get("BEAMNG_GAME_DIR", ""),
        help="BeamNG.drive root or its content folder (or BEAMNG_GAME_DIR)",
    )
    parser.add_argument(
        "--client-dir", default=None,
        help="BeamMP Resources/Client folder with active mod zips (optional)",
    )
    parser.add_argument(
        "--out-dir", required=True,
        help="Folder for KunetskaTuningStock.zip and KunetskaTuningMods.zip",
    )
    parser.add_argument(
        "--stock-models", nargs="+", default=None,
        help="Comma/space separated stock model names (default: server pool)",
    )
    parser.add_argument(
        "--mod-models", nargs="+", default=None,
        help="Comma/space separated mod model names (default: server pool)",
    )
    parser.add_argument(
        "--pool-config", default=None,
        help="Optional pool_config.json with enabled_vanilla/enabled_mods "
             "when --stock-models/--mod-models are not passed",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Build in memory and print the summary without writing zips",
    )
    parser.add_argument(
        "--verbose", action="store_true",
        help="Print chosen bases/donors for every model",
    )
    args = parser.parse_args(argv)

    if not args.game_dir:
        parser.error("--game-dir is required (or set BEAMNG_GAME_DIR)")

    try:
        stock_models = parse_models_arg(args.stock_models, "--stock-models")
        mod_models = parse_models_arg(args.mod_models, "--mod-models")
        if args.pool_config:
            pool_stock, pool_mods = load_pool_config_models(args.pool_config)
            if args.stock_models is None:
                stock_models = pool_stock
            if args.mod_models is None:
                mod_models = pool_mods
        summary = build_tuning_packs(
            game_dir=args.game_dir,
            out_dir=args.out_dir,
            client_dir=args.client_dir,
            stock_models=stock_models,
            mod_models=mod_models,
            dry_run=args.dry_run,
        )
    except BuildError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    prefix = "dry-run: " if summary["dry_run"] else "wrote "
    stock = summary["stock"]
    mods = summary["mods"]
    print(
        f"{prefix}{summary['stock_zip']}: "
        f"{stock['model_count']} models, {stock['configs']} configs, "
        f"{stock['previews']} previews, {summary['stock_zip_bytes']} bytes"
    )
    print(
        f"{prefix}{summary['mods_zip']}: "
        f"{mods['model_count']} models, {mods['configs']} configs, "
        f"{mods['previews']} previews, {summary['mods_zip_bytes']} bytes"
    )
    print(
        f"total: {summary['configs']} configs, {summary['previews']} previews"
    )
    if args.verbose:
        for pack_name, pack in (("stock", stock), ("mods", mods)):
            for model in pack["models"]:
                variants = model["variants"]
                gt = variants["gt"]
                race = variants["race"]
                print(
                    f"  [{pack_name}] {model['model']}: "
                    f"gt={gt['base']} (donor {gt['donor']}, "
                    f"{len(gt['donor_changed_parts'])} parts) | "
                    f"race={race['base']} (donor {race['donor']}, "
                    f"{len(race['donor_changed_parts'])} parts)"
                )
    if summary["removed_stale"]:
        print(
            "removed stale: "
            + ", ".join(os.path.basename(p) for p in summary["removed_stale"])
        )
    for item in summary["skipped_models"]:
        print(
            f"warning: skipped {item['pack']} model {item['model']}: "
            f"{item['reason']}",
            file=sys.stderr,
        )
    for warning in summary["warnings"][:20]:
        print(f"warning: {warning}", file=sys.stderr)
    if len(summary["warnings"]) > 20:
        print(
            f"warning: ... and {len(summary['warnings']) - 20} more warning(s)",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
