"""Design revision diffing for rebuild-pcba (deterministic, model-independent)."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from dataclasses import asdict
from typing import Any

from .domain import DesignSnapshot, Hole, Instance, utc_now
from .errors import ProjectError

EPS = 1e-6
HOLE_MATCH_MAX_MM = 25.0


def angle_delta_deg(old: float, new: float) -> float:
    d = (new - old + 180.0) % 360.0 - 180.0
    if abs(d + 180.0) < EPS:
        return 180.0
    return 0.0 if abs(d) < EPS else d


def _brief(inst: Instance) -> dict[str, Any]:
    return {"instance_id": inst.instance_id, "refdes": inst.refdes, "footprint": inst.footprint,
            "manufacturer_part": inst.manufacturer_part, "side": inst.side,
            "x_mm": inst.x_mm, "y_mm": inst.y_mm, "rotation_deg": inst.rotation_deg}


def _diff_holes(old_holes: list[Hole], new_holes: list[Hole]) -> dict[str, list[dict[str, Any]]]:
    remaining_old = [dict(asdict(h), _idx=i) for i, h in enumerate(old_holes)]
    remaining_new = [dict(asdict(h), _idx=i) for i, h in enumerate(new_holes)]
    moved: list[dict[str, Any]] = []
    # Greedy nearest-neighbour pairing among same-diameter holes within HOLE_MATCH_MAX_MM.
    pairs: list[tuple[float, int, int]] = []
    for oi, oh in enumerate(remaining_old):
        for ni, nh in enumerate(remaining_new):
            if abs(oh["diameter_mm"] - nh["diameter_mm"]) <= 1e-6:
                d = math.hypot(nh["x_mm"] - oh["x_mm"], nh["y_mm"] - oh["y_mm"])
                if d <= HOLE_MATCH_MAX_MM:
                    pairs.append((d, oi, ni))
    pairs.sort()
    used_old: set[int] = set()
    used_new: set[int] = set()
    for d, oi, ni in pairs:
        if oi in used_old or ni in used_new:
            continue
        used_old.add(oi)
        used_new.add(ni)
        if d <= EPS:
            continue
        oh, nh = remaining_old[oi], remaining_new[ni]
        moved.append({
            "diameter_mm": oh["diameter_mm"],
            "from_mm": [oh["x_mm"], oh["y_mm"]],
            "to_mm": [nh["x_mm"], nh["y_mm"]],
            "delta_mm": [round(nh["x_mm"] - oh["x_mm"], 6), round(nh["y_mm"] - oh["y_mm"], 6)],
            "distance_mm": round(d, 6),
        })
    added = [{"x_mm": nh["x_mm"], "y_mm": nh["y_mm"], "diameter_mm": nh["diameter_mm"]} for ni, nh in enumerate(remaining_new) if ni not in used_new]
    removed = [{"x_mm": oh["x_mm"], "y_mm": oh["y_mm"], "diameter_mm": oh["diameter_mm"]} for oi, oh in enumerate(remaining_old) if oi not in used_old]
    return {"added": added, "removed": removed, "moved": moved}


def diff_snapshots(old: DesignSnapshot, new: DesignSnapshot) -> dict[str, Any]:
    old_by_id = {i.instance_id: i for i in old.instances}
    new_by_id = {i.instance_id: i for i in new.instances}
    added = [_brief(new_by_id[i]) for i in sorted(set(new_by_id) - set(old_by_id))]
    removed = [_brief(old_by_id[i]) for i in sorted(set(old_by_id) - set(new_by_id))]
    moved: list[dict[str, Any]] = []
    rotated: list[dict[str, Any]] = []
    side_changed: list[dict[str, Any]] = []
    part_changed: list[dict[str, Any]] = []
    footprint_changed: list[dict[str, Any]] = []
    other_field_changes: list[dict[str, Any]] = []
    unchanged: list[str] = []
    for iid in sorted(set(old_by_id) & set(new_by_id)):
        o, n = old_by_id[iid], new_by_id[iid]
        changed = False
        if abs(o.x_mm - n.x_mm) > EPS or abs(o.y_mm - n.y_mm) > EPS:
            changed = True
            d = math.hypot(n.x_mm - o.x_mm, n.y_mm - o.y_mm)
            moved.append({"instance_id": iid, "from_mm": [o.x_mm, o.y_mm], "to_mm": [n.x_mm, n.y_mm],
                          "delta_mm": [round(n.x_mm - o.x_mm, 6), round(n.y_mm - o.y_mm, 6)], "distance_mm": round(d, 6)})
        da = angle_delta_deg(o.rotation_deg, n.rotation_deg)
        if abs(da) > EPS:
            changed = True
            rotated.append({"instance_id": iid, "from_deg": o.rotation_deg, "to_deg": n.rotation_deg, "delta_deg": round(da, 6)})
        if o.side != n.side:
            changed = True
            side_changed.append({"instance_id": iid, "from": o.side, "to": n.side})
        if o.footprint != n.footprint:
            changed = True
            footprint_changed.append({"instance_id": iid, "from": o.footprint, "to": n.footprint})
        for field in ("manufacturer_part", "supplier_part"):
            if getattr(o, field) != getattr(n, field):
                changed = True
                part_changed.append({"instance_id": iid, "field": field, "from": getattr(o, field), "to": getattr(n, field)})
        for field in ("manufacturer", "value", "identity_complete"):
            if getattr(o, field) != getattr(n, field):
                changed = True
                other_field_changes.append({"instance_id": iid, "field": field, "from": getattr(o, field), "to": getattr(n, field)})
        if not changed:
            unchanged.append(iid)

    board_changed: list[dict[str, Any]] = []
    for field in ("width_mm", "height_mm", "thickness_mm", "outline_kind", "corner_radius_mm"):
        ov, nv = getattr(old.board, field), getattr(new.board, field)
        if isinstance(ov, float) and isinstance(nv, float):
            if abs(ov - nv) > EPS:
                board_changed.append({"field": field, "from": ov, "to": nv, "delta": round(nv - ov, 6)})
        elif ov != nv:
            board_changed.append({"field": field, "from": ov, "to": nv})
    holes = _diff_holes(old.board.holes, new.board.holes)

    excluded_old = {e["refdes"]: e["reason"] for e in old.excluded_instances}
    excluded_new = {e["refdes"]: e["reason"] for e in new.excluded_instances}
    excluded_changes = {
        "added": [{"refdes": k, "reason": excluded_new[k]} for k in sorted(set(excluded_new) - set(excluded_old))],
        "removed": [{"refdes": k, "reason": excluded_old[k]} for k in sorted(set(excluded_old) - set(excluded_new))],
    }

    diff: dict[str, Any] = {
        "schema_version": "1.0",
        "generated_at": utc_now(),
        "old_revision_id": old.revision_id or old.content_hash,
        "new_revision_id": new.revision_id or new.content_hash,
        "old_content_hash": old.content_hash,
        "new_content_hash": new.content_hash,
        "identical": old.content_hash == new.content_hash,
        "added": added,
        "removed": removed,
        "moved": moved,
        "rotated": rotated,
        "side_changed": side_changed,
        "part_changed": part_changed,
        "footprint_changed": footprint_changed,
        "other_field_changes": other_field_changes,
        "board_changed": board_changed,
        "holes_changed": holes,
        "excluded_changes": excluded_changes,
        "layer_omissions": [],
        "discarded_overrides": [],
    }
    summary = {
        "added": len(added),
        "removed": len(removed),
        "moved": len(moved),
        "rotated": len(rotated),
        "side_changed": len(side_changed),
        "part_changed": len(part_changed),
        "footprint_changed": len(footprint_changed),
        "board_fields_changed": len(board_changed),
        "holes_added": len(holes["added"]),
        "holes_removed": len(holes["removed"]),
        "holes_moved": len(holes["moved"]),
        "unchanged_instances": len(unchanged),
        "discarded_overrides": 0,
        "layer_omissions": 0,
    }
    summary["changed_instances"] = len(set(old_by_id) | set(new_by_id)) - len(unchanged)
    diff["summary"] = summary
    diff["unchanged_instances"] = unchanged
    return diff


def revision_file(project: Path, revision: str) -> Path:
    if not re.fullmatch(r"[\w-][\w.-]*", revision) or revision.endswith("."):
        raise ProjectError(f"无效修订 ID {revision!r}")
    path = project / "revisions" / revision / "design.json"
    if not path.resolve().is_relative_to(project.resolve()):
        raise ProjectError("修订路径越界")
    return path


def compare_revisions(workspace_dir: str | Path, project_id: str, rev_a: str, rev_b: str) -> dict[str, Any]:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", project_id):
        raise ProjectError("无效项目 ID")
    project = Path(workspace_dir).expanduser() / "projects" / project_id

    def read(rev: str) -> DesignSnapshot:
        path = revision_file(project, rev)
        if not path.is_file():
            raise ProjectError(f"未找到修订 {rev}")
        return DesignSnapshot.from_dict(json.loads(path.read_text(encoding="utf-8")))

    return diff_snapshots(read(rev_a), read(rev_b))


def _fmt(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


def render_diff_markdown(diff: dict[str, Any]) -> str:
    s = diff["summary"]
    lines = [
        "# 重建差异报告",
        "",
        f"- 旧版本：`{diff['old_revision_id']}`",
        f"- 新版本：`{diff['new_revision_id']}`",
        f"- 内容哈希一致：{'是（设计无变化）' if diff['identical'] else '否'}",
        "",
        "## 汇总",
        "",
        "| 类别 | 数量 |",
        "|---|---:|",
        f"| 新增器件 | {s['added']} |",
        f"| 删除器件 | {s['removed']} |",
        f"| 移动 | {s['moved']} |",
        f"| 旋转 | {s['rotated']} |",
        f"| 换层 | {s['side_changed']} |",
        f"| 换型/换料号 | {s['part_changed']} |",
        f"| 封装变化 | {s['footprint_changed']} |",
        f"| 板参数变化字段 | {s['board_fields_changed']} |",
        f"| 孔新增/删除/移动 | {s['holes_added']} / {s['holes_removed']} / {s['holes_moved']} |",
        f"| 未变化器件 | {s['unchanged_instances']} |",
        f"| 被丢弃的手动覆盖 | {s['discarded_overrides']} |",
        f"| 图层未生成 | {len(diff.get('layer_omissions', []))} |",
        "",
        "## 明细",
        "",
    ]
    if diff.get("model_changes"):
        lines.append("### 模型绑定与状态变化")
        for item in diff["model_changes"]:
            old, new = item["before"], item["after"]
            lines.append(f"- `{item['instance_id']}` {old['model_key']} ({old['status']}) → "
                         f"{new['model_key']} ({new['status']})")
    if diff["added"]:
        lines.append("### 新增")
        for i in diff["added"]:
            lines.append(f"- `{i['refdes']}`：{i['footprint']}，{i['side']}，({i['x_mm']:g}, {i['y_mm']:g}) mm，旋转 {i['rotation_deg']:g}°")
        lines.append("")
    if diff["removed"]:
        lines.append("### 删除")
        for i in diff["removed"]:
            lines.append(f"- `{i['refdes']}`：{i['footprint']}（旧位置 ({i['x_mm']:g}, {i['y_mm']:g}) mm，旋转 {i['rotation_deg']:g}°）")
        lines.append("")
    if diff["moved"]:
        lines.append("### 移动")
        for i in diff["moved"]:
            lines.append(f"- `{i['instance_id']}`：({i['from_mm'][0]:g}, {i['from_mm'][1]:g}) → ({i['to_mm'][0]:g}, {i['to_mm'][1]:g}) mm，Δ=({i['delta_mm'][0]:g}, {i['delta_mm'][1]:g}) mm，距离 {i['distance_mm']:g} mm")
        lines.append("")
    if diff["rotated"]:
        lines.append("### 旋转")
        for i in diff["rotated"]:
            lines.append(f"- `{i['instance_id']}`：{i['from_deg']:g}° → {i['to_deg']:g}°，Δ={i['delta_deg']:g}°")
        lines.append("")
    if diff["footprint_changed"]:
        lines.append("### 封装变化")
        for i in diff["footprint_changed"]:
            lines.append(f"- `{i['instance_id']}`：`{i['from']}` → `{i['to']}`")
        lines.append("")
    if diff["part_changed"]:
        lines.append("### 料号变化")
        for i in diff["part_changed"]:
            lines.append(f"- `{i['instance_id']}` {i['field']}：`{i['from']}` → `{i['to']}`")
        lines.append("")
    if diff["side_changed"]:
        lines.append("### 换层")
        for i in diff["side_changed"]:
            lines.append(f"- `{i['instance_id']}`：{i['from']} → {i['to']}")
        lines.append("")
    if diff["board_changed"]:
        lines.append("### 板参数变化")
        for b in diff["board_changed"]:
            lines.append(f"- `{b['field']}`：{_fmt(b['from'])} → {_fmt(b['to'])}")
        lines.append("")
    h = diff["holes_changed"]
    if h["added"] or h["removed"] or h["moved"]:
        lines.append("### 孔位/孔径变化")
        for i in h["added"]:
            lines.append(f"- 新增孔：Ø{i['diameter_mm']:g} @ ({i['x_mm']:g}, {i['y_mm']:g}) mm")
        for i in h["removed"]:
            lines.append(f"- 删除孔：Ø{i['diameter_mm']:g} @ ({i['x_mm']:g}, {i['y_mm']:g}) mm")
        for i in h["moved"]:
            lines.append(f"- 移动孔：Ø{i['diameter_mm']:g}，({i['from_mm'][0]:g}, {i['from_mm'][1]:g}) → ({i['to_mm'][0]:g}, {i['to_mm'][1]:g}) mm，Δ=({i['delta_mm'][0]:g}, {i['delta_mm'][1]:g}) mm")
        lines.append("")
    if diff["identical"]:
        lines.append("设计快照与上一版本相比没有差异。")
    lines.extend(["", "## 被丢弃的临时手动覆盖", ""])
    if not diff["discarded_overrides"]:
        lines.append("无")
    for item in diff["discarded_overrides"]:
        delta, pose = item["manual_delta"], item["new_design_pose"]
        target = (f"{pose['side']} ({pose['x_mm']:g}, {pose['y_mm']:g}) mm，{pose['rotation_deg']:g}°"
                  if pose else "新设计中已无此实例")
        lines.append(f"- `{item['refdes']}` (`{item['instance_id']}`) 平移 "
                     f"({delta['dx_mm']:g}, {delta['dy_mm']:g}) mm，旋转 {delta['drot_deg']:g}° → {target}")
    lines.extend(["", "## 因图层勾选未生成的对象", ""])
    if not diff["layer_omissions"]:
        lines.append("无")
    for item in diff["layer_omissions"]:
        lines.append(f"- `{item['refdes']}` (`{item['instance_id']}`) 关闭了 {', '.join(item['disabled_layers'])}")
    lines.extend(["", "> 重建采用新 PCB 位姿。以上两节单独记录，不计入 PCB 设计变更。"])
    lines.append("")
    return "\n".join(lines)
