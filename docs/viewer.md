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

The compass under the title turns with the camera.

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

- **Share** copies a link with every non-default setting, the view, the light and the state.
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
keys do. A first visit (nothing in the link) starts walking in the door the contract's
`entrance` names, on the floor it gives.

Orbit by default, at `rotateSpeed` 0.45 so a swipe doesn't spin the house. The same keys work
in both modes: **W/S** forward and back (move in and out), **A/D** step or slide sideways and
never turn, **Q/E** down and up, **←/→** turn (circle the target), **Shift** runs, **G** walks
and **Esc** stops right where you are. **[** and **]** narrow and widen the view angle, and the
**View angle** section of the panel has lens presets (Eye 43 mm, iPhone 1× and 0.5×); the link
remembers it. Double-tap flies to a spot, or in Walk goes there. Walk puts a joystick under the
left thumb on touch screens and speeds up while held. The full set of rules is in the skill.

**Zoom acts on the model, never the page.** A trackpad pinch or Ctrl/⌘-scroll over the panel
would scale the whole page, text and all. The controls cancel Ctrl-wheel events anywhere and
hand them to the canvas, cancel Safari's `gesture*` events, and make Ctrl/⌘ + and − dolly
the camera. The viewport meta has `maximum-scale=1,user-scalable=no`, and `html, body` have
`touch-action: pan-x pan-y` so panels still scroll.

## The mini map

A small plan in the corner: rooms and places by name, a tab per floor, the camera marked. Tap
a room to walk in it. The module is `site/minimap/`; the contract, the wiring and the layout
rules are in [minimap.md](minimap.md).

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
- **A first visit starts at the front door.** An empty link opens on foot at the main
  entrance, walking in. Test for the empty link before anything writes to the address
  (setting the opening view adds `view=`), and give the walk start an explicit floor
  height, or it lands on an upper floor that sits over the entrance.
- **Interior doors** can be left out when they don't help anyone read the model, or drawn
  semi-transparent so they don't block the view. One shut door that "was just blocking
  stuff" got removed. Exterior doors stay solid.
- **Labels stay quiet:** a small muted dot per place; its name shows on hover, near the
  middle of the screen (2 on a phone, 4 on a desktop) or close by in Walk, and only where it
  doesn't overlap another name. Hide dots behind the house with one line-of-sight ray per
  frame, round robin.
- **Proposed models load on first use.** Existing / Proposed fetches the proposed GLBs only
  the first time someone presses Proposed.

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
