// model.js: a diagram.json (docs/diagrams.md, part 1) read, filled in and turned into solids. No DOM.
//
//   loadModel(json) -> Model                                    throws Error with a plain sentence on a wrong file
//   checkModel(json) -> [{level: 'error'|'warning', at, text}]  what the schema can't see
//   capabilities(model, {storey, rooms, era}) -> {plan, ceiling, section, wall, side}   each {ok: true} | {ok: false, why}
//   layersPresent(model) -> Set                                 layers with something in them
//   pick(model, storeyId, [x, y], era) -> {room} | {outside: true} | {inside: true}
//   roomWalls(model, roomId) -> [{i, a, b, length, name, look, open, basis}]
//   roomSize(model, roomId) -> {w, d, area, ceiling, basis}     inches; area in square feet
//   floorArea(model, storeyId, era) -> {area, basis}
//   roomsIn(model, ids, era) -> ids                  the same rooms in another version, or the ones where they were
//
// The json is never changed: the Model has its own copies with the defaults filled in. Everything
// below "for project.js" is shared with that file and not part of the module's face.

import {BASIS, FORMAT, LAYERS, TYPE_LAYER, VERSION, worst} from './contract.js';
import {regions} from './hlr.js';

const LISTS = ['storeys', 'rooms', 'walls', 'openings', 'stairs', 'items', 'levels', 'sides', 'cuts', 'eras', 'linework', 'notes'];
export const TRIANGLES = 60000;   // the budget for a phone

// ---------------------------------------------------------------- plane geometry, for project.js
export const signedArea = p => { let s = 0; for (let i = 0, j = p.length - 1; i < p.length; j = i++) s += p[j][0] * p[i][1] - p[i][0] * p[j][1]; return s / 2; };
export const boxOf = pts => { const b = [Infinity, Infinity, -Infinity, -Infinity]; for (const [x, y] of pts) { if (x < b[0]) b[0] = x; if (y < b[1]) b[1] = y; if (x > b[2]) b[2] = x; if (y > b[3]) b[3] = y; } return b; };
export function inPoly(poly, x, y) {
  let c = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) { const [ax, ay] = poly[i], [bx, by] = poly[j]; if (ay > y !== by > y && x < ax + (y - ay) * (bx - ax) / (by - ay)) c = !c; }
  return c;
}
const meet = (a, b) => !a.eras || !b.eras || a.eras.some(e => b.eras.includes(e));   // in one version together
export const inRoom = (r, x, y) => inPoly(r.poly, x, y) && !r.holes.some(h => inPoly(h, x, y));
// keep the part of an outline where k0 p[0] + k1 p[1] >= c
export function clipHalf(l, k0, k1, c) {
  const o = [];
  for (let i = 0; i < l.length; i++) {
    const p = l[i], q = l[(i + 1) % l.length], a = k0 * p[0] + k1 * p[1] - c, b = k0 * q[0] + k1 * q[1] - c;
    if (a >= 0) o.push(p);
    if (a >= 0 !== b >= 0) { const t = a / (a - b); o.push([p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t]); }
  }
  return o;
}
// Where a line through `o` along the unit vector `d` is inside a room: [{t0, t1, e0, e1}], e the edge crossed (null: a hole's).
export function crossings(r, o, d) {
  const x = [];
  for (const [k, poly] of [r.poly, ...r.holes].entries()) for (let i = 0; i < poly.length; i++) {
    const p = poly[i], q = poly[(i + 1) % poly.length], a = (p[0] - o[0]) * d[1] - (p[1] - o[1]) * d[0], b = (q[0] - o[0]) * d[1] - (q[1] - o[1]) * d[0];
    if (a > 0 === b > 0) continue;
    const s = a / (a - b);
    x.push({t: (p[0] + (q[0] - p[0]) * s - o[0]) * d[0] + (p[1] + (q[1] - p[1]) * s - o[1]) * d[1], e: k ? null : i});
  }
  x.sort((a, b) => a.t - b.t);
  const out = [];
  for (let i = 0; i + 1 < x.length; i += 2) if (x[i + 1].t - x[i].t > 0.01) out.push({t0: x[i].t, t1: x[i + 1].t, e0: x[i].e, e1: x[i + 1].e});
  return out;
}

