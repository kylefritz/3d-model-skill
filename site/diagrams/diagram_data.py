"""Write a project's own solids and numbers as diagram.json (docs/diagrams.md, part 1), and check it.

    python3 diagram_data.py site/data/diagram.json      # what is wrong with it; exit 1 on an error

Plain Python, nothing to install (jsonschema is used if it is there, node if it is there). A project's
exporter imports this file, loops over its own walls, rooms and parts, and calls:

    known("tape")                          {"basis": "measured", "source": "tape"}: your words, turned into the contract's
    wall("front", a, b, 12, z0, z1)        by its centre line, or face="left"/"right" for a line along one face
    wall_from_outline("n", four_corners, z0, z1)
    opening("d1", w, p, q, z0, z1, type="door")     from two points on the wall instead of u
    room("kitchen", "first", outline)      turned counterclockwise; open_to(walls) finds the edges with no wall
    item("sofa", "Sofa", "furniture", shapes)
    box(x0, x1, y0, y1, z0, z1)            a shape
    shapes_of(vertices, faces, scale)      any solid as shapes: each separate body a prism if it is one, a mesh if not
    ground(vertices, faces, down, scale)   a terrain sheet made solid, so a section has earth to cut
    stand_in(vertices, scale)              its hull from above, pulled up: for a mesh too heavy to draw
    document(id, title, storeys, ...)      the whole file, tidied
    write(document, path)                  checks, then writes; raises on an error

Lengths are inches: give `scale` (39.3700787 for metres, 12 for feet) once, here, and nowhere else.
"""

from __future__ import annotations

import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
METRE, FOOT = 1 / 0.0254, 12.0
# Your source's words -> how sure that is. Pass your own table if yours differ, and write it in your README.
BASIS = {
    **dict.fromkeys(("measured", "tape", "scan", "lidar", "survey"), "measured"),
    **dict.fromkeys(("stated", "spec", "drawing", "record", "maker"), "stated"),
    **dict.fromkeys(("estimated", "estimate", "reasoned", "photo", "working"), "estimated"),
}


def n(v, places=3):
    """A tidy number: thousandths of an inch, and no 3.0."""
    r = round(float(v), places)
    return int(r) if r == int(r) else r


def xy(p, scale=1.0):
    return [n(p[0] * scale), n(p[1] * scale)]


def known(kind, source=None, words=BASIS, **more):
    """How sure, and from where. A word that isn't in the table is `unknown`, never a guess."""
    out = {"basis": words.get(kind, "unknown")}
    if source or kind:
        out["source"] = str(source or kind)
    return {**out, **{k: v for k, v in more.items() if v is not None}}


# ---------------------------------------------------------------- shapes

def area(p):
    return sum(p[i - 1][0] * p[i][1] - p[i][0] * p[i - 1][1] for i in range(len(p))) / 2


def ccw(p):
    p = [list(q) for q in p]
    if len(p) > 1 and p[0] == p[-1]:
        p = p[:-1]
    return p[::-1] if area(p) < 0 else p


def prism(poly, z0, z1, holes=(), scale=1.0):
    s = {"poly": [xy(p, scale) for p in ccw(poly)], "z": [n(z0 * scale), n(z1 * scale)]}
    if holes:
        s["holes"] = [[xy(p, scale) for p in ccw(h)] for h in holes]
    return s


def box(x0, x1, y0, y1, z0, z1, scale=1.0):
    return prism([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], z0, z1, scale=scale)


def _bodies(v, f):
    """Corners welded, then split into the separate solids: [(points, faces)]."""
    at, ids, pts, seen = {}, [], [], {}
    near = [(i, j, k) for i in (0, -1, 1) for j in (0, -1, 1) for k in (0, -1, 1)]
    for p in v:
        if p not in seen:       # within a hundredth of an inch is the same corner
            c = tuple(math.floor(q / 0.01) for q in p)
            hit = next((i for d in near for i in at.get((c[0] + d[0], c[1] + d[1], c[2] + d[2]), ()) if math.dist(pts[i], p) < 0.01), None)
            if hit is None:
                hit = len(pts)
                pts.append(p)
                at.setdefault(c, []).append(hit)
            seen[p] = hit
        ids.append(seen[p])
    faces = [t for t in (tuple(ids[i] for i in t) for t in f) if len(set(t)) == 3]
    up = list(range(len(pts)))

    def root(i):
        while up[i] != i:
            up[i] = up[up[i]]
            i = up[i]
        return i

    for a, b, c in faces:
        up[root(a)] = root(b)
        up[root(b)] = root(c)
    by: dict[int, list] = {}
    for t in faces:
        by.setdefault(root(t[0]), []).append(t)
    return [(pts, t) for t in by.values()]


