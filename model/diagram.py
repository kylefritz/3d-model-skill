# /// script
# requires-python = ">=3.11"
# dependencies = ["trimesh>=4.4", "numpy>=1.26", "pyyaml>=6", "pillow>=10", "jsonschema>=4.20"]
# ///
"""The example house as diagram data: site/data/diagram.json (docs/diagrams.md).

    uv run model/diagram.py            # make diagram-data

Calls the same functions build.py builds the GLBs with, so a wall, an opening or a stair on a
diagram is the one in the 3D model. Nothing is measured or typed in here: numbers come from
house.yaml, options.yaml, doors.yaml and furniture.yaml, and each thing carries the `source` its
YAML gives it, turned into a basis (measured, stated, estimated). A second project writes its own
version of this file; the contract is what they share.

Eras: `existing` is options.yaml `existing:` (the window at the back, the porch as it is) and
`proposed` is the viewer's defaults. Things that are the same in both carry no era.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build as B  # noqa: E402
from fingerprint import fingerprint  # noqa: E402

OUT = B.SITE / "data" / "diagram.json"
SCHEMA = B.SITE / "diagrams" / "diagram.schema.json"
# house.yaml's words -> the contract's. tol is what house.yaml says a scan is good to.
BASIS = {"tape": {"basis": "measured"}, "scan": {"basis": "measured", "tol": 1}, "spec": {"basis": "stated"},
         "drawing": {"basis": "stated"}, "estimate": {"basis": "estimated"}}


def known(source, **more):
    return {**BASIS[source], "source": source, **more}


def guessed(source, *fields, why):
    """A thing whose YAML source is good, but for these fields: build.py worked them out from an allowance or a rule
    of thumb that is not in the YAML, so they are estimates and are drawn as such."""
    return known(source, basis_of={f: "estimated" for f in fields}, note=why)


def n(v):
    """A tidy number: thousandths of an inch, and no 3.0."""
    r = round(float(v), 3)
    return int(r) if r == int(r) else r


def xy(p):
    return [n(p[0]), n(p[1])]


def shape_of(mesh):
    """A generator piece as a contract shape: a prism if it stands on a footprint (its bottom and top
    may slope), a mesh if not."""
    v = np.unique(np.round(mesh.vertices, 4), axis=0)
    cols: dict[tuple, list] = {}
    for x, y, z in v:
        cols.setdefault((x, y), []).append(z)
    if all(len(z) == 2 for z in cols.values()) and len(cols) >= 3:
        pts = np.array(list(cols))
        c = pts.mean(0)
        order = np.argsort(np.arctan2(pts[:, 1] - c[1], pts[:, 0] - c[0]))   # counterclockwise; the pieces are convex
        pts = pts[order]
        ends = np.array([sorted(z) for z in cols.values()])[order]

        def surface(z):
            if np.ptp(z) < 1e-3:
                return n(z[0])
            k, *_ = np.linalg.lstsq(np.c_[np.ones(len(pts)), pts], z, rcond=None)
            return [round(float(q), 6) for q in k] if np.abs(np.c_[np.ones(len(pts)), pts] @ k - z).max() < 0.01 else None

        zs = [surface(ends[:, 0]), surface(ends[:, 1])]
        if None not in zs:
            return {"poly": [xy(p) for p in pts], "z": zs}
    return {"v": [n(q) for q in mesh.vertices.reshape(-1)], "f": [int(i) for i in mesh.faces.reshape(-1)]}


def pieces(part, *names):
    out = [m for name, _, m in part.pieces if name in names]
    for child in part.nodes.values():
        out += pieces(child, *names)
    return out


def item(id_, name, type_, meshes, source, **more):
    return {"id": id_, "name": name, "type": type_, "shapes": [shape_of(m) for m in meshes], **known(source), **more}


# ---------------------------------------------------------------- walls and openings

def wall_of(id_, name, w, thick, source, **more):
    """A build.Wall as a contract wall: its centre line, so `u` is the same number in both."""
    a = w.o - w.n * thick / 2
    return {"id": id_, "name": name, "type": "exterior", "line": [xy(a), xy(a + w.u * w.length)], "t": n(thick),
            "z": [n(w.foot), n(w.head)], "material": "brick", **known(source), **more}


def box_wall(id_, name, x0, x1, y0, y1, z0, z1, source, **more):
    """A straight wall given as a box: the centre line runs along its longer side."""
    if x1 - x0 >= y1 - y0:
        line, t = [[n(x0), n((y0 + y1) / 2)], [n(x1), n((y0 + y1) / 2)]], y1 - y0
    else:
        line, t = [[n((x0 + x1) / 2), n(y0)], [n((x0 + x1) / 2), n(y1)]], x1 - x0
    return {"id": id_, "name": name, "line": line, "t": n(t), "z": [n(z0), n(z1)], **known(source), **more}


def window_of(id_, tag, wall_id, w, o, source, **more):
    part = B.Part()
    B.window(part, w, o)
    return {"id": id_, "tag": tag, "type": "window", "works": "double-hung", "wall": wall_id, "u": [n(o[0]), n(o[1])], "z": [n(o[2]), n(o[3])],
            "shapes": [shape_of(m) for _, _, m in part.pieces], **known(source), **more}


def walls_and_openings(spec, p, doors, door_id, has):
    T, W, D = p["T"], p["W"], p["D"]
    front, rear_main, wing_west = B.walls(spec, p)
    rear = B.rear_wall(spec, p, (0, 0, 0, 0))
    main, wing = spec["main"]["source"], spec["wing"]["source"]
    walls = [
        wall_of("front", "Front wall", front, T, main),
        wall_of("rear-main", "Rear wall, main block", rear_main, T, main),
        wall_of("wing-west", "Wing, left wall", wing_west, T, wing),
        wall_of("wing-rear", "Wing, rear wall", rear, T, wing),
        box_wall("party-west", "Left party wall", 0, T, T, D - T, p["soil"], p["roof"], main, type="party", material="brick"),
        box_wall("party-east", "Right party wall", W - T, W, T, D, p["soil"], p["roof"], main, type="party", material="brick"),
        box_wall("party-wing", "Right party wall, wing", W - T, W, D, p["wy1"] - T, p["soil"], p["wing_roof"], wing, type="party", material="brick"),
        box_wall("back-pier", "Pier between dining room and kitchen", p["wx0"], p["wx0"] + T, D - T, D, p["soil"], p["f1"], main, type="partition", material="brick"),
        box_wall("back-wall", "Wall between back bedroom and study", p["wx0"], W - T, D - T, D, p["f1"], p["roof"], main, type="partition", material="brick"),
    ]
    f = spec["front"]
    openings = []
    part = B.Part()
    o = front.openings[0]
    B.front_door(part, front, o, f["door"]["transom"])
    openings.append({"id": "front-door", "tag": "D1", "name": "Front door", "type": "door", "works": "swing", "wall": "front", "u": [n(o[0]), n(o[1])], "z": [n(o[2]), n(o[3])],
                     "transom": n(o[3] - f["door"]["transom"]),
                     # the knob is at the far end (build.front_door), so it hangs at the start; that it opens in is a guess
                     "swing": {"hinge": "start", "into": "right", "basis": "estimated"},
                     "shapes": [shape_of(m) for _, _, m in part.pieces], **known(f["source"])})
    k = 0
    for wid, w, ops, src in (("front", front, front.openings[1:], f["source"]), ("rear-main", rear_main, rear_main.openings, spec["rear"]["source"]),
                             ("wing-west", wing_west, wing_west.openings, spec["rear"]["source"]), ("wing-rear", rear, rear.openings[1:], spec["rear"]["source"])):
        for o in sorted(ops, key=lambda o: (o[2], o[0])):
            k += 1
            if wid == "wing-rear":     # build.rear_wall puts this one in by eye; house.yaml has no line for it
                src = "estimate"
            openings.append(window_of(f"{wid}-win-{k}", f"W{k}", wid, w, o, src))
    way = spec["wing"]["study_doorway"]
    openings.append({"id": "study-doorway", "tag": "O1", "name": "Doorway to the study", "type": "opening", "wall": "back-wall",
                     "u": [n(way["x"] - p["wx0"]), n(way["x"] + way["width"] - p["wx0"])], "z": [n(p["f1"]), n(p["f1"] + way["height"])], **known("estimate")})
    # the back of the wing: the window that is there, and the door that replaces it
    old = B.rear_opening(spec, p, doors["none"])["mo"]
    openings.append(window_of("wing-rear-window", "W0", "wing-rear", B.rear_wall(spec, p, old), old, spec["rear"]["source"], name="Window the door replaces", eras=["existing"],
                              basis_of={"u": "estimated"}, note="Its size is read off the scan; that it is in the middle of the wall is not recorded."))
    door = doors[door_id]
    r = B.rear_opening(spec, p, door)
    wall = B.rear_wall(spec, p, r["mo"])
    part, _ = B.door_part(spec, p, door, wall)
    u = r["mo"]
    openings.append({"id": "rear-door", "tag": "D2", "name": f"{door['label']} sliding door", "type": "door", "works": "slide", "wall": "wing-rear",
                     "u": [n(u[0]), n(u[1])], "z": [n(u[2]), n(u[3])], "unit": [n(door["unit"]["width"]), n(door["unit"]["height"])],
                     "rough": [n(door["rough_opening"]["width"]), n(door["rough_opening"]["height"])], "url": door["url"],
                     "shapes": [shape_of(m) for m in pieces(part, "frame", "panel", "glass", "handle")],
                     **guessed(door["source"], "u", "head", why="The hole in the brick: the maker's rough opening plus an estimated buck, centred in the wall by choice."), "eras": ["proposed"]})
    return walls, openings


# ---------------------------------------------------------------- the rest of the building

def shell_items(spec, p):
    s = B.shell(spec, p)
    main, site = spec["main"]["source"], spec["site"]["source"]
    by_top = lambda names, z: [m for m in pieces(s, *names) if abs(m.bounds[1][2] - z) < 1.5]
    low = lambda m: m.bounds[0][2]
    slabs = pieces(s, "floor", "ceiling")
    out = [
        item("floor-first", "First floor", "slab", [m for m in slabs if low(m) < 0], main),
        item("floor-second", "Second floor", "slab", [m for m in slabs if 0 <= low(m) < p["f1"]], main),
        item("ceiling-upper", "Upstairs ceiling", "ceiling", [m for m in slabs if low(m) > p["f1"] + 12], "estimate"),   # an inch thick because build.shell says so
        item("roof", "Roof", "roof", pieces(s, "roof"), main),
        item("coping", "Parapet coping", "roof", pieces(s, "coping"), "estimate"),     # and two inches of coping
        item("cornice", "Cornice", "cornice", pieces(s, "cornice", "bracket"), spec["front"]["source"]),
        item("study-doorway-casing", "Doorway casing", "trim", pieces(s, "doorway-casing"), "estimate"),
        item("landing", "Rear landing and steps", "step", pieces(s, "landing", "landing-step"), site),
        item("ground", "Ground", "ground", pieces(s, "ground"), site),
        item("sidewalk", "Sidewalk, curb and street", "paving", pieces(s, "sidewalk", "curb", "street"), site),
        item("fence", "Yard fence", "fence", pieces(s, "fence"), site),
        item("neighbours", "Neighbours", "neighbour", pieces(s, "neighbor", "neighbor-cornice"), spec["neighbors"]["source"]),
    ]
    assert by_top(("floor",), 0), "the first floor's finish is at z 0"
    return out


def porch_items(spec, p, choice, eras):
    v = B.porch_variant(spec, choice["porch_pitch"], choice["rail_height"], choice["porch_depth"])
    part = B.Part()
    B.porch(part, v, p)
    src, pc = spec["porch"]["source"], v["porch"]
    want = [("porch-deck", "Porch floor", "deck", ("deck", "skirt")), ("porch-posts", "Porch posts", "post", ("post", "plinth")),
            ("porch-beam", "Porch beam and ceiling", "beam", ("beam", "ceiling", "cheek", "fascia")),
            ("porch-roof", "Porch roof", "roof", ("roof", "seam")), ("porch-guard", "Porch guard", "guard", ("rail", "seg")), ("porch-walk", "Walk", "paving", ("walk",))]
    items = [item(i, name, t, pieces(part, *names), src) for i, name, t, names in want if pieces(part, *names)]
    left = {q[0] for q in part.pieces} - {x for *_, names in want for x in names} - {"tread", "step"}
    assert not left, f"porch pieces nothing draws: {left}"
    st, fl, d = pc["stair"], -pc["floor_below_threshold"], pc["depth"]
    x = st["x"] + st["width"] / 2
    stair = {"id": "porch-stair", "name": "Porch steps", "path": [xy((x, -d - st["tread"] * (st["risers"] - 1))), xy((x, -d))], "z": [n(p["grade"]), n(fl)],
             "width": n(st["width"]), "risers": int(st["risers"]), "tread": n(st["tread"]), "to": "first",
             "shapes": [shape_of(m) for m in pieces(part, "tread", "step")], **known(src)}
    return items, stair


def by_era(old, new):
    """Two lists of the same things, before and after. What didn't change appears once with no era;
    what did appears twice, the old one with '-existing' on its id."""
    a, b = {t["id"]: t for t in old}, {t["id"]: t for t in new}
    out = []
    for k in [*a, *(k for k in b if k not in a)]:
        if a.get(k) == b.get(k):
            out.append(a[k])
            continue
        if k in a:
            out.append({**a[k], "id": f"{k}-existing", "eras": ["existing"]})
        if k in b:
            out.append({**b[k], "eras": ["proposed"]})
    return out


def furniture(spec, storey_z):
    f = B.resolve(B.load("furniture.yaml"))
    out = []
    for storey, rows in f.items():
        if storey == "source":
            continue
        for r in rows:
            x, y = r["at"]
            z = storey_z[storey] + r.get("z", 0)
            w, d, h = r["size"]
            boxes = r.get("parts") or [[0, w, 0, d, 0, h]]
            shapes = [{"poly": [xy((x + a, y + c)), xy((x + b, y + c)), xy((x + b, y + e)), xy((x + a, y + e))], "z": [n(z + g), n(z + i)]} for a, b, c, e, g, i in boxes]
            out.append({"id": r["id"], "name": r["name"], "type": r["type"], "storey": storey, "room": r["room"], "shapes": shapes, **known(f["source"])})
    return out


def rooms_of(spec, p, walls):
    """house.yaml's rooms, with the edges that have no wall on them (`open`)."""
    fd = spec["main"]["floor_depth"]
    z = {"first": 0.0, "second": p["f1"]}
    ceil = {"first": p["f1"] - fd, "second": p["roof"] - 1}
    out = []

    def has_wall(a, b, h):
        m, (dx, dy) = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), (b[0] - a[0], b[1] - a[1])
        l = math.hypot(dx, dy)
        q = (m[0] + dy / l * 2, m[1] - dx / l * 2)     # 2" outside a counterclockwise room
        for w in walls:
            (x0, y0), (x1, y1) = w["line"]
            L = math.hypot(x1 - x0, y1 - y0)
            u, v = ((q[0] - x0) * (x1 - x0) + (q[1] - y0) * (y1 - y0)) / L, ((q[0] - x0) * (y1 - y0) - (q[1] - y0) * (x1 - x0)) / L
            if -1 <= u <= L + 1 and abs(v) <= w["t"] / 2 + 1 and w["z"][0] <= h <= w["z"][1]:
                return True
        return False

    for storey in z:
        for r in spec["rooms"][storey]:
            (x0, x1), (y0, y1) = r["x"], r["y"]
            poly = [xy((x0, y0)), xy((x1, y0)), xy((x1, y1)), xy((x0, y1))]
            wing = r["y"][1] > p["D"]       # behind the main block: its walls are the wing's, read off the scan
            top = ceil[storey] if storey == "first" or not wing else p["wing_roof"] - 1
            src = spec["wing" if wing else "main"]["source"]
            words = "Between the inside faces of the walls. Edges with no wall are where the furniture divides the space."
            openings = [i for i in range(4) if not has_wall(poly[i], poly[(i + 1) % 4], z[storey] + 48)]
            out.append({"id": r["id"], "name": r["name"], **({"label": r["label"]} if r.get("label") else {}), "storey": storey, "poly": poly,
                        "ceiling": n(top - z[storey]), **({"open": openings} if openings else {}),
                        # the walls are taped or scanned; where one room stops and the next starts is a choice
                        # and no ceiling was measured: each is a floor or a roof that was, less a thickness that wasn't
                        **guessed(src, "ceiling", why=words)})
    d, W = spec["porch"]["depth"], p["W"]
    out.append({"id": "porch", "name": "Front porch", "label": "Porch", "storey": "first", "outdoor": True, "floor": n(-spec["porch"]["floor_below_threshold"]),
                "ceiling": n(spec["porch"]["ceiling"]), "poly": [xy((0, -d)), xy((W, -d)), xy((W, 0)), xy((0, 0))], "open": [0, 1, 3], **known(spec["porch"]["source"])})
    return out


