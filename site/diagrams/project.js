// project.js: one view of a Model as flat geometry, a Drawing (contract.js). No DOM.
//
//   completeView(model, view) -> View                      fills what is missing, drops what doesn't exist; never throws
//   drawView(model, view, {quick, layers}) -> Drawing      quick: what the cut goes through and the levels, for dragging
//       layers: the Set of layers that are on. Every layer is in the Drawing either way, ready to be switched
//       on, but only what is on hides what is behind it: a sofa that is off leaves no gap in the skirting, and
//       with 'estimated' off nor does a guess. Left out, it is what the view shows at first (defaultLayers).
//   moveCut(model, view, [x, y]) -> View                   the same direction, through this point, kept inside the house
//   turnCut(model, view, degrees) -> View                  about its middle; catches on the walls' directions within 4 degrees
//
// A page frame F turns model points into page ones: u = p.r, v = p.u, w = p.a - w0, w away from the reader and 0 at the cut.

import {BASIS, KINDS, TYPE_LAYER, defaultLayers, isEstimate, viewKey, worst} from './contract.js';
import {hiddenLine, regions, sliceTriangles} from './hlr.js';
import {along, basisOf, boxOf, clipHalf, crossings, eraOf, facing, footprint, footprintOf, inPoly, inRoom, isPart, openingFrame, roomAxis, roomSize, roomWalls, roomZ, shownIn, signedArea, solids, uOf} from './model.js';

const BESIDE = 18, FRONT = 36, BELOW = 12;    // inches: of the next room beside a picked one; where a wall is looked at from; how far below the floor a plan sees
const HAIR = 0.01;                            // the cut sits this far past the number asked for, so a thing that ends exactly there is cut, always the same way
const r3 = v => Math.round(v * 1000) / 1000 || 0, P2 = p => [r3(p[0]), r3(p[1])], r4 = v => Math.round(v * 1e4) / 1e4 || 0;
const est = b => worst('estimated', b), pm = b => isEstimate(b) ? '±' : '';
const stop = (p, basis, id) => ({p: P2(p), basis, ...(id ? {id} : {})});
const grow = (b, k) => [b[0] - k, b[1] - k, b[2] + k, b[3] + k], lower = s => /[A-Z].*[A-Z]/.test(s) ? s : s.toLowerCase();   // a street's name keeps its capitals
const join = (...bs) => bs.filter(b => b && b[0] <= b[2]).reduce((m, b) => [Math.min(m[0], b[0]), Math.min(m[1], b[1]), Math.max(m[2], b[2]), Math.max(m[3], b[3])]);

// 12'-4 1/2", for the few heights written in a title or on a ceiling. The dimensions themselves are dims.js's.
export function inchText(v) {
  const s = Math.round(Math.abs(v) * 16), ft = Math.floor(s / 192), rest = s - ft * 192, whole = Math.floor(rest / 16); let n = rest % 16, d = 16;
  while (n && n % 2 === 0) { n /= 2; d /= 2; }
  const i = n ? `${whole ? whole + ' ' : ''}${n}/${d}` : `${whole}`;
  return (v < 0 ? '-' : '') + (ft ? `${ft}'-${n && !whole ? '0 ' : ''}${i}"` : `${i}"`);
}

// ---------------------------------------------------------------- views
const middle = ([a, b]) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
const roomsBox = rs => boxOf(rs.flatMap(r => r.poly));
const picked = (m, v) => v.rooms.map(id => m.by.rooms.get(id));
// the longest stretch of a line inside a box
function acrossBox(b, [x, y], [dx, dy]) {
  let t0 = -1e9, t1 = 1e9;
  for (const [p, d, lo, hi] of [[x, dx, b[0], b[2]], [y, dy, b[1], b[3]]]) { if (Math.abs(d) < 1e-9) continue; const a = (lo - p) / d, c = (hi - p) / d; t0 = Math.max(t0, Math.min(a, c)); t1 = Math.min(t1, Math.max(a, c)); }
  return t1 > t0 ? [[r4(x + dx * t0), r4(y + dy * t0)], [r4(x + dx * t1), r4(y + dy * t1)]] : null;
}
const cutBox = (m, rooms) => rooms.length ? grow(roomsBox(rooms), BESIDE) : grow(m.bounds, 12);
function freshCut(m, rooms) {
  if (!rooms.length && m.cuts[0]) return {cut: m.cuts[0].line.map(p => [...p]), look: m.cuts[0].look};
  const b = rooms.length ? roomsBox(rooms) : m.bounds, c = [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2], e = rooms.length ? roomAxis(m, rooms[0]) : [m.turn.c, -m.turn.s || 0];
  const n = [-e[1] || 0, e[0]], span = d => Math.abs((b[2] - b[0]) * d[0]) + Math.abs((b[3] - b[1]) * d[1]);
  return {cut: acrossBox(cutBox(m, rooms), c, span(n) > span(e) ? n : e) || [[b[0], c[1]], [b[2], c[1]]], look: 'left'};
}
const goodCut = c => Array.isArray(c) && c.length === 2 && c.every(p => Array.isArray(p) && Number.isFinite(p[0]) && Number.isFinite(p[1])) && Math.hypot(c[1][0] - c[0][0], c[1][1] - c[0][1]) > 1;

export function completeView(m, view) {
  const q = view && typeof view === 'object' ? view : {}, era = q.era === 'both' && m.eras.length > 1 ? 'both' : m.eras.some(e => e.id === q.era) ? q.era : m.era;
  let kind = KINDS.includes(q.kind) ? q.kind : 'plan', rooms = [...new Set(Array.isArray(q.rooms) ? q.rooms : [])].map(id => m.by.rooms.get(id)).filter(r => r && (era === 'both' || eraOf(r, era)));   // a room of another version isn't in this one
  const home = m.storeys.reduce((a, b) => Math.abs(b.z) < Math.abs(a.z) ? b : a), asked = m.by.storeys.get(q.storey);
  if (kind === 'side' || kind === 'above') rooms = [];
  if (asked && rooms.some(r => r.storey === asked.id)) rooms = rooms.filter(r => r.storey === asked.id);
  else if (asked && kind !== 'wall') rooms = [];
  else if (rooms.length) rooms = rooms.filter(r => r.storey === rooms[0].storey);
  if (kind === 'wall') { if (!rooms.length) rooms = [m.rooms.find(r => r.storey === (asked || home).id && (era === 'both' || eraOf(r, era))) || m.rooms.find(r => era === 'both' || eraOf(r, era))].filter(Boolean); rooms = rooms.slice(0, 1); if (!rooms.length) kind = 'plan'; }
  const storey = (rooms.length ? m.by.storeys.get(rooms[0].storey) : asked) || home;
  const v = {kind, detail: m.object ? 'object' : kind === 'side' || kind === 'above' ? 'outside' : rooms.length ? 'room' : kind === 'section' ? 'house' : 'floor'};
  if (kind === 'plan' || kind === 'ceiling' || rooms.length) v.storey = storey.id;
  v.rooms = rooms.map(r => r.id);
  if (kind === 'plan') v.at = Number.isFinite(q.at) && q.at > 0 ? q.at : storey.cut;
  if (kind === 'section') {
    const fresh = freshCut(m, rooms), hits = c => { const l = Math.hypot(c[1][0] - c[0][0], c[1][1] - c[0][1]), d = [(c[1][0] - c[0][0]) / l, (c[1][1] - c[0][1]) / l]; return !rooms.length || rooms.some(r => crossings(r, c[0], d).length); };
    const own = goodCut(q.cut) && hits(q.cut);
    v.cut = own ? q.cut.map(p => [p[0], p[1]]) : fresh.cut;
    v.look = ['left', 'right'].includes(q.look) ? q.look : own ? 'left' : fresh.look;
  }
  if (kind === 'wall') { const ws = roomWalls(m, rooms[0].id); v.wall = ws.some(w => w.i === q.wall) ? q.wall : ws[0].i; }
  if (kind === 'side') v.side = m.sides.some(s => s.id === q.side) ? q.side : m.sides[0].id;
  if (era != null) v.era = era;
  return v;
}

export function moveCut(m, view, [x, y]) {
  const v = completeView(m, {...view, kind: 'section'}), [a, b] = v.cut, l = Math.hypot(b[0] - a[0], b[1] - a[1]), n = [-(b[1] - a[1]) / l, (b[0] - a[0]) / l];
  const box = v.rooms.length ? roomsBox(picked(m, v)) : m.bounds, ks = [[0, 1], [2, 1], [2, 3], [0, 3]].map(([i, j]) => box[i] * n[0] + box[j] * n[1]);
  const k = Math.max(Math.min(...ks) + 1, Math.min(Math.max(...ks) - 1, x * n[0] + y * n[1])) - (a[0] * n[0] + a[1] * n[1]);
  return {...v, cut: v.cut.map(p => [r4(p[0] + n[0] * k), r4(p[1] + n[1] * k)])};
}
export function turnCut(m, view, degrees) {
  const v = completeView(m, {...view, kind: 'section'}), [a, b] = v.cut, was = Math.atan2(b[1] - a[1], b[0] - a[0]) * 180 / Math.PI, mid = middle(v.cut);
  let to = was + degrees; const off = (p, q) => ((p - q) % 180 + 270) % 180 - 90;    // between two lines, whichever way they run
  const ways = m.walls.flatMap(w => { const k = Math.atan2(w.e[1], w.e[0]) * 180 / Math.PI; return [k, k + 90]; });
  if (!ways.length) ways.push(-m.frame.turn, 90 - m.frame.turn);
  const near = t => ways.reduce((s, k) => Math.abs(off(k, t)) < Math.abs(s) ? off(k, t) : s, 90), snap = near(to);
  if (Math.abs(snap) <= 4 && !(Math.abs(degrees) < 4 && Math.abs(near(was)) < 0.01)) to += snap;   // small steps can leave a wall's direction
  const d = [Math.cos(to * Math.PI / 180), Math.sin(to * Math.PI / 180)].map(c => Math.abs(c) < 1e-9 ? 0 : c), cut = acrossBox(cutBox(m, picked(m, v)), mid, d);
  return {...v, cut: cut || v.cut};
}

// ---------------------------------------------------------------- solids to prims
const POCHE = new Set(['walls', 'structure', 'roof']), FLAT = new Set(['ground', 'paving', 'lot']);
const fillOf = t => t.glass ? 'glass' : t.kind === 'item' && FLAT.has(t.type) ? 'ground' : POCHE.has(t.layer) ? 'poche' : 'thing';
const PEN = t => POCHE.has(t.layer) ? 'cut' : t.kind === 'opening' ? 'object' : 'profile';

function clipSeg(a, b, [u0, v0, u1, v1]) {
  let t0 = 0, t1 = 1; const dx = b[0] - a[0], dy = b[1] - a[1];
  for (const [p, q] of [[-dx, a[0] - u0], [dx, u1 - a[0]], [-dy, a[1] - v0], [dy, v1 - a[1]]]) { if (Math.abs(p) < 1e-12) { if (q < 0) return null; } else { const t = q / p; if (p < 0) t0 = Math.max(t0, t); else t1 = Math.min(t1, t); } }
  return (t1 - t0) * Math.hypot(dx, dy) > 0.02 ? [[a[0] + dx * t0, a[1] + dy * t0], [a[0] + dx * t1, a[1] + dy * t1]] : null;
}
const clipLoop = (l, [u0, v0, u1, v1]) => { if (l.every(p => p[0] >= u0 && p[0] <= u1 && p[1] >= v0 && p[1] <= v1)) return l; return clipHalf(clipHalf(clipHalf(clipHalf(l, 1, 0, u0), -1, 0, -u1), 0, 1, v0), 0, -1, -v1); };

