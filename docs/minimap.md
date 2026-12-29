# The mini map

A small plan in the corner of the viewer. It shows the house outline, the rooms by name,
the named places outside, a tab per floor, and where the camera is and which way it faces.
Tap a spot or a name and you are in Walk mode there: standing on that floor, eyes 1.6 m
up, facing into the room.

| | |
| --- | --- |
| ![The map beside the model, standing in the kitchen](img/minimap-desktop.png) | ![On a phone, upstairs](img/minimap-phone.png) |
| **Desktop: top left, under the compass** | **Phone: top right, clear of the joystick** |

`site/minimap/minimap.js` and `minimap.css` are one self-contained module, like
`site/viewer-controls/`. It draws SVG from data and knows nothing about three.js or about
any one house. The viewer supplies two things: where the camera is, and how to walk
somewhere. To use it on another site, copy the folder, write the `minimap` key from your
own model data, and supply `pose` and `go`: `site/map-walk/` makes both.

## Where the data comes from

The generator writes it, from the same numbers the geometry is built from, so the map
moves when the model does. Here `minimap_contract()` in `model/build.py` writes the
`minimap` key of `site/controls.json`:

- the outline from the main block and the wing (`house.yaml` `main`, `wing`);
- the rooms from `house.yaml` `rooms`, each on its floor's height;
- the porch, the yard, the sidewalk and the rear-door point from `porch` and `site`.

A real model has room polygons already if it has floor plans or furniture per room: use
those. With no room data, map the outline and the named places only, and say so.

## Contract: `controls.json` → `minimap`

Map coordinates are the model's plan frame, in one unit (meters here): x to the right, y
up the map. The example's up is +Y, toward the yard; `up_bearing` says what compass
bearing that is, and the map draws a north arrow from it. It is the same number as
`site.y_bearing`, which turns the viewer's north indicator, so the two always agree
(`docs/viewer.md`, "The north indicator").

```jsonc
{
  "version": 1,
  "units": "meters; ...",
  "eye": 1.6,                    // eye height above the floor
  "up_bearing": 300,             // optional: compass bearing of the map's up; draws the north arrow
  "variant_field": "state",      // optional, for the viewer: which setting picks the variant
  "sheets": [                    // one tab each, in order
    {"id": "first",  "name": "1st", "title": "First floor",  "level": "first",  "bounds": [x0, y0, x1, y1]},
    {"id": "second", "name": "2nd", "title": "Second floor", "level": "second", "bounds": [...]},
    {"id": "lot",    "name": "Lot", "title": "Porch, yard and sidewalk", "level": null, "bounds": [...]}
  ],
  "outline": [[x, y], ...],      // the house footprint, drawn on every sheet
  "focus": [x, y],               // a point to face from open ground (the house)
  "floors": {"second": 3.048},   // optional: each level's floor height, for a place on a level whose own floor is null
  "rooms": [
    {"id": "kitchen", "name": "Kitchen", "label": "Kitchen",   // label "" draws no text
     "level": "first",           // the sheet level it is drawn on
     "floor": 0.0,               // floor height above the model's zero
     "poly": [[x, y], ...],
     "variants": ["proposed"]}   // optional: only in these variants; absent = always
  ],
  "places": [
    {"id": "porch", "name": "Front porch", "label": "Porch",
     "kind": "terrace",          // terrace | lawn | paving | water | court | building | point: sets the fill
     "poly": [[x, y], ...],      // absent for kind "point"
     "at": [x, y],               // label position, and where a point is drawn
     "look": [x, y],             // optional: what to face on arrival
     "floor": null,              // null = the map doesn't know; the viewer finds the ground
     "level": "second",          // optional: only on that level's sheet (an upstairs deck); see `floors`
     "stand": "beside",          // optional: don't stand in it, stand next to it (water)
     "radius": 0.9,              // optional, points: how near a tap counts (default 2.5)
     "variants": ["existing"]}
  ]
}
```

