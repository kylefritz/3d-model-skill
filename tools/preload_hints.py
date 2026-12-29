#!/usr/bin/env python3
"""Tell the browser, in the page itself, every file the first picture needs.

    python3 tools/preload_hints.py site/index.html                      # rewrite the hints in place
    python3 tools/preload_hints.py site/index.html --fetch model/house.glb --fetch data/site.json
    python3 tools/preload_hints.py site/index.html --check --fetch ...  # fail if they are out of date; needs no build

Why: a page built from ES modules finds its files one layer at a time. The browser reads index.html, then
app.js, and only then learns that app.js imports GLTFLoader.js, which imports BufferGeometryUtils.js. And the
model isn't asked for until all of that has run. On a phone each layer is one more trip to the server
(150 ms and up), before a single byte of the model moves. With the hints every file starts at once.

It writes, between two marker comments in <head>:
  <link rel="modulepreload">  for every module the page's scripts import, however deep (static imports only)
  <link rel="preload" as="fetch" crossorigin>  for each --fetch file: the model and data the page always loads

A --fetch file must be one the page loads on every visit, with fetch() (three's loaders do). A file that
depends on a setting or a link doesn't belong: the browser would download it for nothing.

Standard library only. Reads the files beside the page; changes only the page, and only between its markers.
"""
import argparse
import json
import posixpath
import re
import sys
from pathlib import Path

START = "<!-- preload:start (tools/preload_hints.py writes these; make build keeps them current) -->"
END = "<!-- preload:end -->"
BLOCK = re.compile(r"[ \t]*<!-- preload:start\b.*?<!-- preload:end -->[ \t]*\n?", re.S)
IMPORTMAP = re.compile(r'<script\b[^>]*\btype=["\']importmap["\'][^>]*>(.*?)</script>', re.S | re.I)
MODULE_SRC = re.compile(r'<script\b(?=[^>]*\btype=["\']module["\'])[^>]*\bsrc=["\']([^"\']+)["\']', re.I)
MODULE_INLINE = re.compile(r'<script\b(?=[^>]*\btype=["\']module["\'])(?![^>]*\bsrc=)[^>]*>(.*?)</script>', re.S | re.I)
# import x from "y" · import "y" · export … from "y". Not import("y"): a file asked for later isn't needed first.
IMPORT = re.compile(r'''(?:^|[;}\n])\s*(?:import|export)\b(?:[^;'"()]*?\bfrom)?\s*["']([^"']+)["']''')
COMMENT = re.compile(r"/\*.*?\*/|(?:^|(?<=\s))//[^\n]*", re.S)


def on_disk(rel):
    """app.js?v=3 is the file app.js; the hint keeps the address as the page wrote it, or it wouldn't match."""
    return re.split(r"[?#]", rel, maxsplit=1)[0]


def imports_of(source):
    return IMPORT.findall(COMMENT.sub("", source))


def resolver(importmap):
    """specifier, the file that names it -> a path from the page's folder, or None for another site's file."""
    exact = {k: v for k, v in importmap.items() if not k.endswith("/")}
    prefixes = sorted((k for k in importmap if k.endswith("/")), key=len, reverse=True)

    def resolve(spec, base):
        if spec in exact:
            spec, base = exact[spec], ""
        else:
            for p in prefixes:
                if spec.startswith(p):
                    spec, base = importmap[p] + spec[len(p):], ""
                    break
        if re.match(r"^[a-z][a-z0-9+.-]*:|^//", spec, re.I):
            return None
        if spec.startswith("/"):
            return None  # from the site's root: where that is on disk isn't this script's to guess
        if not spec.startswith("."):
            return None if base or spec not in importmap.values() else posixpath.normpath(spec)
        return posixpath.normpath(posixpath.join(posixpath.dirname(base), spec))

    return resolve


def modules(page, html):
    """Every module the page's scripts import, in the order a browser would meet them, nearest first."""
    m = IMPORTMAP.search(html)
    resolve = resolver(json.loads(m.group(1)).get("imports", {}) if m else {})
    root = page.parent
    entries = [resolve(s if s.startswith((".", "/")) or ":" in s else "./" + s, "") for s in MODULE_SRC.findall(html)]
    entries = [e for e in entries if e]
    layer = []
    for e in entries:
        layer.append(e)
    for inline in MODULE_INLINE.findall(html):
        layer += [r for r in (resolve(s, "") for s in imports_of(inline)) if r]
    seen, order = set(entries), []
    for e in layer:  # an inline script's own imports are hinted; a src= entry is already in the page
        if e not in seen:
            seen.add(e)
            order.append(e)
    while layer:
        nxt = []
        for rel in layer:
            f = root / on_disk(rel)
            if rel.startswith("..") or not f.is_file():
                continue
            for spec in imports_of(f.read_text(encoding="utf-8", errors="replace")):
                r = resolve(spec, rel)
                if r and r not in seen and not r.startswith("..") and (root / on_disk(r)).is_file():
                    seen.add(r)
                    order.append(r)
                    nxt.append(r)
        layer = nxt
    return order


def block(page, html, fetches, there=True):
    lines = [START]
    lines += [f'<link rel="modulepreload" href="{m}">' for m in modules(page, html)]
    for f in fetches:
        if there and not (page.parent / on_disk(f)).is_file():
            raise SystemExit(f"preload_hints: {page.parent / f} is not there, so the page can't load it on every visit")
        lines.append(f'<link rel="preload" href="{f}" as="fetch" crossorigin>')
    lines.append(END)
    return "\n".join(lines) + "\n"


def rewrite(page, fetches, there=True):
    html = page.read_text(encoding="utf-8")
    bare = BLOCK.sub("", html, count=1)
    new = block(page, bare, fetches, there)
    # After the import map: a module preloaded before it can't have its "three" looked up, and the page stays blank.
    m = IMPORTMAP.search(bare)
    if m:
        at = m.end()
        at += 1 if bare[at:at + 1] == "\n" else 0
    else:
        head = re.search(r"</head>", bare, re.I)
        if not head:
            raise SystemExit(f"preload_hints: {page} has no </head>")
        at = head.start()
    early = re.search(r'<link\b[^>]*rel=["\']modulepreload', bare[:m.start()] if m else "", re.I)
    if early:
        raise SystemExit(f"preload_hints: {page} has a modulepreload before its import map; move it below, or delete it")
    return html, bare[:at] + new + bare[at:]


def main():
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("page", type=Path)
    a.add_argument("--fetch", action="append", default=[], metavar="FILE", help="a file the page always loads with fetch(), from the page's folder")
    a.add_argument("--check", action="store_true", help="change nothing; fail if the hints are out of date")
    o = a.parse_args()
    # --check only compares the list, so it can run on a fresh checkout, before the build has made the --fetch files
    old, new = rewrite(o.page, o.fetch, there=not o.check)
    n = new.count('rel="modulepreload"'), new.count('rel="preload"')
    if old == new:
        print(f"preload_hints: {o.page}: {n[0]} modules, {n[1]} files, up to date")
    elif o.check:
        sys.exit(f"preload_hints: {o.page} is out of date: run `make build` (or this script without --check)")
    else:
        o.page.write_text(new, encoding="utf-8")
        print(f"preload_hints: {o.page}: wrote {n[0]} modules, {n[1]} files")


if __name__ == "__main__":
    main()
