"""Local HTTP workbench and backwards-compatible EasyEDA bridge."""
from __future__ import annotations

import json
import mimetypes
import os
import re
import secrets
import shutil
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, unquote, urlparse

from . import __version__, workbench_api as api
from .workbench_api import PROJECT_ID_RE, project_path as _project_dir, project_scene
from .bridge import IMPORT_SCHEMA, MAX_PAYLOAD_BYTES, JobManager
from .errors import ProjectError, WorkbenchError

STATIC_DIR = Path(__file__).resolve().parent / "web_static"
RENDER_ORDER = [
    ("iso", "等轴测"), ("three-view", "主 / 俯 / 左三视图"), ("top", "俯视图"),
    ("front", "主视图"), ("left", "左视图"), ("bottom", "底视图"), ("right", "右视图"),
]
REPORT_ORDER = [
    ("coverage.md", "覆盖率报告"), ("validation.md", "校验报告"),
    ("clearance.md", "干涉与间隙预检"),
    ("missing-unvalidated.md", "缺失与未校验清单"), ("diff-latest.md", "最新差异"),
]
ALLOWED_MEDIA_ROOTS = {"renders", "exports", "model", "reports", "revisions", "sources"}
# Allow fetching only report markdown through the report route (not arbitrary project metadata).
REPORT_FILES = {name for name, _ in REPORT_ORDER}
MIME_OVERRIDES = {
    ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
    ".stl": "model/stl", ".step": "model/step", ".stp": "model/step",
    ".glb": "model/gltf-binary", ".html": "text/html; charset=utf-8",
    ".sc": "text/plain; charset=utf-8", ".md": "text/markdown; charset=utf-8",
    ".csv": "text/csv; charset=utf-8", ".json": "application/json; charset=utf-8",
}


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return None


def _read_text(path: Path) -> str | None:
    if not path.is_file():
        return None
    try:
        return path.read_text(encoding="utf-8-sig")
    except OSError:
        return None


def _origin_allowed(origin: str | None) -> bool:
    """Allow the local UI, EasyEDA cloud/desktop renderer origins, and electron file origin."""
    if not origin:
        return False
    if origin == "null":
        return True
    try:
        host = (urlparse(origin).hostname or "").lower()
    except Exception:
        return False
    if host in ("127.0.0.1", "localhost", "::1"):
        return True
    return host.endswith(".lceda.cn") or host == "lceda.cn" or host.endswith(".easyeda.com") or host == "easyeda.com"


def _available_renders(project_dir: Path) -> list[dict[str, str]]:
    renders = project_dir / "renders"
    out: list[dict[str, str]] = []
    if renders.is_dir():
        for stem, label in RENDER_ORDER:
            f = renders / f"{stem}.png"
            if f.is_file():
                out.append({"name": stem, "label": label, "url": f"/media/{project_dir.name}/renders/{stem}.png", "bytes": f.stat().st_size})
        known = {stem for stem, _ in RENDER_ORDER}
        for f in sorted(renders.glob("*.png")):
            if f.stem not in known:
                out.append({"name": f.stem, "label": f.stem, "url": f"/media/{project_dir.name}/renders/{f.name}", "bytes": f.stat().st_size})
    return out


def _available_reports(project_dir: Path) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    reports = project_dir / "reports"
    for name, label in REPORT_ORDER:
        f = reports / name
        if f.is_file():
            out.append({"name": name, "label": label, "url": f"/api/project/{project_dir.name}/report/{name}", "bytes": f.stat().st_size})
    return out


