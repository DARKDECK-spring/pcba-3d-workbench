"""Workbench operations shared by HTTP handlers, independent of the desktop shell."""
from __future__ import annotations

import math
import re
import shutil
from collections import Counter, deque
from dataclasses import asdict
from pathlib import Path

from .adapters.exchange_package import preview_exchange_package
from .adapters.kicad_pcb import preview_kicad_pcb
from .adapters.eagle_brd import preview_eagle_brd
from .adapters.solidworks_com import verify_ole2_solidworks_file
from .adapters.solidcraft_cli import SolidCraftCLI
from .bridge import DEFAULT_KNOWLEDGE, ROOT, parse_input
from .clearance import analyze_clearance
from .custom_models import (PARAMETRIC_TEMPLATES, bind_custom_step, create_parametric_custom_part,
                            load_custom_bindings, match_custom_model, safe_path,
                            unbind_custom_model, verify_custom_model)
from .diffing import compare_revisions, revision_file
from .doctor import detect_environment, load_settings, save_settings
from .domain import ManualOverride, ModelBinding
from .errors import InputError, ModelResolveError, ProjectError, ToolError
from .exporters.glb import export_stl_to_glb
from .exporters.html_dossier import export_html_dossier
from .geometry import classify_instance_layers, flat3x4, placement_matrix, silkscreen_metadata
from .model_library import (delete_cached_model, list_cached_models, list_parametric_families,
                            purge_unused_cache)
from .pipeline import (DEFAULT_FEATURE_TREE_MODE, DEFAULT_LAYER_SELECTION, EXTRA_FORMATS,
                       PROJECT_ID_RE, _read_json as read_json, project_path, published_design as design,
                       clear_manual_overrides, list_project_revisions, load_manual_overrides,
                       save_manual_overrides)

OUTPUTS = {"sc": "model/model.sc", "dossier": "reports/dossier.html",
           **{ext: f"exports/pcba.{ext}" for ext in ("step", "stl", *sorted(EXTRA_FORMATS))}}
GROUPS = {"renders": {".png"}, "reports": {".md", ".csv", ".json"}}


def project_options(baseline):
    return dict(layer_selection=DEFAULT_LAYER_SELECTION | (baseline.get("layer_selection") or {}),
                feature_tree_mode=baseline.get("feature_tree_mode", DEFAULT_FEATURE_TREE_MODE),
                export_quality=baseline.get("export_quality", "standard"),
                extra_exports=baseline.get("extra_exports", []),
                manual_overrides_active=bool(baseline.get("manual_overrides_active")))


def overrides(folder):
    return {key: asdict(row) for key, row in load_manual_overrides(folder).items()}


def project_clearance(workspace_dir, project_id, hole_keepout_mm=1.0):
    folder = project_path(workspace_dir, project_id)
    baseline = read_json(folder / "baseline.json")
    return analyze_clearance(design(folder, baseline), baseline.get("model_bindings", {}),
                             layer_selection=baseline.get("layer_selection"),
                             manual_overrides=load_manual_overrides(folder), hole_keepout_mm=hole_keepout_mm)


def export_project_glb(workspace_dir, project_id):
    folder = project_path(workspace_dir, project_id)
    stl = safe_path(folder, OUTPUTS["stl"])
    if not stl.is_file():
        raise ProjectError("缺少已发布的 exports/pcba.stl")
    return export_stl_to_glb(stl, safe_path(folder, OUTPUTS["glb"]),
                             board_thickness_mm=design(folder).board.thickness_mm)


