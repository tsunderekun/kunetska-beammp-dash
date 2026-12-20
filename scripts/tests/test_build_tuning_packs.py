"""Tests for scripts/build_tuning_packs.py on synthetic zip fixtures."""

import io
import json
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from scripts.build_tuning_packs import (
    DEFAULT_MOD_MODELS,
    DEFAULT_STOCK_MODELS,
    GT_CONFIG,
    MODS_PACK_NAME,
    PACK_MARKER_NAME,
    RACE_CONFIG,
    STOCK_PACK_NAME,
    apply_donor_parts,
    build_tuning_packs,
    is_ignored_tuning_zip,
    is_safe_part_key,
    main,
    parse_tolerant_json,
    parse_models_arg,
)
from scripts.build_winter_packs import BuildError

try:
    from PIL import Image
except ImportError:  # pragma: no cover - Pillow is optional for previews
    Image = None


def make_preview(fmt="JPEG", color=(210, 210, 210)):
    if Image is None:
        return b"fake-preview-bytes"
    stream = io.BytesIO()
    Image.new("RGB", (240, 140), color).save(stream, format=fmt)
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


def info_json(power, weight=1200, transmission="Manual", configuration="Base",
              extra=None):
    data = {
        "Configuration": configuration,
        "Description": "old description",
        "Author": "StockAuthor",
        "Config Type": "Factory",
        "Brand": "Gavril",
        "Type": "Car",
        "Name": "Test Car",
        "Body Style": "Hatchback",
        "Drivetrain": "FWD",
        "Fuel Type": "Gasoline",
        "Power": power,
        "Weight": weight,
        "Transmission": transmission,
        "CustomField": "keep-me",
    }
    if extra:
        data.update(extra)
    return json.dumps(data, ensure_ascii=False, indent=2)


def config_pc(model, parts, tag, vars_extra=None, strict=True):
    pc = {
        "format": 2,
        "model": model,
        "mainPartName": model,
        "mainPartPath": "/" + model,
        "paints": [{"baseColor": [0.5, 0.5, 0.5, 2]}],
        "parts": parts,
        "vars": {"$camber_FR": 0.1, "tag": tag},
    }
    if vars_extra:
        pc["vars"].update(vars_extra)
    if strict:
        return json.dumps(pc, ensure_ascii=False, indent=2)
    # Tolerant BeamNG-style text: comments, missing and trailing commas.
    lines = ['{', '  // tolerant config', '  "format": 2,',
             f'  "model": {json.dumps(model)},',
             '  "mainPartName": ' + json.dumps(model) + ',',
             '  "paints": [{"baseColor": [0.5, 0.5, 0.5, 2]}],',
             '  "parts": {']
    items = list(parts.items())
    for index, (key, value) in enumerate(items):
        comma = "," if index % 2 == 0 else ""  # deliberately missing every other comma
        lines.append(
            f'    {json.dumps(key)}: {json.dumps(value)}{comma}'
            + (" // slot" if index == 1 else "")
        )
    lines.append('  },')
    lines.append('  "vars": {"$camber_FR": 0.1, "tag": '
                 + json.dumps(tag) + '}')
    lines.append('}')
    return "\n".join(lines) + "\n"


def make_parts(prefix, tag, extra=None):
    parts = {
        f"{prefix}_tire_F": f"tire_{tag}_F",
        f"{prefix}_tire_R": f"tire_{tag}_R",
        f"{prefix}_brake_F": f"brake_{tag}_F",
        f"{prefix}_brakepad_F": f"brakepad_{tag}_F",
        f"{prefix}_coilover_F": f"coilover_{tag}_F",
        f"{prefix}_suspension_F": f"suspension_{tag}_F",
        f"{prefix}_swaybar_F": f"swaybar_{tag}_F",
        f"{prefix}_wheel_F": f"wheel_{tag}_F",
        f"{prefix}_radiator": f"radiator_{tag}",
        f"{prefix}_exhaust": f"exhaust_{tag}",
        f"{prefix}_ecu": f"ecu_{tag}",
        f"{prefix}_intake": f"intake_{tag}",
        f"{prefix}_spoiler": f"spoiler_{tag}",
        f"{prefix}_seats": f"seats_{tag}",
        f"{prefix}_abs": f"abs_{tag}",
        f"{prefix}_engine": f"engine_{tag}",
        f"{prefix}_engine_internals": f"internals_{tag}",
        f"{prefix}_transmission": f"transmission_{tag}",
        f"{prefix}_turbo": f"turbo_{tag}",
        f"{prefix}_body": f"body_{tag}",
    }
    if extra:
        parts.update(extra)
    return parts