def list_projects(workspace_dir: str | Path) -> list[dict[str, Any]]:
    workspace = Path(workspace_dir).expanduser().resolve()
    projects_root = workspace / "projects"
    if not projects_root.is_dir():
        return []
    result: list[dict[str, Any]] = []
    for child in sorted(projects_root.iterdir(), key=lambda p: p.name.lower()):
        if child.resolve() != child or not child.is_dir() or not PROJECT_ID_RE.fullmatch(child.name) or not (child / "baseline.json").is_file():
            continue
        baseline = _read_json(child / "baseline.json") or {}
        project = _read_json(child / "project.json") or {}
        coverage = _read_json(child / "reports" / "coverage.json") or {}
        validation = _read_json(child / "reports" / "validation.json") or {}
        result.append({
            "id": child.name,
            "name": baseline.get("project_name") or project.get("name") or child.name,
            "updated_at": project.get("updated_at") or baseline.get("generated_at"),
            "generated_at": baseline.get("generated_at"),
            "revision_id": baseline.get("revision_id"),
            "model_project_id": baseline.get("model_project_id"),
            "source_adapter": project.get("source_adapter"),
            "coverage": {
                "denominator": coverage.get("denominator"),
                "total_covered": coverage.get("total_covered"),
                "total_coverage_pct": coverage.get("total_coverage_pct"),
                "verified_coverage_pct": coverage.get("verified_coverage_pct"),
                "counts": coverage.get("counts"),
                "total_target_met": coverage.get("total_target_met"),
            },
            "validation": {
                "overall": validation.get("overall"),
                "summary": validation.get("summary"),
            },
            "has_stl": (child / "exports" / "pcba.stl").is_file(),
            "renders": _available_renders(child),
        })
    # Most recently regenerated first; stable by id when equal.
    result.sort(key=lambda r: (r.get("updated_at") or r.get("generated_at") or "", r["id"]), reverse=True)
    return result


def project_detail(workspace_dir: str | Path, project_id: str) -> dict[str, Any]:
    workspace = Path(workspace_dir).expanduser().resolve()
    project_dir = _project_dir(workspace, project_id)
    baseline = _read_json(project_dir / "baseline.json") or {}
    project = _read_json(project_dir / "project.json") or {}
    coverage = _read_json(project_dir / "reports" / "coverage.json") or {}
    validation = _read_json(project_dir / "reports" / "validation.json") or {}
    diff = _read_json(project_dir / "reports" / "diff-latest.json")
    design = {}
    if baseline.get("revision_id"):
        design = _read_json(api.revision_file(project_dir, baseline["revision_id"])) or {}
    board = design.get("board") or {}
    instances = design.get("instances") or []
    design_summary = {
        "source_name": design.get("source_name"),
        "revision_kind": design.get("revision_kind"),
        "board": {
            "width_mm": board.get("width_mm"), "height_mm": board.get("height_mm"), "thickness_mm": board.get("thickness_mm"),
            "outline_kind": board.get("outline_kind"), "corner_radius_mm": board.get("corner_radius_mm"), "hole_count": len(board.get("holes") or []),
        },
        "instances": len(instances),
        "top_instances": sum(1 for i in instances if i.get("side") == "top"),
        "bottom_instances": sum(1 for i in instances if i.get("side") == "bottom"),
    }
    checks = validation.get("checks") or []
    non_pass = [c for c in checks if c.get("status") != "pass"]
    baseline_subset = {k: baseline.get(k) for k in (
        "project_id", "project_name", "model_project_id", "revision_id", "revision_kind",
        "generated_at", "previous_revision_id", "content_hash_changed", "tool_versions",
        "timings", "coverage_summary", "validation_overall", "exports", "renders", "reports",
    )}
    settings = api.project_options(baseline)
    baseline_subset.update(settings)
    files = [{"name": path.name, "path": path.relative_to(project_dir).as_posix(),
              "bytes": path.stat().st_size, "kind": kind} for kind, path in api.artifacts(project_dir, include_metadata=True)]
    return {
        **settings,
        "manual_overrides": api.overrides(project_dir),
        "custom_bindings": api.load_custom_bindings(workspace, project_id),
        "revisions_count": len(api.list_project_revisions(workspace, project_id)) if baseline.get("revision_id") else 0,
        "files": files,
        "project": project,
        "baseline": baseline_subset,
        "coverage": coverage,
        "validation": {"overall": validation.get("overall"), "summary": validation.get("summary"),
                       "checks": checks, "non_pass": non_pass},
        "design": design_summary,
        "diff": ({"identical": diff.get("identical"), "counts": {k: len(diff.get(k, [])) for k in ("added", "removed", "moved", "rotated", "side_changed", "part_changed", "footprint_changed")}, "board_changed": diff.get("board_changed"), "holes_changed": diff.get("holes_changed")} if isinstance(diff, dict) else None),
        "renders": _available_renders(project_dir),
        "reports": _available_reports(project_dir),
        "downloads": {
            "model_sc": f"/media/{project_id}/model/model.sc",
            "step": f"/media/{project_id}/exports/pcba.step",
            "stl": f"/media/{project_id}/exports/pcba.stl",
            **{f["kind"]: f"/media/{project_id}/{f['path']}" for f in files
               if f["kind"] in api.EXTRA_FORMATS or f["kind"] in {"sldasm", "dossier"}},
        },
    }


