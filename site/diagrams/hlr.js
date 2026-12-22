// hlr.js: hidden-line removal for diagrams. Triangles seen straight on, cut by a plane, turned into
// the lines a drafter would draw. Pure math: no DOM, no three.js, runs in node and in a worker.
//
// Everything here is in VIEW coordinates, in the model's own unit:
//   u  to the right on the page      v  up the page      w  away from the reader; the cut is w = 0
// Triangles nearer than the cut (w < 0) are thrown away, what the cut goes through comes back as
// `caps`, and what stands beyond comes back as `lines` with everything hidden left out. It is exact
// (each edge is clipped against each triangle in front of it), so the lines are good for DXF and for
// snapping dimensions to, not just for looking at.
//
//   hiddenLine({tris, ids}, {bounds, far, eps, crease, group, only, solidCaps}) -> {caps, lines, stats}
//     tris     Float64Array or Float32Array, 9 numbers a triangle: u, v, w of each corner
//     ids      Uint32Array, one a triangle: which thing it belongs to
//     bounds   [u0, v0, u1, v1]: ignore what falls outside (optional)
//     far      leave out lines further than this (optional); what is there still hides and is hidden
//     eps      how much nearer a surface must be to hide a line (default 0.03)
//     crease   degrees: a fold flatter than this is a curve, not an edge (default 30)
//     group    (id) => key: edges between flush faces of one group are seams, not lines (default: the id;
//              walls want one key per material, or a joint shows where two walls meet)
//     only     (id) => true to look for lines of these things only; the rest still hide them (default: everything)
//     solidCaps  extra regions the cut goes through, [{loops: [[[u, v], ...], ...]}], that hide what is behind
//   caps:  [{id, loops: [[[u, v], ...], ...]}]    fill with the NONZERO rule; loops may overlap
//   lines: [{a: [u, v], b: [u, v], w, id, weight}]   weight 'profile' | 'object' | 'fine'
//
//   regions(parts, keep) joins, subtracts or intersects filled outlines (the caps of one wall into one shape).
//
// What a drafter leaves out, it leaves out: the seam where two boxes of one wall meet, the far edge
// that lies exactly behind a near one, the same line drawn twice.

const PROFILE = 12, OBJECT = 0.4;   // how far the drawing steps back across an edge, in inches: its weight

// ---------------------------------------------------------------- clipping at the cut
function clip(T, I, bounds) {
  const n = I.length, out = [], ids = [];
  const [u0, v0, u1, v1] = bounds || [-Infinity, -Infinity, Infinity, Infinity];
  const p = new Float64Array(12);
  for (let i = 0; i < n; i++) {
    const o = i * 9;
    const a = T[o + 2], b = T[o + 5], c = T[o + 8];
    if (a < 1e-6 && b < 1e-6 && c < 1e-6) continue;
    if (Math.max(T[o], T[o + 3], T[o + 6]) < u0 || Math.min(T[o], T[o + 3], T[o + 6]) > u1) continue;
    if (Math.max(T[o + 1], T[o + 4], T[o + 7]) < v0 || Math.min(T[o + 1], T[o + 4], T[o + 7]) > v1) continue;
    if (a >= 0 && b >= 0 && c >= 0) { for (let k = 0; k < 9; k++) out.push(T[o + k]); ids.push(I[i]); continue; }
    let m = 0;
    for (let k = 0; k < 3; k++) {
      const q = o + k * 3, r = o + ((k + 1) % 3) * 3, wq = T[q + 2], wr = T[r + 2];
      if (wq >= 0) { p[m * 3] = T[q]; p[m * 3 + 1] = T[q + 1]; p[m * 3 + 2] = wq; m++; }
      if (wq >= 0 !== wr >= 0) {
        const t = wq / (wq - wr);
        p[m * 3] = T[q] + (T[r] - T[q]) * t; p[m * 3 + 1] = T[q + 1] + (T[r + 1] - T[q + 1]) * t; p[m * 3 + 2] = 0; m++;
      }
    }
    for (let k = 1; k + 1 < m; k++) {
      out.push(p[0], p[1], p[2], p[k * 3], p[k * 3 + 1], p[k * 3 + 2], p[k * 3 + 3], p[k * 3 + 4], p[k * 3 + 5]);
      ids.push(I[i]);
    }
  }
  return {T: Float64Array.from(out), I: Uint32Array.from(ids)};
}