A sheet with a `level` draws the rooms of that level over the house outline. A sheet with
`level: null` draws the places and the house as one shape; tapping the house there
switches to the first level sheet.

## What a tap resolves to

`pickSpot(data, sheet, variant, x, y, from)` (exported, pure, no DOM) returns
`{x, y, floor, eye, look, name, id, kind, sheet, poly}`, where `poly` is the outline of the room or place you
stand on, or null:

- **On a named point** (a door, a gate), within its radius: the point itself.
- **In a room**: that spot, pulled at least 0.4 m inside the walls, facing the middle of
  the room.
- **On the middle of a room, or its label**: a step back from the middle, looking along
  the room's long axis, onward from where the camera was (`from`).
- **On a wall or in a gap, within 1.5 m of a room**: the nearest room.
- **Inside the house but in no room**: `{miss: 'no-room'}`, and nothing moves.
- **The house on a sheet without a level**: `{sheet: <first level sheet>}`; the map
  switches tabs.
- **In a place**: that spot, `floor` as given (often `null`), facing `look` or its middle.
- **In a place with `stand: beside`** (water): 1.2 m outside its edge, facing across it,
  on the floor of whichever place is under that spot.
- **Open ground**: that spot, `floor: null`, facing `focus`.

`node --test tools/check_minimap.mjs` covers these cases, and checks that every room and
place of the built example can be reached by tapping its label.

## Wiring it into a viewer

```js
import {mountMinimap} from './minimap/minimap.js';
import {mapWalk} from './map-walk/map-walk.js';

const toWalk = mapWalk({THREE, camera, controls, data: contract.minimap, root: () => model, before, say: toast});
const map = mountMinimap({
  data: contract.minimap,
  variant: settings.state,               // optional
  pose: toWalk.pose,                     // () => {x, y, heading, floor}: the camera on the map, heading clockwise from
                                         //   its up, and the height of the floor you stand on (null: not on foot)
  go: toWalk.go,                         // (spot) => walk there
  say: toast,                            // optional
  storageKey: 'minimap-example-house',   // remembers open / big / closed and the sheet
  follow: true,                          // turn to your floor when you come onto one
});                                      // a first visit: open, or on a phone a "Map" pill (`open` says otherwise)
map.tick();                // every frame
map.setVariant('existing');   // when the model's state changes
```

`site/app.js` does this in `mountMap()`. **`site/map-walk/` is the piece between the map and the shared
controls**, and its README has the rules: which floor you land on where the map doesn't know it, a map
whose up isn't the model's +Y, glass, and ground that is a scan. `before` is the site's: stop a tour,
lift a plan cut (it would hide the room you land in), close a panel.

Give Walk the floor outright, as `go` does: a ray from the eye can land on the wrong storey.

**`follow: true` keeps the map on your floor.** A room link, a note or the stairs can put you on a floor the
map isn't showing. With it the map turns once each time you come onto a floor: when a walk starts, on the
stairs, and in at the door. Otherwise it never moves, so a sheet you open yourself stays, and it leaves the
map alone in the yard and when you aren't on foot. It goes by the rooms' `level` and `floor`, and by the
`floor` that `pose()` gives (`map-walk` does; without it nothing follows).

The returned object is `{el, tick, setVariant, setSheet, sheet, open, close, isOpen,
resize, destroy}`. `window.viewer.map` exposes it for tests.

## Layout

- Desktop: top left under the compass, 264 px wide. The arrows button makes it bigger: 440 px, or
  what the window holds (`--mm-big-w`). **If your page has a panel beside the map, take it off that
  width**, `min(440px, 100vw - 356px)` here, or the map and the panel cover each other's buttons. In
  a window at most 500 px tall the bigger map folds back after a pick, as on a phone.
- Phone (720 px and narrower): a "Map" pill top right. Open, it is 190 px wide; bigger, it
  fills the width and folds back to small after a pick so you see where you landed
  (`shrinkOnGo: false` turns that off).
