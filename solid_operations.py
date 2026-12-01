# SPDX-License-Identifier: MIT
"""Solid Operations for Lapin: cutting elements with other elements, as Archicad's Solid Element Operations do.

Two kinds of operation:

1. **Lapin's own booleans** (subtract, intersect, add) between elements Lapin made itself: one Studio solid less
   another, two solids united. They stay live: move the operator and the target follows. Lapin ignores an operator a
   script built (its body comes from the script), so these refuse one, saying so. With a wall as the target they
   rarely do anything: Lapin's cut order lets the wall cut a Studio solid first, so the solid has a hole where the
   wall is and takes nothing from it. Cut walls with a cutter.

2. **Everything above or below** picked elements (Archicad's upward and downward extrusion): `above()` and
   `below()` read the operators' surfaces back from Lapin and cut the targets with cutters shaped from them.

3. **Cutters**: an invisible solid, shaped as a profile in a vertical plane pushed out across it, that cuts the
   elements it is given. The shape comes from your script, so it can be anything you can draw in a section: the
   space above a roof's underside (Archicad's *subtraction with upward extrusion*), the space under a slab
   (*downward extrusion*), a pocket for a wall plate. Rebuild one by removing it and cutting again.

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
import zipfile

import lapinbim as lapin

VERSION = "0.2.0"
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
    """A profile of everything above a line, up to `top`: Archicad's upward extrusion, in the plane.

    `underside` is a list of (s, z) points from one end to the other, in order along s (steps, where two points
    share an s, are allowed). The profile closes it upward to the level `top`.
    """
    line = _ordered(underside)
    if top <= max(z for _, z in line):
        raise SolidOperationsError("The top of an upward profile must be above its whole underside.")
    return line + [(line[-1][0], top), (line[0][0], top)]


def downward(topside: list[tuple[float, float]], bottom: float) -> list[tuple[float, float]]:
    """A profile of everything below a line, down to `bottom`: Archicad's downward extrusion, in the plane."""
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

def plane_view(origin: tuple[float, float], right: tuple[float, float]) -> tuple[str, float]:
    """The section view a profile in this plane is drawn on, and how far along `right` its start lies from `origin`.

    A view of this name on the same line, facing the same way, is used again; otherwise one is made.
    """
    rx, ry = unit(right)
    for node in _nodes():
        props = node.get("props") or {}
        if node["type"] != "LapinView" or node["name"] != PLANE_VIEW or props.get("kind") != "section":
            continue
        (sx, sy), (ex, ey) = props["start"], props["end"]
        vx, vy = unit((ex - sx, ey - sy))
        across = (origin[0] - sx) * -vy + (origin[1] - sy) * vx
        if abs(vx * ry - vy * rx) < 1e-7 and vx * rx + vy * ry > 0 and abs(across) < 1e-6:
            return node["id"], (sx - origin[0]) * rx + (sy - origin[1]) * ry
    made = plain(lapin.view.create(kind="section", name=PLANE_VIEW, start=[origin[0], origin[1]],
                                   end=[origin[0] + rx, origin[1] + ry]))
    return made["id"], 0.0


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
    return made["id"]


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
        if props.get("void") is not True or props.get("operation") != "extrude":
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
    if abs(det) < 1e-10:
        return None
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
    flats = [f for f in (_flat(t) for t in tris) if f]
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
    out = [run[0]]
    for k in range(1, len(run) - 1):
        (ax, ay), (bx, by), (cx, cy) = out[-1], run[k], run[k + 1]
        if bx - ax < 1e-9 or cx - bx < 1e-9 or abs((by - ay) / (bx - ax) - (cy - by) / (cx - bx)) > 1e-5:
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
        if size < 1e-6:
            continue
        w = abs(det)
        ux, uy = b / size, c / size
        sxx, sxy, syy = sxx + w * ux * ux, sxy + w * ux * uy, syy + w * uy * uy
        slopes.append((ux, uy))
    if not slopes:
        return (1.0, 0.0), True
    angle = 0.5 * math.atan2(2 * sxy, sxx - syy)
    g = (math.cos(angle), math.sin(angle))
    single = all(abs(ux * g[1] - uy * g[0]) < 0.009 for ux, uy in slopes)  # within half a degree
    return g, single


def strip_profiles(tris: list[tuple], lowest: bool, step: float = 0.1) -> list[dict]:
    """The cutter planes for everything above (lowest=True) or below the elements: [{origin, right, near, far, runs}].

    Strips run along the faces' main direction and break where a corner of the elements lies across them, so a
    surface that falls one way is cut exactly. Where it also falls across them (a hip), each strip is split into
    pieces `step` wide and the cut steps by that much. Neighbouring strips that come out the same are one.
    """
    g, single = main_direction(tris)
    n = extrusion_direction(g)
    ts = sorted({round(p[0] * n[0] + p[1] * n[1], 7) for t in tris for p in t})
    if len(ts) < 2:
        return []
    out: list[dict] = []
    for a, b in zip(ts, ts[1:]):
        pieces = 1 if single else max(1, math.ceil((b - a) / max(step, 0.005)))
        for k in range(pieces):
            near, far = a + (b - a) * k / pieces, a + (b - a) * (k + 1) / pieces
            middle = (near + far) / 2
            runs = surface_along(tris, (middle * n[0], middle * n[1]), g, lowest)
            if out and abs(out[-1]["far"] - near) < 1e-9 and _same(out[-1]["runs"], runs):
                out[-1]["far"] = far
            else:
                out.append({"origin": (0.0, 0.0), "right": g, "near": near, "far": far, "runs": runs})
    return [o for o in out if o["runs"]]


