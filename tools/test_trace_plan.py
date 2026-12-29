# /// script
# requires-python = ">=3.11"
# dependencies = ["pillow>=10", "numpy>=1.26", "scipy>=1.11", "pyyaml>=6"]
# ///
"""The trace check on a plan drawn here, then on that plan's table with one thing wrong at a time.

    uv run tools/test_trace_plan.py
"""
import copy
import sys
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import trace_plan as tp  # noqa: E402

# 2 px to the inch, origin at (100, 700): a 20' x 24' plan, a partition, a door and a window
TABLE = {
    "scale": {"a": [100, 700], "b": [580, 700], "length": "20'"}, "origin": [100, 700],
    "walls": [
        {"id": "south", "from": [0, 0], "to": ["20'", 0], "thick": 8, "source": "drawing"},
        {"id": "north", "from": [0, "24'"], "to": ["20'", "24'"], "thick": 8, "source": "drawing"},
        {"id": "west", "from": [0, 0], "to": [0, "24'"], "thick": 8, "source": "drawing"},
        {"id": "east", "from": ["20'", 0], "to": ["20'", "24'"], "thick": 8, "source": "drawing"},
        {"id": "middle", "from": [0, "12'"], "to": ["20'", "12'"], "thick": '4 1/2"', "source": "estimate"}],
    "openings": [
        {"id": "door", "wall": "middle", "at": "8'", "width": '2\' 8"', "source": "drawing"},
        {"id": "window", "wall": "south", "at": "5'", "width": "4'", "source": "drawing"}]}


def picture(outline=False):
    im = Image.new("RGB", (680, 800), "#f4f1ea")
    d = ImageDraw.Draw(im)
    def wall(x0, y0, x1, y1):
        d.rectangle([100 + 2 * x0, 700 - 2 * y1, 100 + 2 * x1, 700 - 2 * y0], **({"outline": "black", "width": 2} if outline else {"fill": "#222"}))
    for r in [(-4, -4, 60, 4), (108, -4, 244, 4), (-4, 284, 244, 292), (-4, -4, 4, 292), (236, -4, 244, 292), (0, 141.75, 96, 146.25), (128, 141.75, 240, 146.25)]:
        wall(*r)
    for y in (-4, 0, 4):   # the window, three thin lines
        d.line([220, 700 - 2 * y, 316, 700 - 2 * y], fill="#222")
    d.text((300, 300), "BEDROOM  12' x 20'", fill="#222")
    d.arc([292, 348, 420, 476], 180, 270, fill="#222")
    return im


class Trace(unittest.TestCase):
    def bad(self, change=lambda t: None, im=None):
        t = copy.deepcopy(TABLE)
        change(t)
        return tp.check(im or picture(), t)[0]

    def test_a_right_table_passes(self):
        self.assertEqual(self.bad(), [])

    def test_walls_drawn_as_two_lines(self):
        self.assertEqual(self.bad(im=picture(outline=True)), [])

    def says(self, words, change):
        got = self.bad(change)
        self.assertTrue(any(words in b for b in got), f"wanted {words!r}, got {got}")

    def test_a_wall_a_foot_off(self):
        self.says("middle: ink under", lambda t: t["walls"][4].update({"from": [0, "13'"], "to": ["20'", "13'"]}))

    def test_a_wall_left_out(self):
        self.says("in no row", lambda t: (t["walls"].pop(4), t["openings"].pop(0)))

    def test_a_door_in_the_wrong_place(self):
        self.says("door: the picture has solid wall", lambda t: t["openings"][0].update(at="2'"))

    def test_an_opening_past_the_end(self):
        self.says("runs past the end", lambda t: t["openings"][0].update(at="19'"))

    def test_a_second_length_that_disagrees(self):
        self.says("scale:", lambda t: t.update(check={"a": [100, 700], "b": [100, 124], "length": "23'"}))

    def test_every_row_has_a_source(self):
        self.says("no source", lambda t: t["walls"][0].pop("source"))

    def test_lengths(self):
        for v, want in {"10'": 120, '10\' 6 1/2"': 126.5, '3/4"': 0.75, '4 1/2"': 4.5, 7: 7, "-2'": -24, "12": 12}.items():
            self.assertEqual(tp.inches(v), want)
        for v in ("", "ten", "10 ft"):
            self.assertRaises(ValueError, tp.inches, v)


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--draw":
        t = copy.deepcopy(TABLE)
        t["walls"][4].update({"from": [0, "13'"], "to": ["20'", "13'"]})
        tp.draw(picture(), tp.check(picture(), t)[1]).save(sys.argv[2])
    else:
        unittest.main()
