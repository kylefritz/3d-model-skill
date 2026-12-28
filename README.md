# 3d-model-skill

Scan a house with your phone, model it from real numbers, put a parametric 3D viewer on
the web where you can try the paint, the siding and a new door, and print construction
drawings and a buy list from the same numbers. A Claude skill plus a working example.

**Live example: https://kylefritz.github.io/3d-model-skill/**

![Front to back tour](docs/img/tour-front-to-back.gif)

[Tour as MP4](docs/img/tour-front-to-back.mp4) · [porch options tour](docs/img/tour-porch-options.mp4)

The example house is made up: a two-story brick rowhouse with a rear wing, a front
porch and a small yard. It's close to my real house, which I modeled this way from
LiDAR scans to plan a back porch. Every dimension says where it came from
(tape, scan, spec sheet, estimate), and every option comes from a real product:

- **Cladding:** brick (paint it or not), fiber-cement lap at 7" exposure, board and
  batten at 16" o.c., cedar shingles
- **Paint:** body and trim from Sherwin-Williams chips
- **Front porch:** floor, posts and rails, haint-blue ceiling, front door, plus sliders
  for porch depth (6-8'), roof pitch (1-4 in 12) and guard height (36-42")
- **Rear sliding door:** Andersen 200 Series, Marvin Elevate, Pella Lifestyle, each at
  its published unit size, rough opening and jamb depth, in its maker's colors. Slide
  it open.
- **Existing vs proposed**, **day/overcast/dusk** with the real sun for any month and
  hour (shadows included), **floor-plan cuts**, the **scan** as a point layer over a
  ghosted model, lot lines, a north indicator
  ([docs/viewer.md](docs/viewer.md#the-north-indicator)), and save/load/PNG/GLB export
- **A drawing set**, cover to schedules: site, floor plans, demolition, roof, elevations and sections,
  cut from the model at true scale (SVG, PDF, DXF), estimates marked, prepared for permit review.
- **Construction drawings** for whatever's on screen: the slider install (elevation, jamb
  plan, head and sill) for each door, and the porch railing for each guard height and
  depth, with a cut list and a buy list. Web pages you can read on a phone, and PDFs.
- **A mini map**: a small plan with the rooms and the yard named and the camera marked. Tap
  a room and you are walking in it, on that floor ([docs/minimap.md](docs/minimap.md)).
- **Links that remember where you stand**: move or walk, and the address follows. Reload or send
  it, and it opens in the same place, on foot if you were ([how](site/camera-link/README.md)).
- **2D diagrams**: tap a room, a floor or the outside and get a plan, a ceiling plan, a section you
  can drag, a wall square on, a side or the roof, with its dimensions. Turn layers on and off, measure
  between any two points, share the link, or save SVG, PNG, PDF to scale or DXF. It is one folder of
  plain JavaScript that draws from a JSON file, for any model
  ([docs/diagrams.md](docs/diagrams.md), [how to add it](site/diagrams/README.md)).
- **Photos over the model**: stand where a reference photo was taken, with the photo laid
  over the model and a slider between the two. The strongest check a model gets
  ([docs/photos.md](docs/photos.md); the example's "photos" are renders, since the house
  is made up).
- **Comments** (on Cloudflare): tap things to pin them or draw on the view, write a note,
  send. An agent reads the notes with the picture, makes the change and answers in the
  viewer ([docs/comments.md](docs/comments.md)).

- **A handoff for other people's AI**: `/agents.md`, `/llms.txt` and one zip (the agent kit) with
  the data, the model and instructions, so someone else's agent can build on the model without
  this repo ([docs/handoff.md](docs/handoff.md)).

| Lap siding, Sea Salt | Cedar shingles, Rosemary |
| --- | --- |
| ![](docs/img/street-lap-sea-salt.png) | ![](docs/img/street-shingle.png) |
| **Painted brick, black trim** | **Andersen 200 Series, 60% open** |
| ![](docs/img/porch-painted-brick.png) | ![](docs/img/rear-andersen.png) |
| **Board & batten + Marvin Elevate** | **Inside, Pella Lifestyle** |
| ![](docs/img/rear-batten-marvin.png) | ![](docs/img/inside.png) |

On a phone: a bottom sheet for the options, and Walk mode with a joystick under your
left thumb (hold it to speed up, double-tap anywhere to go there).

<img src="docs/img/phone-street.png" width="260"> <img src="docs/img/phone-panel.png" width="260">

![Porch sliders: 6' deep, 4 in 12, 42" guard](docs/img/porch-sliders.png)

| Dusk | First floor plan cut |
| --- | --- |
| ![](docs/img/street-dusk.png) | ![](docs/img/plan-first-floor.png) |
| **Existing (as measured)** | **Scan points, model ghosted** |
| ![](docs/img/existing-rear.png) | ![](docs/img/scan-ghost.png) |

| Any room, dimensioned | A section, where you drag it |
| --- | --- |
| ![](docs/img/diagrams-room.png) | ![](docs/img/diagrams-section.png) |

| Slider install, Andersen 200 | Railing, 36" guard |
| --- | --- |
| ![](docs/img/drawing-door-elevation.png) | ![](docs/img/drawing-railing.png) |

Browse them: https://kylefritz.github.io/3d-model-skill/drawings/

## Run it

Needs [uv](https://docs.astral.sh/uv/) and Python 3. No other installs.

```
$ make check
wrote 73 GLBs, 12.40 MB, 143724 faces
wrote 15 drawing sets to site/drawings/
wrote 10 sheets to site/drawings/set/: SVG, PDF and DXF each, example-house-drawings.pdf, source 03e510e5ec85
ok: 73 GLBs, first load 0.68 MB, all 12.40 MB
ok   31983 solids in 23 scenes, 476 motion poses: 0 failing
$ make serve            # http://localhost:8000
$ make look ROUND=1     # every side, floor, room and photo, tiled into sheets to read and record
$ make test-viewer      # drives it on an emulated iPhone
$ make test-photos      # stands in each reference photo, desktop and phone; checks the north indicator
$ uv run tools/solve_camera.py points.yaml   # where a photo was taken, from known corners
$ make test-diagrams    # picks rooms, cuts, dimensions, shares and saves, desktop and phone
$ make check-drawings   # every label readable on a phone, then PDFs
$ make tours            # records the tours to docs/img
$ make demo-scan        # registers a fake LiDAR scan to the model
$ uv run tools/scan_sheets.py   # scan vs model plan cuts and a long section
$ uv run tools/verify_live.py https://you.github.io/3d-model-skill/   # live = built, byte for byte
$ make stats            # every GLB's size (raw, gzip, brotli), triangles, draw calls
$ make sheet OUT=out/sheet.jpg STILLS="street-dusk inside"   # stills tiled into one sheet
$ make tokens SESSION=<id> TITLE="..."   # log a Claude Code session's tokens in the work log
$ make dev              # the site plus the comments API and a local database (wrangler dev, :8787)
$ make comments         # open notes sent from the viewer's Comment button
```

## How it works

Start with a page that says what the model is for and how close it has to be:
**[the brief](docs/brief.md)**.

1. **[Capture](docs/capture.md):** scan with Scaniverse (or Polycam, 3d Scanner App),
   export the mesh *and* the points, tape one thing per scan, and register the scans to
   one origin. Also covers apps that log camera poses, and what's new: Gaussian splats, VGGT,
   MASt3R, scan-to-floor-plan.
2. **[Model](docs/model.md):** numbers in `model/house.yaml` with sources, generators in
   `model/build.py`, checks in `model/check.py`, and
   **[a geometry check](docs/geometry-check.md)** that no part overlaps, floats or hits another. Then
   **[look](docs/look.md)**: two rounds at least of reading the same standard set of pictures,
   with every defect written down and closed. Checks don't see everything.
3. **[Parameters](docs/parameters.md):** the trick. One contract (`controls.json`) that the
   generator writes and the viewer reads. Colors recolor named materials, swaps load
   pre-built GLBs, ranges slide named nodes, steps are sliders over pre-built shapes.
   Tours are keyframed camera paths that can change options as they go.
4. **[Drawings](docs/drawings.md):** the drawing set, cut from the GLBs by a small Blender-free tool any
   model can use, with a check that measures every dimension against the model again. Then SVG
   installation sheets, a cut list and a buy list generated from
   the same layout functions as the model, checked for readability, for drawn = cut =
   bought, against cuts through the GLBs, and for anything the buy list leaves out.
   **[Viewer](docs/viewer.md):** existing/proposed, light and sun, plan cuts, evidence,
   save and share, the north indicator. **[Mini map](docs/minimap.md):** a plan you tap to
   walk to a room. **[Photos](docs/photos.md):** reference photos laid over the model from
   where they were taken, and how to solve a photo's camera.
5. **[Publish](docs/publish.md):** GitHub Pages (this repo deploys itself) or Cloudflare
   Workers with your own domain. The viewer's "Model details" shows what the model weighs
   and, if you keep one, a work log of the Claude Code sessions that built it, with tokens
   and an API list-price equivalent ([size, stats and the work log](docs/publish.md#size-stats-and-the-work-log)).
6. **[Comments](docs/comments.md):** on Cloudflare, people pin and draw on the model and send
   notes; `tools/comments.py` (and a SessionStart hook) brings them to the agent, which
   answers in the viewer.

## The skill

`skills/3d-model/SKILL.md` walks an agent through all of it, and asks which host you want
at the end. To use it with Claude Code:

```
$ ln -s "$PWD/skills/3d-model" ~/.claude/skills/3d-model
```

Then: "scan my kitchen and model it", "what would the house look like in board and
batten", "add a Marvin door option", "publish this". Which model to give which job, and why:
[docs/routing.md](docs/routing.md).

## Credits

three.js is vendored under its MIT license. The drawing kit and its readability check
come from my Tunnel of Terror coffin drawings. Door, siding and brick numbers come from the
manufacturers' sheets linked in `model/doors.yaml` and the docs. Paint hexes are
Sherwin-Williams' own, and door frame hexes are by eye.

TODO
- splat of the real scan as an "existing" view
- meshopt in the build, for a scanned or textured house (see docs/publish.md)
