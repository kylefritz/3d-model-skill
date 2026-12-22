"""Compose the sheets: read the sheets file, cut the model, place each drawing on paper, dimension it, say how
sure it is. One function per kind of drawing; each returns its real size first so the sheet can lay out rows.

Nothing here types a dimension. A plan's chains come from the walls and openings in diagram.json, a height
from a reference (`wall:front.top`), a line from the GLB. tools/drawset/check.py then cuts the GLB again and
asks whether each printed number is really there.
"""

from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from fractions import Fraction
from pathlib import Path

import numpy as np
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from . import linework as lw
from .contract import Building, estimated, footprints, heights, worst
from .paper import EST, INK, PT, SCALES, SIZES, STYLES, Sheet, View, polygons, width, wrap

BORDER = 0.5 * PT          # paper edge to the border line
STRIP = 3.05 * PT          # the title strip down the right side
DIM, NOTE, NAME = 8.0, 8.0, 9.5      # text sizes, points
FIRST, TIER = 18.0, 15.0   # to the first dimension line, and between them
MARK = 13.5                # radius of a section or elevation mark
DEFAULT_SCALE = "1/4\" = 1'-0\""
STATUS = "Prepared for permit review. Not a survey, not engineered, not sealed, not approved. Check every size on site before you build or buy."


def feet(x, den=16):
    """148.5 -> 12'-4 1/2", 9.25 -> 9 1/4". The same words the diagram tool prints."""
    sign, x = ("-" if x < 0 else ""), round(abs(x) * den) / den
    ft, inch = divmod(x, 12)
    whole = int(inch)
    f = Fraction(inch - whole).limit_denominator(den)
    s = (f"{whole} {f}" if whole and f else str(f) if f else str(whole)) + '"'
    return f"{sign}{int(ft)}'-{s}" if ft else sign + s


def size(x, basis="measured", tol=0.0):
    """A size as printed: an estimate to the inch with a plus-minus, a scan to the half inch, a tape or a
    maker's sheet to the sixteenth."""
    if estimated(basis):
        return "±" + feet(x, 1)
    return feet(x, 2 if tol >= 1 else 16)


def height_text(z, basis="measured"):
    s = feet(abs(z)) if z else "0'-0\""
    if z and "'" not in s:
        s = "0'-" + s
    return ("+" if z > 0 else "-" if z < 0 else "") + s + (" ±" if estimated(basis) else "")


class Project:
    """The sheets file, the model in each state, and the data in each state."""

    def __init__(self, path: Path):
        import yaml
        self.path = Path(path).resolve()
        self.cfg = yaml.safe_load(self.path.read_text())
        self.root = (self.path.parent / self.cfg.get("root", "..")).resolve()
        self.data = self.root / self.cfg["data"]
        self.mat = self.cfg.get("materials", {})
        self.mat["estimated"] = [*self.mat.get("estimated", []), "*" + lw.GUESS]
        self.states = self.cfg["states"]
        self._model, self._building, self._cut = {}, {}, {}
        self.size = self.cfg.get("size", "ARCH C")
        self.views_index = [(s, v) for s in self.cfg["sheets"] for row in s.get("rows", []) for v in row]

    def model(self, state) -> lw.Model:
        if state not in self._model:
            m = lw.Model.load([self.root / g for g in self.states[state]["glbs"]], self.cfg.get("frame", "gltf-m"))
            self._model[state] = m.guessed(self.building(state).guesses())
        return self._model[state]

    def building(self, state) -> Building:
        if state not in self._building:
            self._building[state] = Building(self.data, self.states[state].get("era"))
        return self._building[state]

    def cut(self, state, look, omit=()):
        key = (state, look.right, look.at, tuple(omit))
        if key not in self._cut:
            m = self.model(state).only(hide=[*self.mat.get("context", []), *omit])
            self._cut[key] = lw.cut(m, look)
        return self._cut[key]

    def role(self, name, role):
        return lw.match(name, self.mat.get(role, []))

    def section(self, id_):
        """A cut line by id: from the sheets file, else from the contract's suggested cuts."""
        c = self.cfg.get("cuts", {}).get(id_) or self.building(self.default_state()).cuts.get(id_)
        if not c:
            raise SystemExit(f"sheets: no cut called {id_}: add it under cuts:, or to diagram.json")
        (x0, y0), (x1, y1) = c["line"]
        L = math.hypot(x1 - x0, y1 - y0)
        left = (-(y1 - y0) / L, (x1 - x0) / L)
        d = left if c["look"] == "left" else (-left[0], -left[1])
        return c, d

    def default_state(self):
        return list(self.states)[-1]

    def footprint(self, state, storey, z):
        """The house's outline on a storey: the walls the plane cuts that touch a room, the gaps the openings
        leave in them, and the rooms. A shed or a fence the plane also cuts isn't part of it."""
        b = self.building(state)
        cuts, open_ = self.cut(state, lw.Look.plan(z), [*self.mat.get("plan_omit", []), *self.mat.get("site", [])])
        solid = closed(unary_union([g for n, g in cuts.items() if self.role(n, "wall")]))
        rooms = [Polygon(r["poly"]) for r in b.rooms if r["storey"] == storey and not r.get("outdoor")]
        gaps = [rect_of(o) for o in b.on(storey, z)]
        body = [g for g in polygons(solid) if any(g.buffer(1).intersects(q) for q in rooms)]
        return max(polygons(closed(unary_union([*body, *gaps, *rooms]), 2)), key=lambda g: g.area), cuts, open_

    def lot(self):
        """The lot: a `lot` item in diagram.json, else the file the sheets file names. {poly, basis, source, survey}."""
        b = self.building(self.default_state())
        for t in b.items:
            if t["type"] == "lot":
                return {"poly": footprints(t)[0], "basis": t.get("basis", "unknown"), "source": t.get("source")}
        c = self.cfg.get("lot")
        if not c:
            return None
        v = json.loads((self.root / c["file"]).read_text())
        for k in c["key"].split("."):
            v = v[k]
        # the viewer's contract keeps [x, z] pairs in meters, z toward the street
        return {"poly": Polygon([(x / lw.IN, -z / lw.IN) for x, z in v]), "basis": c["basis"], "source": c["source"], "survey": c.get("survey")}


def horizontal(look_dir):
    """Drawing axes looking along a unit vector: the contract's page coordinates, u = x dy - y dx, v = z."""
    dx, dy = look_dir
    return (round(dy, 9), round(-dx, 9), 0.0), (0, 0, 1), (round(-dx, 9), round(-dy, 9), 0.0)


# ---------------------------------------------------------------- one drawing

