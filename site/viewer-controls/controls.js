// viewer-controls: one key map and one set of camera controls for every model viewer.
//
// Each site calls mountControls() and supplies what only it knows (what's solid, its views,
// its design states, its sun clock) through options and hooks. The canonical keys below
// mean the same thing on every site and can't be rebound; a site may add keys that are
// free (extraKeys). Copy this folder into a site as-is; if a site must change a piece,
// fork that function, and send the improvement back here so every site gets it.
//
// No build step, no imports: three.js comes in as an option, so tests can import KEYMAP in node.

// ---------------------------------------------------------------- the key map
// walk / orbit: what the key does in each mode (one meaning, the nearest equivalent in orbit).
// hook: the key only does something when the site supplies that hook; it stays reserved anyway.
export const KEYMAP = [
  {id: 'forward', keys: ['w', 'ArrowUp'], walk: 'Forward', orbit: 'Move in'},
  {id: 'back', keys: ['s', 'ArrowDown'], walk: 'Back', orbit: 'Move out'},
  {id: 'left', keys: ['a'], walk: 'Step left', orbit: 'Slide left'},
  {id: 'right', keys: ['d'], walk: 'Step right', orbit: 'Slide right'},
  {id: 'down', keys: ['q', 'PageDown'], walk: 'Down', orbit: 'Down'},
  {id: 'up', keys: ['e', 'PageUp'], walk: 'Up', orbit: 'Up'},
  {id: 'turnLeft', keys: ['ArrowLeft'], walk: 'Turn left', orbit: 'Circle left'},
  {id: 'turnRight', keys: ['ArrowRight'], walk: 'Turn right', orbit: 'Circle right'},
  {id: 'run', keys: ['Shift'], walk: 'Run (hold)', orbit: 'Faster (hold)'},
  {id: 'walk', keys: ['g'], walk: 'Stop walking', orbit: 'Start walking'},
  {id: 'escape', keys: ['Escape'], walk: 'Stop walking, right here', orbit: 'Close panels, leave full screen'},
  {id: 'reset', keys: ['r', 'Ctrl+0'], walk: 'Reset the view', orbit: 'Reset the view'},
  {id: 'narrower', keys: ['['], walk: 'Narrower view angle', orbit: 'Narrower view angle'},
  {id: 'wider', keys: [']'], walk: 'Wider view angle', orbit: 'Wider view angle'},
  {id: 'zoomIn', keys: ['Ctrl+='], walk: 'Step forward', orbit: 'Zoom in (the model, never the page)'},
  {id: 'zoomOut', keys: ['Ctrl+-'], walk: 'Step back', orbit: 'Zoom out'},
  {id: 'quick', keys: ['1', '2', '3', '4', '5', '6', '7', '8', '9'], walk: 'Quick views', orbit: 'Quick views'},
  {id: 'state', keys: ['p'], walk: 'Next design state', orbit: 'Next design state', hook: 'nextState'},
  {id: 'dayBack', keys: [','], walk: 'Sun: a day earlier (Shift: a week)', orbit: 'Sun: a day earlier (Shift: a week)', hook: 'stepTime'},
  {id: 'dayForward', keys: ['.'], walk: 'Sun: a day later (Shift: a week)', orbit: 'Sun: a day later (Shift: a week)', hook: 'stepTime'},
  {id: 'timeBack', keys: [';'], walk: 'Sun: 15 min earlier (Shift: an hour)', orbit: 'Sun: 15 min earlier (Shift: an hour)', hook: 'stepTime'},
  {id: 'timeForward', keys: ["'"], walk: 'Sun: 15 min later (Shift: an hour)', orbit: 'Sun: 15 min later (Shift: an hour)', hook: 'stepTime'},
  {id: 'fullscreen', keys: ['f'], walk: 'Full screen', orbit: 'Full screen'},
  {id: 'labels', keys: ['l'], walk: 'Labels on / off', orbit: 'Labels on / off', hook: 'toggleLabels'},
  {id: 'help', keys: ['?'], walk: 'Keys and gestures', orbit: 'Keys and gestures'},
];
export const GESTURES = [
  ['Drag', 'Look around', 'Orbit'],
  ['Double-click / double-tap', 'Go there', 'Go there'],
  ['Scroll / pinch', 'Step', 'Zoom the model'],
  ['Right-drag / two fingers', '', 'Pan'],
  ['Left thumb (touch)', 'Joystick: walk', ''],
];
export const RESERVED = new Set(KEYMAP.flatMap(k => k.keys));

// A site's own keys: only free keys, so W never means "spotlight" on one site and "forward" on another.
export function checkExtraKeys(extra = []) {
  for (const k of extra) {
    if (RESERVED.has(k.key)) throw new Error(`viewer-controls: "${k.key}" is a canonical key (${KEYMAP.find(m => m.keys.includes(k.key)).id}); pick a free key`);
    if (!k.label || typeof k.run !== 'function') throw new Error(`viewer-controls: extra key "${k.key}" needs a label and run()`);
  }
  const keys = extra.map(k => k.key);
  if (new Set(keys).size !== keys.length) throw new Error('viewer-controls: an extra key is listed twice');
  return extra;
}

// The key a press means, by physical position for letters and punctuation (WASD stays put on
// other layouts) and with Shift folded in only where it makes a different key (? is Shift+/).
const CODES = {Comma: ',', Period: '.', Semicolon: ';', Quote: "'", BracketLeft: '[', BracketRight: ']', Minus: '-', Equal: '=',
  NumpadAdd: '=', NumpadSubtract: '-', Numpad0: '0', Backquote: '`', Backslash: '\\'};
export function keyOf(e) {
  if (e.key === '?') return '?';
  const c = e.code || '';
  let k;
  if (/^Key[A-Z]$/.test(c)) k = c.slice(3).toLowerCase();
  else if (/^Digit\d$/.test(c)) k = c.slice(5);
  else if (CODES[c]) k = CODES[c];
  else if (c === 'Slash') k = e.shiftKey ? '?' : '/';
  else k = e.key === '+' ? '=' : e.key === '_' ? '-' : e.key.length === 1 ? e.key.toLowerCase() : e.key;
  if ((e.ctrlKey || e.metaKey) && k !== 'Control' && k !== 'Meta') return 'Ctrl+' + k;
  return k;
}
const ACTION = new Map(KEYMAP.flatMap(m => m.keys.map(k => [k, m.id])));

