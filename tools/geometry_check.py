# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy>=1.26", "manifold3d>=4,<5", "pyyaml>=6", "trimesh>=4.4"]
# ///
# numpy and manifold3d are all the checks need. pyyaml is only for a .yaml ledger or motion file and
# trimesh only for reading a .glb; both are imported where they are used, so a project that vendors
# this file and keeps to Python and JSON can leave them out.
"""Does the model hold together? Parts that run into each other, parts that float, moving parts
that hit something on the way, and faces that flicker because two of them share a plane.

    uv run tools/geometry_check.py pieces.npz --ledger ledger.yaml --json report.json
    uv run tools/geometry_check.py house.glb --ground 'ground*' --min-pieces 200

One file, no imports from this repo: copy it into another project and feed it that project's own
pieces (docs/geometry-check.md). It checks solids one at a time, so give it the parts as the
generator makes them, before they are merged by material.

Geometry (vertices, travel, ground height) is in the units the run declares, "in" or "m", Z up.
Tolerances, limits and everything reported as a size are in inches; a reported location is in the
run's own units so you can go and look at it.

Exit code: 0 clean, 1 something failed, 2 the input or the ledger couldn't be read.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import struct
import sys
import time
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

import numpy as np

# manifold3d is imported on first use, so Blender's Python can import this file to call save_pieces()
# without having the kernel installed.
_kernel = None

INCHES = {"in": 1.0, "m": 1 / 0.0254}


def _m3d():
    global _kernel
    if _kernel is None:
        try:
            import manifold3d
        except ImportError as e:
            raise InputError("the checks need manifold3d: uv run --with 'manifold3d>=4,<5' ...") from e
        if not hasattr(manifold3d, "ManifoldError"):
            # 3.x returns volume 0 for a broken mesh instead of raising, which reads as "no overlap"
            raise InputError("manifold3d 4 or newer is required: 3.x reports a broken mesh as empty instead of failing")
        _kernel = manifold3d
    return _kernel


class InputError(Exception):
    """The input can't be checked at all. Never the same thing as a clean result."""


# ---------------------------------------------------------------- what you hand it

@dataclass
class Piece:
    """One part: a closed solid, faces wound outward.

    ground       it is the ground, or is fixed to something outside the model
    attached_to  for a thing hung across a real air gap: {"to": "wall*", "max_gap": 2.0} (inches).
                 A pattern on its own allows 1". Listed on every run.
    sheet        an open surface on purpose (terrain, a decal). Not tested as a solid, and listed.

    A piece made of several loose bodies is checked body by body: "fence (body 2)" has to stand on
    something too. A pattern that matches the piece matches its bodies."""
    id: str
    verts: np.ndarray
    faces: np.ndarray
    material: str = ""
    layer: str = ""
    group: str = ""
    ground: bool = False
    attached_to: object = None
    sheet: bool = False
    part_of: str = ""   # set by validate(): the piece a loose body came from


@dataclass
class Expect:
    """A contact a motion is allowed to make, up to max_volume: without the limit, "the latch sits in
    the strike" would also excuse the whole door going through the frame. `reason` says why; `kind`
    "known" is a real defect that isn't fixed yet and is printed every run."""
    a: str
    b: str
    reason: str
    kind: str = "intended"
    max_volume: float | None = None   # in3, required


@dataclass
class Motion:
    """Pieces that move together, from `start` (0) to the full travel.

    slide: axis=(x, y, z), travel=distance in run units.
    hinge: point=(x, y, z) on the hinge line in run units, axis, angle=degrees (right-handed)."""
    name: str
    moves: list
    axis: tuple
    travel: float | None = None
    point: tuple | None = None
    angle: float | None = None
    start: float = 0.0
    expect: list = field(default_factory=list)
    step: float = 1.0                 # inches the far tip moves between poses


@dataclass
class Clearance:
    """A gap someone asked for: every piece matching `a` stays `min_gap` inches from every `b`."""
    a: str
    b: str
    min_gap: float
    reason: str


@dataclass
class Tol:
    """Inches, square inches, cubic inches."""
    volume: float = 0.01       # an overlap needs more than this much volume...
    thickness: float = 1 / 16  # ...and to be deeper than this, or than half of the thinner part
    contact: float = 1 / 16    # closer than this counts as touching
    plane: float = 0.01        # two faces this close to one plane flicker
    area: float = 0.5          # and it takes this much of them to see it


@dataclass
class Scene:
    """Everything one run checks."""
    pieces: list
    units: str = "in"
    name: str = ""
    motions: list = field(default_factory=list)
    clearances: list = field(default_factory=list)
    ground_z: object = None    # a height, or f(xyz Nx3) -> heights, in run units: what meets it is standing on it
    min_pieces: int = 1        # fewer solids than this means the export broke
    size_ft: tuple = (6, 1200) # how long its longest side can be. Outside that, the units are probably wrong


def unique_ids(pieces):
    """Number repeated ids in order: fence, fence -> fence#1, fence#2. A ledger names pieces by id,
    so two pieces can't share one."""
    count, seen = {}, {}
    for p in pieces:
        count[p.id] = count.get(p.id, 0) + 1
    for p in pieces:
        if count[p.id] > 1:
            seen[p.id] = seen.get(p.id, 0) + 1
            p.id = f"{p.id}#{seen[p.id]}"
    return pieces


# ---------------------------------------------------------------- files

def save_pieces(path, pieces, units="in", *, name="", motions=(), clearances=(), ground_z=None, min_pieces=1, size_ft=Scene.size_ft):
    """Write pieces to one .npz: flat vertex and face arrays, and a JSON string for the rest. Needs
    only numpy, so a Blender script can call it and leave the checking to uv."""
    if units not in INCHES:
        raise InputError(f"units must be one of {sorted(INCHES)}, got {units!r}")
    if callable(ground_z):
        raise InputError("a ground_z function can't be saved: save the terrain as a height, or call check() in Python")
    pieces = list(pieces)
    V = [np.asarray(p.verts, float).reshape(-1, 3) for p in pieces]
    F = [np.asarray(p.faces, np.int64).reshape(-1, 3) for p in pieces]
    meta = {
        "format": "geometry-check-1", "units": units, "name": name, "ground_z": ground_z, "min_pieces": min_pieces, "size_ft": list(size_ft),
        "motions": [asdict(m) for m in motions], "clearances": [asdict(c) for c in clearances],
        "pieces": [{"id": p.id, "material": p.material, "layer": p.layer, "group": p.group, "ground": bool(p.ground),
                    "attached_to": _attach(p.attached_to), "sheet": bool(p.sheet), "nv": len(v), "nf": len(f)}
                   for p, v, f in zip(pieces, V, F)],
    }
    with open(path, "wb") as fh:   # an open file, or numpy adds .npz to a name without it
        np.savez_compressed(fh, verts=np.concatenate(V) if V else np.zeros((0, 3)),
                            faces=np.concatenate(F) if F else np.zeros((0, 3), np.int64),
                            meta=np.array(json.dumps(meta, default=float)))


def load_pieces(path) -> Scene:
    try:
        z = np.load(path, allow_pickle=False)
        verts, faces, meta = z["verts"], z["faces"], json.loads(str(z["meta"]))
    except Exception as e:  # noqa: BLE001  whatever went wrong, the file isn't one of ours
        raise InputError(f"{path}: not a pieces file from save_pieces() ({e})") from e
    if meta.get("format") != "geometry-check-1":
        raise InputError(f"{path}: unknown format {meta.get('format')!r}")
    if sum(m["nv"] for m in meta["pieces"]) != len(verts) or sum(m["nf"] for m in meta["pieces"]) != len(faces):
        raise InputError(f"{path}: the piece list doesn't add up to the arrays; the file is damaged")
    pieces, v0, f0 = [], 0, 0
    for m in meta["pieces"]:
        nv, nf = m.pop("nv"), m.pop("nf")
        pieces.append(Piece(verts=verts[v0:v0 + nv], faces=faces[f0:f0 + nf], **m))
        v0, f0 = v0 + nv, f0 + nf
    return Scene(pieces, meta["units"], meta["name"], motions_from(meta["motions"]),
                 [Clearance(**c) for c in meta["clearances"]], meta["ground_z"], meta["min_pieces"],
                 tuple(meta.get("size_ft", Scene.size_ft)))


