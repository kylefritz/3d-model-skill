"""tools/agent_kit.py: the "build on this model" handoff every model site ships (docs/handoff.md).

    python3 -m unittest tools/test_agent_kit.py

The tool is tried on a toy site, then the example's handoff.json is checked against its committed
sources (the built kit is checked by `make check`, because site/ is build output).
"""

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from agent_kit import PARTS, Handoff  # noqa: E402

AGENTS = """# Toy house

Built from {{version}}. Kit: {{kit}}. Site: {{url}}

## Frame and units
Feet.
## Files
{{files}}
## Measured and estimated
All estimated.
## Comments
None.
## Conventions
Data first.
## Proposing changes
Ask.
"""


# the same guide with its common sections taken from tools/handoff-parts/
SHARED = """# Toy house

## Getting the data
{{signin}}
## Frame and units
Feet.
## Files
{{files}}
## Measured and estimated
All estimated.
## Comments
{{comments}}
## Conventions
{{conventions}}
- **The pond is green.** Leave it.
## Building on it
{{building}}
## Proposing changes
{{proposing}}
"""
WORDS = {
    "signin_steps": "https://help.example/agents",
    "kit_place": "the viewer's panel",
    "keeper": "the owner",
    "comment_page": "toy-page",
    "pin_frame": "feet, as in `data/rooms.yaml`",
    "view_form": "six numbers in feet: the camera, then the point it looks at",
}


def toy(tmp: Path, **over) -> Path:
    (tmp / "site" / "data").mkdir(parents=True)
    (tmp / "handoff").mkdir()
    (tmp / "handoff" / "AGENTS.md").write_text(over.pop("agents", AGENTS))
    (tmp / "site" / "index.html").write_text(
        over.pop("page", '<a href="agents.md">a</a><a href="kit/toy-agent-kit.zip">k</a>')
    )
    (tmp / "rooms.yaml").write_text(over.pop("rooms", "rooms: [{id: a}]\n"))
    (tmp / "site" / "data" / "site.json").write_text("{}\n")
    cfg = {
        "slug": "toy",
        "title": "Toy house",
        "summary": "A toy.",
        "url": "https://toy.example",
        "site": "site",
        "page": "site/index.html",
        "agents": "handoff/AGENTS.md",
        "files": [
            {"src": "rooms.yaml", "as": "data/rooms.yaml", "what": "rooms"},
            {"src": "site/data/site.json", "as": "data/site.json", "what": "viewer data"},
            {"src": "notes.md", "as": "notes.md", "what": "notes", "optional": True},
        ],
        **over,
    }
    (tmp / "handoff.json").write_text(json.dumps(cfg))
    return tmp / "handoff.json"


class AgentKitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_build_serves_the_page_the_index_the_files_and_one_zip(self):
        h = Handoff(toy(self.tmp), repo=self.tmp)
        self.assertEqual(h.build(), [])
        site = self.tmp / "site"
        agents = (site / "agents.md").read_text()
        self.assertIn("[`data/rooms.yaml`](data/rooms.yaml)", agents)
        self.assertIn("kit/toy-agent-kit.zip", agents)
        self.assertNotIn("{{", agents)
        self.assertIn("https://toy.example/agents.md", (site / "llms.txt").read_text())
        self.assertEqual((site / "data" / "rooms.yaml").read_text(), "rooms: [{id: a}]\n")
        with zipfile.ZipFile(site / "kit" / "toy-agent-kit.zip") as z:
            self.assertEqual(
                sorted(z.namelist()), ["toy/AGENTS.md", "toy/data/rooms.yaml", "toy/data/site.json"]
            )
        listed = json.loads((site / "kit" / "manifest.json").read_text())["files"]
        self.assertEqual(
            [f["path"] for f in listed], ["AGENTS.md", "data/rooms.yaml", "data/site.json"]
        )
        self.assertEqual(h.check(), [])

    def test_same_files_same_zip(self):
        h = Handoff(toy(self.tmp), repo=self.tmp)
        h.build()
        first = (self.tmp / "site" / "kit" / "toy-agent-kit.zip").read_bytes()
        h.build()
        self.assertEqual(first, (self.tmp / "site" / "kit" / "toy-agent-kit.zip").read_bytes())

    def test_check_catches_a_stale_or_missing_kit(self):
        h = Handoff(toy(self.tmp), repo=self.tmp)
        self.assertTrue(any("missing" in p for p in h.check()))
        h.build()
        (self.tmp / "rooms.yaml").write_text("rooms: [{id: a}, {id: b}]\n")
        problems = h.check()
        self.assertTrue(any("data/rooms.yaml" in p for p in problems), problems)

    def test_instructions_must_cover_every_section(self):
        h = Handoff(toy(self.tmp, agents=AGENTS.replace("## Comments\nNone.\n", "")), repo=self.tmp)
        self.assertTrue(any("comments" in p for p in h.build()))

    def test_page_must_link_to_the_handoff(self):
        h = Handoff(toy(self.tmp, page='<a href="agents.md">a</a>'), repo=self.tmp)
        self.assertTrue(any("kit/toy-agent-kit.zip" in p for p in h.build()))

    def test_a_missing_required_file_stops_the_build(self):
        manifest = toy(self.tmp)
        (self.tmp / "rooms.yaml").unlink()
        self.assertTrue(any("rooms.yaml" in p for p in Handoff(manifest, repo=self.tmp).build()))

    def test_credentials_never_ship_and_public_kits_carry_no_contact_details(self):
        leak = "rooms: []\n# call 410-555-0134 or write to someone@example.org\n"
        private = Handoff(toy(self.tmp / "a", rooms=leak), repo=self.tmp / "a")
        self.assertEqual(private.build(), [])
        public = Handoff(toy(self.tmp / "b", rooms=leak, public=True), repo=self.tmp / "b")
        problems = public.build()
        self.assertTrue(any("email" in p for p in problems), problems)
        self.assertTrue(any("phone" in p for p in problems), problems)
        key = "rooms: []\n-----BEGIN RSA PRIVATE KEY-----\n"
        self.assertTrue(Handoff(toy(self.tmp / "c", rooms=key), repo=self.tmp / "c").build())

    def test_pictures_need_a_reason(self):
        manifest = toy(self.tmp)
        cfg = json.loads(manifest.read_text())
        (self.tmp / "plan.png").write_bytes(b"\x89PNG....")
        cfg["files"].append({"src": "plan.png", "as": "plan.png", "what": "plan"})
        manifest.write_text(json.dumps(cfg))
        self.assertTrue(any("image_ok" in p for p in Handoff(manifest, repo=self.tmp).build()))