class Drawing:
    """A drawing before it is on paper: its real bounds, its margins on paper, and how to draw it."""
    margins = (60, 70, 60, 60)     # left, bottom, right, top, points

    def __init__(self, P: Project, sheet_cfg, cfg):
        self.P, self.sheet_cfg, self.cfg = P, sheet_cfg, cfg
        self.state = cfg.get("state", sheet_cfg.get("state", P.default_state()))
        self.scale = cfg.get("scale", sheet_cfg.get("scale", DEFAULT_SCALE))
        if self.scale not in SCALES and self.scale != "not to scale":
            raise SystemExit(f"sheet {sheet_cfg['number']}: {self.scale!r} is not a named scale: {', '.join(SCALES)}")
        self.b = P.building(self.state)
        self.basis = []            # (what, basis, source) shown in the strip
        self.notes: list[str] = []
        self.setup()
        self.k = SCALES.get(self.scale) or self.nts_k()

    title = property(lambda self: self.cfg.get("title") or self.auto_title())

    def nts_k(self):
        return 96

    def extent(self):
        u0, v0, u1, v1 = self.bounds
        l, b, r, t = self.margins
        return (u1 - u0) * PT / self.k + l + r, (v1 - v0) * PT / self.k + b + t

    def place(self, sheet: Sheet, x, y, n):
        """Put it with the lower left of its box at (x, y)."""
        l, b, _, _ = self.margins
        w, h = self.extent()
        self.s, self.n = sheet, n
        self.v = View(f"{sheet.number}-{n}", self.title, self.scale, self.k, self.bounds[0], self.bounds[1], x + l, y + b, (x, y, x + w, y + h), self.cfg["kind"])
        self.v.facts = {"state": self.state, "compare": self.cfg.get("compare"), **self.facts()}
        sheet.view(self.v)
        self.top = y + h
        with sheet.view(self.v):
            self.draw()
            self.caption(x + l, y + 3)

    def facts(self):
        return {}

    def caption(self, x, y):
        """Number, title, scale in words and as a bar: the bar survives a copier, the words don't."""
        s = self.s
        with _off_view(s):
            s.circle((x - 2, y + 24), 11, "tag")
            s.text((x - 2, y + 20.6), self.n, 10, "middle", bold=True)
            s.text((x + 16, y + 24), self.title.upper(), 11, bold=True, role="title")
            s.line((x + 16, y + 19), (x + 18 + max(width(self.title.upper(), 11, True), 120), y + 19), "rule")
            s.text((x + 16, y + 8.5), ("SCALE: " + self.scale) if self.scale in SCALES else "NOT TO SCALE", NOTE, role="scale", for_view=self.v.id)
            if self.scale in SCALES:
                self.scale_bar(x + 30 + max(width("SCALE: " + self.scale, NOTE), 90), y + 8)

    def scale_bar(self, x, y):
        unit = next(f for f in (1, 2, 4, 5, 10, 20, 40) if f * 12 * PT / self.k >= 17)
        q = unit * 12 * PT / self.k
        for i in range(4):
            self.s.rect(x + i * q, y, x + (i + 1) * q, y + 3.5, "tag-solid" if i % 2 == 0 else "tag", role="bar")
        for i in (0, 1, 2, 4):
            self.s.text((x + i * q, y - 8.5), f"{i * unit}'", NOTE, "middle", role="bar-label", for_view=self.v.id, bar=f"{i * unit * 12}", bar_x=f"{x + i * q:.2f}")

    def p(self, u, v):
        return self.v.p(u, v)

    # -------------------------------------------------- lines and cuts

    def lines(self, rows, soften=False):
        """`soften`: beyond a cut, everything goes one pen lighter."""
        for w, e, a, b in rows:
            st = ("est" if w == "profile" else "est-fine") if e else ("beyond" if soften else w)
            self.s.line(self.p(*a), self.p(*b), st)

    def poche(self, cuts, compare=None):
        """Fill what the cut goes through. `compare`: the other state's cut. What only this one has is new
        (or, on a demolition sheet, to be removed)."""
        P = self.P
        kinds = defaultdict(list)
        for name, g in cuts.items():
            kinds[next((r for r in ("ground", "wall", "floor", "glass") if P.role(name, r)), "fine")].append((name, g))
        for _, g in kinds["ground"]:
            self.s.hatch(g, "earth", 7, 45, self.v)
        solid = [(n, g) for k in ("wall", "floor", "fine") for n, g in kinds[k]]
        other = unary_union([g for n, g in (compare or {}).items()]) if compare is not None else None
        for kind, fill, edge in (("fine", "poche-light", "cut-fine"), ("floor", "poche-light", "cut-fine"), ("wall", "poche", "cut")):
            if not kinds[kind]:
                continue
            here = closed(unary_union([g for _, g in kinds[kind]]), 0.05)
            est = unary_union([g for n, g in kinds[kind] if P.role(n, "estimated")] or [Polygon()])
            self.s.poly(here, fill, self.v)
            if kind == "wall" and other is not None and self.new_style == "new":
                fresh = opened(here.difference(other.buffer(0.3)), 1.0)
                self.s.poly(fresh, "poche-new", self.v)
            self.s.poly(here.difference(est.buffer(0.05)) if not est.is_empty else here, edge, self.v)
            self.s.poly(est, "est", self.v)
        for _, g in kinds["glass"]:
            self.s.poly(g, "cut-fine", self.v)
        return unary_union([g for _, g in solid + kinds["glass"] + kinds["ground"]] or [Polygon()])

    new_style = "new"

    # -------------------------------------------------- dimensions

    def dim(self, a, b, along, off, basis="measured", tol=0.0, row=0, mask=False):
        """One dimension of a chain. `a` and `b` are the real points it measures between, `along` the paper
        direction, `off` the paper offset of the line from the drawing's edge (already absolute)."""
        s = self.s
        horizontal_ = along == "u"
        value = abs((b[0] - a[0]) if horizontal_ else (b[1] - a[1]))
        pa, pb = self.p(*a), self.p(*b)
        A, B = ((pa[0], off), (pb[0], off)) if horizontal_ else ((off, pa[1]), (off, pb[1]))
        if (A > B):
            A, B, a, b = B, A, b, a
        s.line(A, B, "dim", role="dim", value=f"{value:.4f}", wa=f"{a[0]:.3f} {a[1]:.3f}", wb=f"{b[0]:.3f} {b[1]:.3f}", along=along, basis=basis, for_view=self.v.id)
        for q in (A, B):
            s.line((q[0] - 2.6, q[1] - 2.6), (q[0] + 2.6, q[1] + 2.6), "dim-tick")
        t = size(value, basis, tol)
        est = estimated(basis)
        mid = ((A[0] + B[0]) / 2, (A[1] + B[1]) / 2)
        room = math.dist(A, B) - 5
        lift = 3.0 + row * 9.5
        at = (mid[0], mid[1] + lift) if horizontal_ else (mid[0] - lift, mid[1])
        s.text(at, t, DIM, "middle", 0 if horizontal_ else 90, italic=est, color=EST if est else INK, mask=mask, role="dim-text", value=f"{value:.4f}", basis=basis, tol=tol, for_view=self.v.id)
        return width(t, DIM, italic=est) <= room

    def fits(self, value, basis, tol):
        return width(size(value, basis, tol), DIM, italic=estimated(basis)) + 2 <= value * PT / self.k

    def spans(self, stops, i):
        """(value, basis, tol) between neighbours, as the chain will print them."""
        q = tidy(stops, i)
        return [(abs(b[0][i] - a[0][i]), worst(a[1], b[1]), max(a[2], b[2])) for a, b in zip(q, q[1:])]

    def chain(self, stops, along, off, ext_from):
        """A row of dimensions. `stops`: (real point, basis, tol), in order. Figures that don't fit between
        their ticks step out a row in turn; extension lines start clear of the drawing."""
        i = 0 if along == "u" else 1
        keep = tidy(stops, i)
        side = 1 if off > ext_from else -1
        for q, *_ in keep:
            c = self.p(*q)
            if along == "u":
                self.s.line((c[0], ext_from + side * 3), (c[0], off + side * 3), "dim", role="ext")
            else:
                self.s.line((ext_from + side * 3, c[1]), (off + side * 3, c[1]), "dim", role="ext")
        row_used = 0
        for (a, ba, ta), (b, bb, tb) in zip(keep, keep[1:]):
            basis, tol = worst(ba, bb), max(ta, tb)
            value = abs(b[i] - a[i])
            row_used = 0 if self.fits(value, basis, tol) else (1 if row_used != 1 else 2)
            self.dim(a, b, along, off, basis, tol, row_used)
        return keep

    # -------------------------------------------------- marks

    def bubble(self, c, top, bottom=None, r=MARK, style="tag"):
        self.s.circle(c, r, style)
        if bottom:
            self.s.line((c[0] - r, c[1]), (c[0] + r, c[1]), "tag")
            self.s.text((c[0], c[1] + 2.0), top, NOTE, "middle", bold=True)
            self.s.text((c[0], c[1] - 7.6), bottom, 8, "middle", role="ref")
        else:
            self.s.text((c[0], c[1] - 2.9), top, NOTE, "middle", bold=True)

    def tag(self, c, o, kind=None, state=""):
        """A door is a circle, a window a hexagon; what is not there yet has a second line round it."""
        t = o.tag
        r = max(8.2, width(t, NOTE, True) / 2 + 3)
        new = "existing" not in o.raw.get("eras", ["existing"]) and o.raw.get("eras")
        if new and "A double ring round a tag is new work." not in self.notes:
            self.notes.append("A double ring round a tag is new work.")
        for q in ((r + 2.4, r) if new else (r,)):
            if o.type == "window":
                self.s.path([(c[0] + q * 1.12 * math.cos(math.radians(a)), c[1] + q * math.sin(math.radians(a))) for a in range(0, 360, 60)], "tag", close=True)
            else:
                self.s.circle(c, q, "tag")
        self.s.text((c[0], c[1] - 2.9), t, NOTE, "middle", bold=True, role="opening-tag", opening=o.id)

    def callouts(self):
        """Hand-placed notes from the sheets file: text at a real point, a leader to another."""
        for n in self.cfg.get("notes_at", []):
            at, to = (self.p(*self.pt(q)) for q in (n["at"], n["to"]))
            rows = wrap(n["text"], NOTE, n.get("wide", 120))
            left = to[0] < at[0]
            y = at[1]
            for r in rows:
                self.s.text((at[0], y), r, NOTE, "start" if left else "end")
                y -= 10
            x = at[0] - 3 if left else at[0] + 3
            self.s.line((x, at[1] + 2.5), to, "leader", role="leader")
            self.s.circle(to, 1.3, "tag-solid")

    def pt(self, q):
        from_feet = lambda v: v if isinstance(v, (int, float)) else inches(v)
        return from_feet(q[0]), from_feet(q[1])

    def north(self, c, r=17):
        """The needle points at true north: up on the sheet is the model's +y, whose bearing the data gives."""
        b = self.b.bearing
        if b is None:
            self.s.text(c, "NORTH NOT RECORDED", NOTE, "middle")
            return
        t = math.radians(b)
        d = (-math.sin(t), math.cos(t))
        n = (-d[1], d[0])
        tip, tail = (c[0] + d[0] * r, c[1] + d[1] * r), (c[0] - d[0] * r, c[1] - d[1] * r)
        self.s.circle(c, r, "tag", role="north", bearing=b)
        self.s.line(tail, tip, "tag")
        w = r * 0.42
        base = (c[0] - d[0] * r * 0.1, c[1] - d[1] * r * 0.1)
        self.s.path([tip, (base[0] + n[0] * w, base[1] + n[1] * w), base], "tag-solid", close=True)
        self.s.path([tip, (base[0] - n[0] * w, base[1] - n[1] * w), base], "tag", close=True)
        q = (c[0] + d[0] * (r + 9), c[1] + d[1] * (r + 9))
        self.s.text((q[0], q[1] - 3.4), "N", 10, "middle", bold=True, role="north-letter")


def tidy(stops, i):
    """Chain stops in order, one per place: the surest of those that share it."""
    keep = []
    for st in sorted(stops, key=lambda q: q[0][i]):
        if keep and abs(st[0][i] - keep[-1][0][i]) < 0.75:
            if estimated(keep[-1][1]) and not estimated(st[1]):
                keep[-1] = st
            continue
        keep.append(st)
    return keep


