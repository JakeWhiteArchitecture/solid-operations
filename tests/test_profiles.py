"""The plain-Python parts of Solid Operations, checked without Lapin:   python -m unittest discover -s tests"""

import math
import pathlib
import sys
import types
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
sys.modules.setdefault("lapinbim", types.ModuleType("lapinbim"))  # these tests never talk to Lapin

import solid_operations as so  # noqa: E402


class Profiles(unittest.TestCase):
    def test_upward_closes_a_line_to_its_top(self):
        self.assertEqual(so.upward([(0, 3), (6, 2)], top=4), [(0, 3), (6, 2), (6, 4), (0, 4)])
        self.assertAlmostEqual(so.area(so.upward([(0, 3), (6, 2)], top=4)), 6 * 1.5)

    def test_downward_closes_a_line_to_its_bottom(self):
        self.assertEqual(so.downward([(0, 1), (2, 1.5)], bottom=0), [(0, 1), (2, 1.5), (2, 0), (0, 0)])

    def test_a_line_may_step(self):
        line = [(0, 1), (1, 1), (1, 0.5), (2, 0.5)]
        self.assertAlmostEqual(so.area(so.upward(line, top=2)), 1 * 1 + 1 * 1.5)

    def test_bad_lines_are_refused(self):
        for line, top in (([(0, 1)], 2), ([(1, 1), (0, 1)], 2), ([(0, 1), (0, 2)], 3), ([(0, 1), (2, 3)], 2)):
            with self.subTest(line=line), self.assertRaises(so.SolidOperationsError):
                so.upward(line, top)


class Planes(unittest.TestCase):
    """Where Lapin puts a profile and which way it pushes it: measured in Lapin (a 1 m square, 2 m deep, offset 0.5)."""

    def test_the_extrusion_runs_a_quarter_clockwise_from_right(self):
        self.assertEqual(so.extrusion_direction((0, 1)), (1, 0))
        self.assertEqual(so.extrusion_direction((1, 0)), (0, -1))

    def test_points_land_where_lapin_put_them(self):
        measured = [  # origin, right, the box Lapin reported for the square pushed from 0.5 to 2.5
            ((2, 0), (0, 1), ((2.5, 0, 0), (4.5, 1, 1))),
            ((0, 3), (1, 0), ((0, 0.5, 0), (1, 2.5, 1))),
            ((1, 1), (math.cos(math.radians(30)), math.sin(math.radians(30))), ((1.25, -1.165, 0), (3.116, 1.067, 1))),
        ]
        for origin, right, (low, high) in measured:
            corners = [so.to_model(origin, right, s, z, d) for s in (0, 1) for z in (0, 1) for d in (0.5, 2.5)]
            for k in range(3):
                with self.subTest(origin=origin, axis=k):
                    self.assertAlmostEqual(min(c[k] for c in corners), low[k], places=3)
                    self.assertAlmostEqual(max(c[k] for c in corners), high[k], places=3)


if __name__ == "__main__":
    unittest.main()
