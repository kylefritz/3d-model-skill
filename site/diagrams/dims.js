// dims.js: feet and inches, snapping, and where every dimension and label goes. Pure math, no DOM.
//
// A Drawing (contract.js) says WHAT to dimension: chains of stops. This file decides WHERE the rows,
// the texts and the room names go, for a given scale, so no two texts touch and none lies on a wall.
// Everything is in the drawing's inches; `pxPerIn` says how big an inch is on the page (CSS px, 96 to
// the paper inch), because a text's size is a paper size.
//
// The rules, in the order they are applied:
//   1. the person's own dimensions stay exactly where they put them;
//   2. a chain with `out` slides outward until its whole row is clear of the building and of other rows,
//      lower tiers first. A text wider than its gap hangs outside the line, with a leader if it must;
//      if there is no room for that either, the whole row is left out and its dimensions counted in `dropped`;
//   3. a chain without `out` stays inside its room and slides along it to the clearest spot;
//   4. room names take the clearest spot left near the middle of their room.
import {BASIS, FLAT, defaultLayers, isEstimate, worst} from './contract.js';

export const TYPE = {dim: 11, name: 13, area: 11, note: 10, tag: 10, level: 10};   // text heights in px: 11 px is 8 1/4 pt on paper
const TICK = 4, GAP = 4, FIRST = 12, LINE = 14;       // px: half a tick, stop to extension line, building to first row, one line of dimension text
const SMALL = 420;                                    // px: a section or side narrower than this has short level names, and no room sizes over its windows
const BASE = 3.5;                                     // px from the dimension line up to the foot of its text
const D = 180 / Math.PI;

// ---------------------------------------------------------------- numbers
const gcd = (a, b) => b ? gcd(b, a % b) : a;
const PM = '\u00b1';

export function feet(inches, {den = 16, sign = ''} = {}) {
  if (!Number.isFinite(inches)) return '?';
  const n = Math.round(Math.abs(inches) * den + 1e-7), neg = inches < 0 && n > 0 ? '-' : '';   // the nudge: 0.3125 stored as 0.31249999 is still a half
  const whole = Math.floor(n / den), f = n % den, g = gcd(f, den), frac = f ? `${f / g}/${den / g}` : '';
  const ft = Math.floor(whole / 12), inch = whole % 12;
  const small = !frac ? `${inch}"` : inch || ft ? `${inch} ${frac}"` : `${frac}"`;
  return (sign === '+' ? (neg || (n ? '+' : '')) : sign + neg) + (ft ? `${ft}'-${small}` : small);
}

// What people type and what feet() prints: 12'-4 1/2", 12' 4.5", 12ft 4in, 148.5, 9 1/4, ±3'-0"
export function parseFeet(text) {
  let s = String(text ?? '').trim().toLowerCase().replace(/[\u2032\u2019\u2018`]/g, "'").replace(/[\u2033\u201d\u201c]|''/g, '"').replace(/[\u2212\u2013\u2014]/g, '-')
    .replace(/[\u00bc\u00bd\u00be\u215b\u215c\u215d\u215e]/g, c => ' ' + {'\u00bc': '1/4', '\u00bd': '1/2', '\u00be': '3/4', '\u215b': '1/8', '\u215c': '3/8', '\u215d': '5/8', '\u215e': '7/8'}[c])
    .replace(/\s*(feet|foot|ft)\.?/g, "'").replace(/\s*(inches|inch|in)\b\.?/g, '"').replace(new RegExp(`^[${PM}+]\\s*`), '');
  let neg = 1;
  if (s[0] === '-') { neg = -1; s = s.slice(1).trim(); }
  const num = String.raw`(\d+(?:\.\d+)?|\.\d+)`, part = String.raw`(?:${num}(?:[\s-]+(\d+)\/(\d+))?|(\d+)\/(\d+))`;
  const m = new RegExp(`^(?:${num}\\s*'(?:\\s*-?\\s*(?=[\\d.]))?)?(?:${part}\\s*"?)?$`).exec(s);
  if (!m || !s) return null;
  const [, f, a, n1, d1, n2, d2] = m;
  if (f == null && a == null && n2 == null) return null;
  if (+d1 === 0 || +d2 === 0) return null;
  return neg * ((+f || 0) * 12 + (+a || 0) + (n1 ? n1 / d1 : 0) + (n2 ? n2 / d2 : 0));
}

export const areaText = sqft => `${sqft > 0 && sqft < 10 ? Math.round(sqft * 10) / 10 : Math.round(sqft)} sq ft`;

// ---------------------------------------------------------------- how wide a text is
// Helvetica's own widths (1/1000 em) for characters 32 to 126. Arial, Liberation Sans and Roboto are within 2%.
const W = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584];
const BOLD = [278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 333, 333, 584, 584, 584, 611, 975, 722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 333, 278, 333, 584, 556, 333, 556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611, 611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500, 389, 280, 389, 584];
const MORE = {[PM]: 584, '\u00d7': 584, '\u00b7': 278, '\u2013': 556, '\u2014': 1000, '\u2018': 222, '\u2019': 222, '\u201c': 333, '\u201d': 333, '\u2026': 1000, '\u00bd': 834, '\u00b0': 400, '\u00a0': 278, '\u00e6': 889, '\u00c6': 1000, '\u00df': 611, '\u00f8': 611, '\u00d8': 778};
export function textWidth(text, px, bold = false) {
  let w = 0;
  for (const c of String(text)) {
    const k = c.codePointAt(0), t = bold ? BOLD : W;
    w += t[k - 32] ?? MORE[c] ?? t[c.normalize('NFD').charCodeAt(0) - 32] ?? 1000;   // an accented letter is as wide as the letter
  }
  return w * px / 1000;
}

// ---------------------------------------------------------------- what is on the page
const layerSet = (drawing, layers) => layers ? (layers instanceof Set ? layers : new Set(layers)) : defaultLayers(drawing.view?.kind, drawing.view?.detail);
export const shown = (layers, basis) => layers.has('estimated') || !isEstimate(basis);
export function visible(drawing, layers) { const on = layerSet(drawing, layers); return drawing.prims.filter(p => on.has(p.layer) && shown(on, p.basis)); }

const upright = d => !FLAT.includes(d.view?.kind);
// a cut can cross a room in several pieces, and each has its own names and rows: the piece a point is in
const pieceAt = (pieces, p) => pieces && (pieces.find(l => inside(l, p)) || pieces[0]);
const inside = (loops, [x, y]) => {     // even-odd is enough here: which side of an outline a point is on
  let odd = false;
  for (const l of loops) for (let i = 0, j = l.length - 1; i < l.length; j = i++) {
    const a = l[i], b = l[j];
    if (a[1] > y !== b[1] > y && x < a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1])) odd = !odd;
  }
  return odd;
};
const arcPts = (p, n = 10) => Array.from({length: n + 1}, (_, i) => { const a = (p.a0 + (p.a1 - p.a0) * i / n) / D; return [p.c[0] + p.r * Math.cos(a), p.c[1] + p.r * Math.sin(a)]; });

