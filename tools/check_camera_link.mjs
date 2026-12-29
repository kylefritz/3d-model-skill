// node --test tools/check_camera_link.mjs
// The camera in the link (site/camera-link/): what it writes, that it reads its own links and the older
// ones, that a plain link moves nothing, and when it says the camera came to rest. Real three.js, no page;
// the controls are a stand-in that records what was asked of them (tools/check_links.py uses the real ones).
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from '../site/vendor/three.module.js';
import {cameraLink, linkWriter} from '../site/camera-link/camera-link.js';

const near = (a, b, what = '', by = 0.0051) => assert.ok(a != null && Math.abs(a - b) <= by, `${what}: ${a} is not ${b}`);
const nearAll = (a, b, what, by) => { assert.equal(a.length, b.length, what); a.forEach((v, i) => near(v, b[i], `${what} [${i}]`, by)); };
const query = o => new URLSearchParams(typeof o === 'string' ? o : Object.entries(o).filter(([, v]) => v != null));

function setup(options = {}) {
  const camera = new THREE.PerspectiveCamera(50, 1.5), orbit = {target: new THREE.Vector3()}, asked = [];
  let lens = {}, floorY = null, lift = 0, flying = false;
  const look = (eye, target) => { camera.position.fromArray(eye); camera.lookAt(...target); camera.updateMatrixWorld(); };
  const controls = {
    walk: {on: false, probe: () => ({floorY, lift}), start(at) {
      asked.push(['walk', at]); this.on = true; floorY = at.floor; lift = at.lift ?? 0;
      look(at.eye, at.target); camera.position.y = floorY + 1.6 + lift; camera.updateMatrixWorld();
    }},
    flyTo(eye, target, how) { asked.push(['fly', {eye, target}, how]); controls.walk.on = false; look(eye, target); orbit.target.fromArray(target); },
    fov: {params: () => ({...lens}), read(q) { lens = q.get('lens') ? {lens: q.get('lens'), ...(q.has('fov') && {fov: Number(q.get('fov'))})} : {}; }},
    moving: () => flying,
  };
  const link = cameraLink({camera, orbit, controls, ...options});
  return {link, camera, orbit, controls, asked, look, fly: on => { flying = on; }, setLens: l => { lens = l; }, setFloor: (y, raised = 0) => { floorY = y; lift = raised; }};
}
// stand somewhere on foot, as the controls would
function onFoot(s, x, z, floor, heading, pitch, lift = 0) {
  const h = heading * Math.PI / 180, p = pitch * Math.PI / 180, eye = [x, floor + 1.6 + lift, z];
  s.controls.walk.on = true; s.setFloor(floor, lift);
  s.look(eye, [eye[0] + Math.sin(h) * Math.cos(p), eye[1] + Math.sin(p), eye[2] - Math.cos(h) * Math.cos(p)]);
}
const headingOf = ({eye: e, target: t}) => (Math.atan2(t[0] - e[0], e[2] - t[2]) * 180 / Math.PI + 360) % 360;
const pitchOf = ({eye: e, target: t}) => Math.atan2(t[1] - e[1], Math.hypot(t[0] - e[0], t[2] - e[2])) * 180 / Math.PI;

test('looking around: eye and target, to the centimetre, in the scene frame or the model frame', () => {
  for (const zUp of [false, true]) {
    const s = setup({zUp});
    s.camera.position.set(12.3456, 4.5, -7.001); s.orbit.target.set(1, -0.001, 2.25);
    const p = s.link.params();
    assert.equal(p.cam, zUp ? '12.35,7,4.5,1,-2.25,0' : '12.35,4.5,-7,1,0,2.25', 'no trailing zeros, no -0');
    assert.deepEqual([p.walk, p.lens, p.fov], [null, null, null], 'null: not in the link');
    const at = s.link.read(query(p));
    nearAll(at.eye, [12.3456, 4.5, -7.001], 'eye'); nearAll(at.target, [1, 0, 2.25], 'target');
    assert.equal(at.floor, null, 'not on foot');
  }
});

