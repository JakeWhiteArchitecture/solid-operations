# lapin: name="Solid operations", version="0.6.0", requires="scripting"
# SPDX-License-Identifier: MIT
"""Solid Operations for Lapin: cutting elements with other elements.

One file, two uses. Run in Lapin's Script panel, it puts the Solid operations palette in My tools (the end of this
file). Imported, as Concept Roof does, it is a library and shows nothing.

Three kinds of operation:

1. **Lapin's own booleans** (subtract, intersect, add) between elements Lapin made itself: one Studio solid less
   another, two solids united. They stay live: move the operator and the target follows. Lapin ignores an operator a
   script built (its body comes from the script), so these refuse one, saying so. With a wall as the target they
   rarely do anything: Lapin's cut order lets the wall cut a Studio solid first, so the solid has a hole where the
   wall is and takes nothing from it. Cut walls with a cutter.

2. **Everything above or below** picked elements: `above()` and
   `below()` read the operators' surfaces back from Lapin and cut the targets with cutters shaped from them: one
   closed body per target where manifold3d and Lapin's studio.cutWithBody are there, else strips in vertical planes.

3. **Cutters**: an invisible solid, shaped as a profile in a vertical plane pushed out across it, that cuts the
   elements it is given. The shape comes from your script, so it can be anything you can draw in a section: the
   space above a roof's underside, the space under a slab, a pocket for a wall plate. Rebuild one by removing it and
   cutting again.

    import solid_operations as so

    profile = so.upward([(0, 3.0), (6, 2.0)], top=5.0)         # everything above a sloping line, in the plane's own (s, z)
    so.cut(walls, profile, origin=(0, 1), right=(1, 0), near=0, far=2, owner="my-script")
    so.remove_cutters("my-script")

The plane: a vertical plane through `origin` (a point on plan) running along `right` (a direction on plan). A
profile point (s, z) lies at origin + s·right, at height z above the project's zero. The solid runs out of the plane
along `extrusion_direction(right)` (`right` turned a quarter clockwise, seen from above), from `near` to `far`.

Lapin draws each profile in a section view of its own plane, named "Cutter plane (Solid operations)": cutters in one
plane share one view. Units are Lapin's: metres.
"""

import io
import json
import math
import os
import sys
import zipfile

import lapinbim as lapin

VERSION = "0.6.0"
PSET = "SolidOperations"
PLANE_VIEW = "Cutter plane (Solid operations)"
LAYER = "SOLID OPERATIONS"  # the drafting layer cutter profiles are drawn on, kept hidden so they never show in 3D


class SolidOperationsError(Exception):
    """Something the caller can put right; its message says what."""


def plain(value):
    """A lapinbim value as ordinary Python lists and dicts."""
    return json.loads(json.dumps(value, default=lambda o: getattr(o, "__dict__", str(o))))


def _nodes() -> list[dict]:
    return plain(lapin.snapshot())["nodes"]


# ---------------------------------------------------------------------------
# 1. Lapin's own booleans
# ---------------------------------------------------------------------------

def script_built(element_id: str) -> bool:
    """Was the element's body made by a script? Lapin's own booleans ignore such an operator."""
    attrs = plain(lapin.model[element_id].attrs)
    return bool(attrs.get("scriptOwned") or attrs.get("owner", "").startswith("script:"))


def _boolean(op: str, target: str, operators: list[str]) -> int:
    operators = [o for o in dict.fromkeys(operators) if o != target]
    if not operators:
        raise SolidOperationsError("Give at least one operator besides the target.")
    built = [o for o in operators if script_built(o)]
    if built:
        raise SolidOperationsError(
            f"Lapin's own {op} ignores elements a script built ({len(built)} of the operators): cut with a cutter instead (cut()).")
    return int(plain(lapin.studio.boolean(op=op, target=target, tools=operators))["added"])


def subtract(target: str, operators: list[str]) -> int:
    """The target less the operators, live. Returns how many operations were added."""
    return _boolean("subtract", target, operators)


def intersect(target: str, operators: list[str]) -> int:
    """Only what the target and the operators share, live."""
    return _boolean("intersect", target, operators)


def add(target: str, operators: list[str]) -> int:
    """The target and the operators united, live (a union)."""
    return _boolean("union", target, operators)


def remove_operations(ids: list[str]) -> int:
    """Every operation these elements take part in, as target or operator, removed: each is whole again."""
    return int(plain(lapin.studio.remove_boolean(ids=list(ids))).get("removed", 0))


# ---------------------------------------------------------------------------
# 2. Profiles (plain Python)
# ---------------------------------------------------------------------------

def upward(underside: list[tuple[float, float]], top: float) -> list[tuple[float, float]]:
    """A profile of everything above a line, up to `top`, in the plane.

    `underside` is a list of (s, z) points from one end to the other, in order along s (steps, where two points
    share an s, are allowed). The profile closes it upward to the level `top`.
    """
    line = _ordered(underside)
    if top <= max(z for _, z in line):
        raise SolidOperationsError("The top of an upward profile must be above its whole underside.")
    return line + [(line[-1][0], top), (line[0][0], top)]


def downward(topside: list[tuple[float, float]], bottom: float) -> list[tuple[float, float]]:
    """A profile of everything below a line, down to `bottom`, in the plane."""
    line = _ordered(topside)
    if bottom >= min(z for _, z in line):
        raise SolidOperationsError("The bottom of a downward profile must be below its whole topside.")
    return line + [(line[-1][0], bottom), (line[0][0], bottom)]


def _ordered(line: list[tuple[float, float]]) -> list[tuple[float, float]]:
    pts = [(float(s), float(z)) for s, z in line]
    if len(pts) < 2:
        raise SolidOperationsError("A line needs two points at least.")
    if any(b[0] < a[0] - 1e-9 for a, b in zip(pts, pts[1:])):
        raise SolidOperationsError("A line's points must run in order along s.")
    if pts[-1][0] - pts[0][0] < 1e-6:
        raise SolidOperationsError("A line must have some length along s.")
    return pts


def unit(direction: tuple[float, float]) -> tuple[float, float]:
    x, y = direction
    size = math.hypot(x, y)
    if size < 1e-9:
        raise SolidOperationsError("A direction must have a length.")
    return x / size, y / size


def extrusion_direction(right: tuple[float, float]) -> tuple[float, float]:
    """Which way a cutter's solid runs out of its plane: `right` turned a quarter clockwise, seen from above."""
    rx, ry = unit(right)
    return ry, -rx


def to_model(origin: tuple[float, float], right: tuple[float, float], s: float, z: float, d: float = 0.0) -> tuple[float, float, float]:
    """Where a profile point (s, z), pushed `d` out of its plane, lies in the model."""
    rx, ry = unit(right)
    nx, ny = extrusion_direction(right)
    return origin[0] + s * rx + d * nx, origin[1] + s * ry + d * ny, z


def area(profile: list[tuple[float, float]]) -> float:
    """A profile's area: positive whichever way round it runs."""
    n = len(profile)
    return abs(sum(profile[k][0] * profile[(k + 1) % n][1] - profile[(k + 1) % n][0] * profile[k][1] for k in range(n))) / 2


# ---------------------------------------------------------------------------
# 3. Cutters
# ---------------------------------------------------------------------------

# LAPIN-WORKAROUND L-02: Lapin's wall booleans fail in some cutter orders; set to 0 (and drop the loop) once they do not.
RETRIES = 6  # times a target Lapin could not cut is cut again
_made_with: dict[str, str] = {}  # each cutter made by this program, and its profile
_views: dict[tuple, tuple[str, float]] = {}  # plane views found during one operation, so the model is not read again for each


def plane_view(origin: tuple[float, float], right: tuple[float, float]) -> tuple[str, float]:
    """The section view a profile in this plane is drawn on, and how far along `right` its start lies from `origin`.

    A view of this name on the same line, facing the same way, is used again; otherwise one is made.
    """
    rx, ry = unit(right)
    key = (round(origin[0], 6), round(origin[1], 6), round(rx, 9), round(ry, 9))
    if key in _views:
        return _views[key]
    for node in _nodes():
        props = node.get("props") or {}
        if node["type"] != "LapinView" or node["name"] != PLANE_VIEW or props.get("kind") != "section":
            continue
        (sx, sy), (ex, ey) = props["start"], props["end"]
        vx, vy = unit((ex - sx, ey - sy))
        across = (origin[0] - sx) * -vy + (origin[1] - sy) * vx
        if abs(vx * ry - vy * rx) < 1e-7 and vx * rx + vy * ry > 0 and abs(across) < 1e-6:
            _views[key] = node["id"], (sx - origin[0]) * rx + (sy - origin[1]) * ry
            return _views[key]
    made = plain(lapin.view.create(kind="section", name=PLANE_VIEW, start=[origin[0], origin[1]],
                                   end=[origin[0] + rx, origin[1] + ry]))
    hide_marker(made["id"])
    _views[key] = made["id"], 0.0
    return _views[key]