// Everything a text or a row could run into, once per drawing and set of layers.
const cache = new WeakMap();
function scene(drawing, on) {
  const key = [...on].filter(l => !l.startsWith('dims-')).sort().join();
  let c = cache.get(drawing.prims);      // by its prims: a copy of a drawing with other chains is still the same picture
  if (!c) cache.set(drawing.prims, c = new Map());
  if (c.has(key)) return c.get(key);
  const segs = [], fills = [], rooms = new Map(), up = upright(drawing);
  const add = (pts, hard, soft, close, opening) => { for (let i = 0; i + 1 < pts.length + (close ? 1 : 0); i++) { const a = pts[i], b = pts[(i + 1) % pts.length]; segs.push({a, b, hard, soft, opening, u0: Math.min(a[0], b[0]), u1: Math.max(a[0], b[0]), v0: Math.min(a[1], b[1]), v1: Math.max(a[1], b[1])}); } };
  for (const p of visible(drawing, on)) {
    const soft = p.layer === 'context' || (p.layer === 'site' && !up);   // a row may stand on the lawn, not on the porch
    if (p.t === 'fill') {
      if (p.fill === 'room') rooms.set(p.id, [...rooms.get(p.id) || [], p.loops]);
      const hard = p.fill === 'poche';
      fills.push({loops: p.loops, hard, soft, room: p.fill === 'room'});
      if (p.fill !== 'room') for (const l of p.loops) add(l, hard, soft, true, p.layer === 'openings');
    } else if (p.t === 'line') add(p.pts, p.w === 'cut' || (!up && p.layer === 'walls'), soft, p.close, p.layer === 'openings');
    else if (p.t === 'arc') add(arcPts(p), false, soft);
  }
  const ext = segs.reduce((h, g) => g.soft ? h : [Math.min(h[0], g.u0), Math.min(h[1], g.v0), Math.max(h[2], g.u1), Math.max(h[3], g.v1)], [Infinity, Infinity, -Infinity, -Infinity]);
  const s = {segs, near: grid(segs), fills, solids: fills.filter(f => f.hard).map(f => ({loops: f.loops, b: hull(f.loops.flat())})), rooms, up, ext};
  c.set(key, s);
  return s;
}

// Which segments might be in a box, without asking every one: a coarse grid over the drawing. -> (u0, v0, u1, v1) => segments
function grid(segs) {
  if (segs.length < 64) return () => segs;
  const b = segs.reduce((h, g) => [Math.min(h[0], g.u0), Math.min(h[1], g.v0), Math.max(h[2], g.u1), Math.max(h[3], g.v1)], [Infinity, Infinity, -Infinity, -Infinity]);
  const N = Math.min(64, Math.ceil(Math.sqrt(segs.length / 2))), su = (b[2] - b[0]) / N || 1, sv = (b[3] - b[1]) / N || 1, cells = new Map(), seen = new Uint32Array(segs.length); let turn = 0;
  const at = (v, lo, s) => Math.max(0, Math.min(N - 1, Math.floor((v - lo) / s)));
  segs.forEach((g, n) => { g.n = n; for (let i = at(g.u0, b[0], su); i <= at(g.u1, b[0], su); i++) for (let j = at(g.v0, b[1], sv); j <= at(g.v1, b[1], sv); j++) { const k = i * N + j, c = cells.get(k); if (c) c.push(g); else cells.set(k, [g]); } });
  return (u0, v0, u1, v1) => {
    const out = []; if (u1 < b[0] || u0 > b[2] || v1 < b[1] || v0 > b[3]) return out;
    turn++; for (let i = at(u0, b[0], su); i <= at(u1, b[0], su); i++) for (let j = at(v0, b[1], sv); j <= at(v1, b[1], sv); j++) for (const g of cells.get(i * N + j) || []) if (seen[g.n] !== turn) { seen[g.n] = turn; out.push(g); }
    return out;
  };
}

// ---------------------------------------------------------------- boxes that may be turned
// box: {c: [u, v] middle, w, h, a: degrees}
const corners = b => { const c = Math.cos(b.a / D), s = Math.sin(b.a / D), x = b.w / 2, y = b.h / 2; return [[-x, -y], [x, -y], [x, y], [-x, y]].map(([p, q]) => [b.c[0] + p * c - q * s, b.c[1] + p * s + q * c]); };
const hull = pts => pts.reduce((o, [x, y]) => [Math.min(o[0], x), Math.min(o[1], y), Math.max(o[2], x), Math.max(o[3], y)], [Infinity, Infinity, -Infinity, -Infinity]);
export function boxesTouch(p, q) {     // separating axes
  const dx = p.c[0] - q.c[0], dy = p.c[1] - q.c[1]; if (4 * (dx * dx + dy * dy) > (Math.hypot(p.w, p.h) + Math.hypot(q.w, q.h)) ** 2) return false;      // nowhere near
  const P = corners(p), Q = corners(q);
  for (const a of [p.a, p.a + 90, q.a, q.a + 90]) {
    const x = Math.cos(a / D), y = Math.sin(a / D), f = l => { const t = l.map(c => c[0] * x + c[1] * y); return [Math.min(...t), Math.max(...t)]; };
    const [p0, p1] = f(P), [q0, q1] = f(Q);
    if (p1 <= q0 + 1e-9 || q1 <= p0 + 1e-9) return false;
  }
  return true;
}
function clipT(ax, ay, bx, by, x0, y0, x1, y1) {   // Liang-Barsky: [t0, t1] of the segment inside the rectangle, or null
  let t0 = 0, t1 = 1; const dx = bx - ax, dy = by - ay;
  for (let k = 0; k < 4; k++) {
    const p = k === 0 ? -dx : k === 1 ? dx : k === 2 ? -dy : dy, q = k === 0 ? ax - x0 : k === 1 ? x1 - ax : k === 2 ? ay - y0 : y1 - ay;
    if (p === 0) { if (q < 0) return null; } else { const t = q / p; if (p < 0) { if (t > t0) t0 = t; } else if (t < t1) t1 = t; if (t0 > t1) return null; }
  }
  return [t0, t1];
}
export function segHitsBox(a, b, box) {
  const r = (box.w + box.h) / 2, [u, v] = box.c; if (Math.max(a[0], b[0]) < u - r || Math.min(a[0], b[0]) > u + r || Math.max(a[1], b[1]) < v - r || Math.min(a[1], b[1]) > v + r) return false;
  const c = Math.cos(box.a / D), s = Math.sin(box.a / D), f = p => { const x = p[0] - box.c[0], y = p[1] - box.c[1]; return [x * c + y * s, y * c - x * s]; }, A = f(a), B = f(b);
  return !!clipT(A[0], A[1], B[0], B[1], -box.w / 2, -box.h / 2, box.w / 2, box.h / 2);
}
// How bad is this spot? {hard: on a wall, n: lines under it}
function under(sc, box) {
  const h = hull(corners(box)); let n = 0, hard = false, opening = false;
  for (const s of sc.near(...h)) {
    if (s.u1 < h[0] || s.u0 > h[2] || s.v1 < h[1] || s.v0 > h[3] || !segHitsBox(s.a, s.b, box)) continue;
    if (s.hard) { hard = true; break; }
    if (s.opening) opening = true;
    n += s.soft ? 0.3 : 1;
  }
  if (!hard) hard = sc.solids.some(({loops, b}) => box.c[0] >= b[0] && box.c[0] <= b[2] && box.c[1] >= b[1] && box.c[1] <= b[3] && inside(loops, box.c));
  return {hard, opening, n: Math.min(n, 8)};
}
const crossesOpening = (sc, a, b) => { const h = hull([a, b]); return sc.near(...h).some(g => g.opening && segCross(g.a, g.b, a, b)); };