// Which edge of which opening a line on a wall is: the jamb, the sill, the head. So a hole's outline is the
// opening's (its id, how sure we are of that side) and not the wall's.
function holeEdges(S, F) {
  const by = new Map();
  for (const o of S.m.openings) {
    const how = S.show(o); if (!how || !o.wall) continue;
    const f = S.m.by.walls.get(o.wall), at = (u, k) => { const [x, y] = along(f, u, k); return [x * F.r[0] + y * F.r[1], x * F.u[0] + y * F.u[1]]; };
    (by.get(o.wall) || by.set(o.wall, []).get(o.wall)).push({o, how, f, c: o.u.map(u => [at(u, -f.t / 2), at(u, f.t / 2)])});
  }
  const near = (a, b) => Math.abs(a - b) < 0.06;
  return (wall, a, b) => {
    for (const {o, how, f, c} of by.get(wall) || []) {
      const hit = field => ({id: o.id, basis: field === 'u' ? worst(o.basis_of?.u || o.basis) : basisOf(o, field), how});
      if (F.flat) {
        if (o.z[0] >= F.z || o.z[1] <= F.z) continue;
        const [pa, pb] = [a, b].map(p => uOf(f, p[0] * F.r[0] + p[1] * F.u[0], p[0] * F.r[1] + p[1] * F.u[1]));
        if (o.u.some(u => near(pa[0], u) && near(pb[0], u))) return hit('u');
        if (near(pa[1], pb[1]) && Math.min(pa[0], pb[0]) > o.u[0] - 0.06 && Math.max(pa[0], pb[0]) < o.u[1] + 0.06) return {id: o.id, basis: o.basis, how};
      } else {
        const us = c.flat().map(p => p[0]), lo = Math.min(...us), hi = Math.max(...us);
        if (near(a[0], b[0]) && Math.min(a[1], b[1]) > o.z[0] - 0.06 && Math.max(a[1], b[1]) < o.z[1] + 0.06 && us.some(u => near(u, a[0])) && Math.abs(f.e[0] * F.r[0] + f.e[1] * F.r[1]) > 0.02) return hit('u');
        if (near(a[1], b[1]) && Math.min(a[0], b[0]) > lo - 0.06 && Math.max(a[0], b[0]) < hi + 0.06) { if (near(a[1], o.z[0])) return hit('sill'); if (near(a[1], o.z[1])) return hit('head'); }
      }
    }
    return null;
  };
}

// Everything solid in a view. keep(thing): is it in this view at all. clip: the page box. caps come back too, for whoever needs to know what was cut.
function scene(S, F, {keep = () => true, clip, far, solidCaps}) {
  const {m, show, on, quick} = S, shown = t => on.has(t.layer) && (on.has('estimated') || !isEstimate(t.basis)), {T, things} = solids(m), both = S.v.era === 'both', last = both ? m.eras.at(-1).id : S.v.era, first = m.eras[0]?.id;
  const fills = [], lines = [], drawn = new Set(), wallCaps = [], edge = holeEdges(S, F), dot = (a, x, y, z) => a[0] * x + a[1] * y + a[2] * z;
  const inView = t => {   // by its box: not in front of the cut, not off the page
    const b = t.box; let w1 = -Infinity, w0 = Infinity, u0 = Infinity, u1 = -Infinity, v0 = Infinity, v1 = -Infinity;
    for (let k = 0; k < 8; k++) { const x = b[k & 1 ? 3 : 0], y = b[k & 2 ? 4 : 1], z = b[k & 4 ? 5 : 2], w = dot(F.a, x, y, z) - F.w0, u = dot(F.r, x, y, z), v = dot(F.u, x, y, z); w1 = Math.max(w1, w); w0 = Math.min(w0, w); u0 = Math.min(u0, u); u1 = Math.max(u1, u); v0 = Math.min(v0, v); v1 = Math.max(v1, v); }
    return w1 > 0 && (!quick || w0 < 0) && !(w0 > (far ?? Infinity)) && u1 >= clip[0] && u0 <= clip[2] && v1 >= clip[1] && v0 <= clip[3];
  };
  const project = list => {
    let n = 0; for (const t of list) n += t.t1 - t.t0;
    const tris = new Float64Array(n * 9), ids = new Uint32Array(n), [rx, ry, rz] = F.r, [ux, uy, uz] = F.u, [ax, ay, az] = F.a; let k = 0;
    for (const t of list) for (let i = t.t0; i < t.t1; i++) {
      const q = i * 9;
      if (quick) { const s = c => ax * T[q + c] + ay * T[q + c + 1] + az * T[q + c + 2] >= F.w0; const a = s(0); if (a === s(3) && a === s(6)) continue; }
      for (let c = 0; c < 9; c += 3) { const x = T[q + c], y = T[q + c + 1], z = T[q + c + 2]; tris[k * 9 + c] = rx * x + ry * y + rz * z; tris[k * 9 + c + 1] = ux * x + uy * y + uz * z; tris[k * 9 + c + 2] = ax * x + ay * y + az * z - F.w0; }
      ids[k++] = t.i;
    }
    return k === n ? {tris, ids} : {tris: tris.subarray(0, k * 9), ids: ids.subarray(0, k)};
  };
  const put = (t, a, b, w, change, tag) => {
    const s = clipSeg(a, b, clip); if (!s) return;
    const how = change || (tag?.how === 'new' ? 'new' : undefined);
    lines.push({t: 'line', layer: tag ? 'openings' : t.layer, id: tag?.id ?? t.id, basis: tag?.basis ?? t.basis, w, pts: s.map(P2), ...(how ? {change: how} : {})});
  };
  const outline = (parts, change, dashOnly) => {   // the edge of what is cut, walls of one material as one
    for (const {pts, tags} of regions(parts)) pts.forEach((p, i) => {
      const t = tags[i], q = pts[(i + 1) % pts.length]; if (!t || (fillOf(t) === 'ground' && q[0] >= p[0])) return;   // of the ground, only its top
      const tag = t.kind === 'wall' ? edge(t.id, p, q) : null; put(t, p, q, dashOnly ? 'object' : PEN(t), change, tag);
    });
  };
  const run = (list, wants, change) => {
    if (!list.length || !list.some(wants)) return;
    const input = project(list), solo = list.every(wants);
    const r = quick ? {caps: sliceTriangles(input.tris, input.ids), lines: []}
      : hiddenLine(input, {bounds: clip, far, solidCaps, group: i => things[i].group || i, only: solo ? null : i => wants(things[i])});
    const groups = new Map();
    for (const c of r.caps) {
      const t = things[c.id]; if (!wants(t)) continue;
      const mine = change || (both && t.only ? null : S.show(t.ref) === 'new' ? 'new' : undefined);
      drawn.add(t);
      if (t.kind === 'wall') wallCaps.push({t, loops: c.loops});
      if (change === 'gone') { outline([{loops: c.loops, tag: t}], 'gone', true); continue; }
      let loops = c.loops;
      if (mine === null) loops = eraWall(t, c.loops);
      else if (loops.length > 1) loops = regions([{loops}]).map(l => l.pts);
      pushFill(t, loops, mine || undefined);
      const key = `${t.group || t.i}/${mine || ''}`; (groups.get(key) || groups.set(key, {parts: [], change: mine || undefined}).get(key)).parts.push({loops, tag: t});
    }
    for (const g of groups.values()) outline(g.parts, g.change);
    for (const l of r.lines) { const t = things[l.id]; if (t.type === 'tree' && l.weight !== 'profile') continue; drawn.add(t);   // a tree is its outline
      put(t, l.a, l.b, l.weight, change || (S.show(t.ref) === 'new' ? 'new' : undefined), t.kind === 'wall' ? edge(t.id, l.a, l.b) : null); }
  };
  const pushFill = (t, loops, change) => { if (t.layer === 'context' && S.v.kind === 'side') return;   // a neighbour is an outline over the house, not a blank
    const l = loops.map(l => clipLoop(l, clip).map(P2)).filter(l => l.length > 2); if (l.length) fills.push({t: 'fill', layer: t.layer, id: t.id, basis: t.basis, loops: l, fill: fillOf(t), ...(change ? {change} : {})}); };
  // Before and after together, a wall whose openings change: what stays is filled as usual, what is built and what is taken out each on their own
  const eraWall = (t, loops) => {
    const old = things.find(o => o.kind === 'wall' && o.id === t.id && o.only?.includes(first) && o !== t); if (!old) return loops;
    const was = sliceTriangles(...Object.values(project([old]))).flatMap(c => c.loops), parts = [{loops, tag: t}, {loops: was, tag: t, set: 1}];
    const add = regions(parts, (a, b) => a && !b), off = regions(parts, (a, b) => b && !a);
    pushFill(t, add.map(l => l.pts), 'new');
    for (const {pts, tags} of off) pts.forEach((p, i) => tags[i] && put(t, p, pts[(i + 1) % pts.length], 'object', 'gone', null));
    return regions(parts, (a, b) => a && b).map(l => l.pts);
  };
  const live = (t, era) => !t.only || era == null || t.only.includes(era);
  const now = things.filter(t => { const s = show(t.ref); return s && s !== 'gone' && live(t, last) && keep(t) && inView(t); });
  const main = now.filter(shown); run(main, () => true);
  if (!quick && main.length < now.length) run(now, t => !shown(t));
  if (both && !quick) { const then = things.filter(t => { const s = show(t.ref); return s && s !== 'new' && live(t, first) && keep(t) && inView(t); }); run(then, t => show(t.ref) === 'gone', 'gone'); }
  const order = ['ground', 'thing', 'glass', 'poche']; fills.sort((a, b) => order.indexOf(a.fill) - order.indexOf(b.fill));
  return {prims: [...fills, ...lines], drawn, wallCaps};
}

// ---------------------------------------------------------------- shared pieces of a drawing
const text = (layer, t, at, words, size, more = {}) => ({t: 'text', layer, id: t.id, basis: t.basis, at: P2(at), text: words, size, ...more});
const line = (layer, t, basis, w, pts, more = {}) => ({t: 'line', layer, id: t.id ?? null, basis, w, pts: pts.map(P2), ...more});
const changed = (S, t) => { const s = S.show(t); return s === 'new' || s === 'gone' ? {change: s} : {}; };
function areaWords(m, r) { const s = roomSize(m, r.id); return `${pm(s.basis)}${Math.round(s.area)} sq ft${r.area_stated ? ` (${r.area_stated} stated)` : ''}`; }
const matching = (S, ok) => S.m.linework.find(l => l.view.kind === S.v.kind && ok(l.view) && (l.view.era == null || l.view.era === S.v.era));
const readable = l => l.prims.map(p => ({id: null, basis: 'unknown', ...p}));

// Turns the parts of a view into a Drawing.
function finish(S, F, {title, subtitle, bounds, prims, chains = [], levels = [], notes = []}) {
  const ids = new Map(); for (const p of prims) if (p.id != null && p.t !== 'text') ids.set(`${p.layer === 'openings' || p.layer === 'swings' ? 'o' : p.fill === 'room' ? 'r' : ''}/${p.id}`, worst(ids.get(`${p.layer}/${p.id}`) || 'measured', p.basis));
  const counts = {}; for (const b of BASIS) { const n = [...ids.values()].filter(x => x === b).length; if (n) counts[b] = n; }
  const all = [...notes, ...toleranceNotes(S, prims)];
  if (counts.unknown) all.push('How this was measured is not recorded');
  if (!S.m.walls.length && !S.m.object) all.push('Wall thickness is not in the data');
  if (!S.m.openings.length && S.m.walls.length) all.push('Openings are not in the data');
  if (!S.m.rooms.length && !S.m.object) all.push('Rooms are not in the data');
  // a name stays only while the thing it names is drawn
  const seen = new Set(prims.filter(p => p.t !== 'text' && S.on.has(p.layer)).map(p => p.id)); prims = prims.filter(p => p.t !== 'text' || p.layer !== 'labels' || seen.has(p.id));
  const origin = F.a.map((a, i) => r3(a * F.w0)), sure = {};      // openings whose sides, sill or head are less sure than the rest
  for (const o of S.m.openings) if (o.basis_of && ids.has(`o/${o.id}`)) { const e = openingFrame(S.m, o).e; sure[o.id] = {e: [F.r, F.u].map(a => r3(a[0] * e[0] + a[1] * e[1])), u: basisOf(o, 'u'), sill: basisOf(o, 'sill'), head: basisOf(o, 'head'), mid: r3((o.z[0] + o.z[1]) / 2)}; }
  return {v: 1, view: S.v, key: viewKey(S.v), title, subtitle, bounds: bounds.map(r3), page: {right: F.r.map(r3), up: F.u.map(r3), away: F.a.map(r3), origin},
    prims, chains: stackTiers(chains.filter(c => tidyStops(c))), levels, notes: [...new Set([...all, ...S.m.notes])], counts, sure, quick: !!S.quick};
}
// How close the measured things in this drawing are good to, where the data says ("tol").
function toleranceNotes(S, prims) {
  const seen = new Set(prims.filter(p => p.t !== 'text' && S.on.has(p.layer)).map(p => p.id)), by = new Map();
  for (const t of [...S.m.rooms, ...S.m.walls, ...S.m.openings, ...S.m.stairs, ...S.m.items]) if (t.tol > 0 && !isEstimate(t.basis) && seen.has(t.id)) { const k = r3(t.tol); by.set(k, [...by.get(k) || [], t.name || t.tag || t.id]); }
  return [...by].sort((a, b) => b[0] - a[0]).map(([tol, l]) => { const names = [...new Set(l)]; return `Good to about ${inchText(tol)}, however fine the numbers look: ${names.slice(0, 4).join('; ')}${names.length > 4 ? ` and ${names.length - 4} more` : ''}`; });
}
// Chains pushed off the same way never share a row where they would run into each other.
function stackTiers(chains) {
  const rows = [];
  for (const c of chains.filter(c => c.out).sort((a, b) => a.tier - b.tier)) {
    const at = c.stops.map(s => s.p[0] * c.dir[0] + s.p[1] * c.dir[1]), lo = Math.min(...at) * 1, hi = Math.max(...at), way = c.out.map(v => Math.round(v * 20)).join(), flip = c.dir[0] + c.dir[1] < -1e-6;
    const [a, b] = flip ? [-hi, -lo] : [lo, hi];
    while (rows.some(r => r.way === way && r.tier === c.tier && r.a < b - 1 && r.b > a + 1)) c.tier++;
    rows.push({way, tier: c.tier, a, b});
  }
  return chains;
}
// Stops in order, no two on one spot; a chain needs two.
function tidyStops(c) {
  const at = s => s.p[0] * c.dir[0] + s.p[1] * c.dir[1];
  c.dir = c.dir.map(r3); if (c.out) c.out = c.out.map(r3);
  c.stops.sort((a, b) => at(a) - at(b));
  c.stops = c.stops.reduce((l, s) => { const p = l.at(-1); if (p && at(s) - at(p) < 0.05) { if (BASIS.indexOf(s.basis) < BASIS.indexOf(p.basis)) l[l.length - 1] = s; } else l.push(s); return l; }, []);
  return c.stops.length > 1;
}
const ceilingNote = (m, rs) => { const l = rs.filter(r => roomZ(m, r).ceiling == null).map(r => r.name); return l.length ? [`Ceiling height not recorded: ${l.join(', ')}`] : []; };

