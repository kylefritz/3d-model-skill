"""Build and check a model site's "build on this model" handoff: agents.md, llms.txt and the agent kit.

    python tools/agent_kit.py <project>/handoff.json            # build into the site folder
    python tools/agent_kit.py <project>/handoff.json --check    # fail if the handoff is broken

Someone else, or their AI agent, must be able to pick a model up and build on it without the repo
it came from (docs/handoff.md). Each site therefore serves:

    /agents.md                      what the model is, its frame and units, where each piece of data
                                    is, what is measured and what is estimated, how to comment, the
                                    conventions, how to propose a change
    /llms.txt                       a short index pointing at the above
    /kit/<slug>-agent-kit.zip       AGENTS.md plus every data file, to hand to any AI
    /kit/manifest.json              the same file list with sizes and SHA-256
    the data files themselves       at the paths the kit uses

and the viewer page links to agents.md and the kit.

handoff.json (paths are relative to its folder unless they start with "/", which means the repo root):

    {
      "slug": "corner-house",                  names the zip
      "title": "Corner House",
      "summary": "one or two sentences",       goes at the top of llms.txt
      "url": "https://model.example.com",      where the site is served
      "public": false,                         true: the site has no login, so the kit is scanned
                                               for email addresses and phone numbers too
      "site": "site",                          the folder that is uploaded
      "page": "site/index.html",               the viewer page that must link to the handoff
      "agents": "handoff/AGENTS.md",           the hand-written instructions (see PLACEHOLDERS)
      "words": {"keeper": "the owner"},        what the shared parts call things on this site
      "allow": ["name@example.com"],           strings the privacy scan may find (public sites)
      "files": [
        {"src": "model/existing.yaml",         the file
         "as": "data/existing.yaml",           its path in the zip and under the site
         "what": "every number with its source",
         "serve": true,                        false: in the zip only (default true)
         "optional": false,                    true: skipped when the file does not exist
         "image_ok": "a drawing, no people"}   required for a picture: why it is safe to hand out
      ]
    }

PLACEHOLDERS in the instructions file: {{files}} (the table of files), {{kit}} (the zip's path),
{{version}} (commit and date the kit was built from), {{url}}; {{signin}}, {{comments}} and the other
sections every guide has in common, from handoff-parts/ beside this script (its README lists them);
and any of your own "words". One that nothing fills in stops the build.

Standard library only, so it runs anywhere: copy it, and handoff-parts/, into any model repo.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

# every instructions file answers these; a heading containing the word counts
SECTIONS = {
    "frame": "the frame and units (origin, axes, rotation to the site or to north)",
    "file": "where each piece of data is ({{files}})",
    "measured": "what is measured and what is estimated",
    "comment": "how to read and leave comments",
    "convention": "the conventions the model follows",
    "chang": "how to propose a change",
}
PICTURES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".heic"}
TEXT = {".md", ".txt", ".json", ".yaml", ".yml", ".svg", ".csv", ".dxf", ".js", ".html", ".geojson"}
NEVER = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "a private key"),
    (re.compile(r"CF-Access-Client-Secret\s*[:=]\s*\S{20,}", re.I), "an Access service token"),
    (
        re.compile(
            r"\b(?:api[_-]?key|secret|password|token)\b\s*[:=]\s*[\"']?[A-Za-z0-9_\-]{24,}", re.I
        ),
        "something that looks like a credential",
    ),
]
PUBLIC_ONLY = [
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "an email address"),
    (re.compile(r"(?<![\d.])\(?\d{3}\)?[ -]\d{3}-\d{4}(?![\d.])"), "a phone number"),
]
ZIP_DATE = (2020, 1, 1, 0, 0, 0)  # fixed, so the same files always give the same zip
PARTS = Path(__file__).resolve().parent / "handoff-parts"
PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")


class Handoff:
    def __init__(self, manifest: Path, repo: Path | None = None):
        self.manifest = manifest.resolve()
        self.dir = self.manifest.parent
        self.repo = (repo or _repo_root(self.dir)).resolve()
        self.cfg = json.loads(self.manifest.read_text())
        self.site = self.path(self.cfg.get("site", "site"))
        self.slug = self.cfg["slug"]
        self.kit_rel = f"kit/{self.slug}-agent-kit.zip"

    def path(self, rel: str) -> Path:
        return self.repo / rel[1:] if rel.startswith("/") else self.dir / rel

    def files(self) -> tuple[list[dict], list[str]]:
        """The kit's files that exist, and a problem for each required one that does not."""
        found, problems = [], []
        for f in self.cfg["files"]:
            src = self.path(f["src"])
            if src.is_file() and src.stat().st_size:
                found.append({**f, "path": src})
            elif not f.get("optional"):
                problems.append(f"kit file missing or empty: {f['src']}")
        return found, problems

    def version(self) -> str:
        try:
            run = lambda *a: subprocess.run(  # noqa: E731
                ["git", "-C", str(self.dir), *a], capture_output=True, text=True, check=True
            ).stdout.strip()
            return f"commit {run('rev-parse', '--short', 'HEAD')} of {run('show', '-s', '--format=%cs', 'HEAD')}"
        except (OSError, subprocess.CalledProcessError):
            return "an unversioned build"

    def guide(self) -> str:
        """The hand-written instructions with the shared parts in place."""

        def part(m: re.Match) -> str:
            file = PARTS / f"{m[1]}.md"
            return file.read_text().strip() if file.is_file() else m[0]

        return PLACEHOLDER.sub(part, self.path(self.cfg["agents"]).read_text())

    def render_agents(self, files: list[dict]) -> str:
        rows = ["| File | Size | What it is |", "| --- | ---: | --- |"]
        for f in files:
            where = (
                f"[`{f['as']}`]({f['as']})" if f.get("serve", True) else f"`{f['as']}` (kit only)"
            )
            rows.append(f"| {where} | {_size(f['path'].stat().st_size)} | {f['what']} |")
        text = self.guide()
        for key, value in {
            **self.cfg.get("words", {}),
            "files": "\n".join(rows),
            "kit": self.kit_rel,
            "version": self.version(),
            "url": self.cfg.get("url", ""),
        }.items():
            text = text.replace("{{" + key + "}}", value)
        return text

    def render_llms(self, files: list[dict]) -> str:
        url = self.cfg.get("url", "").rstrip("/")
        out = [
            f"# {self.cfg['title']}",
            "",
            f"> {self.cfg['summary']}",
            "",
            "A measured 3D model you can build on. Read agents.md first; the kit is everything in one zip.",
            "",
            "## Start here",
            "",
            f"- [agents.md]({url}/agents.md): frame, units, data, what is measured, comments, conventions, proposing changes",
            f"- [Agent kit]({url}/{self.kit_rel}): AGENTS.md and every file below in one zip",
            f"- [Kit manifest]({url}/kit/manifest.json): the file list with sizes and SHA-256",
            "",
            "## Files",
            "",
        ]
        out += [
            f"- [{f['as']}]({url}/{f['as']}): {f['what']}" for f in files if f.get("serve", True)
        ]
        return "\n".join(out) + "\n"

    # ---------------------------------------------------------------- build
    def build(self) -> list[str]:
        files, problems = self.files()
        problems += self.source_problems(files)
        if problems:
            return problems
        agents = self.render_agents(files)
        (self.site / "kit").mkdir(parents=True, exist_ok=True)
        (self.site / "agents.md").write_text(agents)
        (self.site / "llms.txt").write_text(self.render_llms(files))
        for f in files:
            dest = self.site / f["as"]
            if f.get("serve", True) and dest.resolve() != f["path"].resolve():
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f["path"], dest)
        listing = [
            {
                "path": "AGENTS.md",
                "bytes": len(agents.encode()),
                "sha256": _sha(agents.encode()),
                "what": "start here",
            }
        ]
        with zipfile.ZipFile(self.site / self.kit_rel, "w", zipfile.ZIP_DEFLATED) as z:
            _add(z, f"{self.slug}/AGENTS.md", agents.encode())
            for f in sorted(files, key=lambda f: f["as"]):
                data = f["path"].read_bytes()
                _add(z, f"{self.slug}/{f['as']}", data)
                listing.append(
                    {"path": f["as"], "bytes": len(data), "sha256": _sha(data), "what": f["what"]}
                )
        manifest = {
            "title": self.cfg["title"],
            "url": self.cfg.get("url"),
            "built_from": self.version(),
            "kit": self.kit_rel,
            "files": listing,
        }
        (self.site / "kit" / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
        return []

    # ---------------------------------------------------------------- check
    def source_problems(self, files: list[dict]) -> list[str]:
        """What can be checked without building: the instructions, the page and what the kit holds."""
        out = []
        src = self.path(self.cfg["agents"])
        if not src.is_file():
            return [f"handoff: the instructions file {self.cfg['agents']} is missing"]
        text, agents = self.guide(), self.render_agents(files)
        headings = " ".join(re.findall(r"^#+ (.+)$", text, flags=re.M)).lower()
        for word, what in SECTIONS.items():
            if word not in headings:
                out.append(f"handoff: {self.cfg['agents']} has no heading about {what}")
        for token in ("{{files}}", "{{kit}}"):
            if token not in text:
                out.append(f"handoff: {self.cfg['agents']} does not use {token}")
        for name in sorted(set(PLACEHOLDER.findall(agents))):
            out.append(
                f"handoff: nothing fills in {{{{{name}}}}}: no {PARTS.name}/{name}.md, and not in {self.manifest.name} \"words\""
            )
        page = self.path(self.cfg["page"])
        html = page.read_text() if page.is_file() else ""
        for href in ("agents.md", self.kit_rel):
            if f'href="{href}"' not in html and f'href="/{href}"' not in html:
                out.append(f"handoff: {self.cfg['page']} has no link to {href}")
        names = [f["as"] for f in self.cfg["files"]]
        for name in sorted({n for n in names if names.count(n) > 1}):
            out.append(f"handoff: two kit files are both called {name}")
        for name in names:
            if name in ("agents.md", "AGENTS.md", "llms.txt") or name.startswith("kit/"):
                out.append(f"handoff: kit file may not be called {name}")
        allow = self.cfg.get("allow", [])
        scans = NEVER + (PUBLIC_ONLY if self.cfg.get("public") else [])
        texts = [(self.cfg["agents"], agents)]
        for f in files:
            ext = f["path"].suffix.lower()
            if ext in PICTURES and not f.get("image_ok"):
                out.append(
                    f"handoff: {f['as']} is a picture; say why it is safe to hand out (image_ok)"
                )
            if ext in TEXT:
                texts.append((f["as"], f["path"].read_text(errors="replace")))
        for name, body in texts:
            for pattern, what in scans:
                for hit in {m.group(0) for m in pattern.finditer(body)} - set(allow):
                    out.append(f"handoff: {name} contains {what} ({hit[:40]})")
        return out

    def check(self) -> list[str]:
        files, out = self.files()
        out += self.source_problems(files)
        if out:
            return out
        agents = self.site / "agents.md"
        if not agents.is_file() or agents.read_text() != self.render_agents(files):
            out.append("handoff: site agents.md is missing or stale (rebuild the kit)")
        if not (self.site / "llms.txt").is_file():
            out.append("handoff: site llms.txt is missing")
        for f in files:
            if f.get("serve", True) and not _same(self.site / f["as"], f["path"]):
                out.append(f"handoff: site {f['as']} is missing or differs from {f['src']}")
        kit = self.site / self.kit_rel
        if not kit.is_file():
            return out + [f"handoff: {self.kit_rel} is missing (build the kit)"]
        with zipfile.ZipFile(kit) as z:
            inside = {i.filename: i for i in z.infolist()}
            if f"{self.slug}/AGENTS.md" not in inside:
                out.append("handoff: the kit has no AGENTS.md")
            for f in files:
                name = f"{self.slug}/{f['as']}"
                if name not in inside:
                    out.append(f"handoff: the kit has no {f['as']}")
                elif _sha(z.read(name)) != _sha(f["path"].read_bytes()):
                    out.append(f"handoff: the kit's {f['as']} is stale (rebuild the kit)")
            extra = (
                set(inside) - {f"{self.slug}/{f['as']}" for f in files} - {f"{self.slug}/AGENTS.md"}
            )
            for name in sorted(extra):
                out.append(f"handoff: the kit holds {name}, which handoff.json does not list")
        listing = self.site / "kit" / "manifest.json"
        if not listing.is_file():
            out.append("handoff: kit/manifest.json is missing")
        return out


def _repo_root(start: Path) -> Path:
    for p in [start, *start.parents]:
        if (p / ".git").exists():
            return p
    return start


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _same(a: Path, b: Path) -> bool:
    return a.is_file() and a.read_bytes() == b.read_bytes()


def _size(n: int) -> str:
    return f"{n / 2**20:.1f} MB" if n >= 2**20 else f"{max(1, round(n / 1024))} KB"


def _add(z: zipfile.ZipFile, name: str, data: bytes) -> None:
    info = zipfile.ZipInfo(name, ZIP_DATE)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    z.writestr(info, data)


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    handoff = Handoff(Path(args[0]))
    problems = handoff.check() if "--check" in argv else handoff.build()
    for line in problems:
        print(line, file=sys.stderr)
    if not problems:
        kit = handoff.site / handoff.kit_rel
        files, _ = handoff.files()
        verb = "ok" if "--check" in argv else "built"
        print(
            f"handoff {verb}: agents.md, llms.txt, {handoff.kit_rel} ({len(files) + 1} files, {_size(kit.stat().st_size)})"
        )
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
