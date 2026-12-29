# The viewer

`site/app.js` is plain JavaScript on vendored three.js, with no build step. It reads
`controls.json` and knows nothing about houses: it recolors named materials, swaps GLBs
into slots, slides named nodes. The parts below are how you *look* at the house, so they
live in the viewer rather than in the contract's sections.

| | |
| --- | --- |
| ![Dusk](img/street-dusk.png) | ![First floor plan](img/plan-first-floor.png) |
| **Dusk** | **First floor plan cut** |
| ![Existing](img/existing-rear.png) | ![Scan points, model ghosted](img/scan-ghost.png) |
| **Existing (as measured)** | **Scan points, model ghosted** |

## Existing and proposed

`options.yaml` has an `existing:` block: the house as measured today. The Existing /
Proposed switch at the top of the panel shows those values over your design without
touching it. The panel locks, and when you switch back your design is still there. The
share link keeps both (`?state=existing&door=marvin...`), so "here's what it is, here's
what it could be" is one link.

## Light

- **Day** puts the sun where it really is. The site's `anchor` (latitude and longitude),
  `y_bearing` (which way the model faces), a month and a solar hour give the sun's
  elevation and azimuth to within a degree or so. Shadows on. The hour is solar time, not
  the clock: no time zones.
- **Overcast**: flat light, no shadows, for reading color.
- **Dusk**: a dark sky, the contract's `lights` on (porch ceiling, a sconce, rooms
  inside) and the glass glowing, so windows read lit.
- **Exposure** for all three.

## The north indicator

The dial under the title says which way is north. Its needle points at true north as it
lies on the screen, and the N rides the rim on that side, always upright. Hover (or ask a
screen reader) and it says which way you're facing: "Facing WNW (294°)".

![The north indicator](img/compass.png)

The module is `site/compass/` (`compass.js`, `compass.css`), self-contained like the mini map
and the controls. To use it on another site, copy the folder, link the CSS, and:

```js
import {mountCompass} from './compass/compass.js';
const compass = mountCompass({camera, bearing: site.y_bearing});   // parent, at, el, note: optional
// every frame, after the camera moved:
compass.tick();
```

- **`bearing`** is the compass bearing of the model's +Y, degrees clockwise from true north:
  here `site.y_bearing` in `house.yaml`, taken from a map and checked against a dated photo's
  shadows. The view's bearing is that plus the camera's turn from +Y. North is that many
  degrees counter-clockwise from straight up the screen, so `--north`, the needle's turn, is
  minus the view's bearing.
- **The axes.** The model is Z up and the scene is (X, Z, -Y), as glTF gives it. Seen from
  above, +X is 90 degrees clockwise of +Y. If your notes give +X's bearing, +Y's is that minus
  90. The sign is easy to get backwards: face one thing whose direction you know (the street,
  the noon sun) and read the dial.
- **Place it** with `at: {top, left, right, bottom}` or, better for a page with breakpoints,
  `--cp-top`, `--cp-left`, `--cp-right` and `--cp-bottom` in CSS. The colours are `--cp-surface`,
  `--cp-needle`, `--cp-south` and `--cp-ink`. `el` draws it in an element of the page's own (this
  viewer's `#compass`, or a slot in a header with `--cp-position: relative`). Keep it in sight in
  every mode, orbit, plans, walking, phone, and clear of the panel, the mini map and the walk pad.
- **`note`** says how good north is when it isn't true north: "North is the street grid, not a
  survey." It joins the label. Don't make up a bearing: with none recorded, leave the dial off.
- Only the needle rotates. The letter is turned out to the rim, moved, and turned back
  (`rotate(a) translateY(-16px) rotate(-a)`), so it never lies on its side. The first
  version rotated the whole dial with a tick drawn through the letter: at most headings it
  read as a smudge.
- Looking straight down (a plan cut) the view has no forward on the ground, so the top of
  the screen stands in for it. Before that the needle spun on rounding noise in plan views.
- **It agrees with the mini map.** The map draws its own north arrow from `up_bearing`, the
  bearing of the map's up, which the generator sets to the same `y_bearing`. Face the map's
  up and the two arrows are parallel; turn, and the dial's needle turns by exactly what the
  map's marker does. `tools/check_photos.py` checks both in orbit, a plan, a photo and a walk,
  and that the N stays upright; `tools/check_compass.mjs` checks the arithmetic.
