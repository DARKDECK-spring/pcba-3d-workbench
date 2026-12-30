"""Offline assets and real Edge WebView2 startup on an isolated project."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import urlopen

from pcba_workbench.web import STATIC_DIR, create_server
from tests.web_fixtures import prepare_project

ROOT = Path(__file__).resolve().parents[1]


class Wave4Tests(unittest.TestCase):
    def setUp(self):
        self.workspace = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT, prefix="wave4-")))
        prepare_project(self.workspace)

    def test_offline_asset_graph(self):
        with create_server(self.workspace, 0) as server:
            thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}"
                paths = {p.relative_to(STATIC_DIR).as_posix() for p in STATIC_DIR.rglob("*")
                         if p.suffix in {".css", ".js", ".html"}}
                required = {"index.html", "app.css", "app.js",
                            *(f"styles/{n}.css" for n in ("tokens", "layout", "components")),
                            *(f"js/{n}.js" for n in ("icons", "api", "state", "panels", "inspector",
                                                     "modals", "viewport", "drawer"))}
                self.assertFalse(required - paths)
                for path in sorted(paths):
                    with self.subTest(path=path):
                        url = "/" if path == "index.html" else "/static/" + path
                        with urlopen(base + url, timeout=10) as response:
                            self.assertEqual(response.status, 200)
                            body = response.read().decode("utf-8")
                            self.assertEqual(body, (STATIC_DIR / path).read_bytes().decode("utf-8"))
                            self.assertNotRegex(body, r"(?i)https?://|(?:src|href)=[\"']//")
                            if path.endswith(".js"):
                                self.assertIn("javascript", response.headers["Content-Type"])
                            if path.endswith(".css"):
                                self.assertIn("text/css", response.headers["Content-Type"])
                            if path == "index.html":
                                self.assertIn('type="module"', body)
                with urlopen(base + "/api/project/phase1-demo", timeout=10) as response:
                    data = json.load(response)
                    self.assertIn("pass", {c["status"] for c in data["validation"]["checks"]})
                    self.assertEqual(data["coverage"]["verified_coverage_pct"], 0)
            finally:
                server.shutdown()
                thread.join(5)

    @unittest.skipUnless(sys.platform == "win32" and importlib.util.find_spec("webview"),
                         "Windows with desktop extra required")
    def test_forced_webview2_smoke(self):
        result = subprocess.run(
            [sys.executable, "-m", "pcba_workbench", "--workspace", str(self.workspace),
             "desktop", "--ui", "webview", "--port", "0"],
            cwd=ROOT, env=dict(os.environ, PCBA_WORKBENCH_DESKTOP_SMOKE="1", PYTHONIOENCODING="utf-8"),
            timeout=65, capture_output=True, encoding="utf-8", errors="replace")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual(report["backend"], "webview2")
        self.assertEqual(report["projects"], 1)
        self.assertEqual(report["status"], "ok")
        self.assertFalse((self.workspace / "settings.json").exists())
