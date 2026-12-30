"""Coverage and missing/unvalidated report generation (Phase 1)."""
from __future__ import annotations

import csv
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .domain import Coverage, DesignSnapshot, ModelBinding, STATUS_ORDER, utc_now

COVERAGE_COLUMNS = [
    "instance_id", "refdes", "footprint", "manufacturer_part", "supplier_part", "status",
    "model_key", "family", "label", "source_kind", "source", "cache_hit", "reason",
]


def build_coverage(snapshot: DesignSnapshot, bindings: dict[str, ModelBinding]) -> Coverage:
    counts = {s: 0 for s in STATUS_ORDER}
    rows: list[dict[str, Any]] = []
    for inst in snapshot.instances:
        b = bindings.get(inst.instance_id)
        status = b.status if b else "missing"
        counts[status] = counts.get(status, 0) + 1
        rows.append({
            "instance_id": inst.instance_id,
            "refdes": inst.refdes,
            "footprint": inst.footprint,
            "manufacturer_part": inst.manufacturer_part,
            "supplier_part": inst.supplier_part,
            "status": status,
            "model_key": b.model_key if b else "",
            "family": b.family if b else "",
            "label": b.label if b else "",
            "source_kind": b.source_kind if b else "",
            "source": b.source if b else "",
            "cache_hit": b.cache_hit if b else False,
            "reason": b.reason if b else "未解析",
        })
    denominator = len(snapshot.instances)
    total_covered = counts["verified"] + counts["sourced_unverified"] + counts["approx_unverified"]
    total_pct = round(100.0 * total_covered / denominator, 4) if denominator else 0.0
    verified_pct = round(100.0 * counts["verified"] / denominator, 4) if denominator else 0.0
    return Coverage(
        generated_at=utc_now(),
        denominator=denominator,
        counts=counts,
        total_covered=total_covered,
        total_coverage_pct=total_pct,
        verified_coverage_pct=verified_pct,
        total_target_pct=95.0,
        total_target_met=bool(denominator) and total_pct >= 95.0,
        verified_note="已校验覆盖按同一分母同时报告，不设 95% 硬门槛；自动近似件单独列出，不作为关键尺寸/朝向门槛的通过依据。",
        excluded_from_denominator=list(snapshot.excluded_instances),
        bom_without_placement=list(snapshot.bom_without_placement),
        placement_without_bom=list(snapshot.placement_without_bom),
        instances=rows,
    )


