"""L0 adapter: generic PCB exchange package (Phase 1).

A package directory has this shape::

    package.json                    # required: {"board_thickness_mm": 1.6, "name": "..."}
    gerber/board_outline.gbr        # single linear closed outline (Gerber RS-274X)
    drill/board.drl                 # Excellon drill hits
    bom/bom.csv                     # or .tsv/.xlsx
    placement/placements.csv        # CSV/TSV

This Phase 1 implementation intentionally supports a well-defined subset (rectangular
linear outline, explicit-coordinate Excellon, common CSV/TSV columns). Unsupported input
raises InputError instead of silently guessing. Robust Gerber/Excellon parsing is a
separate production-hardening task tracked in the Phase 0 report.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
import stat
import zipfile
from contextlib import contextmanager
from pathlib import Path, PureWindowsPath
from typing import Any

from ..domain import Board, DesignSnapshot, Hole, Instance, utc_now
from ..errors import InputError


# ---------------------------------------------------------------------------
# Table / text helpers
# ---------------------------------------------------------------------------

def read_table(path: Path, *, with_headers=False):
    raw = path.read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = raw.decode("utf-16")
    elif raw[:3] == b"\xef\xbb\xbf":
        text = raw.decode("utf-8-sig")
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("gb18030")
    text = text.replace("\x00", "")
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    delimiter = "\t" if "\t" in first else ","
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows = [row for row in reader if any(c.strip() for c in row)]
    if not rows:
        return ([], []) if with_headers else []
    headers = [h.strip().strip('"').lstrip("\ufeff") for h in rows[0]]
    out: list[dict[str, str]] = []
    for row in rows[1:]:
        if not any(cell.strip() for cell in row):
            continue
        out.append({headers[i]: (row[i].strip() if i < len(row) else "") for i in range(len(headers))})
    return (out, headers) if with_headers else out


def read_bom(path: Path, *, with_headers=False):
    if path.suffix.lower() == ".xlsx":
        try:
            from openpyxl import load_workbook  # type: ignore
        except Exception as exc:  # pragma: no cover - only when xlsx is used without openpyxl
            raise InputError(f"读取 {path.name} 需要 openpyxl（{exc}）；请改用 CSV/TSV 或安装 openpyxl") from exc
        wb = load_workbook(io.BytesIO(path.read_bytes()), read_only=True, data_only=True)
        try:
            rows = [[("" if cell is None else str(cell).strip()) for cell in row]
                    for row in wb.active.iter_rows(values_only=True)]
        finally:
            wb.close()
        if not rows:
            return ([], []) if with_headers else []
        headers = [h.strip() for h in rows[0]]
        data = [dict(zip(headers, row)) for row in rows[1:] if any(row)]
        return (data, headers) if with_headers else data
    return read_table(path, with_headers=with_headers)


def strip_units(value: str) -> float:
    match = re.fullmatch(r"([+-]?(?:\d+\.?\d*|\.\d+)(?:[Ee][+-]?\d+)?)\s*(mm|mil|°|deg|度|毫米)?",
                         str(value).strip(), re.I)
    if not match or not math.isfinite(float(match[1])):
        raise InputError(f"无法从数值字段解析数字：{value!r}")
    return float(match[1]) * (0.0254 if (match[2] or "").lower() == "mil" else 1)


def split_designators(value: str) -> list[str]:
    return [d.strip() for d in re.split(r"[,，;；、/\s]+", value) if d.strip()]


def is_dnp(value: str) -> bool:
    return value.strip().lower() in {"yes", "y", "true", "1", "dnp", "do not populate", "是", "不贴装"}


def is_non_model_element(designator: str) -> bool:
    return bool(re.match(r"^(TP|FID|MH)\d+", designator.strip(), flags=re.I))


@contextmanager
def _package(input_path):
    path = Path(input_path).expanduser().resolve()
    if path.is_dir():
        yield path
        return
    if not path.is_file() or path.suffix.lower() != ".zip":
        raise InputError(f"找不到交换目录或 ZIP {path}")
    try:
        # Read directly from the archive. No member is ever extracted to disk.
        with zipfile.ZipFile(path) as archive:
            seen = set()
            for info in archive.infolist():
                name = info.filename
                member = PureWindowsPath(name)
                if (member.anchor or "\\" in name or ":" in name or ".." in member.parts
                        or stat.S_ISLNK(info.external_attr >> 16) or member in seen
                        or any(part.endswith((" ", ".")) for part in member.parts)):
                    raise InputError(f"ZIP 含不安全或重复路径 {name!r}")
                seen.add(member)
            if len(seen) > 10000 or sum(i.file_size for i in archive.infolist()) > 512 * 1024**2:
                raise InputError("ZIP 超过 10000 项或 512 MiB 展开限制")
            root = zipfile.Path(archive)
            entries = [p for p in root.iterdir() if p.name not in ("__MACOSX", ".DS_Store")]
            yield entries[0] if len(entries) == 1 and entries[0].is_dir() else root
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:
        raise InputError(f"无法读取 ZIP {exc}") from exc


def _files(folder, prefix=""):
    for entry in folder.iterdir():
        name = prefix + entry.name
        if isinstance(entry, Path) and (entry.is_symlink() or entry.resolve() != entry):
            raise InputError(f"交换包不接受链接 {name}")
        if entry.is_file():
            yield name, entry
        elif entry.is_dir():
            yield from _files(entry, name + "/")


def _discover(folder, warnings):
    files = dict(_files(folder))
    roles = {
        "outline": ((".gbr", ".gerber", ".gko", ".gm1"), r"outline|boardoutline|\.gko$|板框"),
        "drill": ((".drl", ".xln", ".txt"), r"drill|钻孔|\.drl$|\.xln$"),
        "bom": ((".csv", ".tsv", ".xlsx"), r"bom|物料|采购"),
        "pnp": ((".csv", ".tsv", ".xlsx"), r"pnp|placement|pick.*place|坐标|贴片|元件位置"),
    }
    found = {}
    for role, (suffixes, pattern) in roles.items():
        options = [n for n in files if n.lower().endswith(suffixes)]
        hits = [n for n in options if re.search(pattern, n, re.I)]
        if not hits and role in ("outline", "drill"):
            hits = options
        if len(hits) == 1:
            found[role] = hits[0]
        else:
            warnings.append(f"{role} 文件缺失或不唯一 {hits}")
    return found, {k: files[n] for k, n in found.items()}


_ALIASES = {
    "Designator": ("refdes", "ref", "reference", "designators", "位号", "元件位号", "元件编号", "标号"),
    "Mid X": ("x", "x_mm", "center-x", "中心x", "x坐标", "坐标x", "中心坐标x", "中心点x"),
    "Mid Y": ("y", "y_mm", "center-y", "中心y", "y坐标", "坐标y", "中心坐标y", "中心点y"),
    "Rotation": ("rot", "rotation_deg", "rotation(°)", "angle", "角度", "旋转", "旋转角度", "旋转角度(°)"),
    "Layer": ("side", "层", "层别", "所在层", "板面", "面"),
    "Footprint": ("package", "封装", "封装名称", "封装名"),
    "Manufacturer Part": ("mpn", "manufacturer part number", "manufacturer part#", "厂家型号", "制造商型号", "型号", "器件型号"),
    "Manufacturer": ("brand", "厂家", "制造商", "品牌"),
    "Supplier Part": ("lcsc", "lcsc part", "lcsc part #", "lcsc part number", "supplier part number",
                      "立创编号", "立创料号", "立创商城编号", "供应商编号", "供应商料号", "物料编码"),
    "Value": ("name", "名称", "值", "参数", "元件值"), "Comment": ("备注", "描述"), "DNP": ("不贴装",),
}


def _norm(name):
    return re.sub(r"[\s_-]", "", name.casefold()).removesuffix("(mm)").removesuffix("（mm）")


def _column_map(headers, custom):
    columns = {_norm(h): h for h in headers}
    mapping = {}
    aliases = {}
    for key, names in _ALIASES.items():
        for name in (key, *names):
            aliases[_norm(name)] = key
            if _norm(name) in columns:
                mapping.setdefault(key, columns[_norm(name)])
    for key, header in custom.items():
        if key in headers and _norm(header) in aliases and header not in headers:
            key, header = header, key
        if _norm(key) not in aliases or header not in headers:
            raise InputError(f"列映射无效 {key} → {header}")
        mapping[aliases[_norm(key)]] = header
    return mapping


def _table(path, role, custom):
    rows, headers = read_bom(path, with_headers=True)
    mapping = _column_map(headers, custom)
    needed = ["Designator"] if role == "bom" else ["Designator", "Mid X", "Mid Y", "Layer", "Rotation"]
    missing = [name for name in needed if name not in mapping]
    return rows, headers, mapping, missing


def _mapped(path, role, mapping):
    rows, _, columns, missing = _table(path, role, mapping.get(role, {}))
    if missing:
        raise InputError(f"{role} 缺少列映射 {missing}")
    if role == "pnp" and columns["Mid X"] == columns["Mid Y"]:
        raise InputError("X 与 Y 不能映射到同一列")
    return [{key: row[header] for key, header in columns.items()} for row in rows]


def preview_exchange_package(input_path):
    warnings = []
    with _package(input_path) as folder:
        names, paths = _discover(folder, warnings)
        result = dict(files=names, headers={}, column_mapping={}, samples={}, outline=None, warnings=warnings)
        for role in ("bom", "pnp"):
            if role in paths:
                try:
                    rows, headers, mapping, missing = _table(paths[role], role, {})
                    result["headers"][role] = headers
                    result["column_mapping"][role] = mapping
                    result["samples"][role] = rows[:5]
                    if not rows:
                        warnings.append(f"{role} 表格无数据")
                    if missing:
                        warnings.append(f"{role} 需要手动映射 {missing}")
                except (InputError, ValueError) as exc:
                    warnings.append(str(exc))
        try:
            if "outline" in paths:
                result["outline"] = parse_gerber_outline(paths["outline"])
            result["board_thickness_mm"] = _thickness(folder)[1]
        except (InputError, ValueError) as exc:
            warnings.append(str(exc))
        return result


# ---------------------------------------------------------------------------
# Gerber (restricted linear outline) parser
# ---------------------------------------------------------------------------

def parse_gerber_outline(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        text = path.read_text(encoding="latin-1")
    unit = "mm"
    m = re.search(r"%MO(MM|IN)\*%", text)
    if m:
        unit = "mm" if m.group(1) == "MM" else "inch"
    m = re.search(r"%FS([LT])[AI]?X(\d)(\d)Y(\d)(\d)\*%", text)
    if not m:
        raise InputError(f"Gerber 缺少或不支持 FS 格式声明：{path.name}")
    zero_mode, xi, xd, yi, yd = m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5))
    if xi != yi or xd != yd:
        raise InputError("Phase 1 Gerber 解析器不支持 X/Y 格式不同的文件")
    unit_factor = 25.4 if unit == "inch" else 1.0

    def coord(raw: str) -> float:
        if "." in raw:
            val = float(raw)
        elif zero_mode == "L":
            val = int(raw) / (10 ** xd)
        else:  # trailing zero omission
            sign = -1 if raw.startswith("-") else 1
            digits = raw.lstrip("+-")
            val = sign * int(digits.ljust(xi + xd, "0")) / (10 ** xd)
        return round(val * unit_factor, 6)

    segments: list[dict[str, list[float]]] = []
    cur_x: float | None = None
    cur_y: float | None = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("%FS", "%MO", "%LP", "%TF", "%TD", "%TA", "%TO", "G04")):
            continue
        if line.startswith("D") and re.fullmatch(r"D(\d+)\*", line):
            continue
        if line in ("G01*", "G1*"):
            continue
        if line.startswith("%"):
            continue
        if line.startswith("M02"):
            break
        mm = re.fullmatch(r"(?:X([+-]?[\d.]+))?(?:Y([+-]?[\d.]+))?(?:I([+-]?[\d.]+))?(?:J([+-]?[\d.]+))?D0?([123])\*", line)
        if not mm:
            raise InputError(f"Gerber 含 Phase 1 解析器不支持的语句：{line[:80]}")
        gx, gy, gi, gj, op = mm.groups()
        if gi is not None or gj is not None:
            raise InputError("Phase 1 Gerber 解析器不支持圆弧（I/J）；需要生产级解析库或后续实现")
        nx = coord(gx) if gx is not None else cur_x
        ny = coord(gy) if gy is not None else cur_y
        if nx is None or ny is None:
            raise InputError("Gerber 坐标在 X/Y 同时确定前即被使用")
        if op == "1":
            if cur_x is None or cur_y is None:
                raise InputError("Gerber 在移动前直接绘制")
            segments.append({"start": [cur_x, cur_y], "end": [nx, ny]})
        cur_x, cur_y = nx, ny
    return rectangular_outline(segments, unit)


def rectangular_outline(segments, unit="mm"):
    if not segments:
        raise InputError("未找到板框线段")
    tol = 1e-3
    ordered = [segments[0]]
    remaining = segments[1:]
    while remaining:
        last_end = ordered[-1]["end"]
        found = None
        for i, seg in enumerate(remaining):
            s, e = seg["start"], seg["end"]
            if abs(s[0] - last_end[0]) <= tol and abs(s[1] - last_end[1]) <= tol:
                found = (i, False)
                break
            if abs(e[0] - last_end[0]) <= tol and abs(e[1] - last_end[1]) <= tol:
                found = (i, True)
                break
        if found is None:
            raise InputError("Gerber 板框线段不能组成单一闭合轮廓")
        i, reverse = found
        seg = remaining.pop(i)
        if reverse:
            seg = {"start": seg["end"], "end": seg["start"]}
        ordered.append(seg)
    if abs(ordered[-1]["end"][0] - ordered[0]["start"][0]) > tol or abs(ordered[-1]["end"][1] - ordered[0]["start"][1]) > tol:
        raise InputError("Gerber 板框不闭合")
    xs = [p for seg in ordered for p in (seg["start"][0], seg["end"][0])]
    ys = [p for seg in ordered for p in (seg["start"][1], seg["end"][1])]
    bbox_min = [round(min(xs), 6), round(min(ys), 6)]
    bbox_max = [round(max(xs), 6), round(max(ys), 6)]
    width = round(bbox_max[0] - bbox_min[0], 6)
    height = round(bbox_max[1] - bbox_min[1], 6)
    # Phase 1 board generator understands rectangular, axis-aligned outlines only.
    rectilinear = all(abs(seg["start"][0] - seg["end"][0]) <= tol or abs(seg["start"][1] - seg["end"][1]) <= tol for seg in ordered)
    corners = {(bbox_min[0], bbox_min[1]), (bbox_min[0], bbox_max[1]), (bbox_max[0], bbox_min[1]), (bbox_max[0], bbox_max[1])}
    vertices = {tuple(round(x, 6) for x in seg["start"]) for seg in ordered}
    is_axis_rect = len(ordered) == 4 and len(corners) == 4 and rectilinear and vertices == corners
    if not is_axis_rect:
        raise InputError("Phase 1 Gerber 板框暂只支持轴对齐矩形（4 条直线边）。当前轮廓不是矩形，拒绝静默近似。")
    return {
        "unit": unit,
        "closed": True,
        "outline_kind": "rectangle",
        "segments": ordered,
        "vertices": [seg["start"] for seg in ordered],
        "bbox": {"min": bbox_min, "max": bbox_max},
        "width_mm": width,
        "height_mm": height,
    }


# ---------------------------------------------------------------------------
# Excellon parser
# ---------------------------------------------------------------------------

def parse_excellon(path: Path, ignore_slots: bool = False) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8", errors="replace")
    unit = "mm"
    tools: dict[str, float] = {}
    holes: list[dict[str, Any]] = []
    current_tool = "1"
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("METRIC"):
            unit = "mm"
            continue
        if line.startswith("INCH"):
            unit = "inch"
            continue
        if line in ("M48", "FMAT,2", "G90", "G05", "%", "T0"):
            continue
        tm = re.fullmatch(r"T(\d+)C([\d.]+)", line)
        if tm:
            tools[tm.group(1)] = float(tm.group(2))
            continue
        tm = re.fullmatch(r"T(\d+)", line)
        if tm:
            current_tool = tm.group(1)
            continue
        if line == "M30":
            break
        if "G85" in line:
            if ignore_slots:
                continue
            raise InputError("Phase 1 Excellon 解析器暂不支持 G85 槽孔；如只需圆孔可启用 ignore_slots（将跳过槽孔）")
        hm = re.fullmatch(r"X([+-]?[\d.]+)Y([+-]?[\d.]+)", line)
        if hm:
            if "." not in hm.group(1) or "." not in hm.group(2):
                raise InputError("Phase 1 Excellon 解析器要求坐标带小数点（不支持省略小数点的格式）")
            x, y = float(hm.group(1)), float(hm.group(2))
            dia = float(tools.get(current_tool, 0.0))
            if unit == "inch":
                x, y, dia = x * 25.4, y * 25.4, dia * 25.4
            if current_tool not in tools:
                raise InputError(f"Excellon 坐标使用了未定义的工具 T{current_tool}")
            holes.append({"x_raw_mm": round(x, 6), "y_raw_mm": round(y, 6), "diameter_mm": round(dia, 6), "tool": current_tool})
            continue
        raise InputError(f"Excellon 含 Phase 1 解析器不支持的语句：{line[:80]}")
    return holes


# ---------------------------------------------------------------------------
# Package parsing
# ---------------------------------------------------------------------------

def _fingerprint(folder: Path) -> str:
    h = hashlib.sha256()
    for rel, p in sorted(_files(folder)):
        h.update(rel.encode("utf-8"))
        h.update(b"\0")
        h.update(p.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


def _thickness(folder, default=None):
    manifest_path = folder / "package.json"
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise InputError(f"package.json 不是有效 JSON：{exc}") from exc
    else:
        manifest = {}
    if not isinstance(manifest, dict):
        raise InputError("package.json 需要 JSON 对象")
    thickness = manifest.get("board_thickness_mm", default)
    if thickness is None:
        raise InputError("通用交换包必须在 package.json 中提供 board_thickness_mm（Gerber/Excellon 无法推导介质总厚度）")
    try:
        thickness = float(thickness)
    except (TypeError, ValueError) as exc:
        raise InputError("package.json 的 board_thickness_mm 必须是数字（mm）") from exc
    if not math.isfinite(thickness) or thickness <= 0:
        raise InputError("board_thickness_mm 必须大于 0")
    return manifest, thickness


def parse_package(input_path: str | Path, column_mapping=None) -> DesignSnapshot:
    with _package(input_path) as folder:
        return _parse_folder(folder, column_mapping or {})


def _parse_folder(folder, mapping, default_thickness=None):
    manifest, thickness = _thickness(folder, default_thickness)
    issues = []
    _, paths = _discover(folder, issues)
    if issues:
        raise InputError("，".join(issues))
    outline = parse_gerber_outline(paths["outline"])
    raw_holes = parse_excellon(paths["drill"])
    bom_rows = _mapped(paths["bom"], "bom", mapping)
    place_rows = _mapped(paths["pnp"], "pnp", mapping)

    bx0, by0 = outline["bbox"]["min"]
    bx1, by1 = outline["bbox"]["max"]
    cx = round((bx0 + bx1) / 2.0, 6)
    cy = round((by0 + by1) / 2.0, 6)

    holes = [
        Hole(x_mm=round(h["x_raw_mm"] - cx, 6), y_mm=round(h["y_raw_mm"] - cy, 6), diameter_mm=h["diameter_mm"], tool=h["tool"])
        for h in raw_holes
    ]
    # Record holes that fall outside the rectangle so malformed input is visible.
    warnings: list[str] = []
    if "board_thickness_mm" not in manifest:
        warnings.append(f"未提供板厚，暂用 {thickness:g} mm，请核实后在 package.json 写入 board_thickness_mm。")
    for h in holes:
        if abs(h.x_mm) > outline["width_mm"] / 2 + 1e-6 or abs(h.y_mm) > outline["height_mm"] / 2 + 1e-6:
            warnings.append(f"钻孔 ({h.x_mm}, {h.y_mm}) 落在板框外，SolidCraft 布尔结果需人工检查")

    bom_by_ref: dict[str, dict[str, str]] = {}
    for row in bom_rows:
        for ref in split_designators(row.get("Designator", "")):
            if ref in bom_by_ref:
                warnings.append(f"BOM 中位号 {ref} 重复出现，保留首次记录")
                continue
            bom_by_ref[ref] = row

    instances: list[Instance] = []
    excluded: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in place_rows:
        ref = row.get("Designator", "").strip()
        if not ref:
            continue
        if ref in seen:
            warnings.append(f"坐标文件中位号 {ref} 重复出现，忽略后续记录")
            continue
        seen.add(ref)
        if is_dnp(row.get("DNP", "")) or is_dnp(bom_by_ref.get(ref, {}).get("DNP", "")):
            excluded.append({"refdes": ref, "reason": "dnp"})
            continue
        if is_non_model_element(ref):
            excluded.append({"refdes": ref, "reason": "non_model_element"})
            continue
        bom = bom_by_ref.get(ref, {})
        side_raw = row.get("Layer", row.get("Side", "")).strip().upper()
        if side_raw in ("B", "BOTTOM", "BOT", "BOTTOMLAYER", "BOTTOM LAYER", "底", "底面", "底层"):
            side = "bottom"
        elif side_raw in ("T", "TOP", "TOPLAYER", "TOP LAYER", "顶", "顶面", "顶层"):
            side = "top"
        else:
            raise InputError(f"位号 {ref} 的层字段无法识别：{side_raw!r}（应为 T/B 或 TOP/BOTTOM）")
        try:
            x_raw = strip_units(row["Mid X"])
            y_raw = strip_units(row["Mid Y"])
            rot = strip_units(row["Rotation"])
        except InputError as exc:
            raise InputError(f"位号 {ref} 坐标/旋转字段无效：{exc}") from exc
        footprint = (row.get("Footprint") or bom.get("Footprint") or "").strip()
        supplier_part = (row.get("Supplier Part") or bom.get("Supplier Part") or "").strip()
        manufacturer_part = (row.get("Manufacturer Part") or bom.get("Manufacturer Part") or "").strip()
        if not manufacturer_part and not supplier_part:
            warnings.append(f"位号 {ref} 缺少厂家型号与供应商料号，身份不完整")
        inst = Instance(
            instance_id=ref,
            refdes=ref,
            side=side,
            x_mm=round(x_raw - cx, 6),
            y_mm=round(y_raw - cy, 6),
            rotation_deg=rot,
            footprint=footprint,
            supplier_part=supplier_part,
            manufacturer_part=manufacturer_part,
            manufacturer=(bom.get("Manufacturer") or row.get("Manufacturer") or "").strip(),
            value=(row.get("Value") or bom.get("Value") or bom.get("Comment") or "").strip(),
            identity_complete=bool(manufacturer_part or supplier_part),
        )
        instances.append(inst)

    if not instances:
        raise InputError("输入包没有可建模的器件实例（可能全部为 DNP/非器件元素或坐标文件为空）")

    placement_refs = seen
    bom_refs = set(bom_by_ref)
    bom_without_placement = sorted(bom_refs - placement_refs)
    placement_without_bom = sorted(ref for ref in placement_refs - bom_refs)

    snapshot = DesignSnapshot(
        schema_version="1.0",
        source_adapter="generic_exchange_package",
        source_name=str(manifest.get("name") or folder.name),
        source_fingerprint=_fingerprint(folder),
        created_at=utc_now(),
        board=Board(
            width_mm=outline["width_mm"],
            height_mm=outline["height_mm"],
            thickness_mm=thickness,
            holes=holes,
            outline_kind=outline["outline_kind"],
            source_bbox_min=[bx0, by0],
            source_bbox_max=[bx1, by1],
            source_outline_closed=True,
        ),
        instances=instances,
        excluded_instances=excluded,
        warnings=warnings,
        bom_without_placement=bom_without_placement,
        placement_without_bom=placement_without_bom,
    ).finalize_revision()
    return snapshot
