// node --test tools/check_map_walk.mjs
// From a tap on the mini map to standing there (site/map-walk/map-walk.js), on small scenes built
// here, so each rule has a case that fails without it. In a browser: tools/check_minimap.py.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from '../site/vendor/three.module.js';
import {mapWalk} from '../site/map-walk/map-walk.js';

const near = (got, want, what = '') => assert.ok(got != null && Math.abs(got - want) < 1e-6, `${what} ${got} is not ${want}`);
const mat = o => new THREE.MeshBasicMaterial({side: THREE.DoubleSide, ...o});   // most exported models are double-sided
const one = () => mat({side: THREE.FrontSide});   // and some aren't: a ray down goes in through a roof and never sees an underside
// a box by its plan centre (scene x, z), its size and the heights of its bottom and top
function box(x, z, w, d, y0, y1, material = mat()) {
  const m = new THREE.Mesh(new THREE.BoxGeometry(w, y1 - y0, d), material);
  m.position.set(x, (y0 + y1) / 2, z);
  return m;
}
function sheet(y, size = 60, material = mat()) {
  const m = new THREE.Mesh(new THREE.PlaneGeometry(size, size).rotateX(-Math.PI / 2), material);
  m.position.y = y;
  return m;
}
// a clipped bush, or anything too steep to stand on
const bush = (x = 0, z = 0) => { const m = new THREE.Mesh(new THREE.ConeGeometry(0.4, 1.2, 16), mat()); m.position.set(x, 0.7, z); return m; };
const ceiling = (y, size) => { const m = new THREE.Mesh(new THREE.PlaneGeometry(size, size).rotateX(Math.PI / 2), mat()); m.position.y = y; return m; };
// several of them as one mesh, the way an exporter merges a layer
function merged(...parts) {
  const at = parts.flatMap(p => { p.updateMatrix(); return [...p.geometry.toNonIndexed().applyMatrix4(p.matrix).attributes.position.array]; });
  return new THREE.Mesh(new THREE.BufferGeometry().setAttribute('position', new THREE.Float32BufferAttribute(at, 3)), mat());
}
function setup(things, options = {}) {
  const root = new THREE.Group();
  if (things.length) root.add(...things);
  root.updateMatrixWorld(true);
  const camera = new THREE.PerspectiveCamera(), said = [];
  const controls = {walk: {started: null, start(at) {
    this.started = at;
    camera.position.fromArray(at.eye);
    camera.lookAt(...at.target);
    camera.updateMatrixWorld();
  }}};
  return {root, camera, controls, said, ...mapWalk({THREE, camera, controls, root: () => root, say: s => said.push(s), ...options})};
}
// tap the map there: where you end up, in map coordinates, or null
function tap(s, spot) {
  s.controls.walk.started = null;
  s.go({floor: null, eye: 1.6, look: null, ...spot});
  const at = s.controls.walk.started;
  return at && {x: at.eye[0], y: 0 - at.eye[2], floor: at.floor, look: [at.target[0], 0 - at.target[2]]};
}

test('open ground, and a porch: the floor under the roof, not the roof', () => {
  const s = setup([sheet(0), box(10, 0, 4, 4, 0.1, 0.5), box(10, 0, 5, 5, 3, 3.2)]);
  near(s.groundAt(0, 0), 0);
  near(s.groundAt(10, 0), 0.5);
});

