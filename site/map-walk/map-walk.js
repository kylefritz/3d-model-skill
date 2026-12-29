// map-walk.js: from a tap on the mini map to standing there. It finds the floor where the map doesn't
// know it, starts Walk, and tells the map where the camera is. Plain JS; three.js is passed in.
//
//   import {mapWalk} from './map-walk/map-walk.js';
//   const toWalk = mapWalk({
//     THREE, camera, controls,       // controls: what mountControls() returned (viewer-controls/)
//     data,                          // the map's data, the same object mountMinimap() gets
//     root: () => model,             // what can hold you up or be in the way: an object, a list, or a function giving either
//     up: [0, -1],                   // which way the map's up points on the ground: scene [x, z]. The default is
//                                    //   the +Y of a Z-up model exported to glTF; its right is 90 degrees clockwise
//     before(spot) {},               // about to go (not where there's nothing at all): lift a plan cut, stop a tour, close a card
//     say(text) {},                  // the page's toast: "No ground to stand on there"
//     solid: (hit, storey) => true,  // what can hold you up; left out, everything but glass
//     ground: (x, z, top) => y,      // ground the model doesn't hold (a height grid), scene coordinates; or null
//   });
//   const map = mountMinimap({data, pose: toWalk.pose, go: toWalk.go, say, storageKey: '...'});
//   toWalk.groundAt(x, y)            // the floor there, map coordinates; null when there's none

const glass = m => !!m?.transparent && m.opacity < 0.9;
const materialOf = h => { const m = [].concat(h.object.material); return m[h.face.materialIndex] ?? m[0]; };
const shown = o => { for (; o; o = o.parent) if (!o.visible) return false; return true; };   // three's raycaster ignores `visible`
const SKY = 5000;     // a ray down starts higher than any site, and a ray up as far below
const DECK = 0.5;     // a deck or a porch floor is thinner than this
const TOUCH = 0.02;   // nearer than this, one thing stands on the other
const HEAD = 0.1;     // how far your head reaches over your eyes
const ROUND = [0, 1, -1, 2, -2, 3, -3, 4].map(k => k * Math.PI / 4);   // straight ahead first, then ever further round
const within = (poly, x, y) => poly.filter(([x0, y0], i) => {   // inside the outline: an odd number of its sides lie to the right
  const [x1, y1] = poly.at(i - 1);
  return (y0 > y) !== (y1 > y) && x < x0 + (y - y0) * (x1 - x0) / (y1 - y0);
}).length % 2 === 1;

