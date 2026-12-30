from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from pcba_workbench.adapters.solidcraft_cli import SolidCraftCLI
from pcba_workbench.domain import Instance
from pcba_workbench.model_library import ModelLibrary

ROOT = Path(__file__).resolve().parents[1]


def inst(fp: str, ref: str = "X1") -> Instance:
    return Instance(ref, ref, "top", 0.0, 0.0, 0.0, fp)


class ModelFamilyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cache = cls.enterClassContext(tempfile.TemporaryDirectory(dir=ROOT, prefix="families-"))
        cls.lib = ModelLibrary(ROOT / "knowledge" / "parametric_families.json", Path(cache), SolidCraftCLI(None))

    def test_led_cet236(self) -> None:
        r = self.lib.resolve_instance(inst("LED0603-RD-YELLOW"))
        self.assertEqual((r.status, r.family), ("approx_unverified", "chip"))
        self.assertEqual(r.params["kind"], "led")
        self.assertAlmostEqual(r.params["length_mm"], 1.6)
        self.assertAlmostEqual(r.params["height_mm"], 0.7)
        min_, max_, bodies = self.lib.expected_bbox(r.family, r.params)
        self.assertEqual(bodies, 3)
        self.assertAlmostEqual(max_[2], 0.7)

    def test_box_families_use_footprint_dimensions(self) -> None:
        cases = {
            "SOIC-8_L5.0-W4.0-P1.27-LS6.0-BL-EP2.0": ("soic", 5.0, 4.0, 1.55),
            "SOT-223-3_L6.5-W3.4-P2.30-LS7.0-BR": ("sot223", 6.5, 3.4, 1.6),
            "SMC_L7.1-W6.2-LS8.1-RD": ("smd_diode", 7.1, 6.2, 2.3),
            "IND-SMD_L11.5-W10.0_FXL1040": ("inductor_smd", 11.5, 10.0, 4.0),
        }
        for fp, (family, l, w, h) in cases.items():
            with self.subTest(fp=fp):
                r = self.lib.resolve_instance(inst(fp))
                self.assertEqual((r.status, r.family), ("approx_unverified", family))
                self.assertEqual((r.params["size_x_mm"], r.params["size_y_mm"], r.params["height_mm"]), (l, w, h))
                min_, max_, bodies = self.lib.expected_bbox(r.family, r.params)
                self.assertEqual(bodies, 1)
                self.assertAlmostEqual(max_[0], l / 2)

    def test_smd_cap_cylinder(self) -> None:
        r = self.lib.resolve_instance(inst("CAP-SMD_BD5.0-L5.3-W5.3-FD"))
        self.assertEqual((r.status, r.family), ("approx_unverified", "smd_cap"))
        self.assertEqual(r.params["diameter_mm"], 5.0)
        min_, max_, bodies = self.lib.expected_bbox(r.family, r.params)
        self.assertEqual(bodies, 1)
        self.assertAlmostEqual(max_[0], 2.5)
        self.assertAlmostEqual(min_[0], -2.5)
        self.assertIn("solid.cylinder", self.lib.part_script(r.family, r.params)["commands"][0]["command"])

    def test_unknown_still_missing(self) -> None:
        r = self.lib.resolve_instance(inst("JY61P"))
        self.assertEqual(r.status, "missing")
        self.assertFalse(r.model_key)
        r2 = self.lib.resolve_instance(inst("SOIC-8_NO_DIMS"))
        self.assertEqual(r2.status, "missing")

    def test_pin_headers_use_pin_count_pitch_and_gender_height(self) -> None:
        cases = {
            "HDR-TH_LAIL-PM2.54-20P-L": (20, 2.54, 8.5, "L"),
            "HDR-TH_4P-P2.54-V-F": (4, 2.54, 8.5, "F"),
            "HDR-TH_3P-P2.54-V-M": (3, 2.54, 2.54, "M"),
        }
        for fp, (count, pitch, height, gender) in cases.items():
            with self.subTest(fp=fp):
                r = self.lib.resolve_instance(inst(fp))
                self.assertEqual((r.status, r.family), ("approx_unverified", "pin_header"))
                self.assertEqual((r.params["pin_count"], r.params["pitch_mm"], r.params["height_mm"], r.params["gender"]), (count, pitch, height, gender))
                min_, max_, bodies = self.lib.expected_bbox(r.family, r.params)
                self.assertEqual(bodies, count + 1)
                self.assertAlmostEqual(max_[0] - min_[0], count * pitch + 0.5)
                self.assertAlmostEqual(min_[2], -3.0)
                commands = self.lib.part_script(r.family, r.params)["commands"]
                self.assertEqual(len(commands), count + 1)
                self.assertTrue(all(c["command"] == "solid.box" for c in commands))
                self.assertEqual(r.params["pin_shape"], "post" if gender == "M" else "blade")

    def test_xh_and_xt30_families(self) -> None:
        for fp, count, pitch, length in [
            ("CONN-TH_7P-P2.50_ZHOURI_XH-7PA", 7, 2.5, 20.0),
            ("CONN-TH_4P-P2.50_4PIN", 4, 2.5, 12.5),
        ]:
            with self.subTest(fp=fp):
                r = self.lib.resolve_instance(inst(fp))
                self.assertEqual((r.status, r.family), ("approx_unverified", "xh_connector"))
                self.assertEqual((r.params["pin_count"], r.params["pitch_mm"], r.params["size_x_mm"]), (count, pitch, length))
                min_, max_, bodies = self.lib.expected_bbox(r.family, r.params)
                self.assertEqual(bodies, 1)
                self.assertAlmostEqual(max_[0] - min_[0], length)
        r = self.lib.resolve_instance(inst("CONN-TH_XT30PW-M"))
        self.assertEqual((r.status, r.family), ("approx_unverified", "xt30"))
        min_, max_, bodies = self.lib.expected_bbox(r.family, r.params)
        self.assertEqual(bodies, 1)
        self.assertAlmostEqual(max_[0] - min_[0], 10.0)
        self.assertAlmostEqual(max_[2], 10.0)

    def test_slide_switch_from_eda_step_envelope(self) -> None:
        r = self.lib.resolve_instance(inst("SW-TH_SHOU-HAN_SS12D10G4"))
        self.assertEqual((r.status, r.family), ("approx_unverified", "slide_switch"))
        self.assertEqual((r.params["length_mm"], r.params["width_mm"], r.params["pin_count"]), (12.7, 6.7, 3))
        min_, max_, bodies = self.lib.expected_bbox(r.family, r.params)
        self.assertEqual(bodies, 5)
        self.assertAlmostEqual(min_[0], -6.35)
        self.assertAlmostEqual(max_[0], 6.35)
        self.assertAlmostEqual(min_[1], -3.35)
        self.assertAlmostEqual(max_[2], 12.5)
        self.assertAlmostEqual(min_[2], -5.0)
        commands = self.lib.part_script(r.family, r.params)["commands"]
        self.assertEqual(len(commands), 5)
        self.assertTrue(all(c["command"] == "solid.box" for c in commands))
        self.assertEqual(commands[0]["params"]["body_name"], "Housing")
        self.assertEqual(commands[1]["params"]["body_name"], "Actuator")


if __name__ == "__main__":
    unittest.main()
