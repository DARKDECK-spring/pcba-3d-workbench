from __future__ import annotations

import math
import unittest

from pcba_workbench.domain import Board, Hole, Instance
from pcba_workbench.geometry import (
    actual_transform_from_run_result,
    build_assembly_commands,
    build_board_script,
    expected_board_volume_mm3,
    flat3x4,
    object_name_for,
    placement_matrix,
    rotation_error_deg,
)


class GeometryTests(unittest.TestCase):
    def test_top_rotation_and_translation(self) -> None:
        inst = Instance("R1", "R1", "top", 10.0, 20.0, 90.0, "R0402")
        r, t = placement_matrix(inst, 1.6)
        self.assertEqual(r, [[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]])
        self.assertEqual(t, [10.0, 20.0, 0.0])
        self.assertEqual(flat3x4(r, t), [0.0, -1.0, 0.0, 10.0, 1.0, 0.0, 0.0, 20.0, 0.0, 0.0, 1.0, 0.0])

    def test_bottom_rotation_lands_on_bottom_surface(self) -> None:
        inst = Instance("C2", "C2", "bottom", 20.0, -30.0, 90.0, "C0402")
        r, t = placement_matrix(inst, 1.6)
        self.assertEqual(t, [20.0, -30.0, -1.6])
        self.assertEqual(r, [[0.0, -1.0, 0.0], [-1.0, 0.0, 0.0], [0.0, 0.0, -1.0]])
        # Local +Z (part height) maps to world -Z for a bottom part.
        self.assertEqual([r[0][2], r[1][2], r[2][2]], [0.0, 0.0, -1.0])

    def test_actual_result_transform_is_transposed_back(self) -> None:
        raw = [[0.0, 1.0, 0.0, 0.0], [-1.0, 0.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, -8.0, 0.0, 1.0]]
        r, t = actual_transform_from_run_result(raw)
        exp = Instance("U2", "U2", "top", 0.0, -8.0, 90.0, "")
        er, et = placement_matrix(exp, 1.6)
        self.assertEqual(t, et)
        self.assertAlmostEqual(rotation_error_deg(er, r), 0.0, places=6)
        # A wrong rotation (e.g. CW instead of CCW) must produce a 180 deg error for this fixture.
        wrong = [[er[0][0], -er[0][1], er[0][2]], [-er[1][0], -er[1][1], er[1][2]], [er[2][0], er[2][1], er[2][2]]]
        self.assertAlmostEqual(rotation_error_deg(er, wrong), 180.0, places=5)

    def test_object_names(self) -> None:
        self.assertEqual(object_name_for("U1"), "pcba_U1")
        self.assertEqual(object_name_for("TP 1/x"), "pcba_TP_1_x")
        self.assertTrue(object_name_for("a" * 80).startswith("pcba_"))
        self.assertLessEqual(len(object_name_for("a" * 80)), 56)

    def test_board_script_and_volume(self) -> None:
        board = Board(100.0, 100.0, 1.6, holes=[Hole(-44.0, -44.0, 3.1), Hole(44.0, 44.0, 3.1)], outline_kind="rectangle")
        script = build_board_script(board)
        self.assertEqual(script["commands"][0]["command"], "solid.box")
        self.assertEqual(script["commands"][0]["params"]["body_name"], "Board")
        self.assertEqual(script["commands"][0]["params"]["corner"], [-50.0, -50.0, -1.6])
        self.assertEqual(script["commands"][1]["params"]["diameter"], 3.1)
        self.assertEqual(script["commands"][1]["params"]["targets"], ["Board"])
        expected = (100 * 100 - 2 * math.pi * 1.55 ** 2) * 1.6
        self.assertAlmostEqual(expected_board_volume_mm3(board), expected, places=6)

    def test_assembly_commands(self) -> None:
        instances = [
            Instance("C1", "C1", "top", -35.0, -20.0, 0.0, "C0402"),
            Instance("R1", "R1", "top", -30.0, 10.0, 90.0, "R0402"),
        ]
        manifests = {
            "C1": {"model_key": "approx-chip-c"},
            "R1": {"model_key": "approx-chip-r"},
        }
        commands, expected = build_assembly_commands(instances, manifests, {"C1": "pcba_C1", "R1": "pcba_R1"}, 1.6)
        self.assertEqual(len(commands), 2)
        self.assertEqual(commands[0]["params"]["path"], "parts/approx-chip-c.step")
        self.assertEqual(commands[0]["params"]["name"], "pcba_C1")
        self.assertEqual(commands[1]["params"]["matrix"], expected["R1"]["matrix_3x4"])
        self.assertEqual(expected["R1"]["translation"], [-30.0, 10.0, 0.0])

    def test_rounded_rectangle_board_script_and_volume(self) -> None:
        board = Board(80.0, 80.0, 1.6, holes=[Hole(-36.0, -36.0, 3.1), Hole(36.0, 36.0, 3.1)],
                      outline_kind="rounded_rectangle", corner_radius_mm=4.0)
        script = build_board_script(board)
        self.assertEqual([c["command"] for c in script["commands"][:4]],
                         ["sketch.create", "sketch.rectangle.rounded", "sketch.finish", "solid.extrude"])
        self.assertEqual(script["commands"][1]["params"]["radius"], 4.0)
        self.assertEqual(script["commands"][3]["params"]["direction"], "negative")
        self.assertEqual(script["commands"][3]["params"]["body_name"], "Board")
        expected = (80 * 80 - (4 - math.pi) * 16.0 - 2 * math.pi * 1.55 ** 2) * 1.6
        self.assertAlmostEqual(expected_board_volume_mm3(board), expected, places=6)


if __name__ == "__main__":
    unittest.main()
