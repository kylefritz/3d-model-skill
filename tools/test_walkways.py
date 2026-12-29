# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26", "scipy>=1.11", "manifold3d>=4,<5"]
# ///
"""The walkway check on rooms whose answer is known, and on each thing that should make it fail.

    uv run tools/test_walkways.py
"""
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import geometry_check as gc  # noqa: E402
import walkways as ww  # noqa: E402

F = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]])


def box(name, x, y, z=(0, 96)):
    ring = [(x[0], y[0]), (x[1], y[0]), (x[1], y[1]), (x[0], y[1])]
    return gc.Piece(name, np.array([(*p, z[0]) for p in ring] + [(*p, z[1]) for p in ring], float), F)


def two_rooms(*more, door=36):
    """Two 10 ft rooms side by side, a doorway in the wall between them."""
    m = 60 - door / 2
    return [box("wall/s", (0, 244), (-4, 0)), box("wall/n", (0, 244), (120, 124)), box("wall/w", (-4, 0), (0, 120)), box("wall/e", (244, 248), (0, 120)),
            box("wall/mid-s", (120, 124), (0, m)), box("wall/mid-n", (120, 124), (m + door, 120)), *more]


ACROSS = [ww.Level("first", 0, [ww.Route("west to east", (30, 60), (214, 60))])]
SOFA = box("furniture/sofa", (50, 82), (0, 95), (0, 34))   # leaves 25" to the north wall


def run(pieces, levels=ACROSS, movable=("furniture/*",), **kw):
    if not any(p.id.startswith("furniture/") for p in pieces):
        movable = ()
    return ww.check(gc.Scene(pieces), levels, movable, **kw)


class Widths(unittest.TestCase):
    def test_a_doorway_is_as_wide_as_it_is(self):
        for door in (24, 30, 36, 41):
            self.assertAlmostEqual(run(two_rooms(door=door)).ways[0].width, door, delta=ww.GRAIN)

    def test_a_gap_beside_a_sofa(self):
        w = run(two_rooms(SOFA)).ways[0]
        self.assertAlmostEqual(w.width, 25, delta=ww.GRAIN)
        self.assertAlmostEqual(w.building, 36, delta=ww.GRAIN)
        self.assertEqual(set(w.between), {"furniture/sofa", "wall/n"})
        self.assertTrue(48 < w.at[0] < 84 and 95 < w.at[1] < 120, w.at)

    def test_meters_give_the_same_answer(self):
        k = 0.0254
        pieces = [gc.replace(p, verts=p.verts * k) for p in two_rooms(SOFA)]
        lv = [ww.Level("first", 0, [ww.Route("west to east", (30 * k, 60 * k), (214 * k, 60 * k))])]
        w = ww.check(gc.Scene(pieces, "m"), lv, ["furniture/*"]).ways[0]
        self.assertAlmostEqual(w.width, 25, delta=ww.GRAIN)

    def test_a_gap_on_the_diagonal(self):
        a, b = box("furniture/a", (0, 60), (0, 50)), box("furniture/b", (80, 120), (71, 120))   # corners 20 and 21 apart
        self.assertAlmostEqual(run(two_rooms(a, b)).ways[0].width, 29, delta=ww.GRAIN)

    def test_a_second_floor_is_its_own(self):
        up = gc.replace(SOFA, verts=SOFA.verts + (0, 0, 120))
        self.assertTrue(run(two_rooms(up)).ok)


    def test_the_way_round_outside_does_not_count(self):
        open_side = [p for p in two_rooms(box("furniture/wardrobe", (60, 90), (0, 120), (0, 80)), box("fence", (-100, 340), (-104, -100)), box("fence2", (-100, 340), (220, 224)))
                     if p.id not in ("wall/w", "wall/e")]
        self.assertTrue(run(open_side).ok)
        kept = [ww.Level("first", 0, ACROSS[0].routes, area=((0, 0), (244, 120)))]
        self.assertEqual(run(open_side, kept).ways[0].width, 0)


class Verdicts(unittest.TestCase):
    def test_furniture_in_the_way_fails(self):
        r = run(two_rooms(SOFA))
        self.assertFalse(r.ok)
        self.assertIn("furniture/sofa", r.text())

    def test_an_old_narrow_door_is_reported_not_failed(self):
        r = run(two_rooms(door=26))
        self.assertTrue(r.ok)
        self.assertEqual(r.ways[0].status, "narrow")

    def test_no_way_through(self):
        r = run(two_rooms(box("furniture/wardrobe", (60, 90), (0, 120), (0, 80))))
        self.assertFalse(r.ok)
        self.assertIn("no way through", r.text())

    def test_a_spot_that_is_covered(self):
        r = run(two_rooms(box("furniture/chest", (0, 50), (40, 80), (0, 30))))
        self.assertEqual(r.ways[0].width, 0)

    def test_a_rug_and_a_high_shelf_are_not_in_the_way(self):
        self.assertTrue(run(two_rooms(box("furniture/rug", (40, 100), (0, 120), (0, 1)), box("furniture/shelf", (40, 100), (0, 120), (80, 90)))).ok)

    def test_a_low_table_is(self):
        self.assertFalse(run(two_rooms(box("furniture/table", (40, 100), (0, 100), (0, 16)))).ok)

    def test_known_holds_until_it_gets_narrower(self):
        entry = lambda w: [{"route": "first: west to east", "width": w, "reason": "the sofa stays"}]
        self.assertTrue(run(two_rooms(SOFA), known=entry(25)).ok)
        self.assertFalse(run(two_rooms(SOFA), known=entry(29)).ok)
        self.assertIn("stale", run(two_rooms(), known=entry(25)).text())


class Input(unittest.TestCase):
    def refuses(self, says, *a, **kw):
        with self.assertRaisesRegex(gc.InputError, says):
            run(*a, **kw)

    def test_nothing_passes_empty(self):
        self.refuses("no routes", two_rooms(), [ww.Level("first", 0)])
        self.refuses("floor height is wrong", two_rooms(), [ww.Level("attic", 300, ACROSS[0].routes)])
        self.refuses("matches no piece", two_rooms(SOFA), movable=["chairs/*"])
        self.refuses("inside the building's own walls", two_rooms(box("chimney", (0, 40), (0, 40))), [ww.Level("first", 0, [ww.Route("x", (30, 60), (20, 20))])])
        self.refuses("no way through", two_rooms(door=0), [ww.Level("first", 0, [ww.Route("x", (12, 60), (232, 60))])])

    def test_it_draws(self):
        with tempfile.TemporaryDirectory() as d:
            run(two_rooms(SOFA), svg=Path(d) / "a.svg")
            self.assertIn("<circle", (Path(d) / "a.svg").read_text())


if __name__ == "__main__":
    unittest.main()
