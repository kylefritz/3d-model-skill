# The handoff: let someone else's AI build on the model

A model is worth more when the next person can pick it up: a co-owner asks their own AI to plan
an event layout, a contractor's agent prices a wall, a designer's lays out furniture. None of
them has your repo, and an agent that guesses the frame or reads an estimate as a measurement
does damage. So every published model carries a handoff: instructions written for an agent that
knows nothing, the data to download, and one zip to hand over.

## What the site serves

| Path | What |
| --- | --- |
| `/agents.md` | The instructions (below). |
| `/llms.txt` | A short index: the summary, then links to agents.md, the kit and each file. |
| `/kit/<slug>-agent-kit.zip` | `AGENTS.md` plus every data file, in one folder. The thing to hand to any AI. |
| `/kit/manifest.json` | The file list with sizes and SHA-256, and the commit the kit was built from. |
| the data files | Each at the same path it has in the zip. |

And in the viewer, a visible "Build on this model" line with links to the kit and agents.md, and
one sentence for people: *give the kit to your AI and tell it to read AGENTS.md.*

## What agents.md must say

Write it by hand, per model, in `handoff/AGENTS.md`. The check requires a heading for each:

1. **What this is**: the place, every name people use for it, the rooms, what the model covers.
2. **Frame and units**: origin, axes, units in the data and in the GLB, the rotation to north or
   to a site frame with the exact transform, how the GLB is oriented (glTF is Y up), how nodes are
   named. Most mistakes are frame or unit mistakes; put this near the top with real numbers.
3. **Files**: `{{files}}` becomes the table from `handoff.json`. Add "where to look for what".
4. **Measured and estimated**: the kinds the data uses, which parts are which, and the rules that
   follow (carry the kind with the number; tape a clearance before a plan depends on it; what is
   not modelled at all).
5. **Comments**: how to read and leave them, and that an agent asks its person before posting.
6. **Conventions**: data first, a source per value, real forms not scan meshes, colours from
   photos or makers' chips, names and ids that do not change, what stays private.
7. **Building on it**: layer your work in its own files in the model's frame, refer to ids.
8. **Proposing changes**: the agent cannot edit the published model; say how a correction, a
   bigger change and a proposal each reach the person who keeps it.

`handoff/AGENTS.md` in this repo is the example; copy its shape and replace every fact.

**Take the sections every guide shares from `tools/handoff-parts/`.** How to get the data, comments,
conventions, layering and proposing changes say nearly the same on every site, and copies drift. Write
`{{signin}}`, `{{comments}}`, `{{conventions}}`, `{{building}}` or `{{proposing}}` under your own
heading, give the few words they need in `handoff.json` (`"words"`), and add the site's own points
below. [The folder's README](../tools/handoff-parts/README.md) lists the parts and their words. The
frame, the files, the ids and what is measured stay hand-written.

## What goes in the kit

`handoff.json` lists it: `src` (the file), `as` (its path in the zip and on the site), `what`
(one line an agent can act on).

- **The source data**: the YAML the model is built from, with its sources.
- **A machine-readable summary** if the source is written for the generator and not for a reader
  (openings as "feet along a wall"): one JSON with the frames and the transform at the top, then
  rooms, openings, doors and fixtures, each with its footprint in the model's frame, its kind and
  its source. Write it with a small script next to the generator; copy values through, measure
  nothing.
- **`diagram.json`** ([diagrams.md](diagrams.md)): the walls, openings and rooms in inches, each with how sure it is. An agent
  can measure from it without opening the GLB, and link its person to a dimensioned drawing.
- **The built GLB**, the plans (SVG, PDF, DXF), the viewer's contract (`controls.json`).
- **The project's README**, if it holds the sources and open questions.

Keep out: photographs of people, private documents the sources only cite, credentials, anything
the site itself does not show. A kit is as private as its site and no more public.

## Build and check

```
python3 tools/agent_kit.py handoff.json          # make kit: writes site/agents.md, llms.txt, kit/, data files
python3 tools/agent_kit.py handoff.json --check  # part of make check and CI
```

`tools/agent_kit.py` uses only the standard library; copy it and `tools/handoff-parts/` into any model
repo. The zip is byte-identical for the same inputs. The check fails when:

- `handoff/AGENTS.md` lacks a heading about the frame, files, measured, comments, conventions or
  changes, or does not use `{{files}}` and `{{kit}}`;
- it holds a `{{name}}` that is neither a shared part nor one of the site's words;
- the viewer page has no link to `agents.md` or to the kit;
- a kit file is missing, empty, stale, or in the zip but not in `handoff.json`;
- a picture is listed without `image_ok` (why it is safe to hand out);
- a file holds a private key or something shaped like a credential, or, when `"public": true`
  (a site with no login), an email address or a phone number not in `allow`.

Run the build inside the site's build target and the check inside the target every deploy
depends on, so a site cannot go out without its handoff.

## Access

The handoff sits behind whatever the site sits behind, and adding it changes nothing about who
gets in. An agent that drives its person's signed-in browser can fetch the files. One that cannot
should be able to sign in as that person: on Cloudflare Access, turn on Managed OAuth for the site
(it admits nobody new; the site's own policies decide). `{{signin}}` tells the agent how to use it, or
`cloudflared access login` and `cloudflared access curl`. Otherwise it is handed the kit. Don't give
other people's agents a service token: it doesn't say who is asking and skips the sign-in list. Do not
let more people in or publish a private model's kit to make this easier: say what it would take and let
the owner decide.
