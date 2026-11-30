# Solid Operations

Cutting elements with other elements in [Lapin](https://github.com/Ciuntuc-BIM-Studio/lapin-pro), the way
Archicad's Solid Element Operations do. A small Python library for scripts; [Concept Roof](https://github.com/JakeWhiteArchitecture/concept-roof)
uses it to crop walls to a roof.

## Why it exists

Lapin can cut one element with another: its cut order lets a beam cut a wall, and Studio's **Booleans** subtract,
intersect and add elements. But neither takes a body a script built: Lapin asks such an element for its shape in a
way that returns nothing, so a script-built roof cuts no wall. What Lapin does take is a **Studio solid made to cut**:
an invisible solid shaped by a profile, which cuts the elements it is given and is never drawn. This library makes
those for you, from a profile your script works out.

| Archicad operation | Here |
|---|---|
| Subtraction | `subtract(target, operators)`: Lapin's own, between elements Lapin made |
| Intersection | `intersect(target, operators)` |
| Addition | `add(target, operators)` |
| Subtraction with upward extrusion | `cut(targets, upward(underside, top), …)`: a cutter of everything above a line |
| Subtraction with downward extrusion | `cut(targets, downward(topside, bottom), …)`: a cutter of everything below a line |
| Any shape you can draw in a section | `cut(targets, profile, …)` |

## Using it

```python
import solid_operations as so

# Everything above a line falling from 3 m to 2 m along a wall, cut away. The plane runs along x through (0, 1);
# the cutter is pushed out of it from 0 to 2 m (towards -y: a quarter clockwise from the plane's direction).
profile = so.upward([(0, 3.0), (6, 2.0)], top=4.0)
so.cut([wall_id], profile, origin=(0, 1), right=(1, 0), near=0, far=2, owner="my-script")

so.cutters("my-script")          # what that script made
so.remove_cutters("my-script")   # gone, and the wall is whole again
```

- **The plane.** A vertical plane through `origin` (a point on plan) running along `right` (a direction on plan).
  A profile point `(s, z)` lies at `origin + s·right`, `z` metres above the project's zero.
- **The push.** The solid runs out of the plane along `extrusion_direction(right)`, which is `right` turned a quarter
  clockwise seen from above, from `near` to `far` metres.
- **Owners.** Each cutter carries the owner you give it (a `SolidOperations` / `Owner` parameter), so a script can find
  its own cutters and replace them when it rebuilds.
- **Undo.** Each call is a step of its own; wrap a group in `with lapinbim.step("…"):` to make it one. A run in Lapin's
  Script panel is already one step.

## Things to know

- **Each profile is drawn in a section view** named "Cutter plane (Solid operations)", one per plane, shared by the
  cutters in it. They show in the project browser under Sections. Deleting one breaks its cutters.
- **Lapin's own booleans rarely cut a wall.** Lapin's cut order lets the wall cut a Studio solid first, so the solid
  has a hole where the wall is and takes nothing from it. Use a cutter on walls.
- **Quantities.** A wall cut by a cutter changes its side area, but Lapin's `GrossVolume` for it does not change.
- **Not yet:** pushing an existing element's own body upward or downward (that needs its mesh read back), and a
  dialog like Archicad's. Both are possible later.

## Install

Inside Lapin, the Script panel uses your own Python (3.11 or newer). Install the library into it:

```bash
pip install --user git+https://github.com/JakeWhiteArchitecture/solid-operations@v0.1.0
```

The repository is private, so git needs your GitHub sign-in; a local copy works too (`pip install --user ./solid-operations`).

## Tests

```bash
python -m unittest discover -s tests
```

Against a running Lapin (it starts a **new project**, so save your work first):

```bash
python tests/lapin_check.py
```

Both pass on a development build of Lapin on Linux (lapin-pro commit `4a46f41`, 30 November 2026). The check cuts
a wall with an upward cutter and a pocket in the same plane and compares the areas lost (3.0 and 3.5 m², exactly as
drawn), removes them by owner, subtracts one Studio solid from another, and refuses a script-built operator.