// ---------------------------------------------------------------- lenses
// Focal lengths are full-frame equivalents matched across the screen diagonal, so a phone held
// upright sees what an upright phone photo would. `auto` is each view's own angle.
export const LENSES = {
  auto: {label: "Each view's own"},
  eye: {label: 'Human eye · 43 mm', mm: 43},
  iphone1: {label: 'iPhone 1× · 24 mm', mm: 24},
  iphone05: {label: 'iPhone 0.5× · 13 mm', mm: 13},
  custom: {label: 'Custom'},
};
const FRAME_DIAG = Math.hypot(36, 24), RAD = Math.PI / 180;
export const diagFromMm = mm => 2 * Math.atan(FRAME_DIAG / (2 * mm)) / RAD;
export const verticalFromDiag = (deg, aspect) => 2 * Math.atan(Math.tan(deg * RAD / 2) / Math.hypot(1, aspect)) / RAD;
export const diagFromVertical = (deg, aspect) => 2 * Math.atan(Math.tan(deg * RAD / 2) * Math.hypot(1, aspect)) / RAD;
export const mmFromDiag = deg => FRAME_DIAG / (2 * Math.tan(deg * RAD / 2));   // the readout: 53° across is a 43 mm lens
const DIAG_MIN = 20, DIAG_MAX = 130, DIAG_STEP = 5;

// ---------------------------------------------------------------- tuning
const T = {
  eye: 1.6, knee: 0.6, radius: 0.3,             // standing height, the low collision ray, how close to a wall you stop
  walk: 1.5, run: 3, rise: 1, turn: 1.6,        // m/s, m/s, m/s, rad/s
  holdGrace: 1.2, holdRamp: 2.5, holdTop: 3,    // walking pace for nudges, up to 3x to cross the yard
  floorEvery: 90, floorFar: 6,                  // ms between floor rays, how far down a floor can be
  wheelStep: 0.4,                               // metres per wheel notch in walk
  orbitMove: 1.2, orbitTurn: 1.2,               // orbit keys: fraction of the distance per second, rad/s
  doubleTapMs: 350, doubleTapPx: 30, tapSlopPx: 10,
  autoPortrait: 72, autoInsidePortrait: 95,     // vertical degrees in auto on a phone held upright
  arrivePitch: -0.14,                           // radians: double-tap a floor while looking down and you arrive looking ahead (8° down)
};

// ---------------------------------------------------------------- pure rules (tested in node)
// Each view's own angle on this screen. b = hooks.baseFov(): {fov, inside, fitted}. A phone held upright
// widens an outside view to autoPortrait and an inside one to autoInsidePortrait, so the camera never backs
// out through a wall. A view the site fits to the screen itself (a plan framed to the screen's long side)
// says fitted: true and keeps its angle: widening it would only add perspective to the walls.
export function autoFov(b, aspect, t = T) {
  const v = (b && b.fov) || 50;
  if (aspect >= 1 || b?.fitted) return v;
  return Math.max(v, b?.inside ? t.autoInsidePortrait : t.autoPortrait);
}
// The look you arrive with after a double-tap onto a floor while walking: a steep look down (at the spot
// you tapped) comes up to arrivePitch, so you land looking into the room, not at your feet. Up stays up.
export const arrivalPitch = (pitch, t = T) => Math.max(pitch, t.arrivePitch);
// Whether a ray hit can stop you or hold you up. three's Raycaster ignores `visible`, so a mesh in a hidden
// group (a design state that's switched off) would still stop you; and a section that cuts the model with
// clipping planes leaves what it cut away in the raycast. Neither stops you here, nor does glass, nor a
// tree that cutBlockers hid.
export function blocks(h) {
  const obj = h.object, m = [].concat(obj.material)[0];
  if (!obj.isMesh || !m || m.visible === false || m.colorWrite === false) return false;
  for (let p = obj; p; p = p.parent) if (!p.visible) return false;
  if (m.transparent && m.opacity < 0.9) return false;
  const planes = m.clippingPlanes;
  if (planes?.length && h.point) {
    const behind = pl => pl.distanceToPoint(h.point) < 0;
    if (m.clipIntersection ? planes.every(behind) : planes.some(behind)) return false;
  }
  return true;
}

// ---------------------------------------------------------------- hooks that throw
// A site's hook that throws must never stop walk from starting: a floor() that reads colliders the
// site builds later would otherwise leave a phone with no joystick at all. Each hook is called
// through this guard: a throw logs one console warning per hook and the call returns that hook's
// fallback (THREW for floor, so walk can use the last good height; true for active; else
// undefined, which every caller already treats as "the site said nothing").
export const THREW = Symbol('viewer-controls: hook threw');
const HOOK_FALLBACK = {active: true, floor: THREW, walled: false};
export function guardHooks(raw = {}, warn = (...a) => console.warn(...a)) {
  const threw = new Set(), wrapped = new Map();
  const guard = (name, f) => {   // one wrapper per hook name, remade if the site swaps the function
    const w = wrapped.get(name);
    if (w?.f === f) return w.call;
    const call = function (...args) {
      try { return f.apply(raw, args); }
      catch (e) {
        if (!threw.has(name)) { threw.add(name); warn(`viewer-controls: hooks.${name} threw; carrying on without it`, e); }
        return name in HOOK_FALLBACK ? HOOK_FALLBACK[name] : undefined;
      }
    };
    wrapped.set(name, {f, call});
    return call;
  };
  // a Proxy, so a hook the site adds after mounting is guarded too
  const hooks = new Proxy(raw, {get: (t, k) => (typeof t[k] === 'function' && typeof k === 'string' ? guard(k, t[k]) : t[k])});
  return {hooks, threw: () => [...threw]};
}
const isVec = a => Array.isArray(a) && a.length >= 3 && a.slice(0, 3).every(Number.isFinite);
// A place to start walking, or null when startAt gave nothing usable (a typo'd field, NaN).
export function startPlace(at) {
  if (!at || typeof at !== 'object' || !isVec(at.eye)) return null;
  const target = at.target || at.look;
  return {eye: at.eye, target: isVec(target) ? target : null, floor: Number.isFinite(at.floor) ? at.floor : null,
    lift: Number.isFinite(at.lift) ? at.lift : 0};
}
const reach = lift => Math.max(-1.2, Math.min(8, lift));   // how far Q and E take you from standing height

// ---------------------------------------------------------------- mount
/**
 * mountControls({THREE, camera, orbit, canvas, ...}) -> {walk, fov, keys, help, flyTo, settle, update, lookTarget, active, moving, hookErrors, destroy}
 *
 * Every hook is guarded (guardHooks): one that throws warns once and walk carries on without it.
 *
 * THREE, camera, orbit (OrbitControls), canvas: required.
 * walkMeshes(): the Object3D(s) walk collides with and stands on.
 * pick(clientX, clientY, why): the hit a double-tap goes to (why: 'tap') and a drag turns about ('drag'), or null (the
 *   site decides what's solid; count taps only when why is 'tap').
 * orbitTarget: true to leave dragging to OrbitControls, turning about orbit.target.
 * views: {count(), show(i), quick() -> indices for 1-9}.
 * hooks: {reset, nextState, stepTime({days, minutes}), toggleLabels, fullscreen, escape,
 *         active() -> false while the viewer isn't the thing in use (a model embedded in a scrolling
 *           page: arrows, PgUp/PgDn and Ctrl± then stay the page's). Walking is always active.
 *           Omit it for a full-screen viewer (always active); engagement(canvas) gives the usual rule.
 *         blocked() -> true while keys and taps belong to something else (a comment panel),
 *         baseFov() -> {fov, inside, fitted} of the view on screen (autoFov says what a phone does with it),
 *         onWalk(on), onChange() (sync the link; also fires when a move the controls made comes to rest),
 *         startAt() -> {eye, target, floor} where G / the Walk button starts when no place is given,
 *         floor({x, z, feet}) -> y | {y} | null and walled({x, z, feet}, dir, dist) -> bool: a site's own
 *           footing and collision instead of raycasting walkMeshes (a scan too big to raycast, steps),
 *         frame(dt) (per-frame work such as cutBlockers)}.
 * extraKeys: [{key, label, run}] on free keys only.
 * root: where the walk pad, help and lens control go (document.body).
 */