// ---------------------------------------------------------------- one dimension
const dot = (a, b) => a[0] * b[0] + a[1] * b[1];
const along = (p, d, k) => [p[0] + d[0] * k, p[1] + d[1] * k];
const readable = a => { a = ((a % 360) + 360) % 360; return a > 90.01 && a <= 270.01 ? a - 180 : a > 270 ? a - 360 : a; };   // up the page reads from the right
const angleOf = d => readable(Math.atan2(d[1], d[0]) * D);
const unit = a => [Math.cos(a / D), Math.sin(a / D)];
const above = a => [-Math.sin(a / D), Math.cos(a / D)];
const label = (inches, basis, den) => feet(inches, {den, sign: isEstimate(basis) ? PM : ''});
// The box a dimension's text fills. `at` is the middle of its foot.
const boxAt = (at, angle, text, px, k) => { const h = px * 0.76 / k; return {c: along(at, above(angle), h / 2), w: (textWidth(text, px) + 3) / k, h: h + 2 / k, a: angle}; };
const dimAngle = d => { const v = [d.lb[0] - d.la[0], d.lb[1] - d.la[1]]; return Math.hypot(...v) > 1e-9 ? angleOf(v) : 0; };
const textAt = (d, k) => d.at || along([(d.la[0] + d.lb[0]) / 2, (d.la[1] + d.lb[1]) / 2], above(dimAngle(d)), BASE / k);
export const dimBox = (dim, pxPerIn) => boxAt(textAt(dim, pxPerIn), dimAngle(dim), dim.text, TYPE.dim, pxPerIn);

// The lines of one dimension. Every renderer uses this one. text.at is the middle of the text's foot.
export function dimLines(dim, pxPerIn) {
  const k = pxPerIn, {a, b, la, lb} = dim, angle = dimAngle(dim), e = unit(angle), t = along([0, 0], unit(angle + 45), TICK / k);
  const lines = [[la, lb]];
  for (const [p, q] of [[a, la], [b, lb]]) {      // extension lines: a small gap at the thing, a small tail past the line
    const L = Math.hypot(q[0] - p[0], q[1] - p[1]);
    if (L > (GAP + 2) / k) { const d = [(q[0] - p[0]) / L, (q[1] - p[1]) / L];
      if (dim.short && L > 40 / k) lines.push([along(p, d, GAP / k), along(p, d, (GAP + 6) / k)], [along(q, d, -10 / k), along(q, d, GAP / k)]);   // it would run through a porch: draw its two ends
      else lines.push([along(p, d, GAP / k), along(q, d, GAP / k)]);
    }
  }
  const at = textAt(dim, k);
  if (dim.leader) {
    const m = [(la[0] + lb[0]) / 2, (la[1] + lb[1]) / 2], up = above(angle), h = dot([at[0] - m[0], at[1] - m[1]], up), foot = h > 0 ? along(at, up, -1.5 / k) : along(at, up, (TYPE.dim * 0.76 + 1.5) / k);
    const half = textWidth(dim.text, TYPE.dim) / 2 / k, s = dot([m[0] - foot[0], m[1] - foot[1]], e);
    lines.push([m, along(foot, e, Math.max(-half, Math.min(half, s)))]);
  }
  return {lines, ticks: [la, lb].map(p => [[p[0] - t[0], p[1] - t[1]], [p[0] + t[0], p[1] + t[1]]]), text: {at, angle, anchor: 'middle'}};
}

// ---------------------------------------------------------------- the person's own
const P2 = p => Array.isArray(p) ? p : p.p;
export function makeDim(a, b, {axis = 'auto', off} = {}) {
  const A = P2(a), B = P2(b), du = Math.abs(B[0] - A[0]), dv = Math.abs(B[1] - A[1]), near = Math.tan(3 / D);
  if (axis === 'auto') {
    const faces = d => a.dir && b.dir && Math.abs(a.dir[0] * d[0] + a.dir[1] * d[1]) > 0.9986 && Math.abs(b.dir[0] * d[0] + b.dir[1] * d[1]) > 0.9986;
    axis = dv <= du * near ? 'h' : du <= dv * near ? 'v' : faces([0, 1]) ? 'h' : faces([1, 0]) ? 'v' : 'free';
  }
  if ((axis === 'h' && du < 1e-9) || (axis === 'v' && dv < 1e-9)) axis = 'free';
  return {a: [...A], b: [...B], off: off ?? 0, axis};
}
// off: from the first point; up for 'h', right for 'v', to the left of a -> b for 'free'.
function mineLine({a, b, off, axis}) {
  if (axis === 'h') return [[a[0], a[1] + off], [b[0], a[1] + off]];
  if (axis === 'v') return [[a[0] + off, a[1]], [a[0] + off, b[1]]];
  const L = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1, n = [-(b[1] - a[1]) / L, (b[0] - a[0]) / L];
  return [along(a, n, off), along(b, n, off)];
}
export function moveDim(d, [u, v]) {
  const {a, b} = d, e = [b[0] - a[0], b[1] - a[1]], L2 = dot(e, e) || 1, t = dot([u - a[0], v - a[1]], e) / L2;
  let axis = d.axis;
  if (axis === 'free' && (t < 0 || t > 1) && Math.abs(e[0]) > 1e-6 && Math.abs(e[1]) > 1e-6) {   // past the ends: square it up, on the side it was pulled to
    const over = (x, p, q) => Math.max(Math.min(p, q) - x, x - Math.max(p, q));
    axis = over(v, a[1], b[1]) >= over(u, a[0], b[0]) ? 'h' : 'v';
  }
  const off = axis === 'h' ? v - a[1] : axis === 'v' ? u - a[0] : ((u - a[0]) * -e[1] + (v - a[1]) * e[0]) / Math.sqrt(L2);
  return {...d, axis, off};
}