// Ear clipping. -> flat list of corners, three a triangle, counterclockwise. Holes are joined on by a bridge.
export function triangulate(poly, holes = []) {
  let ring = signedArea(poly) < 0 ? [...poly].reverse() : [...poly];
  if (!holes.length && ring.every((p, i) => cross(p, ring[(i + 1) % ring.length], ring[(i + 2) % ring.length]) >= -1e-9)) { const o = []; for (let i = 1; i + 1 < ring.length; i++) o.push(ring[0], ring[i], ring[i + 1]); return o; }
  const hs = holes.filter(h => h.length > 2).map(h => signedArea(h) > 0 ? [...h].reverse() : [...h]).sort((a, b) => Math.max(...b.map(p => p[0])) - Math.max(...a.map(p => p[0])));
  for (const h of hs) {
    const k = h.reduce((m, p, i) => p[0] > h[m][0] ? i : m, 0), p = h[k];
    const order = ring.map((q, i) => i).sort((i, j) => dist2(ring[i], p) - dist2(ring[j], p));
    const all = [ring, ...hs];
    const j = order.find(i => { const q = ring[i]; return all.every(l => l.every((a, m) => !crosses(p, q, a, l[(m + 1) % l.length]))); }) ?? order[0];
    ring = [...ring.slice(0, j + 1), ...h.slice(k), ...h.slice(0, k + 1), ...ring.slice(j)];
  }
  const out = [], idx = ring.map((_, i) => i);
  let guard = idx.length * idx.length + 8;
  for (let i = 0; idx.length > 3 && guard--;) {
    const n = idx.length, a = ring[idx[(i + n - 1) % n]], b = ring[idx[i % n]], c = ring[idx[(i + 1) % n]], s = cross(a, b, c);
    const flat = Math.abs(s) < 1e-9;
    if (flat || (s > 0 && !idx.some(k => { const p = ring[k]; return !same(p, a) && !same(p, b) && !same(p, c) && cross(a, b, p) >= -1e-9 && cross(b, c, p) >= -1e-9 && cross(c, a, p) >= -1e-9; }))) {
      if (!flat) out.push(a, b, c);
      idx.splice(i % n, 1); i = Math.max(0, i % n - 1);
    } else i++;
  }
  if (idx.length === 3) out.push(...idx.map(k => ring[k]));
  return out;
}
const cross = (a, b, c) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
const dist2 = (a, b) => (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2;
const same = (a, b) => Math.abs(a[0] - b[0]) < 1e-9 && Math.abs(a[1] - b[1]) < 1e-9;
const crosses = (p, q, a, b) => !same(a, q) && !same(b, q) && !same(a, p) && !same(b, p) && cross(p, q, a) > 0 !== cross(p, q, b) > 0 && cross(a, b, p) > 0 !== cross(a, b, q) > 0;

// ---------------------------------------------------------------- reading
export function loadModel(json) {
  if (!json || typeof json !== 'object') throw new Error('This is not a diagram file.');
  if (json.format !== FORMAT) throw new Error('This is not a diagram file: "format" should be "diagram".');
  if (json.version !== VERSION) throw new Error(`This diagram file is version ${json.version}; this page reads version ${VERSION}.`);
  if (json.units !== 'in') throw new Error('Diagram files are in inches: "units" should be "in".');
  if (!Array.isArray(json.storeys) || !json.storeys.length) throw new Error('This diagram file has no storeys.');
  const J = Object.fromEntries(LISTS.map(k => [k, Array.isArray(json[k]) ? json[k] : []]));
  const known = t => ({...t, basis: BASIS.includes(t.basis) ? t.basis : 'unknown'});
  const eras = J.eras, era = eras.some(e => e.id === json.era) ? json.era : eras.at(-1)?.id;
  const m = {json, id: json.id, title: json.title, about: json.about, object: json.subject === 'object', frame: {turn: 0, ...json.frame}, eras, era, cuts: J.cuts, linework: J.linework, grid: json.grid, notes: [...J.notes], cache: new Map()};
  m.storeys = J.storeys.map(s => ({...known(s), ceiling: s.ceiling ?? null, cut: s.cut ?? 48, short: s.short || s.name}));
  m.levels = J.levels.map(known);
  m.rooms = J.rooms.filter(r => r.poly?.length > 2).map(r => {
    const t = {...known(r), label: r.label || r.name, holes: r.holes || [], open: r.open || []}, n = r.poly.length;
    // from here on a room's basis is its outline's; its heights keep the room's own unless the data says otherwise
    if (r.basis_of?.poly) { t.basis_of = {floor: t.basis, ceiling: t.basis, ...r.basis_of}; t.basis = r.basis_of.poly; }
    if (signedArea(r.poly) < 0) { t.poly = [...r.poly].reverse(); t.open = t.open.map(i => (2 * n - 2 - i) % n); }   // edge i ran poly[i] -> poly[i+1]
    return t;
  });
  m.walls = J.walls.filter(w => dist2(...w.line) > 1e-6).map(w => { const t = known(w); return {...t, ...frameOf(w.line), face: worst(t.basis, basisOf(t, 't'))}; });   // face: how sure its two faces are, the line it stands on and its thickness together
  m.by = Object.fromEntries([['storeys', m.storeys], ['rooms', m.rooms], ['walls', m.walls]].map(([k, l]) => [k, new Map(l.map(t => [t.id, t]))]));
  m.openings = J.openings.map(known).filter(o => m.by.walls.has(o.wall) || (o.line && o.t));
  m.stairs = J.stairs.map(known);
  m.items = J.items.map(i => {
    const t = {...known(i), shapes: i.shapes || []}; t.layer = Object.hasOwn(TYPE_LAYER, t.type) ? TYPE_LAYER[t.type] : 'fixtures'; t.box = shapesBox(t.shapes);
    if (!m.by.storeys.has(t.storey)) t.storey = [...m.storeys].reverse().find(s => s.z <= t.box[2] + 12)?.id || m.storeys[0].id;
    if (!m.by.rooms.has(t.room)) {
      delete t.room;
      if (['furniture', 'fixtures', 'services', 'trim'].includes(t.layer)) {
        const x = (t.box[0] + t.box[3]) / 2, y = (t.box[1] + t.box[4]) / 2, at = m.rooms.filter(r => r.storey === t.storey && inRoom(r, x, y));
        // a room that is there whenever the thing is, then one that is there some of that time; never one from another version
        const r = at.find(r => !r.eras || t.eras?.every(e => r.eras.includes(e))) || at.find(r => meet(r, t));
        if (r) t.room = r.id;
      }
    }
    return t;
  });
  const c = Math.cos(m.frame.turn * Math.PI / 180), s = Math.sin(m.frame.turn * Math.PI / 180), tidy = v => Math.round(v * 1e9) / 1e9 || 0;
  m.turn = {c: tidy(c), s: tidy(s)};
  m.sides = J.sides.length ? J.sides.map(t => { const l = Math.hypot(...t.look); return {...t, look: t.look.map(v => tidy(v / l))}; })
    : [['bottom', 0, 1], ['right', -1, 0], ['top', 0, -1], ['left', 1, 0]].map(([id, u, v]) => {   // for a thing, its front is at the bottom of the plan unless "sides" says
      const look = [tidy(u * c + v * s), tidy(v * c - u * s)], way = compass(m, [-look[0], -look[1]]);
      return {id, name: way ? `${way} side` : m.object ? {bottom: 'Front', right: 'Right side', top: 'Back', left: 'Left side'}[id] : `Side at the ${id} of the plan`, look};
    });
  const pts = [], zs = [];
  for (const w of m.walls) { pts.push(...footprintOf(w)); zs.push(...w.z, ...(w.top || []).map(p => p[1])); }
  for (const i of m.items) if ((m.object ? isPart(m, i) : BUILDING.has(i.layer)) && i.shapes.length) { pts.push([i.box[0], i.box[1]], [i.box[3], i.box[4]]); zs.push(i.box[2], i.box[5]); }
  for (const r of m.rooms) { pts.push(...r.poly); const z = roomZ(m, r); zs.push(z.floor, z.top); }
  if (!zs.length) for (const t of m.storeys) zs.push(t.z, t.z + (t.ceiling ?? 96));
  if (!pts.length) for (const o of m.openings) { const f = frameOf(o.line); pts.push(...quad(f, o.t, ...o.u)); }
  m.bounds = pts.length ? boxOf(pts) : [0, 0, 120, 120];
  m.z = [Math.min(...zs), Math.max(...zs)];
  if (m.object) m.storeys.forEach((s, i) => { s.clear = Math.ceil(m.z[1] - s.z) + 1; if (J.storeys[i].cut == null) s.cut = s.clear; });   // a thing seen from above isn't cut unless someone asks
  return m;
}
const BUILDING = new Set(['walls', 'openings', 'structure', 'roof', 'exterior', 'stairs']);
// Is this one of the things the drawing is about: named, sized? In a building that is what stands in its rooms; in a
// diagram of a thing it is every part of it, and not the floor it stands on or what is beside it.
export const isPart = (m, i) => m.object ? i.layer !== 'site' && i.layer !== 'context' : i.layer === 'furniture' || i.layer === 'fixtures';
const zAt = (s, x, y) => typeof s === 'number' ? s : s[0] + s[1] * x + s[2] * y;
function shapesBox(shapes) {
  const b = [Infinity, Infinity, Infinity, -Infinity, -Infinity, -Infinity], add = (x, y, z) => { if (x < b[0]) b[0] = x; if (y < b[1]) b[1] = y; if (z < b[2]) b[2] = z; if (x > b[3]) b[3] = x; if (y > b[4]) b[4] = y; if (z > b[5]) b[5] = z; };
  for (const s of shapes) { if (s.v) for (let i = 0; i + 2 < s.v.length; i += 3) add(s.v[i], s.v[i + 1], s.v[i + 2]); else for (const [x, y] of s.poly) { add(x, y, zAt(s.z[0], x, y)); add(x, y, zAt(s.z[1], x, y)); } }
  return b;
}

// A line's own directions: o start, e along, l to the left, L length.
export function frameOf([[x0, y0], [x1, y1]]) { const L = Math.hypot(x1 - x0, y1 - y0), e = [(x1 - x0) / L, (y1 - y0) / L]; return {o: [x0, y0], e, l: [-e[1] || 0, e[0]], L}; }
export const along = (f, u, k = 0) => [f.o[0] + f.e[0] * u + f.l[0] * k, f.o[1] + f.e[1] * u + f.l[1] * k];
export const uOf = (f, x, y) => [(x - f.o[0]) * f.e[0] + (y - f.o[1]) * f.e[1], (x - f.o[0]) * f.l[0] + (y - f.o[1]) * f.l[1]];
export const quad = (f, t, u0, u1) => [along(f, u0, -t / 2), along(f, u1, -t / 2), along(f, u1, t / 2), along(f, u0, t / 2)];
export const footprintOf = w => w.poly ? (signedArea(w.poly) < 0 ? [...w.poly].reverse() : w.poly) : quad(w, w.t, 0, w.L);

// ---------------------------------------------------------------- words and eras
export const eraOf = (t, era) => era == null || !t.eras || t.eras.includes(era);
// (thing) -> 'same' | 'new' | 'gone' | null, for a view's era
export function shownIn(m, era) {
  if (era !== 'both' || m.eras.length < 2) return t => eraOf(t, era === 'both' ? m.era : era) ? 'same' : null;
  const a = m.eras[0].id, b = m.eras.at(-1).id;
  return t => { const x = eraOf(t, a), y = eraOf(t, b); return x && y ? 'same' : y ? 'new' : x ? 'gone' : null; };
}
const bearing = (m, [dx, dy]) => ((m.frame.up_bearing + Math.atan2(dx, dy) * 180 / Math.PI) % 360 + 360) % 360;
export const compass = (m, d) => typeof m.frame.up_bearing === 'number' ? ['North', 'East', 'South', 'West'][Math.round(bearing(m, d) / 90) % 4] : null;
// What to call the side of the house that faces along d: the project's own word for it first, so "West wall"
// and "West side" are the same side, then the compass.
export function facing(m, d) {
  const s = m.json.sides?.length && m.sides.find(s => -(s.look[0] * d[0] + s.look[1] * d[1]) > 0.85);
  return s ? s.name.replace(/\s+(side|elevation|front view)$/i, '') : compass(m, d);
}
export const basisOf = (t, field) => t.basis_of?.[field] || t.basis;
// The fields `basis_of` may name, for each list. checkModel refuses the rest: a word nothing reads would look honoured.
export const BASIS_FIELDS = {storeys: ['ceiling'], rooms: ['poly', 'floor', 'ceiling'], walls: ['t'], openings: ['u', 'sill', 'head'], stairs: ['risers', 'tread'], items: []};

// A room's heights: floor and top are z; ceiling is a height or null when nobody recorded one (top is then a stand-in).
export function roomZ(m, r) {
  const s = m.by.storeys.get(r.storey) || m.storeys[0], floor = r.floor ?? s.z, own = r.ceiling !== undefined, h = own ? r.ceiling : s.ceiling == null ? null : s.z + s.ceiling - floor;
  const next = m.storeys.find(t => t.z > s.z + 60);
  return {floor, ceiling: h, top: h != null ? floor + h : next ? next.z : floor + 96, floorBasis: r.floor != null ? basisOf(r, 'floor') : s.basis,
    ceilingBasis: h == null ? 'unknown' : own ? basisOf(r, 'ceiling') : basisOf(s, 'ceiling')};
}

// ---------------------------------------------------------------- solids
// model -> {T: Float64Array x,y,z three corners a triangle, things: [{id, kind, layer, basis, ref, t0, t1, box, ...}]}
// A wall whose openings differ from one era to another is there once for each (`only`: the eras it is for).
export function solids(m) {
  if (m.cache.has('solids')) return m.cache.get('solids');
  const T = [], things = [];
  const thing = (t, draw) => {
    const t0 = T.length / 9; draw();
    const t1 = T.length / 9; if (t1 === t0) return;
    const b = [Infinity, Infinity, Infinity, -Infinity, -Infinity, -Infinity];
    for (let i = t0 * 9; i < T.length; i += 3) for (let k = 0; k < 3; k++) { if (T[i + k] < b[k]) b[k] = T[i + k]; if (T[i + k] > b[k + 3]) b[k + 3] = T[i + k]; }
    things.push({...t, i: things.length, t0, t1, box: b});
  };
  const prism = (poly, holes, lo, hi) => {
    const tri = triangulate(poly, holes);
    for (let i = 0; i < tri.length; i += 3) {
      const [a, b, c] = [tri[i], tri[i + 1], tri[i + 2]];
      T.push(a[0], a[1], hi(a), b[0], b[1], hi(b), c[0], c[1], hi(c), a[0], a[1], lo(a), c[0], c[1], lo(c), b[0], b[1], lo(b));
    }
    for (const [k, l] of [poly, ...holes].entries()) {
      const r = signedArea(l) > 0 === (k === 0) ? l : [...l].reverse();
      for (let i = 0; i < r.length; i++) {
        const a = r[i], b = r[(i + 1) % r.length]; if (same(a, b)) continue;
        const la = lo(a), lb = lo(b), ha = hi(a), hb = hi(b);
        if (ha - la > 1e-9 || hb - lb > 1e-9) T.push(a[0], a[1], la, b[0], b[1], lb, b[0], b[1], hb, a[0], a[1], la, b[0], b[1], hb, a[0], a[1], ha);
      }
    }
  };
  const shape = s => {
    if (!s.v) {
      const [cx, cy] = s.poly[0], up = zAt(s.z[1], cx, cy) >= zAt(s.z[0], cx, cy), [lo, hi] = up ? s.z : [s.z[1], s.z[0]];
      return prism(s.poly, s.holes || [], p => zAt(lo, p[0], p[1]), p => zAt(hi, p[0], p[1]));
    }
    const at = T.length; let vol = 0;
    for (let i = 0; i + 2 < s.f.length; i += 3) {
      const [a, b, c] = [s.f[i] * 3, s.f[i + 1] * 3, s.f[i + 2] * 3], v = s.v;
      T.push(v[a], v[a + 1], v[a + 2], v[b], v[b + 1], v[b + 2], v[c], v[c + 1], v[c + 2]);
      vol += v[a] * (v[b + 1] * v[c + 2] - v[b + 2] * v[c + 1]) - v[a + 1] * (v[b] * v[c + 2] - v[b + 2] * v[c]) + v[a + 2] * (v[b] * v[c + 1] - v[b + 1] * v[c]);
    }
    if (vol < 0) for (let i = at; i < T.length; i += 9) for (let k = 3; k < 6; k++) { const x = T[i + k]; T[i + k] = T[i + k + 3]; T[i + k + 3] = x; }   // inside out
  };
  const eras = m.eras.length ? m.eras.map(e => e.id) : [null];
  for (const w of m.walls) {
    const sets = new Map();
    for (const e of eras.filter(e => eraOf(w, e))) {
      const ops = m.openings.filter(o => o.wall === w.id && eraOf(o, e)), k = ops.map(o => o.id).join(' ');
      (sets.get(k) || sets.set(k, {ops, only: []}).get(k)).only.push(e);
    }
    for (const {ops, only} of sets.values()) thing({id: w.id, kind: 'wall', layer: 'walls', basis: w.face, ref: w, group: `walls/${w.material || ''}`, only: sets.size > 1 ? only : null}, () => wallSolid(w, ops, prism));
  }
  for (const o of m.openings) {
    const t = {id: o.id, kind: 'opening', layer: 'openings', ref: o};
    if (o.shapes) { thing({...t, basis: o.basis}, () => o.shapes.forEach(shape)); continue; }
    const {frame, glass} = plainOpening(m, o);   // how a frame is made isn't in the data, so its lines are estimated
    thing({...t, basis: worst('estimated', o.basis), plain: true}, () => frame.forEach(shape));
    thing({...t, basis: worst('estimated', o.basis), plain: true, glass: true}, () => glass.forEach(shape));
  }
  for (const s of m.stairs) thing({id: s.id, kind: 'stair', layer: 'stairs', basis: s.basis, ref: s}, () => (s.shapes || []).forEach(shape));
  for (const i of m.items) thing({id: i.id, kind: 'item', layer: i.layer, basis: i.basis, ref: i, type: i.type, room: i.room}, () => i.shapes.forEach(shape));
  const out = {T: Float64Array.from(T), things};
  m.cache.set('solids', out);
  return out;
}

// A wall is cut into upright strips where an opening or its top line changes; each strip is solid between the holes.
function wallSolid(w, ops, prism) {
  const foot = footprintOf(w), us = foot.map(p => uOf(w, ...p)[0]), lo = Math.min(...us), hi = Math.max(...us);
  const top = w.top?.length > 1 ? w.top : [[lo, w.z[1]], [hi, w.z[1]]], cuts = new Set([lo, hi]);
  for (const o of ops) for (const u of o.u) if (u > lo && u < hi) cuts.add(u);
  for (let i = 0; i < top.length; i++) {
    if (top[i][0] > lo && top[i][0] < hi) cuts.add(top[i][0]);
    const [a, b] = [top[i], top[i + 1]]; if (!b || a[1] === b[1]) continue;
    for (const o of ops) for (const z of o.z) if (z > a[1] !== z > b[1]) { const u = a[0] + (b[0] - a[0]) * (z - a[1]) / (b[1] - a[1]); if (u > lo && u < hi) cuts.add(u); }
  }
  const U = [...cuts].sort((a, b) => a - b), eu = p => uOf(w, p[0], p[1])[0];
  for (let i = 0; i + 1 < U.length; i++) {
    const [u0, u1] = [U[i], U[i + 1]], mid = (u0 + u1) / 2; if (u1 - u0 < 1e-6) continue;
    const c = w.e[0] * w.o[0] + w.e[1] * w.o[1];
    const strip = w.poly ? clipHalf(clipHalf(foot, w.e[0], w.e[1], c + u0), -w.e[0], -w.e[1], -c - u1) : quad(w, w.t, u0, u1);
    if (strip.length < 3) continue;
    let k = 0; while (k + 2 < top.length && top[k + 1][0] <= mid) k++;
    const [a, b] = [top[k], top[k + 1]], g = b[0] - a[0] ? (b[1] - a[1]) / (b[0] - a[0]) : 0, beyond = mid < a[0] ? a[1] : mid > b[0] ? b[1] : null;
    const zTop = p => beyond ?? a[1] + g * (eu(p) - a[0]), zMid = beyond ?? a[1] + g * (mid - a[0]);
    let z = w.z[0];
    for (const o of ops.filter(o => o.u[0] < mid && o.u[1] > mid).sort((p, q) => p.z[0] - q.z[0])) {
      if (o.z[0] > z + 1e-6 && o.z[0] < zMid) { const [p, q] = [z, o.z[0]]; prism(strip, [], () => p, () => q); }
      z = Math.max(z, o.z[1]);
    }
    if (z < zMid - 1e-6) { const p = z; prism(strip, [], q => Math.min(p, zTop(q)), zTop); }
  }
}

// What a window or door looks like when the data has only its hole: a frame, glass, a rail or a leaf.
export const openingFrame = (m, o) => o.line ? {...frameOf(o.line), t: o.t} : m.by.walls.get(o.wall);
function plainOpening(m, o) {
  const f = openingFrame(m, o), [u0, u1] = o.u, [z0, z1] = o.z, h = Math.min(4, f.t) / 2, F = Math.min(2, (u1 - u0) / 8), frame = [], glass = [];
  const box = (list, a, b, k0, k1, c, d) => { if (b > a && d > c) list.push({poly: [along(f, a, k0), along(f, b, k0), along(f, b, k1), along(f, a, k1)], z: [c, d]}); };
  if (o.type === 'opening') return {frame, glass};
  const door = o.type === 'door', foot = door ? z0 : z0 + F, head = o.transom ?? z1;
  box(frame, u0, u0 + F, -h, h, z0, z1); box(frame, u1 - F, u1, -h, h, z0, z1); box(frame, u0 + F, u1 - F, -h, h, z1 - F, z1);
  if (!door) box(frame, u0 + F, u1 - F, -h, h, z0, z0 + F);
  if (o.transom) { box(frame, u0 + F, u1 - F, -h, h, o.transom - F / 2, o.transom + F / 2); box(glass, u0 + F, u1 - F, -0.25, 0.25, o.transom + F / 2, z1 - F); }
  const a = u0 + F, b = u1 - F, mid = (a + b) / 2, up = o.transom ? head - F / 2 : z1 - F;
  if (o.works === 'slide') { box(glass, a, mid + 1, -h / 2 - 0.5, -h / 2 + 0.5, foot, up); box(glass, mid - 1, b, h / 2 - 0.5, h / 2 + 0.5, foot, up); }
  else if (!door) { const r = (foot + up) / 2; box(glass, a, b, -0.25, 0.25, foot, up); if (o.works === 'double-hung') box(frame, a, b, -h / 2, h / 2, r - 0.75, r + 0.75); if (o.works === 'casement' && b - a > 40) box(frame, mid - 1, mid + 1, -h / 2, h / 2, foot, up); }
  else { box(frame, a, b, -0.875, 0.875, foot, up); }
  return {frame, glass};
}

// The outline of the walls standing at a height, windows and doors filled in: [{pts, tags: [wall, ...]}], model inches.
export function footprint(m, z, era) {
  const k = `foot/${z}/${era}`; if (m.cache.has(k)) return m.cache.get(k);
  const show = shownIn(m, era), out = regions(m.walls.filter(w => { const s = show(w); return s && s !== 'gone' && w.z[0] < z && Math.max(w.z[1], ...(w.top || []).map(p => p[1])) > z; }).map(w => ({loops: [footprintOf(w)], tag: w})));
  m.cache.set(k, out);
  return out;
}

// ---------------------------------------------------------------- what is where
const roomsOn = (m, storey, era) => { const show = shownIn(m, era); return m.rooms.filter(r => r.storey === storey && show(r) && show(r) !== 'gone'); };

export function pick(m, storeyId, [x, y], era = m.era) {
  const s = m.by.storeys.get(storeyId) || m.storeys[0];
  const hit = roomsOn(m, s.id, era).filter(r => inRoom(r, x, y)).sort((a, b) => Math.abs(signedArea(a.poly)) - Math.abs(signedArea(b.poly)))[0];
  if (hit) return {room: hit.id};
  return footprint(m, s.z + s.cut, era).some(l => signedArea(l.pts) > 0 && inPoly(l.pts, x, y)) ? {inside: true} : {outside: true};
}

export function roomsIn(m, ids, era) {
  const there = ids.map(id => m.by.rooms.get(id)).filter(Boolean).map(r => {
    if (era === 'both' || eraOf(r, era)) return r.id;
    const b = boxOf(r.poly), mid = [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2], [p, q, s] = triangulate(r.poly, r.holes);   // its middle, or somewhere in it when that is outside
    return pick(m, r.storey, inRoom(r, ...mid) || !s ? mid : [(p[0] + q[0] + s[0]) / 3, (p[1] + q[1] + s[1]) / 3], era).room;
  });
  return [...new Set(there.filter(Boolean))];
}

export function roomWalls(m, roomId) {
  const r = m.by.rooms.get(roomId); if (!r) return [];
  const n = r.poly.length, out = [];
  for (let i = 0; i < n; i++) {
    const a = r.poly[i], b = r.poly[(i + 1) % n], length = Math.hypot(b[0] - a[0], b[1] - a[1]); if (length < 1e-6) continue;
    const look = [(b[1] - a[1]) / length || 0, -(b[0] - a[0]) / length || 0], open = r.open.includes(i);
    out.push({i, a, b, length, look, open, basis: open ? worst('estimated', r.basis) : r.basis});
  }
  const names = out.map(w => facing(m, w.look)), whole = names.every(Boolean), seen = {};
  out.forEach((w, k) => { if (!whole) { w.name = `Wall ${w.i + 1}`; return; } const c = seen[names[k]] = (seen[names[k]] || 0) + 1; w.name = `${names[k]} wall${c > 1 ? ` ${c}` : ''}`; });
  return out;
}

// The direction a room is square to, as close to "across the page" as its longest wall allows.
export function roomAxis(m, r) {
  const w = r.poly.map((p, i) => { const q = r.poly[(i + 1) % r.poly.length]; return [q[0] - p[0], q[1] - p[1]]; }).reduce((a, b) => Math.hypot(...b) > Math.hypot(...a) + 1e-6 ? b : a), l = Math.hypot(...w);
  let d = [w[0] / l, w[1] / l];
  const page = v => v[0] * m.turn.c - v[1] * m.turn.s;
  if (Math.abs(page(d)) < Math.SQRT1_2 - 1e-9) d = [-d[1], d[0]];
  return (page(d) < 0 ? d.map(v => -v) : d).map(v => v || 0);
}
export function roomSize(m, roomId) {
  const r = m.by.rooms.get(roomId); if (!r) return null;
  const e = roomAxis(m, r), b = boxOf(r.poly.map(p => [p[0] * e[0] + p[1] * e[1], p[1] * e[0] - p[0] * e[1]])), z = roomZ(m, r);
  return {w: b[2] - b[0], d: b[3] - b[1], area: (Math.abs(signedArea(r.poly)) - r.holes.reduce((s, h) => s + Math.abs(signedArea(h)), 0)) / 144, ceiling: z.ceiling, basis: r.open.length ? worst('estimated', r.basis) : r.basis};
}
export function floorArea(m, storeyId, era = m.era) {   // of one version: 'both' has no one area, so it is the first view's
  const rs = m.rooms.filter(r => r.storey === storeyId && !r.outdoor && eraOf(r, era === 'both' ? m.era : era));
  return {area: rs.reduce((s, r) => s + roomSize(m, r.id).area, 0), basis: rs.length ? worst(...rs.map(r => r.basis)) : 'unknown'};
}

export function layersPresent(m) {
  const on = new Set(['dims-overall', 'dims-mine', 'grid', ...(m.object ? ['site'] : [])]), dims = (...l) => l.forEach(x => on.add(x));
  if (m.walls.length || m.rooms.length) on.add('walls');
  if (m.openings.length) { on.add('openings'); dims('dims-openings', 'dims-heights'); if (m.openings.some(o => o.swing)) on.add('swings'); if (m.openings.some(o => o.tag)) on.add('tags'); }
  if (m.stairs.length) on.add('stairs');
  if (m.rooms.length) dims('names', 'areas', 'structure', 'dims-rooms', 'dims-heights');
  for (const i of m.items) {
    on.add(i.layer);
    if (isPart(m, i)) { if (m.object) dims('dims-heights'); dims('dims-items', 'labels'); const s = m.by.storeys.get(i.storey); if (i.box[2] >= s.z + (m.object ? 1 : s.cut)) on.add('overhead'); }   // the cut of a thing comes down to 1 in
  }
  if ([m.storeys, m.rooms, m.walls, m.openings, m.stairs, m.items].some(l => l.some(t => t.basis === 'estimated' || t.basis === 'unknown' || Object.values(t.basis_of || {}).some(b => b === 'estimated' || b === 'unknown')))) on.add('estimated');
  return new Set(LAYERS.map(l => l.id).filter(id => on.has(id)));
}

const OK = {ok: true}, no = why => ({ok: false, why});
export function capabilities(m, {storey, rooms = [], era = m.era} = {}) {
  const s = m.by.storeys.get(storey) || m.by.storeys.get(m.by.rooms.get(rooms[0])?.storey) || m.storeys[0], show = shownIn(m, era), here = t => show(t) && show(t) !== 'gone';
  const z = s.z + s.cut, top = s.z + (s.ceiling ?? (m.storeys.find(t => t.z > s.z + 60)?.z ?? s.z + 96) - s.z), line = (kind, ok = () => true) => m.linework.some(l => l.view.kind === kind && ok(l.view) && (l.view.era == null || l.view.era === era));
  const walls = m.walls.some(here), on = m.rooms.some(r => r.storey === s.id && here(r)), solid = m.items.filter(here);
  const plan = on || m.walls.some(w => here(w) && w.z[0] < z && w.z[1] > z) || m.openings.some(o => here(o) && o.line) || line('plan', v => v.storey === s.id);
  const up = solid.some(i => i.shapes.length && i.box[5] > z && i.box[2] < top + 1 && (['services'].includes(i.layer) || i.type === 'beam' || (i.type === 'ceiling' && i.box[2] > z)));
  const wall = rooms.length === 1 && m.by.rooms.has(rooms[0]);
  if (m.object) { const ok = solid.some(i => isPart(m, i) && i.shapes.length) ? OK : no('No solids are in the data'), not = no('This is a thing, not a building'); return {plan: ok, section: ok, side: ok, ceiling: not, wall: not, above: not}; }
  return {
    plan: plan ? OK : no(`Nothing is recorded on ${s.name.toLowerCase()}`),
    ceiling: up || line('ceiling', v => v.storey === s.id) ? OK : no(`No lights, beams or ceilings are in the data for ${s.name.toLowerCase()}`),
    section: walls || m.rooms.some(here) || solid.length || line('section') ? OK : no('A section needs walls or rooms in the data'),
    wall: wall ? OK : no(m.rooms.length ? 'Pick one room to see its walls' : 'Rooms are not in the data'),
    side: (walls && (solid.some(i => i.layer === 'roof' && i.shapes.length) || m.walls.some(w => w.top && here(w)))) || line('side') ? OK : no('Sides need roof and wall solids'),
    above: solid.some(i => i.layer === 'roof' && i.shapes.length) || line('above') ? OK : no('A roof plan needs roof solids'),
  };
}

// ---------------------------------------------------------------- checking a file
// Every coordinate a number and there: anything else would throw, or draw nonsense, further on.
function checkNumbers(json, bad) {
  const num = Number.isFinite, xy = p => Array.isArray(p) && p.length === 2 && p.every(num), line = l => Array.isArray(l) && l.length === 2 && l.every(xy), range = xy, poly = p => Array.isArray(p) && p.every(xy);
  const need = (at, ok, text) => { if (!ok) bad(at, text); }, height = v => v == null || num(v);
  const surface = z => num(z) || (Array.isArray(z) && z.length === 3 && z.every(num));
  const shape = s => s && (s.v ? Array.isArray(s.v) && s.v.length % 3 === 0 && s.v.every(num) && Array.isArray(s.f) && s.f.every(Number.isInteger) : poly(s.poly) && s.poly.length > 2 && (s.holes || []).every(poly) && Array.isArray(s.z) && s.z.length === 2 && s.z.every(surface));
  const each = (k, f) => { if (json[k] == null) return; if (!Array.isArray(json[k])) return bad(k, 'This should be a list'); for (const t of json[k]) { if (!t || typeof t !== 'object') bad(k, 'Something in this list is not a thing'); else f(t, `${k}/${t.id}`); } };
  each('storeys', (s, at) => { need(at, num(s.z), 'Its floor height "z" is not a number'); need(at, height(s.ceiling) && height(s.cut), 'Its ceiling or cut height is not a number'); });
  each('rooms', (r, at) => { need(at, poly(r.poly) && (r.holes || []).every(poly), 'A corner of its outline is missing or not a number'); need(at, height(r.floor) && height(r.ceiling), 'Its floor or ceiling height is not a number'); });
  each('walls', (w, at) => { need(at, line(w.line), 'Its line needs two points, each two numbers'); need(at, num(w.t) && w.t > 0, 'Its thickness "t" has to be more than 0'); need(at, range(w.z), 'Its bottom and top "z" need two numbers'); need(at, (w.top == null || poly(w.top)) && (w.poly == null || poly(w.poly)), 'A point of its top or outline is missing or not a number'); });
  each('openings', (o, at) => {
    need(at, range(o.u), 'Its two ends "u" along the wall are missing or not numbers'); need(at, range(o.z), 'Its sill and head "z" are missing or not numbers'); need(at, o.transom == null || num(o.transom), 'Its transom is not a number');
    if (o.wall == null) need(at, line(o.line) && num(o.t) && o.t > 0, 'It is in no wall, so it needs its own "line" and a thickness "t" of more than 0');
    need(at, (o.shapes || []).every(shape), 'A corner of its shapes is missing or not a number');
  });
  each('stairs', (s, at) => { need(at, poly(s.path) && s.path.length > 1, 'Its path needs two points or more, each two numbers'); need(at, s.z == null || range(s.z), 'Its heights "z" need two numbers'); need(at, num(s.width) && s.width > 0 && num(s.risers) && s.risers >= 1 && (s.tread == null || (num(s.tread) && s.tread > 0)), 'Its width, risers and tread have to be more than 0'); need(at, (s.shapes || []).every(shape), 'A corner of its shapes is missing or not a number'); });
  each('items', (i, at) => need(at, Array.isArray(i.shapes) && i.shapes.length && i.shapes.every(shape), 'It has no shape, or a corner that is not a number'));
  each('sides', (s, at) => need(at, xy(s.look) && Math.hypot(...s.look) > 1e-6, 'Which way it looks is not a direction'));
  each('levels', (l, at) => { need(at, num(l.z), 'Its height "z" is not a number'); need(at, typeof l.name === 'string' && l.name.length > 0, 'A level needs a name'); });
  each('cuts', (c, at) => need(at, line(c.line), 'Its line needs two points, each two numbers'));
  for (const [k, list] of Object.entries(BASIS_FIELDS)) each(k, (t, at) => { for (const [f, b] of Object.entries(t.basis_of || {})) { need(at, list.includes(f), `"basis_of" can't name "${f}" here${list.length ? `: ${list.join(', ')}` : ', only the thing as a whole has a basis'}`); need(at, BASIS.includes(b), `"${b}" is not one of ${BASIS.join(', ')}`); } });
  const fills = ['poche', 'room', 'glass', 'thing', 'ground'], ids = new Set(LAYERS.map(l => l.id));
  for (const [i, l] of (Array.isArray(json.linework) ? json.linework : []).entries()) for (const p of l?.prims || []) {
    const at = `linework/${i}`;
    if (!ids.has(p?.layer)) { bad(at, `No layer "${String(p?.layer).slice(0, 40)}"`); break; }
    if (!(p.t === 'fill' ? fills.includes(p.fill) && Array.isArray(p.loops) && p.loops.every(poly) : p.t === 'line' ? poly(p.pts) && p.pts.length > 1 : p.t === 'arc' ? xy(p.c) && num(p.r) && num(p.a0) && num(p.a1) : p.t === 'text' && xy(p.at) && typeof p.text === 'string')) { bad(at, 'A line, area or text in it is not in the form docs/diagrams.md gives'); break; }
  }
}
export function checkModel(json) {
  const out = [], say = (level, at, text) => out.push({level, at, text}), bad = (at, text) => say('error', at, text), odd = (at, text) => say('warning', at, text);
  if (json && typeof json === 'object') checkNumbers(json, bad);
  if (out.length) return out;
  let m;
  try { m = loadModel(json); } catch (e) { return [{level: 'error', at: '', text: e.message}]; }
  const eras = new Set(m.eras.map(e => e.id)), nameless = new Set();
  if (json.subject != null && !['building', 'object'].includes(json.subject)) bad('subject', '"subject" is "building" or "object"');
  if (m.object && (m.rooms.length || m.walls.length)) bad('subject', 'A diagram of an object has parts ("items"), not rooms or walls');
  for (const k of ['storeys', 'rooms', 'walls', 'openings', 'stairs', 'items', 'levels', 'sides', 'cuts', 'eras']) {
    const seen = new Set();
    for (const t of json[k] || []) {
      const at = `${k}/${t.id}`;
      if (typeof t.id !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(t.id)) bad(at, 'An id is letters, digits, "-", "_" and "."');
      if (seen.has(t.id)) bad(at, 'This id is used twice'); seen.add(t.id);
      for (const e of t.eras || []) if (!eras.has(e)) bad(at, `No era "${e}"`);
      if (!['sides', 'cuts', 'eras'].includes(k) && !t.basis) nameless.add(k);
      if (t.basis && !BASIS.includes(t.basis)) bad(at, `"${t.basis}" is not one of ${BASIS.join(', ')}`);
    }
  }
  if (eras.has('both')) bad('eras/both', '"both" is taken: it means before and after together');
  if (json.era != null && !eras.has(json.era)) bad('era', `No era "${json.era}"`);
  if (nameless.size) odd([...nameless].join(', '), 'Some have no "basis": they are drawn as estimated');
  json.storeys.forEach((s, i) => { if (i && s.z <= json.storeys[i - 1].z) bad(`storeys/${s.id}`, 'Storeys run lowest first'); if (m.object) return; if (s.ceiling == null) odd(`storeys/${s.id}`, 'No ceiling height'); else if (s.ceiling <= (s.cut ?? 48)) odd(`storeys/${s.id}`, 'The plan cut is above the ceiling: "cut" and "ceiling" are heights above the floor'); });
  const storey = (at, id) => { if (id != null && !m.by.storeys.has(id)) bad(at, `No storey "${id}"`); };
  for (const r of json.rooms || []) {
    const at = `rooms/${r.id}`, n = r.poly?.length || 0; storey(at, r.storey);
    if (n < 3) { bad(at, 'A room needs three corners or more'); continue; }
    if (signedArea(r.poly) < 0) bad(at, 'Its outline runs clockwise; go counterclockwise');
    if (same(r.poly[0], r.poly[n - 1])) bad(at, "Don't repeat the first corner at the end");
    for (const i of r.open || []) if (!(i >= 0 && i < n)) bad(at, `Open edge ${i}: it has edges 0 to ${n - 1}`);
    for (let i = 0; i < n; i++) for (let j = i + 2; j < n; j++) if ((i || j < n - 1) && crosses(r.poly[i], r.poly[i + 1], r.poly[j], r.poly[(j + 1) % n])) { bad(at, 'Its outline crosses itself'); i = n; break; }
  }
  const loops = r => [r.poly, ...r.holes.map(h => signedArea(h) > 0 ? [...h].reverse() : h)];
  const area = (a, b) => regions([{loops: loops(a), set: 0}, {loops: loops(b), set: 1}], (x, y) => x && y).reduce((s, l) => s + signedArea(l.pts), 0) / 144;
  for (const [i, a] of m.rooms.entries()) for (const b of m.rooms.slice(i + 1)) if (a.storey === b.storey && meet(a, b)) { const s = area(a, b); if (s > 1) odd(`rooms/${b.id}`, `Overlaps ${a.id} by ${s.toFixed(1)} sq ft`); }
  for (const w of json.walls || []) {
    if (dist2(...w.line) < 1e-6) bad(`walls/${w.id}`, 'It has no length');
    if (!(w.z[1] > w.z[0])) bad(`walls/${w.id}`, 'Its top is not above its bottom');
    if (w.top?.some((p, i) => i && p[0] < w.top[i - 1][0])) bad(`walls/${w.id}`, '"top" runs along the wall from its first point');
  }
  for (const o of json.openings || []) {
    const at = `openings/${o.id}`, w = m.by.walls.get(o.wall);
    if (o.wall != null && !w) { bad(at, `No wall "${o.wall}"`); continue; }
    if (!(o.u[1] > o.u[0]) || !(o.z[1] > o.z[0])) bad(at, 'Its two ends, or its sill and head, are the wrong way round');
    if (!w) continue;
    if (o.u[0] < -0.5 || o.u[1] > w.L + 0.5) bad(at, `It runs past the end of ${o.wall}: ${o.u.join(' to ')} on a wall ${+w.L.toFixed(2)} long`);
    if (o.z[0] < w.z[0] - 0.5 || o.z[1] > Math.max(w.z[1], ...(w.top || []).map(p => p[1])) + 0.5) odd(at, `It is taller than ${o.wall}: are its heights absolute?`);
    if (o.transom != null && !(o.transom > o.z[0] && o.transom < o.z[1])) odd(at, 'The transom is not between the sill and the head');
    for (const p of json.openings) if (p.id > o.id && p.wall === o.wall && p.u[0] < o.u[1] - 0.1 && p.u[1] > o.u[0] + 0.1 && p.z[0] < o.z[1] - 0.1 && p.z[1] > o.z[0] + 0.1 && (!o.eras || !p.eras || o.eras.some(e => p.eras.includes(e)))) odd(at, `It overlaps ${p.id}`);
  }
  for (const s of json.stairs || []) {
    const at = `stairs/${s.id}`; storey(at, s.from); storey(at, s.to);
    if (!s.z) odd(at, 'No heights: which floors it is drawn on is worked out from "from" and "to"'); else if (!(s.z[1] > s.z[0])) bad(at, 'The path goes up: its first height is the bottom');
    if (!s.shapes) odd(at, 'No solids: it is on plans but not in sections');
  }
  for (const i of json.items || []) {
    const at = `items/${i.id}`, t = m.items.find(t => t.id === i.id); storey(at, i.storey);
    if (!Object.hasOwn(TYPE_LAYER, i.type)) odd(at, `Type "${i.type}" is not known: it is listed with the fixtures`);
    if (i.room != null) {
      const r = m.by.rooms.get(i.room); if (!r) bad(at, `No room "${i.room}"`);
      else if (i.type !== 'trim' && i.type !== 'light') { const b = boxOf(r.poly); if (t.box[0] < b[0] - 1 || t.box[1] < b[1] - 1 || t.box[3] > b[2] + 1 || t.box[4] > b[3] + 1) odd(at, `It pokes out of ${i.room}`); }
    }
    if (!Number.isFinite(t.box[0])) bad(at, 'It has no shape, or a corner that is not a number');
  }
  let mesh = 0;
  for (const k of ['openings', 'stairs', 'items']) for (const t of json[k] || []) for (const s of t.shapes || []) if (s.v) {
    const at = `${k}/${t.id}`, n = s.v.length / 3, edge = new Map(), weld = new Map(), w = Array.from({length: n}, (_, i) => { const key = [0, 1, 2].map(c => Math.round(s.v[i * 3 + c] * 128)).join(); if (!weld.has(key)) weld.set(key, i); return weld.get(key); });
    if (s.f.some(i => !(i >= 0 && i < n))) { bad(at, 'A face uses a corner that is not there'); continue; }
    for (let i = 0; i + 2 < s.f.length; i += 3) for (let c = 0; c < 3; c++) { const a = w[s.f[i + c]], b = w[s.f[i + (c + 1) % 3]]; if (a !== b) { const key = a < b ? `${a},${b}` : `${b},${a}`; edge.set(key, (edge.get(key) || 0) + (a < b ? 1 : -1)); } }
    if ([...edge.values()].some(Boolean) && !mesh++) odd(at, 'A mesh here is not closed: where a cut goes through it may be drawn wrong');
  }
  if (mesh > 1) odd('items', `${mesh} meshes in all are not closed`);
  for (const c of json.cuts || []) if (dist2(...c.line) < 1) bad(`cuts/${c.id}`, 'The cut has no length');
  if (!out.some(p => p.level === 'error')) { const n = solids(m).T.length / 9; if (n > TRIANGLES) odd('', `${n.toLocaleString('en-US')} triangles; ${TRIANGLES.toLocaleString('en-US')} is the budget for a phone`); }
  return out;
}
