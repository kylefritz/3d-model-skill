"""python3 tools/test_diagram_data.py: the exporter's helper (site/diagrams/diagram_data.py). Run by check_diagram_model.mjs too."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "site" / "diagrams"))
import diagram_data as D  # noqa: E402


def solid(poly, z0, z1):
    """A convex footprint pulled up, as a mesh; z0 and z1 are functions of x, y."""
    m = len(poly)
    v = [(x, y, z(x, y)) for z in (z0, z1) for x, y in poly]
    f = [(0, i + 1, i) for i in range(1, m - 1)] + [(m, m + i, m + i + 1) for i in range(1, m - 1)]
    f += [t for i in range(m) for t in ((i, (i + 1) % m, m + (i + 1) % m), (i, m + (i + 1) % m, m + i))]
    return v, f


SQ = [(0, 0), (2, 0), (2, 1), (0, 1)]


class Shapes(unittest.TestCase):
    def test_a_box_in_metres(self):
        v, f = solid(SQ, lambda x, y: 0, lambda x, y: 1)
        (s,) = D.shapes_of(v, f, D.METRE)
        self.assertEqual(s["z"], [0, 39.37])
        self.assertAlmostEqual(D.area(s["poly"]), 2 * D.METRE**2, delta=0.1)

    def test_a_sloping_top(self):
        v, f = solid(SQ, lambda x, y: 0, lambda x, y: 10 + 2 * x - y)
        (s,) = D.shapes_of(v, f)
        self.assertEqual(s["z"], [0, [10, 2, -1]])

    def test_unshared_corners_and_two_bodies(self):
        v, f = [], []
        for dx in (0, 50):
            a, b = solid(SQ, lambda x, y: 0, lambda x, y: 3)
            for t in b:     # every triangle with its own three corners, as in a GLB
                f.append((len(v), len(v) + 1, len(v) + 2))
                v += [(a[i][0] + dx + 1e-4 * (i % 3), a[i][1], a[i][2]) for i in t]
        self.assertEqual(len(D.shapes_of(v, f)), 2)
        self.assertTrue(all("poly" in s for s in D.shapes_of(v, f)))

    def test_a_concave_footprint_and_a_ring(self):
        L = [(0, 0), (4, 0), (4, 1), (1, 1), (1, 4), (0, 4)]
        tri = [(0, 1, 2), (0, 2, 3), (0, 3, 4), (0, 4, 5)]
        v = [(x, y, z) for z in (0, 2) for x, y in L]
        f = [t[::-1] for t in tri] + [tuple(i + 6 for i in t) for t in tri] + [t for i in range(6) for t in ((i, (i + 1) % 6, 6 + (i + 1) % 6), (i, 6 + (i + 1) % 6, 6 + i))]
        (s,) = D.shapes_of(v, f)
        self.assertEqual(len(s["poly"]), 6)
        self.assertEqual(D.area(s["poly"]), 7)
        o, h = [(0, 0), (9, 0), (9, 9), (0, 9)], [(3, 3), (6, 3), (6, 6), (3, 6)]
        v = [(x, y, z) for z in (0, 2) for x, y in o + h]
        f = []
        for i in range(4):
            j = (i + 1) % 4
            f += [(8 + i, 8 + j, 12 + j), (8 + i, 12 + j, 12 + i), (i, 4 + j, j), (i, 4 + i, 4 + j), (i, j, 8 + j), (i, 8 + j, 8 + i), (4 + j, 4 + i, 12 + i), (4 + j, 12 + i, 12 + j)]
        (s,) = D.shapes_of(v, f)
        self.assertEqual((len(s["holes"]), D.area(s["holes"][0])), (1, 9))

    def test_what_is_not_a_prism_stays_a_mesh(self):
        v = [(0, 0, 0), (9, 0, 0), (0, 9, 0), (3, 3, 9)]
        (s,) = D.shapes_of(v, [(0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3)])
        self.assertEqual((len(s["v"]), len(s["f"])), (12, 12))
        self.assertEqual(D.stand_in(v)["z"], [0, 9])
        (g,) = D.ground([(0, 0, 0), (9, 0, 1), (9, 9, 2), (0, 9, 1)], [(0, 1, 2), (0, 2, 3)], 6)
        self.assertEqual(len(g["f"]) // 3, 4 + 8)


class Building(unittest.TestCase):
    def test_walls_and_openings(self):
        w = D.wall("w", (0, 0), (10, 0), 1, 0, 9, face="right", scale=D.FOOT)     # the line is the outside face, the wall is to its left
        self.assertEqual((w["line"], w["t"]), ([[0, 6], [120, 6]], 12))
        self.assertEqual(D.wall_from_outline("w", [(0, 0), (120, 0), (120, 12), (0, 12)], 0, 9)["line"], [[0, 6], [120, 6]])
        self.assertIn("poly", D.wall_from_outline("w", [(0, 0), (120, 0), (108, 12), (0, 12)], 0, 9))
        o = D.opening("d", w, (5, 0), (2, 0), 0, 7, type="door", scale=D.FOOT, hinge=(5, 0), leaf_to=(5, 3))
        self.assertEqual((o["u"], o["swing"]), ([24, 60], {"hinge": "end", "into": "left"}))
        r = D.room("r", "g", [(0, 12), (0, 90), (120, 90), (120, 12)])
        self.assertGreater(D.area(r["poly"]), 0)
        self.assertEqual(len(D.open_to(r, [w], 48)), 3)
        self.assertEqual(D.known("tape")["basis"], "measured")
        self.assertEqual(D.known("a hunch")["basis"], "unknown")

    def test_a_wrong_file_is_not_written(self):
        w = D.wall("w", (0, 6), (120, 6), 12, 0, 96, **D.known("tape"))
        st = [{"id": "g", "name": "Ground", "z": 0, "ceiling": 96, **D.known("tape")}]
        good = D.document("x", "X", st, walls=[w], openings=[D.opening("d", w, (20, 0), (56, 0), 0, 80, type="door", **D.known("photo"))])
        with tempfile.TemporaryDirectory() as t:
            self.assertFalse([p for p in D.write(good, Path(t) / "a.json") if p["level"] == "error"])
            self.assertEqual(json.loads((Path(t) / "a.json").read_text()), good)
            good["openings"][0]["u"] = [100, 160]
            with self.assertRaisesRegex(ValueError, "past the end"):
                D.write(good, Path(t) / "b.json")
            self.assertFalse((Path(t) / "b.json").exists())

    def test_a_wrong_field_is_refused(self):
        house = json.loads((Path(__file__).resolve().parent.parent / "site/data/diagram.json").read_text())
        for change, words in ((lambda d: d["walls"][0].update(basis_of={"thick": "estimated"}), "thick"), (lambda d: d["walls"][0].update(t=-12), "t"), (lambda d: d["rooms"][0]["poly"].__setitem__(1, None), "poly")):
            d = json.loads(json.dumps(house))
            change(d)
            errors = [p for p in D.check(d) if p["level"] == "error"]
            self.assertTrue(errors, words)

    def test_the_command(self):
        f = ROOT / "site" / "data" / "diagram.json"
        if f.exists():
            r = subprocess.run([sys.executable, "-B", D.__file__, str(f)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
