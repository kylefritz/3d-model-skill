"""Is the drawing set current, complete, readable and true?

It reads the files people get (the SVGs, the PDF, the DXFs), not the generator's own idea of them, and cuts
the model again to ask whether each printed number is there. It fails when:

- the set is stale: the sources changed since it was drawn, or a file isn't the one that was written;
- a sheet the profile needs is missing and the sheets file gives no reason (printed on the cover);
- words overlap, are crossed by a line, run off the sheet, or are too small to read on paper;
- a dimension's words, its length on paper and the model disagree, or an end of it is not on the model;
- the printed scale is not the drawing's, or the PDF page is not the named sheet size, or the DXF isn't full size;
- an estimate is printed as if it were measured, or a lot line without a survey doesn't say so;
- a drawing is mirrored, or a tag, an opening's outline or the building's own is not where the data has it;
- a schedule, an area, a slope or a ceiling says something the data doesn't, or a row of dimensions doesn't add up;
- something comes out and no demolition drawing shows it, or something is built and no drawing shows it as new;
- a section has no mark on a plan, an opening has no tag or no row in the schedule, a plan has no north, a side is
  called west and faces south-west, or no stair joins two floors and the set doesn't say so;
- a sheet claims to be more than it is (permit-ready, approved, sealed, engineered, to code) or prints an email or a
  phone number.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import xml.etree.ElementTree as ET
from fractions import Fraction

import numpy as np
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union
from shapely.strtree import STRtree

from . import linework as lw
from .compose import grain, no_stair, whole
from .contract import Building, estimated, footprints, heights
from .paper import MIN_TEXT, SCALES, SIZES, STYLES, text_box

# What a set has to have, by what the model is for (docs/drawings.md says why).
COMPASS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
PROFILES = {
    "permit-review": "cover, site plan, floor plans in every state, demolition when something goes, roof plan, every side, two sections, schedules",
    "existing-record": "cover, a plan of every floor, roof plan, every side, two sections, schedules",
    "interior": "cover, a plan of every floor drawn, two sections, schedules",
    "object": "cover, a plan, two sides, a section",
}
CLAIMS = re.compile(r"permit[- ]ready|ready for permit|\bpermit set\b|\b(?:issued|released|ready|approved) for construction|code[- ]compliant"
                    r"|\b(?:meets?|satisf(?:y|ies)|compl(?:y|ies) with|conforms? to|built to|in accordance with) (?:\w+ ){0,4}codes?\b"
                    r"|(?<!not )\b(?:approved|sealed|certified|stamped)\b(?! or not)|(?<!not )\bengineered\b", re.I)
SURVEYED = re.compile(r"\b(?:per|from|by|to) (?:an? |the )?(?:\w+ )?survey\b|(?<!not )\bsurveyed\b", re.I)
CONTACT = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+|(?<![\d-])(?:\+?1[ .-])?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?!\d)")
NS = "{http://www.w3.org/2000/svg}"


def required(P):
    """The sheets this model must have: {name: is it there}."""
    prof = P.cfg.get("profile", "existing-record")
    if prof not in PROFILES:
        raise SystemExit(f"sheets: no profile {prof!r}: {', '.join(PROFILES)}")
    views = [(s, v) for s, v in P.views_index]
    kinds = {s["kind"] for s in P.cfg["sheets"]}
    state = lambda s, v: v.get("state", s.get("state", P.default_state()))
    b = P.building(P.default_state())
    need = {"cover": "cover" in kinds}
    floors = [st for st in b.storeys if any(r["storey"] == st and not r.get("outdoor") for r in b.rooms)]
    states = list(P.states) if prof == "permit-review" else [P.default_state()]
    if prof == "object":
        need["plan"] = any(v["kind"] in ("plan", "roof") for _, v in views)
        need["two sides"] = len({v["side"] for _, v in views if v["kind"] == "elevation"}) >= 2
        need["section"] = any(v["kind"] == "section" for _, v in views)
        return need
    for st in states:
        for f in floors:
            need[f"{st} {b.storeys[f]['name']} plan".lower()] = any(v["kind"] == "plan" and v["storey"] == f and state(s, v) == st and not v.get("demolition") for s, v in views)
    if prof == "permit-review":
        need["site plan"] = "site" in kinds
        gone, new = b.changes()
        if gone or new:
            need["demolition"] = "demolition" in kinds
    if prof != "interior":
        need["roof plan"] = any(v["kind"] == "roof" for _, v in views)
        for side in b.raw.get("sides", []) or [{"id": i} for i in ("front", "rear", "west", "east")]:
            need[f"{side['id']} elevation"] = any(v["kind"] == "elevation" and v["side"] == side["id"] and not v.get("demolition") for _, v in views)
    need["two sections"] = len({v["cut"] for _, v in views if v["kind"] == "section"}) >= 2
    need["schedules"] = "schedule" in kinds
    return need


def parse_len(t):
    """12'-4 1/2" -> 148.5. None when it isn't a length."""
    m = re.fullmatch(r"""[±+ ]*(-)?(?:(\d+)'-?)?(?:(\d+)?\s*(\d+/\d+)?")?\s*±?""", t.strip())
    if not m or not any(m.groups()[1:]):
        return None
    v = int(m[2] or 0) * 12 + int(m[3] or 0) + (float(Fraction(m[4])) if m[4] else 0)
    return -v if m[1] else v


class Text:
    def __init__(self, el, H, order):
        g = el.attrib
        self.s, self.order = el.text or "", order
        self.size = float(g["font-size"])
        self.x, self.y = float(g["x"]), H - float(g["y"])
        rot = re.search(r"rotate\((\S+)", g.get("transform", ""))
        self.rot = -float(rot[1]) if rot else 0.0
        self.italic = g.get("font-style") == "italic"
        self.d = {k[5:]: v for k, v in g.items() if k.startswith("data-")}
        args = (self.s, self.size, g.get("text-anchor", "start"), self.rot, g.get("font-weight") == "700", self.italic)
        self.box = Polygon(text_box((self.x, self.y), *args))
        self.core = Polygon(text_box((self.x, self.y), *args, pad=-0.6)).buffer(0)


class Page:
    """One SVG sheet, read back."""

    def __init__(self, path):
        root = ET.fromstring(path.read_text())
        self.number, self.size = root.get("data-sheet"), root.get("data-size")
        self.w, self.h = map(float, root.get("viewBox").split()[2:])
        self.inches = [float(root.get(k).removesuffix("in")) for k in ("width", "height")]
        self.views, self.texts, self.paths = {}, [], []
        for i, el in enumerate(root):
            tag, g = el.tag.removeprefix(NS), el.attrib
            if tag == "metadata":
                self.views[g["data-view"]] = {"kind": g["data-kind"], "k": float(g["data-k"]), "title": g["data-title"], "scale": g["data-scale"],
                                              "origin": [float(v) for v in g["data-origin"].split()], "box": [float(v) for v in g["data-box"].split()]}
            elif tag == "text":
                self.texts.append(Text(el, self.h, i))
            elif tag in ("path", "circle") and g.get("class"):
                self.paths.append(self.shape(tag, g, i))

    def shape(self, tag, g, i):
        d = {k[5:]: v for k, v in g.items() if k.startswith("data-")}
        if tag == "circle":
            c = Point(float(g["cx"]), self.h - float(g["cy"])).buffer(float(g["r"]), 16)
            return {"class": g["class"], "d": d, "order": i, "lines": [c.exterior], "area": c}
        src = g["d"]
        rings, area = [], None
        if "A" in src:
            n = [float(v) for v in re.findall(r"-?[\d.]+", src)]
            a, r, b = (n[0], self.h - n[1]), n[2], (n[-2], self.h - n[-1])
            rings = [arc(a, b, r)]
        else:
            for part in src.split("M")[1:]:
                pts = [tuple(float(v) for v in q.split()) for q in part.rstrip("Z").split("L")]
                pts = [(x, self.h - y) for x, y in pts]
                if part.endswith("Z") and len(pts) > 2:
                    pts.append(pts[0])
                    if area is None and STYLES[g["class"]].fill:
                        area = Polygon(pts).buffer(0)
                rings.append(LineString(pts))
        return {"class": g["class"], "d": d, "order": i, "lines": rings, "area": area}

    def by(self, role, rows=None):
        return [t for t in (self.texts if rows is None else rows) if (t.d if isinstance(t, Text) else t["d"]).get("role") == role]


def arc(a, b, r):
    """The short way round, counter-clockwise from a to b: what the sheet writes for a door swing."""
    m, h = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), math.dist(a, b) / 2
    q = math.sqrt(max(r * r - h * h, 0))
    n = (-(b[1] - a[1]) / (2 * h), (b[0] - a[0]) / (2 * h))
    c = (m[0] + n[0] * q, m[1] + n[1] * q)
    t0, t1 = (math.atan2(p[1] - c[1], p[0] - c[0]) for p in (a, b))
    t1 += 2 * math.pi if t1 < t0 else 0
    return LineString([(c[0] + r * math.cos(t0 + (t1 - t0) * i / 12), c[1] + r * math.sin(t0 + (t1 - t0) * i / 12)) for i in range(13)])


