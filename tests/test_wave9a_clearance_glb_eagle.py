"""Synthetic Wave 9A fixtures, independent of any user workspace."""
import contextlib
import http.client
import io
import json
import math
import struct
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from pcba_workbench import cli
from pcba_workbench.adapters.eagle_brd import parse_eagle_brd, preview_eagle_brd
from pcba_workbench.adapters.solidcraft_cli import SolidCraftCLI
from pcba_workbench.bridge import JobManager
from pcba_workbench.clearance import analyze_clearance, render_clearance_markdown
from pcba_workbench.diffing import revision_file
from pcba_workbench.domain import Board, DesignSnapshot, Hole, Instance, ManualOverride, ModelBinding
from pcba_workbench.errors import InputError
from pcba_workbench.exporters.glb import export_stl_to_glb
from pcba_workbench.exporters.html_dossier import export_html_dossier
from pcba_workbench.geometry import placement_matrix
from pcba_workbench.pipeline import regenerate_project_settings, save_manual_overrides
from pcba_workbench.reports import build_coverage, write_coverage_reports
from pcba_workbench.web import create_server, project_detail
from pcba_workbench.workbench_api import preview_input, project_scene, read_json

RECT = [(10, 10, 50, 10, 0), (50, 10, 50, 30, 0), (50, 30, 10, 30, 0), (10, 30, 10, 10, 0)]
ROUND = [(12, 10, 48, 10, 0), (48, 10, 50, 12, 90), (50, 12, 50, 28, 0), (50, 28, 48, 30, 90),
         (48, 30, 12, 30, 0), (12, 30, 10, 28, 90), (10, 28, 10, 12, 0), (10, 12, 12, 10, 90)]
ELEMENTS = """
<element name="R1" package="R0603" value="10k" x="28" y="24" rot="R90">
 <attribute name="MPN" value="X1"/><attribute name="LCSC" value="C123"/>
 <attribute name="MANUFACTURER" value="ACME"/>
</element>
<element name="C1" package="C0603" value="100n" x="32" y="18" rot="MR180">
 <attribute name="LCSC" value="C456"/>
</element>
<element name="TP1" package="TP" x="20" y="20"/>
<element name="F1" package="FIDUCIAL" x="15" y="20"/>
<element name="H1" package="MountingHole" library="lib" x="40" y="23" rot="MR90"/>
<element name="R2" package="R0603" x="30" y="11"><attribute name="DNP" value="yes"/></element>
"""


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


class Fixture(unittest.TestCase):
    def setUp(self):
        self.w = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.path = self.w / "test.brd"
        self.folder = self.w / "projects" / "demo"

    def eagle(self, wires=RECT, metadata="", elements=ELEMENTS):
        edges = "".join(f'<wire layer="20" x1="{a}" y1="{b}" x2="{c}" y2="{d}" curve="{r}"/>'
                        for a, b, c, d, r in wires)
        self.path.write_text(f"""<?xml version="1.0"?>
<!DOCTYPE eagle SYSTEM "eagle.dtd">
<eagle version="9.6"><drawing><board>{metadata}
<plain>{edges}<hole x="15" y="15" drill="3.2"/></plain>
<libraries><library name="lib"><packages><package name="MountingHole">
<pad name="1" drill="2.7" x="2" y="1"/></package></packages></library></libraries>
<elements>{elements}</elements></board></drawing></eagle>""", encoding="utf-8")
        return self.path

    def command(self, command, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()) as errors:
            result = cli.main(["--workspace", str(self.w), command, "--project", "demo", *args, "--json"])
        self.assertEqual(result, 0, errors.getvalue())
        return json.loads(output.getvalue())