class _off_view:
    def __init__(self, s):
        self.s = s

    def __enter__(self):
        self.was, self.s._view = self.s._view, None

    def __exit__(self, *e):
        self.s._view = self.was


def inches(v):
    m = re.fullmatch(r"""\s*(-)?\s*(?:(\d+(?:\.\d+)?)')?\s*-?\s*(?:(\d+(?:\.\d+)?)?\s*(\d+/\d+)?")?\s*""", str(v))
    if not m or not any(m.groups()[1:]):
        raise SystemExit(f"sheets: can't read a length from {v!r}")
    x = float(m[2] or 0) * 12 + float(m[3] or 0) + float(Fraction(m[4]) if m[4] else 0)
    return -x if m[1] else x


def taken_out(P, cuts, other, walls):
    """What one state's cut has and the other's doesn't: wall against wall, since a new frame standing where
    brick was doesn't mean the brick stays; and everything else against everything."""
    mine = [g for n, g in cuts.items() if P.role(n, "wall") == walls and not P.role(n, "ground")]
    still = [g for n, g in other.items() if P.role(n, "wall") or not walls]
    here = unary_union(mine or [Polygon()])
    left = opened(here.difference(unary_union(still or [Polygon()]).buffer(0.3)), 0.8)
    left = left.buffer(0.35, join_style=2).difference(closed(unary_union(still or [Polygon()]), 0.5)).intersection(closed(here, 0.5))
    return opened(left, 0.2).simplify(0.01)      # back to the true edge, without the slivers


def rect_of(o):
    t = o.t / 2
    return Polygon([o.at(0, t), o.at(1, t), o.at(1, -t), o.at(0, -t)])


def closed(g, r=0.1):
    """Two pieces that touch are one: no slit left between them."""
    return g.buffer(r, join_style=2).buffer(-r, join_style=2)


def opened(g, r):
    """Without the hairlines a difference leaves."""
    return g.buffer(-r / 2, join_style=2).buffer(r / 2, join_style=2)


# ---------------------------------------------------------------- plans

class Plan(Drawing):
    def auto_title(self):
        name = self.storey["name"] + " plan"
        return f"{self.P.states[self.state].get('name', self.state)} {name}".capitalize() if len(self.P.states) > 1 else name

    def setup(self):
        P, b = self.P, self.b
        self.storey = b.storeys[self.cfg["storey"]]
        self.z = self.storey["z"] + self.cfg.get("cut", self.storey.get("cut", 48))
        self.omit = [*P.mat.get("plan_omit", []), *P.mat.get("site", [])]
        self.look = lw.Look.plan(self.z, depth=self.z - self.storey["z"] + self.cfg.get("below", 12))
        self.foot, self.cuts, open_ = P.footprint(self.state, self.storey["id"], self.z)
        self.open = b.on(self.storey["id"], self.z)
        self.outdoor = [r for r in b.rooms if r["storey"] == self.storey["id"] and r.get("outdoor")]
        self.near = unary_union([self.foot, *[Polygon(r["poly"]) for r in self.outdoor],
                                 *[f for t in b.stairs for f in footprints(t) if self.storey["id"] in (t.get("to"), t.get("from"))]])
        self.bounds = self.near.bounds
        compare = self.cfg.get("compare")
        self.other = P.cut(compare, self.look, self.omit)[0] if compare else None
        self.sides = self.tiers()
        depth = lambda n: self.offsets(n)[-1] + (2 * MARK + 6 if n in self.marked() else 0)
        self.margins = (max(depth((-1, 0)), 62), depth((0, -1)) + 39, max(depth((1, 0)), 14), depth((0, 1)))
        if open_:
            self.notes.append("Open pieces in the model, drawn as lines: " + ", ".join(sorted({q.removesuffix(lw.GUESS) for q in open_})) + ".")

    def offsets(self, n):
        """How far out each chain on a side stands, then where the side ends. A chain with figures too wide for
        their gap sets them a row out, so the next one stands further off."""
        along, rows = self.sides[n]
        k = SCALES.get(self.scale)
        out, at = [], FIRST
        self.k = k
        for r in rows:
            out.append(at)
            at += TIER + (0 if all(self.fits(*q) for q in self.spans(r, 0 if along == "u" else 1)) else 9.5)
        return [*out, at if rows else 4.0]

    def marked(self):
        """The sides of the plan a section mark stands on."""
        out = set()
        for _, v in self.P.views_index:
            if v["kind"] == "section":
                (ax, ay), (bx, by) = self.P.section(v["cut"])[0]["line"]
                u = _unit((ax, ay), (bx, by))
                out |= {(round(u[0]), round(u[1])), (-round(u[0]), -round(u[1]))}
        return out

    def facts(self):
        return {"cut": self.z, "storey": self.storey["id"]}

    def draw(self):
        P, s = self.P, self.s
        with _off_view(s):
            self.north((self.v.box[0] + 24, self.v.box[1] + 62))
        m = P.model(self.state).only(hide=[*P.mat.get("context", []), *P.mat.get("ground", []), *P.mat.get("roof", []), *self.omit])
        rows, _, _ = lw.look(m, self.look, est=P.mat.get("estimated", []))
        cut = unary_union([g for g in self.cuts.values()])
        window = self.near.buffer(5, join_style=2)
        self.lines(clip_rows(lw.outside(rows, cut), window, whole=True), soften=True)
        self.overhead(box(*self.bounds))
        self.items()
        if self.other is not None and self.cfg.get("demolition"):
            self.new_style = "none"
        self.poche(self.cuts, self.other)
        if self.other is not None and self.cfg.get("demolition"):
            self.removed()
        self.swings()
        self.chains()
        self.tags()
        self.names()
        self.section_marks()
        self.callouts()

    def removed(self):
        gone = [taken_out(self.P, self.cuts, self.other, role) for role in (True, False)]
        near = [rect_of(o) for o in self.open if o.raw.get("eras") == [self.b.era]]
        for g in polygons(closed(unary_union([*gone, *near]), 1)):
            if g.area > 12:
                self.s.poly(g, "tag-mask", self.v)
                self.s.hatch(g, "gone-hatch", 4, 45, self.v)
                self.s.poly(g, "gone", self.v, role="gone")

    def overhead(self, window):
        """What is over the cut on this storey and sticks out past the walls: a porch roof, a bay."""
        P = self.P
        m = P.model(self.state).only(show=P.mat.get("roof", []))
        top = self.storey["z"] + self.cfg.get("overhead", (self.storey.get("ceiling") or 96) + 36)
        k = (m.tri[:, :, 2].min(1) > self.z) & (m.tri[:, :, 2].max(1) < top)
        if not k.any():
            return
        tris = [Polygon(t[:, :2]) for t in m.tri[k]]
        g = unary_union([t.buffer(0.05) for t in tris if t.area > 0.01]).simplify(0.3)
        for q in polygons(g):
            for ls in _lines(q.boundary.difference(self.foot.buffer(1)).intersection(window.buffer(30))):
                self.s.path([self.p(*c) for c in ls.coords], "overhead")

    def items(self):
        show = self.cfg.get("items", self.P.cfg.get("plan_items", []))
        for t in self.b.items:
            if t["type"] in show and t.get("storey", self.b.storey_at(0)) == self.storey["id"]:
                over = min(min(heights(q)) for q in t["shapes"]) >= self.z
                for g in polygons(unary_union([f.buffer(0.02) for f in footprints(t)])):
                    st = "overhead" if over else "est-fine" if estimated(t.get("basis", "unknown")) else "furniture"
                    self.s.poly(g.simplify(0.1), st, self.v)

    def swings(self):
        for o in self.open:
            d = o.raw["dir"]
            left = (-d[1], d[0])
            sw = o.raw.get("swing")
            if o.type == "door" and sw:
                into = left if sw["into"] == "left" else (-left[0], -left[1])
                est = estimated(sw.get("basis", o.basis))
                for hinge in (["start", "end"] if sw["hinge"] == "both" else [sw["hinge"]]):
                    r = o.width / (2 if sw["hinge"] == "both" else 1)
                    j = o.a if hinge == "start" else o.b
                    h = (j[0] + into[0] * o.t / 2, j[1] + into[1] * o.t / 2)
                    shut = d if hinge == "start" else (-d[0], -d[1])
                    tip = (h[0] + into[0] * r, h[1] + into[1] * r)
                    # the leaf stands open at 90 degrees, 1 3/4 in thick
                    q = [h, tip, (tip[0] + shut[0] * 1.75, tip[1] + shut[1] * 1.75), (h[0] + shut[0] * 1.75, h[1] + shut[1] * 1.75)]
                    self.s.path([self.p(*c) for c in q], "est" if est else "leaf", close=True)
                    a0, a1 = (math.degrees(math.atan2(w[1], w[0])) for w in (shut, into))
                    if (a1 - a0) % 360 > 180:
                        a0, a1 = a1, a0
                    self.s.arc(self.p(*h), r * PT / self.k, a0, a1, "est-fine" if est else "swing")
            elif o.type == "door" and o.works == "slide":
                a, b = self.p(*o.at(0.42, -o.t / 2 - 5)), self.p(*o.at(0.78, -o.t / 2 - 5))
                u = _unit(a, b)
                self.s.line(a, b, "swing")
                for t in (0.4, -0.4):
                    self.s.line(a, (a[0] + 5 * (u[0] * math.cos(t) - u[1] * math.sin(t)), a[1] + 5 * (u[0] * math.sin(t) + u[1] * math.cos(t))), "swing")
            elif o.type == "opening":
                for f in (o.t / 2, -o.t / 2):
                    self.s.line(self.p(*o.at(0, f)), self.p(*o.at(1, f)), "overhead")

    # ---- dimension chains

    def tiers(self):
        """Per side of the house: a chain of openings, one of corners, one overall; plus how far a porch stands out.
        {outward normal: (axis, [chains])}, worked out before anything is placed so the margins fit them."""
        ring = list(self.foot.simplify(0.1).exterior.coords)
        ccw = self.foot.exterior.is_ccw
        walls = [(w, LineString(w["line"])) for w in self.b.walls if w["z"][0] < self.z < w["z"][1]]

        def corner(pt):
            w = min(walls, key=lambda w: w[1].distance(Point(pt)))[0]
            return (tuple(pt), w.get("basis", "unknown"), w.get("tol", 0))
        done, out_ = set(), {}
        for n, along in (((0, -1), "u"), ((-1, 0), "v"), ((0, 1), "u"), ((1, 0), "v")):
            i = 0 if along == "u" else 1
            corners, jambs = [], []
            for a, b in zip(ring, ring[1:]):
                d = _unit(a, b)
                out = (d[1], -d[0]) if ccw else (-d[1], d[0])
                if out[0] * n[0] + out[1] * n[1] > 0.999 and math.dist(a, b) > 3:
                    corners += [corner(a), corner(b)]
            for o in self.open:
                if o.outside and o.n[0] * n[0] + o.n[1] * n[1] > 0.999:
                    jambs += [(o.at(f, o.t / 2), o.basis, o.raw.get("tol", 0)) for f in (0, 1)]
            if not corners:
                out_[n] = (along, [])
                continue
            for r in self.outdoor:      # a porch: how far it stands out from the wall
                xs = [q[i] for q in r["poly"]]
                lo, hi = min(c[0][i] for c in corners), max(c[0][i] for c in corners)
                for v in (v for v in (min(xs), max(xs)) if v < lo - 3 or v > hi + 3):
                    corners.append((next(tuple(c) for c in r["poly"] if c[i] == v), r.get("basis", "unknown"), r.get("tol", 0)))
            rows = [corners + jambs] if jambs else []
            if len(_dedupe([c[0][i] for c in corners])) > 2:
                rows.append(corners)
            ends = [min(corners, key=lambda c: c[0][i]), max(corners, key=lambda c: c[0][i])]
            sig = (along, round(ends[0][0][i]), round(ends[1][0][i]))
            if sig not in done:
                rows.append(ends)
            elif not jambs:
                rows = []
            done.add(sig)
            out_[n] = (along, rows)
        return out_

    def chains(self):
        x0, y0, x1, y1 = self.bounds
        self.reach = {}
        for n, (along, rows) in self.sides.items():
            step = n[0] or n[1]
            e = self.p(x0, y0 if step < 0 else y1)[1] if along == "u" else self.p(x0 if step < 0 else x1, y0)[0]
            *at, end = self.offsets(n)
            for t, off in zip(rows, at):
                self.chain(t, along, e + step * off, e)
            self.reach[n] = e + step * (end - TIER)

    def tags(self):
        for o in self.b.openings:
            if o not in self.open:
                continue
            # inside, clear of the dimensions; a door that swings in is tagged outside, clear of its leaf
            f = 1 if o.type == "door" and o.raw.get("swing") and o.outside else -1
            q, far = self.p(*o.at(0.5, f * o.t / 2)), 22 if o.works == "slide" else 13
            self.tag((q[0] + o.n[0] * far * f, q[1] + o.n[1] * far * f), o)

    def names(self):
        for r in self.b.rooms:
            if r["storey"] != self.storey["id"]:
                continue
            g = Polygon(r["poly"], r.get("holes", []))
            x0, y0, x1, y1 = g.bounds
            est = estimated(r.get("basis", "unknown")) or bool(r.get("open")) and not r.get("outdoor")
            basis = "estimated" if est else r.get("basis")
            rows = [(r["name"].upper(), NAME, True, INK)]
            if g.area / 144 >= 12:
                rows.append((f"{size(x1 - x0, basis, r.get('tol', 0))} x {size(y1 - y0, basis, r.get('tol', 0))}", DIM, False, EST if est else INK))
            rows.append((("±" if est else "") + f"{g.area / 144:.0f} SF", DIM, False, EST if est else INK))
            c = self.p(*((x0 + x1) / 2, (y0 + y1) / 2))
            dy = self.cfg.get("move", {}).get(r["id"], [0, 0])
            y = c[1] + 9 + dy[1]
            for i, (t, z, bold, col) in enumerate(rows):
                self.s.text((c[0] + dy[0], y), t, z, "middle", bold=bold, italic=est and i > 0, color=col, mask=True,
                            role=("room" if i == 0 else "room-size" if " x " in t else "room-area"), room=r["id"], basis=basis)
                y -= 11.5

    def section_marks(self):
        """Where each section in this set is cut: stubs at the two ends, a bubble naming the section and its sheet."""
        for sh, v in self.P.views_index:
            if v["kind"] != "section":
                continue
            c, d = self.P.section(v["cut"])
            (ax, ay), (bx, by) = c["line"]
            along = _unit((ax, ay), (bx, by))
            for end, sgn in (((ax, ay), -1), ((bx, by), 1)):
                u = (along[0] * sgn, along[1] * sgn)
                key = (round(u[0]), round(u[1]))
                e = self.p(*end)
                off = self.reach.get(key)
                if off is None:
                    continue
                r = MARK
                q = [e[0], e[1]]
                i = 0 if key[0] else 1
                step = key[0] or key[1]
                q[i] = off + step * 22
                self.s.line((q[0] - u[0] * 8, q[1] - u[1] * 8), (q[0], q[1]), "section-mark", role="section-mark", section=v["cut"], sheet=sh["number"])
                # the arrow is a solid triangle behind the bubble, on the side the section looks
                c0 = (q[0] + u[0] * r, q[1] + u[1] * r)
                n = (-d[1], d[0])
                self.s.path([(c0[0] + d[0] * r * 1.55, c0[1] + d[1] * r * 1.55), (c0[0] + n[0] * r, c0[1] + n[1] * r), (c0[0] - n[0] * r, c0[1] - n[1] * r)], "tag-solid", close=True)
                self.bubble(c0, v["cut"], sh["number"], r)