# ---------------------------------------------------------------- the rules, one function each

def layout(pg, bad):
    """Every word whole, on the sheet, big enough, and clear of every other word and line. What is under a
    white tag or a filled shape is not seen, so it doesn't count."""
    edge = box(36, 36, pg.w - 36, pg.h - 36)
    texts = [t for t in pg.texts if t.s.strip()]
    for t in texts:
        if t.size < MIN_TEXT - 1e-6:
            bad(f"{t.s!r} is {t.size:g} points: under {MIN_TEXT:g} can't be read on a print")
        if not edge.covers(t.box):
            bad(f"{t.s!r} runs off the sheet")
    tree = STRtree([t.core for t in texts])
    for i, t in enumerate(texts):
        for j in tree.query(t.core):
            if j > i and t.core.intersection(texts[j].core).area > 0.4:
                bad(f"{t.s!r} and {texts[j].s!r} overlap at {t.x / 72:.1f}, {t.y / 72:.1f} in")
    covers = [p for p in pg.paths if p["area"] is not None]
    ctree = STRtree([p["area"] for p in covers])
    flat = [(ln, p) for p in pg.paths if STYLES[p["class"]].weight and p["class"] != "tag-mask" for ln in p["lines"]]
    ltree = STRtree([ln for ln, _ in flat])
    for t in texts:
        # the last filled shape that covers the words hides what came before it
        under = max((covers[j]["order"] for j in ctree.query(t.core) if covers[j]["order"] < t.order and covers[j]["area"].buffer(0.7).covers(t.core)), default=-1)
        for j in ltree.query(t.core):
            ln, p = flat[j]
            if p["order"] > under and ln.intersects(t.core):
                bad(f"{t.s!r} is crossed by a line ({p['class']}) at {t.x / 72:.1f}, {t.y / 72:.1f} in")
                break
        if any(covers[j]["order"] > t.order and covers[j]["area"].intersection(t.core).area > 0.4 for j in ctree.query(t.core)):
            bad(f"{t.s!r} is covered by something drawn over it")


def scales(pg, bad):
    """The words, the bar and the lines agree, and the sheet is the size it says."""
    want = SIZES[pg.size]
    if any(abs(a - b) > 0.01 for a, b in zip(pg.inches, want)) or abs(pg.w - want[0] * 72) > 0.6:
        bad(f"the SVG is {pg.inches[0]:g} x {pg.inches[1]:g} in, not {pg.size}")
    for vid, v in pg.views.items():
        words = [t for t in pg.by("scale") if t.d.get("for-view") == vid]
        if v["scale"] not in SCALES:
            if not words or "NOT TO SCALE" not in words[0].s:
                bad(f"{vid} has no scale and doesn't say NOT TO SCALE")
            continue
        printed = SCALES.get(words[0].s.removeprefix("SCALE: ")) if words else None
        if printed is None or abs(printed - v["k"]) > 1e-6:
            bad(f"{vid} is drawn at 1:{v['k']:g} but prints {words[0].s if words else 'no scale'!r}")
        bar = [t for t in pg.by("bar-label") if t.d.get("for-view") == vid]
        if len(bar) < 2:
            bad(f"{vid} has no scale bar")
            continue
        a, b = bar[0], bar[-1]
        real = int(b.s.rstrip("'")) * 12
        if abs((float(b.d["bar-x"]) - float(a.d["bar-x"])) * v["k"] / 72 - real) > 0.02 * real or abs((b.x - a.x) * v["k"] / 72 - real) > 0.02 * real:
            bad(f"{vid}: the scale bar is not {b.s} long at 1:{v['k']:g}")