// ---------------------------------------------------------------- snapping
const better = (p, q) => BASIS.indexOf(p) <= BASIS.indexOf(q);
const RANK = {corner: 0, end: 0, cross: 0, centre: 0, mid: 1};
const snapCache = new WeakMap();
// Snap: {p, kind, basis, id, dir?}. dir: the edge it sits on. Give `layers` to snap only to what is on the page.
export function snapPoints(drawing, layers) {
  const key = layers ? [...layers].filter(l => !l.startsWith('dims-')).sort().join() : '*';
  let c = snapCache.get(drawing.prims);
  if (!c) snapCache.set(drawing.prims, c = new Map());
  if (c.has(key)) return c.get(key);
  const at = new Map(), mids = [], lines = [], out = [];
  const id = p => `${Math.round(p[0] * 32)},${Math.round(p[1] * 32)}`;
  const touch = (p, d, prim) => {
    const k = id(p), o = at.get(k);
    if (!o) at.set(k, {p, dirs: [d], basis: prim.basis, id: prim.id}); else { o.dirs.push(d); if (!better(o.basis, prim.basis)) { o.p = p; o.basis = prim.basis; o.id = prim.id; } }
  };
  const edge = (a, b, prim) => {
    const L = Math.hypot(b[0] - a[0], b[1] - a[1]);
    if (L < 1e-6) return;
    const d = [(b[0] - a[0]) / L, (b[1] - a[1]) / L];
    touch(a, d, prim); touch(b, d, prim);
    if (L > 3) mids.push({p: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], kind: 'mid', basis: prim.basis, id: prim.id, dir: d});
    lines.push({a, b, d, L, prim});
  };
  for (const p of layers ? visible(drawing, layers) : drawing.prims) {
    if (p.t === 'line') for (let i = 0; i + 1 < p.pts.length + (p.close ? 1 : 0); i++) edge(p.pts[i], p.pts[(i + 1) % p.pts.length], p);
    else if (p.t === 'fill') {
      p.loops.forEach((l, k) => l.forEach((a, i) => edge(a, l[(i + 1) % l.length], !k && p.edges?.[i] && p.edges[i] !== p.basis ? {...p, basis: p.edges[i], own: true} : p)));
      if (p.fill === 'room') { const h = hull(p.loops[0]); out.push({p: [(h[0] + h[2]) / 2, (h[1] + h[3]) / 2], kind: 'centre', basis: p.basis, id: p.id}); }
    } else if (p.t === 'arc') out.push({p: p.c, kind: 'centre', basis: p.basis, id: p.id});
  }
  for (const o of at.values()) {
    const bend = o.dirs.some(d => Math.abs(d[0] * o.dirs[0][1] - d[1] * o.dirs[0][0]) > 0.02);
    if (bend) out.push({p: o.p, kind: 'corner', basis: o.basis, id: o.id});
    else if (o.dirs.length === 1) out.push({p: o.p, kind: 'end', basis: o.basis, id: o.id, dir: o.dirs[0]});   // more than one, all in line: a seam, not a point
  }
  const seen = new Set([...at.keys()]);
  for (const m of mids) if (!seen.has(id(m.p))) { seen.add(id(m.p)); out.push(m); }
  // where two lines cross: long ones only, or a baluster rail makes thousands nobody wants
  const long = lines.filter(l => l.L >= 12).sort((p, q) => q.L - p.L).slice(0, 400);
  for (let i = 0; i < long.length; i++) for (let j = i + 1; j < long.length; j++) {
    const p = long[i], q = long[j], x = p.d[0] * q.d[1] - p.d[1] * q.d[0];
    if (Math.abs(x) < 0.02) continue;
    const w = [q.a[0] - p.a[0], q.a[1] - p.a[1]], s = (w[0] * q.d[1] - w[1] * q.d[0]) / x, t = (w[0] * p.d[1] - w[1] * p.d[0]) / x;
    if (s < 0.1 || t < 0.1 || s > p.L - 0.1 || t > q.L - 0.1) continue;
    const c = along(p.a, p.d, s), k = id(c);
    if (!seen.has(k)) { seen.add(k); out.push({p: c, kind: 'cross', basis: worst(p.prim.basis, q.prim.basis), id: p.prim.id}); }
  }
  out.lines = lines;
  c.set(key, out);
  return out;
}
// How sure a snapped point is for a dimension that runs along e, so that a person's own dimension and the automatic one say
// the same. A corner can be sure one way and a guess the other: where a room just stops, its side walls are measured and how
// far it runs is not. So only the edges the number depends on count, those that don't run along e. Where a room's outline
// and a wall share an edge the surer of the two says, unless that edge has a certainty of its own (it is open, say, or an
// opening's side is a guess); other lines and areas only where neither is there.
export function sureAlong(drawing, s, e) {
  if (!s || s.kind === 'free') return 'estimated';
  if (s.kind === 'centre') return s.basis;
  const [u, v] = s.p, ways = [], upright = !FLAT.includes(drawing.view?.kind), best = l => l.reduce((a, b) => better(a, b) ? a : b); let out = null;
  const level = upright && drawing.levels?.find(l => Math.abs(l.v - v) < 0.05);
  for (const l of snapPoints(drawing).lines) {
    const t = (u - l.a[0]) * l.d[0] + (v - l.a[1]) * l.d[1]; if (t < -0.05 || t > l.L + 0.05) continue;
    const n = [-l.d[1], l.d[0]]; if (Math.abs((u - l.a[0]) * n[0] + (v - l.a[1]) * n[1]) > 0.05 || Math.abs(n[0] * e[0] + n[1] * e[1]) < 0.03) continue;
    const {prim} = l, o = prim.layer === 'openings' && drawing.sure?.[prim.id], who = o || prim.own ? 'edge' : prim.t === 'fill' && prim.fill !== 'room' ? 'fill' : prim.t === 'fill' ? 'room' : prim.layer === 'walls' || prim.layer === 'openings' ? 'wall' : 'line';
    let basis = prim.basis;
    if (o) basis = Math.abs(n[0] * o.e[0] + n[1] * o.e[1]) > 0.7 ? o.u : upright && Math.abs(n[1]) > 0.7 ? v > o.mid ? o.head : o.sill : basis;     // a window's sides, sill and head can each be less sure
    else if (level && Math.abs(n[1]) > 0.7 && who !== 'line') basis = level.basis;                                          // the floor, the ceiling or the ground: the level says
    const w = ways.find(w => Math.abs(w[0].n[0] * n[1] - w[0].n[1] * n[0]) < 0.03), pin = {n, basis, who}; if (w) w.push(pin); else ways.push([pin]);
  }
  for (const w of ways) {
    const of = who => w.filter(p => p.who === who).map(p => p.basis), wall = of('wall'), room = of('room'), say = [...wall.length ? [best(wall)] : [], ...room.length ? [worst(...room)] : []];
    const b = of('edge').length ? worst(...of('edge')) : best(say.length ? say : of('line').length ? of('line') : of('fill')); out = out ? worst(out, b) : b;
  }
  return out ?? s.basis;
}
// Where the drawing already gives this very number, from the same thing to the same thing, how sure is that one? null: it doesn't.
function chainSays(drawing, A, B, e) {
  if (A.kind === 'free' || B.kind === 'free') return null;
  const ids = q => new Set([q.id, ...snapPoints(drawing).lines.filter(l => { const t = (q.p[0] - l.a[0]) * l.d[0] + (q.p[1] - l.a[1]) * l.d[1]; return t > -0.05 && t < l.L + 0.05 && Math.abs((q.p[1] - l.a[1]) * l.d[0] - (q.p[0] - l.a[0]) * l.d[1]) < 0.05; }).map(l => l.prim.id)]);
  const [ia, ib] = [ids(A), ids(B)], out = [], same = [], here = (s, q) => Math.hypot(s.p[0] - q.p[0], s.p[1] - q.p[1]) < 0.06, at = (c, q, on) => c.stops.filter(s => Math.abs((s.p[0] - q.p[0]) * e[0] + (s.p[1] - q.p[1]) * e[1]) < 0.06 && ((s.id == null && c.layer === 'dims-heights') || on.has(s.id) || here(s, q)));
  for (const c of drawing.chains) if (Math.abs(c.dir[0] * e[0] + c.dir[1] * e[1]) > 0.9999) for (const s of at(c, A, ia)) for (const t of at(c, B, ib)) (here(s, A) && here(t, B) ? same : out).push(worst(s.basis, t.basis));
  return same.length ? worst(...same) : out.length ? worst(...out) : null;      // from the very same points beats the same line further along
}
export function snapTo(snaps, drawing, [u, v], radius) {
  let best = null, bd = 0;
  for (const s of snaps) {
    const d = Math.hypot(s.p[0] - u, s.p[1] - v);
    if (d > radius || (best && (RANK[s.kind] > RANK[best.kind] || (RANK[s.kind] === RANK[best.kind] && (d > bd + 1e-6 || (d > bd - 1e-6 && better(best.basis, s.basis))))))) continue;
    best = s; bd = d;
  }
  if (best) return best;
  for (const l of snaps.lines || snapPoints(drawing).lines) {
    const t = Math.max(0, Math.min(l.L, (u - l.a[0]) * l.d[0] + (v - l.a[1]) * l.d[1])), p = along(l.a, l.d, t), d = Math.hypot(p[0] - u, p[1] - v);
    if (d > radius || (best && (d > bd + 1e-6 || (d > bd - 1e-6 && better(best.basis, l.prim.basis))))) continue;
    best = {p, kind: 'edge', basis: l.prim.basis, id: l.prim.id, dir: l.d}; bd = d;
  }
  return best || {p: [u, v], kind: 'free', basis: 'estimated', id: null};
}
const nearest = (drawing, p, r) => {     // the closest point of any kind, else the edge it is on
  const snaps = snapPoints(drawing); let best = null, bd = r;
  for (const s of snaps) { const d = Math.hypot(s.p[0] - p[0], s.p[1] - p[1]); if (d < bd - 1e-6 || (d <= bd + 1e-6 && (!best || !better(best.basis, s.basis)))) { best = s; bd = d; } }
  if (best) return best;
  const e = snapTo(Object.assign([], {lines: snaps.lines}), drawing, p, r);
  return e.kind === 'edge' ? e : null;
};
export function resnap(mine, drawing) {
  let loose = 0;
  const dims = (mine || []).map(m => {
    const a = nearest(drawing, m.a, 0.5), b = nearest(drawing, m.b, 0.5);
    if (!a || !b) loose++;
    const A = a ? a.p : m.a, B = b ? b.p : m.b, shift = m.axis === 'h' ? A[1] - m.a[1] : m.axis === 'v' ? A[0] - m.a[0] : 0;
    return {...m, a: [...A], b: [...B], off: m.off - shift};    // the line stays where it was put
  });
  return {dims, loose};
}

