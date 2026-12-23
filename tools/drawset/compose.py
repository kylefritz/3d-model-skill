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
from .paper import EST, INK, PT, SCALES, SIZES, STYLES, Sheet, View, polygons, text_box, width, wrap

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


def grain(basis, tol=0.0):
    """How finely a size is printed, in parts of an inch: an estimate to the inch, a scan to the half inch, a tape
    or a maker's sheet to the sixteenth."""
    return 1 if estimated(basis) else 2 if tol >= 1 else 16


def size(x, basis="measured", tol=0.0):
    return ("±" if estimated(basis) else "") + feet(x, grain(basis, tol))


def whole(v):
    """To the nearest whole number, halves up, though a half may come out of the model a hair short of one."""
    return math.floor(v + 0.5 + 1e-3)


def adding_up(values, den):
    """The same sizes rounded to 1/den in, so that they add up to their rounded total. Rounded one by one, two
    piers of 28 7/8 and a door can come to an eighth more than the wall they stand in. The one that was rounded
    furthest gives way."""
    n = [whole(v * den) for v in values]
    left = whole(sum(values) * den) - sum(n)
    step = 1 if left > 0 else -1
    for i in sorted(range(len(n)), key=lambda i: step * (n[i] - values[i] * den))[:abs(left)]:
        n[i] += step
    return [q / den for q in n]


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
        self.mat["changed"] = ["*" + lw.ONLY]
        self.states = self.cfg["states"]
        self._model, self._building, self._cut = {}, {}, {}
        self.size = self.cfg.get("size", "ARCH C")
        self.views_index = [(s, v) for s in self.cfg["sheets"] for v in flat(s.get("rows", []))]

    def model(self, state, against=None) -> lw.Model:
        """A state's solids. `against`: another state; pieces that one doesn't have are marked (role `changed`)."""
        if (state, against) not in self._model:
            if against:
                self._model[state, against] = self.model(state).against(self.model(against), self.mat.get("wall", []), self.building(state).changing())
            else:
                m = lw.Model.load([self.root / g for g in self.states[state]["glbs"]], self.cfg.get("frame", "gltf-m"))
                self._model[state, None] = m.guessed(self.building(state).guesses())
        return self._model[state, against]

    def building(self, state) -> Building:
        if state not in self._building:
            self._building[state] = Building(self.data, self.states[state].get("era"))
        return self._building[state]

    def cut(self, state, look, omit=(), against=None):
        key = (state, against, look.right, look.at, tuple(omit))
        if key not in self._cut:
            m = self.model(state, against).only(hide=[*self.mat.get("context", []), *omit])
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
        self.compare, self.takes_out = cfg.get("compare"), bool(cfg.get("demolition"))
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
        self.v.facts = {"state": self.state, "compare": self.compare, "demolition": self.takes_out, **self.facts()}
        sheet.view(self.v)
        self.top = y + h
        with sheet.view(self.v):
            self.draw()
            self.finishes()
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
        """Fill what the cut goes through. `compare`: the other state's cut. What only this one has is new, unless
        the sheet is about what comes out; then it is hatched after (`gone`)."""
        P = self.P
        kinds = defaultdict(list)
        for name, g in cuts.items():
            kinds[next((r for r in ("ground", "wall", "floor", "glass") if P.role(name, r)), "fine")].append((name, g))
        for _, g in kinds["ground"]:
            self.s.hatch(g, "earth", 7, 45, self.v)
        solid = [(n, g) for k in ("wall", "floor", "fine") for n, g in kinds[k]]
        for kind, fill, edge in (("fine", "poche-light", "cut-fine"), ("floor", "poche-light", "cut-fine"), ("wall", "poche", "cut")):
            if not kinds[kind]:
                continue
            here = closed(unary_union([g for _, g in kinds[kind]]), 0.05)
            est = unary_union([g for n, g in kinds[kind] if P.role(n, "estimated")] or [Polygon()])
            fresh = Polygon()
            if compare is not None and not self.takes_out:
                fresh = unary_union([*[g for n, g in kinds[kind] if P.role(n, "changed")], *([swapped(P, cuts, compare)] if kind == "wall" else [])])
            self.s.poly(here, fill, self.v)
            self.s.poly(est, "poche-est", self.v)
            self.s.poly(fresh, "poche-new", self.v)
            self.s.poly(here.difference(est.buffer(0.05)) if not est.is_empty else here, edge, self.v)
            self.s.poly(est, "est", self.v)
        for _, g in kinds["glass"]:
            self.s.poly(g, "cut-fine", self.v)
        return unary_union([g for _, g in solid + kinds["glass"] + kinds["ground"]] or [Polygon()])

    def come_out(self, g, least=12):
        """Hatch what comes out, and outline it. Returns the pieces drawn."""
        out = [q for q in polygons(closed(g, 0.6)) if q.area > least]
        for q in out:
            self.s.hatch(q, "gone-hatch", 4.5, 45, self.v)
            self.s.poly(q, "gone", self.v, role="gone")
        return out

    # -------------------------------------------------- what things are made of

    def show_finishes(self, regions, where=None):
        """Keep what each material covers on this drawing, for `finishes`. `where`: only what lies in here."""
        self.covers = getattr(self, "covers", {})
        for name, g in regions.items():
            if where is not None:
                g = g.intersection(where)
            for i, f in enumerate(self.P.cfg.get("finishes", [])):
                if lw.match(name, f["of"]):
                    self.covers[i] = unary_union([self.covers.get(i, Polygon()), g])
                    break

    def finishes(self):
        """A numbered square on every material big enough to see; the title strip says what the numbers are. Set in
        the material where there is room, on a leader where there isn't."""
        self.named = []
        sheet_box = lambda it: Polygon(text_box(it.data["at"], it.data["s"], it.data["size"], it.data["anchor"], it.data["rot"], it.data["bold"], it.data["italic"], pad=1.5))
        busy = [sheet_box(it) for it in self.s.items if it.kind == "text" and it.view == self.v.id]
        busy += [Point(it.data["c"]).buffer(it.data["r"] + 2) for it in self.s.items if it.kind == "circle" and it.view == self.v.id]
        busy += [LineString(it.data["pts"]).buffer(1.5) for it in self.s.items if it.kind == "path" and it.view == self.v.id and it.style in ("dim", "leader")]
        busy = unary_union(busy or [Polygon()])
        own, k = box(*self.v.box).buffer(-10), PT / self.k
        for i, g in sorted(getattr(self, "covers", {}).items()):
            paper = [Polygon([self.p(*q) for q in h.exterior.coords], [[self.p(*q) for q in r.coords] for r in h.interiors]).buffer(0) for h in polygons(g) if h.area * k * k > (200 if h.buffer(-1.5 / k).is_empty else 40)]
            if not paper:
                continue
            label, r = str(i + 1), 6.2
            free = [h for q in paper for h in polygons(q.buffer(-r - 1.5).difference(busy.buffer(r + 1.5)))]
            if free:
                c = max(free, key=lambda h: h.area).representative_point()
                at = (c.x, c.y)
            else:
                big = max(paper, key=lambda h: h.area)
                to = big.representative_point()
                spots = []
                for far in range(16, 90, 6):
                    for a in range(0, 360, 15):
                        q = (to.x + far * math.cos(math.radians(a)), to.y + far * math.sin(math.radians(a)))
                        if own.contains(Point(q)) and not busy.intersects(LineString([(to.x, to.y), q]).buffer(0.8)) and not busy.intersects(Point(q).buffer(r + 1.5)):
                            spots.append((far, abs((a % 90) - 45), q))
                if not spots:
                    raise SystemExit(f"{self.v.id}: no room to name material {label} ({self.P.cfg['finishes'][i]['text']})")
                at = min(spots)[2]
                self.s.line(at, (to.x, to.y), "leader", role="leader")
                self.s.circle((to.x, to.y), 1.3, "tag-solid")
            self.s.rect(at[0] - r, at[1] - r, at[0] + r, at[1] + r, "tag")
            self.s.text((at[0], at[1] - 2.9), label, NOTE, "middle", role="finish", finish=label)
            busy = busy.union(Point(at).buffer(r + 3))
            self.named.append(i)

    # -------------------------------------------------- dimensions

    def dim(self, a, b, along, off, basis="measured", tol=0.0, row=0, mask=False, shown=None, chain=None):
        """One dimension of a chain. `a` and `b` are the real points it measures between, `along` the paper
        direction, `off` the paper offset of the line from the drawing's edge (already absolute). `shown`: the
        size to print when the chain it is in has to add up."""
        s = self.s
        horizontal_ = along == "u"
        value = abs((b[0] - a[0]) if horizontal_ else (b[1] - a[1]))
        pa, pb = self.p(*a), self.p(*b)
        A, B = ((pa[0], off), (pb[0], off)) if horizontal_ else ((off, pa[1]), (off, pb[1]))
        if (A > B):
            A, B, a, b = B, A, b, a
        s.line(A, B, "dim", role="dim", value=f"{value:.4f}", wa=f"{a[0]:.3f} {a[1]:.3f}", wb=f"{b[0]:.3f} {b[1]:.3f}", along=along, basis=basis, for_view=self.v.id, **({"chain": chain} if chain else {}))
        for q in (A, B):
            s.line((q[0] - 2.6, q[1] - 2.6), (q[0] + 2.6, q[1] + 2.6), "dim-tick")
        t = size(value if shown is None else shown, basis, tol)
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

    def chain(self, stops, along, off, ext_from, mask=False):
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
        row_used, id_ = 0, None
        rows = [(a, b, abs(b[i] - a[i]), worst(ba, bb), max(ta, tb)) for (a, ba, ta), (b, bb, tb) in zip(keep, keep[1:])]
        shown = [None] * len(rows)
        if len(rows) > 1 and len({grain(q[3], q[4]) for q in rows}) == 1:       # all as fine as each other: they add up
            shown, id_ = adding_up([q[2] for q in rows], grain(*rows[0][3:])), f"{self.v.id}.{along}{off:.0f}"
        for (a, b, value, basis, tol), say in zip(rows, shown):
            row_used = 0 if self.fits(value, basis, tol) else (1 if row_used != 1 else 2)
            self.dim(a, b, along, off, basis, tol, row_used, mask, say, id_)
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

    def arrow(self, c, d, r=MARK):
        """The solid point on a section or elevation mark, on the side it looks. Only what is outside the bubble is
        drawn, so no program can paint it over the words."""
        n = (-d[1], d[0])
        tri = Polygon([(c[0] + d[0] * r * 1.55, c[1] + d[1] * r * 1.55), (c[0] + n[0] * r, c[1] + n[1] * r), (c[0] - n[0] * r, c[1] - n[1] * r)])
        self.s.poly(tri.difference(Point(c).buffer(r, 24)), "tag-solid")

    def callouts(self):
        """Hand-placed notes from the sheets file: text at a point, a leader to another. A point is a pair of lengths
        in the drawing's own frame or, better, a place on a thing: {of: opening:rear-door, at: [0.5, 1.1]} is the middle
        of the door and a tenth of its height over its head."""
        for n in self.cfg.get("notes_at", []):
            at, to = (self.p(*self.pt(q)) for q in (n["at"], n["to"]))
            rows = wrap(n["text"], NOTE, n.get("wide", 120))
            left = to[0] < at[0]
            y = at[1]
            for r in rows:
                self.s.text((at[0], y), r, NOTE, "start" if left else "end", mask=True)
                y -= 10
            x = at[0] - 3 if left else at[0] + 3
            self.s.line((x, at[1] + 2.5), to, "leader", role="leader")
            self.s.circle(to, 1.3, "tag-solid")

    def pt(self, q):
        if isinstance(q, dict):
            u0, v0, u1, v1 = self.b.box_of(q["of"], getattr(self, "d", None))
            return u0 + q["at"][0] * (u1 - u0), v0 + q["at"][1] * (v1 - v0)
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


