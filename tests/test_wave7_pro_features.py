"""Wave 7 contracts. Real SolidCraft in disposable workspaces, simulated SolidWorks only."""
import contextlib
import http.client
import io
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from pcba_workbench import cli, custom_models as models
from pcba_workbench.adapters import solidworks_com as sw
from pcba_workbench.adapters.kicad_pcb import parse_kicad_pcb, preview_kicad_pcb
from pcba_workbench.adapters.solidcraft_cli import SolidCraftCLI
from pcba_workbench.bridge import JobManager
from pcba_workbench.errors import InputError, ModelResolveError, ProjectError, ToolError
from pcba_workbench.geometry import placement_matrix
from pcba_workbench.web import create_server, project_detail
from pcba_workbench.workbench_api import preview_input

ROOT = Path(__file__).resolve().parents[1]
RECT = '(gr_rect (start 10 20) (end 70 60) (layer "Edge.Cuts"))'
LINES = """
(gr_line (start 10 20)(end 70 20)(layer Edge.Cuts))
(gr_line (start 70 60)(end 70 20)(layer Edge.Cuts))
(gr_line (start 70 60)(end 10 60)(layer Edge.Cuts))
(gr_line (start 10 20)(end 10 60)(layer Edge.Cuts))
"""
ROUND = """
(gr_line (start 12 20)(end 68 20)(layer "Edge.Cuts"))
(gr_arc (start 68 20)(mid 69.414214 20.585786)(end 70 22)(layer "Edge.Cuts"))
(gr_line (start 70 22)(end 70 58)(layer "Edge.Cuts"))
(gr_arc (start 70 58)(mid 69.414214 59.414214)(end 68 60)(layer "Edge.Cuts"))
(gr_line (start 68 60)(end 12 60)(layer "Edge.Cuts"))
(gr_arc (start 12 60)(mid 10.585786 59.414214)(end 10 58)(layer "Edge.Cuts"))
(gr_line (start 10 22)(end 10 58)(layer "Edge.Cuts"))
(gr_arc (start 10 22)(mid 10.585786 20.585786)(end 12 20)(layer "Edge.Cuts"))
"""
LEGACY = """
(footprint "Parts:Module" (layer "F.Cu")(at 40 36 -90)(tstamp uid1)
 (fp_text reference "U1" (at 0 0))(fp_text value "Display (OLED)" (at 0 1)))
"""
FOOTPRINTS = r"""
(footprint "Parts:Module" (layer "F.Cu")(at 40 36 -90)(uuid "uid1")
 (property "Reference" "U1")(property "Value" "Display (OLED)")
 (property "Manufacturer" "A \"B\"")(property "MPN" "P1")(property "LCSC" "C123"))
(footprint "Parts:Socket" (layer B.Cu)(at 58 49 90)(property "Reference" "J1")
 (pad "" np_thru_hole circle (at 1 2)(drill 1.27))
 (pad "1" thru_hole circle (at 0 0)(drill 0.8)))
(footprint "MountingHole:M3" (layer F.Cu)(at 16 26 90)(property "Reference" "H1")
 (pad "1" thru_hole circle (at 2 0)(drill 3.201)))
(footprint "TP" (layer F.Cu)(at 15 30)(property "Reference" "TP2"))
(footprint "Fiducial:F" (layer F.Cu)(at 15 40)(property "Reference" "F1"))
(footprint "X" (layer F.Cu)(at 15 50)(property "Reference" "R2")(attr smd dnp))
(footprint "X" (layer F.Cu)(at 15 52)(property "Reference" "R3")(attr exclude_from_bom))
(footprint "X" (layer F.Cu)(at 15 54)(property "Reference" "R4")(attr virtual))
"""
MODULE = dict(length_mm=28, width_mm=12)
BOX = dict(length_mm=8, width_mm=4, height_mm=2)