test('on foot: the eye, the way you face and the floor come back, whichever way you look', () => {
  for (const zUp of [false, true]) for (const [heading, pitch] of [[0, 0], [90, 0], [180, -20], [270, 35], [359.98, 0], [33.3, -80]]) {
    const s = setup({zUp});
    onFoot(s, 3.21, -4.56, -2.6, heading, pitch);
    const p = s.link.params(), n = p.cam.split(',').map(Number);
    assert.equal(p.walk, -2.6);
    for (const v of p.cam.split(',')) assert.match(v, /^-?\d+(\.\d{1,2})?$/, 'short enough to read out');
    nearAll(n.slice(0, 3), zUp ? [3.21, 4.56, -1] : [3.21, -1, -4.56], 'eye');
    near((n[3] - heading + 540) % 360, 180, 'heading', 0.06); assert.ok(n[3] >= 0 && n[3] < 360, `heading ${n[3]}`);
    near(n[4], pitch, 'pitch', 0.06);
    const at = s.link.read(query(p));
    nearAll(at.eye, [3.21, -1, -4.56], 'eye again');
    near((headingOf(at) - heading + 540) % 360, 180, 'heading again', 0.06); near(pitchOf(at), pitch, 'pitch again', 0.06);
    assert.equal(at.floor, -2.6);
  }
});

test('on foot before the floor is known: the floor is an eye height down', () => {
  const s = setup();
  onFoot(s, 0, 0, 0.5, 0, 0); s.setFloor(null);
  assert.equal(s.link.params().walk, 0.5);
});

test('raised with E, or crouched with Q: a link comes back at that height, still on foot', () => {
  for (const zUp of [false, true]) for (const lift of [2.35, -0.8]) {
    const s = setup({zUp});
    onFoot(s, 3.21, -4.56, 0.5, 90, -10, lift);
    const p = s.link.params(), there = setup({zUp}), at = there.link.open(query(p));
    assert.equal(p.walk, 0.5, 'the floor under you, not the height you rose to');
    near(at.lift, lift, 'how far'); assert.equal(there.asked[0][0], 'walk');
    near(there.camera.position.y, 0.5 + 1.6 + lift, 'the eye');
    assert.deepEqual(there.link.params(), p, 'and the next link is the same');
  }
});

test('standing is standing: rounding is no height, and neither is an eye still on its way up the stairs', () => {
  for (const floor of [0.0049, 0.005, 0.0151, -2.6049]) {
    const s = setup();
    onFoot(s, 0, 0, floor, 0, 0);
    assert.equal(s.link.read(query(s.link.params())).lift, 0, `on a floor at ${floor}`);
  }
  const s = setup();
  onFoot(s, 0, 0, 1, 0, 0); s.camera.position.y -= 0.3;   // the floor is a step up already, the eye follows
  assert.equal(s.link.params().cam, '0,2.6,0,0,0', 'the height the eye is going to');
  for (const q of ['walk=1,2,5,0,0', 'cam=0,2.1,0,0,0&walk=yes']) assert.equal(s.link.read(query(q)).lift, 0, q);
});

test('the model frame by hand: Z up, heading clockwise from +Y', () => {
  const s = setup({zUp: true}), at = s.link.read(query('cam=2,5,4.6,90,0&walk=3'));
  nearAll(at.eye, [2, 4.6, -5], 'eye: scene (x, z, -y)');
  assert.ok(at.target[0] > 4.9 && Math.abs(at.target[2] + 5) < 1e-6, 'heading 90 faces +X');
  const north = s.link.read(query('cam=2,5,4.6,0,0&walk=3'));
  assert.ok(north.target[2] < -7.9, 'heading 0 faces +Y');
});

test('open: a link made on foot starts walking there, another one goes there at once', () => {
  const s = setup();
  const foot = s.link.open(query('cam=1,3.6,2,90,0&walk=2'));
  assert.equal(s.asked[0][0], 'walk'); assert.equal(s.asked[0][1], foot); assert.equal(foot.floor, 2);
  s.link.open(query('cam=9,8,7,1,2,3'));
  assert.deepEqual(s.asked[1], ['fly', {eye: [9, 8, 7], target: [1, 2, 3]}, {instant: true}]);
  assert.equal(s.asked.length, 2);
});