test('the underside of something tall is not a floor: you never land inside it', () => {
  // 3 m tall, 2 cm off the ground. Seen from above it has a top, an underside with 3 m "of headroom"
  // over it, and the ground 2 cm below that. Without the faces-up rule you stood at 0.02, inside it.
  const s = setup([sheet(0), box(0, 0, 1, 1, 0.02, 3)]);
  near(s.groundAt(0, 0), 3);
  near(setup([sheet(0), box(0, 0, 0.1, 0.1, 0.2, 5), box(0, 0, 2, 2, 5.1, 5.3)]).groundAt(0, 0), 0, 'a downspout under the eaves: its top is no place to stand either');
  const spout = setup([sheet(0), box(0, 0, 0.1, 0.1, -0.3, 5), box(0, 0, 0.8, 0.8, 5.1, 5.3)]);
  assert.equal(spout.groundAt(0, 0), null, 'one that runs into the ground: not up on the roof');
  near(tap(spout, {x: 0, y: 0}).floor, 0, 'but beside it');
  near(setup([sheet(0), box(0, 0, 3, 3, 0, 2.5)]).groundAt(0.4, 0), 2.5, 'a shed flush with flat ground');
  const chimney = box(0, 0, 1, 1, 0.02, 3); chimney.add(box(0, 0, 0.4, 0.4, 1.9, 2.2)); chimney.updateMatrixWorld(true);
  near(setup([sheet(0), chimney]).groundAt(0.4, 0), 3, 'its shoulder');
  near(setup([sheet(0), merged(box(0, 0, 2, 2, 0.02, 3), box(0, 0, 4, 4, 6, 6.2))]).groundAt(0, 0), 3, 'on the shed, not on the canopy that is part of the same mesh');
});

test('a block let into the ground: on top of it, never inside it', () => {
  // The house next door, sunk a little so that it meets a sloping lawn without a gap. From above there is
  // a roof, and then grass with a whole house of headroom over it.
  for (const [what, m] of [['one-sided faces', one], ['double-sided', mat]]) {
    const house = (a, b) => box(0, 0, 8, 10, a, b, m());
    near(setup([sheet(0), house(-0.3, 4.5)]).groundAt(0, 0), 4.5, what);
    near(setup([sheet(0), house(-0.3, 4.5), box(0, 0, 9, 11, 4.5, 4.7, m())]).groundAt(0, 0), 4.7, `${what}, with a roof on it`);
    near(setup([sheet(0), house(0.3, 4.5)]).groundAt(0, 0), 4.5, `${what}, clear of the ground on the low side of a slope`);
    near(setup([house(-0.3, 4.5)], {ground: () => 0}).groundAt(0, 0), 4.5, `${what}, on ground from a height grid`);
    const holding = thing => setup([sheet(0), Object.assign(merged(house(-0.3, 4.5), thing), {material: m()})]);
    near(holding(box(0, 0, 8, 10, 2.5, 2.8)).groundAt(0, 0), 4.5, `${what}, with an upper floor in it, in the same mesh`);
    near(holding(bush()).groundAt(0.1, 0), 4.5, `${what}, with a bush in it: a tap right on the seam between two of its triangles`);
  }
});

test('a block with a roof too steep to stand on: beside it, and deep inside it nowhere', () => {
  const roof = new THREE.Mesh(new THREE.ConeGeometry(8, 12, 4).rotateY(Math.PI / 4), one());   // four steep sides on the block's top
  roof.position.y = 10.5;
  const s = setup([sheet(0), box(0, 0, 8, 10, -0.3, 4.5, one()), roof]), at = tap(s, {x: 3.8, y: 0});
  near(at.floor, 0, 'a tap near its edge');
  assert.ok(at.x > 4, `clear of the wall at 4: ${at.x}`);
  assert.deepEqual(s.said, []);
  assert.equal(s.groundAt(0.5, 0), null);
  assert.equal(tap(s, {x: 0.5, y: 0}), null);
  assert.deepEqual(s.said, ['No ground to stand on there']);
});

test('a wall, a hedge or a pole where you tapped: a metre beside it, on the same floor, with your back to it', () => {
  for (const [what, w, d, a, b] of [['a wall', 0.3, 6, 0, 2.5], ['a hedge you could nearly step onto', 0.8, 6, -0.1, 2.1], ['a pole let into the ground', 0.3, 0.3, -0.5, 9]])
    for (const look of [[5, 1], [-5, 1], null]) {
      const at = tap(setup([sheet(0), box(0, 0, w, d, a, b, one())]), {x: 0, y: 0, look}), how = `${what}, looking at ${look}: (${at.x}, ${at.y})`;
      near(at.floor, 0, how);
      near(Math.hypot(at.x, at.y), 1, how);
      assert.ok(Math.abs(at.x) > w / 2 || Math.abs(at.y) > d / 2, `${how} is clear of it`);
      assert.ok(look ? at.x * look[0] > 0 : at.y > 0, `${how} is on the side of what you're to look at, or else up the map`);
      near(at.look[0], 2 * at.x, how); near(at.look[1], 2 * at.y, how);   // and it isn't in your view
    }
});

