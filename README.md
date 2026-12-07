# Solid Operations

Cutting elements with other elements in [Lapin](https://github.com/Ciuntuc-BIM-Studio/lapin-pro): subtract, union,
intersect, and subtract everything above or below an element. A palette for Lapin's My tools, and a small Python
library for scripts; [Concept Roof](https://github.com/JakeWhiteArchitecture/concept-roof) uses it to crop walls to a roof.

## Why it exists

Lapin can cut one element with another: its cut order lets a beam cut a wall, and Studio's **Booleans** subtract,
intersect and add elements. But neither takes a body a script built: Lapin asks such an element for its shape in a
way that returns nothing, so a script-built roof cuts no wall. What Lapin does take is a **Studio solid made to cut**:
an invisible solid shaped by a profile, which cuts the elements it is given and is never drawn. This library makes
those for you, from a profile your script works out.

| Operation | What it does | Works with |
|---|---|---|
| **Subtract** | the targets less the operators, live | elements Lapin made (Lapin's own boolean) |
| **Subtract all above** | everything above the operators' lowest surface, over their plan | any element, script-built too: walls up to a roof |
| **Subtract all below** | everything below the operators' highest surface, over their plan | any element |
| **Intersect** | only where they meet | elements Lapin made |
| **Union** | one target and the operators as one | elements Lapin made |
| **A cutter of your own** | any shape you can draw in a section | scripts (`cut()`) |

## The palette

`solid_operations.py` is one file, both the palette and the library. Run in Lapin, it puts all of this in a small
floating panel of Lapin's own, opened from **My tools**:
pick what to cut and what to cut it with (each with **Use selection**), choose the operation, press **Cut**. It stays
open while you select in the model.

![The Solid operations palette in Lapin](docs/palette.png)

- **Cut** does the operation as one undo step.
- **Update** works out every Subtract all above and below again from its elements as they are now: press it after
  moving a roof or changing its pitch.
- **Make whole** removes every cut the elements selected in the model take part in.
- **Hip step** is how finely a surface that falls two ways (a hip roof) is followed; a surface that falls one way is
  followed exactly.

To install it: from Lapin's extension catalogue (**File → Extensions…**), or by hand: **Preferences → Developer
extras**, open the Script panel, add `solid_operations.py` to **Mine** and press **Run** once. Its button then stays in
My tools, under Scripts. That is all the palette needs; manifold3d makes its cuts neater (see Install).

![Subtract all above: walls cut to a roof and its wall plates, the roof hidden](docs/subtract-all-above.png)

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
- **Any closed shape** (a Lapin with `studio.cutWithBody`): `so.cut_with_body(walls, body, owner="my-script")`, the
  body as `lapinbim.create_body` takes it ({faces}, {positions, indices} or {parts}).
- **Undo.** Each call is a step of its own; wrap a group in `with lapinbim.step("…"):` to make it one. A run in Lapin's
  Script panel is already one step.

## How Subtract all above works

It reads the operators' surfaces back from Lapin (an OBJ export of just those elements) and works each target out
on its own, from only the faces that lie over it (faces that merely touch it, such as a downpipe against a wall,
are left out).

**One body per target, where it can** (Solid Operations 0.5). With manifold3d installed and a Lapin that has
`studio.cutWithBody` (a local Lapin patch for now: register L-20), each target is cut by one closed body: every face
over it (or within a centimetre of it) pushed straight up past the targets, the lot united, and trimmed to the
target's outline grown by a centimetre. That is the space above the operators' lowest surface whichever way it
falls, so a roof that crosses a wall at an angle needs no strips, and each wall is cut once. Concept Roof's skewed
plan took about 3 minutes with strips and takes about a second this way. The body goes to Lapin as manifold3d made
it, points and the indices that join them, and Lapin keeps it exactly as long as its indices close it (it does not
weld the points to its 0.1 mm grid, which pinched the thin triangles of a curved wall's body open). Lapin turns the
body into faces before it cuts, and now and then cuts wrongly without reporting it (part of a wall left standing at a
corner, or a layer not cut at all), so each target is looked at after its cut: where any corner of it still stands
out through the operators, the cutter is taken away and the body sent again with its points rounded to 0.1 mm (its
indices kept, so still closed), and if that fails too the target is cut with strips as below. Strips are used for
everything when manifold3d or the Lapin command is missing (set `SO_STRIPS=1` to force strips).

**Strips**, otherwise:

- **A surface that falls one way** (a gable or mono-pitch roof, turned on plan or not) is cut exactly. The target is
  split across the fall wherever a corner of the faces over it lies, and each stretch takes the lowest of all those
  faces at once. A face's diagonal or the mitre at a wall's corner changes nothing, and neighbouring stretches that
  one profile serves become one cutter.
- **A surface that falls two ways** over a target (the end of a hip or half hip over its wall) is cut one way at a
  time, each exactly: the cuts together leave the lowest of them, which is the roof's underside wherever the roof is
  the lowest of its planes. That is checked at points all over the target first; where it is not so (under a valley),
  the surface is followed in steps, a **Hip step** wide.
- **Where a target runs on past the operators' edge** (a wall's corner beyond a roof's verge), the cut carries on
  level from that edge to the target's end, so no corner is left standing at full height.

The stretches are then turned into as few cutters as will do, so the cut surfaces carry no seams:

- **A base cutter runs the whole length** of the target, following the surface wherever every stretch agrees, so a
  wall's brick and insulation are cut by one piece end to end.
- **Pockets** cut only where a stretch's surface lies lower than the base (the notch over a wall plate, along the
  plate) or where the base does not reach (the far half of a gable wall that runs at a slant under the ridge).
- **Lapin applies a wall's cutters in no set order**, so no two of them share a face: a pocket runs on half a
  millimetre along the surface past where it stops cutting more, and each stretch's surface is taken only across the
  wall itself. Faces that met exactly left a wall unsound for the next cut in some orders.
- **No slivers of faces.** A pocket's run-on slopes straight into it where the surface has no step there, and an
  upright step of under a quarter of a millimetre (two faces of one plane, rounded apart in the export) is taken
  out. Faces a hair apart are what Lapin's booleans fail on.
- **Where a stretch ends on a step** (a roof's soffit meeting the face above it, right at a wall's edge), the surface
  as it reaches the end is kept, not the face beyond it: taking that tilted the stretch and left a sliver of the wall.
- **Sliver triangles are left out.** A triangle of an operator thinner than a tenth of a millimetre (a face
  triangulated with a corner almost on a side) has a slope that can point anywhere; taken as a face it made a roof that
  falls one way look as if it fell two, cut in steps with hundreds of cutters.
- **A target Lapin still could not cut is cut again.** After cutting, each target is checked for a boolean Lapin
  reports as failed; its cutters are made again (new ids, so another order), from the third time one cutter for each
  stretch, up to six times.

A gable roof with two wall plates over four walls takes six to eight cutters, and a wall under it about half a
second. Cutters overlap their neighbours by half a millimetre: one ending exactly on a target's edge left a hairline
flaw that made Lapin's next cut of that target fail.

The targets must reach up into the operators first (Lapin does not stretch them): raise the walls past the roof,
then Subtract all above.

## Things to know

- **Each profile is drawn in a section view** named "Cutter plane (Solid operations)", one per plane, shared by the
  cutters in it, on a hidden drafting layer "SOLID OPERATIONS". The views show in the project browser under
  Sections. Deleting one breaks its cutters.
  Their section markers are hidden on every plan view of its own; a level's default plan cannot hide a marker, so
  there they show.
- **The profiles show in 3D as thin outlines** while **Drafts in 3D** is on (View settings), even on their hidden
  layer. Turn Drafts in 3D off to hide them.
- **Lapin's own booleans rarely cut a wall.** Lapin's cut order lets the wall cut a Studio solid first, so the solid
  has a hole where the wall is and takes nothing from it. Use Subtract all above or below, or a cutter, on walls.
- **Quantities.** A wall cut by a cutter changes its side area, but Lapin's `GrossVolume` for it does not change.
- **Not live.** A cutter does not follow its operator by itself: press **Update** (or call `update()`).
- **Everything in an operator counts.** Lapin's automatic downpipes are part of its roof and run down the wall face;
  where one runs into a wall, Subtract all above would take a slot out of the wall from the ground up. Set the
  roof's Downpipes to none (or to elements) before cutting walls to it.

## Install

**The palette alone** needs nothing more than the file (above). It then cuts Subtract all above and below with strips
in vertical planes. Install **manifold3d** into the Python Lapin uses (3.11 or newer) and it cuts each target with one
closed body instead (with a Lapin that has studio.cutWithBody):

```bash
pip install --user manifold3d numpy
```

**The library, for scripts** (and for Concept Roof, which imports it): install it into the same Python, which brings
manifold3d and numpy with it:

```bash
pip install --user git+https://github.com/JakeWhiteArchitecture/solid-operations@main
```

A local copy works too (`pip install --user ./solid-operations`). manifold3d and numpy come as compiled wheels for
macOS, Windows and Linux.

## Tests

```bash
python -m unittest discover -s tests
```

Against a running Lapin (it starts a **new project**, so save your work first):

```bash
python tests/lapin_check.py
```

Both pass on a development build of Lapin on Linux (lapin-pro commit `4a46f41`, 1 December 2026): 22 plain tests,
and a check that cuts a wall with an upward cutter and a pocket in the same plane and compares the areas lost (3.0
and 3.5 m², exactly as drawn), removes them by owner, subtracts one Studio solid from another, and refuses a
script-built operator. Subtract all above was also run from the palette's Cut button on a Concept Roof with two wall
plates over four cavity walls: all four were cut, with no problems reported by Lapin.

Concept Roof's examples (`tests/examples.py` there) were also cut this way: two Concept Roofs turned on plan, and
walls meeting at 70° under Lapin's own gable roof, each in under a second and with no problems reported.

**Not yet tried:** the palette on Windows or macOS or in the desktop app (only in a development build in a browser),
Subtract all below on a real model, and a hip roof as the operator.

## Licence

MIT, © 2026 Jake White Architecture: see [LICENSE](LICENSE).
