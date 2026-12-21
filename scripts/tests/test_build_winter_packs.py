"""Tests for scripts/build_winter_packs.py on synthetic zip fixtures."""

import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from scripts.build_winter_packs import (
    BuildError,
    LEGACY_MODS_PACK_NAME,
    MOD_PACK_PREFIX,
    PREVIEW_EXTENSIONS,
    STOCK_PACK_NAME,
    WINTER_TIRE_COEFS,
    _clean_tolerant_json,
    _path_collision_suffix,
    apply_snowflake_badge,
    assign_mod_pack_names,
    build_winter_packs,
    collect_pc_slots,
    extract_jbeam_parts,
    is_ignored_client_zip,
    is_tire_part_block,
    load_default_stock_models,
    main,
    mark_winter_tire_name,
    mod_pack_name,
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
            if data is None:
                # Preview fixtures need Pillow; on a runner without Pillow they
                # are omitted and the preview-specific tests are skipped.
                continue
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

DONOR_R18_JBEAM = """{
"tire_R_255_40_18_sport": {
    "information": {"name": "donor rear sport"},
    "slotType": "tire_R_18x10",
    "flexbodies": [
        ["donor_18x10_mesh", ["wheel_RL"], [], {}],
    ],
    "pressureWheels": [
        {"frictionCoef": 1.0},
        {"slidingFrictionCoef": 0.98},
        {"treadCoef": 0.7},
        {"noLoadCoef": 1.2},
        {"fullLoadCoef": 0.5},
        {"softnessCoef": 0.5},
    ],
},
}
"""

DONOR_F14_JBEAM = """{
"tire_F_185_60_14_race": {
    "information": {"name": "donor front race"},
    "slotType": "tire_F_14x7",
    "flexbodies": [
        ["donor_14x7_mesh", ["wheel_FL"], [], {}],
    ],
    "pressureWheels": [
        {"frictionCoef": 1.0},
        {"slidingFrictionCoef": 0.98},
        {"treadCoef": 0.7},
        {"noLoadCoef": 1.2},
        {"fullLoadCoef": 0.5},
        {"softnessCoef": 0.5},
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
        write_zip(
            self.client_dir / "ModVan.zip",
            {
                "vehicles/modvan/van_cfg.pc": (
                    '{"format":2,"parts":{"tire_F_15":'
                    '"tire_F_mod_standard","wheel_F_15":"mod_wheel"}}'
                ),
                "vehicles/modvan/info_van_cfg.json": b'{"Power": 180}\n',
                "vehicles/modvan/van_cfg.jpg": make_preview_bytes("JPEG"),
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

    def mod(self, model):
        return read_zip(self.out_dir / mod_pack_name(model))


class WinterPackBuildTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = WinterPackFixture(self.tmp.name)

    def test_markers_and_pack_layout(self):
        summary = self.fixture.build()
        self.assertEqual(summary["stock_configs"], 5)
        self.assertEqual(summary["mod_configs"], 2)
        self.assertEqual(summary["skipped_no_tires"], 1)
        self.assertIn("covet/notires", summary["skipped_configs"])
        expected_previews = 1 if Image is not None else 0
        self.assertEqual(
            [
                (pack["model"], os.path.basename(pack["zip"]),
                 pack["configs"], pack["previews"])
                for pack in summary["mod_zips"]
            ],
            [
                ("modcar", "KunetskaWinterMod_modcar.zip", 1, expected_previews),
                ("modvan", "KunetskaWinterMod_modvan.zip", 1, expected_previews),
            ],
        )
        for pack in summary["mod_zips"]:
            self.assertEqual(
                pack["zip"],
                os.path.join(str(self.fixture.out_dir),
                             os.path.basename(pack["zip"])),
            )
        stock = self.fixture.stock()
        modcar = self.fixture.mod("modcar")
        modvan = self.fixture.mod("modvan")
        self.assertEqual(
            json.loads(stock["ke_config_pack.json"].decode("utf-8")),
            {"schema": 1, "kind": "ke_config_pack", "target": "stock"},
        )
        for mod_pack in (modcar, modvan):
            self.assertEqual(
                json.loads(mod_pack["ke_config_pack.json"].decode("utf-8")),
                {"schema": 1, "kind": "ke_config_pack", "target": "mods"},
            )
            self.assertFalse(
                any(name.endswith(".jbeam") for name in mod_pack)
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
        self.assertNotIn("vehicles/modvan/ke_winter_van_cfg.pc", stock)
        self.assertFalse(any("ignored" in name for name in stock))
        self.assertFalse(any("prop_car" in name for name in stock))

        self.assertIn("vehicles/modcar/ke_winter_mod_cfg.pc", modcar)
        self.assertIn("vehicles/modcar/info_ke_winter_mod_cfg.json", modcar)
        self.assertFalse(any(name.startswith("vehicles/covet/")
                             for name in modcar))
        self.assertFalse(any(name.startswith("vehicles/modvan/")
                             for name in modcar))
        self.assertIn("vehicles/modvan/ke_winter_van_cfg.pc", modvan)
        self.assertIn("vehicles/modvan/info_ke_winter_van_cfg.json", modvan)
        self.assertFalse(any(name.startswith("vehicles/covet/")
                             for name in modvan))
        self.assertFalse(any(name.startswith("vehicles/modcar/")
                             for name in modvan))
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
            self.assertIn("vehicles/modcar/ke_winter_mod_cfg.png", modcar)
            self.assertFalse(
                any(name.endswith((".jpg", ".jpeg", ".jpg"))
                    and name.startswith("vehicles/modcar/ke_winter_mod_cfg")
                    for name in modcar)
            )
            self.assertIn("vehicles/modvan/ke_winter_van_cfg.jpg", modvan)
            self.assertFalse(
                any(name.endswith((".png", ".jpeg", ".webp"))
                    and name.startswith("vehicles/modvan/ke_winter_van_cfg")
                    for name in modvan)
            )

    @unittest.skipIf(Image is None, "Pillow is not installed")
    def test_previews_are_copied_with_snowflake_badge(self):
        summary = self.fixture.build()
        self.assertEqual(summary["stock_previews"], 4)
        self.assertEqual(summary["mod_previews"], 2)
        self.assertEqual(summary["previews"], 6)
        stock = self.fixture.stock()
        modcar = self.fixture.mod("modcar")
        modvan = self.fixture.mod("modvan")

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

        for mod_pack, key, fmt in (
            (modcar, "vehicles/modcar/ke_winter_mod_cfg.png", "PNG"),
            (modvan, "vehicles/modvan/ke_winter_van_cfg.jpg", "JPEG"),
        ):
            with Image.open(io.BytesIO(mod_pack[key])) as out_img:
                self.assertEqual(out_img.format, fmt)
                rgb = out_img.convert("RGB")
                corner = rgb.crop((140, 0, 200, 45))
                dark = [px for px in image_pixels(corner) if max(px) < 80]
                self.assertGreater(len(dark), 20, key)
                left = rgb.crop((0, 0, 100, 120))
                light = [px for px in image_pixels(left) if min(px) > 180]
                self.assertGreater(len(light), 10000, key)

    @unittest.skipIf(Image is None, "Pillow is not installed")
    def test_snowflake_badge_resizes_large_jpeg_preview(self):
        source = make_preview_bytes(
            "JPEG", size=(2560, 1440), color=(235, 235, 235)
        )
        result = apply_snowflake_badge(source, ".jpg")
        with Image.open(io.BytesIO(result)) as out_img:
            self.assertEqual(out_img.format, "JPEG")
            width, height = out_img.size
            self.assertLessEqual(width, 800)
            self.assertLessEqual(height, 448)
            self.assertGreater(width, 600)
            self.assertGreater(height, 300)
            self.assertAlmostEqual(width / height, 16 / 9, delta=0.02)
            rgb = out_img.convert("RGB")
            dark = []
            for y in range(height // 2):
                for x in range(width // 2, width):
                    if max(rgb.getpixel((x, y))) < 80:
                        dark.append((x, y))
            self.assertGreater(len(dark), 100)
            xs = [x for x, _ in dark]
            ys = [y for _, y in dark]
            self.assertGreater(min(xs), width // 2)
            self.assertGreater(min(ys), 2)
            self.assertLess(max(xs), width - 2)
            self.assertLess(max(ys), height // 2)
            self.assertGreater(max(xs) - min(xs), 20)
            self.assertGreater(max(ys) - min(ys), 20)
            self.assertGreater(min(rgb.getpixel((0, 0))), 200)
            self.assertGreater(min(rgb.getpixel((width // 4, height // 4))), 200)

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

        mod_pc = self.fixture.mod("modcar")["vehicles/modcar/ke_winter_mod_cfg.pc"]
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
            self.fixture.mod("modcar")[
                "vehicles/modcar/info_ke_winter_mod_cfg.json"],
            b'{"Power": 300}\n',
        )
        self.assertEqual(
            self.fixture.mod("modvan")[
                "vehicles/modvan/info_ke_winter_van_cfg.json"],
            b'{"Power": 180}\n',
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

    def test_winter_tire_names_have_winter_tag(self):
        self.fixture.build()
        stock = self.fixture.stock()
        common_name = (
            "vehicles/common/tires/tires_13/tires_F_13x5/"
            "ke_winter_tires_F_13x5_standard.jbeam"
        )
        common = dict(extract_jbeam_parts(stock[common_name].decode("utf-8")))
        front = common["ke_winter_tire_F_165_70_13_standard"]
        self.assertIn('"name": "[Зима] front"', front)
        # The second part in COMMON_JBEAM has no information block at all.
        rear = common["ke_winter_tire_R_165_70_13_standard"]
        self.assertNotIn('"name"', rear)

        extra_jbeams = [
            name for name in stock
            if name.startswith("vehicles/common/ke_winter_tires/")
        ]
        all_extra = {}
        for name in extra_jbeams:
            all_extra.update(
                dict(extract_jbeam_parts(stock[name].decode("utf-8")))
            )
        self.assertIn('"name": "[Зима] ATV front tire"',
                      all_extra["ke_winter_custom_atv_tire_part"])
        self.assertIn('"name": "[Зима] mod front"',
                      all_extra["ke_winter_tire_F_mod_standard"])
        # Marking is idempotent and leaves parts without information untouched.
        tagged = ('{\n  "information": {"name": "[Зима] front"},\n'
                  '  "slotType": "tire_F_13x5"\n}')
        self.assertEqual(mark_winter_tire_name(tagged), tagged)
        no_info = '{\n  "slotType": "tire_F_13x5"\n}'
        self.assertEqual(mark_winter_tire_name(no_info), no_info)
        localized = (
            '{\n  "information": {\n'
            '    "name": {"txt": "ui.vehicleconfig.generic.tireName", '
            '"ctx": {"size": "145/80R10", '
            '"type": "ui.vehicleconfig.information.type.Front Tires"}}\n'
            '  },\n  "slotType": "tire_F_13x5"\n}'
        )
        marked = mark_winter_tire_name(localized)
        name = json.loads(marked)["information"]["name"]
        self.assertEqual(name["txt"], "ui.vehicleconfig.generic.tireName")
        self.assertEqual(name["ctx"]["size"], "[Зима] ")
        self.assertEqual(name["ctx"]["type"]["ctx"]["size"], "145/80R10")
        self.assertEqual(mark_winter_tire_name(marked), marked)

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
        first_summary = self.fixture.build()
        stock_path = self.fixture.out_dir / STOCK_PACK_NAME
        modcar_path = self.fixture.out_dir / mod_pack_name("modcar")
        modvan_path = self.fixture.out_dir / mod_pack_name("modvan")
        first_stock = stock_path.read_bytes()
        first_modcar = modcar_path.read_bytes()
        first_modvan = modvan_path.read_bytes()
        self.assertEqual(
            [pack["zip"] for pack in first_summary["mod_zips"]],
            [str(modcar_path), str(modvan_path)],
        )
        second_summary = self.fixture.build()
        self.assertEqual(second_summary["mod_zips"],
                         first_summary["mod_zips"])
        self.assertEqual(stock_path.read_bytes(), first_stock)
        self.assertEqual(modcar_path.read_bytes(), first_modcar)
        self.assertEqual(modvan_path.read_bytes(), first_modvan)
        # Output zips fed back as active client mods must be ignored, so no
        # double-prefixed configs or tires appear.
        self.assertTrue(is_ignored_client_zip(modcar_path.name))
        self.assertTrue(is_ignored_client_zip(modvan_path.name))
        for path in (stock_path, modcar_path, modvan_path):
            write_zip(
                self.fixture.client_dir / path.name,
                read_zip(path),
            )
        self.fixture.build()
        stock = self.fixture.stock()
        self.assertFalse(
            any("ke_winter_ke_winter_" in name for name in stock)
        )
        for model in ("modcar", "modvan"):
            mod_pack = self.fixture.mod(model)
            self.assertFalse(
                any("ke_winter_ke_winter_" in name for name in mod_pack)
            )
        self.assertEqual(stock_path.read_bytes(), first_stock)
        self.assertEqual(modcar_path.read_bytes(), first_modcar)
        self.assertEqual(modvan_path.read_bytes(), first_modvan)

    def test_stale_mod_packs_are_removed_after_successful_build(self):
        out = self.fixture.out_dir
        out.mkdir(parents=True)
        legacy = out / LEGACY_MODS_PACK_NAME
        legacy.write_bytes(b"OLD")
        stale = out / "KunetskaWinterMod_old.zip"
        stale.write_bytes(b"OLD")
        unrelated = out / "notes.txt"
        unrelated.write_text("keep me", encoding="utf-8")
        other_zip = out / "OtherMod.zip"
        other_zip.write_bytes(b"keep me")
        summary = self.fixture.build()
        self.assertFalse(legacy.exists())
        self.assertFalse(stale.exists())
        self.assertEqual(unrelated.read_text(encoding="utf-8"), "keep me")
        self.assertTrue(other_zip.is_file())
        self.assertTrue((out / STOCK_PACK_NAME).is_file())
        for pack in summary["mod_zips"]:
            self.assertTrue(Path(pack["zip"]).is_file(), pack["zip"])

    def test_empty_mod_records_writes_no_mod_zips(self):
        for name in ("ModCar.zip", "ModVan.zip"):
            (self.fixture.client_dir / name).unlink()
        self.fixture.out_dir.mkdir(parents=True)
        legacy = self.fixture.out_dir / LEGACY_MODS_PACK_NAME
        legacy.write_bytes(b"OLD")
        stale = self.fixture.out_dir / "KunetskaWinterMod_old.zip"
        stale.write_bytes(b"OLD")
        summary = self.fixture.build()
        self.assertEqual(summary["mod_configs"], 0)
        self.assertEqual(summary["mod_zips"], [])
        self.assertEqual(summary["mod_previews"], 0)
        self.assertEqual(summary["previews"], summary["stock_previews"])
        self.assertFalse(legacy.exists())
        self.assertFalse(stale.exists())
        self.assertEqual(
            list(self.fixture.out_dir.glob(MOD_PACK_PREFIX + "*.zip")), []
        )
        self.assertTrue(
            (self.fixture.out_dir / STOCK_PACK_NAME).is_file()
        )

    def test_model_pack_names_sanitize_and_collisions(self):
        self.assertEqual(
            mod_pack_name("1GazNexKV"), "KunetskaWinterMod_1GazNexKV.zip"
        )
        self.assertEqual(
            mod_pack_name("a b/c"), "KunetskaWinterMod_a_b_c.zip"
        )
        self.assertEqual(
            mod_pack_name(""), "KunetskaWinterMod_model.zip"
        )
        names = assign_mod_pack_names(["weird car", "weird@car", "weird_car"])
        self.assertEqual(
            names["weird car"], "KunetskaWinterMod_weird_car.zip"
        )
        self.assertEqual(
            names["weird@car"], "KunetskaWinterMod_weird_car_2.zip"
        )
        self.assertEqual(
            names["weird_car"], "KunetskaWinterMod_weird_car_3.zip"
        )

    def test_weird_model_names_get_separate_collision_safe_packs(self):
        pc = (
            '{"format":2,"parts":{"tire_F_15":'
            '"tire_F_mod_standard","wheel_F_15":"mod_wheel"}}'
        )
        for model in ("weird car", "weird@car"):
            write_zip(
                self.fixture.client_dir / f"Mod-{model}.zip",
                {f"vehicles/{model}/cfg.pc": pc},
            )
        summary = self.fixture.build()
        by_model = {pack["model"]: pack for pack in summary["mod_zips"]}
        weird_space = by_model["weird car"]
        weird_at = by_model["weird@car"]
        self.assertEqual(
            os.path.basename(weird_space["zip"]),
            "KunetskaWinterMod_weird_car.zip",
        )
        self.assertEqual(
            os.path.basename(weird_at["zip"]),
            "KunetskaWinterMod_weird_car_2.zip",
        )
        pack_space = read_zip(weird_space["zip"])
        pack_at = read_zip(weird_at["zip"])
        self.assertIn("vehicles/weird car/ke_winter_cfg.pc", pack_space)
        self.assertFalse(
            any(name.startswith("vehicles/weird@car/") for name in pack_space)
        )
        self.assertIn("vehicles/weird@car/ke_winter_cfg.pc", pack_at)
        self.assertFalse(
            any(name.startswith("vehicles/weird car/") for name in pack_at)
        )
        for pack in (pack_space, pack_at):
            self.assertEqual(
                json.loads(pack["ke_config_pack.json"].decode("utf-8")),
                {"schema": 1, "kind": "ke_config_pack", "target": "mods"},
            )
            self.assertFalse(any(name.endswith(".jbeam") for name in pack))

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
        legacy = self.fixture.out_dir / LEGACY_MODS_PACK_NAME
        legacy.write_bytes(b"OLD_LEGACY")
        old_mod = self.fixture.out_dir / "KunetskaWinterMod_old.zip"
        old_mod.write_bytes(b"OLD_MOD")
        old_modcar = self.fixture.out_dir / mod_pack_name("modcar")
        old_modcar.write_bytes(b"OLD_MODCAR")
        with self.assertRaises(BuildError) as ctx:
            self.fixture.build()
        message = str(ctx.exception)
        self.assertIn("tire_F_ghost", message)
        self.assertIn("broken", message)
        self.assertEqual(sentinel.read_bytes(), b"OLD")
        self.assertEqual(legacy.read_bytes(), b"OLD_LEGACY")
        self.assertEqual(old_mod.read_bytes(), b"OLD_MOD")
        self.assertEqual(old_modcar.read_bytes(), b"OLD_MODCAR")
        self.assertFalse(
            (self.fixture.out_dir / mod_pack_name("modvan")).exists()
        )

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

    def test_missing_tire_donor_clones_sport_tire(self):
        common_path = self.fixture.vehicles_dir / "common.zip"
        common = read_zip(common_path)
        common[
            "vehicles/common/tires/tires_18/tires_18x10/"
            "tires_R_18x10_sport.jbeam"
        ] = DONOR_R18_JBEAM
        write_zip(common_path, common)
        write_zip(
            self.fixture.vehicles_dir / "donorcar.zip",
            {
                "vehicles/donorcar/base.pc": (
                    '{"format":2,"parts":{'
                    '"tire_R_18x10":"tire_R_255_40_18_race",'
                    '"donorcar_body":"donorcar_body"}}'
                ),
            },
        )
        summary = self.fixture.build(
            stock_models=["covet", "atv", "donorcar"]
        )
        self.assertEqual(
            summary["donor_fallbacks"],
            [{"part": "tire_R_255_40_18_race",
              "donor": "tire_R_255_40_18_sport"}],
        )
        self.assertEqual(summary["donor_parts"], 1)
        stock = self.fixture.stock()
        pc = stock["vehicles/donorcar/ke_winter_base.pc"].decode("utf-8")
        slots = {
            slot: value for slot, value, _s, _e
            in collect_pc_slots(pc, "donorcar")
        }
        self.assertEqual(
            slots["tire_R_18x10"], "ke_winter_tire_R_255_40_18_race"
        )
        winter_parts = {}
        for name, data in stock.items():
            if name.endswith(".jbeam"):
                winter_parts.update(
                    dict(extract_jbeam_parts(data.decode("utf-8")))
                )
        part_name = "ke_winter_tire_R_255_40_18_race"
        self.assertIn(part_name, winter_parts)
        block = winter_parts[part_name]
        self.assertIn('"donor_18x10_mesh"', block)
        self.assertIn('"slotType": "tire_R_18x10"', block)
        for key, value in WINTER_TIRE_COEFS.items():
            self.assertIn(f'"{key}": {"%.10g" % value}', block)
        self.assertNotIn('"frictionCoef": 1.0', block)
        self.assertIn(
            "vehicles/common/tires/tires_18/tires_18x10/"
            "ke_winter_tires_R_18x10_sport.jbeam",
            stock,
        )

    def test_missing_tire_donor_overrides_slot_type(self):
        common_path = self.fixture.vehicles_dir / "common.zip"
        common = read_zip(common_path)
        common[
            "vehicles/common/tires/tires_14/tires_14x7/"
            "tires_F_14x7_race.jbeam"
        ] = DONOR_F14_JBEAM
        write_zip(common_path, common)
        write_zip(
            self.fixture.vehicles_dir / "donorcar.zip",
            {
                "vehicles/donorcar/base.pc": (
                    '{"format":2,"parts":{'
                    '"tire_F_DT_14x7":"tire_F_DT_190_14_22_race",'
                    '"donorcar_body":"donorcar_body"}}'
                ),
            },
        )
        summary = self.fixture.build(
            stock_models=["covet", "atv", "donorcar"]
        )
        self.assertEqual(
            summary["donor_fallbacks"],
            [{"part": "tire_F_DT_190_14_22_race",
              "donor": "tire_F_185_60_14_race"}],
        )
        self.assertEqual(summary["donor_parts"], 1)
        stock = self.fixture.stock()
        pc = stock["vehicles/donorcar/ke_winter_base.pc"].decode("utf-8")
        slots = {
            slot: value for slot, value, _s, _e
            in collect_pc_slots(pc, "donorcar")
        }
        self.assertEqual(
            slots["tire_F_DT_14x7"],
            "ke_winter_tire_F_DT_190_14_22_race",
        )
        winter_parts = {}
        for name, data in stock.items():
            if name.endswith(".jbeam"):
                winter_parts.update(
                    dict(extract_jbeam_parts(data.decode("utf-8")))
                )
        part_name = "ke_winter_tire_F_DT_190_14_22_race"
        self.assertIn(part_name, winter_parts)
        block = winter_parts[part_name]
        self.assertIn('"donor_14x7_mesh"', block)
        self.assertIn('"slotType": "tire_F_DT_14x7"', block)
        self.assertNotIn('"slotType": "tire_F_14x7"', block)
        for key, value in WINTER_TIRE_COEFS.items():
            self.assertIn(f'"{key}": {"%.10g" % value}', block)

    @unittest.skipIf(Image is None, "Pillow is not installed")
    def test_preview_fallback_picks_stock_preview(self):
        stock_preview = make_preview_bytes("JPEG", color=(235, 235, 235))
        tuning_preview = make_preview_bytes("JPEG", color=(90, 90, 90))
        write_zip(
            self.fixture.client_dir / "ModGaz.zip",
            {
                "vehicles/1GazNexKV/Evotech 2.7 gruz 200.pc": STOCK_PC,
                "vehicles/1GazNexKV/Mystery setup.pc": STOCK_PC,
                "vehicles/1GazNexKV/Evotech 2.7 Stock.jpg": stock_preview,
                "vehicles/1GazNexKV/Evotech 2.7 Tuning.jpg": tuning_preview,
            },
        )
        summary = self.fixture.build()
        packs = {pack["model"]: pack for pack in summary["mod_zips"]}
        pack_info = packs["1GazNexKV"]
        self.assertEqual(pack_info["configs"], 2)
        self.assertEqual(pack_info["previews"], 1)
        self.assertEqual(len(summary["preview_fallbacks"]), 1)
        fallback = summary["preview_fallbacks"][0]
        self.assertEqual(fallback["config"], "Evotech 2.7 gruz 200")
        self.assertEqual(fallback["preview"], "Evotech 2.7 Stock.jpg")
        pack = read_zip(pack_info["zip"])
        preview_name = (
            "vehicles/1GazNexKV/ke_winter_Evotech 2.7 gruz 200.jpg"
        )
        self.assertIn(preview_name, pack)
        with Image.open(io.BytesIO(pack[preview_name])) as out_img:
            self.assertEqual(out_img.format, "JPEG")
            rgb = out_img.convert("RGB")
            # The Stock preview is light; Tuning is dark.
            self.assertGreater(min(rgb.getpixel((10, 60))), 200)
            corner = rgb.crop((140, 0, 200, 45))
            dark = [px for px in image_pixels(corner) if max(px) < 80]
            self.assertGreater(len(dark), 20)
        self.assertIn(
            "vehicles/1GazNexKV/ke_winter_Mystery setup.pc", pack
        )
        self.assertFalse(
            any(name.startswith("vehicles/1GazNexKV/ke_winter_Mystery setup.")
                and name.lower().endswith(PREVIEW_EXTENSIONS)
                for name in pack)
        )

    def test_cli_jbeam_collision_suffix_is_independent_of_hashseed(self):
        collide_a = """{
"tire_F_col_a": {
    "information": {"name": "collision A"},
    "slotType": "tire_F_14",
    "flexbodies": [["mesh_a", ["wheel_FL"], [], {}]],
    "pressureWheels": [
        {"frictionCoef": 1.0},
        {"slidingFrictionCoef": 0.9},
        {"treadCoef": 0.7},
        {"noLoadCoef": 1.2},
        {"fullLoadCoef": 0.5},
        {"softnessCoef": 0.4},
    ],
},
}
"""
        collide_b = """{
"tire_F_col_b": {
    "information": {"name": "collision B"},
    "slotType": "tire_F_14",
    "flexbodies": [["mesh_b", ["wheel_FL"], [], {}]],
    "pressureWheels": [
        {"frictionCoef": 1.0},
        {"slidingFrictionCoef": 0.9},
        {"treadCoef": 0.7},
        {"noLoadCoef": 1.2},
        {"fullLoadCoef": 0.5},
        {"softnessCoef": 0.4},
    ],
},
}
"""
        repo_root = Path(__file__).resolve().parents[2]
        script = repo_root / "scripts" / "build_winter_packs.py"
        outputs = []
        with tempfile.TemporaryDirectory() as tmp:
            fixture = WinterPackFixture(Path(tmp) / "src")
            modcar_zip = fixture.client_dir / "ModCar.zip"
            entries = read_zip(modcar_zip)
            # Both source paths sanitize to the same winter pack path.
            entries["vehicles/modcar/col a.jbeam"] = collide_a
            entries["vehicles/modcar/col_a.jbeam"] = collide_b
            entries["vehicles/modcar/collide.pc"] = (
                '{"format":2,"parts":{'
                '"tire_F_col_a":"tire_F_col_a",'
                '"tire_R_col_b":"tire_F_col_b"}}'
            )
            write_zip(modcar_zip, entries)
            for seed in ("1", "2"):
                out_dir = Path(tmp) / f"out-{seed}"
                env = os.environ.copy()
                env["PYTHONHASHSEED"] = seed
                proc = subprocess.run(
                    [
                        sys.executable,
                        str(script),
                        "--game-dir", str(fixture.game_dir),
                        "--client-dir", str(fixture.client_dir),
                        "--out-dir", str(out_dir),
                        "--stock-models", "covet", "atv",
                    ],
                    cwd=str(repo_root),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                outputs.append({
                    path.name: path.read_bytes()
                    for path in sorted(out_dir.glob("*.zip"))
                })
        self.assertEqual(len(outputs[0]), 3)
        self.assertEqual(outputs[0], outputs[1])
        with zipfile.ZipFile(
            io.BytesIO(outputs[0][STOCK_PACK_NAME]), "r"
        ) as z:
            collided = [
                name for name in z.namelist() if "modcar__col_a" in name
            ]
        self.assertEqual(len(collided), 2)
        self.assertIn(
            "vehicles/common/ke_winter_tires/"
            "ke_winter_vehicles__modcar__col_a.jbeam",
            collided,
        )
        self.assertTrue(
            any(
                name.startswith(
                    "vehicles/common/ke_winter_tires/"
                    "ke_winter_vehicles__modcar__col_a_"
                ) and len(name.rsplit("_", 1)[-1]) == len("12345678.jbeam")
                and name.endswith(".jbeam")
                for name in collided
            ),
            collided,
        )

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
    def test_path_collision_suffix_is_deterministic(self):
        owner = ("ModCar.zip", "vehicles/modcar/tire.jbeam")
        suffix = _path_collision_suffix(owner)
        self.assertEqual(suffix, _path_collision_suffix(owner))
        self.assertEqual(
            suffix,
            hashlib.sha1(repr(owner).encode("utf-8")).hexdigest()[:8],
        )
        self.assertRegex(suffix, r"^[0-9a-f]{8}$")
        self.assertNotEqual(
            suffix,
            _path_collision_suffix(("Other.zip", "vehicles/modcar/tire.jbeam")),
        )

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
            previews = "1 previews" if Image is not None else "0 previews"
            self.assertIn(
                f"wrote {out_dir / mod_pack_name('modcar')}: "
                f"1 configs changed, {previews}",
                stdout.getvalue(),
            )
            self.assertIn(
                f"wrote {out_dir / mod_pack_name('modvan')}: "
                f"1 configs changed, {previews}",
                stdout.getvalue(),
            )
            self.assertIn("mod packs: 2", stdout.getvalue())
            self.assertIn("1 skipped (no tires)", stdout.getvalue())
            self.assertIn("covet/notires", stderr.getvalue())
            self.assertTrue((out_dir / mod_pack_name("modcar")).is_file())
            self.assertTrue((out_dir / mod_pack_name("modvan")).is_file())


if __name__ == "__main__":
    unittest.main()