test('beside something: not into a bush, and at the first level spot', () => {
  let looks = 0;
  const pole = () => box(0, 0, 0.3, 0.3, -0.5, 9, one()), s = setup([sheet(0), pole()], {ground: () => { looks++; return null; }}), at = tap(s, {x: 0, y: 0, look: [1, 0]});
  assert.deepEqual([at.x, at.y], [1, 0], 'the first place it looks');
  assert.equal(looks, 3, 'two looks where you tapped and one beside it, not ten: each is two rays through the model');
  const by = tap(setup([sheet(0), pole(), bush(1, 0)]), {x: 0, y: 0, look: [1, 0]});
  near(by.floor, 0);
  assert.ok(Math.hypot(by.x - 1, by.y) > 0.4, `clear of the bush: ${by.x}, ${by.y}`);
  // half a metre inside a long front wall, looking along it: out by the front, on the way you look
  const out = tap(setup([sheet(0), box(0, -1.25, 6, 3.5, -0.3, 4.5, one())]), {x: 0, y: 0, look: [5, 0]});
  near(out.floor, 0); near(out.x, Math.SQRT1_2); near(out.y, -Math.SQRT1_2);
});

test('beside a wall, on the storey of the plan you tapped', () => {
  // an outside wall, one box a storey: rooms on its left, and a yard a metre lower on its right
  const rooms = y => box(-5, 0, 10, 10, y - 0.3, y), wall = (a, b) => box(0, 0, 0.3, 10, a, b), yard = sheet(-1, 30);
  yard.position.x = 15;
  const data = {floors: {cellar: -2.7, first: 0, second: 3}, sheets: [{id: 'c', level: 'cellar'}, {id: 'f', level: 'first'}, {id: 's', level: 'second'}]};
  const s = setup([yard, rooms(-2.7), rooms(0), rooms(3), box(-5, 0, 10, 10, 5.7, 6), wall(-2.7, -0.3), wall(0, 2.7), wall(3, 5.7)], {data});
  for (const [sheet, floor] of [['c', -2.7], ['f', 0], ['s', 3]]) {
    const at = tap(s, {x: -0.05, y: 0, sheet, look: [9, 0]});   // the yard comes first: you're to look that way
    near(at.floor, floor, sheet);
    assert.ok(at.x < -0.15, `${sheet}: in the room, not in the yard (${at.x})`);
  }
});

test('a place on a storey with a chimney through it: beside the chimney, on that storey', () => {
  const data = {floors: {second: 3.1}, places: [{id: 'deck', level: 'second'}]};
  const s = setup([sheet(0), box(0, 0, 4, 4, 3, 3.1), box(0, 0, 0.6, 0.6, -0.2, 7, one())], {data});
  for (const [id, floor] of [['deck', 3.1], ['yard', 0]]) {
    const at = tap(s, {x: 0, y: 0, id});
    near(at.floor, floor, id);
    near(Math.hypot(at.x, at.y), 1, id);
  }
});

test('what you are under is not around you: a porch and its roof in one mesh, a beam, a deck', () => {
  const slab = () => box(0, 0, 4, 4, 0, 0.2);
  for (const m of [one, mat]) for (const [what, ...roof] of [['closed', box(0, 0, 5, 5, 3, 3.2)], ['one sheet', sheet(3, 5)], ['two sheets back to back', sheet(3, 5), ceiling(3, 5)]]) {
    const porch = merged(slab(), ...roof);
    porch.material = m();
    near(setup([sheet(-0.1), porch]).groundAt(0, 0), 0.2, `a roof that is ${what}`);
  }
  const bare = merged(ceiling(-0.3, 4), box(0, 0, 5, 5, 3, 3.2));   // the slab's top was left out, because boards lie on it
  near(setup([sheet(-1), bare, box(0, 0, 4, 4, -0.1, 0)]).groundAt(0, 0), 0, 'a slab without a top of its own');
  const rail = box(0, 0, 4, 0.1, 0.85, 0.9, one()), beam = box(0, 0, 4, 0.2, 2.6, 2.9, one()), roof = box(0, 0, 5, 5, 2.9, 3, one());
  near(setup([sheet(0), rail, beam, roof]).groundAt(0, 0), 0.9, 'a railing under the beam of a porch: not up on the roof');
  // two layers of ground, the lower one hidden. From there the tank's wall hangs low, but the way up is the deck
  near(setup([sheet(-1), sheet(0), box(0, 0, 0.2, 2, -0.3, 1.7), box(0, 0, 4, 4, 2, 2.1)]).groundAt(0, 0), 2.1, 'a deck over a tank');
  near(setup([sheet(0), box(0, 0, 0.2, 2, -0.1, 2), box(0, 0, 4, 4, 2.2, 2.3)]).groundAt(0, 0), 2.3, 'a deck over a tank as tall as you are');
});