class SharedPartsTests(unittest.TestCase):
    """The sections every guide has in common, one file each in tools/handoff-parts/."""

    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.made = 0

    def shared(self, **over) -> Handoff:
        self.made += 1
        tmp = self.tmp / str(self.made)
        return Handoff(toy(tmp, **{"agents": SHARED, "words": WORDS, **over}), repo=tmp)

    def built(self, **over) -> str:
        h = self.shared(**over)
        self.assertEqual(h.build(), [])
        self.assertEqual(h.check(), [])
        return " ".join((h.site / "agents.md").read_text().split())

    def test_the_parts_and_the_sites_own_words_are_filled_in(self):
        agents = self.built()
        self.assertNotIn("{{", agents)
        for word in WORDS.values():
            self.assertIn(word, agents)
        self.assertIn("/api/comments?page=toy-page", agents)
        self.assertIn("[kit/toy-agent-kit.zip](kit/toy-agent-kit.zip)", agents)
        self.assertIn("- **The pond is green.** Leave it.", agents)  # a guide adds its own under a part

    def test_an_agent_signs_in_as_its_person_and_asks_for_no_secret(self):
        agents = self.built()
        for said in (
            "`cloudflared access login https://toy.example` opens the normal sign-in in their browser",
            "`cloudflared access curl https://toy.example/agents.md`",
            "If you speak OAuth, the `401` says where to sign in. Steps: https://help.example/agents.",
            "Only people already on the site's list get in",
            "Never ask for their password, an emailed code, a token or a key, and don't try to get round the login",
        ):
            self.assertIn(said, agents)
        self.assertNotIn("service token", agents)

    def test_a_site_with_no_login_says_so_by_its_own_part(self):
        # not chosen by "public": a site behind a sign-in may set that to have its kit scanned harder
        self.assertIn("cloudflared access login", self.built(public=True))
        agents = self.built(agents=SHARED.replace("{{signin}}", "{{no_login}}"))
        self.assertIn("No login", agents)
        self.assertNotIn("cloudflared", agents)
        self.assertIn("kit/toy-agent-kit.zip", agents)

    def test_a_missing_word_or_an_unknown_part_stops_the_build(self):
        for word in WORDS:
            few = {k: v for k, v in WORDS.items() if k != word}
            self.assertTrue(any("{{" + word + "}}" in p for p in self.shared(words=few).build()), word)
        problems = self.shared(agents=SHARED.replace("{{comments}}", "{{coments}}")).build()
        self.assertTrue(any("{{coments}}" in p for p in problems), problems)

    def test_the_kit_and_the_files_must_still_be_used(self):
        problems = self.shared(agents=SHARED.replace("{{signin}}", "Ask.")).build()
        self.assertTrue(any("{{kit}}" in p for p in problems), problems)
        problems = self.shared(agents=SHARED.replace("{{files}}", "Some.")).build()
        self.assertTrue(any("{{files}}" in p for p in problems), problems)

    def test_what_a_word_says_is_scanned_like_the_rest(self):
        leak = {**WORDS, "keeper": "the owner (someone@example.org)"}
        self.assertTrue(any("email" in p for p in self.shared(public=True, words=leak).build()))

    def test_a_part_has_no_heading_and_no_address_of_its_own(self):
        # headings stay in the guide, so a missing section can't hide in a part; an address is a site's own
        parts = [p for p in PARTS.glob("*.md") if p.name != "README.md"]
        self.assertGreater(len(parts), 4)
        for p in parts:
            self.assertNotRegex(p.read_text(), r"(?m)^#", p.name)
            self.assertNotRegex(p.read_text(), r"https?://", p.name)


class ExampleHandoffTests(unittest.TestCase):
    """The example house's own handoff: instructions complete, page linked, build and CI wired."""

    def test_sources_are_complete(self):
        h = Handoff(ROOT / "handoff.json", repo=ROOT)
        files, _missing = h.files()  # build output may be absent in a fresh checkout
        self.assertEqual(h.source_problems(files), [])
        self.assertTrue(h.cfg["public"])  # the example is served with no login: contact details are scanned for

    def test_build_and_ci_run_it(self):
        make = (ROOT / "Makefile").read_text()
        self.assertIn("python3 tools/agent_kit.py handoff.json\n", make)
        self.assertIn("python3 tools/agent_kit.py handoff.json --check", make)
        ci = (ROOT / ".github" / "workflows" / "pages.yml").read_text()
        self.assertLess(ci.index("tools/agent_kit.py handoff.json --check"), ci.index("upload-pages-artifact"))


if __name__ == "__main__":
    unittest.main()
