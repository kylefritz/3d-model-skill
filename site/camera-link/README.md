# camera-link

The camera in the page's link: where you are, which way you look, the view angle, and whether you're
on foot. Move, and the address follows; reload, or send the link, and it opens in the same place. One
file, no three.js of its own. It works with the shared controls (`viewer-controls/`).

## In the link

| | |
|---|---|
| Looking around | `cam=<eye x,y,z>,<target x,y,z>` |
| On foot | `cam=<eye x,y,z>,<heading>,<pitch>&walk=<height of the floor>` |
| The view angle | `lens=` and, for a custom one, `fov=`: the controls' own keys |

Meters to the centimeter, degrees to a tenth, the heading clockwise from the model's +Y.

## Use

```js
import {cameraLink} from './camera-link/camera-link.js';

const asked = new URLSearchParams(location.search);   // once, at the top: before anything writes the link
const link = cameraLink({camera, orbit, controls, onRest: writeLink});

function writeLink() {
  const q = new URLSearchParams(location.search);
  for (const [k, v] of Object.entries(link.params())) v == null ? q.delete(k) : q.set(k, v);
  history.replaceState(null, '', '?' + String(q).replaceAll('%2C', ','));
}

// on load
showView(viewNamed(asked.get('view')) ?? views[0], {instant: true});   // the opening view, always first
const at = link.open(asked);                                           // then the link's own place, if it has one
if (at?.floor != null) liftPlanCut();                                  // on foot: put back what a floor plan hides
// every frame, after controls.update(dt)
link.tick();
```

A site that keeps its link after the `#` does the same with `location.hash`.

- **A plain link never starts on foot.** `open()` returns null and moves nothing when the link has no
  place in it, so the page stays on the view it opened with. Only a link copied on foot opens on foot.
- **The view first, then `open()`.** The "each view's own" lens takes its angle from the view on screen.
  Give `open()` the query as the page got it: on many sites setting a view rewrites the address.
- **`onRest` is called once, when the camera has come to rest somewhere new**: after a drag, a flight, a
  walk, a new lens. A plain link stays plain until someone moves, if the page doesn't write the address
  when it sets the opening view. A link with a place or a view angle in it is told once after it opens,
  so the address still has them whatever the opening view wrote.
- **And once a second while it keeps moving**, so a reload is never far behind. Let go of a drag and the
  view glides on for as many frames as it needs, which is seconds on a slow phone. A flight isn't told until
  it has landed, and then always, also where you were before: the next step may have the same view.
- **Give the controls' `onChange` your `writeLink` too.** A new view angle is then in the link at once.
  `onRest` alone takes 0.4 to 1 second, or as long as a flight still has to go, and a reload before that
  loses it. The angle's slider calls it 60 times a second, so write through `linkWriter()`.
- **`params()` says null for a key to leave out**, `walk` when you're not on foot, `lens` when it's each
  view's own. Pass the nulls on, or an old `walk` stays in the link.
- **Keep the camera out of a link that only names a view**, so it stays short. Compare with where the view
  lands, not with its numbers: an orbit that stays above its target lifts an eye that looks up.
  `atView()` in `site/app.js` does it.
- **Don't write in mid-flight.** If something else on the page writes the link too, wait while
  `controls.moving()`.
- **Someone who rose off the floor (E) or crouched (Q) comes back at that height**, still on foot: the
  link holds both the floor and the height of the eye.

## Older links

Links outlive the code that wrote them. These open too:

| In the link | Option |
|---|---|
| `cam=` with six numbers, to any precision, in the scene's frame (Y up) | none |
| the same in the model's frame (Z up) | `zUp: true` |
| the same under another key, such as `v=` | `key: 'v'` |
| `walk=X,Y[,floor[,heading[,pitch]]]`, on foot, in the model's frame | none; `groundAt(x, y)` finds a floor the link doesn't give |
| `cam=` that isn't six or five numbers (an id, a device's address) | none: `open()` returns null, and the value is the site's to use |

`zUp` and `key` also say how new links are written, so a site's old and new links read alike.

A bare `fov=` with no `lens=` is the site's: some scripts meant vertical degrees by it. Set that angle
yourself when `asked.has('fov') && !asked.has('lens')`.

## API

`cameraLink({camera, orbit, controls, key = 'cam', zUp = false, eye = 1.6, groundAt, onRest})` returns

- `params()`: `{cam, walk, lens, fov}`, strings and numbers for the link, null to leave a key out.
- `open(query)`: go there at once. Returns `{eye, target, floor, lift}` in the scene's coordinates, or null
  when the link has no place. `floor` is null when it isn't on foot; `lift` is how far the eye is over
  standing height.
- `read(query)`: the same answer without moving.
- `tick()`: every frame.

`eye` is the standing eye height, the same as the controls' `tuning.eye`.

## Writing the link: `linkWriter()`

Safari lets a page call `history.replaceState` 100 times in 10 seconds (Safari 27 on a Mac and on an
iPhone, measured; older ones counted over 30 seconds). After that every call throws a `SecurityError`
until the time is up. `onRest` is far below that, but a slider's `input` handler
runs 60 times a second: a site that writes the link from one (the view angle, the sun, a door) is over
the limit after two seconds of dragging on an iPhone. The error lands in the handler, and in whatever
writes the link next, Share included.

```js
import {cameraLink, linkWriter} from './camera-link/camera-link.js';

const write = linkWriter();                       // {every: 400} ms by default
function writeLink() { write('?' + String(query()).replaceAll('%2C', ',')); }
```

`write(url)` writes the first link at once and then at most one each `every` ms; the newest always
lands. Give it a function instead and it asks for the link when it writes. `write.now()` writes what is waiting, for code that reads `location.href` straight after. It
never throws. Chromium and Firefox have no such limit, so only a count shows the fault there:
`tools/check_links.py` counts.

## Tests

`node --test tools/check_camera_link.mjs`: every format above, there and back, in both frames; a plain link;
when `onRest` is called and when it isn't. `uv run tools/check_links.py URL` (`make test-links`): on a desktop
and a phone, drag or walk somewhere, reload, and stand in the same place; and the address follows while a key is still down.