class PortableTests(Fixture):
    def setUp(self):
        super().setUp()
        self.a = Instance("a", "U1", "top", 0, 0, 0)
        self.b = Instance("b", "J1", "top", 4, 0, 0)
        self.snap = DesignSnapshot("1.0", "synthetic", "test", "", "", Board(20, 10, 1.6),
                                   [self.a, self.b]).finalize_revision()
        self.models = {k: ModelBinding(k, ref, status, family=family, local_bbox_min=[-1, -1, 0],
                                      local_bbox_max=[1, 1, 1.5])
                       for k, ref, status, family in (("a", "U1", "approx_unverified", "chip"),
                                                      ("b", "J1", "sourced_unverified", "usb_c"))}
        self.reports = self.folder / "reports"
        self.stl = self.folder / "exports/pcba.stl"
        self.glb = self.stl.with_suffix(".glb")

    def publish(self, title="Demo"):
        self.snap.finalize_revision()
        write_json(self.folder / "baseline.json", dict(project_name=title, project_id="demo",
                   revision_id=self.snap.revision_id, model_bindings={k: v.to_dict() for k, v in self.models.items()}))
        write_json(revision_file(self.folder, self.snap.revision_id), self.snap.to_dict())
        write_coverage_reports(self.reports, build_coverage(self.snap, self.models))
        write_json(self.reports / "validation.json", dict(overall="passed_with_warnings",
                   checks=[dict(name="checked", status="pass"), dict(name="Review <script>", status="warn")]))
        write_json(self.reports / "diff-latest.json", dict(old_revision_id="old-rev", summary={"added": 2}))
        report = analyze_clearance(self.snap, self.models)
        write_json(self.reports / "clearance.json", report)
        (self.reports / "clearance.md").write_text(render_clearance_markdown(report), encoding="utf-8")
        self.stl.parent.mkdir(exist_ok=True)
        self.stl.write_bytes(struct.pack("<80sI", b"test", 3) + b"".join(
            struct.pack("<12fH", 0, 0, 0, *tri, 0) for tri in (
                (-1, -1, 0, 2, -1, 0, 1, 1, 0), (2, 0, 1, 2, 0, 3, 2, 1, 1),
                (-1, -1, 2, 2, -1, 2, 1, 1, 2.1))))

    def start(self):
        server = create_server(self.w, port=0)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.server = server

    def request(self, path, method="GET", data=None, status=200):
        with contextlib.closing(http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)) as conn:
            conn.request(method, path, body=json.dumps(data) if data is not None else None,
                         headers={"X-Workbench-Token": self.server.token})
            response = conn.getresponse()
            body = response.read()
            self.assertEqual(response.status, status, body[:200])
            return json.loads(body) if "application/json" in response.getheader("Content-Type") else body

    def test_clean_override_overlap_and_z_separation(self):
        report = analyze_clearance(self.snap, self.models)
        self.assertEqual(report["summary"]["total_findings"], 0)
        overrides = {"b": ManualOverride("b", "J1", dx_mm=-3)}
        report = analyze_clearance(self.snap, self.models, manual_overrides=overrides)
        overlap, = report["findings"]
        self.assertEqual(overlap["refs"], ["U1", "J1"])
        self.assertEqual(overlap["instance_ids"], ["a", "b"])
        self.assertEqual(overlap["penetration_mm"], [1, 2, 1.5])
        self.assertEqual(overlap["min_penetration_mm"], 1)
        self.assertEqual(overlap["overlap_bbox"], {"min": [0, -1, 0], "max": [1, 1, 1.5]})
        self.assertEqual(report["summary"]["approx_involved"], 1)
        self.b.side = "bottom"
        self.assertFalse(analyze_clearance(self.snap, self.models, manual_overrides=overrides)["findings"])

    def test_strict_thresholds_and_hidden_layers(self):
        self.b.x_mm = 1.95
        self.snap.board.holes = [Hole(-3, 0, 2)]
        self.assertFalse(analyze_clearance(self.snap, self.models)["findings"])
        self.b.x_mm = 9.05
        self.assertFalse(analyze_clearance(self.snap, self.models)["findings"])
        self.b.x_mm = 0
        hidden = analyze_clearance(self.snap, self.models, layer_selection={"ports": False})
        self.assertEqual(hidden["summary"]["evaluated_instances"], 1)
        self.assertFalse(hidden["findings"])
        for bad in (-1, math.nan, math.inf):
            with self.assertRaises(InputError):
                analyze_clearance(self.snap, self.models, hole_keepout_mm=bad)

    def test_hole_edge_corner_and_intrusion(self):
        self.snap.board.holes = [Hole(0, 0, 1), Hole(-1.6, -1.8, 1)]
        report = analyze_clearance(self.snap, self.models)
        self.assertEqual(report["summary"]["hole_violations"], 2)
        first, second = report["findings"]
        self.assertTrue(first["intrudes_hole"])
        self.assertEqual(first["clearance_mm"], -0.5)
        self.assertEqual(second["clearance_mm"], 0.5)
        self.assertIn("侵占孔区", render_clearance_markdown(report))

    def test_overhang_rotated_bottom_and_manifest(self):
        self.a.side, self.a.x_mm, self.a.y_mm = "bottom", -9, -4
        self.b.x_mm = 10
        models = {"a": dict(bbox_mm=dict(min=[0, 0, 0], max=[2, 3, 1]), status="approx_unverified"),
                  "b": self.models["b"]}
        findings = analyze_clearance(self.snap, models, manual_overrides={"a": {"drot_deg": 90}})["findings"]
        self.assertEqual([f["severity"] for f in findings], ["warn", "info"])
        self.assertEqual(findings[0]["overhang_mm"], {"left": 2, "bottom": 1})
        self.assertEqual(findings[1]["overhang_mm"], {"right": 1})
        self.assertFalse(findings[1]["involves_approx"])

    def test_scene_http_cli_and_published_report(self):
        self.snap.board.holes = [Hole(-3, 0, 2)]
        self.publish()
        self.start()
        base = "/api/project/demo"
        self.request(base+"/overrides", "PUT", dict(instance_id="b", dx_mm=-4))
        live = self.request(base+"/scene")["clearance"]
        self.assertEqual(live["summary"]["overlaps"], 1)
        self.assertEqual(live["findings"], self.request(base+"/clearance")["findings"])
        report = self.request(base+"/clearance?hole_keepout_mm=1.1")
        self.assertEqual(report["summary"]["hole_violations"], 2)
        self.assertEqual(self.command("clearance", "--hole-keepout-mm", "1.1")["summary"], report["summary"])
        self.request(base+"/clearance?hole_keepout_mm=nan", status=400)
        self.assertIn("干涉", self.request(base+"/report/clearance.md").decode())
        self.assertEqual(read_json(self.reports / "clearance.json")["summary"]["overlaps"], 0)
        baseline = read_json(self.folder / "baseline.json")
        write_json(self.folder / "baseline.json", dict(baseline, layer_selection={"ports": False}))
        self.assertEqual(project_scene(self.w, "demo")["clearance"]["summary"]["overlaps"], 0)

    def test_glb_chunks_attributes_and_materials(self):
        self.publish()
        info = export_stl_to_glb(self.stl, self.glb)
        raw = self.glb.read_bytes()
        self.assertEqual((info["bytes"], info["triangles"], info["primitives"]), (len(raw), 3, 3))
        self.assertEqual(struct.unpack_from("<4sII", raw), (b"glTF", 2, len(raw)))
        n, kind = struct.unpack_from("<I4s", raw, 12)
        self.assertEqual((kind, n % 4), (b"JSON", 0))
        doc = json.loads(raw[20:20+n])
        self.assertEqual(doc["asset"]["version"], "2.0")
        self.assertEqual(doc["scenes"][doc["scene"]]["nodes"], [0])
        self.assertEqual(doc["nodes"][0]["scale"], [.001]*3)
        size, kind = struct.unpack_from("<I4s", raw, 20+n)
        buf = raw[28+n:]
        self.assertEqual((kind, size % 4, size), (b"BIN\0", 0, len(buf)))
        self.assertEqual(doc["buffers"], [{"byteLength": size}])
        primitives = doc["meshes"][0]["primitives"]
        self.assertEqual([p["material"] for p in primitives], [0, 1, 2])
        for primitive in primitives:
            self.assertIn("pbrMetallicRoughness", doc["materials"][primitive["material"]])
            self.assertEqual(primitive["mode"], 4)
            for name in ("POSITION", "NORMAL"):
                acc = doc["accessors"][primitive["attributes"][name]]
                self.assertEqual((acc["componentType"], acc["type"], acc["count"]), (5126, "VEC3", 3))
                view = doc["bufferViews"][acc["bufferView"]]
                start = view["byteOffset"]
                self.assertEqual((start % 4, view["byteLength"]), (0, 36))
                vectors = list(struct.iter_unpack("<3f", buf[start:start+36]))
                for key, fn in (("min", min), ("max", max)):
                    self.assertEqual(acc[key], list(map(fn, zip(*vectors))))
                if name == "NORMAL":
                    for normal in vectors:
                        self.assertAlmostEqual(math.hypot(*normal), 1)

    def test_glb_reject_bad_stl_without_replacing_file(self):
        self.publish()
        self.glb.write_bytes(b"old")
        for data in (b"solid ascii", self.stl.read_bytes()[:-1], bytes(84),
                     struct.pack("<80sI12fH", b"", 1, *([math.nan]*12), 0)):
            self.stl.write_bytes(data)
            with self.assertRaises(InputError):
                export_stl_to_glb(self.stl, self.glb)
            self.assertEqual(self.glb.read_bytes(), b"old")

    def test_dossier_embedded_images_escaping_and_coverage(self):
        self.a.value = '<img src=x onerror="bad()">'
        self.b.x_mm = 1
        self.models["b"].source = "https://example.org/a?b&c"
        self.publish("Board <script>alert('bad')</script>")
        renders = self.folder / "renders"
        renders.mkdir()
        for name in ("iso", "three-view"):
            (renders / (name+".png")).write_bytes(b"\x89PNG\r\n\x1a\n")
        result = export_html_dossier(self.w, "demo")
        page = Path(result["path"]).read_text(encoding="utf-8")
        self.assertEqual(page.count("data:image/png;base64,iVBORw0KGgo="), 2)
        for token in ("&lt;script&gt;", "&#x27;bad&#x27;", "&lt;img src=x onerror=&quot;", "总覆盖（含近似）",
                      "100.00%", "已校验覆盖", ">0.00%", "approx_unverified", "sourced_unverified",
                      "@media print", "old-rev", "component_overlap", "Review &lt;script&gt;"):
            self.assertIn(token, page)
        for token in ("<script", "<img src=x", "http://", "https://", ">checked<"):
            self.assertNotIn(token, page)
        out = self.w / "other.html"
        self.assertEqual(Path(self.command("export-dossier", "--out", str(out))["path"]), out)
        self.assertEqual(out.read_bytes(), (self.reports / "dossier.html").read_bytes())

    def test_export_http_download_bundle_and_allowlist(self):
        self.publish()
        self.start()
        base = "/api/project/demo"
        self.assertEqual(self.command("export-glb")["triangles"], 3)
        self.glb.unlink()
        for kind, magic in (("glb", b"glTF"), ("dossier", b"<!doctype html>")):
            result = self.request(base+"/export-"+kind, "POST")
            details = self.request(base)
            self.assertIn(kind, [f["kind"] for f in details["files"]])
            self.assertEqual(details["downloads"][kind], result["url"])
            self.assertTrue(self.request(result["url"]).startswith(magic))
        self.request(base+"/export-dossier", "POST", {"out": "other.html"}, status=400)
        bundle = self.request(base+"/export-bundle", "POST",
                              dict(target_dir=str(self.w/"out"), include=["glb", "dossier"]))
        self.assertEqual({f["name"] for f in bundle["files"]}, {"pcba.glb", "dossier.html"})
        for suffix in ("html", "md"):
            (self.reports / ("other."+suffix)).write_text("private", encoding="utf-8")
        for name in ("other.html", "other.md", "validation.json", "clearance.json", "../baseline.json"):
            self.request("/media/demo/reports/"+name, status=404)
        self.request(base+"/report/dossier.html", status=404)

    def test_legacy_dossier_does_not_claim_clearance_without_geometry(self):
        self.publish()
        (self.reports / "clearance.json").unlink()
        baseline = read_json(self.folder / "baseline.json")
        baseline.pop("model_bindings")
        write_json(self.folder / "baseline.json", baseline)
        output = Path(export_html_dossier(self.w, "demo")["path"]).read_text(encoding="utf-8")
        self.assertIn("无法判定间隙", output)
        self.assertIn("approx_unverified", output)
        self.assertNotIn("data:image/png", output)

    def test_eagle_offset_hole_in_package_and_split_dimension(self):
        split = [(10, 10, 32, 10, 0), (50, 10, 32, 10, 0), *RECT[1:]]
        path = self.eagle(split)
        path.write_text(path.read_text(encoding="utf-8").replace('<pad name="1"', '<hole'), encoding="utf-8")
        self.assertEqual(parse_eagle_brd(path).board.holes[1], Hole(11, 5, 2.7))

    def test_eagle_rectangle_mirror_holes_and_preview(self):
        s = parse_eagle_brd(self.eagle(), default_thickness_mm=1.2)
        self.assertEqual((s.source_adapter, s.revision_kind), ("eagle_brd", "eagle_brd_native"))
        self.assertEqual((s.board.width_mm, s.board.height_mm, s.board.thickness_mm), (40, 20, 1.2))
        self.assertIn("板厚", s.warnings[0])
        self.assertEqual(s.board.holes, [Hole(-15, -5, 3.2), Hole(11, 5, 2.7)])
        a, b = s.instances
        self.assertEqual((a.side, a.rotation_deg, a.x_mm, a.y_mm), ("top", 90, -2, 4))
        self.assertEqual((a.manufacturer, a.manufacturer_part, a.supplier_part), ("ACME", "X1", "C123"))
        self.assertEqual((b.side, b.x_mm, b.y_mm), ("bottom", 2, -2))
        rot, t = placement_matrix(b, 1.2)
        self.assertEqual((rot[0][0], rot[1][1], t[2]), (1, -1, -1.2))
        self.assertEqual({e["refdes"] for e in s.excluded_instances}, {"TP1", "F1", "H1", "R2"})
        preview = preview_eagle_brd(self.path)
        self.assertEqual(preview, preview_input(self.path, "eagle_brd"))
        self.assertEqual((preview["instance_count"], preview["board_thickness_mm"]), (2, 1.6))

    def test_eagle_rounded_both_directions_and_thickness(self):
        for wires in (ROUND, [(c, d, a, b, -r) for a, b, c, d, r in ROUND]):
            board = parse_eagle_brd(self.eagle(wires,
                '<attributes><attribute name="BOARD_THICKNESS" value="2mm"/></attributes>')).board
            self.assertEqual((board.outline_kind, board.corner_radius_mm, board.thickness_mm),
                             ("rounded_rectangle", 2, 2))
        stack = ('<designrules><param name="layerSetup" value="(1*16)"/>'
                 '<param name="mtCopper" value="' + '0.035mm '*16 + '"/>'
                 '<param name="mtIsolate" value="1.5mm"/></designrules>')
        self.assertAlmostEqual(parse_eagle_brd(self.eagle(metadata=stack)).board.thickness_mm, 1.57)

    def test_eagle_invalid_outline_xml_and_rotation(self):
        for wires in (RECT[:-1], RECT+RECT, RECT[:3]+[(10, 30, 15, 10, 0)],
                      ROUND[:1]+[(48, 10, 50, 12, -90)]+ROUND[2:], ROUND[:-1]):
            with self.subTest(wires=wires), self.assertRaises(InputError):
                parse_eagle_brd(self.eagle(wires))
        for bad in ("MRnan", "M90", "R90junk"):
            with self.assertRaises(InputError):
                parse_eagle_brd(self.eagle(elements=ELEMENTS.replace("MR180", bad)))
        self.path.write_text("<eagle>", encoding="utf-8")
        with self.assertRaises(InputError):
            parse_eagle_brd(self.path)

    def test_queue_generate_and_rebuild_options_without_cad(self):
        self.eagle()
        with patch("pcba_workbench.bridge.SolidCraftCLI"), \
                patch("pcba_workbench.bridge.generate_project_from_snapshot", return_value={}) as generate, \
                patch("pcba_workbench.bridge.rebuild_project_from_snapshot", return_value={}) as rebuild:
            manager = JobManager(self.w)
            try:
                for submit in (manager.submit_generate, manager.submit_rebuild):
                    submit("demo", self.path, adapter="eagle_brd", default_thickness_mm=2)
            finally:
                manager.close()
            for operation in (generate, rebuild):
                snapshot = operation.call_args.args[2]
                self.assertEqual((snapshot.source_adapter, snapshot.board.thickness_mm), ("eagle_brd", 2))


