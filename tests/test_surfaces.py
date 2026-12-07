"""Reading a surface back from triangles, as above() and below() do, checked without Lapin."""

import math
import pathlib
import sys
import types
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
sys.modules.setdefault("lapinbim", types.ModuleType("lapinbim"))

import solid_operations as so  # noqa: E402


def prism(section, u0, u1, axis="x"):
    """A closed solid: a (v, z) section pushed along u, as triangles. axis "x": u is x and v is y; "y": the other way."""
    def p(u, v, z):
        return (u, v, z) if axis == "x" else (v, u, z)
    n = len(section)
    tris = []
    near = [p(u0, v, z) for v, z in section]
    far = [p(u1, v, z) for v, z in section]
    for i in range(1, n - 1):
        tris += [(near[0], near[i + 1], near[i]), (far[0], far[i], far[i + 1])]
    for k in range(n):
        m = (k + 1) % n
        tris += [(near[k], near[m], far[m]), (near[k], far[m], far[k])]
    return tris


TAN = math.tan(math.radians(35))
SPAN = 6.0
CHEVRON = [(-0.5, -0.5 * TAN), (3.0, 3.0 * TAN), (6.5, -0.5 * TAN), (6.5, -0.5 * TAN + 0.2), (3.0, 3.0 * TAN + 0.2), (-0.5, -0.5 * TAN + 0.2)]


class Surfaces(unittest.TestCase):
    def test_a_box_from_below_and_above(self):
        box = prism([(0, 1.0), (1, 1.0), (1, 1.2), (0, 1.2)], 0, 2)
        self.assertEqual(so.surface_along(box, (0, 0.5), (1, 0)), [[(0, 1.0), (2, 1.0)]])
        self.assertEqual(so.surface_along(box, (0, 0.5), (1, 0), lowest=False), [[(0, 1.2), (2, 1.2)]])

    def test_a_gable_roof_underside_is_its_two_slopes(self):
        roof = prism(CHEVRON, 0, 8)
        [run] = so.surface_along(roof, (4, 0), (0, 1))
        self.assertEqual([p[0] for p in run], [-0.5, 3.0, 6.5])
        for s, z in run:
            self.assertAlmostEqual(z, (s if s <= 3 else 6 - s) * TAN, places=5)

    def test_two_elements_together_take_the_lower(self):
        roof = prism(CHEVRON, 0, 8)
        plate = prism([(-0.05, -0.1), (0.05, -0.1), (0.05, -0.05), (-0.05, -0.05)], 0.1, 7.9)
        [run] = so.surface_along(roof + plate, (4, 0), (0, 1))
        low = round(-0.05 * TAN, 6)
        start = run.index((-0.05, low))
        self.assertEqual(run[start:start + 4], [(-0.05, low), (-0.05, -0.1), (0.05, -0.1), (0.05, round(0.05 * TAN, 6))])

    def test_where_a_surface_dips_under_another_the_lower_wins(self):
        roof = prism(CHEVRON, 0, 8)
        plate = prism([(-0.05, -0.024), (0.05, -0.024), (0.05, 0.026), (-0.05, 0.026)], 0.1, 7.9)
        [run] = so.surface_along(roof + plate, (4, 0), (0, 1))
        cross = -0.024 / TAN                                      # the roof's underside meets the plate's bottom
        self.assertTrue(any(abs(s - cross) < 1e-5 and abs(z + 0.024) < 1e-6 for s, z in run), run)

    def test_a_gap_splits_the_runs(self):
        a = prism([(0, 1.0), (1, 1.0), (1, 1.2), (0, 1.2)], 0, 2)
        b = prism([(0, 1.0), (1, 1.0), (1, 1.2), (0, 1.2)], 3, 4)
        self.assertEqual(len(so.surface_along(a + b, (0, 0.5), (1, 0))), 2)

    def test_surfaces_that_cross_are_split_where_they_cross(self):
        rising = [((0, 0, 0), (4, 0, 2), (4, 1, 2)), ((0, 0, 0), (4, 1, 2), (0, 1, 0))]
        falling = [((0, 0, 2), (4, 0, 0), (4, 1, 0)), ((0, 0, 2), (4, 1, 0), (0, 1, 2))]
        [run] = so.surface_along(rising + falling, (0, 0.5), (1, 0))
        self.assertEqual(run, [(0, 0.0), (2, 1.0), (4, 0.0)])


