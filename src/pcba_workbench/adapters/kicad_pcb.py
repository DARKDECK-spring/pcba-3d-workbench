"""Offline KiCad 6–8 board reader. Only mechanically supported Edge.Cuts are accepted."""
from __future__ import annotations

import hashlib
import math
import re
from dataclasses import asdict
from pathlib import Path

from ..domain import Board, DesignSnapshot, Hole, Instance, utc_now
from ..errors import InputError
from .exchange_package import is_non_model_element

_TOKEN = re.compile(r'\s+|;[^\n]*|[()]|"(?:[^"\\]|\\.)*"|[^\s();"\\]+')
_ESC = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}


def _parse(text):
    stack = [[]]
    pos = 0
    while pos < len(text):
        match = _TOKEN.match(text, pos)
        if not match:
            raise InputError(f"KiCad S 表达式非法，字符位置 {pos}")
        pos = match.end()
        token = match[0]
        if token[0].isspace() or token.startswith(";"):
            continue
        if token == "(":
            node = []
            stack[-1].append(node)
            stack.append(node)
        elif token == ")":
            if len(stack) == 1 or not stack.pop():
                raise InputError("KiCad S 表达式括号不匹配或含空节点")
        elif token.startswith('"'):
            stack[-1].append(re.sub(r"\\(.)", lambda m: _ESC.get(m[1], m[0]), token[1:-1]))
        else:
            stack[-1].append(token)
    if len(stack) != 1 or len(stack[0]) != 1 or stack[0][0][:1] != ["kicad_pcb"]:
        raise InputError("需要完整的 (kicad_pcb ...) 文件")
    return stack[0][0]


def _children(node, key=None):
    return (n for n in node[1:] if isinstance(n, list) and (key is None or n[0] == key))


def _child(node, key):
    return next(_children(node, key), [])


def _value(node, key, default=""):
    entry = _child(node, key)
    return entry[1] if entry else default


def _number(raw):
    value = float(raw)
    if not math.isfinite(value):
        raise InputError("KiCad 尺寸、坐标和旋转须为有限数")
    return value


def _xy(node, key):
    entry = _child(node, key)
    if len(entry) < 3:
        raise InputError(f"KiCad 缺少 {key} 坐标")
    return _number(entry[1]), _number(entry[2])


def _outline(root):
    edges = [n for n in _children(root) if _value(n, "layer") == "Edge.Cuts" and n[0].startswith("gr_")]
    if any(_value(n, "layer") == "Edge.Cuts" for fp in _children(root, "footprint")
           for n in _children(fp) if n[0].startswith("fp_")):
        raise InputError("暂不支持封装内 Edge.Cuts 板框或开槽")
    rect = len(edges) == 1 and edges[0][0] == "gr_rect"
    if not edges or (not rect and any(n[0] not in ("gr_line", "gr_arc") for n in edges)):
        raise InputError("Edge.Cuts 仅支持单个闭合矩形或四等半径圆角矩形")
    segments = [(n, _xy(n, "start"), _xy(n, "end")) for n in edges]
    xs, ys = zip(*(pt for _, a, b in segments for pt in (a, b)))
    left, right, top, bottom = min(xs), max(xs), min(ys), max(ys)
    if right <= left or bottom <= top:
        raise InputError("Edge.Cuts 板框宽高必须为正")
    radius = 0.
    if not rect:
        # Each side must cover exactly one tangent interval, without gaps or overlaps.
        sides = {(0, left): [], (0, right): [], (1, top): [], (1, bottom): []}
        corners = {(x, y) for x in (left, right) for y in (top, bottom)}
        arcs = [(n, a, b) for n, a, b in segments if n[0] == "gr_arc"]
        if arcs:
            radius = abs(arcs[0][1][0] - arcs[0][2][0])
            if len(arcs) != 4 or not 0 < 2 * radius < min(right-left, bottom-top):
                raise InputError("Edge.Cuts 需要四个等半径圆角")
        tol = 1e-5
        for n, a, b in segments:
            if n[0] == "gr_line":
                axis = 0 if abs(a[0]-b[0]) <= tol else 1
                side = (axis, a[axis])
                if side not in sides or abs(a[axis]-b[axis]) > tol or a == b:
                    raise InputError("Edge.Cuts 含非矩形边或内部切口")
                sides[side].append(sorted([a[1-axis], b[1-axis]]))
                continue
            # A valid quarter arc touches one vertical and one horizontal side.
            if a[0] not in (left, right):
                a, b = b, a
            corner = a[0], b[1]
            center = b[0], a[1]
            mid = _xy(n, "mid")
            if (corner not in corners or abs(abs(a[0]-b[0])-radius) > tol
                    or abs(abs(a[1]-b[1])-radius) > tol
                    or abs(math.dist(mid, center)-radius) > 0.001
                    or any((mid[k]-center[k]) * (corner[k]-center[k]) <= 0 for k in (0, 1))):
                raise InputError("Edge.Cuts 圆弧不符合相切的矩形圆角")
            corners.remove(corner)
        for (axis, _), intervals in sides.items():
            start, end = (top, bottom) if axis == 0 else (left, right)
            cursor = start + radius
            for lo, hi in sorted(intervals):
                if abs(cursor-lo) > tol:
                    raise InputError("Edge.Cuts 板框不闭合或线段重叠")
                cursor = hi
            if not intervals or abs(cursor-(end-radius)) > tol:
                raise InputError("Edge.Cuts 矩形板框不闭合")
    return (left, top, right, bottom, round(radius, 6))


