"""Binary STL to glTF 2.0. Colours are visual hints inferred from the mesh."""
from __future__ import annotations

import json
import math
import struct
from pathlib import Path

from ..errors import InputError
from . import atomic_output

_FACE = struct.Struct("<12fH")
_VEC = struct.Struct("<3f")
_PALETTE = (("PCB", "#108068", 0.05), ("Metal", "#c9d6e5", 0.55), ("IC", "#455770", 0.05))


def _material(name, color, metallic):
    # glTF baseColorFactor uses linear RGB.
    rgb = [c / 255 for c in bytes.fromhex(color[1:])]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return dict(name=f"{name} {color}", pbrMetallicRoughness=dict(
        baseColorFactor=[*linear, 1.0], metallicFactor=metallic, roughnessFactor=0.65))


def _normal(a, b, c, stored):
    x, y, z = (v - u for u, v in zip(a, b))
    i, j, k = (v - u for u, v in zip(a, c))
    cross = (y*k - z*j, z*i - x*k, x*j - y*i)
    if not any(cross):  # A zero-area facet has no geometric normal.
        cross = stored if any(stored) and all(map(math.isfinite, stored)) else (0, 0, 1)
    length = math.hypot(*cross)
    return tuple(n / length for n in cross)


def _read_mesh(path, thickness):
    groups = [(bytearray(), bytearray()) for _ in _PALETTE]
    with path.open("rb") as stream:
        header = stream.read(84)
        count = int.from_bytes(header[80:], "little")
        if not count or path.stat().st_size != 84 + count * _FACE.size:
            raise InputError("需要非空二进制 STL，三角面计数与文件长度必须一致")
        for _ in range(count):
            raw = stream.read(_FACE.size)
            if len(raw) != _FACE.size:
                raise InputError("STL 三角面不完整")
            face = _FACE.unpack(raw)
            if not all(map(math.isfinite, face[3:12])):
                raise InputError("STL 顶点必须为有限数")
            normal = _normal(face[3:6], face[6:9], face[9:12], face[:3])
            z = face[5:12:3]
            if min(z) >= -thickness - 1e-5 and max(z) <= 1e-5:
                group = 0
            elif (normal[2] > 0.9 and min(z) > 0) or (normal[2] < -0.9 and max(z) < -thickness):
                group = 2
            else:
                group = 1
            positions, normals = groups[group]
            positions.extend(raw[12:48])
            normals.extend(_VEC.pack(*normal) * 3)
    return count, groups


def export_stl_to_glb(stl_path, out_glb_path, *, board_thickness_mm=1.6) -> dict:
    if not math.isfinite(board_thickness_mm) or board_thickness_mm <= 0:
        raise InputError("板厚须为有限正数")
    source, target = Path(stl_path), Path(out_glb_path)
    if source.resolve() == target.resolve():
        raise InputError("GLB 输出不能覆盖 STL")
    triangles, groups = _read_mesh(source, board_thickness_mm)
    views, accessors, primitives, chunks = [], [], [], []
    size = 0
    for index, (positions, normals) in enumerate(groups):
        if not positions:
            continue
        attributes = {}
        for semantic, data in (("POSITION", positions), ("NORMAL", normals)):
            # Compute bounds from the actual float32 representation in the BIN chunk.
            low, high = [math.inf] * 3, [-math.inf] * 3
            for vector in _VEC.iter_unpack(data):
                for axis, value in enumerate(vector):
                    if value < low[axis]:
                        low[axis] = value
                    if value > high[axis]:
                        high[axis] = value
            attributes[semantic] = len(accessors)
            accessors.append(dict(bufferView=len(views), byteOffset=0, componentType=5126,
                                  count=len(data) // _VEC.size, type="VEC3", min=low, max=high))
            views.append(dict(buffer=0, byteOffset=size, byteLength=len(data), target=34962))
            chunks.append(data)
            size += len(data)  # VEC3 float32 arrays are already four-byte aligned.
        primitives.append(dict(attributes=attributes, material=index, mode=4))
    # Keep per-accessor coordinates in design mm. Convert Z-up mm to Y-up metres at the root.
    q = math.sqrt(0.5)
    doc = dict(asset={"version": "2.0", "generator": "PCBA 3D Workbench"}, scene=0,
               scenes=[dict(nodes=[0])], nodes=[dict(mesh=0, rotation=[-q, 0, 0, q], scale=[0.001]*3)],
               meshes=[dict(primitives=primitives)], materials=[_material(*m) for m in _PALETTE],
               buffers=[dict(byteLength=size)], bufferViews=views, accessors=accessors)
    metadata = json.dumps(doc, allow_nan=False, separators=(",", ":")).encode()
    metadata += b" " * (-len(metadata) % 4)
    length = 28 + len(metadata) + size
    if length > 0xffffffff:
        raise InputError("GLB 超出 32 位长度上限")
    with atomic_output(target) as stream:
        stream.write(struct.pack("<4sIII4s", b"glTF", 2, length, len(metadata), b"JSON"))
        stream.write(metadata)
        stream.write(struct.pack("<I4s", size, b"BIN\0"))
        for chunk in chunks:
            stream.write(chunk)
    return dict(path=str(target), bytes=length, triangles=triangles, primitives=len(primitives),
                format="glb", gltf_version=2)