// ---------------------------------------------------------------- what the cut goes through
// Segments keep the solid on one side, so a nonzero fill is right even where two boxes of one wall overlap.
export function sliceTriangles(T, I) {
  const by = new Map();
  for (let i = 0; i < I.length; i++) {
    const o = i * 9, a = T[o + 2], b = T[o + 5], c = T[o + 8];
    const sa = a >= 0, sb = b >= 0, sc = c >= 0;
    if (sa === sb && sb === sc) continue;
    const pt = [];
    for (let k = 0; k < 3; k++) {
      const q = o + k * 3, r = o + ((k + 1) % 3) * 3, wq = T[q + 2], wr = T[r + 2];
      if (wq >= 0 !== wr >= 0) { const t = wq / (wq - wr); pt.push([T[q] + (T[r] - T[q]) * t, T[q + 1] + (T[r + 1] - T[q + 1]) * t, wq >= 0]); }
    }
    if (pt.length < 2) continue;
    const [p, q] = pt[0][2] ? pt : [pt[1], pt[0]];
    if (Math.abs(p[0] - q[0]) + Math.abs(p[1] - q[1]) < 1e-6) continue;
    let l = by.get(I[i]); if (!l) by.set(I[i], l = []);
    l.push([p[0], p[1], q[0], q[1]]);
  }
  const caps = [];
  for (const [id, segs] of by) { const loops = chain(segs); if (loops.length) caps.push({id, loops}); }
  return caps;
}

function chain(segs, q = 256) {
  const key = (x, y) => Math.round(x * q) + ',' + Math.round(y * q);
  const from = new Map(), pair = new Map();
  segs = segs.filter(s => {   // two boxes of one wall, flush: where they meet the two sides cancel
    const a = key(s[0], s[1]), b = key(s[2], s[3]), back = pair.get(b + '>' + a);
    if (back?.length) { back.pop().off = true; s.off = true; } else { const l = pair.get(a + '>' + b); if (l) l.push(s); else pair.set(a + '>' + b, [s]); }
    return true;
  }).filter(s => !s.off);
  segs.forEach((s, i) => { const k = key(s[0], s[1]); const l = from.get(k); if (l) l.push(i); else from.set(k, [i]); });
  const used = new Uint8Array(segs.length), loops = [];
  for (let i = 0; i < segs.length; i++) {
    if (used[i]) continue;
    const loop = []; let j = i;
    while (j != null && !used[j]) {
      used[j] = 1; loop.push([segs[j][0], segs[j][1]]);
      const next = from.get(key(segs[j][2], segs[j][3]));
      const last = segs[j]; j = next?.find(k => !used[k]);
      if (j == null && key(last[2], last[3]) !== key(loop[0][0], loop[0][1])) loop.push([last[2], last[3]]);   // an open mesh: close it straight across
    }
    const t = straight(loop);
    if (t.length > 2) loops.push(t);
  }
  return loops;
}
function straight(loop) {   // drop the points a flat run was split at
  const n = loop.length;
  return loop.filter((p, i) => {
    const a = loop[(i + n - 1) % n], b = loop[(i + 1) % n];
    const x1 = p[0] - a[0], y1 = p[1] - a[1], x2 = b[0] - p[0], y2 = b[1] - p[1];
    return Math.abs(x1 * y2 - y1 * x2) > 1e-4 * (Math.hypot(x1, y1) + Math.hypot(x2, y2)) || x1 * x2 + y1 * y2 < 0;
  });
}

// ---------------------------------------------------------------- the edges worth drawing
const hash = (a, b, c, d, mask) => {
  let h = Math.imul(a, 73856093) ^ Math.imul(b, 19349663) ^ Math.imul(c, 83492791) ^ Math.imul(d, 2654435761 | 0);
  h ^= h >>> 15; return h & mask;
};
function featureEdges(T, I, N, crease) {
  const n = I.length, cos = Math.cos(crease * Math.PI / 180), Q = 128;
  // weld corners that coincide within one thing
  let size = 1024; while (size < n * 6) size *= 2;
  const slot = new Int32Array(size).fill(-1), V = new Int32Array(n * 3), key = new Int32Array(n * 12), pos = new Float64Array(n * 9);
  let nv = 0;
  for (let i = 0; i < n * 3; i++) {
    const a = Math.round(T[i * 3] * Q), b = Math.round(T[i * 3 + 1] * Q), c = Math.round(T[i * 3 + 2] * Q), d = I[(i / 3) | 0];
    let h = hash(a, b, c, d, size - 1), s;
    while ((s = slot[h]) >= 0 && (key[s * 4] !== a || key[s * 4 + 1] !== b || key[s * 4 + 2] !== c || key[s * 4 + 3] !== d)) h = (h + 1) & (size - 1);
    if (s < 0) { s = slot[h] = nv++; key[s * 4] = a; key[s * 4 + 1] = b; key[s * 4 + 2] = c; key[s * 4 + 3] = d; pos[s * 3] = T[i * 3]; pos[s * 3 + 1] = T[i * 3 + 1]; pos[s * 3 + 2] = T[i * 3 + 2]; }
    V[i] = s;
  }
  slot.fill(-1);
  const E = new Int32Array(n * 3 * 5); let ne = 0;   // va, vb, face, other face (-1 open), marked
  for (let f = 0; f < n; f++) for (let k = 0; k < 3; k++) {
    const x = V[f * 3 + k], y = V[f * 3 + (k + 1) % 3];
    if (x === y) continue;
    const a = Math.min(x, y), b = Math.max(x, y);
    let h = hash(a, b, 0, 0, size - 1), s;
    while ((s = slot[h]) >= 0 && (E[s * 5] !== a || E[s * 5 + 1] !== b)) h = (h + 1) & (size - 1);
    if (s < 0) { s = slot[h] = ne++; E[s * 5] = a; E[s * 5 + 1] = b; E[s * 5 + 2] = f; E[s * 5 + 3] = -1; continue; }
    const g = E[s * 5 + 2], dot = N[f * 3] * N[g * 3] + N[f * 3 + 1] * N[g * 3 + 1] + N[f * 3 + 2] * N[g * 3 + 2];
    if (E[s * 5 + 3] < 0) E[s * 5 + 3] = f;
    if (dot < cos || (dot < 0.9999 && N[f * 3 + 2] > 0 !== N[g * 3 + 2] > 0)) E[s * 5 + 4] = 1;
  }
  const out = [];
  for (let s = 0; s < ne; s++) {
    if (E[s * 5 + 3] >= 0 && !E[s * 5 + 4]) continue;
    const a = E[s * 5] * 3, b = E[s * 5 + 1] * 3;
    if (pos[a + 2] < 1e-4 && pos[b + 2] < 1e-4) continue;                                          // on the cut: the cap's own outline
    if (Math.hypot(pos[a] - pos[b], pos[a + 1] - pos[b + 1]) < 1e-3) continue;                      // seen end on
    out.push([pos[a], pos[a + 1], pos[a + 2], pos[b], pos[b + 1], pos[b + 2], I[E[s * 5 + 2]]]);
  }
  return out;
}

