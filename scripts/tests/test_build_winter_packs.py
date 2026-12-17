"""Tests for scripts/build_winter_packs.py on synthetic zip fixtures."""

import io
import json
import os
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from scripts.build_winter_packs import (
    BuildError,
    MODS_PACK_NAME,
    STOCK_PACK_NAME,
    WINTER_TIRE_COEFS,
    _clean_tolerant_json,
    apply_snowflake_badge,
    build_winter_packs,
    collect_pc_slots,
    extract_jbeam_parts,
    is_tire_part_block,
    load_default_stock_models,
    main,
    transform_pc,
)

try:
    from PIL import Image
except ImportError:  # pragma: no cover - Pillow is optional for the generator
    Image = None


def make_preview_bytes(fmt="JPEG", size=(200, 120), color=(235, 235, 235)):
    if Image is None:
        return None
    stream = io.BytesIO()
    Image.new("RGB", size, color).save(stream, format=fmt)
    return stream.getvalue()


def write_zip(path, files):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name, data in sorted(files.items()):
            if isinstance(data, str):
                data = data.encode("utf-8")
            z.writestr(name, data)


def read_zip(path):
    with zipfile.ZipFile(path, "r") as z:
        return {name: z.read(name) for name in z.namelist()}


def tolerant(text):
    return _clean_tolerant_json(text, "test")


def image_pixels(image):
    if hasattr(image, "get_flattened_data"):
        return list(image.get_flattened_data())
    return list(image.getdata())


STOCK_PC = """{
  "format": 2,
  "model": "covet",
  "parts": {
    "covet_body": "covet_body",
    "wheel_F_4": "ibishu_wheel_11a_13x5_F",
    "tire_F_13x5": "tire_F_165_70_13_standard",
    "tire_R_13x5": "tire_R_165_70_13_standard"
  },
  "vars": {
    "$headlightPitchComp": 0.2
  }
}
"""

TUNED_PC = """{
  // keep this comment
  "format": 2,
  "parts": {
    "tire_F_13x5" :  "tire_F_165_70_13_standard" ,
    "tire_R_13x5": "",
    "covet_body": "covet_body",
  },
  "vars": {
    "$a": 1,
    // BeamNG itself ships configs with a missing comma here.
    "$b": 2
    "$c": 3,
  },
}
"""

COMMON_JBEAM = """{
// leading comment
"tire_F_165_70_13_standard": {
    "information": {"authors": "BeamNG", "name": "front",},
    "slotType": "tire_F_13x5",
    "flexbodies": [
        ["tire_mesh_front", ["wheel_FL"], [], {"pos": {"x": 0.1}}],
    ],
    "pressureWheels": [
        // comment friction
        {"frictionCoef": 1.0},
        {"slidingFrictionCoef": 0.98},
        {"treadCoef": 0.7},
        {"noLoadCoef": 1.23},
        {"fullLoadCoef": 0.4},
        {"softnessCoef": 0.5},
    ],
},
"tire_R_165_70_13_standard": {
    "slotType": "tire_R_13x5",
    "flexbodies": [
        ["tire_mesh_rear", ["wheel_RL"], [], {}],
    ],
    "pressureWheels": [
        {"frictionCoef": 1.0},
        {"slidingFrictionCoef": 1},
        {"treadCoef": 0.6},
        {"noLoadCoef": 1.2},
        {"fullLoadCoef": 0.5},
        {"softnessCoef": 0.4},
    ],
},
"unused_tire_part": {
    "slotType": "tire_F_13x5",
    "pressureWheels": [{"frictionCoef": 1.0}],
},
}
"""

ATV_PC = """{
  "format": 2,
  "model": "atv",
  "parts": {
    "atv_body": "atv_body",
    "atv_tire_F": "custom_atv_tire_part",
    "atv_wheeldata_F": "atv_wheeldata_F"
  }
}
"""

ATV_JBEAM = """{
// Atv-specific tire parts live outside vehicles/common in stock game data.
"custom_atv_tire_part": {
    "information": {"name": "ATV front tire"},
    "slotType": "atv_tire_F",
    "flexbodies": [
        ["atv_custom_tire_mesh", ["wheel_FL"], [], {"pos": {"x": 0.3}}],
    ],
    "pressureWheels": [
        {"frictionCoef": 1},
        {"slidingFrictionCoef": 0.95},
        {"treadCoef": 0.8},
        {"noLoadCoef": 1.2},
        {"fullLoadCoef": 0.45},
        {"softnessCoef": 0.5},
    ],
},
// Non-tire wheeldata carries tire-like key names but blank friction values
// and numeric tread/softness; it must never be converted to a winter tire.
"atv_wheeldata_F": {
    "slotType": "atv_wheeldata_F",
    "pressureWheels": [
        {"frictionCoef": ""},
        {"slidingFrictionCoef": ""},
        {"softnessCoef": 0.5},
        {"treadCoef": 1.0},
    ],
},
// Body/suspension parts commonly have a lone numeric frictionCoef.
"atv_body": {
    "slotType": "atv_body",
    "nodes": [
        {"frictionCoef": 0.5},
    ],
},
}
"""