test('a porch with a deck over it in one mesh, and boards laid on the porch: the porch', () => {
  near(setup([sheet(-1), merged(box(0, 0, 4, 4, -0.3, -0.1), box(0, 0, 4, 4, 3, 3.2)), box(0, 0, 4, 4, -0.1, 0)]).groundAt(0, 0), 0);
});

test('a slope in a part scaled unevenly counts as it lies: you land on a ramp, not on a bank', () => {
  const slope = (x, rise, tall) => {   // a sheet that rises `rise` a metre along x, in a part stretched `tall` times upward
    const m = sheet(1, 4), p = m.geometry.attributes.position;
    for (let i = 0; i < p.count; i++) p.setY(i, rise * p.getX(i));
    m.scale.y = tall; m.position.x = x;
    return m;
  };
  const s = setup([sheet(0), slope(0, 5, 0.1), slope(10, 0.5, 10)]);
  near(s.groundAt(0, 0), 1, 'a steep sheet flattened to 1 in 2');
  near(s.groundAt(10, 0), 0, 'a gentle sheet stretched to 5 in 1');
});

test('a slab floor with a cellar under it gives the cellar, not the underside of the slab', () => {
  const s = setup([box(0, 0, 8, 8, -0.3, 0), box(0, 0, 8, 8, -2.9, -2.7)]);
  near(s.groundAt(0, 0), -2.7);
});

test('headroom: on a landing you stand on it, not in the ground under it', () => {
  near(setup([sheet(0), box(0, 0, 2, 2, 0.1, 0.4)]).groundAt(0, 0), 0.4);
});

test('covered by something low, under a roof: you stay down there, never up on the roof', () => {
  // a bush by the wall only covers the ground; the next thing that faces up is the roof
  const roof = box(0, 0, 6, 6, 3, 3.2);
  near(setup([sheet(0), bush(), roof]).groundAt(0.1, 0), 0, 'in the bush');
  near(setup([sheet(0), sheet(0.15), bush(), roof]).groundAt(0.1, 0), 0.15, 'on the mulch, not in the ground under it');
  near(setup([sheet(0), merged(bush(), roof)]).groundAt(0.1, 0), 0, 'the bush and the roof in one mesh');
  const lid = mat({transparent: true, opacity: 0.4}), tank = box(0, 0, 2, 2, 0.3, 1.2, [mat(), mat(), lid, mat(), mat(), mat()]);   // solid but for its glass lid
  near(setup([sheet(0), tank, roof]).groundAt(0, 0), 0, 'under a tank whose lid holds nobody: not the roof, that is another thing');
});

test('headroom that is a little short: up onto the deck that takes it', () => {
  near(setup([sheet(0), box(0, 0, 4, 4, 1.8, 2.1)]).groundAt(0, 0), 2.1);
  near(setup([sheet(0), sheet(0.9), box(0, 0, 4, 4, 2.5, 2.8)]).groundAt(0, 0), 2.8, 'one step at a time');
  near(setup([sheet(0), ceiling(1.8, 4), sheet(2.2, 4)]).groundAt(0, 0), 2.2, 'a vault: its ceiling and the paving over it are two meshes');
  near(setup([sheet(0), box(0, 0, 4, 4, 2, 2.3)]).groundAt(0, 0), 0, 'and not when there is headroom under it');
});