// ---------------------------------------------------------------- the whole job
export function hiddenLine({tris, ids}, o = {}) {
  const eps = o.eps ?? 0.03, far = o.far ?? Infinity, group = o.group || (id => id);
  const caps = sliceTriangles(tris, ids);
  const {T, I} = clip(tris, ids, o.bounds), n = I.length;
  const stats = {triangles: n, edges: 0};
  if (!n) return {caps, lines: [], stats};

  // each triangle's normal, its plane w = p0 + p1 u + p2 v, and its box
  const N = new Float64Array(n * 3), P = new Float64Array(n * 3), flat = new Uint8Array(n);
  let u0 = Infinity, v0 = Infinity, u1 = -Infinity, v1 = -Infinity;
  for (let i = 0; i < n; i++) {
    const q = i * 9, ax = T[q + 3] - T[q], ay = T[q + 4] - T[q + 1], az = T[q + 5] - T[q + 2], bx = T[q + 6] - T[q], by = T[q + 7] - T[q + 1], bz = T[q + 8] - T[q + 2];
    let x = ay * bz - az * by, y = az * bx - ax * bz, z = ax * by - ay * bx;
    const l = Math.hypot(x, y, z) || 1; x /= l; y /= l; z /= l;
    N[i * 3] = x; N[i * 3 + 1] = y; N[i * 3 + 2] = z;
    if (Math.abs(z) < 1e-4) flat[i] = 1;   // edge on: hides nothing
    else { P[i * 3 + 1] = -x / z; P[i * 3 + 2] = -y / z; P[i * 3] = T[q + 2] + (x * T[q] + y * T[q + 1]) / z; }
    for (let k = 0; k < 9; k += 3) { if (T[q + k] < u0) u0 = T[q + k]; if (T[q + k] > u1) u1 = T[q + k]; if (T[q + k + 1] < v0) v0 = T[q + k + 1]; if (T[q + k + 1] > v1) v1 = T[q + k + 1]; }
  }
  if (o.bounds) { u0 = Math.max(u0, o.bounds[0]); v0 = Math.max(v0, o.bounds[1]); u1 = Math.min(u1, o.bounds[2]); v1 = Math.min(v1, o.bounds[3]); }
  // a grid over the page: which triangles can be in front of a spot
  const W = Math.max(u1 - u0, 1e-3), H = Math.max(v1 - v0, 1e-3), cells = Math.min(65536, Math.max(64, n));
  const nx = Math.max(1, Math.min(1024, Math.round(Math.sqrt(cells * W / H)))), ny = Math.max(1, Math.min(1024, Math.round(cells / nx)));
  const sx = nx / W, sy = ny / H, cx = u => Math.max(0, Math.min(nx - 1, Math.floor((u - u0) * sx))), cy = v => Math.max(0, Math.min(ny - 1, Math.floor((v - v0) * sy)));
  const box = new Int32Array(n * 4), start = new Int32Array(nx * ny + 1);
  const touches = (q, i, j) => {   // does the triangle's outline or inside reach this cell? (separating lines)
    const x0 = u0 + i / sx, x1 = u0 + (i + 1) / sx, y0 = v0 + j / sy, y1 = v0 + (j + 1) / sy;
    const s = N[(q / 9) * 3 + 2] > 0 ? 1 : -1;
    for (let k = 0; k < 3; k++) {
      const a = q + k * 3, b = q + ((k + 1) % 3) * 3, ex = -(T[b + 1] - T[a + 1]) * s, ey = (T[b] - T[a]) * s;
      if (ex * ((ex > 0 ? x1 : x0) - T[a]) + ey * ((ey > 0 ? y1 : y0) - T[a + 1]) < -1e-6) return false;
    }
    return true;
  };
  let list = null;
  for (let pass = 0; pass < 2; pass++) {
    const fill = pass ? start.slice() : null;
    for (let i = 0; i < n; i++) {
      if (flat[i]) continue;
      const q = i * 9;
      if (!pass) {
        box[i * 4] = cx(Math.min(T[q], T[q + 3], T[q + 6])); box[i * 4 + 1] = cy(Math.min(T[q + 1], T[q + 4], T[q + 7]));
        box[i * 4 + 2] = cx(Math.max(T[q], T[q + 3], T[q + 6])); box[i * 4 + 3] = cy(Math.max(T[q + 1], T[q + 4], T[q + 7]));
      }
      const big = (box[i * 4 + 2] - box[i * 4]) * (box[i * 4 + 3] - box[i * 4 + 1]) > 0;
      for (let y = box[i * 4 + 1]; y <= box[i * 4 + 3]; y++) for (let x = box[i * 4]; x <= box[i * 4 + 2]; x++) {
        if (big && !touches(q, x, y)) continue;
        if (pass) list[fill[y * nx + x]++] = i; else start[y * nx + x + 1]++;
      }
    }
    if (!pass) { for (let c = 0; c < nx * ny; c++) start[c + 1] += start[c]; list = new Int32Array(start[nx * ny]); }
  }
  // per cell: triangles nearest first, and the depth past which nothing can show (a face covers the whole cell)
  const wmin = new Float64Array(n), shut = new Float64Array(nx * ny).fill(Infinity);
  for (let i = 0; i < n; i++) wmin[i] = Math.min(T[i * 9 + 2], T[i * 9 + 5], T[i * 9 + 8]);
  for (let y = 0; y < ny; y++) for (let x = 0; x < nx; x++) {
    const c = y * nx + x, a = start[c], b = start[c + 1];
    if (b - a > 8) {
      const x0 = u0 + x / sx, x1 = u0 + (x + 1) / sx, y0 = v0 + y / sy, y1 = v0 + (y + 1) / sy;
      for (let k = a; k < b; k++) {
        const i = list[k]; if (wmin[i] >= shut[c]) continue;
        const q = i * 9, s = N[i * 3 + 2] > 0 ? 1 : -1; let covers = true;
        for (let e = 0; e < 3 && covers; e++) {
          const p = q + e * 3, r = q + ((e + 1) % 3) * 3, ex = -(T[r + 1] - T[p + 1]) * s, ey = (T[r] - T[p]) * s;
          covers = ex * ((ex > 0 ? x0 : x1) - T[p]) + ey * ((ey > 0 ? y0 : y1) - T[p + 1]) >= 0;
        }
        if (!covers) continue;
        const g1 = P[i * 3 + 1], g2 = P[i * 3 + 2], far = P[i * 3] + Math.max(g1 * x0, g1 * x1) + Math.max(g2 * y0, g2 * y1);
        if (far < shut[c]) shut[c] = far;
      }
      list.subarray(a, b).sort((i, j) => wmin[i] - wmin[j]);
    }
  }

  const E = featureEdges(T, I, N, o.crease ?? 30);
  stats.edges = E.length;
  const blocks = [...caps, ...(o.solidCaps || [])].map(c => {
    const s = []; let b = [Infinity, Infinity, -Infinity, -Infinity];
    for (const l of c.loops) l.forEach((p, i) => { const q = l[(i + 1) % l.length]; s.push(p[0], p[1], q[0], q[1]); b = [Math.min(b[0], p[0]), Math.min(b[1], p[1]), Math.max(b[2], p[0]), Math.max(b[3], p[1])]; });
    return {s, b};
  });
  const inCap = (u, v) => blocks.some(({s, b}) => {
    if (u < b[0] || u > b[2] || v < b[1] || v > b[3]) return false;
    let w = 0;
    for (let k = 0; k < s.length; k += 4) if (s[k + 1] > v !== s[k + 3] > v && u < s[k] + (v - s[k + 1]) * (s[k + 2] - s[k]) / (s[k + 3] - s[k + 1])) w += s[k + 3] > s[k + 1] ? 1 : -1;
    return w !== 0;
  });
  const stamp = new Int32Array(n).fill(-1);
  const raw = [];
  let hid = [];
  for (let e = 0; e < E.length; e++) {
    if ((o.only && !o.only(E[e][6])) || Math.min(E[e][2], E[e][5]) > far) continue;
    const [au, av, aw, bu, bv, bw, id] = E[e], du = bu - au, dv = bv - av, dw = bw - aw;
    hid.length = 0;
    for (const {s, b} of blocks) {   // behind what the cut goes through
      if (Math.max(au, bu) < b[0] || Math.min(au, bu) > b[2] || Math.max(av, bv) < b[1] || Math.min(av, bv) > b[3]) continue;
      const x = [];
      for (let k = 0; k < s.length; k += 4) {
        const ex = s[k + 2] - s[k], ey = s[k + 3] - s[k + 1], d1 = (au - s[k]) * ey - (av - s[k + 1]) * ex, d2 = (bu - s[k]) * ey - (bv - s[k + 1]) * ex;
        const den = d1 - d2; if (Math.abs(den) < 1e-9) continue;
        const t = d1 / den, m = ((au + du * t - s[k]) * ex + (av + dv * t - s[k + 1]) * ey) / (ex * ex + ey * ey || 1);
        if (m >= 0 && m <= 1 && t > 0 && t < 1) x.push(t);
      }
      x.push(0, 1); x.sort((p, q) => p - q);
      for (let k = 0; k + 1 < x.length; k++) { const m = (x[k] + x[k + 1]) / 2; if (x[k + 1] > x[k] && inCap(au + du * m, av + dv * m)) hid.push(x[k], x[k + 1]); }
    }
    // walk the cells the edge crosses
    let done = false, i = cx(au), j = cy(av);
    const iu = cx(bu), jv = cy(bv), si = du > 0 ? 1 : -1, sj = dv > 0 ? 1 : -1;
    const tu = du ? 1 / (Math.abs(du) * sx) : Infinity, tv = dv ? 1 / (Math.abs(dv) * sy) : Infinity;
    let mu = du ? ((du > 0 ? i + 1 : i) / sx + u0 - au) / du : Infinity, mv = dv ? ((dv > 0 ? j + 1 : j) / sy + v0 - av) / dv : Infinity;
    for (let guard = nx + ny + 4; guard-- && !done;) {
      const c = j * nx + i, wfar = Math.max(aw, bw) - eps;
      for (let k = start[c]; k < start[c + 1]; k++) {
        const f = list[k];
        if (wmin[f] > wfar) { if (start[c + 1] - start[c] > 8) break; continue; }
        if (stamp[f] === e) continue;
        stamp[f] = e;
        const q = f * 9, s = N[f * 3 + 2] > 0 ? 1 : -1; let t0 = 0, t1 = 1;
        for (let m = 0; m < 3 && t0 < t1; m++) {
          const p = q + m * 3, r = q + ((m + 1) % 3) * 3; let ex = -(T[r + 1] - T[p + 1]) * s, ey = (T[r] - T[p]) * s; const l = Math.hypot(ex, ey) || 1; ex /= l; ey /= l;
          const d0 = ex * (au - T[p]) + ey * (av - T[p + 1]) + 1e-4, dd = ex * du + ey * dv;
          if (Math.abs(dd) < 1e-12) { if (d0 < 0) t1 = -1; } else { const t = -d0 / dd; if (dd > 0) { if (t > t0) t0 = t; } else if (t < t1) t1 = t; }
        }
        if (t1 - t0 < 1e-9) continue;
        // how far in front of the edge the face is, a straight line along the edge
        const g0 = aw - eps - (P[f * 3] + P[f * 3 + 1] * au + P[f * 3 + 2] * av), gd = dw - P[f * 3 + 1] * du - P[f * 3 + 2] * dv;
        if (Math.abs(gd) < 1e-12) { if (g0 <= 0) continue; } else { const t = -g0 / gd; if (gd > 0) { if (t > t0) t0 = t; } else if (t < t1) t1 = t; }
        if (t1 - t0 < 1e-9) continue;
        hid.push(t0, t1);
        if (t0 <= 0 && t1 >= 1) { done = true; break; }
      }
      if (i === iu && j === jv) break;
      if (mu < mv) { i += si; mu += tu; } else { j += sj; mv += tv; }
      if (i < 0 || j < 0 || i >= nx || j >= ny) break;
    }
    if (done) continue;
    const len = Math.hypot(du, dv), gap = 0.05 / len, spans = [];
    for (let k = 0; k < hid.length; k += 2) spans.push([hid[k], hid[k + 1]]);
    spans.sort((p, q) => p[0] - q[0]);
    let t = 0;
    const keep = (a, b) => { if (b - a > gap) raw.push([au + du * a, av + dv * a, au + du * b, av + dv * b, aw + dw * (a + b) / 2, id]); };
    for (const [a, b] of spans) { if (a > t) keep(t, a); if (b > t) t = b; }
    if (t < 1) keep(t, 1);
  }

  // what is on either side of a line says whether it is a line, and how heavy
  const front = (u, v) => {
    if (blocks.length && inCap(u, v)) return {w: 0, f: -2};
    const c = cy(v) * nx + cx(u); let best = Infinity, f = -1;
    for (let k = start[c]; k < start[c + 1]; k++) {
      const i = list[k]; if (wmin[i] >= best) { if (start[c + 1] - start[c] > 8) break; continue; }
      const w = P[i * 3] + P[i * 3 + 1] * u + P[i * 3 + 2] * v; if (w >= best) continue;
      const q = i * 9, s = N[i * 3 + 2] > 0 ? 1 : -1; let inside = true;
      for (let m = 0; m < 3 && inside; m++) { const p = q + m * 3, r = q + ((m + 1) % 3) * 3; inside = ((T[r] - T[p]) * (v - T[p + 1]) - (T[r + 1] - T[p + 1]) * (u - T[p])) * s >= -1e-6; }
      if (inside) { best = w; f = i; }
    }
    return {w: best, f};
  };
  const weigh = (u, v, px, py) => {   // null: not a line here
    const a = front(u + px, v + py), b = front(u - px, v - py);
    if (a.f < 0 || b.f < 0) return a.f === -2 && b.f === -2 ? null : 'profile';
    const step = Math.abs(a.w - b.w), na = a.f * 3, nb = b.f * 3, dot = Math.abs(N[na] * N[nb] + N[na + 1] * N[nb + 1] + N[na + 2] * N[nb + 2]);
    const slope = 0.16 * (Math.abs(P[na + 1]) + Math.abs(P[na + 2]) + Math.abs(P[nb + 1]) + Math.abs(P[nb + 2]));
    if (step < 0.05 + slope && dot > 0.9998 && group(I[a.f]) === group(I[b.f])) return null;   // flush faces of one thing: a seam in how it was built
    return step > PROFILE ? 'profile' : step > OBJECT ? 'object' : 'fine';
  };
  // One edge can be a window's jamb and then a seam in the wall above it: look every few inches, and find where it changes
  const lines = [];
  for (const [x0, y0, x1, y1, w, id] of raw) {
    const dx = x1 - x0, dy = y1 - y0, l = Math.hypot(dx, dy), px = -dy / l * 0.08, py = dx / l * 0.08;
    const n = Math.max(1, Math.min(64, Math.round(l / 5))), at = t => weigh(x0 + dx * t, y0 + dy * t, px, py);
    let from = 0, now = at(0.5 / n);
    const put = (t0, t1, weight) => { if (weight && (t1 - t0) * l > 0.05) lines.push({a: [x0 + dx * t0, y0 + dy * t0], b: [x0 + dx * t1, y0 + dy * t1], w, id, weight}); };
    for (let k = 1; k < n; k++) {
      const next = at((k + 0.5) / n);
      if (next === now) continue;
      let a = (k - 0.5) / n, b = (k + 0.5) / n;
      while ((b - a) * l > 0.002) { const m = (a + b) / 2; if (at(m) === now) a = m; else b = m; }
      put(from, b, now); from = b; now = next;
    }
    put(from, 1, now);
  }
  stats.raw = raw.length;
  return {caps, lines: joinLines(lines), stats};
}