def motions_from(rows) -> list:
    """Motions from plain dicts (a motion file, or the interchange file)."""
    out = []
    for r in rows:
        r = dict(r)
        r["expect"] = [e if isinstance(e, Expect) else Expect(**e) for e in r.get("expect") or []]
        out.append(Motion(**r))
    return out


# What a GLB can be packed with that a plain reader sees as zeros, or as nothing.
_PACKED = {"KHR_draco_mesh_compression": "Draco", "EXT_meshopt_compression": "meshopt", "KHR_meshopt_compression": "meshopt"}


# Extensions a file can require without moving a vertex. Any other one is refused: this reader would
# skip it, and place, count or scale the parts wrong without a word.
_LOOKS_ONLY = ("KHR_materials_", "KHR_texture_", "EXT_texture_", "KHR_lights_punctual")


def _refuse_misread(path, doc):
    """What a plain reader loads without an error, in the wrong place."""
    used, required = doc.get("extensionsUsed", []), doc.get("extensionsRequired", [])
    moves = sorted({e for e in required if not e.startswith(_LOOKS_ONLY)} | ({"EXT_mesh_gpu_instancing", "KHR_mesh_quantization"} & set(used)))
    prims = [p for m in doc.get("meshes", []) for p in m["primitives"]]
    read = [doc["accessors"][i] for p in prims for i in (p["attributes"]["POSITION"], p.get("indices")) if i is not None]
    if any("sparse" in a for a in read):
        moves.append("sparse accessors")
    if any(doc["accessors"][p["attributes"]["POSITION"]]["componentType"] != 5126 for p in prims):
        moves.append("positions that aren't floats")
    if any("skin" in n and "mesh" in n for n in doc.get("nodes", [])):
        moves.append("skinned meshes")
    if any(any(w or []) for w in (x.get("weights") for x in [*doc.get("nodes", []), *doc.get("meshes", [])])):
        moves.append("morph weights")
    if moves:
        raise InputError(f"{path}: uses {', '.join(moves)}, which this reader would misplace without an error. "
                         "Check the plain GLB, before that step")


def load_glb(path, *, ground=(), sheets=(), z_up=False, min_pieces=1) -> Scene:
    """Pieces from a GLB, in meters, turned Z up (z_up=True if the file already is). Ids are node
    names; a node holding several separate bodies becomes name#1, name#2...  A second best: a file
    merged by material has lost the part names, and parts that share corners can fuse."""
    data = Path(path).read_bytes()
    if data[:4] != b"glTF":
        raise InputError(f"{path}: not a GLB" + (" (a Git LFS pointer: run git lfs pull)" if data.startswith(b"version https://git-lfs") else ""))
    try:
        return _read_glb(path, data, ground, sheets, z_up, min_pieces)
    except InputError:
        raise
    except Exception as e:  # noqa: BLE001  a damaged file fails somewhere in the parsing, and that isn't a finding
        raise InputError(f"{path}: can't be read ({type(e).__name__}: {e})") from e


def _read_glb(path, data, ground, sheets, z_up, min_pieces):
    if len(data) < 20 or struct.unpack("<I", data[8:12])[0] != len(data):
        raise InputError(f"{path}: cut short, or damaged: it is {len(data)} bytes and its header says otherwise")
    doc = json.loads(data[20:20 + struct.unpack("<I", data[12:16])[0]])
    packed = {_PACKED[e] for e in [*doc.get("extensionsUsed", []), *doc.get("extensionsRequired", [])] if e in _PACKED}
    if packed:
        raise InputError(f"{path}: {' and '.join(sorted(packed))}-compressed, which this reader can't decode. "
                         "Check the uncompressed GLB, before the packing step (or: npx @gltf-transform/cli copy in.glb out.glb)")
    _refuse_misread(path, doc)
    try:
        import trimesh
    except ImportError as e:
        raise InputError("reading a GLB needs trimesh: uv run --with trimesh ...") from e
    scene = trimesh.load(path, file_type="glb", force="scene", process=False)
    want = sum(_triangles(doc, prim) for n in doc.get("nodes", []) if "mesh" in n for prim in doc["meshes"][n["mesh"]]["primitives"])
    pieces, got = [], 0
    for node in scene.graph.nodes_geometry:
        T, geom = scene.graph[node]
        g = scene.geometry[geom]
        if not hasattr(g, "faces"):
            continue   # points and lines have no solid to check
        v = np.asarray(g.vertices, float) @ T[:3, :3].T + T[:3, 3]
        if not len(v) or not np.ptp(v, axis=0).any():
            raise InputError(f"{path}: {node} loaded as all zeros: packed or damaged")
        if not z_up:
            v = np.column_stack([v[:, 0], -v[:, 2], v[:, 1]])
        f = np.asarray(g.faces, np.int64)
        got += len(f)
        if np.linalg.det(T[:3, :3]) < 0:
            f = f[:, ::-1]   # a mirrored node turns its faces inside out
        material = getattr(getattr(g.visual, "material", None), "name", None) or ""
        bodies = _bodies(v, f)
        for i, (bv, bf) in enumerate(bodies, 1):
            pid = f"{node}#{i}" if len(bodies) > 1 else str(node)
            pieces.append(Piece(pid, bv, bf, material=material, group=str(node),
                                ground=any(_glob(p).fullmatch(pid) for p in ground),
                                sheet=any(_glob(p).fullmatch(pid) for p in sheets)))
    if got != want or not got:
        raise InputError(f"{path}: read {got} triangles, the file lists {want}: part of it didn't load")
    return Scene(pieces, "m", Path(path).name, min_pieces=min_pieces)


def _triangles(doc, prim):
    n = doc["accessors"][prim["indices"] if "indices" in prim else prim["attributes"]["POSITION"]]["count"]
    mode = prim.get("mode", 4)
    return n // 3 if mode == 4 else max(0, n - 2) if mode in (5, 6) else 0


def _bodies(v, f):
    """Split a mesh into separate bodies. A GLB repeats a vertex for every face normal, so sew it
    first: the kernel's merge() pairs up open edges, and decompose() then keeps two boxes that
    share an edge apart."""
    k = _m3d()
    try:
        sewn = k.Mesh64(vert_properties=np.ascontiguousarray(v), tri_verts=np.ascontiguousarray(f.astype(np.uint64))).merge()
        whole = k.Manifold(sewn)
        meshes = [b.to_mesh64() for b in whole.decompose()]
        if meshes and _all_there(v, f, whole):
            return [(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts, np.int64)) for m in meshes]
    except k.ManifoldError:   # some body in here isn't closed: split by shared corners, and let validate() say which
        pass
    v, f = _weld(v, f)
    label = _components(len(v), np.concatenate([f[:, :2], f[:, 1:]]))[f[:, 0]] if len(f) else np.zeros(0, int)
    out = []
    for c in np.unique(label):
        used, idx = np.unique(f[label == c], return_inverse=True)
        out.append((v[used], idx.reshape(-1, 3)))
    return out or [(v, f)]


def _all_there(v, f, man):
    """The kernel drops a flap with no thickness without saying so: its area goes missing."""
    t = v[f]
    area = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1).sum() / 2
    return abs(area - man.surface_area()) <= 1e-6 * area


def _components(n, edges):
    """Label n nodes by connected component."""
    parent = np.arange(n)
    if len(edges):
        a, b = np.asarray(edges, np.int64).T
        while True:   # hook the larger label to the smaller, then flatten: a few rounds even for big meshes
            la, lb = parent[a], parent[b]
            if (la == lb).all():
                break
            np.minimum.at(parent, np.maximum(la, lb), np.minimum(la, lb))
            while (parent[parent] != parent).any():
                parent = parent[parent]
    return parent


def _weld(v, f):
    """Join vertices at exactly the same place."""
    u, idx = np.unique(v, axis=0, return_inverse=True)
    f = idx.reshape(-1)[f]
    return u, f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])]


# ---------------------------------------------------------------- names and the ledger

