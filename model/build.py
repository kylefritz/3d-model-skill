# /// script
# requires-python = ">=3.11"
# dependencies = ["trimesh>=4.4", "numpy>=1.26", "pyyaml>=6", "pillow>=10"]
# ///
"""Build the example house from model/*.yaml into site/.

    uv run model/build.py
    uv run model/build.py --private-photos   # also the reference photos marked private (a site behind sign-in only)

Writes site/model/house.glb (everything every option shares), one GLB per value of
each swap slot under site/options/, and site/controls.json, the contract the viewer
reads. Also site/refs/, the web copies of the reference photos listed in model/refs/*.yaml
(tools/refs.py, docs/photos.md). Same inputs, same bytes: nothing here is random except
seeded shingle widths.
"""

from __future__ import annotations

import copy
import hashlib
import itertools
import json
import random
import re
import struct
import sys
from fractions import Fraction
from pathlib import Path

import numpy as np
import trimesh
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))   # run as a script: find fingerprint.py next to it
from fingerprint import fingerprint  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
IN = 0.0254  # the one inches-to-meters conversion, applied at export

# ---------------------------------------------------------------- reading the spec

def inches(v) -> float:
    """16' -> 192, 9' 6" -> 114, 5 1/2" -> 5.5, -2' -> -24, plain numbers are inches."""
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    neg = s.startswith("-")
    s = s.lstrip("-").strip()
    m = re.fullmatch(r"""(?:(\d+(?:\.\d+)?)\s*')?\s*-?\s*(?:(\d+(?:\.\d+)?)?\s*(\d+/\d+)?\s*")?""", s)
    if not m or not any(m.groups()):
        raise ValueError(f"can't read a length from {v!r}")
    feet, whole, frac = m.groups()
    total = float(feet or 0) * 12 + float(whole or 0) + float(Fraction(frac) if frac else 0)
    return -total if neg else total


def load(name):
    return yaml.safe_load((ROOT / "model" / name).read_text())


def resolve(node):
    """Turn every length string in a spec tree into inches. Leaves sources and names alone."""
    if isinstance(node, dict):
        return {k: (v if k in ("source", "side", "name", "label", "url", "note", "lintel_angle", "inner_lintel", "glass", "model", "maker") else resolve(v)) for k, v in node.items()}
    if isinstance(node, list):
        return [resolve(v) for v in node]
    if isinstance(node, str):
        try:
            return inches(node)
        except ValueError:
            return node
    return node


# ---------------------------------------------------------------- geometry kit

class Part:
    """Meshes grouped by material name. A material name is the parameter hook: the
    viewer recolors `paint.body` without knowing what geometry wears it.

    `pieces` remembers each mesh on its own, with a name, because the export merges
    them by material: model/geometry.py checks them one against another."""

    def __init__(self):
        self.meshes: dict[str, list[trimesh.Trimesh]] = {}
        self.nodes: dict[str, "Part"] = {}
        self.pieces: list[tuple[str, str, trimesh.Trimesh]] = []

    def add(self, material, mesh, name=None):
        """`name` says what the piece is; left out, it's the function that made it (window, rail).
        Never keep it in mesh.metadata: trimesh writes that into the GLB."""
        if mesh is not None:
            self.meshes.setdefault(material, []).append(mesh)
            self.pieces.append((name or sys._getframe(1).f_code.co_name, material, mesh))

    def node(self, name) -> "Part":
        """A named child the viewer can move (door.operable)."""
        return self.nodes.setdefault(name, Part())


def hexa(corners):
    """A six-sided solid from 8 corners, indexed like trimesh's unit box: corner[i]
    sits where box vertex i has signs (x, y, z). Covers boxes, wedges and tapers."""
    unit = trimesh.creation.box(extents=(1, 1, 1))
    verts = np.array([corners[tuple(int(c > 0) for c in v)] for v in unit.vertices], float)
    return trimesh.Trimesh(verts, unit.faces.copy(), process=False)


def box(x0, x1, y0, y1, z0, z1):
    x0, x1 = sorted((x0, x1)); y0, y1 = sorted((y0, y1)); z0, z1 = sorted((z0, z1))
    if x1 - x0 < 1e-6 or y1 - y0 < 1e-6 or z1 - z0 < 1e-6:
        return None
    return hexa({(i, j, k): ((x0, x1)[i], (y0, y1)[j], (z0, z1)[k]) for i in (0, 1) for j in (0, 1) for k in (0, 1)})


class Wall:
    """One exterior wall face. Local coordinates: u along the wall from `origin`,
    z up, t outward from the outside face (t < 0 is inside the masonry). Cladding,
    trim and windows are all written in (u, z, t) so they work on any wall.

    z0..z1 is where the cladding goes; foot..head is the masonry behind it. `blocked` is
    where something else is fixed to the wall (a landing, a porch ceiling) and the cladding
    goes around. `butt`: the far end dies into another wall's cladding at an inside corner."""

    def __init__(self, origin, u_dir, out_dir, length, z0, z1, openings=(), foot=None, head=None, blocked=(), butt=False):
        self.o = np.array(origin, float)
        self.u = np.array(u_dir, float)
        self.n = np.array(out_dir, float)
        self.length, self.z0, self.z1 = length, z0, z1
        self.openings = list(openings)  # (u0, u1, zb, zt)
        self.foot, self.head = z0 if foot is None else foot, z1 if head is None else head
        self.blocked, self.butt = list(blocked), butt

    def around(self, rects):
        """The same wall with these rectangles as its openings: what a layer has to go around."""
        w = copy.copy(self)
        w.openings = list(rects)
        return w

    def point(self, u, z, t):
        return self.o + self.u * u + self.n * t + np.array([0, 0, z])

    def solid(self, u0, u1, z0, z1, t0, t1, taper=None):
        """Box in wall coordinates. taper=(t_top) makes a wedge: full t1 at the bottom,
        thinning to t_top at the top, like a lap board or a shingle."""
        if u1 - u0 < 1e-6 or z1 - z0 < 1e-6:
            return None
        c = {}
        for i, j, k in itertools.product((0, 1), repeat=3):
            u = (u0, u1)[i]; z = (z0, z1)[k]
            t = (t0, t1)[j]
            if taper is not None and j == 1 and k == 1:
                t = taper
            c[(i, j, k)] = self.point(u, z, t)
        m = hexa(c)
        if np.linalg.det(np.array([self.u, self.n, [0, 0, 1]])) < 0:
            m.invert()  # a mirrored frame turns the faces inside out
        return m

    def bands(self, u0, u1, za, zb):
        """The rectangle minus the openings, as rectangles (u0, u1, z0, z1): cut level with the top
        and bottom of each opening, so what is over a window is kept when a course is part blocked."""
        zs = sorted({za, zb, *[c for o in self.openings if o[0] < u1 and o[1] > u0 for c in o[2:] if za < c < zb]})
        for z0, z1 in zip(zs, zs[1:]):
            for a, b in self.free(u0, u1, z0, z1):
                yield a, b, z0, z1

    def free(self, u0, u1, za, zb):
        """Spans of [u0, u1] not blocked by an opening that overlaps the band za..zb."""
        spans = [(u0, u1)]
        for o in self.openings:
            if o[2] < zb and o[3] > za:
                spans = [s for a, b in spans for s in ((a, min(b, o[0])), (max(a, o[1]), b)) if s[1] - s[0] > 0.01]
        return spans

    def free_z(self, u0, u1, za, zb):
        """Spans of [za, zb] not blocked by an opening that overlaps the strip u0..u1."""
        spans = [(za, zb)]
        for o in self.openings:
            if o[0] < u1 and o[1] > u0:
                spans = [s for a, b in spans for s in ((a, min(b, o[2])), (max(a, o[3]), b)) if s[1] - s[0] > 0.01]
        return spans


