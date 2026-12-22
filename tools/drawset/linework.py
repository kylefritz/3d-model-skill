"""The model's solids, cut and looked at square on: what a drafter would draw, as vectors. No Blender.

A Solid model is read from the GLBs the viewer shows, so the drawing and the model cannot be two things.

    m = Model.load([paths], frame)          triangles in the model's own frame, in inches, z up
    cut(m, view)                            {material: polygon} the plane goes through
    look(m, view)                           every edge you can see beyond the plane, and the visible
                                            region of each material

`look` finds the lines from the model's real edges and their visibility from a depth buffer. For a
sample point on an edge it asks what surface shows on each side:

- the same plane in the same material on both sides: a seam between two pieces, or an edge behind
  something. Not a line.
- neither side's surface passes through the edge: it is behind something. Not a line.
- otherwise a line, and the drop in depth across it is its weight: a big drop is a profile, a small
  step an object line, a change of material in one plane a fine line.

Depth on each side is read off the surface's plane equation, not the pixel, so a steep roof does not
smear. The pixel is 1/8 in of the real thing by default, far below a pen width at any building scale.
"""

from __future__ import annotations

import fnmatch
import math
from dataclasses import dataclass

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box
from shapely.ops import polygonize, unary_union

IN = 0.0254
EPS = 0.01             # inches: a cut never lands exactly on a face
PROFILE, STEP = 24.0, 1.0   # inches of drop behind an edge


GUESS = "~est"         # put after a material's name on the pieces the data calls estimated
ONLY = "~only"         # and on the pieces that are in this state of the model and not in the one it is compared with


def base(name):
    """The material itself, without what is known about the piece: `concrete~est~only` is `concrete`."""
    return name.partition("~")[0]


def match(name, patterns):
    """Does a material match? A piece marked as estimated or changed is still its material."""
    return any(fnmatch.fnmatchcase(n, p) for n in {name, name.removesuffix(ONLY), base(name)} for p in patterns or ())


