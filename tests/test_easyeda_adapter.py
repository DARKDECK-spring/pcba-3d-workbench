from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path

from pcba_workbench.adapters.easyeda_pro import normalize_raw
from pcba_workbench.errors import InputError

ROOT = Path(__file__).resolve().parents[1]


def _raw() -> dict:
    return {
        "currentProject": {"uuid": "p1", "friendlyName": "2027-test", "name": "test/2027-test"},
        "currentPcb": {"uuid": "pcb3", "name": "PCB3", "parentBoardName": "Board1"},
        "stackup": {"unit": "mil", "totalThickness": 62.994},
        "outlinePolylines": [{"source": ["R", 0, 0, 3149.6063, 3149.6063, 0, 157.4803]}],
        "outlineLines": [], "outlineArcs": [],
        "components": [
            {"designator": "CN1", "uniqueId": "u1", "footprint": {"name": "CONN-TH_XT30PW-M"}, "layer": 1,
             "x": 565, "y": -320, "rotation": 180, "addIntoBom": True, "manufacturer": "ACME",
             "manufacturerId": "XT30", "supplierId": "C431092", "model3D": {"name": "m1"}, "padCount": 4,
             "otherProperty": {"Value": "XT30"}},
            {"designator": "U11", "uniqueId": "u2", "footprint": {"name": "CORE-MODULE"}, "layer": 2,
             "x": 1000, "y": 1000, "rotation": 270, "addIntoBom": True, "manufacturer": "",
             "manufacturerId": "", "supplierId": "", "model3D": {"name": "m2"}, "padCount": 20,
             "otherProperty": {}},
        ],
        "padsCount": 24, "viasCount": 0,
    }


class EasyEDAProAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT, prefix="eda-unit-")))

    def test_normalize_rounded_board_and_instances(self) -> None:
        snap = normalize_raw(_raw())
        b = snap.board
        self.assertEqual(b.outline_kind, "rounded_rectangle")
        self.assertAlmostEqual(b.width_mm, 80.0, places=5)
        self.assertAlmostEqual(b.height_mm, 80.0, places=5)
        self.assertAlmostEqual(b.corner_radius_mm, 4.0, places=5)
        self.assertAlmostEqual(b.thickness_mm, 1.600048, places=6)
        self.assertEqual(b.source_bbox_min, [0.0, -80.0])
        self.assertAlmostEqual(b.source_bbox_max[0], 80.0, places=5)
        self.assertAlmostEqual(b.source_bbox_max[1], 0.0, places=5)
        self.assertEqual(snap.source_adapter, "easyeda_pro")
        self.assertEqual(snap.source_name, "2027-test")
        self.assertEqual(len(snap.instances), 2)
        cn1, u11 = snap.instances
        self.assertEqual((cn1.instance_id, cn1.refdes, cn1.side, cn1.rotation_deg), ("u1", "CN1", "top", 180.0))
        self.assertAlmostEqual(cn1.x_mm, 565 * 0.0254 - 40.0, places=6)
        self.assertAlmostEqual(cn1.y_mm, -320 * 0.0254 + 40.0, places=6)
        self.assertEqual((u11.refdes, u11.side, u11.rotation_deg), ("U11", "bottom", 270.0))
        self.assertFalse(u11.identity_complete)
        self.assertTrue(any("U11" in w and "身份不完整" in w for w in snap.warnings))
        self.assertTrue(snap.content_hash and snap.revision_id)

    def test_drill_file_mounting_hole_extraction(self) -> None:
        drill = self.tmp / "board.drl"
        drill.write_text("M48\nFMAT,2\nMETRIC,TZ\nT1C3.100\nT2C1.000\n%\nG90\nT1\nX44.000Y-20.000\nT2\nX50.000Y-30.000\nM30\n", encoding="utf-8")
        snap = normalize_raw(_raw(), drill)
        self.assertEqual(len(snap.board.holes), 1)
        self.assertAlmostEqual(snap.board.holes[0].diameter_mm, 3.1, places=6)
        self.assertAlmostEqual(snap.board.holes[0].x_mm, 4.0, places=6)
        self.assertAlmostEqual(snap.board.holes[0].y_mm, 20.0, places=6)

    def test_unsupported_outline_rejected(self) -> None:
        raw = copy.deepcopy(_raw())
        raw["outlineArcs"] = [{"id": "a1"}]
        with self.assertRaises(InputError):
            normalize_raw(raw)
        raw2 = copy.deepcopy(_raw())
        raw2["outlinePolylines"].append({"source": ["R", 0, 0, 1, 1, 0, 0]})
        with self.assertRaises(InputError):
            normalize_raw(raw2)


if __name__ == "__main__":
    unittest.main()
