"""The one place the drawing set reads diagram.json, the building as data (docs/diagrams.md).

The contract is owned by the diagrams tool; this file only reads it. If a field moves, it moves here.
Inches, right-handed, z up. A wall is a centre line and a thickness, an opening is a span `u` along its
wall, `eras` says which design states a thing belongs to (none: all of them), and `basis` says how each
number is known: measured, stated, estimated or unknown.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

from shapely.geometry import Point, Polygon

BASIS = ("measured", "stated", "estimated", "unknown")


def worst(*b):
    return max(b, key=lambda x: BASIS.index(x) if x in BASIS else 3)


def estimated(b):
    return b not in ("measured", "stated")


@dataclass
class Opening:
    id: str
    tag: str
    type: str
    works: str | None
    a: tuple                # jambs on the wall's centre line
    b: tuple
    n: tuple                # out of the building (or to the wall's left, for a partition)
    t: float
    z: tuple
    basis: str              # of its width and where it is along the wall
    basis_z: str            # of its sill and head
    outside: bool
    raw: dict

    def at(self, f, off=0.0):
        """A point f of the way along the opening, `off` inches out from the wall's centre line."""
        return (self.a[0] + f * (self.b[0] - self.a[0]) + self.n[0] * off, self.a[1] + f * (self.b[1] - self.a[1]) + self.n[1] * off)

    @property
    def width(self):
        return math.dist(self.a, self.b)

    @property
    def height(self):
        return self.z[1] - self.z[0]