def project_scene(workspace_dir, project_id):
    folder = project_path(workspace_dir, project_id)
    baseline = read_json(folder / "baseline.json")
    snapshot = design(folder, baseline)
    board = snapshot.board
    manual = load_manual_overrides(folder)
    custom = load_custom_bindings(workspace_dir, project_id)
    models = baseline.get("model_bindings", {})
    visible = baseline.get("object_map", {})
    items, rectangles, poses = [], {}, {}
    for inst in snapshot.instances:
        key = inst.instance_id
        binding = models.get(key, {})
        delta = manual.get(key)
        rot, t = placement_matrix(inst, board.thickness_mm, delta)
        pose = dict(x_mm=t[0], y_mm=t[1], z_mm=t[2], matrix_3x4=flat3x4(rot, t),
                    rotation_deg=inst.rotation_deg + (delta.drot_deg if delta else 0))
        lo, hi = binding.get("local_bbox_min"), binding.get("local_bbox_max")
        placeholder = not lo or not hi
        if placeholder:
            lo, hi = [-1.5, -1.5, 0], [1.5, 1.5, 1.5]
        rectangles[key] = ModelBinding(key, inst.refdes, "missing", local_bbox_min=lo, local_bbox_max=hi)
        poses[key] = dict(rotation=rot, translation=t)
        try:
            selected = match_custom_model(workspace_dir, inst, custom)
        except ModelResolveError as exc:
            selected = dict(model_key=custom.get(key), error=str(exc))
        fields = {k: binding.get(k, "") for k in ("family", "label", "model_key", "source_kind",
                                                  "source", "reason", "port_direction")}
        items.append(dict(**asdict(inst), **fields, status=binding.get("status", "missing"),
                          body_count=binding.get("body_count", 0), layers=sorted(classify_instance_layers(inst, binding)),
                          local_bbox_min=lo, local_bbox_max=hi, is_placeholder_bbox=placeholder,
                          override=asdict(delta) if delta else None, effective_pose=pose,
                          visible_in_model=key in visible, custom_binding=selected))
    silk = safe_path(folder, "exports", "silkscreen_2d.json")
    overlay = read_json(silk) if silk.is_file() else silkscreen_metadata(board, snapshot.instances, rectangles, poses)
    return dict(project_id=project_id, revision_id=baseline["revision_id"], board=asdict(board),
                **project_options(baseline), silkscreen_2d=overlay, instances=items,
                clearance=analyze_clearance(snapshot, models, layer_selection=baseline.get("layer_selection"),
                                            manual_overrides=manual))


def change_overrides(folder, method, payload, query):
    current = load_manual_overrides(folder)
    if method == "DELETE":
        if "instance_id" in query:
            current.pop(query["instance_id"], None)
        else:
            current.clear()
    else:
        refs = {i.instance_id: i.refdes for i in design(folder).instances}
        batch = "overrides" in payload
        if batch:
            rows = payload["overrides"]
            if isinstance(rows, dict):
                rows = [dict(row, instance_id=key) for key, row in rows.items()]
            if not isinstance(rows, list):
                raise InputError("overrides 需要列表或对象")
            current = {}
        else:
            rows = [payload.get("override", payload)]
        for row in rows:
            key = row["instance_id"]
            if key not in refs or (batch and key in current):
                raise InputError("未知或重复的实例 ID")
            if row.keys() - ManualOverride.__dataclass_fields__.keys():
                raise InputError("无效的位姿字段")
            prior = current.get(key)
            values = {k: row.get(k, getattr(prior, k, 0)) for k in ("dx_mm", "dy_mm", "drot_deg")}
            if not all(type(v) in (int, float) and math.isfinite(v) for v in values.values()):
                raise InputError("位姿需要有限数值")
            current[key] = ManualOverride(key, refs[key], **values, note=row.get("note", getattr(prior, "note", "")))
    safe_path(folder, "manual_overrides.json.tmp")
    if current:
        save_manual_overrides(folder, current)
    else:
        clear_manual_overrides(folder)
    return dict(overrides=overrides(folder))


