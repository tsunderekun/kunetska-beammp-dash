#!/usr/bin/env python3
"""Build winter tyre config packs for BeamNG 0.41 / BeamMP.

The generator reads stock BeamNG vehicle packs and the active client mods,
then produces winter config packs:

* ``KunetskaWinterStock.zip`` - winter configs for stock models plus winter
  tyre part definitions under ``vehicles/common/...``;
* ``KunetskaWinterMod_<model>.zip`` - one separate config pack per non-stock
  (mod) model, containing only that model's winter configs and previews.

Each pack has a root ``ke_config_pack.json`` marker::

    {"schema": 1, "kind": "ke_config_pack", "target": "stock"}

Mod packs use ``"target": "mods"``.  After a successful build, obsolete
``KunetskaWinterMods.zip`` and ``KunetskaWinterMod_*.zip`` files from earlier
runs are removed from the output directory.

A winter config is written next to the original config as
``ke_winter_<config>.pc``.  Tire slots are detected by their jbeam part
definitions, so custom slot names like ``atv_tire_F`` work too, and their
values are rewritten to ``ke_winter_<original_part>``; the rest of the
``.pc`` text, including formatting, is kept byte-for-byte.  When the source
model has ``info_<config>.json``, it is copied unchanged as
``info_ke_winter_<config>.json`` for the dashboard power/transmission
filters.  When the source config has a preview image
(``<config>.jpg/.jpeg/.png/.webp``), it is copied as
``ke_winter_<config>.<ext>``, resized to at most 800x448 and given a black
snowflake badge in the top-right corner so winter configs are easy to tell
apart in the vehicle selector.  If a config has no exact preview, a nearby
preview from the same zip/model may be borrowed when the names share a clear
beginning (see ``choose_preview_fallback``).  Drawing the badge requires
Pillow (``pip install Pillow``).

Winter tyre parts are built by copying the original jbeam part under the new
name ``ke_winter_<original>``, prefixing its ``information.name`` with
``[Зима] `` so the parts selector distinguishes it from the stock tire, and
replacing the grip coefficients listed in
``WINTER_TIRE_COEFS`` below.  Missing old tyre parts listed in
``MISSING_TIRE_DONORS`` are cloned from a stock donor part with the config's
slotType.  Use ``--tire-overrides`` (inline JSON or a path
to a JSON file) to tweak one or all tyres for a single build, for example::

    {
      "*": {"frictionCoef": 1.50},
      "tire_F_165_70_13_standard": {"treadCoef": 1.0}
    }

The short form ``{"frictionCoef": 1.5}`` is treated as global overrides too.

Usage::

    python scripts/build_winter_packs.py \\
        --game-dir "D:/SteamLibrary/steamapps/common/BeamNG.drive" \\
        --client-dir "D:/BeamMP/Resources/Client" \\
        --out-dir plugins/client/winter
"""

import argparse
import ast
import hashlib
import json
import math
import os
import posixpath
import re
import sys
import tempfile
import zipfile
from pathlib import Path


# ---------------------------------------------------------------------------
# Tunables
# ---------------------------------------------------------------------------

WINTER_TIRE_COEFS = {
    "frictionCoef": 1.45,
    "slidingFrictionCoef": 1.35,
    "treadCoef": 0.95,
    "noLoadCoef": 1.35,
    "fullLoadCoef": 0.6,
    "softnessCoef": 0.75,
}

WINTER_PREFIX = "ke_winter_"
# Shown in the vehicle configurator's tire part selector; stock and winter
# parts otherwise copy the same information.name from the source jbeam.
WINTER_TIRE_NAME_TAG = "[Зима] "
STOCK_PACK_NAME = "KunetskaWinterStock.zip"
LEGACY_MODS_PACK_NAME = "KunetskaWinterMods.zip"
MOD_PACK_PREFIX = "KunetskaWinterMod_"
PACK_MARKER_NAME = "ke_config_pack.json"
PACK_SCHEMA = 1
PACK_KIND = "ke_config_pack"

PREVIEW_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")
PREVIEW_MAX_SIZE = (800, 448)
PREVIEW_JPEG_QUALITY = 85
_PREVIEW_FORMATS = {
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".png": "PNG",
    ".webp": "WEBP",
}
SNOWFLAKE_COLOR = (0, 0, 0, 255)

# Missing tire parts from old configs that reference tyres from inactive mods or
# retired names.  The donor part is cloned from BeamNG's common.zip and rewritten
# as ``ke_winter_<missing>`` with the slotType of the config slot.
MISSING_TIRE_DONORS = {
    "tire_F_135_13x5.5_maluch_sport": "tire_F_185_60_13_sport",
    "tire_R_135_13x5.5_maluch_sport": "tire_R_185_60_13_sport",
    "tire_F_DT_190_14_22_race": "tire_F_185_60_14_race",
    "tire_R_DT_190_14_22_race": "tire_R_185_60_14_race",
    "tire_F_DT_V_215_14_22_stretched": "tire_F_205_55_14_race",
    "tire_R_DT_V_215_14_22_stretched": "tire_R_205_55_14_race",
    "tire_F_165_70_14_standardthinww": "tire_F_165_70_14_standard_ww",
    "tire_R_165_70_14_standardthinww": "tire_R_165_70_14_standard_ww",
    "tire_R_255_40_18_race": "tire_R_255_40_18_sport",
}

# Client zips that must never be treated as vehicle content.  The winter
# packs themselves are skipped too so re-running the generator with its
# output directory feeding the client dir cannot double-prefix parts.
IGNORED_ZIP_NAMES = {"kunetskaevents.zip", "kunetskamusic.zip"}
IGNORED_ZIP_PREFIXES = ("kunetskawinter",)

REPO_ROOT = Path(__file__).resolve().parents[1]
DASHBOARD_APP = REPO_ROOT / "dashboard" / "events_api.py"


class BuildError(RuntimeError):
    """Raised when the input cannot be processed safely."""


# ---------------------------------------------------------------------------
# Tolerant text scanning (comments / trailing commas / missing commas)
# ---------------------------------------------------------------------------

def mask_comments(text):
    """Return ``text`` with // and /* */ comments replaced by spaces.

    String literals are left intact and the returned string always has the
    exact same length/offsets as the input.
    """
    out = list(text)
    i = 0
    n = len(text)
    in_str = False
    esc = False
    while i < n:
        c = text[i]
        if in_str:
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
            i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            out[i] = " "
            out[i + 1] = " "
            i += 2
            while i < n and text[i] not in "\r\n":
                out[i] = " "
                i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            out[i] = " "
            out[i + 1] = " "
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                if text[i] not in "\r\n":
                    out[i] = " "
                i += 1
            if i + 1 < n:
                out[i] = " "
                out[i + 1] = " "
                i += 2
            else:
                i = n
            continue
        i += 1
    return "".join(out)


def _skip_ws(text, i, end=None):
    if end is None:
        end = len(text)
    while i < end and (text[i].isspace() or text[i] == "\ufeff"):
        i += 1
    return i


def _skip_string(text, i, end):
    """Return index one past the closing quote of a string starting at i."""
    if i >= end or text[i] != '"':
        raise BuildError(f"expected string at offset {i}")
    i += 1
    while i < end:
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == '"':
            return i + 1
        i += 1
    raise BuildError("unterminated string literal")


def _decode_string(text, i, end):
    after = _skip_string(text, i, end)
    raw = text[i:after]
    try:
        return json.loads(raw), after
    except Exception as exc:
        raise BuildError(f"bad string literal at offset {i}: {exc}") from exc


def _find_matching(masked, open_idx, open_ch, close_ch):
    depth = 0
    i = open_idx
    n = len(masked)
    while i < n:
        c = masked[i]
        if c == '"':
            i = _skip_string(masked, i, n)
            continue
        if c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise BuildError(f"unbalanced {open_ch!r} starting at offset {open_idx}")


def _skip_value(masked, i, end):
    """Return one past the end of a value starting at i."""
    if i >= end:
        return i
    c = masked[i]
    if c == '"':
        return _skip_string(masked, i, end)
    if c == "{":
        return _find_matching(masked, i, "{", "}") + 1
    if c == "[":
        return _find_matching(masked, i, "[", "]") + 1
    j = i
    while j < end and masked[j] not in ",}]" and not masked[j].isspace():
        j += 1
    return j


def iterate_object_members(masked, open_idx, close_idx):
    """Yield (key, value_start, value_end) for direct members of an object.

    ``open_idx`` points at ``{`` and ``close_idx`` at its matching ``}``.
    The scanner tolerates trailing commas and missing commas between members
    (both occur in BeamNG jbeam files).
    """
    i = open_idx + 1
    end = close_idx
    while i < end:
        i = _skip_ws(masked, i, end)
        if i >= end:
            break
        if masked[i] == ",":
            i += 1
            continue
        if masked[i] != '"':
            # Ignore stray tokens rather than failing the whole archive scan.
            i += 1
            continue
        try:
            key, after_key = _decode_string(masked, i, end)
        except BuildError:
            i += 1
            continue
        j = _skip_ws(masked, after_key, end)
        if j < end and masked[j] == ":":
            j += 1
            j = _skip_ws(masked, j, end)
        else:
            i = after_key
            continue
        if j >= end:
            break
        value_start = j
        try:
            value_end = _skip_value(masked, j, end)
        except BuildError:
            break
        if value_end <= value_start:
            break
        yield key, value_start, value_end
        i = value_end