def _unit(a, b):
    L = math.dist(a, b) or 1
    return (b[0] - a[0]) / L, (b[1] - a[1]) / L


def _dedupe(v, tol=0.75):
    out = []
    for x in sorted(v):
        if not out or x - out[-1] > tol:
            out.append(x)
    return out


def _lines(g):
    if g.is_empty:
        return []
    if g.geom_type == "LineString":
        return [g] if g.length > 1 else []
    return [q for h in getattr(g, "geoms", []) for q in _lines(h)]


def clip_rows(rows, window, whole=False):
    """Lines inside `window`. `whole`: a line that runs out of it is left off, so nothing ends in a stub."""
    out = []
    for w, e, a, b in rows:
        ls = LineString([a, b])
        if whole and not window.covers(ls):
            continue
        for g in _lines(ls.intersection(window)):
            out.append((w, e, g.coords[0], g.coords[-1]))
    return out


# ---------------------------------------------------------------- upright drawings

class Upright(Drawing):
    """What elevations and sections share: levels at the left, heights at the right, brick, glass, ground."""
    margins = (118, 62, 74, 34)

    def name(self):
        return self.cfg.get("side") or self.cfg["cut"]

    def levels(self):
        rows = []
        for l in self.cfg.get("levels", self.P.cfg.get("levels", [])):
            z, basis = self.b.ref(l["of"])
            if not l.get("only") or self.name() in l["only"]:
                rows.append((z, l["name"], basis, l))
        return sorted(rows, key=lambda r: r[0])

    def draw_levels(self, reach=True):
        rows = self.levels()
        x0, x1 = self.v.box[0] + 2, self.p(self.bounds[0], 0)[0]
        ys, last = [], -1e9
        for z, *_ in rows:           # labels keep 10 points apart, and lean on a leader when they have to move
            y = max(self.p(0, z)[1], last + 10.5)
            ys.append(y)
            last = y
        for (z, name, basis, _), y in zip(rows, ys):
            est = estimated(basis)
            t = f"{name.upper()}  {height_text(z, basis)}"
            true = self.p(0, z)[1]
            self.s.text((x0, y - 2.8), t, NOTE, italic=est, color=EST if est else INK, role="level", z=f"{z:.3f}", basis=basis, for_view=self.v.id)
            a = x0 + width(t, NOTE, italic=est) + 3
            self.s.path([(a, y), (max(a + 4, x1 - 16), y), (x1 - 8, true)], "leader", role="leader")
            self.s.line((x1 - 8, true), (x1 - 1, true), "leader")
        off = self.p(self.bounds[2], 0)[0] + 24
        ext = self.p(self.bounds[2], 0)[0]
        main = [r for r in rows if r[3].get("chain", True)]
        if len(main) > 1:
            u = self.bounds[2]
            self.chain([((u, z), b, 0) for z, _, b, _ in main], "v", off, ext)
            if len(main) > 2:
                self.chain([((u, z), b, 0) for z, _, b, _ in (main[0], main[-1])], "v", off + TIER + 8, ext)

    def surface(self, regions):
        """Glass is tinted; brick and siding get their courses, at the size the material really has."""
        for name, g in regions.items():
            if self.P.role(name, "glass"):
                self.s.poly(g, "glass", self.v)
            for pat, step in self.P.cfg.get("patterns", {}).items():
                if lw.match(name, [pat]):
                    for q in polygons(g.buffer(-0.6)):
                        a, b, c, d = q.bounds
                        v = math.ceil(b / step) * step
                        while v < d:
                            for ls in _lines(q.intersection(LineString([(a - 1, v), (c + 1, v)]))):
                                self.s.line(self.p(*ls.coords[0]), self.p(*ls.coords[-1]), "pattern")
                            v += step

    def pattern_names(self):
        return [*self.P.mat.get("glass", []), *self.P.cfg.get("patterns", {})]


