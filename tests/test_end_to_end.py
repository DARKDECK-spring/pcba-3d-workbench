from __future__ import annotations

import json
import shutil
import unittest
import tempfile
from pathlib import Path

from pcba_workbench.adapters.solidcraft_cli import SolidCraftCLI
from pcba_workbench.errors import ProjectError, ToolError, WorkbenchError
from pcba_workbench.pipeline import generate_project, rebuild_project, show_project

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "evals" / "cases" / "phase1-demo"
KNOWLEDGE = ROOT / "knowledge" / "parametric_families.json"


class EndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        try:
            cls.cli = SolidCraftCLI(None)
        except ToolError as exc:  # pragma: no cover
            raise unittest.SkipTest(f"SolidCraft CLI unavailable: {exc}")

    def setUp(self) -> None:
        self.workspace = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT, prefix="e2e-")))

    def test_generate_then_rebuild_in_place(self) -> None:
        r1 = generate_project(self.workspace, "phase1-test", CASES / "input_v1", self.cli, KNOWLEDGE)
        self.assertEqual(r1["status"], "generated")
        self.assertEqual(r1["project_id"], "phase1-test")
        self.assertEqual(r1["coverage"]["denominator"], 5)
        self.assertEqual(r1["coverage"]["counts"]["approx_unverified"], 5)
        self.assertEqual(r1["coverage"]["counts"]["verified"], 0)
        self.assertEqual(r1["coverage"]["total_coverage_pct"], 100.0)
        self.assertEqual(r1["coverage"]["verified_coverage_pct"], 0.0)
        self.assertEqual(r1["validation_overall"], "passed_with_warnings")
        self.assertEqual(r1["validation_summary"]["failed"], 0)
        self.assertEqual(r1["cache"], {"hits": 1, "created": 4, "total_lookups": 5})

        project_dir = Path(r1["project_dir"])
        model_path = project_dir / "model" / "model.sc"
        baseline1 = json.loads((project_dir / "baseline.json").read_text(encoding="utf-8"))
        project1 = json.loads((project_dir / "project.json").read_text(encoding="utf-8"))
        self.assertEqual(model_path.exists(), True)
        self.assertEqual(baseline1["validation_overall"], "passed_with_warnings")
        self.assertEqual(baseline1["coverage_summary"]["total_coverage_pct"], 100.0)
        self.assertEqual(set(baseline1["object_map"]), {"U1", "R1", "C1", "C2", "J1"})
        self.assertEqual(baseline1["object_map"]["U1"]["object_name"], "pcba_U1")
        self.assertEqual(baseline1["object_map"]["R1"]["object_name"], "pcba_R1")
        names1 = {iid: v["object_name"] for iid, v in baseline1["object_map"].items()}
        model_id = project1["model_project_id"]
        old_rev = baseline1["revision_id"]
        model_wrapper = project_dir / "model"
        for rel in ("exports/pcba.step", "exports/pcba.stl", "renders/iso.png", "renders/top.png", "renders/bottom.png",
                    "reports/coverage.md", "reports/coverage.csv", "reports/coverage.json", "reports/validation.md",
                    "reports/validation.json", "reports/missing-unvalidated.md", "reports/missing-unvalidated.json"):
            self.assertTrue((project_dir / rel).is_file(), rel)
            self.assertGreater((project_dir / rel).stat().st_size, 0, rel)

        # Regenerate on an existing project must be rejected; rebuild is the explicit path.
        with self.assertRaises(ProjectError):
            generate_project(self.workspace, "phase1-test", CASES / "input_v1", self.cli, KNOWLEDGE)

        r2 = rebuild_project(self.workspace, "phase1-test", CASES / "input_v2", self.cli, KNOWLEDGE)
        self.assertEqual(r2["status"], "rebuilt")
        self.assertEqual(r2["project_id"], r1["project_id"])
        self.assertEqual(r2["model_path"], r1["model_path"])  # same model path
        self.assertNotEqual(r2["revision_id"], old_rev)
        self.assertEqual(r2["cache"], {"hits": 5, "created": 0, "total_lookups": 5})
        self.assertEqual(r2["coverage"]["counts"]["approx_unverified"], 5)
        self.assertEqual(r2["coverage"]["counts"]["missing"], 0)
        self.assertEqual(r2["validation_overall"], "passed_with_warnings")
        s = r2["diff"]["summary"]
        self.assertEqual((s["added"], s["removed"], s["moved"], s["rotated"]), (1, 1, 1, 1))
        self.assertEqual(s["board_fields_changed"], 1)
        self.assertEqual((s["holes_added"], s["holes_removed"], s["holes_moved"]), (0, 0, 1))
        self.assertEqual(s["unchanged_instances"], 3)
        self.assertEqual(r2["diff"]["added"][0]["refdes"], "R2")
        self.assertEqual(r2["diff"]["removed"][0]["refdes"], "C2")
        self.assertEqual(r2["diff"]["moved"][0]["instance_id"], "R1")
        self.assertEqual(r2["diff"]["rotated"][0]["instance_id"], "R1")
        self.assertEqual(r2["diff"]["rotated"][0]["delta_deg"], 180.0)
        self.assertEqual(r2["diff"]["board_changed"][0]["field"], "thickness_mm")
        self.assertEqual(r2["diff"]["holes_changed"]["moved"][0]["distance_mm"], 6.0)

        baseline2 = json.loads((project_dir / "baseline.json").read_text(encoding="utf-8"))
        project2 = json.loads((project_dir / "project.json").read_text(encoding="utf-8"))
        self.assertEqual(project2["model_project_id"], model_id)
        self.assertEqual(baseline2["model_project_id"], model_id)
        self.assertEqual(baseline2["project_id"], r1["project_id"])
        self.assertEqual(baseline2["previous_revision_id"], old_rev)
        self.assertEqual(baseline2["model_path"], "model/model.sc")
        self.assertTrue(model_path.is_file())
        self.assertTrue((project_dir / "history" / old_rev / "model" / "model.sc").is_file())
        self.assertTrue((project_dir / "history" / old_rev / "baseline.json").is_file())
        # Stable object names for unchanged components, new name for R2, C2 gone.
        names2 = {iid: v["object_name"] for iid, v in baseline2["object_map"].items()}
        for iid in ("U1", "C1", "J1"):
            self.assertEqual(names1[iid], names2[iid])
        self.assertEqual(names2["R2"], "pcba_R2")
        self.assertNotIn("C2", names2)
        self.assertEqual(r2["diff"]["unchanged_instances"], ["C1", "J1", "U1"])

        diff_json = json.loads((project_dir / "reports" / "diff-latest.json").read_text(encoding="utf-8"))
        self.assertEqual(diff_json["summary"]["added"], 1)
        self.assertTrue((project_dir / "reports" / f"diff-{r2['revision_id']}.md").is_file())
        self.assertTrue((project_dir / "reports" / "diff-latest.md").is_file())
        # Re-imported STEP validation is part of the checks and must have passed.
        val = json.loads((project_dir / "reports" / "validation.json").read_text(encoding="utf-8"))
        by_id = {c["id"]: c for c in val["checks"]}
        self.assertEqual(by_id["board.holes_volume"]["status"], "pass")
        self.assertEqual(by_id["board.thickness"]["actual"], 1.8)
        self.assertEqual(by_id["artifact.step_reimport"]["status"], "pass")
        self.assertEqual(by_id["model.verified_dimensions"]["status"], "not_evaluated")
        self.assertEqual(by_id["placement.R1"]["status"], "pass")
        self.assertAlmostEqual(by_id["placement.R1"]["details"]["rotation_error_deg"], 0.0, places=6)

        info = show_project(self.workspace, "phase1-test")
        self.assertEqual(info["baseline"]["revision_id"], r2["revision_id"])
        self.assertEqual(info["coverage"]["total_coverage_pct"], 100.0)
        self.assertIn("R1", [m["instance_id"] for m in info["diff_latest"]["moved"]])

    def test_missing_below_target_does_not_publish(self) -> None:
        tmp_input = self.workspace / "input_missing"
        shutil.copytree(CASES / "input_v1", tmp_input)
        placements = tmp_input / "placement" / "placements.csv"
        placements.write_text(placements.read_text(encoding="utf-8").replace("R0402", "UNKNOWN-PKG"), encoding="utf-8")
        with self.assertRaises(WorkbenchError) as ctx:
            generate_project(self.workspace, "should-fail", tmp_input, self.cli, KNOWLEDGE)
        self.assertIn("校验未通过", str(ctx.exception))
        project_dir = self.workspace / "projects" / "should-fail"
        self.assertFalse((project_dir / "baseline.json").exists())
        self.assertFalse((project_dir / "model" / "model.sc").exists())
        self.assertTrue((project_dir / "staging" / "reports" / "validation.json").is_file())
        val = json.loads((project_dir / "staging" / "reports" / "validation.json").read_text(encoding="utf-8"))
        by_id = {c["id"]: c for c in val["checks"]}
        self.assertEqual(by_id["coverage.total"]["status"], "fail")
        self.assertEqual(val["overall"], "failed")
        miss = json.loads((project_dir / "staging" / "reports" / "missing-unvalidated.json").read_text(encoding="utf-8"))
        self.assertEqual(miss["counts"]["missing"], 1)
        self.assertEqual(miss["counts"]["unvalidated"], 4)


if __name__ == "__main__":
    unittest.main()