class Wave7(unittest.TestCase):
    def setUp(self):
        self.w = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT, prefix="wave7-")))
        self.tool = SolidCraftCLI()
        self.path = self.w / "test.kicad_pcb"
        self.exe = self.w / "SLDWORKS.exe"
        self.exe.touch()

    def pcb(self, outline=RECT, parts=FOOTPRINTS, thickness="(general (thickness 1.2))", version=20240108):
        self.path.write_text(f"(kicad_pcb (version {version}) {thickness} {outline} {parts})", encoding="utf-8")
        return self.path

    def serve(self):
        self.server = create_server(self.w, 0)
        thread = threading.Thread(target=self.server.serve_forever, args=(.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        return self.server.job_manager

    def request(self, path, data=None, status=200, token=True):
        with contextlib.closing(http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=30)) as conn:
            headers = {"X-Workbench-Token": self.server.token} if token else {}
            conn.request("GET" if data is None else "POST", path, None if data is None else json.dumps(data), headers)
            response = conn.getresponse()
            raw = response.read()
            self.assertEqual(response.status, status, raw[:400])
            return json.loads(raw) if response.getheader("Content-Type", "").startswith("application/json") else raw

    def wait(self, path):
        deadline = time.monotonic()+120
        while time.monotonic() < deadline:
            row = self.request(path)
            if row["status"] in ("done", "error"):
                self.assertEqual(row["status"], "done", row)
                return row
            time.sleep(.05)
        self.fail(path)

    def command(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as stream:
            self.assertEqual(cli.main(["--workspace", str(self.w), *args, "--json"]), 0)
        return json.loads(stream.getvalue())

    def test_templates_real_solidcraft(self):
        cases = [
            ("box", dict(BOX, standoff_z_mm=2), [8, 4, 2]),
            ("cylinder", dict(diameter_mm=5, height_mm=7), [5, 5, 7]),
            ("board_module", MODULE, [28, 12, 8.6]),
            ("board_module", dict(MODULE, header_rows=0, top_component_height_mm=0), [28, 12, 1.6]),
            ("board_module", dict(MODULE, header_rows=1), [28, 12, 8.6]),
            ("switch_actuator", dict(length_mm=7, width_mm=3, housing_height_mm=2, standoff_z_mm=1,
             actuator_length_mm=2, actuator_width_mm=1, actuator_height_mm=2, pin_count=3), [7, 3, 8])]
        for direction in ("+X", "-X", "+Y", "-Y"):
            cases.append(("connector_port", dict(BOX, port_direction=direction, pin_count=2),
                          [8.8, 4, 5] if direction.endswith("X") else [8, 4.8, 5]))
        for template, params, size in cases:
            with self.subTest(template=template, params=params):
                m = models.create_parametric_custom_part(self.w, self.tool, template=template, params=params)
                self.assertEqual(m["status"], "sourced_unverified")
                self.assertTrue(m["closed"])
                self.assertEqual(m["nominal_size_mm"], size)
                folder = self.w / "cache/custom_models" / m["model_key"] / "v1"
                self.assertEqual(models.read_custom_model(self.w, m["model_key"]), m)
                self.assertTrue((folder / "part.sc").stat().st_size)
                for a, b in zip(m["size_mm"], size):
                    self.assertAlmostEqual(a, b, places=5)
                if template == "connector_port":
                    axis = int(params["port_direction"].endswith("Y"))
                    self.assertAlmostEqual(m["bbox_mm"]["max"][axis], [4, 2][axis] +
                                           (.8 if params["port_direction"][0] == "+" else 0))

    def test_proof_gates_and_workspace_matching(self):
        m = self.command("model", "create-parametric", "--template", "box", "--params-json", json.dumps(BOX),
                         "--footprint", " parts:MODULE ", "--confirm-verified")
        self.assertFalse(m["verified"])
        inst = parse_kicad_pcb(self.pcb()).instances[0]
        self.assertEqual(models.match_custom_model(self.w, inst, {})["model_key"], m["model_key"])
        with self.assertRaises(ModelResolveError):
            models.verify_custom_model(self.w, m["model_key"], nominal_size_mm=[8, 4, 2], confirm_verified=True)
        for params in (dict(BOX, height_mm=False), dict(BOX, bad=1), dict(BOX, width_mm=float("inf"))):
            with self.assertRaises(ModelResolveError):
                models.create_parametric_custom_part(self.w, self.tool, template="box", params=params)
        for closed, width in ((False, 4), (True, 4.101)):
            result = dict(bodies=[dict(closed=closed, bbox=dict(min=[0, 0, 0], max=[8, width, 2]))])
            with patch.object(self.tool, "eval_path", return_value=result), self.assertRaises(ModelResolveError):
                models.create_parametric_custom_part(self.w, self.tool, template="box", params=BOX,
                                                     source_note="fixture", confirm_verified=True)

    def test_explicit_confirmation_and_fixed_axes(self):
        m = models.create_parametric_custom_part(self.w, self.tool, template="box", params=BOX,
                                                 source_url="https://example.invalid/drawing")
        self.assertFalse(m["verified"])
        with self.assertRaises(ModelResolveError):
            models.verify_custom_model(self.w, m["model_key"], nominal_size_mm=[8, 4, 2])
        with self.assertRaises(ModelResolveError):
            models.verify_custom_model(self.w, m["model_key"], nominal_size_mm=[4, 8, 2], confirm_verified=True)
        v = models.verify_custom_model(self.w, m["model_key"], nominal_size_mm=[8, 4, 2], confirm_verified=True)
        self.assertEqual(v["verification"]["source_url"], m["source_url"])
        self.assertTrue(models.verified_envelope(v))
        v["verification"]["source_url"] = ""
        self.assertFalse(models.verified_envelope(v))

    def test_kicad_6_7_8(self):
        for version, outline in ((20211014, RECT), (20221018, LINES)):
            s = parse_kicad_pcb(self.pcb(outline, LEGACY, "", version), default_thickness_mm=2)
            self.assertEqual(s.board.thickness_mm, 2)
            self.assertIn("板厚", s.warnings[0])
            self.assertEqual(s.instances[0].value, "Display (OLED)")
            self.assertEqual(s.instances[0].instance_id, "uid1")
            self.assertEqual(s.board.width_mm, 60)
        s = parse_kicad_pcb(self.pcb(ROUND))
        self.assertEqual((s.source_adapter, s.revision_kind), ("kicad_pcb", "kicad_pcb_native"))
        self.assertEqual((s.board.outline_kind, s.board.corner_radius_mm), ("rounded_rectangle", 2))
        self.assertEqual((s.board.thickness_mm, s.board.height_mm), (1.2, 40))
        u, j = s.instances
        self.assertEqual((u.manufacturer, u.supplier_part, u.manufacturer_part), ('A "B"', "C123", "P1"))
        self.assertEqual((u.x_mm, u.y_mm, u.rotation_deg, u.side), (0, 4, 270, "top"))
        self.assertEqual((j.x_mm, j.y_mm, j.side), (18, -9, "bottom"))
        rot, _ = placement_matrix(j, 1.2)
        self.assertEqual([row[0] for row in rot], [0, 1, 0])
        self.assertEqual([(h.x_mm, h.y_mm, h.diameter_mm) for h in s.board.holes],
                         [(20, -8, 1.27), (-24, 16, 3.201)])
        self.assertEqual({i["refdes"] for i in s.excluded_instances}, {"H1", "TP2", "F1", "R2", "R3", "R4"})
        preview = preview_kicad_pcb(self.path)
        self.assertEqual(preview_input(self.path, "kicad_pcb"), preview)
        self.assertEqual(preview["instance_count"], 2)
        self.assertEqual(len(preview["samples"]["instances"]), 2)

    def test_kicad_reject_invalid_outlines_and_syntax(self):
        for outline in (LINES.replace("10 60", "11 60", 1), ROUND.replace("69.414214", "69.1", 1),
                        RECT + LINES, "(", '(gr_circle (layer "Edge.Cuts"))', LINES + LINES):
            with self.subTest(outline=outline), self.assertRaises(InputError):
                parse_kicad_pcb(self.pcb(outline))

    def test_api_generate_verified_module_rebuild(self):
        self.serve()
        self.assertEqual(set(self.request("/api/models/templates")["templates"]), set(models.PARAMETRIC_TEMPLATES))
        payload = dict(input_path=str(self.pcb(ROUND)), adapter="kicad_pcb")
        self.assertEqual(self.request("/api/projects/preview-input", payload)["preview"]["instance_count"], 2)
        for fp, template, params in (("Parts:Module", "box", BOX),
                                     ("Parts:Socket", "connector_port", dict(BOX, port_direction="+X"))):
            models.create_parametric_custom_part(self.w, self.tool, template=template, params=params, footprint=fp)
        submitted = self.request("/api/projects/generate", dict(payload, project_name="board"), 202)
        generated = self.wait(submitted["job_url"])["result"]
        create = dict(template="board_module", params=MODULE, project_id="board", instance_id="uid1",
                      source_note="Synthetic module drawing", confirm_verified=True)
        url = "/api/models/create-parametric"
        self.request(url, create, 403, token=False)
        m = self.request(url, create)["model"]
        self.assertTrue(m["verified"])
        self.assertLessEqual(m["verification"]["max_error_mm"], .1)
        self.pcb(ROUND, FOOTPRINTS.replace("40 36", "39 36"))
        submitted = self.request("/api/project/board/rebuild", payload, 202)
        rebuilt = self.wait(submitted["job_url"])["result"]
        self.assertEqual(rebuilt["model_path"], generated["model_path"])
        self.assertEqual(models.load_custom_bindings(self.w, "board"), {"uid1": m["model_key"]})
        self.assertEqual(rebuilt["coverage"]["verified_coverage_pct"], 50)
        checks = project_detail(self.w, "board")["validation"]["checks"]
        gate = next(c for c in checks if c["id"] == "verified.dimensions_and_orientation")
        self.assertEqual(gate["status"], "pass")
        self.assertEqual(gate["details"]["evidence"]["uid1"], m["verification"])

    def project(self, pid):
        project = self.w / "projects" / pid
        (project / "exports").mkdir(parents=True)
        (project / "baseline.json").write_text(json.dumps(dict(project_id=pid)))
        (project / "exports/pcba.step").write_bytes(b"ISO-10303-21;")
        return project

    def test_batch_status_order_error_restart(self):
        self.project("one")
        self.project("two")
        manager = self.serve()
        with self.assertRaises(ProjectError):
            manager.submit_batch_regenerate(["one", "bad"], {})
        self.assertEqual(manager.list(), [])
        order = []
        ready, resume = threading.Event(), threading.Event()

        def execute(job, progress):
            order.append(job["project_id"])
            if len(order) == 1:
                progress("models", 40, "test")
                ready.set()
                resume.wait(10)
                raise ToolError("intentional")
            return {}

        with patch.object(manager, "_execute", side_effect=execute):
            submitted = self.request("/api/projects/batch-regenerate",
                                     dict(project_ids=["two", "one"], options=dict(export_quality="fine")), 202)
            self.assertTrue(ready.wait(5))
            url = submitted["batch_url"]
            try:
                batch = self.request(url)
                self.assertEqual((batch["progress"], batch["status"]), (20, "running"))
                self.assertEqual(self.request("/api/batches")["batches"][0]["batch_id"], batch["batch_id"])
            finally:
                resume.set()
            manager.close()
        self.assertEqual(order, ["two", "one"])
        batch = self.request(url)["batch"]
        self.assertEqual((batch["progress"], batch["succeeded"], batch["failed"], batch["status"]), (100, 1, 1, "error"))
        self.assertTrue((self.w / "jobs" / f"batch-{batch['batch_id']}.json").is_file())
        self.request("/api/batch/unknown", status=404)
        with contextlib.closing(JobManager(self.w)) as reopened:
            self.assertEqual(reopened.list_batches(), [batch])
            self.assertEqual(len(reopened.list()), 2)

    def test_batch_write_failure_does_not_launch_partial_queue(self):
        self.project("a")
        self.project("b")
        with contextlib.closing(JobManager(self.w)) as manager:
            persist = manager._persist

            def save(job):
                if job["project_id"] == "b":
                    raise OSError("disk full")
                persist(job)

            with patch.object(manager, "_persist", side_effect=save), self.assertRaises(OSError):
                manager.submit_batch_regenerate(["a", "b"], {})
            self.assertEqual(manager.list(), [])
            self.assertEqual(list(manager.jobs_dir.glob("*.json")), [])

    def test_real_batch_cli(self):
        self.pcb(RECT, LEGACY.replace("Parts:Module", "Resistor_SMD:R_0603_1608Metric")
                 .replace("U1", "R1").replace("Display (OLED)", "10k"))
        revisions = [self.command("generate-kicad", "--input", str(self.path), "--project", pid)["revision_id"]
                     for pid in ("p1", "p2")]
        result = self.command("batch-regenerate", "--projects", "p1", "p2", "--quality", "fine",
                              "--feature-tree", "parametric_tree")
        self.assertEqual((result["progress"], result["succeeded"], result["status"]), (100, 2, "done"))
        for pid, revision in zip(("p1", "p2"), revisions):
            base = json.loads((self.w / "projects" / pid / "baseline.json").read_text(encoding="utf-8"))
            self.assertEqual((base["revision_id"], base["export_quality"], base["feature_tree_mode"]),
                             (revision, "fine", "parametric_tree"))

    def runner(self, cmd, **kw):
        script, step, target = map(Path, cmd[-3:])
        code = script.read_text(encoding="utf-8-sig")
        for method in ("GetActiveObject", "LoadFile4", "SaveAs3", "CloseDoc", "ExitApp", "ActivateDoc3"):
            self.assertIn(method, code)
        self.assertNotIn("Stop-Process", code)
        self.assertTrue(step.is_file())
        self.assertEqual(kw["timeout"], 180)
        target.write_bytes(sw.OLE2_MAGIC + b"mock")
        target.with_name("pcba-ref-00001.SLDPRT").write_bytes(sw.OLE2_MAGIC + b"part")
        return subprocess.CompletedProcess(cmd, 0)

    def test_mock_solidworks_contract(self):
        folder = self.project("p") / "exports"
        step, out = folder / "pcba.step", folder / "pcba.SLDASM"
        with self.assertRaisesRegex(ToolError, "SolidWorks"):
            sw.export_step_to_sldasm(step, out, solidworks_exe=self.w / "missing.exe", runner=self.runner)
        with self.assertRaisesRegex(ToolError, "STEP"):
            sw.export_step_to_sldasm(self.w / "missing.step", out, solidworks_exe=self.exe, runner=self.runner)
        with self.assertRaisesRegex(ToolError, "OLE2"):
            sw.verify_ole2_solidworks_file(step)
        result = sw.export_step_to_sldasm(step, out, solidworks_exe=self.exe, runner=self.runner)
        self.assertTrue(result["verified_ole2"])
        self.assertEqual(result["bytes"], out.stat().st_size)
        self.assertEqual(len(result["sldprt_files"]), 1)

        def fake(cmd, **kw):
            result = self.runner(cmd, **kw)
            Path(cmd[-1]).write_bytes(step.read_bytes())
            return result

        with self.assertRaisesRegex(ToolError, "OLE2"):
            sw.export_step_to_sldasm(step, out, solidworks_exe=self.exe, runner=fake)
        self.assertEqual(out.read_bytes(), sw.OLE2_MAGIC + b"mock")
        self.assertFalse(list(folder.glob(".sld-*")))

    def test_solidworks_timeout_and_invalid_part(self):
        folder = self.project("p") / "exports"
        step, out = folder / "pcba.step", folder / "pcba.SLDASM"

        def timeout(cmd, **kw):
            raise subprocess.TimeoutExpired(cmd, kw["timeout"])

        def invalid(cmd, **kw):
            result = self.runner(cmd, **kw)
            Path(cmd[-1]).with_name("pcba-ref-00001.SLDPRT").write_bytes(b"ISO-10303-21;")
            return result

        for runner, message in ((timeout, "超时"), (invalid, "OLE2")):
            with self.assertRaisesRegex(ToolError, message):
                sw.export_step_to_sldasm(step, out, solidworks_exe=self.exe, runner=runner)
            self.assertFalse(out.exists())
            self.assertFalse(list(folder.glob("*.SLDPRT")))

    def test_mock_export_job_files_cli(self):
        project = self.project("p")
        (self.w / "settings.json").write_text(json.dumps(dict(solidworks=str(self.exe))))
        self.serve()
        url = "/api/project/p/export-sld"
        with patch.object(sw.subprocess, "run", side_effect=self.runner):
            self.request(url, {}, 403, token=False)
            job = self.wait(self.request(url, {}, 202)["job_url"])
            self.assertEqual(job["kind"], "export_sld")
            self.assertTrue(job["result"]["verified_ole2"])
            self.assertTrue(self.command("export-sld", "--project", "p")["verified_ole2"])
        detail = project_detail(self.w, "p")
        self.assertIn("sldasm", {f["kind"] for f in detail["files"]})
        download = detail["downloads"]["sldasm"]
        self.assertEqual(self.request(download), sw.OLE2_MAGIC + b"mock")
        self.assertEqual(self.request("/media/p/exports/pcba-ref-00001.SLDPRT"), sw.OLE2_MAGIC + b"part")
        (project / "exports/pcba.SLDASM").write_bytes(b"ISO-10303-21;")
        self.assertNotIn("sldasm", project_detail(self.w, "p")["downloads"])
        self.request(download, status=404)
        (project / "exports/pcba.SLDASM").write_bytes(sw.OLE2_MAGIC + b"mock")
        (project / "exports/pcba.step").write_bytes(b"new STEP")
        self.assertNotIn("sldasm", project_detail(self.w, "p")["downloads"])