test('a plain link moves nothing and never starts on foot', () => {
  for (const q of ['', 'view=street', 'walk=0', 'walk=', 'cam=', 'lens=eye']) {
    const s = setup();
    assert.equal(s.link.open(query(q)), null, q);
    assert.deepEqual(s.asked, [], q);
  }
});

test('a cam that is not a place is left to the site', () => {
  for (const cam of ['A1B2C3D4E5F6', '112233445566', 'front-door', '1,2,3', '1,2,3,4', '1,2,3,4,5,6,7', '1,2,,4,5,6', '1,2,3,4,5,x', '1,2,3,4,5,Infinity', ' , , , , , '])
    assert.equal(setup().link.read(query({cam})), null, cam);
});

test('the view angle: written when it is not the view\'s own, read back before anything else', () => {
  const s = setup();
  s.setLens({lens: 'custom', fov: 70});
  assert.deepEqual([s.link.params().lens, s.link.params().fov], ['custom', 70]);
  s.link.open(query('lens=eye'));
  assert.deepEqual([s.link.params().lens, s.link.params().fov], ['eye', null]);
  s.link.open(query(''));
  assert.equal(s.link.params().lens, null, 'a link without one goes back to the view\'s own');
});

test('older links: six numbers to one, two or three decimals, under the name the site used', () => {
  nearAll(setup().link.read(query('cam=1.234,2.5,3,4.1,5,6')).target, [4.1, 5, 6], 'three decimals');
  nearAll(setup({zUp: true}).link.read(query('cam=-12.3,40.1,8.0,0.5,2.0,1.5')).eye, [-12.3, 8, -40.1], 'model frame, one decimal');
  const s = setup({key: 'v', zUp: true});
  nearAll(s.link.read(query('v=1.00,2.00,3.00,4.00,5.00,6.00&cam=9,9,9,9,9,9')).eye, [1, 3, -2], 'v=');
  assert.equal(s.link.params().cam, undefined); assert.equal(s.link.params().v.split(',').length, 6);
});

test('older links on foot: walk=X,Y,floor,heading,pitch in the model frame, whole or in part', () => {
  const s = setup({zUp: true, groundAt: (x, y) => (x === 7 ? null : x + y)});
  const at = s.link.read(query('walk=4.50,-6.25,0.90,90.00,10.00'));
  nearAll(at.eye, [4.5, 2.5, 6.25], 'eye'); assert.equal(at.floor, 0.9);
  near(headingOf(at), 90, 'heading', 0.01); near(pitchOf(at), 10, 'pitch', 0.01);
  const bare = s.link.read(query('walk=1,2'));
  assert.equal(bare.floor, 3, 'no floor in the link: the ground there'); near(headingOf(bare), 180, 'and facing -Y', 0.01); near(pitchOf(bare), 0, 'level', 0.01);
  assert.equal(s.link.read(query('walk=1,2,0')).floor, 0, 'a floor at zero is a floor');
  assert.equal(s.link.read(query('walk=1,2,5,0,0&cam=1,1,1,2,2,2')).floor, 5, 'it says more than the cam beside it');
  assert.equal(s.link.read(query('walk=7,2')), null, 'no ground there: the view the page opened with');
  nearAll(s.link.read(query('walk=7,2&cam=1,1,1,2,2,2')).eye, [1, 1, -1], 'no ground there: the cam beside it', 0.0051);
  assert.equal(setup().link.read(query('walk=1,2')), null, 'nobody to ask for the ground');
});

test('walk= that is not a height, with a good cam: still on foot, on the floor an eye height down', () => {
  near(setup().link.read(query('cam=0,2.1,0,0,0&walk=yes')).floor, 0.5, 'floor');
  near(setup().link.read(query('cam=0,2.1,0,0,0&walk=')).floor, 0.5, 'floor');
});

