"""Advisory checks on world-space component envelopes, in millimetres."""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import asdict, dataclass
from html import escape

from .domain import DesignSnapshot, Instance, ManualOverride, ModelBinding, utc_now
from .errors import InputError
from .geometry import classify_instance_layers, placement_matrix


@dataclass
class _Box:
    inst: Instance
    lo: list[float]
    hi: list[float]
    approx: bool
    port: bool


def _boxes(snapshot, bindings, layers, overrides):
    for inst in snapshot.instances:
        data = bindings.get(inst.instance_id)
        if isinstance(data, ModelBinding):
            data = vars(data)
        if not data or data.get("status") == "missing":
            continue
        membership = classify_instance_layers(inst, data)
        if any(not layers.get(key, True) for key in membership):
            continue
        bbox = data.get("bbox_mm", {})
        low = data.get("local_bbox_min") or bbox.get("min")
        high = data.get("local_bbox_max") or bbox.get("max")
        if not low or not high:
            continue  # Never use the viewer's placeholder as measured geometry.
        if (len(low) != 3 or len(high) != 3 or not all(math.isfinite(v) for v in (*low, *high))
                or any(a > b for a, b in zip(low, high))):
            raise InputError(f"{inst.refdes} 包围盒无效")
        delta = overrides.get(inst.instance_id)
        if isinstance(delta, dict):
            delta = ManualOverride(**({"instance_id": inst.instance_id, "refdes": inst.refdes} | delta))
        rotation, translation = placement_matrix(inst, snapshot.board.thickness_mm, delta)
        # The extrema of each linear row are sums of the per-axis extrema.
        lo, hi = [], []
        for row, offset in zip(rotation, translation):
            terms = [(r * a, r * b) for r, a, b in zip(row, low, high)]
            lo.append(offset + sum(map(min, terms)))
            hi.append(offset + sum(map(max, terms)))
        yield _Box(inst, lo, hi, data.get("status") == "approx_unverified", "ports" in membership)


def _overlaps(boxes, tolerance):
    # Sweep X to avoid testing every pair on sparse boards. Preserve design order in refs.
    active = []
    for index, box in sorted(enumerate(boxes), key=lambda pair: pair[1].lo[0]):
        active = [(j, other) for j, other in active if other.hi[0] > box.lo[0] + tolerance]
        for j, other in active:
            a, b = (other, box) if j < index else (box, other)
            lo = list(map(max, a.lo, b.lo))
            hi = list(map(min, a.hi, b.hi))
            depth = [round(y - x, 12) for x, y in zip(lo, hi)]
            if min(depth) > tolerance:
                yield dict(kind="component_overlap", severity="warn",
                           refs=[a.inst.refdes, b.inst.refdes],
                           instance_ids=[a.inst.instance_id, b.inst.instance_id],
                           penetration_mm=depth, min_penetration_mm=min(depth),
                           overlap_bbox=dict(min=lo, max=hi), involves_approx=a.approx or b.approx)
        active.append((index, box))


def analyze_clearance(snapshot: DesignSnapshot, bindings_or_manifests, *, layer_selection=None,
                      manual_overrides=None, hole_keepout_mm=1.0, overlap_tol_mm=0.05,
                      overhang_tol_mm=0.05) -> dict:
    """Return warnings and information only. approx_involved counts findings."""
    for value in (hole_keepout_mm, overlap_tol_mm, overhang_tol_mm):
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise InputError("间隙与容差须为非负有限数")
    board = snapshot.board
    boxes = list(_boxes(snapshot, bindings_or_manifests, layer_selection or {}, manual_overrides or {}))
    findings = list(_overlaps(boxes, overlap_tol_mm))
    w, h = board.width_mm / 2, board.height_mm / 2
    for box in boxes:
        common = dict(instance_id=box.inst.instance_id, refdes=box.inst.refdes, involves_approx=box.approx)
        x0, y0, _ = box.lo
        x1, y1, _ = box.hi
        for hole in board.holes:
            dx = max(x0 - hole.x_mm, 0, hole.x_mm - x1)
            dy = max(y0 - hole.y_mm, 0, hole.y_mm - y1)
            gap = round(math.hypot(dx, dy) - hole.diameter_mm / 2, 12)
            if gap < hole_keepout_mm:
                findings.append(dict(kind="hole_clearance", severity="warn", hole=asdict(hole),
                                     clearance_mm=gap, keepout_mm=hole_keepout_mm,
                                     intrudes_hole=gap < 0, **common))
        offsets = dict(left=-w-x0, right=x1-w, bottom=-h-y0, top=y1-h)
        excess = {k: round(v, 12) for k, v in offsets.items() if round(v, 12) > overhang_tol_mm}
        if excess:
            findings.append(dict(kind="board_overhang", severity="info" if box.port else "warn",
                                 overhang_mm=excess, **common))
    counts = Counter(f["kind"] for f in findings)
    warnings = sum(f["severity"] == "warn" for f in findings)
    summary = dict(total_findings=len(findings), warnings=warnings, info=len(findings)-warnings,
                   overlaps=counts["component_overlap"], hole_violations=counts["hole_clearance"],
                   overhangs=counts["board_overhang"], evaluated_instances=len(boxes),
                   approx_involved=sum(f["involves_approx"] for f in findings))
    return dict(schema_version="1.0", generated_at=utc_now(), hole_keepout_mm=hole_keepout_mm,
                overlap_tol_mm=overlap_tol_mm, overhang_tol_mm=overhang_tol_mm,
                summary=summary, findings=findings)


def finding_rows(report):
    """Plain text cells shared by Markdown and HTML; escape at the output boundary."""
    for item in report["findings"]:
        kind = item["kind"]
        if kind == "component_overlap":
            refs = " / ".join(item["refs"])
            detail = f"XYZ 穿透 {item['penetration_mm']}，最小 {item['min_penetration_mm']:g}"
        elif kind == "hole_clearance":
            refs = item["refdes"]
            hole = item["hole"]
            detail = (f"孔心 ({hole['x_mm']:g}, {hole['y_mm']:g}) Ø{hole['diameter_mm']:g}，"
                      f"净距 {item['clearance_mm']:g}，要求 ≥ {item['keepout_mm']:g}"
                      + ("，侵占孔区" if item["intrudes_hole"] else ""))
        else:
            refs = item["refdes"]
            detail = "、".join(f"{key} {v:g}" for key, v in item["overhang_mm"].items())
        yield item["severity"], kind, refs, detail, "是" if item["involves_approx"] else "否"


def render_clearance_markdown(report) -> str:
    s = report["summary"]
    lines = ["# 3D 干涉、安装孔间隙与板边悬挑预检", "",
             "仅按可见模型的轴对齐包络和矩形板界提供机械预警，可能误报。缺失模型不参与，近似件未经厂家精度校验。",
             "", f"- {report['generated_at']} · 安装孔净距要求 ≥ {report['hole_keepout_mm']:g} mm",
             f"- 已评估 {s['evaluated_instances']} 件，警告 {s['warnings']}，提示 {s['info']}，涉及近似件 {s['approx_involved']} 项",
             f"- 干涉 {s['overlaps']}，孔间隙不足 {s['hole_violations']}，悬挑 {s['overhangs']}", "",
             "| 级别 | 类型 | 位号 | 明细 (mm) | 含近似 |", "|---|---|---|---|---|"]
    for row in finding_rows(report):
        lines.append("| " + " | ".join(escape(cell).replace("|", "&#124;").replace("\n", " ")
                                      for cell in row) + " |")
    return "\n".join(lines) + "\n"