def left_over(here, still):
    """What `here` has and `still` doesn't, back to its true edge and without the slivers."""
    left = opened(here.difference(still.buffer(0.3)), 0.8)
    left = left.buffer(0.35, join_style=2).difference(closed(still, 0.5)).intersection(closed(here, 0.5))
    return opened(left, 0.2).simplify(0.01)


def swapped(P, cuts, other):
    """What one state's walls have and the other's don't, material by material: brick where the other state has a
    steel or concrete lintel comes out, though there is wall there in both."""
    def by_material(rows):
        out = defaultdict(list)
        for n, g in rows.items():
            if P.role(n, "wall"):
                out[lw.base(n)].append(g)
        return {n: unary_union(g) for n, g in out.items()}
    mine, theirs = by_material(cuts), by_material(other)
    return unary_union([left_over(g, theirs.get(n, Polygon())) for n, g in mine.items()] or [Polygon()])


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
        if self.compare:
            self.cuts = P.cut(self.state, self.look, self.omit, self.compare)[0]
        self.open = b.on(self.storey["id"], self.z)
        self.outdoor = [r for r in b.rooms if r["storey"] == self.storey["id"] and r.get("outdoor")]
        self.near = unary_union([self.foot, *[Polygon(r["poly"]) for r in self.outdoor],
                                 *[f for t in b.stairs for f in footprints(t) if self.storey["id"] in (t.get("to"), t.get("from"))]])
        self.bounds = self.near.bounds
        self.other = P.cut(self.compare, self.look, self.omit)[0] if self.compare else None
        self.sides = self.tiers()
        depth = lambda n: self.offsets(n)[-1] + (2 * MARK + 6 if n in self.marked() else 0)
        self.margins = (max(depth((-1, 0)), 62), depth((0, -1)) + 39, max(depth((1, 0)), 14), depth((0, 1)))
        if open_:
            self.notes.append("Open pieces in the model, drawn as lines: " + ", ".join(sorted({lw.base(q) for q in open_})) + ".")
        if no_stair(b):
            self.notes.append(no_stair(b))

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
        self.poche(self.cuts, self.other)
        if self.other is not None and self.takes_out:
            self.removed()
        self.swings()
        self.chains()
        self.tags()
        self.names()
        self.section_marks()
        self.callouts()

    def removed(self):
        gone = [swapped(self.P, self.cuts, self.other), *(g for n, g in self.cuts.items() if self.P.role(n, "changed"))]
        near = [rect_of(o) for o in self.open if o.raw.get("eras") == [self.b.era]]
        g = closed(unary_union([*gone, *near]), 1)
        self.s.poly(g, "tag-mask", self.v)
        self.come_out(g)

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
        done = set()
        for sh, v in self.P.views_index:
            if v["kind"] != "section" or v.get("crop") or v["cut"] in done:      # a crop is part of a section marked already
                continue
            done.add(v["cut"])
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
                c0 = (q[0] + u[0] * r, q[1] + u[1] * r)
                self.arrow(c0, d)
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

    def draw_levels(self, lines):
        """Heights at the left, sizes at the right, each carried across to where the building starts at that height."""
        lo, hi = self.bounds[1], self.bounds[3]
        rows = [r for r in self.levels() if lo <= r[0] <= hi + 1]
        x0, x1 = self.v.box[0] + 2, self.p(self.bounds[0], 0)[0]
        ys, last = [], -1e9
        for z, *_ in rows:           # labels keep 10 points apart, and lean on a leader when they have to move
            y = max(self.p(0, z)[1], last + 10.5)
            ys.append(y)
            last = y
        ends = {}
        for z, *_ in rows:
            us = [u for a, b in lines if min(a[1], b[1]) - 0.8 <= z <= max(a[1], b[1]) + 0.8 for u in (a[0], b[0])]
            ends[z] = (min(us), max(us)) if us else (self.bounds[0], self.bounds[2])
        for (z, name, basis, _), y in zip(rows, ys):
            est = estimated(basis)
            t = f"{name.upper()}  {height_text(z, basis)}"
            true = self.p(0, z)[1]
            self.s.text((x0, y - 2.8), t, NOTE, italic=est, color=EST if est else INK, role="level", z=f"{z:.3f}", basis=basis, for_view=self.v.id)
            a = x0 + width(t, NOTE, italic=est) + 3
            self.s.path([(a, y), (max(a + 4, x1 - 16), y), (x1 - 8, true)], "leader", role="leader")
            self.s.line((x1 - 8, true), (x1 - 1, true), "leader")
            if self.p(ends[z][0], 0)[0] - x1 > 6:
                self.s.line((x1, true), (self.p(ends[z][0], 0)[0] - 2, true), "level", role="level-line")
        off = self.p(self.bounds[2], 0)[0] + 24
        ext = self.p(self.bounds[2], 0)[0]
        main = [r for r in rows if r[3].get("chain", True)]
        if len(main) > 1:
            u = self.bounds[2]
            top = next((r for r in rows if r[3].get("overall")), main[-1])
            for z in {r[0] for r in (*main, top)}:
                if ext - self.p(ends[z][1], 0)[0] > 6:
                    self.s.line((self.p(ends[z][1], 0)[0] + 2, self.p(0, z)[1]), (ext + 3, self.p(0, z)[1]), "level", role="level-line")
            self.chain([((u, z), b, 0) for z, _, b, _ in main], "v", off, ext)
            if (len(main) > 2 or top is not main[-1]) and not self.cfg.get("crop"):
                self.chain([((u, z), b, 0) for z, _, b, _ in (main[0], top)], "v", off + TIER + 8, ext)

    def surface(self, regions):
        """New work is tinted, glass too; brick and siding get their courses, at the size the material really has."""
        if self.compare and not self.takes_out:
            for name, g in regions.items():
                if self.P.role(name, "changed") and not self.P.role(name, "glass"):
                    self.s.poly(g, "new-face", self.v, role="new")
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

    def wanted(self):
        """The materials whose outline the drawing needs: to tint, to pattern, to name, to mark as changed."""
        return [*self.P.mat.get("glass", []), *self.P.cfg.get("patterns", {}), *self.P.mat["changed"], *(q for f in self.P.cfg.get("finishes", []) for q in f["of"])]


