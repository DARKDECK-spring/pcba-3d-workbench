"""Offline EAGLE 6+ / Fusion Electronics XML board adapter."""
from __future__ import annotations

import hashlib
import math
import re
import xml.etree.ElementTree as ET
from dataclasses import asdict
from pathlib import Path

from ..domain import Board, DesignSnapshot, Hole, Instance, utc_now
from ..errors import InputError
from ..geometry import placement_matrix
from .exchange_package import is_non_model_element


def _number(raw):
    value = float(raw)
    if not math.isfinite(value):
        raise InputError("Eagle 尺寸、坐标和旋转必须是有限数")
    return value


def _length(raw):
    match = re.fullmatch(r"([+-]?(?:\d+\.?\d*|\.\d+))\s*(mm|mil|um|in)?", str(raw).strip(), re.I)
    if not match:
        raise InputError(f"Eagle 板厚或叠层单位无效 {raw}")
    return _number(match[1]) * {"mm": 1, "mil": .0254, "um": .001, "in": 25.4}[(match[2] or "mm").lower()]


def _thickness(board, default, warnings):
    params = {p.get("name", ""): p.get("value") for p in board.findall("designrules/param")}
    attrs = {p.get("name", ""): p.get("value") for p in board.findall("attributes/attribute")}
    for key, value in (board.attrib | params | attrs).items():
        if key.lower().replace("_", "").removesuffix("mm") in {
                "thickness", "boardthickness", "pcbthickness", "mtboardthickness"}:
            return _length(value)
    # EAGLE stores copper by layer number, isolation by consecutive gap.
    if {"layerSetup", "mtCopper", "mtIsolate"} <= params.keys():
        layers = [int(i) for i in re.findall(r"\d+", params["layerSetup"])]
        copper = params["mtCopper"].split()
        isolate = params["mtIsolate"].split()
        if (len(layers) >= 2 and layers == sorted(set(layers)) and layers[0] == 1
                and layers[-1] == 16 and len(copper) >= 16 and len(isolate) >= len(layers)-1):
            values = [_length(copper[i-1]) for i in layers] + list(map(_length, isolate[:len(layers)-1]))
            if all(v > 0 for v in values):
                return math.fsum(values)
    value = _number(default)
    warnings.append(f"Eagle 未提供板厚或完整叠层，暂用 {value:g} mm，请核实。")
    return value


def _xy(node, suffix=""):
    return _number(node.attrib["x"+suffix]), _number(node.attrib["y"+suffix])


def _outline(plain, thickness):
    edges = [e for e in plain if e.get("layer") == "20"]
    if not edges or any(e.tag != "wire" for e in edges):
        raise InputError("Eagle Dimension 层仅支持 wire 构成的闭合矩形或圆角矩形")
    wires = [(_xy(e, "1"), _xy(e, "2"), _number(e.get("curve", 0))) for e in edges]
    xs, ys = zip(*(p for a, b, _ in wires for p in (a, b)))
    left, right, bottom, top = min(xs), max(xs), min(ys), max(ys)
    w, h = right-left, top-bottom
    if min(w, h) <= 0 or not math.isfinite(w+h):
        raise InputError("Eagle 板框宽高无效")
    sides = {(0, left): [], (0, right): [], (1, bottom): [], (1, top): []}
    corners = {(x, y) for x in (left, right) for y in (bottom, top)}
    radius = 0
    tol = 1e-7
    for a, b, curve in wires:
        if not curve:
            axis = 0 if a[0] == b[0] else 1
            side = (axis, a[axis])
            if a == b or a[axis] != b[axis] or side not in sides:
                raise InputError("Eagle 板框有斜边、零长边或内部切口")
            sides[side].append(sorted((a[1-axis], b[1-axis])))
            continue
        # Orient the arc from a vertical tangent to a horizontal tangent.
        if a[0] not in (left, right):
            a, b, curve = b, a, -curve
        corner = a[0], b[1]
        dx, dy = a[0]-b[0], b[1]-a[1]
        radius = radius or abs(dx)
        if (corner not in corners or abs(curve) != 90 or curve*dx*dy <= 0
                or abs(abs(dx)-radius) > tol or abs(abs(dy)-radius) > tol):
            raise InputError("Eagle 仅支持外凸、相切的等半径 90° 圆角")
        corners.remove(corner)
    if radius and (corners or 2*radius >= min(w, h)):
        raise InputError("Eagle 圆角矩形需要四个相同且小于半边长的圆角")
    for (axis, _), intervals in sides.items():
        start, end = (bottom, top) if axis == 0 else (left, right)
        cursor = start + radius
        for lo, hi in sorted(intervals):
            if abs(lo-cursor) > tol:
                raise InputError("Eagle 板框不闭合或线段重叠")
            cursor = hi
        if not intervals or abs(cursor-(end-radius)) > tol:
            raise InputError("Eagle 矩形板框不闭合")
    return Board(round(w, 9), round(h, 9), thickness, source_bbox_min=[left, bottom],
                 source_bbox_max=[right, top], corner_radius_mm=round(radius, 9),
                 outline_kind="rounded_rectangle" if radius else "rectangle")