test('no headroom anywhere: the lowest (a conifer whose skirt hangs half a metre off the ground)', () => {
  const tree = new THREE.Mesh(new THREE.ConeGeometry(1, 6, 24), mat());   // its sides are too steep to stand on
  tree.position.y = 3.5;
  near(setup([sheet(0), tree]).groundAt(0.3, 0), 0);
});

test('what is hidden, glass, or on a layer the camera does not show is not ground', () => {
  const hidden = new THREE.Group(), other = box(0, 0, 2, 2, 0.8, 1), pane = box(0, 0, 2, 2, 2.4, 2.5, mat({transparent: true, opacity: 0.3}));
  hidden.visible = false;
  hidden.add(box(0, 0, 2, 2, 0.5, 0.6));                      // visible itself, inside a group that isn't
  other.layers.set(3);
  const s = setup([sheet(0), hidden, other, pane]);
  near(s.groundAt(0, 0), 0);
  s.camera.layers.enable(3);
  near(s.groundAt(0, 0), 1, 'the other design, once it is on show');
});

test('a multi-material mesh: the face that was hit says whether it is glass', () => {
  const glass = mat({transparent: true, opacity: 0.2}), solid = mat();
  near(setup([sheet(-1), box(0, 0, 2, 2, 0, 0.5, [glass, solid, solid, solid, solid, solid])]).groundAt(0, 0), 0.5, 'one glass side, a solid top');
  near(setup([sheet(-1), box(0, 0, 2, 2, 0, 0.5, [solid, solid, glass, glass, solid, solid])]).groundAt(0, 0), -1, 'a glass top');
});

test('a place on a storey: the surface nearest that floor, even walkable glass if the site says so', () => {
  const deck = box(0, 0, 4, 4, 3, 3.1), porch = box(0, 0, 4, 4, 0, 0.5), skylight = box(0, 0, 1, 1, 3.05, 3.12, mat({transparent: true, opacity: 0.4}));
  const data = {floors: {second: 3.1}, places: [{id: 'deck', level: 'second'}, {id: 'porch'}]};
  const s = setup([sheet(0), porch, deck], {data});
  near(s.groundAt(0, 0), 0.5, 'nothing said: the lowest');
  near(s.groundAt(0, 0, 3.1), 3.1, 'near the second floor');
  s.go({x: 0, y: 0, floor: null, eye: 1.6, look: null, id: 'deck'});
  near(s.controls.walk.started.floor, 3.1);
  s.go({x: 0, y: 0, floor: null, eye: 1.6, look: null, id: 'porch'});
  near(s.controls.walk.started.floor, 0.5);
  const withGlass = setup([sheet(0), skylight, porch], {data, solid: (h, storey) => !h.object.material.transparent || storey != null});
  near(withGlass.groundAt(0, 0, 3.1), 3.12);
  near(withGlass.groundAt(0, 0), 0.5);
});

test('a place on a storey, under something low: still that floor, not the roof overhead or the yard below', () => {
  const deck = box(0, 0, 6, 6, 3, 3.1), beam = box(0, 0, 6, 1, 4.2, 4.5), roof = box(0, 0, 6, 6, 6, 6.2), table = () => box(1, 0, 1, 1, 3.8, 3.9);
  const s = setup([sheet(0), deck, beam, roof, table()]);
  near(s.groundAt(0, 0, 3.1), 3.1, 'under the beam');
  near(s.groundAt(1, 0, 3.1), 3.1, 'under the beam and a table: the nearer of two that are too low');
  near(s.groundAt(0, 2, 3.1), 3.1, 'beside it');
  near(s.groundAt(9, 0, 3.1), 0, 'off the edge of the deck');
  near(setup([sheet(0), box(0, 0, 6, 6, 3, 3.1), table()]).groundAt(1, 0, 3.1), 3.9, 'a table with nothing over it: on it, as on anything low');
});