@dataclass
class Model:
    tri: np.ndarray        # n x 3 x 3, inches, z up
    mat: np.ndarray        # n, index into names
    part: np.ndarray       # n, connected piece
    names: list            # material (or node) names

    @classmethod
    def load(cls, paths, frame="gltf-m"):
        """`frame`: "gltf-m" is glTF as published (meters, y up; model x, y, z = x, -z, y). "z-up-in" is a
        mesh already in the model's own frame and inches."""
        import trimesh
        tris, mats, names = [], [], []
        for path in paths:
            scene = trimesh.load(path, force="scene", process=False)
            for node in sorted(scene.graph.nodes_geometry):
                T, geom = scene.graph[node]
                g = scene.geometry[geom]
                if not isinstance(g, trimesh.Trimesh) or not len(g.faces):
                    continue
                v = np.asarray(g.vertices, float) @ T[:3, :3].T + T[:3, 3]
                if frame == "gltf-m":
                    v = np.stack([v[:, 0], -v[:, 2], v[:, 1]], 1) / IN
                name = getattr(getattr(g.visual, "material", None), "name", None) or node
                if name not in names:
                    names.append(name)
                tris.append(v[np.asarray(g.faces)])
                mats.append(np.full(len(g.faces), names.index(name)))
        if not tris:
            raise ValueError(f"no triangles in {paths}")
        tri, mat = np.concatenate(tris), np.concatenate(mats)
        n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        keep = np.linalg.norm(n, axis=1) > 1e-6
        tri, mat = tri[keep], mat[keep]
        return cls(tri, mat, pieces(tri, mat), names)

    def closed(self):
        """Per piece: is it a solid by itself, every edge shared by two faces?"""
        _, v = np.unique(np.round(self.tri.reshape(-1, 3), 2), axis=0, return_inverse=True)
        v = v.reshape(-1, 3)
        e = np.sort(np.concatenate([v[:, [0, 1]], v[:, [1, 2]], v[:, [2, 0]]]), axis=1)
        rows, n = np.unique(np.column_stack([np.tile(self.part, 3), e]), axis=0, return_counts=True)
        out = np.ones(self.part.max() + 1, bool)
        out[rows[n % 2 == 1, 0]] = False
        return out

    def within(self, boxes, tol=0.6):
        """Per piece: does it lie inside one of these boxes?"""
        n = self.part.max() + 1
        lo, hi = np.full((n, 3), np.inf), np.full((n, 3), -np.inf)
        np.minimum.at(lo, self.part, self.tri.min(1))
        np.maximum.at(hi, self.part, self.tri.max(1))
        hit = np.zeros(n, bool)
        solid = self.closed()      # a loose face in the box may be the side of the wall next door
        for a, b in boxes:
            a, b = np.array(a), np.array(b)
            hit |= (lo >= a - tol).all(1) & (hi <= b + tol).all(1) & solid
        return hit

    def guessed(self, boxes, tol=0.6):
        """The same model with every piece that lies inside one of these boxes marked as an estimate, so a
        concrete landing nobody measured isn't drawn like the concrete wall somebody did."""
        mark = self.within(boxes, tol)[self.part]
        return Model(self.tri, np.where(mark, self.mat + len(self.names), self.mat), self.part, [*self.names, *(q + GUESS for q in self.names)])

    def twins(self, other):
        """Per piece: does the other model have the same solid, in the same material and place?"""
        def shapes(m):
            v = np.round(m.tri.reshape(len(m.tri), -1), 1) + 0.0
            order = np.lexsort([*v.T, m.part])
            cuts = np.where(np.diff(m.part[order]))[0] + 1
            return {int(m.part[k[0]]): (base(m.names[m.mat[k[0]]]), v[k].tobytes()) for k in np.split(order, cuts) if len(k)}
        there = set(shapes(other).values())
        out = np.zeros(self.part.max() + 1, bool)
        for part, key in shapes(self).items():
            out[part] = key in there
        return out

    def against(self, other, skip=(), changed=()):
        """The same model with every piece the other one doesn't have marked. `skip`: materials left alone,
        because a wall is cut into other pieces round a new opening and most of it is the same wall. `changed`: boxes
        round what the data says changes, so a fascia goes with its roof though the next roof has one just like it."""
        same = ~self.within(changed)[self.part] & self.twins(other)[self.part] | np.array([match(n, skip) for n in self.names])[self.mat]
        return Model(self.tri, np.where(same, self.mat, self.mat + len(self.names)), self.part, [*self.names, *(q + ONLY for q in self.names)])

    def only(self, show=None, hide=None):
        ok = np.array([(not show or match(n, show)) and not match(n, hide) for n in self.names])
        k = ok[self.mat]
        return Model(self.tri[k], self.mat[k], self.part[k], self.names)

    def above(self, z):
        """Without the pieces that lie wholly at or below z: paving and streets are not part of an elevation."""
        top = np.full(self.part.max() + 1, -np.inf)
        np.maximum.at(top, self.part, self.tri[:, :, 2].max(1))
        k = top[self.part] > z + 0.1
        return Model(self.tri[k], self.mat[k], self.part[k], self.names)

    def bigger(self, area, always=()):
        """Without the pieces that cover less than `area` square inches seen from above: sills and brackets."""
        n = self.part.max() + 1
        lo, hi = np.full((n, 2), np.inf), np.full((n, 2), -np.inf)
        np.minimum.at(lo, self.part, self.tri[:, :, :2].min(1))
        np.maximum.at(hi, self.part, self.tri[:, :, :2].max(1))
        k = (np.prod(hi - lo, axis=1) > area)[self.part] | np.array([match(m, always) for m in self.names])[self.mat]
        return Model(self.tri[k], self.mat[k], self.part[k], self.names)

    def bounds(self):
        q = self.tri.reshape(-1, 3)
        return q.min(0), q.max(0)


def weld(tri, tol=1e-3):
    """Vertex ids: corners in the same place are one vertex."""
    q = np.round(tri.reshape(-1, 3) / tol).astype(np.int64)
    _, ids = np.unique(q, axis=0, return_inverse=True)
    return ids.reshape(-1, 3)


def pieces(tri, mat):
    """Connected pieces, material by material. Two boxes that only share an edge or a corner stay two:
    triangles join when they share an edge that exactly two of them use."""
    f = weld(tri)
    f = f + (mat[:, None] * (f.max() + 1))
    e = np.sort(np.stack([f, np.roll(f, -1, 1)], 2).reshape(-1, 2), 1)
    who = np.repeat(np.arange(len(tri)), 3)
    _, inv, cnt = np.unique(e, axis=0, return_inverse=True, return_counts=True)
    inv = inv.ravel()
    order = np.argsort(inv, kind="stable")
    s, w = inv[order], who[order]
    two = cnt[s] == 2
    a = w[two].reshape(-1, 2)
    g = coo_matrix((np.ones(len(a)), (a[:, 0], a[:, 1])), shape=(len(tri), len(tri)))
    return connected_components(g, directed=False)[1]