class Elevation(Upright):
    def auto_title(self):
        n, to = self.side["name"], self.b.compass(self.side["look"])
        return f"{n} elevation" + (f" (faces {to[1]})" if to else "")

    def setup(self):
        P, b = self.P, self.b
        sides = {s["id"]: s for s in b.raw.get("sides", [])} or {
            "front": {"name": "Front", "look": [0, 1]}, "rear": {"name": "Rear", "look": [0, -1]},
            "west": {"name": "West side", "look": [1, 0]}, "east": {"name": "East side", "look": [-1, 0]}}
        self.side = sides[self.cfg["side"]]
        L = math.hypot(*self.side["look"])
        self.d = tuple(c / L for c in self.side["look"])
        self.look = lw.Look(*horizontal(self.d))
        self.m = P.model(self.state, self.compare).only(hide=[*P.mat.get("context", []), *P.mat.get("ground", []), *P.mat.get("site", [])]).above(b.ref(P.cfg["grade"])[0])
        if self.takes_out:
            l, m, rt, t = self.margins
            self.margins = (l, m + 26, rt, t)
        lo, hi = self.m.bounds()
        c = [(x * self.d[1] - y * self.d[0]) for x in (lo[0], hi[0]) for y in (lo[1], hi[1])]
        self.grade, self.grade_basis = b.ref(P.cfg["grade"])
        self.bounds = (min(c), self.grade - 14, max(c), hi[2])

    def facts(self):
        return {"look": list(self.d), "side": self.cfg["side"]}

    def draw(self):
        P = self.P
        rows, regions, seen = lw.look(self.m, self.look, regions=self.wanted(), est=P.mat.get("estimated", []))
        # does an estimated part show here? then the check wants it drawn as one
        shows = np.bincount(seen.plane_m[seen.id[seen.id >= 0]], minlength=len(self.m.names)) * seen.res ** 2      # square inches
        self.v.facts["est_seen"] = any(P.role(q, "estimated") and shows[i] > 60 for i, q in enumerate(self.m.names))
        if self.compare and not self.takes_out:       # brick and lintels: new where the wall was something else
            shows_ = unary_union([g for n, g in regions.items() if P.role(n, "wall")] or [Polygon()])
            for _, g in self.in_the_walls():
                self.s.poly(opened(g.intersection(shows_.buffer(0.3)), 0.5), "new-face", self.v, role="new")
        self.surface(regions)
        self.show_finishes(regions, box(self.bounds[0], self.grade + 1, self.bounds[2], self.bounds[3]))
        keep = box(self.bounds[0] - 5, self.grade, self.bounds[2] + 5, self.bounds[3] + 5)
        self.lines(clip_rows(rows, keep))
        a, b = self.bounds[0] - 14, self.bounds[2] + 14
        g = Polygon([(a, self.grade), (b, self.grade), (b, self.grade - 9), (a, self.grade - 9)])
        self.s.hatch(g, "earth", 6, 45, self.v)
        self.s.line(self.p(a, self.grade), self.p(b, self.grade), "grade")
        if self.takes_out:
            self.removed(regions)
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
        self.draw_levels([(a, b) for _, _, a, b in rows])
        self.callouts()

    def u_of(self, q):
        return q[0] * self.d[1] - q[1] * self.d[0]

    def in_the_walls(self):
        """(wall, what this state has in it and the other doesn't), for each wall that faces the reader, cut just
        inside its face."""
        P, out = self.P, []
        for w in self.b.walls:
            (x0, y0), (x1, y1) = w["line"]
            if not self.b.faces(w, self.d):
                continue
            look = lw.Look(*horizontal(self.d), -(x0 * self.d[0] + y0 * self.d[1]) + w["t"] / 2 - min(2, w["t"] / 2))
            us = sorted((self.u_of((x0, y0)), self.u_of((x1, y1))))
            g = swapped(P, P.cut(self.state, look)[0], P.cut(self.compare, look)[0]).intersection(box(us[0], self.grade, us[1], w["z"][1]))
            out.append((w, g))
        return out

    def removed(self, regions):
        """What comes off this side: in the walls, the openings that go, and every loose part the other state doesn't
        have. Then where to cut: along the wall from its two ends, and up from the floor."""
        P, new = self.P, P_openings(self.P, self.compare)
        parts = unary_union([g for n, g in regions.items() if P.role(n, "changed") and not P.role(n, "glass")] or [Polygon()])
        for w, g in self.in_the_walls():
            mine = lambda rows, era: [o for o in rows if o.raw.get("wall") == w["id"] and o.raw.get("eras") == [era]]
            rect = lambda o: box(*sorted((self.u_of(o.a), self.u_of(o.b)))[:1], o.z[0], sorted((self.u_of(o.a), self.u_of(o.b)))[1], o.z[1])
            g = unary_union([g, *(rect(o) for o in mine(self.b.openings, self.b.era))])
            # frames and sashes of a window that goes stand proud of its hole by a hair: they are not another removal
            parts = parts.difference(closed(g, 1).buffer(3))
            out = self.come_out(g, 40)
            basis, tol = w.get("basis", "unknown"), w.get("tol", 0)
            ends = [((self.u_of(q), self.bounds[1]), basis, tol) for q in w["line"]]
            for o in mine(new, P.states[self.compare].get("era")):
                y = self.p(0, self.bounds[1])[1]
                self.chain([*ends, *(((self.u_of(q), self.bounds[1]), worst(basis, o.basis), 0) for q in (o.a, o.b))], "u", y - 16, y + 4)
            if out:
                all_ = unary_union(out)
                u, est = all_.bounds[0], worst(basis, *(o.basis_z for o in mine(new, P.states[self.compare].get("era"))))
                zs = _dedupe([q[1] for h in out for q in h.exterior.coords])
                x = self.p(u, 0)[0]
                self.chain([((u, z), est, tol) for z in zs], "v", x - 9, x + 2, mask=True)
        self.come_out(parts, 40)


