// node --test tools/check_map_walk.mjs
// From a tap on the mini map to standing there (site/map-walk/map-walk.js), on small scenes built
// here, so each rule has a case that fails without it. In a browser: tools/check_minimap.py.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from '../site/vendor/three.module.js';
import {mapWalk} from '../site/map-walk/map-walk.js';

const near = (got, want, what = '') => assert.ok(got != null && Math.abs(got - want) < 1e-6, `${what} ${got} is not ${want}`);
const mat = o => new THREE.MeshBasicMaterial({side: THREE.DoubleSide, ...o});   // most exported models are double-sided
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
  near(setup([sheet(0), box(0, 0, 3, 3, 0, 2.5)]).groundAt(0.4, 0), 2.5, 'a shed flush with flat ground');
  const chimney = box(0, 0, 1, 1, 0.02, 3); chimney.add(box(0, 0, 0.4, 0.4, 1.9, 2.2)); chimney.updateMatrixWorld(true);
  near(setup([sheet(0), chimney]).groundAt(0.4, 0), 3, 'its shoulder');
  near(setup([sheet(0), merged(box(0, 0, 2, 2, 0.02, 3), box(0, 0, 4, 4, 6, 6.2))]).groundAt(0, 0), 3, 'on the shed, not on the canopy that is part of the same mesh');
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
  // a clipped bush by the wall: too steep to stand on, so it only covers the ground; the next thing that faces up is the roof
  const bush = () => { const m = new THREE.Mesh(new THREE.ConeGeometry(0.4, 1.2, 16), mat()); m.position.y = 0.7; return m; }, roof = box(0, 0, 6, 6, 3, 3.2);
  near(setup([sheet(0), bush(), roof]).groundAt(0.1, 0), 0, 'in the bush');
  near(setup([sheet(0), sheet(0.15), bush(), roof]).groundAt(0.1, 0), 0.15, 'on the mulch, not in the ground under it');
  near(setup([sheet(0), merged(bush(), roof)]).groundAt(0.1, 0), 0, 'the bush and the roof in one mesh');
  const lid = mat({transparent: true, opacity: 0.4}), tank = box(0, 0, 2, 2, 0.3, 1.2, [mat(), mat(), lid, mat(), mat(), mat()]);   // solid but for its glass lid
  near(setup([sheet(0), tank, roof]).groundAt(0, 0), 0, 'under a tank whose lid holds nobody: not the roof, that is another thing');
});

test('headroom that is a little short: up onto the deck that takes it', () => {
  near(setup([sheet(0), box(0, 0, 4, 4, 1.8, 2.1)]).groundAt(0, 0), 2.1);
  near(setup([sheet(0), sheet(0.9), box(0, 0, 4, 4, 2.5, 2.8)]).groundAt(0, 0), 2.8, 'one step at a time');
  const ceiling = new THREE.Mesh(new THREE.PlaneGeometry(4, 4).rotateX(Math.PI / 2), mat());
  ceiling.position.y = 1.8;
  near(setup([sheet(0), ceiling, sheet(2.2, 4)]).groundAt(0, 0), 2.2, 'a vault: its ceiling and the paving over it are two meshes');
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

test('before runs before the ground is looked for: a storey you had hidden is back', () => {
  const upper = box(0, 0, 4, 4, 0.4, 0.6);
  upper.visible = false;
  const s = setup([sheet(0), upper], {before() { upper.visible = true; }});
  s.go({x: 0, y: 0, floor: null, eye: 1.6, look: null});
  near(s.controls.walk.started.floor, 0.6);
});

test('nothing to stand on: says so and stays put', () => {
  const s = setup([box(0, 0, 1, 1, 0, 1)]);
  s.go({x: 50, y: 50, floor: null, eye: 1.6, look: null});
  assert.equal(s.controls.walk.started, null);
  assert.deepEqual(s.said, ['No ground to stand on there']);
});
