// node --test tools/check_compass.mjs
// The bearing behind the north indicator (site/compass/compass.js facing: pure, no DOM), against
// bearings worked out by hand. The dial itself, in a browser: tools/check_photos.py.
import test from 'node:test';
import assert from 'node:assert/strict';
import {facing, point} from '../site/compass/compass.js';
import {PerspectiveCamera} from '../site/vendor/three.module.js';

// stand at a model point (X, Y, Z) and look at another; three is (X, Z, -Y)
const look = (eye, at) => { const c = new PerspectiveCamera(); c.position.set(eye[0], eye[2], -eye[1]); c.lookAt(at[0], at[2], -at[1]); return c; };
const near = (got, want) => assert.ok(Math.abs((got - want + 540) % 360 - 180) < 0.01, `${got} is not ${want}`);

test('+Y true north: the model axes are the four points', () => {
  for (const [to, want] of [[[0, 9, 0], 0], [[9, 0, 0], 90], [[0, -9, 0], 180], [[-9, 0, 0], 270], [[9, 9, 0], 45]]) near(facing(look([0, 0, 0], to)), want);
});

test('a house turned from north: +Y at 300, so +X is 90 clockwise of it, at 30', () => {
  near(facing(look([0, 0, 2], [0, 9, 0]), 300), 300);
  near(facing(look([0, 0, 2], [9, 0, 0]), 300), 30);
  near(facing(look([5, 5, 9], [5, -5, 0]), 300), 120);
});

test('straight down and straight up: the top of the screen stands in for forward', () => {
  for (const turn of [0, 30, 135, 250]) {
    const c = new PerspectiveCamera();
    c.rotation.order = 'YXZ';
    c.rotation.y = -turn * Math.PI / 180;       // face `turn` clockwise of +Y, then tip over
    for (const tip of [-90, -85, -60, 0, 60, 85, 90]) { c.rotation.x = tip * Math.PI / 180; near(facing(c, 300), (300 + turn) % 360); }
  }
});

test('the names of the points', () => {
  assert.deepEqual([0, 11, 12, 294, 349, 359.9, -90].map(point), ['N', 'N', 'NNE', 'WNW', 'N', 'N', 'W']);
});