MOD_JBEAM = """{
// mod tire pack
"tire_F_mod_standard": {
    "information": {"name": "mod front"},
    "slotType": "tire_F_15",
    "flexbodies": [
        ["tire_mesh_mod", ["wheel_FL"], [], {"pos": {"x": 0.2}}],
    ],
    "pressureWheels": [
        {"frictionCoef": 1.1},
        {"slidingFrictionCoef": 1.05},
        {"treadCoef": 0.8},
        {"noLoadCoef": 1.25},
        {"fullLoadCoef": 0.52},
        {"softnessCoef": 0.66},
    ],
},
}
"""


class WinterPackFixture:
    """Synthetic BeamNG + client mods layout in a temporary directory."""

    def __init__(self, root):
        self.root = Path(root)
        self.game_dir = self.root / "game"
        self.vehicles_dir = self.game_dir / "content" / "vehicles"
        self.client_dir = self.root / "client"
        self.out_dir = self.root / "out"
        self.vehicles_dir.mkdir(parents=True)
        self.client_dir.mkdir(parents=True)
        self._write_stock()
        self._write_client_mods()

    def _write_stock(self):
        write_zip(
            self.vehicles_dir / "covet.zip",
            {
                "vehicles/covet/base.pc": STOCK_PC,
                "vehicles/covet/info_base.json": b'{"Power": 70}\n',
                "vehicles/covet/tuned.pc": TUNED_PC,
                "vehicles/covet/stock_only.pc": STOCK_PC,
                "vehicles/covet/info_stock_only.json": b'{"Power": 71}\n',
                # Must never be used as a source config.
                "vehicles/covet/ke_winter_old.pc": STOCK_PC,
                "vehicles/covet/notires.pc": (
                    '{"format":2,"parts":{'
                    '"covet_body":"covet_body",'
                    '"wheel_F_4":"wheel_only"}}'
                ),
                "vehicles/covet/readme.txt": "not a config",
                "vehicles/covet/notires.jpg": make_preview_bytes("JPEG"),
                "vehicles/covet/base.jpg": make_preview_bytes("JPEG"),
                "vehicles/covet/tuned.png": make_preview_bytes("PNG"),
                "vehicles/covet/STOCK_ONLY.JPG": make_preview_bytes("JPEG"),
            },
        )
        write_zip(
            self.vehicles_dir / "atv.zip",
            {
                "vehicles/atv/base.pc": ATV_PC,
                "vehicles/atv/8x8/atv_tires_8x8_F.jbeam": ATV_JBEAM,
            },
        )
        # Non-stock model in the base game is outside the curated list and
        # must not leak into either pack.
        write_zip(
            self.vehicles_dir / "prop_car.zip",
            {
                "vehicles/prop_car/prop.pc": STOCK_PC,
                "vehicles/prop_car/info_prop.json": b'{"Power": 1}\n',
            },
        )
        write_zip(
            self.vehicles_dir / "common.zip",
            {
                "vehicles/common/tires/tires_13/tires_F_13x5/"
                "tires_F_13x5_standard.jbeam": COMMON_JBEAM,
                "vehicles/common/tires/tires_13/tires_F_13x5/texture.dds":
                    b"dds",
            },
        )

    def _write_client_mods(self):
        write_zip(
            self.client_dir / "ModslabConfigPack.zip",
            {
                "vehicles/covet/overlay.pc": STOCK_PC,
                "vehicles/covet/info_overlay.json": b'{"Power": 90}\n',
                "vehicles/covet/overlay.jpg": make_preview_bytes("JPEG"),
                # Info overlay for an already existing stock config.
                "vehicles/covet/info_base.json": b'{"Power": 75}\n',
            },
        )
        write_zip(
            self.client_dir / "ModCar.zip",
            {
                "vehicles/modcar/mod_cfg.pc": (
                    '{"format":2,"parts":{"tire_F_15":'
                    '"tire_F_mod_standard","wheel_F_15":"mod_wheel"}}'
                ),
                "vehicles/modcar/info_mod_cfg.json": b'{"Power": 300}\n',
                "vehicles/modcar/mod_tire.jbeam": MOD_JBEAM,
                "vehicles/modcar/mod_cfg.png": make_preview_bytes("PNG"),
            },
        )
        for ignored_name in (
            "KunetskaEvents.zip",
            "KunetskaMusic.zip",
            "KunetskaWinterOld.zip",
        ):
            write_zip(
                self.client_dir / ignored_name,
                {
                    "vehicles/covet/ignored.pc": STOCK_PC,
                    "vehicles/covet/ignored.jpg": make_preview_bytes("JPEG"),
                },
            )
        write_zip(
            self.client_dir / "NotAVehicle.zip",
            {"readme.txt": "nothing to see", "ui/app.js": "console.log(1)"},
        )

    def build(self, **kwargs):
        kwargs.setdefault("stock_models", ["covet", "atv"])
        return build_winter_packs(
            game_dir=str(self.game_dir),
            out_dir=str(self.out_dir),
            client_dir=str(self.client_dir),
            **kwargs,
        )

    def stock(self):
        return read_zip(self.out_dir / STOCK_PACK_NAME)

    def mods(self):
        return read_zip(self.out_dir / MODS_PACK_NAME)


class WinterPackBuildTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = WinterPackFixture(self.tmp.name)

    def test_markers_and_pack_layout(self):
        summary = self.fixture.build()
        self.assertEqual(summary["stock_configs"], 5)
        self.assertEqual(summary["mod_configs"], 1)
        self.assertEqual(summary["skipped_no_tires"], 1)
        self.assertIn("covet/notires", summary["skipped_configs"])
        stock = self.fixture.stock()
        mods = self.fixture.mods()
        self.assertEqual(
            json.loads(stock["ke_config_pack.json"].decode("utf-8")),
            {"schema": 1, "kind": "ke_config_pack", "target": "stock"},
        )
        self.assertEqual(
            json.loads(mods["ke_config_pack.json"].decode("utf-8")),
            {"schema": 1, "kind": "ke_config_pack", "target": "mods"},
        )

        self.assertIn("vehicles/covet/ke_winter_base.pc", stock)
        self.assertIn("vehicles/covet/ke_winter_tuned.pc", stock)
        self.assertIn("vehicles/covet/ke_winter_stock_only.pc", stock)
        self.assertIn("vehicles/covet/ke_winter_overlay.pc", stock)
        self.assertIn("vehicles/atv/ke_winter_base.pc", stock)
        self.assertNotIn("vehicles/covet/ke_winter_notires.pc", stock)
        self.assertNotIn("vehicles/covet/ke_winter_ke_winter_old.pc", stock)
        self.assertNotIn("vehicles/covet/ke_winter_ignored.pc", stock)
        self.assertNotIn("vehicles/prop_car/ke_winter_prop.pc", stock)
        self.assertNotIn("vehicles/modcar/ke_winter_mod_cfg.pc", stock)
        self.assertFalse(any("ignored" in name for name in stock))
        self.assertFalse(any("prop_car" in name for name in stock))

        self.assertIn("vehicles/modcar/ke_winter_mod_cfg.pc", mods)
        self.assertIn("vehicles/modcar/info_ke_winter_mod_cfg.json", mods)
        self.assertFalse(any(name.endswith(".jbeam") for name in mods))
        self.assertFalse(any(name.startswith("vehicles/covet/") for name in mods))
        if Image is not None:
            self.assertIn("vehicles/covet/ke_winter_base.jpg", stock)
            self.assertIn("vehicles/covet/ke_winter_tuned.png", stock)
            self.assertIn("vehicles/covet/ke_winter_stock_only.jpg", stock)
            self.assertIn("vehicles/covet/ke_winter_overlay.jpg", stock)
            self.assertNotIn("vehicles/covet/ke_winter_notires.jpg", stock)
            self.assertFalse(
                any(name.startswith("vehicles/atv/ke_winter_base.")
                    and name.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))
                    for name in stock)
            )
            self.assertFalse(
                any("ignored." in name for name in stock)
            )
            self.assertIn("vehicles/modcar/ke_winter_mod_cfg.png", mods)
            self.assertFalse(
                any(name.endswith((".jpg", ".jpeg", ".jpg"))
                    and name.startswith("vehicles/modcar/ke_winter_mod_cfg")
                    for name in mods)
            )

    @unittest.skipIf(Image is None, "Pillow is not installed")
    def test_previews_are_copied_with_snowflake_badge(self):
        summary = self.fixture.build()
        self.assertEqual(summary["stock_previews"], 4)
        self.assertEqual(summary["mod_previews"], 1)
        self.assertEqual(summary["previews"], 5)
        stock = self.fixture.stock()
        mods = self.fixture.mods()

        for name, fmt in (
            ("vehicles/covet/ke_winter_base.jpg", "JPEG"),
            ("vehicles/covet/ke_winter_tuned.png", "PNG"),
            ("vehicles/covet/ke_winter_stock_only.jpg", "JPEG"),
            ("vehicles/covet/ke_winter_overlay.jpg", "JPEG"),
        ):
            with Image.open(io.BytesIO(stock[name])) as out_img:
                self.assertEqual(out_img.format, fmt)
                self.assertEqual(out_img.size, (200, 120))
                rgb = out_img.convert("RGB")
                # The badge sits in the top-right corner and contains black
                # snowflake pixels on the light preview background.
                corner = rgb.crop((140, 0, 200, 45))
                dark = [
                    px for px in image_pixels(corner)
                    if max(px) < 80
                ]
                self.assertGreater(len(dark), 20, name)
                # The rest of the preview stays untouched.
                left = rgb.crop((0, 0, 100, 120))
                light = [
                    px for px in image_pixels(left)
                    if min(px) > 180
                ]
                self.assertGreater(len(light), 10000, name)

        with Image.open(io.BytesIO(
                mods["vehicles/modcar/ke_winter_mod_cfg.png"])) as out_img:
            self.assertEqual(out_img.format, "PNG")
            rgb = out_img.convert("RGB")
            corner = rgb.crop((140, 0, 200, 45))
            self.assertTrue(
                any(max(px) < 80 for px in image_pixels(corner))
            )

    @unittest.skipIf(Image is None, "Pillow is not installed")
    def test_snowflake_badge_preserves_png_outside_corner(self):
        source = make_preview_bytes(
            "PNG", size=(200, 120), color=(240, 240, 240)
        )
        result = apply_snowflake_badge(source, ".png")
        with Image.open(io.BytesIO(source)) as src_img, \
                Image.open(io.BytesIO(result)) as out_img:
            self.assertEqual(src_img.mode, "RGB")
            self.assertEqual(out_img.mode, "RGB")
            self.assertEqual(src_img.size, out_img.size)
            out_rgb = out_img.convert("RGB")
            self.assertEqual(src_img.getpixel((0, 0)), out_rgb.getpixel((0, 0)))
            self.assertEqual(
                src_img.getpixel((100, 60)), out_rgb.getpixel((100, 60))
            )
            corner = out_rgb.crop((130, 0, 200, 60))
            dark = [px for px in image_pixels(corner) if max(px) < 60]
            self.assertGreater(len(dark), 20)

    def test_pc_replaces_only_tire_slots_and_keeps_text(self):
        self.fixture.build()
        stock = self.fixture.stock()
        base = stock["vehicles/covet/ke_winter_base.pc"].decode("utf-8")
        parts = tolerant(base)["parts"]
        self.assertEqual(
            parts["tire_F_13x5"], "ke_winter_tire_F_165_70_13_standard"
        )
        self.assertEqual(
            parts["tire_R_13x5"], "ke_winter_tire_R_165_70_13_standard"
        )
        self.assertEqual(parts["covet_body"], "covet_body")
        self.assertEqual(parts["wheel_F_4"], "ibishu_wheel_11a_13x5_F")
        self.assertIn('"$headlightPitchComp": 0.2', base)
        # Untouched text (indentation, trailing comma, comment).
        self.assertIn('"covet_body": "covet_body",\n', base)

        tuned = stock["vehicles/covet/ke_winter_tuned.pc"].decode("utf-8")
        self.assertIn("// keep this comment", tuned)
        self.assertIn(
            '"tire_F_13x5" :  '
            '"ke_winter_tire_F_165_70_13_standard" ,',
            tuned,
        )
        self.assertIn('"tire_R_13x5": "",', tuned)
        self.assertIn('"$b": 2\n    "$c": 3,', tuned)
        # Structural extraction still sees the untouched body slot.
        from scripts.build_winter_packs import _collect_pc_tire_slots
        slots = {slot: value for slot, value, _s, _e
                 in _collect_pc_tire_slots(tuned, "test")}
        self.assertEqual(slots["tire_R_13x5"], "")
        self.assertEqual(slots["tire_F_13x5"],
                         "ke_winter_tire_F_165_70_13_standard")

        mod_pc = self.fixture.mods()["vehicles/modcar/ke_winter_mod_cfg.pc"]
        mod_parts = tolerant(mod_pc.decode("utf-8"))["parts"]
        self.assertEqual(
            mod_parts["tire_F_15"], "ke_winter_tire_F_mod_standard"
        )
        self.assertEqual(mod_parts["wheel_F_15"], "mod_wheel")

    def test_atv_custom_tire_slot_and_non_tires(self):
        self.fixture.build()
        stock = self.fixture.stock()
        atv_text = stock["vehicles/atv/ke_winter_base.pc"].decode("utf-8")
        slots = {
            slot: value for slot, value, _s, _e
            in collect_pc_slots(atv_text, "atv")
        }
        self.assertEqual(
            slots["atv_tire_F"], "ke_winter_custom_atv_tire_part"
        )
        # Non-tire parts carry frictionCoef or tire-like key names but keep
        # their original references.
        self.assertEqual(slots["atv_body"], "atv_body")
        self.assertEqual(slots["atv_wheeldata_F"], "atv_wheeldata_F")

        jbeams = {
            name: data for name, data in stock.items()
            if name.endswith(".jbeam")
        }
        atv_files = [
            (name, data) for name, data in jbeams.items()
            if name.startswith("vehicles/common/ke_winter_tires/")
            and "atv" in name
        ]
        self.assertEqual(len(atv_files), 1)
        parts = dict(extract_jbeam_parts(atv_files[0][1].decode("utf-8")))
        self.assertEqual(set(parts), {"ke_winter_custom_atv_tire_part"})
        block = parts["ke_winter_custom_atv_tire_part"]
        self.assertIn('"slotType": "atv_tire_F"', block)
        self.assertIn('"atv_custom_tire_mesh"', block)
        for key, value in WINTER_TIRE_COEFS.items():
            self.assertIn(f'"{key}": {"%.10g" % value}', block)
        # Wheeldata/body must not get winter copies.
        for name, data in jbeams.items():
            for part_name, _block in extract_jbeam_parts(
                    data.decode("utf-8")):
                self.assertNotIn("wheeldata", part_name)
                self.assertNotIn("atv_body", part_name)

    def test_info_files_are_copied_and_overlays_merged(self):
        self.fixture.build()
        stock = self.fixture.stock()
        # Stock-only info is copied unchanged.
        self.assertEqual(
            stock["vehicles/covet/info_ke_winter_stock_only.json"],
            b'{"Power": 71}\n',
        )
        # Overlay zip with only info_base.json updates the existing config.
        self.assertEqual(
            stock["vehicles/covet/info_ke_winter_base.json"],
            b'{"Power": 75}\n',
        )
        # New overlay config gets its own info file.
        self.assertEqual(
            stock["vehicles/covet/info_ke_winter_overlay.json"],
            b'{"Power": 90}\n',
        )
        # No source info file -> no generated info file.
        self.assertNotIn("vehicles/covet/info_ke_winter_tuned.json", stock)
        self.assertEqual(
            self.fixture.mods()["vehicles/modcar/info_ke_winter_mod_cfg.json"],
            b'{"Power": 300}\n',
        )

    def test_winter_tire_jbeams_are_renamed_and_tuned(self):
        summary = self.fixture.build()
        self.assertEqual(summary["tire_parts"], 4)
        stock = self.fixture.stock()
        common_name = (
            "vehicles/common/tires/tires_13/tires_F_13x5/"
            "ke_winter_tires_F_13x5_standard.jbeam"
        )
        self.assertIn(common_name, stock)
        common = dict(extract_jbeam_parts(stock[common_name].decode("utf-8")))
        self.assertEqual(
            set(common),
            {
                "ke_winter_tire_F_165_70_13_standard",
                "ke_winter_tire_R_165_70_13_standard",
            },
        )
        front = common["ke_winter_tire_F_165_70_13_standard"]
        self.assertIn('"slotType": "tire_F_13x5"', front)
        self.assertIn('"tire_mesh_front"', front)
        self.assertIn("// comment friction", front)
        for key, value in WINTER_TIRE_COEFS.items():
            self.assertIn(f'"{key}": {"%.10g" % value}', front)
        self.assertNotIn('"frictionCoef": 1.0', front)
        rear = common["ke_winter_tire_R_165_70_13_standard"]
        self.assertIn('"slotType": "tire_R_13x5"', rear)
        self.assertIn('"tire_mesh_rear"', rear)
        self.assertIn('"frictionCoef": 1.45', rear)

        extra_jbeams = [
            name for name in stock
            if name.startswith("vehicles/common/ke_winter_tires/")
        ]
        self.assertEqual(len(extra_jbeams), 2)
        all_extra_parts = {}
        for name in extra_jbeams:
            all_extra_parts.update(
                dict(extract_jbeam_parts(stock[name].decode("utf-8")))
            )
        self.assertEqual(
            set(all_extra_parts),
            {"ke_winter_tire_F_mod_standard",
             "ke_winter_custom_atv_tire_part"},
        )
        mod_block = all_extra_parts["ke_winter_tire_F_mod_standard"]
        self.assertIn('"slotType": "tire_F_15"', mod_block)
        self.assertIn('"tire_mesh_mod"', mod_block)
        self.assertIn('"frictionCoef": 1.45', mod_block)

    def test_tire_overrides_global_and_per_part(self):
        summary = self.fixture.build(
            tire_overrides={
                "*": {"treadCoef": 0.55},
                "tire_F_165_70_13_standard": {"frictionCoef": 1.9},
                "ke_winter_tire_R_165_70_13_standard": {"softnessCoef": 0.9},
            },
            coefs={"fullLoadCoef": 0.66},
        )
        self.assertEqual(summary["tire_parts"], 4)
        stock = self.fixture.stock()
        common = dict(extract_jbeam_parts(
            stock["vehicles/common/tires/tires_13/tires_F_13x5/"
                  "ke_winter_tires_F_13x5_standard.jbeam"].decode("utf-8")
        ))
        front = common["ke_winter_tire_F_165_70_13_standard"]
        self.assertIn('"frictionCoef": 1.9', front)
        self.assertIn('"treadCoef": 0.55', front)
        self.assertIn('"fullLoadCoef": 0.66', front)
        rear = common["ke_winter_tire_R_165_70_13_standard"]
        self.assertIn('"frictionCoef": 1.45', rear)
        self.assertIn('"treadCoef": 0.55', rear)
        self.assertIn('"softnessCoef": 0.9', rear)
        self.assertIn('"fullLoadCoef": 0.66', rear)

    def test_repeated_run_is_idempotent(self):
        self.fixture.build()
        stock_path = self.fixture.out_dir / STOCK_PACK_NAME
        mods_path = self.fixture.out_dir / MODS_PACK_NAME
        first_stock = stock_path.read_bytes()
        first_mods = mods_path.read_bytes()
        self.fixture.build()
        self.assertEqual(stock_path.read_bytes(), first_stock)
        self.assertEqual(mods_path.read_bytes(), first_mods)
        # Output zips fed back as active client mods must be ignored, so no
        # double-prefixed configs or tires appear.
        write_zip(
            self.fixture.client_dir / STOCK_PACK_NAME,
            read_zip(stock_path),
        )
        write_zip(
            self.fixture.client_dir / MODS_PACK_NAME,
            read_zip(mods_path),
        )
        self.fixture.build()
        stock = self.fixture.stock()
        self.assertFalse(
            any("ke_winter_ke_winter_" in name for name in stock)
        )
        self.assertEqual(stock_path.read_bytes(), first_stock)
        self.assertEqual(mods_path.read_bytes(), first_mods)

    def test_unknown_tire_part_fails_clearly_without_writing(self):
        write_zip(
            self.fixture.vehicles_dir / "covet.zip",
            {
                "vehicles/covet/broken.pc": (
                    '{"format":2,"parts":'
                    '{"tire_F_13x5":"tire_F_ghost"}}'
                ),
            },
        )
        self.fixture.out_dir.mkdir(parents=True)
        sentinel = self.fixture.out_dir / STOCK_PACK_NAME
        sentinel.write_bytes(b"OLD")
        with self.assertRaises(BuildError) as ctx:
            self.fixture.build()
        message = str(ctx.exception)
        self.assertIn("tire_F_ghost", message)
        self.assertIn("broken", message)
        self.assertEqual(sentinel.read_bytes(), b"OLD")
        self.assertFalse((self.fixture.out_dir / MODS_PACK_NAME).exists())

    def test_exclude_configs_skips_selected_pc(self):
        write_zip(
            self.fixture.vehicles_dir / "covet.zip",
            {
                "vehicles/covet/broken.pc": (
                    '{"format":2,"parts":'
                    '{"tire_F_13x5":"tire_F_ghost"}}'
                ),
                "vehicles/covet/good.pc": STOCK_PC,
            },
        )
        summary = self.fixture.build(
            exclude_configs=["covet/broken.pc", "covet/nothing"]
        )
        # good + client overlay + stock atv config
        self.assertEqual(summary["stock_configs"], 3)
        stock = self.fixture.stock()
        self.assertIn("vehicles/covet/ke_winter_good.pc", stock)
        self.assertNotIn("vehicles/covet/ke_winter_broken.pc", stock)

    def test_malformed_pc_fails_clearly(self):
        write_zip(
            self.fixture.vehicles_dir / "covet.zip",
            {"vehicles/covet/bad.pc": '{"format":2,"parts":'},
        )
        with self.assertRaises(BuildError) as ctx:
            self.fixture.build()
        self.assertIn("bad.pc", str(ctx.exception))

    def test_broken_irrelevant_jbeam_is_skipped(self):
        write_zip(
            self.fixture.client_dir / "BrokenJbeam.zip",
            {
                # Mentions a referenced (non-tire) part, then has invalid
                # top-level syntax; must not abort the build.
                "vehicles/modcar/broken_extra.jbeam": (
                    '{"covet_body": {"slotType": "covet_body"}}\n'
                    '"stray_top_level": {}\n'
                ),
                # Broken file with no referenced part names is skipped by
                # the fast pre-check without counting a parse error.
                "vehicles/modcar/broken_unrelated.jbeam": (
                    '{"not_referenced_anywhere": {"slotType": "x"}}\n'
                    '"also_stray": {}\n'
                ),
            },
        )
        summary = self.fixture.build()
        self.assertEqual(summary["jbeam_parse_errors"], 1)
        self.assertEqual(len(summary["jbeam_parse_error_files"]), 1)
        self.assertIn("broken_extra.jbeam", summary["jbeam_parse_error_files"][0])
        stock = self.fixture.stock()
        self.assertIn("vehicles/covet/ke_winter_base.pc", stock)
        self.assertIn("vehicles/atv/ke_winter_base.pc", stock)

    def test_nested_wheel_tire_slots_are_injected(self):
        wheel_jbeam = """{
"steelwheel_test_F": {
    "slotType": "wheel_F_8",
    "slots2": [
        ["name", "allowTypes", "denyTypes", "default", "description"],
        ["tire_F_16_5x7_75", ["tire_F_16_5x7_75"], [], "tire_F_37x12_5R16_5_MTHD", "Front Tires"],
        ["starlander_hubcap_F", ["starlander_hubcap_F"], [], "", "Front Hubcaps"],
    ],
},
"steelwheel_old_R": {
    "slotType": "wheel_R_8",
    "slots": [
        ["type", "default", "description"]
        ["hubcap_R_17_alt", "", "Rear Hubcaps"],
        ["tire_R_16_5x7_75", "tire_R_test_default", "Rear Tires"],
    ],
},
"badwheel_F": {
    "slotType": "wheel_F_9",
    "slots2": [
        ["name", "allowTypes", "denyTypes", "default", "description"],
        ["tire_F_missing_slot", ["tire_F_missing_slot"], [], "tire_missing_default", "Front Tires"],
    ],
},
}
"""
        tire_jbeam = """{
"tire_F_37x12_5R16_5_MTHD": {
    "slotType": "tire_F_16_5x7_75",
    "flexbodies": [["starlander_tire_front_mesh", ["wheel_FL"], [], {}]],
    "pressureWheels": [
        {"frictionCoef": 1}, {"slidingFrictionCoef": 0.95},
        {"treadCoef": 0.8}, {"noLoadCoef": 1.2},
        {"fullLoadCoef": 0.45}, {"softnessCoef": 0.5},
    ],
},
"tire_R_test_default": {
    "slotType": "tire_R_16_5x7_75",
    "flexbodies": [["starlander_tire_rear_mesh", ["wheel_RL"], [], {}]],
    "pressureWheels": [
        {"frictionCoef": 1}, {"slidingFrictionCoef": 0.95},
        {"treadCoef": 0.8}, {"noLoadCoef": 1.2},
        {"fullLoadCoef": 0.45}, {"softnessCoef": 0.5},
    ],
},
}
"""
        wrapped = """{
  "format": 2,
  "parts": {
    "starlander_wheel_F": "steelwheel_test_F",
    "starlander_wheel_R": "steelwheel_old_R",
    "starlander_body": "starlander_body"
  }
}
"""
        flat = (
            '{\n'
            '"starlander_wheel_F":"steelwheel_test_F",\n'
            '"starlander_wheel_R":"steelwheel_old_R"\n'
            '"starlander_body":"starlander_body"\n'
            '}\n'
        )
        missing = (
            '{"parts":{'
            '"starlander_wheel_F":"badwheel_F"}}'
        )
        write_zip(
            self.fixture.vehicles_dir / "starlander.zip",
            {
                "vehicles/starlander/base.pc": wrapped,
                "vehicles/starlander/flat.pc": flat,
                "vehicles/starlander/missing.pc": missing,
                "vehicles/starlander/starlander_wheels.jbeam": wheel_jbeam,
                "vehicles/starlander/starlander_tires.jbeam": tire_jbeam,
            },
        )
        summary = self.fixture.build(
            stock_models=["covet", "atv", "starlander"]
        )
        stock = self.fixture.stock()
        for cfg in ("base", "flat"):
            out = stock[f"vehicles/starlander/ke_winter_{cfg}.pc"].decode(
                "utf-8"
            )
            slots = {
                slot: value for slot, value, _s, _e
                in collect_pc_slots(out, f"starlander/{cfg}")
            }
            self.assertEqual(
                slots["tire_F_16_5x7_75"],
                "ke_winter_tire_F_37x12_5R16_5_MTHD",
            )
            self.assertEqual(
                slots["tire_R_16_5x7_75"],
                "ke_winter_tire_R_test_default",
            )
            self.assertEqual(slots["starlander_wheel_F"], "steelwheel_test_F")
            self.assertEqual(slots["starlander_wheel_R"], "steelwheel_old_R")
        self.assertNotIn("vehicles/starlander/ke_winter_missing.pc", stock)
        reason = summary["skipped_reasons"]["starlander/missing"]
        self.assertIn("tire_missing_default", reason)

        winter_parts = {}
        for name, data in stock.items():
            if name.endswith(".jbeam"):
                winter_parts.update(
                    dict(extract_jbeam_parts(data.decode("utf-8")))
                )
        self.assertIn("ke_winter_tire_F_37x12_5R16_5_MTHD", winter_parts)
        self.assertIn("ke_winter_tire_R_test_default", winter_parts)
        front = winter_parts["ke_winter_tire_F_37x12_5R16_5_MTHD"]
        self.assertIn('"starlander_tire_front_mesh"', front)
        self.assertIn('"frictionCoef": 1.45', front)

    def test_unknown_tire_non_stock_fails(self):
        write_zip(
            self.fixture.client_dir / "BadMod.zip",
            {
                "vehicles/badmod/bad.pc": (
                    '{"format":2,"parts":'
                    '{"tire_F_15":"tire_F_missing_mod"}}'
                ),
            },
        )
        with self.assertRaises(BuildError) as ctx:
            self.fixture.build()
        self.assertIn("tire_F_missing_mod", str(ctx.exception))
        self.assertFalse((self.fixture.out_dir / STOCK_PACK_NAME).exists())


