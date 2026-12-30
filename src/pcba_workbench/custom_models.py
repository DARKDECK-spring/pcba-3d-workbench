"""Local STEP imports and user-specified nominal geometry, bound by content."""
from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
import tempfile
import unicodedata
from pathlib import Path

from .domain import canonical_json, sha256_text, utc_now
from .errors import ModelResolveError, ToolError

TOL_MM = 0.1
IDENTITY = ("manufacturer", "manufacturer_part", "supplier_part", "footprint")


def safe_path(workspace_dir, *parts):
    root = Path(workspace_dir).expanduser().resolve()
    path = root.joinpath(*parts)
    if not path.is_relative_to(root) or path.resolve() != path or ".." in path.parts:
        raise ModelResolveError(f"拒绝越界或链接路径 {path}")
    return path


def _root(workspace_dir):
    return safe_path(workspace_dir, "cache", "custom_models")


def _base(workspace_dir, key):
    if not re.fullmatch(r"custom-[0-9a-f]{24}", key):
        raise ModelResolveError(f"无效的自定义模型键 {key!r}")
    return safe_path(workspace_dir, "cache", "custom_models", key, "v1")


def _read(path):
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(data, dict):
            return data
    except (ValueError, OSError) as exc:
        raise ModelResolveError(f"无法读取 {path}，{exc}") from exc
    raise ModelResolveError(f"预期 JSON 对象 {path}")


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8"))
    try:
        Path(tmp.name).replace(path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def _bindings_file(workspace_dir, project_id):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", project_id):
        raise ModelResolveError("无效的项目 ID")
    return safe_path(workspace_dir, "projects", project_id, "custom_bindings.json")


def load_custom_bindings(workspace_dir, project_id):
    return _read(_bindings_file(workspace_dir, project_id))


def _identity(record):
    return {k: unicodedata.normalize("NFKC", record.get(k) or "").strip().casefold() for k in IDENTITY}


def _key(identity, digest):
    return "custom-" + sha256_text(canonical_json([identity, digest, "v1"]))[:24]


def step_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _size(values):
    if (not isinstance(values, (list, tuple)) or len(values) != 3
            or not all(type(x) in (float, int) and math.isfinite(x) and x > 0 for x in values)):
        raise ModelResolveError("尺寸必须为三个有限正数 [L, W, H]，单位 mm")
    return list(values)


def _measure(result):
    bodies = result.get("bodies")
    if not bodies or not all(isinstance(b, dict) and b.get("closed") is True for b in bodies):
        raise ModelResolveError("STEP 为空或含非封闭体，拒绝入库")
    try:
        boxes = [b["bbox"] for b in bodies]
        for box in boxes:
            for lo, hi in zip(box["min"], box["max"], strict=True):
                if not (math.isfinite(lo) and math.isfinite(hi) and lo < hi):
                    raise ValueError
        bbox = {end: [fn(b[end][i] for b in boxes) for i in range(3)]
                for end, fn in (("min", min), ("max", max))}
    except (ValueError, TypeError, KeyError, IndexError) as exc:
        raise ModelResolveError("SolidCraft 返回的包围盒无效") from exc
    size = _size([hi - lo for lo, hi in zip(bbox["min"], bbox["max"])])
    return dict(bbox_mm=bbox, size_mm=size, body_count=len(bodies), closed=True)


_RECT = ("length_mm", "width_mm")
_PINS = dict(pin_count=0, pin_length_below_mm=3.0)


def _template(required, **defaults):
    params = {}
    for key in (*required, *defaults):
        spec = dict(type="number", required=key in required)
        if key in defaults:
            spec["default"] = defaults[key]
        if key in ("pin_count", "pins_per_row", "header_rows"):
            spec.update(type="integer", minimum=int(key == "pins_per_row"), maximum=2 if key == "header_rows" else 512)
        elif key == "port_direction":
            spec.update(type="string", choices=["+X", "-X", "+Y", "-Y"])
        elif key in ("standoff_z_mm", "top_component_height_mm", "pin_length_below_mm"):
            spec.update(minimum=0)
        else:
            spec.update(exclusiveMinimum=0)
        params[key] = spec
    return dict(params=params, defaults=defaults, required=list(required))


PARAMETRIC_TEMPLATES = {
    "box": _template((*_RECT, "height_mm"), standoff_z_mm=0.),
    "cylinder": _template(("diameter_mm", "height_mm"), standoff_z_mm=0.),
    "board_module": _template(_RECT, board_thickness_mm=1.6, standoff_z_mm=2.5, top_component_height_mm=1.5,
                              header_rows=2, pins_per_row=10, pitch_mm=2.54, row_spacing_mm="width_mm - 5.0",
                              pin_length_below_mm=3.),
    "connector_port": _template((*_RECT, "height_mm", "port_direction"), collar_length_mm=0.8, **_PINS),
    "switch_actuator": _template((*_RECT, "housing_height_mm", "actuator_length_mm",
                                  "actuator_width_mm", "actuator_height_mm"), standoff_z_mm=0., **_PINS),
}


def _parameters(template, params):
    if not isinstance(template, str) or template not in PARAMETRIC_TEMPLATES or not isinstance(params, dict):
        raise ModelResolveError("需要有效模板和参数对象")
    spec = PARAMETRIC_TEMPLATES[template]
    p = spec["defaults"] | params
    if p.keys() != spec["params"].keys():
        raise ModelResolveError(f"缺少或未知参数 {sorted(p.keys() ^ spec['params'].keys())}")
    for k, rule in spec["params"].items():
        if k == "row_spacing_mm" and k not in params:
            p[k] = p["width_mm"] - 5.
        v = p[k]
        if rule["type"] == "string":
            valid = v in rule["choices"]
        elif rule["type"] == "integer":
            valid = type(v) is int and rule["minimum"] <= v <= rule["maximum"]
        else:
            valid = (type(v) in (int, float) and math.isfinite(v)
                     and (v >= 0 if "minimum" in rule else v > 0 or k == "row_spacing_mm" and p["header_rows"] < 2))
        if not valid:
            raise ModelResolveError(f"无效参数 {k}={v!r}")
    return p


def _recipe(template, p):
    """Construct local solids and compute the nominal outer spans independently of CAD results."""
    commands = []

    def box(name, length, width, height, z, x=0., y=0.):
        commands.append(dict(command="solid.box", params=dict(length=length, width=width, height=height,
                             corner=[x-length/2, y-width/2, z], body_name=name)))

    z = p.get("standoff_z_mm", 0.)
    height = p.get("height_mm", 0.)
    if template == "cylinder":
        d = p["diameter_mm"]
        commands.append(dict(command="solid.cylinder", params=dict(diameter=d, height=height,
                             base=[0, 0, z], axis="Z", body_name="Body")))
        return dict(commands=commands), [d, d, height]
    length, width = p["length_mm"], p["width_mm"]
    span_x, span_y = length, width
    count = p.get("pin_count", 0)
    rows, pitch, spacing = 1, length / max(count, 1), 0.
    if template == "board_module":
        thickness, top = p["board_thickness_mm"], p["top_component_height_mm"]
        box("Board", length, width, thickness, z)
        if top:
            box("Components", length*.85, width*.8, top, z+thickness)
        height = thickness + top
        rows, count = p["header_rows"], p["pins_per_row"]
        pitch, spacing = p["pitch_mm"], p["row_spacing_mm"]
    elif template == "switch_actuator":
        h = p["housing_height_mm"]
        al, aw, ah = (p[f"actuator_{key}_mm"] for key in ("length", "width", "height"))
        box("Housing", length, width, h, z)
        box("Actuator", al, aw, ah, z+h)
        height, span_x, span_y = h+ah, max(length, al), max(width, aw)
    else:
        box("Body", length, width, height, z)
        if template == "connector_port":
            direction, collar = p["port_direction"], p["collar_length_mm"]
            sign = 1 if direction[0] == "+" else -1
            if direction[1] == "X":
                span_x += collar
                box("Collar", collar, .9*width, .8*height, .1*height, x=sign*span_x/2)
            else:
                span_y += collar
                box("Collar", .9*length, collar, .8*height, .1*height, y=sign*span_y/2)
    depth = p.get("pin_length_below_mm", 0.)
    if rows and count and z+depth > 0:
        size = min(.64, pitch*.6, width*.6, spacing*.6 if rows == 2 else .64)
        if (count-1)*pitch+size > length+1e-9 or (rows-1)*spacing+size > width+1e-9:
            raise ModelResolveError("排针超出板边，请核对针数、间距和板尺寸")
        for row in range(rows):
            for column in range(count):
                box(f"Pin{row*count+column+1}", size, size, z+depth, -depth,
                    (column-(count-1)/2)*pitch, (row-(rows-1)/2)*spacing)
        height += z+depth
    return dict(commands=commands), [span_x, span_y, height]


def create_parametric_custom_part(workspace_dir, solidcraft, *, template, params, manufacturer="",
                                  manufacturer_part="", supplier_part="", footprint="", label="", source_url="",
                                  source_note="", confirm_verified=False, project_id=None, instance_id=None):
    p = _parameters(template, params)
    script, nominal = _recipe(template, p)
    fields = dict(manufacturer=manufacturer, manufacturer_part=manufacturer_part,
                  supplier_part=supplier_part, footprint=footprint)
    if not all(isinstance(v, str) for v in (*fields.values(), label, source_url, source_note)):
        raise ModelResolveError("器件身份与来源须为文本")
    source_url, source_note = source_url.strip(), source_note.strip()
    project_file = None
    if project_id is not None or instance_id is not None:
        if not isinstance(project_id, str) or not isinstance(instance_id, str) or not instance_id:
            raise ModelResolveError("项目绑定须同时提供 project_id 和 instance_id")
        project_file = _bindings_file(workspace_dir, project_id)
        baseline = _read(safe_path(project_file.parent, "baseline.json"))
        if instance_id not in baseline.get("model_bindings", {}):
            raise ModelResolveError("未找到项目实例")
    return _store(workspace_dir, solidcraft, fields, project_file, instance_id,
                  label or manufacturer_part or supplier_part or template, source_url, source_note, nominal,
                  confirm_verified is True and bool(source_url or source_note), template=template, params=p, script=script)


def _compare(manifest, nominal):
    length, width, height = _size(nominal)
    measured = _size(manifest["size_mm"])
    matches = []
    targets = [(0, [length, width, height])]
    if "parametric_template" in manifest:
        if not (manifest.get("source_url") or manifest.get("source_note")):
            raise ModelResolveError("定制件校验需要来源说明或链接")
        _, expected = _recipe(manifest["parametric_template"], manifest["parametric_params"])
        if list(nominal) != expected:
            raise ModelResolveError("定制件仅接受模板名义包络")
    else:
        targets.append((90, [width, length, height]))
    for angle, target in targets:
        errors = [abs(x - y) for x, y in zip(measured, target)]
        matches.append((max(errors), angle, errors))
    error, angle, errors = min(matches)
    if error > TOL_MM + 1e-12:
        raise ModelResolveError(f"STEP 尺寸超差，实测 {measured} mm，名义 {nominal} mm，"
                                f"各轴偏差 {errors} mm，容差 {TOL_MM} mm")
    evidence = dict(nominal_size_mm=list(nominal), measured_size_mm=measured, xy_rotation_deg=angle,
                    errors_mm=errors, max_error_mm=error, tolerance_mm=TOL_MM, sha256=manifest["sha256"])
    if "parametric_template" in manifest:
        evidence.update({k: manifest[k] for k in ("parametric_template", "parametric_params", "closed",
                         "body_count", "bbox_mm", "source_url", "source_note", "sc_sha256", "tool")})
    return evidence


def _verify(manifest, nominal, note):
    evidence = _compare(manifest, nominal)
    manifest.update(status="verified", verified=True,
                    verification=dict(**evidence, confirmed=True, verified_at=utc_now(), note=note))


def verified_envelope(manifest):
    """Recompute the comparison, including Z, instead of trusting a status string."""
    try:
        evidence = manifest["verification"]
        expected = _compare(manifest, evidence["nominal_size_mm"])
        return (manifest["source_kind"] == "manufacturer_step" and manifest["status"] == "verified"
                and manifest["approximate"] is False and manifest["closed"] is True
                and manifest["body_count"] > 0 and evidence["confirmed"] is True
                and all(evidence.get(k) == v for k, v in expected.items()))
    except (KeyError, TypeError, ModelResolveError):
        return False


def read_custom_model(workspace_dir, key, *, check_file=True):
    base = _base(workspace_dir, key)
    m = _read(safe_path(base, "manifest.json"))
    files = {"step": "part.step"}
    if "parametric_template" in m:
        files.update(sc="part.sc", script="part.json")
    if (m.get("model_key") != key or m.get("source_kind") != "manufacturer_step"
            or m.get("model_version") != "v1" or m.get("files") != files
            or m.get("status") not in ("sourced_unverified", "verified")
            or m.get("approximate") is not False or m.get("verified") is not (m.get("status") == "verified")
            or _model_key(m) != key):
        raise ModelResolveError(f"自定义模型不存在或清单无效 {key}")
    if check_file:
        step = safe_path(base, "part.step")
        if not step.is_file() or step_digest(step) != m.get("sha256"):
            raise ModelResolveError(f"STEP 缺失或 SHA256 已变化 {key}，请重新绑定")
        if "sc" in files:
            sc = safe_path(base, files["sc"])
            if not sc.is_file() or step_digest(sc) != m.get("sc_sha256"):
                raise ModelResolveError(f"SolidCraft 文件缺失或 SHA256 已变化 {key}")
            script, nominal = _recipe(m["parametric_template"], m["parametric_params"])
            if _read(safe_path(base, files["script"])) != script or m.get("nominal_size_mm") != nominal:
                raise ModelResolveError(f"定制件脚本或名义包络不一致 {key}")
        measured = _measure(_read(safe_path(base, "part.eval.json")))
        if any(m.get(k) != v for k, v in measured.items()):
            raise ModelResolveError(f"STEP 实测记录不一致 {key}")
    if m["status"] == "verified" and not verified_envelope(m):
        raise ModelResolveError(f"STEP 校验证据无效 {key}")
    return m


def bind_custom_step(workspace_dir, solidcraft, *, step_path, manufacturer="", manufacturer_part="",
                     supplier_part="", footprint="", label="", source_url="", source_note="",
                     nominal_size_mm=None, confirm_verified=False, project_id=None, instance_id=None):
    src = Path(step_path).expanduser().resolve()
    if not src.is_file() or src.suffix.lower() not in (".stp", ".step"):
        raise ModelResolveError(f"请输入有效的 STEP 文件 {src}")
    if (src.is_relative_to(safe_path(workspace_dir, "cache", "models"))
            or src.is_relative_to(_root(workspace_dir)) and _read(src.with_name("manifest.json")).get("parametric_template")
            or src.stem.startswith("approx-") and src.parent.name == "parts"
            or src.name == "part.step" and _read(src.with_name("manifest.json")).get("approximate")):
        raise ModelResolveError("工作台参数化近似件不得作为厂家 STEP 重新入库")
    if (project_id is not None or instance_id is not None) and not (project_id and instance_id):
        raise ModelResolveError("项目绑定须同时提供 project_id 和 instance_id")
    project_file = _bindings_file(workspace_dir, project_id) if project_id else None
    fields = dict(manufacturer=manufacturer, manufacturer_part=manufacturer_part,
                  supplier_part=supplier_part, footprint=footprint)
    identity = _identity(fields)
    if not project_file and not identity["footprint"]:
        raise ModelResolveError("工作区绑定需要明确的 footprint")
    if nominal_size_mm is not None:
        _size(nominal_size_mm)
    return _store(workspace_dir, solidcraft, fields, project_file, instance_id, label or manufacturer_part
                  or supplier_part or src.stem, source_url, source_note, nominal_size_mm, confirm_verified, src=src)


def _model_key(m):
    digest = m.get("sha256")
    if "parametric_template" in m:
        digest = canonical_json([digest, m["parametric_template"], m.get("parametric_params"),
                                 m.get("source_url"), m.get("source_note"), m.get("sc_sha256")])
    return _key(_identity(m), digest)


def _store(workspace_dir, solidcraft, fields, project_file, instance_id, label, source_url, source_note,
           nominal_size_mm, confirm_verified, *, src=None, template=None, params=None, script=None):
    identity = _identity(fields)
    root = _root(workspace_dir)
    root.mkdir(parents=True, exist_ok=True)
    index_path = safe_path(root, "index.json")
    index = _read(index_path)
    with tempfile.TemporaryDirectory(dir=root) as temp:
        stage = Path(temp) / "v1"
        stage.mkdir()
        step = stage / "part.step"
        if src:
            shutil.copyfile(src, step)
        else:
            _write(stage / "part.json", script)
            solidcraft.run_script(Path("part.json"), cwd=stage, save=Path("part.sc"), outs=[Path("part.step")])
            if not all(p.is_file() and p.stat().st_size for p in (step, stage / "part.sc")):
                raise ModelResolveError("SolidCraft 未输出完整的 STEP 和 SC")
        digest = step_digest(step)
        try:
            ev = solidcraft.eval_path(step, stage / "part.eval.json")
        except (ToolError, OSError, ValueError) as exc:
            raise ModelResolveError(f"SolidCraft 无法测量 STEP，{exc}") from exc
        measurement = _measure(ev)
        _write(stage / "part.eval.json", ev)
        m = dict(schema_version="1.0", model_version="v1", family="custom_step", label=label,
                 source_kind="manufacturer_step", source=source_url or (str(src) if src else source_note or f"parametric:{template}"),
                 provenance=dict(file=str(src) if src else "part.json", source_url=source_url, source_note=source_note),
                 sha256=digest, status="sourced_unverified", verified=False, approximate=False,
                 files={"step": "part.step"}, params={"anchor": "step_origin", "sha256": digest},
                 generated_at=utc_now(), tool=dict(name="solidcraft-cli", version=solidcraft.version()),
                 **fields, **measurement)
        if template:
            if len(script["commands"]) != measurement["body_count"]:
                raise ModelResolveError("STEP 封闭体数量与模板不符")
            m.update(family=template, parametric_template=template, parametric_params=params,
                     source_note=source_note, source_url=source_url, nominal_size_mm=nominal_size_mm,
                     port_direction=params.get("port_direction", ""), sc_sha256=step_digest(stage / "part.sc"))
            m["files"].update(sc="part.sc", script="part.json")
            m["params"].update(params)
        key = m["model_key"] = _model_key(m)
        base = _base(workspace_dir, key)
        if base.exists():
            m = read_custom_model(workspace_dir, key)
            if any(m[k] != v for k, v in measurement.items()):
                raise ModelResolveError("相同 STEP 的新旧测量不一致，请检查 SolidCraft 版本")
        if confirm_verified is True:
            _verify(m, nominal_size_mm, source_note or source_url)
        if not base.exists():
            _write(stage / "manifest.json", m)
            base.parent.mkdir(parents=True, exist_ok=True)
            stage.rename(base)
        elif confirm_verified is True:
            _write(base / "manifest.json", m)
    if project_file or not identity["footprint"]:
        index.setdefault(key, None)
        _write(index_path, index)
        if project_file:
            _write(project_file, _read(project_file) | {instance_id: key})
    else:
        for old, match in index.items():
            if match == identity:
                index[old] = None
        index[key] = identity
        _write(index_path, index)
    return m


def verify_custom_model(workspace_dir, model_key, *, nominal_size_mm, confirm_verified=None, note=""):
    m = read_custom_model(workspace_dir, model_key)
    if confirm_verified is not True and (confirm_verified is not None or "parametric_template" in m):
        raise ModelResolveError("升级需要显式确认 confirm_verified=True")
    _verify(m, nominal_size_mm, note)
    _write(_base(workspace_dir, model_key) / "manifest.json", m)
    return m


def list_custom_models(workspace_dir):
    root = _root(workspace_dir)
    index = _read(safe_path(root, "index.json"))
    return [dict(read_custom_model(workspace_dir, k, check_file=False), workspace_bound=index[k] is not None)
            for k in sorted(index)]


def unbind_custom_model(workspace_dir, model_key, project_id=None, instance_id=None):
    """Remove a selector only. A project may still pin the same STEP."""
    _base(workspace_dir, model_key)
    if project_id is not None or instance_id is not None:
        if not (project_id and instance_id):
            raise ModelResolveError("解绑需要项目和实例 ID")
        path = _bindings_file(workspace_dir, project_id)
        bindings = _read(path)
        if bindings.get(instance_id) != model_key:
            return False
        del bindings[instance_id]
    else:
        path = safe_path(_root(workspace_dir), "index.json")
        bindings = _read(path)
        if not bindings.get(model_key):
            return False
        bindings[model_key] = None
    _write(path, bindings)
    return True


def forget_unbound_model(workspace_dir, key):
    read_custom_model(workspace_dir, key)
    path = safe_path(_root(workspace_dir), "index.json")
    index = _read(path)
    if index.get(key):
        raise ModelResolveError("请先解除工作区绑定")
    index.pop(key, None)
    _write(path, index)


def match_custom_model(workspace_dir, instance, project_custom_bindings):
    key = (project_custom_bindings or {}).get(instance.instance_id)
    if key:
        return read_custom_model(workspace_dir, key, check_file=False)
    fields = _identity(vars(instance))
    candidates = []
    index = _read(safe_path(_root(workspace_dir), "index.json"))
    for key, rule in index.items():
        if not rule or rule["footprint"] != fields["footprint"]:
            continue
        if rule["manufacturer"] and rule["manufacturer"] != fields["manufacturer"]:
            continue
        ids = [k for k in ("manufacturer_part", "supplier_part") if rule[k]]
        if "manufacturer_part" in ids and fields["manufacturer_part"] and fields["manufacturer_part"] != rule["manufacturer_part"]:
            continue
        if ids and not any(fields[k] == rule[k] for k in ids):
            continue
        score = (sum(fields[k] == rule[k] for k in ids), bool(rule["manufacturer"]))
        candidates.append((score, key))
    if not candidates:
        return None
    candidates.sort(reverse=True)
    if len(candidates) > 1 and candidates[0][0] == candidates[1][0]:
        raise ModelResolveError(f"{instance.refdes} 命中多个 STEP，请指定项目实例绑定")
    model = read_custom_model(workspace_dir, candidates[0][1], check_file=False)
    if _identity(model) != index[model["model_key"]]:
        raise ModelResolveError("自定义模型索引与模型身份不一致")
    return model