def preview_input(input_path, adapter="exchange_package", column_mapping=None, default_thickness_mm=1.6):
    path = Path(input_path).expanduser().resolve()
    if adapter == "kicad_pcb":
        return preview_kicad_pcb(path, default_thickness_mm=default_thickness_mm)
    if adapter == "eagle_brd":
        return preview_eagle_brd(path, default_thickness_mm=default_thickness_mm)
    package = adapter == "exchange_package" or (adapter == "easyeda_std" and path.suffix.lower() != ".json")
    if package:
        data = preview_exchange_package(path)
    else:
        data = dict(files=[path.name], headers={}, samples={}, column_mapping={}, warnings=[])
    data["adapter"] = adapter
    try:
        snap = parse_input(path, adapter, column_mapping, default_thickness_mm=default_thickness_mm)
    except InputError as exc:
        if not package:
            raise
        # A table needing manual mapping must still be previewable.
        data["warnings"].append(str(exc))
        return data
    if not package:
        rows = [asdict(i) for i in snap.instances[:5]]
        data["headers"]["instances"] = list(rows[0]) if rows else []
        data["samples"]["instances"] = rows
    board = asdict(snap.board)
    data.update(board=board, outline=data.get("outline") or board, holes=board["holes"],
                board_thickness_mm=board["thickness_mm"], instance_count=len(snap.instances))
    data["warnings"].extend(snap.warnings)
    return data


def solidworks_files(folder):
    """Hide superseded exports without deleting user-edited parts."""
    assembly = safe_path(folder, "exports", "pcba.SLDASM")
    if not assembly.is_file():
        return []
    files = [("sldasm", assembly)]
    try:
        verify_ole2_solidworks_file(assembly)
        index = safe_path(folder, "exports", "pcba.sld-index.json")
        if index.is_file():
            data = read_json(index)
            step = safe_path(folder, "exports", "pcba.step").stat()
            if step.st_mtime_ns != data["step_mtime_ns"] or step.st_size != data["step_bytes"]:
                return []
            for name in data["references"]:
                if Path(name).name != name or Path(name).suffix.lower() not in (".sldprt", ".sldasm"):
                    return []
                path = safe_path(folder, "exports", name)
                verify_ole2_solidworks_file(path)
                files.append(("sldprt" if path.suffix.lower() == ".sldprt" else "subassembly", path))
    except (OSError, KeyError, TypeError, ValueError, ToolError, ModelResolveError):
        return []
    return files


def artifacts(folder, *, include_metadata=False):
    if include_metadata:
        yield from solidworks_files(folder)
        for rel in ("exports/silkscreen_2d.json", "model/model_script.json", "model/parameters.json"):
            path = safe_path(folder, rel)
            if path.is_file():
                yield "metadata", path
        for path in sorted(safe_path(folder, "model/parts").glob("*")):
            if path.suffix in {".step", ".json"} and safe_path(folder, "model/parts", path.name).is_file():
                yield "part", path
    for name, rel in OUTPUTS.items():
        path = safe_path(folder, rel)
        if path.is_file():
            yield name, path
    for name, suffixes in GROUPS.items():
        for path in sorted(safe_path(folder, name).glob("*")):
            if path.suffix.lower() in suffixes and safe_path(folder, name, path.name).is_file():
                yield name, path


def export_bundle(folder, target_dir, include=None):
    if not isinstance(target_dir, str) or not target_dir.strip():
        raise InputError("请选择导出文件夹")
    if target_dir.replace("/", "\\").startswith("\\\\"):
        raise InputError("请指定本机导出文件夹")
    target = Path(target_dir).expanduser().absolute()
    workspace = folder.parent.parent
    if (target.resolve() != target or ".." in target.parts
            or not (target.is_relative_to(ROOT) or target.is_relative_to(workspace))
            or any(target.is_relative_to(workspace / name) for name in ("projects", "cache", "jobs", "inbox", "test_inputs"))):
        raise InputError("请选择工作台目录内独立的导出文件夹")
    supported = OUTPUTS.keys() | GROUPS.keys()
    if include is None:
        include = sorted(supported)
    if not isinstance(include, list) or not include:
        raise InputError("请选择导出内容")
    selected = {k.lower().removeprefix(".") for k in include}
    if selected - supported:
        raise InputError("不支持的导出格式")
    plan = []
    found = set()
    for kind, src in artifacts(folder):
        if kind in selected:
            dst = safe_path(target, kind, src.name) if kind in GROUPS else target / src.name
            if dst.exists() or dst.is_symlink():
                raise InputError(f"文件已存在 {dst}")
            plan.append((src, dst))
            found.add(kind)
    if not plan:
        raise InputError("未找到选中的交付物")
    files = []
    for src, dst in plan:
        dst.parent.mkdir(parents=True, exist_ok=True)
        with src.open("rb") as incoming, dst.open("xb") as out:
            shutil.copyfileobj(incoming, out)
        files.append(dict(name=str(dst.relative_to(target).as_posix()), path=str(dst), bytes=dst.stat().st_size))
    return dict(files=files, target_dir=str(target), unavailable=sorted(selected - found))