def _clean_tolerant_json(raw, context):
    """Strip comments/trailing commas outside strings and parse JSON."""
    if not isinstance(raw, str):
        raise BuildError(f"{context}: expected text input")
    masked = mask_comments(raw)
    out = []
    i = 0
    n = len(masked)
    in_str = False
    esc = False
    while i < n:
        c = masked[i]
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
        if c == ",":
            j = i + 1
            while j < n and masked[j].isspace():
                j += 1
            if j < n and masked[j] in "}]":
                i += 1
                continue
        out.append(c)
        i += 1
    cleaned = "".join(out).lstrip("\ufeff")
    try:
        return json.loads(cleaned)
    except Exception as exc:
        raise BuildError(f"{context}: cannot parse JSON: {exc}") from exc


def _root_object_span(masked, context):
    start = _skip_ws(masked, 0)
    if start >= len(masked) or masked[start] != "{":
        raise BuildError(f"{context}: expected a top-level JSON object")
    end = _find_matching(masked, start, "{", "}")
    return start, end


# ---------------------------------------------------------------------------
# .pc handling
# ---------------------------------------------------------------------------

def _locate_pc_parts(text, context):
    """Return (masked, container_open_idx, container_close_idx) for a .pc.

    Modern configs wrap part slots in a top-level ``"parts"`` object.  Older
    stock configs (for example some Gavril D-Series configs) are a flat map
    of part slots at the root; both layouts are supported.
    """
    masked = mask_comments(text)
    try:
        open_idx, close_idx = _root_object_span(masked, context)
    except BuildError as exc:
        raise BuildError(f"{context}: {exc}") from exc
    found_parts = False
    for key, value_start, value_end in iterate_object_members(
        masked, open_idx, close_idx
    ):
        if key == "parts":
            found_parts = True
            if value_start >= len(masked) or masked[value_start] != "{":
                raise BuildError(f"{context}: .pc 'parts' is not an object")
            return masked, value_start, value_end - 1
    if found_parts:
        raise BuildError(f"{context}: cannot locate .pc 'parts' object")
    # Legacy flat config: root members are part slots.
    return masked, open_idx, close_idx


def collect_pc_slots(text, context="config.pc"):
    """Return [(slot, value, value_start, value_end), ...] for all string slots.

    Non-string entries are skipped, except that legacy ``tire_*`` slots are
    still validated strictly so broken configs fail loudly.
    """
    masked, parts_open, parts_close = _locate_pc_parts(text, context)
    slots = []
    for key, value_start, value_end in iterate_object_members(
        masked, parts_open, parts_close
    ):
        raw_value = text[value_start:value_end]
        if not raw_value.startswith('"'):
            if key.startswith("tire_"):
                raise BuildError(
                    f"{context}: tire slot {key!r} is not a string literal"
                )
            continue
        try:
            value = json.loads(raw_value)
        except Exception as exc:
            if key.startswith("tire_"):
                raise BuildError(
                    f"{context}: cannot parse tire slot {key!r}: {exc}"
                ) from exc
            continue
        if not isinstance(value, str):
            if key.startswith("tire_"):
                raise BuildError(f"{context}: tire slot {key!r} is not a string")
            continue
        slots.append((key, value, value_start, value_end))
    return slots


def _collect_pc_tire_slots(text, context):
    """Backward-compatible helper: only slots whose key starts with tire_."""
    return [
        entry for entry in collect_pc_slots(text, context)
        if entry[0].startswith("tire_")
    ]


def inject_pc_slots(text, context, additions):
    """Append explicit part slots to a .pc ``parts``/root object.

    ``additions`` is an iterable of (slot_name, value) pairs.  Existing slots
    are never overwritten; the rest of the file text is preserved.  Returns
    (new_text, inserted_items).
    """
    items = []
    seen = set()
    if additions:
        existing = {slot for slot, _v, _s, _e in collect_pc_slots(text, context)}
        for slot, value in additions:
            if not slot or not value:
                continue
            if slot in existing or slot in seen:
                continue
            seen.add(slot)
            items.append((slot, value))
    if not items:
        return text, []

    masked, _parts_open, parts_close = _locate_pc_parts(text, context)
    before = masked[:parts_close]
    j = len(before) - 1
    while j >= 0 and before[j].isspace():
        j -= 1
    last_char = before[j] if j >= 0 else "{"

    line_start = text.rfind("\n", 0, parts_close)
    closing_indent = ""
    if line_start != -1:
        candidate = text[line_start + 1:parts_close]
        if not candidate.strip():
            closing_indent = candidate
    indent = closing_indent + "  " if closing_indent else "  "
    body = ",\n".join(
        f'{indent}"{slot}": {json.dumps(value, ensure_ascii=False)}'
        for slot, value in items
    )
    prefix = "" if last_char in ("{", ",") else ","
    trailing = text[j + 1:parts_close] if j >= 0 else ""
    if not trailing.strip():
        # No trailing comment: splice cleanly after the last token and keep
        # the original closing-brace indentation.
        new_text = (
            text[:j + 1] + prefix + "\n" + body + trailing
            + text[parts_close:]
        )
    else:
        insertion = prefix + "\n" + body + "\n"
        new_text = text[:parts_close] + insertion + text[parts_close:]
    check = {
        slot: value for slot, value, _s, _e
        in collect_pc_slots(new_text, context + " (after slot injection)")
    }
    for slot, value in items:
        if check.get(slot) != value:
            raise BuildError(
                f"{context}: failed to inject nested tire slot {slot!r}"
            )
    return new_text, items


def transform_pc(text, context="config.pc", tire_parts=None):
    """Return (new_text, [(slot, original_part), ...]) for one .pc file.

    When ``tire_parts`` is given (a collection of original tire part names
    resolved from jbeam definitions), every slot whose value is one of those
    parts is rewritten to ``ke_winter_<part>``.  When it is omitted the legacy
    fallback only follows slot keys starting with ``tire_``.

    The text outside the rewritten value strings is preserved exactly.
    BeamNG's .pc loader is lenient (comments, trailing commas and even missing
    commas in unrelated blocks like ``vars``), so the file is scanned
    structurally instead of parsed as strict JSON.
    """
    slots = collect_pc_slots(text, context)
    if tire_parts is None:
        tire_set = None
    elif isinstance(tire_parts, (set, frozenset, dict)):
        tire_set = set(tire_parts)
    else:
        tire_set = set(tire_parts)

    expected = {}
    edits = []
    refs = []
    for slot, original, value_start, value_end in slots:
        if not original:
            continue
        if tire_set is None:
            is_tire = slot.startswith("tire_")
        else:
            is_tire = (original in tire_set
                       or original.startswith(WINTER_PREFIX))
        if not is_tire:
            continue
        if original.startswith(WINTER_PREFIX):
            new_value = original
            expected[slot] = original
        else:
            new_value = WINTER_PREFIX + original
            expected[slot] = new_value
            refs.append((slot, original))
            edits.append(
                (value_start, value_end,
                 json.dumps(new_value, ensure_ascii=False))
            )

    # Apply edits from the end so earlier offsets stay valid.
    new_text = text
    for start, end, replacement in sorted(edits, key=lambda e: e[0], reverse=True):
        new_text = new_text[:start] + replacement + new_text[end:]

    # Sanity check: the rewritten file must still expose the expected tire
    # references.  Never hand back a silently broken config.
    check_slots = {
        slot: value for slot, value, _s, _e
        in collect_pc_slots(new_text, context + " (after rewrite)")
    }
    for slot, value in expected.items():
        if check_slots.get(slot) != value:
            raise BuildError(
                f"{context}: tire slot {slot!r} rewrite mismatch "
                f"({check_slots.get(slot)!r} != {value!r})"
            )
    return new_text, refs


# ---------------------------------------------------------------------------
# jbeam handling
# ---------------------------------------------------------------------------

def extract_jbeam_parts(text, wanted=None):
    """Yield (part_name, block_text) for top-level jbeam part objects.

    ``block_text`` is the exact ``{...}`` slice from the source, so slot types
    and meshes stay untouched.  Comments and multiple parts per file are
    supported.  If ``wanted`` is given, only those part names are returned.
    """
    masked = mask_comments(text)
    n = len(masked)
    i = _skip_ws(masked, 0)
    while i < n and masked[i] == ",":
        i = _skip_ws(masked, i + 1)
    if i >= n:
        return
    while i < n:
        if masked[i] != "{":
            raise BuildError(
                f"unexpected character {masked[i]!r} at top level (offset {i})"
            )
        end = _find_matching(masked, i, "{", "}")
        for key, value_start, value_end in iterate_object_members(
            masked, i, end
        ):
            if wanted is not None and key not in wanted:
                continue
            if value_start < len(masked) and masked[value_start] == "{":
                yield key, text[value_start:value_end]
        i = _skip_ws(masked, end + 1)
        # BeamNG tolerates stray/trailing commas between root objects.
        while i < n and masked[i] == ",":
            i = _skip_ws(masked, i + 1)


_NUM_RE = r"-?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?"
_COEF_SCAN_RE = re.compile(
    r'"(?:' + "|".join(WINTER_TIRE_COEFS) + r')"\s*:\s*(' + _NUM_RE + r")"
)