// ---------------------------------------------------------------- plans
function planFrame(m, z, up) { const {c, s} = m.turn; return {r: [c, -s || 0, 0], u: [s, c, 0], a: [0, 0, up ? 1 : -1], w0: up ? z : -z, z, flat: true}; }

function drawPlan(S) {
  const {m, v, show, quick} = S, up = v.kind === 'ceiling', s = m.by.storeys.get(v.storey), at = up ? s.cut : v.at, cz = s.z + at + (up ? HAIR : -HAIR), F = planFrame(m, cz, up);
  const page = ([x, y]) => [x * F.r[0] + y * F.r[1], x * F.u[0] + y * F.u[1]], turn = ([x, y]) => page([x, y]), pageBox = b => boxOf([[b[0], b[1]], [b[3], b[1]], [b[3], b[4]], [b[0], b[4]]].map(page));
  const one = v.rooms.length > 0, rooms = one ? picked(m, v) : m.rooms.filter(r => r.storey === s.id && show(r)), indoor = rooms.filter(r => !r.outdoor);
  const foot = footprint(m, cz, v.era).map(l => ({pts: l.pts.map(page), tags: l.tags})), polys = new Map(rooms.map(r => [r, r.poly.map(page)]));
  const roof = roomTop(m, s, rooms), near = t => t.box[2] < cz && t.box[5] > s.z - BELOW;
  const boxes = [...polys.values()].map(boxOf);
  if (!one) boxes.push(...foot.map(l => boxOf(l.pts)), ...solids(m).things.filter(t => show(t.ref) && (m.object ? isPart(m, t) : ['exterior', 'stairs', 'roof'].includes(t.layer) && near(t))).map(t => pageBox(t.box)));
  if (!boxes.length) boxes.push(...m.openings.filter(o => o.line).map(o => boxOf(o.line.map(page))), pageBox([m.bounds[0], m.bounds[1], 0, m.bounds[2], m.bounds[3], 0]));
  let bounds = one ? grow(join(...boxes), BESIDE) : join(...boxes);
  const own = matching(S, l => l.storey === s.id), clip = one ? bounds : grow(bounds, 24);
  const open = o => o.swing && o.type === 'door' && o.z[0] < cz && o.z[1] > cz;
  const mine = t => !t.room || !one || v.rooms.includes(t.room), prims = [], chains = [];
  const keep = t => t.kind !== 'stair' && mine(t) && !(t.kind === 'opening' && (up || open(t.ref))) && !(one && (t.layer === 'site' || t.layer === 'context' || t.layer === 'roof')) &&
    !(up && (t.layer === 'furniture' || t.layer === 'site' || t.layer === 'context' || t.type === 'slab' || t.type === 'roof'));

  for (const r of rooms) prims.push({t: 'fill', layer: 'structure', id: r.id, basis: r.basis, loops: [r.poly, ...r.holes.map(h => signedArea(h) > 0 ? [...h].reverse() : h)].map(l => l.map(p => P2(page(p)))), fill: 'room', edges: r.poly.map((_, i) => r.open.includes(i) ? est(r.basis) : r.basis), ...changed(S, r)});
  if (own) { prims.push(...readable(own)); if (own.bounds) bounds = own.bounds; }
  else prims.push(...scene(S, F, {keep, clip, far: up ? roof - cz + 2 : at + BELOW}).prims);
  const whole = m.object && cz >= m.z[1] - HAIR;   // nothing of the thing is above the cut
  const base = {title: one ? `${rooms.map(r => r.name).join(', ')}, ${up ? 'ceiling' : 'plan'}` : m.object ? whole ? 'From above' : 'Cut level, from above' : `${s.name} ${up ? 'ceiling plan' : 'plan'}`, subtitle: up ? 'What is overhead, laid out like the floor plan' : whole ? 'Looking straight down, nothing cut' : `Cut ${inchText(at)} above the floor, looking down`, bounds, prims, chains, notes: up ? ceilingNote(m, rooms) : []};
  if (quick) return finish(S, F, base);

  // with no walls at this height, the rooms' own outlines
  if (!foot.length && !own) for (const r of rooms) r.poly.forEach((p, i) => { const o = r.open.includes(i); prims.push(line('walls', r, o ? est(r.basis) : r.basis, o ? 'fine' : 'object', [p, r.poly[(i + 1) % r.poly.length]].map(page))); });
  else for (const r of rooms) r.poly.forEach((p, i) => { const q = r.poly[(i + 1) % r.poly.length]; if (r.open.includes(i) && !r.outdoor && !rooms.some(o => o.id < r.id && o.open.some(k => samePair(o.poly[k], o.poly[(k + 1) % o.poly.length], p, q)))) prims.push(line('names', r, est(r.basis), 'fine', [p, q].map(page), {dash: 'centre'})); });
  const openings = m.openings.filter(o => show(o) && o.z[0] < cz && o.z[1] > cz && (!one || touches(m, o, rooms)));
  for (const o of openings) {
    const f = openingFrame(m, o), more = changed(S, o);
    if (!o.wall) for (const u of o.u) prims.push(line('openings', o, basisOf(o, 'u'), 'object', [along(f, u, -f.t / 2), along(f, u, f.t / 2)].map(page), more));
    if (open(o) && !up) prims.push(...leaves(o, f, page, more));
  }
  const over = up ? [] : m.items.filter(i => show(i) && i.shapes.length && i.box[2] >= cz && i.box[2] < roof && !['roof', 'site', 'context', ...(m.object ? [] : ['exterior'])].includes(i.layer) && !['slab', 'ceiling'].includes(i.type) && (one ? i.room ? v.rooms.includes(i.room) : overlap(pageBox(i.box), bounds) && i.layer === 'structure' : i.storey === s.id || i.layer === 'structure'));
  for (const i of over) for (const l of regions([{loops: i.shapes.map(shadow).map(l => l.map(page)), tag: i}])) for (const p of clipRing(l.pts, clip)) prims.push(line(i.layer === 'services' ? 'services' : 'overhead', i, i.basis, 'symbol', p.pts, {dash: 'overhead', ...(p.close ? {close: true} : {}), ...changed(S, i)}));
  if (!up) prims.push(...stairPrims(S, s, cz, page, one ? bounds : null));

  // names go where there is least under them; dimensions keep off the names
  const things = m.items.filter(i => show(i) && show(i) !== 'gone' && i.shapes.length && isPart(m, i) && i.storey === s.id && mine(i) && (up ? i.box[5] > cz : i.box[2] < cz));
  const named = new Map(), avoid = [...things, ...(up ? m.items.filter(i => i.layer === 'services' && show(i) && i.storey === s.id) : [])].map(i => pageBox(i.box));
  for (const r of rooms) {
    const p = polys.get(r), b = boxOf(p), W = Math.min(72, (b[2] - b[0]) * 0.62), H = Math.min(26, (b[3] - b[1]) * 0.3), c = roomy(p, r.holes.map(h => h.map(page)), avoid, W, H), z = roomZ(m, r);
    named.set(r, [c[0] - W / 2, c[1] - H / 2, c[0] + W / 2, c[1] + H / 2]);
    const more = {room: r.id, fit: r3(spanAt(p, c)), ...changed(S, r)};
    prims.push(text('names', r, c, r.label, 'name', more));
    if (!up) prims.push({...text('areas', r, c, areaWords(m, r), 'area', more), basis: roomSize(m, r.id).basis});
    else if (z.ceiling != null) prims.push({...text('dims-heights', r, c, `${pm(z.ceilingBasis)}${inchText(z.ceiling)} ceiling`, 'area', more), basis: z.ceilingBasis});
  }
  const spots = [];
  for (const i of [...things, ...over.filter(i => i.layer === 'fixtures'), ...(up ? m.items.filter(i => i.layer === 'services' && show(i) && i.storey === s.id && mine(i)) : [])]) {
    const b = pageBox(i.box), tries = [0.5, 0.25, 0.75].map(k => b[2] - b[0] > b[3] - b[1] ? [b[0] + (b[2] - b[0]) * k, (b[1] + b[3]) / 2] : [(b[0] + b[2]) / 2, b[1] + (b[3] - b[1]) * k]), c = tries.find(p => spots.every(q => Math.abs(p[1] - q[1]) > 12 || Math.abs(p[0] - q[0]) > 40));
    if (c) { spots.push(c); prims.push(text('labels', i, c, i.label || i.name, 'note', {fit: r3(b[2] - b[0]), ...changed(S, i)})); }
  }
  const loops = foot.map(l => l.pts), outside = p => !loops.some(l => signedArea(l) > 0 && inPoly(l, ...p)) && !indoor.some(r => inPoly(polys.get(r), ...p));
  for (const o of openings) if (o.tag) { const f = openingFrame(m, o), u = (o.u[0] + o.u[1]) / 2, k = f.t / 2 + 9, side = outside(page(along(f, u, k + 4))) ? 1 : outside(page(along(f, u, -k - 4))) ? -1 : o.swing?.into === 'left' ? -1 : 1; prims.push(text('tags', o, page(along(f, u, k * side)), o.tag, 'tag', changed(S, o))); }

  // ---- what to dimension
  const edges = rooms.length === 1 && one, angled = [];
  for (const r of rooms) if (edges) edgeChains(S, r, turn, openings, chains); else {
    const e = roomAxis(m, r), n = [-e[1] || 0, e[0]], ctr = middle([[...r.poly.reduce((a, p) => [Math.min(a[0], p[0] * e[0] + p[1] * e[1]), Math.min(a[1], p[0] * n[0] + p[1] * n[1])], [1e9, 1e9])], [...r.poly.reduce((a, p) => [Math.max(a[0], p[0] * e[0] + p[1] * e[1]), Math.max(a[1], p[0] * n[0] + p[1] * n[1])], [-1e9, -1e9])]]);
    const size = roomSize(m, r.id), no = named.get(r);
    for (const [d, across, half, mid] of [[e, n, size.d / 2, ctr], [n, e, size.w / 2, ctr]]) {
      const base = [e[0] * mid[0] + n[0] * mid[1], e[1] * mid[0] + n[1] * mid[1]];
      // only from a wall to one it is square to: across a slanted wall the number would depend on where the line is
      const square = k => { if (k == null) return true; const p = r.poly[k], q = r.poly[(k + 1) % r.poly.length]; return Math.abs((q[0] - p[0]) * d[0] + (q[1] - p[1]) * d[1]) < 0.09 * Math.hypot(q[0] - p[0], q[1] - p[1]); };
      const options = [-0.6, 0.6, -0.4, 0.4, -0.76, 0.76, -0.2, 0.2].flatMap((k, i) => crossings(r, [base[0] + across[0] * half * k, base[1] + across[1] * half * k], d).filter(x => square(x.e0) && square(x.e1)).map(x => {
        const o = [base[0] + across[0] * half * k, base[1] + across[1] * half * k], a = [o[0] + d[0] * x.t0, o[1] + d[1] * x.t0], b = [o[0] + d[0] * x.t1, o[1] + d[1] * x.t1], hitsName = clipSeg(page(a), page(b), no);
        const m2 = page(middle([a, b])), busy = avoid.some(q => m2[0] > q[0] - 8 && m2[0] < q[2] + 8 && m2[1] > q[1] - 4 && m2[1] < q[3] + 4);
        return {a, b, x, score: (x.t1 - x.t0) - (hitsName ? 1000 : 0) - (busy ? 3 : 0) - i * 0.2};
      }));
      const w = options.sort((p, q) => q.score - p.score)[0]; if (!w) { if (!angled.includes(r.name)) angled.push(r.name); continue; }
      const side = k => k == null || !r.open.includes(k) ? r.basis : est(r.basis);
      chains.push({layer: 'dims-rooms', dir: turn(d), out: null, tier: 0, stops: [stop(page(w.a), side(w.x.e0), r.id), stop(page(w.b), side(w.x.e1), r.id)]});
    }
  }
  if (angled.length) base.notes.push(`Its walls are not square to each other, so pick it on its own to see how long each one is: ${angled.join(', ')}`);
  if (!edges) for (const w of m.walls.filter(w => show(w) && show(w) !== 'gone')) {
    const ops = openings.filter(o => o.wall === w.id && show(o) !== 'gone'); if (!ops.length) continue;
    const mid = (ops[0].u[0] + ops[0].u[1]) / 2, k = w.t / 2, out = outside(page(along(w, mid, k + 6))) ? 1 : outside(page(along(w, mid, -k - 6))) ? -1 : 0, face = out ? k * out : k + 8;
    chains.push({layer: 'dims-openings', dir: turn(w.e), out: out ? turn(w.l.map(x => x * out)) : null, tier: 0, stops: [stop(page(along(w, 0, face)), w.basis, w.id), ...ops.flatMap(o => o.u.map(u => stop(page(along(w, u, face)), basisOf(o, 'u'), o.id))), stop(page(along(w, w.L, face)), w.basis, w.id)]});
  }
  if (!one) chains.push(...outsideChains(foot.length ? foot : [...indoor.map(r => ({pts: polys.get(r), tags: r.poly.map((_, i) => ({id: r.id, basis: r.open.includes(i) ? est(r.basis) : r.basis}))}))]));
  for (const i of things) chains.push(...itemChains(i, page));
  if (m.object) chains.push(...sizeChains(S, F, solids(m).things));
  return finish(S, F, base);
}

