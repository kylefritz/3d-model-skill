// node --test tools/check_minimap.mjs
// What a tap on the mini map means and which floor you stand on (site/minimap/minimap.js pickSpot and
// levelAt: pure, no DOM, no three.js),
// then the same rules against the example house's own map when site/controls.json has been built.
import test from 'node:test';
import assert from 'node:assert/strict';
import {existsSync, readFileSync} from 'node:fs';
import {pickSpot, levelAt, inside, centroid} from '../site/minimap/minimap.js';

const sq = (x, y, w, h) => [[x, y], [x + w, y], [x + w, y + h], [x, y + h]];
const data = {
  eye: 1.6, focus: [5, 5],
  sheets: [{id: 'main', level: 'main'}, {id: 'lower', level: 'lower'}, {id: 'grounds', level: null}],
  outline: sq(0, 0, 10, 10),
  rooms: [
    {id: 'kitchen', name: 'Kitchen', level: 'main', floor: 0.5, poly: sq(0, 0, 6, 4)},
    {id: 'den', name: 'Den', level: 'main', floor: 0, poly: sq(0, 5, 4, 4), variants: ['today']},
    {id: 'rec', name: 'Rec room', level: 'lower', floor: -2.5, poly: sq(0, 0, 6, 4)},
  ],
  places: [
    {id: 'terrace', name: 'Pond terrace', kind: 'terrace', floor: -2, poly: sq(20, 0, 12, 12)},
    {id: 'pond', name: 'Pond', kind: 'water', stand: 'beside', floor: null, poly: sq(24, 4, 4, 4)},
    {id: 'deck', name: 'Deck', kind: 'terrace', level: 'main', floor: 0.4, poly: sq(10, 0, 4, 4)},
    {id: 'gate', name: 'Gate', kind: 'point', at: [-20, -20], floor: null},
  ],
};
const [main, lower, grounds] = data.sheets;

test('a tap in a room stands there on its floor, inside the walls, facing the middle', () => {
  const s = pickSpot(data, main, 'today', 0.1, 0.1);
  assert.equal(s.id, 'kitchen');
  assert.equal(s.floor, 0.5);
  assert.equal(s.eye, 1.6);
  assert.ok(s.x >= 0.39 && s.y >= 0.39, 'pulled in from the corner');
  assert.deepEqual(s.look, centroid(data.rooms[0].poly));
});

test('the middle of a room looks along its long axis', () => {
  const s = pickSpot(data, main, 'today', 3, 2);
  assert.equal(s.id, 'kitchen');
  assert.ok(Math.abs(s.look[1] - 2) < 1e-6 && Math.abs(s.look[0] - s.x) > 1, 'looks along x');
  assert.ok(inside(data.rooms[0].poly, s.x, s.y));
});

test('the middle of an L-shaped room or deck: never in its notch, from either side', () => {
  const poly = [[0, 0], [9, 0], [9, 1.2], [3, 1.2], [3, 6], [0, 6]], [cx, cy] = centroid(poly);   // the middle is in the short wide leg, the long axis runs along the other
  const den = {...data, outline: null, rooms: [{id: 'ell', name: 'Ell', level: 'main', floor: 0, poly}], places: []}, deck = {...den, rooms: [], places: [{id: 'ell', name: 'Ell', floor: 0, poly}]};
  for (const d of [den, deck]) for (const from of [null, [-20, cy], [20, cy]]) {
    const s = pickSpot(d, main, null, cx, cy, from);
    assert.equal(s.id, 'ell');
    assert.ok(inside(poly, s.x, s.y), `from ${from}: ${s.x.toFixed(2)}, ${s.y.toFixed(2)}`);
    assert.ok(Math.abs(s.look[0] - s.x) > 1, 'still looks along it');
  }
});

test('a tap in a gap snaps to the nearest room, or misses', () => {
  assert.equal(pickSpot(data, main, 'today', 2, 4.5).id, 'kitchen');
  assert.deepEqual(pickSpot(data, main, 'today', 9, 9), {miss: 'no-room'});
});

test('rooms follow the sheet level and the variant', () => {
  assert.equal(pickSpot(data, lower, 'today', 3, 1).id, 'rec');
  assert.equal(pickSpot(data, main, 'today', 2, 7).id, 'den');
  assert.deepEqual(pickSpot(data, main, '2020', 2, 7.5), {miss: 'no-room'});
});

test('the house on a sheet without a level opens the first floor plan', () => {
  assert.deepEqual(pickSpot(data, grounds, 'today', 5, 5), {sheet: 'main'});
});

test('water is stood beside, on the terrace under that spot', () => {
  const s = pickSpot(data, grounds, 'today', 24.5, 6);
  assert.equal(s.id, 'pond');
  assert.ok(!inside(data.places[1].poly, s.x, s.y), 'not in the water');
  assert.equal(s.floor, -2);
});

