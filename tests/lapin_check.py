"""Solid Operations against a running Lapin. It starts a NEW project, so save your work first:

    python tests/lapin_check.py
"""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import lapinbim as lapin  # noqa: E402

import solid_operations as so  # noqa: E402


def side_area(wall: str) -> float:
    sets = so.plain(lapin.quantities(wall))
    return next(q["value"] for s in sets for q in s["quantities"] if q["name"] == "NetSideArea")


def volume(element: str) -> float:
    sets = so.plain(lapin.quantities(element))
    return next(q["value"] for s in sets for q in s["quantities"] if q["name"] == "NetVolume")


def plane_views() -> int:
    return sum(1 for n in so._nodes() if n["type"] == "LapinView" and n["name"] == so.PLANE_VIEW)


def main() -> int:
    lapin.call("project.new", {})
    storey = lapin.model.storey()
    wall = lapin.architecture.add_wall(storey_id=storey.id, x1=0, y1=0, x2=6, y2=0, height=3.0).id
    whole = side_area(wall)

    # Upward extrusion: everything above a line falling from 3 m to 2 m along the wall, cut away.
    profile = so.upward([(0, 3.0), (6, 2.0)], top=4.0)
    first = so.cut([wall], profile, origin=(0, 1), right=(1, 0), near=0, far=2, owner="check")
    lost = whole - side_area(wall)
    print(f"upward cutter {first}: the wall's side lost {lost:.4f} m² (a 6 × 1 m triangle is 3 m²)")
    assert abs(lost - 3.0) < 0.01, lost
    top = so.plain(lapin.measure(f"element.{wall}.bbox"))[1][2]
    assert abs(top - 3.0) < 1e-3, top

    # A second cutter in the same plane, from a point further along it: the same view, its points shifted.
    pocket = so.downward([(2.0, 1.0), (3.0, 1.0)], bottom=0.5)
    so.cut([wall], pocket, origin=(1, 1), right=(1, 0), near=0, far=2, owner="check", name="Pocket")
    assert plane_views() == 1, plane_views()
    lost = whole - side_area(wall)
    print(f"and a 1 × 0.5 m pocket in the same plane: {lost:.4f} m² in all (expected 3.5); views of that plane: {plane_views()}")
    assert abs(lost - 3.5) < 0.01, lost

    found = so.cutters("check")
    assert len(found) == 2 and {c["name"] for c in found} == {"Cutter", "Pocket"}, found
    assert so.remove_cutters("check") == 2 and so.cutters("check") == []
    assert abs(side_area(wall) - whole) < 1e-6
    print("removed by owner: the wall is whole again")

    # Lapin's own subtract between two elements Lapin made (two Studio solids), and the refusal of a script-built one.
    plan = so.plain(lapin.view.create(kind="plan", storey_id=storey.id))["id"]

    def block(x0, y0, x1, y1, depth):
        square = {"type": "polyline", "pts": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], "closed": True}
        draft = so.plain(lapin.drafting.draw(view_id=plan, shape=square))["ids"][0]
        return so.plain(lapin.studio.extrude(profile_id=draft, depth=depth))["id"]

    a, b = block(10, 0, 12, 2, 1.0), block(11, 1, 13, 3, 2.0)   # they share a 1 × 1 × 1 m cube
    before = volume(a)
    assert so.subtract(a, [b]) == 1
    print(f"subtract: the first block went from {before:.3f} to {volume(a):.3f} m³ (expected 4.000 to 3.000)")
    assert abs(before - 4.0) < 1e-6 and abs(volume(a) - 3.0) < 1e-6
    so.remove_operations([a])
    assert abs(volume(a) - 4.0) < 1e-6
    body = so.plain(lapin.create_body("IfcMember", {"faces": [
        {"outer": [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]][::-1]}, {"outer": [[0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]]},
        {"outer": [[0, 0, 0], [1, 0, 0], [1, 0, 1], [0, 0, 1]]}, {"outer": [[1, 0, 0], [1, 1, 0], [1, 1, 1], [1, 0, 1]]},
        {"outer": [[1, 1, 0], [0, 1, 0], [0, 1, 1], [1, 1, 1]]}, {"outer": [[0, 1, 0], [0, 0, 0], [0, 0, 1], [0, 1, 1]]}]},
        storey=storey.id, owner="script:check"))["id"]
    try:
        so.subtract(wall, [body])
        raise AssertionError("a script-built operator should be refused")
    except so.SolidOperationsError as e:
        print("a script-built operator is refused:", e)
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