_TIRE_COEF_VALUE_RES = {
    key: re.compile(
        r'"' + re.escape(key) + r'"\s*:\s*(' + _NUM_RE + r")"
    )
    for key in WINTER_TIRE_COEFS
}
_SLOT_TYPE_RE = re.compile(r'"slotType"\s*:\s*"([^"]*)"')
_PRESSURE_WHEELS_RE = re.compile(r'"pressureWheels"\s*:')


def _has_tire_word(value):
    """True when a part name, slotType or slot key clearly refers to a tire.

    Spare-tire props/covers are excluded: they are not rolling tires and often
    carry unrelated node frictionCoef values.
    """
    if not value:
        return False
    low = str(value).lower()
    low = low.replace("sparetire", "").replace("spare_tire", "")
    low = low.replace("sparetyre", "").replace("spare_tyre", "")
    return "tire" in low or "tyre" in low


def numeric_tire_coefficients(block):
    """Return {coefficient: float} for numeric tire grip coefficients."""
    masked = mask_comments(block)
    out = {}
    for key, regex in _TIRE_COEF_VALUE_RES.items():
        match = regex.search(masked)
        if not match:
            continue
        try:
            out[key] = float(match.group(1))
        except ValueError:
            continue
    return out


def is_tire_part_block(part_name, block, slot_names=None):
    """Classify a jbeam part block as a tire part.

    Real BeamNG tires carry numeric ``frictionCoef`` + ``slidingFrictionCoef``
    (plus tread/load/softness coefficients).  Non-tire bodies/suspensions also
    have a lone numeric ``frictionCoef`` in their node/beam arrays, and
    ``*_wheeldata_*`` parts have a pressureWheels block with empty friction
    placeholders, so a single frictionCoef or a "wheel" name is not enough.
    """
    masked = mask_comments(block)
    numeric = {}
    for key, regex in _TIRE_COEF_VALUE_RES.items():
        match = regex.search(masked)
        if match:
            try:
                numeric[key] = float(match.group(1))
            except ValueError:
                pass
    has_friction = "frictionCoef" in numeric
    has_sliding = "slidingFrictionCoef" in numeric
    if has_friction and has_sliding:
        return True

    slot_type_match = _SLOT_TYPE_RE.search(masked)
    slot_type = slot_type_match.group(1) if slot_type_match else ""
    identity = (_has_tire_word(part_name) or _has_tire_word(slot_type)
                or any(_has_tire_word(name) for name in (slot_names or ())))
    if not identity:
        return False
    if len(numeric) >= 2:
        return True
    if numeric and _PRESSURE_WHEELS_RE.search(masked):
        return True
    return False


def _split_array_elements(masked, open_idx, close_idx):
    """Yield (start, end) spans of direct elements of a jbeam array."""
    i = _skip_ws(masked, open_idx + 1, close_idx)
    while i < close_idx:
        if masked[i] == ",":
            i = _skip_ws(masked, i + 1, close_idx)
            continue
        start = i
        try:
            end = _skip_value(masked, i, close_idx)
        except BuildError:
            break
        if end <= start:
            break
        yield start, end
        i = _skip_ws(masked, end, close_idx)


def _parse_jbeam_literal_value(text, masked, start, end):
    if start >= end:
        return None
    char = masked[start]
    if char == '"':
        try:
            return _decode_string(masked, start, end)[0]
        except BuildError:
            return None
    if char == "[":
        try:
            close = _find_matching(masked, start, "[", "]")
        except BuildError:
            return None
        return [
            _parse_jbeam_literal_value(text, masked, s, e)
            for s, e in _split_array_elements(masked, start, close)
        ]
    if char == "{":
        return None
    raw = text[start:end].strip()
    low = raw.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low == "null":
        return None
    try:
        return json.loads(raw)
    except Exception:
        return raw


def extract_nested_tire_slots(block):
    """Return [(nested_slot_name, default_tire_part), ...] from a jbeam part.

    Supports both ``slots`` rows (``["type","default","description"]``) and
    ``slots2`` rows (``["name","allowTypes","denyTypes","default",...]``).
    Only nested slots that look like tires (name or default part) are
    returned; spare-tire props are ignored by ``_has_tire_word``.
    """
    if '"slots' not in block:
        return []
    masked = mask_comments(block)
    try:
        start = _skip_ws(masked, 0)
        if start >= len(masked) or masked[start] != "{":
            return []
        end = _find_matching(masked, start, "{", "}")
    except BuildError:
        return []

    result = []
    seen = set()
    for key, value_start, value_end in iterate_object_members(
        masked, start, end
    ):
        if key not in ("slots", "slots2"):
            continue
        if masked[value_start] != "[":
            continue
        try:
            value_close = _find_matching(masked, value_start, "[", "]")
        except BuildError:
            continue
        rows = []
        for row_start, row_end in _split_array_elements(
            masked, value_start, value_close
        ):
            if masked[row_start] != "[":
                continue
            try:
                row_close = _find_matching(masked, row_start, "[", "]")
            except BuildError:
                continue
            row = [
                _parse_jbeam_literal_value(block, masked, s, e)
                for s, e in _split_array_elements(masked, row_start, row_close)
            ]
            rows.append(row)

        default_idx = None
        for row_index, row in enumerate(rows):
            if not row:
                continue
            first = row[0]
            if (row_index == 0 and isinstance(first, str)
                    and first.strip().lower() in ("name", "type")):
                for col_index, col in enumerate(row):
                    if (isinstance(col, str)
                            and col.strip().lower() == "default"):
                        default_idx = col_index
                        break
                continue
            if default_idx is None:
                if len(row) >= 4 and isinstance(row[1], list):
                    default_idx = 3
                else:
                    default_idx = 1
            if not isinstance(first, str) or not first.strip():
                continue
            if len(row) <= default_idx:
                continue
            default_part = row[default_idx]
            if not isinstance(default_part, str) or not default_part.strip():
                continue
            if default_part.strip().lower() in ("none", "null"):
                continue
            if not (_has_tire_word(first) or _has_tire_word(default_part)):
                continue
            item = (first, default_part)
            if item not in seen:
                seen.add(item)
                result.append(item)
    return result


def _format_number(value):
    return "%.10g" % float(value)


def mark_winter_tire_name(block, tag=WINTER_TIRE_NAME_TAG):
    """Prefix the top-level ``information.name`` of a jbeam part with ``tag``.

    The in-game parts selector shows ``information.name``; copied winter parts
    kept the stock label, so players could not tell stock and winter tires
    apart.  Only the first ``name`` inside the part's ``information`` object is
    touched; comments and formatting stay intact.  Already-tagged blocks are
    returned unchanged.
    """
    masked = mask_comments(block)
    try:
        open_idx, close_idx = _root_object_span(masked, "tire part")
    except BuildError:
        return block
    info_open = info_close = None
    for key, value_start, value_end in iterate_object_members(
            masked, open_idx, close_idx):
        if key == "information" and value_start < len(masked) and masked[value_start] == "{":
            info_open = value_start
            info_close = _find_matching(masked, value_start, "{", "}")
            break
    if info_open is None:
        return block
    for key, value_start, value_end in iterate_object_members(
            masked, info_open, info_close):
        if key != "name" or value_start >= len(masked):
            continue
        raw_name = block[value_start:value_end]
        if tag in raw_name:
            return block
        if masked[value_start] == '"':
            try:
                old_name, _after = _decode_string(
                    masked, value_start, value_end)
            except BuildError:
                return block
            replacement = json.dumps(tag + str(old_name), ensure_ascii=False)
        elif masked[value_start] == "{":
            # BeamNG 0.41 stores localized part names as {"txt": key, "ctx": {...}}.
            # Wrap the original object in the generic tire name template
            # ("{{ size }} {{ type }}") and put the tag into the untranslated
            # size slot, so the original localized name is still rendered after it.
            try:
                old_name = _clean_tolerant_json(raw_name, "tire name")
            except BuildError:
                return block
            if not isinstance(old_name, dict):
                return block
            replacement = json.dumps({
                "txt": "ui.vehicleconfig.generic.tireName",
                "ctx": {"size": tag, "type": old_name},
            }, ensure_ascii=False)
        else:
            return block
        return block[:value_start] + replacement + block[value_end:]
    return block


def replace_tire_coefficients(block, coefficients):
    """Replace grip coefficient numbers inside one jbeam part block.

    Returns (new_block, replaced_count).  Only real (non-comment) keys are
    touched.
    """
    masked = mask_comments(block)
    edits = []
    coef_keys = set(coefficients)
    for match in _COEF_SCAN_RE.finditer(masked):
        # Recover the key by parsing back the text before the colon.
        head = masked[match.start():match.end()]
        key = head[1:head.index('"', 1)]
        if key not in coef_keys:
            continue
        value_start, value_end = match.span(1)
        edits.append(
            (value_start, value_end, _format_number(coefficients[key]))
        )
    if not edits:
        return block, 0
    new_block = block
    for start, end, replacement in sorted(edits, key=lambda e: e[0], reverse=True):
        new_block = new_block[:start] + replacement + new_block[end:]
    return new_block, len(edits)


