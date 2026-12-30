"""EasyEDA Standard export reader (offline, rectangular TRACK outlines only)."""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

from ..domain import Board, DesignSnapshot, Hole, Instance, utc_now
from ..errors import InputError
from .exchange_package import (_package, _parse_folder, is_dnp, is_non_model_element,
                               rectangular_outline, strip_units)

CLIENT_WARNING = "嘉立创 EDA 标准版未在本机客户端实测，请核对板厚、孔径、底层和旋转方向。"
UNIT_MM = 0.254  # Standard PCB JSON stores 10 mil per drawing unit, irrespective of display settings.


def _point(x, y):
    point = [round(float(x) * UNIT_MM, 6), round(-float(y) * UNIT_MM, 6)]
    if not all(map(math.isfinite, point)):
        raise InputError("标准版坐标必须为有限数")
    return point


def _hole(fields):
    if fields[0] == "HOLE":
        x, y, radius = fields[1:4]
    elif fields[0] == "PAD" and len(fields) > 9 and fields[9]:
        x, y, radius = fields[2], fields[3], fields[9]
        if len(fields) > 13 and float(fields[13] or 0) > 0:
            raise InputError("暂不支持标准版 PAD 槽孔")
    else:
        return None
    diameter = float(radius) * 2 * UNIT_MM
    if not math.isfinite(diameter) or diameter < 0:
        raise InputError("标准版孔径无效")
    if diameter:
        return (*_point(x, y), round(diameter, 6))
    return None


def _lib(fields, children, cx, cy):
    pairs = fields[3].strip("`").split("`")
    attrs = {k.strip().lower().removeprefix("bom_"): v.strip() for k, v in zip(pairs[::2], pairs[1::2])}
    texts = {f[1]: f[10] for f in children if f[0] == "TEXT" and len(f) > 10}
    ref = (texts.get("P") or attrs.get("designator") or attrs.get("refdes") or attrs.get("prefix") or "").strip()
    if not ref or "?" in ref:
        raise InputError("标准版 LIB 缺少确定位号")
    if is_non_model_element(ref) or is_dnp(attrs.get("dnp", "")):
        return dict(refdes=ref, reason="non_model_element" if is_non_model_element(ref) else "dnp")
    layer = fields[7] if len(fields) > 7 and fields[7] else attrs.get("layer", "")
    side = {"1": "top", "2": "bottom", "top": "top", "bottom": "bottom"}.get(layer.lower())
    if not side:
        raise InputError(f"{ref} LIB 板面不明确 {layer!r}")
    x, y = _point(fields[1], fields[2])
    rotation = strip_units(fields[4] or "0")
    mpn = attrs.get("manufacturer part") or attrs.get("mpn", "")
    supplier = attrs.get("supplier part") or attrs.get("lcsc part", "")
    return Instance(instance_id=fields[6] or ref, refdes=ref, side=side, x_mm=round(x-cx, 6),
                    y_mm=round(y-cy, 6), rotation_deg=rotation,
                    footprint=attrs.get("package") or attrs.get("footprint", ""),
                    manufacturer=attrs.get("manufacturer", ""), manufacturer_part=mpn, supplier_part=supplier,
                    value=texts.get("N") or attrs.get("value", ""), identity_complete=bool(mpn or supplier))


def _pcb(path, default_thickness):
    raw = path.read_bytes()
    data = json.loads(raw.decode("utf-8-sig"))
    if "dataStr" in data:
        data = json.loads(data["dataStr"]) if isinstance(data["dataStr"], str) else data["dataStr"]
    head = data.get("head", {})
    if isinstance(head, str):
        head = {"docType": head.split("~")[0]}
    doc_type = str(data.get("docType", head.get("docType", ""))).lower()
    if doc_type not in ("", "pcb", "3"):
        raise InputError(f"非标准版 PCB 文档 {doc_type}")
    segments, holes, libs, warnings = [], [], [], []
    for shape in data.get("shape", []):
        fields, *children = [item.split("~") for item in shape.split("#@$")]
        if fields[0] == "TRACK" and fields[2] == "10":
            coords = re.split(r"[\s,]+", fields[4].strip())
            if len(coords) % 2 or len(coords) < 4:
                raise InputError("标准版 TRACK 坐标对无效")
            points = [_point(x, y) for x, y in zip(coords[::2], coords[1::2])]
            segments.extend(dict(start=a, end=b) for a, b in zip(points, points[1:]))
        elif ((fields[0] == "ARC" and fields[2] == "10") or
              (fields[0] in ("CIRCLE", "RECT") and fields[5] == "10")):
            raise InputError("标准版仅支持直线 TRACK 矩形板框")
        elif fields[0] == "LIB":
            libs.append((fields, children))
        for item in [fields, *children]:
            hole = _hole(item)
            if hole:
                holes.append(hole)
    outline = rectangular_outline(segments)
    lo, hi = outline["bbox"]["min"], outline["bbox"]["max"]
    cx, cy = [(a+b)/2 for a, b in zip(lo, hi)]
    thickness = data.get("board_thickness_mm", head.get("board_thickness_mm",
                         data.get("boardThickness", head.get("boardThickness"))))
    if thickness is None:
        thickness = default_thickness
        warnings.append(f"源文件未提供板厚，暂用 {thickness:g} mm，请核实。")
    thickness = strip_units(str(thickness))
    if thickness <= 0:
        raise InputError("PCB 板厚必须为正数")
    board = Board(outline["width_mm"], outline["height_mm"], thickness,
                  holes=[Hole(round(x-cx, 6), round(y-cy, 6), d) for x, y, d in holes],
                  source_bbox_min=lo, source_bbox_max=hi)
    instances, excluded = [], []
    ids, refs = set(), set()
    for fields, children in libs:
        inst = _lib(fields, children, cx, cy)
        if isinstance(inst, dict):
            excluded.append(inst)
            continue
        if inst.instance_id in ids or inst.refdes in refs:
            raise InputError(f"标准版 LIB 实例 ID 或位号重复 {inst.refdes}")
        refs.add(inst.refdes)
        ids.add(inst.instance_id)
        if not inst.identity_complete:
            warnings.append(f"{inst.refdes} 缺少厂家型号与供应商料号")
        instances.append(inst)
    return DesignSnapshot("1.0", "easyeda_std", data.get("name") or path.stem, hashlib.sha256(raw).hexdigest(),
                          utc_now(), board, instances, excluded, warnings)


def parse_easyeda_std(input_path, column_mapping=None, *, default_thickness_mm=1.6) -> DesignSnapshot:
    path = Path(input_path).expanduser().resolve()
    try:
        if path.is_file() and path.suffix.lower() == ".json":
            snapshot = _pcb(path, default_thickness_mm)
        else:
            with _package(path) as folder:
                snapshot = _parse_folder(folder, column_mapping or {}, default_thickness_mm)
    except (ValueError, IndexError, KeyError, TypeError, AttributeError, OSError) as exc:
        raise InputError(f"标准版导出文件格式无效 {exc}") from exc
    snapshot.source_adapter = "easyeda_std"
    snapshot.revision_kind = "easyeda_std_export"
    snapshot.warnings.insert(0, CLIENT_WARNING)
    return snapshot.finalize_revision()