test('ground the model does not hold (a height grid) counts like any other floor', () => {
  const s = setup([box(0, 0, 2, 2, 3, 3.2)], {ground: (x, z, top) => (x > 20 || top < 0 ? null : -1 + x / 10)});
  near(s.groundAt(0, 0), -1, 'under the roof');
  near(s.groundAt(5, 0), -0.5);
  assert.equal(s.groundAt(25, 0), null, 'off the edge of the grid');
  near(setup([box(0, 0, 2, 2, -1, -0.2)], {ground: () => 0}).groundAt(0, 0), 0, 'a footing just under the ground');
});

test('one mesh, a list, or a function giving either', () => {
  const m = sheet(2);
  m.updateMatrixWorld(true);
  for (const root of [m, [m], () => m, () => [m]]) near(setup([], {root}).groundAt(0, 0), 2);
  assert.equal(setup([], {root: () => null}).groundAt(0, 0), null, 'not loaded yet');
});

// The map's up is a direction on the ground. Put someone somewhere and ask where they are: the two must agree.
for (const [name, up] of [['+Y of a Z-up model (the usual)', [0, -1]], ['+X', [1, 0]], ['-X', [-1, 0]], ['-Y', [0, 1]]]) {
  test(`map up = ${name}: you land where you tapped, facing what you were told to`, () => {
    const s = setup([sheet(0.25)], {up});
    for (const [x, y, lx, ly] of [[0, 0, 0, 5], [3, -4, 6, -4], [-7, 2, -7, -9], [1, 1, -2, 4]]) {
      s.go({x, y, floor: null, eye: 1.6, look: [lx, ly]});
      const p = s.pose();
      near(p.x, x); near(p.y, y);
      near(((p.heading - Math.atan2(lx - x, ly - y) * 180 / Math.PI + 540) % 360) - 180, 0, 'heading');
      near(s.camera.position.y, 1.85);
      near(s.controls.walk.started.floor, 0.25);
    }
  });
}

test('the axes by hand: a tap 2 right and 3 up', () => {
  const eye = up => { const s = setup([sheet(0)], {up}); s.go({x: 2, y: 3, floor: 1, eye: 1.6, look: null}); return s.controls.walk.started.eye.map(v => +v.toFixed(3)); };
  assert.deepEqual(eye(undefined), [2, 2.6, -3]);
  assert.deepEqual(eye([1, 0]), [3, 2.6, 2]);
  assert.deepEqual(eye([-1, 0]), [-3, 2.6, -2]);
});

test('pose says which floor you stand on, and null when you are not on foot', () => {
  const s = setup([sheet(0)]);
  assert.equal(s.pose().floor, null);
  Object.assign(s.controls.walk, {on: true, probe: () => ({floorY: 3.05})});
  near(s.pose().floor, 3.05);
});

test('looking straight down, the marker points to the top of the screen', () => {
  const s = setup([sheet(0)]);
  for (const turn of [0, 40, 200]) {
    s.camera.rotation.set(-Math.PI / 2, -turn * Math.PI / 180, 0, 'YXZ');
    s.camera.updateMatrixWorld();
    near(((s.pose().heading - turn + 540) % 360) - 180, 0, `turned ${turn}`);
  }
});

test('go: the map\'s own floor is used as it is; no look faces up the map; before runs first', () => {
  const seen = [];
  const s = setup([sheet(0)], {before: spot => seen.push([spot.id, s.controls.walk.started])});
  s.go({x: 1, y: 1, floor: 2.75, eye: 1.5, look: [1, 1], id: 'study'});
  near(s.controls.walk.started.floor, 2.75);
  near(s.controls.walk.started.eye[1], 4.25);
  near(s.controls.walk.started.target[2], -2);
  assert.deepEqual(seen, [['study', null]]);
});

test('a room with a fridge or a chimney where you tapped: a metre beside it, in the same room, with your back to it', () => {
  const spot = {floor: 3, look: [5, 0], x: 1.5, y: 0, poly: [[-2, -2], [2, -2], [2, 2], [-2, 2]]};
  for (const [what, top] of [['fridge', 4.75], ['chimney', 9]]) {
    const at = tap(setup([box(0, 0, 9, 9, 2.8, 3), box(1.5, 0, 0.8, 0.8, 3.01, top)]), spot);
    near(at.floor, 3, what); near(at.x, 1.5); near(at.y, 1);   // you'd look east first, but there the room ends
    near(at.look[1], 2);
  }
  const cabinet = tap(setup([box(0, 0, 9, 9, 2.8, 3), box(1.5, 0, 0.8, 0.8, 4.45, 5.2)]), spot);
  near(cabinet.y, 1, 'a cabinet on the wall, right where your eyes are');
  const open = tap(setup([box(0, 0, 9, 9, 2.8, 3), box(1.5, 0, 0.8, 0.8, 3.01, 4.75)]), {...spot, poly: null});
  near(open.x, 2.5, 'no outline: the side you look at');
});