class Building:
    """diagram.json as it is in one era."""

    def __init__(self, path: Path, era: str | None = None):
        self.path = path
        self.raw = json.loads(Path(path).read_text())
        if self.raw.get("format") != "diagram" or self.raw.get("version") != 1 or self.raw.get("units") != "in":
            raise SystemExit(f"{path}: not diagram.json version 1 in inches")
        self.era = era
        here = lambda rows: [t for t in rows if era is None or not t.get("eras") or era in t["eras"]]
        self.title = self.raw["title"]
        self.eras = {e["id"]: e["name"] for e in self.raw.get("eras", [])}
        self.storeys = {s["id"]: s for s in sorted(self.raw["storeys"], key=lambda s: s["z"])}
        self.rooms, self.walls = here(self.raw.get("rooms", [])), here(self.raw.get("walls", []))
        self.items, self.stairs = here(self.raw.get("items", [])), here(self.raw.get("stairs", []))
        self.cuts = {c["id"]: c for c in self.raw.get("cuts", [])}
        self.bearing = self.raw.get("frame", {}).get("up_bearing")
        by_wall = {w["id"]: w for w in self.walls}
        self.openings = [self._opening(o, by_wall.get(o.get("wall"))) for o in here(self.raw.get("openings", []))]

    def _opening(self, o, wall):
        (x0, y0), (x1, y1) = wall["line"] if wall else o["line"]
        L = math.hypot(x1 - x0, y1 - y0)
        d = ((x1 - x0) / L, (y1 - y0) / L)
        t = wall["t"] if wall else o["t"]
        a, b = ((x0 + d[0] * u, y0 + d[1] * u) for u in o["u"])
        left = (-d[1], d[0])
        c = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        storey = self.storey_at(o["z"][0])
        ins = [self.indoors((c[0] + s * left[0] * (t / 2 + 4), c[1] + s * left[1] * (t / 2 + 4)), storey) for s in (1, -1)]
        out = left if ins[1] and not ins[0] else (-left[0], -left[1]) if ins[0] and not ins[1] else left
        by, of = o.get("basis", "unknown"), o.get("basis_of", {})
        known = worst(by, of.get("u", "measured")), worst(by, of.get("sill", "measured"), of.get("head", "measured"))
        return Opening(o["id"], o.get("tag") or o["id"], o["type"], o.get("works"), a, b, out, t, tuple(o["z"]),
                       *known, ins[0] != ins[1], {**o, "dir": d})

    def storey_at(self, z):
        below = [s for s in self.storeys.values() if s["z"] <= z + 6]
        return (below[-1] if below else next(iter(self.storeys.values())))["id"]

    def indoors(self, p, storey):
        return any(Polygon(r["poly"]).buffer(1).contains(Point(p)) for r in self.rooms if r["storey"] == storey and not r.get("outdoor"))

    def faces(self, wall, look):
        """Is this wall's outside toward a reader who looks along `look`? A party wall's never is, nor a partition's."""
        (x0, y0), (x1, y1) = wall["line"]
        if abs((x1 - x0) * look[0] + (y1 - y0) * look[1]) > 1:
            return False
        off = wall["t"] / 2 + 4
        near, far = (((x0 + x1) / 2 + s * look[0] * off, (y0 + y1) / 2 + s * look[1] * off) for s in (-1, 1))
        return wall.get("type") not in ("party", "partition") and any(self.indoors(far, s) for s in self.storeys) and not any(self.indoors(near, s) for s in self.storeys)

    def on(self, storey, z):
        """The openings the plan cut at height z goes through."""
        return [o for o in self.openings if self.storey_at(o.z[0]) == storey and o.z[0] < z < o.z[1]]

    def ref(self, name):
        """A height by reference, so the sheets file never types a number: `wall:front.top`, `item:walk.top`,
        `room:porch.floor`, `storey:second`. Returns (z, basis)."""
        kind, _, rest = name.partition(":")
        id_, _, edge = rest.partition(".")
        if kind == "storey":
            return self.storeys[id_]["z"], self.storeys[id_].get("basis", "unknown")
        rows = {"wall": self.walls, "item": self.items, "room": self.rooms, "opening": [o.raw for o in self.openings]}[kind]
        t = next((r for r in rows if r["id"] in (id_, f"{id_}-existing")), None)
        if t is None:
            raise SystemExit(f"sheets: nothing called {name} in diagram.json ({self.era})")
        b = t.get("basis", "unknown")
        if kind == "room":
            f = t.get("floor", self.storeys[t["storey"]]["z"])
            c, cb = self.ceiling(t)
            return (f, b) if edge == "floor" else (f + c, cb)
        zs = list(t["z"]) if "z" in t and kind != "item" else [z for s in t["shapes"] for z in heights(s)]
        return (max(zs) if edge == "top" else min(zs)), b

    def box_of(self, name, look=None):
        """(u0, v0, u1, v1) round an opening, a room or an item, `opening:rear-door`: in a plan's x and y, or, with the
        direction an upright drawing looks along, in its page coordinates."""
        kind, _, id_ = name.partition(":")
        if kind == "opening":
            o = next((o for o in self.openings if o.id == id_), None)
            pts, zs = (o and [o.a, o.b]), (o and o.z)
            if o is None:      # an opening of the other state: a demolition note points at what is coming
                other = Building(self.path, None)
                o = next(o for o in other.openings if o.id == id_)
                pts, zs = [o.a, o.b], o.z
        else:
            t = next((t for t in {"room": self.rooms, "item": self.items}[kind] if t["id"] in (id_, f"{id_}-existing")), None)
            if t is None:
                raise SystemExit(f"sheets: nothing called {name} in diagram.json ({self.era})")
            if kind == "room":
                pts, f = t["poly"], t.get("floor", self.storeys[t["storey"]]["z"])
                zs = (f, f + (self.ceiling(t)[0] or 0))
            else:
                pts = [q for f in footprints(t) for q in f.exterior.coords]
                zs = [z for q in t["shapes"] for z in heights(q)]
        if look is None:
            return min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)
        us = [p[0] * look[1] - p[1] * look[0] for p in pts]
        return min(us), min(zs), max(us), max(zs)

    def guesses(self):
        """Boxes round every shape of everything that is estimated."""
        return self.boxes(lambda t: estimated(t.get("basis", "unknown")))

    def changing(self):
        """Boxes round every shape of everything this era has and another doesn't."""
        return self.boxes(lambda t: t.get("eras") and len(t["eras"]) < len(self.eras))

    def boxes(self, which):
        """((x0, y0, z0), (x1, y1, z1)) round the shapes of the items, stairs and openings that `which` picks."""
        out = []
        for t in [*self.items, *self.stairs, *(o.raw for o in self.openings)]:
            if which(t):
                for s in t.get("shapes", []):
                    xy = s["poly"] if "poly" in s else list(zip(s["v"][0::3], s["v"][1::3]))
                    z = heights(s)
                    out.append(((min(p[0] for p in xy), min(p[1] for p in xy), min(z)), (max(p[0] for p in xy), max(p[1] for p in xy), max(z))))
        return out

    def ceiling(self, room):
        """(height over the room's floor, basis), or (None, ...) when nobody recorded one."""
        st = self.storeys[room["storey"]]
        mine = room.get("ceiling") is not None
        t = room if mine else st
        return t.get("ceiling"), worst(t.get("basis", "unknown"), t.get("basis_of", {}).get("ceiling", "measured"))

    def climbs(self):
        """Do stairs join every storey that has rooms to the next one? The pairs that nothing joins."""
        lived = [s for s in self.storeys if any(r["storey"] == s and not r.get("outdoor") for r in self.rooms)]
        joined = {frozenset((t.get("from"), t.get("to"))) for t in self.stairs}
        return [(a, b) for a, b in zip(lived, lived[1:]) if frozenset((a, b)) not in joined]

    def compass(self, look):
        """(degrees from north, SSW) that a side faces when you look at it along `look`; None without a north."""
        if self.bearing is None:
            return None
        t = (self.bearing + math.degrees(math.atan2(-look[0], -look[1]))) % 360
        return t, "N NNE NE ENE E ESE SE SSE S SSW SW WSW W WNW NW NNW".split()[round(t / 22.5) % 16]

    def changes(self):
        """What goes and what comes, by name, from the eras."""
        gone, new = [], []
        ids = [e["id"] for e in self.raw.get("eras", [])]
        if len(ids) < 2:
            return gone, new
        for key in ("walls", "openings", "stairs", "items"):
            for t in self.raw.get(key, []):
                if t.get("eras") == [ids[0]]:
                    gone.append(t)
                elif t.get("eras") and ids[0] not in t["eras"]:
                    new.append(t)
        return gone, new


def heights(shape):
    if "v" in shape:
        return shape["v"][2::3]
    out = []
    for z in shape["z"]:
        out += [z] if isinstance(z, (int, float)) else [z[0] + z[1] * x + z[2] * y for x, y in shape["poly"]]
    return out


def footprints(t):
    """The plan outline of each of a thing's shapes."""
    out = []
    for s in t.get("shapes", []):
        if "poly" in s:
            out.append(Polygon(s["poly"], s.get("holes", [])).buffer(0))
        else:
            v, f = s["v"], s["f"]
            p = [(v[3 * i], v[3 * i + 1]) for i in f]
            tris = [Polygon(p[i:i + 3]) for i in range(0, len(p), 3)]
            out += [g for g in tris if g.area > 1e-3]
    return out
