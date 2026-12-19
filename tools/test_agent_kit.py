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

from agent_kit import Handoff  # noqa: E402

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