# ---------------------------------------------------------------- all of it

def diagram():
    spec, opts, doors = B.resolve(B.load("house.yaml")), B.load("options.yaml"), B.resolve(B.load("doors.yaml"))
    p = B.plan(spec)
    now = opts["existing"]
    chosen = {f["id"]: f["default"] for s in opts["sections"] for f in s["fields"] if "default" in f}
    walls, openings = walls_and_openings(spec, p, doors, chosen["door"], now)
    (old, old_stair), (new, new_stair) = porch_items(spec, p, now, None), porch_items(spec, p, chosen, None)
    fd, T, W = spec["main"]["floor_depth"], p["T"], p["W"]
    storeys = [
        {"id": "first", "name": "First floor", "short": "1st", "z": 0, "ceiling": n(p["f1"] - fd), "cut": 48,
         **guessed(spec["main"]["source"], "ceiling", why="Floor to floor was measured; the floor's own thickness is a stand-in, so the ceiling under it is too.")},
        {"id": "second", "name": "Second floor", "short": "2nd", "z": n(p["f1"]), "ceiling": n(p["f2"] - 1), "cut": 48,
         **guessed(spec["main"]["source"], "ceiling", why="The ceiling is drawn an inch below the roof deck, which was measured; the inch was not.")},
    ]
    mid = (p["wx0"] + p["wx1"]) / 2
    return {
        "format": "diagram", "version": 1, "id": opts["name"], "title": "Example house",
        "about": "A made-up two-storey brick rowhouse. Not a real address.",
        "units": "in",
        "generated": {"by": "model/diagram.py", "source_sha256": fingerprint()},
        "frame": {"x": "along the front, left to right as seen from the street", "y": "from the front wall toward the yard", "z": "up; first-floor finished floor is 0", "up_bearing": spec["site"]["y_bearing"], "turn": 0},
        "eras": [{"id": "existing", "name": "Existing"}, {"id": "proposed", "name": "Proposed"}], "era": "proposed",
        "storeys": storeys,
        "rooms": rooms_of(spec, p, walls),
        "walls": walls,
        "openings": openings,
        "stairs": by_era([old_stair], [new_stair]),
        "items": [*shell_items(spec, p), *by_era(old, new), *furniture(spec, {s["id"]: s["z"] for s in storeys})],
        "sides": [{"id": "front", "name": "Front", "look": [0, 1]}, {"id": "rear", "name": "Rear", "look": [0, -1]},
                  {"id": "west", "name": "Left side", "look": [1, 0]}, {"id": "east", "name": "Right side", "look": [-1, 0]}],   # as seen from the street: the front faces 120 degrees, so no side faces west or east
        "cuts": [{"id": "A", "name": "Front to back", "line": [[n(mid), -132], [n(mid), n(p["wy1"] + 96)]], "look": "left"},
                 {"id": "B", "name": "Across the living room", "line": [[-12, 100], [n(W + 12), 100]], "look": "left"}],
        "notes": ["Furniture and fixtures are made up to show the diagrams; the 3D model doesn't draw them yet.",
                  "Siding, trim boards and baluster counts for other options are in the 3D viewer; these diagrams draw the default choices.",
                  "The example has no inside stair, so none is drawn."],
    }