// ---------------------------------------------------------------- chains
// A chain read left to right (or bottom to top): stops inside the page, equal ones merged, places along
// the line rounded from the chain's own first stop, so the printed parts add up to the printed whole.
function read(chain, bounds, den, on) {
  const angle = angleOf(chain.dir), e = unit(angle), [u0, v0, u1, v1] = bounds, m = 2;
  let stops = chain.stops.filter(s => s.p[0] >= u0 - m && s.p[0] <= u1 + m && s.p[1] >= v0 - m && s.p[1] <= v1 + m && shown(on, s.basis)).map(s => ({...s, t: dot(s.p, e)})).sort((a, b) => a.t - b.t);
  stops = stops.reduce((o, s) => { const l = o[o.length - 1]; if (l && s.t - l.t < 0.5 / den) { if (!better(l.basis, s.basis)) o[o.length - 1] = {...l, basis: s.basis, id: s.id}; } else o.push(s); return o; }, []);
  if (stops.length < 2) return null;
  const at = stops.map(s => Math.round((s.t - stops[0].t) * den + 1e-7) / den);
  const parts = stops.slice(1).map((s, i) => { const p = stops[i], basis = worst(p.basis, s.basis); return {a: p, b: s, basis, value: s.t - p.t, text: label(at[i + 1] - at[i], basis, den)}; });
  return {chain, angle, e, stops, parts, t0: stops[0].t, t1: stops[stops.length - 1].t, key: stops.map(s => Math.round(s.t * 8)).join()};
}

// Where a row's texts go along it, in px: over their own gap when they fit, else outside the line, at most three deep.
function rowTexts(r, k, s) {      // s: +1 when 'above the line' is also away from the building
  const T0 = r.t0 * k + 1.5, T1 = r.t1 * k - 1.5, placed = [], fs = TYPE.dim, H = LINE;
  const SEP = fs * 0.56;      // px between two numbers on one line: a digit's width, or 4'-3 1/2" and 8 1/2" read as one
  const free = (lv, x0, x1) => placed.every(p => p.lv !== lv || p.x1 + SEP <= x0 + 1e-6 || p.x0 - SEP >= x1 - 1e-6);
  const out = r.parts.map(p => ({p, w: textWidth(p.text, fs) + 2, c: (p.a.t + p.b.t) / 2 * k, len: (p.b.t - p.a.t) * k}));
  const put = (o, lv, c, leader) => placed.push(Object.assign(o, {lv, x0: c - o.w / 2, x1: c + o.w / 2, at: c, leader}));
  for (const o of out) if (o.w + 5 <= o.len) put(o, 0, o.c, false);
  for (const o of out) {
    if (o.at != null) continue;
    if (o.w > T1 - T0) return null;
    const lo = T0 + o.w / 2, hi = T1 - o.w / 2, mid = Math.max(lo, Math.min(hi, o.c));
    search: for (const lv of s > 0 ? [0, 1, 2, 3] : [1, 2, 3]) {
      const tries = [mid, ...placed.filter(p => p.lv === lv).flatMap(p => [p.x1 + SEP + o.w / 2, p.x0 - SEP - o.w / 2])].filter(c => c >= lo - 1e-6 && c <= hi + 1e-6 && Math.abs(c - o.c) <= (lv ? 1.6 * o.w : 1)).sort((a, b) => Math.abs(a - o.c) - Math.abs(b - o.c));
      for (const c of tries) if (free(lv, c - o.w / 2, c + o.w / 2)) { put(o, lv, c, lv > (s > 0 ? 0 : 1) || Math.abs(c - o.c) > o.len / 2); break search; }
    }
    if (o.at == null) return null;
  }
  const deep = Math.max(0, ...out.map(o => o.lv));
  // n: the foot of the text, px above (+) or below (-) the line, in reading direction
  for (const o of out) o.n = o.lv === 0 ? BASE : s > 0 ? BASE + o.lv * H : -(BASE + fs * 0.76 + 1.5) - (o.lv - 1) * H - (o.leader ? 3 : 0);
  const reach = BASE + fs * 0.76 + 3.5;
  return {out, inner: s > 0 ? TICK + 1 : reach, outer: s > 0 ? reach + deep * H : deep ? reach + (deep - 1) * H + 3 : TICK + 1};
}

