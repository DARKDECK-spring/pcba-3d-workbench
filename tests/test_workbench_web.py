from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from pcba_workbench.errors import ProjectError
from pcba_workbench.web import STATIC_DIR, WorkbenchHandler, WorkbenchHTTPServer, list_projects, project_detail, rename_project
from pcba_workbench.bridge import JobManager
from tests.web_fixtures import prepare_project

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE: Path


class WorkbenchWebTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        global WORKSPACE
        WORKSPACE = Path(cls.enterClassContext(tempfile.TemporaryDirectory(dir=ROOT, prefix="web-")))
        # The server and JobManager only see disposable copies of the regression fixtures.
        for project in ("phase1-demo", "pcb3-real"):
            prepare_project(WORKSPACE, project)
        cls.server = WorkbenchHTTPServer(("127.0.0.1", 0), WorkbenchHandler)
        cls.server.workspace = WORKSPACE
        cls.server.static_dir = STATIC_DIR
        cls.server.job_manager = JobManager(WORKSPACE)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    def get(self, path: str) -> tuple[int, dict[str, str], bytes]:
        try:
            with urllib.request.urlopen(self.url(path), timeout=10) as res:
                return res.status, dict(res.headers), res.read()
        except urllib.error.HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read()

    def test_project_listing_and_detail(self) -> None:
        projects = list_projects(WORKSPACE)
        ids = {p["id"] for p in projects}
        self.assertIn("pcb3-real", ids)
        self.assertIn("phase1-demo", ids)
        pcb = next(p for p in projects if p["id"] == "pcb3-real")
        self.assertEqual(pcb["coverage"]["denominator"], 62)
        self.assertEqual(pcb["coverage"]["total_covered"], 60)
        self.assertEqual(pcb["coverage"]["counts"]["missing"], 2)
        self.assertTrue(pcb["renders"])
        detail = project_detail(WORKSPACE, "pcb3-real")
        self.assertEqual(detail["design"]["board"]["width_mm"], 80.0)
        self.assertAlmostEqual(detail["design"]["board"]["corner_radius_mm"], 4.0)
        self.assertEqual(detail["design"]["instances"], 62)
        self.assertEqual(detail["renders"][0]["name"], "iso")
        self.assertTrue(any(r["name"] == "three-view" for r in detail["renders"]))
        self.assertTrue(any(r["name"] == "coverage.md" for r in detail["reports"]))
        self.assertGreaterEqual(len(detail["coverage"]["instances"]), 60)

    def test_http_api_and_static(self) -> None:
        status, headers, body = self.get("/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["ok"])
        status, _, body = self.get("/api/projects")
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertGreaterEqual(len(payload["projects"]), 2)
        status, _, body = self.get("/api/project/pcb3-real")
        self.assertEqual(status, 200)
        detail = json.loads(body)
        self.assertEqual(detail["coverage"]["total_covered"], 60)
        self.assertEqual(detail["validation"]["overall"], "passed_with_warnings")
        status, headers, body = self.get("/static/app.js")
        self.assertEqual(status, 200)
        self.assertIn(b"class STLViewer", body)
        status, headers, body = self.get("/static/app.css")
        self.assertEqual(status, 200)
        self.assertGreater(len(body), 3000)
        status, _, body = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn(b"PCBA 3D Workbench", body)

    def test_media_and_report_routes(self) -> None:
        status, _, body = self.get("/media/pcb3-real/renders/iso.png")
        self.assertEqual(status, 200)
        self.assertEqual(body[:8], b"\x89PNG\r\n\x1a\n")
        stl = WORKSPACE / "projects" / "pcb3-real" / "exports" / "pcba.stl"
        status, headers, _ = self.get("/media/pcb3-real/exports/pcba.stl")
        self.assertEqual(status, 200)
        self.assertEqual(int(headers["Content-Length"]), stl.stat().st_size)
        status, headers, body = self.get("/api/project/pcb3-real/report/coverage.md")
        self.assertEqual(status, 200)
        self.assertIn("总覆盖", body.decode("utf-8"))
        # Path traversal / unlisted roots / unlisted reports must not escape the project media allowlist.
        status, _, _ = self.get("/media/pcb3-real/reports/coverage.json")
        self.assertEqual(status, 404)
        status, _, _ = self.get("/api/project/pcb3-real/report/baseline.json")
        self.assertEqual(status, 404)
        status, _, _ = self.get("/media/pcb3-real/%2e%2e/%2e%2e/README.md")
        self.assertEqual(status, 404)
        status, _, _ = self.get("/api/project/not-a-project")
        self.assertEqual(status, 404)

    def test_jobs_routes_and_import_rejection(self) -> None:
        status, _, body = self.get("/api/jobs")
        self.assertEqual(status, 200)
        self.assertIsInstance(json.loads(body)["jobs"], list)
        status, _, _ = self.get("/api/job/does-not-exist")
        self.assertEqual(status, 404)
        bad = json.dumps({"schema": "wrong", "raw": {}}).encode("utf-8")
        req = urllib.request.Request(self.url("/api/import"), data=bad, headers={"Content-Type": "application/json"}, method="POST")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(ctx.exception.code, 400)
        self.assertIn("schema", ctx.exception.read().decode("utf-8"))
        # Malformed/missing raw must be rejected, not queued.
        bad2 = json.dumps({"raw": {"components": []}}).encode("utf-8")
        req2 = urllib.request.Request(self.url("/api/import"), data=bad2, headers={"Content-Type": "application/json"}, method="POST")
        with self.assertRaises(urllib.error.HTTPError) as ctx2:
            urllib.request.urlopen(req2, timeout=10)
        self.assertEqual(ctx2.exception.code, 400)

    def test_cors_preflight_for_easyeda_origins_only(self) -> None:
        req = urllib.request.Request(self.url("/api/import"), method="OPTIONS", headers={"Origin": "https://pro.lceda.cn", "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"})
        with urllib.request.urlopen(req, timeout=10) as res:
            self.assertEqual(res.status, 204)
            self.assertEqual(res.headers.get("Access-Control-Allow-Origin"), "https://pro.lceda.cn")
            self.assertIn("POST", res.headers.get("Access-Control-Allow-Methods", ""))
        req2 = urllib.request.Request(self.url("/api/import"), method="OPTIONS", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req2, timeout=10)
        self.assertEqual(ctx.exception.code, 403)

    def test_rename_project_changes_display_name_only(self) -> None:
        runs = WORKSPACE / "test_runs"
        runs.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="rename-test-", dir=str(runs)) as td:
            w = Path(td)
            p = w / "projects" / "pcb3-real"
            p.mkdir(parents=True)
            (p / "project.json").write_text(json.dumps({"project_id": "pcb3-real", "name": "pcb3-real", "model_project_id": "mp_test"}), encoding="utf-8")
            (p / "baseline.json").write_text(json.dumps({"project_id": "pcb3-real", "project_name": "pcb3-real", "revision_id": "rev1"}), encoding="utf-8")
            res = rename_project(w, "pcb3-real", "  2027 测试板 A  ")
            self.assertEqual(res, {"project_id": "pcb3-real", "name": "2027 测试板 A", "old_name": "pcb3-real"})
            proj = json.loads((p / "project.json").read_text(encoding="utf-8"))
            base = json.loads((p / "baseline.json").read_text(encoding="utf-8"))
            self.assertEqual(proj["name"], "2027 测试板 A")
            self.assertEqual(proj["project_id"], "pcb3-real")
            self.assertEqual(base["project_name"], "2027 测试板 A")
            self.assertEqual(base["revision_id"], "rev1")
            self.assertTrue(p.is_dir())  # internal folder/id deliberately stable
            for bad in ("", "   ", "x" * 81, "bad\nname"):
                with self.assertRaises(ProjectError):
                    rename_project(w, "pcb3-real", bad)
            with self.assertRaises(ProjectError):
                rename_project(w, "missing", "ok")


if __name__ == "__main__":
    unittest.main()