export function mountControls(o) {
  const {THREE, camera, orbit, canvas} = o;
  const guarded = guardHooks(o.hooks || {});
  const hooks = guarded.hooks, views = o.views || {count: () => 0, show() {}}, tune = {...T, ...(o.tuning || {})};
  const extra = checkExtraKeys(o.extraKeys || []);
  const root = o.root || document.body;
  const off = [];   // [target, type, fn, opts] to remove on destroy
  const on = (t, type, fn, opts) => { t.addEventListener(type, fn, opts); off.push([t, type, fn, opts]); };
  const typing = e => { const t = e.target; return t && (/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable); };
  const focusInField = () => { const a = document.activeElement; return a && (/^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName) || a.isContentEditable); };
  const busy = () => !!hooks.blocked?.() || focusInField();
  const active = () => walking || !hooks.active || !!hooks.active();   // walking always owns the keys
  const held = new Set(), stick = [0, 0];
  let run = false, holdTime = 0;
  const holdPace = t => { const k = Math.min(1, Math.max(0, (t - tune.holdGrace) / tune.holdRamp)); return 1 + (tune.holdTop - 1) * k * k * (3 - 2 * k); };

  // ------------------------------------------------ DOM: walk pad, help, lens
  const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
  const pad = el('div', 'vc-pad');
  pad.hidden = true;
  pad.innerHTML = `<div class="vc-stick" role="img" aria-label="Walk joystick"><div class="vc-knob"></div></div>
    <div class="vc-keys"><button data-move="forward" aria-label="Forward">↑</button><div><button data-move="turnLeft" aria-label="Turn left">↶</button><button data-move="back" aria-label="Back">↓</button><button data-move="turnRight" aria-label="Turn right">↷</button></div></div>
    <div class="vc-rise"><button data-move="up" aria-label="Up">▲</button><button data-move="down" aria-label="Down">▼</button></div>
    <button class="vc-finish">Stop walking</button>
    <small class="vc-hint-keys">W A S D move · ← → turn · Q E down/up · Shift runs · Esc stops here · ? for all keys</small>
    <small class="vc-hint-touch">Left thumb walks, hold to speed up · drag to look · double-tap to go there</small>`;
  root.append(pad);
  const knob = pad.querySelector('.vc-knob'), stickEl = pad.querySelector('.vc-stick');
  const resetStick = () => { stick[0] = stick[1] = 0; knob.style.transform = ''; };
  pad.querySelector('.vc-finish').onclick = () => walk.stop();
  for (const b of pad.querySelectorAll('[data-move]')) {
    b.onpointerdown = e => { held.add(b.dataset.move); try { b.setPointerCapture(e.pointerId); } catch {} };
    b.onpointerup = b.onpointercancel = () => held.delete(b.dataset.move);
  }
  { // the stick: analogue, clamped to its rim, so a gentle push is a slow walk
    const R = 48;
    const move = e => {
      const b = stickEl.getBoundingClientRect();
      let x = (e.clientX - b.left - b.width / 2) / R, y = -(e.clientY - b.top - b.height / 2) / R;
      const over = Math.max(1, Math.hypot(x, y));
      stick[0] = x / over; stick[1] = y / over;
      knob.style.transform = `translate(${stick[0] * R}px,${-stick[1] * R}px)`;
    };
    stickEl.onpointerdown = e => { try { stickEl.setPointerCapture(e.pointerId); } catch {} move(e); };
    stickEl.onpointermove = e => { if (stickEl.hasPointerCapture(e.pointerId)) move(e); };
    stickEl.onpointerup = stickEl.onpointercancel = resetStick;
  }

  const helpEl = el('div', 'vc-help');
  helpEl.hidden = true;
  helpEl.setAttribute('role', 'dialog');
  helpEl.setAttribute('aria-label', 'Keys and gestures');
  const NAMES = {ArrowUp: '↑', ArrowDown: '↓', ArrowLeft: '←', ArrowRight: '→', Escape: 'Esc', PageUp: 'PgUp', PageDown: 'PgDn', Shift: 'Shift'};
  const keyLabel = k => k.startsWith('Ctrl+') ? `⌃/⌘ ${k.slice(5) === '=' ? '+' : k.slice(5)}` : NAMES[k] || k.toUpperCase();
  function buildHelp() {
    const kbd = keys => keys.map(k => `<kbd>${keyLabel(k)}</kbd>`).join(' ');
    const rows = KEYMAP.map(m => {
      const missing = m.hook && !hooks[m.hook];
      const keys = m.id === 'quick' ? '<kbd>1</kbd>–<kbd>9</kbd>' : kbd(m.keys);
      return `<tr${missing ? ' class="vc-off" title="Not on this site"' : ''}><td>${keys}</td><td>${m.walk}</td><td>${m.orbit}</td></tr>`;
    }).join('') + extra.map(k => `<tr><td>${kbd([k.key])}</td><td colspan="2">${k.label}</td></tr>`).join('');
    const gest = GESTURES.map(([g, w, b]) => `<tr><td>${g}</td><td>${w}</td><td>${b}</td></tr>`).join('');
    helpEl.innerHTML = `<div class="vc-help-card"><h2>Keys and gestures</h2><button class="vc-help-close" aria-label="Close">×</button>
      <table><thead><tr><th>Key</th><th>Walking</th><th>Looking around</th></tr></thead><tbody>${rows}</tbody></table>
      <table><thead><tr><th>Gesture</th><th>Walking</th><th>Looking around</th></tr></thead><tbody>${gest}</tbody></table>
      <p>Greyed keys are kept for every site but do nothing on this one. Keys pause while you type.</p></div>`;
    helpEl.querySelector('.vc-help-close').onclick = () => help.hide();
  }
  buildHelp();
  root.append(helpEl);
  on(helpEl, 'click', e => { if (e.target === helpEl) help.hide(); });
  const help = {element: helpEl, show() { helpEl.hidden = false; }, hide() { helpEl.hidden = true; }, toggle() { helpEl.hidden = !helpEl.hidden; }, get open() { return !helpEl.hidden; }};

  // ------------------------------------------------ view angle
  const fovState = {lens: 'auto', diag: 60};
  const lensEl = el('fieldset', 'vc-lens');
  lensEl.innerHTML = `<legend>View angle</legend>
    <label>Lens <select>${Object.entries(LENSES).map(([k, l]) => `<option value="${k}">${l.label}</option>`).join('')}</select></label>
    <label>Across the diagonal <output></output><input type="range" min="${DIAG_MIN}" max="${DIAG_MAX}" step="1" aria-label="View angle, degrees across the diagonal"></label>
    <p class="vc-note">[ and ] narrow and widen it. Lenses are full-frame equivalents matched across the screen's diagonal.</p>`;
  const lensSel = lensEl.querySelector('select'), lensRange = lensEl.querySelector('input'), lensOut = lensEl.querySelector('output');
  const autoVertical = () => autoFov(hooks.baseFov?.() || {}, camera.aspect, tune);
  const fov = {
    element: lensEl,
    apply() {
      const L = LENSES[fovState.lens] || LENSES.auto;
      camera.fov = fovState.lens === 'auto' ? autoVertical()
        : verticalFromDiag(L.mm ? diagFromMm(L.mm) : fovState.diag, camera.aspect);
      camera.updateProjectionMatrix();
      const d = Math.round(diagFromVertical(camera.fov, camera.aspect));
      lensSel.value = fovState.lens; lensRange.value = d; lensOut.textContent = `${d}° · ${Math.round(mmFromDiag(d))} mm`;
    },
    set(lens, diag) {
      if (!LENSES[lens]) lens = 'auto';
      fovState.lens = lens;
      if (diag != null) fovState.diag = Math.min(DIAG_MAX, Math.max(DIAG_MIN, Number(diag)));
      fov.apply(); hooks.onChange?.();
    },
    step(sign) { fov.set('custom', diagFromVertical(camera.fov, camera.aspect) + sign * DIAG_STEP); },
    params() { const p = {}; if (fovState.lens !== 'auto') p.lens = fovState.lens; if (fovState.lens === 'custom') p.fov = Math.round(fovState.diag); return p; },
    read(q) { const l = q.get('lens'); fovState.lens = LENSES[l] ? l : 'auto'; if (q.has('fov')) fovState.diag = Math.min(DIAG_MAX, Math.max(DIAG_MIN, Number(q.get('fov')) || 60)); fov.apply(); },
    get lens() { return fovState.lens; },
    get diagonal() { return diagFromVertical(camera.fov, camera.aspect); },
  };
  lensSel.onchange = () => fov.set(lensSel.value, lensSel.value === 'custom' ? diagFromVertical(camera.fov, camera.aspect) : null);
  lensRange.oninput = () => fov.set('custom', lensRange.value);

  // ------------------------------------------------ walk
  const ray = new THREE.Raycaster(), rot = new THREE.Euler(0, 0, 0, 'YXZ'), UP = new THREE.Vector3(0, 1, 0);
  const tmp = {f: new THREE.Vector3(), r: new THREE.Vector3(), d: new THREE.Vector3(), o: new THREE.Vector3(), n: new THREE.Vector3(), m: new THREE.Matrix3()};
  const facing = h => tmp.n.copy(h.face.normal).applyNormalMatrix(tmp.m.getNormalMatrix(h.object.matrixWorld));   // which way it faces in the scene, however unevenly the part is scaled
  let walking = false, floorY = null, floorAt = 0, lift = 0, glide = null, fly = null, look = null;
  const insideOf = new Set();   // objects whose back face we met first: we started inside them, they don't stop us
  const targets = () => [].concat(o.walkMeshes?.() || []);
  const solid = h => blocks(h) && (o.solidHit ? o.solidHit(h) : true);
  function cast(origin, dir, far) {
    ray.set(origin, dir); ray.far = far;
    return ray.intersectObjects(targets(), true).filter(solid);
  }
  // where your feet are: the floor you stand on, or under the eye when there is none yet
  const feetY = () => (floorY != null ? floorY : camera.position.y - tune.eye - lift);
  const yOf = f => (f == null ? null : typeof f === 'number' ? f : f.y ?? null);
  // Front faces stop you; a back face first means you're inside that thing (a sofa you started in).
  // A site with its own collision (a grid over a scan too big to raycast, steps and ledges it knows
  // about) gives hooks.walled({x, z, feet}, dir, dist) -> true when that move is not allowed.
  function walled(dir, dist) {
    if (hooks.walled) return !!hooks.walled({x: camera.position.x, z: camera.position.z, feet: feetY()}, dir, dist);
    for (const h of [camera.position.y, camera.position.y - tune.eye + tune.knee]) {
      tmp.o.set(camera.position.x, h, camera.position.z);
      for (const hit of cast(tmp.o, dir, dist + tune.radius)) {
        if (insideOf.has(hit.object)) continue;
        if (!hit.face) return true;
        if (facing(hit).dot(dir) > 0) { insideOf.add(hit.object); continue; }
        return true;
      }
    }
    return false;
  }
  // The floor under (x, z) for feet at `feet`: a ray down from knee height, at most floorFar below.
  // hooks.floor({x, z, feet}) -> y or {y} (or null) replaces the ray for a site that knows better.
  function floorUnder(x, z, feet) {
    if (hooks.floor) {
      const r = hooks.floor({x, z, feet});
      if (r === THREW) return floorY != null ? floorY : feet;   // the last good height, else stay level where you are
      const y = yOf(r);
      return y != null && y >= feet - tune.floorFar ? y : null;
    }
    tmp.o.set(x, feet + tune.knee, z);
    const hit = cast(tmp.o, tmp.d.set(0, -1, 0), tune.knee + tune.floorFar).find(h => !h.face || facing(h).y > 0.5);
    return hit ? hit.point.y : null;
  }
  const probeFloor = () => floorUnder(camera.position.x, camera.position.z, camera.position.y - tune.eye - lift);
  // Starting to walk from an orbit view up in the air: stand on whatever the view looks at, facing
  // the way the camera faced. The floor there is the highest one at most a storey above the target.
  function standAtTarget() {
    const t = orbit.target;
    const y = hooks.floor ? (r => (r === THREW ? null : yOf(r)))(hooks.floor({x: t.x, z: t.z, feet: t.y + 1})) : (() => {
      tmp.o.set(t.x, t.y + 2, t.z);
      const hit = cast(tmp.o, tmp.d.set(0, -1, 0), 60).find(h => !h.face || facing(h).y > 0.5);
      return hit ? hit.point.y : null;
    })();
    if (y == null) return false;
    tmp.f.copy(t).sub(camera.position).setY(0);
    if (tmp.f.lengthSq() < 1e-6) camera.getWorldDirection(tmp.f).setY(0);
    tmp.f.normalize();
    camera.position.set(t.x, y + tune.eye, t.z);
    camera.lookAt(t.x + tmp.f.x, y + tune.eye, t.z + tmp.f.z);
    floorY = y;
    return true;
  }
  function move(dir, dist) {
    if (dist <= 0) return;
    if (!walled(dir, dist)) camera.position.addScaledVector(dir, dist);
  }
  const walk = {
    get on() { return walking; },
    // start(): walk from here. start({eye, target, floor}): from there, `lift` metres over standing
    // height if it says so (a link made up there with E does). With no place given the
    // site may pick one (hooks.startAt() -> {eye, target, floor} or null: a photo's spot, the
    // front steps); else from the camera if there's a floor under it, else at the orbit target.
    // Walk always starts and the pad always shows: a hook that throws (or a place that isn't one)
    // falls back to walking from the camera, right where it is.
    start(at = {}) {
      at = at || {};
      if (walking && !at.eye) return;
      fly = null; settle();
      let place = startPlace(at);
      if (!place && !at.eye) {
        const s = hooks.startAt?.();
        place = startPlace(s);
        if (s && !place) console.warn('viewer-controls: hooks.startAt gave no usable {eye, target, floor}; walking from the camera', s);
      } else if (!place) console.warn('viewer-controls: walk.start() got no usable {eye, target, floor}; walking from the camera', at);
      lift = place ? reach(place.lift) : 0;
      floorY = place ? place.floor : Number.isFinite(at.floor) ? at.floor : null;   // an explicit floor beats a ray that might find the floor above
      if (place) { camera.position.fromArray(place.eye); if (place.target) camera.lookAt(new THREE.Vector3().fromArray(place.target)); }
      else if (floorY == null && probeFloor() == null) standAtTarget();   // up in the air: come down where you were looking
      walking = true; orbit.enabled = false; glide = look = null; held.clear(); resetStick(); insideOf.clear(); holdTime = 0;
      camera.up.set(0, 1, 0);
      rot.setFromQuaternion(camera.quaternion, 'YXZ'); rot.z = 0;   // walk from right here, looking where you were; only level the roll
      camera.quaternion.setFromEuler(rot);
      if (floorY != null) camera.position.y = floorY + tune.eye + lift;
      floorAt = performance.now();
      pad.hidden = false; document.body.classList.add('vc-walking');
      hooks.onWalk?.(true); hooks.onChange?.();
    },
    // Stopping keeps where you are and where you look: orbit picks up around a point ahead.
    stop() {
      if (!walking) return;
      walking = false; glide = look = null; held.clear(); resetStick();
      camera.getWorldDirection(tmp.d);
      orbit.target.copy(camera.position).addScaledVector(tmp.d, 3);
      // an orbit that keeps the camera above its target (maxPolarAngle) would swing the camera to
      // a level or upward look: drop that point just enough instead (at most a couple of degrees)
      const minDrop = 3 * Math.cos(orbit.maxPolarAngle ?? Math.PI) + 0.02;
      if (camera.position.y - orbit.target.y < minDrop) orbit.target.y = camera.position.y - minDrop;
      orbit.enabled = true; orbit.update();
      pad.hidden = true; document.body.classList.remove('vc-walking');
      hooks.onWalk?.(false); hooks.onChange?.();
    },
    toggle() { walking ? walk.stop() : walk.start(); },
    pace: () => holdPace(holdTime),
    probe: () => ({walking, floorY, lift, inside: insideOf.size, eye: camera.position.toArray()}),
  };

  // ------------------------------------------------ flying (views, double-tap in orbit)
  const ease = t => 1 - (1 - t) ** 3;
  // Let go of a drag and the view glides on (OrbitControls' damping), a little less every frame. What is left of that
  // would turn the place you go to next, for longer the slower the device. update() drops it with the damping off.
  // A site that moves the camera itself calls this first.
  function settle() {
    const eye = camera.position.clone(), way = camera.quaternion.clone(), target = orbit.target.clone(), damped = orbit.enableDamping;
    rest[0] = rest[1] = 0;
    orbit.enableDamping = false; orbit.update(); orbit.enableDamping = damped;
    camera.position.copy(eye); camera.quaternion.copy(way); orbit.target.copy(target);
  }
  function flyTo(eye, target, {instant = false} = {}) {
    if (walking) walk.stop();
    settle();
    const toPos = new THREE.Vector3().fromArray(eye), toTarget = new THREE.Vector3().fromArray(target);
    if (instant) { fly = null; camera.position.copy(toPos); orbit.target.copy(toTarget); orbit.update(); return; }
    fly = {fromPos: camera.position.clone(), fromTarget: orbit.target.clone(), toPos, toTarget, t: 0};
  }
  on(orbit, 'start', () => { fly = null; });

  // ------------------------------------------------ orbiting: a drag turns the model about the point you pressed
  // OrbitControls turns about orbit.target, which is wherever the last view or pan left it, often behind a wall or
  // out in the air. Here a one-finger or left-button drag asks pick() what is under the pointer and turns the
  // camera and the target about that, together, so the spot you pressed stays under your finger. Nothing there (the
  // sky): about orbit.target, as before. In a room, a far point would swing you out through the wall behind: there the
  // eye stops at anything solid and the rest of the drag turns you on the spot. Everything else (pan, pinch, wheel, limits) is still OrbitControls'.
  const around = orbit.enableRotate !== false && !o.orbitTarget;
  if (around) orbit.enableRotate = false;
  const rest = [0, 0];                 // pixels dragged and not turned yet: damping spends them a little each frame
  let spin = null, spun = false;       // spin: the drag under way. spun: `start` was told, `end` wasn't
  const ring = el('div', 'vc-pivot');
  ring.hidden = true; ring.setAttribute('aria-hidden', 'true');
  root.append(ring);
  const pivotAt = new THREE.Vector3(), nextEye = new THREE.Vector3(), wayThere = new THREE.Vector3();
  let room = false;                    // the drag began under a ceiling and over a floor
  const under = (y, far) => cast(camera.position, wayThere.set(0, y, 0), far).length > 0;
  function spinBegin(e) {
    if (!around || walking || !orbit.enabled || pointers.size !== 1) return;
    if (e.pointerType !== 'touch' && (e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey)) return;   // those pan
    rest[0] = rest[1] = 0;             // a new press catches a view that is still gliding
    spin = {id: e.pointerId, x: e.clientX, y: e.clientY, found: false};
    try { canvas.setPointerCapture(e.pointerId); } catch {}
    spun = true; tell('start');
  }
  function spinMove(e) {
    if (!spin || e.pointerId !== spin.id) return;
    if (walking || !orbit.enabled || pointers.size !== 1) { spinEnd(); return; }
    if (!spin.found) {                 // looked up on the first move, so a tap costs no raycast
      spin.found = true;
      let hit = null;
      try { hit = o.pick?.(spin.x, spin.y, 'drag'); } catch (err) { console.warn('viewer-controls: pick() threw, so this drag turns about the target', err); }
      pivotAt.copy(hit?.point || orbit.target);
      room = under(1, 5) && under(-1, 5);
      if (hit?.point) { ring.style.left = spin.x + 'px'; ring.style.top = spin.y + 'px'; ring.hidden = false; }
    }
    rest[0] += e.clientX - spin.x; rest[1] += e.clientY - spin.y;
    spin.x = e.clientX; spin.y = e.clientY;
  }
  function spinEnd() { spin = null; ring.hidden = true; }
  function turnAbout(dt) {
    if (spun && !spin) { spun = false; tell('end'); }   // OrbitControls says `end` itself on the last pointer up: see below
    if (!rest[0] && !rest[1]) return;
    if (!orbit.enabled) { rest[0] = rest[1] = 0; return; }
    const share = orbit.enableDamping ? 1 - (1 - (orbit.dampingFactor ?? 0.05)) ** (dt * 60) : 1;
    const per = 2 * Math.PI / (canvas.clientHeight || 1) * (orbit.rotateSpeed ?? 1);
    const dx = rest[0] * share, dy = rest[1] * share;
    rest[0] -= dx; rest[1] -= dy;
    if (Math.hypot(rest[0], rest[1]) < 0.05) rest[0] = rest[1] = 0;
    const eye = tmp.o.copy(camera.position).sub(orbit.target), phi = Math.acos(Math.max(-1, Math.min(1, eye.y / (eye.length() || 1))));
    const low = Math.max(0.001, orbit.minPolarAngle ?? 0), high = Math.min(Math.PI - 0.001, orbit.maxPolarAngle ?? Math.PI);
    const tilt = Math.max(low, Math.min(high, phi - dy * per)) - phi;   // the site's own limits, on where you look
    const side = tmp.r.set(1, 0, 0).applyQuaternion(camera.quaternion).setY(0).normalize();
    turned.setFromAxisAngle(UP, -dx * per).multiply(tilted.setFromAxisAngle(side, tilt));
    if (room) {
      nextEye.copy(camera.position).sub(pivotAt).applyQuaternion(turned).add(pivotAt);
      const far = wayThere.copy(nextEye).sub(camera.position).length();
      if (far > 1e-6 && cast(camera.position, wayThere.divideScalar(far), far + tune.radius).length) { pivotAt.copy(camera.position); ring.hidden = true; }
    }
    for (const p of [camera.position, orbit.target]) p.sub(pivotAt).applyQuaternion(turned).add(pivotAt);
  }
  const turned = new THREE.Quaternion(), tilted = new THREE.Quaternion();
  on(orbit, 'end', () => { if (!keying) spun = false; });

  // ------------------------------------------------ pointer: look in walk, double-tap anywhere
  const pointers = new Set();
  let press = null, lastTap = null;
  function goThere(cx, cy) {
    const hit = o.pick?.(cx, cy, 'tap');
    if (!hit) return;
    if (walking) {
      const ny = hit.face ? facing(hit).y : 1;
      if (ny > 0.7) {   // onto a floor: stand there, and look up into the room if you were looking down at the spot
        glide = {from: camera.position.clone(), to: new THREE.Vector3(hit.point.x, hit.point.y + tune.eye, hit.point.z), t: 0, fromPitch: rot.x, toPitch: arrivalPitch(rot.x, tune)};
        floorY = hit.point.y; lift = 0; return;
      }
      const dx = hit.point.x - camera.position.x, dz = hit.point.z - camera.position.z, flat = Math.hypot(dx, dz), keep = Math.max(0, flat - tune.radius * 2) / (flat || 1);
      glide = {from: camera.position.clone(), to: new THREE.Vector3(camera.position.x + dx * keep, camera.position.y, camera.position.z + dz * keep), t: 0};
      return;
    }
    const away = camera.position.clone().sub(hit.point), dist = Math.min(12, Math.max(3, away.length() * 0.5));
    flyTo(hit.point.clone().add(away.setLength(dist)).toArray(), hit.point.toArray());
  }
  on(canvas, 'pointerdown', e => {
    pointers.add(e.pointerId);
    press = pointers.size === 1 ? {x: e.clientX, y: e.clientY} : null;   // a pinch is not a tap
    if (pointers.size > 1) spinEnd(); else spinBegin(e);
    if (walking && !look && !busy()) { look = {id: e.pointerId, x: e.clientX, y: e.clientY}; try { canvas.setPointerCapture(e.pointerId); } catch {} }
  });
  on(canvas, 'pointermove', spinMove);
  on(canvas, 'pointermove', e => {   // track clientX ourselves: iOS leaves movementX at 0 for touches
    if (!walking || !look || e.pointerId !== look.id) return;
    rot.y -= (e.clientX - look.x) * 0.004;
    rot.x = Math.max(-1.5, Math.min(1.5, rot.x - (e.clientY - look.y) * 0.004));
    look.x = e.clientX; look.y = e.clientY;
    camera.quaternion.setFromEuler(rot);
  });
  on(canvas, 'pointerup', e => {
    pointers.delete(e.pointerId);
    if (spin?.id === e.pointerId) spinEnd();
    if (look?.id === e.pointerId) look = null;
    if (!press || Math.hypot(e.clientX - press.x, e.clientY - press.y) > tune.tapSlopPx) { press = null; return; }
    press = null;
    if (busy()) return;   // commenting: a tap is the site's (a pin), not a flight
    const tap = {x: e.clientX, y: e.clientY, at: performance.now()};
    if (lastTap && tap.at - lastTap.at < tune.doubleTapMs && Math.hypot(tap.x - lastTap.x, tap.y - lastTap.y) < tune.doubleTapPx) { lastTap = null; goThere(tap.x, tap.y); return; }
    lastTap = tap;   // iOS Safari sends no dblclick for touches, so double taps are counted here for mouse and touch alike
  });
  on(canvas, 'pointercancel', e => { pointers.delete(e.pointerId); if (spin?.id === e.pointerId) spinEnd(); if (look?.id === e.pointerId) look = null; press = null; });
  // In walk the wheel steps you; in orbit OrbitControls has it.
  on(canvas, 'wheel', e => {
    if (!walking) return;
    e.preventDefault();
    camera.getWorldDirection(tmp.f); tmp.f.y = 0; tmp.f.normalize();
    if (e.deltaY > 0) tmp.f.negate();
    move(tmp.f, tune.wheelStep);
  }, {passive: false});

  // ------------------------------------------------ zoom guard: the model zooms, never the page
  // A trackpad pinch or Ctrl/⌘-scroll is a wheel event with ctrlKey; over a panel the browser
  // would scale the whole page, text and all. Send it to the canvas instead.
  on(window, 'wheel', e => {
    if (!e.ctrlKey) return;
    if (e.target !== canvas && !active()) return;   // an embedded viewer not in use: the page zooms as usual
    e.preventDefault();
    if (e.target !== canvas) canvas.dispatchEvent(new WheelEvent('wheel', e));
  }, {passive: false});
  for (const t of ['gesturestart', 'gesturechange', 'gestureend']) on(document, t, e => e.preventDefault(), {passive: false});   // Safari's pinch

  // ------------------------------------------------ keys
  const MOVES = new Set(['forward', 'back', 'left', 'right', 'up', 'down', 'turnLeft', 'turnRight']);
  // The keys move the camera past OrbitControls. A page that listens for its `start` and `end` ("has the person
  // left this view?") hears of them all the same.
  const tell = type => orbit.dispatchEvent({type});
  function act(id, e) {
    const big = e.shiftKey;
    switch (id) {
      case 'walk': walk.toggle(); break;
      case 'escape':
        if (help.open) help.hide();
        else if (walking) walk.stop();
        else hooks.escape?.();
        break;
      case 'reset': if (hooks.reset) hooks.reset(); else views.show(0); break;
      case 'narrower': fov.step(-1); break;
      case 'wider': fov.step(1); break;
      case 'zoomIn': case 'zoomOut': {
        const sign = id === 'zoomIn' ? 1 : -1;
        if (walking) { camera.getWorldDirection(tmp.f); tmp.f.y = 0; tmp.f.normalize().multiplyScalar(sign); move(tmp.f, tune.wheelStep * 1.5); }
        else { tell('start'); camera.position.sub(orbit.target).multiplyScalar(sign > 0 ? 0.8 : 1.25).add(orbit.target); tell('end'); }
        break;
      }
      case 'quick': {
        const n = Number(keyOf(e)) - 1, list = views.quick?.() || [...Array(views.count()).keys()];
        if (list[n] != null) views.show(list[n]);
        break;
      }
      case 'state': hooks.nextState?.(); break;
      case 'dayBack': hooks.stepTime?.({days: big ? -7 : -1, minutes: 0}); break;
      case 'dayForward': hooks.stepTime?.({days: big ? 7 : 1, minutes: 0}); break;
      case 'timeBack': hooks.stepTime?.({days: 0, minutes: big ? -60 : -15}); break;
      case 'timeForward': hooks.stepTime?.({days: 0, minutes: big ? 60 : 15}); break;
      case 'fullscreen':
        if (hooks.fullscreen) hooks.fullscreen();
        else if (document.fullscreenElement) document.exitFullscreen?.();
        else document.documentElement.requestFullscreen?.().catch(() => {});
        break;
      case 'labels': hooks.toggleLabels?.(); break;
      case 'help': help.toggle(); break;
    }
  }
  on(window, 'keydown', e => {
    run = e.shiftKey;
    if (!active()) return;   // not in use: every key stays the page's
    const k = keyOf(e);
    // Ctrl/⌘ + − 0 are ours everywhere, even mid-typing: they'd zoom the page otherwise.
    if (k === 'Ctrl+=' || k === 'Ctrl+-' || k === 'Ctrl+0') { e.preventDefault(); if (!typing(e) && !busy()) act(ACTION.get(k), e); return; }
    if (typing(e) || busy()) return;
    if ((e.ctrlKey || e.metaKey || e.altKey) && !k.startsWith('Ctrl+')) return;
    if (k.startsWith('Ctrl+')) return;   // leave the browser's own shortcuts alone
    const id = ACTION.get(k);
    if (id && MOVES.has(id)) { held.add(id); e.preventDefault(); return; }
    if (id && id !== 'run') { if (!e.repeat) act(id, e); e.preventDefault(); return; }
    const x = extra.find(x => x.key === k);
    if (x && !e.repeat) { x.run(e); e.preventDefault(); }
  });
  on(window, 'keyup', e => {
    run = e.shiftKey;
    // macOS sends no keyup for a letter let go while ⌘ is down, so letting go of ⌘ lets go of everything.
    if (e.key === 'Meta') { held.clear(); return; }
    const id = ACTION.get(keyOf(e).replace(/^Ctrl\+(?=.)/, ''));   // W let go with Ctrl still down is still W
    if (id) held.delete(id);
  });
  on(window, 'blur', () => { held.clear(); run = false; resetStick(); });   // a key can stick down across an alt-tab

  // ------------------------------------------------ per frame
  // hooks.onChange also fires once whenever the camera comes to rest after these controls moved it (keys
  // or the stick let go, a walk look-drag ended, a glide or a flight landed), so a link written from
  // onChange follows a walk without the site polling the camera every frame.
  let wasMoving = false, keying = false;   // keying: held keys are moving the orbit
  function update(dt) {
    step(dt);
    const now = !!(fly || glide || look || holdTime > 0);
    if (wasMoving && !now) hooks.onChange?.();
    wasMoving = now;
  }
  function step(dt) {
    dt = Math.min(0.05, dt);
    hooks.frame?.(dt);
    let x = 0, y = 0, z = 0, turn = 0;
    for (const m of held) {
      if (m === 'forward') y++; else if (m === 'back') y--; else if (m === 'right') x++; else if (m === 'left') x--;
      else if (m === 'up') z++; else if (m === 'down') z--; else if (m === 'turnLeft') turn++; else if (m === 'turnRight') turn--;
    }
    if (walking) { x += stick[0]; y += stick[1]; }
    const moving = x || y || z || turn, keys = !!moving && !walking && !fly && orbit.enabled;
    if (keys && !keying) rest[0] = rest[1] = 0;
    if (keys !== keying) { keying = keys; tell(keys ? 'start' : 'end'); }
    holdTime = moving ? holdTime + dt : 0;
    const k = (run ? tune.run / tune.walk : 1) * holdPace(holdTime);
    if (walking) {
      if (turn) { rot.y += turn * tune.turn * dt; camera.quaternion.setFromEuler(rot); }
      if (x || y) {
        glide = null;
        camera.getWorldDirection(tmp.f); tmp.f.y = 0; tmp.f.normalize();   // level whichever way you look
        tmp.r.crossVectors(tmp.f, UP);
        const step = tune.walk * k * dt / Math.max(1, Math.hypot(x, y));     // two keys held aren't faster than one
        // try the whole step, then each part alone, so you slide along a wall instead of sticking
        tmp.d.copy(tmp.f).multiplyScalar(y).addScaledVector(tmp.r, x);
        const len = tmp.d.length();
        if (len) {
          tmp.d.divideScalar(len);
          if (!walled(tmp.d, step * len)) camera.position.addScaledVector(tmp.d, step * len);
          else { if (y) move(tmp.f.clone().multiplyScalar(Math.sign(y)), step * Math.abs(y)); if (x) move(tmp.r.clone().multiplyScalar(Math.sign(x)), step * Math.abs(x)); }
        }
      }
      if (z) { lift = reach(lift + z * tune.rise * dt); if (floorY == null) camera.position.y += z * tune.rise * dt; }
      if (glide) {
        glide.t = Math.min(1, glide.t + dt / 0.45);
        camera.position.lerpVectors(glide.from, glide.to, ease(glide.t));
        if (glide.toPitch != null) { rot.x = glide.fromPitch + (glide.toPitch - glide.fromPitch) * ease(glide.t); camera.quaternion.setFromEuler(rot); }
        if (glide.t >= 1) glide = null;
      } else {
        const now = performance.now();
        if (now - floorAt > tune.floorEvery) { floorAt = now; const f = probeFloor(); if (f != null) floorY = f; }
        if (floorY != null) {
          const want = floorY + tune.eye + lift;
          camera.position.y += (want - camera.position.y) * Math.min(1, dt * 8);
        }
      }
      return;
    }
    if (fly) {
      fly.t = Math.min(1, fly.t + dt / 0.6);
      camera.position.lerpVectors(fly.fromPos, fly.toPos, ease(fly.t));
      orbit.target.lerpVectors(fly.fromTarget, fly.toTarget, ease(fly.t));
      if (fly.t >= 1) fly = null;
    } else if (keying) {
      // the same keys in orbit: W/S move in and out, A/D slide, Q/E rise, ←/→ circle the target
      const off = tmp.o.copy(camera.position).sub(orbit.target), dist = off.length();
      if (y) {
        const f = Math.exp(-y * tune.orbitMove * k * dt);
        const next = Math.min(orbit.maxDistance, Math.max(orbit.minDistance, dist * f));
        off.setLength(next);
      }
      if (turn) off.applyAxisAngle(UP, -turn * tune.orbitTurn * dt);
      camera.position.copy(orbit.target).add(off);
      const s = Math.max(1, dist) * 0.6 * k * dt;
      camera.getWorldDirection(tmp.f); tmp.f.y = 0;
      if (tmp.f.lengthSq() < 1e-6) tmp.f.set(0, 0, -1).applyQuaternion(camera.quaternion).setY(0);
      tmp.f.normalize(); tmp.r.crossVectors(tmp.f, UP);
      tmp.d.copy(tmp.r).multiplyScalar(x * s).addScaledVector(UP, z * s);
      camera.position.add(tmp.d); orbit.target.add(tmp.d);
    }
    if (!fly) turnAbout(dt);
    orbit.update();
  }

  // What the camera is looking at, in walk and orbit alike: orbit.target goes stale while walking,
  // so a link or a sightline test written mid-walk uses a point `ahead` metres along the view.
  function lookTarget(ahead = 3) {
    if (!walking) return orbit.target.clone();
    return camera.getWorldDirection(new THREE.Vector3()).multiplyScalar(ahead).add(camera.position);
  }

  return {
    walk, fov, help, flyTo, settle, update, lookTarget, active, keys: KEYMAP, extraKeys: extra,
    moving: () => !!(fly || glide),
    touch: () => ({pointers: pointers.size, walking, glide: !!glide}),
    hookErrors: guarded.threw,   // the hooks that have thrown (each warned once in the console)
    destroy() { for (const [t, type, fn, opts] of off) t.removeEventListener(type, fn, opts); pad.remove(); helpEl.remove(); lensEl.remove(); ring.remove(); if (around) orbit.enableRotate = true; },
  };
}

