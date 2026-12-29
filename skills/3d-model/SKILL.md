---
name: 3d-model
description: Build a measured, parametric 3D model of a house from phone LiDAR scans, tape measurements and spec sheets, and publish it as a static web viewer (GitHub Pages or Cloudflare). Use when someone wants to scan a house or room, turn a scan into a clean model, show design options (paint, siding, a new door, porch colors) in a browser, register a scan to a model, make construction drawings, a permit-review drawing set (plans, elevations, sections, schedules), a cut list or a buy list from the model, get floor plans, sections, elevations or a dimensioned 2D diagram of a room or a whole floor (SVG, PNG, PDF, DXF), record an animated walkthrough, check the model against photos by standing where each was taken with the photo laid over the model, publish or fix the viewer (Walk mode, the phone joystick, the mini map, the 2D diagrams, the north indicator, the Comment button), read and answer the notes people send from the viewer, or make a model agent accessible (agents.md, llms.txt, an agent kit) so someone else's AI can build on it.
---

# 3d-model

The model is a clean, editable house built from measured numbers. It is not the scan.
Scans are lumpy and stop where the phone stopped. The scan is the evidence the numbers
answer to. The repo this skill ships in is a working example: a made-up rowhouse with
four claddings, eight paints, porch colors and sliders, three real sliding doors,
construction drawings for each, and two animated tours.

```
brief -> capture (LiDAR + tape) -> register -> model/house.yaml (numbers + sources)
  -> model/build.py -> site/ (house.glb, options/*.glb, controls.json)
  -> model/drawings.py -> site/drawings/ (sheets, cut list, buy list, PDFs)
  -> model/diagram.py -> site/data/diagram.json -> tools/drawing_set.py -> site/drawings/set/ (plans to schedules)
  -> make check (numbers, drawings, and make geometry: do the parts fit)
  -> make look, read, fix, look again -> publish (GitHub Pages or Cloudflare)
```

Read the doc for the step you're on: `docs/capture.md`, `docs/model.md`, `docs/viewer.md`,
`docs/parameters.md`, `docs/geometry-check.md`, `docs/look.md`, `docs/drawings.md`, `docs/diagrams.md`,
`docs/publish.md`, `docs/comments.md`, `docs/minimap.md`, `docs/photos.md`, `docs/handoff.md`.
`docs/brief.md` comes before any of them.

## Before you start: the brief

Fill in `docs/brief.md`'s template with the owner: what decision the model is for and who reads it,
deliverables, frame and units, evidence and what wins when two sources disagree, tolerances as ranges
("1/4 to 1/2 in", never "snug"), how parts meet and move, what the model can't know, acceptance
checks, the points where the owner decides, and limits. Ask what's missing before drawing anything.

## 1. Capture

Ask which phone they have. LiDAR means an iPhone Pro (12 Pro or later) or an iPad Pro.
Recommend Scaniverse (free, on-device, exports GLB mesh and PLY points from one
capture). Give them `docs/capture.md`'s walking rules: short overlapping scans under 5
minutes, slow, about 5 m range, exteriors as a loop in both directions, glass and blinds
lie, tape one dimension per scan.

**Getting the scans off the phone.** Walk them through it one step at a time and wait for
them to confirm each step. Every scan goes out twice, mesh first and then points:

1. In Scaniverse, tap the scan to open it.
2. Tap **Share**.
3. Tap **Export Model**.
4. Pick **GLB** (color images). Send it to the laptop: **AirDrop** is easiest on a Mac;
   otherwise use Files / iCloud Drive or email.
5. Back on the same scan: **Share → Export Model → PLY** (point cloud). Send that too.
6. Repeat for each scan.

When the files land (AirDrop puts them in `~/Downloads`), rename both files of a pair to
the same date and place (`2026-09-11-rear-yard.glb` and `.ply`) and move them into
`captures/`. Check that every GLB has a PLY with the same name. A missing half means a
re-export, not a re-scan.