def winter_jbeam_pack_path(source_path):
    """Map an original jbeam path to its path inside the stock pack."""
    norm = source_path.replace("\\", "/").lstrip("/")
    if norm.lower().startswith("vehicles/common/"):
        dirname, filename = posixpath.split(norm)
        return posixpath.join(dirname, WINTER_PREFIX + filename)
    safe = norm.replace(":", "_").replace(" ", "_").replace("/", "__")
    return "vehicles/common/ke_winter_tires/" + WINTER_PREFIX + safe


def _path_collision_suffix(owner):
    """Return a deterministic 8-hex suffix for a colliding jbeam path owner."""
    return hashlib.sha1(repr(owner).encode("utf-8")).hexdigest()[:8]


# ---------------------------------------------------------------------------
# Inputs and archive scanning
# ---------------------------------------------------------------------------

def resolve_vehicles_dir(game_dir):
    """Accept the BeamNG.drive root or its content folder."""
    if not game_dir:
        raise BuildError("--game-dir is required")
    candidates = [
        os.path.join(game_dir, "vehicles"),
        os.path.join(game_dir, "content", "vehicles"),
    ]
    for path in candidates:
        if os.path.isdir(path):
            return path
    raise BuildError(
        f"not a BeamNG install: no vehicles folder under {game_dir!r}"
    )


def load_default_stock_models(app_py=None):
    """Read ROULETTE_VANILLA_CARS from dashboard/events_api.py without importing it."""
    path = Path(app_py) if app_py else DASHBOARD_APP
    try:
        source = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise BuildError(f"cannot read {path}: {exc}") from exc
    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError as exc:
        raise BuildError(f"cannot parse {path}: {exc}") from exc
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        names = [t.id for t in node.targets if isinstance(t, ast.Name)]
        if "ROULETTE_VANILLA_CARS" not in names:
            continue
        try:
            cars = ast.literal_eval(node.value)
        except Exception as exc:
            raise BuildError(
                f"{path}: ROULETTE_VANILLA_CARS is not a literal: {exc}"
            ) from exc
        models = []
        for car in cars:
            if isinstance(car, dict) and isinstance(car.get("model"), str):
                model = car["model"]
                if model and model not in models:
                    models.append(model)
        if not models:
            raise BuildError(f"{path}: ROULETTE_VANILLA_CARS has no models")
        return models
    raise BuildError(f"{path}: ROULETTE_VANILLA_CARS not found")


def _list_zips(directory):
    if not directory or not os.path.isdir(directory):
        return []
    names = []
    for name in os.listdir(directory):
        if not name.lower().endswith(".zip"):
            continue
        if not os.path.isfile(os.path.join(directory, name)):
            continue
        names.append(name)
    return sorted(names, key=lambda s: (s.lower(), s))


def is_ignored_client_zip(name):
    low = name.lower()
    if low in IGNORED_ZIP_NAMES:
        return True
    return any(low.startswith(prefix) for prefix in IGNORED_ZIP_PREFIXES)


_MODEL_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]")


def sanitize_model_name(model):
    """Return a filesystem-safe model token for per-model pack names."""
    safe = _MODEL_SAFE_RE.sub("_", str(model or ""))
    return safe or "model"


def mod_pack_name(model):
    """Return the per-model winter pack filename for ``model``."""
    return MOD_PACK_PREFIX + sanitize_model_name(model) + ".zip"


def assign_mod_pack_names(model_names):
    """Return {model: unique pack filename} in deterministic order.

    Models whose sanitized names collide get a ``_2``/``_3``/... suffix.
    """
    result = {}
    used = set()
    for model in sorted(set(model_names), key=lambda name: (name.lower(), name)):
        base = sanitize_model_name(model)
        candidate = base
        index = 1
        while candidate.lower() in used:
            index += 1
            candidate = f"{base}_{index}"
        used.add(candidate.lower())
        result[model] = MOD_PACK_PREFIX + candidate + ".zip"
    return result


def load_tire_overrides_arg(value):
    """Load --tire-overrides from a JSON string or a path to a JSON file."""
    if value is None:
        return {}
    if not isinstance(value, str):
        raise BuildError("--tire-overrides must be a JSON string or file path")
    raw = value.strip()
    if not raw:
        return {}
    if os.path.isfile(value):
        try:
            raw = Path(value).read_text(encoding="utf-8")
        except OSError as exc:
            raise BuildError(f"cannot read {value}: {exc}") from exc
    try:
        data = json.loads(raw)
    except Exception as exc:
        raise BuildError(f"--tire-overrides: invalid JSON: {exc}") from exc
    return normalize_tire_overrides(data)


def _clean_coef_map(data, where):
    if not isinstance(data, dict):
        raise BuildError(f"{where}: expected an object of coefficients")
    out = {}
    for key, value in data.items():
        if key not in WINTER_TIRE_COEFS:
            raise BuildError(
                f"{where}: unknown tire coefficient {key!r}; "
                f"known: {', '.join(WINTER_TIRE_COEFS)}"
            )
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise BuildError(f"{where}: {key} must be a number")
        number = float(value)
        if not math.isfinite(number):
            raise BuildError(f"{where}: {key} must be finite")
        out[key] = number
    return out


def normalize_tire_overrides(raw):
    """Normalize override payload into {selector: {coef: value}}.

    ``selector`` is ``*`` for global overrides or the original part name
    (``ke_winter_`` prefix is accepted and stripped).
    """
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise BuildError("tire overrides must be a JSON object")
    if not raw:
        return {}

    # Short form: {"frictionCoef": 1.5, ...}
    if all(k in WINTER_TIRE_COEFS for k in raw):
        return {"*": _clean_coef_map(raw, "tire overrides")}

    result = {}
    for raw_key, value in raw.items():
        if raw_key in ("default", "*"):
            result["*"] = _clean_coef_map(value, "tire overrides default")
            continue
        if raw_key == "parts":
            parts = normalize_tire_overrides(value)
            for key, coefs in parts.items():
                result[key] = dict(result.get(key, {}), **coefs)
            continue
        key = raw_key
        if key.startswith(WINTER_PREFIX):
            key = key[len(WINTER_PREFIX):]
        coefs = _clean_coef_map(value, f"tire override {raw_key!r}")
        result.setdefault(key, {}).update(coefs)
    return result


def _preview_name_tokens(name):
    return [token for token in re.split(r"[ _]+", str(name).lower()) if token]


def _common_prefix_length(left, right):
    limit = min(len(left), len(right))
    index = 0
    while index < limit and left[index] == right[index]:
        index += 1
    return index


def choose_preview_fallback(config_name, candidates):
    """Pick the nearest preview image for a config without an exact preview.

    ``candidates`` are ``(filename, stem, ext, rank, entry)`` tuples from the
    same archive and model.  A candidate must share at least two tokens and a
    4-character prefix with the config name.  Preference order: more matching
    leading tokens, a ``stock`` word in the image name, smaller length
    difference, then deterministic filename/extension order.
    """
    config_low = str(config_name).lower()
    config_tokens = _preview_name_tokens(config_name)
    config_token_set = set(config_tokens)
    best = None
    best_key = None
    for candidate in candidates:
        filename, stem, ext, rank, entry = candidate
        stem_low = stem.lower()
        stem_tokens = _preview_name_tokens(stem)
        common_tokens = config_token_set & set(stem_tokens)
        if len(common_tokens) < 2:
            continue
        if _common_prefix_length(config_low, stem_low) < 4:
            continue
        leading = 0
        for left, right in zip(config_tokens, stem_tokens):
            if left != right:
                break
            leading += 1
        stock_bonus = 1 if "stock" in stem_tokens else 0
        length_diff = abs(len(config_low) - len(stem_low))
        key = (-leading, -stock_bonus, length_diff, stem_low, rank, entry)
        if best_key is None or key < best_key:
            best_key = key
            best = candidate
    return best


