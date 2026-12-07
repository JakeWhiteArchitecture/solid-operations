# lapin: name="Solid operations", version="0.6.0", requires="scripting"
# SPDX-License-Identifier: MIT
"""The Solid operations palette: cut elements with other elements, from a small floating panel in My tools.

Save this file in Lapin's Script panel (Mine) and press Run once: the palette's button then stays in My tools.
It needs the solid_operations library in the Python Lapin uses (see the README).
"""

import lapinbim as lapin

try:
    import solid_operations as so
except ImportError:  # the palette still shows, and says what is missing when a button is pressed
    so = None

HOW = {
    "away": "Subtract",
    "above": "Subtract all above",
    "below": "Subtract all below",
    "overlap": "Intersect",
    "join": "Union",
}

palette = lapin.ui.palette("Solid operations", icon="scissors", tooltip="Cut elements with other elements")
palette.text("Pick what to cut and what to cut it with, then how. The cut stays until you make the elements whole again. "
             "Hip step: how finely a surface that falls two ways is followed.")
palette.field("cut", lapin.ui.element(multiple=True, label="Cut these"))
palette.field("tools", lapin.ui.element(multiple=True, selection=False, label="With these"))
palette.field("how", lapin.ui.choice(HOW, label="How"))
palette.field("step", lapin.ui.number(100, unit="mm", min=10, max=1000, label="Hip step"))


def _library():
    if so is None:
        raise SystemExit("Solid operations: the solid_operations library is not in the Python Lapin uses. "
                         "Install it with: pip install --user git+https://github.com/JakeWhiteArchitecture/solid-operations")
    return so


def _ids(elements) -> list[str]:
    return [getattr(e, "id", e) for e in (elements or [])]


with palette.row():
    @palette.button("Cut", icon="scissors", tooltip="Cut the first elements with the second, as How says")
    def cut(values):
        lib = _library()
        targets, tools, how = _ids(values["cut"]), _ids(values["tools"]), values["how"]
        try:
            if how in ("above", "below"):
                made = (lib.above if how == "above" else lib.below)(targets, tools, step=values["step"] / 1000)
                print(f"Solid operations: {HOW[how]}: {len(targets)} element(s) cut, {made} cutter(s).")
            elif how == "join":
                if len(targets) != 1:
                    raise lib.SolidOperationsError("Union one element at a time with the others.")
                lib.add(targets[0], tools)
                print("Solid operations: Union done.")
            else:
                op = lib.subtract if how == "away" else lib.intersect
                for target in targets:
                    op(target, tools)
                print(f"Solid operations: {HOW[how]}: {len(targets)} element(s).")
        except lib.SolidOperationsError as e:
            raise SystemExit(f"Solid operations: {e}") from None

    @palette.button("Update", icon="wand", tooltip="Work out every Subtract all above and below again, from its elements as they are now")
    def update(values):
        lib = _library()
        print(f"Solid operations: {lib.update(step=values['step'] / 1000)} cut(s) worked out again.")

palette.separator()
palette.text("For the elements selected in the model:")


@palette.button("Make whole", icon="eraser", tooltip="Remove every cut the selected elements take part in")
def make_whole():
    lib = _library()
    ids = [e.id for e in lapin.selection()]
    if not ids:
        raise SystemExit("Solid operations: select the elements to make whole first.")
    print(f"Solid operations: {lib.make_whole(ids)} cut(s) removed.")