test('a spot brings the outline of what you stand on', () => {
  assert.equal(pickSpot(data, main, 'today', 1, 1).poly, data.rooms[0].poly);
  assert.equal(pickSpot(data, main, 'today', 11, 1).poly, data.places[2].poly);
  assert.equal(pickSpot(data, grounds, 'today', 24.5, 6).poly, data.places[0].poly, 'by the water: the terrace, not the pond');
  assert.equal(pickSpot({...data, places: [data.places[1]]}, grounds, 'today', 24.5, 6).poly, null, 'by the water, on open ground');
  for (const [x, y] of [[-19, -21], [50, 50]]) assert.equal(pickSpot(data, grounds, 'today', x, y).poly, null);
  // one id for two shapes: the one that is on show
  const wing = {id: 'wing', level: 'main', floor: 0, variants: ['2020'], poly: sq(0, 0, 9, 9)}, now = {...wing, variants: ['today'], poly: sq(0, 0, 9, 5)};
  assert.equal(pickSpot({...data, rooms: [wing, now]}, main, 'today', 1, 1).poly, now.poly);
});

test('a place with a level is only on that level', () => {
  const d = pickSpot(data, main, 'today', 11, 1);
  assert.equal(d.id, 'deck'); assert.equal(d.floor, 0.4);
  assert.equal(pickSpot(data, lower, 'today', 11, 1).kind, 'ground');
  assert.equal(pickSpot(data, grounds, 'today', 11, 1).kind, 'ground');
});

test('a named point, a place and open ground', () => {
  assert.equal(pickSpot(data, grounds, 'today', -19, -21).id, 'gate');
  const t = pickSpot(data, grounds, 'today', 21, 1);
  assert.equal(t.id, 'terrace'); assert.equal(t.floor, -2);
  const g = pickSpot(data, grounds, 'today', 50, 50);
  assert.equal(g.kind, 'ground'); assert.equal(g.floor, null); assert.deepEqual(g.look, [5, 5]);
});

test('the floor you stand on: the room around you, at the height of your feet', () => {
  const at = (x, y, floor, was, variant = 'today', d = data) => levelAt(d, variant, {x, y, floor}, was);
  assert.equal(at(3, 2, 0.5), 'main');    // the kitchen, with the rec room under it
  assert.equal(at(3, 2, -2.5), 'lower');
  assert.equal(at(3, 2, 0.1), 'main', 'a step below its floor');
  assert.equal(at(3, 2, -1, 'lower'), 'lower', 'halfway up the stairs you are still on the floor you left');
  assert.equal(at(5, 4.5, 0, 'main'), 'main', 'in a doorway too');
  assert.equal(at(50, 50, 0, 'main'), null, 'in the yard you are on none');
  assert.equal(at(3, 2, null, 'main'), null, 'nor when you are not on foot');
  assert.equal(at(2, 7, 0), 'main');
  assert.equal(at(2, 7, 0, null, '2020'), null, 'a room that is not there in 2020');
  assert.equal(at(11, 1, 0.4), 'main', 'a deck that belongs to a floor');
  assert.equal(at(21, 1, -2), null, 'a terrace that belongs to none');
  const deck = {...data, places: [{id: 'deck', level: 'main', floor: null, poly: sq(10, 0, 4, 4)}]};
  assert.equal(at(11, 1, 3, null, 'today', {...deck, floors: {main: 3}}), 'main', "a deck with no height of its own is on its floor's");
  assert.equal(at(11, 1, 3, null, 'today', deck), null, 'or the map does not know');
});

// The example house's own map, when it has been built (make build).
const built = new URL('../site/controls.json', import.meta.url);
test('the example house: every room and place is reachable by tapping its label', {skip: !existsSync(built)}, () => {
  const map = JSON.parse(readFileSync(built)).minimap;
  assert.ok(map?.sheets?.length >= 2 && map.rooms.length >= 2, 'controls.json has a minimap with sheets and rooms');
  for (const r of map.rooms) {
    const sheet = map.sheets.find(s => s.level === r.level);
    assert.ok(sheet, `${r.id}: a sheet for level ${r.level}`);
    assert.ok(inside(map.outline, ...centroid(r.poly)), `${r.id} is inside the house outline`);
    const s = pickSpot(map, sheet, null, ...centroid(r.poly));
    assert.equal(s.id, r.id);
    assert.equal(s.floor, r.floor);
    assert.ok(inside(r.poly, s.x, s.y), `${r.id}: you stand inside it`);
  }
  const lot = map.sheets.find(s => !s.level);
  for (const p of map.places) {
    const s = pickSpot(map, lot, null, ...p.at);
    assert.equal(s.id, p.id, `${p.id} is picked at its own label`);
    const [x0, y0, x1, y1] = lot.bounds;
    assert.ok(p.at[0] > x0 && p.at[0] < x1 && p.at[1] > y0 && p.at[1] < y1, `${p.id} is on the lot sheet`);
  }
});