// Lines on one straight line that touch or overlap become one; the heavier weight wins.
const HEAVY = {fine: 0, object: 1, profile: 2};
export function joinLines(lines, tol = 0.03) {
  const rows = new Map();
  for (const s of lines) {
    let dx = s.b[0] - s.a[0], dy = s.b[1] - s.a[1]; const l = Math.hypot(dx, dy); dx /= l; dy /= l;
    if (dx < -1e-6 || (Math.abs(dx) <= 1e-6 && dy < 0)) { dx = -dx; dy = -dy; }
    const c = dx * s.a[1] - dy * s.a[0], k = `${Math.round(Math.atan2(dy, dx) * 2000)}|${Math.round(c / tol / 2)}`;
    const t0 = dx * s.a[0] + dy * s.a[1], t1 = dx * s.b[0] + dy * s.b[1];
    const row = rows.get(k) || rows.set(k, {dx, dy, c, spans: []}).get(k);
    row.spans.push({t0: Math.min(t0, t1), t1: Math.max(t0, t1), s});
  }
  const out = [];
  for (const {dx, dy, c, spans} of rows.values()) {
    spans.sort((p, q) => p.t0 - q.t0);
    const at = t => [dx * t - dy * c, dy * t + dx * c];
    let cur = null;
    for (const p of spans) {
      if (cur && p.t0 <= cur.t1 + tol && (p.s.weight === cur.s.weight && p.s.id === cur.s.id || p.t1 <= cur.t1 + tol)) {
        if (HEAVY[p.s.weight] > HEAVY[cur.s.weight] && p.t1 - p.t0 > (cur.t1 - cur.t0) * 0.5) cur.s = {...cur.s, weight: p.s.weight};
        cur.t1 = Math.max(cur.t1, p.t1); continue;
      }
      if (cur && p.t0 < cur.t1) { if (HEAVY[p.s.weight] > HEAVY[cur.s.weight]) cur.t1 = p.t0; else p.t0 = cur.t1; }   // no stretch is drawn twice
      if (cur && cur.t1 - cur.t0 > tol) out.push({...cur.s, a: at(cur.t0), b: at(cur.t1)});
      cur = {...p, s: p.s};
    }
    if (cur) out.push({...cur.s, a: at(cur.t0), b: at(cur.t1)});
  }
  return out;
}