FOOT = 0.5   # walls come out of the ground in a separate piece this high (see grounded)


def is_door(opening):
    """Doors start at the floor; windows have a sill."""
    return opening[2] < 1


def lintels_and_sills(wall, spec):
    """The concrete set into the face brick at each opening, as (name, rectangle, how far it stands
    proud). Doors get no sill."""
    bearing = spec["rear_door_install"]["lintel_bearing"]
    for u0, u1, zb, zt in wall.openings:
        yield "lintel", (u0 - bearing, u1 + bearing, zt, zt + 7.5), 0.25   # as on the drawings
        if not is_door((u0, u1, zb, zt)):
            yield "sill", (u0 - 2, u1 + 2, zb - 2.5, zb), 1.5


def masonry(part, wall, depth, spec, brick_from=0.0, inner_from=0.0):
    """Outer 4" wythe is face brick (`cladding.brick`, recolorable, paintable) with the lintels
    and sills let into it; the rest is the inside of the wall, plaster on the room side.

    brick_from / inner_from start a layer partway along the wall, so two walls that
    meet at a corner never share a volume: faces in one plane z-fight, and here
    one of them would be plaster white."""
    inserts = list(lintels_and_sills(wall, spec))
    for name, c, _ in inserts:
        part.add("concrete", wall.solid(*c, -4, 0), name)
    brick = wall.around([*wall.openings, *(c for _, c, _ in inserts)])
    for za, zb in ((wall.foot, wall.foot + FOOT), (wall.foot + FOOT, wall.head)):
        for c in brick.bands(brick_from, wall.length, za, zb):
            part.add("cladding.brick", wall.solid(*c, -4, 0), "brick")
        for c in wall.bands(inner_from, wall.length, za, zb):
            part.add("interior.wall", wall.solid(*c, -depth, -4), "inner-wall")
    return part


def grounded(part, material, x0, x1, y0, y1, soil, top, name):
    """A block that stands on the ground, in two pieces: a 1/2" foot, and the rest. A plan cut looks
    down through an opened wall at the bottom of it, which would flicker if it lay on the ground."""
    part.add(material, box(x0, x1, y0, y1, soil, soil + FOOT), name)
    part.add(material, box(x0, x1, y0, y1, soil + FOOT, top), name)


# ---------------------------------------------------------------- cladding generators
# Each writes over a wall's outside face (t >= 0) and around its openings.

def clad_brick(part, wall, spec):
    # the wall is already brick (masonry): this is the part of the lintels and sills that stands proud
    for name, c, proud in lintels_and_sills(wall, spec):
        for band in wall.around(wall.blocked).bands(*c):
            part.add("concrete", wall.solid(*band, 0, proud), f"{name}-face")


def trim_layout(wall, proud):
    """Casings, sills and corner boards as (name, rectangle, thickness). The siding goes around
    these rectangles, so nothing is ever behind anything."""
    w, corner = 3.5, 5.5
    end = wall.length - (proud if wall.butt else 0)
    for u0, u1, zb, zt in wall.openings:
        top = min([zt + w, *(b[2] for b in wall.blocked if b[0] < u1 + w and b[1] > u0 - w and b[2] >= zt)])   # a porch ceiling can cut the head short
        yield "casing", (u0 - w, u0, zb, top), proud
        yield "casing", (u1, u1 + w, zb, top), proud
        yield "casing", (u0, u1, zt, top), proud
        if not is_door((u0, u1, zb, zt)):
            yield "casing-sill", (u0 - w - 1, u1 + w + 1, zb - 1.5, zb), proud + 1
    for a, b in ((0, corner), (end - corner, end)):
        for band in wall.around(wall.blocked).bands(a, b, wall.z0, wall.z1):
            yield "corner-board", band, proud


def trimmed(part, wall, proud):
    """Add the trim, and return the wall that is left for the siding."""
    layout = list(trim_layout(wall, proud))
    for name, c, t in layout:
        part.add("paint.trim", wall.solid(*c, 0, t), name)
    past = [(wall.length - proud, wall.length, wall.z0, wall.z1)] if wall.butt else []
    return wall.around([*wall.openings, *wall.blocked, *(c for _, c, _ in layout), *past])


def sloped(part, wall, name, band, z, exposure, butt, tip):
    """A piece of a course that tapers from `butt` thick at z to `tip` at z + exposure. A piece cut
    short by a window keeps the slope it has there."""
    u0, u1, za, zb = band
    t = lambda h: butt + (tip - butt) * min(max((h - z) / exposure, 0), 1)
    part.add("paint.body", wall.solid(u0, u1, za, zb, 0, t(za), taper=t(zb)), name)


def clad_lap(part, wall, spec):
    board, exposure, thick = 8.25, 7.0, 5 / 16
    face = trimmed(part, wall, proud=1.0)
    z = wall.z0 + 1
    while z < wall.z1 - 0.5:
        for band in face.bands(0, wall.length, z, min(z + exposure, wall.z1)):
            # each course sits on the one below: thick at its drip edge, thin where it laps
            sloped(part, wall, "lap", band, z, exposure, thick * 2 + 0.05, thick)
        z += exposure


def clad_batten(part, wall, spec):
    panel, batten_w, batten_t, oc = 5 / 16, 2.5, 0.75, 16.0
    face = trimmed(part, wall, proud=panel + 1.0)
    for c in face.bands(0, wall.length, wall.z0, wall.z1):
        part.add("paint.body", wall.solid(*c, 0, panel), "panel")
    u = oc
    while u < wall.length - 6:
        for za, zb in face.free_z(u - batten_w / 2, u + batten_w / 2, wall.z0, wall.z1):
            part.add("paint.body", wall.solid(u - batten_w / 2, u + batten_w / 2, za, zb, panel, panel + batten_t), "batten")
        u += oc


def clad_shingle(part, wall, spec, seed):
    rng = random.Random(seed)
    exposure, butt, tip = 5.0, 0.45, 0.12
    face = trimmed(part, wall, proud=1.0)
    z, row = wall.z0 + 1, 0
    while z < wall.z1 - 0.5:
        u = -rng.uniform(0, 6) if row % 2 else 0
        while u < wall.length:
            w = rng.choice((4, 5, 6, 7, 8, 9, 10))
            drop = rng.uniform(0, 0.35)  # butts don't line up perfectly
            for band in face.bands(max(u, 0), min(u + w - 0.25, wall.length), z - drop, min(z + exposure, wall.z1)):
                sloped(part, wall, "shingle", band, z - drop, exposure + drop, butt, tip)
            u += w
        z += exposure
        row += 1


CLADDING = {
    "brick": lambda part, wall, spec, seed: clad_brick(part, wall, spec),
    "lap": lambda part, wall, spec, seed: clad_lap(part, wall, spec),
    "batten": lambda part, wall, spec, seed: clad_batten(part, wall, spec),
    "shingle": clad_shingle,
}