def _glob(pattern):
    # not fnmatch: its [] are character classes, and part names have brackets in them
    return re.compile("".join(".*" if c == "*" else "." if c == "?" else re.escape(c) for c in pattern), re.S)


def matches(piece, pattern) -> bool:
    """`*` and `?` match an id; prefix material:, layer: or group: to match that instead."""
    m = re.match(r"(material|layer|group):(.*)", pattern, re.S)
    if m:
        return bool(_glob(m[2]).fullmatch(getattr(piece, m[1])))
    g = _glob(pattern)
    return bool(g.fullmatch(piece.id) or (piece.part_of and g.fullmatch(piece.part_of)))


def _bare(pattern):
    """Names nothing: `*`, but also `*/*` and `*#*`, which match every piece just the same."""
    return not re.search(r"\w", re.sub(r"^(material|layer|group):", "", pattern))


def _number(v, what, least=0.0):
    """NaN compares false with everything, so one in a limit turns a check off without a word."""
    if isinstance(v, bool) or not isinstance(v, (int, float, np.number)) or not math.isfinite(v) or v < least:
        raise InputError(f"{what} must be a number" + (f", {least:g} or more" if least > -math.inf else "") + f"; got {v!r}")
    return float(v)


def _attach(a):
    if not a:
        return None
    if isinstance(a, str):
        a = {"to": a, "max_gap": 1.0}
    if isinstance(a, (tuple, list)):
        a = dict(zip(("to", "max_gap"), a))
    if not isinstance(a, dict) or set(a) != {"to", "max_gap"} or not isinstance(a["to"], str):
        raise InputError(f"attached_to is a name, or {{'to': name, 'max_gap': inches}}; got {a!r}")
    if _bare(a["to"]):
        raise InputError(f"attached_to {a['to']!r} would hang it from anything; name what holds it")
    return {"to": a["to"], "max_gap": _number(a["max_gap"], "attached_to max_gap")}


LIMITS = {"max_volume": "overlap", "max_area": "coplanar", "max_gap": "support"}


@dataclass
class Entry:
    a: str
    b: str
    kind: str
    reason: str
    max_volume: float | None = None   # in3, excuses an overlap up to this big
    max_area: float | None = None     # in2, excuses faces in one plane
    max_gap: float | None = None      # in, excuses a floating part this far from what should hold it
    max_depth: float | None = None    # in, with max_volume: no deeper than this either
    same_group: bool = False          # only where both pieces are in one group (a window's own corner)
    used: dict = field(default_factory=dict)   # limit -> how many findings it excused

    def label(self):
        return f"{self.a} x {self.b}"


class Ledger:
    """The exceptions someone looked at, each with a reason and a size. `intended` is how the thing
    is meant to be. `known` is a real defect not fixed yet, and is printed on every run."""

    def __init__(self, rows=(), source="ledger"):
        self.source, self.entries = source, []
        for i, r in enumerate(rows or [], 1):
            at = f"{source} entry {i}"
            if not isinstance(r, dict):
                raise InputError(f"{at}: expected a mapping, got {r!r}")
            extra = set(r) - {"a", "b", "kind", "reason", "same_group", "max_depth", *LIMITS}
            if extra:
                raise InputError(f"{at}: unknown key {', '.join(sorted(extra))}")
            for k in ("a", "b", "reason"):
                if not isinstance(r.get(k), str) or not r[k].strip():
                    raise InputError(f"{at}: needs {k}")
            if r.get("kind") not in ("intended", "known"):
                raise InputError(f"{at} ({r['a']} x {r['b']}): kind must be intended or known, got {r.get('kind')!r}")
            if _bare(r["a"]) and _bare(r["b"]):
                raise InputError(f"{at}: {r['a']} x {r['b']} excuses everything; name at least one side")
            limits = {k: r[k] for k in LIMITS if r.get(k) is not None}
            if not limits:
                raise InputError(f"{at} ({r['a']} x {r['b']}): needs a limit: {', '.join(LIMITS)}")
            if r.get("max_depth") is not None:
                if "max_volume" not in limits:
                    raise InputError(f"{at} ({r['a']} x {r['b']}): max_depth goes with max_volume")
                limits["max_depth"] = r["max_depth"]
            for k, v in limits.items():
                _number(v, f"{at} ({r['a']} x {r['b']}): {k}")
            self.entries.append(Entry(**r))

    def judge(self, f, a, b, limit, size):
        """Set a finding's status from the entries that name this pair."""
        over = None
        for e in self.entries:
            allowed = getattr(e, limit)
            if allowed is None or (e.same_group and not (a.group and a.group == b.group)):
                continue
            if not ((matches(a, e.a) and matches(b, e.b)) or (matches(a, e.b) and matches(b, e.a))):
                continue
            e.used[limit] = e.used.get(limit, 0) + 1
            deep = limit == "max_volume" and e.max_depth is not None and (f.thickness or 0) > e.max_depth + 0.001
            if size <= allowed + 0.01 and not deep:   # room for the ledger's own rounding
                f.status, f.reason = e.kind, e.reason
                return
            over = over or (f"{e.max_depth:g} in deep" if deep else f"{allowed:g}")
        if over is not None:
            f.message += f"; {self.source} allows {over}, so it has grown"

    def stale(self):
        return [f"{e.label()}: {k} {getattr(e, k):g} matches nothing any more ({e.reason})"
                for e in self.entries for k in LIMITS if getattr(e, k) is not None and not e.used.get(k)]


def _read(path):
    text = Path(path).read_text()
    if str(path).endswith((".yaml", ".yml")):
        try:
            import yaml
        except ImportError as e:
            raise InputError(f"{path}: reading YAML needs pyyaml (uv run --with pyyaml ...), or write it as JSON") from e
        try:
            return yaml.safe_load(text)
        except yaml.YAMLError as e:
            raise InputError(f"{path}: {e}") from e
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise InputError(f"{path}: {e}") from e


def load_ledger(path) -> Ledger:
    """A YAML or JSON list of entries (or a mapping with `entries:`)."""
    doc = _read(path)
    if isinstance(doc, dict) and set(doc) != {"entries"}:
        raise InputError(f"{path}: expected a list, or a mapping with `entries:`; got {', '.join(map(str, doc))}")
    rows = doc["entries"] if isinstance(doc, dict) else doc
    if rows is not None and not isinstance(rows, list):
        raise InputError(f"{path}: expected a list of entries")
    return Ledger(rows, Path(path).name)


# ---------------------------------------------------------------- findings

@dataclass
class Finding:
    check: str                 # input, overlap, coplanar, support, motion, clearance
    a: str
    b: str
    message: str
    status: str = "fail"       # fail, known, intended, note
    reason: str = ""
    volume: float | None = None      # in3
    thickness: float | None = None   # in
    area: float | None = None        # in2
    gap: float | None = None         # in
    at: list | None = None           # where, in run units
    position: float | None = None    # motion: fraction of the travel where it first happens
    scene: str = ""