- Phone on its side (touch, at most 500 px tall and more than 500 px wide): the pill and the map are
  at the top beside the page's title, between the joystick and "Stop walking", down to the page's
  bottom row. A title wider than 140 px, or a row of buttons along the top, needs its own
  `--mm-left` or `--mm-top`.
- On a phone held either way the map's own two buttons are in a strip under the plan, so the floors
  have the row above it to themselves. If you make those buttons larger, make room for them in the
  strip in the same windows, `(max-width: 720px), (max-height: 500px) and (pointer: coarse)`, and
  keep your page's own buttons off its right end, or nobody can close the map.
- `--mm-max-h` caps the plan's height. A long narrow lot would otherwise run down the
  screen into the walk pad; the defaults stop above the pad on a desktop and above the
  joystick and its up/down buttons on a phone. Text and the marker size themselves from
  the plan as drawn, so a capped plan keeps readable names. The map watches its own size: when
  your page opens something that makes it smaller, it draws itself again.
- **Setting `--mm-max-h` yourself? Give it a floor**, `max(120px, …)`, and look at it on a phone on
  its side. In a desktop window under 600 px tall that floor puts the map over the top of the walk
  pad: the keys still work, and closing the map brings the buttons back.
- Place it with `--mm-top`, `--mm-left`, `--mm-right`, `--mm-w`, `--mm-big-w`; colour it with the
  other `--mm-*` properties at the top of `minimap.css`. Hide it in the page's own full-screen
  and comment modes (`body.full .mm, body.noting .mm { display: none; }` here).
- A name shows only where it fits in its room; every shape still says its name on hover
  and takes the tap. Give long names a short `label`.

## Checking it

`uv run tools/check_minimap.py http://localhost:8000/` (`make test-minimap`) drives a real
browser, a desktop and an iPhone 13: it taps rooms on both floors, the porch, the yard and
the rear-door point, and checks each tap ends in Walk, standing in that place on its floor,
with the marker there too, and that a tap on a neighbor's house doesn't end inside it. It also
checks the map never covers the walk pad, the joystick or the up/down buttons, on phones held
sideways too (one with a notch), that a short window still has a plan in it, that the bigger map
stops at the design panel, that names keep their size when the page makes the map smaller, and that
the map turns to your floor when you come onto one, and only then. CI runs it.

Things that went wrong while building it, worth checking on a new site:

- **A tall plan covered the walk pad.** The example lot is 16' wide and 87' deep, so a map
  264 px wide wanted to be 600 px tall. Cap the height.
- **The cap ate the map.** "The window's height less 518 px" is less than nothing on a phone held
  sideways, and a height below zero is zero: tabs and a hint, and no plan between them. Nothing
  complains, so try a short window.
- **Names shrank to nothing when the height was capped.** The text size came from the
  box's width; it has to come from the scale the plan is really drawn at.
- **Names shrank when a card opened.** The map drew itself again only when the window changed size,
  and a photo's card or a side panel makes it smaller without that.
- **The third floor's tab was cut off on a phone on its side.** Its name was longer than the
  example's. Try the map with your own.
- **The rear landing put people in the ground.** "The lowest surface that faces up" is the
  dirt under the concrete. Require headroom.
- **People stood inside the neighbor's house.** Its block is hollow, and seen from above its underside
  is a level surface with a whole house of headroom. Two sites had left out "faces up" and two
  tested "level" instead; on three of the four, a quarter or more of the taps on open ground ended
  inside a building. A block let into the ground a little is harder: its underside is below the grass,
  so from above there is only a roof, and lawn. A third of such taps on this repo's own example still
  ended next door, until `map-walk/` sent a second ray up from below. It looks fine until you tap a
  neighbor, so tap one.
- **Tapping a bush put people on the roof.** Something low covered the ground, so the next floor with
  headroom was the roof over it.
- **A toast over the tabs.** On a phone the page's toast sits where the map's tabs are; the
  map's own line under the plan already says where you landed, so `go` doesn't toast.
