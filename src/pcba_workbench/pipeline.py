"""Generation, settings-only regeneration and design rebuilds.

Artifacts are staged inside the project directory, validated, then atomically published
to stable output paths. Rebuild keeps the same project/model paths, backs up the old
version under history/, and writes a diff report.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import tempfile
import time
import uuid
from contextlib import ExitStack
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, Callable

from .adapters.exchange_package import parse_package
from .custom_models import load_custom_bindings, step_digest
from .adapters.solidcraft_cli import SolidCraftCLI
from .clearance import analyze_clearance, render_clearance_markdown
from .exporters.glb import export_stl_to_glb
from .diffing import diff_snapshots, render_diff_markdown, revision_file
from .domain import ManualOverride, DesignSnapshot, ModelBinding, utc_now
from .geometry import (
    build_assembly_commands,
    build_board_script,
    object_name_for, silkscreen_metadata,
)
from .model_library import ModelLibrary, Resolution
from .renders import compose_three_view_sheet
from .reports import build_coverage, write_coverage_reports, write_missing_unvalidated_reports
from .validation import evaluate, write_validation_reports
from .errors import ModelResolveError, ProjectError, WorkbenchError

DEFAULT_LAYER_SELECTION = {
    "board": True,
    "top_components": True,
    "bottom_components": True,
    "through_hole_leads": True,
    "ports": True,
    "silkscreen": False,
}
DEFAULT_FEATURE_TREE_MODE = "closed_solid"
DEFAULT_VIEWS = ("iso", "top", "bottom", "front", "left")
SUPPORTED_VIEWS = {*DEFAULT_VIEWS, "back", "right"}
EXTRA_FORMATS = {"3mf", "obj", "glb"}
PROJECT_ID_RE = re.compile(r"[a-z0-9][a-z0-9-]*")
Progress = Callable[[str, int, str], None]


def _overrides_by_id(overrides) -> dict[str, ManualOverride]:
    result = {}
    rows = overrides.values() if isinstance(overrides, dict) else overrides
    for row in rows:
        item = row if isinstance(row, ManualOverride) else ManualOverride(**row)
        if not item.instance_id or item.instance_id in result:
            raise ProjectError("临时摆放必须具有唯一实例 ID")
        if not all(math.isfinite(x) for x in (item.dx_mm, item.dy_mm, item.drot_deg)):
            raise ProjectError("临时摆放必须是有限数值")
        result[item.instance_id] = item
    return result


def load_manual_overrides(project_dir: str | Path) -> dict[str, ManualOverride]:
    path = Path(project_dir) / "manual_overrides.json"
    return _overrides_by_id(_read_json(path)) if path.is_file() else {}


def save_manual_overrides(project_dir: str | Path, overrides: dict[str, ManualOverride] | list[ManualOverride]) -> None:
    _write_json(Path(project_dir) / "manual_overrides.json",
                {key: asdict(item) for key, item in _overrides_by_id(overrides).items()})


def clear_manual_overrides(project_dir: str | Path) -> None:
    (Path(project_dir) / "manual_overrides.json").unlink(missing_ok=True)


def _discarded(overrides: dict[str, ManualOverride], snapshot: DesignSnapshot) -> list[dict[str, Any]]:
    poses = {i.instance_id: dict(x_mm=i.x_mm, y_mm=i.y_mm, rotation_deg=i.rotation_deg, side=i.side)
             for i in snapshot.instances}
    return [{"instance_id": key, "refdes": o.refdes, "new_design_pose": poses.get(key),
             "manual_delta": dict(dx_mm=o.dx_mm, dy_mm=o.dy_mm, drot_deg=o.drot_deg),
             "note": o.note, "updated_at": o.updated_at} for key, o in overrides.items()]


def _stable_names(snapshot: DesignSnapshot, previous: dict[str, Any]) -> dict[str, str]:
    prior = previous.get("object_names") or {k: v["object_name"] for k, v in previous.get("object_map", {}).items()}
    ids = [i.instance_id for i in snapshot.instances]
    names = {key: prior[key] for key in ids if key in prior}
    used = set(names.values())
    if len(used) != len(names) or len(ids) != len(set(ids)):
        raise ProjectError("实例 ID 或已有对象名冲突，无法保留对象身份")
    for key in ids:
        if key not in names:
            name = object_name_for(key)
            while name in used:
                name += "_"
            names[key] = name
            used.add(name)
    return names


def slugify(name: str) -> str:
    raw = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    if not raw:
        raise ProjectError("项目名必须包含字母或数字")
    return raw


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def project_path(workspace, pid):
    """Locate an existing publication for readers and on-demand exporters."""
    if not PROJECT_ID_RE.fullmatch(pid) or Path(pid).is_reserved():
        raise ProjectError("非法项目 ID")
    folder = Path(workspace).resolve() / "projects" / pid
    baseline = folder / "baseline.json"
    if folder.resolve() != folder or baseline.resolve() != baseline or not baseline.is_file():
        raise ProjectError(f"项目不存在或路径非法 {pid}")
    return folder


def published_design(folder, baseline=None):
    baseline = baseline or _read_json(folder / "baseline.json")
    return DesignSnapshot.from_dict(_read_json(revision_file(folder, baseline["revision_id"])))


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _atomic_copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + f".tmp-{uuid.uuid4().hex[:8]}")
    try:
        shutil.copy2(src, tmp)
        os.replace(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)


def _publish_files(project: Path, stage: Path, run: Path, files: dict[str, str], stale: set[str]) -> None:
    """Roll back earlier replacements if a later destination is locked or a copy fails."""
    with tempfile.TemporaryDirectory(dir=project, prefix=".rollback-") as folder, ExitStack() as undo:
        for rel in [*files, *sorted(stale)]:
            dst = project / rel
            _ensure_inside(project, dst)
            backup = Path(folder) / rel
            existed = dst.is_file()
            if existed:
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dst, backup)
            if rel in files:
                _atomic_copy(stage / files[rel], dst)
            elif existed:
                dst.unlink()
            if existed:
                undo.callback(os.replace, backup, dst)
            elif rel in files:
                undo.callback(dst.unlink, missing_ok=True)
        stage.rename(run)
        undo.pop_all()


def _ensure_inside(parent: Path, child: Path) -> Path:
    parent_r = parent.resolve()
    child_r = child.resolve()
    if parent_r != child_r and parent_r not in child_r.parents:
        raise ProjectError(f"拒绝操作项目目录之外的路径：{child}")
    return child_r


def _run_script_timed(fn: Any) -> tuple[Any, float]:
    t0 = time.perf_counter()
    out = fn()
    return out, round(time.perf_counter() - t0, 4)


def _project_paths(project_dir: Path) -> dict[str, Path]:
    return {
        "project": project_dir / "project.json",
        "baseline": project_dir / "baseline.json",
        "revisions": project_dir / "revisions",
        "sources": project_dir / "sources",
        "staging": project_dir / "staging",
        "model": project_dir / "model",
        "exports": project_dir / "exports",
        "renders": project_dir / "renders",
        "reports": project_dir / "reports",
        "history": project_dir / "history",
        "runs": project_dir / "runs",
    }


def _run_and_publish(
    *,
    workspace_dir: Path,
    project_dir: Path,
    project_name: str,
    project_id: str,
    model_project_id: str,
    input_dir: Path,
    snapshot: DesignSnapshot,
    library: ModelLibrary,
    solidcraft: SolidCraftCLI,
    mode: str,
    previous_snapshot: DesignSnapshot | None = None,
    previous_baseline: dict[str, Any] | None = None,
    diff: dict[str, Any] | None = None,
    parse_seconds: float = 0.0,
    layer_selection: dict[str, bool] | None = None,
    feature_tree_mode: str | None = None,
    export_quality: str | None = None,
    extra_exports: list[str] | None = None,
    render_views: tuple[str, ...] = DEFAULT_VIEWS,
    compose_three_view: bool = True,
    progress_callback: Progress | None = None,
    apply_manual_overrides: bool = False,
) -> dict[str, Any]:
    def progress(stage: str, percent: int, message: str) -> None:
        if progress_callback:
            progress_callback(stage, percent, message)

    progress("prepare", 5, "读取设计与项目设置")
    previous = previous_baseline or {}
    layers = DEFAULT_LAYER_SELECTION | previous.get("layer_selection", {}) | (layer_selection or {})
    if set(layers) != set(DEFAULT_LAYER_SELECTION) or any(type(v) is not bool for v in layers.values()):
        raise ProjectError("图层名称或开关无效")
    if feature_tree_mode is None:
        feature_tree_mode = previous.get("feature_tree_mode", DEFAULT_FEATURE_TREE_MODE)
    if export_quality is None:
        export_quality = previous.get("export_quality", "standard")
    if extra_exports is None:
        extra_exports = previous.get("extra_exports", [])
    if feature_tree_mode not in ("closed_solid", "parametric_tree"):
        raise ProjectError("不支持的特征树模式")
    if export_quality not in ("standard", "fine", "finest"):
        raise ProjectError("不支持的导出质量")
    if set(extra_exports) - EXTRA_FORMATS or set(render_views) - SUPPORTED_VIEWS:
        raise ProjectError("不支持的导出格式或视角")
    settings = dict(layer_selection=layers, feature_tree_mode=feature_tree_mode, export_quality=export_quality,
                    extra_exports=list(dict.fromkeys(extra_exports)))
    paths = _project_paths(project_dir)
    _ensure_inside(workspace_dir, project_dir)
    for key in ("revisions", "sources", "model", "exports", "renders", "reports", "history", "runs"):
        paths[key].mkdir(parents=True, exist_ok=True)
    regenerate = mode == "regenerate"
    revision = snapshot.revision_id
    design_path = revision_file(project_dir, revision)
    if not regenerate and (design_path.exists() or (paths["sources"] / revision).exists()):
        # Repeated snapshot imports are new revisions, never overwrite the source revision.
        snapshot = replace(snapshot).finalize_revision()
        revision = snapshot.revision_id
        design_path = revision_file(project_dir, revision)
        if diff is not None:
            diff = diff_snapshots(previous_snapshot, snapshot)
    overrides = load_manual_overrides(project_dir) if previous else {}
    active = overrides if regenerate and apply_manual_overrides else {}
    object_names = _stable_names(snapshot, previous)
    if active.keys() - object_names.keys():
        raise ProjectError("临时摆放引用未知实例")
    if mode == "rebuild":
        diff["discarded_overrides"] = _discarded(overrides, snapshot)
        diff["summary"]["discarded_overrides"] = len(overrides)

    timings: dict[str, float] = {"parse_seconds": round(parse_seconds, 4)}
    stage = paths["staging"]
    if stage.exists():
        _ensure_inside(project_dir, stage)
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    for sub in ("parts", "renders", "reports"):
        (stage / sub).mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ models
    progress("models", 12, "解析模型与缓存")
    parts = {}
    part_digests = {}
    t_models = time.perf_counter()
    bindings: dict[str, ModelBinding] = {}
    manifests: dict[str, dict[str, Any]] = {}
    cache_hits = 0
    cache_created = 0
    custom_bindings = load_custom_bindings(workspace_dir, project_id)
    for inst in snapshot.instances:
        res: Resolution = library.resolve_instance(inst, custom_bindings)
        if res.status == "missing":
            bindings[inst.instance_id] = ModelBinding(
                instance_id=inst.instance_id, refdes=inst.refdes, status="missing",
                family=res.family, label=res.label, reason=res.reason,
                source_kind="none", source="", params={},
            )
            continue
        try:
            manifest, hit = library.get_or_create(res)
        except ModelResolveError as exc:
            if res.source_kind == "manufacturer_step":
                raise
            bindings[inst.instance_id] = ModelBinding(
                instance_id=inst.instance_id, refdes=inst.refdes, status="missing",
                family=res.family, label=res.label, model_key=res.model_key,
                reason=f"参数化近似生成失败：{exc}", source_kind="none", source="",
            )
            continue
        manifests[inst.instance_id] = manifest
        if hit:
            cache_hits += 1
        else:
            cache_created += 1
        bbox = manifest["bbox_mm"]
        part_step, part_sc = library.cache.part_paths(manifest)
        parts[manifest["model_key"]] = part_step
        if manifest["source_kind"] == "manufacturer_step":
            part_digests[manifest["model_key"]] = manifest["sha256"]
        bindings[inst.instance_id] = ModelBinding(
            instance_id=inst.instance_id, refdes=inst.refdes, status=manifest["status"],
            model_key=manifest["model_key"], model_version=manifest["model_version"],
            family=manifest["family"], label=manifest["label"], params=manifest["params"],
            source_kind=manifest["source_kind"], source=manifest["source"],
            reason=res.reason, cache_hit=hit, part_step=str(part_step), part_sc=str(part_sc or ""),
            local_bbox_min=[float(v) for v in bbox["min"]], local_bbox_max=[float(v) for v in bbox["max"]],
            body_count=int(manifest["body_count"]), port_direction=manifest.get("port_direction", ""),
        )
    timings["resolve_models_seconds"] = round(time.perf_counter() - t_models, 4)

    coverage = build_coverage(snapshot, bindings)
    write_coverage_reports(stage / "reports", coverage)
    write_missing_unvalidated_reports(stage / "reports", snapshot, bindings)
    clearance = analyze_clearance(snapshot, bindings, layer_selection=layers, manual_overrides=active)
    _write_json(stage / "reports/clearance.json", clearance)
    (stage / "reports/clearance.md").write_text(render_clearance_markdown(clearance), encoding="utf-8")

    commands, expected, omissions = build_assembly_commands(
        snapshot.instances, manifests, object_names, snapshot.board.thickness_mm, layers, active)
    if diff is not None:
        if mode == "rebuild":
            old_bindings = previous.get("model_bindings", {})
            changes = []
            for iid in sorted(bindings.keys() & old_bindings.keys()):
                fields = ("model_key", "status", "local_bbox_min", "local_bbox_max")
                before = {k: old_bindings[iid].get(k) for k in fields}
                after = {k: getattr(bindings[iid], k) for k in fields}
                if before != after:
                    changes.append(dict(instance_id=iid, before=before, after=after))
            diff["model_changes"] = changes
            diff["summary"]["model_changes"] = len(changes)
        diff["layer_omissions"] = omissions
        diff["summary"]["layer_omissions"] = len(omissions)
    board_script = build_board_script(snapshot.board) if layers["board"] else {"commands": []}
    board_commands = board_script["commands"]
    if not commands and not board_commands:
        raise ProjectError("所选图层没有可生成的实体")
    progress("assembly", 35, "生成板体与可见器件")
    for key in {pose["model_key"] for pose in expected.values()}:
        target = stage / "parts" / f"{key}.step"
        _atomic_copy(parts[key], target)
        if key in part_digests and step_digest(target) != part_digests[key]:
            raise ModelResolveError(f"装配时 STEP 内容改变 {key}")
        if feature_tree_mode == "parametric_tree" and key not in part_digests:
            _atomic_copy(parts[key].with_name("part.json"), stage / "parts" / f"{key}.json")
    _write_json(stage / "board.json", board_script)
    _write_json(stage / "assembly.json", {"commands": commands})
    _write_json(stage / "model_script.json", {"commands": board_commands + commands})
    if feature_tree_mode == "parametric_tree":
        instances = []
        for inst in snapshot.instances:
            key = inst.instance_id
            binding = bindings[key]
            instances.append({**asdict(inst), "params": binding.params, "family": binding.family,
                              "status": binding.status, "model_key": binding.model_key,
                              "placement": expected.get(key)})
        _write_json(stage / "parameters.json", {"board": asdict(snapshot.board), "instances": instances,
                                                "layer_selection": layers})
    if layers["silkscreen"]:
        _write_json(stage / "silkscreen_2d.json",
                    silkscreen_metadata(snapshot.board, snapshot.instances, bindings, expected))

    exports = {ext: f"exports/pcba.{ext}" for ext in ("step", "stl", *extra_exports)}
    solid_files = [Path(rel).name for rel in exports.values()]
    results, timings["assembly_seconds"] = _run_script_timed(lambda: solidcraft.run_script(
        Path("model_script.json"), cwd=stage, save=Path("model.sc"),
        outs=[Path(name) for name in solid_files if name != "pcba.glb"], quality=export_quality,
        json_out=Path("assembly.run.json"), results=True, quiet=True,
    ))
    if not isinstance(results, list) or len(results) != len(board_commands) + len(commands):
        raise WorkbenchError("SolidCraft 建模命令结果不完整")
    assembly_results = results[len(board_commands):]
    if "glb" in exports:
        _, timings["glb_seconds"] = _run_script_timed(lambda: export_stl_to_glb(
            stage / "pcba.stl", stage / "pcba.glb", board_thickness_mm=snapshot.board.thickness_mm))
    progress("eval", 52, "读回原生模型与 STEP")
    t_eval = time.perf_counter()
    eval_sc = solidcraft.eval_path(stage / "model.sc", stage / "model.eval.json")
    eval_step = solidcraft.eval_path(stage / "pcba.step", stage / "step.eval.json")
    timings["eval_seconds"] = round(time.perf_counter() - t_eval, 4)

    t_render = time.perf_counter()
    render_files = []
    for index, view in enumerate(dict.fromkeys(render_views)):
        progress("render", 58 + index * 22 // len(render_views), f"渲染 {view}")
        rel = f"renders/{view}.png"
        solidcraft.snapshot(stage / "model.sc", stage / rel, view=view, width=1600, height=1200,
                            quality=export_quality)
        render_files.append(rel)
    if compose_three_view and {"front", "top", "left"}.issubset(render_views):
        progress("compose", 81, "拼版第一角投影三视图")
        renders = stage / "renders"
        compose_three_view_sheet(
            renders / "front.png", renders / "top.png", renders / "left.png", renders / "three-view.png",
            f"PCBA / {project_id}", "FIRST ANGLE PROJECTION   /   SOLIDCRAFT",
            [f"VISIBLE {len(expected)} / {coverage.denominator}    VERIFIED {coverage.verified_coverage_pct:g}%"
             f"    MISSING {coverage.counts['missing']}    APPROX UNVERIFIED {coverage.counts['approx_unverified']}",
             "REFERENCE ONLY / CHECK DIMENSIONS AGAINST MANUFACTURER DATA"])
        render_files.append("renders/three-view.png")
    timings["render_seconds"] = round(time.perf_counter() - t_render, 4)

    progress("validate", 86, "校验可见实体、位姿与交付文件")
    artifacts = ["model.sc", *solid_files, *render_files]
    if feature_tree_mode == "parametric_tree":
        artifacts.extend(["model_script.json", "parameters.json"])
    tool_versions = {"solidcraft-cli": solidcraft.version()}
    report = evaluate(
        project_id=project_id, snapshot=snapshot, bindings=bindings, manifests=manifests,
        coverage=coverage, expected_placements=expected, assembly_results=assembly_results,
        eval_sc=eval_sc, eval_step=eval_step, artifact_files=artifacts, stage_dir=stage,
        tool_versions=tool_versions, layer_selection=layers, has_board=layers['board'], feature_tree_mode=feature_tree_mode,
    )
    write_validation_reports(stage / "reports", report)
    timings["compute_total_wall_seconds"] = round(sum(timings.values()), 4)
    (stage / "reports" / "timing.json").write_text(json.dumps(timings, ensure_ascii=False, indent=2), encoding="utf-8")

    if report.overall == "failed":
        failed = [f"{c.id}: {c.name}" for c in report.checks if c.status == "fail"]
        _write_json(stage / "generation_summary.json", {
            "mode": mode, "project_id": project_id, "revision_id": revision,
            "stage": "failed_validation", "failed_checks": failed, "timings": timings,
            "coverage": {"total": coverage.total_coverage_pct, "verified": coverage.verified_coverage_pct},
        })
        raise WorkbenchError("模型校验未通过，未发布新版本（上一成功版本保持不变；staging 保留用于排查）：" + "；".join(failed))

    # ------------------------------------------------------------- backup + diff
    old_rev = previous_snapshot.revision_id if previous_snapshot else None
    if regenerate:
        old_rev = previous.get("previous_revision_id")
    elif previous_baseline is not None and old_rev:
        backup_dir = paths["history"] / old_rev
        if backup_dir.exists():
            _ensure_inside(project_dir, backup_dir)
            shutil.rmtree(backup_dir)
        backup_dir.mkdir(parents=True)
        for name in ("model", "exports", "renders", "reports", "baseline.json"):
            src = project_dir / name
            dst = backup_dir / name
            if src.is_dir():
                shutil.copytree(src, dst)
            elif src.is_file():
                shutil.copy2(src, dst)
        # Include the old design snapshot for traceability with the backup.
        old_design = paths["revisions"] / old_rev / "design.json"
        if old_design.is_file():
            (backup_dir / "revisions").mkdir(exist_ok=True)
            shutil.copy2(old_design, backup_dir / "revisions" / "design.json")

    progress("publish", 94, "发布校验通过的产物")
    if not regenerate:
        source_copy = paths["sources"] / revision
        if source_copy.is_relative_to(input_dir):
            raise ProjectError("输入目录不能包含项目输出目录")
        if input_dir.is_file():
            source_copy.mkdir(parents=True)
            shutil.copy2(input_dir, source_copy / input_dir.name)
        else:
            shutil.copytree(input_dir, source_copy)
        _write_json(design_path, snapshot.to_dict())

    # Publish only files owned by the pipeline. Retire optional artifacts when disabled.
    files = {"model/model.sc": "model.sc", **{rel: rel for rel in render_files}}
    files.update({rel: Path(rel).name for rel in exports.values()})
    if layers["silkscreen"]:
        exports["silkscreen_2d"] = "exports/silkscreen_2d.json"
        files[exports["silkscreen_2d"]] = "silkscreen_2d.json"
    if feature_tree_mode == "parametric_tree":
        for name in ("model_script.json", "parameters.json"):
            files[f"model/{name}"] = name
        for part in (stage / "parts").iterdir():
            files[f"model/parts/{part.name}"] = f"parts/{part.name}"
    if diff is not None:
        for stem in ("diff-latest", f"diff-{revision}"):
            _write_json(stage / "reports" / f"{stem}.json", diff)
            (stage / "reports" / f"{stem}.md").write_text(render_diff_markdown(diff), encoding="utf-8")
    files.update({f"reports/{p.name}": f"reports/{p.name}" for p in (stage / "reports").iterdir()})
    optional = {"model/model_script.json", "model/parameters.json", "exports/silkscreen_2d.json"}
    optional.add("reports/dossier.html")  # An on-demand review belongs to the previous publication.
    # A section preview is tied to the last published geometry and pose settings.
    optional.update(f"renders/{v}.png" for v in SUPPORTED_VIEWS | {"three-view", "section-preview"})
    optional.update(f"exports/pcba.{ext}" for ext in EXTRA_FORMATS)
    if previous.get("feature_tree_mode") == "parametric_tree":
        optional.update(f"model/parts/{entry['model_key']}.{ext}"
                        for entry in previous["object_map"].values() for ext in ("step", "json"))
    if previous.get("revision_id"):
        optional.update(f"reports/diff-{suffix}.{ext}" for suffix in ("latest", previous["revision_id"])
                        for ext in ("json", "md"))

    baseline: dict[str, Any] = {
        "schema_version": "1.0",
        "project_id": project_id,
        "project_name": project_name,
        "model_project_id": model_project_id,
        "revision_id": revision,
        "revision_kind": snapshot.revision_kind,
        "content_hash": snapshot.content_hash,
        "generated_at": utc_now(),
        "model_path": "model/model.sc",
        "exports": exports,
        "renders": render_files,
        "object_names": object_names,
        "layer_omissions": omissions,
        "manual_overrides_active": bool(active.keys() & expected.keys()),
        "reports": {
            "coverage": "reports/coverage.md",
            "validation": "reports/validation.md",
            "clearance": "reports/clearance.md",
            "missing_unvalidated": "reports/missing-unvalidated.md",
            "diff_latest": "reports/diff-latest.md" if diff is not None else None,
        },
        "object_map": {iid: {"object_name": object_names[iid], "model_key": manifests[iid]["model_key"],
                              "model_version": manifests[iid]["model_version"]} for iid in expected},
        "model_bindings": {iid: b.to_dict() for iid, b in bindings.items()},
        **settings,
        "tool_versions": tool_versions,
        "timings": timings,
        "coverage_summary": {
            "denominator": coverage.denominator,
            "total_covered": coverage.total_covered,
            "total_coverage_pct": coverage.total_coverage_pct,
            "verified_coverage_pct": coverage.verified_coverage_pct,
            "counts": coverage.counts,
        },
        "validation_overall": report.overall,
        "previous_revision_id": old_rev,
        "content_hash_changed": bool(diff and not diff.get("identical", True)) if diff is not None else None,
    }
    project_meta = {
        "project_id": project_id,
        "name": project_name,
        "model_project_id": model_project_id,
        "source_adapter": snapshot.source_adapter,
        "created_at": (json.loads(paths["project"].read_text(encoding="utf-8")).get("created_at") if paths["project"].is_file() else None) or utc_now(),
        "updated_at": utc_now(),
        "active_revision_id": revision,
        **settings,
    }
    _write_json(stage / "project.json", project_meta)
    _write_json(stage / "baseline.json", baseline)
    files.update({"project.json": "project.json", "baseline.json": "baseline.json"})

    # Move staging into runs/<revision>/ (keeps scripts + logs + duplicate artifacts for traceability).
    run_id = revision if not regenerate else f"{revision}-settings-{uuid.uuid4().hex[:8]}"
    run_dir = paths["runs"] / run_id
    if mode == "rebuild":
        if load_manual_overrides(project_dir) != overrides:
            raise ProjectError("重建期间临时覆盖已修改，请重新执行重建")
        if (project_dir / "manual_overrides.json").is_file():
            optional.add("manual_overrides.json")
    try:
        _publish_files(project_dir, stage, run_dir, files, optional - files.keys())
    except OSError as exc:
        raise ProjectError(f"发布失败，已尝试还原上一版本 {exc}") from exc
    progress("complete", 100, "发布完成")

    cache_total = cache_hits + cache_created
    return {
        "status": {"generate": "generated", "regenerate": "regenerated", "rebuild": "rebuilt"}[mode],
        "mode": mode,
        "project_id": project_id,
        "project_name": project_name,
        "revision_id": revision,
        "content_hash": snapshot.content_hash,
        "project_dir": str(project_dir),
        "model_path": str(project_dir / "model" / "model.sc"),
        "exports": {key: str(project_dir / rel) for key, rel in exports.items()},
        "renders": [str(project_dir / rel) for rel in render_files],
        "model_project_id": model_project_id,
        "manual_overrides_active": baseline["manual_overrides_active"],
        "layer_omissions": omissions,
        **settings,
        "reports_dir": str(project_dir / "reports"),
        "coverage": {
            "denominator": coverage.denominator,
            "counts": coverage.counts,
            "total_covered": coverage.total_covered,
            "total_coverage_pct": coverage.total_coverage_pct,
            "verified_coverage_pct": coverage.verified_coverage_pct,
            "total_target_met": coverage.total_target_met,
        },
        "validation_overall": report.overall,
        "validation_summary": report.summary,
        "cache": {"hits": cache_hits, "created": cache_created, "total_lookups": cache_total},
        "timings": timings,
        "diff": diff,
        "diff_reports": ({"json": str(paths["reports"] / f"diff-{revision}.json"), "markdown": str(paths["reports"] / f"diff-{revision}.md"), "latest_json": str(paths["reports"] / "diff-latest.json"), "latest_markdown": str(paths["reports"] / "diff-latest.md")} if diff is not None else None),
        "run_dir": str(run_dir),
    }


def _new_model_project_id() -> str:
    return "mp_" + uuid.uuid4().hex[:12]


def _load_baseline(project_dir: Path) -> dict[str, Any]:
    bp = project_dir / "baseline.json"
    if not bp.is_file():
        raise ProjectError("项目尚无成功基线，无法重建；请先执行 generate-pcba。")
    return _read_json(bp)


def generate_project(
    workspace_dir: str | Path,
    project_name: str,
    input_dir: str | Path,
    solidcraft: SolidCraftCLI,
    knowledge_path: str | Path | None = None,
    *,
    layer_selection: dict[str, bool] | None = None,
    feature_tree_mode: str = "closed_solid",
    export_quality: str = "standard",
    extra_exports: list[str] | None = None,
    render_views: tuple[str, ...] = DEFAULT_VIEWS,
    compose_three_view: bool = True,
    progress_callback: Progress | None = None,
) -> dict[str, Any]:
    return _build(workspace_dir, project_name, input_dir, None, solidcraft, knowledge_path, "generate",
                  layer_selection=layer_selection, feature_tree_mode=feature_tree_mode, export_quality=export_quality,
                  extra_exports=extra_exports, render_views=render_views, compose_three_view=compose_three_view,
                  progress_callback=progress_callback)


def generate_project_from_snapshot(
    workspace_dir: str | Path,
    project_name: str,
    snapshot: DesignSnapshot,
    source_dir: str | Path,
    solidcraft: SolidCraftCLI,
    knowledge_path: str | Path | None = None,
    *,
    layer_selection: dict[str, bool] | None = None,
    feature_tree_mode: str = "closed_solid",
    export_quality: str = "standard",
    extra_exports: list[str] | None = None,
    render_views: tuple[str, ...] = DEFAULT_VIEWS,
    compose_three_view: bool = True,
    progress_callback: Progress | None = None,
) -> dict[str, Any]:
    return _build(workspace_dir, project_name, source_dir, snapshot, solidcraft, knowledge_path, "generate",
                  layer_selection=layer_selection, feature_tree_mode=feature_tree_mode, export_quality=export_quality,
                  extra_exports=extra_exports, render_views=render_views, compose_three_view=compose_three_view,
                  progress_callback=progress_callback)


def rebuild_project(
    workspace_dir: str | Path,
    project_name: str,
    input_dir: str | Path,
    solidcraft: SolidCraftCLI,
    knowledge_path: str | Path | None = None,
    *,
    layer_selection: dict[str, bool] | None = None,
    feature_tree_mode: str | None = None,
    export_quality: str | None = None,
    extra_exports: list[str] | None = None,
    render_views: tuple[str, ...] = DEFAULT_VIEWS,
    compose_three_view: bool = True,
    progress_callback: Progress | None = None,
) -> dict[str, Any]:
    return _build(workspace_dir, project_name, input_dir, None, solidcraft, knowledge_path, "rebuild",
                  layer_selection=layer_selection, feature_tree_mode=feature_tree_mode, export_quality=export_quality,
                  extra_exports=extra_exports, render_views=render_views, compose_three_view=compose_three_view,
                  progress_callback=progress_callback)


def rebuild_project_from_snapshot(
    workspace_dir: str | Path,
    project_name: str,
    snapshot: DesignSnapshot,
    source_dir: str | Path,
    solidcraft: SolidCraftCLI,
    knowledge_path: str | Path | None = None,
    *,
    layer_selection: dict[str, bool] | None = None,
    feature_tree_mode: str | None = None,
    export_quality: str | None = None,
    extra_exports: list[str] | None = None,
    render_views: tuple[str, ...] = DEFAULT_VIEWS,
    compose_three_view: bool = True,
    progress_callback: Progress | None = None,
) -> dict[str, Any]:
    return _build(workspace_dir, project_name, source_dir, snapshot, solidcraft, knowledge_path, "rebuild",
                  layer_selection=layer_selection, feature_tree_mode=feature_tree_mode, export_quality=export_quality,
                  extra_exports=extra_exports, render_views=render_views, compose_three_view=compose_three_view,
                  progress_callback=progress_callback)


def regenerate_project_settings(
    workspace_dir: str | Path, project_id: str, solidcraft: SolidCraftCLI,
    knowledge_path: str | Path | None = None, layer_selection: dict[str, bool] | None = None,
    feature_tree_mode: str | None = None, export_quality: str | None = None,
    extra_exports: list[str] | None = None, apply_manual_overrides: bool = True,
    progress_callback: Progress | None = None, *,
    render_views: tuple[str, ...] = DEFAULT_VIEWS, compose_three_view: bool = True,
) -> dict[str, Any]:
    """Publish a settings-only run without changing design, source or revision identity."""
    return _build(workspace_dir, project_id, None, None, solidcraft, knowledge_path, "regenerate",
                  layer_selection=layer_selection, feature_tree_mode=feature_tree_mode, export_quality=export_quality,
                  extra_exports=extra_exports, apply_manual_overrides=apply_manual_overrides,
                  progress_callback=progress_callback, render_views=render_views, compose_three_view=compose_three_view)


def _build(workspace_dir: str | Path, project_name: str, source: str | Path | None,
           snapshot: DesignSnapshot | None, solidcraft: SolidCraftCLI, knowledge_path: str | Path | None,
           mode: str, **options: Any) -> dict[str, Any]:
    workspace = Path(workspace_dir).expanduser().resolve()
    project_id = slugify(project_name)
    project = workspace / "projects" / project_id
    _ensure_inside(workspace, project)
    paths = _project_paths(project)
    meta = _read_json(paths["project"]) if paths["project"].is_file() else {}
    baseline = old = diff = None
    if mode == "generate":
        if paths["baseline"].exists():
            raise ProjectError(f"项目 {project_id!r} 已存在成功版本，请使用 rebuild")
        model_id = meta.get("model_project_id") or _new_model_project_id()
    else:
        baseline = _load_baseline(project)
        model_id = baseline.get("model_project_id")
        if (not model_id or meta.get("model_project_id", model_id) != model_id
                or baseline["project_id"] != project_id):
            raise ProjectError("项目或模型身份冲突，无法原地更新")
        project_name = meta.get("name", project_name)
        design = revision_file(project, baseline["revision_id"])
        if not design.is_file():
            raise ProjectError(f"缺少旧版本设计快照 {design}")
        old = DesignSnapshot.from_dict(_read_json(design))
        if old.revision_id != baseline["revision_id"]:
            raise ProjectError("快照与基线修订 ID 冲突")

    start = time.perf_counter()
    if mode == "regenerate":
        snapshot = old
        input_path = paths["sources"] / old.revision_id
        latest = paths["reports"] / "diff-latest.json"
        if latest.is_file():
            diff = _read_json(latest)
    else:
        input_path = Path(source).expanduser().resolve()
        if not input_path.exists():
            raise ProjectError(f"输入不存在 {input_path}")
        if snapshot is None:
            snapshot = parse_package(input_path)
        elif not snapshot.revision_id or snapshot.compute_content_hash() != snapshot.content_hash:
            snapshot = replace(snapshot).finalize_revision()
        if old:
            diff = diff_snapshots(old, snapshot)
    parse_seconds = time.perf_counter() - start
    library = ModelLibrary(knowledge_path, workspace / "cache" / "models", solidcraft)
    return _run_and_publish(
        workspace_dir=workspace, project_dir=project, project_name=project_name, project_id=project_id,
        model_project_id=model_id, input_dir=input_path, snapshot=snapshot, library=library, solidcraft=solidcraft,
        mode=mode, previous_snapshot=old, previous_baseline=baseline, diff=diff, parse_seconds=parse_seconds, **options,
    )


def list_project_revisions(workspace_dir: str | Path, project_id: str) -> list[dict[str, Any]]:
    project = Path(workspace_dir).expanduser().resolve() / "projects" / slugify(project_id)
    current = _load_baseline(project)["revision_id"]
    revisions = []
    for path in (project / "revisions").glob("*/design.json"):
        rev = path.parent.name
        if rev != current and not (project / "history" / rev / "baseline.json").is_file():
            continue
        snapshot = _read_json(revision_file(project, rev))
        revisions.append({"revision_id": rev, "current": rev == current,
                          "content_hash": snapshot.get("content_hash"), "created_at": snapshot.get("created_at"),
                          "source_name": snapshot.get("source_name"), "instance_count": len(snapshot["instances"])})
    return sorted(revisions, key=lambda row: (row["current"], row["created_at"], row["revision_id"]), reverse=True)


def show_project(workspace_dir: str | Path, project_name: str) -> dict[str, Any]:
    workspace_dir = Path(workspace_dir).expanduser().resolve()
    project_id = slugify(project_name)
    project_dir = workspace_dir / "projects" / project_id
    project_path = project_dir / "project.json"
    if not project_path.is_file():
        raise ProjectError(f"项目不存在：{project_id}")
    meta = _read_json(project_path)
    baseline = _load_baseline(project_dir)
    coverage = _read_json(project_dir / "reports" / "coverage.json") if (project_dir / "reports" / "coverage.json").is_file() else None
    validation = _read_json(project_dir / "reports" / "validation.json") if (project_dir / "reports" / "validation.json").is_file() else None
    missing = _read_json(project_dir / "reports" / "missing-unvalidated.json") if (project_dir / "reports" / "missing-unvalidated.json").is_file() else None
    diff = _read_json(project_dir / "reports" / "diff-latest.json") if (project_dir / "reports" / "diff-latest.json").is_file() else None
    return {"project": meta, "baseline": baseline, "coverage": coverage, "validation": validation, "missing_unvalidated": missing, "diff_latest": diff}