@dataclass
class Report:
    findings: list = field(default_factory=list)
    skipped: list = field(default_factory=list)   # open sheets: seen, not tested as solids
    hung: list = field(default_factory=list)      # held up only by an attached_to, with the gap
    stale: list = field(default_factory=list)     # ledger entries that excuse nothing now
    size: tuple = (0.0, 0.0, 0.0)                 # feet, x y z: the quickest way to see the units are right
    small: int = 0                                # overlaps under tolerance
    solids: int = 0
    scenes: int = 0
    poses: int = 0
    seconds: float = 0.0
    strict: bool = False

    def by(self, status):
        return [f for f in self.findings if f.status == status]

    @property
    def ok(self):
        return bool(self.scenes) and not self.by("fail") and not (self.strict and self.stale)

    def to_json(self):
        d = {k: v for k, v in asdict(self).items() if k != "findings"}
        d["ok"] = self.ok
        d["counts"] = {s: len(self.by(s)) for s in ("fail", "known", "intended", "note")}
        d["findings"] = [{k: v for k, v in asdict(f).items() if v is not None and v != ""} for f in self.findings]
        return d

    def text(self, limit=40):
        """What a person reads: failures and known defects in full, repeats folded, the rest counted."""
        out = []
        for status, tag in (("fail", "FAIL"), ("known", "KNOWN"), ("note", "note")):
            folded = {}
            for f in self.by(status):
                stem = lambda s: re.sub(r"#\d+| \(body \d+\)", "", s)
                folded.setdefault((f.check, stem(f.a), stem(f.b)), []).append(f)
            rows = list(folded.values())
            for fs in rows[:limit]:
                worst = max(fs, key=lambda f: (f.volume or 0, f.area or 0, f.gap or 0))
                out.append(f"{tag} {worst.check}: {worst.message}" + (f" [{worst.scene}]" if worst.scene else "")
                           + (f" (and {len(fs) - 1} more like it)" if len(fs) > 1 else "")
                           + (f"  -- {worst.reason}" if worst.reason else ""))
            if len(rows) > limit:
                out.append(f"{tag} ... {len(rows) - limit} more kinds (all of them are in the JSON report)")
        out += [f"{'FAIL' if self.strict else 'STALE'} ledger: {s}" for s in self.stale]
        if self.skipped:
            shown = ", ".join(self.skipped[:8]) + (f" and {len(self.skipped) - 8} more" if len(self.skipped) > 8 else "")
            out.append(f"skipped, open sheets not tested as solids: {shown}")
        if self.hung:
            out.append("hung across air: " + ", ".join(self.hung[:8]) + (f" and {len(self.hung) - 8} more" if len(self.hung) > 8 else ""))
        out.append("size " + " x ".join(f"{x:.3g}" for x in self.size) + " ft (x, y, z)")
        out.append(f"{'ok  ' if self.ok else 'FAILED'} {self.solids} solids in {self.scenes} scene{'s' * (self.scenes != 1)}"
                   + (f", {self.poses} motion poses" if self.poses else "") + f": {len(self.by('fail'))} failing, "
                   f"{len(self.by('known'))} known, {len(self.by('intended'))} intended, {len(self.stale)} stale, "
                   f"{self.small} under tolerance, {self.seconds:.1f} s")
        return "\n".join(out)


# ---------------------------------------------------------------- solids

class _Solid:
    """A piece as the kernel sees it, in inches."""

    def __init__(self, piece, verts, man, key):
        self.piece, self.verts, self.man, self.key = piece, verts, man, key
        self.lo, self.hi = verts.min(0), verts.max(0)
        self._convex = self._tris = self._thick = None

    @property
    def thick(self):
        """How thick it is at its thickest, as an overlap is measured."""
        if self._thick is None:
            self._thick = _measure(self.man)[1]
        return self._thick

    @property
    def convex(self):
        if self._convex is None:
            self._convex = abs(self.man.hull().volume() - self.man.volume()) <= 1e-6 * self.man.volume()
        return self._convex

    @property
    def tris(self):
        """(corners Mx3x3, unit normals Mx3), slivers dropped."""
        if self._tris is None:
            t = self.verts[np.asarray(self.piece.faces, np.int64)]
            n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
            size = np.linalg.norm(n, axis=1)
            keep = size > 1e-9
            self._tris = t[keep], n[keep] / size[keep, None]
        return self._tris


def _manifold(v, f):
    k = _m3d()
    return k.Manifold(k.Mesh64(vert_properties=np.ascontiguousarray(v), tri_verts=np.ascontiguousarray(f.astype(np.uint64))))


def _why_open(v, f):
    """Say what is wrong with a mesh the kernel refused, in terms of its edges."""
    _, f = _weld(v, f)
    if not len(f):
        return "it has no faces with any area"
    e = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    _, n = np.unique(np.sort(e, axis=1), axis=0, return_counts=True)
    _, directed = np.unique(e, axis=0, return_counts=True)
    if (n == 1).any():
        return f"open mesh, {(n == 1).sum()} loose edges: close it, or mark it sheet=True if it is meant to be a surface"
    if (n > 2).any():
        return f"non-manifold, {(n > 2).sum()} edges shared by more than two faces: two solids in one piece, split them"
    if (directed > 1).any():
        return "some faces are wound the wrong way round"
    return "not a closed solid"


def validate(scene, report=None, cache=None):
    """Turn pieces into solids. Returns (solids, sheets); everything that isn't a sound closed solid
    or a declared sheet becomes an `input` failure, because a mesh the kernel can't use would
    otherwise overlap nothing, touch nothing and look clean."""
    report = Report() if report is None else report
    cache = {} if cache is None else cache
    if scene.units not in INCHES:
        raise InputError(f"units must be one of {sorted(INCHES)}, got {scene.units!r}")
    s = INCHES[scene.units]
    bad = lambda pid, msg: report.findings.append(Finding("input", pid, "", f"{pid}: {msg}" if pid else msg, scene=scene.name))
    size = _number(scene.size_ft[0], "size_ft"), _number(scene.size_ft[1], "size_ft")
    solids, sheets, ids, whole, corners = [], [], set(), 0, []
    for p in scene.pieces:
        if p.id in ids:
            bad(p.id, "two pieces have this id, so a ledger entry could mean either (unique_ids() numbers them)")
        ids.add(p.id)
        v, f = np.asarray(p.verts, float), np.asarray(p.faces)
        if v.ndim != 2 or v.shape[1:] != (3,) or f.ndim != 2 or f.shape[1:] != (3,) or not len(v) or not len(f):
            bad(p.id, f"empty, or not Nx3 vertices and Mx3 triangles (got {v.shape} and {f.shape})")
            continue
        if not np.isfinite(v).all():
            bad(p.id, "has a vertex that isn't a number")
            continue
        f = f.astype(np.int64)
        if f.min() < 0 or f.max() >= len(v):
            bad(p.id, "a face points at a vertex that isn't there")
            continue
        v = v * s
        key = hashlib.sha1(v.tobytes() + f.tobytes()).hexdigest()
        if key not in cache:
            cache[key] = _solid_or_reason(v, f)
        bodies, why = cache[key]
        corners += [v.min(0), v.max(0)]
        if p.sheet:
            if bodies:
                bad(p.id, "marked sheet=True but it is a closed solid: a sheet isn't tested, so take the mark off")
                continue
            report.skipped.append(p.id)
            sheets.append(_Solid(p, v, None, key))
        elif not bodies:
            bad(p.id, why)
        else:
            whole += 1
            if len(bodies) == 1:
                solids.append(_Solid(p, v, bodies[0], key))
                continue
            for i, b in enumerate(bodies, 1):   # each on its own: a good post would hide the one beside it that floats
                m = b.to_mesh64()
                bv, bf = np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts, np.int64)
                q = replace(p, id=f"{p.id} (body {i})", verts=bv / s, faces=bf, group=p.group or p.id, part_of=p.id)
                solids.append(_Solid(q, bv, b, f"{key}/{i}"))
    if not scene.pieces:
        bad("", "no pieces at all: the export or the reader broke")
    elif not solids:
        bad("", "no solid to check: every piece is a sheet or broken")
    if whole < _number(scene.min_pieces, "min_pieces"):
        bad("", f"{whole} solids, expected at least {scene.min_pieces}: part of the model is missing")
    if corners:
        report.size = tuple(round(float(x), 3) for x in np.ptp(corners, axis=0) / 12)
        if not size[0] <= max(report.size) <= size[1]:
            bad("", f"the model is {' x '.join(f'{x:.3g}' for x in report.size)} ft, and its longest side should be {size[0]:g} to {size[1]:g}: "
                    f"are its numbers really in {scene.units!r}? If it is that size, set size_ft")
    return solids, sheets


def _solid_or_reason(v, f):
    """([one solid per loose body], "") or ([], what is wrong)."""
    man = None
    for vv, ff in ((v, f), _weld(v, f)):   # as given, then sewn: exporters repeat a vertex for each face
        try:
            man = _manifold(vv, ff)
            break
        except _m3d().ManifoldError:
            continue
    if man is None or man.is_empty():
        return [], _why_open(v, f)
    bodies = man.decompose()
    if any(b.volume() <= 0 for b in bodies):
        return [], "inside out: its volume is negative, so its faces are wound inward"
    if man.volume() < 1e-9:
        return [], "has no volume"
    if not _all_there(v, f, man):
        return [], "part of it is flat, two faces back to back with nothing between them: give it a thickness, or make it a sheet"
    return ([man] if len(bodies) == 1 else bodies), ""