def vertices(P, state):
    """Every coordinate the model has, per axis, sorted: a real edge is at one of them."""
    m = P.model(state).only(hide=P.mat.get("context", []))
    return [np.unique(np.round(m.tri[:, :, i], 3)) for i in range(3)]


def near(sorted_, v, tol=0.03):
    i = np.searchsorted(sorted_, v)
    return any(0 <= j < len(sorted_) and abs(sorted_[j] - v) <= tol for j in (i - 1, i))


def dimensions(P, pg, facts, axes, bad):
    """Each number three ways: the words against the distance, the distance against the paper, both ends
    against the model cut again."""
    printed = {vid: SCALES.get(next((t.s.removeprefix("SCALE: ") for t in pg.by("scale") if t.d.get("for-view") == vid), "")) for vid in pg.views}
    lot = P.lot()
    ordered = sorted([*pg.by("dim", pg.paths), *pg.by("dim-text")], key=lambda q: q.order if isinstance(q, Text) else q["order"])
    count, rows = 0, {}
    for ln, tx in zip(ordered, ordered[1:]):
        if isinstance(ln, Text):
            continue
        d = ln["d"]
        vid = d["for-view"]
        v, f = pg.views[vid], facts[vid]
        if not isinstance(tx, Text):
            bad(f"{vid}: a dimension line has no figure")
            continue
        count += 1
        said = parse_len(tx.s)
        tol = float(tx.d.get("tol", 0))
        den = grain(d["basis"], tol)
        slack = 0.51 / den + (0.01 if den > 2 else 0)
        if d.get("chain"):         # one of these may give way by one step so that the row adds up
            slack = 1.01 / den
        a, b = ([float(q) for q in d[k].split()] for k in ("wa", "wb"))
        i = 0 if d["along"] == "u" else 1
        value = abs(b[i] - a[i])
        if d.get("chain"):
            rows.setdefault((d["chain"], den), []).append((said or 0, value))
        if said is None or abs(said - value) > slack:
            bad(f"{vid}: a dimension says {tx.s} where the model has {value:.2f} in")
        (x0, y0), (x1, y1) = ln["lines"][0].coords[0], ln["lines"][0].coords[-1]
        onpaper = math.dist((x0, y0), (x1, y1)) * (printed[vid] or v["k"]) / 72
        if abs(onpaper - value) > max(0.02 * v["k"] / 72 * 3, 0.05):
            bad(f"{vid}: {tx.s} measures {onpaper:.1f} in on the paper at the printed scale")
        for end in (a, b):
            if v["kind"] in ("plan", "roof", "site"):
                real = near(axes[f["state"]][i], end[i])
                if v["kind"] == "site" and lot:
                    real = real or any(abs(end[i] - q) < 0.13 for q in lot["poly"].bounds[i::2])
                if real and v["kind"] == "plan" and not estimated(d["basis"]):
                    real = on_cut(P, f, end) or f.get("demolition") and on_cut(P, {**f, "state": f["compare"]}, end)
            else:            # upright: v is z, u runs along x or y (or a slant, which has no one axis)
                dx, dy = f["look"]
                where = (2, end[1]) if i == 1 else (0, end[0] / dy) if abs(dy) > 0.999 else (1, -end[0] / dx) if abs(dx) > 0.999 else None
                real = where is None or any(near(axes[st][where[0]], where[1]) for st in ([f["state"]] if not f.get("compare") else P.states))
            if not real:
                bad(f"{vid}: {tx.s} is measured to {'xy'[i] if v['kind'] in ('plan', 'roof', 'site') else 'uz'[i]} = {end[i]:.2f} in, where the model has nothing")
    for (chain, den), q in rows.items():
        total = whole(sum(v for _, v in q) * den) / den
        if abs(sum(s for s, _ in q) - total) > 1e-6:
            bad(f"{chain.split('.')[0]}: a row of dimensions adds up to {sum(s for s, _ in q):g} in and measures {total:g}")
    return count


def on_cut(P, f, pt):
    """Is there an edge of the walls here, cutting the model again at the height the plan says?"""
    omit = [*P.mat.get("plan_omit", []), *P.mat.get("site", [])]
    cuts, _ = P.cut(f["state"], lw.Look.plan(f["cut"]), omit)
    return lw.solid_at(cuts.values(), pt, 0.3)


def inked(pg, vid, classes):
    """What these fills cover on the sheet, in the drawing's own inches."""
    v = pg.views[vid]
    (u0, v0, x0, y0), k = v["origin"], v["k"] / 72
    out = []
    for p in pg.paths:
        if p["class"] in classes and p["d"].get("v") == vid:
            g = Polygon()
            for r in p["lines"]:       # a second ring is a hole
                if len(r.coords) > 3:
                    g = g.symmetric_difference(Polygon([(u0 + (x - x0) * k, v0 + (y - y0) * k) for x, y in r.coords]).buffer(0))
            out.append(g)
    return unary_union(out or [Polygon()])