test('a cellar 1.75 m high: beside the furnace there too', () => {
  const spot = {floor: 0, look: [5, 0], x: 1.5, y: 0, poly: [[-2, -2], [2, -2], [2, 2], [-2, 2]]}, cellar = () => [box(0, 0, 9, 9, -0.2, 0), box(0, 0, 9, 9, 1.75, 2)];
  for (const m of [one, mat]) {
    const at = tap(setup([...cellar(), box(1.5, 0, 0.8, 0.8, 0.01, 1.7, m())]), spot);
    near(at.floor, 0); near(at.y, 1);
    const between = tap(setup([...cellar(), box(1.5, 0, 0.8, 0.8, 0.01, 1.7, m()), box(1.5, -1, 0.8, 0.8, 0.01, 1.72, m())]), spot);
    assert.ok(Math.abs(between.x - 1.5) > 0.4 || between.y < 0.6, `not in the water heater next to it: ${between.x}, ${between.y}`);
  }
});

test('a furnace that ends right at your eyes, or a hand under them: beside it', () => {
  const spot = {floor: 0, look: [5, 0], x: 1.5, y: 0, poly: [[-2, -2], [2, -2], [2, 2], [-2, 2]]};
  for (const top of [1.6, 1.55]) near(tap(setup([box(0, 0, 9, 9, -0.2, 0), box(1.5, 0, 0.8, 0.8, 0.01, top)]), spot).y, 1, `${top} m`);
  near(tap(setup([box(0, 0, 9, 9, -0.2, 0), box(1.5, 0, 0.8, 0.8, 0.01, 1.3)]), spot).y, 0, 'a counter: you look out over it');
});

test('beside the fridge: not with your head in a cabinet, nor up on the counter; a rug is no obstacle', () => {
  const spot = {floor: 0, look: [5, 0], x: 1.5, y: 0, poly: [[-2, -2], [2, -2], [2, 2], [-2, 2]]};
  const beside = (a, b, m) => tap(setup([box(0, 0, 9, 9, -0.2, 0), box(1.5, 0, 0.8, 0.8, 0.01, 1.75), box(1.5, -1, 0.8, 0.8, a, b, m)]), spot);   // the second one stands where you'd go first
  for (const m of [one, mat]) {
    for (const [what, a, b] of [['a wall cabinet', 1.3, 2.1], ['a shelf at your eyes', 1.45, 1.8], ['a beam a hand over them', 1.65, 1.9], ['a counter', 0, 0.9], ['another fridge', 0.01, 1.75]]) {
      const at = beside(a, b, m());
      near(at.floor, 0, what);
      assert.ok(Math.abs(at.x - 1.5) > 0.4 || Math.abs(at.y - 1) > 0.4, `${what}: ${at.x}, ${at.y}`);
    }
    for (const [what, a, b] of [['a rug', 0, 0.015], ['a hearth', 0, 0.05], ['a lamp', 1.9, 2.2]]) {
      const at = beside(a, b, m());
      near(at.x, 1.5, what); near(at.y, 1, what);
    }
  }
});

test('a block exactly as tall as the headroom you need: beside it, not in it', () => {
  for (const m of [one, mat]) near(Math.hypot(...['x', 'y'].map(k => tap(setup([sheet(0), box(0, 0, 0.8, 0.8, -0.1, 1.9, m())]), {x: 0, y: 0})[k])), 1);
});

test('a shed on the plan is an outline too: beside it, not kept inside it and so up on its roof', () => {
  const at = tap(setup([sheet(0), box(0, 0, 1.6, 1.6, -0.1, 2.5)]), {x: 0, y: 0, look: [5, 0], poly: [[-0.8, -0.8], [0.8, -0.8], [0.8, 0.8], [-0.8, 0.8]]});
  near(at.floor, 0); near(at.x, 1);
});