def _near(lo, hi, lo2=None, hi2=None, pad=0.0):
    """Index pairs of boxes that come within `pad`: i < j in one set, or (i in A, j in B)."""
    two = lo2 is not None
    if not two:
        lo2, hi2 = lo, hi
    if not len(lo) or not len(lo2):
        return np.zeros((0, 2), int)
    # sort B by its low x; for each A, everything starting before A ends is a candidate
    order = np.argsort(lo2[:, 0], kind="stable")
    starts = lo2[order, 0]
    ends = np.searchsorted(starts, hi[:, 0] + pad, side="right")
    out = []
    for i0 in range(0, len(lo), 512):   # in blocks, so a big scene doesn't expand to every pair at once
        n = ends[i0:i0 + 512]
        i = np.repeat(np.arange(i0, i0 + len(n)), n)
        j = order[np.concatenate([np.arange(k) for k in n])] if n.sum() else np.zeros(0, int)
        keep = (hi2[j] + pad >= lo[i]).all(1) & (lo2[j] - pad <= hi[i]).all(1)
        if not two:
            keep &= i < j
        out.append(np.column_stack([i[keep], j[keep]]))
    pairs = np.concatenate(out)
    if not two:
        pairs = pairs[np.lexsort((pairs[:, 1], pairs[:, 0]))]
    return pairs


def _measure(inter):
    """(volume, depth, where) of an intersection. Depth is taken at its thickest place, never as an
    average: a panel that skims a wall and has one peg deep in it is as deep as the peg. For a convex
    body that is the narrowest way across it. For any other it is the biggest ball that fits, so a
    thin shell round a corner reads as thin."""
    best, at = 0.0, None
    for b in inter.decompose():
        m = b.to_mesh64()
        v = np.asarray(m.vert_properties)[:, :3]
        t = v[np.asarray(m.tri_verts, np.int64)]
        n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        size = np.linalg.norm(n, axis=1)
        t, n = t[size > 1e-12], n[size > 1e-12] / size[size > 1e-12, None]
        if not len(t):
            continue
        faces = np.unique(np.round(n, 4), axis=0)
        where = (v.min(0) + v.max(0)) / 2
        if len(t) <= 2000 and _is_convex(v, t, n):
            thick = np.ptp(v @ np.vstack([np.eye(3), faces]).T, axis=0).min()
        else:
            thick, where = _ball(v, t, n)
        if at is None or thick > best:
            best, at = float(thick), where
    return inter.volume(), best, at


def _is_convex(v, t, n):
    off = (t[:, 0] * n).sum(1)
    return bool((v @ n.T - off <= 1e-6 * max(1.0, np.ptp(v, axis=0).max())).all())


def _nearest(x, t):
    """The closest point of the triangles t to each x: (distance, point)."""
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    n /= np.linalg.norm(n, axis=1)[:, None]
    h = ((x[:, None] - t[None, :, 0]) * n).sum(2)
    flat = x[:, None] - h[..., None] * n
    inside = np.ones(h.shape, bool)
    points, dist = [flat], [None]
    for k in range(3):
        a, e = t[:, k], t[:, (k + 1) % 3] - t[:, k]
        inside &= (np.cross(e, flat - a) * n).sum(2) >= 0
        along = np.clip(((x[:, None] - a) * e).sum(2) / (e * e).sum(1), 0, 1)
        points.append(a + along[..., None] * e)
        dist.append(np.linalg.norm(x[:, None] - points[-1], axis=2))
    dist[0] = np.where(inside, np.abs(h), np.inf)
    dist, points = np.stack(dist), np.stack(points)          # 4 kinds of nearest point x N x M
    k, j = np.unravel_index(np.argmin(dist.transpose(1, 0, 2).reshape(len(x), -1), axis=1), (4, len(t)))
    i = np.arange(len(x))
    return dist[k, i, j], points[k, i, j]


def _walk(at, best, t):
    """Move a ball that fits to where it can grow. A step is less than its own radius, so it can't
    leave the solid."""
    ways = np.array([[x, y, z] for x in (-1, 0, 1) for y in (-1, 0, 1) for z in (-1, 0, 1) if x or y or z], float)
    ways /= np.linalg.norm(ways, axis=1)[:, None]
    step = best * 0.9
    for _ in range(100):
        if step <= best * 0.01 or not best:
            break
        gap, _hit = _nearest(at + step * ways, t)
        if gap.max() > best * (1 + 1e-6):
            at, best = at + step * ways[gap.argmax()], float(gap.max())
        else:
            step /= 2
    return best, at


def _inside(x, t):
    """Is the point x inside the closed mesh? By how much of the sky its triangles cover, seen from x."""
    a, b, c = (t - x).transpose(1, 0, 2)
    la, lb, lc = (np.linalg.norm(k, axis=1) for k in (a, b, c))
    over = (a * np.cross(b, c)).sum(1)
    under = la * lb * lc + (a * b).sum(1) * lc + (b * c).sum(1) * la + (c * a).sum(1) * lb
    return np.arctan2(over, under).sum() > np.pi      # 2 pi inside, 0 outside