const roomTop = (m, s, rooms) => rooms.length ? Math.max(...rooms.map(r => roomZ(m, r).top)) : roomZ(m, {storey: s.id}).top;
const overlap = (a, b) => a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1];
const nearPt = (p, q, e = 0.5) => Math.abs(p[0] - q[0]) < e && Math.abs(p[1] - q[1]) < e;
const samePair = (a, b, p, q) => (nearPt(a, p) && nearPt(b, q)) || (nearPt(a, q) && nearPt(b, p));
// What a solid covers from above.
export function shadow(s) {
  if (s.poly) return s.poly;
  const p = []; for (let i = 0; i + 2 < s.v.length; i += 3) p.push([s.v[i], s.v[i + 1]]);   // a mesh: the hull is enough for a dashed line
  p.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const half = l => { const o = []; for (const q of l) { while (o.length > 1 && (o.at(-1)[0] - o.at(-2)[0]) * (q[1] - o.at(-2)[1]) - (o.at(-1)[1] - o.at(-2)[1]) * (q[0] - o.at(-2)[0]) <= 0) o.pop(); o.push(q); } o.pop(); return o; };
  return [...half(p), ...half([...p].reverse())];
}
function clipRing(pts, clip) {
  if (pts.every(p => p[0] >= clip[0] && p[0] <= clip[2] && p[1] >= clip[1] && p[1] <= clip[3])) return [{pts, close: true}];
  return pts.map((p, i) => clipSeg(p, pts[(i + 1) % pts.length], clip)).filter(Boolean).map(s => ({pts: s}));
}
// How wide a room is at a spot, across the page.
function spanAt(poly, [u, v]) { const x = crossings({poly, holes: []}, [u, v], [1, 0]).find(x => x.t0 <= 0 && x.t1 >= 0); return x ? x.t1 - x.t0 : 0; }
// The spot in a room with the least under a name of this size, near its middle when that is free.
function roomy(poly, holes, avoid, W, H) {
  const b = boxOf(poly), c = [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2], room = {poly, holes}, N = 14; let best = null;
  for (let i = 1; i < N; i++) for (let j = 1; j < N; j++) {
    const u = b[0] + (b[2] - b[0]) * i / N, v = b[1] + (b[3] - b[1]) * j / N; if (!inRoom(room, u, v)) continue;
    let s = Math.hypot((u - c[0]) / (b[2] - b[0]), (v - c[1]) / (b[3] - b[1]));
    for (const [x, y] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) if (!inRoom(room, u + x * W / 2, v + y * H / 2)) s += 1;
    for (const a of avoid) { const w = Math.min(a[2], u + W / 2) - Math.max(a[0], u - W / 2), h = Math.min(a[3], v + H / 2) - Math.max(a[1], v - H / 2); if (w > 0 && h > 0) s += 0.25 + w * h / (W * H); }
    if (!best || s < best.s - 1e-9) best = {s, p: [u, v]};
  }
  return best?.p || c;
}

// Doors drawn standing open: the leaf, and the arc it swings through.
function leaves(o, f, page, more) {
  const W = o.u[1] - o.u[0], into = o.swing.into === 'left' ? 1 : -1, out = [], b = o.swing.basis || o.basis;
  for (const h of o.swing.hinge === 'both' ? ['start', 'end'] : [o.swing.hinge]) {
    const R = o.swing.hinge === 'both' ? W / 2 : W, u = h === 'start' ? o.u[0] : o.u[1], dir = h === 'start' ? 1 : -1, k = into * f.t / 2, T = Math.min(1.75, R / 8);
    const c = page(along(f, u, k)), tip = page(along(f, u, k + into * R)), shut = page(along(f, u + dir * R, k)), A = p => Math.atan2(p[1] - c[1], p[0] - c[0]) * 180 / Math.PI;
    let a0 = A(tip), a1 = A(shut); if (((a1 - a0) % 360 + 360) % 360 > 180) [a0, a1] = [a1, a0]; if (a1 < a0) a1 += 360;
    out.push(line('openings', o, b, 'object', [[u, k], [u + dir * T, k], [u + dir * T, k + into * R], [u, k + into * R]].map(([x, y]) => page(along(f, x, y))), {close: true, ...more}),
      {t: 'arc', layer: 'swings', id: o.id, basis: b, w: 'symbol', c: P2(c), r: r3(R), a0: r3(a0), a1: r3(a1), ...more});
  }
  return out;
}

// ---------------------------------------------------------------- stairs on a plan
// From the walking line, the width and the count of risers: no solids needed. Where the line bends there is a landing.
export function stairRuns(st) {
  const p = st.path, n = p.length - 1, L = p.slice(1).map((q, i) => Math.hypot(q[0] - p[i][0], q[1] - p[i][1])), w = st.width / 2;
  const runs = L.map((l, i) => { const a = i ? w : 0, b = l - (i < n - 1 ? w : 0); return {i, a, b, len: b - a, d: [(p[i + 1][0] - p[i][0]) / l, (p[i + 1][1] - p[i][1]) / l]}; });
  const guess = st.tread || Math.max(6, runs.reduce((s, r) => s + Math.max(0, r.len), 0) / Math.max(1, st.risers - 1)), used = runs.filter((r, i) => n === 1 || r.len > guess * 0.6);
  const treads = Math.max(0, st.risers - used.length), total = used.reduce((s, r) => s + r.len, 0) || 1; let left = treads, k = 0;
  used.forEach((r, i) => { r.treads = i === used.length - 1 ? left : Math.min(left, Math.round(treads * r.len / total)); left -= r.treads; });
  const lines = [];
  for (const r of used) for (let j = 0; j <= r.treads; j++) { const t = r.a + (r.treads ? r.len * j / r.treads : 0), c = [p[r.i][0] + r.d[0] * t, p[r.i][1] + r.d[1] * t]; k++; lines.push({c, d: r.d, k, on: r.i + t / (L[r.i] || 1)}); }
  return {lines, runs};   // lines[k - 1]: the k-th riser, its middle, the way up
}
function stairZ(m, st) { return st.z || [m.by.storeys.get(st.from)?.z, m.by.storeys.get(st.to)?.z].map((z, i, l) => z ?? (l[1 - i] ?? 0) + (i ? 1 : -1) * 7.5 * st.risers); }
function stairPrims(S, s, cz, page, clip) {
  const {m, show} = S, out = [], ups = [], list = m.stairs.filter(show).map(st => ({st, z: stairZ(m, st)})).filter(({z}) => z[0] < cz && z[1] > s.z - BELOW);
  for (const {st, z} of list.sort((a, b) => b.z[1] - a.z[1])) {
    const up = z[1] > cz, {lines} = stairRuns(st), w = st.width / 2, p = st.path, more = changed(S, st), rise = (z[1] - z[0]) / st.risers;
    const add = (pts, pen, extra = {}) => { for (const q of clip ? pts.slice(1).map((b, i) => clipSeg(pts[i], b, clip)).filter(Boolean) : [pts]) out.push(line('stairs', st, st.basis, pen, q, {...extra, ...more})); };
    // the two long sides, mitred at the bends
    const off = k => p.map((q, i) => { const a = p[i - 1], b = p[i + 1], n = (x, y) => { const l = Math.hypot(y[0] - x[0], y[1] - x[1]); return [-(y[1] - x[1]) / l, (y[0] - x[0]) / l]; }, n0 = a && n(a, q), n1 = b && n(q, b), t = n0 && n1 ? [n0[0] + n1[0], n0[1] + n1[1]] : n0 || n1, g = n0 && n1 ? 2 / Math.max(0.2, t[0] ** 2 + t[1] ** 2) : 1; return [q[0] + t[0] * k * g, q[1] + t[1] * k * g]; });
    // how far along the walking line the plan cuts it: riser k takes you from z0 + (k - 1) rise to z0 + k rise
    const kCut = up ? (cz - z[0]) / rise : Infinity, cutAt = up ? lines.findIndex(l => l.k > kCut) : -1, stopOn = cutAt < 0 ? Infinity : lines[cutAt].on;
    const covered = c => ups.some(u => inPoly(u, ...c)), sides = [off(w), off(-w)];
    for (const l of lines) { const a = [l.c[0] - l.d[1] * w, l.c[1] + l.d[0] * w], b = [l.c[0] + l.d[1] * w, l.c[1] - l.d[0] * w]; if (!covered(l.c)) add([a, b].map(page), 'object', l.on >= stopOn ? {dash: 'overhead'} : {}); }
    for (const side of sides) for (let i = 0; i + 1 < side.length; i++) {
      if (covered(middle([side[i], side[i + 1]]))) continue;
      const k = Math.max(0, Math.min(1, stopOn - i)), c = [side[i][0] + (side[i + 1][0] - side[i][0]) * k, side[i][1] + (side[i + 1][1] - side[i][1]) * k];
      if (k > 0) add([side[i], c].map(page), 'object'); if (k < 1) add([c, side[i + 1]].map(page), 'object', {dash: 'overhead'});
    }
    let mine = null;
    if (up && cutAt >= 0) {   // the break: a slanted line with a kink in it
      const l = lines[cutAt], q = (a, b) => page([l.c[0] + l.d[0] * a - l.d[1] * b, l.c[1] + l.d[1] * a + l.d[0] * b]);
      add([q(-5, w + 2), q(-1, 3), q(-4, 1), q(4, -1), q(1, -3), q(5, -w - 2)], 'symbol');
      const i = Math.min(p.length - 2, Math.floor(l.on)), t = l.on - i, end = k => [sides[k][i][0] + (sides[k][i + 1][0] - sides[k][i][0]) * t, sides[k][i][1] + (sides[k][i + 1][1] - sides[k][i][1]) * t];
      mine = [...sides[0].slice(0, i + 1), end(0), end(1), ...sides[1].slice(0, i + 1).reverse()];
    }
    // the way to walk, from this floor
    const walk = (up ? p : [...p].reverse()).map(page), cutP = up && cutAt > 0 ? page(lines[cutAt - 1].c) : null, path = cutP ? [...p.slice(0, Math.floor(stopOn) + 1).map(page), cutP] : walk, n = path.length, d = n > 1 ? Math.hypot(path[n - 1][0] - path[n - 2][0], path[n - 1][1] - path[n - 2][1]) : 0;
    if (d > 1 && !covered(middle([p[0], p[1]]))) {
      const e = [(path[n - 1][0] - path[n - 2][0]) / d, (path[n - 1][1] - path[n - 2][1]) / d], q = path[n - 1], h = Math.min(6, w / 2);
      add(path, 'symbol'); add([[q[0] - e[0] * h - e[1] * h / 2, q[1] - e[1] * h + e[0] * h / 2], q, [q[0] - e[0] * h + e[1] * h / 2, q[1] - e[1] * h - e[0] * h / 2]], 'symbol');
      const f = [(path[1][0] - path[0][0]) || 0, (path[1][1] - path[0][1]) || 0], fl = Math.hypot(...f) || 1, a = [path[0][0] - f[0] / fl * 8, path[0][1] - f[1] / fl * 8];
      if (!clip || inPoly([[clip[0], clip[1]], [clip[2], clip[1]], [clip[2], clip[3]], [clip[0], clip[3]]], ...a)) out.push(text('stairs', st, a, `${up ? 'Up' : 'Down'} ${pm(basisOf(st, 'risers'))}${st.risers}`, 'note', {fit: st.width, ...more}));
    }
    if (mine) ups.push(mine);   // the next flight up stands over this one
  }
  return out;
}