- A model whose +Y is true north has `y_bearing: 0`, and then heading and bearing are the
  same number. Don't assume it: a rowhouse is drawn square to its street, not to north.

## Plan cuts

A viewpoint with `section` (cut height in inches) clips everything above it and looks
straight down, so it reads as a floor plan. The cut walls show from inside, with no caps.
Double-tap ignores what the cut removed.

```yaml
- {name: First floor plan, eye: [96, 270, 1100], target: [96, 272, 0], section: 48}
```

## Evidence and site

- **Scan points**: the registered scan as a point layer (`site/scan/points.glb`). The demo's
  is simulated, sampled off the model with 1 cm of noise. For a real one, register it
  (`tools/register_scan.py`) and export points to a GLB.
- **Ghost the model** to see the scan through it.
- **Lot lines**, dashed on the ground, from `lot_depth` and the party lines.
- **Scan vs model sheets** (`tools/scan_sheets.py`): plan cuts and a long section, scan in
  black, model in red, on a 1' grid. CI publishes them at `scan/sheets/`.

## Save and share

- **Share** copies a link with every non-default setting, the view, the light, the state, and where you
  are: the camera, the view angle, and whether you're on foot. The address bar keeps up as you move, so a
  reload opens in the same place. The module is `site/camera-link/`.
- **Save choices (.json)** and **Load choices** move a design between browsers or people.
  Browser storage doesn't cross domains or devices; a file does.
- **Save this view (.png)** renders and captures in one go (no `preserveDrawingBuffer`).
- **Download this design (.glb)** exports what's on screen, shell plus chosen options with
  their colors, for Blender, SketchUp or anything that opens glTF.