// ---------------------------------------------------------------- things in the way
// Trees (or anything) between the camera and what it looks at, or right next to the camera,
// vanish whole from the picture but still cast their shadows. Each blocker is {object, base, radius}:
// base a Vector3 at its foot, radius its plan size. colorWrite and depthWrite off hides it from
// the colour pass; the shadow pass uses its own depth material, so the shade stays right.
// Call it every frame (hooks.frame), in walk mode too.
export function cutBlockers(blockers, camera, target, {near = 4, margin = 1} = {}) {
  const cx = camera.position.x, cz = camera.position.z, tx = target.x, tz = target.z;
  const sx = tx - cx, sz = tz - cz, len2 = sx * sx + sz * sz || 1;
  let cut = 0;
  for (const b of blockers) {
    const bx = b.base.x - cx, bz = b.base.z - cz;
    const t = Math.max(0, Math.min(1, (bx * sx + bz * sz) / len2));
    const dx = bx - t * sx, dz = bz - t * sz;
    const onLine = t > 0 && t < 1 && Math.hypot(dx, dz) < (b.radius || 0) + margin;   // between us and the target
    const close = Math.hypot(bx, bz) < near + (b.radius || 0) * 0.5;
    const hide = onLine || close;
    if (hide) cut++;
    b.object.traverse(o => {
      if (!o.isMesh || !o.material) return;
      if (!o.userData.vcOwnMaterial) {   // shared materials would hide every tree at once; keep a multi-material mesh's array whole
        o.material = Array.isArray(o.material) ? o.material.map(m => m.clone()) : o.material.clone();
        o.userData.vcOwnMaterial = true;
      }
      for (const m of [].concat(o.material)) {
        if (m.colorWrite === !hide) continue;
        m.colorWrite = !hide; m.depthWrite = !hide;
      }
    });
  }
  return cut;
}