def _scan_config_zip(zip_path, label, is_client, stock_lower,
                     stock_records, mod_records, preview_fallbacks=None):
    """Read .pc/.json info/preview entries from one zip and merge records."""
    previews = {}
    try:
        with zipfile.ZipFile(zip_path, "r") as z:
            names = z.namelist()
            pc_entries = []
            info_entries = []
            preview_entries = []
            for name in names:
                if not name or name.endswith("/"):
                    continue
                parts = name.split("/")
                if len(parts) != 3 or parts[0].lower() != "vehicles":
                    continue
                model, filename = parts[1], parts[2]
                if not model or model.lower() == "common":
                    continue
                if filename.startswith("."):
                    continue
                is_stock = model.lower() in stock_lower
                if not is_client and not is_stock:
                    continue
                low = filename.lower()
                if low.endswith(".pc"):
                    pc_entries.append((model, filename, name))
                elif (low.startswith("info_") and low.endswith(".json")
                      and len(filename) > len("info_.json")):
                    info_entries.append((model, filename, name))
                elif low.endswith(PREVIEW_EXTENSIONS):
                    preview_entries.append((model, filename, name))

            zip_config_keys = []
            for model, filename, entry in sorted(pc_entries):
                config = filename[:-3]
                if config.startswith(".") or config.lower().startswith(WINTER_PREFIX):
                    continue
                try:
                    text = z.read(entry).decode("utf-8")
                except UnicodeDecodeError as exc:
                    raise BuildError(
                        f"{zip_path}!{entry}: not valid UTF-8: {exc}"
                    ) from exc
                target = (stock_records if model.lower() in stock_lower
                          else mod_records)
                key = (model.lower(), config)
                zip_config_keys.append((model.lower(), config.lower()))
                rec = target.get(key)
                source = f"{label}:{entry}"
                if rec is None:
                    target[key] = {
                        "model_key": model.lower(),
                        "model_dir": model,
                        "config": config,
                        "pc_text": text,
                        "source": source,
                        "info": None,
                        "preview": None,
                        "preview_ext": None,
                    }
                else:
                    rec["model_dir"] = model
                    rec["pc_text"] = text
                    rec["source"] = source

            for model, filename, entry in sorted(info_entries):
                info_key = filename[len("info_"):-len(".json")]
                target = (stock_records if model.lower() in stock_lower
                          else mod_records)
                matches = [
                    rec for (model_key, _cfg), rec in target.items()
                    if model_key == model.lower()
                    and rec["config"].lower() == info_key.lower()
                ]
                if not matches:
                    continue
                data = z.read(entry)
                for rec in matches:
                    rec["info"] = data

            # Previews are <config>.<jpg|jpeg|png|webp> beside the config.
            # Match them case-insensitively against known config records; a
            # client zip may also override the preview of a stock config.
            if preview_entries:
                index = {}
                for target in (stock_records, mod_records):
                    for rec in target.values():
                        index[(rec["model_key"], rec["config"].lower())] = rec
                model_previews = {}
                for model, filename, entry in preview_entries:
                    stem, ext = os.path.splitext(filename)
                    ext = ext.lower()
                    try:
                        rank = PREVIEW_EXTENSIONS.index(ext)
                    except ValueError:
                        continue
                    model_previews.setdefault(model.lower(), []).append(
                        (filename, stem, ext, rank, entry)
                    )
                best = {}
                for model, filename, entry in preview_entries:
                    stem, ext = os.path.splitext(filename)
                    key = (model.lower(), stem.lower())
                    if key not in index:
                        continue
                    ext = ext.lower()
                    try:
                        rank = PREVIEW_EXTENSIONS.index(ext)
                    except ValueError:
                        continue
                    prev = best.get(key)
                    if prev is None or (rank, entry) < (prev[0], prev[1]):
                        best[key] = (rank, entry, ext)
                for key, (_rank, entry, ext) in sorted(best.items()):
                    previews[key] = z.read(entry)
                    rec = index[key]
                    rec["preview"] = previews[key]
                    rec["preview_ext"] = ext
                # Configs without an exact <config>.<ext> preview can borrow
                # the nearest preview from the same zip/model when names share
                # a clear beginning (see choose_preview_fallback).
                for pc_key in sorted(set(zip_config_keys)):
                    rec = index.get(pc_key)
                    if rec is None or rec.get("preview") is not None:
                        continue
                    pick = choose_preview_fallback(
                        rec["config"], model_previews.get(pc_key[0], ())
                    )
                    if pick is None:
                        continue
                    filename, _stem, ext, _rank, entry = pick
                    data = z.read(entry)
                    previews[pc_key] = data
                    rec["preview"] = data
                    rec["preview_ext"] = ext
                    if preview_fallbacks is not None:
                        preview_fallbacks.append({
                            "model_key": rec["model_key"],
                            "model": rec["model_dir"],
                            "config": rec["config"],
                            "preview": filename,
                            "source": f"{label}:{entry}",
                        })
    except zipfile.BadZipFile as exc:
        raise BuildError(f"{zip_path}: not a valid zip: {exc}") from exc


def _archive_order(game_vehicles_dir, client_dir, contributing_game_zips):
    archives = []
    if client_dir and os.path.isdir(client_dir):
        for name in _list_zips(client_dir):
            if is_ignored_client_zip(name):
                continue
            archives.append(os.path.join(client_dir, name))
    if os.path.isdir(game_vehicles_dir):
        names = _list_zips(game_vehicles_dir)
        common = [os.path.join(game_vehicles_dir, n)
                  for n in names if n.lower() == "common.zip"]
        archives.extend(common)
        for path in sorted(contributing_game_zips,
                           key=lambda p: (os.path.basename(p).lower(), p)):
            if path.lower().endswith("common.zip"):
                continue
            if path not in archives:
                archives.append(path)
        # Fallback for mod configs that reference a tire part shipped by a
        # stock model outside the curated list.  Only reached if a needed part
        # is still unresolved after the main archives.
        for name in names:
            if name.lower() == "common.zip" or is_ignored_client_zip(name):
                continue
            path = os.path.join(game_vehicles_dir, name)
            if path not in archives:
                archives.append(path)
    return archives


class TireDefinition:
    __slots__ = ("name", "block", "source_path", "archive")

    def __init__(self, name, block, source_path, archive):
        self.name = name
        self.block = block
        self.source_path = source_path
        self.archive = archive


_QUOTED_TOKEN_RE = re.compile(r'"([^"\\\r\n]{1,160})"')


def _text_mentions_any_part(text, unresolved):
    """Fast pre-check: does the jbeam text contain any pending part name?"""
    for match in _QUOTED_TOKEN_RE.finditer(text):
        if match.group(1) in unresolved:
            return True
    return False


def resolve_tire_parts(candidates, archives, references=None):
    """Resolve referenced part names and return a 4-tuple.

    Returns ``(tire_definitions, unresolved, nested_tire_slots, parse_errors)``.
    Every referenced part name is looked up in the jbeam archives (client
    mods, common.zip, contributing stock zips, then the rest of the stock
    packs).  Definitions are classified as tire parts by block content and
    part/slot identity; non-tire parts with nested tire slots (wheel parts)
    are recorded in ``nested_tire_slots``.  Unrelated or malformed jbeam files
    are skipped instead of aborting the whole build.
    """
    unresolved = set(candidates)
    found = {}
    nested_slots = {}
    parse_errors = []
    if not unresolved:
        return found, unresolved, nested_slots, parse_errors
    for archive in archives:
        if not unresolved:
            break
        if not os.path.isfile(archive):
            continue
        try:
            with zipfile.ZipFile(archive, "r") as z:
                for info in z.infolist():
                    if info.is_dir() or not info.filename.lower().endswith(".jbeam"):
                        continue
                    data = z.read(info)
                    text = data.decode("utf-8", errors="replace")
                    if not _text_mentions_any_part(text, unresolved):
                        continue
                    try:
                        for part_name, block in extract_jbeam_parts(text, unresolved):
                            if part_name not in unresolved:
                                continue
                            ref_info = (references or {}).get(part_name) or {}
                            if isinstance(ref_info, dict):
                                slot_names = ref_info.get("slots") or ()
                            else:
                                slot_names = ()
                            if is_tire_part_block(part_name, block, slot_names):
                                found[part_name] = TireDefinition(
                                    part_name, block, info.filename, archive
                                )
                            else:
                                nested = extract_nested_tire_slots(block)
                                if nested:
                                    nested_slots[part_name] = nested
                            unresolved.discard(part_name)
                            if not unresolved:
                                break
                    except BuildError as exc:
                        # A broken unrelated jbeam (or a broken part block) must
                        # not abort the whole build.  Already yielded parts stay
                        # resolved; if a truly needed tire is never found, the
                        # normal missing-part error below reports it.
                        parse_errors.append(
                            f"{archive}!{info.filename}: {exc}"
                        )
                        continue
                    if not unresolved:
                        break
        except zipfile.BadZipFile as exc:
            raise BuildError(f"{archive}: not a valid zip: {exc}") from exc
    return found, unresolved, nested_slots, parse_errors


def _pick_missing_part_slot(part_name, references):
    """Pick the slotType for a cloned donor part.

    Several configs may reference the same missing part under different slot
    names; prefer the first sorted ``tire_*`` slot, otherwise the first sorted
    slot.
    """
    info = (references or {}).get(part_name) or {}
    slots = sorted(str(slot) for slot in (info.get("slots") or ()))
    if not slots:
        return None
    for slot in slots:
        if slot.startswith("tire_"):
            return slot
    return slots[0]


def replace_part_slot_type(block, slot_type):
    """Return ``block`` with its top-level ``slotType`` set to ``slot_type``.

    Only the existing string value (outside comments) is rewritten so the
    formatting of the donor block stays intact.  When the donor has no
    slotType member, one is inserted right after the opening brace.
    """
    if not slot_type:
        return block
    masked = mask_comments(block)
    match = _SLOT_TYPE_RE.search(masked)
    if match is not None:
        if match.group(1) == slot_type:
            return block
        start, end = match.span(1)
        return block[:start] + slot_type + block[end:]
    open_idx = masked.find("{")
    if open_idx == -1:
        return block
    member = '"slotType": ' + json.dumps(slot_type, ensure_ascii=False) + ","
    return block[:open_idx + 1] + "\n    " + member + block[open_idx + 1:]