- **Keys and gestures (?)** opens the list. The keys are the shared ones (below): **1-9** views,
  **F** full screen (CSS here, so it works on an iPhone too), **Esc** to leave it, **P**
  existing/proposed, **`;` `'`** the sun by 15 minutes and **`,` `.`** by a month (this
  example's sun clock is hour and month).

## Comment

On the Cloudflare host, **✎ Comment** in the dock opens a panel: tap things for numbered pins,
draw with the pen, write a note, send. Earlier notes and their replies are listed there, with
**Go there** to restore the design and camera. The button hides where there's no `/api/`
(GitHub Pages, `make serve`). See [comments.md](comments.md).

## Model details

Folded at the bottom of the panel: what the model on screen weighs (raw and over the wire),
its triangles, vertices, draw calls, materials, textures and scan points, every option's
total, and the work log when there is one. It reads `site/stats.json`, which the build
writes; without that file the section doesn't appear. See `docs/publish.md`, "Size, stats
and the work log".

## Getting around

All of it is the shared module in `site/viewer-controls/` (its README has the API and the
key table); `app.js` only tells it what's solid, what the views are and what P and the sun
keys do. A plain link opens on the first view; Walk from that view goes in the door the
contract's `entrance` names, on the floor it gives.

Orbit by default, at `rotateSpeed` 0.45 so a swipe doesn't spin the house. The same keys work
in both modes: **W/S** forward and back (move in and out), **A/D** step or slide sideways and
never turn, **Q/E** down and up, **←/→** turn (circle the target), **Shift** runs, **G** walks
and **Esc** stops right where you are. **[** and **]** narrow and widen the view angle, and the
**View angle** section of the panel has lens presets (Eye 43 mm, iPhone 1× and 0.5×). Double-tap
flies to a spot, or in Walk goes there. Walk puts a joystick under the left thumb on touch screens
and speeds up while held. The full set of rules is in the skill.

**Zoom acts on the model, never the page.** A trackpad pinch or Ctrl/⌘-scroll over the panel
would scale the whole page, text and all. The controls cancel Ctrl-wheel events anywhere and
hand them to the canvas, cancel Safari's `gesture*` events, and make Ctrl/⌘ + and − dolly
the camera. The viewport meta has `maximum-scale=1,user-scalable=no`, and `html, body` have
`touch-action: pan-x pan-y` so panels still scroll.

## The mini map

A small plan in the corner: rooms and places by name, a tab per floor, the camera marked. Tap
a room to walk in it. The module is `site/minimap/`; the contract, the wiring and the layout
rules are in [minimap.md](minimap.md); `site/map-walk/` finds the floor and starts Walk.

## The 2D diagrams

**2D diagrams** in the dock opens plans, sections, walls and sides of the house over the viewer, on the room you stand
in if you are walking. It is also a page of its own, `diagrams/`, and a link to a drawing is a link to that page. The module is
`site/diagrams/`; adding it to a site is in its README and the data it reads is in [diagrams.md](diagrams.md).

## Reference photos

The photos the model was checked against, each with its solved camera. Pick one from the
panel (or its pin in the model) to stand where it was taken with the photo laid over the
model, and slide between the two; `?photo=<id>` links to one. The module is `site/photos/`;
the format of `model/refs/*.yaml`, the camera solve and the rules (no people, private photos
only behind sign-in) are in [photos.md](photos.md).

![A reference photo over the model](img/photos-desktop.jpg)

## Floors and inside views

- **Floor views clip under the ceiling, not mid-wall.** A cut at floor + 1.5 m splits every
  window. Lift off the roof and everything above, clip just under that floor's ceiling,
  and hide that floor's ceilings (sloped ones too). Walls stay full height.
- **One view per room.** Each room gets one eye-level inside view, and picking the room in
  the places list goes there. Compute a default from the room polygon: stand 0.5 m in from
  the corner with the longest diagonal (skip corners inside furniture over 1.2 m tall), eye
  at floor + 1.6 m, looking 80% of the way to the far corner at floor + 1.0 m. Allow a
  per-room `view:` override, because the default failed in 3 of 14 rooms (an open door
  filling a tiny bath, a furnace in a cellar, a camera against the wall of a narrow hall):
  render every room and look. Mark these views `inside: true`.
- **Inside views widen the lens** on a narrow phone instead of backing the camera out
  through the wall.
- **A plain link opens on an overview, never on foot.** It shows the first view; pressing Walk
  from there starts at the main entrance. Only a link copied on foot opens on foot. Give the walk
  start an explicit floor height, or it lands on an upper floor that sits over the entrance.
- **Walk from the opening view goes by where you stand, not by whether it's a first visit.** Set
  that view on every load, keep where the camera lands (the orbit lifts an eye that is lower than
  what it looks at), and compare when someone presses Walk. "Was the link empty?" is true once: the
  page writes its own address, so after a reload it isn't, and Walk started wherever the camera
  was. Six viewers were written that way, this one included.
- **Interior doors** can be left out when they don't help anyone read the model, or drawn
  semi-transparent so they don't block the view. One shut door that "was just blocking
  stuff" got removed. Exterior doors stay solid.
- **Labels stay quiet:** a small muted dot per place; its name shows on hover, near the
  middle of the screen (2 on a phone, 4 on a desktop) or close by in Walk, and only where it
  doesn't overlap another name. Hide dots behind the house with one line-of-sight ray per
  frame, round robin.
- **Proposed models load on first use.** Existing / Proposed fetches the proposed GLBs only
  the first time someone presses Proposed.

## The lessons behind the controls

For when you change them:

- **Orbit** with `rotateSpeed` 0.45 and `dampingFactor` 0.1, so a swipe doesn't spin the
  house. Double-tap flies to the spot at half the distance (clamped 3 to 12 m) over 0.6 s.
- **Walk starts where you are.** Keep the camera and its look, and level only the roll.
  Leaving Walk keeps your position and look, orbiting a point 3 m ahead; it never flies
  back to the view before walking.
- **One view per room, and an overview start.** Every room gets an eye-level inside view
  computed from its polygon (with a per-room override; render each, since the default
  fails in small rooms), and an empty link opens on an outside overview, never on
  foot; Walk from there starts at the main entrance. See "Floors and inside views" above.
- **Look** is a YXZ Euler, pitch clamped to ±1.5. Track `clientX/Y` yourself, because iOS
  leaves `movementX` at 0 for touches. Look follows only the pointer that started it.
- **Stay level:** flatten the facing vector, and divide by `max(1, hypot(x, y))` so
  diagonals aren't faster.
- **Joystick** only on `(pointer: coarse)`: a 128 px disc and 48 px rim, analogue, with pointer capture.
- **Hold to speed up:** 1.5 m/s for 1.2 s, then a smoothstep to 3x over 2.5 s.
- **Double-tap** is your own detector (iOS sends no `dblclick`): 350 ms, 30 px, one finger.
  Skip glass. In Walk, a floor stands you on it at 1.6 m and a wall stops you 0.6 m short.
- **Touch hygiene:** `touch-action: none` while walking. Clear keys on `blur`.
- **Walk collisions:** test walls against front faces only, and ignore anything the walker
  starts inside (the first hit is a back face), or a start inside a chair can't move. Find
  the floor with a down ray from knee height, throttled to about every 90 ms, and climb
  steps up to about 0.35 m. Leave doors out of the wall test so doorways are open, and
  ignore roofs and trees. Big ground meshes go on a grid lookup, not a raycast: `site/footing/`
  has that, the steps and the cracks to step over.
- **Zoom acts on the model, never the page:** cancel Ctrl-wheel everywhere and hand it to
  the canvas, cancel Safari's `gesture*` events, make Ctrl/⌘ ± dolly the camera, and set
  `user-scalable=no` and `touch-action: pan-x pan-y` on the page.
- **Trees never block the model.** A tree in the way goes, whole, and its shadow stays:
  `cutBlockers` in the shared controls. How to draw trees, and how to cut them out of merged
  geometry, is in [model.md](model.md), "Site, terrain and sun".
- **Nothing over the middle:** the comment panel docks right on a desktop and is a short
  bottom sheet on a phone. Interior doors can be left out or drawn semi-transparent when
  they only block the view; exterior doors stay solid. Floor views clip under that floor's
  ceiling, never through the windows.
- Portrait phones need a wider vertical FOV (72 vs 50; 95 in a view marked `inside`, so it
  widens instead of backing out through a wall). Lenses are full-frame focal lengths matched
  across the screen's diagonal. On a desktop, `setViewOffset` centers the picture beside the panel.
- Test in a browser, not by reading code. Headless renders under 20 fps, so test that speed
  rises over a hold rather than the absolute speed.

## Gotchas we hit

- **No normals, no shadows.** Without normals in the GLB, three flat-shades the faces
  correctly but skips shadows without a warning. Export normals.
- **Shadow camera bounds** need `updateProjectionMatrix()` after you set them, or the
  shadow box stays at the default 10 m and half the house gets no shadows.
- **Toggling `castShadow` at runtime** needs `material.needsUpdate = true` on every mesh.
- **Unlit terrain shows no shadows.** Add a `ShadowMaterial` copy of it. With
  `logarithmicDepthBuffer`, `polygonOffset` does nothing (the shader writes
  `gl_FragDepth`), so lift the copy a few cm, and `computeVertexNormals()` if the terrain
  has none.
- **Glass alpha in vertex colours is ignored.** three uses vertex colour RGB only; give
  glass its own transparent material or every window draws opaque.
- **Bump the script's cache-busting version** whenever loader logic changes along with the
  data, or returning visitors get new data with the old loader.
- **Changing `transparent` needs `material.needsUpdate`.** three compiles an opaque shader
  variant, and opacity does nothing until it recompiles. A ghosted wall is several stacked
  faces, so keep each one very faint (8%).
- **GLTFLoader strips dots from object names** (`door.operable` → `dooroperable`).
  Match on `userData.name`.
- **Coplanar faces z-fight.** Here it showed up as plaster-white stripes in the brick, three
  times. Raycast the pixel (`window.viewer` is exposed for that), then give each wall its
  own volume.
- **Colors in a GLB are linear; a hex is sRGB.** glTF's `baseColorFactor` is linear light.
  Written straight from a hex, every color loads too light (concrete `#BDB8AE` showed as
  `#DFDDD7`), and only the materials the viewer recolors from the contract looked right.
  `build.py` converts (`srgb_to_linear`) and, because trimesh rounds the factor to 8 bits and
  crushes dark colors, writes the exact floats back into the GLB's JSON (`exact_base_colors`).
  Check one: `material.color.getHexString()` in the console should be the hex in the YAML.