// The usual active() for a viewer embedded in a scrolling page: keys belong to the model once you
// have touched it (or a control of it: `within` selectors) and while at least `share` of it is on
// screen; touching anything else hands them back to the page. Walking is always active anyway.
//   const eng = engagement(canvas, {within: ['.stage', '.vc-pad']}); hooks: {active: eng.active}
//   a "Walk in" button calls eng.engage() first.
export function engagement(canvas, {share = 0.4, within = ['.vc-pad', '.vc-help', '.vc-lens'], engaged = false} = {}) {
  let touched = engaged, visible = true;
  const io = typeof IntersectionObserver === 'function'
    ? new IntersectionObserver(([e]) => { visible = e.intersectionRatio >= share; }, {threshold: [0, share, 1]}) : null;
  io?.observe(canvas);
  const sel = within.join(', ');
  const down = e => { touched = canvas.contains(e.target) || !!(sel && e.target.closest?.(sel)); };
  addEventListener('pointerdown', down, true);
  return {
    active: () => touched && visible,
    engage() { touched = true; },
    get engaged() { return touched; },
    get onScreen() { return visible; },
    destroy() { io?.disconnect(); removeEventListener('pointerdown', down, true); },
  };
}

// A viewer in a page, made to fill the browser window: expander(stage) gives {element, on, set(on), toggle(), close()}.
// `element` is its button, for the site's own bar. The stage is fixed over the page (body.vc-filled holds the page still
// under it); the site's canvas follows its own size, as it must for a turned phone. Wire it to F and Esc:
//   const fill = expander(stage); bar.append(fill.element);
//   hooks: {fullscreen: fill.toggle, escape: () => fill.close() || closePanels()}
export function expander(stage, {onChange = null, labels = ['Expand', 'Shrink']} = {}) {
  const b = document.createElement('button');
  b.type = 'button'; b.className = 'vc-expand';
  let on = false, scroll = 0;
  const say = () => { b.textContent = labels[+on]; b.title = on ? 'Back into the page (F or Esc)' : 'Fill the browser window (F)'; b.setAttribute('aria-pressed', String(on)); };
  function set(want) {
    if (want === on) return false;
    if (want) scroll = window.scrollY;
    on = want;
    stage.classList.toggle('vc-filling', on);
    document.body.classList.toggle('vc-filled', on);
    if (!on) window.scrollTo({top: scroll, behavior: 'instant'});
    say(); onChange?.(on);
    return true;
  }
  b.addEventListener('click', () => set(!on));
  say();
  return {element: b, get on() { return on; }, set, toggle: () => set(!on), close: () => set(false)};
}

// A link with nothing in it: a first visit, if you ask before anything writes the URL. After a reload it's false, so
// don't let where Walk starts depend on it (hooks.startAt in the README).
export const emptyLink = (loc = location) => !loc.search.replace(/^\?/, '') && !loc.hash.replace(/^#/, '');
