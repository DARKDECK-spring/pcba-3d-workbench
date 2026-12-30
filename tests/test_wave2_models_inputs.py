"""Wave 2. All mutable data and SolidCraft operations use disposable workspaces."""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

from pcba_workbench.adapters.easyeda_std import parse_easyeda_std
from pcba_workbench.adapters.exchange_package import parse_package, preview_exchange_package
from pcba_workbench.adapters.solidcraft_cli import SolidCraftCLI
from pcba_workbench.cli import main
from pcba_workbench.geometry import rz
from pcba_workbench.validation import evaluate
from pcba_workbench.custom_models import (bind_custom_step, list_custom_models, load_custom_bindings,
                                          unbind_custom_model, verify_custom_model)
from pcba_workbench.domain import Instance
from pcba_workbench.errors import InputError, ModelResolveError, WorkbenchError
from pcba_workbench.model_library import (ModelLibrary, delete_cached_model, inspect_cached_model,
                                          list_cached_models, list_parametric_families, purge_unused_cache)
from pcba_workbench.pipeline import generate_project, rebuild_project, show_project

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "evals/cases/phase1-demo"


def part(fp):
    return Instance("R1", "R1", "top", 0, 0, 0, fp, "C1", "ab", "Acme")


class Wave2(unittest.TestCase):
    def setUp(self):
        self.w = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT, prefix="wave2-")))
        self.tool = SolidCraftCLI(None)
        self.lib = ModelLibrary(None, self.w / "cache/models", self.tool)
        self.source = self.w / "fixture.step"

    def fixture(self):
        # Independent test geometry, not a manufacturer accuracy claim.
        commands = [{"command": "solid.box", "params": dict(length=2, width=1, height=0.5,
                    corner=[-1, -0.5, 0], body_name="Sample")}]
        (self.w / "test.json").write_text(json.dumps(dict(commands=commands)), encoding="utf-8")
        self.tool.run_script(Path("test.json"), self.w, outs=[Path("fixture.step")], json_out=Path("run.json"))

    def bind(self, **kwargs):
        return bind_custom_step(self.w, self.tool, step_path=self.source, **kwargs)

    def cli(self, *commands):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(main(["--workspace", str(self.w), *commands, "--json"]), 0)
        return json.loads(output.getvalue())

    def test_step_verification_assembly_and_rebuild(self):
        self.fixture()
        m = self.bind(project_id="sample", instance_id="R1", source_note="synthetic")
        key = m["model_key"]
        self.assertEqual(m["status"], "sourced_unverified")
        self.assertEqual(m["body_count"], 1)
        self.assertTrue(m["closed"])
        self.assertEqual(m["provenance"]["source_note"], "synthetic")
        for dims in ([5, 1, 0.5], [2, 1, 0.61], [1, 0.5, 2], [2, 1, float("nan")]):
            with self.assertRaises(ModelResolveError):
                verify_custom_model(self.w, key, nominal_size_mm=dims, confirm_verified=True)
        with self.assertRaises(ModelResolveError):
            verify_custom_model(self.w, key, nominal_size_mm=[2, 1, 0.5], confirm_verified=False)
        self.assertEqual(list_custom_models(self.w)[0]["status"], "sourced_unverified")
        verified = verify_custom_model(self.w, key, nominal_size_mm=[1, 2, 0.5], confirm_verified=True)
        self.assertEqual(verified["verification"]["xy_rotation_deg"], 90)
        self.assertEqual(verified["status"], "verified")
        self.assertEqual(self.lib.resolve_instance(part("R0402")).status, "approx_unverified")
        generated = generate_project(self.w, "sample", CASES / "input_v1", self.tool,
                                     render_views=(), feature_tree_mode="parametric_tree")
        self.assertEqual(generated["coverage"]["verified_coverage_pct"], 20)
        project = Path(generated["project_dir"])
        self.assertEqual((project / "model/parts" / f"{key}.step").read_bytes(), self.source.read_bytes())
        self.assertFalse((project / "model/parts" / f"{key}.json").exists())
        rebuilt = rebuild_project(self.w, "sample", CASES / "input_v2", self.tool, render_views=())
        self.assertEqual(generated["model_path"], rebuilt["model_path"])
        self.assertEqual(load_custom_bindings(self.w, "sample"), {"R1": key})
        info = show_project(self.w, "sample")
        self.assertTrue(info["baseline"]["model_bindings"]["R1"]["cache_hit"])
        gate = next(c for c in info["validation"]["checks"] if c["id"] == "verified.dimensions_and_orientation")
        self.assertEqual(gate["status"], "pass")
        self.assertEqual(list(gate["details"]["evidence"]), ["R1"])
        self.assertTrue(unbind_custom_model(self.w, key, "sample", "R1"))
        self.assertEqual(load_custom_bindings(self.w, "sample"), {})

    def test_verified_bad_placement_blocks_publish(self):
        self.fixture()
        self.bind(footprint="R0402", supplier_part="C25879", nominal_size_mm=[2, 1, 0.5], confirm_verified=True)
        run = self.tool.run_script

        def shifted(script, **kw):
            results = run(script, **kw)
            if script.name == "model_script.json":
                item = next(r for r in results if r.get("name") == "pcba_R1")
                item["transform"][3][0] += 0.11
            return results

        with patch.object(self.tool, "run_script", shifted), self.assertRaisesRegex(
                WorkbenchError, "verified.dimensions_and_orientation"):
            generate_project(self.w, "bad", CASES / "input_v1", self.tool, render_views=())
        self.assertFalse((self.w / "projects/bad/baseline.json").exists())

    def test_verified_tolerances_and_evidence(self):
        self.fixture()
        m = self.bind(footprint="R0402", nominal_size_mm=[2.1, 1, 0.5], confirm_verified=True)
        self.assertAlmostEqual(m["verification"]["max_error_mm"], 0.1)
        with patch("pcba_workbench.pipeline.evaluate", wraps=evaluate) as measure:
            generate_project(self.w, "tol", CASES / "input_v1", self.tool, render_views=())
        kwargs = measure.call_args.kwargs
        transform = next(row["transform"] for row in kwargs["assembly_results"] if row["name"] == "pcba_R1")
        original_x = transform[3][0]

        def gate():
            return next(c.status for c in evaluate(**kwargs).checks if c.id == "verified.dimensions_and_orientation")

        for error, expected in [(0.51, "fail"), (0.5, "pass")]:
            for row, rot in zip(transform, rz(-90 - error)):
                row[:3] = rot
            transform[3][0] = original_x + 0.1
            self.assertEqual(gate(), expected)
        kwargs["manifests"]["R1"].pop("verification")
        self.assertEqual(gate(), "fail")

    def test_bad_measurement_or_unconfirmed_nominal(self):
        self.source.write_bytes(b"fixture")
        for bodies in ([], [{"closed": True}, {"closed": False}]):
            with self.assertRaises(ModelResolveError):
                bind_custom_step(self.w, Mock(eval_path=Mock(return_value={"bodies": bodies})),
                                 step_path=self.source, footprint="R0402")
        self.assertEqual(list_custom_models(self.w), [])
        self.fixture()
        with self.assertRaisesRegex(ModelResolveError, "实测.*名义"):
            self.bind(footprint="R0402", nominal_size_mm=[2, 1, 3], confirm_verified=True)
        self.assertFalse(list_custom_models(self.w))
        m = self.bind(footprint="R0402", nominal_size_mm=[2, 1, 0.5])
        self.assertEqual(m["status"], "sourced_unverified")
        (self.lib.base_dir(m) / "part.step").write_bytes(b"changed")
        with self.assertRaisesRegex(ModelResolveError, "SHA256"):
            verify_custom_model(self.w, m["model_key"], nominal_size_mm=[2, 1, 0.5])

    def test_priority_and_model_cli(self):
        self.fixture()
        generic = self.cli("model", "bind-step", "--step", str(self.source), "--footprint", "R0402")
        specific = self.bind(footprint=" r0402 ", manufacturer=" ACME ", manufacturer_part="AB")
        override = self.bind(project_id="sample", instance_id="R1")
        pick = self.lib.resolve_instance
        self.assertEqual(pick(part("R0402")).model_key, specific["model_key"])
        self.assertEqual(pick(part("R0402"), load_custom_bindings(self.w, "sample")).model_key, override["model_key"])
        self.assertTrue(unbind_custom_model(self.w, specific["model_key"]))
        self.assertEqual(pick(part("R0402")).model_key, generic["model_key"])
        self.assertEqual(len(self.cli("model", "list")), 3)
        result = self.cli("model", "verify", "--model-key", generic["model_key"], "--nominal-size-mm",
                          "2", "1", "0.5", "--confirm-verified")
        self.assertEqual(result["status"], "verified")
        self.assertEqual(pick(part("R0402")).status, "verified")

    def test_cache_inspect_delete_and_purge(self):
        self.fixture()
        custom = self.bind(footprint="R1210")["model_key"]
        keys = [self.lib.get_or_create(self.lib.resolve_instance(part(fp)))[0]["model_key"]
                for fp in ("C0402", "R0603", "C0805", "R1206")]
        self.assertEqual(len(list_cached_models(self.w)), 5)
        self.assertEqual(inspect_cached_model(self.w, keys[0])["family"], "chip")
        for bad in ("..", "../cache", "approx-../../", str(self.w)):
            with self.assertRaises(ModelResolveError):
                delete_cached_model(self.w, bad)
        for folder, key in zip(("a", "b/history/rev1"), keys[:2]):
            path = self.w / "projects" / folder
            path.mkdir(parents=True)
            (path / "baseline.json").write_text(json.dumps({"model_bindings": {"i": {"model_key": key}}}))
        with self.assertRaises(ModelResolveError):
            delete_cached_model(self.w, keys[0])
        with self.assertRaises(ModelResolveError):
            verify_custom_model(self.w, keys[0], nominal_size_mm=[1, 0.5, 0.5])
        with self.assertRaises(ModelResolveError):
            bind_custom_step(self.w, self.tool, step_path=self.w / "cache/models" / keys[0] / "v1/part.step",
                             footprint="C0402", nominal_size_mm=[1, 0.5, 0.5], confirm_verified=True)
        self.assertGreater(delete_cached_model(self.w, keys[2]), 0)
        result = purge_unused_cache(self.w)
        self.assertEqual(result["deleted_count"], 1)
        self.assertGreater(result["freed_bytes"], 0)
        self.assertEqual({m["model_key"] for m in self.cli("cache", "list")}, {custom, *keys[:2]})
        self.assertEqual(self.cli("cache", "purge")["deleted_count"], 0)

    def test_industrial_families_and_solids(self):
        rules = {m["family"] for m in list_parametric_families()}
        self.assertEqual(len(rules - {"led_chip"}), 19)
        self.assertIn("led_chip", rules)
        self.assertEqual(self.lib.knowledge_version, "1.4.0")
        for fp, family in (("DPAK", "to_pack"), ("TO-263", "to_pack"), ("OSC-SMD_L4_W3", "crystal_smd"),
                           ("SW-SMD_3x4", "tact_switch"), ("HDR-TH_2x4", "dual_pin_header"),
                           ("CONN-TH_KF301-5.08-2P", "terminal_block"), ("CONN-TH_TB_3P-P5", "terminal_block"),
                           ("CONN-TH_TERM_4P-P3.81", "terminal_block")):
            self.assertEqual(self.lib.resolve_instance(part(fp)).family, family, fp)
        for variant in ("TQFP", "PQFP", "QFP", "FBGA", "BGA"):
            self.assertEqual(self.lib.resolve_instance(part(variant + "-48_L7_W7_H1")).params["height_mm"], 1)
        for prefix in ("C", "R", "LED"):
            for size in ("1206", "1210", "2512"):
                r = self.lib.resolve_instance(part(prefix+size))
                self.assertEqual((r.status, r.family), ("approx_unverified", "chip"))
        for name in ("COMM-TH_LCKFB-LSPI-SKYSTAR-STM32F407VET6-LITE", "JY61P", "QFP-48", "SW-TH_UNKNOWN"):
            self.assertEqual(self.lib.resolve_instance(part(name)).status, "missing")
        for fp, family, height, count in [
            ("LQFP-64_L10-W10", "qfp", 1.4, 1), ("TFBGA-32_L4_W5", "bga", 1.1, 1),
            ("WLCSP_L1_W2_H0.55", "bga", 0.55, 1), ("XTAL-SMD_L3.2-W2.5", "crystal_smd", 0.9, 1),
            ("TO-252-3", "to_pack", 2.3, 1), ("D2PAK", "to_pack", 4.4, 1), ("TO-220", "to_pack", 15.65, 4),
            ("SW-TH_6x6", "tact_switch", 4.5, 2), ("SW-SMD_L3-W4-H2", "tact_switch", 2, 2),
            ("HDR-TH_DUAL-2x5-P2.00", "dual_pin_header", 2.54, 11),
            ("CONN-TH_3P-P5.08_KF301", "terminal_block", 10, 4),
        ]:
            with self.subTest(fp=fp):
                result = self.lib.resolve_instance(part(fp))
                self.assertEqual((result.family, result.status), (family, "approx_unverified"))
                m, hit = self.lib.get_or_create(result)
                self.assertFalse(hit)
                self.assertEqual(m["body_count"], count)
                self.assertAlmostEqual(m["bbox_mm"]["max"][2], height, places=4)
                if count >= 4:
                    self.assertLess(m["bbox_mm"]["min"][2], 0)

    def archive(self, folder, nested=True):
        path = self.w / "input.zip"
        with zipfile.ZipFile(path, "w") as z:
            for item in folder.rglob("*"):
                if item.is_file():
                    z.write(item, ("board/" if nested else "") + item.relative_to(folder).as_posix())
        return path

    def test_zip_preview_mapping_and_slip(self):
        folder = shutil.copytree(CASES / "input_v1", self.w / "input")
        expected = parse_package(folder)
        for nested in (True, False):
            path = self.archive(folder, nested)
            preview = preview_exchange_package(path)
            self.assertFalse(preview["warnings"])
            self.assertEqual(set(preview["files"]), {"outline", "drill", "bom", "pnp"})
            self.assertEqual(len(preview["samples"]["bom"]), 5)
            self.assertEqual(preview["outline"]["width_mm"], 100)
            self.assertEqual(parse_package(path, preview["column_mapping"]).source_fingerprint, expected.source_fingerprint)
        for file in folder.rglob("*.csv"):
            data = file.read_text(encoding="utf-8-sig").replace("Designator", "Tag").replace("Mid X", "Pos A")
            file.write_text(data, encoding="utf-8")
        path = self.archive(folder)
        self.assertTrue(preview_exchange_package(path)["warnings"])
        with self.assertRaises(InputError):
            parse_package(path)
        custom = {"bom": {"refdes": "Tag"}, "pnp": {"Designator": "Tag", "x_mm": "Pos A"}}
        self.assertEqual(parse_package(path, custom).content_hash, expected.content_hash)
        for name in ("../escape", "C:/escape", "dir\\..\\escape", "/absolute"):
            with zipfile.ZipFile(path, "w") as z:
                z.writestr(name, "bad")
            for fn in (parse_package, preview_exchange_package):
                with self.assertRaises(InputError):
                    fn(path)

    def test_standard_exchange_and_zip_generation(self):
        folder = shutil.copytree(CASES / "input_v1", self.w / "input")
        for file in folder.rglob("*.csv"):
            data = file.read_text(encoding="utf-8-sig").replace("Designator", "位号").replace("Footprint", "封装")
            data = data.replace("Mid X,Mid Y,Layer,Rotation", "中心X,中心Y,层,旋转角度").replace(",B,", ",底层,")
            file.write_text(data, encoding="utf-8")
        path = self.archive(folder)
        for source in (folder, path):
            snap = parse_easyeda_std(source)
            self.assertEqual(snap.source_adapter, "easyeda_std")
            self.assertEqual(snap.revision_kind, "easyeda_std_export")
            self.assertIn("未在本机客户端实测", snap.warnings[0])
            self.assertEqual(snap.content_hash, parse_package(CASES / "input_v1").content_hash)
        result = generate_project(self.w, "zip", path, self.tool, render_views=())
        self.assertTrue((Path(result["project_dir"]) / "sources" / result["revision_id"] / path.name).exists())

    def test_standard_json_and_cli(self):
        tick = chr(96)
        attrs = tick.join(["package", "R1206", "Manufacturer Part", "Sample", "Supplier Part", "C123"])
        shapes = ["TRACK~1~10~~0 0 100 0 100 80 0 80 0 0~id1", "HOLE~10~10~5~h",
                  f"LIB~40~30~{attrs}~90~~gge1~2#@$TEXT~P~40~30~1~0~~4~~4~R1~M"
                  "#@$PAD~ELLIPSE~42~30~6~6~11~~1~1~~0~pad1~0"]
        path = self.w / "board.json"
        path.write_text(json.dumps({"head": {"docType": "3"}, "shape": shapes, "board_thickness_mm": 1.2}))
        snap = parse_easyeda_std(path)
        self.assertEqual((snap.board.width_mm, snap.board.height_mm, snap.board.thickness_mm), (25.4, 20.32, 1.2))
        self.assertEqual([h.diameter_mm for h in snap.board.holes], [2.54, 0.508])
        r = snap.instances[0]
        self.assertEqual((r.instance_id, r.refdes, r.side, r.rotation_deg), ("gge1", "R1", "bottom", 90))
        self.assertEqual((r.x_mm, r.y_mm, r.supplier_part), (-2.54, 2.54, "C123"))
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["--workspace", str(self.w), "generate-std", "--project", "std", "--input", str(path)]), 0)
        self.assertEqual(show_project(self.w, "std")["baseline"]["revision_kind"], "easyeda_std_export")
        shapes[2] = shapes[2].replace("gge1~2", "gge1~")
        path.write_text(json.dumps({"shape": shapes}))
        with self.assertRaises(InputError):
            parse_easyeda_std(path)
