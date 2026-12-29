# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26", "scipy>=1.11", "manifold3d>=4,<5"]
# ///
"""Can a person get through? The widest way between two spots on a floor, with the furniture in and
with it out.

    report = walkways.check(scene, [walkways.Level("first", 0, routes=[...])], movable=["furniture/*"])

`geometry_check.py` asks whether parts touch. A walkway is the space between them, and nobody names
every pair of parts that might pinch it. So this lays each floor out on a half inch grid, marks what
stands in a walker's way between `step` and `head` above the floor, and finds the widest route from
one spot to another: the largest round thing that could be rolled along it.

It does that twice. The building's own number is what the doors and walls allow. The other has the
movable things in. A route fails when the furniture makes it narrower than the building does, and
narrower than `min_width`. A 27" doorway in an old house is therefore reported and never failed: no
one can move it.

Input is a geometry_check Scene (docs/walkways.md). Lengths in the Scene and Levels are in the
Scene's own units, Z up. Widths and tolerances are inches. Copy this file with geometry_check.py.
"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass, field
from html import escape
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import geometry_check as gc  # noqa: E402

CELL = 0.5      # inches
WIDEST = 60.0   # past this nobody cares how much wider
CLOSED = 6.0    # and nobody gets through less than this
GRAIN = 1.0     # a width is good to about this


@dataclass
class Route:
    """From one spot to another, (x, y) each. Put the ends in doorways, or out on the floor: an end a
    foot from a wall is itself only two feet wide."""
    name: str
    a: tuple
    b: tuple


@dataclass
class Level:
    """One floor: the height of its finished floor, and the ways across it. `area` ((x0, y0), (x1, y1))
    keeps to the house: without it a way round through the yard counts."""
    name: str
    z: float
    routes: list = field(default_factory=list)
    area: tuple | None = None


@dataclass
class Way:
    level: str
    route: str
    width: float            # inches, everything in
    building: float         # inches, the movable things out
    at: tuple | None        # where it is narrowest, scene units
    between: list           # what pinches it there
    status: str             # ok, narrow (the building's own), known, fail
    reason: str = ""

    def text(self):
        inches = lambda w: "no way through" if w <= 0 else f'{w:g}"' + (" or more" if w >= WIDEST else "")
        s = f"{self.level}: {self.route}: {inches(self.width)}"
        if self.width < self.building - GRAIN:
            s += f" (the building allows {inches(self.building)})"
        if self.status != "ok" and self.at:
            s += f" at ({self.at[0]:.4g}, {self.at[1]:.4g}), between {' and '.join(self.between) or 'unnamed parts'}"
        return s + (f". {self.reason}" if self.reason else "")


@dataclass
class Report:
    ways: list = field(default_factory=list)
    stale: list = field(default_factory=list)
    min_width: float = 0

    @property
    def ok(self):
        return not self.stale and not any(w.status == "fail" for w in self.ways)

    def text(self):
        order = {"fail": 0, "known": 1, "narrow": 2, "ok": 3}
        lines = [f"{'FAIL' if w.status == 'fail' else w.status:<6} {w.text()}" for w in sorted(self.ways, key=lambda w: (order[w.status], w.width))]
        lines += [f"FAIL   stale: {s}" for s in self.stale]
        n = sum(w.status == "fail" for w in self.ways)
        return "\n".join([*lines, f"{'ok' if self.ok else 'FAIL'}: {len(self.ways)} routes, {n} narrowed by furniture to under {self.min_width:g}\""])


# ---------------------------------------------------------------- the floor as a grid

def _solid(piece, k):
    m = gc._m3d()
    v, f = gc._weld(np.asarray(piece.verts, float) * k, np.asarray(piece.faces))
    return m.Manifold(m.Mesh64(vert_properties=np.ascontiguousarray(v), tri_verts=np.ascontiguousarray(f.astype(np.uint64))))


def _fill(grid, polys, origin, value):
    """Every cell whose middle is inside the outline (nonzero winding, holes included)."""
    ny, nx = grid.shape
    pts = np.concatenate(polys)
    r0, r1 = (int(np.clip(math.floor((v - origin[1]) / CELL), 0, ny - 1)) for v in (pts[:, 1].min(), pts[:, 1].max()))
    a = np.concatenate(polys)
    b = np.concatenate([np.roll(p, -1, 0) for p in polys])
    for r in range(r0, r1 + 1):
        y = origin[1] + (r + 0.5) * CELL
        up = (a[:, 1] <= y) & (b[:, 1] > y)
        down = (b[:, 1] <= y) & (a[:, 1] > y)
        hit = up | down
        if not hit.any():
            continue
        p, q = a[hit], b[hit]
        x = p[:, 0] + (y - p[:, 1]) / (q[:, 1] - p[:, 1]) * (q[:, 0] - p[:, 0])
        o = np.argsort(x)
        wind, x = np.cumsum(np.where(up[hit], 1, -1)[o]), x[o]
        for i in np.flatnonzero(wind[:-1]):
            c0 = max(0, math.ceil((x[i] - origin[0]) / CELL - 0.5))
            c1 = min(nx, math.ceil((x[i + 1] - origin[0]) / CELL - 0.5))
            grid[r, c0:c1] = value


class _Floor:
    """Which piece owns each cell, and how far each open cell is from the nearest one."""

    def __init__(self, shapes, origin, size):
        from scipy import ndimage
        self.nd, self.origin = ndimage, origin
        self.owner = np.full(size, -1, np.int32)
        for i, polys in shapes:
            _fill(self.owner, polys, origin, i)
        # beyond the grid is a wall: nobody leaves by the edge of the drawing
        pad = np.pad(self.owner < 0, 1)
        self.clear = np.maximum(ndimage.distance_transform_edt(pad)[1:-1, 1:-1] * CELL - CELL / 2, 0)
        self.levels = np.arange(WIDEST, CLOSED - 0.1, -0.5)
        self.label = {}

    def cell(self, p):
        return tuple(int(math.floor((p[i] - self.origin[i]) / CELL)) for i in (1, 0))

    def spot(self, p, reach=12):
        """The roomiest cell within 6 inches of a point, or None if it is all covered."""
        r, c = self.cell(p)
        if not (0 <= r < self.clear.shape[0] and 0 <= c < self.clear.shape[1]):
            raise gc.InputError(f"route end ({p[0]:.0f}, {p[1]:.0f}) in is outside the floor")
        r0, c0 = max(0, r - reach), max(0, c - reach)
        win = self.clear[r0:r + reach + 1, c0:c + reach + 1]
        i = np.unravel_index(win.argmax(), win.shape)
        return (r0 + int(i[0]), c0 + int(i[1])) if win[i] > 0 else None

    def at(self, w):
        if w not in self.label:
            self.label[w] = self.nd.label(self.clear >= w / 2, np.ones((3, 3)))[0]
        return self.label[w]

    def widest(self, a, b):
        for w in self.levels:
            g = self.at(w)
            if g[a] and g[a] == g[b]:
                return float(w)
        return 0.0

    def pinch(self, a, b, w):
        """Where a and b come apart when the way has to be a little wider, and who stands there."""
        if w <= 0 or w >= WIDEST:
            return None, []
        wide, here = self.at(w + 0.5), self.at(w)
        def side(p):
            m = wide == wide[p] if wide[p] else np.zeros(wide.shape, bool)
            m[p] = True
            return self.nd.distance_transform_edt(~m)
        total = np.where(here == here[a], side(a) + side(b), np.inf)
        # of the cells on the shortest way between the two sides, the tightest
        r, c = np.unravel_index(np.where(total <= total.min() + 1, self.clear, np.inf).argmin(), total.shape)
        reach = int(math.ceil((w / 2 + 2) / CELL))
        r0, c0 = max(0, r - reach), max(0, c - reach)
        win = self.owner[r0:r + reach + 1, c0:c + reach + 1]
        near = {}
        for i, j in zip(*np.nonzero(win >= 0)):
            d = math.hypot(i + r0 - r, j + c0 - c) * CELL
            if d <= w / 2 + 2 and d < near.get(int(win[i, j]), 1e9):
                near[int(win[i, j])] = d
        return (r, c), sorted(near, key=near.get)[:2]


# ---------------------------------------------------------------- the check

def check(scene, levels, movable, min_width=32.0, *, ignore=(), known=(), step=5.0, head=76.0, svg=None) -> Report:
    """movable   patterns for what someone could move: furniture. The rest is the building.
    ignore    patterns for what is not in the way: door leaves (they open), rugs, lamp cords.
    known     [{"route": "first: a to b", "width": 24, "reason": "..."}]: a pinch someone accepted. It
              fails again if it gets narrower, and an entry that excuses nothing fails as stale.
    step      what a foot goes over (thresholds, rugs), and `head` what a head goes under: inches.
    svg       a path to draw the floors to, with every pinch marked."""
    k, m3d = gc.INCHES[scene.units], gc._m3d()
    if not any(lv.routes for lv in levels):
        raise gc.InputError("no routes: nothing would be checked")
    for p in (*movable, *ignore):
        if not any(gc.matches(x, p) for x in scene.pieces):
            raise gc.InputError(f"{p} matches no piece")
    pieces = [p for p in scene.pieces if not p.sheet and not any(gc.matches(p, q) for q in ignore)]
    loose = {i for i, p in enumerate(pieces) if any(gc.matches(p, q) for q in movable)}
    boxes = [(np.asarray(p.verts)[:, 2].min() * k, np.asarray(p.verts)[:, 2].max() * k) for p in pieces]
    solids, report, used, art = {}, Report(min_width=min_width), set(), []
    for lv in levels:
        lo, hi, shapes = lv.z * k + step, lv.z * k + head, []
        for i, p in enumerate(pieces):
            if boxes[i][1] <= lo or boxes[i][0] >= hi:
                continue
            if i not in solids:
                try:
                    solids[i] = _solid(p, k)
                except m3d.ManifoldError as e:
                    raise gc.InputError(f"{p.id} is not a closed solid ({e})") from e
            cut = solids[i].trim_by_plane((0, 0, 1), lo).trim_by_plane((0, 0, -1), -hi)
            flat = cut.project()
            if lv.area:
                (x0, y0), (x1, y1) = np.sort(np.array(lv.area, float) * k, 0)
                flat = flat ^ m3d.CrossSection.square((x1 - x0, y1 - y0)).translate((x0, y0))
            polys = [np.asarray(q) for q in flat.to_polygons()]
            if polys:
                shapes.append((i, polys))
        if not shapes:
            raise gc.InputError(f"{lv.name}: nothing stands between {lo:.0f} and {hi:.0f} in, so the floor height is wrong")
        ends = np.array([e for r in lv.routes for e in (r.a, r.b)], float) * k
        pts = np.array(lv.area, float) * k if lv.area else np.concatenate([q for _, polys in shapes for q in polys] + [ends])
        origin = np.floor(pts.min(0))
        size = tuple(int(v) for v in np.ceil((pts.max(0) - origin) / CELL)[::-1])
        full = _Floor(shapes, origin, size)
        bare = _Floor([s for s in shapes if s[0] not in loose], origin, size)
        for r in lv.routes:
            ea, eb = (tuple(c * k for c in e) for e in (r.a, r.b))
            ba, bb, fa, fb = bare.spot(ea), bare.spot(eb), full.spot(ea), full.spot(eb)
            if not (ba and bb):
                raise gc.InputError(f"{lv.name}: {r.name} starts or ends inside the building's own walls")
            building = bare.widest(ba, bb)
            if building <= 0:
                raise gc.InputError(f"{lv.name}: {r.name}: the building itself has no way through")
            width = min(building, full.widest(fa, fb)) if fa and fb else 0.0
            at, who = full.pinch(fa, fb, width) if fa and fb else (None, [])
            here = None if at is None else tuple((origin[j] + (at[1 - j] + 0.5) * CELL) / k for j in (0, 1))
            status, reason = "ok", ""
            if width < min_width:
                status = "narrow" if width >= building - GRAIN else "fail"
            if status == "fail":
                for n, e in enumerate(known):
                    if e["route"] == f"{lv.name}: {r.name}":
                        used.add(n)
                        if width >= e["width"] - GRAIN:
                            status, reason = "known", e["reason"]
            report.ways.append(Way(lv.name, r.name, width, building, here, [pieces[i].id for i in who], status, reason))
        art.append((lv, shapes, origin, size))
    report.stale = [f"{e['route']} is not pinched any more: take it out" for n, e in enumerate(known) if n not in used]
    if svg:
        Path(svg).parent.mkdir(parents=True, exist_ok=True)
        Path(svg).write_text(_draw(art, loose, report, k))
    return report


def _draw(art, loose, report, k):
    """The floors one under another: walls dark, furniture tan, every pinch a circle as wide as the way."""
    wide, y, out = max(s[1] for *_, s in art) * CELL, 0, []
    for lv, shapes, o, (ny, nx) in art:
        ny = ny * CELL
        X, Y = (lambda x, o=o: x - o[0]), (lambda v, y=y, o=o, ny=ny: y + 30 + ny - (v - o[1]))
        out.append(f'<text x="4" y="{y + 20}" font-size="16" font-weight="bold">{escape(lv.name)}</text>')
        for i, polys in sorted(shapes, key=lambda s: s[0] in loose):
            d = " ".join("M" + " L".join(f"{X(a):.1f},{Y(b):.1f}" for a, b in q) + " Z" for q in polys)
            out.append(f'<path d="{d}" fill="{"#d9b98a" if i in loose else "#555"}" stroke="#333" stroke-width=".4"/>')
        for w in report.ways:
            if w.level == lv.name and w.at and w.status != "ok":
                c = {"fail": "#c62828", "known": "#c77700", "narrow": "#1565c0"}[w.status]
                x, v = X(w.at[0] * k), Y(w.at[1] * k)
                out.append(f'<circle cx="{x:.1f}" cy="{v:.1f}" r="{w.width / 2:.1f}" fill="{c}" fill-opacity=".25" stroke="{c}" stroke-width="1.5"/>'
                           f'<text x="{x:.1f}" y="{v + 4:.1f}" font-size="11" text-anchor="middle" fill="{c}" font-weight="bold">{w.width:g}</text>')
        y += ny + 40
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {wide} {y}" font-family="sans-serif">'
            f'<rect width="100%" height="100%" fill="#fff"/>{"".join(out)}</svg>\n')