// ---------------------------------------------------------------- what to dimension on a plan
// The walls behind an edge of a room: they run the same way, just outside it, at the room's height.
function wallsBehind(m, r, i, show) {
  const a = r.poly[i], b = r.poly[(i + 1) % r.poly.length], L = Math.hypot(b[0] - a[0], b[1] - a[1]), e = [(b[0] - a[0]) / L, (b[1] - a[1]) / L], out = [e[1], -e[0]], z = roomZ(m, r);
  return m.walls.filter(w => {
    if (!show(w) || w.z[0] > z.top - 1 || Math.max(w.z[1], ...(w.top || []).map(p => p[1])) < z.floor + 1 || Math.abs(w.e[0] * e[1] - w.e[1] * e[0]) > 0.09) return false;
    const k = uOf(w, a[0] + out[0] * 3 + e[0] * L / 2, a[1] + out[1] * 3 + e[1] * L / 2)[1], u = [a, b].map(p => uOf(w, ...p)[0]);
    return Math.abs(k) < w.t / 2 + 3 && Math.min(w.L, Math.max(...u)) - Math.max(0, Math.min(...u)) > 1;
  });
}
function touches(m, o, rooms) {   // is this opening in a wall of one of these rooms?
  const f = openingFrame(m, o), u = (o.u[0] + o.u[1]) / 2, k = f.t / 2 + 4;
  return [k, -k].some(k => { const [x, y] = along(f, u, k); return rooms.some(r => inRoom(r, x, y)); });
}
// One room: every wall's length outside it, with the windows and doors in that wall nearer in.
function edgeChains(S, r, turn, openings, chains) {
  const {m, show} = S, n = r.poly.length, seen = [], page = turn, side = i => r.open.includes((i + n) % n) ? est(r.basis) : r.basis;
  const order = [...r.poly.keys()].sort((a, b) => r.open.includes(a) - r.open.includes(b));
  for (const i of order) {
    const a = r.poly[i], b = r.poly[(i + 1) % n], L = Math.hypot(b[0] - a[0], b[1] - a[1]); if (L < 0.5) continue;
    const e = [(b[0] - a[0]) / L, (b[1] - a[1]) / L], out = [e[1], -e[0]], at = t => page([a[0] + e[0] * t, a[1] + e[1] * t]), t0 = a[0] * e[0] + a[1] * e[1];
    const walls = new Set(wallsBehind(m, r, i, show).map(w => w.id)), ops = openings.filter(o => walls.has(o.wall) && show(o) !== 'gone').map(o => { const f = openingFrame(m, o); return {o, t: o.u.map(u => { const p = along(f, u); return Math.max(0, Math.min(L, p[0] * e[0] + p[1] * e[1] - t0)); }).sort((x, y) => x - y)}; }).filter(x => x.t[1] - x.t[0] > 0.5);
    const ends = [stop(at(0), side(i - 1), r.id), stop(at(L), side(i + 1), r.id)];
    if (ops.length) chains.push({layer: 'dims-openings', dir: page(e), out: page(out), tier: 0, stops: [ends[0], ...ops.flatMap(({o, t}) => t.map(t => stop(at(t), worst(basisOf(o, 'u')), o.id))), ends[1]]});
    if (seen.some(s => Math.abs(s.e[0] + e[0]) + Math.abs(s.e[1] + e[1]) < 0.01 && Math.abs(s.t0 + t0 + s.L) < 0.05 + Math.abs(s.L - L) && Math.abs(s.L - L) < 0.05)) continue;   // the wall opposite says the same
    seen.push({e, t0, L}); chains.push({layer: 'dims-rooms', dir: page(e), out: page(out), tier: 1, stops: ends});
  }
}
// The whole house: its length and width, and on each side where the outline steps in or out or turns a corner.
function outsideChains(loops) {
  const outer = loops.filter(l => signedArea(l.pts) > 0), out = []; if (!outer.length) return out;
  const E = outer.flatMap(({pts, tags}) => pts.map((p, i) => ({a: p, b: pts[(i + 1) % pts.length], t: tags[i] || {basis: 'estimated'}}))), b = boxOf(E.map(e => e.a)), seen = [];
  // the corners at x along axis k: as sure as the wall whose face is there, which is the one that runs across the axis
  const sure = (k, x) => {
    const at = E.filter(e => Math.abs(e.a[k] - x) < 0.05 || Math.abs(e.b[k] - x) < 0.05), face = at.filter(e => Math.abs(e.b[k] - e.a[k]) < 0.1 * Math.hypot(e.b[0] - e.a[0], e.b[1] - e.a[1]));
    return (face.length ? face : at).map(e => e.t.face || e.t.basis).sort((p, q) => BASIS.indexOf(p) - BASIS.indexOf(q))[0] || 'estimated';
  };
  for (const [k, side, o] of [[0, -1, [0, -1]], [1, 1, [1, 0]], [0, 1, [0, 1]], [1, -1, [-1, 0]]]) {   // k: the axis measured along; side: which side it is seen from
    const j = 1 - k, pt = (x, y) => k ? [y, x] : [x, y], dir = k ? [0, 1] : [1, 0], steps = [];
    const xs = [...new Set(E.map(e => r3(e.a[k])))].sort((p, q) => p - q).filter((x, i, l) => !i || x - l[i - 1] > 0.05);
    const face = (x, mid) => { let best = null; for (const e of E) { const lo = Math.min(e.a[k], e.b[k]), hi = Math.max(e.a[k], e.b[k]); if (lo < mid && hi > mid) { const g = (e.b[j] - e.a[j]) / (e.b[k] - e.a[k]), y = e.a[j] + g * (mid - e.a[k]); if (!best || y * side > best.m * side) best = {m: y, y: e.a[j] + g * (x - e.a[k]), g}; } } return best; };
    xs.forEach((x, i) => {
      const l = i && face(x, (xs[i - 1] + x) / 2), r = i + 1 < xs.length && face(x, (x + xs[i + 1]) / 2);
      if (l && r && Math.abs(l.y - r.y) < 3 && Math.abs(Math.atan(l.g) - Math.atan(r.g)) < 0.09) return;
      if (l || r) steps.push([x, l && r ? side < 0 ? Math.min(l.y, r.y) : Math.max(l.y, r.y) : (l || r).y]);
    });
    // of corners closer than 3" (a skewed wall's own thickness, a jog) one is enough
    let last = -Infinity; const stops = steps.filter(([x], i) => { const ok = i === 0 || i === steps.length - 1 || (x - last > 3 && steps.at(-1)[0] - x > 3); if (ok) last = x; return ok; }), key = stops.map(s => r3(s[0])).join();
    if (stops.length > 2 && !seen.includes(key)) { seen.push(key); out.push({layer: 'dims-overall', dir, out: o, tier: 1, stops: stops.map(([x, y]) => stop(pt(x, y), sure(k, x)))}); }
    if (o[1] === -1 || o[0] === 1) { const y = side < 0 ? b[j] : b[j + 2]; out.push({layer: 'dims-overall', dir, out: o, tier: 2, stops: [stop(pt(b[k], y), sure(k, b[k])), stop(pt(b[k + 2], y), sure(k, b[k + 2]))]}); }
  }
  return out;
}
// A diagram of a thing: how big all of it is, along the bottom and, from above, up the side. Each end is as sure as the part that reaches it.
function sizeChains(S, F, things) {
  const {T} = solids(S.m), out = [], ends = [F.r, F.u].map(d => {
    const e = [{x: Infinity}, {x: -Infinity}];
    for (const t of things) {
      const how = S.show(t.ref); if (!how || how === 'gone' || !isPart(S.m, t)) continue;
      let lo = Infinity, hi = -Infinity; for (let q = t.t0 * 9; q < t.t1 * 9; q += 3) { const x = T[q] * d[0] + T[q + 1] * d[1] + T[q + 2] * d[2]; if (x < lo) lo = x; if (x > hi) hi = x; }
      for (const [k, x] of [[0, lo], [1, hi]]) { const by = k ? x - e[k].x : e[k].x - x; if (by > 0.05 || (by > -0.05 && BASIS.indexOf(t.basis) < BASIS.indexOf(e[k].basis))) e[k] = {x: by > 0 ? x : e[k].x, basis: t.basis, id: t.id}; }
    }
    return e;
  }), [[u0, u1], [v0, v1]] = ends;
  if (u0.x > u1.x) return out;
  out.push({layer: 'dims-overall', dir: [1, 0], out: [0, -1], tier: 1, stops: [stop([u0.x, v0.x], u0.basis, u0.id), stop([u1.x, v0.x], u1.basis, u1.id)]});
  if (F.flat) out.push({layer: 'dims-overall', dir: [0, 1], out: [1, 0], tier: 1, stops: [stop([u1.x, v0.x], v0.basis, v0.id), stop([u1.x, v1.x], v1.basis, v1.id)]});
  return out;
}
// The page box of the parts this version has, down to the floor: another version's parts don't make room for themselves.
function partsBox(S, F, us) {
  const b = [Infinity, S.m.storeys[0].z, -Infinity, -Infinity];
  for (const t of solids(S.m).things) if (S.show(t.ref) && isPart(S.m, t)) for (const [i, j] of [[0, 1], [3, 1], [3, 4], [0, 4]]) { const u = t.box[i] * F.r[0] + t.box[j] * F.r[1]; b[0] = Math.min(b[0], u); b[1] = Math.min(b[1], t.box[2]); b[2] = Math.max(b[2], u); b[3] = Math.max(b[3], t.box[5]); }
  return b[0] < b[2] ? b : [us[0], S.m.z[0], us[1], S.m.z[1]];
}
// A thing's own width and depth, square to itself.
function itemChains(i, page) {
  const pts = i.shapes.flatMap(shadow), first = shadow(i.shapes[0]), long = first.map((p, k) => { const q = first[(k + 1) % first.length]; return [q[0] - p[0], q[1] - p[1]]; }).reduce((a, b) => Math.hypot(...b) > Math.hypot(...a) + 1e-6 ? b : a), l = Math.hypot(...long);
  if (l < 1e-6) return [];
  const e = first.length > 8 ? [1, 0] : [long[0] / l, long[1] / l], n = [-e[1] || 0, e[0]], b = boxOf(pts.map(p => [p[0] * e[0] + p[1] * e[1], p[0] * n[0] + p[1] * n[1]])), at = (u, v) => page([e[0] * u + n[0] * v, e[1] * u + n[1] * v]);
  if (Math.min(b[2] - b[0], b[3] - b[1]) < 1) return [];
  const v = b[1] + (b[3] - b[1]) * 0.3, u = b[0] + (b[2] - b[0]) * 0.2;
  return [{layer: 'dims-items', dir: page(e), out: null, tier: 0, stops: [stop(at(b[0], v), i.basis, i.id), stop(at(b[2], v), i.basis, i.id)]}, {layer: 'dims-items', dir: page(n), out: null, tier: 0, stops: [stop(at(u, b[1]), i.basis, i.id), stop(at(u, b[3]), i.basis, i.id)]}];
}