@dataclass
class Look:
    """A plane to cut on and a way to look: `right` and `up` lie in the drawing, `toward` points at the reader.
    `at` is the plane's position along `toward`."""
    right: tuple
    up: tuple
    toward: tuple
    at: float | None = None        # None: not cut
    depth: float | None = None     # how far past the plane to look, inches

    @classmethod
    def plan(cls, z, depth=None):
        return cls((1, 0, 0), (0, 1, 0), (0, 0, 1), z, depth)

    @classmethod
    def facing(cls, bearing, at=None, depth=None):
        """Square on to a wall that faces `bearing`, degrees clockwise from the model's +y: 0 is the +y side,
        90 the +x side, 180 the -y side. `at` is the cut's distance along that direction."""
        t = math.radians(bearing)
        n = (round(math.sin(t), 9), round(math.cos(t), 9), 0.0)
        return cls((-n[1], n[0], 0.0), (0, 0, 1), n, at, depth)

    def matrix(self):
        return np.array([self.right, self.up, self.toward], float)


def cut(m: Model, v: Look, keep=0.02):
    """{material: polygons}, in the drawing's (right, up) inches: what the plane goes through. Works piece by
    piece, so two solids that touch stay solid, and says which pieces are open (no inside to fill)."""
    q = m.tri @ v.matrix().T
    d = q[:, :, 2] - (v.at - EPS)
    hit = np.where((d.min(1) < 0) & (d.max(1) > 0))[0]
    segs: dict = {}
    for i in hit:
        pts = []
        for a, b in ((0, 1), (1, 2), (2, 0)):
            if (d[i, a] < 0) != (d[i, b] < 0):
                t = d[i, a] / (d[i, a] - d[i, b])
                pts.append(tuple(np.round(q[i, a, :2] + t * (q[i, b, :2] - q[i, a, :2]), 3)))
        if len(pts) == 2 and pts[0] != pts[1]:
            segs.setdefault((m.mat[i], m.part[i]), []).append(pts)
    # a piece whose cut does not close shares an edge with a neighbour: put those together by material
    loose: dict = {}
    for key in list(segs):
        ends: dict = {}
        for s in segs[key]:
            for e in s:
                ends[e] = ends.get(e, 0) + 1
        if any(n % 2 for n in ends.values()):
            loose.setdefault(key[0], []).extend(segs.pop(key))
    groups = [(k[0], ss) for k, ss in segs.items()] + list(loose.items())
    out, open_ = {}, []
    for mat, ss in groups:
        rings = [g for g in polygonize(unary_union([LineString(s) for s in ss])) if inside(g.representative_point(), ss)]
        if rings:
            out.setdefault(m.names[mat], []).append(unary_union(rings))
        elif sum(math.dist(*s) for s in ss) > 4:
            open_.append(m.names[mat])
    out = {k: clean(unary_union(g), keep) for k, g in sorted(out.items())}
    return {k: g for k, g in out.items() if not g.is_empty}, sorted(set(open_))


def inside(p, segs):
    x, y, odd = p.x, p.y + 1.7e-5, False
    for (ax, ay), (bx, by) in segs:
        if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
            odd = not odd
    return odd


def clean(g, tol=0.02):
    """Close hairline gaps between pieces that touch, drop slivers."""
    g = g.buffer(tol, join_style=2).buffer(-2 * tol, join_style=2).buffer(tol, join_style=2)
    return g.simplify(tol / 2)