def hide_marker(section: str) -> None:
    """A cutter plane's section marker left off every plan (each level's own and the plan views): it is no drawing."""
    try:
        nodes = _nodes()
        plans = ["plan:" + n["id"] for n in nodes if n["type"] == "IfcBuildingStorey"]
        plans += [n["id"] for n in nodes if n["type"] == "LapinView" and (n.get("props") or {}).get("kind") == "plan"]
        for view in plans:
            try:
                lapin.view.show_section(view_id=view, section_id=section, shown=False)
            except Exception:  # noqa: BLE001 - a view that takes no markers
                pass
    except Exception:  # noqa: BLE001 - an older Lapin: the marker stays, the cut is the same
        pass


def cut(targets: list[str], profile: list[tuple[float, float]], origin: tuple[float, float], right: tuple[float, float],
        near: float, far: float, owner: str, name: str = "Cutter", storey: str | None = None) -> str:
    """Cut `targets` with a profile in a vertical plane, pushed out from `near` to `far`. Returns the cutter's id.

    The cutter is a Studio solid that only cuts and is never drawn. `owner` names who made it, so it can be found
    and removed again (cutters(), remove_cutters()).
    """
    targets = list(dict.fromkeys(targets))
    if not targets:
        raise SolidOperationsError("Give the elements to cut.")
    if far - near < 1e-4:
        raise SolidOperationsError("A cutter must run some way out of its plane: far must be beyond near.")
    if len(profile) < 3 or area(profile) < 1e-8:
        raise SolidOperationsError("A cutter's profile must enclose an area.")
    view, start = plane_view(origin, right)
    points = [[round(s - start, 6), round(z, 6)] for s, z in profile]  # the view measures s from its own start
    lapin.drafting.set_layer(name=LAYER, visible=False)  # made the first time; hidden, so profiles never show in 3D
    draft = plain(lapin.drafting.draw(view_id=view, layer=LAYER, shape={"type": "polyline", "pts": points, "closed": True}))["ids"][0]
    made = plain(lapin.studio.extrude(profile_id=draft, depth=far - near, offset=near, cut=targets, name=name,
                                      storey_id=storey or lapin.model[targets[0]].storey))
    lapin.element.set_param(id=made["id"], name="Owner", pset=PSET, kind="text", value=owner)
    _made_with[made["id"]] = draft
    return made["id"]


def cut_many(specs: list[dict], owner: str, name: str = "Cutter", storey: str | None = None) -> list[str]:
    """Several cuts as cut() makes them, sent in three batches (the profiles, the cutters, their owners): Lapin works out
    each target again once for all of them, not once for each, so n cutters cost one rebuild of a target, not n.

    Each spec: {targets, profile, origin, right, near, far}. Returns the cutters' ids, in order."""
    plans = []
    for sp in specs:
        targets = list(dict.fromkeys(sp["targets"]))
        if not targets:
            raise SolidOperationsError("Give the elements to cut.")
        if sp["far"] - sp["near"] < 1e-4:
            raise SolidOperationsError("A cutter must run some way out of its plane: far must be beyond near.")
        if len(sp["profile"]) < 3 or area(sp["profile"]) < 1e-8:
            raise SolidOperationsError("A cutter's profile must enclose an area.")
        view, start = plane_view(sp["origin"], sp["right"])  # the planes' views first: each is made once
        plans.append((targets, view, [[round(x - start, 6), round(z, 6)] for x, z in sp["profile"]], sp["near"], sp["far"]))
    if not plans:
        return []
    lapin.drafting.set_layer(name=LAYER, visible=False)
    where = storey or lapin.model[plans[0][0][0]].storey
    with lapin.batch(name) as b:
        for _, view, points, _, _ in plans:
            lapin.drafting.draw(view_id=view, layer=LAYER, shape={"type": "polyline", "pts": points, "closed": True})
    drafts = [plain(r)["ids"][0] for r in b.results]
    with lapin.batch(name) as b:
        for (targets, _, _, near, far), draft in zip(plans, drafts):
            lapin.studio.extrude(profile_id=draft, depth=far - near, offset=near, cut=targets, name=name, storey_id=where)
    ids = [plain(r)["id"] for r in b.results]
    with lapin.batch(name):
        for made in ids:
            lapin.element.set_param(id=made, name="Owner", pset=PSET, kind="text", value=owner)
    for made, draft in zip(ids, drafts):
        _made_with[made] = draft
    return ids


def _owner_of(attrs: dict) -> str | None:
    for p in attrs.get("params") or []:
        if p.get("pset") == PSET and p.get("name") == "Owner":
            return p.get("value")
    return None


def cutters(owner: str | None = None) -> list[dict]:
    """The cutters in the model (those of one owner, when given): [{id, name, owner, profile}]."""
    out = []
    for node in _nodes():
        props = node.get("props") or {}
        if props.get("void") is not True or props.get("operation") not in ("extrude", "body"):
            continue
        mine = _owner_of(plain(lapin.model[node["id"]].attrs))
        if mine is not None and (owner is None or mine == owner):
            out.append({"id": node["id"], "name": node["name"], "owner": mine, "profile": props.get("profile")})
    return out


def remove_cutters(owner: str) -> int:
    """Remove every cutter of an owner, with its profile: what it cut is whole again. Returns how many went."""
    found = cutters(owner)
    ids = [c["id"] for c in found] + [c["profile"] for c in found if c.get("profile")]
    if ids:
        lapin.element.delete(ids=ids)
    return len(found)


# ---------------------------------------------------------------------------
# 4. Everything above or below picked elements
# ---------------------------------------------------------------------------

OWNER = "solid-operations"
OVERLAP = 0.0005
EDGE_RUN = 0.02  # how far a cutter's surface runs on past a target's faces
# How far past the operators' edge a target's cut carries on level: far enough for a wall's corner beyond a roof's verge,
# not across the wall either side of a beam that crosses it, which is left whole.
RUN_ON = 0.5
FLAT = 0.02  # a face falling less than this (about 1°) counts as flat
MOST_FOR_A_BASE = 24  # strips that differ, beyond which no common base is worked out (it grows with their square)


def triangles_of(ids: list[str]) -> list[tuple]:
    """The elements' surfaces as triangles ((x, y, z), (x, y, z), (x, y, z)) in the model's own coordinates."""
    reply = lapin.export_mesh(ids=list(ids), format="obj", origin="internal")
    data = reply["data"]
    with zipfile.ZipFile(io.BytesIO(bytes(data))) as z:
        text = z.read(next(n for n in z.namelist() if n.endswith(".obj"))).decode("utf-8")
    return obj_triangles(text)


def obj_triangles(text: str) -> list[tuple]:
    """Triangles from an OBJ file Lapin wrote (Y up: x, z, -y), turned back to the model's Z up."""
    points: list[tuple[float, float, float]] = []
    out = []
    for line in text.splitlines():
        if line.startswith("v "):
            _, a, b, c = line.split()[:4]
            points.append((float(a), -float(c), float(b)))
        elif line.startswith("f "):
            idx = []
            for word in line.split()[1:]:
                k = int(word.split("/")[0])
                idx.append(k - 1 if k > 0 else len(points) + k)
            for i in range(1, len(idx) - 1):
                out.append((points[idx[0]], points[idx[i]], points[idx[i + 1]]))
    return out


def _flat(tri) -> tuple | None:
    """A triangle seen from above, with its plane z = a + b·x + c·y; None when it stands upright."""
    (x1, y1, z1), (x2, y2, z2), (x3, y3, z3) = tri
    det = (x2 - x1) * (y3 - y1) - (x3 - x1) * (y2 - y1)
    ax, ay, az = x2 - x1, y2 - y1, z2 - z1
    bx, by, bz = x3 - x1, y3 - y1, z3 - z1
    full = math.sqrt((ay * bz - az * by) ** 2 + (az * bx - ax * bz) ** 2 + det ** 2)
    if abs(det) < 1e-10 or abs(det) < 0.02 * full:
        return None  # upright, or within a degree of it: the exported corners are rounded, so a wall face may lean a hair
    b = ((z2 - z1) * (y3 - y1) - (z3 - z1) * (y2 - y1)) / det
    c = ((x2 - x1) * (z3 - z1) - (x3 - x1) * (z2 - z1)) / det
    return ((x1, y1), (x2, y2), (x3, y3)), (z1 - b * x1 - c * y1, b, c), det


def _inside(corners, det, x, y) -> bool:
    (x1, y1), (x2, y2), (x3, y3) = corners
    l2 = ((x - x1) * (y3 - y1) - (x3 - x1) * (y - y1)) / det
    l3 = ((x2 - x1) * (y - y1) - (x - x1) * (y2 - y1)) / det
    return l2 >= -1e-9 and l3 >= -1e-9 and l2 + l3 <= 1 + 1e-9