# ---------------------------------------------------------------- windows and doors

def window(part, wall, opening, recess=4.0, frame=2.25):
    u0, u1, zb, zt = opening
    t0, t1 = -recess - 2, -recess
    part.add("window.frame", wall.solid(u0, u1, zt - frame, zt, t0, t1))
    part.add("window.frame", wall.solid(u0, u1, zb, zb + frame, t0, t1))
    part.add("window.frame", wall.solid(u0, u0 + frame, zb + frame, zt - frame, t0, t1))   # between head and sill
    part.add("window.frame", wall.solid(u1 - frame, u1, zb + frame, zt - frame, t0, t1))
    mid = (zb + zt) / 2  # meeting rail of a double-hung
    part.add("window.frame", wall.solid(u0 + frame, u1 - frame, mid - 0.75, mid + 0.75, t0 - 0.5, t1 + 0.5))
    for za, zc in ((zb + frame, mid - 0.75), (mid + 0.75, zt - frame)):
        part.add("glass", wall.solid(u0 + frame, u1 - frame, za, zc, t0 + 0.9, t0 + 1.1))


def front_door(part, wall, opening, transom):
    u0, u1, zb, zt = opening
    door_top = zt - transom
    part.add("paint.trim", wall.solid(u0, u1, door_top - 1.5, door_top, -6, -2))
    part.add("glass", wall.solid(u0 + 2, u1 - 2, door_top, zt - 2, -5, -4.8))
    part.add("paint.trim", wall.solid(u0, u1, zt - 2, zt, -6, -2))
    leaf = wall.solid(u0 + 1, u1 - 1, zb, door_top - 1.5, -5.75, -4)
    part.add("door.front", leaf)
    for za, zc in ((zb + 8, zb + 36), (zb + 44, door_top - 9)):  # two raised panels
        for ua, ub in ((u0 + 5, (u0 + u1) / 2 - 2), ((u0 + u1) / 2 + 2, u1 - 5)):
            part.add("door.front", wall.solid(ua, ub, za, zc, -4, -3.4))
    part.add("hardware", wall.solid(u1 - 5, u1 - 3.5, zb + 36, zb + 38, -3.4, -1.4))


def slider(part, wall, center, door, t_out=-1.0):
    """A two-panel sliding patio door built from its spec sheet: unit size, jamb
    depth, panel stiles and rails. The operable (exterior-side) panel is its own
    node so the viewer can slide it; travel is written to the contract."""
    W, H = door["unit"]["width"], door["unit"]["height"]
    D = door["jamb_depth"]
    stile, top, bottom = door["stile"], door["top_rail"], door["bottom_rail"]
    frame = door.get("frame", 1.75)
    u0, u1 = center - W / 2, center + W / 2
    t_in = t_out - D
    for c in ((u0, u0 + frame, 0, H), (u1 - frame, u1, 0, H), (u0 + frame, u1 - frame, H - frame, H), (u0 + frame, u1 - frame, 0, 0.9)):
        part.add("door.frame", wall.solid(c[0], c[1], c[2], c[3], t_in, t_out), "frame")
    overlap = door.get("interlock", 2.0)
    pw = (W - 2 * frame + overlap) / 2
    ph = H - frame - 0.9
    track = D / 2
    # fixed panel on the left (inside track), operable on the right (outside track)
    fixed = (u0 + frame, u0 + frame + pw)
    mov = (u1 - frame - pw, u1 - frame)
    for (a, b), node, t in ((fixed, part, t_in + track * 0.25), (mov, part.node("door.operable"), t_out - track * 0.75)):
        th = 1.75
        z0, z1 = 0.9, 0.9 + ph
        for c in ((a, a + stile, z0, z1), (b - stile, b, z0, z1), (a + stile, b - stile, z1 - top, z1), (a + stile, b - stile, z0, z0 + bottom)):
            node.add("door.frame", wall.solid(c[0], c[1], c[2], c[3], t - th / 2, t + th / 2), "panel")
        node.add("glass", wall.solid(a + stile, b - stile, z0 + bottom, z1 - top, t - 0.4, t + 0.4), "glass")
        if node is not part:
            node.add("hardware", wall.solid(b - stile - 0.4, b - stile + 0.6, z0 + 34, z0 + 42, t + th / 2, t + th / 2 + 1), "handle")
    return (u0, u1, 0, H), pw - overlap  # rough opening face, travel in inches


# ---------------------------------------------------------------- shared layouts
# The 3D model, the drawings and the cut list all call these, so they can't disagree.

def rear_opening(spec, p, door):
    """The rear door, from the spec sheet out: unit inside rough opening inside a PT
    buck inside the masonry opening. All in the rear wall's u (along) and z (up)."""
    L = p["wx1"] - p["wx0"]
    c = L / 2
    if not door.get("unit"):
        e = spec["rear"]["existing_rear_window"]
        o = (c - e["width"] / 2, c + e["width"] / 2, e["sill"], e["sill"] + e["height"])
        return {"wall": L, "center": c, "mo": o, "window": o}
    ins = spec["rear_door_install"]
    b = ins["buck"]
    uw, uh = door["unit"]["width"], door["unit"]["height"]
    rw, rh = door["rough_opening"]["width"], door["rough_opening"]["height"]
    return {
        "wall": L, "center": c, "buck": b,
        "unit": (c - uw / 2, c + uw / 2, 0.0, uh),
        "ro": (c - rw / 2, c + rw / 2, 0.0, rh),
        "mo": (c - rw / 2 - b, c + rw / 2 + b, 0.0, rh + b),
        "setback": ins["door_setback"],
        "bearing": ins["lintel_bearing"],
    }


def rail_runs(spec, p):
    """Guard runs on the porch: between posts across the front (skipping the stair
    bay) and down both sides to the house, stopping 1 1/2" off it: room for the bracket and
    for any siding. Each is ((x0, y0), (x1, y1)) in inches."""
    pc = spec["porch"]
    post, d = pc["post"], pc["depth"]
    edge = -d + post / 2 + 0.75
    st = pc["stair"]
    gap = (st["x"] - 2, st["x"] + st["width"] + 2)
    posts = pc["posts_x"]
    runs = [((a + post / 2, edge), (b - post / 2, edge)) for a, b in zip(posts, posts[1:]) if not (a < gap[1] and b > gap[0])]
    runs += [((posts[0], edge + post / 2), (posts[0], -1.5)), ((posts[-1], edge + post / 2), (posts[-1], -1.5))]
    return runs