def write_coverage_reports(out_dir: Path, coverage: Coverage) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    data = asdict(coverage)
    (out_dir / "coverage.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    with (out_dir / "coverage.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=COVERAGE_COLUMNS)
        writer.writeheader()
        for row in coverage.instances:
            writer.writerow({k: row.get(k, "") for k in COVERAGE_COLUMNS})
    c = coverage.counts
    lines = [
        "# BOM 模型覆盖率报告",
        "",
        f"- 生成时间：{coverage.generated_at}",
        f"- 器件实例分母（应建模）：**{coverage.denominator}**",
        f"- **总覆盖（含自动近似）：{coverage.total_covered} / {coverage.denominator} = {coverage.total_coverage_pct:.2f}%**（目标 ≥ {coverage.total_target_pct:g}%：{'达标' if coverage.total_target_met else '未达标'}）",
        f"- **已校验覆盖：{c['verified']} / {coverage.denominator} = {coverage.verified_coverage_pct:.2f}%**（同时报告，不设 95% 硬门槛）",
        f"- 状态分布：已校验 {c['verified']}；有来源待校验 {c['sourced_unverified']}；自动近似待校验 {c['approx_unverified']}；缺失 {c['missing']}",
        "",
        f"> {coverage.verified_note}",
        "",
        "## 逐实例追溯",
        "",
        "| 位号 | 封装 | 状态 | 模型键 | 来源 / 方式 | 缓存命中 |",
        "|---|---|---|---|---|---|",
    ]
    for r in coverage.instances:
        lines.append(f"| {r['refdes']} | {r['footprint']} | {r['status']} | `{r['model_key'] or '—'}` | {r['source_kind'] or '—'} / {r['source'] or '—'} | {'是' if r['cache_hit'] else '否'} |")
    lines += ["", "## 分母口径", "",
              "- 分母 = 设计中实际参与装配、需要呈现外形的器件实例。",
              "- 不计入分母：DNP/不贴装、非器件元素（TP 测试点、FID 基准点、MH 安装孔等）、未装配纯机械件。",
              "- 已放置但 BOM 无记录/无法确认型号身份的实例仍计入分母，并列入身份不完整/缺失。"]
    if coverage.excluded_from_denominator:
        lines += ["", "### 未计入分母的实例", ""]
        for e in coverage.excluded_from_denominator:
            lines.append(f"- `{e.get('refdes', '?')}`：{e.get('reason', '')}")
    if coverage.bom_without_placement:
        lines += ["", "### BOM 有记录但无 PCB 放置（未计入分母）", ""] + [f"- `{r}`" for r in coverage.bom_without_placement]
    if coverage.placement_without_bom:
        lines += ["", "### 仅坐标有记录、BOM 无对应位号", ""] + [f"- `{r}`" for r in coverage.placement_without_bom]
    (out_dir / "coverage.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_missing_unvalidated_reports(out_dir: Path, snapshot: DesignSnapshot, bindings: dict[str, ModelBinding]) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    unvalidated: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    identity_incomplete: list[dict[str, Any]] = []
    for inst in snapshot.instances:
        b = bindings[inst.instance_id]
        if b.status in ("sourced_unverified", "approx_unverified"):
            unvalidated.append({
                "instance_id": inst.instance_id, "refdes": inst.refdes, "status": b.status,
                "model_key": b.model_key, "label": b.label, "family": b.family,
                "reason": b.reason, "source": b.source, "footprint": inst.footprint,
                "manufacturer_part": inst.manufacturer_part,
            })
        elif b.status == "missing":
            missing.append({"instance_id": inst.instance_id, "refdes": inst.refdes, "reason": b.reason, "footprint": inst.footprint})
        if not inst.identity_complete:
            identity_incomplete.append({"instance_id": inst.instance_id, "refdes": inst.refdes})
    data = {
        "schema_version": "1.0",
        "generated_at": utc_now(),
        "revision_id": snapshot.revision_id,
        "counts": {
            "unvalidated": len(unvalidated),
            "approx_unverified": sum(1 for x in unvalidated if x["status"] == "approx_unverified"),
            "sourced_unverified": sum(1 for x in unvalidated if x["status"] == "sourced_unverified"),
            "missing": len(missing),
            "identity_incomplete": len(identity_incomplete),
            "excluded_from_denominator": len(snapshot.excluded_instances),
        },
        "unvalidated": unvalidated,
        "missing": missing,
        "identity_incomplete": identity_incomplete,
        "excluded_from_denominator": list(snapshot.excluded_instances),
        "bom_without_placement": list(snapshot.bom_without_placement),
        "placement_without_bom": list(snapshot.placement_without_bom),
        "parse_warnings": list(snapshot.warnings),
        "note": "unvalidated 指已有几何但尚未与厂家数据核对/确认的模型；approx_unverified 不能作为关键尺寸 ±0.1 mm 或朝向 ±0.5° 的通过依据。missing 指没有可用几何且不臆测外形的实例。",
    }
    (out_dir / "missing-unvalidated.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [
        "# 缺失项与未校验项清单", "",
        f"- 修订：`{snapshot.revision_id}`",
        f"- 未校验项：{data['counts']['unvalidated']}（其中自动近似 {data['counts']['approx_unverified']}，有来源待校验 {data['counts']['sourced_unverified']}）",
        f"- 缺失项：{data['counts']['missing']}",
        f"- 身份不完整：{data['counts']['identity_incomplete']}",
        "", "## 未校验项（approx_unverified / sourced_unverified）", "",
    ]
    if unvalidated:
        lines += ["| 位号 | 状态 | 模型 | 依据 / 原因 |", "|---|---|---|---|"]
        for u in unvalidated:
            lines.append(f"| {u['refdes']} | {u['status']} | {u['label']} | {u['reason']} |")
    else:
        lines.append("无。")
    lines += ["", "## 缺失项（missing）", ""]
    if missing:
        lines += ["| 位号 | 封装 | 原因 |", "|---|---|---|"]
        for m in missing:
            lines.append(f"| {m['refdes']} | {m['footprint']} | {m['reason']} |")
    else:
        lines.append("无。")
    lines += ["", "## 未计入分母（DNP / 非器件元素）", ""]
    if snapshot.excluded_instances:
        for e in snapshot.excluded_instances:
            lines.append(f"- `{e.get('refdes', '?')}`：{e.get('reason', '')}")
    else:
        lines.append("无。")
    if snapshot.placement_without_bom:
        lines += ["", "## 坐标有记录但 BOM 无对应位号", ""] + [f"- `{r}`" for r in snapshot.placement_without_bom]
    if snapshot.bom_without_placement:
        lines += ["", "## BOM 有记录但无 PCB 放置（未计入分母）", ""] + [f"- `{r}`" for r in snapshot.bom_without_placement]
    if snapshot.warnings:
        lines += ["", "## 解析告警", ""] + [f"- {w}" for w in snapshot.warnings]
    lines += ["", f"> {data['note']}"]
    (out_dir / "missing-unvalidated.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return data