// ---------------------------------------------------------------- filled outlines, joined and subtracted
// parts: [{loops: [[[u, v], ...], ...], tag, set}]   NONZERO loops; set 0 (default) or 1; tag comes back on the edges it gave
// keep:  (in0, in1) => boolean, what the answer holds (default: either)
// -> [{pts: [[u, v], ...], tags: [...]}]   closed loops, inside on the left (outsides counterclockwise, holes
//    clockwise), tags[i] on the edge pts[i] -> pts[i + 1] (null: a gap
//    closed straight across, fill it but don't draw it). Shared edges are gone and nothing overlaps.
export function regions(parts, keep = (a, b) => a || b) {
  const Q = 1024, TOL = 1.6 / Q, D = 0.004, r = x => Math.round(x * Q) / Q;
  const E = [], out = [];
  // an outline nothing else comes near (a picket, a baluster) is already its own answer
  const all = parts.flatMap(({loops, tag, set = 0}) => loops.map(l => { const b = [Infinity, Infinity, -Infinity, -Infinity]; for (const [x, y] of l) { b[0] = Math.min(b[0], x); b[1] = Math.min(b[1], y); b[2] = Math.max(b[2], x); b[3] = Math.max(b[3], y); } return {l, tag, set, b}; }));
  all.sort((a, b) => a.b[1] - b.b[1]);
  for (let i = 0; i < all.length; i++) for (let j = i + 1; j < all.length && all[j].b[1] <= all[i].b[3] + 0.01; j++) if (all[j].b[0] <= all[i].b[2] + 0.01 && all[j].b[2] >= all[i].b[0] - 0.01) all[i].met = all[j].met = true;
  for (const {l, tag, set, met} of all) if (!met && l.length < 9 && new Set(l.map(p => r(p[0]) + ',' + r(p[1]))).size === l.length) {
    if (!keep(set === 0, set === 1)) continue;
    let s = 0; for (let i = 0, j = l.length - 1; i < l.length; j = i++) s += l[j][0] * l[i][1] - l[i][0] * l[j][1];
    out.push({pts: s < 0 ? [...l].reverse() : l, tags: l.map(() => tag)});
  } else for (let i = 0; i < l.length; i++) {
    const p = l[i], q = l[(i + 1) % l.length], e = [r(p[0]), r(p[1]), r(q[0]), r(q[1])];
    if (e[0] !== e[2] || e[1] !== e[3]) E.push({e, tag, set, cuts: null, u0: Math.min(e[0], e[2]), u1: Math.max(e[0], e[2]), v0: Math.min(e[1], e[3]), v1: Math.max(e[1], e[3])});
  }
  if (!E.length) return out;
  // sweep along whichever way the edges are spread out more, so a row of things in line isn't compared all with all
  const spread = (a, b) => { let lo = Infinity, hi = -Infinity, s = 0; for (const e of E) { lo = Math.min(lo, e[a]); hi = Math.max(hi, e[b]); s += e[b] - e[a] + 0.1; } return s / (hi - lo || 1); };
  const [k0, k1, j0, j1] = spread('u0', 'u1') <= spread('v0', 'v1') ? ['u0', 'u1', 'v0', 'v1'] : ['v0', 'v1', 'u0', 'u1'];
  E.sort((a, b) => a[k0] - b[k0]);
  const cut = (s, x, y) => { const e = s.e; if ((x !== e[0] || y !== e[1]) && (x !== e[2] || y !== e[3])) (s.cuts ||= []).push([x, y]); };
  const on = ({e: [x0, y0, x1, y1]}, x, y) => {   // is the point on the line between its ends?
    const dx = x1 - x0, dy = y1 - y0, l = Math.hypot(dx, dy), t = ((x - x0) * dx + (y - y0) * dy) / l;
    return t > -TOL && t < l + TOL && Math.abs((x - x0) * dy - (y - y0) * dx) / l < TOL;
  };
  for (let i = 0; i < E.length; i++) for (let j = i + 1; j < E.length && E[j][k0] <= E[i][k1] + TOL; j++) {
    const a = E[i], b = E[j];
    if (b[j0] > a[j1] + TOL || b[j1] < a[j0] - TOL) continue;
    let met = false;
    for (const [s, t] of [[a, b], [b, a]]) for (const k of [0, 2]) if (on(s, t.e[k], t.e[k + 1])) { cut(s, t.e[k], t.e[k + 1]); met = true; }
    if (met) continue;
    const [ax, ay, bx, by] = a.e, [cx, cy, dx, dy] = b.e, den = (bx - ax) * (dy - cy) - (by - ay) * (dx - cx);
    if (Math.abs(den) < 1e-9) continue;
    const t = ((cx - ax) * (dy - cy) - (cy - ay) * (dx - cx)) / den, s = ((cx - ax) * (by - ay) - (cy - ay) * (bx - ax)) / den;
    if (t <= 0 || t >= 1 || s <= 0 || s >= 1) continue;
    const x = r(ax + (bx - ax) * t), y = r(ay + (by - ay) * t);
    cut(a, x, y); cut(b, x, y);
  }
  // rows of edges by height, to count how often a spot is wound round
  const lo = Math.min(...E.map(s => s.v0)), hi = Math.max(...E.map(s => s.v1)), n = Math.max(1, Math.min(512, E.length >> 1)), k = n / (hi - lo || 1);
  const row = v => Math.max(0, Math.min(n - 1, Math.floor((v - lo) * k))), rows = Array.from({length: n}, () => []);
  for (const s of E) for (let i = row(s.v0); i <= row(s.v1); i++) rows[i].push(s);
  const inside = (u, v) => {
    const w = [0, 0];
    for (const {e, set, u1} of rows[row(v)]) if (e[1] > v !== e[3] > v && u1 >= u && u < e[0] + (v - e[1]) * (e[2] - e[0]) / (e[3] - e[1])) w[set] += e[3] > e[1] ? 1 : -1;
    return keep(w[0] !== 0, w[1] !== 0);
  };
  const key = (x, y) => Math.round(x * Q) + ',' + Math.round(y * Q), from = new Map(), seen = new Set(), P = [];
  for (const s of E) {
    const [x0, y0, x1, y1] = s.e, pts = [[x0, y0], ...(s.cuts || []).sort((p, q) => (p[0] - q[0]) * (x1 - x0) + (p[1] - q[1]) * (y1 - y0)), [x1, y1]];
    for (let i = 0; i + 1 < pts.length; i++) {
      const [a, b] = pts.slice(i, i + 2), l = Math.hypot(b[0] - a[0], b[1] - a[1]);
      if (l < 0.5 / Q) continue;
      const nx = -(b[1] - a[1]) / l * D, ny = (b[0] - a[0]) / l * D, mu = (a[0] + b[0]) / 2, mv = (a[1] + b[1]) / 2;
      const left = inside(mu + nx, mv + ny), right = inside(mu - nx, mv - ny);
      if (left === right) continue;
      const [p, q] = left ? [a, b] : [b, a], id = key(...p) + '>' + key(...q);
      if (seen.has(id)) continue;
      seen.add(id);
      const o = {p, q, tag: s.tag}, at = key(...p); P.push(o);
      const l2 = from.get(at); if (l2) l2.push(o); else from.set(at, [o]);
    }
  }
  for (const first of P) {
    if (first.used) continue;
    const pts = [], tags = [];
    for (let o = first; o && !o.used;) {
      o.used = true; pts.push(o.p); tags.push(o.tag);
      const next = from.get(key(...o.q))?.filter(x => !x.used) || [];
      // where outlines touch at a corner, turn as sharply left as possible: two shapes, not a figure of eight
      const turn = x => { const ax = o.q[0] - o.p[0], ay = o.q[1] - o.p[1], bx = x.q[0] - x.p[0], by = x.q[1] - x.p[1]; return Math.atan2(ax * by - ay * bx, ax * bx + ay * by); };
      const q = o.q; o = next.length > 1 ? next.reduce((m, x) => turn(x) > turn(m) ? x : m) : next[0];
      if (!o && key(...q) !== key(...first.p)) {   // slanted outlines that nearly touch can leave a hair between two ends: step over it
        const near = P.filter(x => !x.used && Math.abs(x.p[0] - q[0]) < 0.05 && Math.abs(x.p[1] - q[1]) < 0.05)[0];
        if (near) o = near; else if (Math.hypot(q[0] - first.p[0], q[1] - first.p[1]) > 0.05) { pts.push(q); tags.push(null); }
      }
    }
    if (pts.length < 3) continue;
    const m = pts.length, stay = pts.map((p, i) => {   // drop points on a straight run of one thing
      const a = pts[(i + m - 1) % m], b = pts[(i + 1) % m], x1 = p[0] - a[0], y1 = p[1] - a[1], x2 = b[0] - p[0], y2 = b[1] - p[1];
      return tags[i] !== tags[(i + m - 1) % m] || Math.abs(x1 * y2 - y1 * x2) > 2e-3 * (Math.hypot(x1, y1) + Math.hypot(x2, y2)) || x1 * x2 + y1 * y2 < 0;
    });
    if (stay.filter(Boolean).length > 2) out.push({pts: pts.filter((_, i) => stay[i]), tags: tags.filter((_, i) => stay[i])});
  }
  return out;
}
