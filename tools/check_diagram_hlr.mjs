// node --test tools/check_diagram_hlr.mjs
// The hidden-line kernel (site/diagrams/hlr.js) on boxes whose answer is known, and the sample
// Drawings (tools/fixtures/diagrams) against the contract every diagrams module shares.
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync, readdirSync} from 'node:fs';
import {hiddenLine} from '../site/diagrams/hlr.js';
import {BASIS, LAYERS, TYPE_LAYER, defaultLayers, viewKey, worst} from '../site/diagrams/contract.js';

// a box in view coordinates (u, v, w), faces outward
function box(u0, u1, v0, v1, w0, w1) {
  const c = (i, j, k) => [[u0, u1][i], [v0, v1][j], [w0, w1][k]], q = (a, b, d, e) => [...a, ...b, ...d, ...a, ...d, ...e];
  return [...q(c(0, 0, 0), c(0, 1, 0), c(1, 1, 0), c(1, 0, 0)), ...q(c(0, 0, 1), c(1, 0, 1), c(1, 1, 1), c(0, 1, 1)), ...q(c(0, 0, 0), c(1, 0, 0), c(1, 0, 1), c(0, 0, 1)),
    ...q(c(0, 1, 0), c(0, 1, 1), c(1, 1, 1), c(1, 1, 0)), ...q(c(0, 0, 0), c(0, 0, 1), c(0, 1, 1), c(0, 1, 0)), ...q(c(1, 0, 0), c(1, 1, 0), c(1, 1, 1), c(1, 0, 1))];
}
const run = (boxes, o) => hiddenLine({tris: Float64Array.from(boxes.flatMap(b => box(...b.at))), ids: Uint32Array.from(boxes.flatMap(b => Array(12).fill(b.id)))}, o);
const len = ls => ls.reduce((s, l) => s + Math.hypot(l.b[0] - l.a[0], l.b[1] - l.a[1]), 0);
const near = (a, b, e = 0.05) => assert.ok(Math.abs(a - b) < e, `${a} is not ${b}`);
const area = loops => Math.abs(loops.reduce((s, l) => s + l.reduce((t, p, i) => { const q = l[(i + 1) % l.length]; return t + p[0] * q[1] - q[0] * p[1]; }, 0) / 2, 0));

test('a box seen square on is its outline, once', () => {
  const r = run([{id: 1, at: [0, 10, 0, 20, 5, 9]}]);
  assert.equal(r.lines.length, 4);
  near(len(r.lines), 60);
  assert.ok(r.lines.every(l => l.weight === 'profile'));
});

test('what is behind is left out, exactly as far as it is covered', () => {
  const r = run([{id: 1, at: [0, 10, 0, 10, 5, 6]}, {id: 2, at: [-5, 15, 4, 6, 20, 21]}]);
  near(len(r.lines.filter(l => l.id === 2)), 2 * 5 * 2 + 2 * 2);   // the 5" that sticks out each side, and its two ends
});

test('the cut is filled and hides what stands behind it', () => {
  const r = run([{id: 1, at: [0, 10, 0, 10, -5, 5]}, {id: 2, at: [2, 8, 2, 8, 20, 21]}, {id: 3, at: [20, 21, 0, 5, -9, -1]}]);
  assert.deepEqual(r.caps.map(c => c.id), [1]);
  near(area(r.caps[0].loops), 100);
  assert.equal(r.lines.filter(l => l.id !== 1).length, 0, 'behind the cut, and in front of it, nothing');
});

test('flush boxes of one wall have no seam; an edge that is a jamb and then a seam is drawn only as a jamb', () => {
  const wall = [[0, 10, 0, 40], [10, 20, 0, 10], [10, 20, 30, 40], [20, 30, 0, 40]].map(([a, b, c, d]) => ({id: 1, at: [a, b, c, d, 5, 9]}));   // a hole at u 10..20, v 10..30
  const r = run(wall);
  near(len(r.lines), 2 * (30 + 40) + 2 * (10 + 20), 0.2);
  const other = run([{id: 1, at: [0, 10, 0, 10, 5, 9]}, {id: 2, at: [10, 20, 0, 10, 5, 9]}]);
  near(len(other.lines), 70, 0.2);
  near(len(run([{id: 1, at: [0, 10, 0, 10, 5, 9]}, {id: 2, at: [10, 20, 0, 10, 5, 9]}], {group: () => 'walls'}).lines), 60, 0.2);
});

test('moving everything away changes nothing but the depth', () => {
  const at = d => run([{id: 1, at: [0, 10, 0, 10, 5 + d, 6 + d]}, {id: 2, at: [-5, 15, 4, 6, 20 + d, 21 + d]}]).lines.map(l => [l.a, l.b, l.weight]);
  assert.deepEqual(at(0), at(4096));
});

test('the shared names hold together', () => {
  assert.equal(new Set(LAYERS.map(l => l.code)).size, LAYERS.length);
  assert.ok(Object.values(TYPE_LAYER).every(l => LAYERS.some(x => x.id === l)));
  assert.equal(worst('measured', 'stated'), 'stated');
  assert.equal(worst('measured', undefined), 'unknown');
  assert.ok(defaultLayers('plan', 'room').has('furniture') && !defaultLayers('plan', 'floor').has('furniture') && !defaultLayers('ceiling', 'room').has('furniture'));
  const cut = [[0, 0], [0, 100]];
  assert.equal(viewKey({kind: 'section', cut, look: 'left'}), viewKey({kind: 'section', cut: cut.map(([x, y]) => [x + 9, y]), look: 'left'}));
  assert.notEqual(viewKey({kind: 'section', cut, look: 'left'}), viewKey({kind: 'section', cut, look: 'right'}));
});

const dir = new URL('./fixtures/diagrams/', import.meta.url);
for (const f of readdirSync(dir).filter(f => f.endsWith('.json'))) test(`${f} is a Drawing`, () => {
  const d = JSON.parse(readFileSync(new URL(f, dir))), ids = new Set(LAYERS.map(l => l.id));
  assert.equal(d.key, viewKey(d.view));
  for (const p of d.prims) {
    assert.ok(ids.has(p.layer) && BASIS.includes(p.basis), JSON.stringify(p));
    assert.ok({fill: p.loops, line: p.pts?.length > 1, arc: p.r > 0, text: p.text}[p.t], JSON.stringify(p));
  }
  for (const c of d.chains) {
    assert.ok(c.stops.length > 1 && ids.has(c.layer));
    near(Math.hypot(...c.dir), 1, 1e-3);
    const t = c.stops.map(s => s.p[0] * c.dir[0] + s.p[1] * c.dir[1]);
    assert.ok(t.every((x, i) => !i || x >= t[i - 1]), 'stops run in order');
  }
});
