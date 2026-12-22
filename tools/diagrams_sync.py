"""Copy site/diagrams into another project, pinned to one commit, and check that the copy is still that.

    python3 tools/diagrams_sync.py shared/diagrams                    # the skill's main
    python3 tools/diagrams_sync.py shared/diagrams --ref 1a2b3c4      # a commit, tag or branch
    python3 tools/diagrams_sync.py shared/diagrams --from ~/code/3d-model-skill    # a checkout, committed
    python3 tools/diagrams_sync.py shared/diagrams --check
    python3 tools/diagrams_sync.py site/diagrams --check --data site/data/diagram.json --page site/index.html

The copy rule, the same as for the viewer controls and the mini map: never edit the copy. Change it in
kylefritz/3d-model-skill, merge, then run this again. VERSION in the copy says which commit it is and the
sha256 of every file, so --check needs no network. This file is all a project needs from tools/: copy it too.

--check fails when a file was edited, is missing or is extra. With --data it also reads that diagram.json with
the copy's own checker, and with --page it makes sure the viewer's page has a way in. Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

REPO, PATH = "kylefritz/3d-model-skill", "site/diagrams"
FILES = ["README.md", "contract.js", "diagram.schema.json", "diagram_data.py", "diagrams.css", "diagrams.js", "dims.js", "export.js",
         "hlr.js", "index.html", "model.js", "panel.js", "project.js", "state.js", "svg.js", "worker.js"]


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "diagrams-sync"}), timeout=30) as r:
        return r.read()


def from_github(ref: str):
    commit = json.loads(get(f"https://api.github.com/repos/{REPO}/commits/{ref}"))["sha"]
    return commit, {f: get(f"https://raw.githubusercontent.com/{REPO}/{commit}/{PATH}/{f}") for f in FILES}


def from_checkout(root: Path):
    def git(*a):
        return subprocess.run(["git", "-C", str(root), *a], check=True, capture_output=True, text=True).stdout.strip()
    if git("status", "--porcelain", "--", PATH):
        raise SystemExit(f"{root}/{PATH} has changes that are not committed: a pinned copy has to be a commit")
    return git("rev-parse", "HEAD"), {f: (root / PATH / f).read_bytes() for f in FILES}


def sync(dest: Path, commit: str, files: dict[str, bytes]) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for name, body in files.items():
        (dest / name).write_bytes(body)
    (dest / "VERSION").write_text(f"repo: {REPO}\ncommit: {commit}\npath: {PATH}\n" + "".join(f"sha256 {name}: {sha(body)}\n" for name, body in sorted(files.items())))


def check(dest: Path, data: Path | None = None, page: Path | None = None) -> list[str]:
    bad, version = [], dest / "VERSION"
    if not version.is_file():
        if not (dest.name == "diagrams" and (dest / "../../tools/diagrams_sync.py").resolve() == Path(__file__).resolve()):    # the original has no pin
            return [f"{version} is missing: run diagrams_sync.py {dest}"]
        want = {}
    else:
        want = dict(re.findall(r"^sha256 (\S+): ([0-9a-f]{64})$", version.read_text(), re.M))
        if not re.search(r"^commit: [0-9a-f]{40}$", version.read_text(), re.M):
            bad.append(f"{version} names no commit")
        for name in sorted({*FILES, *want} - {p.name for p in dest.iterdir()}):
            bad.append(f"{dest / name} is missing")
        for name, h in want.items():
            if (dest / name).is_file() and sha((dest / name).read_bytes()) != h:
                bad.append(f"{dest / name} was edited here: change it in {REPO} and sync again")
    extra = {p.name for p in dest.iterdir() if p.is_file()} - {*FILES, *want, "VERSION", ".DS_Store"}
    bad += [f"{dest / name} is not part of the module: keep a project's own files outside it" for name in sorted(extra)]
    for js in dest.glob("*.js"):      # every file one of them loads is here
        for name in re.findall(r"""(?:from|import\(|new URL\()\s*'\./?([\w.-]+\.(?:js|css))'""", js.read_text()):
            if not (dest / name).is_file():
                bad.append(f"{js} loads {name}, which is not here")
    if data:
        bad += check_data(dest, data)
    if page and not re.search(r"""(?:href=["']|page:\s*["'])[^"']*diagrams/""", page.read_text()):
        bad.append(f"{page} has no link to the diagrams page")
    return bad


def check_data(dest: Path, data: Path) -> list[str]:
    if not data.is_file():
        return [f"{data} is missing: the project's exporter writes it (docs/diagrams.md)"]
    r = subprocess.run([sys.executable, "-B", str(dest / "diagram_data.py"), str(data)], capture_output=True, text=True)
    return [] if r.returncode == 0 else [f"{data}: " + (r.stdout + r.stderr).strip()]


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("dest", type=Path)
    p.add_argument("--ref", default="main", help="branch, tag or commit in the skill repo")
    p.add_argument("--from", dest="src", type=Path, help="a local checkout of the skill repo, instead of GitHub")
    p.add_argument("--check", action="store_true")
    p.add_argument("--data", type=Path)
    p.add_argument("--page", type=Path)
    a = p.parse_args()
    if not a.check:
        commit, files = from_checkout(a.src.expanduser()) if a.src else from_github(a.ref)
        sync(a.dest, commit, files)
        print(f"{a.dest}: {len(files)} files from {REPO}@{commit[:7]}")
    bad = check(a.dest, a.data, a.page)
    for b in bad:
        print("FAIL " + b)
    if not bad:
        print(f"ok   {a.dest} is the module as published" + (f", and {a.data} is good" if a.data else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
