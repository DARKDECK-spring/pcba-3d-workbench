"""L0 adapter: 嘉立创EDA专业版 (EasyEDA Pro) real project collection.

Two layers:
- CLI/session plumbing: start a headless editor session, open a project/PCB by UUID,
  invoke the read-only collector script (`easyeda_pro_collect.js`), close the session.
- Normalisation: convert the raw collector JSON (mil coordinates, EDA component objects)
  into a workbench DesignSnapshot (mm, board-centre origin, layered instances).

Phase 2 first slice supports a single axis-aligned rounded/plain rectangle outline
(the shape used by PCB3) and optional Excellon mounting-hole extraction. Other outline
types fail explicitly rather than being guessed. The user's interactive editor session
must not be used for headless collection; use a dedicated project test copy.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from ..domain import Board, DesignSnapshot, Hole, Instance, canonical_json
from .exchange_package import parse_excellon
from ..errors import InputError, ToolError

MIL_TO_MM = 0.0254
COLLECTOR_JS = Path(__file__).resolve().with_name("easyeda_pro_collect.js")
BIG_HOLE_MIN_MM = 2.5  # mounting/board-level holes heuristic for the optional drill file


def discover_lceda_pro(explicit: str | Path | None = None) -> Path:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    env = os.environ.get("PCBA_WORKBENCH_LCEDA_PRO")
    if env:
        candidates.append(Path(env).expanduser())
    which = shutil.which("lceda-pro") or shutil.which("lceda-pro.exe")
    if which:
        candidates.append(Path(which))
    candidates.extend(
        [
            Path(r"D:\WORK\Electric\嘉立创专业版\lceda-pro\lceda-pro.exe"),
            Path(r"C:\Program Files\嘉立创EDA专业版\lceda-pro.exe"),
        ]
    )
    for c in candidates:
        if c.is_file():
            return c.resolve()
    raise ToolError("未找到嘉立创EDA专业版（lceda-pro.exe）。请通过 PCBA_WORKBENCH_LCEDA_PRO 或 --lceda-pro 指定路径。")


def _parse_cli_json(stdout: str, stderr: str, action: str) -> Any:
    text = stdout.strip()
    if not text:
        raise ToolError(f"嘉立创EDA CLI 无输出（{action}）：{stderr.strip()[:1000]}")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ToolError(f"嘉立创EDA CLI 输出不是 JSON（{action}）：{text[:500]}") from exc
    if not data.get("ok"):
        err = data.get("error", {})
        raise ToolError(f"嘉立创EDA CLI 失败（{action}）：{err.get('code', '')} {err.get('message', '')}")
    return data.get("value")


def _run_cli(exe: Path, args: list[str], timeout_s: int = 90) -> Any:
    # On this Windows build, the Electron CLI is most reliable via PowerShell Start-Process with
    # file redirection (the method validated in Phase 0). Direct Python pipe capture could block
    # on inherited stdout handles, and a Python-side timeout kill risked disturbing the running
    # desktop editor. This helper only waits on the CLI process it starts; arguments are passed
    # through environment variables as JSON to avoid quoting problems.
    ps_script = r'''
$ErrorActionPreference = 'Stop'
$exe = $env:PCBA_WB_EDA_EXE
$outFile = $env:PCBA_WB_EDA_OUT
$errFile = $env:PCBA_WB_EDA_ERR
$argList = [string[]]($env:PCBA_WB_EDA_ARGS | ConvertFrom-Json)
$timeoutMs = [int]$env:PCBA_WB_EDA_TIMEOUT_MS
$p = Start-Process -FilePath $exe -ArgumentList $argList -WorkingDirectory (Split-Path -Parent $exe) -RedirectStandardOutput $outFile -RedirectStandardError $errFile -PassThru -WindowStyle Hidden
if (-not $p.WaitForExit($timeoutMs)) { try { Stop-Process -Id $p.Id -Force } catch {}; exit 124 }
exit $p.ExitCode
'''
    with tempfile.TemporaryDirectory(prefix="pcba_wb_eda_cli_") as td:
        out_file = Path(td) / "stdout.txt"
        err_file = Path(td) / "stderr.txt"
        env = dict(os.environ)
        env.update({
            "PCBA_WB_EDA_EXE": str(exe),
            "PCBA_WB_EDA_OUT": str(out_file),
            "PCBA_WB_EDA_ERR": str(err_file),
            "PCBA_WB_EDA_ARGS": json.dumps(args, ensure_ascii=False),
            "PCBA_WB_EDA_TIMEOUT_MS": str(int(timeout_s * 1000)),
        })
        try:
            helper = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_script],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout_s + 25, env=env,
            )
        except FileNotFoundError as exc:
            raise ToolError(f"无法启动 PowerShell 来调用嘉立创EDA CLI：{exc}") from exc
        except subprocess.TimeoutExpired as exc:
            raise ToolError(f"嘉立创EDA CLI 超时（{timeout_s}s）：{' '.join(args[:4])}") from exc
        stdout = out_file.read_text(encoding="utf-8", errors="replace") if out_file.is_file() else ""
        stderr = err_file.read_text(encoding="utf-8", errors="replace") if err_file.is_file() else ""
    if helper.returncode == 124:
        raise ToolError(f"嘉立创EDA CLI 超时（{timeout_s}s）：{' '.join(args[:4])}")
    if helper.returncode != 0:
        detail = (stderr or stdout or "").strip()
        raise ToolError(f"嘉立创EDA CLI 退出码 {helper.returncode}（{' '.join(args[:4])}）：{detail[:1200]}")
    return _parse_cli_json(stdout, stderr, " ".join(args[:2]))


def open_headless_session(exe: Path, timeout_s: int = 90) -> str:
    val = _run_cli(exe, ["open", "--headless", "true"], timeout_s=timeout_s)
    sid = (val or {}).get("sessionId")
    if not sid:
        raise ToolError(f"无法启动嘉立创EDA无头会话：{val}")
    return str(sid)


def close_session(exe: Path, session_id: str) -> None:
    try:
        _run_cli(exe, ["session", "close", "--session", session_id, "--destroy"], timeout_s=30)
    except ToolError:
        pass


def _invoke_code(exe: Path, session_id: str, code: str, timeout_ms: int = 120000) -> Any:
    with tempfile.TemporaryDirectory(prefix="pcba_wb_eda_") as td:
        cf = Path(td) / "collect.js"
        cf.write_text(code, encoding="utf-8")
        return _invoke_file(exe, session_id, cf, timeout_ms)


def _invoke_file(exe: Path, session_id: str, code_file: Path, timeout_ms: int = 120000) -> Any:
    # Copy the code file to a no-space temp path because Start-Process receives a flat argument list.
    with tempfile.TemporaryDirectory(prefix="pcba_wb_eda_js_") as td:
        temp_code = Path(td) / "code.js"
        shutil.copyfile(code_file, temp_code)
        return _run_cli(
            exe, ["invoke", "--session", session_id, "--code-file", str(temp_code), "--timeout", str(timeout_ms)],
            timeout_s=max(30, int(timeout_ms / 1000) + 20),
        )


def bootstrap_project_pcb(exe: Path, session_id: str, project_uuid: str, pcb_uuid: str) -> dict[str, Any]:
    """Open a project by UUID (dedicated test copy) and activate the requested PCB document."""
    code = "\n".join([
        "const out = {};",
        f"out.open = await eda.dmt_Project.openProject({json.dumps(project_uuid)});",
        "await new Promise((r) => setTimeout(r, 2500));",
        "const p = await eda.dmt_Project.getCurrentProjectInfo();",
        "out.project = p ? { uuid: p.uuid, friendlyName: p.friendlyName, name: p.name } : p;",
        "const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();",
        f"const target = (pcbs || []).find((x) => x.uuid === {json.dumps(pcb_uuid)});",
        "out.foundPcb = target || null;",
        "if (target) { out.tab = await eda.dmt_EditorControl.openDocument(target.uuid); await new Promise((r) => setTimeout(r, 1800)); out.currentPcb = await eda.dmt_Pcb.getCurrentPcbInfo(); }",
        "return out;",
    ])
    return _invoke_code(exe, session_id, code, timeout_ms=90000)


def collect_raw_from_session(exe: Path, session_id: str, timeout_s: int = 120) -> dict[str, Any]:
    val = _invoke_file(exe, session_id, COLLECTOR_JS, timeout_ms=timeout_s * 1000)
    if not isinstance(val, dict):
        raise ToolError(f"EDA 采集结果格式异常：{type(val).__name__}")
    return val


def collect_project(project_uuid: str, pcb_uuid: str, exe: str | Path | None = None) -> dict[str, Any]:
    """Open a fresh headless session, collect raw PCB data from a project, close the session."""
    exe_path = discover_lceda_pro(exe)
    sid: str | None = None
    try:
        sid = open_headless_session(exe_path)
        boot = bootstrap_project_pcb(exe_path, sid, project_uuid, pcb_uuid)
        if not boot.get("open") or not boot.get("foundPcb") or not boot.get("currentPcb"):
            raise ToolError(f"无法在专用无头会话中打开项目/PCB：{json.dumps(boot, ensure_ascii=False)[:1200]}")
        raw = collect_raw_from_session(exe_path, sid)
        raw["_session"] = {"id": sid, "headless": True, "bootstrap": {"opened": boot.get("open"), "currentPcb": boot.get("currentPcb")}}
        return raw
    finally:
        if sid:
            close_session(exe_path, sid)


def _unit_factor(unit: str) -> float:
    u = (unit or "").strip().lower()
    if u in ("mil", "mils"):
        return MIL_TO_MM
    if u in ("mm", "millimeter", "millimetre"):
        return 1.0
    raise InputError(f"不支持的叠层单位：{unit!r}")


def normalize_raw(raw: dict[str, Any], drill_file: str | Path | None = None, source_label: str = "EasyEDA Pro 4.1.100 API snapshot") -> DesignSnapshot:
    """Normalise a raw EDA collection to a DesignSnapshot (Phase 2 first slice)."""
    errors = [k for k, v in raw.items() if isinstance(v, dict) and v.get("error")]
    if errors:
        raise InputError(f"EDA 采集字段报错：{', '.join(errors)}（{raw[errors[0]].get('error')}）")
    pcb = raw.get("currentPcb")
    project = raw.get("currentProject")
    if not pcb or not isinstance(pcb, dict) or not project:
        raise InputError("EDA 采集快照缺少 currentProject/currentPcb；请确认已在会话中打开目标 PCB 文档")
    stackup = raw.get("stackup") or {}
    factor = _unit_factor(str(stackup.get("unit", "mil")))
    thickness = float(stackup.get("totalThickness", 0)) * factor
    if thickness <= 0:
        raise InputError("EDA 叠层 totalThickness 无效")

    # Board outline: Phase 2 first slice supports one axis-aligned rounded/plain rectangle from the board outline layer.
    polys = raw.get("outlinePolylines") or []
    lines = raw.get("outlineLines") or []
    arcs = raw.get("outlineArcs") or []
    if not isinstance(polys, list) or len(polys) != 1 or lines or arcs:
        raise InputError("当前适配器仅支持板框层为单条矩形/圆角矩形折线（outlinePolylines=1，且无额外直线/圆弧）；其他轮廓需扩展适配器，不能猜测")
    src = polys[0].get("source")
    if not isinstance(src, list) or len(src) < 7 or src[0] != "R":
        raise InputError(f"暂不支持此类板框 polyline 源：{src!r}（仅支持矩形模式 ['R',x,y,w,h,rot,radius]）")
    x0, y0, w, h, rot, radius = [float(v) for v in src[1:7]]
    if abs(rot) > 1e-9:
        raise InputError(f"暂不支持旋转的矩形板框（rotation={rot}）")
    w_mm, h_mm, r_mm = w * factor, h * factor, radius * factor
    # EasyEDA Pro 4.1.100 empirical convention (verified on PCB3):
    # - outline polyline source ["R", x, y, w, h, ...] occupies physical Y range [-(y+h), -y]
    #   while component/drill/mounting-hole coordinates use the physical frame (negative Y here).
    # - Example: R,0,0,80,80 -> physical bbox x in [0,80], y in [-80,0], centre (40,-40) mm.
    #   Component CN1 at PnP (14.351,-8.128) then becomes (-25.649,+31.872) relative to the board centre.
    # This mapping is treated as an adapter-calibrated convention; revisit with more real boards/versions.
    phys_x0 = x0 * factor
    phys_y0 = -(y0 * factor + h_mm)
    cx = phys_x0 + w_mm / 2.0
    cy = phys_y0 + h_mm / 2.0
    outline_kind = "rounded_rectangle" if r_mm > 1e-9 else "rectangle"
    if r_mm < 0 or r_mm >= min(w_mm, h_mm) / 2.0 + 1e-9:
        raise InputError("圆角半径无效（需 0 ≤ r < 短边/2）")

    # Components
    raw_comps = raw.get("components")
    if not isinstance(raw_comps, list):
        raise InputError("EDA 采集缺少 components 列表")
    warnings: list[str] = []
    excluded: list[dict[str, str]] = []
    instances: list[Instance] = []
    seen_ids: set[str] = set()
    for c in raw_comps:
        ref = str(c.get("designator") or "").strip()
        if not ref:
            warnings.append("发现缺少位号的器件，已跳过")
            continue
        if c.get("addIntoBom") is False:
            excluded.append({"refdes": ref, "reason": "not_in_bom"})
            continue
        layer = c.get("layer")
        if layer not in (1, 2):
            raise InputError(f"器件 {ref} 的层字段无法识别：{layer!r}")
        side = "top" if layer == 1 else "bottom"
        for field in ("x", "y", "rotation"):
            if isinstance(c.get(field), dict) or c.get(field) is None:
                raise InputError(f"器件 {ref} 缺少有效字段 {field}: {c.get(field)!r}")
        # x/y from EDA API are mil in our verified 4.1.100 session. PnP mm = mil * 0.0254.
        x_mm = float(c["x"]) * MIL_TO_MM - cx
        y_mm = float(c["y"]) * MIL_TO_MM - cy
        fp = c.get("footprint") or {}
        footprint = fp.get("name", "") if isinstance(fp, dict) else str(fp)
        manufacturer_part = c.get("manufacturerId") or ""
        supplier_part = c.get("supplierId") or ""
        if isinstance(manufacturer_part, dict):
            manufacturer_part = ""
        if isinstance(supplier_part, dict):
            supplier_part = ""
        manufacturer_part = str(manufacturer_part).strip()
        supplier_part = str(supplier_part).strip()
        uid = str(c.get("uniqueId") or "").strip()
        designator = ref
        base_id = uid if uid and uid not in seen_ids else designator
        instance_id = base_id
        n = 2
        while instance_id in seen_ids:
            instance_id = f"{base_id}_{n}"
            n += 1
        seen_ids.add(instance_id)
        other = c.get("otherProperty") or {}
        if not manufacturer_part and not supplier_part:
            warnings.append(f"器件 {ref}（{footprint}）缺少厂家型号与供应商料号，身份不完整")
        elif not manufacturer_part:
            warnings.append(f"器件 {ref}（{footprint}）缺 manufacturerId，仅有供应商料号 {supplier_part}")
        if not c.get("model3D"):
            warnings.append(f"器件 {ref} 无 3D 模型元数据（后续需要缺模型近似）")
        instances.append(Instance(
            instance_id=instance_id, refdes=designator, side=side,
            x_mm=round(x_mm, 6), y_mm=round(y_mm, 6), rotation_deg=float(c["rotation"]),
            footprint=str(footprint), supplier_part=supplier_part, manufacturer_part=manufacturer_part,
            manufacturer=str(c.get("manufacturer") or ""), value=str(other.get("Value") or ""),
            identity_complete=bool(manufacturer_part or supplier_part),
        ))
    if not instances:
        raise InputError("EDA 采集中没有可建模器件实例")

    # Optional board-level holes from a drill file (heuristic: only holes >= 2.5 mm are treated as board mounting holes).
    holes: list[Hole] = []
    if drill_file:
        try:
            raw_holes = parse_excellon(Path(drill_file), ignore_slots=True)
        except Exception as exc:
            raise InputError(f"钻孔文件解析失败：{exc}") from exc
        chosen = [h for h in raw_holes if float(h["diameter_mm"]) >= BIG_HOLE_MIN_MM]
        for raw_hole in chosen:
            holes.append(Hole(x_mm=round(float(raw_hole["x_raw_mm"]) - cx, 6), y_mm=round(float(raw_hole["y_raw_mm"]) - cy, 6), diameter_mm=float(raw_hole["diameter_mm"]), tool=str(raw_hole.get("tool", ""))))
        if len(chosen) < len(raw_holes):
            warnings.append(f"钻孔文件共 {len(raw_holes)} 孔；仅将 ≥{BIG_HOLE_MIN_MM} mm 的 {len(chosen)} 个孔作为板级安装孔建模（其余为元件孔/过孔，待后续处理）")
    else:
        warnings.append("未提供钻孔文件：板级安装孔列表为空（Phase 2 首片适配器暂未从 EDA 图元直接提取孔）")

    raw_for_hash = {k: v for k, v in raw.items() if k not in ("capturedAt", "_session")}
    fingerprint = hashlib.sha256(canonical_json(raw_for_hash).encode("utf-8")).hexdigest()
    snapshot = DesignSnapshot(
        schema_version="1.0", source_adapter="easyeda_pro", source_name=str(project.get("friendlyName") or "easyeda-pro"),
        source_fingerprint=fingerprint, created_at="", board=Board(
            width_mm=round(w_mm, 6), height_mm=round(h_mm, 6), thickness_mm=round(thickness, 6), holes=holes,
            outline_kind=outline_kind, corner_radius_mm=round(r_mm, 6),
            source_bbox_min=[round(phys_x0, 6), round(phys_y0, 6)],
            source_bbox_max=[round(phys_x0 + w_mm, 6), round(phys_y0 + h_mm, 6)], source_outline_closed=True,
        ),
        instances=instances, excluded_instances=excluded, warnings=warnings,
        bom_without_placement=[], placement_without_bom=[],
        revision_kind="easyeda_pro_api_snapshot",
    ).finalize_revision()
    return snapshot