class Elevation(Upright):
    def auto_title(self):
        n = self.side["name"]
        return f"{self.P.states[self.state].get('name', self.state)} {n} elevation".capitalize() if self.cfg.get("name_state") else f"{n} elevation"

    def setup(self):
        P, b = self.P, self.b
        sides = {s["id"]: s for s in b.raw.get("sides", [])} or {
            "front": {"name": "Front", "look": [0, 1]}, "rear": {"name": "Rear", "look": [0, -1]},
            "west": {"name": "West side", "look": [1, 0]}, "east": {"name": "East side", "look": [-1, 0]}}
        self.side = sides[self.cfg["side"]]
        L = math.hypot(*self.side["look"])
        self.d = tuple(c / L for c in self.side["look"])
        self.look = lw.Look(*horizontal(self.d))
        self.m = P.model(self.state).only(hide=[*P.mat.get("context", []), *P.mat.get("ground", []), *P.mat.get("site", [])]).above(b.ref(P.cfg["grade"])[0])
        lo, hi = self.m.bounds()
        c = [(x * self.d[1] - y * self.d[0]) for x in (lo[0], hi[0]) for y in (lo[1], hi[1])]
        self.grade, self.grade_basis = b.ref(P.cfg["grade"])
        self.bounds = (min(c), self.grade - 14, max(c), hi[2])

    def facts(self):
        return {"look": list(self.d), "side": self.cfg["side"], **({"wall": self.cfg["wall"]} if self.cfg.get("wall") else {})}

    def draw(self):
        P = self.P
        rows, regions, seen = lw.look(self.m, self.look, regions=self.pattern_names(), est=P.mat.get("estimated", []))
        # does an estimated part show here? then the check wants it drawn as one
        shows = np.bincount(seen.plane_m[seen.id[seen.id >= 0]], minlength=len(self.m.names)) * seen.res ** 2      # square inches
        self.v.facts["est_seen"] = any(P.role(q, "estimated") and shows[i] > 60 for i, q in enumerate(self.m.names))
        self.surface(regions)
        keep = box(self.bounds[0] - 5, self.grade, self.bounds[2] + 5, self.bounds[3] + 5)
        self.lines(clip_rows(rows, keep))
        a, b = self.bounds[0] - 14, self.bounds[2] + 14
        g = Polygon([(a, self.grade), (b, self.grade), (b, self.grade - 9), (a, self.grade - 9)])
        self.s.hatch(g, "earth", 6, 45, self.v)
        self.s.line(self.p(a, self.grade), self.p(b, self.grade), "grade")
        if self.cfg.get("compare"):
            self.removed()
        for o in self.b.openings:
            if o.outside and o.n[0] * -self.d[0] + o.n[1] * -self.d[1] > 0.99:
                c = o.at(0.5, o.t / 2 - 5)
                u = c[0] * self.d[1] - c[1] * self.d[0]
                f = 0.27 if o.type == "window" else 0.5
                z = o.z[0] + f * o.height
                w = -(c[0] * self.d[0] + c[1] * self.d[1])      # toward the reader
                sid = seen.at(np.array([[u, z]]))
                if seen.depth(sid, np.array([[u, z]]))[0] > w + 14:
                    continue                                      # something stands in front of it
                self.tag(self.p(u, z), o)
        self.draw_levels()
        self.callouts()

    def removed(self):
        """Existing against the other state, cut just inside the face of the wall the work is in."""
        P = self.P
        w = next(w for w in self.b.walls if w["id"] == self.cfg["wall"])
        (x0, y0), _ = w["line"]
        at = -(x0 * self.d[0] + y0 * self.d[1]) + w["t"] / 2 - 2
        look = lw.Look(*horizontal(self.d), at)
        gone = taken_out(P, P.cut(self.state, look)[0], P.cut(self.cfg["compare"], look)[0], True)
        holes = []
        for o in self.b.openings:
            if o.raw.get("eras") == [self.b.era] and o.raw.get("wall") == w["id"]:
                us = sorted((q[0] * self.d[1] - q[1] * self.d[0]) for q in (o.a, o.b))
                holes.append(box(us[0], o.z[0], us[1], o.z[1]))
        for g in polygons(closed(unary_union([gone, *holes]), 1)):
            if g.area > 40 and g.bounds[3] > self.grade:
                self.s.hatch(g, "gone-hatch", 5, 45, self.v)
                self.s.poly(g, "gone", self.v, role="gone")
                # what to cut: the full width, and up to where that width stops
                u0, z0, u1, _ = g.bounds
                zs = sorted({round(q[1], 3) for q in g.exterior.coords})
                top = max(b for a, b in zip(zs, zs[1:]) if (lambda c: c.bounds[2] - c.bounds[0] > u1 - u0 - 1)(g.intersection(box(u0, a + 0.01, u1, b - 0.01))))
                basis = worst(w.get("basis", "unknown"), *[o.basis for o in P.building(self.cfg["compare"]).openings if o.raw.get("wall") == w["id"] and o.raw.get("eras")])
                self.dim((u0, z0), (u1, z0), "u", self.p(0, z0)[1] + 7, basis, mask=True)
                self.dim((u0, z0), (u0, top), "v", self.p(u0, 0)[0] - 7, basis, mask=True)


class Section(Upright):
    def auto_title(self):
        return f"Section {self.cfg['cut']}: {self.c['name']}"

    def setup(self):
        P, b = self.P, self.b
        self.c, self.d = P.section(self.cfg["cut"])
        (x0, y0), (x1, y1) = self.c["line"]
        at = -(x0 * self.d[0] + y0 * self.d[1])
        self.look = lw.Look(*horizontal(self.d), at)
        self.cuts, open_ = P.cut(self.state, self.look)
        self.grade, _ = b.ref(P.cfg["grade"])
        us = sorted((x * self.d[1] - y * self.d[0]) for x, y in self.c["line"])
        body = unary_union([g for n, g in self.cuts.items() if not P.role(n, "ground") and not P.role(n, "site")]).intersection(box(us[0], -1e5, us[1], 1e5))
        self.window = box(us[0], self.grade - 26, us[1], body.bounds[3] + 40)
        self.bounds = (us[0], self.grade - 26, us[1], body.bounds[3] + self.cfg.get("above", 14))
        if open_:
            self.notes.append("Open pieces in the model, drawn as lines: " + ", ".join(sorted({q.removesuffix(lw.GUESS) for q in open_})) + ".")

    def facts(self):
        return {"look": list(self.d), "at": self.look.at, "cut": self.cfg["cut"]}

    def draw(self):
        P = self.P
        m = P.model(self.state).only(hide=[*P.mat.get("context", []), *P.mat.get("ground", []), *P.mat.get("site", [])]).above(self.grade)
        rows, regions, _ = lw.look(m, self.look, regions=self.pattern_names()[:len(P.mat.get("glass", []))], est=P.mat.get("estimated", []))
        self.cuts = {k: q for k, g in self.cuts.items() if not (q := g.intersection(self.window)).is_empty}
        cut = unary_union(list(self.cuts.values()))
        above = box(self.window.bounds[0], self.grade, self.window.bounds[2], self.window.bounds[3])
        self.surface({n: g.difference(cut).intersection(above) for n, g in regions.items()})
        self.lines(clip_rows(lw.outside(rows, cut), above), soften=True)
        compare = self.cfg.get("compare")
        self.poche(self.cuts, P.cut(compare, self.look)[0] if compare else None)
        ground = unary_union([g for n, g in self.cuts.items() if P.role(n, "ground")] or [Polygon()])
        if not ground.is_empty:
            top = ground.bounds[3]
            for ls in _lines(ground.boundary.intersection(box(self.window.bounds[0] + 0.1, top - 0.5, self.window.bounds[2] - 0.1, top + 0.5))):
                self.s.path([self.p(*c) for c in ls.coords], "grade")
        self.rooms(cut)
        self.draw_levels()
        self.callouts()

    def rooms(self, cut):
        (x0, y0), (x1, y1) = self.c["line"]
        L = LineString([(x0, y0), (x1, y1)])
        for r in self.b.rooms:
            hit = L.intersection(Polygon(r["poly"]))
            if hit.is_empty or hit.length < 20:
                continue
            us = sorted((x * self.d[1] - y * self.d[0]) for x, y in hit.coords)
            st = self.b.storeys[r["storey"]]
            f = r.get("floor", st["z"])
            c = r.get("ceiling", st.get("ceiling"))
            est = estimated(r.get("basis_of", {}).get("ceiling", r.get("basis", "unknown")))
            dx, dy = self.cfg.get("move", {}).get(r["id"], [0, 0])
            q = self.p((us[0] + us[1]) / 2, f) 
            q = (q[0] + dx, q[1] + 19 + dy)       # low, under the sills
            self.s.text(q, r["name"].upper(), NAME, "middle", bold=True, mask=True, role="room", room=r["id"])
            if c:
                self.s.text((q[0], q[1] - 11.5), f"CLG {size(c, 'estimated' if est else 'measured')}", NOTE, "middle", italic=est, color=EST if est else INK, mask=True, role="ceiling", room=r["id"], basis="estimated" if est else "measured", value=f"{c}")


