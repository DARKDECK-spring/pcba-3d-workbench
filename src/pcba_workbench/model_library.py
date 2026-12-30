"""Part model resolution, parametric approximation recipes and the normalized cache.

Phase 1 scope: parametric approximation families loaded from
`knowledge/parametric_families.json`. Every generated part is explicitly
`approx_unverified`; no generated geometry is ever marked verified.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .adapters.solidcraft_cli import SolidCraftCLI
from .custom_models import list_custom_models, match_custom_model, read_custom_model, safe_path
from .domain import Instance, Status, canonical_json, utc_now
from .errors import ModelResolveError, WorkbenchError

RECIPE_VERSION = "1"
DEFAULT_KNOWLEDGE_PATH = Path(__file__).resolve().parents[2] / "knowledge" / "parametric_families.json"


@dataclass
class Resolution:
    instance_id: str
    refdes: str
    status: Status
    model_key: str = ""
    family: str = ""
    label: str = ""
    params: dict[str, Any] = field(default_factory=dict)
    reason: str = ""
    source_kind: str = ""
    source: str = ""
    port_direction: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ModelCache:
    cache_root: Path

    def part_paths(self, manifest: dict[str, Any]) -> tuple[Path, Path | None]:
        if manifest["source_kind"] == "manufacturer_step":
            base = self.cache_root.parent / "custom_models" / manifest["model_key"] / "v1"
            return base / "part.step", base / "part.sc" if "sc" in manifest["files"] else None
        base = self.cache_root / manifest["model_key"] / manifest["model_version"]
        return base / manifest["files"]["step"], base / manifest["files"]["sc"]


class KnowledgeError(WorkbenchError):
    pass


class ModelLibrary:
    def __init__(self, knowledge_path: str | Path | None, cache_root: str | Path, solidcraft: SolidCraftCLI):
        self.knowledge_path = Path(knowledge_path or DEFAULT_KNOWLEDGE_PATH).resolve()
        try:
            self.knowledge = json.loads(self.knowledge_path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError as exc:
            raise KnowledgeError(f"参数化器件族知识文件不存在：{self.knowledge_path}") from exc
        except json.JSONDecodeError as exc:
            raise KnowledgeError(f"参数化器件族知识文件不是有效 JSON：{exc}") from exc
        self.knowledge_version = str(self.knowledge.get("version", "0"))
        self.source_label = f"knowledge/{self.knowledge_path.name}@{self.knowledge_version}"
        self.cache = ModelCache(Path(cache_root))
        self.workspace = self.cache.cache_root.resolve().parent.parent
        self.solidcraft = solidcraft
        self._chip_re = re.compile(self.knowledge["chip"]["footprint_regex"])
        self._qfn_re = re.compile(self.knowledge["qfn"]["footprint_regex"])
        self._qfn_l_re = re.compile(self.knowledge["qfn"]["length_regex"])
        self._qfn_w_re = re.compile(self.knowledge["qfn"]["width_regex"])
        self._qfn_h_re = re.compile(self.knowledge["qfn"]["height_regex"])
        self._usb_re = re.compile(self.knowledge["usb_c"]["footprint_regex"])
        self._led_re = re.compile(self.knowledge["led_chip"]["footprint_regex"])
        self._smd_cap_re = re.compile(self.knowledge["smd_cap"]["footprint_regex"])
        self._box_families: dict[str, dict[str, Any]] = {}
        for family in ("soic", "sot223", "smd_diode", "inductor_smd", "qfp", "bga", "crystal_smd"):
            if family not in self.knowledge:
                continue
            cfg = self.knowledge[family]
            self._box_families[family] = {
                "regex": re.compile(cfg["footprint_regex"]),
                "l": re.compile(cfg.get("length_regex", self._qfn_l_re)),
                "w": re.compile(cfg.get("width_regex", self._qfn_w_re)),
                "h": re.compile(cfg.get("height_regex", self._qfn_h_re)),
                "default_h": float(cfg["default_height_mm"]),
            }
        self._pin_header_cfg = self.knowledge["pin_header"]
        self._pin_header_re = re.compile(self._pin_header_cfg["footprint_regex"])
        self._pin_count_re = re.compile(self._pin_header_cfg["pin_count_regex"])
        self._pitch_re = re.compile(self._pin_header_cfg["pitch_regex"])
        self._xh_cfg = self.knowledge["xh_connector"]
        self._xh_re = re.compile(self._xh_cfg["footprint_regex"])
        self._xt30_cfg = self.knowledge["xt30"]
        self._xt30_re = re.compile(self._xt30_cfg["footprint_regex"])
        self._slide_switch_cfg = self.knowledge["slide_switch"]
        self._slide_switch_re = re.compile(self._slide_switch_cfg["footprint_regex"])

    # ------------------------------------------------------------------
    # Resolution (does not generate geometry)
    # ------------------------------------------------------------------

    def _key(self, family: str, params: dict[str, Any], slug: str) -> str:
        digest = hashlib.sha256(canonical_json({"recipe": RECIPE_VERSION, "family": family, "params": params}).encode("utf-8")).hexdigest()[:8]
        return f"approx-{slug}-{digest}"

    @staticmethod
    def _num(value: float) -> str:
        return f"{value:.3f}".rstrip("0").rstrip(".").replace(".", "p")

    def _industrial(self, instance, footprint):
        for family in ("dual_pin_header", "terminal_block", "to_pack", "tact_switch"):
            cfg = self.knowledge.get(family)
            if not cfg:
                continue
            match = re.match(cfg["footprint_regex"], footprint)
            if not match:
                continue
            missing = Resolution(instance.instance_id, instance.refdes, "missing",
                                 reason=f"{footprint} 缺少有效尺寸、针数或间距")
            if family == "to_pack":
                package = match[1].replace("-", "")
                package = cfg["aliases"].get(package, package)
                params = dict(cfg["packages"][package], package=package)
            elif family == "tact_switch":
                length = self._qfn_l_re.search(footprint)
                width = self._qfn_w_re.search(footprint)
                height = self._qfn_h_re.search(footprint)
                pair = re.search(cfg["size_regex"], footprint)
                if length and width:
                    x, y = float(length[1]), float(width[1])
                elif pair:
                    x, y = (float(n) for n in pair.groups() if n)
                else:
                    return missing
                h = float(height[1]) if height else cfg["default_height_mm"]
                params = dict(size_x_mm=x, size_y_mm=y, height_mm=h, height_from_footprint=bool(height),
                              button_height_mm=min(h / 2, cfg["button_height_mm"]), button_diameter_mm=min(x, y) / 2)
            else:
                dual = family == "dual_pin_header"
                count = match if dual else self._pin_count_re.search(footprint)
                pitch_match = re.search(r"[-_]P(\d+(?:\.\d+)?)", footprint)
                if not dual and not pitch_match:
                    pitch_match = re.search(r"[-_](\d+\.\d+)(?=[-_]|$)", footprint)
                if not count or (not dual and not pitch_match):
                    return missing
                pitch = float(pitch_match[1]) if pitch_match else cfg["default_pitch_mm"]
                cols, rows = int(count[1]), 2 if dual else 1
                if not 1 <= cols <= 1000 or pitch <= cfg["pin_size_mm"]:
                    return missing
                params = dict(size_x_mm=cols * pitch, size_y_mm=2 * pitch if dual else cfg["width_mm"],
                              height_mm=cfg["height_mm"], rows=rows, pin_count=cols * rows, pitch_mm=pitch,
                              pin_length_below_mm=cfg["pin_length_below_mm"], pin_size_mm=cfg["pin_size_mm"])
            if not all(math.isfinite(params[k]) and params[k] > 0 for k in ("size_x_mm", "size_y_mm", "height_mm")):
                return missing
            params["anchor"] = "center"
            return Resolution(instance.instance_id, instance.refdes, "approx_unverified",
                              self._key(family, params, family), family, f"{footprint}（参数化近似）", params,
                              "按封装族名义规则生成，未校验", "parametric_approximation", self.source_label)
        return None

    def resolve_instance(self, instance: Instance, project_custom_bindings=None) -> Resolution:
        if project_custom_bindings or self.cache.cache_root.parent.name == "cache":
            model = match_custom_model(self.workspace, instance, project_custom_bindings)
            if model:
                reason = ("STEP 已按用户确认的名义尺寸核对包络" if model["verified"]
                          else "外部 STEP 已测量，厂家名义尺寸尚未确认")
                if "parametric_template" in model:
                    reason = "定制件已按用户确认的模板包络核验" if model["verified"] else "参数化定制件未校验"
                return Resolution(instance.instance_id, instance.refdes, model["status"], model["model_key"],
                                  model["family"], model["label"], model["params"], reason,
                                  model["source_kind"], model["source"])
        footprint = (instance.footprint or "").strip()
        # Preserve the library-qualified ID for bindings and reports. Resolve KiCad
        # chip aliases only after custom matching, using the existing package table.
        chip = re.fullmatch(r"(?:[^:]+:)?(R|C|LED)_?(\d{4})(?:_\d{4}Metric(?:_.*)?)?", footprint)
        if chip:
            footprint = "".join(chip.groups())
        elif ":" in footprint:
            footprint = footprint.rsplit(":", 1)[1]

        m = self._chip_re.fullmatch(footprint)
        if m:
            prefix, package = m.group(1), m.group(2)
            pkg = self.knowledge["chip"]["packages"].get(package)
            if pkg is None:
                return Resolution(instance.instance_id, instance.refdes, "missing", reason=f"封装 {footprint} 属于片式器件族，但知识库没有 {package} 的尺寸规则")
            height = pkg["heights_mm"].get(prefix)
            if height is None:
                return Resolution(instance.instance_id, instance.refdes, "missing", reason=f"封装 {footprint} 缺少 {prefix} 类器件的近似高度规则")
            kind = "resistor" if prefix == "R" else "capacitor"
            params: dict[str, Any] = {
                "package": package,
                "kind": kind,
                "length_mm": pkg["length_mm"],
                "width_mm": pkg["width_mm"],
                "height_mm": height,
                "termination_mm": pkg["termination_mm"],
                "anchor": "center",
            }
            key = self._key("chip", params, f"chip-{package}-{kind}-h{self._num(height)}")
            return Resolution(
                instance_id=instance.instance_id,
                refdes=instance.refdes,
                status="approx_unverified",
                model_key=key,
                family="chip",
                label=f"片式{('电阻' if kind == 'resistor' else '电容')} {package}（参数化近似）",
                params=params,
                reason="无已验证的厂家模型；按封装族名义尺寸生成的参数化近似，未校验",
                source_kind="parametric_approximation",
                source=self.source_label,
            )

        lm = self._led_re.match(footprint)
        if lm:
            package = lm.group(1)
            pkg = self.knowledge["led_chip"]["packages"].get(package)
            if pkg is None:
                return Resolution(instance.instance_id, instance.refdes, "missing", reason=f"LED 封装 {footprint} 无 {package} 尺寸规则")
            params = {
                "package": package, "kind": "led",
                "length_mm": pkg["length_mm"], "width_mm": pkg["width_mm"],
                "height_mm": pkg["height_mm"], "termination_mm": pkg["termination_mm"], "anchor": "center",
            }
            key = self._key("chip", params, f"chip-{package}-led-h{self._num(pkg['height_mm'])}")
            return Resolution(
                instance.instance_id, instance.refdes, "approx_unverified", model_key=key, family="chip",
                label=f"LED {package}（参数化近似）", params=params,
                reason="无已验证的厂家模型；按 LED 封装族名义尺寸生成的参数化近似，未校验",
                source_kind="parametric_approximation", source=self.source_label,
            )

        if self._qfn_re.match(footprint):
            lm = self._qfn_l_re.search(footprint)
            wm = self._qfn_w_re.search(footprint)
            if not lm or not wm:
                return Resolution(instance.instance_id, instance.refdes, "missing", reason=f"QFN/DFN 封装 {footprint} 未包含可解析的 L/W 尺寸，拒绝猜测")
            length = float(lm.group(1))
            width = float(wm.group(1))
            hm = self._qfn_h_re.search(footprint)
            height = float(hm.group(1)) if hm else float(self.knowledge["qfn"]["default_height_mm"])
            if length <= 0 or width <= 0 or height <= 0:
                return Resolution(instance.instance_id, instance.refdes, "missing", reason=f"封装 {footprint} 解析出的尺寸不是正数")
            params = {
                "size_x_mm": length,
                "size_y_mm": width,
                "height_mm": height,
                "height_from_footprint": bool(hm),
                "anchor": "center",
            }
            key = self._key("qfn", params, f"qfn-{self._num(length)}x{self._num(width)}x{self._num(height)}")
            return Resolution(
                instance_id=instance.instance_id,
                refdes=instance.refdes,
                status="approx_unverified",
                model_key=key,
                family="qfn",
                label=f"QFN/DFN {length:g}×{width:g}×{height:g} mm（参数化近似）",
                params=params,
                reason="无已验证的厂家模型；按封装名尺寸与默认高度生成简化外形，未校验" + ("（高度为默认值）" if not hm else ""),
                source_kind="parametric_approximation",
                source=self.source_label,
            )

        if self._usb_re.match(footprint):
            cfg = self.knowledge["usb_c"]
            params = {
                "length_mm": cfg["length_mm"],
                "width_mm": cfg["width_mm"],
                "height_mm": cfg["height_mm"],
                "collar_length_mm": cfg["collar_length_mm"],
                "port_direction": cfg.get("port_direction", "+X"),
                "anchor": "center",
            }
            key = self._key("usb_c", params, f"usb-c-{self._num(cfg['length_mm'])}x{self._num(cfg['width_mm'])}x{self._num(cfg['height_mm'])}")
            return Resolution(
                instance_id=instance.instance_id,
                refdes=instance.refdes,
                status="approx_unverified",
                model_key=key,
                family="usb_c",
                label="USB-C 插座通用外形（参数化近似）",
                params=params,
                reason="无已验证的厂家模型；按通用 USB-C 外形生成的参数化近似，端口方向未经封装校准，未校验",
                source_kind="parametric_approximation",
                source=self.source_label,
                port_direction=cfg.get("port_direction", "+X"),
            )

        for family, cfg in self._box_families.items():
            if not cfg["regex"].match(footprint):
                continue
            lm2, wm2, hm2 = cfg["l"].search(footprint), cfg["w"].search(footprint), cfg["h"].search(footprint)
            if not lm2 or not wm2:
                return Resolution(instance.instance_id, instance.refdes, "missing", reason=f"{family} 封装 {footprint} 未包含可解析的 L/W 尺寸，拒绝猜测")
            length, width = float(lm2.group(1)), float(wm2.group(1))
            height = float(hm2.group(1)) if hm2 else cfg["default_h"]
            if not all(math.isfinite(n) and n > 0 for n in (length, width, height)):
                return Resolution(instance.instance_id, instance.refdes, "missing", reason="封装尺寸无效")
            params = {"size_x_mm": length, "size_y_mm": width, "height_mm": height,
                      "height_from_footprint": bool(hm2), "anchor": "center"}
            prefix = {"soic": "SOIC/SOP", "sot223": "SOT", "smd_diode": "SMD 二极管",
                      "inductor_smd": "贴片电感", "crystal_smd": "贴片晶振"}.get(family, family.upper())
            key = self._key(family, params, f"{family}-{self._num(length)}x{self._num(width)}x{self._num(height)}")
            return Resolution(
                instance.instance_id, instance.refdes, "approx_unverified", model_key=key, family=family,
                label=f"{prefix} {length:g}×{width:g}×{height:g} mm（参数化近似）", params=params,
                reason="无已验证的厂家模型；按封装名 L/W 与标称默认高度生成简化外形，未校验" + ("（高度为默认值）" if not hm2 else ""),
                source_kind="parametric_approximation", source=self.source_label,
            )

        cm = self._smd_cap_re.match(footprint)
        if cm:
            diameter = float(cm.group(1))
            height = float(self.knowledge["smd_cap"]["default_height_mm"])
            if diameter <= 0:
                return Resolution(instance.instance_id, instance.refdes, "missing", reason=f"CAP-SMD 封装 {footprint} 的 BD 直径无效")
            params = {"diameter_mm": diameter, "height_mm": height, "height_from_footprint": False, "anchor": "center"}
            key = self._key("smd_cap", params, f"smd-cap-d{self._num(diameter)}xh{self._num(height)}")
            return Resolution(
                instance.instance_id, instance.refdes, "approx_unverified", model_key=key, family="smd_cap",
                label=f"SMD 电解电容 Ø{diameter:g}×{height:g} mm（参数化近似）", params=params,
                reason="无已验证的厂家模型；按封装 BD 直径与默认高度生成圆柱简化外形，未校验（高度为默认值）",
                source_kind="parametric_approximation", source=self.source_label,
            )

        if not self._slide_switch_re.match(footprint):
            industrial = self._industrial(instance, footprint)
            if industrial:
                return industrial

        if self._pin_header_re.match(footprint):
            cfg = self._pin_header_cfg
            cnt_m = self._pin_count_re.search(footprint)
            pitch_m = self._pitch_re.search(footprint)
            if not cnt_m:
                return Resolution(instance.instance_id, instance.refdes, "missing", reason=f"排针封装 {footprint} 未解析出针数，拒绝猜测")
            count = int(cnt_m.group(1))
            pitch = float(pitch_m.group(1)) if pitch_m else float(cfg["default_pitch_mm"])
            gender = footprint.strip()[-1].upper() if footprint.strip() else "M"
            if gender not in cfg["plastic_height_mm"]:
                gender = "M"
            height = float(cfg["plastic_height_mm"].get(gender, cfg["default_height_mm"]))
            params = {
                "pin_count": count, "pitch_mm": pitch, "width_mm": cfg["width_mm"], "height_mm": height,
                "gender": gender, "end_margin_mm": cfg["end_margin_mm"],
                "pin_shape": "blade" if gender in ("F", "L") else "post",
                "pin_size_x_mm": (cfg["pin_blade_xy_mm"][0] if gender in ("F", "L") else cfg["pin_post_xy_mm"][0]),
                "pin_size_y_mm": (cfg["pin_blade_xy_mm"][1] if gender in ("F", "L") else cfg["pin_post_xy_mm"][1]),
                "pin_length_below_mm": cfg["pin_length_below_mm"], "anchor": "center",
            }
            key = self._key("pin_header", params, f"pin-header-1x{count}p-p{self._num(pitch)}-{gender.lower()}")
            return Resolution(
                instance.instance_id, instance.refdes, "approx_unverified", model_key=key, family="pin_header",
                label=f"单排直插排针 1×{count}P P{pitch:g} {gender}（参数化近似）", params=params,
                reason="无已验证的厂家模型；按封装名针数/间距、EDA STEP 校准的 0.5 mm 端余量与 2.50 mm 宽、塑高生成简化排针（F/L 扁针、M 方针向下伸出 3 mm），未校验",
                source_kind="parametric_approximation", source=self.source_label,
            )

        xm = self._xh_re.match(footprint)
        if xm:
            count, pitch = int(xm.group(1)), float(xm.group(2))
            cfg = self._xh_cfg
            params = {
                "pin_count": count, "pitch_mm": pitch, "end_margin_mm": cfg["end_margin_mm"],
                "size_x_mm": round(count * pitch + cfg["end_margin_mm"], 6),
                "size_y_mm": cfg["width_mm"], "height_mm": cfg["height_mm"], "anchor": "center",
            }
            key = self._key("xh_connector", params, f"xh-1x{count}p-p{self._num(pitch)}")
            return Resolution(
                instance.instance_id, instance.refdes, "approx_unverified", model_key=key, family="xh_connector",
                label=f"XH 类直插连接器 1×{count}P P{pitch:g}（参数化近似）", params=params,
                reason="无已验证的厂家模型；按针数/间距 + EDA STEP 校准的 2.5 mm 端余量生成包络，宽 5.71 mm、高 7.0 mm，未校验",
                source_kind="parametric_approximation", source=self.source_label,
            )

        if self._xt30_re.match(footprint):
            cfg = self._xt30_cfg
            params = {"size_x_mm": cfg["length_mm"], "size_y_mm": cfg["width_mm"], "height_mm": cfg["height_mm"], "anchor": "center"}
            key = self._key("xt30", params, f"xt30-{self._num(cfg['length_mm'])}x{self._num(cfg['width_mm'])}x{self._num(cfg['height_mm'])}")
            return Resolution(
                instance.instance_id, instance.refdes, "approx_unverified", model_key=key, family="xt30",
                label=f"XT30 电源连接器 {cfg['length_mm']:g}×{cfg['width_mm']:g}×{cfg['height_mm']:g} mm（参数化近似）", params=params,
                reason="无已验证的厂家模型；按 10×8×10 mm 名义包络生成简化块，端口细节未建模、未校验",
                source_kind="parametric_approximation", source=self.source_label,
            )

        if self._slide_switch_re.match(footprint):
            cfg = self._slide_switch_cfg
            params = {
                "length_mm": cfg["length_mm"], "width_mm": cfg["width_mm"], "housing_height_mm": cfg["housing_height_mm"],
                "housing_bottom_above_board_mm": cfg["housing_bottom_above_board_mm"], "housing_top_above_board_mm": cfg["housing_top_above_board_mm"],
                "actuator_length_mm": cfg["actuator_length_mm"], "actuator_width_mm": cfg["actuator_width_mm"],
                "actuator_top_above_board_mm": cfg["actuator_top_above_board_mm"], "pin_count": cfg["pin_count"],
                "pin_spacing_mm": cfg["pin_spacing_mm"], "pin_xy_mm": cfg["pin_xy_mm"],
                "pin_length_below_board_mm": cfg["pin_length_below_board_mm"], "anchor": "center",
            }
            key = self._key("slide_switch", params, f"slide-switch-{self._num(cfg['length_mm'])}x{self._num(cfg['width_mm'])}-top{self._num(cfg['actuator_top_above_board_mm'])}")
            return Resolution(
                instance.instance_id, instance.refdes, "approx_unverified", model_key=key, family="slide_switch",
                label=f"滑动开关 SS12D10G4 {cfg['length_mm']:g}×{cfg['width_mm']:g} mm（EDA STEP 包络近似）", params=params,
                reason="无已验证的厂家模型；按 EDA 导出 STEP 中 U4 真实模型整体包络 12.7×6.7×17.5 mm 重建简化外形（浮置壳体+拨柄+3 引脚），端子/拨柄细节未建模，未校验",
                source_kind="parametric_approximation", source=self.source_label,
            )

        return Resolution(
            instance_id=instance.instance_id,
            refdes=instance.refdes,
            status="missing",
            reason=f"封装 {footprint!r} 未命中 Phase 1 参数化器件族，且无已验证厂家模型；按规则不臆测外形",
        )

    # ------------------------------------------------------------------
    # Parametric recipes
    # ------------------------------------------------------------------

    def expected_bbox(self, family: str, params: dict[str, Any]) -> tuple[list[float], list[float], int]:
        if family == "chip":
            length, width, height = params["length_mm"], params["width_mm"], params["height_mm"]
            return [-length / 2, -width / 2, 0.0], [length / 2, width / 2, height], 3
        if family in self._box_families or family in ("qfn", "xh_connector", "xt30", "tact_switch",
                                                      "to_pack", "dual_pin_header", "terminal_block"):
            sx, sy, h = params["size_x_mm"], params["size_y_mm"], params["height_mm"]
            depth = params.get("pin_length_below_mm", 0.0)
            count = 1 + (params["pin_count"] if depth else 0) + int(family == "tact_switch")
            return [-sx / 2, -sy / 2, -depth], [sx / 2, sy / 2, h], count
        if family == "pin_header":
            count, pitch = int(params["pin_count"]), float(params["pitch_mm"])
            length = count * pitch + float(params.get("end_margin_mm", 0.0))
            width, h, pin_len = params["width_mm"], params["height_mm"], params["pin_length_below_mm"]
            return [-length / 2, -width / 2, -pin_len], [length / 2, width / 2, h], 1 + count
        if family == "slide_switch":
            l, w = params["length_mm"], params["width_mm"]
            return ([-l / 2, -w / 2, -params["pin_length_below_board_mm"]],
                    [l / 2, w / 2, params["actuator_top_above_board_mm"]], 2 + int(params["pin_count"]))
        if family == "smd_cap":
            d, h = params["diameter_mm"], params["height_mm"]
            return [-d / 2, -d / 2, 0.0], [d / 2, d / 2, h], 1
        if family == "usb_c":
            length, width, height = params["length_mm"], params["width_mm"], params["height_mm"]
            collar = params["collar_length_mm"]
            return [-length / 2, -width / 2, 0.0], [length / 2 + collar, width / 2, height], 2
        raise ModelResolveError(f"未知参数化器件族：{family}")

    def part_script(self, family: str, params: dict[str, Any]) -> dict[str, Any]:
        commands: list[dict[str, Any]] = []
        if family == "chip":
            length, width, height, term = params["length_mm"], params["width_mm"], params["height_mm"], params["termination_mm"]
            body_len = length - 2 * term
            if body_len <= 0:
                raise ModelResolveError("片式器件端头长度不小于器件总长，参数无效")
            x0 = -length / 2
            commands.append({"command": "solid.box", "params": {"length": round(body_len, 6), "width": width, "height": height, "corner": [round(-body_len / 2, 6), round(-width / 2, 6), 0], "body_name": "Body"}})
            commands.append({"command": "solid.box", "params": {"length": term, "width": width, "height": height, "corner": [round(x0, 6), round(-width / 2, 6), 0], "body_name": "TermA"}})
            commands.append({"command": "solid.box", "params": {"length": term, "width": width, "height": height, "corner": [round(length / 2 - term, 6), round(-width / 2, 6), 0], "body_name": "TermB"}})
        elif family in self._box_families or family in ("qfn", "xh_connector", "xt30", "tact_switch",
                                                        "to_pack", "dual_pin_header", "terminal_block"):
            sx, sy, h = params["size_x_mm"], params["size_y_mm"], params["height_mm"]
            h -= params.get("button_height_mm", 0)
            commands.append({"command": "solid.box", "params": {"length": sx, "width": sy, "height": h, "corner": [round(-sx / 2, 6), round(-sy / 2, 6), 0], "body_name": "Body"}})
            if family == "tact_switch":
                commands.append({"command": "solid.cylinder", "params": {
                    "diameter": params["button_diameter_mm"], "height": params["button_height_mm"],
                    "base": [0, 0, h], "axis": "Z", "body_name": "Button"}})
            if params.get("pin_length_below_mm"):
                rows, pitch = params.get("rows", 1), params["pitch_mm"]
                cols = params["pin_count"] // rows
                size, depth = params["pin_size_mm"], params["pin_length_below_mm"]
                for i in range(params["pin_count"]):
                    x = (i % cols - (cols - 1) / 2) * pitch
                    y = (i // cols - (rows - 1) / 2) * pitch
                    commands.append({"command": "solid.box", "params": {
                        "length": size, "width": size, "height": depth, "body_name": f"Pin{i+1:02d}",
                        "corner": [round(x - size / 2, 6), round(y - size / 2, 6), -depth]}})
        elif family == "pin_header":
            count, pitch = int(params["pin_count"]), float(params["pitch_mm"])
            length = count * pitch + float(params.get("end_margin_mm", 0.0))
            width, h, pin_len = params["width_mm"], params["height_mm"], params["pin_length_below_mm"]
            px, py = params["pin_size_x_mm"], params["pin_size_y_mm"]
            commands.append({"command": "solid.box", "params": {"length": length, "width": width, "height": h, "corner": [round(-length / 2, 6), round(-width / 2, 6), 0], "body_name": "Body"}})
            for i in range(count):
                x = round((i - (count - 1) / 2.0) * pitch, 6)
                commands.append({"command": "solid.box", "params": {"length": px, "width": py, "height": pin_len, "corner": [round(x - px / 2, 6), round(-py / 2, 6), round(-pin_len, 6)], "body_name": f"Pin{i + 1:02d}"}})
        elif family == "slide_switch":
            l, w = params["length_mm"], params["width_mm"]
            h_bot, h_top = params["housing_bottom_above_board_mm"], params["housing_top_above_board_mm"]
            commands.append({"command": "solid.box", "params": {"length": l, "width": w, "height": round(h_top - h_bot, 6), "corner": [round(-l / 2, 6), round(-w / 2, 6), h_bot], "body_name": "Housing"}})
            al, aw, a_top = params["actuator_length_mm"], params["actuator_width_mm"], params["actuator_top_above_board_mm"]
            commands.append({"command": "solid.box", "params": {"length": al, "width": aw, "height": round(a_top - h_top, 6), "corner": [round(-al / 2, 6), round(-aw / 2, 6), h_top], "body_name": "Actuator"}})
            cnt, spacing, pin_xy, pin_len = params["pin_count"], params["pin_spacing_mm"], params["pin_xy_mm"], params["pin_length_below_board_mm"]
            for i in range(int(cnt)):
                x = round((i - (cnt - 1) / 2.0) * spacing, 6)
                commands.append({"command": "solid.box", "params": {"length": pin_xy, "width": pin_xy, "height": round(h_bot + pin_len, 6), "corner": [round(x - pin_xy / 2, 6), round(-pin_xy / 2, 6), round(-pin_len, 6)], "body_name": f"Pin{i + 1:02d}"}})
        elif family == "smd_cap":
            d, h = params["diameter_mm"], params["height_mm"]
            commands.append({"command": "solid.cylinder", "params": {"diameter": d, "height": h, "base": [0, 0, 0], "axis": "Z", "body_name": "Body"}})
        elif family == "usb_c":
            length, width, height = params["length_mm"], params["width_mm"], params["height_mm"]
            collar = params["collar_length_mm"]
            commands.append({"command": "solid.box", "params": {"length": length, "width": width, "height": height, "corner": [round(-length / 2, 6), round(-width / 2, 6), 0], "body_name": "Body"}})
            # Simplified front collar/shell around the +X port; its ID is provided for recognisability, not dimensional verification.
            collar_w = width * 0.90
            collar_h = height * 0.80
            collar_z = (height - collar_h) / 2
            commands.append({"command": "solid.box", "params": {"length": collar, "width": round(collar_w, 6), "height": round(collar_h, 6), "corner": [round(length / 2, 6), round(-collar_w / 2, 6), round(collar_z, 6)], "body_name": "Collar"}})
        else:
            raise ModelResolveError(f"未知参数化器件族：{family}")
        return {"commands": commands}

    # ------------------------------------------------------------------
    # Cache / generation
    # ------------------------------------------------------------------

    def _load_manifest(self, model_key: str, model_version: str = "v1") -> dict[str, Any] | None:
        base = self.cache.cache_root / model_key / model_version
        mp = base / "manifest.json"
        if not mp.is_file():
            return None
        try:
            return json.loads(mp.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None

    def _manifest_matches(self, manifest: dict[str, Any] | None, resolution: Resolution) -> bool:
        if not manifest:
            return False
        if (manifest.get("model_key") != resolution.model_key or manifest.get("model_version") != "v1"
                or manifest.get("source_kind") != "parametric_approximation"
                or manifest.get("files") != {"script": "part.json", "sc": "part.sc", "step": "part.step"}
                or manifest.get("family") != resolution.family or manifest.get("params") != resolution.params):
            return False
        if manifest.get("recipe_version") != RECIPE_VERSION or manifest.get("status") != "approx_unverified":
            return False
        base = self.cache.cache_root / manifest["model_key"] / manifest["model_version"]
        return (base / manifest["files"]["step"]).is_file() and (base / manifest["files"]["sc"]).is_file()

    def get_or_create(self, resolution: Resolution) -> tuple[dict[str, Any], bool]:
        """Return (manifest, cache_hit). Generates and validates the parametric part on miss."""
        if resolution.source_kind == "manufacturer_step":
            return read_custom_model(self.workspace, resolution.model_key), True
        if resolution.status == "missing" or not resolution.family:
            raise ModelResolveError(f"{resolution.refdes} 无可用模型：{resolution.reason}")
        if resolution.status != "approx_unverified" or resolution.source_kind != "parametric_approximation":
            raise ModelResolveError(f"模型来源或状态不支持 {resolution.status!r}")
        if not re.fullmatch(r"approx-[a-zA-Z0-9_-]+", resolution.model_key):
            raise ModelResolveError("参数化模型键无效")
        base = safe_path(self.cache.cache_root, resolution.model_key, "v1")

        existing = self._load_manifest(resolution.model_key)
        if self._manifest_matches(existing, resolution):
            return existing, True  # type: ignore[return-value]

        if base.exists():
            # Invalidate a corrupt/partial cache entry, only inside our cache root.
            shutil.rmtree(base)
        base.mkdir(parents=True, exist_ok=True)
        script = self.part_script(resolution.family, resolution.params)
        (base / "part.json").write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            self.solidcraft.run_script(
                Path("part.json"),
                cwd=base,
                save=Path("part.sc"),
                outs=[Path("part.step")],
                json_out=Path("part.run.json"),
                results=True,
                quiet=True,
            )
            ev = self.solidcraft.eval_path(base / "part.sc", base / "part.eval.json")
        except Exception as exc:
            raise ModelResolveError(f"{resolution.refdes} 的近似模型 {resolution.model_key} 生成失败：{exc}") from exc

        bodies = ev.get("bodies", [])
        exp_min, exp_max, exp_bodies = self.expected_bbox(resolution.family, resolution.params)
        if not bodies or len(bodies) != exp_bodies:
            raise ModelResolveError(f"近似模型体数量不符：期望 {exp_bodies}，实际 {len(bodies)}")
        if not all(bool(b.get("closed")) for b in bodies):
            raise ModelResolveError("近似模型存在非封闭体，拒绝入库")
        act_min = [min(float(b["bbox"]["min"][i]) for b in bodies) for i in range(3)]
        act_max = [max(float(b["bbox"]["max"][i]) for b in bodies) for i in range(3)]
        max_err = max(
            max(abs(act_min[i] - exp_min[i]), abs(act_max[i] - exp_max[i])) for i in range(3)
        )
        if max_err > 0.05:
            raise ModelResolveError(f"近似模型包围盒与配方不一致（最大误差 {max_err:.4f} mm）")
        manifest: dict[str, Any] = {
            "schema_version": "1.0",
            "model_key": resolution.model_key,
            "model_version": "v1",
            "family": resolution.family,
            "label": resolution.label,
            "status": "approx_unverified",
            "verified": False,
            "approximate": True,
            "source_kind": resolution.source_kind,
            "source": resolution.source,
            "knowledge_version": self.knowledge_version,
            "recipe_version": RECIPE_VERSION,
            "params": resolution.params,
            "port_direction": resolution.port_direction,
            "expected_bbox_mm": {"min": exp_min, "max": exp_max},
            "bbox_mm": {"min": [round(v, 6) for v in act_min], "max": [round(v, 6) for v in act_max]},
            "bbox_max_error_mm": round(max_err, 6),
            "body_count": len(bodies),
            "closed": True,
            "volume_mm3": ev.get("total", {}).get("volume_mm3"),
            "files": {"script": "part.json", "sc": "part.sc", "step": "part.step"},
            "validation": {
                "geometry_matches_recipe": True,
                "note": "仅验证生成几何与配方参数一致；未与厂家数据手册核对，状态保持 approx_unverified。",
            },
            "generated_at": utc_now(),
            "tool": {"name": "solidcraft-cli", "version": self.solidcraft.version()},
        }
        (base / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        return manifest, False

    def base_dir(self, manifest: dict[str, Any]) -> Path:
        return self.cache.part_paths(manifest)[0].parent


def list_parametric_families(knowledge_path=DEFAULT_KNOWLEDGE_PATH):
    data = json.loads(Path(knowledge_path).read_text(encoding="utf-8-sig"))
    return [dict(family=name, version=data["version"], **config)
            for name, config in data.items() if isinstance(config, dict) and "footprint_regex" in config]


def _cache_entry(workspace_dir, key):
    if not re.fullmatch(r"(?:approx|custom)-[a-zA-Z0-9_-]+", key):
        raise ModelResolveError(f"无效模型键 {key!r}")
    folder = "custom_models" if key.startswith("custom-") else "models"
    return safe_path(workspace_dir, "cache", folder, key, "v1")


def inspect_cached_model(workspace_dir, model_key):
    base = _cache_entry(workspace_dir, model_key)
    if model_key.startswith("custom-"):
        return read_custom_model(workspace_dir, model_key)
    try:
        manifest = json.loads(safe_path(base, "manifest.json").read_text(encoding="utf-8-sig"))
    except (ValueError, OSError) as exc:
        raise ModelResolveError(f"无法读取模型 {model_key}") from exc
    if manifest.get("model_key") != model_key or manifest.get("status") != "approx_unverified":
        raise ModelResolveError(f"参数化模型缓存不一致 {model_key}")
    return manifest


def _parametric_keys(workspace_dir):
    root = safe_path(workspace_dir, "cache", "models")
    return sorted(p.parent.parent.name for p in root.glob("approx-*/v1/manifest.json"))


def list_cached_models(workspace_dir):
    return [inspect_cached_model(workspace_dir, k) for k in _parametric_keys(workspace_dir)] + list_custom_models(workspace_dir)


def _referenced_keys(workspace_dir):
    projects = safe_path(workspace_dir, "projects")
    keys = set()
    for pattern in ("*/baseline.json", "*/history/*/baseline.json", "*/custom_bindings.json"):
        for path in projects.glob(pattern):
            try:
                data = json.loads(path.read_text(encoding="utf-8-sig"))
                if path.name == "custom_bindings.json":
                    keys.update(data.values())
                else:
                    for field in ("model_bindings", "object_map", "bindings"):
                        rows = data.get(field, {})
                        for row in rows.values() if isinstance(rows, dict) else rows:
                            keys.add(row.get("model_key", ""))
            except (ValueError, OSError, AttributeError, TypeError) as exc:
                raise ModelResolveError(f"无法确认项目引用，取消清理 {path}") from exc
    return keys


def _remove_entry(workspace_dir, model_key):
    base = _cache_entry(workspace_dir, model_key)
    inspect_cached_model(workspace_dir, model_key)
    size = sum(safe_path(base, p.relative_to(base)).stat().st_size for p in base.rglob("*") if p.is_file())
    shutil.rmtree(base)
    if not any(base.parent.iterdir()):
        base.parent.rmdir()
    return size


def delete_cached_model(workspace_dir, model_key):
    _cache_entry(workspace_dir, model_key)
    if model_key in _referenced_keys(workspace_dir):
        raise ModelResolveError(f"模型仍被项目引用 {model_key}")
    if model_key.startswith("custom-"):
        from .custom_models import forget_unbound_model
        forget_unbound_model(workspace_dir, model_key)
    return _remove_entry(workspace_dir, model_key)


def purge_unused_cache(workspace_dir):
    unused = set(_parametric_keys(workspace_dir)) - _referenced_keys(workspace_dir)
    freed = sum(_remove_entry(workspace_dir, k) for k in sorted(unused))
    return {"deleted_count": len(unused), "freed_bytes": freed}