export function mapWalk({THREE, camera, controls, root, data = null, up: [ux, uz] = [0, -1], headroom = 1.9,
  solid = h => !glass(materialOf(h)), ground = null, before = null, say = null}) {
  const rx = -uz, rz = ux;   // the map's right on the ground
  const scene = (x, y, height) => [x * rx + y * ux, height, x * rz + y * uz];
  const ray = new THREE.Raycaster(), axis = new THREE.Vector3(), v = new THREE.Vector3(), turn = new THREE.Matrix3();

  // Everything at a spot, from the sky down. A ray down sees the tops; with one-sided faces an underside
  // shows only to a ray up. The two together say what is closed: a top that has an underside of the same
  // mesh below it knows how far `down` the thing goes. A roof made of one sheet has none, and closes nothing.
  function column(x, y, storey, anything = false) {   // anything: also what is hidden now, or holds nobody up
    const [sx, , sz] = scene(x, y, 0), things = [].concat((typeof root === 'function' ? root() : root) ?? []);
    ray.layers.mask = anything ? -1 : camera.layers.mask;   // a design state that isn't on show holds nobody up
    const cast = way => {
      // a hair to the side: on the seam between two triangles (the middle of a box) a ray hits both, or neither
      ray.set(v.set(sx + 1e-6, -way * SKY, sz + 1.7e-6), axis.set(0, way, 0));
      return ray.intersectObjects(things, true).filter(h => h.face && (anything || shown(h.object) && solid(h, storey))).map(h => ({y: h.point.y, of: h.object,
        // 1 is up, 0 a wall, -1 an underside, however unevenly the part is scaled
        faces: v.copy(h.face.normal).applyNormalMatrix(turn.getNormalMatrix(h.object.matrixWorld)).y}));
    };
    const found = cast(-1), g = ground?.(sx, sz, SKY);
    if (g != null) found.push({y: g, faces: 1, of: null});
    const height = f => f.y + (f.faces < -0.5 ? 0.001 : 0);   // an underside flush with the ground lies on it
    found.sort((a, b) => height(b) - height(a)).forEach((f, i) => { f.over = found[i - 1]; });
    // from the highest down, an underside belongs to the nearest top over it that has none yet: a porch's
    // roof keeps its own, and isn't taken for the top of the slab when that has lost its top under boards
    for (const u of cast(1).reverse()) {
      const top = u.faces < 0 && found.findLast(f => f.of === u.of && f.faces > 0 && f.y > u.y && f.down == null);
      if (top) top.down = u.y;
    }
    return found;
  }

  // The lowest surface that faces up, has headroom over it, and isn't inside something closed.
  // Lowest, so under a porch roof you land on the porch and not on its roof. Faces up, so never the
  // underside of something. Headroom, so on a landing you stand on the landing and not in the ground just
  // under it. Not inside something: a house let into the ground a little has its roof high over the grass,
  // and nothing else between them to a ray down.
  // With none, up onto what covers you if it's a low deck away. Any other next floor is a roof over the
  // bush you tapped. `storey` is the floor height of the storey a place belongs to: a surface within a
  // metre of it wins, even with something low over it.
  // Gives {y, clear, inside, out}: the floor, whether there's room to stand on it, whether something closed
  // is around you there, and the way out of that at the top (null: no standing there).
  function stand(x, y, storey) {
    const found = column(x, y, storey), floors = found.filter(f => f.faces > 0.5).reverse();   // from the lowest up
    const fits = f => !f.over || f.over.y - f.y >= headroom;
    // it starts below your chest and ends over your head, so it's no deck or beam that you're under
    const around = f => found.find(t => t.down < f.y + headroom - DECK && t.y - f.y >= headroom);   // >= as in `fits`: what is exactly that tall has you inside it
    const clear = f => fits(f) && !around(f);
    // the top of it, or of what stands on it: the roof on a house
    const top = t => {
      for (let on; (on = found.find(u => u.down < t.y + TOUCH && u.y > t.y + TOUCH));) t = on;
      return t.faces > 0.5 && fits(t) ? t.y : null;
    };
    const deck = f => floors.find(d => d.y > f.y && d.y - f.y < headroom + DECK && clear(d))?.y ?? null;   // one that you could step up to
    const at = (f, out = f.y) => ({y: f.y, clear: clear(f), inside: !!around(f), out});
    if (storey != null) {
      const off = f => Math.abs(f.y - storey), here = floors.filter(f => off(f) < 1).sort((a, b) => clear(b) - clear(a) || off(a) - off(b));
      if (here.length) return at(here[0]);
    }
    for (let k = 0; k < floors.length; k++) {
      const f = floors[k], t = around(f), feet = t?.down < f.y + TOUCH;   // feet: in it from the floor up, not just under its skirt
      if (!clear(f) && !feet && floors[k + 1]?.y - f.y < headroom + DECK) continue;
      return at(f, t ? top(t) ?? (feet ? deck(f) : f.y) : f.y);
    }
    return null;
  }
  const groundAt = (x, y, storey = null) => stand(x, y, storey)?.out ?? null;

  // A metre beside a spot, with your back to it: the clear place nearest in height to `floor`, looked for on the
  // side of what you're to look at first, and only within `poly` if there is one. Null when nothing is clear.
  // clear(x, y) gives the floor of a place with room for you, or null.
  function beside({x, y, look}, floor, clear, poly = null) {
    const ahead = look ? Math.atan2(look[1] - y, look[0] - x) : Math.PI / 2, off = s => Math.abs(s?.floor - floor), found = [];
    for (const turn of ROUND) {
      if (off(found.at(-1)) < 0.1) break;   // level with it is near enough: every look takes two rays
      const dx = Math.cos(ahead + turn), dy = Math.sin(ahead + turn);
      const there = !poly || within(poly, x + dx, y + dy) ? clear(x + dx, y + dy) : null;
      if (there != null) found.push({x: x + dx, y: y + dy, floor: there, look: [x + 2 * dx, y + 2 * dy]});
    }
    return found.sort((a, b) => off(a) - off(b))[0] ?? null;
  }

  // Where a tap puts you: the spot with its floor, or null. If something closed is in the way (a wall, a
  // chimney, the edge of a house), that's beside it, on the storey of the plan you tapped. With no clear spot
  // around it, on top of it.
  function landing(spot) {
    const {x, y, id, sheet} = spot, height = e => data?.floors?.[e?.level] ?? null, storey = height(data?.places?.find(p => p.id === id));
    const at = stand(x, y, storey);
    if (!at?.inside) return at && {...spot, floor: at.y};
    const plan = stand(x, y, storey ?? height(data?.sheets?.find(s => s.id === sheet))).y;
    const clear = (x, y) => { const s = stand(x, y, plan); return s?.clear ? s.y : null; };
    return beside(spot, plan, clear) ?? (at.out == null ? null : {...spot, floor: at.out});
  }

  // A room gives its own floor, and that is where you stand. Only where your eyes would be inside something closed
  // (a chimney, a fridge, a wall), or less than HEAD over it, it's beside that: in the same room, on its floor, where
  // nothing is in the way from your feet to the top of your head. That asks less than `headroom`, which tells floors
  // apart: a low cellar has that much nowhere, and you'd be left inside the furnace.
  function indoors(spot) {
    const {floor, eye, poly} = spot;
    if (!column(spot.x, spot.y, floor).some(t => t.down < floor + eye && t.y > floor + eye - HEAD)) return spot;
    const clear = (x, y) => {
      const found = column(x, y, floor), free = f => !found.some(t => t.y > f.y && (t.down ?? t.y) < f.y + eye + HEAD);
      return found.find(f => f.faces > 0.5 && Math.abs(f.y - floor) < 0.3 && free(f))?.y ?? null;
    };
    return beside(spot, floor, clear, poly) ?? spot;
  }

  // The map's go(spot): stand there. `before` runs ahead of the search, since it may bring back the very floor
  // you tapped. With nothing at all there, it doesn't run.
  function go(spot) {
    const given = spot.floor != null;
    if (before && (given || column(spot.x, spot.y, null, true).length)) before(spot);
    const at = given ? indoors(spot) : landing(spot);
    if (!at) { say?.('No ground to stand on there'); return; }
    const {x, y, look} = at, eye = at.floor + spot.eye, to = look && Math.hypot(look[0] - x, look[1] - y) > 0.05 ? look : [x, y + 1];
    controls.walk.start({eye: scene(x, y, eye), target: scene(to[0], to[1], eye), floor: at.floor});
  }

  // The map's pose(): where the camera is, and its heading clockwise from the map's up. Looking straight
  // down (a plan) or up, forward has no direction on the ground: the top of the screen stands in for it.
  function pose() {
    camera.getWorldDirection(v);
    if (Math.abs(v.y) > 0.99) { const s = v.y < 0 ? 1 : -1; v.set(0, s, 0).transformDirection(camera.matrixWorld); }
    const {x, z} = camera.position;
    return {x: x * rx + z * rz, y: x * ux + z * uz, heading: Math.atan2(v.x * rx + v.z * rz, v.x * ux + v.z * uz) * 180 / Math.PI,
      floor: controls.walk.on ? controls.walk.probe().floorY : null};   // on foot: the floor under you
  }
  return {pose, go, groundAt};
}