// ---------------------------------------------------------------- upright views
const uprightFrame = (d, w0) => ({r: [d[1], -d[0] || 0, 0], u: [0, 0, 1], a: [d[0], d[1], 0], w0});
const across = d => p => p[0] * d[1] - p[1] * d[0];
function levelsOf(m, show, [lo, hi], storeys, ground) {
  const out = [], add = (z, name, basis, short = name) => { if (z >= lo - 0.01 && z <= hi + 0.01 && !out.some(l => Math.abs(l.z - z) < 0.05)) out.push({v: r3(z), name, short, z: r3(z), basis}); };
  if (ground) add(ground.z, 'Ground', ground.basis);
  for (const l of m.levels) if (show(l)) add(l.z, l.name, l.basis, l.short);
  for (const s of storeys) { add(s.z, s.name, s.basis, s.short); if (s.ceiling != null) add(s.z + s.ceiling, `${s.short} ceiling`, basisOf(s, 'ceiling'), 'Ceiling'); }
  return out.sort((a, b) => a.v - b.v);
}
function groundOf(m, show) { const g = m.items.find(i => i.type === 'ground' && show(i) && i.shapes.length); return g && g.shapes.every(s => s.z && typeof s.z[1] === 'number') ? {z: g.box[5], basis: g.basis} : null; }
// The highest wall or roof whose place on the page is within these bounds
function topOf(S, F, [u0, u1]) {
  let best = null;
  for (const t of solids(S.m).things) {
    if (!S.show(t.ref) || S.show(t.ref) === 'gone' || (S.m.object ? !isPart(S.m, t) : t.layer !== 'walls' && t.layer !== 'roof')) continue;
    const us = [[0, 1], [3, 1], [3, 4], [0, 4]].map(([i, j]) => t.box[i] * F.r[0] + t.box[j] * F.r[1]); if (Math.min(...us) > u1 - 0.1 || Math.max(...us) < u0 + 0.1) continue;
    if (!best || t.box[5] > best.z + 0.01) best = {z: t.box[5], basis: t.ref.basis};
  }
  return best;
}
const heights = (levels, u, tier = 0, out = [1, 0]) => ({layer: 'dims-heights', dir: [0, 1], out, tier, stops: levels.map(l => stop([u, l.v], l.basis))});

function openingBox(m, o, d) { const f = openingFrame(m, o), us = o.u.flatMap(u => [along(f, u, -f.t / 2), along(f, u, f.t / 2)]).map(across(d)); return [Math.min(...us), o.z[0], Math.max(...us), o.z[1]]; }

function drawSection(S) {
  const {m, v, show, quick} = S, [a, b] = v.cut, L = Math.hypot(b[0] - a[0], b[1] - a[1]), e = [(b[0] - a[0]) / L, (b[1] - a[1]) / L], k = v.look === 'right' ? -1 : 1, d = [-e[1] * k || 0, e[0] * k || 0];
  const F = uprightFrame(d, a[0] * d[0] + a[1] * d[1] + HAIR), U = across(d), one = v.rooms.length > 0, rooms = (one ? picked(m, v) : m.rooms).filter(show), ground = groundOf(m, show);
  // rooms the cut goes through, each stretch of them
  const cuts = rooms.flatMap(r => { const z = roomZ(m, r); return crossings(r, a, e).filter(x => x.t1 > 0 && x.t0 < L).map(x => {
    const side = i => i == null || !r.open.includes(i) ? r.basis : est(r.basis), p = [[x.t0, side(x.e0)], [x.t1, side(x.e1)]].map(([t, basis]) => ({u: U([a[0] + e[0] * t, a[1] + e[1] * t]), basis})).sort((p, q) => p.u - q.u);
    return {r, z, p};
  }); });
  const us = [U(a), U(b)].sort((p, q) => p - q), zs = cuts.flatMap(c => [c.z.floor, c.z.top]);
  const bounds = one && cuts.length ? [Math.max(us[0], Math.min(...cuts.map(c => c.p[0].u)) - BESIDE), Math.min(...zs) - 12, Math.min(us[1], Math.max(...cuts.map(c => c.p[1].u)) + BESIDE), Math.max(...zs) + 12]
    : m.object ? partsBox(S, F, us) : [us[0], Math.min(m.z[0], ground ? ground.z - 8 : Infinity), us[1], m.z[1]];
  const clip = [bounds[0], bounds[1] - 0.01, bounds[2], bounds[3] + 0.01], own = matching(S, l => (l.storey == null || l.storey === v.storey) && sameCut(l, v)), prims = [], chains = [];
  const {prims: solid, drawn, wallCaps} = own ? {prims: readable(own), drawn: new Set(), wallCaps: []} : scene(S, F, {clip, keep: t => !(one && (t.layer === 'site' || t.layer === 'context' || (!POCHE.has(t.layer) && (t.box[2] > bounds[3] - 12.5 || t.box[5] < bounds[1] + 12.5))))});
  if (!quick) for (const c of cuts) prims.push({t: 'fill', layer: 'structure', id: c.r.id, basis: c.r.basis, loops: [[[c.p[0].u, c.z.floor], [c.p[1].u, c.z.floor], [c.p[1].u, c.z.top], [c.p[0].u, c.z.top]].map(P2)], fill: 'room', edges: [c.z.floorBasis, c.p[1].basis, c.z.ceilingBasis, c.p[0].basis], ...changed(S, c.r)});
  const inRoomZ = p => p.t !== 'line' || p.w === 'cut' || !one || !cuts.length || (Math.max(...p.pts.map(q => q[1])) > bounds[1] + 12.05 && Math.min(...p.pts.map(q => q[1])) < bounds[3] - 12.05);   // past the floor or the ceiling only what is cut
  prims.push(...solid.filter(inRoomZ));
  const known = m.cuts.find(c => c.look === v.look && nearPt(c.line[0], a, 0.1) && nearPt(c.line[1], b, 0.1)), way = facing(m, d);
  const storeys = one ? [m.by.storeys.get(v.storey)] : m.storeys, levels = levelsOf(m, show, [bounds[1], bounds[3]], storeys, one ? null : ground), top = one ? null : topOf(S, F, us);
  if (one && cuts.length) { levels.length = 0; const z = cuts[0].z; levels.push({v: r3(z.floor), name: 'Floor', z: r3(z.floor), basis: z.floorBasis}); if (z.ceiling != null) levels.push({v: r3(z.top), name: 'Ceiling', z: r3(z.top), basis: z.ceilingBasis}); }
  if (top && !levels.some(l => Math.abs(l.z - top.z) < 0.05)) levels.push({v: r3(top.z), name: m.object ? 'Top' : 'Top of the building', short: 'Top', z: r3(top.z), basis: top.basis});
  const flat = m.stairs.filter(st => show(st) && !st.shapes?.length);
  const base = {title: one ? `${rooms.map(r => r.name).join(', ')}, section` : known ? `Section ${known.id}` : 'Section', subtitle: [known?.name, way && `${known ? 'looking' : 'Looking'} toward the ${lower(way)}`].filter(Boolean).join(', '), bounds, prims, chains, levels, notes: [...ceilingNote(m, [...new Set(cuts.map(c => c.r))]), ...flat.length && !one ? [`Not drawn in a section, its treads are not in the data: ${flat.map(st => st.name || st.id).join(', ')}`] : []]};
  if (quick) return finish(S, F, base);

  // where no slab is drawn, the room's own floor and ceiling; a ceiling nobody recorded is a dashed stand-in
  const slabs = prims.filter(p => p.t === 'fill' && p.layer === 'structure' && p.fill === 'poche'), solidAt = (x, y) => slabs.some(p => { let c = false; for (const l of p.loops) if (inPoly(l, x, y)) c = !c; return c; });
  const busy = [...drawn].filter(t => t.kind === 'opening' || t.layer === 'furniture' || t.layer === 'fixtures').map(t => { const us = [[0, 1], [3, 1], [3, 4], [0, 4]].map(([i, j]) => U([t.box[i], t.box[j]])); return [Math.min(...us), t.box[2], Math.max(...us), t.box[5]]; });
  const width = c => c.p[1].u - c.p[0].u, widest = c => Math.max(...cuts.filter(k => k.r === c.r).map(width));
  for (const c of cuts) {
    const mid = (c.p[0].u + c.p[1].u) / 2, ends = z => [[c.p[0].u, z], [c.p[1].u, z]];
    if (!solidAt(mid, c.z.floor - 0.5)) prims.push(line('structure', c.r, c.z.floorBasis, 'profile', ends(c.z.floor)));
    if (!solidAt(mid, c.z.top + 0.5)) prims.push(line('structure', c.r, c.z.ceilingBasis, 'profile', ends(c.z.top)));
    if (!m.walls.length) c.p.forEach(q => prims.push(line('walls', c.r, q.basis, 'object', [[q.u, c.z.floor], [q.u, c.z.top]])));
    const wide = c.p[1].u - c.p[0].u, tall = c.z.top - c.z.floor, more = {room: c.r.id, fit: r3(wide), ...changed(S, c.r)};
    // a room cut in several pieces is named in the widest, and again only in a piece at least a third as wide
    if (wide >= widest(c) / 3) prims.push(text('names', c.r, roomy([[c.p[0].u, c.z.floor], [c.p[1].u, c.z.floor], [c.p[1].u, c.z.top], [c.p[0].u, c.z.top]], [], busy, Math.min(66, wide * 0.6), 14), c.r.label, 'name', more));
    const h = c.z.floor + tall * 0.82;
    chains.push({layer: 'dims-rooms', dir: [1, 0], out: one ? [0, -1] : null, tier: 0, stops: c.p.map(q => stop([q.u, one ? c.z.floor : h], q.basis, c.r.id))});
    if (c.z.ceiling != null) { const u = one ? c.p[0].u : c.p[0].u + wide * 0.1; chains.push({layer: 'dims-heights', dir: [0, 1], out: one ? [-1, 0] : null, tier: one ? 1 : 0, stops: [stop([u, c.z.floor], c.z.floorBasis, c.r.id), stop([u, c.z.top], c.z.ceilingBasis, c.r.id)]}); }
  }
  // sill and head of what the cut goes through
  for (const o of m.openings.filter(o => show(o) && show(o) !== 'gone')) {
    const f = openingFrame(m, o), w = uOf(f, ...a), g = f.e[0] * F.a[0] + f.e[1] * F.a[1]; if (Math.abs(g) < 0.05) continue;   // the wall runs along the cut
    const u = (F.w0 - (f.o[0] * F.a[0] + f.o[1] * F.a[1])) / g; if (!(u > o.u[0] && u < o.u[1]) || !w) continue;
    const box = openingBox(m, o, d), c = cuts.filter(c => o.z[0] < c.z.top && o.z[1] > c.z.floor).sort((p, q) => gap(p, box) - gap(q, box))[0]; if (!c || gap(c, box) > 30) continue;
    const right = (c.p[0].u + c.p[1].u) / 2 < box[0], x = right ? c.p[1].u : c.p[0].u;
    chains.push({layer: 'dims-openings', dir: [0, 1], out: one ? [right ? 1 : -1, 0] : null, tier: 0, stops: [stop([one ? x : x + (right ? -9 : 9), c.z.floor], c.z.floorBasis, c.r.id), stop([one ? x : x + (right ? -9 : 9), o.z[0]], basisOf(o, 'sill'), o.id), stop([one ? x : x + (right ? -9 : 9), o.z[1]], basisOf(o, 'head'), o.id), ...(c.z.ceiling != null ? [stop([one ? x : x + (right ? -9 : 9), c.z.top], c.z.ceilingBasis, c.r.id)] : [])]});
  }
  if (m.object) {
    const parts = [...drawn].filter(t => isPart(m, t)), size = sizeChains(S, F, parts), x = size[0]?.stops[1].p[0] ?? bounds[2];
    chains.push(...size, heights(levels, x)); if (levels.length > 2) chains.push({...heights([levels[0], levels.at(-1)], x, 1), layer: 'dims-overall'});
  } else if (!one) {
    const wb = wallCaps.flatMap(c => c.loops.map(l => ({b: boxOf(l), t: c.t}))).filter(c => c.b[3] > bounds[1]);
    if (wb.length) {
      const l = wb.reduce((p, q) => q.b[0] < p.b[0] ? q : p), r = wb.reduce((p, q) => q.b[2] > p.b[2] ? q : p), y = ground?.z ?? bounds[1];
      chains.push({layer: 'dims-overall', dir: [1, 0], out: [0, -1], tier: 0, stops: [stop([l.b[0], y], l.t.basis, l.t.id), stop([r.b[2], y], r.t.basis, r.t.id)]});
    }
    const x = wb.length ? Math.max(...wb.map(c => c.b[2])) : bounds[2];
    chains.push(heights(levels, x)); if (levels.length > 2) chains.push({...heights([levels[0], levels.at(-1)], x, 1), layer: 'dims-overall'});
  }
  // a stair says how many steps it has and how big they are
  for (const st of m.stairs.filter(st => show(st) && show(st) !== 'gone' && prims.some(p => p.id === st.id && p.t !== 'text'))) {
    const t = [...drawn].find(t => t.kind === 'stair' && t.ref === st); if (!t) continue;
    const us = [[0, 1], [3, 1], [3, 4], [0, 4]].map(([i, j]) => U([t.box[i], t.box[j]])), b = [Math.max(bounds[0], Math.min(...us)), Math.max(bounds[1], t.box[2]), Math.min(bounds[2], Math.max(...us)), Math.min(bounds[3], t.box[5])]; if (b[2] <= b[0] || b[3] <= b[1]) continue;
    prims.push({...text('stairs', st, [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2], stairWords(m, st), 'note', changed(S, st)), basis: basisOf(st, 'risers')});   // a tread that is a guess says so itself
  }
  seenOpenings(S, prims, drawn, d, bounds);
  labelThings(S, prims, d, bounds, [...drawn].filter(t => t.kind === 'item' && isPart(m, t) && (!one || !t.room || v.rooms.includes(t.room))).map(t => t.ref), chains);
  return finish(S, F, base);
}
// "15 risers at 8", 10" treads"
function stairWords(m, st) {
  const z = stairZ(m, st), n = pm(basisOf(st, 'risers')), rise = pm(worst(st.basis, basisOf(st, 'risers')));
  return `${n}${st.risers} ${st.risers === 1 ? 'riser' : 'risers'} at ${rise}${inchText((z[1] - z[0]) / st.risers)}${st.tread ? `, ${pm(basisOf(st, 'tread'))}${inchText(st.tread)} treads` : ''}`;
}
const gap = (c, box) => Math.max(0, box[0] - c.p[1].u, c.p[0].u - box[2]);
const sameCut = (l, v) => !l.cut || (nearPt(l.cut[0], v.cut[0], 0.1) && nearPt(l.cut[1], v.cut[1], 0.1) && (l.look || 'left') === v.look);