class WinterPackHelpersTests(unittest.TestCase):
    def test_transform_pc_wrapped_and_legacy_flat(self):
        text = '{"parts":{"tire_F_1":"tire_orig","body":"body"}}'
        new_text, refs = transform_pc(text, "synthetic.pc")
        self.assertEqual(refs, [("tire_F_1", "tire_orig")])
        self.assertIn('"tire_F_1":"ke_winter_tire_orig"', new_text)
        self.assertIn('"body":"body"', new_text)

        # Old stock layout: part slots directly at the root, with missing
        # commas like BeamNG's own pickup configs.
        flat = (
            '{\n'
            '"body":"pickup_body"\n'
            '"tire_F_16x7":"tire_F_225_75_16_alt_standard",\n'
            '"tire_R_16x7":"tire_R_225_75_16_alt_standard"\n'
            '"frame":"pickup_frame"\n'
            '}\n'
        )
        flat_out, flat_refs = transform_pc(flat, "legacy.pc")
        self.assertEqual(
            flat_refs,
            [
                ("tire_F_16x7", "tire_F_225_75_16_alt_standard"),
                ("tire_R_16x7", "tire_R_225_75_16_alt_standard"),
            ],
        )
        self.assertIn(
            '"tire_F_16x7":"ke_winter_tire_F_225_75_16_alt_standard",',
            flat_out,
        )
        self.assertIn('"body":"pickup_body"\n', flat_out)
        self.assertIn('"frame":"pickup_frame"\n', flat_out)

        with self.assertRaises(BuildError):
            transform_pc('{"parts":{"tire_F_1":123}}', "bad.pc")
        with self.assertRaises(BuildError):
            transform_pc('{"parts":123}', "bad.pc")

    def test_transform_pc_uses_resolved_tire_parts_not_slot_prefix(self):
        text = (
            '{"parts":{'
            '"atv_tire_F":"custom_part",'
            '"atv_body":"atv_body",'
            '"atv_wheeldata_F":"atv_wheeldata_F"}}'
        )
        out, refs = transform_pc(text, "atv.pc", tire_parts={"custom_part"})
        self.assertEqual(refs, [("atv_tire_F", "custom_part")])
        self.assertIn('"atv_tire_F":"ke_winter_custom_part"', out)
        self.assertIn('"atv_body":"atv_body"', out)
        self.assertIn('"atv_wheeldata_F":"atv_wheeldata_F"', out)

    def test_tire_part_classification(self):
        atv_parts = dict(extract_jbeam_parts(ATV_JBEAM))
        self.assertTrue(is_tire_part_block(
            "custom_atv_tire_part",
            atv_parts["custom_atv_tire_part"],
            ("atv_tire_F",),
        ))
        self.assertFalse(is_tire_part_block(
            "atv_wheeldata_F",
            atv_parts["atv_wheeldata_F"],
            ("atv_wheeldata_F",),
        ))
        self.assertFalse(is_tire_part_block(
            "atv_body", atv_parts["atv_body"], ("atv_body",)
        ))
        # A non-tire-looking name is still recognized by its real physics
        # coefficients (numeric frictionCoef + slidingFrictionCoef).
        grip_only = (
            '{"slotType":"custom_grip","pressureWheels":['
            '{"frictionCoef":1.0},{"slidingFrictionCoef":0.9}]}'
        )
        self.assertTrue(is_tire_part_block("plain_part", grip_only, ()))
        # Tire identity + multiple numeric tire coefficients is enough even
        # without pressureWheels; a spare-tire prop with a lone frictionCoef
        # in nodes stays untouched.
        tire_like = (
            '{"slotType":"custom_tire","nodes":[{"frictionCoef":1.0},'
            '{"treadCoef":0.8}]}'
        )
        self.assertTrue(is_tire_part_block("custom_tire", tire_like, ()))
        spare_prop = (
            '{"slotType":"x_sparetire","nodes":[{"frictionCoef":1.3}]}'
        )
        self.assertFalse(is_tire_part_block(
            "x_sparetire", spare_prop, ("x_sparetire",)
        ))

    def test_extract_jbeam_parts_handles_comments_and_multiple_parts(self):
        parts = dict(extract_jbeam_parts(COMMON_JBEAM))
        self.assertEqual(
            set(parts),
            {
                "tire_F_165_70_13_standard",
                "tire_R_165_70_13_standard",
                "unused_tire_part",
            },
        )
        self.assertIn('"slotType": "tire_F_13x5"', parts["tire_F_165_70_13_standard"])

    def test_default_stock_models_parsed_from_dashboard(self):
        models = load_default_stock_models()
        self.assertIn("covet", models)
        self.assertIn("pickup", models)
        self.assertNotIn("modcar", models)

    def test_cli_builds_packs(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = WinterPackFixture(tmp)
            out_dir = Path(tmp) / "cli-out"
            stdout = io.StringIO()
            stderr = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                code = main([
                    "--game-dir", str(fixture.game_dir),
                    "--client-dir", str(fixture.client_dir),
                    "--out-dir", str(out_dir),
                    "--stock-models", "covet", "atv",
                    "--friction-coef", "1.6",
                    "--tire-overrides",
                    '{"treadCoef": 0.52}',
                ])
            self.assertEqual(code, 0, stderr.getvalue())
            stock = read_zip(out_dir / STOCK_PACK_NAME)
            self.assertIn("vehicles/covet/ke_winter_base.pc", stock)
            self.assertIn("vehicles/atv/ke_winter_base.pc", stock)
            self.assertNotIn("vehicles/covet/ke_winter_notires.pc", stock)
            jbeam = stock[
                "vehicles/common/tires/tires_13/tires_F_13x5/"
                "ke_winter_tires_F_13x5_standard.jbeam"
            ].decode("utf-8")
            self.assertIn('"frictionCoef": 1.6', jbeam)
            self.assertIn('"treadCoef": 0.52', jbeam)
            self.assertIn(f"wrote {out_dir / STOCK_PACK_NAME}", stdout.getvalue())
            self.assertIn("1 skipped (no tires)", stdout.getvalue())
            self.assertIn("covet/notires", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