def _cross(p, q, r):
    a, b = [q[i] - p[i] for i in range(3)], [r[i] - p[i] for i in range(3)]
    return a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]


def _plane(points):
    """z = a + b x + c y through these points, or None if they aren't on one."""
    p = points[0]
    best = max(((q, r) for q in points[1:12] for r in points[1:]), key=lambda t: abs(_cross(p, *t)[2]), default=None)
    if not best or abs(_cross(p, *best)[2]) < 1e-6:
        return None
    x, y, z = _cross(p, *best)
    b, c = -x / z, -y / z
    a = p[2] - b * p[0] - c * p[1]
    return (a, b, c) if all(abs(a + b * q[0] + c * q[1] - q[2]) < 0.01 for q in points) else None


def _loops(edges):
    nxt: dict[int, list] = {}
    for a, b in edges:
        nxt.setdefault(a, []).append(b)
    if any(len(v) != 1 for v in nxt.values()):
        return None
    out = []
    while nxt:
        a = start = next(iter(nxt))
        loop = []
        while a in nxt:
            loop.append(a)
            a = nxt.pop(a)[0]
        if a != start:
            return None
        out.append(loop)
    return out


def _straight(p):
    out = []
    for i, b in enumerate(p):
        a, c = p[i - 1], p[(i + 1) % len(p)]
        d1, d2 = (b[0] - a[0], b[1] - a[1]), (c[0] - b[0], c[1] - b[1])
        if abs(d1[0] * d2[1] - d1[1] * d2[0]) > 1e-3 * (math.hypot(*d1) + math.hypot(*d2)):
            out.append(b)
    return out


def _as_prism(pts, faces):
    """This body as one footprint pulled up between two planes, or None. Checked by its volume, so it is exact."""
    top, low, vol = [], [], 0.0
    for t in faces:
        p, q, r = (pts[i] for i in t)
        x, y, z = _cross(p, q, r)
        vol += (p[0] * (q[1] * r[2] - q[2] * r[1]) - p[1] * (q[0] * r[2] - q[2] * r[0]) + p[2] * (q[0] * r[1] - q[1] * r[0])) / 6
        if abs(z) > 2e-3 * math.hypot(x, y, z):       # a side may lean by the noise in its corners
            (top if z > 0 else low).append(t)
    if vol < 0:
        top, low = low, top
    if not top or not low:
        return None
    planes = [_plane([pts[i] for i in {i for t in side for i in t}]) for side in (low, top)]
    if None in planes:
        return None
    edges = {(t[i], t[(i + 1) % 3]) for t in top for i in range(3)}
    loops = _loops([e for e in edges if (e[1], e[0]) not in edges])
    if not loops:
        return None
    loops = [_straight([pts[i][:2] for i in l]) for l in loops]
    if vol < 0:
        loops = [l[::-1] for l in loops]
    outer = [l for l in loops if len(l) > 2 and area(l) > 0]
    holes = [l for l in loops if len(l) > 2 and area(l) < 0]
    if len(outer) != 1:
        return None

    def over(l, k):     # the volume under a plane over a polygon
        a, b, c = k
        s = 0.0
        for i in range(len(l)):
            (x0, y0), (x1, y1) = l[i - 1], l[i]
            w = x0 * y1 - x1 * y0
            s += w / 2 * a + w * (x0 + x1) / 6 * b + w * (y0 + y1) / 6 * c
        return s

    got = sum(over(l, planes[1]) - over(l, planes[0]) for l in outer + holes)
    if abs(got - abs(vol)) > max(0.05, abs(vol) * 1e-3):
        return None
    z = [n(k[0]) if abs(k[1]) + abs(k[2]) < 1e-6 else [round(q, 6) for q in k] for k in planes]
    s = {"poly": [xy(p) for p in outer[0]], "z": z}
    if holes:
        s["holes"] = [[xy(p) for p in h[::-1]] for h in holes]
    return s


def shapes_of(vertices, faces, scale=1.0, move=None):
    """Any solid as shapes. `move(x, y, z) -> (x, y, z)` puts it in the model's frame, before scaling.
    Takes lists or arrays; a trimesh is shapes_of(m.vertices, m.faces)."""
    v = [tuple(float(c) for c in p) for p in vertices]
    if move:
        v = [move(*p) for p in v]
    v = [tuple(c * scale for c in p) for p in v]
    out = []
    for pts, fs in _bodies(v, [tuple(int(i) for i in t) for t in faces]):
        s = _as_prism(pts, fs)
        if not s:
            use = sorted({i for t in fs for i in t})
            to = {i: k for k, i in enumerate(use)}
            s = {"v": [n(c) for i in use for c in pts[i]], "f": [to[i] for t in fs for i in t]}
        out.append(s)
    return out


