"""Deterministic validation for generated Phase 1 models.

Important boundary: these checks validate self-consistency of the generated model with
the design snapshot and parametric recipes. They do NOT upgrade an approximate part to a
manufacturer-verified model. If every part is approx_unverified, the verified-dimension
check is `not_evaluated` and the overall result is `passed_with_warnings`.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from . import geometry
from .custom_models import verified_envelope
from .domain import Coverage, DesignSnapshot, ModelBinding, ValidationCheck, ValidationReport, utc_now

DIM_TOL_MM = 0.1
ROT_TOL_DEG = 0.5


def _check(id: str, category: str, name: str, status: str, **kw: Any) -> ValidationCheck:
    return ValidationCheck(id=id, category=category, name=name, status=status, **kw)  # type: ignore[arg-type]


def _board_body(eval_sc: dict[str, Any]) -> dict[str, Any] | None:
    for b in eval_sc.get("bodies", []):
        if b.get("name") == "Board":
            return b
    return None


def evaluate(
    *,
    project_id: str,
    snapshot: DesignSnapshot,
    bindings: dict[str, ModelBinding],
    manifests: dict[str, dict[str, Any]],
    coverage: Coverage,
    expected_placements: dict[str, dict[str, Any]],
    assembly_results: list[dict[str, Any]],
    eval_sc: dict[str, Any],
    eval_step: dict[str, Any],
    artifact_files: list[str],
    stage_dir: Path,
    tool_versions: dict[str, str],
    layer_selection: dict[str, bool] | None = None,
    has_board: bool | None = None,
    feature_tree_mode: str = "closed_solid",
) -> ValidationReport:
    checks: list[ValidationCheck] = []
    board = snapshot.board
    layers = dict(layer_selection or {})
    if has_board is None:
        has_board = layers.get("board", True)
    layers["board"] = has_board
    visible = {inst.instance_id for inst in snapshot.instances if inst.instance_id in manifests
               and all(layers.get(k, True) for k in geometry.classify_instance_layers(inst, manifests[inst.instance_id]))}
    expected_placements = {k: v for k, v in expected_placements.items() if k in visible}

    # --- coverage ------------------------------------------------------------
    checks.append(_check(
        "coverage.total", "coverage", "BOM 模型总覆盖（含自动近似）",
        "pass" if coverage.total_target_met else "fail",
        expected=coverage.total_target_pct, actual=coverage.total_coverage_pct, unit="%",
        tolerance=coverage.total_target_pct, details={"counts": coverage.counts, "denominator": coverage.denominator},
        measured_from="coverage report (normalized design snapshot × model bindings)",
        note="总覆盖 = (verified + sourced_unverified + approx_unverified) / 分母；95% 门槛仅按该口径。",
    ))
    verified_count = coverage.counts.get("verified", 0)
    checks.append(_check(
        "coverage.verified", "coverage", "已校验覆盖率（同时报告，不设硬门槛）",
        "pass" if verified_count == coverage.denominator and coverage.denominator > 0 else "warn",
        expected=None, actual=coverage.verified_coverage_pct, unit="%",
        details={"verified": verified_count, "denominator": coverage.denominator},
        measured_from="coverage report",
        note="自动近似件不计入已校验覆盖；已校验覆盖不足意味着外形尺寸仍需后续核对。",
    ))
    missing_count = coverage.counts.get("missing", 0)
    checks.append(_check(
        "coverage.missing", "coverage", "缺失模型实例数",
        "pass" if missing_count == 0 else "warn",
        expected=0, actual=missing_count, unit="个", measured_from="coverage report",
        note="缺失实例没有可用几何；非零时模型不完整，必须在缺失清单中处理后才可用于完整装配判断。",
    ))

    # --- board geometry (measured from SolidCraft eval of native .sc) --------
    b = _board_body(eval_sc)
    if not has_board:
        checks.append(_check("board.omitted", "board", "板体图层已关闭", "pass" if b is None else "fail",
                             expected=False, actual=b is not None, measured_from="SolidCraft eval model.sc"))
    elif b is None:
        checks.append(_check("board.present", "board", "板体 Board 存在", "fail", expected="Board", actual=None,
                             measured_from="SolidCraft eval model.sc", note="未在 eval 结果中找到名为 Board 的体"))
    else:
        bmin, bmax = b["bbox"]["min"], b["bbox"]["max"]
        actual_w = float(bmax[0]) - float(bmin[0])
        actual_h = float(bmax[1]) - float(bmin[1])
        actual_t = float(bmax[2]) - float(bmin[2])
        err_wh = max(abs(actual_w - board.width_mm), abs(actual_h - board.height_mm))
        checks.append(_check(
            "board.outline_dimensions", "board", "板外形长/宽", "pass" if err_wh <= DIM_TOL_MM else "fail",
            expected={"width_mm": board.width_mm, "height_mm": board.height_mm},
            actual={"width_mm": round(actual_w, 6), "height_mm": round(actual_h, 6)},
            error=round(err_wh, 6), tolerance=DIM_TOL_MM, unit="mm",
            measured_from="SolidCraft eval(model.sc) → Board body bbox",
            note=(f"板框由规范化圆角矩形轮廓生成（{board.width_mm:g}×{board.height_mm:g} mm，圆角 R{board.corner_radius_mm:g} mm）；长宽由 SolidCraft eval bbox 实测。"
                  if board.outline_kind == "rounded_rectangle" or board.corner_radius_mm > 0
                  else "板框由轴对齐矩形轮廓归一化得到。"),
        ))
        err_t = abs(actual_t - board.thickness_mm)
        checks.append(_check(
            "board.thickness", "board", "板厚", "pass" if err_t <= DIM_TOL_MM else "fail",
            expected=board.thickness_mm, actual=round(actual_t, 6), error=round(err_t, 6),
            tolerance=DIM_TOL_MM, unit="mm", measured_from="SolidCraft eval(model.sc) → Board body bbox Z span",
        ))
        expected_vol = geometry.expected_board_volume_mm3(board)
        actual_vol = float(b.get("volume_mm3") or 0.0)
        vol_tol = max(0.5, expected_vol * 0.002)
        vol_err = abs(actual_vol - expected_vol)
        checks.append(_check(
            "board.holes_volume", "board", "板体积一致性（含钻孔体积）",
            "pass" if vol_err <= vol_tol else "fail",
            expected=round(expected_vol, 4), actual=round(actual_vol, 4), error=round(vol_err, 4),
            tolerance=round(vol_tol, 4), unit="mm³", measured_from="SolidCraft eval(model.sc) → Board volume",
            note="用解析体积（板体积 − Σ孔体积）验证孔数与孔径被真实切除、板厚一致。孔心坐标由设计快照写入生成脚本，本轮未从 B-rep 独立测量孔心。",
            details={"holes": [{"x_mm": h.x_mm, "y_mm": h.y_mm, "diameter_mm": h.diameter_mm} for h in board.holes]},
        ))

    # --- placements: compare SolidCraft run results with deterministic transforms
    result_by_name = {r.get("name"): r for r in assembly_results if isinstance(r, dict)}
    expected_names = {e["object_name"] for e in expected_placements.values()}
    actual_names = set(result_by_name)
    names_ok = expected_names == actual_names and len(assembly_results) == len(visible) == len(expected_names)
    checks.append(_check(
        "assembly.object_names", "assembly", "组件对象名与数量",
        "pass" if names_ok else "fail",
        expected=sorted(expected_names), actual=sorted(actual_names),
        measured_from="SolidCraft run --results (file.insert_step)",
        note="稳定对象名用于重建对账；数字 component ID 不稳定，不用于校验。",
    ))
    pose_ok = set()
    for iid, exp in expected_placements.items():
        res = result_by_name.get(exp["object_name"])
        refdes = next((i.refdes for i in snapshot.instances if i.instance_id == iid), iid)
        if res is None or "transform" not in res:
            checks.append(_check(f"placement.{iid}", "placement", f"{refdes} 位姿（SolidCraft 对象变换）", "fail",
                                 expected=exp["matrix_3x4"], actual=None, measured_from="SolidCraft run --results",
                                 note="未找到该组件对象的变换结果"))
            continue
        try:
            rot_a, t_a = geometry.actual_transform_from_run_result(res["transform"])
            if not all(math.isfinite(v) for row in rot_a for v in row):
                raise ValueError("旋转矩阵含无效数值")
            rot_err = geometry.rotation_error_deg(exp["rotation"], rot_a)
            t_err = geometry.vector_distance(exp["translation"], t_a)
        except Exception as exc:
            checks.append(_check(f"placement.{iid}", "placement", f"{refdes} 位姿（SolidCraft 对象变换）", "fail",
                                 expected=exp["matrix_3x4"], actual=res.get("transform"), measured_from="SolidCraft run --results",
                                 note=f"变换解析失败：{exc}"))
            continue
        status = "pass" if t_err <= DIM_TOL_MM + 1e-12 and rot_err <= ROT_TOL_DEG + 1e-12 else "fail"
        if status == "pass":
            pose_ok.add(iid)
        checks.append(_check(
            f"placement.{iid}", "placement", f"{refdes} 位姿（SolidCraft 对象变换）", status,
            expected=exp["matrix_3x4"], actual=res["transform"],
            error=round(t_err, 6), tolerance=DIM_TOL_MM, unit="mm",
            measured_from="SolidCraft run --results vs design snapshot + placement math",
            note=("位姿按设计值叠加临时手动覆盖校验。" if exp.get("manual_override")
                  else "位姿按设计快照校验。"),
            details={"translation_error_mm": round(t_err, 6), "rotation_error_deg": round(rot_err, 6),
                     "rotation_tolerance_deg": ROT_TOL_DEG, "expected_translation_mm": exp["translation"]},
        ))

    # --- SolidCraft bodies & exported STEP re-import --------------------------
    sc_bodies = eval_sc.get("bodies", [])
    sc_closed = bool(sc_bodies) and all(bool(x.get("closed")) for x in sc_bodies)
    expected_count = int(has_board) + sum(int(manifests[iid].get("body_count", 0)) for iid in visible)
    checks.append(_check(
        "assembly.closed_and_count", "assembly", "原生模型体数与封闭性",
        "pass" if sc_closed and len(sc_bodies) == expected_count else "fail",
        expected={"bodies": expected_count, "all_closed": True},
        actual={"bodies": len(sc_bodies), "all_closed": sc_closed},
        measured_from="SolidCraft eval(model.sc)",
        note="验证板体 + 各器件模型体全部为封闭实体，且数量与生成计划一致。",
    ))
    step_bodies = eval_step.get("bodies", [])
    step_ok = bool(step_bodies) and all(bool(x.get("closed")) for x in step_bodies) and len(step_bodies) == len(sc_bodies)
    checks.append(_check(
        "artifact.step_reimport", "artifact", "STEP 导出可重新读回且体数/封闭性一致",
        "pass" if step_ok else "fail",
        expected={"bodies": len(sc_bodies), "all_closed": True},
        actual={"bodies": len(step_bodies), "all_closed": bool(step_bodies) and all(bool(x.get("closed")) for x in step_bodies)},
        measured_from="SolidCraft eval(exported pcba.step)",
    ))
    missing_files = [rel for rel in artifact_files if not (stage_dir / rel).is_file() or (stage_dir / rel).stat().st_size == 0]
    checks.append(_check(
        "artifact.files", "artifact", "交付物文件存在且非空",
        "pass" if not missing_files else "fail",
        expected=artifact_files, actual=missing_files, measured_from="staging filesystem",
        note="检查原生 .sc、STEP、STL、渲染图；不把空文件当作成功交付。",
    ))

    # Only assembled, verified STEP instances can contribute to this gate.
    if verified_count == 0:
        checks.append(_check(
            "model.verified_dimensions", "model", "厂家已校验模型关键尺寸/朝向（0.1 mm / 0.5°）",
            "not_evaluated", expected="至少 1 个已校验模型后对照厂家数据进行", actual=None,
            measured_from="—", note="当前没有 verified 模型；自动近似件按规则不作为关键尺寸/朝向门槛的通过依据。",
        ))
    verified = {iid for iid, b in bindings.items() if b.status == "verified"}
    checked = sorted(visible & verified)
    failures = [iid for iid in checked if iid not in pose_ok or not verified_envelope(manifests[iid])
                or bindings[iid].model_key != manifests[iid].get("model_key")]
    status = "not_evaluated"
    if verified_count:
        status = "fail" if failures or len(verified) != verified_count or verified - manifests.keys() else "pass"
        if not checked and status == "pass":
            status = "warn"
    checks.append(_check(
        "verified.dimensions_and_orientation", "model", "已装配 verified 实例包络与位姿", status,
        expected={"envelope_mm": DIM_TOL_MM, "translation_mm": DIM_TOL_MM, "rotation_deg": ROT_TOL_DEG},
        actual={"checked": len(checked), "failed": failures},
        details={"omitted": sorted(verified - visible),
                 "evidence": {iid: manifests[iid].get("verification") for iid in checked}},
        measured_from="SolidCraft STEP eval + file.insert_step transform",
        note="仅计可见 verified 件，排除 approx_unverified 和 sourced_unverified。"
             + ("本次未装配已校验件，无实测位姿。" if not checked else ""),
    ))

    failed = sum(1 for c in checks if c.status == "fail")
    warnings = sum(1 for c in checks if c.status in ("warn", "not_evaluated"))
    passed = sum(1 for c in checks if c.status == "pass")
    overall = "failed" if failed else ("passed_with_warnings" if warnings else "passed")
    return ValidationReport(
        schema_version="1.0",
        generated_at=utc_now(),
        project_id=project_id,
        revision_id=snapshot.revision_id,
        overall=overall,  # type: ignore[arg-type]
        checks=checks,
        summary={"total": len(checks), "passed": passed, "failed": failed, "warnings": warnings},
        tool_versions=tool_versions,
        layer_selection=layers, has_board=has_board, feature_tree_mode=feature_tree_mode,
    )


def write_validation_reports(out_dir: Path, report: ValidationReport) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "validation.json").write_text(json.dumps(report.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    icon = {"pass": "PASS", "fail": "FAIL", "warn": "WARN", "not_evaluated": "N/A"}
    lines = [
        "# 模型校验报告", "",
        f"- 生成时间：{report.generated_at}",
        f"- 项目：`{report.project_id}`；修订：`{report.revision_id}`",
        f"- **总体结果：{report.overall}**（通过 {report.summary['passed']}，失败 {report.summary['failed']}，警告/未评估 {report.summary['warnings']}，共 {report.summary['total']} 项）",
        f"- 工具版本：{', '.join(f'{k} {v}' for k, v in report.tool_versions.items())}",
        f"- 特征树模式 `{report.feature_tree_mode}`，图层 `{json.dumps(report.layer_selection)}`",
        "- BOM 覆盖统计全设计的模型可用性。装配和位姿检查仅计可见实体。二维丝印不参与校验。",
        "", "## 校验项目", "",
        "| 检查项 | 类别 | 结果 | 期望 | 实测 | 误差 / 容差 | 说明 |",
        "|---|---|---|---|---|---|---|",
    ]
    for c in report.checks:
        exp = _short(c.expected)
        act = _short(c.actual)
        if c.error is not None and c.tolerance is not None:
            err = f"{c.error} / {c.tolerance} {c.unit}"
        elif c.error is not None:
            err = f"{c.error} {c.unit}".strip()
        else:
            err = "—"
        lines.append(f"| {c.name} | {c.category} | {icon.get(c.status, c.status)} | {exp} | {act} | {err} | {c.note} |")
    lines += [
        "", "## 结论说明", "",
        "- `PASS` 仅表示该项自洽性/结构校验通过；`passed_with_warnings` 表示几何自洽，但仍有未校验模型或未评估项，不能视为厂家精度已验证。",
        "- 自动近似模型（`approx_unverified`）单独列出，不作为关键尺寸 ±0.1 mm 或朝向 ±0.5° 门槛的通过依据。",
        ("- 板体尺寸、厚度和孔体积由 SolidCraft 读回实测。" if report.has_board else "- 板体已关闭，未测量板体。"),
        "", "## 各项详情（JSON）", "", "```json",
        json.dumps([c.__dict__ for c in report.checks], ensure_ascii=False, indent=2), "```", "",
    ]
    (out_dir / "validation.md").write_text("\n".join(lines), encoding="utf-8")


def _short(v: Any, limit: int = 120) -> str:
    if v is None:
        return "—"
    s = json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v
    s = s.replace("|", "\\|").replace("\n", " ")
    return s if len(s) <= limit else s[: limit - 1] + "…"
