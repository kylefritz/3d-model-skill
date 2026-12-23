// node --test tools/check_diagram_state.mjs
// The link: everything a person set comes back the same, short enough to send, and rubbish never breaks the page.
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {LAYERS, SCALES, viewKey} from '../site/diagrams/contract.js';
import {encodeState, decodeState, freshState, tidyView, layersOn, homeStorey} from '../site/diagrams/state.js';

const sq = (x, y, w, h) => [[x, y], [x + w, y], [x + w, y + h], [x, y + h]];
const model = {
  era: 'new', eras: [{id: 'old', name: 'Existing'}, {id: 'new', name: 'Proposed'}],
  storeys: [{id: 'cellar', name: 'Cellar', z: -96, cut: 48}, {id: 'main', name: 'Main', z: 0, cut: 48}, {id: 'up', name: 'Up', z: 120, cut: 42}],
  rooms: [{id: 'kitchen', storey: 'main', poly: sq(0, 0, 100, 100)}, {id: 'hall.1', storey: 'main', poly: sq(100, 0, 50, 100)}, {id: 'bed', storey: 'up', poly: sq(0, 0, 150, 100)}],
  sides: [{id: 'front', look: [0, 1]}, {id: 'back', look: [0, -1]}], cuts: [],
};
const round = st => decodeState(encodeState(st, model), model);
const state = (view, more = {}) => { const s = freshState(model, view); return {...s, ...more}; };

test('nothing set is an empty link, and an empty link is the plan of the floor nearest the ground', () => {
  assert.equal(encodeState(freshState(model), model), '');
  assert.deepEqual(decodeState('', model), freshState(model));
  assert.equal(homeStorey(model), 'main');
  assert.equal(freshState(model).view.storey, 'main');
});

const VIEWS = {
  floor: {kind: 'plan', storey: 'up'}, rooms: {kind: 'plan', rooms: ['kitchen', 'hall.1'], at: 60}, ceiling: {kind: 'ceiling', rooms: ['bed']},
  section: {kind: 'section', cut: [[126, -132.0625], [126.5, 648]], look: 'right'}, 'room section': {kind: 'section', rooms: ['kitchen'], cut: [[0, 50], [100, 50]]},
  wall: {kind: 'wall', rooms: ['bed'], wall: 2}, side: {kind: 'side', side: 'back', era: 'both'}, above: {kind: 'above'},
};
for (const [name, view] of Object.entries(VIEWS)) {
  test(`${name}: decode(encode(state)) is the same state`, () => {
    const st = state(view, {
      layers: {furniture: true, 'dims-overall': false}, paper: 'tabloid', portrait: true, scale: '1-4', title: 'Kitchen & "pantry" <1> 100% é + b=c#d', zoom: [120, 460.5, 200],
      mine: {'plan/main': [{a: [60, 384], b: [180, 384], off: 18, axis: 'h'}, {a: [60.0625, 1], b: [180, -3.125], off: -18.5, axis: 'free'}], 'section/90': [{a: [0, 0], b: [0, 99], off: 4, axis: 'v'}]},
    });
    assert.deepEqual(round(st), st);
    assert.equal(encodeState(round(st), model), encodeState(st, model), 'and the link is stable');
  });
}

test('which way round: nobody said, or somebody did', () => {
  assert.equal(state({kind: 'plan'}).portrait, null); assert.equal(encodeState(state({kind: 'plan'}), model), '');
  for (const portrait of [null, true, false]) assert.equal(round(state({kind: 'plan'}, {portrait, scale: '1-4'})).portrait, portrait);
});

test('every layer can be turned on and off by its code', () => {
  for (const l of LAYERS) for (const yes of [true, false]) {
    const st = state({kind: 'plan'}, {layers: {[l.id]: yes}});
    assert.deepEqual(round(st).layers, {[l.id]: yes});
    assert.equal(layersOn(st).has(l.id), yes);
  }
});

test('the example in the docs reads as written', () => {
  const st = decodeState('#v=section&c=126,-132,126,648&d=section/90:0,0,0,81.5,18,v&d=section/90:0,0,552,0,-20,h', model);
  assert.deepEqual(st.view.cut, [[126, -132], [126, 648]]);
  assert.equal(viewKey(st.view), 'section/90');
  assert.equal(st.mine['section/90'].length, 2, 'a repeated d adds to the list');
  assert.deepEqual(st.lost, []);
});

test('40 dimensions to the sixteenth stay under 2,000 characters', () => {
  const dims = Array.from({length: 40}, (_, i) => ({a: [12.0625 + i, 192.5], b: [180 + i, 372.25], off: 18.5 + i, axis: 'free'}));
  assert.ok(encodeState(state({kind: 'plan'}, {mine: {'plan/main': dims}}), model).length < 2000);
});

