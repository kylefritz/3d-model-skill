# /// script
# requires-python = ">=3.11"
# dependencies = ["trimesh>=4.4", "numpy>=1.26", "pyyaml>=6", "manifold3d>=4,<5"]
# ///
"""Put the house together for every kind of choice and check that the parts fit.

    uv run model/geometry.py                       # make geometry
    uv run model/geometry.py --save out/pieces     # also one .npz per scene, for tools/geometry_check.py

tools/geometry_check.py does the checking and knows nothing about this house. This file is the
adapter: it calls the same generators build.py does, names each piece slot/what#n, says what the
ground is and what moves. A second project writes its own version of this file.

The options are checked together, not only the defaults: a porch that is fine by itself can still
run into one cladding. Every pair of choices appears in some scene (and every slider at both ends).
Exceptions, each with a reason, are in model/geometry-ledger.yaml.
"""

from __future__ import annotations

import argparse
import itertools
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "model"), str(ROOT / "tools")]
import build  # noqa: E402
import geometry_check as gc  # noqa: E402

LEDGER = ROOT / "model/geometry-ledger.yaml"
MIN_PIECES = 500   # the plainest house has more; fewer means a generator stopped adding

# How the viewer moves each range option's node (site/app.js applyRanges): along -X, by the travel
# the generator returned. A new range option has to be added here, or the check refuses to run.
MOTIONS = {"door_open": (-1, 0, 0)}


class House:
    """The generators' inputs, read once."""

    def __init__(self):
        self.spec = build.resolve(build.load("house.yaml"))
        self.doors = build.resolve(build.load("doors.yaml"))
        self.opts = build.load("options.yaml")
        self.p = build.plan(self.spec)
        self.fields = {f["id"]: f for s in self.opts["sections"] for f in s["fields"]}
        self.choices = {}   # every option that changes geometry, with its values
        for k, f in self.fields.items():
            if f["kind"] == "swap":
                self.choices[k] = list(f["options"]) if "options" in f else list(self.doors)
            elif f["kind"] == "steps":
                self.choices[k] = [str(v) for v in f["values"]]
        self.parts = {}
        ranges = {k for k, f in self.fields.items() if f["kind"] == "range"}
        if ranges != set(MOTIONS):
            raise gc.InputError(f"options.yaml moves {sorted(ranges)}, but model/geometry.py MOTIONS knows {sorted(MOTIONS)}")

    def part(self, slot, *key):
        """One slot's Part, built once and shared by every scene that shows it."""
        if (slot, *key) not in self.parts:
            self.parts[slot, *key] = self._make(slot, *key)
        return self.parts[slot, *key]

    def _make(self, slot, *key):
        spec, p, claddings = self.spec, self.p, self.choices["cladding"]
        if slot == "house":
            return build.shell(spec, p)
        if slot == "cladding":
            part = build.Part()
            for j, wall in enumerate(build.walls(spec, p)):   # the seeds build.py uses, so these are the shingles it ships
                build.CLADDING[key[0]](part, wall, spec, seed=claddings.index(key[0]) * 10 + j)
            return part
        if slot == "porch":
            part = build.Part()
            build.porch(part, build.porch_variant(spec, *key), p)
            return part
        door, cladding = key
        if slot == "rear":
            return build.rear(spec, p, self.doors[door], cladding, seed=100 + claddings.index(cladding))
        return build.door_part(spec, p, self.doors[door], self.part("rear", door, cladding)[1])

    def scene(self, name, c, **motion) -> gc.Scene:
        """The house with one set of choices, as the viewer would load it."""
        door, travel = self.part("door", c["door"], c["cladding"])
        slots = {"house": self.part("house"), "cladding": self.part("cladding", c["cladding"]),
                 "porch": self.part("porch", c["porch_pitch"], c["rail_height"], c["porch_depth"]),
                 "rear": self.part("rear", c["door"], c["cladding"])[0], "door": door}
        pieces = []
        for slot, part in slots.items():
            for node, q in [("", part), *part.nodes.items()]:
                for what, material, mesh in q.pieces:
                    pieces.append(gc.Piece(f"{slot}/{node + '/' if node else ''}{what}", mesh.vertices, mesh.faces,
                                           material=material, layer=slot, group=f"{slot}/{node or what}",
                                           ground=what in ("ground", "street")))
        motions = []
        for k, axis in MOTIONS.items():
            f = self.fields[k]
            if travel and f["node"] in part.nodes:
                full = travel * f["max"] / 100
                motions.append(gc.Motion(k, [f"door/{f['node']}/*"], axis, travel=full, start=f["min"] / f["max"], **motion))
            elif self.doors[c["door"]].get("unit"):   # no motion means nothing swept, and that reads as "it opens"
                raise gc.InputError(f"{c['door']} is a door that opens, but its part has "
                                    + (f"no node {f['node']!r}" if travel else "no travel") + f", so {k} would move nothing")
        return gc.Scene(gc.unique_ids(pieces), "in", name, motions, min_pieces=MIN_PIECES)