**An app that logs camera poses, depth and planes** is worth it when photos matter as much as walls: each
keyframe becomes a reference photo with its camera already solved. What the bundle should hold, the
axes (ARKit and Nerfstudio are OpenGL cameras in a Y-up world, COLMAP isn't) and the conversion
(`from_pose()` in `tools/solve_camera.py`) are in `docs/capture.md`, "An app that logs its poses".

Without LiDAR: photos plus COLMAP or VGGT get shape but not trustworthy scale. Tape one length of
3 m or more that the capture sees end to end. With known poses, triangulate before dense stereo.

## 2. Register

Fix one origin on a durable feature (outside face of a masonry wall at finished floor)
and never move it. `uv run tools/register_scan.py scan.ply site/model/house.glb --out out/<name>`
levels, aligns (FPFH + RANSAC, then point-to-plane ICP) and writes residuals plus a
deviation cloud. When the automatic coarse step fails, pick 3 matching points by eye
and pass `--seed`. Record the residual with the transform and don't claim better.
Run `make demo-scan` first if anyone doubts the tool.

Fitting one scan into another (inside into outside) on near-square rooms is ambiguous by
quarter turns, and a rule-based fit picked the wrong one. Match features that can't be
confused (window glass), have two or three independent pickers (agents) choose them, and
fit only where they agree. A long exterior loop drifts: bend it back onto pinned anchor
walls rather than accepting a rigid fit with a large residual. No scan at all? Place the
house from public lidar (roof edges and ridge from first returns) and take sizes from
known objects in photos (an 80" door, siding courses, brick courses), with the error bar
in the source (`estimate ±12"`). `docs/capture.md`, "No scan", has the details.

**Only a picture of a floor plan?** Don't model yet. Read every wall and opening into a table with a
source each, and run `uv run tools/trace_plan.py plan.jpg trace.yaml`: it draws the table over the
picture, mismatches in red, and fails until they are gone (`docs/capture.md`).

Then make the scan-vs-model sheets (`uv run tools/scan_sheets.py <registered.ply>`): plan
cuts per floor and a long section, scan in black, model in red, 1' grid, with the
median distance printed. Read every sheet. A mismatch is a measurement to fix or furniture
to ignore, and the sheet can't tell which. Ship the registered points as the viewer's
scan layer (`site/scan/points.glb`) so anyone can ghost the model and check.

## 3. Model

Numbers go in `model/house.yaml` in feet and inches, each group with a `source`
(`tape`, `scan`, `drawing`, `spec`, `estimate`). Use actual lumber sizes, not nominal (a 6x6
is 5 1/2"), and measure old members rather than rounding them to modern sizes.
Geometry comes from generators in `model/build.py`, written in wall coordinates
(u along, z up, t out), so cladding, trim and windows work on any wall.

Products come from the maker's sheet: unit size, rough opening, jamb depth, colors,
and the URL go in YAML with `source: spec`. Mark anything the sheet doesn't publish as
an estimate. Maker colors have names, not hex values. Approximate the hex and say so.

**Real forms, never the scan mesh.** A model made from the scan mesh reads as splotchy,
and people ask for it to be redone. Walls have thickness; openings have frames, sashes and
glass; stairs have risers and treads; furniture is modelled pieces. The scan is a
reference layer, off by default. Every card and source says measured, estimated or
proposed. Where a stylised drawing and a stated measurement disagree, build to the
measurement, keep it in one constant, and note the conflict. More in `docs/model.md`,
"Evidence": date every photo, prefer the newest, ask the owner one concrete question
rather than guess, and measure twice against a second scale.

Also set, before anyone looks at it:

- `existing:` in `options.yaml`: the house as measured. The viewer's Existing / Proposed
  switch shows it without losing the design.
- `site:` in `house.yaml`: `anchor` lat/long, `y_bearing` (compass bearing of +Y) and
  `lot_depth`. They drive the real sun, the compass and the lot lines. Take the bearing
  from a map and check it against a dated photo's shadows.
- `lights:` for dusk (porch ceiling, sconces, a lamp per room) and `section` views (a cut
  height in inches) for floor plans.
- `rooms:` in `house.yaml` for the mini map, and the reference photos in `model/refs/*.yaml`
  (section 5). Every model ships with both.
- The **diagram data**, `site/data/diagram.json`, written by the generator (`model/diagram.py` here). Every model ships with
  it. "The 2D diagrams", below.

## 4. Parameters

Four kinds, cheapest first (details in `docs/parameters.md`):

- **color**: recolor every material with a given name (`paint.body`). Name materials for the
  paint, not the part.
- **swap**: build one GLB per value, chosen by a slot template
  (`options/rear-{door}-{cladding}.glb`). Something that depends on two choices is a
  cross product, so keep those parts small.
- **range**: move a named node (`door.operable`) by a distance the generator wrote from
  the spec.
- **steps**: a slider over a few values that change shape (porch depth, roof pitch,
  guard height). Build every stop as its own GLB. Don't stretch geometry in the browser:
  the drawings and cut list have to describe the porch on screen. Pick the stops from
  real limits (36" guard minimum, 1/2 in 12 for metal roofing) and check them.

**Tours** are keyframes (eye, target, time, optional `set`) in `options.yaml`. The viewer
plays them; `tools/record_tour.py` renders them frame by frame to MP4 and GIF. Check a
new path with `--every 1` and read the contact sheet before recording. Keep the target
on the subject when swinging around, because a camera passing over its own target flips.
Walk through the open half of a slider, not the meeting stiles.

Add the field to `model/options.yaml`, build the geometry, `make check`. The viewer
should rarely need a change.

## 5. Check and look

`make check` catches sources, door fit, code basics (riser 7 3/4" max, tread 10" min,
baluster gap under 4", guard 36"), missing option files, the phone weight budget, a stale
build (the `source_sha256` fingerprint), drawings that disagree with the GLBs, and model
materials missing from a drawing set's coverage table.

**`make geometry`** (`docs/geometry-check.md`) checks the solids: parts that overlap, parts that
float, faces that share a plane, and moving parts swept through their whole travel. Broken cases
run beside the real ones and must fail (a slider reversed, a part lifted). What it finds is
fixed or goes in the ledger with a reason: `intended` (a lintel set into brick) or `known`
(a defect, still to fix). New ones fail the build.

**`make walkways`** (`docs/walkways.md`) finds the widest way between two spots, with the furniture in
and out, and fails when the furniture narrows it to under 32". A narrow old doorway is reported, not
failed. Choose routes to where people go: bedside, desk, stove, back door.

**`make clay`** shoots the review set in flat gray. Settle size, place and walkways there before any
color, then materials, then lamps. It doesn't count as a round.

**Then look, at least twice. This isn't optional**, and green checks don't replace it: the example's
first record lists sixteen defects, made with every check passing. Details in `docs/look.md`.

1. `make serve`, `make look ROUND=1`: four corners, front, back, top, a cut per floor, dusk, every room,
   every reference photo's camera, a phone. Tiled in `out/look/round-1/`. It fails by itself on a
   cropped or black subject, a blocked room view, or a file that didn't load; the rest is yours to see.
2. **Read every sheet** against the list of common misses: cropped subject, floating part, missing
   support, faceted curve, black interior, z-fighting stripes, inside-out face, part through a wall or
   ceiling, door that can't open, roof past the ceiling, unlit night view, mirrored or buried
   lettering, stand-in that reads cheap. Zoom in on what a tile can't settle.
3. Record each defect in `model/looks/<date>-<slug>.yaml`: name, where, round, and the fix, or
   `estimate, not fixed` and why, or `handed on` with the issue or pull request. Fix, rebuild, `make look ROUND=2`, read it all again. A round that finds
   nothing says what was looked at. `make check` fails while anything is open.
4. Put the sheets in the pull request. Never one with a private photo in it.

After three rounds on one surface, call it an estimate instead of tuning the measurement.
For one part, frame the shot from its bounding box and hide what's in front.

- **A review pass beats one more look.** Agents compare the model with the photos room by
  room and facade by facade and write corrections as data; apply them as data, and keep a
  log of which were applied and which weren't.
- **Reference photos are the strongest check there is.** Solve each photo's camera from
  corners whose position is already known (`uv run tools/solve_camera.py`, a pinhole fitted
  by least squares), record it in `model/refs/<part>.yaml` with its residual (`fit_px`), and
  the viewer lets anyone stand in that photo with it laid over the model. On a real house the
  owner found a missing window and a kitchenette on the wrong wall in minutes this way,
  after other reviews had passed both. No facade or room is checked until a photo has been
  laid over it. Rules, all in `docs/photos.md`:
  - Never list a photo that shows people (`people: true` or a `never:` list keeps the record
    and `tools/refs.py` refuses it).
  - A camera solved from a dimension read off the same photo is weak: the solve agrees with
    itself, not the house. Its yaml must say `weak: true` and why; the viewer shows it.
  - Private photos are served only behind sign-in: mark the refs file `private: true`, keep
    the files out of git, and build with `--private-photos` only for a site that is.
  - The known points must line up within about 10 px before you judge anything else by a
    photo. Three rounds on one thing, then call it an estimate.
- **Check the live site by counting**, not by a screenshot that may show a spinner: open it
  in Playwright, traverse the scene for the new parts, and check the script's version.

## 6. Drawings, cut list, buy list

Every model ships a **drawing set** (`docs/drawings.md`, "The drawing set"): cover, site, plans, roof,
elevations, sections and schedules, as SVG, PDF at true scale and layered DXF, drawn from
`diagram.json` and the viewer's own GLBs. No Blender.

1. Pick the `profile` in `model/sheets.yaml`: `permit-review` for a change, `existing-record` for a
   building as it is, `interior`, or `object`. It decides which sheets are required. A sheet you leave
   out needs a reason under `omitted:`.
2. Give each design state its GLBs, each material a role, and each sheet a `brief`, how `sure` it is
   and what is `open`. Never type a dimension there.
3. `make sheets`, then `--check` (current, complete, readable, true to the model, to scale, estimates
   marked), then `--png` and **read every sheet**, whole and at phone width, two rounds.
4. **"Prepared for permit review", never "permit-ready".** Don't draw a seal, a surveyed lot line, a beam
   size or a footing that nobody supplied. The cover lists who has to supply what.
5. Link it from the viewer and list the PDF and DXFs in `handoff.json`.

Then the close-up **installation sheets**, one per piece of work. The rule is **one set of numbers**: they call the same
layout functions the 3D generator does (`build.rear_opening`, `build.rail_runs`,
`build.baluster_layout`), never a copy. Add new ones to `build.py` and use them in
both places.

1. Write the brief first in `model/drawings.yaml`: title, what was asked, confidence,
   open items. The sheet prints all three.
2. Draw with the `Svg` kit in `model/drawings.py`: `dim()` for dimensions, `note()` for
   callouts, classes (`brick`, `pt`, `steel`, `eng`) instead of colors. One set per
   option that changes the drawing, and link it from the viewer section with a
   `drawings:` template.
3. Pieces go on the cut list from the same layout; `buy()` packs them with kerf.
   `make check` proves drawn = cut = bought and no board is bought for nothing.
4. `make check-drawings` must pass: no overlapping or crossed labels, nothing off the
   sheet, crossing leaders, or labels under 9 px on a phone. The first run on a new
   sheet usually fails. Move the label; don't shrink it.
5. Screenshot every sheet and read it. A passing check doesn't make a sheet clear.
6. Anything structural gets "by engineer" and an open item. The sheets say "not for
   construction".
7. Fill the set's `coverage:` table: every material in its GLBs is either `buy` or says
   whose it is. A buy list with silent gaps looks complete, and that's worse than having none.
8. Where it can, `check.py` cuts the GLB and compares it with the drawing (the hole in the
   brick against the masonry opening, baluster sections against the cut list). Add a cut
   check like that for each new kind of sheet.

These sheets are for a job someone will do. For a plan of a room, a section, a side of the house or "how wide is
that", don't draw one: send a link to the 2D diagrams (below).

## 7. Publish: ask which

Ask: **"GitHub Pages or Cloudflare?"** Then follow `docs/publish.md`.

- **GitHub Pages** (default for open source and demos). The included workflow builds,
  checks and deploys on push to `main`. Enable it with
  `gh api -X POST repos/OWNER/REPO/pages -f build_type=workflow`.
- **Cloudflare Workers static assets** (for a real house with its own domain).
  `npx wrangler@4 deploy` with `wrangler.jsonc`: a `custom_domain` route for its one address
  (`workers_dev` and `preview_urls` stay off, so nothing gets round a sign-in), and logs, traces
  and issues on from the first deploy. Tokens stay in the environment, never in git.

Publishing is outward-facing. Confirm before the first deploy, and strip private notes
(addresses, correspondence, security details) from anything that goes into a GLB.
Reference photos of a real house are private unless the owner says otherwise: a public
host gets the default build, which leaves out every refs file marked `private: true`
(`docs/photos.md`, "Rules"). Photos of people are never published.

Serve it compressed (`docs/publish.md`, "Compression"). A GLB is mostly floats that
repeat, so it shrinks 5-20x, but only if something compresses it. Check with
`curl -sI -H 'Accept-Encoding: gzip, br' <url>/model/house.glb` and look for
`content-encoding`. GitHub Pages gzips GLBs. Cloudflare doesn't by default, since
`model/gltf-binary` isn't on its list. For a big real model, run `gltf-transform meshopt`
on the export too. Never `gltf-transform optimize`: its dedup and join steps merge
materials and nodes, and the viewer finds them by name.

On Cloudflare the viewer also takes comments (section 8): create the D1 database first
(`npx wrangler@4 d1 create 3d-model-comments`, id into `wrangler.jsonc`) or delete the
`d1_databases` block to go without. GitHub Pages has no server, so no comments; the button
hides itself there.

After a deploy, prove it: `uv run tools/verify_live.py <url>` compares every file with
the live site, byte for byte, plus the fingerprint. The Pages workflow's `verify` job does
it against the exact artifact it deployed. "CI is green" isn't proof the site is right.

## 8. Comments from the viewer

On Cloudflare the viewer has a **✎ Comment** button: people tap things (numbered pins that
keep the 3D point and the piece's `kp_id`/`kp_label` extras or node name), draw with a pen,
write a note and send it. `worker/index.js` stores it in D1 with a JPEG of the view (pins
and ink drawn in), the camera and a deep link. Details in `docs/comments.md`.

**Pick them up** (needs only this machine's wrangler login; `--local` for `make dev`'s copy):

```
make comments                                     # open notes (ALL=1 for every note)
uv run tools/comments.py show ID                  # the note; picture -> out/comments/ID.jpg
uv run tools/comments.py reply ID "text" [--status done|wontfix|open]
```

- The SessionStart hook in `.claude/settings.json` runs `tools/comments.py --hook`, so a
  session opens with the open notes in context. It's silent when there are none, offline,
  or before the database exists.
- **Look at the picture before acting.** Pen marks exist only there. A note with no pins or
  ink gives only the camera: recreate the view at the picture's aspect (the `cam` eye and
  target) and raycast to find what's in the middle of it.
- Act on it like any change (the YAML, `make check`, a PR, a deploy), then reply saying what
  changed and where. **Replies are public** on the site: keep them about the model, with no
  addresses or private detail.
- The POST endpoint is public (honeypot, size caps, no login). If spam shows up, suggest
  Turnstile on Send or Cloudflare Access on `/api/*`.
- The Worker takes notes only for names in its `MODELS` set; `make check` keeps that equal to
  `name:` in `options.yaml`. Rename both together.
- Viewer rules learned the hard way: the pen's canvas sits *below* the panels (z-index), or it
  eats the click on Send; keep the user's tool after a send (back in Point, a drag orbits
  instead of drawing the next circle); pin `compatibility_date` to one `wrangler dev`'s
  bundled workerd supports.

## 9. The handoff: let someone else's AI build on it

Every published model carries what another person's agent needs to pick it up (plan a layout, add
a wall, price a change) without this repo. `docs/handoff.md` has the details.

- **`/agents.md`**, from a hand-written `handoff/AGENTS.md`, for an agent that knows nothing: what
  the place is and its names; the frame and units with the exact transform and how the GLB is
  oriented; a table of the files; what is measured and what is estimated; how to read and leave
  comments; the conventions; how to build on the model without editing it; how to propose a
  change. `/llms.txt` is a short index.
- **`/kit/<slug>-agent-kit.zip`**: `AGENTS.md` plus the source YAML, the built GLB, a
  machine-readable JSON of rooms, openings and fixtures (with kind and source), the plans. Each
  file is also served on its own; `kit/manifest.json` has sizes and SHA-256.
- **In the viewer**: "Build on this model", the two links, and one line for people.
- **Don't write what every guide says again.** Getting the data, comments, conventions, layering and
  proposing changes come from `tools/handoff-parts/` (`{{comments}}` in the guide); the frame, the
  files, the ids and what is measured are yours to write.
- `handoff.json` lists the files; `make kit` builds (`tools/agent_kit.py`, standard library
  only); `make check` and CI run `--check`, which fails on a missing section, a missing link, a
  stale or missing file, a credential, or (public sites) an email address or phone number.
- **Write the frame section from the code, not from memory**: read the transform out of the
  generator and test one known corner through it. A wrong rotation in agents.md sends every agent
  that trusts it to the wrong place.
- **Access stays as it is.** The kit is as private as the site. Behind a login, a person's own agent
  signs in as that person (`{{signin}}` tells it how) or is handed the kit. Never add
  a token or publish a private kit to get round that; tell the owner what it would take.
- Nothing goes in the kit that the site does not already show: no photos of people, no private
  documents, no credentials.

## Measure the model

Size is something to show, not to cut. Never decimate, simplify or split a model to make
it smaller: serve it compressed instead (float geometry brotlis about 4x) and let people
see what it weighs. `make build` writes `site/stats.json` (bytes raw, gzip and brotli,
triangles, vertices, draw calls, materials, textures, scan points per GLB) and the viewer's
"Model details" shows it for what's on screen. `make stats` prints it. Say the size when
you publish.

**A page can be light and still freeze.** Each kind of material is a shader the browser compiles before
the first picture. `make startup` counts them on the running page and times the freeze. Over about 40,
share materials that differ only in color, and don't light a room with many live lamps.
Details in `docs/publish.md`, "Startup".

Log every modelling session: `make tokens SESSION=<id prefix> TITLE="..."` appends its
tokens, lead and workers apart, to `model/worklog.yml`, and the viewer's work log prices it
as an API list-price equivalent. Details in `docs/publish.md`, "Size, stats and the work log".

## Keep it cheap: a thin lead and a worker per part

A modelling session's cost is turns times context, not this file. One lead that read a
250 KB site file and full-size stills carried them on every later turn, and re-read about
300M cached tokens over ~640 turns. A redesign of the same scale run the way below used
about 40% of the tokens and of the cost.

- **Route by whether a script can check the result.** An exact spec with a passing check goes to
  the cheaper model. Hard drawings, old plans, ambiguous briefs, long jobs and anything that edits a
  master file go to the larger one. Limits that must hold go in permissions and gates, not
  prose. Checks finish in about a minute and run on the exported file. Reasons and dated figures
  (December 2026), and when a standalone CAD tool like Claude 3D Builds fits (one small part, never the
  house), are in `docs/routing.md`.
- **Split before designing.** When `build.py` (or one site file) passes about 60 KB, split it
  into one module and one numbers file per part (a room, a facade, the yard) before any
  design work, and prove the split is a no-op: the build writes byte-identical GLBs (`cmp`, or
  the `sha256` in `controls.json` assets).
- **The lead stays thin.** It reads the request and the outline (`rg -n "^def "`), writes
  one shared brief (frame, levels, layers, the loop, what counts as a stand-in) and a
  paragraph of design direction per part, and reads one contact sheet per part per round.
  It never reads a big file whole or a full-size still.
- **One worker per part**, cheaper when its part has a check (`model: sonnet` on the Agent call), each
  owning its module and numbers file. Workers draft small (half-size, low-sample stills;
  for the viewer, a small Playwright viewport), tile them into one sheet, pipe build output
  through `tail`, and hand back about 250 words, the sheet's path, and "still weak". The
  lead sends one polish round to the same worker (SendMessage), so its context is reused.
- **Shared checkout rules**, in the brief:
  - Keep your module importable at all times. Write a big rewrite to `<module>_next.py`,
    compile it (`python -m py_compile`), then swap it in one step; a half-written module
    breaks every sibling's build.
  - Prefix new material names with your part (`kitchen.counter`), so recolors and the
    drawings' coverage table don't collide.
  - Interiors must be lit: the commonest worker failure is a correct room rendered nearly black.
  - Shared files (views, materials, `options.yaml`) get small targeted edits; the lead does
    the full build, `make check` and the drawings at the end.
- **Cap machine load** when the machine is shared: one render at a time behind a lock (for
  example `flock /tmp/render.lock <cmd>`), at low priority (`nice -n 10`). Two renders at once
  are rarely faster than one after the other.
- **Watch the size each round.** Detail multiplies: ask every worker for the face count of
  each repeated part (a tree, a chair, a baluster) and how many it placed, and look at
  `make stats` before the next round. Big is fine; big by accident isn't.
- **Stand-ins read as cheap**: ball shrubs, a flat green board for a hedge, glowing signs,
  string lights everywhere. Use what a built project has: real materials, planters of
  leaning blades, signs lit from above, light in the structure. Workers list the stand-ins
  they left under "still weak"; read that list before you accept a sheet.

After each session, log it (`make tokens`), so the next one can see what this cost.

## The default viewer: every model ships with these

These are part of every site, not extras. Check each one off before showing a model to anyone:

- [ ] **The shared controls** (`site/viewer-controls/`): the one key map, Walk, the joystick,
      the view angle, the `?` help. Below.
- [ ] **The mini map** (`site/minimap/`, with `site/map-walk/`): rooms and places by name, a tab per
      floor, tap to walk there. The generator writes it from the model's own rooms.
- [ ] **The camera in the link** (`site/camera-link/`): move, reload, and stand in the same place, on
      foot if you were on foot. A plain link opens on the overview, never on foot.
- [ ] **The 2D diagrams** (`site/diagrams/`): plans, sections, walls and sides of any room, floor or the
      outside, dimensioned, from the generator's `diagram.json`; the page, and the button in the viewer. Below.
- [ ] **Photos over the model** (`site/photos/`): every reference photo listed, pinned, and
      standable, with the Model ↔ Photo slider and `?photo=<id>` links. At least one outside
      and one inside; each with `fit_px`; none of people; private ones only behind sign-in.
- [ ] **The north indicator** (`site/compass/`): a dial always in sight, in orbit, plans and
      Walk, desktop and phone; needle to true north, N upright, from `site.y_bearing`; it agrees
      with the mini map's north arrow, and one direction you know checks its sign.
- [ ] **The handoff** (`handoff.json`, `handoff/AGENTS.md`): `/agents.md`, `/llms.txt`, the
      agent kit zip and a "Build on this model" link, so someone else's AI can build on it.
      Section 9.
- [ ] **Drawings** (`model/sheets.yaml`, `/drawings/set/`): the sheets its profile requires, checked,
      linked from the viewer and in the kit, every estimate marked, every sheet read twice. Section 6.
- [ ] **A look record** (`model/looks/`), two rounds or more, nothing open, its sheets in the pull
      request; and `make geometry` clean but for its ledger. Section 5.
- [ ] **Browser checks pass on a desktop and a phone**: `make test-controls`,
      `make test-links`, `make test-minimap`, `make test-diagrams`, `make test-photos` (they drive the page; reading
      code isn't a test).

## Viewer controls

**Use the shared module, `site/viewer-controls/`** (its README has the API). It holds the one key
map every viewer uses, Walk, the orbit keys, the view angle (lens presets, `[` `]`, saved in the
link), double-tap, the joystick, the `?` help screen and the zoom guard. A site mounts it and
supplies hooks (what's solid, its views, design states for P, a sun clock for `,` `.` `;` `'`).

- **Extend, don't rebind.** W/A/S/D, Q/E, the arrows, G, Esc, R, `[` `]`, 1-9, P, F, L and ?
  mean the same on every site, in walk and in orbit (the nearest equivalent). A site may add
  free keys (`extraKeys`), never reassign one: `node tools/check_keymap.mjs` fails if it does.
  A movement letter must never be a command (no "W starts walking", "D drives").
- **Improve it here, copy it out.** A site that needs a change forks the one function, then
  sends the fix back to `viewer-controls/` so every site gets it.
- Keys pause while any field has focus and while a comment panel is open (`hooks.blocked`).
- **Ground that is a scan, or stairs to climb:** `site/footing/` gives Walk its floor and walls.

### The mini map

Every viewer with rooms or named places gets the mini map, `site/minimap/` (contract, wiring
and layout in `docs/minimap.md`): a small plan with the house outline, the rooms by name, the
named places outside, a tab per floor and the camera's position and direction. A tap on a spot
or a name starts Walk there, standing on that floor.

- **The generator writes the map** (the contract's `minimap` key) from the same data as the
  geometry: outline, room polygons with each floor's height, places. Don't draw it by hand in
  the viewer. No room data yet: map the outline and the named places, and say so.
- **The viewer supplies `pose` and `go`, nothing else, and `site/map-walk/` makes both.** Don't write
  the ray down to the ground again: five of the seven sites that did got it wrong. Tap a
  neighbor's house and a bush by the wall to see that it's right.
- **Keep it clear of the walk pad and the joystick** on every screen (`--mm-max-h`,
  `--mm-top`) and, made bigger, of a side panel (`--mm-big-w`); a "Map" pill on a phone until
  asked for, hidden in full screen and while commenting. Turn the phone on its side too: "the
  height less so much" goes below zero there, and the map loses its plan.
- **Test it in a browser, desktop and phone:** tap three or more places on different floors
  and check each ends in Walk, in that place, on its floor (`tools/check_minimap.py`).
- Improve it here and copy it out, as with the controls.

### The 2D diagrams

Every model ships with `site/diagrams/` (adding it: the module's README; the data and design: `docs/diagrams.md`).
A person taps a room, several, a floor or the outside; picks bird's eye or profile; drags the cut; turns layers on
and off; puts a dimension between any two points; shares the link, or saves SVG, PNG, PDF to scale or DXF.

- **The generator writes `diagram.json`** from the same numbers as the geometry, never from the GLB: slicing a display
  mesh gives hollow walls. Use `diagram_data.py`; it refuses a wrong file. Each thing says how sure it is (`basis`,
  `source`), and an estimate prints dashed with a ±. Leave out what you don't know: the drawing says what is missing.
- **Ids are in people's links.** Never rename one.
- **Copy it like the other parts**: `sitekit` in a repo that has one, else `tools/diagrams_sync.py`. Either pins the
  commit in `VERSION`. `tools/diagrams_sync.py --check` in the site's check reads both, and fails on an edited copy, a
  wrong `diagram.json` or a viewer without the link. Fix the module here, then sync.
- **Compare it with the 3D model** once per project: a plan of each floor, a section, each side, one room, on a phone too.
- **Answer with a link.** "How wide is the kitchen?" is `diagrams/#r=kitchen`. The address holds the whole drawing.
- It is not a survey and not a permit drawing, and says so on every page. Don't take that line off.

### Photos over the model

Every viewer shows its reference photos with `site/photos/` (format, camera solve, wiring
and rules in `docs/photos.md`): a list in the panel, a pin at each camera, and Stand here,
which puts the viewer's camera where the photo was taken, at the photo's angle of view, with
the photo over the model and a slider between them.

- **The generator writes the list** (the contract's `photos` key) from `model/refs/*.yaml`;
  `tools/refs.py` makes the web copies (no EXIF) and refuses people, `never:` ids and, by
  default, private files. With no photographs at all (the made-up example), render stand-ins
  from the model and label them as renders in `source` and in the picture.
- **Three things must agree or it doesn't line up:** the view angle (`hooks.baseFov` returns
  `{fov: refs.fov(), fitted: true}` while standing), the picture's centre (`area()`, the same
  offset the camera's `setViewOffset` uses), and the camera pose (meters, heading clockwise
  from the model's +y: the same frame as `tools/solve_camera.py`).
- **The photo goes right after the canvas** in the page: over the picture, under every
  panel. The card sits where the walk pad goes and steps aside for a walk; it never covers
  the mini map or the joystick. Moving away takes the photo off; pins hide during tours.
- **Dated states with photos of their own** (before a renovation, today): pass `era`, the state on
  screen, and call `refs.setEra()` when it changes, so the list and the pins go with it. Leave it
  out when one set of photos serves every state.
- **Test it in a browser, desktop and phone** (`tools/check_photos.py`): open a photo, the
  camera is at its `at`, known corners land where the photo's pinhole puts them, the slider,
  prev and next, `?photo=<id>`, and leaving gives the controls back.

### The north indicator

Every viewer has the dial, `site/compass/` (API, axes and placement in `docs/viewer.md`, "The
north indicator"): `mountCompass({camera, bearing})`, then `tick()` every frame. `bearing` is the
compass bearing of model +Y (`site.y_bearing`); the view's bearing is that plus the camera's
turn from +Y, and the needle is rotated by minus the bearing.

- **Rotate the needle, not the letter.** The N goes to the rim on the north side and stays
  upright. A whole dial that rotates, with a tick through the letter, reads as a smudge.
- **Looking straight down, use the top of the screen** as the heading, or the needle spins
  on noise in plan views.
- **One number feeds both arrows.** The mini map's `up_bearing` is the same `y_bearing`, so
  its north arrow and the dial agree; `tools/check_photos.py` checks it. Take the bearing
  from a map and check it against a dated photo's shadows. Only a model drawn with +Y to
  true north has `y_bearing: 0`.
- **Get the sign right.** Seen from above, +X is 90 degrees clockwise of +Y. Check the dial
  against one direction you know (which way the street front faces), not against the formula.
- **Say how good north is.** A bearing that is only the street grid gets a `note` saying so.
  No bearing recorded: leave the dial off and ask, never guess.
- **Always in sight,** and clear of the panel, the header, the mini map and the walk pad, at
  phone width too.
- Improve it here and copy it out, as with the controls.

Before you change how the viewer moves (orbit, Walk, the joystick, double-tap, zoom, trees in the
way), read `docs/viewer.md`, "The lessons behind the controls". Each one is a thing that went wrong
on a real phone.

## Gotchas

- GLTFLoader strips dots from `object.name` (`door.operable` becomes `dooroperable`). Match
  nodes on `userData.name`, which keeps the original. Material names keep their dots.
- trimesh boxes share vertices. `unmerge_vertices()` before export, or faces shade smooth.
- **glTF colors are linear; hexes are sRGB.** Convert before writing `baseColorFactor`
  (`srgb_to_linear` in `build.py`), or every color the viewer doesn't recolor loads too
  light. trimesh then rounds the factor to 8 bits, which crushes dark colors, so write the
  exact floats back into the GLB's JSON chunk (`exact_base_colors`). Check in the console:
  `material.color.getHexString()` equals the hex in the YAML.
- trimesh writes no normals unless you ask. Without them three skips shadows with no
  warning. Export with `include_normals=True` and set flat vertex normals yourself
  (`np.repeat(face_normals, 3, axis=0)` on unmerged faces).
- Open3D's tensor mesh keeps one material. Build the raycast mesh from bare geometry.
- One RANSAC run on a house is a coin flip. Try several and keep the best ICP fitness.
- Coplanar faces z-fight, and here it showed as plaster-white stripes in the brick three
  times (party walls, the wing corner). Raycast the pixel to find the two faces
  (`window.viewer` is exposed for that), then give each wall its own volume.
- Headless WebGL can run at 5 fps, and the viewer caps each frame's step, so a 0.6 s
  flight takes seconds. Tests wait on state (`viewer.moving()`, `viewer.walkPace()`),
  never on fixed sleeps.
- A stair with n risers has n - 1 treads. The last step lands on the walk. A stair of one
  to three steps with no floor above is still steps, not a minimum flight.
- **Check every top against what's over it**, and clip walls to it (`docs/model.md`, "Evidence").
- A new kind of file reference means updating everything that lists files: the loader,
  any "every published file is referenced" check, and the "referenced files exist" test.
- Terrain, trees and sun have their own traps (carve under floors, no-data heights, whole
  trees, crowns for shadows, DST): `docs/model.md`, "Site, terrain and sun".
- Screenshot tools that find the PR from the working directory must run inside the target
  repo's checkout. Build outputs that are gitignored mean a deploy from `main` rebuilds:
  check `main` matches what you tested first.
- Brick and other textures on a box-built model: project world position per face
  (no UVs needed), and set anisotropy or it shimmers at grazing angles.

Record what you learn here when it would have saved time.