test('a room, and nothing at your eyes: right where you tapped', () => {
  const spot = {floor: 0, look: [5, 0], x: 0, y: 0, poly: [[-2, -2], [2, -2], [2, 2], [-2, 2]]};
  for (const [what, ...things] of [['a table', box(0, 0, 2, 1, 0.7, 0.75)], ['a bed', box(0, 0, 2, 2, 0.02, 0.6)], ['a lamp', box(0, 0, 0.5, 0.5, 2, 2.3)],
    ['a deck and a roof in one mesh', merged(box(0, 0, 4, 4, -0.3, -0.1), box(0, 0, 5, 5, 2.6, 2.8))]]) {
    const at = tap(setup([sheet(0), ...things]), spot);
    assert.deepEqual([at.x, at.y, at.floor].map(v => v + 0), [0, 0, 0], what);
  }
});

test('a fridge and no space beside it: where you tapped after all', () => {
  const room = (r, back = r) => [[-r, -r], [r, -r], [r, back], [-r, back]], floor = () => box(0, 0, 9, 9, 0.8, 1), fridge = () => box(0, 0, 0.7, 0.7, 1.01, 3);
  const toy = new THREE.Mesh(new THREE.ConeGeometry(0.1, 0.28, 16), mat());
  toy.position.set(0, 1.14, -1);
  for (const [what, poly, ...things] of [['the closet ends there', room(0.6), floor()], ['a metre down is not beside it', room(2), sheet(0), box(0, 0, 1, 1, 0.8, 1)],
    ['nor up on the counters around it', room(2), floor(), box(0, 0, 9, 9, 1, 1.6)], ['nor on the point of a toy, the only place in the closet', room(0.4, 1.4), floor(), toy]]) {
    const at = tap(setup([...things, fridge()]), {floor: 1, x: 0, y: 0, poly});
    near(Math.hypot(at.x, at.y), 0, what); near(at.floor, 1, what);
  }
  near(tap(setup([floor(), fridge()]), {floor: 1, x: 0, y: 0, poly: room(0.4, 1.4)}).y, 1, 'the toy tidied away');
});

test('before runs before the ground is looked for: a storey you had hidden is back', () => {
  for (const ground of [[sheet(0)], []]) for (const hide of [o => { o.visible = false; }, o => o.layers.set(3)]) {   // `ground` or not: it may be all there is
    const upper = box(0, 0, 4, 4, 0.4, 0.6);
    hide(upper);
    const s = setup([...ground, upper], {before() { upper.visible = true; upper.layers.set(0); }});
    s.go({x: 0, y: 0, floor: null, eye: 1.6, look: null});
    near(s.controls.walk.started?.floor, 0.6);
  }
});

test('nothing there: says so, stays put, and the page is left as it is', () => {
  let ran = 0;
  const s = setup([box(0, 0, 1, 1, 0, 1)], {before() { ran++; }});
  s.go({x: 50, y: 50, floor: null, eye: 1.6, look: null});
  assert.equal(s.controls.walk.started, null);
  assert.deepEqual(s.said, ['No ground to stand on there']);
  assert.equal(ran, 0, 'an open card, a tour or a plan cut stays');
  s.go({x: 0, y: 0, floor: null, eye: 1.6, look: null});
  assert.equal(ran, 1);
});

test('walkable glass, and a height grid, are something there: before runs', () => {
  let ran = 0;
  const pane = box(0, 0, 4, 4, 2.9, 3, mat({transparent: true, opacity: 0.3})), before = () => { ran++; };
  const data = {floors: {upper: 3}, places: [{id: 'deck', level: 'upper'}]};
  setup([pane], {before, data, solid: (hit, storey) => storey != null}).go({x: 0, y: 0, floor: null, eye: 1.6, look: null, id: 'deck'});
  assert.equal(ran, 1);
  setup([], {before, ground: () => 0.4}).go({x: 0, y: 0, floor: null, eye: 1.6, look: null});
  assert.equal(ran, 2);
});