# ---------------------------------------------------------------- roof, site, view from the corner

class Roof(Drawing):
    margins = (74, 92, 60, 40)

    def auto_title(self):
        return "Roof plan"

    def setup(self):
        P = self.P
        self.m = P.model(self.state).only(hide=[*P.mat.get("context", []), *P.mat.get("ground", []), *P.mat.get("site", [])]).above(self.b.ref(P.cfg["grade"])[0]).bigger(300, P.mat["roof"])
        roof = self.m.only(show=P.mat["roof"])
        self.look = lw.Look((1, 0, 0), (0, 1, 0), (0, 0, 1))
        (x0, y0, _), (x1, y1, _) = roof.bounds()
        self.bounds = (float(x0), float(y0), float(x1), float(y1))

    def draw(self):
        P, s = self.P, self.s
        with _off_view(s):
            self.north((self.v.box[0] + 24, self.v.box[1] + 64))
        rows, _, seen = lw.look(self.m, self.look, est=P.mat.get("estimated", []))
        self.lines(clip_rows(rows, box(*self.bounds).buffer(0.4), whole=True))
        faces = defaultdict(list)      # the roof's planes, by which way they lean
        for sid in np.unique(seen.id[seen.id >= 0]):
            name = self.m.names[seen.plane_m[sid]]
            n = seen.plane_n[sid]
            if P.role(name, "roof") and n[2] > 0.3:
                faces[(name, *np.round(n, 2), round(float(seen.plane_o[sid])) if n[2] > 0.999 else 0)].append(sid)
        for (name, *_), sids in faces.items():
            n = seen.plane_n[sids[0]]
            g = seen.region(np.isin(seen.id, sids)).buffer(1.5).buffer(-1.5)
            for q in polygons(g):
                x0, y0, x1, y1 = q.bounds
                if q.area < 144 * 20 or min(x1 - x0, y1 - y0) < 30:
                    continue
                fall = 12 * math.hypot(n[0], n[1]) / n[2]
                est = P.role(name, "estimated")
                c = self.p((x0 + x1) / 2, (y0 + y1) / 2)
                if fall >= 0.1:
                    c = (c[0] - 18, c[1])
                basis = "estimated" if est else "measured"
                if fall < 0.1:
                    s.text((c[0], c[1]), "FLAT IN THE MODEL", NOTE, "middle", bold=True)
                    s.text((c[0], c[1] - 11), "fall and drains not recorded", NOTE, "middle", italic=True)
                else:
                    d = (n[0] / math.hypot(n[0], n[1]), n[1] / math.hypot(n[0], n[1]))
                    t = ("±" if est else "") + f"{fall:.1f}".rstrip("0").rstrip(".") + " IN 12"
                    s.text((c[0], c[1] - 3), t, NOTE, "middle", bold=True, italic=est, color=EST if est else INK, mask=True, role="slope", basis=basis, value=f"{fall:.3f}")
                    a = (c[0] + width(t, NOTE, True) / 2 + 12 - d[0] * 11, c[1] - d[1] * 11)
                    b = (a[0] + d[0] * 22, a[1] + d[1] * 22)
                    s.line(a, b, "leader")
                    for k in (2.65, -2.65):
                        s.line(b, (b[0] + 5 * (d[0] * math.cos(k) - d[1] * math.sin(k)), b[1] + 5 * (d[0] * math.sin(k) + d[1] * math.cos(k))), "leader")
        x0, y0, x1, y1 = self.bounds
        basis = lambda axis, v: "estimated" if any(P.role(n, "estimated") for n in self._who(axis, v)) else "measured"
        e = self.p(x0, y0)
        self.chain([((x0, y0), "measured", 0), ((x1, y0), "measured", 0)], "u", e[1] - 24, e[1])
        ys = _dedupe([v for n in P.mat["roof"] for v in self._edges(n)])
        self.chain([((x0, y), basis(1, y), 0) for y in ys], "v", e[0] - 24, e[0])
        self.callouts()

    def _edges(self, pat):
        out = []
        for i, n in enumerate(self.m.names):
            if lw.match(n, [pat]):
                k = self.m.mat == i
                for part in np.unique(self.m.part[k]):
                    q = self.m.tri[k & (self.m.part == part)].reshape(-1, 3)
                    if np.ptp(q[:, 1]) > 40:
                        out += [float(q[:, 1].min()), float(q[:, 1].max())]
        return out

    def _who(self, axis, v):
        near = np.abs(self.m.tri[:, :, axis] - v).min(1) < 0.3
        return {self.m.names[i] for i in np.unique(self.m.mat[near]) if self.P.role(self.m.names[i], "roof")}


class Site(Drawing):
    margins = (84, 96, 84, 40)

    def auto_title(self):
        return "Site plan"

    def setup(self):
        P, b = self.P, self.b
        self.lot = P.lot()
        first = next(iter(b.storeys.values()))
        self.foot = P.footprint(self.state, first["id"], first["z"] + first.get("cut", 48))[0]
        lot = self.lot["poly"].bounds if self.lot else self.foot.bounds
        pad = [inches(q) if isinstance(q, str) else q for q in self.cfg.get("around", [96, 240, 96, 24])]   # past the lot: left, bottom, right, top
        self.bounds = (lot[0] - pad[0], lot[1] - pad[1], lot[2] + pad[2], lot[3] + pad[3])

    def draw(self):
        s, b = self.s, self.b
        frame = box(*self.bounds)
        with _off_view(s):
            self.north((self.v.box[2] - 34, self.top - 40), 20)
        def shape(types):
            return unary_union([f.buffer(0.05) for t in b.items if t["type"] in types for f in footprints(t)] or [Polygon()]).intersection(frame)
        s.poly(shape(("neighbour",)).simplify(0.2), "context", self.v)
        for t in b.items:
            if t["type"] in ("paving", "step", "deck"):
                for g in polygons(unary_union([f.buffer(0.05) for f in footprints(t)]).intersection(frame)):
                    s.poly(g.simplify(0.2), "est-fine" if estimated(t.get("basis", "unknown")) else "fine", self.v)
        for t in b.stairs:
            for g in footprints(t):
                s.poly(g, "est-fine" if estimated(t.get("basis", "unknown")) else "fine", self.v)
        fence = shape(("fence",)).buffer(1.2).buffer(-1.2)
        if self.lot:                 # a fence along the lot line is that line on this sheet
            fence = fence.difference(self.lot["poly"].boundary.buffer(9))
        s.poly(fence.simplify(0.2), "est-fine", self.v)
        s.poly(self.foot, "tag-mask", self.v)
        s.hatch(self.foot, "earth", 5, 45, self.v)
        s.poly(self.foot, "cut", self.v)
        c = self.p((self.foot.bounds[0] + self.foot.bounds[2]) / 2, self.foot.bounds[1] + 0.3 * (self.foot.bounds[3] - self.foot.bounds[1]))
        for i, t in enumerate([*wrap(self.cfg.get("house", "HOUSE").upper(), NOTE, 80, True), f"{self.foot.area / 144:.0f} SF FOOTPRINT"]):
            s.text((c[0], c[1] - i * 11), t, NOTE, "middle", bold=i == 0, mask=True)
        if self.lot:
            self.lot_lines()
        for lab in self.cfg.get("labels", []):
            z = self.p(*self.pt(lab["at"]))
            s.text(z, lab["text"].upper(), NOTE, "middle", lab.get("rot", 0), color="#50565a", mask=True)
        self.elevation_marks()
        self.callouts()

    def lot_lines(self):
        s, lot = self.s, self.lot
        surveyed = bool(lot.get("survey")) and not estimated(lot["basis"])
        s.poly(lot["poly"], "lot-survey" if surveyed else "lot", self.v, role="lot")
        x0, y0, x1, y1 = lot["poly"].bounds
        words = f"LOT LINE PER {lot['survey']}".upper() if surveyed else "LOT LINE, ESTIMATED: NOT A SURVEY"
        q = self.p(x1, (y0 + y1) / 2)
        s.text((q[0] + 9, self.p(0, y0 + 0.80 * (y1 - y0))[1]), words, NOTE, "middle", -90, color=INK if surveyed else EST, role="lot-label")
        f = self.foot.bounds
        lb = lot["basis"]
        out = [r for r in self.b.rooms if r.get("outdoor")]
        ys = [((x0, y0), lb, 0), ((f[0], f[1]), "measured", 0), ((f[0], f[3]), "measured", 0), ((x0, y1), lb, 0)]
        ys += [((min(p[0] for p in r["poly"]), min(p[1] for p in r["poly"])), r.get("basis", "unknown"), 0) for r in out]
        e = self.p(self.bounds[0], y0)
        self.chain(ys, "v", e[0] - 22, e[0])
        self.chain([((x0, y0), lb, 0), ((x0, y1), lb, 0)], "v", e[0] - 52, e[0])
        g = self.p(x0, self.bounds[1])[1]
        self.chain([((x0, y0), lb, 0), ((x1, y0), lb, 0)], "u", g - 20, g)
        s.text((self.p((x0 + x1) / 2, 0)[0], g - 38), ("±" if estimated(lb) else "") + f"{lot['poly'].area / 144:,.0f} SF LOT", NOTE, "middle", italic=estimated(lb), color=EST if estimated(lb) else INK, role="lot-area", basis=lb)

    def elevation_marks(self):
        """Which way each elevation in the set looks, and its sheet."""
        f = self.foot.bounds
        cx, cy = (f[0] + f[2]) / 2, (f[1] + f[3]) / 2
        done = set()
        for sh, v in self.P.views_index:
            if v["kind"] != "elevation" or sh["kind"] != "elevation" or v["side"] in done:
                continue
            done.add(v["side"])
            side = next(x for x in self.b.raw["sides"] if x["id"] == v["side"])
            d = side["look"]
            n = [w for r in sh["rows"] for w in r].index(v) + 1
            q = self.p(cx - d[0] * ((f[2] - f[0]) / 2), cy - d[1] * ((f[3] - f[1]) / 2)) if d[0] else self.p(cx + self.cfg.get("mark_x", 0), f[1] if d[1] > 0 else f[3])
            far = self.cfg.get("mark_off", {}).get(v["side"], 34)
            c = (q[0] - d[0] * far, q[1] - d[1] * far)
            r = MARK
            t = (-d[1], d[0])
            self.s.path([(c[0] + d[0] * r * 1.55, c[1] + d[1] * r * 1.55), (c[0] + t[0] * r, c[1] + t[1] * r), (c[0] - t[0] * r, c[1] - t[1] * r)], "tag-solid", close=True)
            self.bubble(c, str(n), sh["number"], r)