def settings_update(workspace, values):
    paths = {"solidcraft_cli", "lceda_pro", "lceda_std", "solidworks"}
    if values.keys() - (paths | {"theme", "default_exports", "layer_selection", "feature_tree_mode", "export_quality"}):
        raise InputError("不支持的设置项")
    if any(not isinstance(values[k], str) for k in values.keys() & (paths | {"theme"})):
        raise InputError("工具路径及主题应为字符串")
    cli = values.get("solidcraft_cli")
    if cli and (Path(cli).resolve().name.lower() not in {"solidcraft-cli.exe", "solidcraft-cli"}
                or not Path(cli).is_absolute() or str(cli).startswith("\\\\")):
        raise InputError("请指定本机 solidcraft-cli 的绝对路径")
    layers = values.get("layer_selection", {})
    exports = values.get("default_exports", [])
    if (not isinstance(layers, dict) or layers.keys() - DEFAULT_LAYER_SELECTION.keys()
            or any(type(x) is not bool for x in layers.values())
            or values.get("feature_tree_mode", "closed_solid") not in ("closed_solid", "parametric_tree")
            or values.get("export_quality", "standard") not in ("standard", "fine", "finest")
            or not isinstance(exports, list) or set(exports) - {"sc", "step", "stl", *EXTRA_FORMATS}):
        raise InputError("无效的图层、特征树或导出设置")
    save_settings(workspace, values)
    return dict(settings=load_settings(workspace))


def read_api(server, path, query):
    workspace = server.workspace
    if path == "/api/models/templates":
        return dict(templates=PARAMETRIC_TEMPLATES)
    if path == "/api/batches":
        return dict(batches=server.job_manager.list_batches(int(query.get("limit", 20))))
    if match := re.fullmatch(r"/api/batch/([^/]+)", path):
        batch = server.job_manager.get_batch(match[1])
        if not batch:
            raise ProjectError("批次不存在")
        return dict(batch=batch, **batch)
    if path == "/api/doctor":
        return dict(doctor=detect_environment(workspace, solidcraft_cli=server.solidcraft_cli))
    if path == "/api/settings":
        return dict(settings=load_settings(workspace))
    if path == "/api/bridge/log":
        log = safe_path(workspace, "jobs", "bridge-http.log")
        lines = []
        if log.is_file():
            with log.open(encoding="utf-8", errors="replace") as stream:
                lines = [s.rstrip("\n") for s in deque(stream, maxlen=200)]
        return dict(lines=lines)
    if path == "/api/models/cache":
        models = list_cached_models(workspace)
        custom = [m for m in models if m["source_kind"] == "manufacturer_step"]
        families = list_parametric_families(getattr(server.job_manager, "knowledge_path", DEFAULT_KNOWLEDGE))
        return dict(models=models, custom_models=custom, families=families,
                    summary=dict(total=len(models), custom=len(custom), families=len(families),
                                 counts=dict(Counter(m["status"] for m in models))))
    match = re.fullmatch(r"/api/project/([^/]+)/(scene|clearance|overrides|revisions|diff)", path)
    if not match:
        return None
    pid, op = match.groups()
    folder = project_path(workspace, pid)
    if op == "scene":
        return project_scene(workspace, pid)
    if op == "clearance":
        return project_clearance(workspace, pid, float(query.get("hole_keepout_mm", 1.0)))
    if op == "overrides":
        return dict(overrides=overrides(folder))
    if op == "revisions":
        return dict(revisions=list_project_revisions(workspace, pid))
    if "from" in query or "to" in query:
        return dict(diff=compare_revisions(workspace, pid, query["from"], query["to"]))
    latest = safe_path(folder, "reports", "diff-latest.json")
    return dict(diff=read_json(latest) if latest.is_file() else None)