def _ball(v, t, n):
    """(diameter, middle) of about the biggest ball inside a closed mesh. From points on every face,
    push a ball inward until it touches another face; then walk the best one to where it fits best."""
    p = np.concatenate([t.mean(1), *((t[:, k] + t[:, (k + 1) % 3]) / 2 for k in range(3))])
    m = np.tile(n, (4, 1))
    # no vertex can be inside the ball, which bounds it from above: the hopeless starts are never tried
    some, bound = v[::max(1, len(v) // 512)], np.empty(len(p))
    for i in range(0, len(p), 4096):
        w = p[i:i + 4096, None] - some
        down = (w * m[i:i + 4096, None]).sum(2)
        bound[i:i + 4096] = np.where(down > 1e-9, (w * w).sum(2) / np.maximum(2 * down, 1e-12), np.inf).min(1)
    bound = np.minimum(bound, np.ptp(v, axis=0).min() / 2)
    order, best, at = np.argsort(-bound, kind="stable"), 0.0, v.mean(0)
    for i in range(0, len(order), 32):
        k = order[i:i + 32]
        k = k[bound[k] > best * 1.02]
        if not len(k):
            break
        q, d, r = p[k], m[k], bound[k].copy()
        for _ in range(40):
            live = np.flatnonzero(r > best)   # a ball already smaller than the best one is no use
            if not len(live):
                break
            gap, hit = _nearest(q[live] - r[live, None] * d[live], t)
            w = q[live] - hit
            down = (w * d[live]).sum(1)
            smaller = (gap < r[live] * (1 - 1e-6)) & (down > 0)
            if not smaller.any():
                break
            r[live] = np.where(smaller, np.minimum(r[live], (w * w).sum(1) / np.maximum(2 * down, 1e-12)), r[live])
        # At an edge thinner than about 0.08 degrees the far face is too close to the near one to stop
        # the ball, which is then left outside the solid. Such a start says nothing, so try the next.
        for j in np.argsort(-r, kind="stable"):
            if r[j] <= best:
                break
            if _inside(q[j] - r[j] * d[j], t):
                best, at = _walk(q[j] - r[j] * d[j], float(r[j]), t)
    return 2 * best, at


def _counts(vol, deep, a_vol, b_vol, a, b, tol):
    """Is an overlap more than a skim? 1/16" is nothing to a wall and all there is of a sheet of
    glass, so for a thin part it is half its own thickness. One part inside another always counts."""
    if vol >= 0.999 * min(a_vol, b_vol):
        return True
    return vol > tol.volume and (deep > tol.thickness or deep > min(a.thick, b.thick) / 2)


def _pair(cache, a, b):
    """(volume, thickness, middle) of what two solids share, remembered by shape and place: an option
    set is checked in many combinations and most of the house is in all of them."""
    key = (a.key, b.key)
    if key not in cache:
        inter = a.man ^ b.man
        vol = inter.volume()
        cache[key] = _measure(inter) if vol > 1e-7 else (0.0, 0.0, None)
    return cache[key]


def _where(at, s):
    return None if at is None else [round(float(x) / s, 3) for x in at]


def _spot(at, s, units):
    return "" if at is None else " at (" + ", ".join(f"{x:g}" for x in _where(at, s)) + f") {units}"


# ---------------------------------------------------------------- the checks

def overlaps(scene, solids, sheets, report, ledger, tol, cache):
    """Pairs that share volume, and pairs with faces in one plane."""
    s = INCHES[scene.units]
    lo, hi = np.array([x.lo for x in solids]).reshape(-1, 3), np.array([x.hi for x in solids]).reshape(-1, 3)
    for i, j in _near(lo, hi):
        a, b = solids[i], solids[j]
        vol, thick, at = _pair(cache, a, b)
        if vol <= 1e-7:
            continue
        if _counts(vol, thick, a.man.volume(), b.man.volume(), a, b, tol):
            f = Finding("overlap", a.piece.id, b.piece.id,
                        f"{a.piece.id} runs into {b.piece.id}: {vol:.4g} in3, {thick:.3g} in deep{_spot(at, s, scene.units)}",
                        volume=round(vol, 4), thickness=round(thick, 4), at=_where(at, s), scene=scene.name)
            ledger.judge(f, a.piece, b.piece, "max_volume", vol)
            report.findings.append(f)
        else:
            report.small += 1
        # two faces looking the same way in one plane means the solids share what's behind them, so
        # only pairs that overlap can flicker
        _coplanar(scene, a, b, solids, lo, hi, report, ledger, tol, cache)
    if sheets:
        slo, shi = np.array([x.lo for x in sheets]), np.array([x.hi for x in sheets])
        for i, j in _near(slo, shi, lo, hi, tol.plane):
            _coplanar(scene, sheets[i], solids[j], solids, lo, hi, report, ledger, tol, cache)
        for i, j in _near(slo, shi, pad=tol.plane):
            _coplanar(scene, sheets[i], sheets[j], solids, lo, hi, report, ledger, tol, cache)


def _coplanar(scene, a, b, solids, lo, hi, report, ledger, tol, cache):
    key = ("plane", a.key, b.key)
    if key not in cache:
        cache[key] = _shared_planes(a, b, tol)
    if sum(r.area() for *_, r in cache[key]) <= tol.area:
        return
    area, at, biggest = 0.0, None, 0.0
    for n, d, flat, region in cache[key]:
        # a third solid pressed against the shared face hides it (the back of siding, a wall's foot)
        x0, y0, x1, y1 = region.bounds()
        corners = n * d + np.array([[x, y] for x in (x0, x1) for y in (y0, y1)]) @ flat.T
        for k in np.flatnonzero((lo <= corners.max(0) + tol.plane).all(1) & (hi >= corners.min(0) - tol.plane).all(1)):
            if solids[k] is a or solids[k] is b:
                continue
            t, m = solids[k].tris
            on = (m @ n < -0.99999) & (np.abs(t[:, 0] @ n - d) <= tol.plane)
            if on.any():
                region = region - _m3d().CrossSection(_ccw(t[on] @ flat))
        if region.offset(-tol.thickness / 2, _m3d().JoinType.Miter).is_empty():
            continue   # a strip too narrow to see: two parts that meet a hair deep
        size = region.area()
        area += size
        if size > biggest:
            x0, y0, x1, y1 = region.bounds()
            biggest, at = size, n * d + flat @ np.array([(x0 + x1) / 2, (y0 + y1) / 2])
    if area <= tol.area:
        return
    s = INCHES[scene.units]
    one = bool(a.piece.part_of) and a.piece.part_of == b.piece.part_of   # two bodies of one piece look alike
    same = one or (bool(a.piece.material) and a.piece.material == b.piece.material)
    f = Finding("coplanar", a.piece.id, b.piece.id,
                f"{a.piece.id} and {b.piece.id} have {area:.4g} in2 of face in one plane"
                + (f", both {a.piece.material or 'one piece'}" if same else ", so they flicker") + _spot(at, s, scene.units),
                area=round(area, 3), at=_where(at, s), scene=scene.name)
    if same:   # one color over itself doesn't show; it is still a joint nobody thought about
        f.status = "note"
    ledger.judge(f, a.piece, b.piece, "max_area", area)
    report.findings.append(f)


def _shared_planes(a, b, tol):
    """Where a face of each lies in one plane, looking the same way (either way for a sheet, which
    is seen from both sides): a list of (normal, offset, 3x2 axes of the plane, region in it)."""
    lo, hi = np.maximum(a.lo, b.lo) - tol.plane, np.minimum(a.hi, b.hi) + tol.plane
    mid = (lo + hi) / 2
    sides = []
    for x in (a, b):
        t, n = x.tris
        keep = (t.max(1) >= lo).all(1) & (t.min(1) <= hi).all(1)
        t, n = t[keep], n[keep]
        sides.append((t, n, ((t[:, 0] - mid) * n).sum(1)))   # offsets from the middle, so a tiny tilt stays tiny
    (ta, na, da), (tb, nb, _) = sides
    if not len(ta) or not len(tb):
        return []
    either = a.man is None or b.man is None
    out = []
    _, first, group = np.unique(np.round(np.column_stack([na, da]), 4), axis=0, return_index=True, return_inverse=True)
    group = group.reshape(-1)
    CS = _m3d().CrossSection
    for g, i in enumerate(first):
        n = na[i]
        dot = nb @ n
        near = (np.abs(dot) if either else dot) > 0.99999
        near &= np.abs((tb[:, 0] - mid) @ n - da[i]) <= tol.plane
        if not near.any():
            continue
        u = np.cross(n, np.eye(3)[np.argmin(np.abs(n))])
        u /= np.linalg.norm(u)
        flat = np.column_stack([u, np.cross(n, u)])
        region = CS(_ccw(ta[group == g] @ flat)) ^ CS(_ccw(tb[near] @ flat))
        if region.area() > 1e-6:
            out.append((n, float(ta[i, 0] @ n), flat, region))
    return out


def _ccw(tris):
    d, e = tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]
    area = d[:, 0] * e[:, 1] - d[:, 1] * e[:, 0]
    tris = np.where(area[:, None, None] < 0, tris[:, ::-1], tris)
    return [np.ascontiguousarray(t) for t in tris]


def support(scene, solids, report, ledger, tol, cache):
    """Everything has to touch something that touches something that touches the ground."""
    s = INCHES[scene.units]
    n = len(solids)
    if not n:
        return
    lo, hi = np.array([x.lo for x in solids]), np.array([x.hi for x in solids])
    edges = []
    for i, j in _near(lo, hi, pad=tol.contact):
        a, b = solids[i], solids[j]
        key = ("touch", a.key, b.key)
        if key not in cache:
            cache[key] = _pair(cache, a, b)[0] > 0 or a.man.min_gap(b.man, 2 * tol.contact) < tol.contact
        if cache[key]:
            edges.append((i, j))
    fail = lambda a, b, msg, **kw: report.findings.append(Finding("support", a, b, msg, scene=scene.name, **kw))
    hung = {}   # an edge across a gap someone declared. One for the piece: a lamp's shade hangs, its bulb is in the shade
    for i, x in enumerate(solids):
        if x.piece.attached_to:
            hung.setdefault(x.piece.part_of or x.piece.id, []).append(i)
    for name, own in hung.items():
        want = _attach(solids[own[0]].piece.attached_to)
        targets = [j for j, y in enumerate(solids) if j not in own and matches(y.piece, want["to"])]
        if not targets:
            fail(name, want["to"], f"{name} is attached to {want['to']}, which isn't in the model")
            continue
        reach = want["max_gap"] + 12
        gap, i, j = min((solids[i].man.min_gap(solids[j].man, reach), i, j) for i in own for j in targets)
        if gap <= want["max_gap"] + 1e-6:
            edges.append((i, j))
            if gap >= tol.contact:
                report.hung.append(f"{name} {gap:.3g} in from {solids[j].piece.id}")
        else:
            fail(name, solids[j].piece.id, f"{name} is {'over ' if gap >= reach else ''}{gap:.3g} in from "
                 f"{solids[j].piece.id}; its attached_to allows {want['max_gap']:g}", gap=round(gap, 4))
    grounded = np.array([x.piece.ground for x in solids])
    if scene.ground_z is not None:
        for i, x in enumerate(solids):   # it has to meet the surface: a lamp in a cellar is below grade and held up by nothing
            z = np.asarray(scene.ground_z(x.verts / s), float) * s if callable(scene.ground_z) else _number(scene.ground_z, "ground_z", -math.inf) * s
            up = x.verts[:, 2] - z
            if not np.isfinite(up).all():
                raise InputError(f"ground_z has no height under {x.piece.id}")
            grounded[i] |= bool(up.min() <= tol.contact and up.max() >= -tol.contact)
    if not grounded.any():
        fail("", "", "nothing is marked as ground (ground=True on a piece, or ground_z), so everything floats")
        return
    label = _components(n, edges)
    held = np.isin(label, np.unique(label[grounded]))
    for c in np.unique(label[~held]):
        part = np.flatnonzero(label == c)
        # the nearest thing that is held up, for the message and for the ledger
        P, Q = part, np.flatnonzero(held)
        d = np.maximum(0, np.maximum(lo[P][:, None] - hi[Q][None], lo[Q][None] - hi[P][:, None]))
        d = np.linalg.norm(d, axis=2)
        gap, i, j = math.inf, P[0], Q[0]
        for k in np.argsort(d, axis=None, kind="stable")[:200]:
            pi, qi = np.unravel_index(k, d.shape)
            if d[pi, qi] >= gap:
                break
            g = solids[P[pi]].man.min_gap(solids[Q[qi]].man, d[pi, qi] + 24)
            if g < gap:
                gap, i, j = g, P[pi], Q[qi]
        a, b = solids[i].piece, solids[j].piece
        more = f" and {len(part) - 1} pieces joined to it" if len(part) > 1 else ""
        f = Finding("support", a.id, b.id, f"{a.id}{more} floats: {gap:.3g} in from {b.id}, the nearest thing that is held up"
                    + _spot((solids[i].lo + solids[i].hi) / 2, s, scene.units),
                    gap=round(float(gap), 4), at=_where((solids[i].lo + solids[i].hi) / 2, s), scene=scene.name)
        ledger.judge(f, a, b, "max_gap", gap)
        report.findings.append(f)


def clearances(scene, solids, report):
    """Gaps someone asked for. Nothing else in this file looks at how close is too close."""
    for c in scene.clearances:
        _number(c.min_gap, f"clearance {c.a} to {c.b}: min_gap")
        A, B = [x for x in solids if matches(x.piece, c.a)], [x for x in solids if matches(x.piece, c.b)]
        if not A or not B:
            report.findings.append(Finding("clearance", c.a, c.b, f"clearance {c.a} to {c.b} names nothing in the model", scene=scene.name))
            continue
        for a in A:
            for b in B:
                if a is b:
                    continue
                gap = a.man.min_gap(b.man, c.min_gap + 1)
                if gap < c.min_gap - 1e-6:
                    report.findings.append(Finding("clearance", a.piece.id, b.piece.id,
                        f"{a.piece.id} is {gap:.3g} in from {b.piece.id}, wants {c.min_gap:g} ({c.reason})", gap=round(gap, 4), scene=scene.name))


def _pose(m, s, t):
    """3x4 transform, in inches, with the motion at fraction t."""
    axis = np.asarray(m.axis, float)
    axis = axis / np.linalg.norm(axis)
    if m.travel is not None:
        return np.column_stack([np.eye(3), axis * m.travel * s * t])
    a = math.radians(m.angle) * t
    K = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    R = np.eye(3) + math.sin(a) * K + (1 - math.cos(a)) * (K @ K)
    p = np.asarray(m.point, float) * s
    return np.column_stack([R, p - R @ p])


def _swept(x, A, B, obstacles):
    """The space a piece passes through between two poses. For a convex piece that is the hull of
    both. A hull would fill the inside of an L, so any other piece is its own body plus the hull of
    each of its triangles at both poses: whatever a solid sweeps, its surface sweeps."""
    k = _m3d()
    a = x.man.transform(A)
    if x.convex:
        return k.Manifold.batch_hull([a, x.man.transform(B)])
    t = x.tris[0]
    both = np.concatenate([t @ A[:, :3].T + A[:, 3], t @ B[:, :3].T + B[:, 3]], axis=1)
    lo, hi = both.min(1), both.max(1)
    keep = np.zeros(len(t), bool)
    for olo, ohi in obstacles:
        keep |= ((lo <= ohi) & (hi >= olo)).all(1)
    hulls = [h for h in (k.Manifold.hull_points(np.ascontiguousarray(p)) for p in both[keep]) if not h.is_empty()]
    return k.Manifold.batch_boolean([a, *hulls], k.OpType.Add)


def sweep(scene, motion, solids, report, tol):
    """Move the pieces from one end to the other: every pose, and the space between each pose and the
    next, so a thin post can't fall between two poses. A contact is excused only by name, also one
    that is already there at rest."""
    m, s = motion, INCHES[scene.units]
    fail = lambda msg, **kw: report.findings.append(Finding("motion", kw.pop("a", m.name), kw.pop("b", ""), f"{m.name}: {msg}", scene=scene.name, **kw))
    slide = m.travel is not None
    if slide == (m.angle is not None) or (not slide and m.point is None) or not np.linalg.norm(m.axis) > 0:
        fail("needs an axis, and travel (a slide) or point and angle (a hinge)")
        return
    for v, what in ((m.step, "step"), (m.start, "start"), *((x, "axis") for x in m.axis),
                    *(((m.travel, "travel"),) if slide else ((m.angle, "angle"), *((x, "point") for x in m.point)))):
        _number(v, f"motion {m.name}: {what}", 0 if what in ("step", "start") else -math.inf)
    if not m.step or m.start > 1:
        raise InputError(f"motion {m.name}: step has to be more than 0, and start is a fraction of the travel")
    for e in m.expect:
        if e.max_volume is None:
            fail(f"expected contact {e.a} x {e.b} needs max_volume (in3), or it would excuse any collision between them")
            return
        _number(e.max_volume, f"motion {m.name}: expected contact {e.a} x {e.b}: max_volume")
        if not e.reason.strip() or e.kind not in ("intended", "known") or (_bare(e.a) and _bare(e.b)):
            fail(f"expected contact {e.a} x {e.b} needs a reason, a kind of intended or known, and a name on at least one side")
            return
    moving = [x for x in solids if any(matches(x.piece, p) for p in m.moves)]
    still = [x for x in solids if not any(matches(x.piece, p) for p in m.moves)]
    if not moving or not still:
        fail(f"moves {', '.join(m.moves)}, which matches {len(moving)} of {len(solids)} solids")
        return
    lost = [p for p in m.moves if not any(matches(x.piece, p) for x in moving)]
    if lost:
        fail(f"moves {', '.join(lost)}, which isn't in the model")
        return
    corners = np.concatenate([x.verts for x in moving])
    if slide:
        tip, arc = abs(m.travel * s) * abs(1 - m.start), 0.0
    else:
        axis = np.asarray(m.axis, float) / np.linalg.norm(m.axis)
        r = np.linalg.norm(np.cross(corners - np.asarray(m.point, float) * s, axis), axis=1).max()
        arc = abs(math.radians(m.angle) * (1 - m.start))
        tip = r * arc
    if tip < 1e-6:
        fail("doesn't move: its travel is zero")
        return
    n = math.ceil(tip / m.step)
    if arc:
        # a hull cuts the corner off an arc by r(1 - cos(step / 2)): keep that under 1/200"
        n = max(n, math.ceil(arc / (2 * math.acos(max(-1.0, 1 - 0.005 / max(r, 0.005))))))
    n = min(max(n, 1), 2000)
    ts = np.linspace(m.start, 1.0, n + 1)
    T = [_pose(m, s, t) for t in ts]
    lo, hi = np.array([x.lo for x in still]), np.array([x.hi for x in still])
    worst, expected_used = {}, set()

    def test(x, body, box, t, posed):
        for j in np.flatnonzero(((lo <= box[1] + 0.01) & (hi >= box[0] - 0.01)).all(1)):
            inter = body ^ still[j].man
            if inter.volume() <= 1e-7:
                continue
            vol, thick, at = _measure(inter)
            if not _counts(vol, thick, body.volume(), still[j].man.volume(), x, still[j], tol):
                continue
            key = (x.piece.id, still[j].piece.id)
            w = worst.setdefault(key, {"t": t, "posed": posed, "vol": 0, "thick": 0, "at": at, "x": x, "y": still[j]})
            if posed and not w["posed"]:
                w.update(t=t, posed=True)
            if vol > w["vol"]:
                w.update(vol=vol, thick=thick)

    for x in moving:
        V = [x.verts @ P[:, :3].T + P[:, 3] for P in T]
        L, H = np.array([v.min(0) for v in V]), np.array([v.max(0) for v in V])
        for i, t in enumerate(ts):
            if ((lo <= H[i] + 0.01) & (hi >= L[i] - 0.01)).all(1).any():
                test(x, x.man.transform(T[i]), (L[i], H[i]), t, True)
            if i == n:
                break
            box = np.minimum(L[i], L[i + 1]), np.maximum(H[i], H[i + 1])
            near = np.flatnonzero(((lo <= box[1] + 0.01) & (hi >= box[0] - 0.01)).all(1))
            if len(near):
                test(x, _swept(x, T[i], T[i + 1], [(lo[j], hi[j]) for j in near]), box, (t + ts[i + 1]) / 2, False)
    report.poses += n + 1
    for w in worst.values():
        a, b = w["x"].piece, w["y"].piece
        far = f"{m.travel * w['t']:.4g} {scene.units} of travel" if slide else f"{m.angle * w['t']:.4g} deg"
        when = "at rest" if w["t"] == m.start else f"from {far}" if w["posed"] else f"between two poses, near {far}"
        f = Finding("motion", a.id, b.id, f"{m.name}: {a.id} hits {b.id} {when}, up to {w['vol']:.4g} in3, "
                    f"{w['thick']:.3g} in deep{_spot(w['at'], s, scene.units)}", volume=round(w["vol"], 4),
                    thickness=round(w["thick"], 4), at=_where(w["at"], s), position=round(float(w["t"]), 4), scene=scene.name)
        for i, e in enumerate(m.expect):
            if (matches(a, e.a) and matches(b, e.b)) or (matches(a, e.b) and matches(b, e.a)):
                expected_used.add(i)
                if w["vol"] <= e.max_volume + 0.01:
                    f.status, f.reason = e.kind, e.reason
                    break
                f.message += f"; {e.max_volume:g} was expected"
        report.findings.append(f)
    for i, e in enumerate(m.expect):
        if i not in expected_used:
            report.stale.append(f"{m.name}: expected contact {e.a} x {e.b} never happens ({e.reason})")


# ---------------------------------------------------------------- running it

def check(scenes, ledger=None, tol=None, strict=False) -> Report:
    """Check one Scene, or a list of them (one per combination of options). Findings that repeat in
    several scenes are reported once, for the first, and a ledger entry is stale only if no scene
    needs it. `strict` makes stale entries fail."""
    t0 = time.time()
    scenes = [scenes] if isinstance(scenes, Scene) else list(scenes)
    ledger, tol, cache = ledger or Ledger(), tol or Tol(), {}
    for k, v in asdict(tol).items():
        _number(v, f"tolerance {k}")
    total = Report(strict=strict)
    if not scenes:
        total.findings.append(Finding("input", "", "", "no scenes to check"))
    seen, stale = {}, {}
    for sc in scenes:
        r = Report()
        solids, sheets = validate(sc, r, cache)
        overlaps(sc, solids, sheets, r, ledger, tol, cache)
        support(sc, solids, r, ledger, tol, cache)
        clearances(sc, solids, r)
        for m in sc.motions:
            sweep(sc, m, solids, r, tol)
        for f in r.findings:
            key = (f.check, f.a, f.b, f.message, f.status)
            if key not in seen:
                seen[key] = True
                total.findings.append(f)
        for line in r.stale:
            stale[line] = stale.get(line, 0) + 1
        total.skipped += [x for x in r.skipped if x not in total.skipped]
        total.hung += [x for x in r.hung if x not in total.hung]
        total.size = tuple(max(a, b) for a, b in zip(total.size, r.size))
        total.small += r.small
        total.solids += len(solids)
        total.poses += r.poses
        total.scenes += 1
    # an expected contact is stale when no scene with that motion had it
    runs = {}
    for sc in scenes:
        for m in sc.motions:
            for e in m.expect:
                line = f"{m.name}: expected contact {e.a} x {e.b} never happens ({e.reason})"
                runs[line] = runs.get(line, 0) + 1
    total.stale = ledger.stale() + [line for line, k in stale.items() if k == runs.get(line)]
    total.seconds = round(time.time() - t0, 2)
    return total


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Check a model's parts for overlaps, floating parts, collisions in motion and flickering faces.")
    ap.add_argument("file", help="a pieces .npz from save_pieces(), or a .glb")
    ap.add_argument("--ledger", help="YAML or JSON list of exceptions")
    ap.add_argument("--motions", help="YAML or JSON list of motions, added to the ones in the file")
    ap.add_argument("--ground-z", type=float, help="ground height in the file's units: what meets it is standing on it")
    ap.add_argument("--ground", action="append", default=[], metavar="PATTERN", help="pieces that are the ground (repeatable)")
    ap.add_argument("--sheet", action="append", default=[], metavar="PATTERN", help="pieces that are open surfaces on purpose (repeatable)")
    ap.add_argument("--z-up", action="store_true", help="the GLB is already Z up")
    ap.add_argument("--min-pieces", type=int, help="fail with fewer solids than this")
    ap.add_argument("--size-ft", type=float, nargs=2, metavar=("MIN", "MAX"), help="how long the longest side can be (default %g %g); outside it the units are wrong" % Scene.size_ft)
    ap.add_argument("--min-volume", type=float, default=Tol.volume, help="in3 (default %(default)s)")
    ap.add_argument("--min-thickness", type=float, default=Tol.thickness, help="in (default %(default)s)")
    ap.add_argument("--contact", type=float, default=Tol.contact, help="in; closer than this touches (default %(default)s)")
    ap.add_argument("--json", metavar="FILE", help="write the full report here")
    ap.add_argument("--strict", action="store_true", help="a ledger entry that matches nothing fails")
    a = ap.parse_args(argv)
    try:
        if not Path(a.file).exists():
            raise InputError(f"{a.file}: no such file")
        if a.file.lower().endswith(".glb"):
            scene = load_glb(a.file, ground=a.ground, sheets=a.sheet, z_up=a.z_up)
        else:
            scene = load_pieces(a.file)
            for p in scene.pieces:
                p.ground = p.ground or any(matches(p, x) for x in a.ground)
                p.sheet = p.sheet or any(matches(p, x) for x in a.sheet)
        if a.ground_z is not None:
            scene.ground_z = a.ground_z
        if a.min_pieces is not None:
            scene.min_pieces = a.min_pieces
        if a.size_ft is not None:
            scene.size_ft = tuple(a.size_ft)
        if a.motions:
            scene.motions += motions_from(_read(a.motions) or [])
        ledger = load_ledger(a.ledger) if a.ledger else None
        report = check(scene, ledger, Tol(a.min_volume, a.min_thickness, a.contact), a.strict)
    except (InputError, OSError, TypeError, ValueError) as e:   # TypeError: a motion or clearance with a key that isn't one
        print(f"geometry_check: {e}", file=sys.stderr)
        return 2
    if a.json:
        Path(a.json).parent.mkdir(parents=True, exist_ok=True)
        Path(a.json).write_text(json.dumps(report.to_json(), indent=1) + "\n")
    print(report.text())
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