class Corner(Drawing):
    """The whole house from a corner, hidden lines removed: so a stranger knows what the plans are of."""
    margins = (10, 46, 10, 10)

    def auto_title(self):
        return "From the " + self.cfg.get("from", "front left corner")

    def setup(self):
        P = self.P
        self.scale = "not to scale"
        a, e = math.radians(self.cfg.get("turn", 35)), math.radians(self.cfg.get("tilt", 28))
        toward = (-math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e))
        right = (math.cos(a), -math.sin(a), 0.0)
        up = tuple(np.cross(toward, right))
        self.look = lw.Look(right, up, toward)
        self.m = P.model(self.state).only(hide=[*P.mat.get("context", []), *P.mat.get("ground", []), *P.mat.get("site", [])]).above(self.b.ref(P.cfg["grade"])[0])
        q = self.m.tri.reshape(-1, 3) @ self.look.matrix().T
        self.bounds = (*q[:, :2].min(0), *q[:, :2].max(0))

    def nts_k(self):
        w, h = self.cfg.get("fit", [6.0, 6.0])
        return max((self.bounds[2] - self.bounds[0]) / w, (self.bounds[3] - self.bounds[1]) / h)

    def draw(self):
        rows, regions, _ = lw.look(self.m, self.look, regions=self.P.mat.get("glass", []), res=0.25)
        for g in regions.values():
            self.s.poly(g, "glass", self.v)
        self.lines(rows)


KINDS = {"plan": Plan, "elevation": Elevation, "section": Section, "roof": Roof, "site": Site, "corner": Corner}


# ---------------------------------------------------------------- tables

def table(s: Sheet, x, y, head, rows, cols, title=None, size_=NOTE):
    """Ruled table from the top down. A cell is text, or (text, estimated?). Returns the y under it."""
    if title:
        s.text((x, y), title.upper(), 10.5, bold=True)
        y -= 15
    W = sum(cols)
    s.line((x, y + size_ * 1.25), (x + W, y + size_ * 1.25), "rule")
    def row(cells, y, bold=False):
        wrapped = []
        for c, w in zip(cells, cols):
            t, est = c if isinstance(c, tuple) else (c, False)
            wrapped.append((wrap(t, size_, w - 6, bold, est) or [""], est))
        n = max(len(w[0]) for w in wrapped)
        cx = x
        for (lines, est), w in zip(wrapped, cols):
            for i, ln in enumerate(lines):
                s.text((cx + 2, y - i * size_ * 1.25), ln, size_, bold=bold, italic=est, color=EST if est else INK, role="cell")
            cx += w
        return y - n * size_ * 1.25 - 0.43 * size_
    y = row(head, y, True)
    s.line((x, y + 1.08 * size_), (x + W, y + 1.08 * size_), "rule")
    for r in rows:
        y = row(r, y - 1.5)
        s.line((x, y + size_), (x + W, y + size_), "rule-light")
    return y - 6


def came_from(basis, source):
    return basis if source in (None, "estimate") else f"{basis}, {source}"


def schedule(P: Project, s: Sheet, x, y, w):
    """Doors, windows and rooms, from the same data the plans are drawn from, every row with its source."""
    states = list(P.states)
    raw = P.building(P.default_state()).raw
    all_ = Building(P.data, None)
    order = {e["id"]: e["name"] for e in raw.get("eras", [])}
    first = states[0]

    def status(o):
        e = o.raw.get("eras")
        if not e or len(order) < 2:
            return "existing, stays"
        return "remove" if e == [P.states[first].get("era")] else "new"
    natural = lambda o: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", o.tag)]
    cols = [32, 118, 84, 62, 62, 62, 62, 96, 92, 86]
    scale = w / sum(cols)
    cols = [c * min(scale, 1.7) for c in cols]
    for kind, name in (("door", "Door schedule"), ("window", "Window schedule"), ("opening", "Cased openings")):
        rows = []
        for o in sorted((o for o in all_.openings if o.type == kind), key=natural):
            est, tol = estimated(o.basis), o.raw.get("tol", 0)
            f = all_.storeys[all_.storey_at(o.z[0])]
            q = lambda v: (size(v, o.basis, tol), est)
            pair = lambda k: f"{feet(o.raw[k][0])} x {feet(o.raw[k][1])}" if o.raw.get(k) else "not recorded"
            rows.append([o.tag, o.raw.get("name", o.type.capitalize()), f["name"], (o.works or "none").replace("-", " "), q(o.width), q(o.height), q(o.z[0] - f["z"]) if o.z[0] - f["z"] > 0.5 else "floor",
                         pair("unit"), status(o), came_from(o.basis, o.raw.get("source"))])
        if rows:
            y = table(s, x, y, ["TAG", "WHAT", "FLOOR", "WORKS", "OPENING W", "OPENING H", "SILL", "UNIT W x H", "STATUS", "SIZE FROM"], rows, cols, name, 9.5)
            y -= 16
    b = P.building(P.default_state())
    rows = []
    for r in b.rooms:
        g = Polygon(r["poly"], r.get("holes", []))
        x0, y0, x1, y1 = g.bounds
        est = estimated(r.get("basis", "unknown")) or bool(r.get("open")) and not r.get("outdoor")
        basis = "estimated" if est else r.get("basis")
        st = b.storeys[r["storey"]]
        c = r.get("ceiling", st.get("ceiling"))
        cest = estimated(r.get("basis", "unknown"))
        rows.append([r["name"], st["name"], "outdoor" if r.get("outdoor") else "room", (size(x1 - x0, basis, r.get("tol", 0)), est), (size(y1 - y0, basis, r.get("tol", 0)), est),
                     (size(c, "estimated" if cest else "measured"), cest) if c else "not recorded", (("±" if est else "") + f"{g.area / 144:.0f} SF", est),
                     "open edge, not a wall" if r.get("open") and not r.get("outdoor") else came_from(r.get("basis", "unknown"), r.get("source"))])
    return table(s, x, y, ["ROOM", "FLOOR", "KIND", "SIZE X", "SIZE Y", "CEILING", "AREA", "SIZE FROM"], rows, [cols[0] + cols[1], *cols[2:7], cols[7] + cols[8], cols[9]], "Room schedule", 9.5)


# ---------------------------------------------------------------- sheets

BY_OTHERS = [
    ("Surveyor", "Boundary survey, lot lines, setbacks and grades. The lot on the site plan is not one."),
    ("Structural engineer", "Lintels, beams, footings, loads, and anything a wall holds up. No member here is sized."),
    ("Architect or engineer", "Seals where the permit office asks for them, and responsibility for meeting the code."),
    ("On site, before drawing", "Soil and footings, framing hidden in floors and walls, what fire-rated walls are made of."),
    ("The city", "Zoning, flood and historic-district decisions, waivers, and the permit itself."),
]
SOURCE_WORDS = {"measured": "Measured", "stated": "Stated by a drawing, a maker or a person", "estimated": "Estimated", "unknown": "Not recorded"}