def P_openings(P, state):
    return P.building(state).openings


def no_stair(b):
    """The words for a building whose floors nothing joins. Someone who reviews plans asks about this first."""
    gaps = b.climbs()
    if not gaps:
        return ""
    return "No stair is recorded between " + "; ".join(f"{b.storeys[lo]['name'].lower()} and {b.storeys[hi]['name'].lower()}" for lo, hi in gaps) + ". Measure and draw it before anyone reviews these plans."


class Section(Upright):
    def auto_title(self):
        return f"Section {self.cfg['cut']}: {self.c['name']}"

    def setup(self):
        P, b = self.P, self.b
        self.c, self.d = P.section(self.cfg["cut"])
        (x0, y0), (x1, y1) = self.c["line"]
        at = -(x0 * self.d[0] + y0 * self.d[1])
        self.look = lw.Look(*horizontal(self.d), at)
        self.cuts, open_ = P.cut(self.state, self.look, against=self.compare)
        self.grade, _ = b.ref(P.cfg["grade"])
        us = sorted((x * self.d[1] - y * self.d[0]) for x, y in self.c["line"])
        body = unary_union([g for n, g in self.cuts.items() if not P.role(n, "ground") and not P.role(n, "site")]).intersection(box(us[0], -1e5, us[1], 1e5))
        low, high = self.grade - 26, body.bounds[3] + self.cfg.get("above", 14)
        crop = self.cfg.get("crop")
        if crop:             # one part of the section, larger: round a thing or a room, with this much either side
            u0, v0, u1, v1 = b.box_of(crop["of"], self.d)
            q = [inches(v) if isinstance(v, str) else v for v in crop["pad"]]
            us, high = [max(us[0], u0 - q[0]), min(us[1], u1 + q[1])], v1 + q[2]
        self.window = box(us[0], low, us[1], high if crop else body.bounds[3] + 40)
        self.bounds = (us[0], low, us[1], high)
        if open_:
            self.notes.append("Open pieces in the model, drawn as lines: " + ", ".join(sorted({lw.base(q) for q in open_})) + ".")

    def facts(self):
        return {"look": list(self.d), "at": self.look.at, "cut": self.cfg["cut"], "crop": bool(self.cfg.get("crop")), "range": [round(q, 3) for q in self.bounds]}

    def draw(self):
        P = self.P
        m = P.model(self.state, self.compare).only(hide=[*P.mat.get("context", []), *P.mat.get("ground", []), *P.mat.get("site", [])]).above(self.grade)
        rows, regions, _ = lw.look(m, self.look, regions=[*P.mat.get("glass", []), *P.mat["changed"]], est=P.mat.get("estimated", []))
        self.cuts = {k: q for k, g in self.cuts.items() if not (q := g.intersection(self.window)).is_empty}
        cut = unary_union(list(self.cuts.values()))
        above = box(self.window.bounds[0], self.grade, self.window.bounds[2], self.window.bounds[3])
        seen = {n: g.difference(cut).intersection(above) for n, g in regions.items()}
        self.surface(seen)
        rows = clip_rows(lw.outside(rows, cut), above)
        self.lines(rows, soften=True)
        other = {n: g.intersection(self.window) for n, g in P.cut(self.compare, self.look)[0].items()} if self.compare else None
        self.poche(self.cuts, other)
        if self.takes_out:
            loose = [g for q in (self.cuts, seen) for n, g in q.items() if P.role(n, "changed") and not P.role(n, "glass")]
            self.come_out(unary_union([swapped(P, self.cuts, other), *loose]), 6)
        self.show_finishes(self.cuts, above)
        ground = unary_union([g for n, g in self.cuts.items() if P.role(n, "ground")] or [Polygon()])
        if not ground.is_empty:
            top = ground.bounds[3]
            for ls in _lines(ground.boundary.intersection(box(self.window.bounds[0] + 0.1, top - 0.5, self.window.bounds[2] - 0.1, top + 0.5))):
                self.s.path([self.p(*c) for c in ls.coords], "grade")
        self.rooms(cut)
        edges = [(a, b) for g in polygons(unary_union([g for n, g in self.cuts.items() if not P.role(n, "ground")] or [Polygon()])) for a, b in zip(g.exterior.coords, g.exterior.coords[1:])]
        self.draw_levels([*((a, b) for _, _, a, b in rows), *edges])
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
            c, basis = self.b.ceiling(r)
            if min(us[1], self.bounds[2]) - max(us[0], self.bounds[0]) < us[1] - us[0] - 1 or f + (c or 0) > self.bounds[3]:
                continue               # a crop names the rooms it shows whole
            est = estimated(basis)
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
        self.m = P.model(self.state, self.compare).only(hide=[*P.mat.get("context", []), *P.mat.get("ground", []), *P.mat.get("site", [])]).above(self.b.ref(P.cfg["grade"])[0]).bigger(300, P.mat["roof"])
        roof = self.m.only(show=P.mat["roof"])
        self.look = lw.Look((1, 0, 0), (0, 1, 0), (0, 0, 1))
        (x0, y0, _), (x1, y1, _) = roof.bounds()
        self.bounds = (float(x0), float(y0), float(x1), float(y1))

    def draw(self):
        P, s = self.P, self.s
        with _off_view(s):
            self.north((self.v.box[0] + 24, self.v.box[1] + 64))
        rows, regions, seen = lw.look(self.m, self.look, regions=[*P.mat["changed"], *(q for f in P.cfg.get("finishes", []) for q in f["of"])], est=P.mat.get("estimated", []))
        changed = unary_union([g for n, g in regions.items() if P.role(n, "changed")] or [Polygon()]).intersection(box(*self.bounds))
        if not self.takes_out:
            self.s.poly(changed, "new-face", self.v, role="new")
        self.lines(clip_rows(rows, box(*self.bounds).buffer(0.4), whole=True))
        if self.takes_out:
            self.come_out(changed)
        self.show_finishes(regions, box(*self.bounds))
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
                    s.text((c[0], c[1]), "FLAT IN THE MODEL", NOTE, "middle", bold=True, role="flat")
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
            s.text((c[0], c[1] - i * 11), t, NOTE, "middle", bold=i == 0, mask=True, **({"role": "footprint"} if t.endswith("FOOTPRINT") else {}))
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
            n = list(flat(sh["rows"])).index(v) + 1
            q = self.p(cx - d[0] * ((f[2] - f[0]) / 2), cy - d[1] * ((f[3] - f[1]) / 2)) if d[0] else self.p(cx + self.cfg.get("mark_x", 0), f[1] if d[1] > 0 else f[3])
            far = self.cfg.get("mark_off", {}).get(v["side"], 34)
            c = (q[0] - d[0] * far, q[1] - d[1] * far)
            self.arrow(c, d)
            self.bubble(c, str(n), sh["number"])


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