def main():
    d = diagram()
    import jsonschema
    jsonschema.Draft202012Validator(json.loads(SCHEMA.read_text())).validate(d)
    rooms, walls = {r["id"]: r for r in d["rooms"]}, {w["id"] for w in d["walls"]}
    for key in ("storeys", "rooms", "walls", "openings", "stairs", "items"):
        ids = [t["id"] for t in d[key]]
        assert len(ids) == len(set(ids)), f"{key}: an id is used twice"
    assert all(o["wall"] in walls for o in d["openings"])
    for t in d["items"]:                                   # a piece of furniture stays in its room
        if t.get("room"):
            (x0, y0), _, (x1, y1), _ = rooms[t["room"]]["poly"]
            assert all(x0 <= x <= x1 and y0 <= y <= y1 for s in t["shapes"] for x, y in s["poly"]), f"{t['id']} pokes out of {t['room']}"
    OUT.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(d, separators=(",", ":")) + "\n"
    OUT.write_text(text)
    shapes = sum(len(t.get("shapes", [])) for k in ("openings", "stairs", "items") for t in d[k])
    print(f"wrote {OUT.relative_to(B.ROOT)}: {len(text) / 1000:.0f} kB, {len(d['rooms'])} rooms, {len(d['walls'])} walls, {len(d['openings'])} openings, {len(d['items'])} things, {shapes} solids")


if __name__ == "__main__":
    main()
