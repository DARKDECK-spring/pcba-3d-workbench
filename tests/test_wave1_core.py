"""Wave 1 regression tests. All mutable fixtures live in a disposable workspace."""
from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from pcba_workbench.adapters.exchange_package import parse_package
from pcba_workbench.adapters.solidcraft_cli import SolidCraftCLI
from pcba_workbench.cli import build_parser, main
from pcba_workbench.diffing import compare_revisions
from pcba_workbench.doctor import detect_environment, load_settings, save_settings
from pcba_workbench.domain import Instance, ManualOverride, ModelBinding
from pcba_workbench.errors import ProjectError, ToolError
from pcba_workbench.geometry import build_assembly_commands, classify_instance_layers, placement_matrix
from pcba_workbench.pipeline import (
    generate_project, generate_project_from_snapshot, list_project_revisions, load_manual_overrides,
    rebuild_project, rebuild_project_from_snapshot, regenerate_project_settings, save_manual_overrides,
)
from pcba_workbench.renders import _read_png, _write_png, _crop, compose_three_view_sheet

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "evals" / "cases" / "phase1-demo"
V1, V2 = CASES / "input_v1", CASES / "input_v2"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


class Wave1CoreTests(unittest.TestCase):
    def setUp(self):
        self.w = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT, prefix="wave1-")))
        self.cli = SolidCraftCLI()
        self.project = self.w / "projects" / "demo"

    def command(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(["--workspace", str(self.w), *args, "--json"]), 0)
        return json.loads(out.getvalue())

    def test_doctor_smoke_and_version_change(self):
        save_settings(self.w, dict(theme="dark", solidcraft_cli=str(self.cli.executable),
                                   last_verified_versions={"solidcraft": "old"}))
        info = self.command("doctor", "--smoke")
        sc = info["solidcraft"]
        self.assertTrue(sc["version_changed"])
        self.assertEqual(sc["status"], "supported")
        self.assertTrue(sc["smoke"]["closed"])
        self.assertEqual(sc["smoke"]["status"], "passed")
        self.assertGreater(sc["smoke"]["elapsed_seconds"], 0)
        settings = load_settings(self.w)
        self.assertEqual(settings["theme"], "dark")
        self.assertEqual(settings["last_verified_versions"]["solidcraft"], self.cli.version())
        self.assertFalse(detect_environment(self.w)["solidcraft"]["version_changed"])
        self.assertFalse(list(self.w.glob("doctor-*")))
        self.assertIn(info["solidworks"]["status"], ("detected_b11_pending", "not_detected", "untested"))
        self.assertIn(info["lceda_pro"]["status"], ("untested", "not_detected", "supported"))
        with patch.object(SolidCraftCLI, "version", return_value="future"), \
             patch.object(SolidCraftCLI, "run_script", side_effect=ToolError("unsupported")):
            self.assertEqual(detect_environment(self.w, True)["solidcraft"]["status"], "incompatible")
        self.assertEqual(load_settings(self.w)["last_verified_versions"], settings["last_verified_versions"])

    def test_metadata_only_and_missing_tools(self):
        package = self.w / "resources/app/package.json"
        package.parent.mkdir(parents=True)
        package.write_text('{"version":"9.1.7"}', encoding="utf-8")
        fake = self.w / "lceda-pro.exe"
        fake.touch()
        save_settings(self.w, dict(lceda_pro=str(fake), lceda_std=str(self.w / "missing"),
                                   solidcraft_cli=str(self.w / "missing")))
        with patch("subprocess.run") as invoke:
            info = detect_environment(self.w)
            invoke.assert_not_called()
        self.assertEqual(info["lceda_pro"]["version"], "9.1.7")
        self.assertEqual(info["lceda_std"]["status"], "not_detected")
        self.assertEqual(info["solidcraft"]["status"], "not_detected")

    def test_layers_transform_and_cli_options(self):
        i = Instance("id", "P1", "bottom", 2, 3, 90)
        o = ManualOverride("id", "P1", 3, -1, -90)
        rot, pos = placement_matrix(i, 1.6, o)
        self.assertEqual((pos, rot[0]), ([5, 2, -1.6], [1, 0, 0]))
        self.assertEqual((i.x_mm, i.y_mm, i.rotation_deg), (2, 3, 90))
        for family in ("pin_header", "slide_switch", "xt30", "xh_connector"):
            self.assertEqual(classify_instance_layers(i, {"family": family}),
                             {"through_hole_leads", "bottom_components", "ports"})
        binding = ModelBinding("id", "P1", "approx_unverified", local_bbox_min=[0, 0, -0.051])
        self.assertIn("through_hole_leads", classify_instance_layers(i, binding))
        cmds, expected, omitted = build_assembly_commands([i], {"id": {"family": "usb_c"}}, {}, 1.6,
                                                           layer_selection={"ports": False})
        self.assertEqual((cmds, expected, omitted[0]["refdes"]), ([], {}, "P1"))
        for sub in ("generate", "rebuild", "generate-snapshot", "rebuild-snapshot"):
            src = ["--snapshot", "x", "--source-dir", "y"] if "snapshot" in sub else ["--input", "x"]
            args = build_parser().parse_args([sub, "--project", "demo", *src, "--no-bottom", "--silkscreen",
                                               "--quality", "finest", "--feature-tree", "parametric_tree"])
            self.assertEqual((args.layer_bottom_components, args.layer_silkscreen, args.quality), (False, True, "finest"))

    def test_png_rgb_crop_and_sheet(self):
        path = self.w / "rgb.png"
        rows = [bytearray(bytes([200+y]*3) * 64) for y in range(40)]
        for row in rows[10:30]:
            row[30:150] = b"\x10\x40\x80" * 40
        _write_png(path, rows)
        self.assertEqual(_read_png(path), (64, rows))
        self.assertEqual(_crop(path), [b"\x10\x40\x80" * 40] * 20)
        sheet = compose_three_view_sheet(path, path, path, self.w / "sheet.png", "DEMO", "FIRST ANGLE", ["MM"])
        _, result = _read_png(sheet)
        self.assertEqual(sum(row.count(b"\x10\x40\x80") for row in result), 3 * 40 * 20)

    def test_six_images_layers_and_silkscreen(self):
        steps = []
        result = generate_project(self.w, "demo", V1, self.cli, layer_selection={"bottom_components": False,
                                  "silkscreen": True}, progress_callback=lambda s, p, m: steps.append(p))
        self.assertEqual(steps, sorted(steps))
        self.assertEqual(steps[-1], 100)
        self.assertEqual({Path(s).stem for s in result["renders"]},
                         {"iso", "top", "front", "bottom", "left", "three-view"})
        sheet = self.project / "renders/three-view.png"
        width, rows = _read_png(sheet)
        self.assertGreater(width, 1000)
        self.assertGreater(len(rows), 800)
        self.assertGreater(sheet.stat().st_size, 8000)
        meta = read(self.project / "exports/silkscreen_2d.json")
        self.assertFalse(meta["solid_geometry"])
        self.assertFalse(meta["participates_in_validation"])
        self.assertEqual({i["refdes"] for i in meta["instances"]}, {"U1", "J1", "C1", "R1"})
        self.assertTrue(all(len(i["outline_mm"]) == 4 for i in meta["instances"]))
        self.assertEqual(result["coverage"]["denominator"], 5)
        self.assertEqual(result["coverage"]["verified_coverage_pct"], 0)
        self.assertNotIn("C2", read(self.project / "baseline.json")["object_map"])
        checks = {c["id"]: c for c in read(self.project / "reports/validation.json")["checks"]}
        self.assertNotIn("placement.C2", checks)
        self.assertEqual(checks["assembly.closed_and_count"]["actual"]["bodies"], 10)
        self.assertFalse((self.project / "model/model_script.json").exists())
        board_only = regenerate_project_settings(self.w, "demo", self.cli, render_views=(),
                          layer_selection={"silkscreen": False, "top_components": False})
        self.assertFalse(sheet.exists())
        self.assertFalse((self.project / "exports/silkscreen_2d.json").exists())
        self.assertEqual(len(read(Path(board_only["run_dir"]) / "model.eval.json")["bodies"]), 1)

    def test_parametric_replay_and_no_board(self):
        first = generate_project(self.w, "demo", V1, self.cli, render_views=())
        tree = regenerate_project_settings(self.w, "demo", self.cli, feature_tree_mode="parametric_tree",
                                           export_quality="fine", extra_exports=["3mf"], render_views=())
        model = self.project / "model"
        params = read(model / "parameters.json")
        self.assertEqual(len(params["board"]["holes"]), 4)
        self.assertEqual(len(params["instances"]), 5)
        self.assertEqual(len(list((model / "parts").glob("*.json"))), 4)
        self.assertTrue(all(i["params"] and i["status"] == "approx_unverified" for i in params["instances"]))
        with ZipFile(tree["exports"]["3mf"]) as archive:
            self.assertTrue(any(s.endswith(".model") for s in archive.namelist()))
        self.cli.run_script(Path("model_script.json"), cwd=model, save=self.w / "replay.sc")
        replay = self.cli.eval_path(self.w / "replay.sc", self.w / "eval.json")

        def measurements(data):
            return [(body["bbox"], body["volume_mm3"], body["closed"]) for body in data["bodies"]]

        measured = measurements(read(Path(first["run_dir"]) / "model.eval.json"))
        self.assertEqual(measured, measurements(read(Path(tree["run_dir"]) / "model.eval.json")))
        self.assertEqual(measured, measurements(replay))
        regenerate_project_settings(self.w, "demo", self.cli, layer_selection={"board": False},
                                    feature_tree_mode="closed_solid", extra_exports=[], render_views=())
        report = read(self.project / "reports/validation.json")
        self.assertFalse(report["has_board"])
        self.assertEqual(report["summary"]["failed"], 0)
        self.assertEqual(report["feature_tree_mode"], "closed_solid")
        self.assertFalse((model / "parameters.json").exists())
        self.assertFalse(Path(tree["exports"]["3mf"]).exists())

    def test_override_regenerate_failure_rebuild_and_revisions(self):
        first = generate_project(self.w, "demo", V1, self.cli, render_views=())
        rev = first["revision_id"]
        design = self.project / "revisions" / rev / "design.json"
        original = design.read_bytes()
        overrides = [ManualOverride("R1", "R1", 3, -1, -90), ManualOverride("C2", "C2", 0, 2)]
        save_manual_overrides(self.project, overrides)
        self.assertEqual(load_manual_overrides(self.project)["R1"], overrides[0])
        edited = regenerate_project_settings(self.w, "demo", self.cli, render_views=())
        self.assertEqual(first["model_project_id"], edited["model_project_id"])
        self.assertEqual(edited["revision_id"], rev)
        self.assertTrue(read(self.project / "baseline.json")["manual_overrides_active"])
        self.assertEqual(design.read_bytes(), original)
        checks = {c["id"]: c for c in read(self.project / "reports/validation.json")["checks"]}
        self.assertEqual(checks["placement.R1"]["details"]["expected_translation_mm"], [-27, 9, 0])
        self.assertEqual(checks["placement.R1"]["expected"][:3], [1, 0, 0])
        with self.assertRaises(ProjectError):
            rebuild_project(self.w, "demo", V2, self.cli, render_views=(), layer_selection={
                "top_components": False, "bottom_components": False, "board": False})
        self.assertEqual(len(load_manual_overrides(self.project)), 2)
        self.assertEqual(len(list_project_revisions(self.w, "demo")), 1)
        rebuilt = rebuild_project(self.w, "demo", V2, self.cli, render_views=(), layer_selection={"ports": False})
        self.assertFalse(load_manual_overrides(self.project))
        self.assertFalse(read(self.project / "baseline.json")["manual_overrides_active"])
        discarded = {d["refdes"]: d for d in rebuilt["diff"]["discarded_overrides"]}
        self.assertEqual(discarded["R1"]["new_design_pose"]["x_mm"], -24)
        self.assertIsNone(discarded["C2"]["new_design_pose"])
        self.assertEqual(discarded["R1"]["manual_delta"]["drot_deg"], -90)
        self.assertEqual(rebuilt["diff"]["layer_omissions"][0]["refdes"], "J1")
        md = (self.project / "reports/diff-latest.md").read_text(encoding="utf-8")
        for phrase in ("被丢弃的临时手动覆盖", "因图层勾选未生成的对象", "J1", "-90°"):
            self.assertIn(phrase, md)
        latest = rebuilt["revision_id"]
        self.assertEqual([r["revision_id"] for r in self.command("revisions", "--project", "demo")], [latest, rev])
        diff = compare_revisions(self.w, "demo", rev, latest)
        self.assertEqual([i["refdes"] for i in diff["removed"]], ["C2"])
        self.assertEqual(self.command("diff", "--project", "demo", "--from", rev, "--to", latest)["moved"], diff["moved"])
        with self.assertRaises(ProjectError):
            compare_revisions(self.w, "demo", "..", latest)

    def test_same_snapshot_rebuild_only_layer_changes(self):
        snap = parse_package(V1)
        first = generate_project_from_snapshot(self.w, "demo", snap, V1, self.cli, render_views=())
        save_manual_overrides(self.project, [ManualOverride("R1", "R1", dx_mm=2)])
        new = rebuild_project_from_snapshot(self.w, "demo", snap, V1, self.cli, render_views=(),
                                            layer_selection={"bottom_components": False})
        self.assertNotEqual(first["revision_id"], new["revision_id"])
        self.assertTrue(new["diff"]["identical"])
        self.assertEqual(new["diff"]["removed"], [])
        self.assertEqual(new["diff"]["summary"]["holes_moved"], 0)
        self.assertEqual(new["diff"]["summary"]["discarded_overrides"], 1)
        self.assertEqual(new["diff"]["layer_omissions"][0]["refdes"], "C2")
        self.assertFalse(load_manual_overrides(self.project))

    def test_locked_export_rolls_back_model_and_preserves_overrides(self):
        first = generate_project(self.w, "demo", V1, self.cli, render_views=())
        model = Path(first["model_path"])
        before = model.read_bytes()
        save_manual_overrides(self.project, [ManualOverride("R1", "R1", dy_mm=2)])
        replace = os.replace

        def locked(src, dst):
            if dst == self.project / "exports/pcba.step":
                raise PermissionError("locked")
            replace(src, dst)

        with patch("pcba_workbench.pipeline.os.replace", side_effect=locked), self.assertRaisesRegex(ProjectError, "locked"):
            rebuild_project(self.w, "demo", V2, self.cli, render_views=())
        self.assertEqual(model.read_bytes(), before)
        self.assertEqual(read(self.project / "baseline.json")["revision_id"], first["revision_id"])
        self.assertEqual(load_manual_overrides(self.project)["R1"].dy_mm, 2)

    def test_snapshot_camera_and_quality_contract(self):
        out = self.w / "mock.png"
        out.write_bytes(b"mock")
        camera = {"target": [0, 0, 0], "yaw": 0, "pitch": 1, "distance": 100}
        with patch.object(self.cli, "_invoke") as invoke:
            self.cli.snapshot(self.w / "model.sc", out, section="z=0", body_styles=["A:opacity=0.2", "B:color=#ffffff"],
                              camera=camera, quality="finest")
        args = invoke.call_args.args[0]
        self.assertNotIn("--view", args)
        self.assertEqual(json.loads(args[args.index("--camera")+1]), camera)
        self.assertEqual(args[args.index("--section")+1], "z=0")
        self.assertEqual(args.count("--body"), 2)
        self.assertEqual(args[args.index("--quality")+1], "ultra")