def stand_in(vertices, scale=1.0, move=None):
    """One prism round the whole of a heavy thing: its outline from above (the hull), from its bottom to its top.
    Right for size and place; say in the item's note that the shape is simplified."""
    v = [move(*p) if move else p for p in vertices]
    p = sorted({(round(float(q[0]), 4), round(float(q[1]), 4)) for q in v})

    def half(ps):
        o = []
        for q in ps:
            while len(o) > 1 and (o[-1][0] - o[-2][0]) * (q[1] - o[-2][1]) - (o[-1][1] - o[-2][1]) * (q[0] - o[-2][0]) <= 1e-9:
                o.pop()
            o.append(q)
        return o[:-1]

    return prism(half(p) + half(p[::-1]), min(q[2] for q in v), max(q[2] for q in v), scale=scale)


def ground(vertices, faces, down, scale=1.0, move=None):
    """A sheet of terrain made solid: its own surface, `down` thick. A cut shows a sheet as nothing at all."""
    v = [tuple(float(c) for c in (move(*p) if move else p)) for p in vertices]
    out = []
    for pts, fs in _bodies([tuple(c * scale for c in p) for p in v], [tuple(int(i) for i in t) for t in faces]):
        fs = [t if _cross(*(pts[i] for i in t))[2] > 0 else t[::-1] for t in fs]
        use = sorted({i for t in fs for i in t})
        to, m = {i: k for k, i in enumerate(use)}, len(use)
        edges = {(t[i], t[(i + 1) % 3]) for t in fs for i in range(3)}
        rim = [(to[a], to[b]) for a, b in edges if (b, a) not in edges]
        f = [[to[i] for i in t] for t in fs]
        f += [[i + m for i in t[::-1]] for t in f] + [q for a, b in rim for q in ([a, a + m, b + m], [a, b + m, b])]
        out.append({"v": [n(c) for z in (0, down * scale) for i in use for c in (pts[i][0], pts[i][1], pts[i][2] - z)], "f": [i for t in f for i in t]})
    return out


def triangles(shape):
    if "f" in shape:
        return len(shape["f"]) // 3
    c = len(shape["poly"]) + sum(len(h) + 2 for h in shape.get("holes", []))
    return 4 * c - 4


# ---------------------------------------------------------------- the building

def wall(id_, a, b, t, z0, z1, face="centre", scale=1.0, **more):
    """A straight wall from a to b. face: the line you have is its centre, or the face on the left or right going a to b."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    k = {"centre": 0, "left": -t / 2, "right": t / 2}[face]
    off = (-dy / length * k, dx / length * k)
    return {"id": id_, "line": [xy((p[0] + off[0], p[1] + off[1]), scale) for p in (a, b)], "t": n(t * scale), "z": [n(z0 * scale), n(z1 * scale)], **more}


def wall_from_outline(id_, poly, z0, z1, scale=1.0, **more):
    """A wall you have as an outline: its two long sides give the line and the thickness. An outline that isn't a
    plain rectangle (mitred or skewed ends) is kept as `poly` too."""
    p = ccw(poly)
    m = len(p)
    i = max(range(m), key=lambda i: math.dist(p[i], p[(i + 1) % m]))
    a, b = p[i], p[(i + 1) % m]
    L = math.dist(a, b)
    e = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
    u = [(q[0] - a[0]) * e[0] + (q[1] - a[1]) * e[1] for q in p]
    k = [(q[1] - a[1]) * e[0] - (q[0] - a[0]) * e[1] for q in p]
    t, u0, u1 = max(k), min(u), max(u)
    line = [(a[0] + e[0] * s - e[1] * t / 2, a[1] + e[1] * s + e[0] * t / 2) for s in (u0, u1)]
    out = wall(id_, *line, t, z0, z1, scale=scale, **more)
    if m != 4 or abs(area(p) - t * (u1 - u0)) * scale * scale > 0.5:
        out["poly"] = [xy(q, scale) for q in p]
    return out


def _along(w, p):
    (x0, y0), (x1, y1) = w["line"]
    L = math.hypot(x1 - x0, y1 - y0)
    return ((p[0] - x0) * (x1 - x0) + (p[1] - y0) * (y1 - y0)) / L, ((p[1] - y0) * (x1 - x0) - (p[0] - x0) * (y1 - y0)) / L


def opening(id_, w, p, q, z0, z1, type="window", scale=1.0, hinge=None, leaf_to=None, swing_basis=None, **more):
    """A window, door or gap in wall `w`, from the points at its two ends (either order, on any face).
    hinge and leaf_to: where the hinge is and where the open leaf's far edge reaches, as points."""
    s = [[c * scale for c in x[:2]] for x in (p, q)]
    u = sorted(_along(w, x)[0] for x in s)
    out = {"id": id_, "type": type, "wall": w["id"], "u": [n(c) for c in u], "z": [n(z0 * scale), n(z1 * scale)], **more}
    if hinge and leaf_to:
        h, _ = _along(w, [c * scale for c in hinge[:2]])
        _, k = _along(w, [c * scale for c in leaf_to[:2]])
        out["swing"] = {"hinge": "start" if abs(h - u[0]) <= abs(h - u[1]) else "end", "into": "left" if k > 0 else "right"}
        if swing_basis:
            out["swing"]["basis"] = swing_basis
    return out


