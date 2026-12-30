from __future__ import annotations

import shutil
import unittest
import tempfile
from pathlib import Path

from pcba_workbench.adapters.exchange_package import parse_package
from pcba_workbench.errors import InputError

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "evals" / "cases" / "phase1-demo"


class ExchangePackageTests(unittest.TestCase):
    def test_parse_v1(self) -> None:
        snap = parse_package(CASES / "input_v1")
        self.assertEqual((snap.board.width_mm, snap.board.height_mm, snap.board.thickness_mm), (100.0, 100.0, 1.6))
        self.assertEqual(len(snap.board.holes), 4)
        self.assertTrue(all(abs(h.diameter_mm - 3.1) < 1e-9 for h in snap.board.holes))
        self.assertEqual(snap.board.outline_kind, "rectangle")
        self.assertEqual(len(snap.instances), 5)
        refs = {i.refdes: i for i in snap.instances}
        self.assertEqual(set(refs), {"U1", "R1", "C1", "C2", "J1"})
        self.assertEqual(refs["R1"].rotation_deg, 90.0)
        self.assertEqual((refs["R1"].x_mm, refs["R1"].y_mm), (-30.0, 10.0))
        self.assertEqual(refs["C2"].side, "bottom")
        self.assertEqual((refs["U1"].manufacturer_part, refs["U1"].supplier_part), ("RP2040", "C2040"))
        self.assertEqual(snap.excluded_instances, [
            {"refdes": "TP1", "reason": "non_model_element"},
            {"refdes": "R99", "reason": "dnp"},
        ])
        self.assertFalse(snap.warnings)
        self.assertTrue(snap.content_hash)
        self.assertTrue(snap.revision_id)

    def test_parse_v2_changes(self) -> None:
        snap = parse_package(CASES / "input_v2")
        self.assertEqual(snap.board.thickness_mm, 1.8)
        refs = {i.refdes: i for i in snap.instances}
        self.assertEqual(set(refs), {"U1", "R1", "R2", "C1", "J1"})
        self.assertEqual((refs["R1"].x_mm, refs["R1"].y_mm, refs["R1"].rotation_deg), (-24.0, 12.0, 270.0))
        self.assertEqual((refs["R2"].x_mm, refs["R2"].y_mm), (15.0, 22.0))
        self.assertNotIn("C2", refs)
        holes = {(h.x_mm, h.y_mm, round(h.diameter_mm, 3)) for h in snap.board.holes}
        self.assertIn((44.0, 38.0, 3.1), holes)
        self.assertNotIn((44.0, 44.0, 3.1), holes)
        self.assertEqual([e["refdes"] for e in snap.excluded_instances], ["TP1"])

    def test_missing_board_thickness_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT, prefix="no-thickness-") as folder:
            tmp = Path(folder) / "input"
            shutil.copytree(CASES / "input_v1", tmp)
            (tmp / "package.json").unlink()
            with self.assertRaises(InputError) as ctx:
                parse_package(tmp)
            self.assertIn("board_thickness_mm", str(ctx.exception))

    def test_different_revisions_have_different_hashes(self) -> None:
        a = parse_package(CASES / "input_v1")
        b = parse_package(CASES / "input_v2")
        self.assertNotEqual(a.content_hash, b.content_hash)


if __name__ == "__main__":
    unittest.main()