test('rubbish gives the first plan and says what was dropped', () => {
  const plain = freshState(model).view;
  for (const s of ['%E0%A4%A', 'v=__proto__', '=&=&&', 'r=nobody&s=attic', 'v=side&e=moon', 'c=1,2,3&v=plan', 'd=plan/main:1,2,3', 'd=plan/attic:0,0,1,1,1,h', 'z=0,0,-5', 'p=napkin', 'on=zz', 't=2090', 'h=-3', 'constructor=1', 'd=__proto__:0,0,1,1,1,h', '\u0000', 'v=wall', 'x'.repeat(5000)]) {
    let st; assert.doesNotThrow(() => { st = decodeState(s, model); }, s);
    if (s !== '=&=&&' && s !== 'v=side&e=moon') assert.deepEqual(st.view, plain, s);
    assert.ok(st.lost.length, `${s.slice(0, 30)}: says so`);
  }
  assert.equal(decodeState('v=side&e=moon', model).view.side, 'front', 'a side that is gone falls back to one that exists');
  for (const s of [null, undefined, 7, {}]) assert.doesNotThrow(() => decodeState(s, model));
});

test('a link can\u2019t put a dimension, a cut or the view miles from the house', () => {
  const house = {...model, bounds: [0, 0, 150, 100], z: [-96, 240]}, open = t => decodeState(t, house), far = freshState(house);
  for (const t of ['#d=plan/main:0,0,9999,9999,0,f&p=letter,1', '#d=plan/main:0,0,100,0,99999,h', '#z=0,99999,100']) { const s = open(t); assert.deepEqual([s.mine, s.zoom], [far.mine, far.zoom], t); assert.ok(s.lost.length, `${t}: says so`); }
  assert.ok(!open('#v=section&c=0,-9999,0,99999').view.cut?.flat().some(v => Math.abs(v) > 5000)); assert.deepEqual(open('#v=section&c=70,-20,70,120').view.cut, [[70, -20], [70, 120]]);
  const s = open('#d=plan/main:0,0,150,0,-40,h'); assert.equal(s.mine['plan/main'].length, 1, 'what is on the drawing stays');
});
test('a link keeps what is still there when part of the house changed', () => {
  const st = decodeState('r=kitchen,pantry&on=fu&n=Mine', model);
  assert.deepEqual(st.view.rooms, ['kitchen']);
  assert.equal(st.view.detail, 'room');
  assert.equal(st.layers.furniture, true);
  assert.deepEqual(st.lost, ['room "pantry"']);
});

test('a link to a room of another version opens the floor and says so', () => {
  const m = {...model, rooms: model.rooms.map(r => r.id === 'kitchen' ? {...r, eras: ['old']} : r)};
  assert.deepEqual(decodeState('r=kitchen&t=old', m).view.rooms, ['kitchen']); assert.deepEqual(decodeState('r=kitchen&t=both', m).lost, []);
  const st = decodeState('r=kitchen', m); assert.deepEqual([st.view.rooms, st.view.detail, st.lost], [[], 'floor', ['room "kitchen"']]);
  const up = {...model, rooms: model.rooms.map(r => r.id === 'bed' ? {...r, eras: ['old']} : r)}, bed = decodeState('r=bed', up).view;
  assert.deepEqual([bed.rooms, bed.storey], [[], model.rooms.find(r => r.id === 'bed').storey]);
});

test('rooms are on one floor, a wall has one room, a side has none', () => {
  assert.deepEqual(tidyView({kind: 'plan', rooms: ['kitchen', 'bed']}, model).rooms, ['kitchen']);
  assert.deepEqual(tidyView({kind: 'wall', rooms: ['kitchen', 'hall.1'], wall: 1}, model).rooms, ['kitchen']);
  const side = tidyView({kind: 'side', rooms: ['kitchen'], side: 'back'}, model);
  assert.deepEqual([side.rooms, side.detail, side.cut], [[], 'outside', undefined]);
});

test('paper scales are the ones in the contract', () => { for (const s of SCALES) assert.equal(round(state({}, {scale: s.id})).scale, s.id); });

test('the example house: every room, wall and side makes a link that opens on it', async t => {
  let json; try { json = JSON.parse(readFileSync(new URL('../site/data/diagram.json', import.meta.url))); } catch { return t.skip('make diagram-data first'); }
  const {loadModel, roomWalls} = await import('../site/diagrams/model.js'), {completeView} = await import('../site/diagrams/project.js'), m = loadModel(json);
  const views = [...m.storeys.map(s => ({kind: 'plan', storey: s.id})), ...m.rooms.flatMap(r => [{kind: 'plan', rooms: [r.id]}, ...roomWalls(m, r.id).map(w => ({kind: 'wall', rooms: [r.id], wall: w.i}))]),
    ...m.sides.map(s => ({kind: 'side', side: s.id})), ...m.cuts.map(c => ({kind: 'section', cut: c.line, look: c.look})), {kind: 'section', rooms: [m.rooms[0].id]}];
  for (const v of views) {
    const full = completeView(m, tidyView(v, m)), st = {...freshState(m), view: full}, back = decodeState(encodeState(st, m), m);
    assert.deepEqual(completeView(m, back.view), full, JSON.stringify(v));
    assert.deepEqual(back.lost, []);
  }
});
