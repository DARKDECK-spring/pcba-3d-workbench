"""Deterministic placement math and SolidCraft command builders for Phase 1.

Conventions (verified in Phase 0):
- Assembly frame: mm, right-handed, Z up, board top surface at Z=0.
- Top parts: R = Rz(rotation), t = (x, y, 0).
- Bottom parts: R = Rx(180) @ Rz(rotation), t = (x, y, -thickness).
- `file.insert_step.matrix` takes a row-major 3x4 [R | t] (translation in the last column).
- `run --results` returns a 4x4 row-vector transform (translation in the last row, R transposed
  relative to the column-vector convention); `actual_transform_from_run_result` normalises it.
"""
from __future__ import annotations

import math
import re
from typing import Any

from .domain import Board, Instance, ManualOverride, ModelBinding


def _clean(x: float) -> float:
    if abs(x) < 1e-12:
        return 0.0
    if abs(x - 1.0) < 1e-12:
        return 1.0
    if abs(x + 1.0) < 1e-12:
        return -1.0
    return x


def mat3_mul(a: list[list[float]], b: list[list[float]]) -> list[list[float]]:
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def mat3_transpose(a: list[list[float]]) -> list[list[float]]:
    return [[a[j][i] for j in range(3)] for i in range(3)]


def rz(deg: float) -> list[list[float]]:
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return [[_clean(c), _clean(-s), 0.0], [_clean(s), _clean(c), 0.0], [0.0, 0.0, 1.0]]


def rx(deg: float) -> list[list[float]]:
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return [[1.0, 0.0, 0.0], [0.0, _clean(c), _clean(-s)], [0.0, _clean(s), _clean(c)]]


def classify_instance_layers(inst: Instance, binding_or_manifest: ModelBinding | dict[str, Any]) -> set[str]:
    data = vars(binding_or_manifest) if isinstance(binding_or_manifest, ModelBinding) else binding_or_manifest
    layers = {f"{inst.side}_components"}
    family = data.get("family", "").lower()
    low = data.get("local_bbox_min") or data.get("bbox_mm", {}).get("min", [])
    if family in {"pin_header", "xh_connector", "slide_switch", "xt30"} or (len(low) >= 3 and low[2] < -0.05):
        layers.add("through_hole_leads")
    if (data.get("port_direction") or family in {"pin_header", "dual_pin_header", "terminal_block", "xt30", "usb_c"}
            or "connector" in family or "switch" in family):
        layers.add("ports")
    return layers


def placement_matrix(inst: Instance, thickness_mm: float, override: ManualOverride | None = None
                     ) -> tuple[list[list[float]], list[float]]:
    x = inst.x_mm + (override.dx_mm if override else 0.0)
    y = inst.y_mm + (override.dy_mm if override else 0.0)
    rot = rz(inst.rotation_deg + (override.drot_deg if override else 0.0))
    if inst.side == "top":
        return rot, [x, y, 0.0]
    if inst.side == "bottom":
        # Phase 1 canonical convention for the generic package; to be calibrated with real EDA samples later.
        return mat3_mul(rx(180.0), rot), [x, y, -float(thickness_mm)]
    raise ValueError(f"unsupported side: {inst.side!r}")


def flat3x4(rot: list[list[float]], t: list[float]) -> list[float]:
    return [_clean(rot[0][0]), _clean(rot[0][1]), _clean(rot[0][2]), _clean(t[0]),
            _clean(rot[1][0]), _clean(rot[1][1]), _clean(rot[1][2]), _clean(t[1]),
            _clean(rot[2][0]), _clean(rot[2][1]), _clean(rot[2][2]), _clean(t[2])]


def actual_transform_from_run_result(raw: list[list[float]]) -> tuple[list[list[float]], list[float]]:
    """Convert SolidCraft's 4x4 result transform to (column-vector R, t)."""
    if len(raw) != 4 or any(len(row) != 4 for row in raw):
        raise ValueError(f"unexpected SolidCraft transform shape: {raw!r}")
    top_left = [[float(raw[i][j]) for j in range(3)] for i in range(3)]
    rot = mat3_transpose(top_left)
    t = [float(raw[3][0]), float(raw[3][1]), float(raw[3][2])]
    return rot, t


def rotation_error_deg(expected: list[list[float]], actual: list[list[float]]) -> float:
    rel = mat3_mul(mat3_transpose(expected), actual)
    trace = rel[0][0] + rel[1][1] + rel[2][2]
    cos_val = max(-1.0, min(1.0, (trace - 1.0) / 2.0))
    return math.degrees(math.acos(cos_val))


def vector_distance(a: list[float], b: list[float]) -> float:
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))


def object_name_for(instance_id: str) -> str:
    raw = re.sub(r"[^A-Za-z0-9_\-]+", "_", instance_id).strip("_")
    if not raw:
        raw = "item"
    name = f"pcba_{raw}"
    if len(name) > 56:
        import hashlib
        name = name[:47] + "_" + hashlib.sha1(instance_id.encode("utf-8")).hexdigest()[:8]
    return name