export function layoutDims(drawing, {layers, pxPerIn: k, mine = [], den = 16, rowsOnly = false} = {}) {
  const small = !FLAT.includes(drawing.view?.kind) && (drawing.bounds[2] - drawing.bounds[0]) * k < SMALL;
  const on = layerSet(drawing, layers), sc = scene(drawing, on), dims = [], boxes = [], solid = [];   // solid: what rows already placed take up
  let dropped = 0;
  const keep = (d, side) => { dims.push(d); const b = dimBox(d, k); boxes.push(b); solid.push({side, dim: d, box: b, lines: dimLines(d, k).lines}); };

  if (on.has('dims-mine')) mine.forEach((m, i) => {
    const ends = [m.a, m.b].map(p => nearest(drawing, p, 0.05) || {p, kind: 'free', basis: 'estimated'}), [la, lb] = mineLine({...m, a: ends[0].p, b: ends[1].p}), value = Math.hypot(lb[0] - la[0], lb[1] - la[1]), way = value > 1e-9 ? [(lb[0] - la[0]) / value, (lb[1] - la[1]) / value] : [1, 0], basis = chainSays(drawing, ...ends, way) ?? worst(...ends.map(q => sureAlong(drawing, q, way)));
    const d = {layer: 'dims-mine', a: ends[0].p, b: ends[1].p, la, lb, value, text: label(value, basis, den), basis, mine: i};
    if (!shown(on, basis) || value < 0.5 / den) return;
    const w = textWidth(d.text, TYPE.dim), ang = dimAngle(d), up = above(ang);
    if (w + 5 > value * k) { d.at = along([(la[0] + lb[0]) / 2, (la[1] + lb[1]) / 2], up, (BASE + LINE * 0.6) / k); d.leader = true; }
    keep(d, null);
  });

  const all = drawing.chains.filter(c => on.has(c.layer)).map(c => read(c, drawing.bounds, den, on)).filter(Boolean);
  // ---- outside, lower tiers first, short rows before long ones
  const rows = [], drawn = new Set();
  const outer = all.filter(r => r.chain.out).sort((p, q) => p.chain.tier - q.chain.tier || (p.t1 - p.t0) - (q.t1 - q.t0));
  // the overall row wins over a chain that says the same thing
  const whole = new Set(outer.filter(r => r.chain.layer === 'dims-overall').map(r => sideOf(r) + r.key));
  for (const r of outer) {
    const {out, tier, layer} = r.chain, side = sideOf(r), key = side + r.key;
    if (drawn.has(key) || (layer !== 'dims-overall' && whole.has(key))) continue;
    const s = dot(above(r.angle), out) >= 0 ? 1 : -1, texts = (r.t1 - r.t0) * k >= 12 ? rowTexts(r, k, s) : null;
    if (!texts) { dropped += r.parts.length; continue; }
    drawn.add(key);
    const base = Math.max(...r.stops.map(q => dot(q.p, out))), x0 = r.t0 + 1 / k, x1 = r.t1 - 1 / k, N = [];
    const reach = (a, b) => {      // how far out this line lies, over the row's own length: [nearest, furthest] or null
      const ta = dot(a, r.e), tb = dot(b, r.e), na = dot(a, out), nb = dot(b, out), c = clipT(ta, 0, tb, 0, x0, -1, x1, 1);
      if (!c) return null;
      const p = na + (nb - na) * c[0], q = na + (nb - na) * c[1];
      return p < q ? [p, q] : [q, p];
    };
    const block = q => { if (q && q[1] > base + 0.01) N.push(q); }, span = (a, b) => block(reach(a, b));
    for (const g of sc.segs) if (!g.soft) span(g.a, g.b);
    for (const f of sc.fills) if (!f.soft) {   // a wall or a floor is solid all the way through, from the face the row starts at
      const cut = f.loops.flatMap(l => l.map((a, i) => reach(a, l[(i + 1) % l.length]))).filter(Boolean);
      if (cut.length) block([Math.min(...cut.map(c => c[0])), Math.max(...cut.map(c => c[1]))]);
    }
    let x = base + (FIRST + texts.inner) / k;
    for (const q of solid) {
      const c = corners(q.box); c.forEach((a, i) => span(a, c[(i + 1) % 4]));
      if (q.side === side) { const d = q.dim, ts = [dot(d.la, r.e), dot(d.lb, r.e)]; if (Math.min(...ts) < x1 && Math.max(...ts) > x0) x = Math.max(x, dot(d.la, out) + (q.outer + texts.inner + 3) / k); }
      else for (const [a, b] of q.lines) span(a, b);
    }
    const clear = from => { let p = from; for (const [n0, n1] of N) { if (n1 <= p - texts.inner / k) continue; if (n0 >= p + texts.outer / k) break; p = Math.max(p, n1 + (texts.inner + 3) / k); } return p; };
    N.sort((a, b) => a[0] - b[0]);
    x = clear(x);
    for (const q of rows) if (q.side === side && q.x > x && (q.x - x) * k < 40 && (q.t1 <= r.t0 + 1e-6 || q.t0 >= r.t1 - 1e-6) && Math.abs(clear(q.x) - q.x) < 1e-6) { x = q.x; break; }   // line up with a neighbour
    rows.push({side, x, t0: r.t0, t1: r.t1});
    const short = (x - base) * k > 60 && N.some(([n0, n1]) => n0 < x && (n1 - Math.max(n0, base)) * k > 12);
    const up = above(r.angle), on1 = p => along(p, out, x - dot(p, out));
    for (const o of texts.out) {
      const d = {layer, a: o.p.a.p, b: o.p.b.p, la: on1(o.p.a.p), lb: on1(o.p.b.p), value: o.p.value, text: o.p.text, basis: o.p.basis, ...(short ? {short} : {})};
      if (o.lv || Math.abs(o.at - o.c) > 0.01) { const m = along(d.la, r.e, (o.at / k) - dot(d.la, r.e)); d.at = along(m, up, o.n / k); if (o.leader) d.leader = true; }
      keep(d, side);
      solid[solid.length - 1].outer = texts.outer;
    }
  }

  // ---- inside a room, where the furniture lets it be read
  const rooms = rowsOnly ? [] : all.filter(r => !r.chain.out);      // rowsOnly: these don't change the bounds
  const beside = small && dims.some(d => d.layer === 'dims-heights');      // on a phone, ceiling heights down the side are enough
  const names = rooms.length ? layoutText(drawing, {layers: on, pxPerIn: k}).blocks.filter(b => b.room).map(b => b.box) : [];
  for (const r of rooms) {
    const up = above(r.angle), n0 = dot(r.stops[0].p, up), ends = [r.stops[0].p, r.stops[r.stops.length - 1].p], poly = pieceAt(sc.rooms.get(r.stops[0].id), [(ends[0][0] + ends[1][0]) / 2, (ends[0][1] + ends[1][1]) / 2]), offs = [n0];
    if (poly) {
      const ns = poly.flat().map(p => dot(p, up)), lo = Math.min(...ns), hi = Math.max(...ns);
      for (let i = 1; i < 16; i++) offs.push(lo + (hi - lo) * i / 16);
    } else for (const d of [16, -16, 30, -30]) offs.push(n0 + d / k);
    for (const p of r.parts) {
      const w = textWidth(p.text, TYPE.dim), len = p.value * k;
      if (w + 6 > len || (beside && r.chain.layer === 'dims-heights')) { dropped++; continue; }
      const at = n => q => along(q.p, up, n - dot(q.p, up));
      let best = null;
      for (const n of offs) {
        const la = at(n)(p.a), lb = at(n)(p.b);
        if (n !== n0) {      // still in the same room, still wall to wall
          if (poly ? !spans(poly, la, lb, r.e) : [0.05, 0.5, 0.95].some(f => { const q = along(la, r.e, p.value * f), o = along(q, up, n0 - n); return sc.near(Math.min(o[0], q[0]), Math.min(o[1], q[1]), Math.max(o[0], q[0]), Math.max(o[1], q[1])).some(g => g.hard && segCross(g.a, g.b, o, q)); })) continue;
        }
        let line = Math.abs(n - n0) * k / 60;
        const row = hull([la, lb]); for (const g of sc.near(row[0] - 3 / k, row[1] - 3 / k, row[2] + 3 / k, row[3] + 3 / k)) { if (g.hard || g.soft) continue; const x = clipT(dot(g.a, r.e), dot(g.a, up), dot(g.b, r.e), dot(g.b, up), dot(la, r.e) + 2 / k, n - 3 / k, dot(lb, r.e) - 2 / k, n + 3 / k); if (x) line += (x[1] - x[0]) * Math.hypot(g.b[0] - g.a[0], g.b[1] - g.a[1]) * k > 10 ? 2 : 0.15; }   // lying along an edge is worse than crossing one
        for (const q of solid) for (const [a, b] of q.lines) if (segCross(a, b, la, lb)) line += 0.3;
        if (best && line >= best.cost) continue;
        for (const f of [0.5, 0.35, 0.65, 0.22, 0.78]) {
          const c = dot(la, r.e) + p.value * f; if (Math.abs(f - 0.5) * len + w / 2 + 3 > len / 2) continue;
          const foot = along(along(la, r.e, c - dot(la, r.e)), up, BASE / k), box = boxAt(foot, r.angle, p.text, TYPE.dim, k), big = {...box, h: box.h + 2 / k};
          let cost = line + Math.abs(f - 0.5);
          if (cost >= (best?.cost ?? Infinity) || boxes.some(q => boxesTouch(q, big))) continue;
          if (names.some(q => boxesTouch(q, big) || segHitsBox(la, lb, q))) cost += 25;
          for (const q of solid) for (const [a, b] of q.lines) if (segHitsBox(a, b, big)) cost += 12;
          for (const q of boxes) if (segHitsBox(la, lb, q)) cost += 40;
          if (cost >= (best?.cost ?? Infinity)) continue;
          const u = under(sc, big); cost += u.n;
          if (small && (u.opening || crossesOpening(sc, la, lb))) continue;      // on a phone, no room size over a window: it is counted as left out
          if (u.hard || cost >= (best?.cost ?? Infinity)) continue;
          best = {cost, la, lb, at: f === 0.5 ? null : foot};
        }
      }
      if (!best || best.cost >= 40) { dropped++; continue; }
      keep({layer: r.chain.layer, a: best.la, b: best.lb, la: best.la, lb: best.lb, value: p.value, text: p.text, basis: p.basis, ...(best.at ? {at: best.at} : {})}, null);
    }
  }

  const marks = levelMarks(drawing, on, k, dims);
  const bounds = hull([[drawing.bounds[0], drawing.bounds[1]], [drawing.bounds[2], drawing.bounds[3]], ...solid.flatMap(q => [...corners(q.box), ...q.lines.flat()]), ...marks.flatMap(m => corners(m.box)), ...(sc.up && sc.ext[0] <= sc.ext[2] ? [[sc.ext[0], sc.ext[1]], [sc.ext[2], sc.ext[3]]] : [])]);
  return {dims, bounds, dropped};
}
const sideOf = r => r.chain.out.map(v => Math.round(v * 50)).join() + '|';
const segCross = (a, b, c, d) => { const s = (p, q, r) => (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]); return s(a, b, c) * s(a, b, d) < 0 && s(c, d, a) * s(c, d, b) < 0; };
// Is this line still wall to wall? Its ends lie on the room's outline and it doesn't leave the room between them.
function spans(poly, a, b, e) {
  const n = 9, eps = 0.5, L = dot([b[0] - a[0], b[1] - a[1]], e);
  for (let i = 0; i <= n; i++) if (!inside(poly, along(a, e, eps + (L - 2 * eps) * i / n))) return false;
  return !inside(poly, along(a, e, -eps)) && !inside(poly, along(b, e, eps));
}