def _same(a, b) -> bool:
    return len(a) == len(b) and all(len(x) == len(y) and all(abs(p[0] - q[0]) < 1e-6 and abs(p[1] - q[1]) < 1e-6 for p, q in zip(x, y))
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


def _envelope(runs: list[list[tuple[float, float]]], pick, stops: list[float]) -> list[list[tuple[float, float]]]:
    """The runs' upper (pick=max) or lower envelope, only where every run is: as runs of (s, z)."""
    out, cur = [], []
    for s_ in stops:
        left = [_at(r, s_, -1) for r in runs]
        right = [_at(r, s_, 1) for r in runs]
        l = pick(left) if None not in left else None
        r = pick(right) if None not in right else None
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
    """The stretches of a run that cut more than the base: below it for everything above, or where there is no base."""
    out, cur = [], []
    for s_ in stops:
        for side in (-1, 1):
            z = _at(run, s_, side)
            zb = next((v for v in (_at(b, s_, side) for b in base) if v is not None), None)
            more = z is not None and (zb is None or (z < zb - 1e-4 if lowest else z > zb + 1e-4))
            if more:
                _add(cur, s_, z)
            elif cur:
                if z is not None:
                    _add(cur, s_, z)
                if len(cur) > 1:
                    out.append(cur)
                cur = []
    if len(cur) > 1:
        out.append(cur)
    return [_straightened(r) for r in out if r[-1][0] - r[0][0] > 1e-6]


def base_and_pockets(strips: list[dict], lowest: bool) -> list[dict]:
    """The strips as cutters: one base the whole length, and pockets only where a strip's surface cuts more.

    The base follows the surface wherever every strip agrees (the highest of their surfaces, for everything above),
    so a wall's brick under a roof that only changes over its wall plate is cut by one piece, with no seam drawn
    across it. Each strip then cuts its own pockets where its surface lies lower; neighbouring strips with the same
    pockets share them. Each cutter: {origin, right, near, far, runs}.
    """
    if not strips:
        return []
    runs = [r for x in strips for r in x["runs"]]
    stops = _stops(runs)
    strip_runs = [x["runs"][0] if len(x["runs"]) == 1 else None for x in strips]
    if None in strip_runs:  # a strip with a gap: no common base, each strip cuts alone
        return strips
    base = _envelope(strip_runs, max if lowest else min, stops)
    right = strips[0]["right"]
    out = [{"origin": (0.0, 0.0), "right": right, "near": strips[0]["near"], "far": strips[-1]["far"], "runs": base, "base": True}]
    for x in strips:
        extra = _differs(x["runs"][0], base, lowest, stops)
        if not extra:
            continue
        last = out[-1]
        if not last.get("base") and abs(last["far"] - x["near"]) < 1e-9 and _same(last["runs"], extra):
            last["far"] = x["far"]
        else:
            out.append({"origin": (0.0, 0.0), "right": right, "near": x["near"], "far": x["far"], "runs": extra})
    return [o for o in out if o["runs"]]


def _reach(targets: list[str], tris: list[tuple]) -> tuple[float, float]:
    """How far the targets run across the strips (along the strips' push)."""
    g, _ = main_direction(tris)
    n = extrusion_direction(g)
    ts = []
    for i in targets:
        (x0, y0, _), (x1, y1, _) = plain(lapin.measure(f"element.{i}.bbox"))
        ts += [x * n[0] + y * n[1] for x in (x0, x1) for y in (y0, y1)]
    return min(ts), max(ts)


def _bbox(ids: list[str]) -> tuple[float, float]:
    boxes = [plain(lapin.measure(f"element.{i}.bbox")) for i in ids]
    return min(b[0][2] for b in boxes), max(b[1][2] for b in boxes)


def _extrude(how: str, targets: list[str], operators: list[str], step: float) -> int:
    targets = [t for t in dict.fromkeys(targets) if t not in operators]
    operators = list(dict.fromkeys(operators))
    if not targets or not operators:
        raise SolidOperationsError("Give the elements to cut and at least one element that cuts them.")
    tris = triangles_of(operators)
    if not tris:
        raise SolidOperationsError("Lapin gave no surfaces for the operators.")
    low, high = _bbox(targets + operators)
    owner = "|".join([OWNER, how, ",".join(operators), ",".join(targets)])
    made = 0
    name = "Subtract all above" if how == "above" else "Subtract all below"
    lowest = how == "above"
    strips = strip_profiles(tris, lowest=lowest, step=step)
    groups: dict[tuple, list[str]] = {}
    spans: dict[str, tuple[float, float]] = {}
    for t in targets:  # each target is cut only by the strips over it, so a seam never crosses a wall another strip cuts
        t0, t1 = _reach([t], tris)
        spans[t] = (t0, t1)
        over = tuple(k for k, x in enumerate(strips) if min(x["far"], t1) - max(x["near"], t0) > 1e-4)
        if over:
            groups.setdefault(over, []).append(t)
    for over, members in groups.items():
        t0 = min(spans[t][0] for t in members) - 0.01
        t1 = max(spans[t][1] for t in members) + 0.01
        mine = [dict(strips[k], near=max(strips[k]["near"], t0), far=min(strips[k]["far"], t1)) for k in over]
        for c in base_and_pockets(mine, lowest=lowest):
            for run in c["runs"]:
                profile = upward(run, high + 1.0) if lowest else downward(run, low - 1.0)
                # Cutters overlap their neighbours by half a millimetre along the strips: one ending exactly on a
                # target's edge leaves a hairline flaw in it, and Lapin's next cut of that target then fails.
                cut(members, profile, c["origin"], c["right"], c["near"] - OVERLAP, c["far"] + OVERLAP, owner, name=name)
                made += 1
    return made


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
