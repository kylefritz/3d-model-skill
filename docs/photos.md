# Reference photos over the model

The viewer lists the photos the model was checked against. Pick one and you stand where it
was taken, looking the way it looked, through the same lens, with the photo laid over the
model. A slider fades between the two. Anything that doesn't line up is something to fix.

| | |
| --- | --- |
| ![A photo of the house as it is, over the proposed design](img/photos-desktop.jpg) | ![On a phone, the photo above its card](img/photos-phone.jpg) |
| **Desktop: the photo beside the panel, its card bottom left** | **Phone: the photo between the title and its card** |

**Reference photos are the strongest check there is.** A scan-vs-model sheet says a wall is
3 cm off; a photo says there's a window missing. On a real house, the first time the owner
could stand in their own photos they found a window the model didn't have and a kitchenette
drawn on the wrong wall, in minutes, after rounds of review by other means had passed both.
People know their house from photos, not from plans. So every model ships with its photos
in the viewer, and a facade or a room isn't checked until a photo has been laid over it.

`site/photos/photos.js` and `photos.css` are one self-contained module, like
`site/viewer-controls/` and `site/minimap/`. It knows nothing about any one house: the
generator writes the list (the contract's `photos` key) and the viewer supplies the camera
and a few hooks.

## What it does

- **The list** is a section of the design panel: a thumbnail per photo. Two or more eras
  with photos get a filter.
- **Pins in the model**: a small cone at each camera, pointing the way the photo looks. Tap
  one for the photo's card. A checkbox hides them (`?pins=0`).
- **Dated states** (before a renovation and today, say), each with photos of its own: with the `era`
  option the list opens on the photos of the state on screen and goes along when the state changes,
  until someone picks another. Only that state's pins show. Leave it out when one set of photos
  serves every state, as in the example, where today's photos are laid over the proposal too.
- **Stand here** (or tapping a thumbnail) flies the camera to the photo's position and
  heading, sets the view angle so the model is the same size as the photo, shows the model
  as it was when the photo was taken (`era`), and lays the photo over it.
- **Model ↔ Photo** slider: the photo's opacity. **Photo over model** switches it off and on.
- **‹ ›** step through the photos. The link carries `?photo=<id>`, so a photo can be sent to
  someone: it opens standing in it.
- **P** (existing / proposed) changes the model under the photo without moving: today's
  photo over the proposed design.
- **Leaving**: drag, scroll, walk, pick a view or press Esc. The photo comes off (it no
  longer lines up), the lens goes back to what it was, and the card offers Stand here again.
- A comment sent while a photo is laid over the model carries the photo in its picture.

## The example's photos are renders

The example house is made up, so nobody has photographed it. Its three "photos"
(`model/refs/photos/*.jpg`) are renders of the example model, made by
`tools/render_refs.py` (`make render-refs`) from the cameras in `model/refs/*.yaml`, with a
caption in each picture saying so. They were rendered in the Existing state with the sun
somewhere else, so they differ from the model on screen the way a photo would. They stand
in for photos so the feature has something to show: their `source` is "Example render, not
a photo" and their `fit_px` is 0 because the picture was made from the camera, not the
camera from the picture. A real project never runs that tool.

## Recording a photo: `model/refs/<part>.yaml`

One file per part of the model (a facade, the interior, the yard), so the people or agents
working on different parts don't edit the same file. The build merges them.

```yaml
- id: rear-yard                  # unique; names the web copy and the ?photo= link
  file: private/refs/2026-05-02-rear-yard.jpg   # the photo, anywhere inside the project
  title: Rear wing, from the back yard
  era: existing                  # which state of the house it shows (a design state here)
  at: [1.2, 21.5, 1.0]           # camera position: meters, the model's frame, z up
  heading: 165                   # degrees clockwise from the model's +y, seen from above
  pitch: 8                       # degrees, up positive
  roll: 0                        # optional: clockwise seen from behind the camera
  focal35: 26                    # 35 mm-equivalent focal length that was solved or held
  fpx: 1733                      # the same in pixels on `width` (either one is enough)
  width: 2400                    # the picture the pixel coordinates were read on
  room: null                     # a room id from house.yaml `rooms`, for inside photos
  source: owner, 2026-05-02      # who took it and when (or: a listing, an architect's set)
  fit_px: 8                      # rms residual of the camera solve, in pixels on `width`
  weak: true                     # only when the solve leaned on this photo (see below)
  note: solved from the wing's two rear corners at grade and at the eave
```

The compass bearing of the view is `site.y_bearing + heading`. `era` is whatever the viewer
can show: the example uses its design states, and a model with dated states (before a renovation, today)
uses those.

A file can also be a mapping, to say things about all of its photos:

```yaml
private: true                    # served only by a build that asks for them; also works on one photo
never: [birthday-0005, kitchen-0012]   # ids (or file names) that must never be served
photos:
  - id: ...
```

`uv run tools/refs.py --check` (`make refs`) lists what would be served and what is refused,
and writes nothing. `model/build.py` runs the same code, copies each photo to `site/refs/`
(long side 1600 px, JPEG, plus a 240 px thumbnail) and writes the `photos` key.

### Rules

- **Never list a photo that shows people.** Guests, children, the owner in a mirror: leave
  it out. If the record of having looked at it is useful, keep the entry with `people: true`
  or put its id on a `never:` list; `tools/refs.py` refuses both, whatever else the file
  says. A close-up of an object with no walls in it is not a reference photo either.
- **Private photos are served only behind sign-in.** A photo of the inside of a real house
  is private unless its owner says otherwise. Keep the files out of git (`private/` is
  ignored), mark their refs file `private: true`, and they stay out of every default build,
  which is the one GitHub Pages or any public host gets. Build with
  `uv run model/build.py --private-photos` only for a site whose every path, `refs/`
  included, is behind sign-in (Cloudflare Access in front of the Worker, for example), and
  check a signed-out request to `refs/<id>.jpg` is refused before sharing the link.
- **EXIF never leaves the machine.** The web copies are re-encoded with no metadata, so no
  GPS position or device name is published. Don't serve the originals.
- **Record `fit_px`, and don't claim better.** It's the rms distance, in pixels, between
  where the solved camera puts the known points and where they are in the photo. The card
  shows it ("fit ±8 px").
- **A camera solved from a dimension read off the same photo is weak, and its yaml must say
  so** (`weak: true`, and why in `note`). If a cabinet run's width was scaled from this
  photo and then the camera was solved from that cabinet run, the solve agrees with itself: a
  small residual, and no evidence at all that the cabinets are where the model has them. The
  card shows "weak fit". Use such a photo to look, not to measure, until a point from a scan
  or a tape replaces the one read off the picture.
- **Colours from filtered photos lie.** A phone's warm filter shifts every surface. Sample
  colours from an unfiltered original, or correct the filter first, and say which.

## Solving the camera

A phone's GPS is off by 3 to 5 m and its photos carry no usable heading, so each camera is
solved from points whose position in the model is already known: wall corners at grade and
at the eave, window heads and sills, a chimney top. That's a resection, the pinhole model
fitted by least squares.

1. **Pick points you trust.** Corners that came from a scan, a survey, lidar or a tape, not
   from this photo. Six or more, spread across the picture and not all on one wall.
2. **Read their pixels** on the full-size picture (u to the right and v down from the top
   left). A gridded crop helps: draw a 25 px grid over the part of the picture you're
   reading and read the corner to the nearest few pixels.
3. **Write them down** in a small file (keep it with your working notes, `out/` is ignored):

   ```yaml
   id: rear-yard
   file: private/refs/2026-05-02-rear-yard.jpg
   width: 2400
   height: 1800
   focal35: 26                 # hold the lens: a phone's main camera is 24 to 26 mm equivalent
   start: {at: [1, 24, 1], heading: 170}   # a rough guess: where you stood, which way you looked
   points:                     # model x, y, z in meters -> pixel u, v
     - {name: wing rear corner at grade, at: [1.52, 14.02, -0.61], px: [436, 1290]}
     - {name: wing rear corner at the eave, at: [1.52, 14.02, 5.64], px: [455, 212]}
     - {name: rear door head, at: [2.40, 14.02, 2.03], px: [905, 760]}
     # ... six or more
   ```

4. **Solve**: `uv run tools/solve_camera.py out/match/rear-yard.yaml`. It prints the camera,
   each point's residual, any warnings, and the entry to paste into `model/refs/<part>.yaml`.
   A point with a residual several times the others' is usually misread or mislabelled.
   - **Hold the lens** (`focal35`) for a phone's main camera. Leave it out to solve it for
     listing photos and architects' photos, which are wider and often cropped: that needs
     points off one plane, or distance and focal length trade against each other (the tool
     says so and marks the result weak).
   - **Hold what you know** when points are few: `hold: {z: 1.0}` for an eye height over a
     known floor. With no `heading` in `start` it tries eight.
   - `solve_roll: true` when the horizon is visibly tilted.
   - A point marked `from_this_photo: true` (its model position was read off this picture)
     makes the result weak, however small the residual.
5. **Check it by standing in it.** Add the entry, `make build`, and open `?photo=<id>`: the
   points you solved from must sit on the model within about 10 px before you judge
   anything else by this photo. If they don't, fix the solve, not the model.

`uv run tools/check_refs.py` (part of `make check`) proves the solver on synthetic corners:
it projects known points through a known camera and gets the camera back (lens held, lens
free, with pixel noise, with roll, with no heading to start from), and checks the weak cases
are flagged.

A capture app that logs its poses has solved each keyframe's camera already:
[capture.md](capture.md#an-app-that-logs-its-poses) turns them into entries. Measure `fit_px` all the same.

## Compare and fix

With the camera solved, what disagrees between photo and model is the model's error. Fix it
in the model's numbers (`house.yaml`: `source: estimate`, with the photo's id and the error
bar in a comment), rebuild, and look again from the same photo. After three rounds on one thing, stop
and label it an estimate. Then look from a second photo: one photo fixes directions well and
depth badly, so a thing that lines up in one view can still be a foot too deep.

## Contract: `controls.json` → `photos`

```jsonc
"photos": [
  {"id": "rear-yard", "title": "Rear wing, from the back yard",
   "era": "existing", "source": "owner, 2026-05-02", "part": "exterior", "room": null,
   "at": [1.2, 21.5, 1.0],       // meters, the model's frame (x, y in plan, z up)
   "heading": 165, "pitch": 8, "roll": 0,
   "vfov": 54.88,                // degrees top to bottom of the picture, from the lens and the shape
   "aspect": 1.3333,             // width / height of the picture as shown
   "fit_px": 8, "weak": false, "note": "...",
   "img": "refs/rear-yard.jpg", "thumb": "refs/rear-yard_t.jpg"}
]
```

`make check` fails if a listed picture is missing, an entry has no `fit_px`, a `room` isn't
a room, or `site/refs/` holds a file the list doesn't name.

## Wiring it into a viewer

```js
import {mountPhotos} from './photos/photos.js';

const refs = mountPhotos({
  THREE, scene, camera, orbit, controls, canvas,
  photos: contract.photos,
  eras: {existing: 'Existing', proposed: 'Proposed'},
  // era: state,                        // the state on screen, when each has photos of its own (above)
  area: () => ({w, h, cx, cy, maxH}),   // where the picture goes (below)
  matchEra: async photo => {},          // show the model as it was when the photo was taken
  beforeStand() {},                     // stop a tour, clear a plan cut, close a sheet
  onChange() {},                        // refit the camera, update the link
  onPins(on) {},                        // remember the Pins checkbox
  blocked: () => false,                 // commenting or touring: taps aren't ours
  // pinColor: {existing: 0x2f5d62},    // one color for all, or one for each era; orange if not said
  // pinMin: 0.15,                      // how small a pin gets close up: 0.7 (42 cm) unless you say; less for photos taken indoors
});
panel.append(refs.section());           // the list
refs.tick();                            // every frame
refs.layout();                          // on resize
refs.setEra(state);                     // with `era`: when the state on screen changes, matchEra's change included
```

`site/app.js` does this in `mountRefs()`. Three things have to agree for the photo and the
model to line up, and all three are the viewer's:

- **The view angle.** While standing, `hooks.baseFov` returns `{fov: refs.fov(), fitted:
  true}`: the module computes the angle that makes the model exactly as big as the photo is
  drawn, and `fitted` stops the controls widening it on a phone.
- **The picture's centre.** `area()` says where the middle of the picture is on screen. On a
  desktop that's the middle of what the design panel leaves free, the same offset the viewer
  already gives its camera (`setViewOffset`). On a phone the photo goes between the title
  and the card, so the viewer shifts the camera's view by the same amount while standing
  (`photoLift()` in `app.js`).
- **The link.** `linkURL()` writes `photo=<id>` instead of the lens while standing, and the
  start-up code stands in it when the link has one.

The returned object is `{section, tick, layout, stand, leave, select, standing, selected,
fov, opacity, tap, setPins, setEra, hide, byId, card, over, destroy}`. `window.viewer.refs` exposes it
for tests.

## Layout

- The photo is drawn right after the canvas: over the picture, under every panel, the map
  and the dock. It never takes a click.
- Desktop: the card is bottom left, where the walk pad goes, so it steps aside while
  walking. Phone: a strip above the dock; the photo sits above it.
- Place the card with `--ph-left`, `--ph-right`, `--ph-bottom`, `--ph-w`. Hide it in the
  page's own full-screen and comment modes.
- The card adds a phone's safe area to `--ph-bottom` itself. Over a dock at
  `max(12px, env(safe-area-inset-bottom))`, count the dock's own distance as
  `max(12px - env(safe-area-inset-bottom), 0px)`, or the card ends 12 px too high.
- It never covers the mini map, the walk pad or the joystick. On a phone an open map is
  held shorter while a photo is open (`body.photo-open .mm` in `style.css`).

## Checking it

`uv run tools/check_photos.py http://localhost:8000/` (`make test-photos`) drives a real
browser, a desktop and an iPhone 13. It opens a photo from the panel and checks the camera
is at its `at` and heading, the photo shows, and the model's known corners land where the
photo's own pinhole puts them (the same projection `tools/solve_camera.py` solves, compared
with three.js to the pixel). Then the slider, prev and next, `?photo=<id>`, P under a photo,
a pin, a drag, Esc, Walk, and that the card never overlaps the mini map, the walk pad or the
joystick. It checks the north indicator too, and a model with dated states: a second viewer
on the page, with the example's photos shared out between made-up years. CI runs it.

Things that went wrong, worth checking on a new site:

- **The photo covered the dock.** Appended to the page, it painted over everything without
  a z-index. Put it right after the canvas.
- **On a phone the card covered the bottom of the photo.** A landscape photo centred on an
  upright screen runs under a bottom card. Move the picture's centre up, in the layout and
  in the camera together, or the two stop lining up.
- **Pins showed up in the tours.** Hide them while a tour plays or a recording is made.
- **A weak solve looked like the best one.** Its residual was the smallest on the page
  because it was fitted to itself. Flag it where the number is shown.