def apply_donor_fallback(unresolved, references, archives, definitions):
    """Clone donor tire blocks for missing parts listed in MISSING_TIRE_DONORS.

    Returns ``(added_definitions, donor_fallbacks, unresolved_left,
    parse_errors)``.  Donors are looked up from the same archives through the
    normal jbeam resolver; each cloned TireDefinition keeps the donor's
    source_path/archive so the winter jbeam lands in the stock pack at the
    donor's common.zip location.
    """
    unresolved_left = set(unresolved)
    fallbacks = []
    added = {}
    parse_errors = []
    donor_names = set()
    for part in sorted(unresolved_left):
        donor = MISSING_TIRE_DONORS.get(part)
        if donor and donor not in definitions:
            donor_names.add(donor)
    donor_defs = {}
    if donor_names:
        found, _missing, _nested, errors = resolve_tire_parts(
            donor_names, archives, references={}
        )
        parse_errors.extend(errors)
        donor_defs.update(found)
    for part in sorted(unresolved_left):
        donor_name = MISSING_TIRE_DONORS.get(part)
        if not donor_name:
            continue
        donor_def = definitions.get(donor_name) or donor_defs.get(donor_name)
        if donor_def is None:
            continue
        slot = _pick_missing_part_slot(part, references)
        block = replace_part_slot_type(donor_def.block, slot)
        added[part] = TireDefinition(
            part, block, donor_def.source_path, donor_def.archive
        )
        fallbacks.append({"part": part, "donor": donor_name})
        unresolved_left.discard(part)
    return added, fallbacks, unresolved_left, parse_errors


# ---------------------------------------------------------------------------
# Output generation
# ---------------------------------------------------------------------------

def _zip_bytes(entries):
    """Build a deterministic zip in memory (sorted names, fixed mtime)."""
    import io
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name in sorted(entries):
            zip_info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            zip_info.compress_type = zipfile.ZIP_DEFLATED
            zip_info.external_attr = 0o644 << 16
            z.writestr(zip_info, entries[name])
    return buffer.getvalue()


def _write_bytes_atomic(path, data):
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(
        prefix=".ke_winter_", suffix=".tmp", dir=directory
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _remove_stale_mod_packs(out_dir, keep_names):
    """Remove obsolete mod packs from out_dir after a successful build."""
    keep_lower = {name.lower() for name in keep_names}
    try:
        names = sorted(os.listdir(out_dir))
    except OSError:
        return []
    removed = []
    legacy = LEGACY_MODS_PACK_NAME.lower()
    prefix = MOD_PACK_PREFIX.lower()
    for name in names:
        low = name.lower()
        if low == legacy:
            stale = True
        elif low.startswith(prefix) and low.endswith(".zip"):
            stale = low not in keep_lower
        else:
            continue
        if not stale:
            continue
        path = os.path.join(out_dir, name)
        if not os.path.isfile(path):
            continue
        os.remove(path)
        removed.append(path)
    return removed


def _marker_bytes(target):
    payload = {
        "schema": PACK_SCHEMA,
        "kind": PACK_KIND,
        "target": target,
    }
    return (json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2)
            + "\n").encode("utf-8")


def _pillow_modules():
    try:
        from PIL import Image, ImageDraw
    except ImportError as exc:
        raise BuildError(
            "Pillow is required to add snowflake badges to preview images "
            "(pip install Pillow)"
        ) from exc
    return Image, ImageDraw


def _draw_snowflake_layer(size):
    """Draw a black six-arm snowflake with a thin white halo on RGBA."""
    Image, ImageDraw = _pillow_modules()
    scale = 4
    canvas = max(1, int(size)) * scale
    layer = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    core = max(1.8, size * 0.078)
    halo = max(1.4, size * 0.028)
    radius = (size / 2.0 - 1.0) - (core / 2.0 + halo)
    radius *= scale
    cx = cy = (canvas - 1) / 2.0
    core_w = max(1.0, core * scale)
    halo_w = max(1.0, (core + 2.0 * halo) * scale)

    def point(angle_deg, dist, origin=None):
        rad = math.radians(angle_deg)
        ox, oy = origin if origin is not None else (cx, cy)
        return (ox + math.cos(rad) * dist, oy + math.sin(rad) * dist)

    segments = []
    for index in range(6):
        angle = -90.0 + index * 60.0
        tip = point(angle, radius)
        segments.append(((cx, cy), tip))
        for fraction, length, spread in (
                (0.54, 0.28, 55.0), (0.79, 0.17, 55.0)):
            base = point(angle, radius * fraction)
            segments.append((
                base, point(angle - spread, radius * length, base)
            ))
            segments.append((
                base, point(angle + spread, radius * length, base)
            ))

    nodes = {(cx, cy)}
    for start, end in segments:
        nodes.add(start)
        nodes.add(end)

    def stroke(color, width):
        w = max(1, int(round(width)))
        half = w / 2.0
        for start, end in segments:
            draw.line([start, end], fill=color, width=w)
        for x, y in nodes:
            draw.ellipse([x - half, y - half, x + half, y + half], fill=color)

    stroke((255, 255, 255, 235), halo_w)
    stroke(SNOWFLAKE_COLOR, core_w)
    return layer.resize((int(size), int(size)), Image.Resampling.LANCZOS)


def apply_snowflake_badge(image_bytes, ext):
    """Return preview bytes with a black snowflake badge in the top-right."""
    Image, _ImageDraw = _pillow_modules()
    ext = (ext or "").lower()
    fmt = _PREVIEW_FORMATS.get(ext)
    if not fmt:
        raise BuildError(f"unsupported preview image extension: {ext!r}")
    import io
    try:
        img = Image.open(io.BytesIO(image_bytes))
        img.load()
    except Exception as exc:
        raise BuildError(f"cannot read preview image: {exc}") from exc
    if fmt == "JPEG":
        if img.mode in ("RGBA", "LA") or (
                img.mode == "P" and "transparency" in img.info):
            rgba = img.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (255, 255, 255))
            bg.paste(rgba, mask=rgba.split()[-1])
            img = bg
        elif img.mode != "RGB":
            img = img.convert("RGB")
    width, height = img.size
    max_width, max_height = PREVIEW_MAX_SIZE
    if width > max_width or height > max_height:
        scale = min(max_width / float(width), max_height / float(height))
        new_width = max(1, min(max_width, int(round(width * scale))))
        new_height = max(1, min(max_height, int(round(height * scale))))
        img = img.resize((new_width, new_height), Image.Resampling.LANCZOS)
        width, height = img.size
    short_side = min(width, height)
    size = max(24, int(round(short_side * 0.20)))
    size = min(size, max(16, short_side - 4))
    padding = max(2, int(round(short_side * 0.035)))
    if padding + size > short_side:
        padding = max(0, short_side - size)
    layer = _draw_snowflake_layer(size)
    left = max(0, width - size - padding)
    top = max(0, min(height - size, padding))
    if img.mode in ("RGBA", "LA") or "A" in img.getbands():
        img = img.convert("RGBA")
        img.alpha_composite(layer, (left, top))
    elif img.mode != "RGB":
        img = img.convert("RGB")
        img.paste(layer, (left, top), layer)
    else:
        img.paste(layer, (left, top), layer)
    out = io.BytesIO()
    if fmt == "JPEG":
        img.save(out, format="JPEG", quality=PREVIEW_JPEG_QUALITY,
                 optimize=True)
    elif fmt == "WEBP":
        img.save(out, format="WEBP", quality=90, method=4)
    else:
        img.save(out, format="PNG", optimize=True)
    return out.getvalue()


def _build_config_entries(records):
    entries = {}
    preview_count = 0
    for key in sorted(records):
        rec = records[key]
        pc_path = posixpath.join(
            "vehicles", rec["model_dir"],
            WINTER_PREFIX + rec["config"] + ".pc"
        )
        if pc_path in entries:
            raise BuildError(f"duplicate output path {pc_path}")
        entries[pc_path] = rec["pc_text_out"].encode("utf-8")
        if rec.get("info") is not None:
            info_path = posixpath.join(
                "vehicles", rec["model_dir"],
                "info_" + WINTER_PREFIX + rec["config"] + ".json"
            )
            entries[info_path] = rec["info"]
        if rec.get("preview") is not None:
            preview_ext = rec.get("preview_ext") or ".jpg"
            preview_path = posixpath.join(
                "vehicles", rec["model_dir"],
                WINTER_PREFIX + rec["config"] + preview_ext
            )
            entries[preview_path] = apply_snowflake_badge(
                rec["preview"], preview_ext
            )
            preview_count += 1
    return entries, preview_count


def _normalize_exclude_configs(values):
    if not values:
        return set()
    if isinstance(values, str):
        values = [values]
    excluded = set()
    for value in values:
        for chunk in str(value).split(","):
            item = chunk.strip().replace("\\", "/")
            if not item:
                continue
            if item.lower().endswith(".pc"):
                item = item[:-3]
            excluded.add(item.lower())
    return excluded