def surface_along(tris: list[tuple], origin: tuple[float, float], direction: tuple[float, float], lowest: bool = True) -> list[list[tuple[float, float]]]:
    """The elements' lowest (or highest) surface under a line on plan, as runs of (s, z): s along the line from origin.

    Exact along the line: it breaks where the line crosses an edge seen from above, and where two surfaces cross.
    Where nothing lies over the line, one run ends and the next begins.
    """
    gx, gy = unit(direction)
    flats = []
    for f in (_flat(t) for t in tris):  # only what the line crosses, seen from above
        if not f:
            continue
        across = [(x - origin[0]) * -gy + (y - origin[1]) * gx for x, y in f[0]]
        if min(across) <= 1e-9 and max(across) >= -1e-9:
            flats.append(f)
    stops = set()
    for corners, _, _ in flats:
        for (ax, ay), (bx, by) in zip(corners, corners[1:] + corners[:1]):
            ex, ey = bx - ax, by - ay
            den = gx * ey - gy * ex
            if abs(den) < 1e-12:
                continue
            wx, wy = ax - origin[0], ay - origin[1]
            s = (wx * ey - wy * ex) / den
            t = (wx * gy - wy * gx) / den
            if -1e-9 <= t <= 1 + 1e-9:
                stops.add(round(s, 9))
    stops = sorted(stops)
    runs: list[list[tuple[float, float]]] = []
    run: list[tuple[float, float]] = []

    def line(plane):  # the plane's z along the line, as z = p + q·s
        a, b, c = plane
        return a + b * origin[0] + c * origin[1], b * gx + c * gy

    for s0, s1 in zip(stops, stops[1:]):
        if s1 - s0 < 1e-7:
            continue
        mid = (s0 + s1) / 2
        x, y = origin[0] + mid * gx, origin[1] + mid * gy
        lines = [line(plane) for corners, plane, det in flats if _inside(corners, det, x, y)]
        if not lines:
            if run:
                runs.append(run)
            run = []
            continue
        pick = min if lowest else max
        s, pieces = s0, []
        while s < s1 - 1e-9:  # the lower (or upper) envelope of the planes over this stretch
            here = pick(lines, key=lambda l: (l[0] + l[1] * (s + 1e-9), l[1] if lowest else -l[1]))
            nxt = s1
            for l in lines:
                if abs(l[1] - here[1]) < 1e-12:
                    continue
                cross = (here[0] - l[0]) / (l[1] - here[1])
                if s + 1e-9 < cross < nxt and (l[1] < here[1] if lowest else l[1] > here[1]):
                    nxt = cross
            pieces.append((s, nxt, here))
            s = nxt
        for a, b, (p0, q) in pieces:
            for point in ((a, p0 + q * a), (b, p0 + q * b)):
                point = (round(point[0], 6), round(point[1], 6))
                if not run or run[-1] != point:
                    run.append(point)
    if run:
        runs.append(run)
    return [_straightened(r) for r in runs]