def filled(P, pg, facts, bad):
    """Every wall the data has, where a plan or a section goes through it, is filled in on the sheet. The data
    knows nothing of the mesh, so a cut that went wrong can't agree with itself here."""
    for vid, v in pg.views.items():
        f, want = facts[vid], []
        b = P.building(f["state"]) if v["kind"] in ("plan", "section") else None
        if v["kind"] == "plan":
            holes = unary_union([LineString([o.a, o.b]).buffer(o.t, cap_style=2) for o in b.openings if o.z[0] < f["cut"] < o.z[1]] or [Polygon()])
            for w in b.walls:
                if w["z"][0] < f["cut"] < w["z"][1] and len(w["line"]) == 2:
                    ln = LineString(w["line"])
                    want += [(w, (q.x, q.y)) for i in range(int(ln.length // 6) + 1) if not holes.buffer(2).contains(q := ln.interpolate(3 + 6 * i))]
        elif v["kind"] == "section":
            (dx, dy), at, ground = f["look"], f["at"], b.ref(P.cfg["grade"])[0]
            for w in b.walls:
                ends = [-(x * dx + y * dy) for x, y in w["line"]]      # how far toward the reader
                if len(ends) != 2 or not min(ends) + 1 < at < max(ends) - 1 or abs(ends[1] - ends[0]) < 0.7 * math.dist(*w["line"]):
                    continue
                s = (at - ends[0]) / (ends[1] - ends[0])
                x, y = (w["line"][0][i] + s * (w["line"][1][i] - w["line"][0][i]) for i in (0, 1))
                gaps = [o.z for o in b.openings if LineString([o.a, o.b]).distance(Point(x, y)) < 1]
                zs = [w["z"][0] + 3 + 6 * i for i in range(int((w["z"][1] - w["z"][0] - 6) // 6) + 1)]
                u, (u0, _, u1, top) = x * dy - y * dx, f["range"]
                want += [(w, (u, z)) for z in zs if u0 < u < u1 and ground < z < top and not any(a - 3 < z < c + 3 for a, c in gaps)]
        ink = inked(pg, vid, ("poche", "poche-new", "poche-light", "poche-est", "gone")).buffer(0.5) if want else None
        lost = {}
        for w, q in want:
            if not ink.contains(Point(q)):
                lost[w["id"]] = lost.get(w["id"], 0) + 1
        for w, n in lost.items():
            bad(f"{vid}: wall {w} is cut here and not filled in at {n} of {sum(q['id'] == w for q, _ in want)} places")
        if v["kind"] == "plan" and want:
            walls = inked(pg, vid, ("poche", "poche-new", "poche-est"))
            for o in b.openings:
                hole = Polygon([o.at(i, j * o.t / 2) for i, j in ((0, 1), (1, 1), (1, -1), (0, -1))])
                if o.z[0] < f["cut"] < o.z[1] and walls.intersection(hole).area > 0.6 * hole.area:
                    bad(f"{vid}: opening {o.tag} is filled in as wall")


def drawn_lines(pg, vid):
    """The building's own lines on this drawing, in its own inches: no dimensions, levels, courses or leaders."""
    v = pg.views[vid]
    (u0, v0, x0, y0), k = v["origin"], v["k"] / 72
    skip = lambda p: p["d"].get("role") in ("dim", "leader", "level-line", "key", "border", "bar") or p["class"] in ("pattern", "dim", "leader", "level", "tag", "tag-solid", "tag-mask")
    out = [LineString([(u0 + (x - x0) * k, v0 + (y - y0) * k) for x, y in ln.coords]) for p in pg.paths
           if p["d"].get("v") == vid and STYLES[p["class"]].weight and not skip(p) for ln in p["lines"]]
    return out


def covered(edge, lines, tree, tol):
    """How much of this edge has a line on it that runs the same way."""
    (ax, ay), (bx, by) = edge.coords[0], edge.coords[-1]
    n = max(int(edge.length // 2), 2)
    hit = 0
    for i in range(n):
        q = edge.interpolate((i + 0.5) / n, normalized=True)
        for j in tree.query(q.buffer(tol)):
            near_ = lines[j].intersection(q.buffer(tol * 2.5))
            if near_.is_empty or lines[j].distance(q) > tol:
                continue
            x0, y0, x1, y1 = near_.bounds
            if (x1 - x0 >= y1 - y0) == (abs(bx - ax) >= abs(by - ay)):
                hit += 1
                break
    return hit / n


def upright(P, f):
    """The model as a drawing sees it, worked out here from the look direction alone: (u, z) and how near the reader
    for every corner of every triangle, and the same for a point. So a generator that has its axes wrong is caught."""
    (dx, dy), m = f["look"], P.model(f["state"]).only(hide=[*P.mat.get("context", []), *P.mat.get("ground", []), *P.mat.get("site", [])])
    t = m.tri
    return np.stack([t[:, :, 0] * dy - t[:, :, 1] * dx, t[:, :, 2]], -1), -(t[:, :, 0] * dx + t[:, :, 1] * dy)


def in_front(uz, near_, q, depth, at=None):
    """Is anything nearer the reader than `depth` at this point of the drawing? `at`: where a section cuts."""
    a, b, c = uz[:, 0], uz[:, 1], uz[:, 2]
    cross = lambda o, p, r: (p[..., 0] - o[..., 0]) * (r[..., 1] - o[..., 1]) - (p[..., 1] - o[..., 1]) * (r[..., 0] - o[..., 0])
    q = np.asarray(q, float)
    whole = cross(a, b, c)
    ok = np.abs(whole) > 1e-6
    w = np.stack([cross(b, c, q[None]), cross(c, a, q[None]), cross(a, b, q[None])], -1)[ok] / whole[ok][:, None]
    d = (w * near_[ok]).sum(1)[(w >= -1e-9).all(1)]
    return bool(((d > depth) & (d < (1e9 if at is None else at - 0.1))).any())


def in_place(P, pg, facts, bad):
    """Mirrored, shifted or half drawn: every opening you can see has its own tag on it and its outline round it, and
    the building's edge is drawn where the model ends. All of it from the data, never from the drawing's word."""
    for vid, v in pg.views.items():
        f = facts[vid]
        if v["kind"] not in ("plan", "elevation", "section"):
            continue
        b = P.building(f["state"])
        (u0, v0, x0, y0), k = v["origin"], v["k"] / 72
        tags = [(t.s, (u0 + (t.x - x0) * k, v0 + (t.y + t.size * 0.35 - y0) * k)) for t in pg.by("opening-tag") if t.d.get("v") == vid]
        if v["kind"] == "plan":
            on = b.on(f["storey"], f["cut"])
            for s, q in tags:
                o = min(on, key=lambda o: LineString([o.a, o.b]).distance(Point(q)))
                if s != o.tag:
                    bad(f"{vid}: the tag {s} stands at opening {o.tag}")
            continue
        (dx, dy), at = f["look"], f.get("at")
        uz, near_ = upright(P, f)
        lines = drawn_lines(pg, vid)
        tree = STRtree(lines) if lines else None
        window = f.get("range")
        rects = {}
        for o in b.openings:
            facing = o.n[0] * -dx + o.n[1] * -dy
            if abs(facing) < 0.99 or not o.outside or v["kind"] == "elevation" and facing < 0:
                continue
            us = sorted(q[0] * dy - q[1] * dx for q in (o.a, o.b))
            c = o.at(0.5, 0)
            depth = -(c[0] * dx + c[1] * dy)
            if at is not None and depth > at or window and (us[0] < window[0] or us[1] > window[2]) or f.get("crop"):
                continue
            pts = [(us[0] + a * (us[1] - us[0]), o.z[0] + c_ * (o.z[1] - o.z[0])) for a, c_ in ((0.5, 0.5), (0.1, 0.1), (0.9, 0.1), (0.1, 0.9), (0.9, 0.9), (0.5, 0.27))]
            seen = [not in_front(uz, near_, q, depth + o.t / 2 + 6, at) for q in pts]
            rects[o.id] = (o, us, all(seen), any(seen))
        for s, q in tags:
            on = [o for o, us, _, some in rects.values() if some and us[0] - 1 <= q[0] <= us[1] + 1 and o.z[0] - 1 <= q[1] <= o.z[1] + 1]
            if s not in [o.tag for o in on]:
                bad(f"{vid}: the tag {s} stands " + (f"on opening {on[0].tag}" if on else "where the data has no opening"))
        for o, us, clear, _ in rects.values():
            if not clear:
                continue
            if v["kind"] == "elevation" and o.tag not in [s for s, _ in tags]:
                bad(f"{vid}: opening {o.tag} is in sight and has no tag")
            z0, z1 = o.z
            sides = {"left": ((us[0], z0), (us[0], z1)), "right": ((us[1], z0), (us[1], z1)), "head": ((us[0], z1), (us[1], z1))}
            lost = [n for n, q in sides.items() if not lines or covered(LineString(q), lines, tree, 1.0) < 0.6]
            if lost:
                bad(f"{vid}: opening {o.tag} has no line at its {', '.join(lost)}")
        if v["kind"] == "elevation":
            g = P.building(f["state"]).ref(P.cfg["grade"])[0]
            body = unary_union([Polygon(t).buffer(0.02) for t in uz if abs(np.cross(*(np.c_[t[1:] - t[0], [0, 0]]))[2]) > 0.02])
            edge = body.intersection(box(-1e5, g, 1e5, 1e5)).simplify(0.2)
            parts = [LineString(q) for h in getattr(edge, "geoms", [edge]) if h.area > 500 for q in zip(h.exterior.coords, h.exterior.coords[1:]) if math.dist(*q) > 6 and max(q[0][1], q[1][1]) > g + 1]
            long = sum(q.length for q in parts)
            got = sum(q.length * covered(q, lines, tree, 1.0) for q in parts) if lines else 0
            if got < 0.9 * long:
                bad(f"{vid}: only {100 * got / long:.0f}% of the building's outline is drawn where the model ends")


def removal(P, pg, facts, bad):
    """On a demolition elevation, point by point over each wall: what is hatched is where the two states of the model
    have a different thing, a lintel for brick as much as air for brick."""
    for vid, v in pg.views.items():
        f = facts[vid]
        if v["kind"] != "elevation" or not f.get("demolition"):
            continue
        (dx, dy), got = f["look"], inked(pg, vid, ("gone",))
        right = (dy, -dx, 0.0)
        b = P.building(f["state"])      # a porch roof that comes off hides the wall behind it (`work_shown` asks about that)
        loose = unary_union([box(*sorted((lo[0] * dy - lo[1] * dx, hi[0] * dy - hi[1] * dx))[:1], lo[2], max(lo[0] * dy - lo[1] * dx, hi[0] * dy - hi[1] * dx), hi[2])
                             for lo, hi in P.building(f["state"]).boxes(lambda t: "wall" not in t and t.get("eras") == [b.era])] or [Polygon()]).buffer(2)
        for w in b.walls:
            (ax, ay), (bx, by) = w["line"]
            if not b.faces(w, f["look"]):
                continue
            look = lw.Look(right, (0, 0, 1), (-dx, -dy, 0.0), -(ax * dx + ay * dy) + w["t"] / 2 - min(2, w["t"] / 2))
            cuts = [P.cut(st, look)[0] for st in (f["state"], f["compare"])]
            what = lambda c, q: next((lw.base(n) for n, g in c.items() if P.role(n, "wall") and g.contains(q)), None)
            us = sorted(q[0] * dy - q[1] * dx for q in w["line"])
            holes = [(box(*sorted(q[0] * dy - q[1] * dx for q in (o.a, o.b))[:1], o.z[0], max(q[0] * dy - q[1] * dx for q in (o.a, o.b)), o.z[1])) for o in b.openings
                     if o.raw.get("wall") == w["id"] and o.raw.get("eras") == [b.era]]
            off = all_ = 0
            for i in range(int((us[1] - us[0]) // 3)):
                for j in range(int((w["z"][1] - max(w["z"][0], b.ref(P.cfg["grade"])[0])) // 3)):
                    q = Point(us[0] + 1.6 + 3 * i, max(w["z"][0], b.ref(P.cfg["grade"])[0]) + 1.6 + 3 * j)
                    mine, theirs = (what(c, q) for c in cuts)
                    goes = mine is not None and mine != theirs or any(h.contains(q) for h in holes)
                    all_ += goes
                    if goes != got.contains(q) and not loose.contains(q) and (got.is_empty or got.boundary.distance(q) > 1.6):
                        off += 1
            if off > max(2, 0.02 * all_):
                bad(f"{vid}: what is hatched to come out of {w['id']} is wrong over {off * 9 / 144:.1f} sq ft of the {all_ * 9 / 144:.1f} that change")


def shadow(P, t, f, kind):
    """What a thing in the data covers on a drawing."""
    if kind == "elevation" or kind == "section":
        dx, dy = f["look"]
        out = []
        for s in t["shapes"]:
            pts = s["poly"] if "poly" in s else list(zip(s["v"][0::3], s["v"][1::3]))
            us, zs = [x * dy - y * dx for x, y in pts], heights(s)
            out.append(box(min(us), min(zs), max(us), max(zs)))
        return unary_union(out)
    return unary_union(footprints(t))


def work_shown(P, pages, man, bad):
    """What goes is hatched on a demolition drawing, and what is new is tinted on a drawing of what will be."""
    if man["profile"] != "permit-review" or len(pages) != len(man["sheets"]):
        return
    gone, new = P.building(P.default_state()).changes()
    for things, classes, demo, says in ((gone, ("gone",), True, "comes out, and no demolition drawing hatches it"), (new, ("new-face", "poche-new"), False, "is new, and no drawing marks it as new work")):
        for t in (t for t in things if t.get("shapes") and "wall" not in t):
            best = 0
            for l in man["sheets"]:
                for v in l["views"]:
                    if v["kind"] not in ("elevation", "section", "roof") or bool(v.get("demolition")) != demo or not v.get("compare"):
                        continue
                    g = shadow(P, t, v, v["kind"])
                    best = max(best, inked(pages[l["number"]], v["id"], classes).intersection(g).area / max(g.area, 1))
            if best < 0.25:
                bad("set", f"{t.get('name', t['id'])} {says}")


def tables(P, pg, bad):
    """Every row of the schedules against the data: sizes, heights, areas, status, tags, and what is an estimate."""
    cells = {}
    for t in pg.by("cell"):
        if t.d.get("row"):
            cells.setdefault((t.d["row"], t.d["col"]), []).append(t.s)
    if not cells:
        return
    cells = {k: " ".join(v) for k, v in cells.items()}
    all_ = Building(P.data, None)

    def same(row, col, value, basis, tol=0.0):
        t = cells.get((row, col), "")
        got = parse_len(t)
        if got is None or abs(got - value) > 0.51 / grain(basis, tol) + 0.01:
            bad(f"the schedule gives {row.partition(':')[2]} {col.lower()} {t or 'nothing'}, the data has {value:g} in")
        if estimated(basis) != ("±" in t):
            bad(f"the schedule gives {row.partition(':')[2]} {col.lower()} {t}: the data calls it {basis}")
    first = P.building(next(iter(P.states))).era
    for o in all_.openings:
        row, tol, floor = f"opening:{o.id}", o.raw.get("tol", 0), all_.storeys[all_.storey_at(o.z[0])]["z"]
        if cells.get((row, "TAG")) != o.tag:
            bad(f"opening {o.tag} has no row of its own in the schedule")
            continue
        same(row, "OPENING W", o.width, o.basis, tol)
        same(row, "OPENING H", o.height, o.basis_z, tol)
        if o.z[0] - floor > 0.5:
            same(row, "SILL", o.z[0] - floor, o.basis_z, tol)
        e = o.raw.get("eras")
        want = "existing, stays" if not e or len(P.states) < 2 else "remove" if e == [first] else "new"
        if cells.get((row, "STATUS")) != want:
            bad(f"the schedule says {o.tag} is {cells.get((row, 'STATUS'))!r}, the data says {want!r}")
        for k, col in (("unit", "UNIT W x H"), ("rough", "ROUGH W x H")):
            got = [parse_len(q) for q in cells.get((row, col), "").split(" x ")]
            if o.raw.get(k) and (None in got or any(abs(a - c) > 0.04 for a, c in zip(got, o.raw[k]))):
                bad(f"the schedule gives {o.tag} {col.lower()} {cells.get((row, col))}, the data has {o.raw[k][0]:g} x {o.raw[k][1]:g} in")
    b = P.building(P.default_state())
    for r in b.rooms:
        row, g = f"room:{r['id']}", Polygon(r["poly"], r.get("holes", []))
        basis = "estimated" if estimated(r.get("basis", "unknown")) or r.get("open") and not r.get("outdoor") else r["basis"]
        x0, y0, x1, y1 = g.bounds
        same(row, "SIZE X", x1 - x0, basis, r.get("tol", 0))
        same(row, "SIZE Y", y1 - y0, basis, r.get("tol", 0))
        c, cb = b.ceiling(r)
        if c:
            same(row, "CEILING", c, "estimated" if estimated(cb) else "measured")
        t = cells.get((row, "AREA"), "")
        if re.sub(r"[^\d]", "", t) != f"{g.area / 144:.0f}":
            bad(f"the schedule gives {r['name']} {t or 'no area'}, the data has {g.area / 144:.0f} SF")


def areas(P, pg, facts, bad):
    """Areas on the site plan, ceilings on a section and falls on a roof, against the data and the model."""
    number = lambda s: float(m[0].replace(",", "")) if (m := re.search(r"[\d,]+(?:\.\d+)?", s)) else None
    for t in pg.texts:
        role, f = t.d.get("role"), facts.get(t.d.get("v"))
        if role == "lot-area" and number(t.s) != round(P.lot()["poly"].area / 144):
            bad(f"the lot is printed {t.s}, the data has {P.lot()['poly'].area / 144:,.0f} SF")
        elif role == "footprint":
            b = P.building(f["state"])
            st = next(iter(b.storeys.values()))
            want = P.footprint(f["state"], st["id"], st["z"] + st.get("cut", 48))[0].area / 144
            if number(t.s) != round(want):
                bad(f"the footprint is printed {t.s}, the model has {want:.0f} SF")
        elif role == "ceiling":
            b = P.building(f["state"])
            c, basis = b.ceiling(next(r for r in b.rooms if r["id"] == t.d["room"]))
            got = parse_len(t.s.removeprefix("CLG "))
            if got is None or abs(got - c) > (0.51 if estimated(basis) else 0.04):
                bad(f"{t.s!r} in {t.d['room']}: the data has {c:g} in")
            if estimated(basis) and "±" not in t.s:
                bad(f"{t.s!r} in {t.d['room']} is an estimate and doesn't say so")
        elif role in ("slope", "flat"):
            m = P.model(f["state"]).only(show=P.mat["roof"])
            n = np.cross(m.tri[:, 1] - m.tri[:, 0], m.tri[:, 2] - m.tri[:, 0])
            up = n[(n[:, 2] > 0) & (np.linalg.norm(n, axis=1) > 288)]
            falls = 12 * np.hypot(up[:, 0], up[:, 1]) / up[:, 2]
            got = 0 if role == "flat" else number(t.s)
            if got is None or not (np.abs(falls - got) < 0.06).any():
                bad(f"{t.s!r}: no face of the roof falls like that")


def estimates(P, pg, facts, bad):
    """A number the data calls an estimate says ± wherever it is printed."""
    said = lambda t: "±" in t.s
    for t in pg.texts:
        if t.d.get("basis") and estimated(t.d["basis"]) and t.d.get("role") not in ("room",) and not said(t):
            bad(f"{t.s!r} is an estimate and doesn't say so")
    for v in pg.views.values():
        v["id"] = next(k for k, w in pg.views.items() if w is v)
        if v["kind"] in ("site", "corner"):
            continue
        b = P.building(facts[v["id"]]["state"])
        rooms = {r["id"]: r for r in b.rooms}
        for t in pg.texts:
            r = rooms.get(t.d.get("room"))
            if t.d.get("v") != v["id"] or not r:
                continue
            est = estimated(r.get("basis", "unknown")) or bool(r.get("open")) and not r.get("outdoor")
            if t.d.get("role") in ("room-size", "room-area") and est and not said(t):
                bad(f"{v['id']}: {r['name']} is not measured, but {t.s!r} is printed plain")
            if t.d.get("role") == "room-size":
                g = Polygon(r["poly"]).bounds
                got = [parse_len(q) for q in t.s.split(" x ")]
                if any(q is None or abs(q - w) > (0.51 if est else 0.26) for q, w in zip(got, (g[2] - g[0], g[3] - g[1]))):
                    bad(f"{v['id']}: {r['name']} is printed {t.s}, the data has {g[2] - g[0]:g} x {g[3] - g[1]:g} in")
        if v["kind"] in ("elevation", "section"):
            truth = {l["name"].upper(): b.ref(l["of"]) for l in P.cfg.get("levels", [])}
            for t in (t for t in pg.by("level") if t.d["for-view"] == v["id"]):
                name, _, h = t.s.partition("  ")
                z, basis = truth.get(name, (None, "measured"))
                got = parse_len(h.replace("±", ""))
                if z is not None and (got is None or abs(got - z) > 0.04):
                    bad(f"{v['id']}: level {t.s!r}, the data has {z:g} in")
                if estimated(basis) and not said(t):
                    bad(f"{v['id']}: level {name} is an estimate and doesn't say so")
        # estimated parts are drawn in the estimate's line, not a measured one
        if facts[v["id"]].get("est_seen") and not any(p["class"].startswith("est") and p["d"].get("v") == v["id"] for p in pg.paths):
            bad(f"{v['id']}: estimated parts are drawn as if they were measured")
    if any(p["class"] == "lot" for p in pg.paths) and not any("NOT A SURVEY" in t.s for t in pg.by("lot-label")):
        bad("the lot line is an estimate and doesn't say NOT A SURVEY")
    if any(p["class"] == "lot-survey" for p in pg.paths) and not P.cfg.get("lot", {}).get("survey"):
        bad("the lot line is drawn as surveyed, but no survey is named")


def words(P, pg, man, bad):
    """What the sheet claims, and what it must say."""
    flow = " ".join(t.s for t in pg.texts)
    for m in CLAIMS.finditer(flow):
        bad(f"claims {m[0]!r}: a set is prepared for review, someone else approves and seals it")
    if m := (None if P.cfg["project"].get("contact") else CONTACT.search(flow)):
        bad(f"prints contact details ({m[0]}): leave them off, or set project.contact: true")
    if (m := SURVEYED.search(flow)) and not P.cfg.get("lot", {}).get("survey"):
        bad(f"says {m[0]!r}, and no survey is named under lot:")
    low = flow.lower()
    if "not a survey" not in low or "not engineered" not in low:
        bad("doesn't say it is not a survey and not engineered")
    if man["profile"] == "permit-review" and "prepared for permit review" not in low:
        bad("doesn't say it is prepared for permit review")
    facts = {t.d["key"]: t.s for t in pg.by("fact")}
    if facts.get("DATE BUILT") != man["built"]:
        bad(f"prints build date {facts.get('DATE BUILT')}, the set was built {man['built']}")
    if facts.get("SOURCE") != man["source_sha256"][:12]:
        bad("prints another source fingerprint than the set's")
    keyed = {t.d["style-name"] for t in pg.by("key-text")}
    said = {STYLES[k].key for k in keyed}
    for c in {p["class"] for p in pg.paths}:
        if STYLES[c].key and STYLES[c].key not in said:
            bad(f"the key doesn't explain {STYLES[c].key!r}")


def crossrefs(P, pages, man, bad):
    """Every section is marked on a plan with its own sheet number; every opening has its tag and its row."""
    marks = {(p["d"]["section"], p["d"]["sheet"]) for pg in pages.values() for p in pg.by("section-mark", pg.paths)}
    b = P.building(P.default_state())
    for s in b.raw.get("sides", []):       # a side called west faces west
        to = b.compass(s["look"])
        called = "".join(q[0] for q in re.findall(r"north|south|east|west", s.get("name", "").lower())).upper()
        if to and called in COMPASS and abs((COMPASS.index(called) * 45 - to[0] + 180) % 360 - 180) > 23:
            bad("set", f"the side called {s['name']!r} faces {to[1]} by the north arrow: call it left or right, or by its true bearing")
    if gap := no_stair(b):
        first = next((l["number"] for l in man["sheets"] if l["kind"] == "cover"), None)
        if first and " ".join(gap.split()[:4]).lower() not in " ".join(t.s for t in pages[first].texts).lower():
            bad(first, "no stair joins the floors in the data, and the cover doesn't say so")
    cells = {t.s for l in man["sheets"] if l["kind"] == "schedule" for t in pages[l["number"]].by("cell")}
    for l in man["sheets"]:
        pg = pages[l["number"]]
        for v in l["views"]:
            if v["kind"] == "section" and not v.get("crop") and (v["cut"], l["number"]) not in marks:
                bad(l["number"], f"section {v['cut']} has no mark on any plan pointing to {l['number']}")
            if v["kind"] in ("plan", "roof", "site") and not pg.by("north", pg.paths):
                bad(l["number"], "has no north arrow")
            if v["kind"] == "plan":
                b = P.building(v["state"])
                tags = {t.d["opening"] for t in pg.by("opening-tag") if t.d.get("v") == v["id"]}
                for o in b.on(v["storey"], v["cut"]):
                    if o.id not in tags:
                        bad(l["number"], f"{v['id']}: opening {o.tag} is cut and has no tag")
                    if cells and o.tag not in cells:
                        bad(l["number"], f"opening {o.tag} is on the plan and not in the schedule")


def prints(P, out, man, bad):
    """The PDF is the named size at one to one; the DXF is in inches, full size, and opens clean."""
    import ezdxf
    import pypdfium2
    doc = pypdfium2.PdfDocument(out / man["pdf"])
    if len(doc) != len(man["sheets"]):
        bad("set", f"{man['pdf']} has {len(doc)} pages for {len(man['sheets'])} sheets")
    if man["built"].replace("-", "") not in doc.get_metadata_dict().get("CreationDate", ""):
        bad("set", f"{man['pdf']} says it was made on {doc.get_metadata_dict().get('CreationDate')}, the set was built {man['built']}")
    raw = pypdfium2.raw
    loose = {q.get_font().get_base_name() for i in range(len(doc)) for q in doc[i].get_objects(filter=[raw.FPDF_PAGEOBJ_TEXT]) if not raw.FPDFFont_GetIsEmbedded(q.get_font())} if hasattr(pypdfium2.PdfPage, "get_objects") else set()
    if loose:
        bad("set", f"{man['pdf']} doesn't carry its lettering ({', '.join(sorted(loose))}): it changes on a machine without that font")
    for i, l in enumerate(man["sheets"][:len(doc)]):
        w, h = doc[i].get_size()
        W, H = SIZES[l["size"]]
        if abs(w - W * 72) > 0.5 or abs(h - H * 72) > 0.5:
            bad(l["number"], f"its PDF page is {w / 72:.2f} x {h / 72:.2f} in, not {l['size']} ({W:g} x {H:g})")
        text = doc[i].get_textpage().get_text_range()
        for v in l["views"]:
            if v["scale"] in SCALES and v["scale"] not in text:
                bad(l["number"], f"its PDF doesn't print the scale {v['scale']}")
        if man["source_sha256"][:12] not in text or l["number"] not in text:
            bad(l["number"], "its PDF page is from another build")
    for l in man["sheets"]:
        dxf = ezdxf.readfile(out / f"{l['file']}.dxf")
        if dxf.header.get("$INSUNITS") != 1:
            bad(l["number"], "its DXF is not in inches")
        if dxf.header.get("$PSLTSCALE", 1) != 0:
            bad(l["number"], "its DXF scales dashes twice on the sheet: they read as solid lines")
        if dxf.audit().errors:
            bad(l["number"], f"its DXF has {len(dxf.audit().errors)} errors")
        lengths = sorted(math.dist(e.dxf.start, e.dxf.end) for e in dxf.modelspace().query('LINE[layer=="A-ANNO-DIMS"]'))
        for value in l.get("dims", []):
            if not near(np.array(lengths), value, 0.02):
                bad(l["number"], f"its DXF has no dimension line {value:g} in long: it isn't full size")


def run(P, out, source, only=None, files=True):
    """(problems, what was checked). `only`: one sheet's number, for the tests."""
    problems = []
    mf = out / "sheets.json"
    if not mf.is_file():
        return [f"no drawing set in {out}: build it first"], ""
    man = json.loads(mf.read_text())
    bad = lambda n, m: problems.append(f"{n}: {m}")
    if man["source_sha256"] != source:
        bad("set", f"stale: drawn from source {man['source_sha256'][:12]}, the sources are now {source[:12]}. Build it again")
    digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None
    if files:
        for l in man["sheets"]:
            for ext, want in l["sha256"].items():
                if digest(out / f"{l['file']}.{ext}") != want:
                    bad(l["number"], f"{l['file']}.{ext} is missing or isn't the file that was built")
        if digest(out / man["pdf"]) != man["pdf_sha256"]:
            bad("set", f"{man['pdf']} is missing or isn't the file that was built")
    omitted = {k.lower(): v for k, v in (P.cfg.get("omitted") or {}).items()}
    for name, there in required(P).items():
        if not there and not omitted.get(name):
            bad("set", f"a {man['profile']} set needs: {name}. Draw it, or say why not under omitted:")
    drawn, asked = [l["number"] for l in man["sheets"]], [s["number"] for s in P.cfg["sheets"]]
    if drawn != asked:
        bad("set", f"has sheets {', '.join(drawn)}, the sheets file asks for {', '.join(asked)}")
    pages = {l["number"]: Page(out / f"{l['file']}.svg") for l in man["sheets"] if (out / f"{l['file']}.svg").is_file()}
    axes, dims = {st: vertices(P, st) for st in P.states}, 0
    for l in man["sheets"]:
        n = l["number"]
        if n not in pages or only and n != only:
            continue
        say = lambda m, n=n: bad(n, m)
        facts = {v["id"]: v for v in l["views"]}
        layout(pages[n], say)
        scales(pages[n], say)
        dims += dimensions(P, pages[n], facts, axes, say)
        filled(P, pages[n], facts, say)
        in_place(P, pages[n], facts, say)
        removal(P, pages[n], facts, say)
        tables(P, pages[n], say)
        areas(P, pages[n], facts, say)
        estimates(P, pages[n], facts, say)
        words(P, pages[n], man, say)
    if len(pages) == len(man["sheets"]):
        crossrefs(P, pages, man, bad)
        if not only:
            work_shown(P, pages, man, bad)
        if files:
            prints(P, out, man, bad)
    kinds = [v["kind"] for l in man["sheets"] for v in l["views"]]
    return problems, (f"{len(man['sheets'])} sheets, {len(kinds)} drawings, {dims} dimensions against the model; current, complete for "
                      f"{man['profile']}, readable, to scale, estimates marked")