def table(s: Sheet, x, y, head, rows, cols, title=None, size_=NOTE, keys=None):
    """Ruled table from the top down. A cell is text, or (text, estimated?). Returns the y under it. `keys`: the id of
    the thing each row is about, so the check can look it up again."""
    if title:
        s.text((x, y), title.upper(), 10.5, bold=True)
        y -= 15
    W = sum(cols)
    s.line((x, y + size_ * 1.25), (x + W, y + size_ * 1.25), "rule")
    def row(cells, y, bold=False, key=None):
        wrapped = []
        for c, w in zip(cells, cols):
            t, est = c if isinstance(c, tuple) else (c, False)
            wrapped.append((wrap(t, size_, w - 6, bold, est) or [""], est))
        n = max(len(w[0]) for w in wrapped)
        cx = x
        for (lines, est), w, col in zip(wrapped, cols, head):
            for i, ln in enumerate(lines):
                s.text((cx + 2, y - i * size_ * 1.25), ln, size_, bold=bold, italic=est, color=EST if est else INK, role="cell", **({"row": key, "col": col} if key else {}))
            cx += w
        return y - n * size_ * 1.25 - 0.43 * size_
    y = row(head, y, True)
    s.line((x, y + 1.08 * size_), (x + W, y + 1.08 * size_), "rule")
    for r, key in zip(rows, keys or [None] * len(rows)):
        y = row(r, y - 1.5, key=key)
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
    cols = [32, 118, 78, 66, 62, 62, 48, 92, 92, 78, 104]
    scale = w / sum(cols)
    cols = [c * min(scale, 1.7) for c in cols]
    for kind, name in (("door", "Door schedule"), ("window", "Window schedule"), ("opening", "Cased openings")):
        rows, those = [], sorted((o for o in all_.openings if o.type == kind), key=natural)
        for o in those:
            tol = o.raw.get("tol", 0)
            f = all_.storeys[all_.storey_at(o.z[0])]
            q = lambda v, b: (size(v, b, tol), estimated(b))
            hole = estimated(worst(o.basis, o.basis_z)) and not estimated(o.raw.get("basis", "unknown"))
            pair = lambda k: f"{feet(o.raw[k][0])} x {feet(o.raw[k][1])}" if o.raw.get(k) else "not recorded"
            rows.append([o.tag, o.raw.get("name", o.type.capitalize()), f["name"], (o.works or "none").replace("-", " "), q(o.width, o.basis), q(o.height, o.basis_z), q(o.z[0] - f["z"], o.basis_z) if o.z[0] - f["z"] > 0.5 else "floor",
                         pair("unit"), pair("rough"), status(o), came_from(o.raw.get("basis", "unknown"), o.raw.get("source")) + ("; ± estimated" if hole else "")])
        if rows:
            y = table(s, x, y, ["TAG", "WHAT", "FLOOR", "WORKS", "OPENING W", "OPENING H", "SILL", "UNIT W x H", "ROUGH W x H", "STATUS", "SIZE FROM"], rows, cols, name, 9.5, [f"opening:{o.id}" for o in those])
            y -= 16
    b = P.building(P.default_state())
    rows = []
    for r in b.rooms:
        g = Polygon(r["poly"], r.get("holes", []))
        x0, y0, x1, y1 = g.bounds
        est = estimated(r.get("basis", "unknown")) or bool(r.get("open")) and not r.get("outdoor")
        basis = "estimated" if est else r.get("basis")
        st = b.storeys[r["storey"]]
        c, cb = b.ceiling(r)
        cest = estimated(cb)
        rows.append([r["name"], st["name"], "outdoor" if r.get("outdoor") else "room", (size(x1 - x0, basis, r.get("tol", 0)), est), (size(y1 - y0, basis, r.get("tol", 0)), est),
                     (size(c, "estimated" if cest else "measured"), cest) if c else "not recorded", (("±" if est else "") + f"{g.area / 144:.0f} SF", est),
                     "open edge, not a wall" if r.get("open") and not r.get("outdoor") else came_from(r.get("basis", "unknown"), r.get("source"))])
    return table(s, x, y, ["ROOM", "FLOOR", "KIND", "SIZE X", "SIZE Y", "CEILING", "AREA", "SIZE FROM"], rows, [cols[0] + cols[1], *cols[2:6], cols[6] + 24, cols[7] + cols[8] - 24, cols[9] + cols[10]], "Room schedule", 9.5, [f"room:{r['id']}" for r in b.rooms])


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
    used = sorted({i for d in drawings for i in getattr(d, "named", [])})
    if used:
        s.line((x0, y + 5), (x1, y + 5), "rule-light")
        s.text((x, y - 6), "MATERIALS, BY NUMBER", 9, bold=True)
        y -= 18
        for i in used:
            s.rect(x, y - 2.6, x + 11, y + 8.4, "tag")
            s.text((x + 5.5, y), str(i + 1), NOTE, "middle", role="finish-key", finish=str(i + 1))
            y = s.para(x + 17, y, P.cfg["finishes"][i]["text"], room - 17) - 4
        y -= 3
    y = block("How sure", [cfg["sure"]] if cfg.get("sure") else [], y)
    y = block("Open: settle before work starts", [*cfg.get("open", []), *([q] if cfg["kind"] == "cover" and (q := no_stair(P.building(P.default_state()))) else [])], y, True)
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
        v = [q.get("scale", c.get("scale", DEFAULT_SCALE)) for q in flat(c.get("rows", [])) if q["kind"] != "corner"]
        return " / ".join(dict.fromkeys(v)) or "none"
    y = put(y, ["SHEET", "TITLE", "SCALE", "SHOWS"], [[c["number"], c["title"], scales(c), c.get("brief", "")] for c in sheets], [48, 118, 76], "Drawings in this set")
    gone, new = P.building(P.default_state()).changes()
    # the same thing in both lists is changed, not removed and built
    stem = lambda t: re.sub(r"-existing$", "", t["id"])
    both = {stem(t) for t in gone} & {stem(t) for t in new}
    label = lambda t: t.get("name", t["id"]) + (f" ({t['tag']})" if t.get("tag") else "")
    scope = [("Remove", [label(t) for t in gone if stem(t) not in both]), ("Build new", [label(t) for t in new if stem(t) not in both]), ("Take off, build new", [label(t) for t in new if stem(t) in both])]
    left = [t for t in P.building(P.default_state()).items if t["id"] in P.cfg.get("stays", [])]
    if wrong := set(P.cfg.get("stays", [])) - {t["id"] for t in left if not t.get("eras")}:
        raise SystemExit(f"sheets: stays: {', '.join(sorted(wrong))} is not something both states have")
    scope.append(("Stays as it is", [label(t) + (" (estimated)" if estimated(t.get("basis", "unknown")) else "") for t in left]))
    if any(v for _, v in scope):
        y = put(y, ["WORK", "WHAT (the difference between the two states of the model)"], [[k, ", ".join(v)] for k, v in scope if v], [104], "Scope")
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
        make = lambda v: [make(q) for q in v] if isinstance(v, list) else KINDS[v["kind"]](P, cfg, v)
        drawings = [make(row) for row in cfg.get("rows", [])]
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
        strip(P, s, cfg, list(flat(drawings)), meta, n, len(cfgs))
        out.append(s)
    return out