def baluster_layout(length, pc):
    """How many balusters fit a run with every gap under the 4" sphere, and where
    they go: evenly spaced, with the leftover split between the two ends."""
    pitch = pc["baluster"] + pc["baluster_gap"]
    n = int((length - pc["baluster_gap"]) // pitch)
    start = (length - (n * pitch - pc["baluster_gap"])) / 2
    return n, start, pitch


RAIL = {"cap": (3.5, 1.5), "bottom": (2.5, 1.5), "bottom_gap": 3.0}  # 2x4 cap flat, 2x3 bottom rail, 3" off the floor


def porch_part(spec, p, fields):
    part = Part()
    porch(part, porch_variant(spec, *(fields[k]["default"] for k in ("porch_pitch", "rail_height", "porch_depth"))), p)
    return part


def porch_variant(spec, pitch, rail, depth):
    """The spec with one slider position applied. Sliders that change shape are
    built at every step, so the model and the drawings always match."""
    v = json.loads(json.dumps(spec))
    v["porch"].update(roof_pitch=float(pitch), rail_height=float(rail), depth=float(depth) * 12)
    return v


# ---------------------------------------------------------------- the house

def plan(spec):
    m, w = spec["main"], spec["wing"]
    W, D, T = m["width"], m["depth"], m["wall"]
    f1, f2 = m["first_floor"], m["second_floor"]
    roof = f1 + f2
    wing_roof = roof - w["roof_drop"]
    wx0 = W - w["width"] if w["side"] == "east" else 0
    wx1 = wx0 + w["width"]
    wy1 = D + w["depth"]
    return dict(W=W, D=D, T=T, f1=f1, f2=f2, roof=roof, wing_roof=wing_roof, wx0=wx0, wx1=wx1, wy1=wy1, grade=m["grade"],
                soil=m["grade"] - FOOT)   # paving stands 1/2" out of the ground; everything else goes down to it


LANDING_INSET, LANDING_TOP = 18, -1.5   # the rear landing: in from each end of the wing's back wall, and below the floor


def walls(spec, p):
    """Every exposed exterior wall, with its openings. The rear wing's back wall is
    left out: its opening depends on the door, so it lives in the rear slot."""
    f, r = spec["front"], spec["rear"]
    W, D, roof, grade = p["W"], p["D"], p["roof"], p["grade"]
    top_front = roof + spec["main"]["parapet"]
    porch_floor = -spec["porch"]["floor_below_threshold"]
    porch_ceiling = porch_floor + spec["porch"]["ceiling"]
    ops = [(f["door"]["x"], f["door"]["x"] + f["door"]["width"], 0, f["door"]["height"] + f["door"]["transom"])]
    for win in f["windows_first"]:
        ops.append((win["x"], win["x"] + win["width"], f["sill_first"], f["sill_first"] + f["window_height"]))
    for win in f["windows_second"]:
        z = p["f1"] + f["sill_second"]
        ops.append((win["x"], win["x"] + win["width"], z, z + f["window_height"]))
    # The front faces -Y. Walk it from the east end so u runs left to right as you face it.
    front = Wall((W, 0, 0), (-1, 0, 0), (0, -1, 0), W, porch_floor, top_front - f["cornice"]["height"], [(W - b, W - a, zb, zt) for a, b, zb, zt in ops],
                 foot=p["soil"], head=top_front, blocked=[(0, W, porch_ceiling, porch_ceiling + 0.75)])   # cladding runs from the porch floor to the cornice
    front.facing = "front"
    mw = r["main_window"]
    rear_ops = [(mw["x"], mw["x"] + mw["width"], mw["sill"], mw["sill"] + mw["height"]),
                (mw["x"], mw["x"] + mw["width"], p["f1"] + mw["sill"], p["f1"] + mw["sill"] + mw["height"])]
    rear_main = Wall((0, D, 0), (1, 0, 0), (0, 1, 0), p["wx0"], grade, roof, rear_ops, foot=p["soil"])
    wing_ops = []
    for win in r["wing_windows"]:
        for z in (r["main_window"]["sill"], p["f1"] + r["main_window"]["sill"]):
            wing_ops.append((win["y"], win["y"] + win["width"], z, z + r["wing_window_height"]))
    wing_west = Wall((p["wx0"], p["wy1"], 0), (0, -1, 0), (-1, 0, 0), p["wy1"] - D, grade, p["wing_roof"], [(p["wy1"] - D - b, p["wy1"] - D - a, zb, zt) for a, b, zb, zt in wing_ops],
                     foot=p["soil"], butt=True)
    return front, rear_main, wing_west


def rear_wall(spec, p, opening):
    return Wall((p["wx0"], p["wy1"], 0), (1, 0, 0), (0, 1, 0), p["wx1"] - p["wx0"], p["grade"], p["wing_roof"], [opening] + [
        (p["wx1"] - p["wx0"] - 48 - 30, p["wx1"] - p["wx0"] - 48, p["f1"] + 30, p["f1"] + 90)],  # bedroom window above
        foot=p["soil"], blocked=[(LANDING_INSET, p["wx1"] - p["wx0"] - LANDING_INSET, p["grade"], LANDING_TOP)])


def shell(spec, p) -> Part:
    """Everything every option shares: structure, roof, floors, windows, porch, site."""
    part = Part()
    W, D, T, f1, roof, soil = p["W"], p["D"], p["T"], p["f1"], p["roof"], p["soil"]
    fd = spec["main"]["floor_depth"]
    front, rear_main, wing_west = walls(spec, p)
    masonry(part, front, T, spec)
    masonry(part, rear_main, T, spec)
    # the wing's west wall owns the outside corner's brick; the rear wall owns the plaster behind it
    masonry(part, wing_west, T, spec, inner_from=T)
    f = spec["front"]
    for o in front.openings[1:]:
        window(part, front, o)
    front_door(part, front, front.openings[0], f["door"]["transom"])
    for o in rear_main.openings + wing_west.openings:
        window(part, rear_main if o in rear_main.openings else wing_west, o)
    # party walls (interior faces only show) and the wing's east wall against the neighbor's wing.
    # Each stops where the front or rear wall starts: a shared face z-fights
    grounded(part, "interior.wall", 0, T, T, D - T, soil, roof, "party-wall")
    grounded(part, "interior.wall", W - T, W, T, D, soil, roof, "party-wall")
    grounded(part, "interior.wall", W - T, W, D, p["wy1"] - T, soil, p["wing_roof"], "party-wall")
    # rear wall of the main block behind the wing: a wide opening downstairs, a doorway to the study above
    grounded(part, "interior.wall", p["wx0"], p["wx0"] + T, D - T, D, soil, f1, "back-wall")
    way = spec["wing"]["study_doorway"]
    a, b, head = way["x"], way["x"] + way["width"], f1 + way["height"]
    part.add("interior.wall", box(p["wx0"], a, D - T, D, f1, roof), "back-wall")
    part.add("interior.wall", box(b, W - T, D - T, D, f1, roof), "back-wall")
    part.add("interior.wall", box(a, b, D - T, D, head, roof), "back-wall")
    for y0, y1 in ((D - T - 0.75, D - T), (D, D + 0.75)):   # cased on both sides, or white on white nobody sees a doorway
        for x0, x1, z0, z1 in ((a - 3.5, a, f1, head), (b, b + 3.5, f1, head), (a - 3.5, b + 3.5, head, head + 3.5)):
            part.add("interior.trim", box(x0, x1, y0, y1, z0, z1), "doorway-casing")
    # floors: a finish layer on top, ceiling below
    for z in (0, f1):
        for x0, x1, y0, y1 in ((T, W - T, T, D - T), (p["wx0"] + T, W - T, D - T, p["wy1"] - T)):
            part.add("interior.floor", box(x0, x1, y0, y1, z - 1, z), "floor")
            part.add("interior.wall", box(x0, x1, y0, y1, z - fd, z - 1), "ceiling")
    # upstairs the ceiling hangs under the roof: without it, looking up shows the dark side of the roof deck
    for x0, x1, y0, y1, z in ((T, W - T, T, D - T, roof), (p["wx0"] + T, W - T, D, p["wy1"] - T, p["wing_roof"])):
        part.add("interior.wall", box(x0, x1, y0, y1, z - 1, z), "ceiling")
    # roofs: main and wing, with a parapet coping
    part.add("roof", box(0, W, T, D, roof, roof + 3), "roof")   # behind the front parapet
    part.add("roof", box(p["wx0"], p["wx1"], D, p["wy1"], p["wing_roof"], p["wing_roof"] + 3), "roof")
    part.add("concrete", box(0, W, -1, T, roof + spec["main"]["parapet"], roof + spec["main"]["parapet"] + 2), "coping")
    for x in (0, W - 2):
        part.add("concrete", box(x, x + 2, T, D, roof + 3, roof + 6), "coping")
    # cornice, tight under the coping: crown box, frieze below it, and brackets on the frieze
    c = f["cornice"]
    top = roof + spec["main"]["parapet"]
    frieze = c["projection"] * 0.55
    part.add("paint.trim", box(0, W, -c["projection"], 0, top - 4, top), "cornice")
    part.add("paint.trim", box(0, W, -frieze, 0, top - c["height"], top - 4), "cornice")
    for x in np.linspace(2, W - 7, 5):
        part.add("paint.trim", box(x, x + 5, -c["projection"] * 0.9, -frieze, top - c["height"] - 4, top - 4), "bracket")
    site(part, spec, p)
    return part


def porch(part, spec, p):
    pc, W = spec["porch"], p["W"]
    fl = -pc["floor_below_threshold"]
    d, post = pc["depth"], pc["post"]
    grade, soil = p["grade"], p["soil"]
    part.add("porch.floor", box(0, W, -d, 0, fl - 1, fl), "deck")
    part.add("porch.trim", box(0, W, -d, -d + 1.5, soil, fl - 1), "skirt")
    for x in (0.0, W - 1.5):
        part.add("porch.trim", box(x, x + 1.5, -d + 1.5, 0, soil, fl - 1), "skirt")
    ceiling = fl + pc["ceiling"]
    edge = -d + post / 2 + 0.75
    half, wrap = post / 2, post / 2 + 1
    for x in pc["posts_x"]:
        part.add("porch.trim", box(x - half, x + half, edge - half, edge + half, fl, ceiling), "post")
        # plinth: 1" boards around the post, stopping under the bottom rail
        for x0, x1, y0, y1 in ((-wrap, wrap, -wrap, -half), (-wrap, wrap, half, wrap), (-wrap, -half, -half, half), (half, wrap, -half, half)):
            part.add("porch.trim", box(x + x0, x + x1, edge + y0, edge + y1, fl, fl + RAIL["bottom_gap"]), "plinth")
    # beam, ceiling and a shed roof that drops toward the street
    eave, slope = ceiling + 9, pc["roof_pitch"] / 12   # pitch is inches of fall per foot
    under = lambda y: eave + slope * (y + d + 6)       # the underside of the roof, from the eave 6" past the porch up to the wall
    def pitched(x0, x1, y0, y1, bottom, top):
        """A box whose bottom and top can each be a height or follow the roof."""
        z = lambda f, y: f(y) if callable(f) else f
        return hexa({(i, j, k): ((x0, x1)[i], (y0, y1)[j], z((bottom, top)[k], (y0, y1)[j])) for i in (0, 1) for j in (0, 1) for k in (0, 1)})
    part.add("porch.trim", pitched(0, W, -d, -d + 7, ceiling, under), "beam")   # cut to the pitch, so the roof bears on it
    part.add("porch.ceiling", box(0, W, -d + 7, 0, ceiling, ceiling + 0.75), "ceiling")
    for x0 in np.arange(0, W, 24):  # roof as standing-seam strips
        x1 = min(W, x0 + 24)
        part.add("roof.metal", pitched(x0, x1, -d - 6, 0, under, lambda y: under(y) + 1), "roof")
        part.add("roof.metal", pitched(x1 - 0.5, x1, -d - 6, 0, lambda y: under(y) + 1, lambda y: under(y) + 2.2), "seam")
    for x in (0.25, W - 1.25):   # a cheek closes each end, from the ceiling to the slope; set in 1/4", out of the corner board's plane
        part.add("porch.trim", pitched(x, x + 1, -d + 7, 0, ceiling + 0.75, under), "cheek")
    part.add("porch.trim", box(0, W, -d - 7, -d - 6, eave - 6, eave + 1), "fascia")
    for a, b in rail_runs(spec, p):
        rail(part, a, b, fl, pc)
    # stairs down to the sidewalk: a solid block per step, whose front is the riser, and a tread
    # with a 1" nosing over the step below
    st = pc["stair"]
    rise = (fl - grade) / st["risers"]
    # n risers, n - 1 treads: the last step down lands on the walk
    for i in range(st["risers"] - 1):
        z = fl - rise * (i + 1)
        y = -d - st["tread"] * (i + 1)
        part.add("porch.floor", box(st["x"], st["x"] + st["width"], y - 1, y + st["tread"], z - 1, z), "tread")
        part.add("porch.trim", box(st["x"], st["x"] + st["width"], y, y + st["tread"], soil, z - 1), "step")
    bottom = -d - st["tread"] * (st["risers"] - 1)
    # walk from the bottom step to the sidewalk, whatever the porch depth
    part.add("concrete", box(st["x"] - 6, st["x"] + st["width"] + 6, spec["site"]["front_line"], bottom, grade - 1, grade), "walk")


def rail(part, a, b, fl, pc):
    ax, ay = a; bx, by = b
    length = abs(bx - ax) + abs(by - ay)
    along_x = abs(bx - ax) > abs(by - ay)
    def seg(s0, s1, z0, z1, w):
        if along_x:
            x0, x1 = min(ax, bx) + s0, min(ax, bx) + s1
            return box(x0, x1, ay - w / 2, ay + w / 2, z0, z1)
        y0, y1 = min(ay, by) + s0, min(ay, by) + s1
        return box(ax - w / 2, ax + w / 2, y0, y1, z0, z1)
    h = pc["rail_height"]
    (cw, ct), (bw, bt), bg = RAIL["cap"], RAIL["bottom"], RAIL["bottom_gap"]
    part.add("porch.trim", seg(0, length, fl + h - ct, fl + h, cw))       # cap
    part.add("porch.trim", seg(0, length, fl + bg, fl + bg + bt, bw))     # bottom rail
    n, start, pitch = baluster_layout(length, pc)
    for i in range(n):
        s = start + i * pitch
        part.add("porch.trim", seg(s, s + pc["baluster"], fl + bg + bt, fl + h - ct, pc["baluster"]))


def site(part, spec, p):
    s, W, grade, soil = spec["site"], p["W"], p["grade"], p["soil"]
    front = s["front_line"]
    yard_end = p["wy1"] + s["yard_depth"]
    n = spec["neighbors"]["count_each_side"]
    span = (-W * (n + 1), W * (n + 2))
    part.add("concrete", box(*span, front - s["sidewalk"], front, grade - 6, grade), "sidewalk")
    part.add("concrete", box(*span, front - s["sidewalk"] - 6, front - s["sidewalk"], grade - 12, grade), "curb")
    part.add("street", box(*span, front - s["sidewalk"] - s["street"], front - s["sidewalk"] - 6, grade - 13, grade - 6), "street")
    part.add("ground", box(*span, front, yard_end + 240, soil - 7.5, soil), "ground")
    # board fence around the yard, 1 1/2" off the house so siding can pass behind it
    fh, t = s["fence_height"], 0.4
    runs = [((0, p["D"] + 1.5), (0, yard_end + t)), ((W, p["wy1"] + 1.5), (W, yard_end + t)), ((t, yard_end), (W - t, yard_end))]
    for (ax, ay), (bx, by) in runs:
        if ax == bx:
            for y in np.arange(ay, by, 5.75):
                part.add("fence", box(ax - t, ax + t, y, min(by, y + 5.5), soil, grade + fh), "fence")
        else:
            for x in np.arange(ax, bx, 5.75):
                part.add("fence", box(x, min(bx, x + 5.5), ay - t, ay + t, soil, grade + fh), "fence")
    # neighbors: the same rowhouse massed as plain blocks, wings mirrored in pairs
    parapet = p["roof"] + spec["main"]["parapet"]
    for k in range(1, n + 1):
        for side in (-1, 1):
            x0 = W * k if side > 0 else -W * k
            grounded(part, "context", x0, x0 + W, 0, p["D"], soil, parapet, "neighbor")
            # wings pair up across a shared wall, so the next house over mirrors ours
            wx0 = x0 if k % 2 else x0 + W - spec["wing"]["width"]
            grounded(part, "context", wx0, wx0 + spec["wing"]["width"], p["D"], p["wy1"], soil, p["wing_roof"], "neighbor")
            part.add("context.trim", box(x0, x0 + W, -14, 0, p["roof"] + 2, parapet), "neighbor-cornice")
    # rear landing and steps at the slider
    x0, x1 = p["wx0"] + LANDING_INSET, p["wx1"] - LANDING_INSET
    part.add("concrete", box(x0, x1, p["wy1"], p["wy1"] + 48, soil, LANDING_TOP), "landing")
    rise = (LANDING_TOP - grade) / 3
    for i in range(3):
        y = p["wy1"] + 48 + 11 * i
        part.add("concrete", box(x0, x1, y, y + 11, soil, LANDING_TOP - rise * (i + 1)), "landing-step")


def rear(spec, p, door, cladding, seed):
    """The rear wing's back wall, masonry and skin, opened for one door."""
    part = Part()
    o = rear_opening(spec, p, door)
    wall = rear_wall(spec, p, o["mo"])
    masonry(part, wall, p["T"], spec, brick_from=4, inner_from=4)  # starts inside the west wall's brick
    window(part, wall, wall.openings[1])
    if "ro" in o:  # the PT buck between masonry and rough opening, cased like trim
        (m0, m1, _, mh), (r0, r1, _, rh) = o["mo"], o["ro"]
        for a, b in ((m0, r0), (r1, m1)):
            part.add("paint.trim", wall.solid(a, b, 0, rh, -p["T"], -o["setback"]), "buck")
        part.add("paint.trim", wall.solid(m0, m1, rh, mh, -p["T"], -o["setback"]), "buck")
        # the shim space around the unit, foamed and sealed: left empty, daylight shows beside the door
        (n0, n1, _, nh), (t0, t1) = o["unit"], (-o["setback"] - door["jamb_depth"] + 0.25, -o["setback"] - 0.25)
        for c in ((r0, n0, 0, rh), (n1, r1, 0, rh), (n0, n1, nh, rh)):
            part.add("paint.trim", wall.solid(*c, t0, t1), "shim-space")
        part.add("door.frame", wall.solid(m0, m1, 0, 0.5, -o["setback"], 0.5), "sill-pan")   # it covers the cut brick in front of the frame
    CLADDING[cladding](part, wall, spec, seed)
    return part, wall


def door_part(spec, p, door, wall):
    part = Part()
    o = rear_opening(spec, p, door)
    if door.get("unit"):
        _, travel = slider(part, wall, o["center"], door, t_out=-o["setback"])
        return part, travel
    window(part, wall, wall.openings[0])
    return part, 0.0


# ---------------------------------------------------------------- export

Z_UP_TO_Y_UP = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]], float)