// Which openings a wall stands in front of, seen from outside along d: their ids. A window in the back wall can show through the
// crack round a front door; it is no part of the front. `through`: an open archway in the nearer wall can be looked through.
function behindWalls(S, d, through) {
  const {m, show} = S, r = [d[1], -d[0]], out = new Set(), live = t => show(t) && show(t) !== 'gone', side = p => p[0] * r[0] + p[1] * r[1], deep = p => p[0] * d[0] + p[1] * d[1];
  const walls = m.walls.filter(live).map(w => ({w, e: w.e[0] * r[0] + w.e[1] * r[1], arches: through ? m.openings.filter(o => o.wall === w.id && o.type === 'opening' && live(o)) : []})).filter(w => Math.abs(w.e) > 0.2);
  const topAt = (w, u) => { const t = w.top; if (!(t?.length > 1)) return w.z[1]; let i = 0; while (i + 2 < t.length && t[i + 1][0] <= u) i++; const [a, b] = [t[i], t[i + 1]], k = b[0] > a[0] ? Math.max(0, Math.min(1, (u - a[0]) / (b[0] - a[0]))) : 0; return a[1] + (b[1] - a[1]) * k; };
  for (const o of m.openings) {
    if (!show(o)) continue;
    const f = openingFrame(m, o); let hid = 0, all = 0;
    for (const i of [0.1, 0.3, 0.5, 0.7, 0.9]) for (const j of [0.1, 0.3, 0.5, 0.7, 0.9]) {
      const p = along(f, o.u[0] + (o.u[1] - o.u[0]) * i), z = o.z[0] + (o.z[1] - o.z[0]) * j; all++;
      if (walls.some(({w, e, arches}) => { if (w.id === o.wall) return false; const u = (side(p) - side(w.o)) / e; return u > 0 && u < w.L && deep(along(w, u)) < deep(p) - 1 && z > w.z[0] && z < topAt(w, u) && !arches.some(a => a.u[0] < u && a.u[1] > u && a.z[0] < z && a.z[1] > z); })) hid++;
    }
    if (hid * 2 > all) out.add(o.id);
  }
  return out;
}
// Tags on the openings that can be seen, square on or nearly
function seenOpenings(S, prims, drawn, d, bounds, dims) {
  const seen = new Set(prims.filter(p => p.layer === 'openings' && p.t !== 'text').map(p => p.id)), out = [];
  for (const o of S.m.openings) {
    if (!seen.has(o.id) || !S.show(o)) continue;
    const f = openingFrame(S.m, o); if (Math.abs(f.l[0] * d[0] + f.l[1] * d[1]) < 0.7) continue;
    const b = openingBox(S.m, o, d), c = [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]; if (c[0] < bounds[0] || c[0] > bounds[2] || c[1] < bounds[1] || c[1] > bounds[3]) continue;
    out.push({o, b}); if (o.tag) prims.push(text('tags', o, c, o.tag, 'tag', changed(S, o)));
  }
  return out;
}
function labelThings(S, prims, d, bounds, items, chains) {
  const U = across(d), spots = [], seen = new Set(prims.filter(p => p.t !== 'text').map(p => p.id));
  for (const i of items) {
    if (!seen.has(i.id)) continue;
    const us = [[0, 1], [3, 1], [3, 4], [0, 4]].map(([a, b]) => U([i.box[a], i.box[b]])), b = [Math.max(bounds[0], Math.min(...us)), Math.max(bounds[1], i.box[2]), Math.min(bounds[2], Math.max(...us)), Math.min(bounds[3], i.box[5])]; if (b[2] - b[0] < 1 || b[3] - b[1] < 1) continue;
    const c = [0.5, 0.25, 0.75].map(k => [(b[0] + b[2]) / 2, b[1] + (b[3] - b[1]) * k]).find(p => spots.every(q => Math.abs(p[1] - q[1]) > 9 || Math.abs(p[0] - q[0]) > 40));
    if (c) { spots.push(c); prims.push(text('labels', i, c, i.label || i.name, 'note', {fit: r3(b[2] - b[0]), ...changed(S, i)})); }
    const w = b[1] + (b[3] - b[1]) * 0.7, u = b[0] + (b[2] - b[0]) * 0.12, whole = Math.min(...us) >= bounds[0] - 0.1 && Math.max(...us) <= bounds[2] + 0.1;
    if (whole) chains.push({layer: 'dims-items', dir: [1, 0], out: null, tier: 0, stops: [stop([b[0], w], i.basis, i.id), stop([b[2], w], i.basis, i.id)]});
    chains.push({layer: 'dims-items', dir: [0, 1], out: null, tier: 0, stops: [stop([u, i.box[2]], i.basis, i.id), stop([u, i.box[5]], i.basis, i.id)]});
  }
}

function drawWall(S) {
  const {m, v, show, quick} = S, r = m.by.rooms.get(v.rooms[0]), w = roomWalls(m, r.id).find(w => w.i === v.wall), d = w.look, U = across(d), z = roomZ(m, r), n = r.poly.length;
  // stand 36" off, or half way across a narrower room
  const back = crossings(r, [(w.a[0] + w.b[0]) / 2 - d[0] * 0.01, (w.a[1] + w.b[1]) / 2 - d[1] * 0.01], [-d[0], -d[1]])[0], deep = back ? Math.max(1, back.t1) : FRONT * 2, w0 = w.a[0] * d[0] + w.a[1] * d[1] - Math.min(FRONT, deep / 2);
  const F = uprightFrame(d, w0), u0 = U(w.a), u1 = U(w.b), bounds = [Math.min(u0, u1), z.floor, Math.max(u0, u1), z.top];
  const behind = new Set(w.open && !wallsBehind(m, r, w.i, show).length ? [] : wallsBehind(m, r, w.i, show).map(q => q.id)), edgeAt = (i, end) => r.open.includes((i + n) % n) ? est(r.basis) : r.basis;
  const face = w.a[0] * d[0] + w.a[1] * d[1], close = t => { const c = [[0, 1], [3, 1], [3, 4], [0, 4]].map(([a, b]) => t.box[a] * d[0] + t.box[b] * d[1]); return Math.max(...c) > face - 6 && Math.min(...c) < face + 1; };
  const keep = t => t.kind === 'wall' ? behind.has(t.id) : t.kind === 'opening' ? behind.has(t.ref.wall) : t.kind === 'stair' ? false : t.room ? t.room === r.id : t.layer === 'trim' && close(t);
  const ends = [{u: u0, basis: edgeAt(w.i - 1)}, {u: u1, basis: edgeAt(w.i + 1)}].sort((p, q) => p.u - q.u);
  const own = matching(S, l => l.room === r.id && l.wall === w.i), {prims: solid, drawn} = own ? {prims: readable(own), drawn: new Set()} : scene(S, F, {keep, clip: bounds}), prims = [], chains = [];
  prims.push({t: 'fill', layer: 'structure', id: r.id, basis: r.basis, loops: [[[bounds[0], bounds[1]], [bounds[2], bounds[1]], [bounds[2], bounds[3]], [bounds[0], bounds[3]]].map(P2)], fill: 'room', edges: [z.floorBasis, ends[1].basis, z.ceilingBasis, ends[0].basis]}, ...solid);
  // the edge of the wall: floor, ceiling and the two corners, each as sure as it is
  prims.push(line('walls', r, z.floorBasis, 'cut', [[bounds[0], bounds[1]], [bounds[2], bounds[1]]]), line('walls', r, z.ceilingBasis, 'profile', [[bounds[0], bounds[3]], [bounds[2], bounds[3]]]), ...ends.map(q => line('walls', r, q.basis, 'profile', [[q.u, bounds[1]], [q.u, bounds[3]]])));
  const levels = [{v: r3(z.floor), name: 'Floor', z: r3(z.floor), basis: z.floorBasis}, ...(z.ceiling != null ? [{v: r3(z.top), name: 'Ceiling', z: r3(z.top), basis: z.ceilingBasis}] : [])];
  const base = {title: `${r.name}, ${lower(w.name)}`, subtitle: 'Seen from inside the room', bounds, prims, chains, levels, notes: [...ceilingNote(m, [r]), ...(w.open && !behind.size ? ['There is no wall on this side: the room ends where the next one starts'] : [])]};
  if (quick) return finish(S, F, base);

  chains.push({layer: 'dims-rooms', dir: [1, 0], out: [0, -1], tier: 1, stops: ends.map(q => stop([q.u, z.floor], q.basis, r.id))});
  if (z.ceiling != null) chains.push({layer: 'dims-heights', dir: [0, 1], out: [-1, 0], tier: 1, stops: [stop([bounds[0], z.floor], z.floorBasis, r.id), stop([bounds[0], z.top], z.ceilingBasis, r.id)]});
  const ops = seenOpenings(S, prims, drawn, d, bounds).filter(({o, b}) => show(o) !== 'gone' && b[2] > bounds[0] + 0.5 && b[0] < bounds[2] - 0.5).sort((p, q) => p.b[0] - q.b[0]);
  if (ops.length) chains.push({layer: 'dims-openings', dir: [1, 0], out: [0, -1], tier: 0, stops: [stop([ends[0].u, z.floor], ends[0].basis, r.id), ...ops.flatMap(({o, b}) => [b[0], b[2]].map(u => stop([Math.max(bounds[0], Math.min(bounds[2], u)), z.floor], basisOf(o, 'u'), o.id))), stop([ends[1].u, z.floor], ends[1].basis, r.id)]});
  const said = new Set();
  for (const {o} of [...ops].reverse()) {   // nearest the right first; the same sill and head are said once
    const key = o.z.join(); if (said.has(key)) continue; said.add(key);
    chains.push({layer: 'dims-heights', dir: [0, 1], out: [1, 0], tier: said.size - 1, stops: [stop([bounds[2], z.floor], z.floorBasis, r.id), ...[['sill', o.z[0]], ['head', o.z[1]]].filter(([, y]) => y > z.floor + 0.05 && y < z.top - 0.05).map(([f, y]) => stop([bounds[2], y], basisOf(o, f), o.id)), ...(z.ceiling != null ? [stop([bounds[2], z.top], z.ceilingBasis, r.id)] : [])]});
  }
  labelThings(S, prims, d, bounds, [...drawn].filter(t => t.kind === 'item' && t.room === r.id && t.layer !== 'trim').map(t => t.ref), chains);
  return finish(S, F, base);
}