def room(id_, storey, poly, name=None, scale=1.0, holes=(), **more):
    out = {"id": id_, "name": name or id_, "storey": storey, "poly": [xy(p, scale) for p in _straight(ccw(poly))], **more}
    if holes:
        out["holes"] = [[xy(p, scale) for p in ccw(h)] for h in holes]
    return out


def open_to(r, walls, z, reach=4.0):
    """The edges of a room with no wall behind their middle at height z: what goes in the room's `open`."""
    out, p = [], r["poly"]
    for i, a in enumerate(p):
        b = p[(i + 1) % len(p)]
        L = math.dist(a, b)
        q = ((a[0] + b[0]) / 2 + (b[1] - a[1]) / L * reach / 2, (a[1] + b[1]) / 2 - (b[0] - a[0]) / L * reach / 2)
        for w in walls:
            u, k = _along(w, q)
            if -1 <= u <= math.dist(*w["line"]) + 1 and abs(k) <= w["t"] / 2 + reach / 2 and w["z"][0] <= z <= w["z"][1]:
                break
        else:
            out.append(i)
    return out


def item(id_, name, type_, shapes, **more):
    return {"id": id_, "name": name, "type": type_, "shapes": shapes, **more}


def document(id_, title, storeys, frame=None, **lists):
    """The file, with its empty lists left out."""
    return {"format": "diagram", "version": 1, "id": id_, "title": title, "units": "in", **({"frame": frame} if frame else {}), "storeys": storeys, **{k: v for k, v in lists.items() if v not in (None, [], {})}}


# ---------------------------------------------------------------- checking

def check(d):
    """[{level: 'error'|'warning', at, text}]: the schema, then everything it can't see (checkModel in model.js, by node)."""
    out = []
    schema = HERE / "diagram.schema.json"
    try:
        import jsonschema

        v = jsonschema.Draft202012Validator(json.loads(schema.read_text()))
        out += [{"level": "error", "at": "/".join(str(p) for p in e.absolute_path), "text": e.message[:300]} for e in v.iter_errors(d)]
    except ImportError:
        out.append({"level": "warning", "at": "", "text": "The schema was not checked: install jsonschema (uv run --with jsonschema ...)"})
    if any(p["level"] == "error" for p in out):
        return out
    node = shutil.which("node")
    if not node:
        return [*out, {"level": "warning", "at": "", "text": "Ids, walls and rooms were not checked against each other: that needs node"}]
    js = "import {checkModel} from " + json.dumps((HERE / "model.js").as_uri()) + ";let s='';for await(const c of process.stdin)s+=c;console.log(JSON.stringify(checkModel(JSON.parse(s))));"
    r = subprocess.run([node, "--input-type=module", "-e", js], input=json.dumps(d), capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr)
    return out + json.loads(r.stdout)


def write(d, path):
    problems = check(d)
    bad = [p for p in problems if p["level"] == "error"]
    if bad:
        raise ValueError("diagram.json is wrong:\n" + "\n".join(f"  {p['at']}: {p['text']}" for p in bad))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(d, separators=(",", ":"), ensure_ascii=False) + "\n")
    return problems


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    path = Path(sys.argv[1])
    d = json.loads(path.read_text())
    problems = check(d)
    for p in problems:
        print(f"{p['level']}: {p['at'] + ': ' if p['at'] else ''}{p['text']}")
    solids = [s for k in ("openings", "stairs", "items") for t in d.get(k, []) for s in t.get("shapes", [])]
    print(f"{path.name}: {path.stat().st_size / 1000:.0f} kB, " + ", ".join(f"{len(d.get(k, []))} {k}" for k in ("storeys", "rooms", "walls", "openings", "stairs", "items")) + f", {sum(map(triangles, solids)):,} triangles of shapes")
    sys.exit(any(p["level"] == "error" for p in problems))


if __name__ == "__main__":
    main()