def _write_json_atomic(path: Path, data: Any) -> None:
    tmp = api.safe_path(path.parent, path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def rename_project(workspace_dir: str | Path, project_id: str, new_name: str) -> dict[str, Any]:
    """Rename a project's display name only; the internal project id/folder/paths stay stable.

    The display name is stored in both ``project.json.name`` and ``baseline.json.project_name``.
    Existing rebuild paths read ``project_meta['name']`` back, so the new name survives later
    CLI/desktop/EasyEDA rebuilds. Keeping the folder/id stable preserves all project links,
    hashes, revisions, history, job references and deterministic EasyEDA bridge ids.
    """
    workspace = Path(workspace_dir).expanduser().resolve()
    project_dir = _project_dir(workspace, project_id)
    name = new_name.strip() if isinstance(new_name, str) else ""
    if not name:
        raise ProjectError("项目名称不能为空")
    if len(name) > 80:
        raise ProjectError("项目名称过长（最多 80 个字符）")
    if any(ord(ch) < 32 for ch in name):
        raise ProjectError("项目名称不能包含换行或控制字符")
    project_path = project_dir / "project.json"
    baseline_path = project_dir / "baseline.json"
    project = _read_json(project_path)
    baseline = _read_json(baseline_path)
    if project is None or baseline is None:
        raise ProjectError("项目元数据缺失，无法重命名")
    old_name = str(baseline.get("project_name") or project.get("name") or project_id)
    project["name"] = name
    baseline["project_name"] = name
    _write_json_atomic(project_path, project)
    _write_json_atomic(baseline_path, baseline)
    return {"project_id": project_id, "name": name, "old_name": old_name}


class WorkbenchHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != 'nt'
    workspace: Path = Path(".")
    static_dir: Path = STATIC_DIR
    job_manager: JobManager | None = None
    solidcraft_cli: str | None = None

    def __init__(self, *args, read_only=False, desktop_mode=False, **kwargs):
        self.token = secrets.token_urlsafe(32)
        self.read_only = read_only
        self.desktop_mode = desktop_mode
        self.write_lock = threading.Lock()
        super().__init__(*args, **kwargs)

    def server_close(self):
        super().server_close()
        if self.job_manager:
            self.job_manager.close()


class WorkbenchHandler(BaseHTTPRequestHandler):
    server_version = "PCBA-Workbench/0.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        """Write an access log inside the workspace when enabled (helps diagnose EDA bridge issues)."""
        try:
            log_path = getattr(self.server, "request_log", None)
            if log_path:
                Path(log_path).parent.mkdir(parents=True, exist_ok=True)
                with Path(log_path).open("a", encoding="utf-8") as fh:
                    fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{self.client_address[0]}] {fmt % args}\n")
        except Exception:
            pass

    def _bridge_log(self, message: str) -> None:
        try:
            log_path = getattr(self.server, "request_log", None)
            if log_path:
                Path(log_path).parent.mkdir(parents=True, exist_ok=True)
                with Path(log_path).open("a", encoding="utf-8") as fh:
                    fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n")
        except Exception:
            pass

    @property
    def workspace(self) -> Path:
        return self.server.workspace  # type: ignore[attr-defined]

    @property
    def static_dir(self) -> Path:
        return self.server.static_dir  # type: ignore[attr-defined]

    # ------------------------------------------------------------------ helpers
    def _send_bytes(self, status: int, body: bytes, content_type: str, extra: dict[str, str] | None = None) -> None:
        origin = self.headers.get("Origin")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if _origin_allowed(origin) and unquote(urlparse(self.path).path) != "/api/bootstrap":
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, data: Any) -> None:
        self._send_bytes(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _not_found(self, message: str = "未找到") -> None:
        self._json(404, {"error": message})

    def _serve_file(self, path: Path) -> None:
        if not path.is_file():
            self._not_found("文件不存在")
            return
        suffix = path.suffix.lower()
        ctype = MIME_OVERRIDES.get(suffix) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        size = path.stat().st_size
        origin = self.headers.get("Origin")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        if path.name == "dossier.html":
            self.send_header("Content-Security-Policy", "default-src 'none'; img-src data:; "
                             "style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        elif suffix == ".html":
            self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; "
                             "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; object-src 'none'")
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if _origin_allowed(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.end_headers()
        if self.command == "HEAD":
            return
        with path.open("rb") as fh:
            shutil.copyfileobj(fh, self.wfile, 1024 * 256)

    def _serve_static(self, rel: str) -> None:
        if ("\\" in rel or ":" in rel or "\x00" in rel
                or any(not part or part.startswith(".") for part in rel.split("/"))):
            self._not_found("静态资源非法")
            return
        target = (self.static_dir / rel).resolve()
        try:
            target.relative_to(self.static_dir.resolve())
        except ValueError:
            self._not_found("静态资源非法")
            return
        if target.suffix.lower() not in {".html", ".js", ".css", ".svg", ".png", ".ico", ".json"}:
            self._not_found("静态资源非法")
            return
        self._serve_file(target)

    # -------------------------------------------------------------------- GET
    def do_GET(self) -> None:  # noqa: N802
        try:
            parsed = urlparse(self.path)
            path = unquote(parsed.path)
            if path in ("/", "/index.html"):
                self._serve_static("index.html")
                return
            if path.startswith("/static/"):
                self._serve_static(path[len("/static/"):])
                return
            if path == "/api/health":
                self._json(200, {"ok": True, "service": "pcba-workbench", "mode": "read-only" if self.server.read_only else "interactive",
                                 "version": __version__})
                return
            if path == "/api/bootstrap":
                if not self._local_request():
                    self._json(403, {"error": "仅允许本机同源访问"})
                    return
                interactive = not self.server.read_only
                data = dict(ok=True, version=__version__, interactive=interactive,
                            workspace=str(self.workspace), desktop_mode=self.server.desktop_mode,
                            bridge_port=self.server.server_port, settings=api.load_settings(self.workspace),
                            **api.read_api(self.server, "/api/doctor", {}))
                if interactive:
                    data["token"] = self.server.token
                self._json(200, data)
                return
            if path == "/api/projects":
                self._json(200, {"projects": list_projects(self.workspace)})
                return
            if path == "/api/jobs":
                manager = getattr(self.server, "job_manager", None)
                self._json(200, {"jobs": manager.list(30) if manager else []})
                return
            m = re.fullmatch(r"/api/job/([a-zA-Z0-9_-]+)", path)
            if m:
                manager = getattr(self.server, "job_manager", None)
                job = manager.get(m.group(1)) if manager else None
                if job is None:
                    self._not_found("任务不存在")
                else:
                    self._json(200, job)
                return
            m = re.fullmatch(r"/api/project/([a-z0-9][a-z0-9-]*)", path)
            if m:
                try:
                    self._json(200, project_detail(self.workspace, m.group(1)))
                except ProjectError as exc:
                    self._json(404, {"error": str(exc)})
                return
            m = re.fullmatch(r"/api/project/([a-z0-9][a-z0-9-]*)/report/([a-z0-9.-]+)", path)
            if m:
                try:
                    project_dir = _project_dir(self.workspace, m.group(1))
                except ProjectError as exc:
                    self._json(404, {"error": str(exc)})
                    return
                name = m.group(2)
                if name not in REPORT_FILES:
                    self._not_found("报告未开放")
                    return
                text = _read_text(api.safe_path(project_dir, "reports", name))
                if text is None:
                    self._not_found("报告不存在")
                    return
                self._send_bytes(200, text.encode("utf-8"), "text/markdown; charset=utf-8")
                return
            m = re.fullmatch(r"/media/([a-z0-9][a-z0-9-]*)/(.+)", path)
            if m:
                project_id, rel = m.group(1), m.group(2)
                try:
                    project_dir = _project_dir(self.workspace, project_id)
                except ProjectError as exc:
                    self._json(404, {"error": str(exc)})
                    return
                rel_path = Path(rel)
                if (rel_path.is_absolute() or ".." in rel_path.parts or not rel_path.parts
                        or "\\" in rel or ":" in rel or "\0" in rel):
                    self._not_found("路径非法")
                    return
                target = (project_dir / rel_path).resolve()
                try:
                    target.relative_to(project_dir)
                except ValueError:
                    self._not_found("路径非法")
                    return
                # Restrict to known artifact roots and a safe suffix allowlist.
                if target == project_dir or target != project_dir / rel_path:
                    self._not_found()
                    return
                root_name = target.parts[len(project_dir.parts)]
                if rel in (api.OUTPUTS["dossier"], api.OUTPUTS["glb"]):
                    self._serve_file(target)
                    return
                if target.suffix.lower() in (".sldasm", ".sldprt"):
                    if target.parent != project_dir / "exports" or not any(
                            p == target for _, p in api.solidworks_files(project_dir)):
                        self._not_found("SolidWorks 文件未开放")
                        return
                elif root_name not in ALLOWED_MEDIA_ROOTS or target.suffix.lower() not in {".png", ".stl", ".step", ".stp", ".sc", ".md", ".json", ".csv", ".xlsx", ".3mf", ".obj"}:
                    self._not_found("文件未开放")
                    return
                if root_name.lower() == "reports" and (target.parent != project_dir / "reports" or
                        (target.name not in REPORT_FILES and not re.fullmatch(r"diff-[\w.-]+\.md", target.name))):
                    self._not_found("文件未开放")
                    return
                self._serve_file(target)
                return
            if not self._local_request():
                self._json(403, {"error": "仅允许本机同源访问"})
                return
            result = api.read_api(self.server, path, dict(parse_qsl(parsed.query, keep_blank_values=True)))
            if result is None:
                self._not_found("未知路由")
            else:
                self._json(200, dict(ok=True, **result))
        except (ProjectError, FileNotFoundError) as exc:
            self._not_found(str(exc))
        except (ValueError, TypeError, KeyError, WorkbenchError) as exc:
            self._json(400, {"error": str(exc)})
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:  # pragma: no cover - defensive HTTP boundary
            try:
                self._json(500, {"error": f"服务器内部错误：{exc}"})
            except Exception:
                pass

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_OPTIONS(self) -> None:  # noqa: N802
        origin = self.headers.get("Origin")
        if not origin:
            self._send_bytes(204, b"", "text/plain; charset=utf-8")
            return
        if not _origin_allowed(origin):
            self._json(403, {"error": "不允许的跨源来源"})
            return
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Vary", "Origin")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _local_request(self):
        # Match the complete origin including port. A different loopback service
        # must never receive our token. Validate Host even without an Origin.
        port = self.server.server_port
        hosts = {f"{name}:{port}" for name in ("127.0.0.1", "localhost")}
        if port == 80:
            hosts.update({"localhost", "127.0.0.1"})
        host = self.headers.get("Host", "").lower()
        origins = self.headers.get_all("Origin", [])
        return (self.client_address[0] == "127.0.0.1" and host in hosts
                and len(self.headers.get_all("Host", [])) == 1
                and (not origins or origins == ["http://" + host])
                and self.headers.get("Sec-Fetch-Site") not in ("cross-site", "same-site"))

    def _write(self):
        if (self.server.read_only or not self._local_request()
                or not secrets.compare_digest(self.headers.get("X-Workbench-Token", "").encode(),
                                              self.server.token.encode())):
            self._json(403, {"error": "只读模式、非本机来源或令牌无效"})
            return
        try:
            parsed = urlparse(self.path)
            path = unquote(parsed.path)
            query = dict(parse_qsl(parsed.query, keep_blank_values=True))
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 <= length <= MAX_PAYLOAD_BYTES:
                self._json(413, {"error": "请求体大小无效"})
                return
            data = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
            if not isinstance(data, dict):
                raise ValueError("请求体须为 JSON 对象")
            json.dumps(data, allow_nan=False)
            manager = self.server.job_manager
            if self.command == "POST":
                if path == "/api/projects/preview-input":
                    self._json(200, {"ok": True, "preview": api.preview_input(**data)})
                    return
                if manager:
                    if path == "/api/projects/batch-regenerate":
                        ids = data.pop("project_ids")
                        if "options" in data and len(data) > 1:
                            raise ValueError("批量生成选项请统一放在 options 内")
                        batch = manager.submit_batch_regenerate(ids, data.get("options", data))
                        self._json(202, dict(ok=True, batch=batch, batch_id=batch["batch_id"],
                                             batch_url=f"/api/batch/{batch['batch_id']}"))
                        return
                    job = api.submit_job(manager, path, data)
                    if job:
                        result = dict(ok=True, job=job, job_url=f"/api/job/{job['id']}")
                        if "url" in job:
                            result["url"] = job["url"]
                        self._json(202, result)
                        return
            lock = manager.write_lock if manager else self.server.write_lock
            if not lock.acquire(blocking=False):
                self._json(409, {"error": "工作区写入中，请稍后重试"})
                return
            try:
                rename = re.fullmatch(r"/api/project/([^/]+)/rename", path)
                if self.command == "POST" and rename:
                    result = rename_project(self.workspace, rename[1], data["name"])
                else:
                    result = api.write_api(self.server, self.command, path, data, query)
            finally:
                lock.release()
            if result is None:
                self._not_found("未知路由")
            else:
                self._json(200, dict(ok=True, **result))
        except (BrokenPipeError, ConnectionResetError):
            return
        except (WorkbenchError, OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
            self._json(400, {"error": str(exc)})
        except Exception as exc:
            self._json(500, {"error": f"工作台操作失败 {exc}"})

    do_PUT = do_DELETE = _write

    def do_POST(self) -> None:  # noqa: N802
        try:
            path = unquote(urlparse(self.path).path)
            if path != "/api/import":
                self._write()
                return
            origin = self.headers.get("Origin")
            if self.client_address[0] != "127.0.0.1" or (origin and not _origin_allowed(origin)):
                self._json(403, {"error": "不允许的跨源来源"})
                return
            self._bridge_log(f"POST /api/import origin={origin!r} content-length={self.headers.get('Content-Length')!r} content-type={self.headers.get('Content-Type')!r} ua={self.headers.get('User-Agent')!r}")
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if length <= 0:
                self._json(400, {"error": "请求体为空"})
                return
            if length > MAX_PAYLOAD_BYTES:
                self._json(413, {"error": f"请求体过大（上限 {MAX_PAYLOAD_BYTES // (1024 * 1024)} MB）"})
                return
            body = self.rfile.read(length)
            try:
                payload = json.loads(body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._json(400, {"error": f"JSON 无法解析：{exc}"})
                return
            manager = getattr(self.server, "job_manager", None)
            if manager is None:
                self._json(503, {"error": "工作台未启用导入任务管理器"})
                return
            if isinstance(payload, dict) and payload.get("schema") not in (None, IMPORT_SCHEMA):
                self._json(400, {"error": f"不支持的导入 schema：{payload.get('schema')}"})
                return
            try:
                job = manager.submit_import(payload)
            except WorkbenchError as exc:
                self._json(400, {"error": str(exc)})
                return
            except Exception as exc:
                self._bridge_log(f"IMPORT-EXCEPTION {type(exc).__name__}: {exc}\n{traceback.format_exc()}")
                raise
            self._json(202, {"ok": True, "job": job, "job_url": f"/api/job/{job['id']}"})
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:  # pragma: no cover - defensive HTTP boundary
            self._bridge_log(f"POST-EXCEPTION {type(exc).__name__}: {exc}\n{traceback.format_exc()}")
            try:
                self._json(500, {"error": f"服务器内部错误：{exc}"})
            except Exception:
                pass


def create_server(workspace_dir, port=8765, *, host="127.0.0.1", read_only=False,
                  desktop_mode=False, knowledge_path=None, solidcraft_cli=None):
    workspace = Path(workspace_dir).expanduser().resolve()
    try:
        server = WorkbenchHTTPServer((host, port), WorkbenchHandler,
                                     read_only=read_only, desktop_mode=desktop_mode)
    except OSError as exc:
        raise ProjectError(f"无法监听 {host}:{port}，请检查端口占用或指定 --port 其他端口。{exc}") from exc
    try:
        server.workspace = workspace
        server.request_log = workspace / "jobs" / "bridge-http.log"
        server.solidcraft_cli = solidcraft_cli
        server.job_manager = JobManager(workspace, knowledge_path, solidcraft_cli=solidcraft_cli)
        server.job_manager.port = server.server_port
        return server
    except Exception:
        server.server_close()
        raise


def serve(workspace_dir: str | Path, host: str = "127.0.0.1", port: int = 8765, open_browser: bool = False,
          read_only: bool = False, *, knowledge_path=None, solidcraft_cli=None) -> None:
    server = create_server(workspace_dir, port, host=host, read_only=read_only,
                           knowledge_path=knowledge_path, solidcraft_cli=solidcraft_cli)
    url_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    url = f"http://{url_host}:{server.server_port}/"
    print(f"PCBA 3D Workbench {url}")
    print(f"workspace: {server.workspace}")
    print(("只读预览" if read_only else "本地交互") + "，Ctrl+C 结束。")
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
