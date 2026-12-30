"""First-angle projection sheets from same-scale, non-interlaced RGB(A) snapshots."""
from __future__ import annotations

import re
import struct
import zlib
from pathlib import Path

from .errors import WorkbenchError

_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_INK = b"\x13\x27\x42"
_BLUE = b"\x15\x63\xad"
_RULE = b"\xbb\xce\xdf"
_WHITE = b"\xff\xff\xff"


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def _write_png(path: Path, rows: list[bytearray], description: str = "") -> None:
    header = struct.pack(">IIBBBBB", len(rows[0]) // 3, len(rows), 8, 2, 0, 0, 0)
    data = zlib.compress(b"".join(b"\0" + row for row in rows))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_SIGNATURE + _chunk(b"IHDR", header)
                     + _chunk(b"iTXt", b"Description\0\0\0\0\0" + description.encode("utf-8"))
                     + _chunk(b"IDAT", data) + _chunk(b"IEND", b""))


def _unfilter(kind: int, row: bytes, prev: bytes, stride: int) -> bytes:
    if kind == 0:
        return row
    if kind == 2:
        # Most flat SolidCraft rows differ only at a few edges.
        if not row.strip(b"\0"):
            return prev
        data = bytearray(prev)
        for match in re.finditer(rb"[^\0]", row):
            i = match.start()
            data[i] = (row[i] + prev[i]) & 255
        return bytes(data)
    if kind not in (1, 3, 4):
        raise WorkbenchError(f"未知 PNG 行过滤类型 {kind}")
    data = bytearray(row)
    for i, value in enumerate(row):
        a = data[i - stride] if i >= stride else 0
        if kind == 1:
            predictor = a
        elif kind == 3:
            predictor = (a + prev[i]) // 2
        else:
            b, c = prev[i], prev[i - stride] if i >= stride else 0
            pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
            predictor = a if pa <= pb and pa <= pc else b if pb <= pc else c
        data[i] = (value + predictor) & 255
    return bytes(data)


def _read_png(path: Path) -> tuple[int, list[bytes]]:
    data = path.read_bytes()
    if not data.startswith(_SIGNATURE):
        raise WorkbenchError(f"PNG 文件头错误 {path}")
    pos = 8
    compressed = bytearray()
    header = None
    while pos + 12 <= len(data):
        size, kind = struct.unpack_from(">I4s", data, pos)
        end = pos + 8 + size
        if end + 4 > len(data) or zlib.crc32(data[pos+4:end]) != struct.unpack_from(">I", data, end)[0]:
            raise WorkbenchError(f"PNG 数据块损坏 {path}")
        if kind == b"IHDR" and size == 13:
            header = struct.unpack_from(">IIBBBBB", data, pos + 8)
        elif kind == b"IDAT":
            compressed.extend(data[pos+8:end])
        elif kind == b"IEND":
            break
        pos = end + 4
    else:
        raise WorkbenchError(f"PNG 缺少结束块 {path}")
    if not header or header[2:] not in ((8, 2, 0, 0, 0), (8, 6, 0, 0, 0)):
        raise WorkbenchError(f"需要 8-bit 非交错 RGB/RGBA PNG {path}")
    width, height = header[:2]
    stride = 3 if header[3] == 2 else 4
    pitch = width * stride + 1
    try:
        raw = zlib.decompress(compressed)
    except zlib.error as exc:
        raise WorkbenchError(f"PNG 解压失败 {path}") from exc
    if not width or not height or len(raw) != pitch * height:
        raise WorkbenchError(f"PNG 尺寸错误 {path}")
    rows = []
    prev = bytes(pitch - 1)
    for start in range(0, len(raw), pitch):
        prev = _unfilter(raw[start], raw[start+1:start+pitch], prev, stride)
        if stride == 3:
            rows.append(prev)
            continue
        rgb = bytearray(width * 3)
        for k in range(3):
            rgb[k::3] = prev[k::4]
        for m in re.finditer(rb"[^\xff]", prev[3::4]):
            p, alpha = 3 * m.start(), m[0][0]
            for i in range(p, p + 3):
                rgb[i] = 255 - ((255 - rgb[i]) * alpha + 127) // 255
        rows.append(bytes(rgb))
    return width, rows