// ---------------------------------------------------------------- heights at the left of a section or a side
function height({z, basis}) {      // above the model's zero: +9'-2", or 2'-0" down
  const e = isEstimate(basis), t = feet(Math.abs(z), {sign: e ? PM : ''});
  return Math.abs(z) < 1 / 32 ? `${e ? PM : ''}0'-0"` : z < 0 ? `${t} down` : e ? t : `+${t}`;
}
export function levelMarks(drawing, layers, k, dims = []) {
  const on = layerSet(drawing, layers), fs = TYPE.level;
  if (!drawing.levels?.length || !on.has('dims-heights')) return [];
  const [u0, , u1] = drawing.bounds, narrow = (u1 - u0) * k < SMALL;
  const left = Math.min(u0, scene(drawing, on).ext[0], ...dims.flatMap(d => [...corners(dimBox(d, k)).map(c => c[0]), d.la[0], d.lb[0]])) - 8 / k;
  const ls = drawing.levels.filter(l => shown(on, l.basis)).map(l => ({...l, y: l.v})).sort((a, b) => a.v - b.v), need = (fs + 3) / k;
  for (let i = 0; i < 60; i++) for (let j = 1; j < ls.length; j++) { const o = need - (ls[j].y - ls[j - 1].y); if (o > 1e-6) { ls[j].y += o / 2; ls[j - 1].y -= o / 2; } }
  return ls.filter(l => Math.abs(l.y - l.v) * k <= 24).map(l => {
    const text = narrow ? l.short || l.name : `${l.name}  ${height(l)}`, w = textWidth(text, fs) / k, jog = Math.abs(l.y - l.v) * k > 0.5 ? 10 / k : 0;
    return {text, basis: l.basis, line: [[left + 6 / k, l.v], [left, l.v], ...(jog ? [[left - jog, l.y]] : [])], at: [left - jog - 3 / k, l.y - fs * 0.36 / k], anchor: 'end', size: fs, box: {c: [left - jog - 3 / k - w / 2, l.y], w: w + 2 / k, h: fs / k, a: 0}};
  });
}

