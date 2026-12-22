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
    basis: str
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
        return Opening(o["id"], o.get("tag") or o["id"], o["type"], o.get("works"), a, b, out, t, tuple(o["z"]),
                       worst(o.get("basis", "unknown"), o.get("basis_of", {}).get("u", "measured")), ins[0] != ins[1], {**o, "dir": d})

    def storey_at(self, z):
        below = [s for s in self.storeys.values() if s["z"] <= z + 6]
        return (below[-1] if below else next(iter(self.storeys.values())))["id"]

    def indoors(self, p, storey):
        return any(Polygon(r["poly"]).buffer(1).contains(Point(p)) for r in self.rooms if r["storey"] == storey and not r.get("outdoor"))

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
            return (f if edge == "floor" else f + t["ceiling"]), b
        zs = list(t["z"]) if "z" in t and kind != "item" else [z for s in t["shapes"] for z in heights(s)]
        return (max(zs) if edge == "top" else min(zs)), b

    def guesses(self):
        """Boxes round every shape of everything that is estimated: ((x0, y0, z0), (x1, y1, z1))."""
        out = []
        for t in [*self.items, *self.stairs]:
            if estimated(t.get("basis", "unknown")):
                for s in t.get("shapes", []):
                    xy = s["poly"] if "poly" in s else list(zip(s["v"][0::3], s["v"][1::3]))
                    z = heights(s)
                    out.append(((min(p[0] for p in xy), min(p[1] for p in xy), min(z)), (max(p[0] for p in xy), max(p[1] for p in xy), max(z))))
        return out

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