def flat(rows):
    """Every drawing (or a sheets file's view) of a sheet, in the order they are numbered."""
    for r in rows:
        if isinstance(r, list):
            yield from flat(r)
        else:
            yield r


def lay_out(s, rows, area):
    """Rows of drawings from the top, spare paper shared out evenly. A row's drawings stand on one line; a list in
    a row is a column of drawings, one over the other."""
    x0, y0, x1, y1 = area
    size_ = lambda c: (max(d.extent()[0] for d in c), sum(d.extent()[1] for d in c)) if isinstance(c, list) else c.extent()
    heights = [max(size_(c)[1] for c in r) for r in rows]
    spare = (y1 - y0) - sum(heights)
    if spare < 0:
        raise SystemExit(f"sheet {s.number}: the drawings are {-spare / PT:.1f} in too tall for {s.size_name}: drop a scale or use a bigger sheet")
    gap = spare / (len(rows) + 1)
    y, n = y1, 1
    for r, h in zip(rows, heights):
        wide = sum(size_(c)[0] for c in r)
        if wide > x1 - x0:
            raise SystemExit(f"sheet {s.number}: the drawings are {(wide - (x1 - x0)) / PT:.1f} in too wide for {s.size_name}: drop a scale or use a bigger sheet")
        y -= gap + h
        g = (x1 - x0 - wide) / (len(r) + 1)
        x = x0
        for c in r:
            x += g
            w, tall = size_(c)
            col = c if isinstance(c, list) else [c]
            top, between = y + (h if len(col) > 1 else tall), (h - tall) / max(len(col) - 1, 1)
            for d in col:
                top -= d.extent()[1]
                d.place(s, x, top, n)
                top -= between
                n += 1
            x += w


__all__ = ["Project", "build", "feet", "size"]