class SolidCraftTests(Fixture):
    def test_generate_eagle_regenerate_and_rebuild(self):
        original = self.command("generate-eagle", "--input", str(self.eagle(ROUND)), "--default-thickness-mm",
                                "1.2", "--extra-export", "glb")
        self.assertEqual(original["coverage"]["verified_coverage_pct"], 0)
        self.assertEqual(original["coverage"]["total_coverage_pct"], 100)
        reports = self.folder / "reports"
        self.assertEqual(read_json(reports / "clearance.json")["summary"]["evaluated_instances"], 2)
        self.assertTrue((reports / "clearance.md").is_file())
        self.assertIn("clearance.md", [r["name"] for r in project_detail(self.w, "demo")["reports"]])
        self.assertEqual(Path(original["exports"]["glb"]).read_bytes()[:4], b"glTF")
        export_html_dossier(self.w, "demo")
        save_manual_overrides(self.folder, [ManualOverride("R1", "R1", dx_mm=30)])
        regenerate_project_settings(self.w, "demo", SolidCraftCLI(), render_views=(), extra_exports=[])
        self.assertFalse(Path(original["exports"]["glb"]).exists())
        self.assertFalse((reports / "dossier.html").exists())
        self.assertEqual(read_json(reports / "clearance.json")["summary"]["overhangs"], 1)
        manager = JobManager(self.w)
        try:
            job = manager.submit_rebuild("demo", self.eagle(), adapter="eagle_brd")
        finally:
            manager.close()
        done = manager.get(job["id"])
        self.assertEqual(done["status"], "done", done["error"])
        self.assertEqual(done["result"]["diff"]["summary"]["discarded_overrides"], 1)
        self.assertEqual(read_json(reports / "clearance.json")["summary"]["overhangs"], 0)
        self.assertIn("最新修订差异", Path(export_html_dossier(self.w, "demo")["path"]).read_text(encoding="utf-8"))