def covering(choices) -> list:
    """Few sets of choices in which every pair of values appears together at least once. Greedy, and
    the same answer every time. All of them would be 768 houses; this is 22."""
    keys = list(choices)
    pairs = {((a, x), (b, y)) for a, b in itertools.combinations(keys, 2) for x in choices[a] for y in choices[b]}
    out = []
    while pairs:
        (a, x), (b, y) = min(pairs)
        row = {a: x, b: y}
        for k in keys:
            if k not in row:
                new = lambda v: sum((((o, row[o]), (k, v)) in pairs) or (((k, v), (o, row[o])) in pairs) for o in row)
                row[k] = max(choices[k], key=new)   # the first of the best: max() keeps order
        pairs -= {((a, row[a]), (b, row[b])) for a, b in itertools.combinations(keys, 2)}
        out.append(row)
    return out


def scenes(house) -> list:
    """The two states the viewer opens on, then enough others to cover every pair of choices."""
    default = {k: str(house.fields[k]["default"]) for k in house.choices}
    existing = {k: str(house.opts["existing"][k]) for k in house.choices}
    out = [house.scene("proposed", default), house.scene("existing", existing)]
    for c in covering(house.choices):
        if c not in (default, existing):
            out.append(house.scene(" ".join(c.values()), c))
    return out


def exported(house, report):
    """The pieces above are the generators' own. This opens each GLB the viewer will load and looks for
    each of them there: same material, same place to a thousandth of an inch, same total volume. So a
    piece lost, moved, or turned inside out on the way to the file shows."""
    rels = {("house",): "model/house.glb"}
    for (slot, *key) in house.parts:
        if slot != "house":
            names = {"cladding": ["cladding"], "porch": ["porch_pitch", "rail_height", "porch_depth"]}.get(slot, ["door", "cladding"])
            rels[slot, *key] = house.opts["slots"][slot].format(**dict(zip(names, key)))
    size = lambda pieces, units: sum(x.man.volume() for x in gc.validate(gc.Scene(pieces, units))[0])

    def boxes(pieces, scale):
        out = {}
        for x in pieces:
            out.setdefault(x.material, []).append(np.concatenate([x.verts.min(0), x.verts.max(0)]) * scale)
        return {m: np.array(b) for m, b in out.items()}

    def astray(a, b):
        """How many boxes of a have no box of b in the same place."""
        return sum(int((np.abs(b[m][None] - v[:, None]).max(2).min(1) > 0.001).sum()) if m in b else len(v) for m, v in a.items())

    done = set()
    for key, rel in rels.items():
        path = build.SITE / rel
        if rel in done:
            continue   # a door is one file whatever the cladding around it
        done.add(rel)
        part = house.parts[key][0] if key[0] in ("rear", "door") else house.parts[key]
        made = [gc.Piece(f"{i}", m.vertices, m.faces, material=mat) for i, (_, mat, m) in enumerate(x for q in (part, *part.nodes.values()) for x in q.pieces)]
        if not path.exists():
            report.findings.append(gc.Finding("input", rel, "", f"{rel} isn't built: run model/build.py"))
            continue
        read = gc.load_glb(path).pieces
        a, b = size(made, "in"), size(read, "m")
        if len(made) != len(read) or abs(a - b) > 1e-4 * a:
            report.findings.append(gc.Finding("input", rel, "", f"{rel} holds {len(read)} solids, {b:.6g} in3; the generators make {len(made)}, {a:.6g} in3"))
            continue
        ours, theirs = boxes(made, 1), boxes(read, gc.INCHES["m"])
        lost = max(astray(ours, theirs), astray(theirs, ours))
        if lost:
            report.findings.append(gc.Finding("input", rel, "", f"{rel} has {lost} of its {len(read)} solids in another place, or in another material, than the generators put them"))
    return len(done)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--json", default=str(ROOT / "out/geometry.json"))
    ap.add_argument("--save", metavar="DIR", help="write each scene as .npz for tools/geometry_check.py")
    a = ap.parse_args()
    try:
        house = House()
        todo = scenes(house)
        if a.save:
            Path(a.save).mkdir(parents=True, exist_ok=True)
            for s in todo:
                gc.save_pieces(Path(a.save) / f"{s.name.replace(' ', '-')}.npz", s.pieces, s.units, name=s.name,
                               motions=s.motions, min_pieces=s.min_pieces)
        report = gc.check(todo, gc.load_ledger(LEDGER), strict=True)
        files = exported(house, report)
    except gc.InputError as e:
        print(f"geometry: {e}", file=sys.stderr)
        return 2
    Path(a.json).parent.mkdir(parents=True, exist_ok=True)
    Path(a.json).write_text(json.dumps(report.to_json(), indent=1) + "\n")
    print(report.text())
    print(f"     {files} built GLBs hold the same solids in the same places" if not any(f.a.endswith(".glb") for f in report.findings) else "     the built GLBs don't match")
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