def srgb_to_linear(c: float) -> float:
    """One sRGB channel (0..1), as a hex or a sampled photo pixel gives it, to the linear value glTF stores."""
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def base_color(hex_, alpha=1.0):
    """'#8C4A36' -> a glTF baseColorFactor. The factor is linear and the hex is sRGB: written
    unconverted, every color in the file comes out too light (a mid grey by about 60 levels)."""
    return [*(srgb_to_linear(int(hex_[i:i + 2], 16) / 255) for i in (1, 3, 5)), alpha]


def to_scene(part: Part, colors: dict, prefix="") -> trimesh.Scene:
    scene = trimesh.Scene()
    S = np.diag([IN, IN, IN, 1.0]) @ Z_UP_TO_Y_UP

    def emit(p: Part, name: str):
        for mat, meshes in sorted(p.meshes.items()):
            mesh = trimesh.util.concatenate(meshes)
            mesh.apply_transform(S)
            mesh.unmerge_vertices()  # flat faces: each face gets its own vertices...
            mesh.vertex_normals = np.repeat(mesh.face_normals, 3, axis=0)   # ...and its face normal (no scipy needed)
            base = base_color(colors.get(mat, "#cccccc"), 90 / 255 if mat == "glass" else 1.0)
            scene.metadata.setdefault("base_color", {})[mat] = base
            mesh.visual = trimesh.visual.TextureVisuals(material=trimesh.visual.material.PBRMaterial(
                name=mat,
                # trimesh rounds the factor to 8 bits, which crushes dark colors (linear 0.0018 for
                # #060606 becomes 0): write_glb puts back the exact floats kept in the metadata
                baseColorFactor=base,
                metallicFactor=0.6 if mat in ("hardware", "roof.metal") else 0.0,
                roughnessFactor=0.15 if mat == "glass" else 0.8,
                alphaMode="BLEND" if mat == "glass" else None,
            ))
            node = f"{name}.{mat}" if name else mat
            scene.add_geometry(mesh, node_name=node, geom_name=node)
        for child, cp in sorted(p.nodes.items()):
            emit(cp, child)

    emit(part, prefix)
    return scene


