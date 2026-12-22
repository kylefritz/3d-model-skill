# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26", "pyyaml>=6"]
# ///
"""Solve where a photo was taken from points whose place in the model is already known.

    uv run tools/solve_camera.py out/match/rear-yard.yaml            # print the solve and a refs entry
    uv run tools/solve_camera.py out/match/rear-yard.yaml --entry    # only the entry, for model/refs/<part>.yaml

A phone's GPS is off by 3 to 5 m and it records no usable heading, so the camera is solved the
way a surveyor resections: pick corners in the photo whose model position is known (a wall
corner at grade, a window head, a roof edge), read their pixel coordinates, and find the
pinhole camera that puts them there (least squares, Levenberg-Marquardt). docs/photos.md has
the whole loop. The input is a small YAML file:

    id: rear-yard
    file: private/refs/rear-yard.jpg
    width: 2400                # the picture the pixels were read on
    height: 1800
    focal35: 26                # hold the lens (a phone's main camera); leave out to solve it
    start: {at: [1, 24, 1], heading: 170}    # a rough guess: where you stood, which way you looked
    hold: {z: 1.0}             # optional: unknowns to keep fixed (x, y, z, heading, pitch, roll)
    solve_roll: false          # true when the horizon is visibly tilted
    points:                    # model x, y, z in meters -> pixel u, v (u right, v down, from the top left)
      - {name: wing rear corner at grade, at: [1.52, 14.02, -0.61], px: [436, 1290]}
      - {name: rear door head, at: [2.4, 14.02, 2.03], px: [905, 760], from_this_photo: true}

Frame: the model's (meters, z up); heading in degrees clockwise from +y seen from above, pitch
up positive, roll clockwise seen from behind the camera. The same numbers go in model/refs.

A point marked `from_this_photo: true` has a model position that was itself read off this
photo (a width scaled from the picture). The solve then agrees with itself, not with the house:
the result is marked `weak: true`, and its small residual means nothing.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import yaml

NAMES = ("x", "y", "z", "heading", "pitch", "roll", "fpx")


def project(cam, points, width, height):
    """Pixels (u right, v down) of model points for cam = (x, y, z, heading, pitch, roll, fpx),
    angles in degrees, and how far in front of the camera each point is (meters; <= 0 is behind)."""
    x, y, z, heading, pitch, roll, fpx = cam
    h, t, r = math.radians(heading), math.radians(pitch), math.radians(roll)
    fw = np.array([math.sin(h) * math.cos(t), math.cos(h) * math.cos(t), math.sin(t)])
    rt = np.array([math.cos(h), -math.sin(h), 0.0])
    up = np.cross(rt, fw)
    d = np.asarray(points, float).reshape(-1, 3) - np.array([x, y, z])
    depth = d @ fw
    safe = np.where(depth > 1e-6, depth, 1e-6)
    a, b = fpx * (d @ rt) / safe, -fpx * (d @ up) / safe          # right and down of the centre, camera level
    # a camera rolled clockwise turns the picture's content counter-clockwise
    u = width / 2 + a * math.cos(r) + b * math.sin(r)
    v = height / 2 - a * math.sin(r) + b * math.cos(r)
    return np.stack([u, v], axis=1), depth


def fpx_of(focal35, width):
    """35 mm-equivalent focal length -> pixels on `width` (a 36 mm wide frame)."""
    return float(focal35) / 36.0 * float(width)


# A capture app's axes (docs/capture.md). ARKit and nerfstudio share one camera: x right, y up,
# looking along -z, poses as camera to world. COLMAP's looks along +z with y down.
Y_UP_TO_Z_UP = np.array([[1, 0, 0, 0], [0, 0, -1, 0], [0, 1, 0, 0], [0, 0, 0, 1]], float)   # (x, y, z) -> (x, -z, y)
GL_TO_CV = np.diag([1.0, -1.0, -1.0, 1.0])


def from_pose(c2w, to_model=Y_UP_TO_Z_UP):
    """A logged camera pose as this repo's camera: {x, y, z, heading, pitch, roll}.

    c2w: 4x4 camera to world, OpenGL camera (an ARKit pose, or a frame's transform_matrix).
    to_model: 4x4 from the capture's world to the model's frame: Y_UP_TO_Z_UP @ the transform
    tools/register_scan.py wrote, which goes from the raw scan to the GLB, both Y up. Rigid only: a scale would hide a scale error.
    A transposed pose is refused by its translation, so one taken at the world's origin gets through: test a later frame."""
    m = np.asarray(to_model, float) @ np.asarray(c2w, float).reshape(4, 4)
    if not np.allclose(m[3], [0, 0, 0, 1]) or not np.allclose(m[:3, :3].T @ m[:3, :3], np.eye(3), atol=1e-3) or np.linalg.det(m[:3, :3]) < 0:
        raise ValueError("not a rigid, right-handed pose: check for a transposed matrix or a scale")
    right, up, fw = m[:3, 0], m[:3, 1], -m[:3, 2]
    heading = math.atan2(fw[0], fw[1])
    level = np.array([math.cos(heading), -math.sin(heading), 0.0])
    return {"x": float(m[0, 3]), "y": float(m[1, 3]), "z": float(m[2, 3]), "heading": math.degrees(heading) % 360,
            "pitch": math.degrees(math.asin(max(-1.0, min(1.0, fw[2])))),
            "roll": math.degrees(math.atan2(up @ level, right @ level))}


def colmap_pose(c2w):
    """(R, t) as COLMAP's images.txt wants them: world to camera, y down, z forward."""
    w2c = np.linalg.inv(np.asarray(c2w, float).reshape(4, 4) @ GL_TO_CV)
    return w2c[:3, :3], w2c[:3, 3]


def _lm(resid, v0, steps=200):
    """Levenberg-Marquardt with a numeric Jacobian. Small problems only: no scipy needed."""
    v, r = np.array(v0, float), None
    r = resid(v)
    cost, lam = float(r @ r), 1e-3
    for _ in range(steps):
        J = np.empty((len(r), len(v)))
        for i in range(len(v)):
            e = np.zeros(len(v)); e[i] = 1e-5 * max(1.0, abs(v[i]))
            J[:, i] = (resid(v + e) - resid(v - e)) / (2 * e[i])
        A, g = J.T @ J, J.T @ r
        for _ in range(12):
            try:
                step = np.linalg.solve(A + lam * np.diag(np.diag(A) + 1e-9), -g)
            except np.linalg.LinAlgError:
                lam *= 10
                continue
            r2 = resid(v + step)
            c2 = float(r2 @ r2)
            if c2 < cost:
                done = cost - c2 < 1e-12 * max(1.0, cost)
                v, r, cost, lam = v + step, r2, c2, max(lam / 10, 1e-9)
                if done:
                    return v
                break
            lam *= 10
        else:
            break
    return v


def solve(points, width, height, start=None, fpx=None, hold=None, solve_roll=False):
    """Find the camera for [{at: [x, y, z], px: [u, v]}, ...]. Returns a dict: the camera, the rms
    pixel residual (fit_px), each point's residual, and warnings a person should read.

    fpx: hold the focal length (pixels on `width`); None solves it, starting from a 26 mm lens.
    hold: {name: value} for any of x, y, z, heading, pitch, roll to keep fixed.
    start: {at: [x, y, z], heading: deg} rough guess; without a heading, eight are tried."""
    P = np.array([p["at"] for p in points], float)
    px = np.array([p["px"] for p in points], float)
    hold = dict(hold or {})
    if not solve_roll:
        hold.setdefault("roll", 0.0)
    if fpx is not None:
        hold["fpx"] = float(fpx)
    free = [n for n in NAMES if n not in hold]
    warnings = []
    if 2 * len(P) < len(free):
        raise ValueError(f"{len(P)} points give {2 * len(P)} numbers for {len(free)} unknowns ({', '.join(free)}): add points or hold something")
    if 2 * len(P) == len(free):
        warnings.append("as many numbers as unknowns: the residual is zero whatever the truth is; add a point")
    centred = P - P.mean(0)
    flat = np.linalg.svd(centred, compute_uv=False)
    coplanar = len(P) < 4 or flat[2] < 0.02 * max(flat[0], 1e-9)
    if coplanar and "fpx" in free:
        warnings.append("the points lie in one plane and the lens is free: distance and focal length trade off; hold focal35 or add a point off the plane")

    guess = dict(start or {})
    at0 = list(guess.get("at") or (P.mean(0) + np.array([0.0, -10.0, 0.0])))
    f0 = fpx_of(26, width)

    def cam_of(v):
        got = dict(zip(free, v))
        return tuple(hold[n] if n in hold else got[n] for n in NAMES)

    def resid(v):
        uv, depth = project(cam_of(v), P, width, height)
        r = (uv - px).ravel()
        behind = np.repeat(np.where(depth > 0.05, 0.0, (0.05 - depth) * 1e4), 2)   # a point behind the camera is no solution
        return r + behind

    to_centre = P.mean(0) - np.array(at0)
    toward = math.degrees(math.atan2(to_centre[0], to_centre[1]))
    headings = [guess["heading"]] if "heading" in guess else [toward + k * 45 for k in range(8)]
    best = None
    for h0 in headings:
        v0 = [dict(x=at0[0], y=at0[1], z=at0[2], heading=h0, pitch=guess.get("pitch", 0.0), roll=0.0, fpx=f0)[n] for n in free]
        v = _lm(resid, v0)
        r = resid(v)
        if best is None or float(r @ r) < best[0]:
            best = (float(r @ r), v)
    cam = dict(zip(NAMES, cam_of(best[1])))
    cam["heading"] %= 360
    uv, depth = project(tuple(cam[n] for n in NAMES), P, width, height)
    each = np.linalg.norm(uv - px, axis=1)
    if (depth <= 0.05).any():
        warnings.append("some points are behind the solved camera: the start guess was wrong, or a point is mislabelled")
    if any(p.get("from_this_photo") for p in points):
        warnings.append("a point's model position was read off this photo: the solve is weak, and its residual says nothing about the house")
    return {
        **{n: float(cam[n]) for n in NAMES}, "focal35": float(cam["fpx"]) * 36.0 / float(width),
        "fit_px": float(math.sqrt((each ** 2).mean())), "residuals_px": [float(e) for e in each],
        "weak": any(p.get("from_this_photo") for p in points) or (coplanar and "fpx" in free) or 2 * len(P) == len(free),
        "solved": free, "held": {k: float(v) for k, v in hold.items()}, "warnings": warnings,
    }


def entry(spec, got):
    """The model/refs/<part>.yaml entry for a solve (docs/photos.md)."""
    e = {
        "id": spec.get("id", "photo"), "file": spec.get("file", ""), "title": spec.get("title", ""),
        "era": spec.get("era", "existing"),
        "at": [round(got[n], 2) for n in ("x", "y", "z")], "heading": round(got["heading"], 1), "pitch": round(got["pitch"], 1),
        **({"roll": round(got["roll"], 1)} if abs(got["roll"]) >= 0.05 else {}),
        "focal35": round(got["focal35"], 1), "fpx": round(got["fpx"]), "width": int(spec["width"]),
        "room": spec.get("room"), "source": spec.get("source", ""), "fit_px": round(got["fit_px"], 1),
        **({"weak": True} if got["weak"] else {}),
        "note": spec.get("note") or f"solved from {len(spec['points'])} points: " + ", ".join(str(p.get("name", "?")) for p in spec["points"][:4])
                + ("; a point's position was read off this photo (weak)" if any(p.get("from_this_photo") for p in spec["points"]) else ""),
    }
    return yaml.safe_dump([e], sort_keys=False, default_flow_style=None, width=120)


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 2
    spec = yaml.safe_load(Path(args[0]).read_text())
    fpx = spec.get("fpx") or (fpx_of(spec["focal35"], spec["width"]) if spec.get("focal35") else None)
    got = solve(spec["points"], spec["width"], spec["height"], spec.get("start"), fpx, spec.get("hold"), bool(spec.get("solve_roll")))
    if "--entry" not in argv:
        print(f"camera  x {got['x']:.2f}  y {got['y']:.2f}  z {got['z']:.2f}  heading {got['heading']:.1f}  pitch {got['pitch']:.1f}  roll {got['roll']:.1f}")
        print(f"lens    {got['fpx']:.0f} px on {spec['width']} ({got['focal35']:.1f} mm equivalent){'  held' if 'fpx' in got['held'] else '  solved'}")
        print(f"fit     ±{got['fit_px']:.1f} px rms over {len(spec['points'])} points")
        for p, e in zip(spec["points"], got["residuals_px"]):
            print(f"  {e:6.1f} px  {p.get('name', '')}")
        for w in got["warnings"]:
            print("WARNING", w)
        print()
    print(entry(spec, got), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