def clipped(m: Model, v: Look):
    """What stands beyond the plane, in drawing coordinates (right, up, toward), triangles cut at it."""
    q = m.tri @ v.matrix().T
    mat, part = m.mat, m.part
    planes = []
    if v.at is not None:
        planes.append((1.0, v.at - EPS))
        if v.depth is not None:
            planes.append((-1.0, -(v.at - v.depth)))
    for s, at in planes:
        d = s * q[:, :, 2] - at
        whole = d.max(1) <= 0
        some = (d.min(1) < 0) & ~whole
        extra, em, ep = [], [], []
        for i in np.where(some)[0]:
            poly = []
            for a, b in ((0, 1), (1, 2), (2, 0)):
                if d[i, a] <= 0:
                    poly.append(q[i, a])
                if (d[i, a] < 0) != (d[i, b] < 0) and d[i, a] != d[i, b]:
                    t = d[i, a] / (d[i, a] - d[i, b])
                    poly.append(q[i, a] + t * (q[i, b] - q[i, a]))
            for j in range(1, len(poly) - 1):
                extra.append((poly[0], poly[j], poly[j + 1]))
                em.append(mat[i])
                ep.append(part[i])
        q = np.concatenate([q[whole], np.array(extra).reshape(-1, 3, 3)])
        mat, part = np.concatenate([mat[whole], np.array(em, int)]), np.concatenate([part[whole], np.array(ep, int)])
    return q, mat, part


class Seen:
    """The depth buffer: which surface shows at each pixel."""

    def __init__(self, q, mat, res):
        lo, hi = q.reshape(-1, 3).min(0)[:2] - 6 * res, q.reshape(-1, 3).max(0)[:2] + 6 * res
        self.lo, self.res = lo, res
        self.w, self.h = (int(x) for x in np.ceil((hi - lo) / res))
        n = np.cross(q[:, 1] - q[:, 0], q[:, 2] - q[:, 0])
        n /= np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]
        n *= np.where(n[:, 2] < 0, -1, 1)[:, None]
        off = (n * q[:, 0]).sum(1)
        # one id per (material, plane), so two flush pieces are one surface
        key = np.concatenate([np.round(n * 500), np.round(off / 0.03)[:, None], mat[:, None]], 1).astype(np.int64)
        _, first, sid = np.unique(key, axis=0, return_index=True, return_inverse=True)
        self.sid = sid.ravel()
        self.plane_n, self.plane_o, self.plane_m = n[first], off[first], mat[first]
        self.z = np.full((self.h, self.w), -np.inf, np.float32)
        self.id = np.full((self.h, self.w), -1, np.int32)
        p = (q[:, :, :2] - lo) / res - 0.5
        for i in np.where(np.abs(n[:, 2]) > 1e-3)[0]:
            self._fill(p[i], n[i], off[i], self.sid[i])

    def _fill(self, p, n, off, sid):
        x0, y0 = np.maximum(np.ceil(p.min(0) - 1e-9), 0).astype(int)
        x1, y1 = np.minimum(np.floor(p.max(0) + 1e-9), (self.w - 1, self.h - 1)).astype(int)
        if x1 < x0 or y1 < y0:
            return
        X, Y = np.arange(x0, x1 + 1), np.arange(y0, y1 + 1)[:, None]
        area = (p[1, 0] - p[0, 0]) * (p[2, 1] - p[0, 1]) - (p[1, 1] - p[0, 1]) * (p[2, 0] - p[0, 0])
        if abs(area) < 1e-9:
            return
        ok = True
        for a, b in ((0, 1), (1, 2), (2, 0)):
            e = ((p[b, 0] - p[a, 0]) * (Y - p[a, 1]) - (p[b, 1] - p[a, 1]) * (X - p[a, 0])) * math.copysign(1, area)
            ok = ok & (e >= -1e-7)
        u, v = self.lo[0] + (X + 0.5) * self.res, self.lo[1] + (Y + 0.5) * self.res
        z = (off - n[0] * u - n[1] * v) / n[2]
        zs, ids = self.z[y0:y1 + 1, x0:x1 + 1], self.id[y0:y1 + 1, x0:x1 + 1]
        near = ok & (z > zs + 1e-3)
        zs[near] = np.broadcast_to(z, near.shape)[near]
        ids[near] = sid

    def at(self, uv):
        c = np.floor((uv - self.lo) / self.res).astype(int)
        ok = (c[:, 0] >= 0) & (c[:, 1] >= 0) & (c[:, 0] < self.w) & (c[:, 1] < self.h)
        out = np.full(len(uv), -1, np.int32)
        out[ok] = self.id[c[ok, 1], c[ok, 0]]
        return out

    def depth(self, sid, uv):
        """Depth of a surface's plane under each point; -inf where there is nothing."""
        out = np.full(len(uv), -np.inf)
        ok = sid >= 0
        n, o = self.plane_n[sid[ok]], self.plane_o[sid[ok]]
        out[ok] = (o - n[:, 0] * uv[ok, 0] - n[:, 1] * uv[ok, 1]) / n[:, 2]
        return out

    def region(self, mask):
        """A pixel mask as polygons: runs of pixels, equal runs on neighbouring rows joined into one box."""
        boxes, live = [], {}
        for y in range(self.h + 1):
            runs = set()
            if y < self.h:
                row = np.diff(np.concatenate([[0], mask[y].astype(np.int8), [0]]))
                runs = set(zip(np.where(row == 1)[0].tolist(), np.where(row == -1)[0].tolist()))
            for r in [r for r in live if r not in runs]:
                boxes.append((r[0], live.pop(r), r[1], y))
            for r in runs:
                live.setdefault(r, y)
        f = lambda i, a: self.lo[a] + i * self.res
        g = unary_union([box(f(x0, 0), f(y0, 1), f(x1, 0), f(y1, 1)) for x0, y0, x1, y1 in boxes])
        return g.simplify(self.res * 1.5) if boxes else MultiPolygon()