class Strips(unittest.TestCase):
    def test_a_gable_roof_falls_one_way_and_takes_one_strip(self):
        roof = prism(CHEVRON, 0, 8)
        g, single = so.main_direction(roof)
        self.assertTrue(single)
        self.assertAlmostEqual(abs(g[1]), 1.0)
        strips = so.strip_profiles(roof, lowest=True)
        self.assertEqual(len(strips), 1)
        self.assertAlmostEqual(strips[0]["far"] - strips[0]["near"], 8.0)

    def test_a_roof_turned_on_plan_still_takes_one_strip(self):
        c, s = math.cos(0.4), math.sin(0.4)
        roof = [tuple((x * c - y * s, x * s + y * c, z) for x, y, z in t) for t in prism(CHEVRON, 0, 8)]
        self.assertEqual(len(so.strip_profiles(roof, lowest=True)), 1)

    def test_a_plate_under_part_of_a_roof_gives_three_exact_strips(self):
        roof = prism(CHEVRON, 0, 8)
        plate = prism([(-0.05, -0.1), (0.05, -0.1), (0.05, -0.05), (-0.05, -0.05)], 0.1, 7.9)
        strips = so.strip_profiles(roof + plate, lowest=True)
        spans = [(round(-x["far"], 6), round(-x["near"], 6)) if x["right"][1] < 0 else (round(x["near"], 6), round(x["far"], 6)) for x in strips]
        self.assertEqual(sorted(spans), [(0.0, 0.1), (0.1, 7.9), (7.9, 8.0)])

    def test_one_base_the_whole_length_and_a_pocket_only_over_the_plate(self):
        roof = prism(CHEVRON, 0, 8)
        plate = prism([(-0.05, -0.1), (0.05, -0.1), (0.05, -0.05), (-0.05, -0.05)], 0.1, 7.9)
        cutters = so.base_and_pockets(so.strip_profiles(roof + plate, lowest=True), lowest=True)
        base = cutters[0]
        self.assertTrue(base["base"])
        self.assertAlmostEqual(abs(base["far"] - base["near"]), 8.0)
        [run] = base["runs"]
        self.assertEqual([p[0] for p in run], [-0.5, 3.0, 6.5])           # the roof's two slopes, unbroken
        pockets = cutters[1:]
        self.assertEqual(len(pockets), 1)                                  # the plate's, over its own length only
        self.assertAlmostEqual(abs(pockets[0]["far"] - pockets[0]["near"]), 7.8)
        [pocket] = pockets[0]["runs"]
        # down to the plate, and half a millimetre on along the slope at its ends (never meeting the base's faces)
        self.assertTrue(all(z <= (0.05 + so.OVERLAP) * TAN + 1e-6 for _, z in pocket))
        self.assertAlmostEqual(min(s for s, _ in pocket), -0.05 - so.OVERLAP)

    def test_no_pockets_for_a_roof_alone(self):
        self.assertEqual(len(so.base_and_pockets(so.strip_profiles(prism(CHEVRON, 0, 8), lowest=True), lowest=True)), 1)

    def test_strips_over_different_parts_of_a_wall_are_all_cut(self):
        # A wall at a slant under a roof: the first strip is over one end of the slope, the second over the other.
        a = {"origin": (0.0, 0.0), "right": (1.0, 0.0), "near": 0.0, "far": 1.0, "runs": [[(0.0, 2.0), (3.0, 3.0)]]}
        b = {"origin": (0.0, 0.0), "right": (1.0, 0.0), "near": 1.0, "far": 2.0, "runs": [[(2.0, 2.0 + 2 / 3), (6.0, 4.0)]]}
        cutters = so.base_and_pockets([a, b], lowest=True)
        covered = {(c["near"], c["far"]): [(r[0][0], r[-1][0]) for r in c["runs"]] for c in cutters}
        # Each strip's surface lies only over the wall in its stretch, so one base over both covers the whole of it.
        self.assertEqual(covered, {(0.0, 2.0): [(0.0, 6.0)]})

    def test_a_wall_either_side_of_beams_that_cross_it_is_left_whole(self):
        # Two beams 200 mm wide cross a wall 8 m long, their undersides at 2.6 m: the wall is cut under each beam only.
        # Carried on level from each beam's edge, it lost its whole top but between the beams.
        beams = [t for x in (2.5, 5.5) for t in prism([(x - 0.1, 2.6), (x + 0.1, 2.6), (x + 0.1, 3.0), (x - 0.1, 3.0)], -1.5, 1.5, axis="y")]
        wall = [(0.0, -0.15), (8.0, -0.15), (8.0, 0.15), (0.0, 0.15)]
        tris = [t for t in beams if so.overlaps(so.hull([(q[0], q[1]) for q in t]), wall, margin=-1e-4)]
        g, _ = so.main_direction(tris)
        along = so._reach(wall, g)
        ss = [x * g[0] + y * g[1] for x, y in wall]
        strips = so.strip_profiles(tris, lowest=True, step=0.1, across=(min(ss) - 0.05, max(ss) + 0.05),
                                   along=(along[0] - 0.01, along[1] + 0.01), outline=wall)
        area = sum((c["far"] - c["near"]) * sum(r[-1][0] - r[0][0] for r in c["runs"]) for c in strips)
        self.assertLess(area, 0.2)  # the two slots, 0.2 x 0.3 m each, and their run-on past the wall's faces
        self.assertGreater(area, 0.1)

    def test_a_faces_diagonal_is_no_corner(self):
        # Rounded to the micrometre, as exported: the point where a line crosses a quad's diagonal goes.
        run = [(0.0, 2.0), (0.087312, 2.031779), (0.253, 2.092086)]
        self.assertEqual(len(so._straightened(run)), 2)
        self.assertEqual(len(so._straightened([(0.0, 1.0), (0.5, 1.0), (0.5, 1.0), (1.0, 1.0)])), 2)

    def test_a_mitred_wall_corner_is_cut_by_one_cutter(self):
        # A roof falling along y over a wall along x whose end is mitred at 45°; the roof's underside is one plane
        # split into triangles along a diagonal. The whole wall takes one cutter.
        roof = prism([(-0.5, 0.0), (3.0, 3.5 * TAN), (3.0, 3.5 * TAN + 0.2), (-0.5, 0.2)], -0.3, 5.0, axis="x")
        wall = [(0.0, 0.0), (4.0, 0.0), (4.0, 0.3), (0.3, 0.3)]  # its end mitred from (0, 0) to (0.3, 0.3)
        tris = [t for t in roof if so.overlaps(so.hull([(q[0], q[1]) for q in t]), wall, margin=-1e-4)]
        g, single = so.main_direction(tris)
        self.assertTrue(single)
        strips = so.strip_profiles(tris, lowest=True, outline=wall, along=(-0.01, 4.01) if so.extrusion_direction(g)[0] > 0 else (-4.01, 0.01))
        self.assertEqual(len(so.base_and_pockets(strips, lowest=True)), 1)

    def test_a_step_at_a_runs_end_is_tidied_away(self):
        run = [(0.0, 2.0), (1.0, 3.0), (1.0, 2.5)]  # drops at its end: the profile would double back
        self.assertEqual(so.tidy_ends(run, lowest=True), [(0.0, 2.0), (1.0, 3.0)])
        self.assertEqual(so.tidy_ends(run, lowest=False), [(0.0, 2.0), (1.0, 3.0)])  # either way, as it reaches the end
        self.assertEqual(so.tidy_ends([(0.0, 2.0), (0.0, 1.5), (1.0, 3.0)], lowest=True), [(0.0, 1.5), (1.0, 3.0)])

    def test_a_step_up_at_a_runs_end_keeps_the_surface_over_the_target(self):
        # a wall's corner ending where a roof's soffit meets the face above it: what is past the edge is not taken,
        # or the last stretch would tilt up to it and leave a sliver of the wall
        run = [(-0.253, 2.8229), (-0.15, 2.895), (-0.15, 3.0781)]
        self.assertEqual(so.tidy_ends(run, lowest=True), [(-0.253, 2.8229), (-0.15, 2.895)])
        self.assertEqual(so.tidy_ends(run, lowest=False), [(-0.253, 2.8229), (-0.15, 2.895)])

    def test_a_sliver_triangle_is_not_taken_as_a_face(self):
        self.assertTrue(so._sliver(((0, 0, 3), (4, 0, 3.00001), (2, 0.00002, 3))))    # a corner a hair off its side
        self.assertFalse(so._sliver(((0, 0, 3), (4, 0, 3), (2, 0.5, 3.4))))

    def test_an_upright_step_of_rounding_is_taken_out(self):
        # two faces of one plane, exported rounded a tenth of a millimetre apart, are no step
        run = [(-0.3, 3.0), (0.1499, 2.8501), (0.1499, 2.85), (0.253, 2.747)]
        self.assertEqual(so._straightened(run), [(-0.3, 3.0), (0.1499, 2.8501), (0.253, 2.747)])
        real = [(-0.3, 3.0), (0.15, 2.85), (0.15, 3.06), (0.3, 3.06)]
        self.assertEqual(so._straightened(real), real)

    def test_a_pockets_run_on_slopes_into_it_where_the_surface_has_no_step(self):
        base = [[(-0.5, 3.5), (0.0, 3.0), (1.0, 3.0)]]
        run = [(-0.5, 3.5), (0.0, 3.0), (1.0, 2.0)]                 # leaves the base at 0.0, with no step
        [pocket] = so._differs(run, base, True, so._stops([run] + base))
        steps = [k for k in range(len(pocket) - 1) if abs(pocket[k + 1][0] - pocket[k][0]) < 1e-9]
        self.assertEqual(steps, [], pocket)                          # no upright sliver of a face
        self.assertLess(pocket[0][0], 0.0)                           # it still runs on, under the base
        self.assertLess(pocket[0][1], so._at(run, pocket[0][0], 1))

    def test_an_upright_spike_of_no_width_is_taken_out(self):
        run = [(0.0, 2.0), (1.0, 2.87), (1.0, 3.07), (1.0, 2.88), (2.0, 3.5)]
        self.assertEqual(so._straightened(run), [(0.0, 2.0), (1.0, 2.87), (1.0, 2.88), (2.0, 3.5)])

    def test_a_pyramid_falls_four_ways_and_takes_strips(self):
        apex = (2, 2, 1)
        base = [(0, 0, 0), (4, 0, 0), (4, 4, 0), (0, 4, 0)]
        pyramid = [(base[k], base[(k + 1) % 4], apex) for k in range(4)] + [(base[0], base[2], base[1]), (base[0], base[3], base[2])]
        _, single = so.main_direction(pyramid)
        self.assertFalse(single)
        strips = so.strip_profiles(pyramid, lowest=False, step=0.5)
        self.assertGreater(len(strips), 3)
        self.assertAlmostEqual(sum(x["far"] - x["near"] for x in strips), 4.0)


class Obj(unittest.TestCase):
    def test_lapins_obj_is_turned_back_to_z_up(self):
        text = "v 1 2 -3\nv 4 5 -6\nv 7 8 -9\nv 1 1 -1\nf 1 2 3 4\n"
        tris = so.obj_triangles(text)
        self.assertEqual(len(tris), 2)
        self.assertEqual(tris[0][0], (1.0, 3.0, 2.0))


if __name__ == "__main__":
    unittest.main()