def _footprint(fp, cx, cy, board, warnings):
    props = {n[1].casefold(): n[2].strip() for n in _children(fp, "fp_text")}
    props.update({n[1].casefold(): n[2].strip() for n in _children(fp, "property")})
    ref, value = props.get("reference", ""), props.get("value", "")
    attrs = set(_child(fp, "attr")[1:])
    name = re.sub(r"[\s_-]", "", (fp[1] + ":" + value).casefold())
    mounting = "mountinghole" in name or bool(re.match(r"^MH\d", ref, re.I))
    x, y = _xy(fp, "at")
    at = _child(fp, "at")
    angle = _number(at[3]) if len(at) > 3 and isinstance(at[3], str) else 0.
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    for pad in _children(fp, "pad"):
        if pad[2] not in ("np_thru_hole", "thru_hole"):
            continue
        drill = _child(pad, "drill")
        if not drill:
            raise InputError(f"{ref} 通孔未提供 drill")
        oval = drill[1] == "oval"
        diameter = _number(drill[2 if oval else 1])
        if not (mounting or pad[2] == "np_thru_hole" or diameter >= 2.5):
            continue
        if oval or diameter <= 0:
            raise InputError(f"{ref} 安装孔必须为正直径圆孔，暂不支持槽孔")
        dx, dy = _xy(pad, "at")
        # Pad coordinates in the board file already reflect footprint flipping.
        board.holes.append(Hole(round(x-cx+c*dx+s*dy, 9), round(cy-y+s*dx-c*dy, 9), diameter))
    reason = next((key for key in ("dnp", "virtual", "exclude_from_bom") if key in attrs), "")
    if _value(fp, "dnp") == "yes" or props.get("dnp", "").casefold() in ("1", "yes", "true", "dnp"):
        reason = "dnp"
    if mounting or is_non_model_element(ref) or "testpoint" in name or "fiducial" in name:
        reason = "non_model_element"
    if reason:
        return dict(refdes=ref, footprint=fp[1], reason=reason)
    side = {"F.Cu": "top", "B.Cu": "bottom"}.get(_value(fp, "layer"))
    if not side or not ref or "?" in ref:
        raise InputError(f"KiCad 封装 {fp[1]} 缺少确定位号或板面")
    mpn, supplier = props.get("mpn", ""), props.get("lcsc", "")
    if not mpn and not supplier:
        warnings.append(f"{ref} 缺少厂家型号与供应商料号")
    # KiCad stores CCW angles in the top view. The core applies Rx(180) AFTER Rz.
    rotation = (angle if side == "top" else -angle) % 360
    return Instance(_value(fp, "uuid") or _value(fp, "tstamp") or ref, ref, side,
                    round(x-cx, 9), round(cy-y, 9), rotation, footprint=fp[1], value=value,
                    manufacturer=props.get("manufacturer", ""), manufacturer_part=mpn,
                    supplier_part=supplier, identity_complete=bool(mpn or supplier))


def parse_kicad_pcb(path, *, default_thickness_mm=1.6) -> DesignSnapshot:
    path = Path(path).expanduser().resolve()
    try:
        raw = path.read_bytes()
        root = _parse(raw.decode("utf-8-sig"))
        warnings, instances, excluded = [], [], []
        thickness = _value(_child(root, "general"), "thickness", None)
        if thickness is None:
            thickness = _number(default_thickness_mm)
            warnings.append(f"KiCad 未提供板厚，暂用 {thickness:g} mm，请核实。")
        thickness = _number(thickness)
        if thickness <= 0:
            raise InputError("KiCad 板厚必须为正数")
        l, t, r, b, radius = _outline(root)
        board = Board(round(r-l, 6), round(b-t, 6), thickness,
                      outline_kind="rounded_rectangle" if radius else "rectangle", corner_radius_mm=radius,
                      source_bbox_min=[l, -b], source_bbox_max=[r, -t])
        ids, refs = set(), set()
        for fp in _children(root, "footprint"):
            inst = _footprint(fp, (l+r)/2, (t+b)/2, board, warnings)
            if isinstance(inst, dict):
                excluded.append(inst)
            else:
                if inst.instance_id in ids or inst.refdes in refs:
                    raise InputError(f"KiCad 实例 ID 或位号重复 {inst.refdes}")
                ids.add(inst.instance_id)
                refs.add(inst.refdes)
                instances.append(inst)
        return DesignSnapshot("1.0", "kicad_pcb", path.stem, hashlib.sha256(raw).hexdigest(), utc_now(),
                              board, instances, excluded, warnings, revision_kind="kicad_pcb_native").finalize_revision()
    except (ValueError, IndexError, TypeError, AttributeError, OSError, OverflowError) as exc:
        raise InputError(f"KiCad 文件格式无效 {exc}") from exc


def preview_kicad_pcb(path, *, default_thickness_mm=1.6):
    snap = parse_kicad_pcb(path, default_thickness_mm=default_thickness_mm)
    board = asdict(snap.board)
    rows = [asdict(i) for i in snap.instances[:5]]
    return dict(adapter=snap.source_adapter, board=board, outline=board, holes=board["holes"],
                board_thickness_mm=board["thickness_mm"], instance_count=len(snap.instances),
                warnings=snap.warnings, excluded_instances=snap.excluded_instances, sample_instances=rows,
                files=[Path(path).name], headers={"instances": list(rows[0]) if rows else []},
                samples={"instances": rows}, column_mapping={})