def _straightened(run: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """A run without the points that lie on a straight line between their neighbours."""
    # An upright step of under a quarter of a millimetre is the exported surfaces' rounding (two faces meeting in one
    # plane, rounded apart), not a step: kept, it is a sliver of a face, which Lapin's booleans cannot take.
    run = [q for k, q in enumerate(run) if k == 0 or abs(q[0] - run[k - 1][0]) > 1e-9 or abs(q[1] - run[k - 1][1]) > ROUNDING_STEP]
    run = _despiked(run)
    if len(run) < 3:
        return run
    out = [run[0]]
    for k in range(1, len(run) - 1):
        (ax, ay), (bx, by), (cx, cy) = out[-1], run[k], run[k + 1]
        # kept unless it lies within a twentieth of a millimetre of the line between its neighbours: the exported
        # surfaces are rounded, and a face's triangles meet along diagonals that are no corner at all
        span = math.hypot(cx - ax, cy - ay)
        if bx - ax < 1e-9 or cx - bx < 1e-9 or abs((bx - ax) * (cy - ay) - (by - ay) * (cx - ax)) > 5e-5 * span:
            out.append(run[k])
    out.append(run[-1])
    return out


def main_direction(tris: list[tuple]) -> tuple[tuple[float, float], bool]:
    """Which way the sloping faces fall on plan (their area-weighted main direction), and whether they all fall that way."""
    sxx = sxy = syy = 0.0
    slopes = []
    for f in (_flat(t) for t in tris):
        if not f:
            continue
        _, (_, b, c), det = f
        size = math.hypot(b, c)
        if size < FLAT or abs(det) < 2e-4:
            continue  # flat (a soffit, a plate's top: the exported corners are rounded, so not quite level), or a sliver
        w = abs(det)
        ux, uy = b / size, c / size
        sxx, sxy, syy = sxx + w * ux * ux, sxy + w * ux * uy, syy + w * uy * uy
        slopes.append((ux, uy))
    if not slopes:
        return (1.0, 0.0), True
    angle = 0.5 * math.atan2(2 * sxy, sxx - syy)
    g = (math.cos(angle), math.sin(angle))
    single = all(abs(ux * g[1] - uy * g[0]) < 0.0175 for ux, uy in slopes)  # within a degree
    return g, single


def clip(runs: list[list[tuple[float, float]]], s0: float, s1: float) -> list[list[tuple[float, float]]]:
    """Runs cut to the stretch from s0 to s1."""
    out = []
    for run in runs:
        if run[-1][0] <= s0 or run[0][0] >= s1:
            continue
        cur = []
        for (a0, z0), (a1, z1) in zip(run, run[1:]):
            if a1 <= s0 or a0 >= s1:
                continue
            for a_, z_ in ((a0, z0), (a1, z1)):
                if a1 - a0 > 1e-12 and (a_ < s0 or a_ > s1):
                    edge = s0 if a_ < s0 else s1
                    z_ = z0 + (z1 - z0) * (edge - a0) / (a1 - a0)
                    a_ = edge
                _add(cur, a_, z_)
        if len(cur) > 1 and cur[-1][0] - cur[0][0] > 1e-6:
            out.append(cur)
    return out


def slab(outline: list[tuple[float, float]], n: tuple[float, float], a: float, b: float) -> list[tuple[float, float]]:
    """The part of a convex outline between a and b along n."""
    pts = outline
    for sign, limit in ((1, a), (-1, b)):
        out = []
        for k in range(len(pts)):
            p_, q_ = pts[k], pts[(k + 1) % len(pts)]
            dp = sign * (p_[0] * n[0] + p_[1] * n[1] - limit)
            dq = sign * (q_[0] * n[0] + q_[1] * n[1] - limit)
            if dp >= 0:
                out.append(p_)
            if (dp < 0) != (dq < 0) and abs(dp - dq) > 1e-15:
                f = dp / (dp - dq)
                out.append((p_[0] + (q_[0] - p_[0]) * f, p_[1] + (q_[1] - p_[1]) * f))
        pts = out
        if len(pts) < 3:
            return []
    return pts


def section_of(tris: list[tuple], g: tuple[float, float], lowest: bool) -> list[list[tuple[float, float]]] | None:
    """The lowest (or highest) surface of faces that fall only along g, as runs of (s, z), taken over all of them at
    once as if each ran on for ever across g. None if any of them also falls across g.

    The faces must be the ones over one stretch across g, each running the whole of it: then every one of them is
    there all the way across, and a face's diagonal or a mitred corner of the target changes nothing.
    """
    n = extrusion_direction(g)
    segments = []
    for t in tris:
        f = _flat(t)
        if not f:
            continue
        corners, (a, b, c), _ = f
        if abs(b * n[0] + c * n[1]) > 1e-3:
            return None
        ss = [x * g[0] + y * g[1] for x, y in corners]
        tm = sum(x * n[0] + y * n[1] for x, y in corners) / 3
        slope = b * g[0] + c * g[1]
        z0 = a + b * tm * n[0] + c * tm * n[1]  # z = z0 + slope * s, at any point along the face
        if max(ss) - min(ss) > 1e-6:
            segments.append((min(ss), max(ss), z0, slope))
    if not segments:
        return []
    stops = sorted({v for lo, hi, _, _ in segments for v in (lo, hi)})
    for i, (lo1, hi1, z1, k1) in enumerate(segments):  # where two faces cross
        for lo2, hi2, z2, k2 in segments[i + 1:]:
            if abs(k1 - k2) > 1e-9:
                x = (z2 - z1) / (k1 - k2)
                if max(lo1, lo2) < x < min(hi1, hi2):
                    stops.append(x)
    stops = sorted(stops)
    pick = min if lowest else max
    out, cur = [], []
    for s0, s1 in zip(stops, stops[1:]):
        if s1 - s0 < 1e-7:
            continue
        mid = (s0 + s1) / 2
        here = [seg for seg in segments if seg[0] - 1e-9 <= mid <= seg[1] + 1e-9]
        if not here:
            if len(cur) > 1:
                out.append(cur)
            cur = []
            continue
        best = pick(here, key=lambda seg: seg[2] + seg[3] * mid)
        _add(cur, s0, best[2] + best[3] * s0)
        _add(cur, s1, best[2] + best[3] * s1)
    if len(cur) > 1:
        out.append(cur)
    return [_straightened(r) for r in out if r[-1][0] - r[0][0] > 1e-6]


def strip_profiles(tris: list[tuple], lowest: bool, step: float = 0.1, across: tuple[float, float] | None = None,
                   along: tuple[float, float] | None = None, outline: list[tuple[float, float]] | None = None) -> list[dict]:
    """The cutter planes for everything above (lowest=True) or below the elements: [{origin, right, near, far, runs}].

    Strips run along the faces' main direction and break where a corner of the elements lies across them, so a
    surface that falls one way is cut exactly. Where it also falls across them (a hip), each strip is split into
    pieces `step` wide and the cut steps by that much. Neighbouring strips that come out the same are one.
    """
    g, single = main_direction(tris)
    n = extrusion_direction(g)
    ts = []
    for v in sorted(p[0] * n[0] + p[1] * n[1] for t in tris for p in t):  # corners within half a millimetre are one
        if not ts or v - ts[-1] > OVERLAP:
            ts.append(v)
    if along:  # only as far as asked
        ts = [along[0]] + [v for v in ts if along[0] + OVERLAP < v < along[1] - OVERLAP] + [along[1]]
    if len(ts) < 2:
        return []

    if outline and single:  # falls one way: each stretch from all the faces over the target there, at once
        spans = [(t, [q[0] * n[0] + q[1] * n[1] for q in t]) for t in tris]

        def within(runs, lo, hi):
            """The runs over the target, from lo to hi. Where the target runs on a little past the operators' edge (a
            wall's corner beyond a roof's verge), the surface carries on level from that edge, so nothing is left whole;
            further than RUN_ON (the wall either side of a beam that crosses it), the target there is left whole."""
            # Only across the target: what lies beside it there (a face that does not reach over it) would make this
            # stretch differ from its neighbours for nothing, and give the cutters steps that meet each other.
            runs = [r for r in (_straightened(x) for x in clip(runs, lo, hi)) if len(r) > 1]
            if runs and lo + 1e-6 < runs[0][0][0] <= lo + RUN_ON:
                runs[0] = [(lo, runs[0][0][1])] + runs[0]
            if runs and hi - RUN_ON <= runs[-1][-1][0] < hi - 1e-6:
                runs[-1] = runs[-1] + [(hi, runs[-1][-1][1])]
            # No upright step at the target's edge: the strips' shared surface would take it as a spike of no width.
            # Points along s snapped to a tenth of a millimetre: strips worked out from faces rounded a little apart
            # give steps a few micrometres off upright, and slivers that thin beside another cutter's face are what
            # Lapin's booleans cannot take.
            return [_straightened(tidy_ends(_unique([(_snap(a), z) for a, z in r]), lowest)) for r in runs]

        groups = []  # [near, far, faces, lo, hi, runs]: neighbouring stretches one profile serves
        pending = None
        for a, b in zip(ts, ts[1:]):
            part = slab(outline, n, a, b)
            if not part or max(x * n[0] + y * n[1] for x, y in part) - min(x * n[0] + y * n[1] for x, y in part) < 2 * OVERLAP:
                continue  # the target is not there, or only touches
            ps = [x * g[0] + y * g[1] for x, y in part]
            lo, hi = min(ps), max(ps)
            here = [t for t, tt in spans if min(tt) <= a + OVERLAP and max(tt) >= b - OVERLAP
                    and overlaps(hull([(q[0], q[1]) for q in t]), part, margin=-1e-4)]
            runs = section_of(here, g, lowest)
            if runs is None:
                break  # it falls across g after all: step through it instead
            if not here and b - a > RUN_ON:  # nothing over a long stretch (between two beams, past one's end): left whole
                continue
            if not here:  # the target runs on a little past the operators' end: the neighbouring cut carries on over it
                if groups:
                    g_ = groups[-1]
                    g_[1], g_[3], g_[4] = b, min(g_[3], lo), max(g_[4], hi)
                    g_[5] = within(section_of(g_[2], g, lowest) or [], g_[3], g_[4])
                else:
                    pending = (a, lo, hi) if pending is None else (pending[0], min(pending[1], lo), max(pending[2], hi))
                continue
            if pending is not None:  # what lay before the operators began
                a, lo, hi = pending[0], min(pending[1], lo), max(pending[2], hi)
                pending = None
            runs = within(runs, lo, hi)
            if groups and abs(groups[-1][1] - a) < 1e-9:
                near, _, faces, glo, ghi, gruns = groups[-1]
                both = faces + [t for t in here if t not in faces]
                joint = section_of(both, g, lowest)
                if joint is not None and _same(within(joint, glo, ghi), gruns) and _same(within(joint, lo, hi), runs):
                    lo, hi = min(lo, glo), max(hi, ghi)
                    groups[-1] = [near, b, both, lo, hi, within(joint, lo, hi)]
                    continue
            groups.append([a, b, here, lo, hi, runs])
        else:
            groups = [x for x in groups if x[5]]
            return [{"origin": (0.0, 0.0), "right": g, "near": near, "far": far, "runs": runs}
                    for near, far, _, _, _, runs in groups]

    def runs_at(t):
        runs = surface_along(tris, (t * n[0], t * n[1]), g, lowest)
        return [_straightened(r) for r in clip(runs, *across)] if across else runs

    out: list[dict] = []
    for a, b in zip(ts, ts[1:]):
        pieces = 1 if single else max(1, math.ceil((b - a) / max(step, 0.005)))
        if pieces == 1 and b - a > 2 * step:  # an edge running at a slant across the strip: follow it in steps too
            hair = min(OVERLAP, (b - a) / 4)
            start, end = runs_at(a + hair), runs_at(b - hair)
            if not _same(start, end):
                pieces = math.ceil((b - a) / max(step, 0.005))
        for k in range(pieces):
            near, far = a + (b - a) * k / pieces, a + (b - a) * (k + 1) / pieces
            runs = runs_at((near + far) / 2)
            if out and abs(out[-1]["far"] - near) < 1e-9 and _same(out[-1]["runs"], runs):
                out[-1]["far"] = far
            else:
                out.append({"origin": (0.0, 0.0), "right": g, "near": near, "far": far, "runs": runs})
    return [o for o in out if o["runs"]]


def _same(a, b) -> bool:
    return len(a) == len(b) and all(len(x) == len(y) and all(abs(p[0] - q[0]) < 5e-5 and abs(p[1] - q[1]) < 5e-5 for p, q in zip(x, y))
                                    for x, y in zip(a, b))


def _add(cur: list[tuple[float, float]], s: float, z: float) -> None:
    """A point onto a run, unless it repeats the last one (within the micrometres the exported surfaces are rounded to)."""
    point = (round(s, 6), round(z, 6))
    if not cur or abs(cur[-1][0] - point[0]) > 1e-9 or abs(cur[-1][1] - point[1]) > 2e-5:
        cur.append(point)


def _at(run: list[tuple[float, float]], s: float, side: int) -> float | None:
    """A run's z at s, from the left (side -1) or the right (+1) of a step; None where the run is not."""
    if s < run[0][0] - 1e-9 or s > run[-1][0] + 1e-9:
        return None
    pts = run if side > 0 else run[::-1]
    for (a0, z0), (a1, z1) in zip(pts, pts[1:]):
        lo, hi = min(a0, a1), max(a0, a1)
        if lo - 1e-9 <= s <= hi + 1e-9 and hi - lo > 1e-9:
            if (side > 0 and s < hi - 1e-9) or (side < 0 and s > lo + 1e-9) or s in (run[0][0], run[-1][0]):
                return z0 + (z1 - z0) * (s - a0) / (a1 - a0)
    ends = [z for a_, z in run if abs(a_ - s) < 1e-9]
    return ends[-1 if side > 0 else 0] if ends else None


def _stops(runs: list[list[tuple[float, float]]]) -> list[float]:
    """Every s where one of the runs bends or steps, and where two of them cross."""
    stops = {round(a_, 9) for run in runs for a_, _ in run}
    segs = [(a0, z0, a1, z1) for run in runs for (a0, z0), (a1, z1) in zip(run, run[1:]) if a1 - a0 > 1e-9]
    for i, (a0, z0, a1, z1) in enumerate(segs):
        k0 = (z1 - z0) / (a1 - a0)
        for b0, y0, b1, y1 in segs[i + 1:]:
            lo, hi = max(a0, b0), min(a1, b1)
            if hi - lo < 1e-9:
                continue
            k1 = (y1 - y0) / (b1 - b0)
            if abs(k0 - k1) < 1e-12:
                continue
            x = ((y0 - k1 * b0) - (z0 - k0 * a0)) / (k0 - k1)
            if lo + 1e-9 < x < hi - 1e-9:
                stops.add(round(x, 9))
    return sorted(stops)


def _envelope(runs: list[list[tuple[float, float]]], pick, stops: list[float], every: bool = True) -> list[list[tuple[float, float]]]:
    """The runs' upper (pick=max) or lower envelope, as runs of (s, z): only where every run is, or (every=False)
    wherever any is."""
    out, cur = [], []
    for s_ in stops:
        left = [_at(r, s_, -1) for r in runs]
        right = [_at(r, s_, 1) for r in runs]
        if every:
            l = pick(left) if None not in left else None
            r = pick(right) if None not in right else None
        else:
            l = pick([z for z in left if z is not None]) if any(z is not None for z in left) else None
            r = pick([z for z in right if z is not None]) if any(z is not None for z in right) else None
        for z in (l, r):
            if z is None:
                if cur and len(cur) > 1:
                    out.append(cur)
                cur = []
            else:
                _add(cur, s_, z)
    if len(cur) > 1:
        out.append(cur)
    return [_straightened(r) for r in out if r[-1][0] - r[0][0] > 1e-6]


def _differs(run: list[tuple[float, float]], base: list[list[tuple[float, float]]], lowest: bool, stops: list[float]) -> list[list[tuple[float, float]]]:
    """The stretches of a run that cut more than the base: below it for everything above, or where there is no base.

    Between two neighbouring stops both are straight, so each stretch between stops is judged at its middle: a run
    that leaves the base at a point where the two meet is caught from there.
    """
    out, cur = [], []
    pts = sorted(set(stops))
    for s0, s1 in zip(pts, pts[1:]):
        if s1 - s0 < 1e-9:
            continue
        mid = (s0 + s1) / 2
        z = _at(run, mid, 1)
        zb = next((v for v in (_at(b, mid, 1) for b in base) if v is not None), None)
        more = z is not None and (zb is None or (z < zb - 1e-4 if lowest else z > zb + 1e-4))
        if not more:
            if len(cur) > 1:
                out.append(cur)
            cur = []
            continue
        z0, z1 = _at(run, s0, 1), _at(run, s1, -1)
        if not cur or abs(cur[-1][0] - s0) > 1e-12:
            if len(cur) > 1:
                out.append(cur)
            cur = []
        _add(cur, s0, z0)
        _add(cur, s1, z1)
    if len(cur) > 1:
        out.append(cur)

    def worth(r):  # a sliver (under half a millimetre deeper than the base, or under a millimetre long) cuts nothing
        if r[-1][0] - r[0][0] < 1e-3:  # anyone could see, and slivers are what Lapin's booleans cannot take
            return False
        depth = 0.0
        for a, z in r:
            zb = next((v for v in (_at(b, a, 1) if a < b[-1][0] else _at(b, a, -1) for b in base) if v is not None), None)
            if zb is None:
                return True
            depth = max(depth, (zb - z) if lowest else (z - zb))
        return depth >= POCKET_MIN
    out = [r for r in out if worth(r)]
    # Each stretch runs on half a millimetre along the run past where it stops cutting more, so a pocket's ends never
    # lie on the base's own faces: Lapin applies a wall's cutters in no set order, and faces that meet exactly can
    # leave the wall unsound for the next cut.
    grown = []
    for r in out:
        if r[-1][0] - r[0][0] <= 1e-6:
            continue
        start, end = max(run[0][0], r[0][0] - OVERLAP), min(run[-1][0], r[-1][0] + OVERLAP)
        head, tail = [], []
        # The run-on lies a hair under the base's surface (over it, for everything below), never on it: two cutters
        # with faces on one another fail Lapin's booleans in some of the orders it applies them in.
        sink = -SINK if lowest else SINK

        def low(z):
            return None if z is None else z + sink
        # Where the run has no step there, the run-on slopes straight into the stretch: an upright step of only the
        # hair it lies under the base is a sliver of a face, and Lapin's booleans fail on those too.
        def stepped(a, z):
            return z is not None and abs(z - a) > 2 * SINK
        if start < r[0][0] - 1e-9:  # back along the run, up any step it makes where the stretch starts
            head = [(start, low(_at(run, start, 1)))]
            if stepped(r[0][1], low(_at(run, r[0][0], -1))):
                head.append((r[0][0], low(_at(run, r[0][0], -1))))
        if end > r[-1][0] + 1e-9:   # and on along it, down any step where the stretch stops
            tail = [(end, low(_at(run, end, -1)))]
            if stepped(r[-1][1], low(_at(run, r[-1][0], 1))):
                tail.insert(0, (r[-1][0], low(_at(run, r[-1][0], 1))))
        pts = []
        for q in head + r + tail:
            if q[1] is not None:
                _add(pts, q[0], q[1])
        grown.append(_straightened(pts))
    return grown


SNAP = 1e-4  # cutters' points along s, to a tenth of a millimetre
# LAPIN-WORKAROUND L-07: Lapin's exported meshes are rounded to about 0.1 mm; not needed once they come at full precision.
ROUNDING_STEP = 2.5e-4  # an upright step smaller than this in a run is rounding, and is taken out
SINK = 1e-4  # how far a pocket's run-on lies under the base's surface
POCKET_MIN = 5e-4  # a pocket cutting less than this deeper than the base is left out


def _snap(a: float) -> float:
    return round(round(a / SNAP) * SNAP, 6)


def _despiked(run: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """A run without upright spikes (up and straight back down, or down and up, within a micrometre along s): a profile
    with one touches itself, and the solid made of it is not closed, so Lapin cannot cut with it."""
    run = list(run)
    changed = True
    while changed and len(run) >= 3:
        changed = False
        for k in range(1, len(run) - 1):
            (a0, z0), (a1, z1), (a2, z2) = run[k - 1], run[k], run[k + 1]
            if abs(a0 - a1) < 1e-6 and abs(a1 - a2) < 1e-6 and (z1 - z0) * (z2 - z1) < 0:
                run = run[:k] + run[k + 1:]
                changed = True
                break
    return run


def _unique(run: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """A run without a point repeated straight after itself (an edge of no length in the profile), and without spikes;
    its points along s snapped to SNAP."""
    out = []
    for q in ((_snap(a), z) for a, z in run):
        if not out or abs(q[0] - out[-1][0]) > 1e-7 or abs(q[1] - out[-1][1]) > 1e-7:
            out.append(q)
    return _despiked(out)


def past_faces(run: list[tuple[float, float]], outline: list, c: dict) -> list[tuple[float, float]]:
    """A cutter's run carried on, level, EDGE_RUN past the target's faces where it reaches them: a cutter whose side lies
    exactly on a face leaves a skin of no thickness standing there, full height (seen as a line through a roof). Only a
    finished cutter's ends that reach the target's edge, so the surface the strips share is not changed."""
    if len(run) < 2:
        return run
    g = c["right"]
    n = extrusion_direction(g)
    part = slab(outline, n, min(c["near"], c["far"]), max(c["near"], c["far"]))
    if not part:
        return run
    ss = [x * g[0] + y * g[1] for x, y in part]
    lo, hi = min(ss), max(ss)
    if lo - EDGE_RUN + 1e-9 < run[0][0] <= lo + 1e-4:
        run = [(lo - EDGE_RUN, run[0][1])] + run
    if hi - 1e-4 <= run[-1][0] < hi + EDGE_RUN - 1e-9:
        run = run + [(hi + EDGE_RUN, run[-1][1])]
    return run


def tidy_ends(run: list[tuple[float, float]], lowest: bool) -> list[tuple[float, float]]:
    """A run without a step at either end: the profile rises (or falls) upright from its ends anyway, and a step there
    would make it double back on itself, which Lapin cannot cut with. The inner point is kept, the surface as it
    reaches the end: what lies past the end (a face beyond a wall's edge) is not over the target, and taking it
    would tilt the run's last stretch and leave a sliver of the target standing."""
    run = list(run)
    while len(run) > 2 and abs(run[-1][0] - run[-2][0]) < 1e-9:
        run = run[:-1]
    while len(run) > 2 and abs(run[1][0] - run[0][0]) < 1e-9:
        run = run[1:]
    return run


def base_and_pockets(strips: list[dict], lowest: bool) -> list[dict]:
    """The strips as cutters: one base the whole length, and pockets only where a strip's surface cuts more.

    The base follows the surface wherever every strip agrees (the highest of their surfaces, for everything above),
    so a wall's brick under a roof that only changes over its wall plate is cut by one piece, with no seam drawn
    across it. Each strip then cuts its own pockets where its surface lies lower; neighbouring strips with the same
    pockets share them. Each cutter: {origin, right, near, far, runs}.
    """
    if not strips:
        return []
    strip_runs = [x["runs"][0] if len(x["runs"]) == 1 else None for x in strips]
    if None in strip_runs:  # a strip with a gap: no common base, each strip cuts alone
        return strips
    unique = []
    for r in strip_runs:
        if not any(_same([r], [u]) for u in unique):
            unique.append(r)
    if len(unique) > MOST_FOR_A_BASE:  # too many different strips to merge quickly: each cuts alone, identical neighbours as one
        out = []
        for x in strips:
            if out and abs(out[-1]["far"] - x["near"]) < 1e-9 and _same(out[-1]["runs"], x["runs"]):
                out[-1]["far"] = x["far"]
            else:
                out.append(dict(x))
        return out
    # The base follows the strips wherever any of them is: a strip runs only across the target where it lies, so
    # where one has no surface the target is not there in its stretch.
    base = _envelope(unique, max if lowest else min, _stops(unique), every=False)
    right = strips[0]["right"]
    out = [{"origin": (0.0, 0.0), "right": right, "near": strips[0]["near"], "far": strips[-1]["far"], "runs": base, "base": True}]
    for x in strips:
        extra = _differs(x["runs"][0], base, lowest, _stops([x["runs"][0]] + base))
        if not extra:
            continue
        last = out[-1]
        if not last.get("base") and abs(last["far"] - x["near"]) < 1e-9 and _same(last["runs"], extra):
            last["far"] = x["far"]
        else:
            out.append({"origin": (0.0, 0.0), "right": right, "near": x["near"], "far": x["far"], "runs": extra})
    return [o for o in out if o["runs"]]


def hull(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """The convex hull of points on plan, anticlockwise."""
    pts = sorted(set((round(x, 6), round(y, 6)) for x, y in points))
    if len(pts) < 3:
        return pts

    def turn(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p_ in pts:
        while len(lower) >= 2 and turn(lower[-2], lower[-1], p_) <= 0:
            lower.pop()
        lower.append(p_)
    for p_ in reversed(pts):
        while len(upper) >= 2 and turn(upper[-2], upper[-1], p_) <= 0:
            upper.pop()
        upper.append(p_)
    return lower[:-1] + upper[:-1]


def overlaps(a: list[tuple[float, float]], b: list[tuple[float, float]], margin: float = 0.0) -> bool:
    """Do two convex outlines on plan overlap (or come within `margin`)? By separating axes."""
    for poly in (a, b):
        n = len(poly)
        for k in range(n):
            (x1, y1), (x2, y2) = poly[k], poly[(k + 1) % n]
            nx, ny = y1 - y2, x2 - x1
            size = math.hypot(nx, ny)
            if size < 1e-12:
                continue
            nx, ny = nx / size, ny / size
            pa = [x * nx + y * ny for x, y in a]
            pb = [x * nx + y * ny for x, y in b]
            if max(pa) < min(pb) - margin or max(pb) < min(pa) - margin:
                return False
    return True


def overlap_test(outline: list[tuple[float, float]], margin: float = 0.0):
    """overlaps(shape, outline, margin) for many small shapes against one outline: the outline's own axes and its
    extent along them worked out once (a curved wall's outline has a hundred sides, a roof face's three)."""
    axes = []
    m = len(outline)
    for k in range(m):
        (x1, y1), (x2, y2) = outline[k], outline[(k + 1) % m]
        nx, ny = y1 - y2, x2 - x1
        size = math.hypot(nx, ny)
        if size < 1e-12:
            continue
        nx, ny = nx / size, ny / size
        pb = [x * nx + y * ny for x, y in outline]
        axes.append((nx, ny, min(pb), max(pb)))
    box = _box2(outline)

    def test(shape: list[tuple[float, float]]) -> bool:
        if not _boxes_meet(_box2(shape), box, margin):
            return False
        for nx, ny, lo, hi in axes:
            pa = [x * nx + y * ny for x, y in shape]
            if max(pa) < lo - margin or hi < min(pa) - margin:
                return False
        n = len(shape)
        for k in range(n):
            (x1, y1), (x2, y2) = shape[k], shape[(k + 1) % n]
            nx, ny = y1 - y2, x2 - x1
            size = math.hypot(nx, ny)
            if size < 1e-12:
                continue
            nx, ny = nx / size, ny / size
            pa = [x * nx + y * ny for x, y in shape]
            pb = [x * nx + y * ny for x, y in outline]
            if max(pa) < min(pb) - margin or max(pb) < min(pa) - margin:
                return False
        return True
    return test


def _box2(poly: list[tuple[float, float]]) -> tuple[float, float, float, float]:
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


def _boxes_meet(a, b, margin: float) -> bool:
    """Could two outlines with these boxes overlap (within `margin`)? False only when they surely do not."""
    return not (a[2] < b[0] - margin or b[2] < a[0] - margin or a[3] < b[1] - margin or b[3] < a[1] - margin)


SLIVER = 1e-4  # a triangle thinner than this (metres, across its longest side) has no surface worth cutting to


# LAPIN-WORKAROUND L-06: Lapin's exported meshes carry hair-thin triangles; not needed once it triangulates without them.
def _sliver(tri) -> bool:
    """A triangle of next to no width: an operator's faces triangulated with a corner almost on a side. Its slope, worked
    out from that hair, can point anywhere, and taken as a face of the operator it makes a surface that falls one way
    look as if it fell two (cut in steps, with hundreds of cutters)."""
    a, b, c = tri
    u = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    v = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
    cross = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
    area2 = math.sqrt(cross[0] ** 2 + cross[1] ** 2 + cross[2] ** 2)
    longest = max(math.dist(a, b), math.dist(b, c), math.dist(c, a))
    return longest <= 0 or area2 / longest < SLIVER


def footprints(targets: list[str]) -> dict[str, list[tuple[float, float]]]:
    """Each target's outline on plan (the convex hull of its surfaces)."""
    return {t: hull([(p[0], p[1]) for tri in triangles_of([t]) for p in tri]) for t in targets}


def _reach(outline: list[tuple[float, float]], g: tuple[float, float]) -> tuple[float, float]:
    """How far an outline on plan runs across the strips (along the strips' push)."""
    n = extrusion_direction(g)
    ts = [x * n[0] + y * n[1] for x, y in outline]
    return min(ts), max(ts)


def box_of(element: str) -> list[list[float]]:
    """An element's box, [[xmin, ymin, zmin], [xmax, ymax, zmax]], read without keeping a measure: Lapin keeps at most 200
    measures on a connection, and a Python that stays open (the Script panel's) would run out of them."""
    name = f"element.{element}.bbox"
    try:
        return plain(lapin.measure_value(name))
    except AttributeError:  # a lapinbim without measure_value: define it, read it, let it go
        try:
            return plain(lapin.measure(name))
        finally:
            try:
                lapin.remove_measure(name)
            except Exception:  # noqa: BLE001
                pass


def _bbox(ids: list[str]) -> tuple[float, float]:
    boxes = [box_of(i) for i in ids]
    return min(b[0][2] for b in boxes), max(b[1][2] for b in boxes)


# One closed body per target instead of strips (Lapin's studio.cutWithBody, Lapin register L-20): the space above the
# operators' lowest surface (below their highest, for below()) over the target, made with manifold3d. Each target is
# then cut once, by one cutter, whatever way the surface falls. Without manifold3d, or with a Lapin that has no such
# command, the strips below are cut as before.
try:
    import manifold3d as _m3d
    import numpy as _np
except ImportError:  # pragma: no cover - the strips still work
    _m3d = None
_lapin_cuts_with_bodies: bool | None = None  # found out on the first try
TIDY = 3e-4  # what a body is simplified to (metres)
BODY_MARGIN = 0.01  # how far a body cutter reaches past a target's outline on plan (metres)


def _prism(tri, level: float):
    """A triangle pushed straight up (or down) to a level: six points, eight triangles, outward. None if it stands upright."""
    (ax, ay, az), (bx, by, bz), (cx, cy, cz) = tri
    if abs((bx - ax) * (cy - ay) - (by - ay) * (cx - ax)) < 1e-10:
        return None
    if (bx - ax) * (cy - ay) - (by - ay) * (cx - ax) < 0:  # anticlockwise seen from above
        (bx, by, bz), (cx, cy, cz) = (cx, cy, cz), (bx, by, bz)
    face = [(ax, ay, az), (bx, by, bz), (cx, cy, cz)]
    flat = [(x, y, level) for x, y, _ in face]
    lower, upper = (face, flat) if level > max(az, bz, cz) else (flat, face)
    verts = _np.array(lower + upper, dtype=_np.float64)
    tris = [(0, 2, 1), (3, 4, 5)]
    for i in range(3):
        j = (i + 1) % 3
        tris += [(i, j, 3 + j), (i, 3 + j, 3 + i)]
    solid = _m3d.Manifold(_m3d.Mesh64(vert_properties=verts, tri_verts=_np.array(tris, dtype=_np.uint64)))
    return None if solid.is_empty() else solid


def extrusion_body(tris: list[tuple], outline: list[tuple[float, float]], level: float, other: float, margin: float = 0.01):
    """The space between the triangles and `level` (above them when `level` is over them all, below when under), over
    `outline` on plan (grown by `margin`), as one manifold3d solid: every triangle pushed to `level` and the lot united,
    so it is the space above the lowest surface (or below the highest), whichever way its faces fall. `other` is the far
    side of the targets from `level`, so the outline's prism reaches past them. None when nothing is left."""
    # Each point on Lapin's 0.1 mm grid first: points an export rounded alike but computed apart differ in their last
    # bits, and faces that should meet exactly then leave a body of thousands of slivers where the prisms overlap.
    tris = [tuple(tuple(round(c, 4) for c in p) for p in t) for t in tris]
    prisms = [p for p in (_prism(t, level) for t in tris) if p is not None]
    if not prisms:
        return None
    union = _m3d.Manifold.batch_boolean(prisms, _m3d.OpType.Add)
    lo, hi = min(level, other) - 1.0, max(level, other) + 1.0
    plan = _m3d.CrossSection([[list(p) for p in _ordered_ccw(outline)]]).offset(margin, _m3d.JoinType.Miter)
    reach = plan.extrude(hi - lo).translate((0, 0, lo))
    # Simplified to a few tenths of a millimetre: where many prisms met, edges a hair long are left, which make Lapin's
    # boolean work harder and gain nothing at a drawing's scale.
    body = (union ^ reach).simplify(TIDY)
    return None if body.is_empty() or body.volume() < 1e-9 else body


def _ordered_ccw(outline: list[tuple[float, float]]) -> list[tuple[float, float]]:
    n = len(outline)
    signed = sum(outline[k][0] * outline[(k + 1) % n][1] - outline[(k + 1) % n][0] * outline[k][1] for k in range(n))
    return list(outline) if signed >= 0 else list(outline)[::-1]


def body_mesh(body, grid: bool = False) -> dict:
    """A manifold3d solid as the mesh Lapin takes: {positions: [x, y, z, ...], indices: [a, b, c, ...]}, exactly. Closed by
    its indices as it is, Lapin keeps it so (studio.cutWithBody), not welded to the 0.1 mm grid a script's body is.
    grid: each point rounded to 0.1 mm, its indices kept, so it is still closed."""
    mesh = body.to_mesh64()
    points = mesh.vert_properties[:, :3]
    return {"positions": (_np.round(points, 4) if grid else points).ravel().tolist(), "indices": mesh.tri_verts.ravel().tolist()}


def cut_with_body(targets: list[str], body: dict, owner: str, name: str = "Cutter", storey: str | None = None) -> str:
    """Cut `targets` with a closed body ({positions, indices}, {faces} or {parts}, as create_body takes). Returns its id.

    Needs a Lapin with studio.cutWithBody (Lapin register L-20).
    """
    targets = list(dict.fromkeys(targets))
    if not targets:
        raise SolidOperationsError("Give the elements to cut.")
    made = plain(lapin.studio.cut_with_body(body=body, cut=targets, name=name, storey_id=storey or lapin.model[targets[0]].storey))
    lapin.element.set_param(id=made["id"], name="Owner", pset=PSET, kind="text", value=owner)
    return made["id"]


def _body_cut(target: str, tris: list[tuple], outline, level: float, other: float, owner: str, name: str, storey: str) -> list[str] | None:
    """One cutter for the target, a body; None when bodies cannot be cut here (no manifold3d, or an older Lapin)."""
    global _lapin_cuts_with_bodies
    if _m3d is None or _lapin_cuts_with_bodies is False or os.environ.get("SO_STRIPS"):
        return None
    body = extrusion_body(tris, outline, level, other, margin=BODY_MARGIN)
    if body is None:
        return []
    # LAPIN-WORKAROUND L-22: Lapin cuts some bodies wrongly and reports no failure; once it does not, send each body once,
    # exactly, with no look afterwards (drop the loop over grid, _left_standing and its strips fallback here).
    # Lapin turns the body into faces before it cuts, and some bodies it cuts wrongly without saying so: with its points
    # exact, where faces a hair apart lie side by side; rounded, where a thin triangle collapses and leaves a gap. So the
    # target is looked at after each cut, the body sent exactly first, rounded next, and strips after that.
    for grid in (False, True):
        try:
            made = cut_with_body([target], body_mesh(body, grid), owner, name=name, storey=storey)
        except Exception as e:  # noqa: BLE001
            if os.environ.get("SO_DEBUG"):
                print("SO body cut failed for", target, repr(e)[:300], file=sys.stderr)
            if "cutWithBody" in str(e) or "cut_with_body" in str(e):
                _lapin_cuts_with_bodies = False  # an older Lapin: strips from now on
                return None
            if "must be closed" in str(e):
                continue  # Lapin did not take this body as closed
            raise
        _lapin_cuts_with_bodies = True
        standing = _left_standing(target, tris, lowest=level > other)
        if not standing:
            return [made]
        if os.environ.get("SO_DEBUG"):
            print("SO body left", standing, "corners standing on", target, "grid" if grid else "exact", file=sys.stderr)
        lapin.element.delete(ids=[made])
    return None  # strips for this target


# LAPIN-WORKAROUND L-22: only needed while Lapin can cut a body wrongly without saying so.
def _left_standing(target: str, tris: list[tuple], lowest: bool, tol: float = 0.002) -> int:
    """How many of the target's corners still stand out through the faces (above their highest, below their lowest for
    lowest=False) by more than `tol`: what a cut Lapin got wrong leaves. Measured against the far side, not the surface
    cut to: a corner on the edge of a face that only touches the target (a soffit at a wall's face) is not left over."""
    flats = [f for f in (_flat(t) for t in tris) if f]
    boxes = [(min(x for x, _ in f[0]), max(x for x, _ in f[0]), min(y for _, y in f[0]), max(y for _, y in f[0])) for f in flats]

    def over(x, y):
        return [f for f, (x0, x1, y0, y1) in zip(flats, boxes) if x0 - 1e-6 <= x <= x1 + 1e-6 and y0 - 1e-6 <= y <= y1 + 1e-6
                and _inside(f[0], f[2], x, y)]

    standing = 0
    for x, y, z in {p for t in triangles_of([target]) for p in t}:
        # A corner on the faces' outline seen from above is not under them: a slot's edge under a beam that crosses a
        # wall, the wall beside it rightly whole. It counts only where the faces lie all round it, `tol` away.
        if not all(over(x + dx, y + dy) for dx, dy in ((tol, 0), (-tol, 0), (0, tol), (0, -tol))):
            continue
        zs = [a + b * x + c * y for f in over(x, y) for a, b, c in (f[1],)]
        if zs and (z > max(zs) + tol if lowest else z < min(zs) - tol):
            standing += 1
    return standing


def _extrude(how: str, targets: list[str], operators: list[str], step: float) -> int:
    targets = [t for t in dict.fromkeys(targets) if t not in operators]
    operators = list(dict.fromkeys(operators))
    if not targets or not operators:
        raise SolidOperationsError("Give the elements to cut and at least one element that cuts them.")
    outlines = footprints(targets)
    every = [t for t in triangles_of(operators) if not _sliver(t)]
    shapes = [hull([(p[0], p[1]) for p in t]) for t in every]
    low, high = _bbox(targets + operators)
    storey = lapin.model[targets[0]].storey
    owner = "|".join([OWNER, how, ",".join(operators), ",".join(targets)])
    name = "Subtract all above" if how == "above" else "Subtract all below"
    lowest = how == "above"
    _views.clear()
    made = 0
    strips_for: set[str] = set()  # targets a body did not cut: strips for them

    def cut_target(target: str, alone: bool) -> list[str]:
        """Cut one target; the ids of what was made. alone: each strip its own cutter (no shared base)."""
        made_here = []
        outline = outlines[target]
        over = overlap_test(outline, -1e-4)
        tris = [t for t, h in zip(every, shapes) if over(h)]  # over it, not just touching
        if not tris:
            return made_here
        if target not in strips_for:
            level, other = (high + 1.0, low) if lowest else (low - 1.0, high)
            # The faces within a centimetre of it too: a body ending exactly on one of its faces (a valley over a mitred
            # corner) would leave a skin of no thickness standing there.
            close = overlap_test(outline, BODY_MARGIN)
            near = [t for t, h in zip(every, shapes) if close(h)]
            body = _body_cut(target, near, outline, level, other, owner, name, storey)
            if body is not None:
                return body
            strips_for.add(target)
        plans = by_direction(tris, outline, lowest) or [tris]  # each way the faces fall exact, where that is the whole truth
        cutters_ = []
        for group in plans:
            g, _ = main_direction(group)
            along = _reach(outline, g)
            ss = [x * g[0] + y * g[1] for x, y in outline]
            strips = strip_profiles(group, lowest=lowest, step=step, across=(min(ss) - 0.05, max(ss) + 0.05),
                                    along=(along[0] - 0.01, along[1] + 0.01), outline=outline)
            strips = [x for x in strips if x["runs"]]
            cutters_ += strips if alone else base_and_pockets(strips, lowest=lowest)
        specs = []
        for c in cutters_:
            for run in c["runs"]:
                run = past_faces(tidy_ends(_unique(run), lowest), outline, c)
                if run[-1][0] - run[0][0] < 2 * OVERLAP:
                    continue  # nothing to cut
                profile = upward(run, high + 1.0) if lowest else downward(run, low - 1.0)
                # Cutters overlap their neighbours by half a millimetre along the strips: one ending exactly on a
                # target's edge leaves a hairline flaw in it, and Lapin's next cut of that target then fails.
                specs.append({"targets": [target], "profile": profile, "origin": c["origin"], "right": c["right"],
                              "near": c["near"] - OVERLAP, "far": c["far"] + OVERLAP})
        # all the target's strips at once: Lapin works the target out again once, not once for each strip
        made_here += cut_many(specs, owner, name=name, storey=storey)
        return made_here

    mine = {target: cut_target(target, alone=False) for target in targets}
    # Lapin applies a target's cutters in the order of their ids, which differ every time: in some orders its booleans
    # fail on faces that meet within a hair. Where one failed, the target's cutters are made again (other ids, another
    # order), from the third time one cutter for each strip, the plainest set.
    for attempt in range(RETRIES + 1):
        failed = _failing(targets)  # one look at the model, not one per target
        failing = [t for t in targets if mine.get(t) and t in failed]
        if os.environ.get("SO_DEBUG"):
            print("SO retry", attempt, failing, file=sys.stderr)
        if not failing or attempt == RETRIES:
            break
        for target in failing:
            gone = mine[target] + [_made_with[c] for c in mine[target] if c in _made_with]
            lapin.element.delete(ids=gone)
            first = target not in strips_for
            strips_for.add(target)  # a body Lapin could not cut with: strips from now on
            mine[target] = cut_target(target, alone=attempt >= 2 and not first)
    made = sum(len(v) for v in mine.values())
    if not made:
        raise SolidOperationsError("None of the operators lies over the elements to cut.")
    return made


def _groups(tris: list[tuple]) -> list[list[tuple]]:
    """The faces in groups by the way they fall on plan (to within a degree, either sense), the level ones in every group."""
    axes, groups, level = [], [], []
    for t in tris:
        f = _flat(t)
        if not f:
            continue
        _, (_, b, c), det = f
        size = math.hypot(b, c)
        if size < FLAT or abs(det) < 2e-4:
            level.append(t)
            continue
        ux, uy = b / size, c / size
        for k, (ax, ay) in enumerate(axes):
            if abs(ux * ay - uy * ax) < 0.0175:
                groups[k].append(t)
                break
        else:
            axes.append((ux, uy))
            groups.append([t])
    return [g + level for g in groups]


def _strip_surface(strips: list[dict], g, n, x: float, y: float) -> float | None:
    """The surface the strips cut along at a point on plan: the lowest of their runs over it; None where none is."""
    s_, t_ = x * g[0] + y * g[1], x * n[0] + y * n[1]
    best = None
    for st in strips:
        lo, hi = min(st["near"], st["far"]), max(st["near"], st["far"])
        if not lo - 1e-9 <= t_ <= hi + 1e-9:
            continue
        for run in st["runs"]:
            z = _at(run, s_, 1) if s_ < run[-1][0] else _at(run, s_, -1)
            if z is not None:
                best = z if best is None else min(best, z)
    return best


def by_direction(tris: list[tuple], outline: list, lowest: bool) -> list[list[tuple]] | None:
    """Faces falling two or more ways over a target, as groups each cut exactly on its own, when that is right.

    The cuts of several groups together take away everything above the lowest of them: right under the hips and
    ridges of a roof (there its underside is the lowest of its planes), wrong under a valley. So the groups are used
    only when, at points all over the target, the lowest of their strips is the operators' own lowest surface to a
    millimetre; otherwise None, and the faces are followed in steps as one."""
    if not lowest:
        return None
    groups = _groups(tris)
    if len(groups) < 2:
        return None
    ss_all = []
    for group in groups:
        g, single = main_direction(group)
        if not single:
            return None
        n = extrusion_direction(g)
        along = _reach(outline, g)
        ss = [x * g[0] + y * g[1] for x, y in outline]
        strips = strip_profiles(group, lowest=True, across=(min(ss) - 0.05, max(ss) + 0.05),
                                along=(along[0] - 0.01, along[1] + 0.01), outline=outline)
        ss_all.append((strips, g, n))
    flats = [f for f in (_flat(t) for t in tris) if f]
    xs, ys = [p[0] for p in outline], [p[1] for p in outline]
    cx, cy = sum(xs) / len(xs), sum(ys) / len(ys)
    checked = 0
    for i in range(1, 24):
        for j in range(1, 24):
            x = min(xs) + (max(xs) - min(xs)) * i / 24
            y = min(ys) + (max(ys) - min(ys)) * j / 24
            if not _in_polygon(outline, x, y):
                continue
            # a hair towards the middle: a point on a face's very edge can read the face beside it
            x, y = x + (cx - x) * 1e-4, y + (cy - y) * 1e-4
            true = [f[1][0] + f[1][1] * x + f[1][2] * y for f in flats if _inside(f[0], f[2], x, y)]
            mine = [z for z in (_strip_surface(st, g, n, x, y) for st, g, n in ss_all) if z is not None]
            if not true:
                continue
            if not mine or abs(min(true) - min(mine)) > 0.001:
                return None
            checked += 1
    return groups if checked else None


def _in_polygon(poly: list, x: float, y: float) -> bool:
    inside = False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def _failing(ids: list[str]) -> set[str]:
    """Which of the elements Lapin could not cut (a boolean it reports as failed)."""
    try:
        snap = plain(lapin.snapshot())
    except Exception:  # noqa: BLE001
        return set()
    wanted = set(ids)
    return {r["nodeId"] for r in snap.get("render") or [] if r.get("nodeId") in wanted and (r.get("problems") or r.get("diagnostics"))}


def above(targets: list[str], operators: list[str], step: float = 0.1) -> int:
    """Take away from the targets everything above the operators' lowest surface, over the operators' plan.

    Returns how many cutters it took (one for a surface that falls one way, more where it falls two ways).
    """
    return _extrude("above", targets, operators, step)


def below(targets: list[str], operators: list[str], step: float = 0.1) -> int:
    """Take away from the targets everything below the operators' highest surface, over the operators' plan."""
    return _extrude("below", targets, operators, step)


def update(step: float = 0.1) -> int:
    """Every above and below cut made here, worked out again from its operators as they are now. Returns how many."""
    done = set()
    for c in cutters():
        owner = c["owner"] or ""
        parts = owner.split("|")
        if len(parts) != 4 or parts[0] != OWNER or owner in done:
            continue
        done.add(owner)
        remove_cutters(owner)
        standing = {n["id"] for n in _nodes()}
        operators = [i for i in parts[2].split(",") if i in standing]
        targets = [i for i in parts[3].split(",") if i in standing]
        if operators and targets:
            _extrude(parts[1], targets, operators, step)
    return len(done)


def make_whole(ids: list[str]) -> int:
    """These elements made whole again: their operations removed, and the cutters left cutting nothing deleted."""
    removed = remove_operations(ids)
    snap = plain(lapin.snapshot())
    used = {i for r in snap["relations"] if r["class"] == "IfcRelInterferesElements" for i in r["related"]}
    idle = [c for c in cutters() if c["id"] not in used]
    if idle:
        lapin.element.delete(ids=[c["id"] for c in idle] + [c["profile"] for c in idle if c.get("profile")])
    return removed


# ---- The palette: built only when Lapin runs this file as a script, never when it is imported ----

def _palette():
    """The Solid operations palette: cut elements with other elements, from a small floating panel in My tools."""
    _HOW = {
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
    palette.field("how", lapin.ui.choice(_HOW, label="How"))
    palette.field("step", lapin.ui.number(100, unit="mm", min=10, max=1000, label="Hip step"))

    def _ids(elements) -> list[str]:
        return [getattr(e, "id", e) for e in (elements or [])]

    with palette.row():
        @palette.button("Cut", icon="scissors", tooltip="Cut the first elements with the second, as How says")
        def _cut_pressed(values):
            targets, tools, how = _ids(values["cut"]), _ids(values["tools"]), values["how"]
            try:
                if how in ("above", "below"):
                    made = (above if how == "above" else below)(targets, tools, step=values["step"] / 1000)
                    print(f"Solid operations: {_HOW[how]}: {len(targets)} element(s) cut, {made} cutter(s).")
                elif how == "join":
                    if len(targets) != 1:
                        raise SolidOperationsError("Union one element at a time with the others.")
                    add(targets[0], tools)
                    print("Solid operations: Union done.")
                else:
                    op = subtract if how == "away" else intersect
                    for target in targets:
                        op(target, tools)
                    print(f"Solid operations: {_HOW[how]}: {len(targets)} element(s).")
            except SolidOperationsError as e:
                raise SystemExit(f"Solid operations: {e}") from None

        @palette.button("Update", icon="wand", tooltip="Work out every Subtract all above and below again, from its elements as they are now")
        def _update_pressed(values):
            print(f"Solid operations: {update(step=values['step'] / 1000)} cut(s) worked out again.")

    palette.separator()
    palette.text("For the elements selected in the model:")

    @palette.button("Make whole", icon="eraser", tooltip="Remove every cut the selected elements take part in")
    def _make_whole_pressed():
        ids = [e.id for e in lapin.selection()]
        if not ids:
            raise SystemExit("Solid operations: select the elements to make whole first.")
        print(f"Solid operations: {make_whole(ids)} cut(s) removed.")


# Lapin runs the file as "__main__" from the Script panel and as "__lapin_tool__" when a palette button is pressed
# (the palette is built again, then the button is called); imported, its name is "solid_operations" and nothing shows.
if __name__ in ("__main__", "__lapin_tool__"):
    _palette()