def _crop(path: Path) -> list[bytes]:
    width, rows = _read_png(path)
    x0, x1, y0, y1 = width, 0, len(rows), 0
    for y, row in enumerate(rows):
        # Sample both margins separately on every scanline (vertical gradient).
        n = max(1, min(12, width // 8))
        samples = row[:3*n] + row[-3*n:]
        background = bytes(sorted(samples[i::3])[n] for i in range(3))
        if row == background * width:
            continue
        cleaned = bytearray(row)
        r, g, b = background
        for x in range(width):
            i = 3 * x
            if abs(row[i] - r) <= 3 and abs(row[i+1] - g) <= 3 and abs(row[i+2] - b) <= 3:
                cleaned[i:i+3] = _WHITE
            else:
                x0, x1 = min(x0, x), max(x1, x + 1)
                y0, y1 = min(y0, y), y + 1
        rows[y] = bytes(cleaned)
    if y1 <= y0:
        raise WorkbenchError(f"正交视图没有可见前景 {path}")
    return [(_WHITE * (x1 - x0) if row == row[:3] * width else row[3*x0:3*x1]) for row in rows[y0:y1]]


# Five columns, seven bits per column, least significant bit at the top.
_FONT = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-./:%_+()", (
    "7e0909097e 7f49494936 3e41414122 7f4141221c 7f49494941 7f09090901 3e4149497a "
    "7f0808087f 00417f4100 2040413f01 7f08142241 7f40404040 7f020c027f 7f0408107f "
    "3e4141413e 7f09090906 3e4151215e 7f09192946 4649494931 01017f0101 3f4040403f "
    "1f2040201f 3f4038403f 6314081463 0304780403 6151494543 "
    "3e5149453e 00427f4000 4261514946 2141454b31 1814127f10 2745454539 3c4a494930 "
    "0171090503 3649494936 064949291e 0808080808 0060600000 2010080402 0036360000 "
    "2313086462 4040404040 08083e0808 001c224100 0041221c00"
).split(), strict=True))


def compose_three_view_sheet(front_png: Path, top_png: Path, left_png: Path, out_png: Path,
                             title: str, subtitle: str, footer_lines: list[str]) -> Path:
    front, top, left = (_crop(Path(p)) for p in (front_png, top_png, left_png))
    # Preserve the source scale. Centre the common X and Z extents to absorb pixel rounding.
    main_width = max(len(front[0]), len(top[0])) // 3
    side_width = len(left[0]) // 3
    elevation = max(len(front), len(left))
    width = max(1100, main_width + side_width + 200)
    x = (width - main_width - side_width - 100) // 2
    y = 166
    top_y = y + elevation + 100
    footer_y = top_y + len(top) + 52
    height = footer_y + 46 + 25 * len(footer_lines)
    canvas = [bytearray(b"\xf4\xf8\xfc" * width) for _ in range(height)]

    def rect(x: int, y: int, w: int, h: int, color: bytes) -> None:
        line = color * w
        for row in canvas[y:y+h]:
            row[x*3:(x+w)*3] = line

    def label(x: int, y: int, text: str, scale: int, color: bytes) -> None:
        for char in text.upper():
            if x + 6 * scale > width - 30:
                break
            for i, bits in enumerate(bytes.fromhex(_FONT.get(char, ""))):
                for j in range(7):
                    if bits & (1 << j):
                        rect(x + i*scale, y + j*scale, scale, scale, color)
            x += scale * 6

    def panel(name: str, rows: list[bytes], px: int, py: int, w: int, h: int) -> None:
        label(px - 12, py - 42, name, 2, _BLUE)
        rect(px-14, py-14, w+28, h+28, _RULE)
        rect(px-12, py-12, w+24, h+24, _WHITE)
        start = (px + (w - len(rows[0]) // 3) // 2) * 3
        for i, row in enumerate(rows, py + (h - len(rows)) // 2):
            canvas[i][start:start+len(row)] = row

    rect(36, 24, 7, 58, _BLUE)
    label(60, 24, title if title.isascii() else "PCBA / THREE VIEWS", 4, _INK)
    label(60, 66, subtitle if subtitle.isascii() else "FIRST ANGLE PROJECTION", 2, _BLUE)
    rect(36, 98, width - 72, 2, _RULE)
    panel("FRONT", front, x, y, main_width, elevation)
    panel("LEFT", left, x + main_width + 100, y, side_width, elevation)
    panel("TOP", top, x, top_y, main_width, len(top))
    rect(36, footer_y, width - 72, 2, _RULE)
    for i, line in enumerate(footer_lines):
        label(40, footer_y + 20 + 25*i, line, 2, _INK)
    _write_png(Path(out_png), canvas, "\n".join([title, subtitle, *footer_lines]))
    return Path(out_png)
