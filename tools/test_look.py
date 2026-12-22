# /// script
# requires-python = ">=3.11"
# dependencies = ["pillow>=10", "pyyaml>=6"]
# ///
"""The look record's checker and the frame checks, each proven on something broken.

    uv run tools/test_look.py
"""
import copy
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import look  # noqa: E402

CONTRACT = {"views": [{"name": "Street"}, {"name": "First floor plan", "section": 1.2}], "lights": [{}],
            "minimap": {"rooms": [{"id": "kitchen"}]}, "photos": [{"id": "street"}, {"id": "hall", "private": True}]}
VIEWS = look.expected(CONTRACT)
GOOD = {
    "title": "A house",
    "rounds": [{"round": 1, "views": VIEWS, "looked_at": "every sheet, and the porch twice as large"},
               {"round": 2, "views": VIEWS, "looked_at": "every sheet again, and nothing new showed"}],
    "defects": [
        {"name": "a", "miss": "floating part", "where": ["back"], "found": 1, "status": "fixed", "seen_fixed": 2, "why": "set down"},
        {"name": "b", "miss": "other", "where": ["top"], "found": 1, "status": "estimate, not fixed", "why": "no evidence for it"},
        {"name": "c", "miss": "other", "where": ["top"], "found": 2, "status": "handed on", "to": "the next pass", "why": "not ours"}],
}


class Record(unittest.TestCase):
    def broken(self, change, says):
        rec = copy.deepcopy(GOOD)
        change(rec)
        bad = look.check_record(rec, CONTRACT)
        self.assertTrue(any(says in b for b in bad), f"wanted {says!r}, got {bad}")

    def test_a_complete_record_passes(self):
        self.assertEqual(look.check_record(GOOD, CONTRACT), [])

    def test_one_round_is_not_enough(self):
        self.broken(lambda r: r["rounds"].pop(), "fewer than two rounds")

    def test_a_round_says_what_was_looked_at(self):
        self.broken(lambda r: r["rounds"][1].update(looked_at="fine"), "round 2: say what was looked at")

    def test_every_view_is_covered(self):
        self.broken(lambda r: r["rounds"][1].update(views=[v for v in VIEWS if v != "room-kitchen"]), "not covered: room-kitchen")

    def test_a_private_photo_is_not_demanded(self):
        self.assertNotIn("photo-hall", VIEWS)
        self.assertIn("photo-hall", look.expected(CONTRACT, private=True))

    def test_an_open_defect_fails(self):
        self.broken(lambda r: r["defects"][0].update(status="open"), "still open")

    def test_fixed_names_the_round_that_shows_it(self):
        self.broken(lambda r: r["defects"][0].pop("seen_fixed"), "no later round")
        self.broken(lambda r: r["defects"][0].update(seen_fixed=1), "no later round")

    def test_an_estimate_says_why(self):
        self.broken(lambda r: r["defects"][1].pop("why"), "b: no why")

    def test_handed_on_says_to_whom(self):
        self.broken(lambda r: r["defects"][2].pop("to"), "not to whom")

    def test_three_rounds_then_an_estimate(self):
        def change(r):
            r["rounds"] = [{**r["rounds"][0], "round": n} for n in range(1, 6)]
            r["defects"][0]["seen_fixed"] = 5
        self.broken(change, "call it an estimate")

    def test_a_made_up_name_is_refused(self):
        self.broken(lambda r: r["defects"][0].update(miss="weird bit"), "isn't on the list")

    def test_the_doc_lists_every_miss(self):
        doc = (look.ROOT / "docs" / "look.md").read_text()
        self.assertEqual([m for m in look.MISSES - {"other"} if f"**{m}**" not in doc], [])


class Frames(unittest.TestCase):
    room = {"left": 0.1, "right": 0.1, "top": 0.2, "bottom": 0.2, "behind": 0, "points": 9}

    def test_framing(self):
        self.assertIsNone(look.framing_fault(self.room))
        self.assertIn("cropped", look.framing_fault({**self.room, "left": 0.02}))
        self.assertIn("cropped", look.framing_fault({**self.room, "behind": 3}))
        self.assertIn("small", look.framing_fault({k: 0.3 if k in ("left", "right", "top", "bottom") else v for k, v in self.room.items()}))
        self.assertIn("no subject", look.framing_fault({**self.room, "points": 0}))

    def test_pictures(self):
        ok = Image.new("RGB", (300, 200), (220, 230, 235))
        ImageDraw.Draw(ok).rectangle((60, 40, 240, 199), fill=(140, 74, 54))
        self.assertIsNone(look.picture_fault(ok))
        self.assertIn("nearly black", look.picture_fault(Image.new("RGB", (300, 200), (6, 6, 8))))
        self.assertIn("empty", look.picture_fault(Image.new("RGB", (300, 200), (200, 200, 190))))

    def test_private_photos_get_their_own_sheet(self):
        with tempfile.TemporaryDirectory() as d:
            out, shots = Path(d), []
            for name, private in (("photo-street", False), ("photo-hall", True)):
                folder = out / "private" if private else out
                folder.mkdir(exist_ok=True)
                for f in (f"{name}.png", f"{name}-ref.png"):
                    Image.new("RGB", (120, 80), (90, 90, 90)).save(folder / f)
                shots.append({"name": name, "group": "photos", "file": f"{'private/' if private else ''}{name}.png"})
            self.assertEqual(look.tile(out, shots), ["sheet-photos.jpg", "private/sheet-photos.jpg"])
            self.assertTrue(all(max(Image.open(out / s).size) <= 1568 for s in ("sheet-photos.jpg", "private/sheet-photos.jpg")))


if __name__ == "__main__":
    unittest.main()