function drawSide(S) {
  const {m, v, show, quick} = S, side = m.sides.find(s => s.id === v.side), d = side.look, U = across(d), {T, things} = solids(m), ground = groundOf(m, show);
  const house = things.filter(t => show(t.ref) && (m.object ? isPart(m, t) : ['walls', 'openings', 'roof', 'exterior', 'stairs', 'structure'].includes(t.layer))), corners = t => [[0, 1], [3, 1], [3, 4], [0, 4]].map(([a, b]) => [t.box[a], t.box[b]]);
  const pts = house.flatMap(corners), us = pts.map(U), ws = pts.map(p => p[0] * d[0] + p[1] * d[1]), F = uprightFrame(d, (ws.length ? Math.min(...ws) : 0) - 1);
  const lo = Math.min(...us), hi = Math.max(...us), zs = [Math.min(...house.map(t => t.box[2])), Math.max(...house.map(t => t.box[5]))];
  // the ground, cut just in front of the house: it hides the footings
  const caps = [];
  for (const t of things.filter(t => t.kind === 'item' && FLAT.has(t.type) && show(t.ref) && show(t.ref) !== 'gone')) {
    const tris = []; for (let q = t.t0 * 9; q < t.t1 * 9; q += 3) tris.push(U([T[q], T[q + 1]]), T[q + 2], T[q] * d[0] + T[q + 1] * d[1] - F.w0);
    for (const c of sliceTriangles(Float64Array.from(tris), new Uint32Array(tris.length / 9))) caps.push({t, loops: c.loops});
  }
  const earth = u => caps.reduce((m, c) => { for (const l of c.loops) l.forEach((p, i) => { const q = l[(i + 1) % l.length]; if (p[0] > u !== q[0] > u) m = Math.max(m, p[1] + (u - p[0]) * (q[1] - p[1]) / (q[0] - p[0])); }); return m; }, -Infinity);
  const grade = us.length ? [0.02, 0.25, 0.5, 0.75, 0.98].map(k => earth(lo + (hi - lo) * k)).filter(z => z > zs[0] - 24) : [];
  let bounds = us.length ? [lo, grade.length ? Math.min(...grade) : ground ? ground.z : m.object ? Math.min(zs[0], m.storeys[0].z) : zs[0], hi, zs[1]] : [0, 0, 120, 120];
  const clip = [bounds[0] - 24, bounds[1] - 8, bounds[2] + 24, bounds[3] + 24];
  const hidden = behindWalls(S, d, true);
  const own = matching(S, l => l.side === v.side), {prims: whole, drawn} = own ? {prims: readable(own), drawn: new Set()} : scene(S, F, {clip, solidCaps: caps, keep: t => !(t.kind === 'item' && FLAT.has(t.type)) && !(t.room && !m.by.rooms.get(t.room)?.outdoor) && !(t.kind === 'opening' && hidden.has(t.id))});
  const solid = own ? whole : whole.filter(p => p.layer !== 'openings' || !hidden.has(p.id));   // nor the edges of their holes
  if (own?.bounds) bounds = own.bounds;
  const prims = own ? solid : [...regions(caps.map(c => ({loops: c.loops, tag: c.t}))).flatMap(({pts, tags}) => {
    const l = clipLoop(pts, clip).map(P2), tag = tags.find(Boolean); if (l.length < 3) return [];
    return [{t: 'fill', layer: 'site', id: tag.id, basis: tag.basis, loops: [l], fill: 'ground'}, ...pts.map((p, i) => ({p, q: pts[(i + 1) % pts.length], t: tags[i]})).filter(e => e.t && e.q[0] < e.p[0]).map(e => ({s: clipSeg(e.p, e.q, clip), t: e.t})).filter(e => e.s).map(e => line('site', e.t, e.t.basis, 'profile', e.s))];
  }), ...solid];
  const flat = m.object ? {y: m.storeys[0].z, basis: m.storeys[0].basis} : {y: bounds[1], basis: 'estimated'};   // the floor a thing stands on is in the data; the ground by a house with none isn't
  if (!ground && caps.length === 0 && us.length && !own) prims.push(line('site', {id: null}, flat.basis, 'profile', [[clip[0], flat.y], [clip[2], flat.y]]));
  const top = topOf(S, F, [lo, hi]), levels = us.length ? levelsOf(m, show, [bounds[1], bounds[3]], m.storeys, ground) : [], chains = [];
  if (top && !levels.some(l => Math.abs(l.z - top.z) < 0.05)) levels.push({v: r3(top.z), name: m.object ? 'Top' : 'Top of the building', short: 'Top', z: r3(top.z), basis: top.basis});
  const base = {title: side.name, subtitle: m.object ? 'Seen square on, nothing cut' : 'Seen square on from outside', bounds, prims, chains, levels};
  if (quick || !us.length) return finish(S, F, base);
  if (m.object) {
    chains.push(...sizeChains(S, F, house), heights(levels, hi)); if (levels.length > 2) chains.push({...heights([levels[0], levels.at(-1)], hi, 1), layer: 'dims-overall'});
    labelThings(S, prims, d, bounds, [...drawn].filter(t => t.kind === 'item' && isPart(m, t)).map(t => t.ref), chains);
    return finish(S, F, base);
  }

  const walls = house.filter(t => t.layer === 'walls').map(t => ({t, u: corners(t).map(U)})).filter(w => w.t.box[5] > (ground?.z ?? -Infinity));
  if (walls.length) {
    const l = walls.reduce((p, q) => Math.min(...q.u) < Math.min(...p.u) ? q : p), r = walls.reduce((p, q) => Math.max(...q.u) > Math.max(...p.u) ? q : p), y = bounds[1], a = Math.min(...l.u), b = Math.max(...r.u);
    chains.push({layer: 'dims-overall', dir: [1, 0], out: [0, -1], tier: 1, stops: [stop([a, y], l.t.basis, l.t.id), stop([b, y], r.t.basis, r.t.id)]});
    const floors = levels.filter(l => !/ceiling$/.test(l.name));
    chains.push(heights(floors, b, 0)); if (floors.length > 2) chains.push({...heights([floors[0], floors.at(-1)], b, 1), layer: 'dims-overall'});
    const far = behindWalls(S, d, false), ops = seenOpenings(S, prims, drawn, d, bounds).filter(({o}) => show(o) !== 'gone' && !far.has(o.id)), zero = ground ? stop([a, ground.z], ground.basis) : null;
    if (ops.length) {
      const zsill = new Map(); for (const {o} of ops) for (const [f, y] of [['sill', o.z[0]], ['head', o.z[1]]]) { const k = r3(y), s = stop([a, y], basisOf(o, f), o.id); if (!zsill.has(k) || BASIS.indexOf(s.basis) < BASIS.indexOf(zsill.get(k).basis)) zsill.set(k, s); }
      chains.push({layer: 'dims-heights', dir: [0, 1], out: [-1, 0], tier: 0, stops: [...(zero ? [zero] : []), ...zsill.values(), ...(top ? [stop([a, top.z], top.basis)] : [])]});
      for (const s of [...m.storeys].reverse()) {   // each floor's windows, along the bottom: the lowest floor nearest
        const row = ops.filter(({o}) => { const mid = (o.z[0] + o.z[1]) / 2; return mid > s.z && mid < (m.storeys.find(t => t.z > s.z)?.z ?? Infinity); }); if (!row.length || s !== m.storeys.find(t => ops.some(({o}) => (o.z[0] + o.z[1]) / 2 > t.z && (o.z[0] + o.z[1]) / 2 < (m.storeys.find(q => q.z > t.z)?.z ?? Infinity)))) continue;
        chains.push({layer: 'dims-openings', dir: [1, 0], out: [0, -1], tier: 0, stops: [stop([a, y], l.t.basis, l.t.id), ...row.flatMap(({o, b}) => [b[0], b[2]].map(u => stop([u, y], basisOf(o, 'u'), o.id))), stop([b, y], r.t.basis, r.t.id)]});
      }
    }
  }
  return finish(S, F, base);
}

// ---------------------------------------------------------------- the outside from overhead: roofs, decks and the site, nothing cut
function drawAbove(S) {
  const {m, show, quick} = S, F = planFrame(m, m.z[1] + 12, false), page = ([x, y]) => [x * F.r[0] + y * F.r[1], x * F.u[0] + y * F.u[1]], live = t => show(t) && show(t) !== 'gone';
  const flat = (t, loops) => ({t, loops: loops.map(l => l.map(page)).map(l => signedArea(l) < 0 ? l.reverse() : l)}), items = m.items.filter(i => live(i) && i.shapes.length);
  const parts = [...m.walls.filter(live).map(w => flat(w, [footprintOf(w)])), ...items.filter(i => i.layer === 'roof' || i.layer === 'exterior').map(i => flat(i, i.shapes.map(shadow)))];
  const house = regions(parts.map(p => ({loops: p.loops, tag: p.t}))), yard = items.filter(i => i.layer === 'site' && i.type !== 'ground').map(i => flat(i, i.shapes.map(shadow)));
  const h = house.length ? boxOf(house.flatMap(l => l.pts)) : [0, 0, 120, 120], far = Math.max(h[2] - h[0], h[3] - h[1]);
  // as much of the site as is about as big again as the house: a lawn that runs to the horizon isn't the subject,
  // and a street says where the house is, not how big the picture has to be
  const reach = grow(h, far), y = grow(join(h, ...yard.filter(p => p.t.type !== 'paving').map(p => boxOf(p.loops.flat()))), 36), bounds = [0, 1, 2, 3].map(i => i < 2 ? Math.max(y[i], reach[i]) : Math.min(y[i], reach[i]));
  const prims = [], chains = [], own = matching(S, () => true);
  if (own) prims.push(...readable(own));
  else {
    const whole = house.filter(l => signedArea(l.pts) > 0); if (whole.length) prims.push({t: 'fill', layer: 'roof', id: null, basis: 'measured', loops: whole.map(l => l.pts.map(P2)), fill: 'room'});
    for (const r of m.rooms.filter(r => r.outdoor && live(r))) prims.push({t: 'fill', layer: 'exterior', id: r.id, basis: r.basis, loops: [r.poly.map(p => P2(page(p)))], fill: 'room', ...changed(S, r)});   // so its name stays on it
    prims.push(...scene(S, F, {clip: bounds, keep: t => !(t.room && !m.by.rooms.get(t.room)?.outdoor) && t.type !== 'ground'}).prims);
  }
  const base = {title: 'Roof and site plan', subtitle: 'From overhead, nothing cut', bounds: own?.bounds || bounds, prims, chains};
  if (quick) return finish(S, F, base);
  for (const r of m.rooms.filter(r => r.outdoor && live(r))) { const p = r.poly.map(page), c = roomy(p, [], [], 60, 14); prims.push(text('names', r, c, r.label, 'name', {room: r.id, fit: r3(spanAt(p, c)), ...changed(S, r)})); }
  for (const {t, loops} of [...yard, ...parts.filter(p => p.t.kind !== 'wall' && p.t.layer === 'roof')]) { const a = boxOf(loops.flat()), b = a.map((x, i) => i < 2 ? Math.max(x, bounds[i]) : Math.min(x, bounds[i])); if (b[2] - b[0] > 6 && b[3] - b[1] > 6) prims.push(text('labels', t, [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2], t.label || t.name, 'note', {fit: r3(b[2] - b[0]), ...changed(S, t)})); }
  // how big the house is, to its porch; a few steps are drawn, not dimensioned
  chains.push(...outsideChains(regions(parts.filter(p => p.t.type !== 'step').map(p => ({loops: p.loops, tag: p.t})))));
  return finish(S, F, base);
}

// ----------------------------------------------------------------
export function drawView(m, view, {quick = false, layers} = {}) {
  const v = completeView(m, view), S = {m, v, quick, show: shownIn(m, v.era), on: layers || defaultLayers(v.kind, v.detail)};
  return v.kind === 'section' ? drawSection(S) : v.kind === 'wall' ? drawWall(S) : v.kind === 'side' ? drawSide(S) : v.kind === 'above' ? drawAbove(S) : drawPlan(S);
}