def build_winter_packs(game_dir, out_dir, client_dir=None, stock_models=None,
                       tire_overrides=None, coefs=None, exclude_configs=None):
    """Build the stock pack and per-model mod packs; return a summary dict."""
    stock_models = list(stock_models) if stock_models else load_default_stock_models()
    stock_lower = {m.lower() for m in stock_models}
    if not stock_lower:
        raise BuildError("stock model list is empty")
    if not out_dir:
        raise BuildError("--out-dir is required")
    excluded = _normalize_exclude_configs(exclude_configs)

    base_coefs = dict(WINTER_TIRE_COEFS)
    if coefs:
        base_coefs.update(_clean_coef_map(coefs, "tire coefficient constants"))
    if isinstance(tire_overrides, str):
        overrides = load_tire_overrides_arg(tire_overrides)
    else:
        overrides = normalize_tire_overrides(tire_overrides)

    game_vehicles_dir = resolve_vehicles_dir(game_dir)
    stock_records = {}
    mod_records = {}
    contributing_game_zips = []
    preview_fallbacks = []

    game_names = _list_zips(game_vehicles_dir)
    for name in game_names:
        if name.lower() == "common.zip":
            continue
        if is_ignored_client_zip(name):
            continue
        path = os.path.join(game_vehicles_dir, name)
        try:
            with zipfile.ZipFile(path, "r") as z:
                has_stock = any(
                    n.count("/") == 2 and n.split("/")[0].lower() == "vehicles"
                    and n.split("/")[1].lower() in stock_lower
                    and not n.endswith("/")
                    for n in z.namelist()
                )
        except zipfile.BadZipFile:
            continue
        if not has_stock:
            continue
        _scan_config_zip(path, name, False, stock_lower,
                         stock_records, mod_records,
                         preview_fallbacks=preview_fallbacks)
        contributing_game_zips.append(path)

    if client_dir:
        if not os.path.isdir(client_dir):
            raise BuildError(f"client dir not found: {client_dir!r}")
        for name in _list_zips(client_dir):
            if is_ignored_client_zip(name):
                continue
            path = os.path.join(client_dir, name)
            _scan_config_zip(path, name, True, stock_lower,
                             stock_records, mod_records,
                             preview_fallbacks=preview_fallbacks)

    if excluded:
        for records in (stock_records, mod_records):
            for key in list(records):
                rec = records[key]
                label = f"{rec['model_dir']}/{rec['config']}".lower()
                if label in excluded:
                    del records[key]

    # Collect every part slot referenced by .pc files.  Tire slots are not
    # limited to keys starting with tire_: atv/citybus/utv configs use keys
    # like atv_tire_F, and mods may use arbitrary names.  Definitions are
    # resolved before rewriting so tire parts are detected by jbeam content.
    references = {}
    for records in (stock_records, mod_records):
        for rec in records.values():
            slots = collect_pc_slots(rec["pc_text"], rec["source"])
            rec["pc_slots"] = slots
            label = f"{rec['model_dir']}/{rec['config']} ({rec['source']})"
            for slot, value, _vs, _ve in slots:
                if not value or value.startswith(WINTER_PREFIX):
                    continue
                if value.strip().lower() == "none":
                    continue
                info = references.setdefault(value, {"slots": set(), "refs": []})
                info["slots"].add(slot)
                if label not in info["refs"]:
                    info["refs"].append(label)

    archives = _archive_order(
        game_vehicles_dir, client_dir, contributing_game_zips
    )
    (definitions, unresolved, nested_slots,
     parse_errors) = resolve_tire_parts(
        set(references), archives, references=references
    )
    donor_added, donor_fallbacks, unresolved, donor_errors = (
        apply_donor_fallback(unresolved, references, archives, definitions)
    )
    definitions.update(donor_added)
    parse_errors.extend(donor_errors)
    missing_tire = []
    for part in sorted(unresolved):
        info = references.get(part, {})
        slot_names = info.get("slots", ())
        # Keep strict errors for the legacy tire_* namespace (the original
        # contract).  Other unresolved tire-looking names can be old broken
        # vanilla configs (for example pigeon/stabilizer references missing
        # pigeon_tire_* parts); those configs are simply skipped below.
        if part.startswith("tire_") or any(
                str(slot).startswith("tire_") for slot in slot_names):
            missing_tire.append(part)
    if missing_tire:
        lines = []
        for part in missing_tire:
            refs = references.get(part, {}).get("refs") or []
            suffix = f" (used by: {', '.join(refs[:5])})" if refs else ""
            lines.append(part + suffix)
        raise BuildError(
            "unknown tire part(s) referenced by configs, no jbeam definition "
            "found: " + "; ".join(lines)
        )

    def _has_direct_tire(slots):
        for _slot, value, _vs, _ve in slots:
            if not value or value.strip().lower() == "none":
                continue
            if value in definitions or value.startswith(WINTER_PREFIX):
                return True
        return False

    # Configs without direct tire slots can still get their tires from nested
    # wheel slots (for example starlander wheels: slots2 default
    # "tire_F_37x12_5R16_5_MTHD").  Resolve those nested default parts too.
    extra_references = {}
    for records in (stock_records, mod_records):
        for rec in records.values():
            slots = rec["pc_slots"]
            rec["has_direct_tire"] = _has_direct_tire(slots)
            if rec["has_direct_tire"]:
                continue
            label = f"{rec['model_dir']}/{rec['config']} ({rec['source']})"
            for _slot, value, _vs, _ve in slots:
                if not value or value.startswith(WINTER_PREFIX):
                    continue
                for nested_slot, default_part in nested_slots.get(value, ()):
                    if default_part in definitions:
                        continue
                    info = extra_references.setdefault(
                        default_part, {"slots": set(), "refs": []}
                    )
                    info["slots"].add(nested_slot)
                    if label not in info["refs"]:
                        info["refs"].append(label)

    if extra_references:
        (extra_defs, extra_unresolved, _extra_nested,
         extra_errors) = resolve_tire_parts(
            set(extra_references), archives, references=extra_references
        )
        definitions.update(extra_defs)
        parse_errors.extend(extra_errors)
        extra_donor_defs, extra_fallbacks, _extra_left, extra_donor_errors = (
            apply_donor_fallback(
                extra_unresolved, extra_references, archives, definitions
            )
        )
        definitions.update(extra_donor_defs)
        donor_fallbacks.extend(extra_fallbacks)
        parse_errors.extend(extra_donor_errors)

    tire_part_names = set(definitions)
    needed_parts = {}
    skipped_configs = []
    skipped_reasons = {}
    stock_skipped = 0
    mod_skipped = 0
    for records, is_stock in ((stock_records, True), (mod_records, False)):
        for key in list(records):
            rec = records[key]
            slots = rec["pc_slots"]
            existing_slot_names = {slot for slot, _v, _s, _e in slots}
            source_text = rec["pc_text"]
            skip_reason = None
            injected_items = []

            if not rec["has_direct_tire"]:
                nested_candidates = {}
                for _slot, value, _vs, _ve in slots:
                    if not value or value.startswith(WINTER_PREFIX):
                        continue
                    for nested_slot, default_part in nested_slots.get(value, ()):
                        if nested_slot in existing_slot_names:
                            continue
                        if default_part not in definitions:
                            skip_reason = (
                                "nested tire default part "
                                f"{default_part!r} has no jbeam definition"
                            )
                            break
                        previous = nested_candidates.get(nested_slot)
                        if previous is not None and previous != default_part:
                            skip_reason = (
                                f"conflicting nested tire defaults for "
                                f"{nested_slot!r}"
                            )
                            break
                        nested_candidates[nested_slot] = default_part
                    if skip_reason:
                        break
                if skip_reason is None and nested_candidates:
                    try:
                        source_text, injected_items = inject_pc_slots(
                            source_text, rec["source"],
                            sorted(nested_candidates.items())
                        )
                    except BuildError as exc:
                        skip_reason = f"nested tire slot injection failed: {exc}"
                        source_text = rec["pc_text"]

            refs = []
            new_text = source_text
            if skip_reason is None:
                new_text, refs = transform_pc(
                    source_text, rec["source"], tire_parts=tire_part_names
                )
            if skip_reason is not None or not refs:
                label = f"{rec['model_dir']}/{rec['config']}"
                skipped_configs.append(label)
                skipped_reasons[label] = skip_reason or "no tire slots"
                if is_stock:
                    stock_skipped += 1
                else:
                    mod_skipped += 1
                del records[key]
                continue
            rec["pc_text_out"] = new_text
            rec["tire_refs"] = refs
            if injected_items:
                rec["injected_slots"] = injected_items
            label = f"{rec['model_dir']}/{rec['config']} ({rec['source']})"
            for _slot, original in refs:
                needed_parts.setdefault(original, []).append(label)

    # Build winter tire jbeam files for the stock pack.
    stock_entries = {PACK_MARKER_NAME: _marker_bytes("stock")}
    stock_config_entries, stock_previews = _build_config_entries(stock_records)
    stock_entries.update(stock_config_entries)

    jbeam_files = {}
    used_paths = {}
    parts_without_coef = []
    for part_name in sorted(needed_parts):
        definition = definitions[part_name]
        coefficients = dict(base_coefs)
        if "*" in overrides:
            coefficients.update(overrides["*"])
        if part_name in overrides:
            coefficients.update(overrides[part_name])
        new_block, replaced = replace_tire_coefficients(
            definition.block, coefficients
        )
        new_block = mark_winter_tire_name(new_block)
        if not replaced:
            parts_without_coef.append(part_name)
        target_path = winter_jbeam_pack_path(definition.source_path)
        owner = (definition.archive, definition.source_path)
        if target_path in used_paths and used_paths[target_path] != owner:
            # Different source files mapped to the same sanitized path:
            # disambiguate deterministically.
            suffix = _path_collision_suffix(owner)
            base = target_path[:-len(".jbeam")] if target_path.endswith(".jbeam") else target_path
            target_path = base + "_" + suffix + ".jbeam"
        used_paths[target_path] = owner
        entry = jbeam_files.setdefault(target_path, [])
        entry.append((WINTER_PREFIX + part_name, new_block))

    for path in sorted(jbeam_files):
        chunks = ["{\n"]
        parts = sorted(jbeam_files[path])
        for index, (new_name, block) in enumerate(parts):
            comma = "," if index + 1 < len(parts) else ""
            chunks.append(f'"{new_name}": {block}{comma}\n')
        chunks.append("}\n")
        stock_entries[path] = "".join(chunks).encode("utf-8")

    # Group mod configs by model and build one self-contained pack per model.
    mod_groups = {}
    for key in sorted(mod_records):
        rec = mod_records[key]
        mod_groups.setdefault(rec["model_key"], {})[key] = rec
    group_models = {}
    for model_key, group in mod_groups.items():
        group_models[model_key] = sorted(
            {rec["model_dir"] for rec in group.values()}
        )[0]
    pack_names = assign_mod_pack_names(group_models.values())
    pack_specs = []
    for model_key in sorted(
            mod_groups, key=lambda mk: (pack_names[group_models[mk]].lower(),
                                        group_models[mk].lower(),
                                        group_models[mk])):
        group = mod_groups[model_key]
        model_dir = group_models[model_key]
        entries = {PACK_MARKER_NAME: _marker_bytes("mods")}
        config_entries, preview_count = _build_config_entries(group)
        entries.update(config_entries)
        pack_specs.append({
            "model": model_dir,
            "zip": os.path.join(out_dir, pack_names[model_dir]),
            "configs": len(group),
            "previews": preview_count,
            "bytes": _zip_bytes(entries),
        })
    mod_previews = sum(spec["previews"] for spec in pack_specs)

    stock_zip = os.path.join(out_dir, STOCK_PACK_NAME)
    # Build every archive fully in memory before touching the output files,
    # so a failure never leaves a half-written pack behind.
    stock_bytes = _zip_bytes(stock_entries)
    os.makedirs(out_dir, exist_ok=True)
    _write_bytes_atomic(stock_zip, stock_bytes)
    for spec in pack_specs:
        _write_bytes_atomic(spec["zip"], spec["bytes"])
    keep_names = [STOCK_PACK_NAME] + [
        os.path.basename(spec["zip"]) for spec in pack_specs
    ]
    _remove_stale_mod_packs(out_dir, keep_names)

    included_preview_keys = {
        (rec["model_key"], rec["config"].lower())
        for records in (stock_records, mod_records)
        for rec in records.values()
    }
    preview_fallbacks = [
        item for item in preview_fallbacks
        if (item["model_key"], item["config"].lower()) in included_preview_keys
    ]
    donor_fallbacks = sorted(
        (item for item in donor_fallbacks
         if item["part"] in needed_parts),
        key=lambda item: item["part"],
    )

    return {
        "stock_zip": stock_zip,
        "mod_zips": [
            {
                "model": spec["model"],
                "zip": spec["zip"],
                "configs": spec["configs"],
                "previews": spec["previews"],
            }
            for spec in pack_specs
        ],
        "stock_configs": len(stock_records),
        "mod_configs": len(mod_records),
        "stock_skipped_no_tires": stock_skipped,
        "mod_skipped_no_tires": mod_skipped,
        "skipped_no_tires": stock_skipped + mod_skipped,
        "skipped_configs": skipped_configs,
        "skipped_reasons": skipped_reasons,
        "jbeam_parse_errors": len(parse_errors),
        "jbeam_parse_error_files": parse_errors,
        "stock_previews": stock_previews,
        "mod_previews": mod_previews,
        "previews": stock_previews + mod_previews,
        "preview_fallbacks": preview_fallbacks,
        "tire_parts": len(needed_parts),
        "tire_files": sorted(jbeam_files),
        "tire_parts_without_coef": parts_without_coef,
        "donor_fallbacks": donor_fallbacks,
        "donor_parts": len(donor_fallbacks),
        "needed_parts": needed_parts,
    }