test('coming to rest: once, 400 ms after you stop somewhere new, and never for where the page opened', () => {
  let rested = 0;
  const s = setup({onRest: () => rested++});
  let t = 0;
  const run = ms => { for (const end = t + ms; t < end; t += 16) s.link.tick(t); };
  s.camera.position.x = 1; run(2000);
  assert.equal(rested, 0, 'still loading: nobody opened a link yet');
  s.link.open(query('')); run(2000);
  assert.equal(rested, 0, 'the opening view is not news');
  s.camera.position.x = 5; run(300); assert.equal(rested, 0, 'not yet');
  s.camera.position.x = 6; run(300); assert.equal(rested, 0, 'it moved again');
  run(300); assert.equal(rested, 1, 'at rest');
  run(3000); assert.equal(rested, 1, 'once');
  s.camera.position.x = 8; s.fly(true); run(2000); assert.equal(rested, 1, 'not in the middle of a flight');
  s.fly(false); run(500); assert.equal(rested, 2);
  s.camera.position.x = 9; run(100); s.camera.position.x = 8; run(2000); assert.equal(rested, 2, 'back where it was');
  s.camera.position.x += 0.001; run(2000); assert.equal(rested, 2, 'less than the link can say');
});

test('still moving after a second: told each second on the way, and again where you stop', () => {
  let rested = 0;
  const s = setup({onRest: () => rested++});
  let t = 0;
  const run = ms => { for (const end = t + ms; t < end; t += 16) s.link.tick(t); };
  const glide = ms => { for (const end = t + ms; t < end; t += 16) { s.camera.position.x += 0.05; s.link.tick(t); } };
  s.link.open(query('')); run(5000);
  glide(900); assert.equal(rested, 0, 'a short move only has its end to tell');
  glide(200); assert.equal(rested, 1, 'a second on the way');
  glide(3000); assert.equal(rested, 4, 'and every second after');
  run(300); assert.equal(rested, 4); run(200); assert.equal(rested, 5, 'then where you stop, as soon as ever');
  run(5000); assert.equal(rested, 5, 'once');
  s.fly(true); glide(5000); assert.equal(rested, 5, 'never in the middle of a flight, however long it takes');
  s.fly(false); run(300); assert.equal(rested, 5, 'not as it lands either'); run(200); assert.equal(rested, 6, 'where it landed');
});

test('where a flight lands is told, also where you were before: a page that waits for it to land has something to write', () => {
  let rested = 0;
  const s = setup({onRest: () => rested++});
  let t = 0;
  const run = ms => { for (const end = t + ms; t < end; t += 16) s.link.tick(t); };
  s.link.open(query('')); s.camera.position.x = 5; run(1000); assert.equal(rested, 1);
  s.fly(true); run(600); s.fly(false); run(300); assert.equal(rested, 1, 'not as it lands');
  run(200); assert.equal(rested, 2, 'the next step has the same view: the address still named the last one');
  run(5000); assert.equal(rested, 2, 'once');
});

test('back to a view it has told, with the same new angle set again on the way: told, though nothing in it is new', () => {
  let rested = 0;
  const s = setup({onRest: () => rested++});
  let t = 0;
  const run = ms => { for (const end = t + ms; t < end; t += 16) s.link.tick(t); };
  s.link.open(query('')); s.camera.position.x = 5; s.setLens({lens: 'eye'}); run(1000); assert.equal(rested, 1);
  s.fly(true); s.setLens({}); s.camera.position.x = 9; run(600); s.fly(false); run(100); assert.equal(rested, 1, 'no time to rest at the other view');
  s.fly(true); s.camera.position.x = 5; run(300); s.setLens({lens: 'eye'}); run(300); s.fly(false); run(600);
  assert.equal(rested, 2, 'the page wrote the view as it took off, before the angle was set');
});

test('a link that says where it stands is told once: setting the opening view may have written over it', () => {
  for (const q of ['cam=1,2,3,4,5,6', 'cam=1,2,3,90,0&walk=0.4', 'walk=3,-4,0.4,90,0']) {
    let rested = 0;
    const s = setup({onRest: () => rested++});
    let t = 0;
    const run = ms => { for (const end = t + ms; t < end; t += 16) s.link.tick(t); };
    s.link.open(query(q));
    run(300); assert.equal(rested, 0, `${q}: not before it stands still`);
    run(2000); assert.equal(rested, 1, `${q}: once, without anyone moving`);
    s.link.open(query('')); run(2000); assert.equal(rested, 1, 'a plain link after it moves nothing and is not news');
  }
});

