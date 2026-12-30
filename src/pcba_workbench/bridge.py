"""Single serial worker for EasyEDA imports and local workbench jobs."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import os
import queue
import re
import tempfile
import threading
import traceback
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .adapters.easyeda_pro import normalize_raw
from .adapters.solidcraft_cli import SolidCraftCLI
from .adapters.easyeda_std import parse_easyeda_std
from .adapters.kicad_pcb import parse_kicad_pcb
from .adapters.eagle_brd import parse_eagle_brd
from .adapters import solidworks_com
from .adapters.exchange_package import parse_package
from .custom_models import safe_path
from .doctor import load_settings
from .domain import DesignSnapshot
from .errors import WorkbenchError, ProjectError
from .pipeline import EXTRA_FORMATS, SUPPORTED_VIEWS, regenerate_project_settings
from .pipeline import generate_project_from_snapshot, rebuild_project_from_snapshot, slugify

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_KNOWLEDGE = ROOT / "knowledge" / "parametric_families.json"
IMPORT_SCHEMA = "pcba-workbench/easyeda-import/1"
MAX_PAYLOAD_BYTES = 48 * 1024 * 1024


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _project_id_for(raw: dict[str, Any]) -> str:
    proj = raw.get("currentProject") or {}
    pcb = raw.get("currentPcb") or {}
    friendly = str(proj.get("friendlyName") or proj.get("name") or "easyeda")
    pcb_name = str(pcb.get("name") or "pcb")
    base_raw = f"{friendly}-{pcb_name}"
    try:
        base = slugify(base_raw)
    except Exception:
        base = "easyeda-pcb"
    base = base[:36].strip("-") or "easyeda-pcb"
    identity = f"{proj.get('uuid', '')}/{pcb.get('uuid', '')}/{pcb_name}"
    short = hashlib.sha1(identity.encode("utf-8")).hexdigest()[:6]
    return f"eda-{base}-{short}"


def _extract_drill_from_zip(zip_base64: str, out_dir: Path) -> tuple[Path | None, str | None]:
    """Decode an EDA Gerber zip and extract its PTH drill file. Returns (path, warning)."""
    try:
        raw = base64.b64decode(zip_base64, validate=False)
        if len(raw) > 40 * 1024 * 1024:
            return None, "钻孔 zip 过大，已忽略"
        zip_path = out_dir / "eda-gerber.zip"
        zip_path.write_bytes(raw)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            candidates = [n for n in z.namelist() if n.lower().endswith(".drl")]
            preferred = [n for n in candidates if "pth" in n.lower() and "via" not in n.lower()]
            pick = (preferred or candidates or [None])[0]
            if not pick:
                return None, "Gerber zip 内未找到 .DRL 钻孔文件"
            if z.getinfo(pick).file_size > MAX_PAYLOAD_BYTES:
                return None, "钻孔文件过大，已忽略"
            data = z.read(pick)
            drill_path = out_dir / "Drill_PTH_Through.DRL"
            drill_path.write_bytes(data)
            return drill_path, None
    except Exception as exc:
        return None, f"钻孔 zip 解析失败，将不提取安装孔：{exc}"


ADAPTERS = {"exchange_package", "easyeda_std", "snapshot", "kicad_pcb", "eagle_brd"}
BUILD_KEYS = {"layer_selection", "feature_tree_mode", "export_quality", "extra_exports"}


def parse_input(input_path, adapter="exchange_package", column_mapping=None, *, default_thickness_mm=1.6):
    if adapter == "eagle_brd":
        return parse_eagle_brd(input_path, default_thickness_mm=default_thickness_mm)
    if adapter == "kicad_pcb":
        return parse_kicad_pcb(input_path, default_thickness_mm=default_thickness_mm)
    if adapter == "exchange_package":
        return parse_package(input_path, column_mapping)
    if adapter == "easyeda_std":
        return parse_easyeda_std(input_path, column_mapping, default_thickness_mm=default_thickness_mm)
    if adapter == "snapshot":
        return DesignSnapshot.from_dict(json.loads(Path(input_path).read_text(encoding="utf-8-sig")))
    raise ProjectError("不支持的输入适配器")


class JobManager:
    """Single-worker in-process job queue with JSON persistence under workspace/jobs."""

    def __init__(self, workspace_dir: str | Path, knowledge_path: str | Path | None = None,
                 *, solidcraft_cli: str | None = None, recover_existing=True) -> None:
        self.workspace = Path(workspace_dir).expanduser().resolve()
        self.jobs_dir = safe_path(self.workspace, "jobs")
        self.inbox_dir = safe_path(self.workspace, "inbox")
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.inbox_dir.mkdir(parents=True, exist_ok=True)
        self.knowledge_path = Path(knowledge_path).expanduser().resolve() if knowledge_path else DEFAULT_KNOWLEDGE
        self.solidcraft_cli = solidcraft_cli
        # Keep job polling independent of long-running CAD and cache operations.
        self.write_lock = threading.RLock()
        self._closed = False
        self._lock = threading.RLock()
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._batches = {}
        if recover_existing:
            self._load_existing()
        self._worker = threading.Thread(target=self._worker_loop, name="pcba-workbench-jobs", daemon=True)
        self._worker.start()

    def _load_existing(self) -> None:
        for f in sorted(self.jobs_dir.glob("*.json")):
            try:
                job = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            if f.stem.startswith("batch-"):
                if (isinstance(job, dict) and job.get("batch_id") == f.stem[6:]
                        and isinstance(job.get("job_ids"), list) and job["job_ids"]
                        and isinstance(job.get("project_ids"), list) and isinstance(job.get("created_at"), str)
                        and len(job["job_ids"]) == len(job["project_ids"])
                        and all(isinstance(jid, str) for jid in job["job_ids"])):
                    self._batches[job["batch_id"]] = job
                continue
            if not isinstance(job, dict) or job.get("id") != f.stem:
                continue
            job.setdefault("kind", "easyeda_import")
            job.setdefault("stage", job.get("status", "unknown"))
            job.setdefault("progress", 100 if job.get("status") == "done" else 0)
            job.setdefault("message", job.get("error") or job["stage"])
            if not re.fullmatch(r"[a-zA-Z0-9_-]+", f.stem):
                continue
            if job.get("status") in ("queued", "running"):
                job["status"] = "error"
                job["error"] = "工作台服务重启，任务中断，请重新提交。"
                job.update(stage="error", message=job["error"])
                job["finished_at"] = utc_now()
                _write_json_atomic(self.jobs_dir / f"{job['id']}.json", job)
            self._jobs[job["id"]] = job

    def _persist(self, job: dict[str, Any]) -> None:
        _write_json_atomic(self.jobs_dir / f"{job['id']}.json", job)

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return json.loads(json.dumps(job)) if job else None

    def list(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            jobs = sorted(self._jobs.values(), key=lambda j: j.get("created_at", ""), reverse=True)[: max(1, min(limit, 100))]
            return json.loads(json.dumps(jobs))

    def submit_import(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise WorkbenchError("导入内容必须是 JSON 对象")
        raw = payload.get("raw")
        if not isinstance(raw, dict) or not isinstance(raw.get("components"), list) or not raw.get("currentPcb"):
            raise WorkbenchError("缺少 EDA 采集数据（raw.components/currentPcb）；请从 PCB 编辑器的扩展菜单发送")
        if not isinstance(raw["currentPcb"], dict) or not isinstance(raw.get("currentProject") or {}, dict):
            raise WorkbenchError("EDA 工程或 PCB 数据无效")
        if len(raw.get("components") or []) == 0:
            raise WorkbenchError("当前 PCB 没有可读取的器件实例")
        errors = [k for k, v in raw.items() if isinstance(v, dict) and v.get("error")]
        if errors:
            raise WorkbenchError("EDA 采集数据含错误字段：" + ", ".join(errors))
        job_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8]
        source = payload.get("source") if isinstance(payload.get("source"), dict) else {}
        project_id = _project_id_for(raw)
        inbox = self.inbox_dir / job_id
        inbox.mkdir(parents=True, exist_ok=False)
        (inbox / "raw.json").write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
        drill_file: Path | None = None
        warnings: list[str] = []
        zip_b64 = payload.get("drill_zip_base64")
        if isinstance(zip_b64, str) and zip_b64:
            drill_file, warning = _extract_drill_from_zip(zip_b64, inbox)
            if warning:
                warnings.append(warning)
        job = {
            "id": job_id, "schema": IMPORT_SCHEMA,
            "project_id": project_id, "pcb_name": (raw.get("currentPcb") or {}).get("name"),
            "project_friendly_name": (raw.get("currentProject") or {}).get("friendlyName"),
            "source": {"project_uuid": (raw.get("currentProject") or {}).get("uuid"), "pcb_uuid": (raw.get("currentPcb") or {}).get("uuid"), **source},
            "instance_count": len(raw.get("components") or []), "has_drill": drill_file is not None, "warnings": warnings,
            "inbox": str(inbox),
        }
        return self._enqueue("easyeda_import", job)

    @staticmethod
    def _prepare_job(kind, job):
        if "id" not in job:
            job["id"] = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8]
        job.update(kind=kind, status="queued", stage="queued", progress=0, message="等待执行",
                   created_at=utc_now(), started_at=None, finished_at=None, error=None, result=None)
        return job

    def _enqueue(self, kind, job):
        self._prepare_job(kind, job)
        with self._lock:
            if self._closed:
                raise ProjectError("任务队列已关闭")
            self._persist(job)
            self._jobs[job["id"]] = job
            self._queue.put(job["id"])
            return self.get(job["id"])

    def _submit_build(self, kind, project_name, input_path, adapter, source_dir, column_mapping, options):
        thickness = options.pop("default_thickness_mm", 1.6) if adapter in ("kicad_pcb", "easyeda_std", "eagle_brd") else 1.6
        if not isinstance(project_name, str) or not project_name.strip() or len(project_name) > 80:
            raise ProjectError("请输入有效项目名")
        project_id = slugify(project_name)
        if Path(project_id).is_reserved() or (kind == "rebuild" and project_id != project_name):
            raise ProjectError("非法项目 ID")
        if not input_path or adapter not in ADAPTERS or options.keys() - BUILD_KEYS:
            raise ProjectError("输入路径、适配器或生成选项无效")
        return self._enqueue(kind, dict(project_id=project_id, project_name=project_name.strip(),
                                        input_path=str(Path(input_path).expanduser().resolve()), adapter=adapter,
                                        source_dir=str(Path(source_dir).expanduser().resolve()) if source_dir else None,
                                        column_mapping=column_mapping, options=options, default_thickness_mm=thickness))

    def submit_generate(self, project_name, input_path, adapter="exchange_package",
                        source_dir=None, column_mapping=None, **options):
        return self._submit_build("generate", project_name, input_path, adapter, source_dir, column_mapping, options)

    def submit_rebuild(self, project_id, input_path, adapter="exchange_package",
                       source_dir=None, column_mapping=None, **options):
        return self._submit_build("rebuild", project_id, input_path, adapter, source_dir, column_mapping, options)

    def submit_regenerate(self, project_id, apply_manual_overrides=True, **options):
        if (slugify(project_id) != project_id or options.keys() - BUILD_KEYS
                or type(apply_manual_overrides) is not bool):
            raise ProjectError("无效项目或重新生成选项")
        return self._enqueue("regenerate", dict(project_id=project_id,
                             options=dict(options, apply_manual_overrides=apply_manual_overrides)))

    def _require_project(self, pid):
        if (not isinstance(pid, str) or slugify(pid) != pid or Path(pid).is_reserved()
                or not safe_path(self.workspace, "projects", pid, "baseline.json").is_file()):
            raise ProjectError(f"项目不存在或 ID 无效 {pid}")

    def submit_export_sld(self, project_id):
        self._require_project(project_id)
        return self._enqueue("export_sld", dict(project_id=project_id))

    def submit_batch_regenerate(self, project_ids, options=None):
        if not isinstance(project_ids, (list, tuple)) or not project_ids:
            raise ProjectError("请选择至少一个项目")
        for pid in project_ids:
            self._require_project(pid)
        options = {} if options is None else options
        if (not isinstance(options, dict) or options.keys() - BUILD_KEYS - {"apply_manual_overrides"}
                or type(options.get("apply_manual_overrides", True)) is not bool):
            raise ProjectError("无效的批量生成选项")
        options = {"apply_manual_overrides": True} | json.loads(json.dumps(options, allow_nan=False))
        batch_id = uuid.uuid4().hex
        with self._lock:
            if self._closed:
                raise ProjectError("任务队列已关闭")
            jobs = [self._prepare_job("regenerate", dict(project_id=pid, batch_id=batch_id, options=options))
                    for pid in project_ids]
            batch = dict(batch_id=batch_id, created_at=jobs[0]["created_at"], options=options,
                         project_ids=list(project_ids), job_ids=[j["id"] for j in jobs])
            # Do not expose runnable children until all durable records exist.
            persisted = []
            try:
                for job in jobs:
                    self._persist(job)
                    persisted.append(self.jobs_dir / f"{job['id']}.json")
                _write_json_atomic(self.jobs_dir / f"batch-{batch_id}.json", batch)
            except OSError:
                for path in persisted:
                    path.unlink(missing_ok=True)
                raise
            self._batches[batch_id] = batch
            for job in jobs:
                self._jobs[job["id"]] = job
                self._queue.put(job["id"])
            return self.get_batch(batch_id)

    def get_batch(self, batch_id):
        with self._lock:
            record = self._batches.get(batch_id)
            if not record:
                return None
            batch = json.loads(json.dumps(record))
            jobs = []
            counts = dict(queued=0, running=0, done=0, error=0)
            progress = 0
            for jid, pid in zip(batch["job_ids"], batch["project_ids"], strict=True):
                job = self._jobs.get(jid) or dict(id=jid, project_id=pid, status="error", error="子任务记录缺失")
                jobs.append({k: job.get(k) for k in ("id", "project_id", "status", "stage", "message", "progress", "error")})
                state = job["status"]
                counts[state] += 1
                progress += 100 if state in ("done", "error") else min(job["progress"], 99)
            if counts["queued"] == len(jobs):
                status = "queued"
            elif counts["queued"] or counts["running"]:
                status = "running"
            else:
                status = "error" if counts["error"] else "done"
            return dict(**batch, jobs=jobs, total=len(jobs), status=status, progress=progress // len(jobs),
                        counts=counts, succeeded=counts["done"], failed=counts["error"])

    def list_batches(self, limit=20):
        with self._lock:
            rows = sorted(self._batches.values(), key=lambda b: b["created_at"], reverse=True)
            return [self.get_batch(row["batch_id"]) for row in rows[:max(1, min(100, limit))]]

    def submit_section_render(self, project_id, axis, value_mm, flip=False, view="iso"):
        if (slugify(project_id) != project_id or not isinstance(axis, str) or axis.lower() not in {"x", "y", "z"}
                or type(value_mm) not in (float, int) or not math.isfinite(value_mm)
                or type(flip) is not bool or view not in SUPPORTED_VIEWS):
            raise ProjectError("剖切参数无效")
        section = f"{axis.lower()}={value_mm}" + (",flip" if flip else "")
        return self._enqueue("section_render", dict(project_id=project_id, section=section, view=view,
                             url=f"/media/{project_id}/renders/section-preview.png"))

    def close(self):
        with self._lock:
            if not self._closed:
                self._closed = True
                self._queue.put(None)
        self._worker.join()

    def _worker_loop(self) -> None:
        while True:
            job_id = self._queue.get()
            try:
                if job_id is None:
                    return
                with self.write_lock:
                    self._run_job(job_id)
            finally:
                self._queue.task_done()

    def _run_job(self, job_id: str) -> None:
        job = self._jobs[job_id]

        def update(**fields):
            with self._lock:
                job.update(fields)
                self._persist(job)

        def progress(stage, percent, message):
            update(stage=stage, progress=max(0, min(100, int(percent))), message=message)

        try:
            update(status="running", started_at=utc_now(), stage="parse", progress=1, message="读取输入")
            result = self._execute(job, progress)
            update(status="done", stage="complete", progress=100, message="已完成",
                   finished_at=utc_now(), result=result)
        except Exception as exc:
            if job.get("inbox"):
                try:
                    (Path(job["inbox"]) / "error.log").write_text(traceback.format_exc(), encoding="utf-8")
                except OSError:
                    pass
            try:
                update(status="error", stage="error", message=str(exc), error=str(exc), finished_at=utc_now())
            except OSError:
                # The in-memory error remains pollable even if the disk is full.
                pass

    def _execute(self, job, progress):
        kind, pid = job["kind"], job["project_id"]
        project = safe_path(self.workspace, "projects", pid)
        settings = load_settings(self.workspace)
        if kind == "export_sld":
            progress("solidworks", 10, "通过 SolidWorks COM 导入 STEP 并保存装配体")
            return solidworks_com.export_step_to_sldasm(
                safe_path(project, "exports", "pcba.step"), safe_path(project, "exports", "pcba.SLDASM"),
                solidworks_exe=settings["solidworks"] or None)
        tool = SolidCraftCLI(self.solidcraft_cli or settings["solidcraft_cli"])
        if kind == "section_render":
            progress("render", 30, "渲染剖切视图")
            target = safe_path(project, "renders", "section-preview.png")
            target.parent.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
                image = Path(tmp) / target.name
                tool.snapshot(safe_path(project, "model", "model.sc"), image,
                              section=job["section"], view=job["view"])
                image.replace(target)
            return dict(url=job["url"], bytes=target.stat().st_size, project_id=pid)

        options = {k: v for k, v in job.get("options", {}).items() if v is not None}
        if kind == "regenerate":
            return regenerate_project_settings(self.workspace, pid, tool, self.knowledge_path,
                                               progress_callback=progress, **options)
        if kind == "easyeda_import":
            source = Path(job["inbox"])
            raw = json.loads((source / "raw.json").read_text(encoding="utf-8"))
            drill = source / "Drill_PTH_Through.DRL"
            snapshot = normalize_raw(raw, drill if drill.is_file() else None)
            _write_json_atomic(source / "design.json", snapshot.to_dict())
            with self._lock:
                job["warnings"].extend(w for w in snapshot.warnings if "钻孔" in w or "identity" in w.lower())
            rebuild = (project / "baseline.json").is_file()
        else:
            snapshot = parse_input(job["input_path"], job["adapter"], job["column_mapping"],
                                   default_thickness_mm=job.get("default_thickness_mm", 1.6))
            source = Path(job["source_dir"] or job["input_path"])
            rebuild = kind == "rebuild"
            if not rebuild:
                options["layer_selection"] = settings.get("layer_selection", {}) | options.get("layer_selection", {})
                options.setdefault("feature_tree_mode", settings.get("feature_tree_mode", "closed_solid"))
                options.setdefault("export_quality", settings["export_quality"])
                options.setdefault("extra_exports", [x for x in settings["default_exports"] if x in EXTRA_FORMATS])
        build = rebuild_project_from_snapshot if rebuild else generate_project_from_snapshot
        result = build(self.workspace, job.get("project_name", pid), snapshot, source, tool,
                       self.knowledge_path, progress_callback=progress, **options)
        if kind != "easyeda_import":
            return result
        mode = "rebuilt" if rebuild else "generated"
        return {
            "mode": mode, "project_id": result["project_id"], "project_name": result["project_name"],
            "revision_id": result["revision_id"], "coverage": result["coverage"], "validation_overall": result["validation_overall"],
            "validation_summary": result["validation_summary"], "timings": result["timings"], "cache": result["cache"],
            "model_path": result["model_path"], "exports": result["exports"], "renders": result["renders"],
            "downloads": {
                "sc": f"/media/{result['project_id']}/model/model.sc",
                "step": f"/media/{result['project_id']}/exports/pcba.step",
                "stl": f"/media/{result['project_id']}/exports/pcba.stl",
            },
            "workbench_url": f"http://127.0.0.1:{getattr(self, 'port', 8765)}/#project={result['project_id']}",
            "diff": result.get("diff"),
        }