def edges(q, part, crease=20.0):
    """The real edges: where a surface ends or turns. Seams inside a flat face are not edges."""
    f = weld(q)
    n = np.cross(q[:, 1] - q[:, 0], q[:, 2] - q[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]
    e = np.stack([f, np.roll(f, -1, 1)], 2).reshape(-1, 2)
    p = np.stack([q, np.roll(q, -1, 1)], 2).reshape(-1, 2, 3)
    who = np.repeat(np.arange(len(q)), 3)
    key = np.concatenate([np.sort(e, 1), part[who][:, None]], 1)
    _, first, inv, cnt = np.unique(key, axis=0, return_index=True, return_inverse=True, return_counts=True)
    inv = inv.ravel()
    keep = cnt != 2
    order = np.argsort(inv, kind="stable")
    two = order[(cnt == 2)[inv[order]]].reshape(-1, 2)
    flat = np.abs((n[who[two[:, 0]]] * n[who[two[:, 1]]]).sum(1)) > math.cos(math.radians(crease))
    # a thin plate folds back on itself: |dot| is 1 there too, but the two faces are not one
    keep[inv[two[:, 0]]] = ~flat
    return p[first[keep]]


def look(m: Model, v: Look, res=0.125, crease=20.0, regions=(), est=()):
    """(lines, regions, depth buffer). A line is (weight, estimated?, (u0, v0), (u1, v1)) with weight profile, object or fine.
    `est`: material patterns whose numbers are estimates; an edge belongs to the surface in front."""
    q, mat, part = clipped(m, v)
    if not len(q):
        return [], {}, None
    seen = Seen(q, mat, res)
    est_m = np.array([match(n, est) for n in m.names] + [False])
    pm = np.append(seen.plane_m, len(m.names))         # surface -1 (nothing) -> the last, False
    P = edges(q, part, crease)
    a, b = P[:, 0], P[:, 1]
    L = np.linalg.norm(b[:, :2] - a[:, :2], axis=1)
    ok = L > 2 * res
    a, b, L = a[ok], b[ok], L[ok]
    ns = np.maximum(np.ceil(L / (2 * res)).astype(int), 2)
    who = np.repeat(np.arange(len(L)), ns)
    k = np.arange(len(who)) - np.repeat(np.cumsum(ns) - ns, ns)
    t = (k + 0.5) / ns[who]
    s = a[who] + t[:, None] * (b[who] - a[who])
    dirn = (b - a)[:, :2] / L[:, None]
    nrm = np.stack([-dirn[:, 1], dirn[:, 0]], 1)[who]
    left, right = seen.at(s[:, :2] + 1.6 * res * nrm), seen.at(s[:, :2] - 1.6 * res * nrm)
    dl, dr = seen.depth(left, s[:, :2]), seen.depth(right, s[:, :2])
    # drawn when a surface that shows beside the edge passes through it: then the edge is that surface's
    touch = lambda sid, d: np.abs(d - s[:, 2]) < 0.06 / np.maximum(np.where(sid >= 0, seen.plane_n[sid, 2], 1), 0.1)
    shown = (left != right) & (touch(left, dl) | touch(right, dr))
    drop = np.abs(np.where(np.isfinite(dl), dl, -1e9) - np.where(np.isfinite(dr), dr, -1e9))
    cls = np.where(drop > PROFILE, 0, np.where(drop > STEP, 1, 2))
    # a turn in the surface (both sides meet at the edge) is an object line unless it only changes material
    same_plane = (left >= 0) & (right >= 0) & (np.abs((seen.plane_n[left] * seen.plane_n[right]).sum(1)) > 0.999)
    cls = np.where((cls == 2) & ~same_plane & (drop < 0.05), 1, cls)
    front = np.where(dl >= dr, left, right)
    code = np.where(shown, cls * 2 + est_m[pm[front]], -1)
    out = []
    start = 0
    cuts = np.where((np.diff(who) != 0) | (np.diff(code) != 0))[0] + 1
    for end in [*cuts, len(who)]:
        c = code[start]
        if c >= 0:
            i = who[start]
            n = ns[i]
            t0, t1 = k[start] / n, (k[end - 1] + 1) / n
            if (t1 - t0) * L[i] > 5 * res or (t0 == 0 and t1 == 1):
                out.append((int(c), a[i, :2] + t0 * (b[i] - a[i])[:2], a[i, :2] + t1 * (b[i] - a[i])[:2]))
        start = end
    lines = join(out)
    found = {}
    for name in m.names:
        if match(name, regions):
            mask = np.isin(seen.id, np.where(seen.plane_m == m.names.index(name))[0])
            if mask.any():
                found[name] = seen.region(mask)
    return lines, found, seen


def join(rows, tol=0.06):
    """Collinear pieces become one line, and a line drawn twice is drawn once, at its heavier weight."""
    groups: dict = {}
    for c, p, q in rows:
        d = q - p
        ang = math.atan2(d[1], d[0]) % math.pi
        if ang > math.pi - 1e-4:
            ang = 0.0
        ang = round(ang, 3)
        u = np.array([math.cos(ang), math.sin(ang)])
        o = float(np.mean([-u[1] * w[0] + u[0] * w[1] for w in (p, q)]))
        groups.setdefault(ang, []).append((o, c, *sorted((float(u @ p), float(u @ q)))))
    out = []
    for ang, rs in groups.items():
        u = np.array([math.cos(ang), math.sin(ang)])
        n = np.array([-u[1], u[0]])
        rs.sort()
        bands, cur = [], []
        for r in rs:
            if cur and r[0] - cur[0][0] > tol:
                bands.append(cur)
                cur = []
            cur.append(r)
        bands.append(cur)
        for band in bands:
            o = float(np.median([r[0] for r in band]))
            taken: list = []
            for c in sorted({r[1] for r in band}, key=lambda c: (c // 2, c % 2)):
                spans = merge([(r[2], r[3]) for r in band if r[1] == c])
                for s0, s1 in minus(spans, taken):
                    if s1 - s0 > 0.3:
                        out.append((("profile", "object", "fine")[c // 2], bool(c % 2), tuple(u * s0 + n * o), tuple(u * s1 + n * o)))
                taken = merge(taken + spans)
    return out


def merge(spans, gap=0.3):
    out = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1] + gap:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [tuple(s) for s in out]


def minus(spans, taken):
    for a, b in taken:
        spans = [s for x, y in spans for s in ((x, min(y, a)), (max(x, b), y)) if s[1] > s[0]]
    return spans


def outside(lines, region):
    """The lines with the parts inside `region` (the cut itself) taken out."""
    if region is None or region.is_empty:
        return lines
    keep = region.buffer(-0.05)
    out = []
    for w, e, p, q in lines:
        g = LineString([p, q]).difference(keep)
        for s in getattr(g, "geoms", [g]):
            if s.geom_type == "LineString" and s.length > 0.3:
                out.append((w, e, s.coords[0], s.coords[-1]))
    return out


def solid_at(regions, pt, tol=0.15):
    """Is there an edge of the cut within `tol` inches of this point? What the dimension check asks."""
    p = Point(pt)
    return any(g.boundary.distance(p) <= tol for g in regions if not g.is_empty)


__all__ = ["Model", "Look", "cut", "look", "outside", "solid_at", "match", "Polygon"]