def _rotation(raw):
    match = re.fullmatch(r"S?(M?)R([+-]?(?:\d+\.?\d*|\.\d+))", raw, re.I)
    if not match:
        raise InputError(f"Eagle 旋转标记无效 {raw}")
    angle = _number(match[2])
    # MR rotates then reflects X about the Y axis. The workbench reflects Y
    # (Rx(180) @ Rz), so the two planar transforms differ by a half turn.
    return ("bottom", (angle+180) % 360) if match[1] else ("top", angle % 360)


def _hole(node, x, y):
    diameter = _number(node.attrib["drill"])
    if diameter <= 0:
        raise InputError("Eagle 孔径必须为正数")
    return Hole(round(x, 9), round(y, 9), diameter)


def parse_eagle_brd(path, default_thickness_mm=1.6) -> DesignSnapshot:
    path = Path(path).expanduser().resolve()
    try:
        raw = path.read_bytes()
        if b"<!ENTITY" in raw or b"\0" in raw:
            raise InputError("不支持含实体声明或二进制数据的 Eagle 文件")
        root = ET.fromstring(raw)
        pcb = root.find("drawing/board")
        if root.tag != "eagle" or pcb is None or pcb.find("plain") is None:
            raise InputError("需要 Eagle / Fusion Electronics XML 电路板")
        if int(root.get("version", "6").split(".")[0]) < 6:
            raise InputError("仅支持 Eagle 6 及更新版本的 XML 电路板")
        warnings, instances, excluded = [], [], []
        thickness = _thickness(pcb, default_thickness_mm, warnings)
        if not math.isfinite(thickness) or thickness <= 0:
            raise InputError("Eagle 板厚必须为有限正数")
        board = _outline(pcb.find("plain"), thickness)
        cx, cy = [(a+b)/2 for a, b in zip(board.source_bbox_min, board.source_bbox_max)]
        for node in pcb.findall("plain/hole"):
            x, y = _xy(node)
            board.holes.append(_hole(node, x-cx, y-cy))
        packages = {(lib.get("name"), pkg.get("name")): pkg
                    for lib in pcb.findall("libraries/library") for pkg in lib.findall("packages/package")}
        seen = set()
        for elem in pcb.findall("elements/element"):
            ref = elem.get("name", "").strip()
            if not ref or "?" in ref or ref in seen:
                raise InputError(f"Eagle 位号缺失或重复 {ref}")
            seen.add(ref)
            footprint = elem.attrib["package"]
            value = elem.get("value", "")
            props = {a.get("name", "").upper(): a.get("value", "").strip() for a in elem.findall("attribute")}
            side, angle = _rotation(elem.get("rot", "R0"))
            x, y = _xy(elem)
            mpn, supplier = props.get("MPN", ""), props.get("LCSC", "")
            inst = Instance(ref, ref, side, round(x-cx, 9), round(y-cy, 9), angle,
                            footprint=footprint, value=value, manufacturer=props.get("MANUFACTURER", ""),
                            manufacturer_part=mpn, supplier_part=supplier, identity_complete=bool(mpn or supplier))
            name = re.sub(r"[\s_-]", "", (footprint+":"+value).lower())
            mounting = bool(re.match(r"^MH\d", ref, re.I) or "mountinghole" in name or "mounthole" in name
                            or re.match(r"^(?:mount|hole|mh)(?:\d|:)", name))
            package = packages.get((elem.get("library"), footprint))
            if package is not None:
                rot, t = placement_matrix(inst, thickness)
                for node in package:
                    if node.tag != "hole" and not (mounting and node.tag == "pad"):
                        continue
                    dx, dy = _xy(node)
                    hx, hy = [t[i] + rot[i][0]*dx + rot[i][1]*dy for i in (0, 1)]
                    board.holes.append(_hole(node, hx, hy))
            elif mounting:
                warnings.append(f"{ref} 安装孔缺少封装定义，无法提取孔径。")
            dnp = (props.get("DNP", elem.get("dnp", "no")).lower() in {"", "1", "yes", "true", "dnp", "on"}
                   or elem.get("populate", "yes").lower() in {"no", "false", "0"} or value.upper() == "DNP")
            if dnp or mounting or is_non_model_element(ref) or "testpoint" in name or "fiducial" in name:
                excluded.append(dict(refdes=ref, footprint=footprint, reason="dnp" if dnp else "non_model_element"))
            else:
                if not inst.identity_complete:
                    warnings.append(f"{ref} 缺少厂家型号与供应商料号")
                instances.append(inst)
        return DesignSnapshot("1.0", "eagle_brd", path.stem, hashlib.sha256(raw).hexdigest(), utc_now(),
                              board, instances, excluded, warnings, revision_kind="eagle_brd_native").finalize_revision()
    except (ET.ParseError, OSError, TypeError, ValueError, LookupError, OverflowError) as exc:
        raise InputError(f"Eagle 文件格式无效 {exc}") from exc


def preview_eagle_brd(path, default_thickness_mm=1.6):
    snap = parse_eagle_brd(path, default_thickness_mm)
    board = asdict(snap.board)
    rows = [asdict(i) for i in snap.instances[:5]]
    return dict(adapter=snap.source_adapter, board=board, outline=board, holes=board["holes"],
                board_thickness_mm=board["thickness_mm"], instance_count=len(snap.instances),
                warnings=snap.warnings, excluded_instances=snap.excluded_instances, sample_instances=rows,
                files=[Path(path).name], headers={"instances": list(rows[0]) if rows else []},
                samples={"instances": rows}, column_mapping={})