// ---------------------------------------------------------------- names, areas, tags and notes
const wrap = (text, px, max, bold) => { const out = []; for (const w of String(text).split(/\s+/)) { const l = out[out.length - 1]; if (l != null && textWidth(`${l} ${w}`, px, bold) <= max) out[out.length - 1] = `${l} ${w}`; else out.push(w); } return out; };
const middle = b => [b.reduce((s, l) => Math.max(s, l.w), 0), b.reduce((s, l) => s + l.h, 0)];

// blocks: [{lines: [{text, size, bold, basis, layer, id, dy}], at: [u, v] middle, box, room, tag, layer, id}]; dy: foot of the line below the middle, px
export function layoutText(drawing, {layers, pxPerIn: k, dims = []} = {}) {
  const on = layerSet(drawing, layers), sc = scene(drawing, on), taken = [...dims.map(d => dimBox(d, k)), ...levelMarks(drawing, on, k, dims).map(m => m.box)], lines = dims.flatMap(d => dimLines(d, k).lines), blocks = [];
  let dropped = 0;
  const prims = visible(drawing, on).filter(p => p.t === 'text'), groups = new Map();
  for (const p of prims) { const g = p.size === 'name' || p.size === 'area' ? `r/${p.room || p.id}/${p.at}` : `${p.size}/${groups.size}`; if (!groups.has(g)) groups.set(g, []); groups.get(g).push(p); }
  const order = {name: 0, area: 0, tag: 1, note: 2};
  for (const g of [...groups.values()].sort((a, b) => order[a[0].size] - order[b[0].size])) {
    const p = g[0], isRoom = order[p.size] === 0, poly = p.room && pieceAt(sc.rooms.get(p.room), p.at), fit = (p.fit ?? Infinity) * k;
    const build = scale => {      // the block's lines at one size
      const ls = [];
      for (const q of [...g].sort((a, b) => (b.size === 'name') - (a.size === 'name'))) {
        const size = Math.max(9, TYPE[q.size] * scale), bold = q.size === 'name' || q.size === 'tag', text = q.size === 'area' && isEstimate(q.basis) && !q.text.startsWith(PM) ? PM + q.text : q.text;
        for (const t of q.size === 'area' || q.size === 'tag' ? [text] : wrap(text, size, Math.min(fit - 6, q.size === 'note' ? 110 : 150), bold)) ls.push({text: t, size, bold, basis: q.basis, layer: q.layer, id: q.id, w: textWidth(t, size, bold), h: size * 1.18});
      }
      return ls;
    };
    let best = null;
    for (const scale of isRoom ? [1, 0.85, 0.7] : [1, 0.9]) {
      const ls = build(scale); let [w, h] = middle(ls);
      if (p.size === 'tag') { w = Math.max(w + 7, h + 5); h += 5; }
      if (w > fit + 1 && scale > 0.71) continue;
      if (w > fit + 1) break;
      const spots = [[p.at, 0]];
      if (poly) { const b = hull(poly.flat()), R = Math.max(b[2] - b[0], b[3] - b[1]); for (let i = 1; i < 12; i++) for (let j = 1; j < 12; j++) { const q = [b[0] + (b[2] - b[0]) * i / 12, b[1] + (b[3] - b[1]) * j / 12]; spots.push([q, Math.hypot(q[0] - p.at[0], q[1] - p.at[1]) / R * 9]); } }
      else for (const r of [0.6, 1.1]) for (const [x, y] of [[0, 1], [0, -1], [1, 0], [-1, 0]]) spots.push([[p.at[0] + x * r * w * 0.7 / k, p.at[1] + y * r * h / k], r]);
      spots.sort((a, b) => a[1] - b[1]);
      for (const [c, far] of spots) {
        if (best && far >= best.cost) break;
        const box = {c, w: (w + 4) / k, h: (h + 2) / k, a: 0};
        if (poly && !corners(box).every(q => inside(poly, q))) continue;
        if (taken.some(t => boxesTouch(t, box))) continue;
        let cost = far + (1 - scale) * 10;
        for (const [a, b] of lines) if (segHitsBox(a, b, box)) cost += 6;
        if (best && cost >= best.cost) continue;
        const u = under(sc, box); cost += u.n * (isRoom ? 1 : 0.4);
        if ((u.hard && p.size !== 'tag') || (best && cost >= best.cost)) continue;
        best = {cost, box, ls};
      }
      if (best && best.cost < 6) break;
    }
    if (!best && isRoom && g.length > 1) {      // no room for both: the name alone
      const name = g.find(q => q.size === 'name'), solo = name && layoutText({...drawing, prims: [...drawing.prims.filter(q => q.t !== 'text'), name]}, {layers: on, pxPerIn: k, dims}).blocks[0];
      if (solo && !taken.some(t => boxesTouch(t, solo.box))) { blocks.push(solo); taken.push(solo.box); dropped += 1; } else dropped += g.length;
      continue;
    }
    if (!best || (best.cost >= 6 && p.layer === 'stairs' && sc.up)) { dropped++; continue; }      // a stair's sizes only where no dimension line runs through them
    let y = best.ls.reduce((s, l) => s + l.h, 0) / 2;
    for (const l of best.ls) { y -= l.h; l.dy = y + l.size * 0.25; }
    blocks.push({lines: best.ls, at: best.box.c, box: best.box, room: p.room || null, tag: p.size === 'tag', layer: p.layer, id: p.id, change: p.change});
    taken.push(best.box);
  }
  return {blocks, dropped};
}

// ---------------------------------------------------------------- a drawing in a window
// The dimensions need the scale and the scale needs the room the dimensions take: go round until it settles.
//   fitDims(drawing, {layers, mine, den, width, height, pad = 12}) -> {pxPerIn, view, dims, bounds, dropped}
export function fitDims(drawing, {layers, mine, den, width, height, pad = 12}) {
  const w = Math.max(40, width - 2 * pad), h = Math.max(40, height - 2 * pad), size = b => Math.min(w / Math.max(1, b[2] - b[0]), h / Math.max(1, b[3] - b[1]));
  let k = size(drawing.bounds) * 0.85, lo = 0, got;
  for (let i = 0; i < 7; i++) {
    got = layoutDims(drawing, {layers, mine, den, pxPerIn: k, rowsOnly: true});
    const want = size(got.bounds);
    if (want >= k * 0.999) { lo = k; if (want < k * 1.02) break; k = (k + want) / 2; } else k = lo ? (lo + k) / 2 : want * 0.985;
  }
  if (size(got.bounds) < k * 0.999) k = lo || size(got.bounds) * 0.95;
  got = layoutDims(drawing, {layers, mine, den, pxPerIn: k});
  // On a small stage a smaller scale can stack the rows higher, so go down until it really is all on the page.
  for (let i = 0; i < 12 && size(got.bounds) < k * 0.999; i++) { k = Math.min(k * 0.94, Math.max(size(got.bounds), k * 0.8)); got = layoutDims(drawing, {layers, mine, den, pxPerIn: k}); }
  const b = got.bounds, cx = (b[0] + b[2]) / 2, cy = (b[1] + b[3]) / 2;
  return {pxPerIn: k, view: [cx - width / 2 / k, cy - height / 2 / k, cx + width / 2 / k, cy + height / 2 / k], ...got};
}