def submit_job(manager, path, payload):
    if path == "/api/projects/generate":
        options = payload.copy()
        name = options.pop("project_name", None) or options.pop("name", None) or options.pop("project_id", None)
        return manager.submit_generate(name, **options)
    match = re.fullmatch(r"/api/project/([^/]+)/(rebuild|regenerate|section-render|export-sld)", path)
    if not match:
        return None
    pid, op = match.groups()
    project_path(manager.workspace, pid)
    submit = {"rebuild": manager.submit_rebuild, "regenerate": manager.submit_regenerate,
              "section-render": manager.submit_section_render, "export-sld": manager.submit_export_sld}[op]
    return submit(pid, **payload)


def write_api(server, method, path, payload, query):
    workspace = server.workspace
    if method == "PUT" and path == "/api/settings":
        return settings_update(workspace, payload.get("settings", payload))
    if method == "DELETE" and path.startswith("/api/models/cache/"):
        return dict(freed_bytes=delete_cached_model(workspace, path.removeprefix("/api/models/cache/")))
    if method == "POST":
        if path == "/api/models/cache/purge":
            return purge_unused_cache(workspace)
        if path in ("/api/models/bind-step", "/api/models/create-parametric"):
            if payload.get("project_id"):
                folder = project_path(workspace, payload["project_id"])
                if payload.get("instance_id") not in {i.instance_id for i in design(folder).instances}:
                    raise InputError("未找到项目实例")
            tool = SolidCraftCLI(server.solidcraft_cli or load_settings(workspace)["solidcraft_cli"])
            create = bind_custom_step if path.endswith("/bind-step") else create_parametric_custom_part
            return dict(model=create(workspace, tool, **payload))
        if path == "/api/models/verify":
            if payload.get("confirm_verified") is not True:
                raise InputError("请确认厂家名义尺寸 confirm_verified=true")
            return dict(model=verify_custom_model(workspace, **payload))
        if path == "/api/models/unbind":
            return dict(unbound=unbind_custom_model(workspace, **payload))
        if path == "/api/doctor/smoke":
            return dict(doctor=detect_environment(workspace, True, solidcraft_cli=server.solidcraft_cli))
    match = re.fullmatch(r"/api/project/([^/]+)(?:/(overrides|export-bundle|export-glb|export-dossier))?", path)
    if not match:
        return None
    pid, op = match.groups()
    folder = project_path(workspace, pid)
    if method == "DELETE" and op is None:
        if read_json(folder / "baseline.json").get("project_id") != pid:
            raise ProjectError("项目身份不一致，取消删除")
        shutil.rmtree(folder)
        return dict(project_id=pid, deleted=True)
    if method == "POST" and op == "export-bundle":
        return export_bundle(folder, **payload)
    if method == "POST" and op in ("export-glb", "export-dossier"):
        if payload:
            raise InputError("此导出接口不接受参数")
        kind = op.removeprefix("export-")
        export = export_project_glb if kind == "glb" else export_html_dossier
        result = export(workspace, pid)
        return dict(**result, url=f"/media/{pid}/{OUTPUTS[kind]}")
    if method in ("PUT", "DELETE") and op == "overrides":
        return change_overrides(folder, method, payload, query)
    return None