def build_board_script(board: Board) -> dict[str, Any]:
    w, h, t = float(board.width_mm), float(board.height_mm), float(board.thickness_mm)
    r = float(getattr(board, "corner_radius_mm", 0.0) or 0.0)
    rounded = board.outline_kind == "rounded_rectangle" or r > 0
    if board.outline_kind not in ("rectangle", "rounded_rectangle"):
        raise ValueError(f"Phase 2 board generator does not support outline kind {board.outline_kind!r}")
    if rounded:
        if r <= 0 or r >= min(w, h) / 2.0:
            raise ValueError("圆角半径必须大于 0 且小于短边的一半")
        commands: list[dict[str, Any]] = [
            {"command": "sketch.create", "params": {"plane": "XY"}},
            {"command": "sketch.rectangle.rounded", "params": {"p0": [-w / 2, -h / 2], "p1": [w / 2, h / 2], "radius": r}},
            {"command": "sketch.finish", "params": {}},
            {"command": "solid.extrude", "params": {"distance": t, "direction": "negative", "body_name": "Board"}},
        ]
    else:
        commands = [
            {"command": "solid.box", "params": {"length": w, "width": h, "height": t, "corner": [-w / 2, -h / 2, -t], "body_name": "Board"}}
        ]
    for hole in board.holes:
        commands.append({
            "command": "solid.hole",
            "params": {"position": [hole.x_mm, hole.y_mm, 0], "diameter": hole.diameter_mm, "targets": ["Board"]},
        })
    return {"commands": commands}


def expected_board_volume_mm3(board: Board) -> float:
    area = board.width_mm * board.height_mm
    r = float(getattr(board, "corner_radius_mm", 0.0) or 0.0)
    if board.outline_kind == "rounded_rectangle" or r > 0:
        area -= (4.0 - math.pi) * r * r
    for hole in board.holes:
        area -= math.pi * (hole.diameter_mm / 2.0) ** 2
    return area * board.thickness_mm


_LEGACY = object()
AssemblyPlan = tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]


def build_assembly_commands(
    instances: list[Instance],
    manifests: dict[str, dict[str, Any]],
    object_names: dict[str, str],
    thickness_mm: float,
    layer_selection: dict[str, bool] | None | object = _LEGACY,
    manual_overrides: dict[str, ManualOverride] | None = None,
) -> AssemblyPlan | tuple[list[dict[str, Any]], dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Explicit layer_selection (even None) adds omissions to the legacy two-tuple.

    Step files are expected under `parts/<model_key>.step` relative to the staging directory.
    """
    commands: list[dict[str, Any]] = []
    expected: dict[str, dict[str, Any]] = {}
    layers = layer_selection if isinstance(layer_selection, dict) else {}
    omissions = []
    for inst in instances:
        manifest = manifests.get(inst.instance_id)
        disabled = sorted(k for k in classify_instance_layers(inst, manifest or {}) if not layers.get(k, True))
        if disabled:
            omissions.append({"instance_id": inst.instance_id, "refdes": inst.refdes,
                              "side": inst.side, "disabled_layers": disabled})
            continue
        if manifest is None:
            continue
        override = (manual_overrides or {}).get(inst.instance_id)
        rot, t = placement_matrix(inst, thickness_mm, override)
        canonical_matrix = flat3x4(rot, t)
        name = object_names[inst.instance_id]
        commands.append({
            "command": "file.insert_step",
            "params": {
                "path": f"parts/{manifest['model_key']}.step",
                "name": name,
                "matrix": canonical_matrix,
            },
        })
        expected[inst.instance_id] = {
            "instance_id": inst.instance_id,
            "object_name": name,
            "rotation": rot,
            "translation": t,
            "matrix_3x4": canonical_matrix,
            "manual_override": override is not None,
            "model_key": manifest["model_key"],
        }
    if layer_selection is _LEGACY and manual_overrides is None:
        return commands, expected
    return commands, expected, omissions


def silkscreen_metadata(board: Board, instances: list[Instance], bindings: dict[str, ModelBinding],
                        placements: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Project each visible local bounding rectangle into assembly XY, including bottom mirroring."""
    items = []
    for inst in instances:
        if inst.instance_id not in placements:
            continue
        pose = placements[inst.instance_id]
        r, t = pose["rotation"], pose["translation"]
        binding = bindings[inst.instance_id]
        x0, y0 = binding.local_bbox_min[:2]
        x1, y1 = binding.local_bbox_max[:2]
        corners = [[t[i] + r[i][0] * x + r[i][1] * y for i in range(2)]
                   for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
        items.append({"instance_id": inst.instance_id, "refdes": inst.refdes, "side": inst.side,
                      "text": inst.refdes, "position_mm": t[:2], "outline_mm": corners,
                      "rotation_deg": math.degrees(math.atan2(r[1][0], r[0][0]))})
    w, h = board.width_mm / 2, board.height_mm / 2
    return {"solid_geometry": False, "participates_in_validation": False, "units": "mm",
            "board_outline": {"kind": board.outline_kind, "min_mm": [-w, -h], "max_mm": [w, h],
                              "corner_radius_mm": board.corner_radius_mm}, "instances": items}
