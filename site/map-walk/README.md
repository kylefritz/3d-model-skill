# map-walk

From a tap on the mini map to standing there. The map (`minimap/`) knows the plan and the rooms' floors
but nothing about three.js; the controls (`viewer-controls/`) walk but know nothing of the map. This is
the piece between them: it finds the floor where the map doesn't know it, starts Walk, and tells the map
where the camera is.

## Use

```js
import {mountMinimap} from './minimap/minimap.js';
import {mapWalk} from './map-walk/map-walk.js';

const toWalk = mapWalk({
  THREE, camera, controls,
  data: contract.minimap,              // the same object the map gets
  root: () => model,                   // what can hold you up or be in the way: an object, a list of meshes, or a function
  before(spot) { stopTour(); liftPlanCut(); closePanel(); },
  say: toast,                          // "No ground to stand on there"
});
const map = mountMinimap({data: contract.minimap, pose: toWalk.pose, go: toWalk.go, say: toast, storageKey: 'minimap-example', follow: true});
```

It returns `{pose, go, groundAt}`: `pose` and `go` are what `mountMinimap()` takes, and `groundAt(x, y)` is
the height of the floor at a point of the map, or null. It looks at that one spot; only `go` steps aside.

`before` runs before the ground is looked for. Whatever a view has hidden (a storey, a ceiling) should be
back by then: what is hidden holds nobody up. Where there is nothing at all, hidden or not, it isn't called:
you aren't going anywhere, so an open card, a tour or a plan cut stays as it is.

## Which floor

Two rays, one straight down and one straight up, and then **the lowest surface that faces up, has 1.9 m of
headroom over it, and isn't inside something closed**:

- **Lowest**, so under a porch roof you stand on the porch and not on its roof.
- **Faces up**, so never on the underside of something. In a double-sided model that is a surface too, and
  under a hollow block taller than a person it is the lowest one with headroom. Testing that a surface is
  level isn't enough. An underside is level.
- **Headroom**, so on a landing you stand on the landing and not in the ground just under it.
- **Not inside something closed.** A house in a model is often let into the ground a little, so that it meets a
  slope without a gap. From above that is a roof, and then grass with a whole house of headroom over it: you'd
  stand inside the neighbor's house. What gives it away is the underside that goes with the roof. It is under
  the grass, and where faces are one-sided only the ray up can see it. A porch has a roof too, but that roof's
  underside is up there with it.

Something closed is around you when it has a top over your head and an underside of its own below your chest. A
deck or a beam that you walk under never is.

A tap on something closed (a wall, a chimney, the edge of a house) puts you a meter beside it, with your back to
it. It takes the clear spot nearest in height to the storey of the plan you tapped (the sheet's `level`, with its
height in the map data's `floors`; without one, the ground there), and starts looking on the side of what you're
to look at. In the middle of a house there is no clear spot that near, so you stand on its roof. If the roof is
too steep for that, it says "No ground to stand on there".

Where nothing low enough has the headroom:

- Under a slab, a landing or a low deck: up onto it.
- In a bush by the wall, with a roof overhead: down there with the bush, never up on the roof.

Hidden things, layers the camera doesn't show, and glass don't count. A place that belongs to a storey (its
`level`, with the height in `floors`) takes the surface within a meter of that floor, so an upstairs deck
doesn't put you in the yard.

Some models don't say what is closed: a building made of open sheets, or one that shares a mesh with the open
ground it is let into. There you can still land inside it.

## In a room

A room gives its own floor, and you stand right where you tapped, also in the middle of a table or a bed: you
look out over it. Only where your eyes would be inside something closed (a chimney, a fridge, a cabinet on the
wall), or less than 0.1 m over it, you stand a meter beside it, with your back to it, on the same floor. The map
sends the room's outline along with the spot (`poly`) and you stay inside that, so you never end up in the next
room. Where there is no space beside it, you stand where you tapped.

There is space where nothing is in the way from your feet to the top of your head, 0.1 m over your eyes. The
`headroom` below isn't asked for here, so a low cellar works like any other room.

A wardrobe made of boards isn't closed: there is nothing where your eyes would be. Give `root` a closed box in its
place.

## Options

| Option | Default | |
|---|---|---|
| `up` | `[0, -1]` | which way the map's up points on the ground, as scene [x, z]. The default is the +Y of a Z-up model exported to glTF. A map drawn with +X up is `[1, 0]` |
| `solid(hit, storey)` | all but glass (see-through under 0.9) | what can hold you up or be in the way. When `root` is a list you picked by hand, pass `() => true`: a see-through deck may well be a floor |
| `ground(x, z, top)` | none | ground the model doesn't hold, such as a height grid or a scan (`surfaceGrid()` in `footing/`), in scene coordinates |
| `headroom` | 1.9 | meters, over a floor that the map doesn't know the height of. Rooms don't use it |

On a site with a scan or stairs, give it the same floors that Walk stands on, and the same `ground`. Add what
you could end up inside of, such as the houses next door, and furniture if it is a layer of its own: without it a
tap in the kitchen can put you inside the fridge. `root: () => [...floorMeshes, neighbors, furniture]`.

Something a site knows better (a ramp that the map calls flat) goes in front of `go`:

```js
go: spot => toWalk.go(spot.id === 'ramp' ? {...spot, floor: toWalk.groundAt(spot.x, spot.y)} : spot)
```

## Tests

`node --test tools/check_map_walk.mjs`: each rule on a small scene that breaks without it, and a round trip
for each way the map can be turned. `uv run tools/check_minimap.py URL`: taps rooms, places and the neighbors'
houses in a browser.