test('so is a link that names a view angle and no place; one with neither is not', () => {
  for (const [q, times] of [['view=street&lens=eye', 1], ['lens=custom&fov=70', 1], ['view=street', 0], ['view=street&fov=60', 0]]) {
    let rested = 0;
    const s = setup({onRest: () => rested++});
    s.link.open(query(q));
    for (let t = 0; t < 3000; t += 16) s.link.tick(t);
    assert.equal(rested, times, q);
  }
});

test('coming to rest counts what else the link says: the lens, on foot or not, where the orbit aims', () => {
  let rested = 0;
  const s = setup({onRest: () => rested++});
  let t = 0;
  const rest = () => { for (const end = t + 600; t < end; t += 16) s.link.tick(t); return rested; };
  s.link.open(query(''));
  s.setLens({lens: 'eye'}); assert.equal(rest(), 1);
  s.orbit.target.x = 3; assert.equal(rest(), 2);
  onFoot(s, 0, 0, 0, 0, 0); assert.equal(rest(), 3);
  onFoot(s, 0, 0, 0, 40, 0); assert.equal(rest(), 4, 'turned on the spot');
  s.link.open(query('cam=9,9,9,0,0,0')); assert.equal(rest(), 5, 'a later link (a comment\'s "Go there") is news');
});

// Safari's rule, as WebKit 27 enforces it: 100 calls to replaceState in any 10 seconds, then a SecurityError.
function safari(clock) {
  const calls = [], times = [], h = {state: null, written: [], refused: 0, most30: 0,
    replaceState(state, title, url) {
      while (calls.length && clock() - calls[0] >= 10000) calls.shift();
      if (calls.length >= 100) { h.refused++; throw new DOMException('Attempt to use history.replaceState() more than 100 times per 10 seconds', 'SecurityError'); }
      calls.push(clock()); h.written.push(url); times.push(clock());
      h.most30 = Math.max(h.most30, times.filter(t => clock() - t < 30000).length);
    }};
  return h;
}

test('writing the link: a slider dragged for half a minute stays under Safari\'s limit, and the last value lands', async t => {
  t.mock.timers.enable({apis: ['setTimeout']});
  let ms = 0;
  const clock = () => ms, h = safari(clock), write = linkWriter({history: h, clock});
  const step = by => { ms += by; t.mock.timers.tick(by); };
  write('?fov=0');
  assert.deepEqual(h.written, ['?fov=0'], 'the first one is written at once');
  for (let i = 1; i <= 1800; i++) { step(16); write(`?fov=${i}`); }      // 60 a second for 29 seconds
  step(1000);
  assert.equal(h.refused, 0, 'Safari never refused one');
  assert.equal(h.written.at(-1), '?fov=1800', 'the newest link is the one in the address');
  assert.ok(h.written.length <= 1 + Math.ceil(ms / 400) && h.written.length > 60, `${h.written.length} writes in ${ms / 1000} s`);
  assert.ok(h.most30 <= 80, `${h.most30} in the busiest 30 s: under an older Safari's 100 in 30 seconds too`);
  const before = h.written.length;
  step(5000);
  assert.equal(h.written.length, before, 'nothing more is written once the newest has landed');
});

test('writing the link: now() writes what is waiting, a function is asked late, and a refusal is not thrown', t => {
  t.mock.timers.enable({apis: ['setTimeout']});
  let ms = 0, shown = 'a';
  const clock = () => ms, h = safari(clock), write = linkWriter({history: h, clock});
  write(() => '?' + shown); write(() => '?' + shown);
  shown = 'b';
  assert.equal(write.now(), true);
  assert.deepEqual(h.written, ['?a', '?b'], 'the waiting one says what the page shows when it is written');
  assert.equal(write.now(), true, 'with nothing waiting it writes nothing');
  assert.equal(h.written.length, 2);
  const blunt = linkWriter({history: h, clock, every: 0});
  for (let i = 0; i < 150; i++) assert.doesNotThrow(() => blunt(`?n=${i}`));   // a site that asks for no gap is still safe
  assert.ok(h.refused > 0, 'Safari refused some of those');
  assert.equal(blunt.now(), true);
});