class TuningFixture:
    """Synthetic BeamNG install + client mods with small vehicle configs."""

    def __init__(self, root):
        self.root = Path(root)
        self.game_dir = self.root / "game"
        self.vehicles_dir = self.game_dir / "content" / "vehicles"
        self.client_dir = self.root / "client"
        self.out_dir = self.root / "out"
        self.vehicles_dir.mkdir(parents=True)
        self.client_dir.mkdir(parents=True)

        write_zip(self.vehicles_dir / "common.zip", {
            "vehicles/common/readme.txt": "common",
        })
        self._write_stock_zip()
        self._write_modcar_zip()
        self._write_gazelle_zip()
        self._write_extras_zip()

    def _write_stock_zip(self):
        files = {}
        covet_dir = "vehicles/covet/"
        parts_base = make_parts("covet", "base", {
            "covet_absorber_only_base": "base_only",
        })
        parts_sport = make_parts("covet", "sport", {
            "covet_absorber_only_base": "sport_only",
        })
        parts_race = make_parts("covet", "race", {
            "covet_intake": "",  # empty donor value must not overwrite base
            "donor_only_slot": "donor_only_value",
        })
        files[covet_dir + "base.pc"] = config_pc("covet", parts_base, "base")
        files[covet_dir + "info_base.json"] = info_json(100, 1200)
        files[covet_dir + "base.jpg"] = make_preview("JPEG")

        # Tolerant .pc with comments and missing commas.
        files[covet_dir + "sport.pc"] = config_pc(
            "covet", parts_sport, "sport", strict=False
        )
        files[covet_dir + "info_sport.json"] = info_json(220, 1150)
        files[covet_dir + "sport.png"] = make_preview("PNG", (180, 200, 220))

        files[covet_dir + "race_track.pc"] = config_pc(
            "covet", parts_race, "race"
        ).replace('"model": "covet",', '"model": "wrongmodel",')
        files[covet_dir + "info_race_track.json"] = info_json(350, 1100)
        files[covet_dir + "race_track.jpg"] = make_preview("JPEG", (220, 180, 180))

        # Seed configs that must never be picked as bases.
        seed_parts = make_parts("covet", "seed")
        files[covet_dir + "ke_winter_race.pc"] = config_pc(
            "covet", seed_parts, "winter_seed"
        )
        files[covet_dir + "info_ke_winter_race.json"] = info_json(9000, 900)
        files[covet_dir + "ke_tune_race.pc"] = config_pc(
            "covet", seed_parts, "tune_seed"
        )
        files[covet_dir + "info_ke_tune_race.json"] = info_json(9999, 900)
        files[covet_dir + "ke_tune_race.jpg"] = make_preview("JPEG")
        write_zip(self.vehicles_dir / "stockcar.zip", files)

    def _write_modcar_zip(self):
        files = {}
        model_dir = "vehicles/modcar/"
        parts_civil = make_parts("modcar", "civil")
        parts_rally = make_parts("modcar", "rally")
        files[model_dir + "civil.pc"] = config_pc("modcar", parts_civil, "civil")
        # Missing comma in info JSON to exercise the tolerant parser.
        files[model_dir + "info_civil.json"] = (
            '{\n'
            '  "Configuration": "Civil",\n'
            '  "Description": "old civil",\n'
            '  "Author": "ModAuthor",\n'
            '  "Config Type": "Factory",\n'
            '  "Brand": "KunetskaMods",\n'
            '  "Type": "Car",\n'
            '  "Power": 150\n'
            '  "Weight": 1400,\n'
            '  "Transmission": "Automatic",\n'
            '  "CustomField": "keep-me"\n'
            '}\n'
        )
        files[model_dir + "civil.jpg"] = make_preview("JPEG", (190, 190, 190))
        files[model_dir + "rally_gravel.pc"] = config_pc(
            "modcar", parts_rally, "rally"
        )
        files[model_dir + "info_rally_gravel.json"] = info_json(
            280, 1300, transmission="Manual"
        )
        files[model_dir + "rally_gravel.png"] = make_preview("PNG")
        write_zip(self.client_dir / "modcar.zip", files)

    def _write_gazelle_zip(self):
        files = {}
        model_dir = "vehicles/1GazNexKV/"
        parts_diesel = make_parts("GazNexKV", "diesel")
        parts_evotech = make_parts("GazNexKV", "evotech")
        files[model_dir + "G51A diesel stock.pc"] = config_pc(
            "1GazNexKV", parts_diesel, "diesel"
        )
        files[model_dir + "G51A diesel stock.jpg"] = make_preview("JPEG")
        files[model_dir + "Evotech 2.7 Tuning.pc"] = config_pc(
            "1GazNexKV", parts_evotech, "evotech"
        )
        files[model_dir + "Evotech 2.7 Tuning.png"] = make_preview("PNG")
        write_zip(self.client_dir / "gazelle.zip", files)

    def _write_extras_zip(self):
        files = {}
        solo_dir = "vehicles/solomodel/"
        solo_parts = make_parts("solo", "only")
        files[solo_dir + "only.pc"] = config_pc("solomodel", solo_parts, "only")
        files[solo_dir + "info_only.json"] = info_json(
            90, 1100, transmission="Automatic"
        )
        files[solo_dir + "only.jpg"] = make_preview("JPEG")
        unused_dir = "vehicles/unusedmodel/"
        files[unused_dir + "only_race_track.pc"] = config_pc(
            "unusedmodel", make_parts("unused", "race"), "race"
        )
        files[unused_dir + "info_only_race_track.json"] = info_json(999, 900)
        files[unused_dir + "only_race_track.jpg"] = make_preview("JPEG")
        write_zip(self.client_dir / "extras.zip", files)


class TuningPackBuildTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.fixture = TuningFixture(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def build(self, **kwargs):
        params = dict(
            game_dir=str(self.fixture.game_dir),
            out_dir=str(self.fixture.out_dir),
            client_dir=str(self.fixture.client_dir),
            stock_models=["covet"],
            mod_models=["modcar", "1GazNexKV"],
        )
        params.update(kwargs)
        return build_tuning_packs(**params)

    def test_pack_markers_and_layout(self):
        summary = self.build()
        self.assertEqual(summary["stock_configs"], 2)
        self.assertEqual(summary["mod_configs"], 4)
        self.assertEqual(summary["configs"], 6)
        self.assertEqual(summary["previews"], 6)

        stock = read_zip(self.fixture.out_dir / STOCK_PACK_NAME)
        mods = read_zip(self.fixture.out_dir / MODS_PACK_NAME)
        self.assertEqual(
            json.loads(stock[PACK_MARKER_NAME].decode("utf-8")),
            {"schema": 1, "kind": "ke_config_pack", "target": "stock"},
        )
        self.assertEqual(
            json.loads(mods[PACK_MARKER_NAME].decode("utf-8")),
            {"schema": 1, "kind": "ke_config_pack", "target": "mods"},
        )

        self.assertEqual(
            sorted(stock),
            sorted([
                "ke_config_pack.json",
                "vehicles/covet/ke_tune_gt.pc",
                "vehicles/covet/info_ke_tune_gt.json",
                "vehicles/covet/ke_tune_gt.png",
                "vehicles/covet/ke_tune_race.pc",
                "vehicles/covet/info_ke_tune_race.json",
                "vehicles/covet/ke_tune_race.jpg",
            ]),
        )
        self.assertEqual(
            sorted(mods),
            sorted([
                "ke_config_pack.json",
                "vehicles/modcar/ke_tune_gt.pc",
                "vehicles/modcar/info_ke_tune_gt.json",
                "vehicles/modcar/ke_tune_gt.jpg",
                "vehicles/modcar/ke_tune_race.pc",
                "vehicles/modcar/info_ke_tune_race.json",
                "vehicles/modcar/ke_tune_race.png",
                "vehicles/1GazNexKV/ke_tune_gt.pc",
                "vehicles/1GazNexKV/info_ke_tune_gt.json",
                "vehicles/1GazNexKV/ke_tune_gt.png",
                "vehicles/1GazNexKV/ke_tune_race.pc",
                "vehicles/1GazNexKV/info_ke_tune_race.json",
                "vehicles/1GazNexKV/ke_tune_race.jpg",
            ]),
        )
        # Unrequested models are not packaged.
        self.assertFalse(any("unusedmodel" in name for name in mods))

        # All .pc / info files are strict valid JSON after dumping, and every
        # tuning config carries the model name of its vehicles/<model>/ folder.
        for archive in (stock, mods):
            for name, data in archive.items():
                if name.endswith(".pc") or name.endswith(".json"):
                    parsed = json.loads(data.decode("utf-8"))
                    if name.endswith(".pc"):
                        folder_model = name.split("/")[1]
                        self.assertEqual(parsed.get("model"), folder_model, name)

    def test_pc_uses_base_fields_and_only_safe_donor_parts(self):
        self.build()
        stock = read_zip(self.fixture.out_dir / STOCK_PACK_NAME)
        gt_pc = json.loads(stock["vehicles/covet/ke_tune_gt.pc"].decode("utf-8"))
        race_pc = json.loads(
            stock["vehicles/covet/ke_tune_race.pc"].decode("utf-8")
        )

        # GT base = sport, donor = race_track.
        self.assertEqual(gt_pc["format"], 2)
        self.assertEqual(gt_pc["model"], "covet")
        self.assertEqual(gt_pc["mainPartName"], "covet")
        self.assertEqual(gt_pc["paints"], [{"baseColor": [0.5, 0.5, 0.5, 2]}])
        self.assertEqual(gt_pc["vars"]["tag"], "sport")
        self.assertEqual(gt_pc["vars"]["$camber_FR"], 0.1)
        parts = gt_pc["parts"]
        # Safe donor values are transferred.
        self.assertEqual(parts["covet_tire_F"], "tire_race_F")
        self.assertEqual(parts["covet_brake_F"], "brake_race_F")
        self.assertEqual(parts["covet_coilover_F"], "coilover_race_F")
        self.assertEqual(parts["covet_radiator"], "radiator_race")
        self.assertEqual(parts["covet_exhaust"], "exhaust_race")
        self.assertEqual(parts["covet_ecu"], "ecu_race")
        self.assertEqual(parts["covet_spoiler"], "spoiler_race")
        self.assertEqual(parts["covet_seats"], "seats_race")
        # Empty donor value and donor-only slots are not applied.
        self.assertEqual(parts["covet_intake"], "intake_sport")
        self.assertNotIn("donor_only_slot", parts)
        # Unsafe slots stay from the base (sport), not from the donor.
        self.assertEqual(parts["covet_engine"], "engine_sport")
        self.assertEqual(parts["covet_engine_internals"], "internals_sport")
        self.assertEqual(parts["covet_transmission"], "transmission_sport")
        self.assertEqual(parts["covet_turbo"], "turbo_sport")
        self.assertEqual(parts["covet_body"], "body_sport")

        # Race base = race_track, donor = race_track: full clone.
        self.assertEqual(race_pc["vars"]["tag"], "race")
        self.assertEqual(race_pc["parts"]["covet_engine"], "engine_race")
        self.assertEqual(race_pc["parts"]["covet_tire_F"], "tire_race_F")
        self.assertEqual(race_pc["parts"]["covet_body"], "body_race")
        self.assertEqual(race_pc["parts"]["covet_transmission"], "transmission_race")
        self.assertEqual(race_pc["parts"]["covet_intake"], "")

        # Seed ke_winter_/ke_tune_ configs never leak into outputs.
        for name, data in stock.items():
            if name.endswith(".pc"):
                text = data.decode("utf-8")
                self.assertNotIn("seed", text)
        self.assertNotIn("donor_only_slot", gt_pc["parts"])

    def test_info_metadata_and_extension_fields(self):
        self.build()
        stock = read_zip(self.fixture.out_dir / STOCK_PACK_NAME)
        doner = read_zip(self.fixture.out_dir / MODS_PACK_NAME)

        gt_info = json.loads(
            stock["vehicles/covet/info_ke_tune_gt.json"].decode("utf-8")
        )
        self.assertEqual(gt_info["Author"], "Kunetska")
        self.assertEqual(gt_info["Configuration"], "Kunetska GT")
        self.assertTrue(gt_info["Description"])
        self.assertLessEqual(len(gt_info["Description"]), 200)
        self.assertNotEqual(gt_info["Description"], "old description")
        self.assertIn("sport", gt_info["Description"])
        # Base fields preserved.
        self.assertEqual(gt_info["Power"], 220)
        self.assertEqual(gt_info["Weight"], 1150)
        self.assertEqual(gt_info["Transmission"], "Manual")
        self.assertEqual(gt_info["Config Type"], "Factory")
        self.assertEqual(gt_info["Brand"], "Gavril")
        self.assertEqual(gt_info["Type"], "Car")
        self.assertEqual(gt_info["Body Style"], "Hatchback")
        self.assertEqual(gt_info["Drivetrain"], "FWD")
        self.assertEqual(gt_info["Fuel Type"], "Gasoline")
        self.assertEqual(gt_info["CustomField"], "keep-me")

        race_info = json.loads(
            stock["vehicles/covet/info_ke_tune_race.json"].decode("utf-8")
        )
        self.assertEqual(race_info["Author"], "Kunetska")
        self.assertEqual(race_info["Configuration"], "Kunetska Race")
        self.assertEqual(race_info["Power"], 350)
        self.assertEqual(race_info["Transmission"], "Manual")

        # Modcar: tolerant info JSON parsed (missing comma) and preserved.
        mod_gt_info = json.loads(
            doner["vehicles/modcar/info_ke_tune_gt.json"].decode("utf-8")
        )
        self.assertEqual(mod_gt_info["Power"], 150)
        self.assertEqual(mod_gt_info["Transmission"], "Automatic")
        self.assertEqual(mod_gt_info["Weight"], 1400)
        self.assertEqual(mod_gt_info["Brand"], "KunetskaMods")
        self.assertEqual(mod_gt_info["Author"], "Kunetska")
        self.assertEqual(mod_gt_info["Configuration"], "Kunetska GT")
        mod_race_info = json.loads(
            doner["vehicles/modcar/info_ke_tune_race.json"].decode("utf-8")
        )
        self.assertEqual(mod_race_info["Power"], 280)
        self.assertEqual(mod_race_info["Transmission"], "Manual")

        # 1GazNexKV has no info JSON: metadata is synthesized.
        gaz_gt = json.loads(
            doner["vehicles/1GazNexKV/info_ke_tune_gt.json"].decode("utf-8")
        )
        self.assertEqual(gaz_gt["Author"], "Kunetska")
        self.assertEqual(gaz_gt["Configuration"], "Kunetska GT")
        self.assertTrue(gaz_gt["Description"])
        self.assertLessEqual(len(gaz_gt["Description"]), 200)
        self.assertEqual(gaz_gt["Power"], 150)
        self.assertEqual(gaz_gt["Transmission"], "Manual")
        self.assertEqual(gaz_gt["Type"], "Car")
        self.assertEqual(gaz_gt["Brand"], "GAZ")
        self.assertEqual(gaz_gt["Config Type"], "Factory")
        self.assertEqual(gaz_gt["Weight"], 2600)
        gaz_race = json.loads(
            doner["vehicles/1GazNexKV/info_ke_tune_race.json"].decode("utf-8")
        )
        self.assertEqual(gaz_race["Power"], 120)
        self.assertEqual(gaz_race["Transmission"], "Manual")
        self.assertEqual(gaz_race["Brand"], "GAZ")
        self.assertEqual(gaz_race["Weight"], 2600)

    def test_modcar_safe_and_unsafe_parts(self):
        self.build()
        mods = read_zip(self.fixture.out_dir / MODS_PACK_NAME)
        gt_pc = json.loads(
            mods["vehicles/modcar/ke_tune_gt.pc"].decode("utf-8")
        )
        race_pc = json.loads(
            mods["vehicles/modcar/ke_tune_race.pc"].decode("utf-8")
        )
        # GT base = civil, donor = rally_gravel.
        self.assertEqual(gt_pc["vars"]["tag"], "civil")
        self.assertEqual(gt_pc["parts"]["modcar_tire_F"], "tire_rally_F")
        self.assertEqual(gt_pc["parts"]["modcar_brake_F"], "brake_rally_F")
        self.assertEqual(gt_pc["parts"]["modcar_coilover_F"], "coilover_rally_F")
        self.assertEqual(gt_pc["parts"]["modcar_engine"], "engine_civil")
        self.assertEqual(gt_pc["parts"]["modcar_transmission"], "transmission_civil")
        self.assertEqual(gt_pc["parts"]["modcar_turbo"], "turbo_civil")
        self.assertEqual(gt_pc["parts"]["modcar_body"], "body_civil")
        # Race = rally_gravel clone.
        self.assertEqual(race_pc["vars"]["tag"], "rally")
        self.assertEqual(race_pc["parts"]["modcar_engine"], "engine_rally")
        self.assertEqual(race_pc["parts"]["modcar_tire_F"], "tire_rally_F")

    def test_previews_have_expected_names_and_formats(self):
        self.build()
        stock = read_zip(self.fixture.out_dir / STOCK_PACK_NAME)
        mods = read_zip(self.fixture.out_dir / MODS_PACK_NAME)
        self.assertTrue(stock["vehicles/covet/ke_tune_gt.png"])
        self.assertTrue(stock["vehicles/covet/ke_tune_race.jpg"])
        self.assertTrue(mods["vehicles/modcar/ke_tune_gt.jpg"])
        self.assertTrue(mods["vehicles/modcar/ke_tune_race.png"])
        self.assertTrue(mods["vehicles/1GazNexKV/ke_tune_gt.png"])
        self.assertTrue(mods["vehicles/1GazNexKV/ke_tune_race.jpg"])
        if Image is not None:
            self.assertTrue(
                stock["vehicles/covet/ke_tune_gt.png"].startswith(b"\x89PNG")
            )
            self.assertTrue(
                stock["vehicles/covet/ke_tune_race.jpg"].startswith(b"\xff\xd8")
            )
            # Badge output must remain a readable image.
            img = Image.open(io.BytesIO(stock["vehicles/covet/ke_tune_gt.png"]))
            img.load()
            self.assertGreaterEqual(img.size[0], 100)

    def test_all_models_in_defaults_are_safe_lists(self):
        self.assertTrue(DEFAULT_STOCK_MODELS)
        self.assertTrue(DEFAULT_MOD_MODELS)
        self.assertIn("1GazNexKV", DEFAULT_MOD_MODELS)
        self.assertIn("citybus", DEFAULT_STOCK_MODELS)

    def test_rerun_is_idempotent_ignores_own_zips_and_removes_stale(self):
        # Use the client dir itself as out-dir: generated KunetskaTuning*.zip
        # files then sit next to the mod zips and must be ignored on rerun.
        out_dir = self.fixture.client_dir
        write_zip(out_dir / "KunetskaTuningOld.zip", {
            "vehicles/covet/ke_tune_gt.pc": config_pc(
                "covet", make_parts("covet", "evil"), "evil"
            ),
            "vehicles/covet/info_ke_tune_gt.json": info_json(9999, 900),
        })
        winter_zip = out_dir / "KunetskaWinterStock.zip"
        winter_zip.write_bytes(b"winter-pack-untouched")

        first = self.build(out_dir=str(out_dir))
        self.assertEqual(first["configs"], 6)
        self.assertFalse((out_dir / "KunetskaTuningOld.zip").exists())
        self.assertEqual(winter_zip.read_bytes(), b"winter-pack-untouched")
        first_bytes = (out_dir / STOCK_PACK_NAME).read_bytes()
        first_mods = (out_dir / MODS_PACK_NAME).read_bytes()
        for name, data in read_zip(out_dir / STOCK_PACK_NAME).items():
            if name.endswith(".pc"):
                self.assertNotIn("evil", data.decode("utf-8"))
        for name, data in read_zip(out_dir / MODS_PACK_NAME).items():
            if name.endswith(".json"):
                self.assertNotEqual(json.loads(data).get("Power"), 9999)

        # Second run has KunetskaTuning*.zip in client-dir: ignore + no double.
        (out_dir / "KunetskaTuningStale.zip").write_bytes(b"stale")
        second = self.build(out_dir=str(out_dir))
        self.assertEqual(second["configs"], 6)
        self.assertEqual(second["stock_configs"], 2)
        self.assertEqual(second["mod_configs"], 4)
        self.assertFalse((out_dir / "KunetskaTuningStale.zip").exists())
        self.assertEqual((out_dir / STOCK_PACK_NAME).read_bytes(), first_bytes)
        self.assertEqual((out_dir / MODS_PACK_NAME).read_bytes(), first_mods)
        self.assertEqual(winter_zip.read_bytes(), b"winter-pack-untouched")

    def test_missing_model_is_skipped_not_fatal(self):
        summary = self.build(
            stock_models=["covet", "nosuchstock"],
            mod_models=["modcar", "nosuchmod"],
        )
        self.assertEqual(summary["configs"], 4)
        skipped = {(item["pack"], item["model"]): item["reason"]
                   for item in summary["skipped_models"]}
        self.assertIn(("stock", "nosuchstock"), skipped)
        self.assertIn(("mods", "nosuchmod"), skipped)
        self.assertIn("no configs", skipped[("stock", "nosuchstock")])
        stock = read_zip(self.fixture.out_dir / STOCK_PACK_NAME)
        mods = read_zip(self.fixture.out_dir / MODS_PACK_NAME)
        self.assertIn("vehicles/covet/ke_tune_gt.pc", stock)
        self.assertIn("vehicles/modcar/ke_tune_gt.pc", mods)
        self.assertFalse(any("1GazNexKV" in n for n in mods))

    def test_single_config_model_builds_both_variants(self):
        summary = self.build(
            stock_models=["covet"], mod_models=["solomodel"]
        )
        self.assertEqual(summary["mod_configs"], 2)
        mods = read_zip(self.fixture.out_dir / MODS_PACK_NAME)
        self.assertFalse(any("unusedmodel" in n for n in mods))
        gt = json.loads(mods["vehicles/solomodel/ke_tune_gt.pc"].decode("utf-8"))
        race = json.loads(
            mods["vehicles/solomodel/ke_tune_race.pc"].decode("utf-8")
        )
        base_parts = make_parts("solo", "only")
        self.assertEqual(gt["parts"], base_parts)
        self.assertEqual(race["parts"], base_parts)
        self.assertEqual(gt["format"], 2)
        for cfg, label in ((GT_CONFIG, "Kunetska GT"), (RACE_CONFIG, "Kunetska Race")):
            info = json.loads(
                mods[f"vehicles/solomodel/info_{cfg}.json"].decode("utf-8")
            )
            self.assertEqual(info["Author"], "Kunetska")
            self.assertEqual(info["Configuration"], label)
            self.assertEqual(info["Power"], 90)
            self.assertEqual(info["Transmission"], "Automatic")
            self.assertIn(f"vehicles/solomodel/{cfg}.jpg", mods)

    def test_requested_models_only(self):
        summary = self.build(stock_models=["covet"], mod_models=["modcar"])
        self.assertEqual(summary["configs"], 4)
        mods = read_zip(self.fixture.out_dir / MODS_PACK_NAME)
        self.assertTrue(all("1GazNexKV" not in name for name in mods))
        self.assertTrue(all("unusedmodel" not in name for name in mods))

    def test_dry_run_does_not_write(self):
        out_dir = self.fixture.out_dir / "dry"
        summary = self.build(out_dir=str(out_dir), dry_run=True)
        self.assertTrue(summary["dry_run"])
        self.assertEqual(summary["configs"], 6)
        self.assertFalse(out_dir.exists())

    def test_cli_main_and_errors(self):
        out_dir = self.fixture.root / "cli_out"
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            rc = main([
                "--game-dir", str(self.fixture.game_dir),
                "--client-dir", str(self.fixture.client_dir),
                "--out-dir", str(out_dir),
                "--stock-models", "covet",
                "--mod-models", "modcar,1GazNexKV",
            ])
        self.assertEqual(rc, 0)
        self.assertIn("total: 6 configs", stdout.getvalue())
        self.assertTrue((out_dir / STOCK_PACK_NAME).exists())
        self.assertTrue((out_dir / MODS_PACK_NAME).exists())

        bad_out = self.fixture.root / "bad_out"
        stderr = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(stderr):
            rc = main([
                "--game-dir", str(self.fixture.root / "no_game_dir"),
                "--out-dir", str(bad_out),
                "--stock-models", "covet",
            ])
        self.assertEqual(rc, 1)
        self.assertIn("error:", stderr.getvalue())

        stderr = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(stderr):
            rc = main([
                "--game-dir", str(self.fixture.game_dir),
                "--client-dir", str(self.fixture.client_dir),
                "--out-dir", str(bad_out),
                "--stock-models", "covet",
                "--mod-models", "modcar",
            ])
        self.assertEqual(rc, 0)
        self.assertIn("vehicles/modcar", " ".join(
            read_zip(bad_out / MODS_PACK_NAME).keys()
        ))

    def test_pool_config_option(self):
        pool_path = self.fixture.root / "pool_config.json"
        pool_path.write_text(json.dumps({
            "enabled_vanilla": ["covet"],
            "enabled_mods": ["modcar.zip::modcar"],
        }), encoding="utf-8")
        out_dir = self.fixture.root / "pool_out"
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            rc = main([
                "--game-dir", str(self.fixture.game_dir),
                "--client-dir", str(self.fixture.client_dir),
                "--out-dir", str(out_dir),
                "--pool-config", str(pool_path),
            ])
        self.assertEqual(rc, 0)
        self.assertEqual(
            sorted(read_zip(out_dir / STOCK_PACK_NAME)),
            sorted([
                "ke_config_pack.json",
                "vehicles/covet/ke_tune_gt.pc",
                "vehicles/covet/info_ke_tune_gt.json",
                "vehicles/covet/ke_tune_gt.png",
                "vehicles/covet/ke_tune_race.pc",
                "vehicles/covet/info_ke_tune_race.json",
                "vehicles/covet/ke_tune_race.jpg",
            ]),
        )
        mods = read_zip(out_dir / MODS_PACK_NAME)
        self.assertTrue(mods)
        self.assertTrue(all("modcar" in name or name == "ke_config_pack.json"
                            for name in mods))

    def test_build_error_on_bad_client_dir(self):
        with self.assertRaises(BuildError):
            self.build(client_dir=str(self.fixture.root / "missing_client"))


class TuningHelperTests(unittest.TestCase):
    def test_safe_part_key_allow_and_deny(self):
        for key in ("tire_F", "covet_brake_F", "coilover_F", "radiator",
                    "spoiler", "seats", "tcs", "wheel_F", "abs"):
            self.assertTrue(is_safe_part_key(key), key)
        for key in ("covet_engine", "covet_engine_internals",
                    "transmission", "gearbox", "turbo", "covet_body",
                    "turbo_radiator", "engine_ecu", "body_seats"):
            self.assertFalse(is_safe_part_key(key), key)

    def test_apply_donor_parts_limits(self):
        base = {"format": 2, "parts": {
            "tire_F": "a", "brake_F": "a", "engine": "a",
            "intake": "keep", "spoiler": "same", "seats": None,
        }}
        donor = {"parts": {
            "tire_F": "b", "brake_F": "", "engine": "b",
            "intake": "new", "spoiler": "same", "seats": "new",
            "new_slot": "x",
        }}
        result, changed = apply_donor_parts(base, donor)
        self.assertEqual(changed, ["tire_F", "intake", "seats"])
        self.assertEqual(result["parts"]["tire_F"], "b")
        self.assertEqual(result["parts"]["brake_F"], "a")
        self.assertEqual(result["parts"]["engine"], "a")
        self.assertEqual(result["parts"]["intake"], "new")
        self.assertEqual(result["parts"]["spoiler"], "same")
        self.assertEqual(result["parts"]["seats"], "new")
        self.assertNotIn("new_slot", result["parts"])
        # Original base is not mutated.
        self.assertEqual(base["parts"]["tire_F"], "a")
        self.assertEqual(base["parts"]["intake"], "keep")
        self.assertIsNone(base["parts"]["seats"])

    def test_parse_tolerant_json_missing_comma_and_trailing(self):
        raw = '{\n // c\n "a": 1\n "b": [1, 2,],\n "c": {"x": "y",},\n}\n'
        data = parse_tolerant_json(raw, "test")
        self.assertEqual(data, {"a": 1, "b": [1, 2], "c": {"x": "y"}})
        with self.assertRaises(BuildError):
            parse_tolerant_json("{broken", "test")

    def test_ignored_zip_filter(self):
        for name in ("KunetskaTuningStock.zip", "kunetskatuningMods.zip",
                     "KunetskaWinterStock.zip", "KunetskaEvents.zip",
                     "BeamMP.zip", "KunetskaMusic.zip"):
            self.assertTrue(is_ignored_tuning_zip(name), name)
        self.assertFalse(is_ignored_tuning_zip("modcar.zip"))
        self.assertFalse(is_ignored_tuning_zip("cxseven.zip"))
        self.assertFalse(is_ignored_tuning_zip("notatuning.zip"))

    def test_parse_models_arg_splits_commas_and_spaces(self):
        self.assertEqual(
            parse_models_arg(["covet, etk800", "bmw civic", "covet"], "--x"),
            ["covet", "etk800", "bmw", "civic"],
        )
        self.assertIsNone(parse_models_arg(None, "--x"))
        with self.assertRaises(BuildError):
            parse_models_arg(["  ,  "], "--x")


if __name__ == "__main__":
    unittest.main()
