"""Wave 3 local HTTP and desktop contracts. All mutations use disposable workspaces."""
from __future__ import annotations

import http.client
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pcba_workbench import __version__, cli, desktop, desktop_shell
from pcba_workbench.adapters.exchange_package import parse_package
from pcba_workbench.adapters.solidcraft_cli import SolidCraftCLI
from pcba_workbench.bridge import IMPORT_SCHEMA, JobManager
from pcba_workbench.doctor import save_settings
from pcba_workbench.domain import Instance
from pcba_workbench.errors import ProjectError, WorkbenchError
from pcba_workbench.web import create_server, project_scene
from tests.test_easyeda_adapter import _raw

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "evals/cases/phase1-demo"
PROJECT = "/api/project/test"


def write(path, value):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(json.dumps(value), encoding="utf-8")


class Wave3HTTP(unittest.TestCase):
    def setUp(self):
        self.w = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT, prefix="wave3-")))
        self.server = create_server(self.w, 0)
        self.port = self.server.server_port
        self.origin = f"http://127.0.0.1:{self.port}"
        thread = threading.Thread(target=self.server.serve_forever, args=(0.025,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.p = self.w / "projects/test"
        self.token = self.server.token

    def request(self, path, method="GET", data=None, status=200, auth=True, **headers):
        if auth and method != "GET":
            headers["X-Workbench-Token"] = self.token
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            conn.request(method, path, None if data is None else json.dumps(data).encode(), headers)
            response = conn.getresponse()
            body = response.read()
            self.assertEqual(response.status, status, (path, body[:500]))
            if response.getheader("Content-Type", "").startswith("application/json"):
                return json.loads(body)
            return body
        finally:
            conn.close()

    def fixture(self):
        snap = parse_package(CASES / "input_v1")
        snap.board.outline_kind = "rounded_rectangle"
        snap.board.corner_radius_mm = 3
        snap.instances.append(Instance("X1", "X1", "bottom", 4, 9, 45, "UNKNOWN", identity_complete=False))
        snap.finalize_revision()
        write(self.p / "project.json", dict(project_id="test", name="test"))
        write(self.p / "baseline.json", dict(project_id="test", revision_id=snap.revision_id,
              object_map={"R1": {}}, model_bindings={"R1": dict(status="approx_unverified", family="chip",
              local_bbox_min=[-1, -1, 0], local_bbox_max=[1, 1, 1]), "X1": dict(status="missing")}))
        write(self.p / "revisions" / snap.revision_id / "design.json", snap.to_dict())
        return snap

    def wait_job(self, submitted, kind, expected="done"):
        job = submitted["job"]
        self.assertEqual((job["kind"], job["status"], job["progress"]), (kind, "queued", 0))
        deadline = time.monotonic() + 120
        stages = set()
        while time.monotonic() < deadline:
            row = self.request(submitted["job_url"])
            stages.add(row["stage"])
            self.assertTrue(row["message"])
            self.assertTrue(0 <= row["progress"] <= 100)
            if row["status"] in ("done", "error"):
                break
            time.sleep(.1)
        self.assertEqual(row["status"], expected, row.get("error"))
        if expected == "done":
            self.assertEqual(row["progress"], 100)
            if kind != "section_render":
                self.assertTrue(stages & {"assembly", "models", "eval", "render", "compose"}, stages)
        self.assertEqual(json.loads((self.w / "jobs" / (job["id"] + ".json")).read_text(encoding="utf-8")), row)
        return row["result"]

    def test_token_origin_and_read_only(self):
        self.assertEqual(self.request("/api/health"), dict(ok=True, mode="interactive",
                         version=__version__, service="pcba-workbench"))
        boot = self.request("/api/bootstrap", Origin=self.origin)
        self.assertTrue(boot["interactive"])
        self.assertEqual(boot["bridge_port"], self.port)
        self.assertEqual(self.request("/api/bootstrap")["token"], boot["token"])
        self.assertIn("solidcraft", boot["doctor"])
        with create_server(self.w / "second", 0) as second:
            self.assertNotEqual(second.token, boot["token"])
        for origin in ("null", "https://pro.lceda.cn", "https://evil.example", "http://localhost:1",
                       self.origin + ".invalid", self.origin + "/"):
            self.assertNotIn("token", self.request("/api/bootstrap", status=403, Origin=origin))
            self.request("/api/settings", "PUT", {}, 403, Origin=origin)
        self.request("/api/bootstrap", status=403, Host="bad.test")
        self.request("/api/bootstrap", status=403, **{"Sec-Fetch-Site": "cross-site"})
        for method in ["PUT", "POST", "DELETE"]:
            self.request("/api/settings", method, {}, 403, auth=False)
            self.request("/api/settings", method, {}, 403, auth=False, **{"X-Workbench-Token": "bad"})
        self.token = boot["token"]
        self.request("/api/settings", "PUT", {"theme": "dark"}, Origin=self.origin)
        self.server.read_only = True
        self.assertEqual(self.request("/api/health")["mode"], "read-only")
        self.assertFalse(self.request("/api/bootstrap")["interactive"])
        for method in ["PUT", "POST", "DELETE"]:
            self.request("/api/settings", method, {}, 403)
        self.request("/api/import", "POST", {"schema": "wrong"}, 400, auth=False, Origin="https://pro.lceda.cn")
        self.assertNotIn(self.token, (self.w / "jobs/bridge-http.log").read_text())

    def test_nested_static_and_traversal(self):
        self.server.static_dir = self.w / "static"
        write(self.w / "static/js/parts.json", {"answer": 42})
        write(self.w / "static/js/secret.txt", {})
        write(self.w / "private.json", {})
        self.assertEqual(self.request("/static/js/parts.json")["answer"], 42)
        for name in ("js/secret.txt", "%2e%2e/private.json", "js/../../private.json",
                     "js%5c..%5c..%5cprivate.json", "js/parts.json:secret.json", "js/.private.json"):
            self.request("/static/" + name, status=404)

    def test_scene_ghost_and_manual_poses(self):
        snap = self.fixture()
        url = PROJECT + "/overrides"
        self.request(url, "PUT", dict(instance_id="X1", dx_mm=3, drot_deg=45))
        self.request(url, "PUT", dict(instance_id="X1", dy_mm=-1))
        self.assertTrue((self.p / "manual_overrides.json").is_file())
        scene = self.request(PROJECT + "/scene")
        self.assertEqual(len(scene["instances"]), len(snap.instances))
        self.assertEqual(scene["board"]["corner_radius_mm"], 3)
        self.assertEqual(scene["board"]["holes"][0], vars(snap.board.holes[0]))
        self.assertFalse(scene["silkscreen_2d"]["solid_geometry"])
        rows = {i["instance_id"]: i for i in scene["instances"]}
        self.assertTrue(rows["R1"]["visible_in_model"])
        self.assertFalse(rows["R1"]["is_placeholder_bbox"])
        self.assertEqual(rows["R1"]["layers"], ["top_components"])
        self.assertEqual(rows["R1"]["effective_pose"]["z_mm"], 0)
        ghost = rows["X1"]
        self.assertTrue(ghost["is_placeholder_bbox"])
        self.assertFalse(ghost["visible_in_model"])
        self.assertFalse(ghost["identity_complete"])
        self.assertEqual(ghost["status"], "missing")
        self.assertEqual(ghost["local_bbox_min"], [-1.5, -1.5, 0])
        self.assertEqual(ghost["local_bbox_max"], [1.5, 1.5, 1.5])
        self.assertEqual(ghost["effective_pose"]["matrix_3x4"],
                         [0, -1, 0, 7, -1, 0, 0, 8, 0, 0, -1, -snap.board.thickness_mm])
        self.assertEqual(ghost["effective_pose"]["rotation_deg"], 90)
        self.request(url, "PUT", {"overrides": [{"instance_id": "C2"}, {"instance_id": "R1", "dx_mm": 1}]})
        self.request(url, "PUT", {"instance_id": "unknown"}, 400)
        self.request(url, "PUT", {"instance_id": "C2", "dx_mm": "abc"}, 400)
        self.assertEqual(set(self.request(url)["overrides"]), {"C2", "R1"})
        self.request(url + "?instance_id=C2", "DELETE")
        self.assertEqual(list(self.request(PROJECT)["manual_overrides"]), ["R1"])
        self.assertFalse(self.request(url, "DELETE")["overrides"])
        self.assertIsNone(project_scene(self.w, "test")["instances"][-1]["override"])
        write(self.p / "exports/silkscreen_2d.json", dict(solid_geometry=False, marker="stored"))
        self.assertEqual(self.request(PROJECT + "/scene")["silkscreen_2d"]["marker"], "stored")

    def test_rename_delete_and_export_guards(self):
        self.fixture()
        self.request(PROJECT + "/rename", "POST", {"name": "板卡"})
        self.assertEqual(self.request(PROJECT)["project"]["name"], "板卡")
        self.request(PROJECT + "/rename", "POST", {"name": ""}, 400)
        write(self.p / "model/model.sc", {})
        for target, include in [(self.p, ["sc"]), (self.w, ["../../bad"]), (self.w / "projects", ["sc"])]:
            self.request(PROJECT + "/export-bundle", "POST", dict(target_dir=str(target), include=include), 400)
        self.request("/api/project/%2e%2e", "DELETE", status=400)
        self.assertTrue(self.p.is_dir())
        self.request(PROJECT, "DELETE")
        self.assertFalse(self.p.exists())
        self.request(PROJECT, status=404)

    def test_preview_exchange_zip_standard_snapshot(self):
        path = CASES / "input_v1"
        archive = shutil.make_archive(str(self.w / "pkg"), "zip", path)
        snap = self.w / "design.json"
        write(snap, parse_package(path).to_dict())
        std = self.w / "std.json"
        write(std, dict(head={"docType": "3"}, shape=[
            "TRACK~1~10~~0 0 100 0 100 80 0 80 0 0~id1", "HOLE~10~10~5~h",
            "LIB~40~30~package" + chr(96) + "R1206~90~~gge1~2#@$TEXT~P~40~30~1~0~~4~~4~R1~M"]))
        for source, adapter in ((path, "exchange_package"), (archive, "exchange_package"),
                                (std, "easyeda_std"), (snap, "snapshot")):
            data = self.request("/api/projects/preview-input", "POST",
                                dict(input_path=str(source), adapter=adapter))["preview"]
            for key in ("files", "headers", "samples", "outline", "holes", "board", "instance_count"):
                self.assertTrue(data[key], key)

    def test_real_generation_regeneration_section_rebuild_and_export(self):
        initial = self.request("/api/projects/generate", "POST", dict(name="test", adapter="exchange_package",
                               input_path=str(CASES / "input_v1"), extra_exports=["3mf"]), 202)
        first = self.wait_job(initial, "generate")
        self.assertEqual(first["coverage"]["verified_coverage_pct"], 0)
        self.assertIsNone(self.request(PROJECT + "/diff")["diff"])
        self.request(PROJECT + "/overrides", "PUT", dict(instance_id="R1", dx_mm=1))
        regen = self.request(PROJECT + "/regenerate", "POST", dict(feature_tree_mode="parametric_tree",
                             layer_selection=dict(bottom_components=False, silkscreen=True), export_quality="fine"), 202)
        result = self.wait_job(regen, "regenerate")
        self.assertEqual(result["revision_id"], first["revision_id"])
        detail = self.request(PROJECT)
        self.assertTrue(detail["manual_overrides_active"])
        self.assertEqual(detail["extra_exports"], ["3mf"])
        self.assertEqual(detail["feature_tree_mode"], "parametric_tree")
        self.assertEqual(detail["export_quality"], "fine")
        self.assertTrue(all(f["bytes"] for f in detail["files"]))
        hidden = next(i for i in self.request(PROJECT + "/scene")["instances"] if i["instance_id"] == "C2")
        self.assertFalse(hidden["visible_in_model"])
        section = self.request(PROJECT + "/section-render", "POST", dict(axis="Z", value_mm=-.5, flip=True), 202)
        self.assertEqual(self.wait_job(section, "section_render")["url"], section["url"])
        self.assertTrue(self.request(section["url"]).startswith(b"\x89PNG"))
        target = self.w / "bundle"
        params = dict(target_dir=str(target), include=["sc", ".step", "stl", "3mf", "renders", "reports"])
        files = self.request(PROJECT + "/export-bundle", "POST", params)["files"]
        self.assertTrue(all(Path(f["path"]).stat().st_size == f["bytes"] for f in files))
        self.assertTrue((target / "pcba.3mf").is_file())
        self.assertTrue((target / "reports/coverage.json").is_file())
        self.request(PROJECT + "/export-bundle", "POST", params, 400)
        new = self.w / "v2.json"
        write(new, parse_package(CASES / "input_v2").to_dict())
        job = self.request(PROJECT + "/rebuild", "POST", dict(adapter="snapshot", input_path=str(new)), 202)
        second = self.wait_job(job, "rebuild")
        self.assertEqual(first["model_project_id"], second["model_project_id"])
        self.assertFalse((self.p / "renders/section-preview.png").exists())
        self.assertFalse(self.request(PROJECT + "/overrides")["overrides"])
        self.assertEqual(self.request(PROJECT)["revisions_count"], 2)
        b, a = [r["revision_id"] for r in self.request(PROJECT + "/revisions")["revisions"]]
        self.assertEqual(self.request(PROJECT + "/diff")["diff"]["summary"]["discarded_overrides"], 1)
        self.assertEqual(self.request(PROJECT + f"/diff?from={a}&to={b}")["diff"]["summary"]["added"], 1)
        self.assertTrue(self.request(PROJECT + f"/diff?from={b}&to={b}")["diff"]["identical"])
        self.request(PROJECT + f"/diff?from=..&to={b}", status=404)
        cache = self.request("/api/models/cache")
        self.request("/api/models/cache/" + cache["models"][0]["model_key"], "DELETE", status=400)
        self.assertEqual(self.request("/api/models/cache/purge", "POST")["deleted_count"], 0)

    def test_import_read_only_compatibility(self):
        self.server.read_only = True
        raw = _raw()
        raw["components"] = raw["components"][:1]
        raw["components"][0].update(designator="R1", footprint={"name": "R0402"}, x=1400, y=-1200)
        submitted = self.request("/api/import", "POST", dict(schema=IMPORT_SCHEMA, raw=raw),
                                 202, auth=False, Origin="https://pro.lceda.cn")
        self.assertEqual(submitted["job"]["schema"], IMPORT_SCHEMA)
        result = self.wait_job(submitted, "easyeda_import")
        self.assertEqual(result["mode"], "generated")
        self.assertEqual(set(result["downloads"]), {"sc", "step", "stl"})

    def test_standard_and_mapped_inputs_reach_pipeline(self):
        folder = self.w / "custom"
        shutil.copytree(CASES / "input_v1", folder)
        csv = next((folder / "placement").glob("*.csv"))
        csv.write_text(csv.read_text(encoding="utf-8").replace("Mid X", "Pos A"), encoding="utf-8")
        self.fixture()
        for adapter in ("easyeda_std", "exchange_package"):
            params = dict(adapter=adapter, input_path=str(folder), column_mapping={"pnp": {"Mid X": "Pos A"}})
            for build, endpoint in (("generate", "/api/projects/generate"), ("rebuild", PROJECT + "/rebuild")):
                with patch(f"pcba_workbench.bridge.{build}_project_from_snapshot") as run:
                    run.return_value = {"status": "stub"}
                    if build == "generate":
                        params["name"] = "demo"
                    else:
                        params.pop("name")
                    job = self.request(endpoint, "POST", params, 202)
                    self.server.job_manager._queue.join()
                    self.assertEqual(self.request(job["job_url"])["status"], "done")
                    snap = run.call_args.args[2]
                    self.assertEqual(len(snap.instances), 5)
                    if adapter == "easyeda_std":
                        self.assertEqual(snap.source_adapter, "easyeda_std")

    def test_serial_queue_and_errors(self):
        started, release = threading.Event(), threading.Event()
        order = []

        def execute(job, progress):
            order.append(job["adapter"])
            progress("models", 12, "测试进度")
            started.set()
            release.wait(4)
            raise ProjectError("测试错误")

        with patch.object(self.server.job_manager, "_execute", execute):
            jobs = [self.request("/api/projects/generate", "POST", dict(project_name="sample", adapter=adapter,
                                 input_path=str(self.w / "abc.json")), 202) for adapter in ("easyeda_std", "snapshot")]
            self.assertTrue(started.wait(3))
            self.assertEqual(self.request(jobs[0]["job_url"])["progress"], 12)
            self.assertEqual(self.request(jobs[1]["job_url"])["status"], "queued")
            self.request("/api/models/cache/purge", "POST", status=409)
            release.set()
            for job in jobs:
                self.wait_job(job, "generate", "error")
        self.assertEqual(order, ["easyeda_std", "snapshot"])

    def test_model_bind_verify_unbind_cache(self):
        self.fixture()
        write(self.w / "part.json", dict(commands=[dict(command="solid.box",
              params=dict(length=2, width=1, height=.5, corner=[-1, -.5, 0], body_name="Synthetic"))]))
        SolidCraftCLI().run_script(Path("part.json"), self.w, outs=[Path("test.step")], json_out=Path("run.json"))
        model = self.request("/api/models/bind-step", "POST", dict(step_path=str(self.w / "test.step"),
                             project_id="test", instance_id="R1"))["model"]
        self.assertEqual(model["status"], "sourced_unverified")
        key = model["model_key"]
        self.assertEqual(self.request(PROJECT)["custom_bindings"]["R1"], key)
        verify = dict(model_key=key, nominal_size_mm=[2, 1, .5])
        self.request("/api/models/verify", "POST", verify, 400)
        self.request("/api/models/verify", "POST", dict(verify, confirm_verified=True))
        item = next(i for i in self.request(PROJECT + "/scene")["instances"] if i["instance_id"] == "R1")
        self.assertEqual(item["status"], "approx_unverified")
        self.assertTrue(item["custom_binding"]["verification"]["confirmed"])
        cache = self.request("/api/models/cache")
        self.assertTrue(cache["families"])
        self.assertEqual(cache["custom_models"][0]["model_key"], key)
        self.request("/api/models/cache/" + key, "DELETE", status=400)
        self.request("/api/models/unbind", "POST", dict(model_key=key, project_id="test", instance_id="R1"))
        self.assertGreater(self.request("/api/models/cache/" + key, "DELETE")["freed_bytes"], 0)
        self.assertEqual(self.request("/api/models/cache")["summary"]["total"], 0)

    def test_settings_doctor_and_log(self):
        self.assertIn("solidcraft", self.request("/api/doctor")["doctor"])
        self.request("/api/settings", "PUT", {"export_quality": "unknown"}, 400)
        self.request("/api/settings", "PUT", {"last_verified_versions": {}}, 400)
        self.request("/api/settings", "PUT", {"theme": "dark", "default_exports": ["step", "3mf"]})
        result = self.request("/api/doctor/smoke", "POST")["doctor"]
        self.assertEqual(result["solidcraft"]["smoke"]["status"], "passed")
        settings = self.request("/api/settings")["settings"]
        self.assertEqual(settings["theme"], "dark")
        self.assertIn("solidcraft", settings["last_verified_versions"])
        self.server.request_log.write_text("".join(f"{i}\n" for i in range(249)), encoding="utf-8")
        lines = self.request("/api/bridge/log")["lines"]
        self.assertEqual((len(lines), lines[0], lines[-1]), (200, "49", "248"))


class Wave3Desktop(unittest.TestCase):
    def setUp(self):
        self.w = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT, prefix="wave3-shell-")))

    def test_routing(self):
        with patch.object(desktop, "WorkbenchDesktop") as tk, patch.object(desktop_shell, "run_webview_desktop") as web:
            web.return_value = 0
            self.assertEqual(cli.main(["--workspace", str(self.w), "desktop", "--port", "0"]), 0)
            self.assertEqual(web.call_args.kwargs["port"], 0)
            tk.assert_not_called()
            self.assertEqual(desktop.main(self.w, ui="tk"), 0)
            self.assertEqual(web.call_count, 1)
            for exc in (ImportError("no webview"), RuntimeError("WebView2")):
                web.side_effect = exc
                with patch("sys.stderr"):
                    self.assertEqual(desktop.main(self.w), 0)
                with self.assertRaises(WorkbenchError):
                    desktop.main(self.w, ui="webview")
            self.assertEqual(tk.call_count, 3)
        with patch("pcba_workbench.web.serve") as serve:
            cli.main(["--workspace", str(self.w), "serve", "--read-only"])
            self.assertTrue(serve.call_args.kwargs["read_only"])

    def test_window_geometry_and_bridge(self):
        api = desktop_shell.DesktopBridgeAPI(self.w, 9876)
        self.assertEqual(api.get_desktop_info()["backend"], "webview2")
        self.assertEqual(api.get_desktop_info()["port"], 9876)
        with patch.object(api, "_invoke", return_value="picked"):
            self.assertEqual(api.pick_folder(), "picked")
            self.assertEqual(api.pick_file(filetypes=["STEP (*.step;*.stp)"]), "picked")
            self.assertTrue(api.copy_text("text"))
        with patch.object(os, "startfile", create=True) as start, patch("subprocess.Popen") as proc:
            self.assertTrue(api.open_path(self.w))
            self.assertTrue(api.reveal_in_explorer(self.w))
            start.assert_called_once()
            proc.assert_called_once()
            (self.w / "unsafe.exe").touch()
            with self.assertRaises(ValueError):
                api.open_path(self.w / "unsafe.exe")
        window = Mock()
        window.get_current_url.return_value = "https://evil.example/"
        with self.assertRaises(PermissionError):
            desktop_shell.DesktopBridgeAPI(self.w, 9876, window).copy_text("no")
        self.assertEqual(desktop_shell._geometry(self.w)["width"], 1440)
        save_settings(self.w, {"theme": "light"})
        window.native = SimpleNamespace(WindowState="Maximized", DeviceDpi=96,
                        RestoreBounds=SimpleNamespace(Width=1300, Height=790, X=45, Y=22))
        desktop_shell._save_geometry(self.w, window)
        self.assertEqual(desktop_shell._geometry(self.w), dict(width=1300, height=790, x=45, y=22, maximized=True))

    def test_interrupted_job_recovery(self):
        write(self.w / "jobs/old.json", dict(id="old", status="running"))
        manager = JobManager(self.w)
        self.addCleanup(manager.close)
        self.assertEqual(manager.get("old")["stage"], "error")
        self.assertEqual(manager.get("old")["kind"], "easyeda_import")