def _parse_stock_models_arg(values):
    if not values:
        return None
    models = []
    for value in values:
        for chunk in value.split(","):
            name = chunk.strip()
            if name and name not in models:
                models.append(name)
    if not models:
        raise BuildError("--stock-models is empty")
    return models


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=(
            "Build KunetskaWinterStock.zip and per-model "
            "KunetskaWinterMod_<model>.zip"
        )
    )
    parser.add_argument(
        "--game-dir", default=os.environ.get("BEAMNG_GAME_DIR", ""),
        help="BeamNG.drive root or its content folder"
    )
    parser.add_argument(
        "--client-dir", default=None,
        help="BeamMP Resources/Client folder with active mod zips (optional)"
    )
    parser.add_argument(
        "--out-dir", required=True,
        help="Folder where the stock zip and per-model mod zips are written"
    )
    parser.add_argument(
        "--stock-models", nargs="+", default=None,
        help="Comma/space separated stock model names (default: "
             "dashboard/events_api.py ROULETTE_VANILLA_CARS)"
    )
    parser.add_argument(
        "--tire-overrides", default=None,
        help="JSON string or path to JSON with per-part/global coefficient "
             "overrides"
    )
    parser.add_argument(
        "--exclude-configs", nargs="+", default=None,
        help="Comma/space separated model/config entries to skip, e.g. "
             "bluebuck/lowrider fullsize/track"
    )
    parser.add_argument("--friction-coef", type=float, default=None)
    parser.add_argument("--sliding-friction-coef", type=float, default=None)
    parser.add_argument("--tread-coef", type=float, default=None)
    parser.add_argument("--no-load-coef", type=float, default=None)
    parser.add_argument("--full-load-coef", type=float, default=None)
    parser.add_argument("--softness-coef", type=float, default=None)
    args = parser.parse_args(argv)

    if not args.game_dir:
        parser.error("--game-dir is required (or set BEAMNG_GAME_DIR)")

    try:
        coefs = {}
        flag_map = {
            "frictionCoef": args.friction_coef,
            "slidingFrictionCoef": args.sliding_friction_coef,
            "treadCoef": args.tread_coef,
            "noLoadCoef": args.no_load_coef,
            "fullLoadCoef": args.full_load_coef,
            "softnessCoef": args.softness_coef,
        }
        for key, value in flag_map.items():
            if value is not None:
                coefs[key] = value
        overrides = load_tire_overrides_arg(args.tire_overrides)
        stock_models = _parse_stock_models_arg(args.stock_models)
        summary = build_winter_packs(
            game_dir=args.game_dir,
            out_dir=args.out_dir,
            client_dir=args.client_dir,
            stock_models=stock_models,
            tire_overrides=overrides,
            coefs=coefs,
            exclude_configs=args.exclude_configs,
        )
    except BuildError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(
        f"wrote {summary['stock_zip']}: "
        f"{summary['stock_configs']} stock configs changed, "
        f"{summary.get('stock_skipped_no_tires', 0)} skipped (no tires), "
        f"{summary.get('stock_previews', 0)} previews, "
        f"{summary['tire_parts']} winter tire parts, "
        f"{len(summary['tire_files'])} jbeam files, "
        f"{summary.get('donor_parts', 0)} donor fallbacks"
    )
    for pack in summary["mod_zips"]:
        print(
            f"wrote {pack['zip']}: "
            f"{pack['configs']} configs changed, "
            f"{pack['previews']} previews"
        )
    print(
        f"mod packs: {len(summary['mod_zips'])}, "
        f"{summary['mod_configs']} configs changed, "
        f"{summary.get('mod_skipped_no_tires', 0)} skipped (no tires), "
        f"{summary.get('mod_previews', 0)} previews"
    )
    if summary.get("donor_fallbacks"):
        pairs = ", ".join(
            f"{item['part']} -> {item['donor']}"
            for item in summary["donor_fallbacks"]
        )
        print(
            f"warning: used tire donor fallback(s): {pairs}",
            file=sys.stderr,
        )
    if summary.get("preview_fallbacks"):
        items = summary["preview_fallbacks"]
        sample = ", ".join(
            f"{item['model']}/{item['config']} <- {item['preview']}"
            for item in items[:5]
        )
        more = len(items) - 5
        suffix = f", ... (+{more} more)" if more > 0 else ""
        print(
            f"warning: preview fallback used for {len(items)} config(s): "
            f"{sample}{suffix}",
            file=sys.stderr,
        )
    if summary.get("jbeam_parse_errors"):
        print(
            f"warning: skipped {summary['jbeam_parse_errors']} malformed "
            "jbeam file(s) during part lookup",
            file=sys.stderr,
        )
    if summary.get("skipped_configs"):
        reasons = summary.get("skipped_reasons") or {}
        for label in summary["skipped_configs"][:10]:
            print(
                f"warning: skipped config {label}: "
                f"{reasons.get(label, 'no tire slots')}",
                file=sys.stderr,
            )
        more = len(summary["skipped_configs"]) - 10
        if more > 0:
            print(
                f"warning: ... and {more} more skipped config(s)",
                file=sys.stderr,
            )
    if summary.get("tire_parts_without_coef"):
        print(
            "warning: no grip coefficient keys replaced in: "
            + ", ".join(summary["tire_parts_without_coef"]),
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