def exact_base_colors(glb: bytes, colors: dict) -> bytes:
    """Rewrite each named material's baseColorFactor in a GLB's JSON chunk with the unrounded
    linear floats (6 places), and fix the chunk and file lengths. The binary chunk is untouched."""
    if not colors:
        return glb
    n = struct.unpack("<I", glb[12:16])[0]
    doc = json.loads(glb[20:20 + n])
    for m in doc.get("materials", []):
        if m.get("name") in colors:
            m.setdefault("pbrMetallicRoughness", {})["baseColorFactor"] = [round(c, 6) for c in colors[m["name"]]]
    chunk = json.dumps(doc, separators=(",", ":")).encode()
    chunk += b" " * (-len(chunk) % 4)
    rest = glb[20 + n:]
    return glb[:8] + struct.pack("<I", 20 + len(chunk) + len(rest)) + struct.pack("<I", len(chunk)) + b"JSON" + chunk + rest


def write_glb(scene, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    # three needs normals for shadows; without them it flat-shades and skips them
    data = exact_base_colors(scene.export(file_type="glb", include_normals=True), scene.metadata.get("base_color", {}))
    path.write_bytes(data)
    faces = sum(len(g.faces) for g in scene.geometry.values())
    return {"faces": faces, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()[:16]}


BASE_COLORS = {
    "interior.wall": "#F2EFE8", "interior.floor": "#A9825A", "interior.trim": "#8A6A48", "roof": "#5B5E60", "roof.metal": "#6E7376",
    "concrete": "#BDB8AE", "street": "#4A4C4E", "ground": "#7E9460", "fence": "#9C7B55",
    "context": "#CFC9C0", "context.trim": "#E6E2DA", "glass": "#A9C7D6", "hardware": "#2B2B2B",
    "cladding.brick": "#8C4A36",
}


def main():
    spec = resolve(load("house.yaml"))
    opts = load("options.yaml")
    doors = resolve(load("doors.yaml"))
    p = plan(spec)
    paints = opts["paints"]

    fields = {f["id"]: f for s in opts["sections"] for f in s["fields"]}
    colors = dict(BASE_COLORS)
    for f in fields.values():
        if f["kind"] == "color" and "default" in f:
            for mat in f["materials"]:
                colors[mat] = paints[f["default"]]["hex"]
    colors["door.frame"] = next(iter(doors[fields["door"]["default"]]["colors"].values()))["hex"]

    assets = {}
    assets["model/house.glb"] = write_glb(to_scene(shell(spec, p), colors), SITE / "model/house.glb")

    claddings = list(fields["cladding"]["options"])
    front, rear_main, wing_west = walls(spec, p)
    for i, c in enumerate(claddings):
        part = Part()
        for j, wall in enumerate((front, rear_main, wing_west)):
            CLADDING[c](part, wall, spec, seed=i * 10 + j)
        assets[f"options/cladding-{c}.glb"] = write_glb(to_scene(part, colors), SITE / f"options/cladding-{c}.glb")

    steps = {k: [str(v) for v in fields[k]["values"]] for k in ("porch_pitch", "rail_height", "porch_depth")}
    for pitch, rail, depth in itertools.product(*steps.values()):
        part = Part()
        porch(part, porch_variant(spec, pitch, rail, depth), p)
        rel = f"options/porch-{pitch}-{rail}-{depth}.glb"
        assets[rel] = write_glb(to_scene(part, colors), SITE / rel)

    travel = {}
    for d_id, door in doors.items():
        for i, c in enumerate(claddings):
            part, wall = rear(spec, p, door, c, seed=100 + i)
            assets[f"options/rear-{d_id}-{c}.glb"] = write_glb(to_scene(part, colors), SITE / f"options/rear-{d_id}-{c}.glb")
        part, t = door_part(spec, p, door, wall)
        travel[d_id] = round(t * IN, 4)
        assets[f"options/door-{d_id}.glb"] = write_glb(to_scene(part, colors), SITE / f"options/door-{d_id}.glb")

    # stand-in scan points for the evidence layer (default options, as a phone would see it)
    base = [shell(spec, p), porch_part(spec, p, fields)]
    clad = Part()
    for j, wall in enumerate((front, rear_main, wing_west)):
        CLADDING[fields["cladding"]["default"]](clad, wall, spec, seed=j)
    rp, rw = rear(spec, p, doors[fields["door"]["default"]], fields["cladding"]["default"], seed=100)
    scan = demo_scan(base + [clad, rp])
    (SITE / "scan").mkdir(parents=True, exist_ok=True)
    data = trimesh.Scene(scan).export(file_type="glb")
    (SITE / "scan/points.glb").write_bytes(data)

    contract = contract_for(opts, doors, travel, spec, p)
    contract["assets"] = assets
    contract["scan"] = {"url": "scan/points.glb", "points": len(scan.vertices), "bytes": len(data),
                        "note": "Simulated scan for the demo: points sampled off the model with 1 cm of noise."}
    contract["photos"] = reference_photos()
    contract["source_sha256"] = fingerprint()   # see fingerprint.py
    (SITE / "controls.json").write_text(json.dumps(contract, indent=1) + "\n")
    total = sum(a["bytes"] for a in assets.values())
    print(f"wrote {len(assets)} GLBs, {total / 1e6:.2f} MB, {sum(a['faces'] for a in assets.values())} faces")
    write_stats([*assets, "scan/points.glb"])


def reference_photos():
    """The contract's `photos` (site/photos/, docs/photos.md): every photo in model/refs/*.yaml
    with its solved camera, and its web copy in site/refs/. tools/refs.py refuses photos of
    people and leaves private ones out unless this build was asked for them."""
    sys.path.insert(0, str(ROOT / "tools"))
    import refs   # noqa: E402  needs pillow
    photos, notes = refs.photos(private="--private-photos" in sys.argv)
    for n in notes:
        print("  refs:", n)
    print(f"wrote site/refs: {len(photos)} reference photos")
    return photos


def write_stats(rels):
    """site/stats.json: what each GLB weighs (raw, gzip, brotli when the CLI is there) and its counts,
    plus model/worklog.yml priced, if there is one. The viewer's "Model details" reads it."""
    sys.path.insert(0, str(ROOT / "tools"))
    import glb_stats        # noqa: E402  stdlib only
    import session_tokens   # noqa: E402  needs pyyaml, which this script has
    out = {"files": glb_stats.site_stats(SITE, rels)}
    worklog = session_tokens.priced()
    if worklog:
        out["worklog"] = worklog
    (SITE / "stats.json").write_text(json.dumps(out, indent=1) + "\n")
    raw =sum(out["files"][r]["bytes"] for r in rels)
    gz = sum(out["files"][r]["gz_bytes"] for r in rels)
    print(f"wrote site/stats.json: {len(rels)} GLBs, {raw / 1e6:.2f} MB raw, {gz / 1e6:.2f} MB gzipped"
          + (f", work log of {len(worklog['sessions'])} sessions" if worklog else ""))


def web(v):
    x, y, z = (inches(c) for c in v)
    return [round(x * IN, 3), round(z * IN, 3), round(-y * IN, 3)]


def contract_for(opts, doors, travel, spec, p):
    paints = opts["paints"]
    sections = []
    for s in opts["sections"]:
        out = []
        for f in s["fields"]:
            g = {k: v for k, v in f.items() if k not in ("palette", "products")}
            if f["kind"] == "color" and "palette" in f:
                g["options"] = [[k, paints[k]["name"], paints[k]["hex"]] for k in f["palette"]]
            if f.get("products"):
                g["options"] = {k: {"label": d["label"], **({"maker": d["maker"], "model": d["model"], "url": d["url"], "note": d.get("note", "")} if d.get("unit") else {"note": d.get("note", "")})} for k, d in doors.items()}
            if f.get("options_by") == "door":
                g["options_by_value"] = {k: [[c, v["name"], v["hex"]] for c, v in d["colors"].items()] for k, d in doors.items()}
            if f["kind"] == "range" and f.get("node") == "door.operable":
                g["travel_by"] = {"door": travel}
            out.append(g)
        sections.append({"name": s["name"], "fields": out, **({"drawings": s["drawings"]} if s.get("drawings") else {})})
    specs = {}
    for k, d in doors.items():
        if d.get("unit"):
            specs[k] = {"unit": f"{fmt(d['unit']['width'])} W x {fmt(d['unit']['height'])} H",
                        "rough_opening": f"{fmt(d['rough_opening']['width'])} x {fmt(d['rough_opening']['height'])}" if d.get("rough_opening") else None,
                        "jamb": fmt(d["jamb_depth"]), "glass": d.get("glass")}
    return {
        "version": 1,
        "name": opts["name"],   # what comments are filed under (worker/index.js MODELS)
        "units": "meters, glTF Y-up",
        "sections": sections,
        "slots": opts["slots"],
        "brick": {"natural": opts["natural_brick"], **opts["brick_color"]},
        "door_specs": specs,
        "views": [{"name": v["name"], "eye": web(v["eye"]), "target": web(v["target"]),
                   **({"section": round(inches(v["section"]) * IN, 3)} if "section" in v else {}),
                   **({"inside": True} if v.get("inside") else {})} for v in opts["views"]],
        # where a first visit (a link with nothing in it) starts: on foot, walking in the door
        **({"entrance": {"eye": web(opts["entrance"]["eye"]), "target": web(opts["entrance"]["target"]),
                         "floor": round(inches(opts["entrance"]["floor"]) * IN, 3)}} if opts.get("entrance") else {}),
        "existing": opts.get("existing", {}),
        "lights": [{"name": l["name"], "at": web(l["at"]), "color": l["color"], "power": l["power"]} for l in opts.get("lights", [])],
        "site": site_contract(spec, p),
        "minimap": minimap_contract(spec, p),
        "tours": [{"name": t["name"], "keys": [{"at": k["at"], "eye": web(k["eye"]), "target": web(k["target"]),
                                                  **({"set": k["set"]} if k.get("set") else {})} for k in t["keys"]]}
                  for t in opts.get("tours", [])],
    }


def site_contract(spec, p):
    """Georeference and the lot, for the compass, the sun and the lot lines."""
    s = spec["site"]
    front, W = s["front_line"], p["W"]
    lot = [(0, front), (W, front), (W, front + s["lot_depth"]), (0, front + s["lot_depth"])]
    return {"anchor": s["anchor"], "y_bearing": s["y_bearing"], "ground": round(p["grade"] * IN, 3),
            "lot": [web((x, y, 0))[::2] for x, y in lot]}   # [x, z] pairs in the viewer's frame


def minimap_contract(spec, p):
    """The mini map (site/minimap/, docs/minimap.md): a plan the viewer draws and you tap to walk
    to. Plan coordinates are the model's own X and Y in meters, so the map's up is +Y (the yard).
    Rooms come from house.yaml `rooms`; the outline and the places from the same numbers the
    geometry is built from, so the map moves when the model does."""
    m = lambda x, y: [round(x * IN, 3), round(y * IN, 3)]
    rect = lambda x0, x1, y0, y1: [m(x0, y0), m(x1, y0), m(x1, y1), m(x0, y1)]
    W, D, s, pc = p["W"], p["D"], spec["site"], spec["porch"]
    outline = [m(0, 0), m(W, 0), m(W, p["wy1"]), m(p["wx0"], p["wy1"]), m(p["wx0"], D), m(0, D)]
    floors = {"first": 0.0, "second": p["f1"]}
    rooms = [{"id": r["id"], "name": r["name"], "label": r.get("label", r["name"]), "level": level,
              "floor": round(floors[level] * IN, 3), "poly": rect(*r["x"], *r["y"])}
             for level in floors for r in spec["rooms"][level]]
    yard_end = p["wy1"] + s["yard_depth"]
    door_x = (p["wx0"] + p["wx1"]) / 2
    # floor: null on all of these: the viewer finds the ground with a ray down, so a porch built
    # 6' deep instead of 8' never leaves someone standing in the air past its edge
    places = [
        {"id": "sidewalk", "name": "Sidewalk", "label": "Sidewalk", "kind": "paving", "floor": None,
         "poly": rect(-W, 2 * W, s["front_line"] - s["sidewalk"], s["front_line"]), "look": m(W / 2, 0)},
        {"id": "yard", "name": "Back yard", "label": "Back yard", "kind": "lawn", "floor": None,
         "poly": [m(0, D), m(p["wx0"], D), m(p["wx0"], p["wy1"]), m(W, p["wy1"]), m(W, yard_end), m(0, yard_end)],
         "at": m(W / 2, (p["wy1"] + yard_end) / 2), "look": m(door_x, p["wy1"])},
        {"id": "porch", "name": "Front porch", "label": "Porch", "kind": "terrace", "floor": None,
         "poly": rect(0, W, -pc["depth"], 0)},
        {"id": "rear-door", "name": "Rear door", "label": "", "kind": "point", "floor": None, "radius": 0.9,
         "at": m(door_x, p["wy1"] + 30), "look": m(door_x, p["wy1"] - 60)},
    ]
    for e in places:
        if "poly" in e and "at" not in e:
            e["at"] = [round(sum(q[i] for q in e["poly"]) / len(e["poly"]), 3) for i in (0, 1)]

    def bounds(polys, margin):
        xs = [q[0] for poly in polys for q in poly]
        ys = [q[1] for poly in polys for q in poly]
        return [round(min(xs) - margin, 2), round(min(ys) - margin, 2), round(max(xs) + margin, 2), round(max(ys) + margin, 2)]

    house = bounds([outline, places[2]["poly"]], 1.2)     # the house and its porch
    lot = bounds([outline] + [e["poly"] for e in places if "poly" in e], 0.6)
    lot[0], lot[2] = round(-0.45 * W * IN, 2), round(1.45 * W * IN, 2)   # the sidewalk runs on past the neighbors; don't frame all of it
    return {
        "version": 1,
        "units": "meters; x along the front, y from the front wall toward the yard; floor = meters above first-floor finished floor",
        "eye": 1.6,
        "up_bearing": s["y_bearing"],     # compass bearing of the map's up (+y): draws the north arrow
        "sheets": [
            {"id": "first", "name": "1st", "title": "First floor", "level": "first", "bounds": house},
            {"id": "second", "name": "2nd", "title": "Second floor", "level": "second", "bounds": house},
            {"id": "lot", "name": "Lot", "title": "Porch, yard and sidewalk", "level": None, "bounds": lot},
        ],
        "outline": outline,
        "focus": m(W / 2, D / 2),
        "rooms": rooms,
        "places": places,
    }


def demo_scan(parts, n=90_000, seed=7):
    """A stand-in for a registered phone scan: points sampled off the model's surfaces with
    ~1 cm of noise, skipping roofs (a phone on the ground doesn't see them). A real scan
    goes through tools/register_scan.py instead."""
    meshes = []
    for part in parts:
        for mat, ms in part.meshes.items():
            if not mat.startswith(("roof", "ground", "street", "context")):
                meshes += ms
    mesh = trimesh.util.concatenate(meshes)
    mesh.apply_transform(np.diag([IN, IN, IN, 1.0]) @ Z_UP_TO_Y_UP)
    rng = np.random.default_rng(seed)
    pts, _ = trimesh.sample.sample_surface(mesh, n, seed=seed)
    pts = pts + rng.normal(0, 0.01, pts.shape)
    colors = np.tile(np.array([[40, 170, 150, 255]], np.uint8), (len(pts), 1))
    return trimesh.PointCloud(pts.astype(np.float32), colors=colors)


def fmt(x):
    """79.5 -> 79 1/2". For spec readouts in the viewer."""
    whole = int(x)
    frac = Fraction(x - whole).limit_denominator(16)
    return f'{whole}{" " + str(frac) if frac else ""}"'


if __name__ == "__main__":
    main()