def strip(P, s: Sheet, cfg, drawings, meta, n, total):
    """The title strip: what this is, what it can't be used for, how sure it is, the key, the build."""
    x0, x1 = s.w - BORDER - STRIP, s.w - BORDER
    y0, y1 = BORDER, s.h - BORDER
    s.rect(x0, y0, x1, y1, "frame", role="border")
    s.rect(BORDER, BORDER, x1, y1, "frame", role="border")
    x, room, y = x0 + 11, STRIP - 22, y1 - 28
    pr = P.cfg["project"]
    s.text((x, y), pr["title"].upper(), 17 if width(pr["title"].upper(), 17, True) < room else 12, bold=True)
    y = s.para(x, y - 15, pr.get("subtitle", ""), room, 8.5) - 2
    for k in ("address",):
        if pr.get(k):
            y = s.para(x, y, pr[k], room) - 2
    y = s.para(x, y - 3, P.cfg.get("status", STATUS), room, bold=True) - 1
    def block(title, rows, y, numbered=False):
        if not rows:
            return y
        s.line((x0, y + 5), (x1, y + 5), "rule-light")
        s.text((x, y - 6), title.upper(), 9, bold=True)
        y -= 18
        for i, r in enumerate(rows, 1):
            if numbered or len(rows) > 1:
                s.text((x, y), f"{i}.", NOTE)
                y = s.para(x + 13, y, r, room - 13) - 2
            else:
                y = s.para(x, y, r, room) - 2
        return y - 3
    y = block("This sheet", [cfg["brief"]] if cfg.get("brief") else [], y)
    y = block("Notes", [*cfg.get("notes", []), *dict.fromkeys(q for d in drawings for q in d.notes)], y, True)
    y = block("How sure", [cfg["sure"]] if cfg.get("sure") else [], y)
    y = block("Open: settle before work starts", cfg.get("open", []), y, True)
    # from the bottom up: number, title, build, key
    b = y0 + 12
    s.text((x, b), s.number, 30, bold=True, role="sheet-number")
    s.text((x1 - 10, b), f"{n} of {total}", NOTE, "end")
    s.line((x0, b + 32), (x1, b + 32), "rule")
    rows = wrap(s.title.upper(), 11, room, True)
    for i, r in enumerate(reversed(rows)):
        s.text((x, b + 42 + i * 13), r, 11, bold=True)
    b += 42 + len(rows) * 13 + 2
    s.line((x0, b), (x1, b), "rule")
    scales = list(dict.fromkeys(d.scale for d in drawings))
    shown = list(dict.fromkeys(P.states[d.state].get("name", d.state) for d in drawings if d.cfg["kind"] != "corner"))
    facts = [("SHOWS", " / ".join(shown))] if shown and len(P.states) > 1 else []
    facts += [("DATE BUILT", meta["built"]), ("SOURCE", meta["source"][:12]), ("SHEET", f"{s.size_name}, {SIZES[s.size_name][0]:g} x {SIZES[s.size_name][1]:g} in"),
             ("SCALE", scales[0] if len(scales) == 1 else "as noted" if scales else "none")]
    for i, (k, v) in enumerate(reversed(facts)):
        s.text((x, b + 9 + i * 11.5), k, NOTE, bold=True)
        s.text((x + 66, b + 9 + i * 11.5), v, NOTE, role="fact", key=k)
    b += 9 + len(facts) * 11.5 + 2
    s.line((x0, b), (x1, b), "rule")
    keys = []
    seen = set()
    for name, st in STYLES.items():
        if name in s.used and st.key and st.key not in seen:
            seen.add(st.key)
            keys.append((name, st))
    if any(it.meta.get("basis") in ("estimated", "unknown") for it in s.items) and STYLES["est"].key not in seen:
        keys.append(("est", STYLES["est"]))
    for name, st in reversed(keys):
        lines = wrap(st.key, NOTE, room - 34)
        h = len(lines) * 9.6 + 2
        yy = b + 6 + h - 9
        if st.fill:
            s.rect(x, yy - 1, x + 24, yy + 6, name, role="key")
        else:
            s.line((x, yy + 2.6), (x + 24, yy + 2.6), name, role="key")
        for i, ln in enumerate(lines):
            s.text((x + 32, yy - i * 9.6), ln, NOTE, role="key-text", style_name=name)
        b += h + 1.5
    if keys:
        s.text((x, b + 10), "KEY", 9, bold=True)
        b += 22
    if y < b:
        raise SystemExit(f"sheet {s.number}: the notes need {b - y:.0f} points more than the title strip has. Shorten them, or use a bigger sheet")


def cover(P, s: Sheet, cfg, meta, sheets, picture=None):
    """Words down the left, the house on the right."""
    x, top, z = BORDER + 26, s.h - BORDER - 44, 9.0
    right = s.w - BORDER - STRIP - 26
    w = (right - x) * (0.55 if picture else 1) - 20
    pr = P.cfg["project"]
    put = lambda y, head, rows, cols, title: table(s, x, y, head, rows, [*cols, w - sum(cols)], title, z) - 10
    s.text((x, top), pr["title"].upper(), 28, bold=True)
    y = s.para(x, top - 22, pr.get("about", ""), w, 10) - 14

    def scales(c):
        v = [q.get("scale", c.get("scale", DEFAULT_SCALE)) for r in c.get("rows", []) for q in r if q["kind"] != "corner"]
        return " / ".join(dict.fromkeys(v)) or "none"
    y = put(y, ["SHEET", "TITLE", "SCALE", "SHOWS"], [[c["number"], c["title"], scales(c), c.get("brief", "")] for c in sheets], [48, 118, 76], "Drawings in this set")
    gone, new = P.building(P.default_state()).changes()
    # the same thing in both lists is changed, not removed and built
    stem = lambda t: re.sub(r"-existing$", "", t["id"])
    both = {stem(t) for t in gone} & {stem(t) for t in new}
    label = lambda t: t.get("name", t["id"]) + (f" ({t['tag']})" if t.get("tag") else "")
    scope = [("Remove", [label(t) for t in gone if stem(t) not in both]), ("Build new", [label(t) for t in new if stem(t) not in both]), ("Change", [label(t) for t in new if stem(t) in both])]
    if any(v for _, v in scope):
        y = put(y, ["WORK", "WHAT (the difference between the two states of the model)"], [[k, ", ".join(v)] for k, v in scope if v], [62], "Scope")
    y = put(y, ["HOW KNOWN", "FROM", "WHAT"], sources_table(P), [104, 104], "Where the numbers come from")
    y = put(y, ["WHO", "WHAT THIS SET DOES NOT HAVE"], [list(r) for r in [*BY_OTHERS, *P.cfg.get("by_others", [])]], [118], "Only others can supply")
    if P.cfg.get("omitted"):
        y = put(y, ["DRAWING", "WHY IT IS NOT HERE"], [[k, v] for k, v in P.cfg["omitted"].items()], [118], "Not in this set")
    if P.cfg.get("related"):
        y = put(y, ["SET", "WHERE"], [[r["title"], r["where"]] for r in P.cfg["related"]], [118], "Related drawings")
    if picture:
        pw, ph = picture.extent()
        picture.place(s, x + w + 20 + (right - x - w - 20 - pw) / 2, max(top + 24 - ph - 60, BORDER + 12), 1)
    return y


def sources_table(P):
    """Everything in the data by where its number came from."""
    raw = P.building(P.default_state()).raw
    rows = defaultdict(set)
    for key, word in (("walls", "walls"), ("openings", "openings"), ("rooms", "rooms"), ("stairs", "steps"), ("items", "other parts")):
        for t in raw.get(key, []):
            if key == "items" and t["type"] in ("neighbour", *P.cfg.get("skip_types", [])):
                continue
            rows[(t.get("basis", "unknown"), t.get("source") or "no source recorded", t.get("tol", 0))].add((word, t.get("name") or t.get("tag") or t["id"]))
    out = []
    for (basis, source, tol), things in sorted(rows.items(), key=lambda r: ["measured", "stated", "estimated", "unknown"].index(r[0][0])):
        names = sorted({n for _, n in things})
        out.append([(SOURCE_WORDS[basis], estimated(basis)), ("by eye or by convention" if source == "estimate" else source) + (f", good to ±{tol:g} in" if tol else ""), ", ".join(names[:9]) + (f" and {len(names) - 9} more" if len(names) > 9 else "")])
    return out


def build(P: Project, meta) -> list[Sheet]:
    """Every sheet in the file, in order."""
    out = []
    cfgs = P.cfg["sheets"]
    for n, cfg in enumerate(cfgs, 1):
        s = Sheet(cfg["number"], cfg["title"], cfg.get("size", P.size))
        s.facts = {"kind": cfg["kind"], "state": cfg.get("state", P.default_state())}
        drawings = [[KINDS[v["kind"]](P, cfg, v) for v in row] for row in cfg.get("rows", [])]
        area = (BORDER + 5, BORDER + 5, s.w - BORDER - STRIP - 5, s.h - BORDER - 5)
        if cfg["kind"] == "cover":
            y = cover(P, s, cfg, meta, cfgs, drawings[0][0] if drawings else None)
            if y < area[1]:
                raise SystemExit(f"sheet {s.number}: the cover runs {area[1] - y:.0f} points off the sheet")
        elif cfg["kind"] == "schedule":
            y = schedule(P, s, BORDER + 26, s.h - BORDER - 40, area[2] - area[0] - 28)
            if y < area[1]:
                raise SystemExit(f"sheet {s.number}: the schedules run {area[1] - y:.0f} points off the sheet: split it")
        else:
            lay_out(s, drawings, area)
        strip(P, s, cfg, [d for r in drawings for d in r], meta, n, len(cfgs))
        out.append(s)
    return out


def lay_out(s, rows, area):
    """Rows of drawings from the top, spare paper shared out evenly. A row's drawings stand on one line."""
    x0, y0, x1, y1 = area
    heights = [max(d.extent()[1] for d in r) for r in rows]
    spare = (y1 - y0) - sum(heights)
    if spare < 0:
        raise SystemExit(f"sheet {s.number}: the drawings are {-spare / PT:.1f} in too tall for {s.size_name}: drop a scale or use a bigger sheet")
    gap = spare / (len(rows) + 1)
    y, n = y1, 1
    for r, h in zip(rows, heights):
        wide = sum(d.extent()[0] for d in r)
        if wide > x1 - x0:
            raise SystemExit(f"sheet {s.number}: the drawings are {(wide - (x1 - x0)) / PT:.1f} in too wide for {s.size_name}: drop a scale or use a bigger sheet")
        y -= gap + h
        g = (x1 - x0 - wide) / (len(r) + 1)
        x = x0
        for d in r:
            x += g
            d.place(s, x, y, n)
            x += d.extent()[0]
            n += 1


__all__ = ["Project", "build", "feet", "size"]
