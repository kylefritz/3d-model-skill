# viewer-controls

One key map and one set of camera controls for every model viewer: walk, orbit keys, the view
angle, double-tap to go there, the phone joystick, the help screen and the zoom guard. A site
supplies only what it alone knows (what's solid, its views, its design states, its sun clock).

**Extend, don't rebind.** The keys in `KEYMAP` mean the same thing on every site. A site can add
keys that are free (`extraKeys`), and supply hooks for the reserved ones (P, `,` `.` `;` `'`, L).
It can't give W, Q, F or any other canonical key a different job: `checkExtraKeys` refuses, and
`tools/check_keymap.mjs` fails. When a site needs something better, change it here and copy the
folder back out, so every site gets it.

## Keys

| Key | Walking | Looking around |
|---|---|---|
| W / ↑, S / ↓ | forward, back | move in, out |
| A, D | step left, right (never turn) | slide left, right |
| Q / PgDn, E / PgUp | down, up | down, up |
| ←, → | turn | circle the target |
| Shift (hold) | run | faster |
| G | stop walking | start walking |
| Esc | stop walking, right here | close panels, leave full screen |
| R, Ctrl/⌘ 0 | reset the view | reset the view |
| [, ] | narrower, wider view angle | same |
| Ctrl/⌘ + − | step | zoom the model, never the page |
| 1–9 | quick views (the site's list: floors, then key rooms) | same |
| P | next design state (Existing / Proposed / schemes) | same |
| , . | sun a day earlier, later (Shift: a week) | same |
| ; ' | sun 15 min earlier, later (Shift: an hour) | same |
| F | full screen | same |
| L | labels | same |
| ? | keys and gestures | same |

Double-click or double-tap goes there (onto a floor, or up to a wall in walk). Drag looks around
in walk; otherwise it turns the model about the point you pressed, marked with a small ring (about
`orbit.target` when you press on nothing), and in a room the eye stops at the walls and turns on the spot. Scroll steps in walk and zooms otherwise. Holding any move key
speeds up after a second. Keys pause while a field has focus or `hooks.blocked()` says so (a
comment panel open). Letters and punctuation go by position, so WASD stays put on other layouts.

## Use

```html
<link rel="stylesheet" href="viewer-controls/controls.css">
```

```js
import {mountControls, cutBlockers} from './viewer-controls/controls.js';
let opening = null;                        // where the first view stands
const controls = mountControls({
  THREE, camera, orbit, canvas: renderer.domElement,
  walkMeshes: () => modelRoot,             // what walk collides with and stands on
  pick: (x, y) => hit || null,             // what a double-tap goes to
  views: {count: () => views.length, show: i => showView(i), quick: () => [0, 5, 6, 2]},
  hooks: {
    baseFov: () => ({fov: view.fov, inside: view.inside}),   // the angle of the view on screen
    blocked: () => commenting,             // keys and taps belong to something else
    startAt: () => (opening && camera.position.distanceTo(opening) < 0.05 ? entrance : null),   // Walk from the first view goes in at the door
    nextState, stepTime: ({days, minutes}) => {}, toggleLabels, reset, fullscreen, escape,
    onWalk: on => {}, onChange: () => syncLink(),
    frame: dt => cutBlockers(trees, camera, controls.lookTarget()),   // trees out of the way, shadows kept
  },
  extraKeys: [{key: 't', label: 'Tour', run: playTour}],
});
// every frame, before rendering:
controls.update(dt);
// going to a view: controls.flyTo(eye, target); controls.fov.apply();
// the link: Object.assign(params, controls.fov.params()); on load: controls.fov.read(query)
// on every load: the first view at once, then the link's own. A plain link never opens on foot
controls.flyTo(first.eye, first.target, {instant: true});
opening = camera.position.clone();       // where it lands. Don't ask if the link was empty: after a reload it isn't
panel.append(controls.fov.element);      // the lens control, where the site likes
```

**An orbit of your own** in place of OrbitControls, such as a test's stand-in, needs `target`, `enabled`,
`minDistance`, `maxDistance`, `update()`, `addEventListener()`, `removeEventListener()` and `dispatchEvent()`.
`maxPolarAngle`, `minPolarAngle`, `enableDamping`, `dampingFactor`, `rotateSpeed` and `enableRotate` are used when
they're there. three's `EventDispatcher` has the three for
events: `Object.assign(new THREE.EventDispatcher(), {target, enabled: true, …})`. `dispatchEvent()` is needed
since 3d-model-skill #47, where a move by the keys began to send `start` and `end`. Without it the first such
move throws "orbit.dispatchEvent is not a function".

Returns `{walk, fov, help, flyTo, settle, update, lookTarget, active, moving, touch, hookErrors, keys, destroy}`:

- `lookTarget(ahead = 3)`: what the camera looks at, in walk and orbit alike. `orbit.target`
  goes stale while walking, so links and sightline tests (`cutBlockers`) should use this.
- `active()`: whether the keys are the viewer's right now (see below).
- `settle()`: call it first when the site flies to its views with its own code. Let go of a drag and the view
  glides on for a moment; what is left of that would turn the place you go to. `flyTo()` and Walk do it themselves.

- Dragging: `mountControls` sets `orbit.enableRotate = false` and turns the view itself, about what `pick()` finds under
  the pointer, with the same `rotateSpeed`, damping and polar limits. `start` and `end` still come once a drag. Set
  `orbitTarget: true` to leave it to OrbitControls. A viewer in a short frame turns faster for the same drag (the
  angle goes by the canvas's height), so give an embedded one a `rotateSpeed` of about 0.45.

- `walk.start({eye, target, floor})`, `walk.stop()` (stays where you are), `walk.toggle()`,
  `walk.on`, `walk.pace()`, `walk.probe()`. You start at standing height, or `lift` meters over it:
  `start({…, lift})` takes what `probe().lift` said, so a link can bring you back up where E took you.
- `fov.apply()`, `fov.set(lens, degrees)`, `fov.step(±1)`, `fov.params()`, `fov.read(query)`,
  `fov.element`. Lenses: each view's own, Eye 43 mm, iPhone 1× 24 mm, iPhone 0.5× 13 mm, or a
  custom angle; all measured across the screen's diagonal, as a full-frame focal length is, so
  a phone held upright sees what an upright phone photo would. A view marked `inside: true`
  widens on a phone instead of backing the camera out through a wall.

## A viewer embedded in a page: `hooks.active`

A full-screen viewer owns every key: leave `active` out. A model in a scrolling page (a house
page with text above and below) must not take the arrows, PgUp/PgDn or Ctrl/⌘ ± from the page
until someone is using it. Give it `hooks.active`; while it returns false every key and a
Ctrl-wheel outside the canvas stay the page's. Walking is always active. `engagement()` is the
usual rule: keys belong to the model after you touch it (or one of its controls) and while at
least 40 % of it is on screen; touching anything else hands them back.

```js
import {mountControls, engagement, emptyLink} from './viewer-controls/controls.js';
// a first visit starts with the keys: ask before anything writes the link
const eng = engagement(canvas, {within: ['.stage', '.vc-pad', '.vc-help', '.vc-lens'], engaged: emptyLink()});
mountControls({..., hooks: {active: eng.active, ...}});
walkInButton.onclick = () => { eng.engage(); controls.walk.start(entrance); };
```

`active` is about whose keys they are; `blocked` is about something else on top of the viewer
(a comment panel) owning keys and taps for a while. Use both if you need both.

## Filling the window: `expander(stage)`

A viewer inside a page can fill the browser window. `expander(stage)` returns its button (`element`, for the site's
bar), `on`, `set(on)`, `toggle()` and `close()` (true if it was open). The page keeps its place underneath.

```js
const fill = expander(stage, {onChange: placePanels});
bar.append(fill.element);
hooks: {fullscreen: fill.toggle, escape: () => fill.close()}   // F fills and shrinks, Esc shrinks
```

The canvas has to follow its own size (a `ResizeObserver` on it), as it does for a phone that turns.

## Each view's own lens: `hooks.baseFov`

The "Each view's own" lens asks `hooks.baseFov()` for the view on screen: return
`{fov, inside, fitted}` with that view's vertical angle (a tiny bath may want 75°, an overview 45°) and
whether it's an inside view. On a phone held upright an outside view widens to at least 72°, an
inside one to at least 95°, so the camera never backs out through a wall. A view the site fits to
the screen itself (a floor plan turned so its long side runs along the screen's, an overview the
site pulls back for a narrow screen) says `fitted: true` and keeps its angle: widening it would only
lean the walls. `autoFov(b, aspect)` is the rule, exported so a site can ask what a phone will get.
Call `fov.apply()` after every view change so the new view's angle takes. A lens the person picked
(Eye, iPhone, a custom angle) wins over every view's own until they pick "Each view's own" again.
The readout says both the angle across the diagonal and the full-frame lens it is (`53° · 43 mm`).

## Keeping a link current: `hooks.onChange`

`onChange` fires when walk starts or stops, when the view angle changes, and once whenever a move
these controls made comes to rest: keys or the stick let go, a walk look-drag ended, a glide or a
flight landed. Use it for whatever should follow a move. **For the camera in the page's link, use
`camera-link/`**: it covers OrbitControls drags too, which are the site's own and don't come through here,
and it reads the link back, on foot included. Give `onChange` the same `writeLink` as its `onRest`, and a new
view angle is in the link at once.

**Has the person left this view?** Listen for OrbitControls' own `start` and `end`. Moving with the keys and
Ctrl/⌘ + − send both around the move, as a drag, a pinch and the wheel do. Going to a view doesn't, and nothing
on foot does (`onWalk` tells you about that).

## A site's own footing: `hooks.floor`, `hooks.walled`, `hooks.startAt`

By default walk raycasts `walkMeshes()`: down from knee height for the floor (every 90 ms), along
the move at knee and eye height for walls. A site whose ground is a scan of half a million
triangles (too slow to raycast every frame), or that knows its own rules (steps up to 35 cm,
doors open, no walking off the edge of the ground), supplies both instead. `footing/` makes them:

```js
const feet = footing({THREE, camera, floors: () => floorMeshes, walls: () => wallMeshes, ground: surfaceGrid(THREE, scan)});
hooks: {
  floor: feet.floor,       // ({x, z, feet}) => y, {y}, or null
  walled: feet.walled,     // ({x, z, feet}, dir, dist) => true when a wall stops that move
  startAt: () => photoSpot() || {eye: frontSteps.eye, target: frontSteps.look, floor: frontSteps.floor},
}
```

Walk raycasts `walkMeshes()` two to four times a frame while you move. three.js tests every triangle
of every mesh the ray's bounding sphere touches, so a big model gets slow: a 337k-triangle house took
6.5 ms a ray on a desktop, which is too slow for a phone. Above about 100k triangles, either give the
geometry bounds trees (three-mesh-bvh: `BufferGeometry.prototype.computeBoundsTree = computeBoundsTree`,
`Mesh.prototype.raycast = acceleratedRaycast`, then `computeBoundsTree()` once per loaded geometry;
that brought the same ray down to 0.04 ms) or supply `floor` and `walled`.

`startAt` picks where G or the Walk button starts when the call gives no place. Without it walk
starts from the camera if there's a floor under it, and otherwise (an overhead view, up in the air)
stands on the floor at the orbit target, facing the way the camera faced.

### Hooks that throw never stop walk

Every hook is called through `guardHooks()`. One that throws logs one console warning (per hook,
not per frame) and walk carries on with a fallback, so the Walk button always starts walking and
a phone always gets its joystick:

| Hook throws | Walk does |
|---|---|
| `startAt` (or returns no usable `{eye}`) | starts from the camera, right where it is |
| `floor` | keeps the last good floor height, else stays level (camera height − eye height) |
| `walled` | no wall: you can move |
| `active` | the keys stay the viewer's |
| any other | nothing, as if the hook were absent |

`controls.hookErrors()` lists the hooks that have thrown. The usual cause: a hook that reads
something the site builds lazily (colliders built on the first `standing()`), called cold after a
link that opened a room view. Build it inside the hook instead (`colliders ??= buildColliders()`),
and check a cold start on a phone: open a non-empty link, tap Walk, see the pad.

## Phones

On any coarse pointer (`@media (pointer: coarse)`, never a width-only query, so a 669 px wide
phone gets it as surely as a 390 px one) the pad is the joystick under the left thumb, Stop walking
in the middle and up/down on the right, all clear of a notch. The hint over them lets taps through
to the model and fades after eight seconds; the next walk shows it again. On a phone held sideways it
starts where Stop walking does, because the mini map opens between that and the joystick.

## Making room for the page's own bars and panels

Two variables move the walk controls and the hint together. Set them on `body` (it wins whichever
stylesheet loads first) instead of overriding the pad's rules:

| Variable | What it says | Default |
|---|---|---|
| `--vc-under` | how much the page keeps along the bottom (a dock): the controls stand above it | `56px` |
| `--vc-right` | how much a panel docked on the right covers: the thumb controls end beside it | `0px` |

```css
body { --vc-under: 112px; }                 /* two rows of buttons along the bottom */
body.notes-open { --vc-right: 320px; }      /* the notes panel is open */
```

The colours are variables too: `--vc-surface`, `--vc-ink`, `--vc-muted`, `--vc-key`, `--vc-accent`.
A site that still needs a rule of its own must keep the joystick, up/down and Stop walking on screen
and on top.

## Walk rules

- Front faces stop you; a back face first means you're inside that thing (a sofa you started
  in), and it never stops you. Glass, anything `cutBlockers` hid, anything in a hidden group
  (three's raycaster ignores `visible`, so a switched-off design state would otherwise still stop
  you) and anything a section's clipping planes cut away don't stop you or hold you up
  (`blocks(hit)`, exported). `solidHit(hit)` narrows it further for a site.
- Double-tap a floor while looking down at it and you arrive looking into the room (at most 8°
  down, `tuning.arrivePitch`), not at your feet.
- The floor is found by a ray down from knee height every 90 ms, so you climb a step and don't
  land on the floor above. `walk.start({floor})` gives it outright for the entrance.
- Q and E lift you off that floor and back; the floor still follows you.
- Going somewhere (a view, a double-tap, a walk) drops what is left of a drag. Orbit damping would go on
  turning the camera on the way there and after it lands, for longer the slower the device.
- Stopping keeps where you stand and where you look; orbit picks up around a point ahead. If the
  orbit keeps the camera above its target (`maxPolarAngle`), that point drops just enough, so a
  level look tips down a degree or two instead of the camera swinging.

## Tests

`node tools/check_keymap.mjs [path/to/controls.js]`: the contract (canonical keys present, one
meaning each, rebinding refused, lens maths, `cutBlockers` on shared and multi-material meshes,
hooks that throw guarded with their fallbacks, `autoFov` with `fitted`, `arrivalPitch`, `blocks`
on hidden groups and clipping planes, the mm readout). `uv run tools/check_controls.py URL`: a
person's session on a desktop and a phone, onChange once when a walk comes to rest, `start` and `end`
around a move by the keys, that this README names all a stand-in orbit needs, plus Walk at
390x844 and 669x755 with touch (joystick, up/down and Stop walking on top, the joystick walks),
a viewer whose `startAt`, `floor` and `walled` all throw still walking, and the pad's layout on small
phones both ways round, beside a notch, a docked panel and a taller bar.

**In Safari's engine.** `ENGINE=webkit uv run tools/check_controls.py URL` drives the same session in
Playwright's WebKit; `check_minimap.py`, `check_links.py`, `check_photos.py` and `check_viewer.py`
take it too (`tools/engine.py`; `check_viewer.py` needs `--with playwright==1.65.2`, the version whose
WebKit the others pin). WebKit on a Mac is Safari's engine, not an iPhone: it has no notch to pretend
(those cases print `skip`), no bars that come and go, no on-screen keyboard and no pinch of its own. So
it finds what the engine does differently (it refuses the 101st address write in 10 seconds, it records
voice as MP4), and a real phone is still the check for how the page sits on the screen.
