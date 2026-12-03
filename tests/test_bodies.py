"""One body for everything above (or below) a surface, as above() and below() cut with when Lapin can: checked without Lapin."""

import pathlib
import sys
import types
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
sys.modules.setdefault("lapinbim", types.ModuleType("lapinbim"))

import solid_operations as so  # noqa: E402


def slab(x0, x1, y0, y1, z, thick):
    """A closed slab whose underside is z(x, y), `thick` deep, as triangles (outward)."""
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    low = [(x, y, z(x, y)) for x, y in corners]
    high = [(x, y, z(x, y) + thick) for x, y in corners]
    tris = [(low[0], low[2], low[1]), (low[0], low[3], low[2]), (high[0], high[1], high[2]), (high[0], high[2], high[3])]
    for i in range(4):
        j = (i + 1) % 4
        tris += [(low[i], low[j], high[j]), (low[i], high[j], high[i])]
    return tris


def plane(x, y):
    return 1 + x / 4 + y / 2  # falls two ways at once: no one strip direction follows it


@unittest.skipIf(so._m3d is None, "manifold3d is not installed")
class AboveAndBelow(unittest.TestCase):
    wall = [(0, -0.15), (4, -0.15), (4, 0.15), (0, 0.15)]

    def test_everything_above_a_slope_falling_two_ways_over_a_wall(self):
        body = so.extrusion_body(slab(-1, 5, -1, 1, plane, 0.2), self.wall, level=6, other=0, margin=0)
        # Over the wall's 4 × 0.3, from the plane (1.5 high on average) to 6.
        self.assertAlmostEqual(body.volume(), 4 * 0.3 * (6 - 1.5), places=6)

    def test_layers_on_top_of_one_another_cut_from_the_lowest(self):
        tris = slab(-1, 5, -1, 1, plane, 0.2) + slab(-1, 5, -1, 1, lambda x, y: plane(x, y) + 0.1, 0.3)
        body = so.extrusion_body(tris, self.wall, level=6, other=0, margin=0)
        self.assertAlmostEqual(body.volume(), 4 * 0.3 * (6 - 1.5), places=6)

    def test_it_reaches_past_the_wall_by_the_margin(self):
        body = so.extrusion_body(slab(-1, 5, -1, 1, plane, 0.2), self.wall, level=6, other=0, margin=0.01)
        self.assertAlmostEqual(body.volume(), 4.02 * 0.32 * (6 - 1.5), places=4)

    def test_only_where_the_surface_is_over_the_wall(self):
        # A slab over the wall's first metre only: the rest of the wall is left alone.
        body = so.extrusion_body(slab(-1, 1, -1, 1, plane, 0.2), self.wall, level=6, other=0, margin=0)
        self.assertAlmostEqual(body.volume(), 1 * 0.3 * (6 - (1 + 0.5 / 4)), places=6)

    def test_everything_below_the_highest_surface(self):
        body = so.extrusion_body(slab(-1, 5, -1, 1, plane, 0.2), self.wall, level=-3, other=5, margin=0)
        self.assertAlmostEqual(body.volume(), 4 * 0.3 * (1.5 + 0.2 + 3), places=6)

    def test_nothing_over_the_wall_is_no_body(self):
        self.assertIsNone(so.extrusion_body(slab(10, 12, -1, 1, plane, 0.2), self.wall, level=6, other=0, margin=0))

    def test_the_mesh_lapin_takes_is_closed(self):
        body = so.extrusion_body(slab(-1, 5, -1, 1, plane, 0.2), self.wall, level=6, other=0)
        mesh = so.body_mesh(body)
        tris = [tuple(mesh["indices"][k:k + 3]) for k in range(0, len(mesh["indices"]), 3)]
        edges = {}
        for a, b, c in tris:
            for e in ((a, b), (b, c), (c, a)):
                edges[e] = edges.get(e, 0) + 1
        self.assertTrue(all(edges.get((b, a)) == 1 and n == 1 for (a, b), n in edges.items()))


if __name__ == "__main__":
    unittest.main()
