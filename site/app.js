// 3d-model-skill viewer: one static page, three.js, and a contract (controls.json) that the
// generator wrote. Nothing here knows about houses: it recolors materials by name,
// swaps GLBs into slots, and slides named nodes. Change the model, not this file.
import * as THREE from 'three';
import {OrbitControls} from './vendor/OrbitControls.js';
import {GLTFLoader} from './vendor/GLTFLoader.js';
import {mountControls} from './viewer-controls/controls.js';
import {cameraLink, linkWriter} from './camera-link/camera-link.js';
import {mapWalk} from './map-walk/map-walk.js';
import {mountMinimap} from './minimap/minimap.js';
import {mountCompass} from './compass/compass.js';
import {diagramsPanel} from './diagrams/panel.js';
import {mountPhotos} from './photos/photos.js';

const $ = id => document.getElementById(id);
let opening = null;               // where the first view stands: Walk from there starts at the entrance
let controls = null;              // the shared keys, walk, view angle and zoom guard (viewer-controls/)
let camLink = null;               // where you are, in the page's link (camera-link/)
let refs = null;                  // reference photos over the model (photos/)

// ---------------------------------------------------------------- scene
const scene = new THREE.Scene();
scene.background = new THREE.Color('#dfe6ea');
const camera = new THREE.PerspectiveCamera(50, innerWidth / innerHeight, 0.05, 400);
const renderer = new THREE.WebGLRenderer({antialias: true});
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.setSize(innerWidth, innerHeight);
renderer.outputColorSpace = THREE.SRGBColorSpace;
$('viewport').append(renderer.domElement);
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
const hemi = new THREE.HemisphereLight(0xffffff, 0xb9b1a3, 2.1);
scene.add(hemi);
const sun = new THREE.DirectionalLight(0xfff3e2, 2.4);
sun.position.set(-14, 24, 18);
sun.castShadow = true;
sun.shadow.mapSize.set(2048, 2048);
Object.assign(sun.shadow.camera, {left: -22, right: 22, top: 22, bottom: -22, near: 1, far: 120});
sun.shadow.camera.updateProjectionMatrix();   // without this it keeps the default 10 m box and the porch gets no shadows
sun.shadow.bias = -0.00002;   // a share of near-far (119 m): -0.0004 was 5 cm, and the sun leaked in along the top of the upstairs walls
sun.shadow.normalBias = 0.02;
scene.add(sun, sun.target);
const fill = new THREE.DirectionalLight(0xffffff, 0.6);
fill.position.set(12, 8, -16);
scene.add(fill);
// The view angle belongs to the shared controls: lens presets, [ and ], and a phone held
// upright widens it so a view frames about the same width as on a desktop.
function fit() {
  camera.aspect = innerWidth / innerHeight;
  if (controls) controls.fov.apply(); else camera.fov = camera.aspect < 1 ? 72 : 50;
  // On a desktop the panel covers the right 344px: center the picture in what's left.
  // On a phone, standing in a reference photo lifts the picture clear of the photo's card.
  if (innerWidth > 720) camera.setViewOffset(innerWidth, innerHeight, 172, 0, innerWidth, innerHeight);
  else if (photoLift()) camera.setViewOffset(innerWidth, innerHeight, 0, photoLift(), innerWidth, innerHeight);
  else camera.clearViewOffset();
  camera.updateProjectionMatrix();
  renderer.setSize(innerWidth, innerHeight);
  refs?.layout();   // a photo laid over the model follows the window
}
// On a phone the photo's card takes the bottom of the screen: the photo (and so the picture's
// centre) goes in the band between the title and the card.
function photoBand() {
  const c = refs?.card.getBoundingClientRect();
  return {top: $('title').getBoundingClientRect().bottom + 4, bottom: (c?.height ? c.top : innerHeight - 255) - 4};
}
function photoLift() {
  if (innerWidth > 720 || !refs?.standing()) return 0;
  const b = photoBand();
  return Math.max(0, Math.round(innerHeight / 2 - (b.top + b.bottom) / 2));
}
addEventListener('resize', fit);
fit();

// Calmer swings than three's default (rotateSpeed 1): a phone swipe shouldn't spin the house.
const orbit = new OrbitControls(camera, renderer.domElement);
orbit.enableDamping = true;
orbit.dampingFactor = 0.1;
orbit.rotateSpeed = 0.45;
orbit.minDistance = 0.5;
orbit.maxDistance = 80;
orbit.maxPolarAngle = Math.PI * 0.495;

const loader = new GLTFLoader();
const cache = new Map();            // url -> Promise<gltf scene>
const slots = new Map();            // slot id -> {url, group}
const root = new THREE.Group();
scene.add(root);

// ---------------------------------------------------------------- the contract
let contract, settings = {}, fields = new Map(), views = [], selected = 0;

function fieldOptions(f) {
  // A color field can take its choices from another field: each door has its own colors.
  if (f.options_by) return f.options_by_value[settings[f.options_by]] || [];
  if (f.kind === 'steps') return f.values.map(v => [String(v)]);
  return f.options;
}
function optionKeys(f) {
  const o = fieldOptions(f);
  return Array.isArray(o) ? o.map(x => x[0]) : Object.keys(o);
}
function defaults() {
  const s = {};
  for (const f of fields.values()) s[f.id] = f.default ?? optionKeys(f)[0];
  return s;
}
function fix(s) {
  // Keep every value legal: a door color has to exist on the door you just picked.
  for (const f of fields.values()) {
    if (f.kind === 'range') s[f.id] = Math.min(f.max, Math.max(f.min, Number(s[f.id]) || 0));
    else if (f.kind === 'toggle') s[f.id] = s[f.id] === true || s[f.id] === '1' || s[f.id] === 'true';
    else if (!optionKeys(f).includes(s[f.id])) s[f.id] = f.default ?? optionKeys(f)[0];
  }
  return s;
}

// ---------------------------------------------------------------- parameters, 1: color
// Recolor by material name. The generator named every material for the paint it wears.
const brickTexture = makeBrickTexture();
function colorOf(f, key) {
  const o = fieldOptions(f).find(x => x[0] === key);
  return o ? o[2] : null;
}
function materialColors() {
  const out = {};
  for (const f of fields.values()) {
    if (f.kind !== 'color') continue;
    const hex = colorOf(f, settings[f.id]);
    if (hex) for (const m of f.materials) out[m] = hex;
  }
  // Natural brick ignores the body paint; painted brick takes it.
  const b = contract.brick;
  out['cladding.brick'] = settings[b.paint_toggle] ? out[fields.get(b.paint_field).materials[0]] : b.natural;
  return out;
}
function applyColors() {
  const colors = materialColors();
  root.traverse(o => {
    if (!o.isMesh) return;
    for (const m of [].concat(o.material)) {
      if (colors[m.name]) m.color.set(colors[m.name]);
      if (m.name === 'glass') { m.transparent = true; m.opacity = 0.35; m.depthWrite = false; }
      if (m.name === 'cladding.brick' && !m.map) { m.map = brickTexture; m.needsUpdate = true; brickUV(o.geometry); }
    }
  });
}

// A brick texture without UVs in the model: project world position onto the face's plane.
function makeBrickTexture() {
  const c = document.createElement('canvas');
  c.width = 256; c.height = 128;
  const g = c.getContext('2d');
  g.fillStyle = '#f4f2ee'; g.fillRect(0, 0, 256, 128);             // mortar, lighter than brick
  for (let row = 0; row < 4; row++) for (let i = -1; i < 3; i++) {
    const x = i * 128 + (row % 2) * 64, shade = 196 + ((row * 7 + i * 13) % 5) * 7;
    g.fillStyle = `rgb(${shade},${shade},${shade})`;
    g.fillRect(x + 4, row * 32 + 4, 120, 26);
  }
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = renderer.capabilities.getMaxAnisotropy();   // no shimmer at grazing angles
  return t;
}
function brickUV(geometry) {
  // One tile = 2 bricks (8" each) across, 4 courses (2 2/3" each) up.
  const W = 16 * 0.0254, H = 4 * (8 / 3) * 0.0254;
  if (!geometry.attributes.normal) geometry.computeVertexNormals();
  const p = geometry.attributes.position, n = geometry.attributes.normal, uv = new Float32Array(p.count * 2);
  for (let i = 0; i < p.count; i++) {
    const nx = Math.abs(n.getX(i)), ny = Math.abs(n.getY(i));
    const u = nx > 0.5 ? p.getZ(i) : p.getX(i), v = ny > 0.5 ? p.getZ(i) : p.getY(i);
    uv[i * 2] = u / W; uv[i * 2 + 1] = v / H;
  }
  geometry.setAttribute('uv', new THREE.BufferAttribute(uv, 2));
}

// ---------------------------------------------------------------- light, sun and site
// Not parameters of the house, so they aren't in the contract's sections: how you look at it.
// Day puts the sun where it really is (lat/long, the model's bearing, month and hour);
// dusk turns on the contract's lights and lights the windows from inside.
const DISPLAY_DEFAULTS = {light: 'day', hour: 10, month: 6,   // 10 a.m.: this example faces ESE, so the front is in sun
  exposure: 0, scan: false, ghost: false, lot: true, pins: true};
const display = {...DISPLAY_DEFAULTS};
const LIGHTS = {
  day: {sky: '#dfe6ea', hemi: 2.1, sun: 2.4, fill: 0.6, glow: 0, lamps: 0, shadows: true},
  overcast: {sky: '#d5d9dc', hemi: 2.9, sun: 0.5, fill: 0.9, glow: 0, lamps: 0, shadows: false},
  dusk: {sky: '#27304a', hemi: 0.45, sun: 0.35, fill: 0.08, glow: 0.9, lamps: 1, shadows: false},
};
const lamps = new THREE.Group();
scene.add(lamps);
// Solar position, good to a degree or so: declination from the day of year, hour angle from
// solar time (the hour slider is solar time, not the clock: no time zones here).
function sunDirection(lat, month, hour) {
  const rad = Math.PI / 180, day = [15, 46, 74, 105, 135, 166, 196, 227, 258, 288, 319, 349][month - 1];
  const dec = 23.44 * Math.sin(rad * 360 / 365 * (day - 81)) * rad, H = 15 * (hour - 12) * rad, phi = lat * rad;
  const el = Math.asin(Math.sin(phi) * Math.sin(dec) + Math.cos(phi) * Math.cos(dec) * Math.cos(H));
  const az = Math.atan2(Math.sin(H), Math.cos(H) * Math.sin(phi) - Math.tan(dec) * Math.cos(phi)) + Math.PI;  // from north, clockwise
  return {el, az};
}
// Compass bearing -> viewer direction. Model +Y has bearing y_bearing and +X is 90 degrees
// clockwise from it; the viewer is glTF Y-up, so model (x, y, z) is (x, z, -y).
function bearingToWeb(az, el) {
  const d = az - contract.site.y_bearing * Math.PI / 180;
  return new THREE.Vector3(Math.sin(d) * Math.cos(el), Math.sin(el), -Math.cos(d) * Math.cos(el));
}
function applyLight() {
  const L = LIGHTS[display.light], k = 2 ** display.exposure;
  scene.background.set(L.sky);
  hemi.intensity = L.hemi * k; fill.intensity = L.fill * k;
  const center = new THREE.Vector3(2.4, 0, -6);
  let dir;
  if (display.light === 'day') {
    const {el, az} = sunDirection(contract.site.anchor.lat, display.month, display.hour);
    dir = bearingToWeb(az, Math.max(el, 0.02));
    sun.intensity = (el > 0 ? L.sun * Math.min(1, el / 0.25 + 0.3) : 0.05) * k;
    sun.color.set(el < 0.2 ? '#ffd2a0' : '#fff3e2');
  } else {
    dir = display.light === 'dusk' ? bearingToWeb(contract.site.y_bearing * Math.PI / 180 + 2, 0.05) : new THREE.Vector3(-0.4, 1, 0.5).normalize();
    sun.intensity = L.sun * k;
    sun.color.set(display.light === 'dusk' ? '#ff9a6a' : '#ffffff');
  }
  sun.position.copy(center).addScaledVector(dir, 50);
  sun.target.position.copy(center);
  sun.castShadow = L.shadows;
  lamps.visible = L.lamps > 0;
  for (const l of lamps.children) l.intensity = l.userData.power * L.lamps * k;
  root.traverse(o => {
    if (!o.isMesh) return;
    const m = o.material;
    if (m.name === 'glass') { m.emissive?.set('#ffcf8a'); m.emissiveIntensity = L.glow; }
  });
}
function buildLamps() {
  for (const l of contract.lights || []) {
    const p = new THREE.PointLight(l.color, 0, 9, 2);
    p.position.set(...l.at);
    p.userData.power = l.power * 0.2;   // at 0.06 the porch lights lit nothing: a black deck under a lit window
    lamps.add(p);
  }
}
// The lot, dashed on the ground.
let lotLine = null;
function buildLot() {
  const g = contract.site.ground + 0.03, pts = contract.site.lot.map(([x, z]) => new THREE.Vector3(x, g, z));
  lotLine = new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineDashedMaterial({color: '#c4561a', dashSize: 0.35, gapSize: 0.2}));
  lotLine.computeLineDistances();
  scene.add(lotLine);
}
// The north indicator (compass/): site.y_bearing is the compass bearing of model +Y (house.yaml
// `site`, taken from a map). The mini map draws its own north arrow from the same number
// (minimap.up_bearing = y_bearing, the bearing of the map's up), so the two agree.
let compass = null;
// The evidence layer: the registered scan as points, and the model ghosted to see through it.
let scanPoints = null;
async function applyEvidence() {
  if (display.scan && !scanPoints && contract.scan) {
    const g = await load(contract.scan.url);
    scanPoints = g.clone(true);
    scanPoints.traverse(o => { if (o.isPoints) o.material = new THREE.PointsMaterial({size: 0.025, vertexColors: true, sizeAttenuation: true}); });
    scene.add(scanPoints);
  }
  if (scanPoints) scanPoints.visible = display.scan;
  root.traverse(o => {
    if (!o.isMesh || o.material.name === 'glass') return;
    // transparent is baked into the shader (three compiles an opaque variant), so changing it needs a recompile
    if (o.material.transparent !== display.ghost) o.material.needsUpdate = true;
    o.material.transparent = display.ghost;
    o.material.opacity = display.ghost ? 0.08 : 1;   // walls are several stacked faces, so keep each one faint
    o.material.depthWrite = !display.ghost;
  });
  if (lotLine) lotLine.visible = display.lot;
  refreshDetails();   // the scan layer and the slots change what's on screen
}

// ---------------------------------------------------------------- existing and proposed
// Existing is the house as measured (the contract's `existing`), shown over the proposed
// settings without touching them. The panel locks; switch back and your design is there.
let state = 'proposed', proposedSettings = null;
const proposed = () => state === 'existing' ? proposedSettings : settings;
async function setState(st) {
  if (st === state) return;
  if (touring) playTour(null);   // stopping puts settings back, so stop before changing them
  if (st === 'existing') { proposedSettings = {...settings}; settings = fix({...settings, ...contract.existing}); }
  else { settings = proposedSettings; proposedSettings = null; }
  state = st;
  document.body.dataset.state = st;
  buildPanel();
  syncURL();
  await applySlots();
}

// ---------------------------------------------------------------- parameters, 2: swap
// A slot's file name is a template over the settings. rear-{door}-{cladding}.glb reloads
// when either changes; everything else stays put.
function load(url) {
  // A failed download isn't kept, so picking the option again tries again.
  if (!cache.has(url)) cache.set(url, loader.loadAsync(url).then(g => g.scene, e => { cache.delete(url); throw e; }));
  return cache.get(url);
}
const slotURL = id => contract.slots[id].replace(/\{(\w+)\}/g, (_, k) => settings[k]);
async function applySlots() {
  const jobs = Object.keys(contract.slots).map(async id => {
    const url = slotURL(id);
    if (slots.get(id)?.url === url) return;
    let model;
    try { model = await load(url); }
    catch (e) {
      console.error(`couldn't load ${url}`, e);
      if (slotURL(id) === url) toast("That option didn't load. Pick it again to retry.");
      return;                                            // the rest of the house still updates
    }
    const now = slots.get(id);
    if (slotURL(id) !== url || now?.url === url) return;  // the choice moved on while it loaded, or it's already in
    if (now) root.remove(now.group);
    const group = model.clone(true);                     // clone: materials stay per-instance
    group.traverse(o => { if (o.isMesh) { o.material = [].concat(o.material).map(m => m.clone())[0]; o.castShadow = o.receiveShadow = true; } });
    group.userData.slot = id;                            // a comment pin says which slot it hit
    root.add(group);
    slots.set(id, {url, group});
  });
  await Promise.all(jobs);
  applyColors();
  applyRanges();
  applyClip();
  applyLight();
  applyEvidence();
}

// ---------------------------------------------------------------- parameters, 3: range
// Slide a named node. How far is the generator's business (it read the spec sheet).
function applyRanges() {
  for (const f of fields.values()) {
    if (f.kind !== 'range') continue;
    const [by, table] = Object.entries(f.travel_by)[0];
    const travel = table[settings[by]] || 0;
    root.traverse(o => {
      // GLTFLoader strips dots from o.name (door.operable -> dooroperable); the original is in userData.name.
      if (!(o.userData.name || '').startsWith(f.node)) return;
      o.userData.home ??= o.position.clone();
      o.position.x = o.userData.home.x - travel * settings[f.id] / 100;
    });
  }
}

// ---------------------------------------------------------------- the panel
function swatch(f, [key, name, hex]) {
  const b = document.createElement('button');
  b.className = 'chip';
  b.style.setProperty('--chip', hex);
  b.title = name;
  b.setAttribute('aria-label', name);
  b.setAttribute('aria-pressed', settings[f.id] === key);
  b.onclick = () => set(f.id, key);
  return b;
}
function buildPanel() {
  const body = $('panel-body');
  body.replaceChildren();
  const st = document.createElement('div');
  st.className = 'state seg';
  for (const [k, label] of [['existing', 'Existing'], ['proposed', 'Proposed']]) {
    const b = document.createElement('button');
    b.textContent = label;
    b.setAttribute('aria-pressed', state === k);
    b.onclick = () => setState(k);
    st.append(b);
  }
  body.append(st);
  if (state === 'existing') {
    const n = document.createElement('p');
    n.className = 'note';
    n.textContent = 'The house as measured. Switch to Proposed to change things; your design is kept.';
    body.append(n);
  }
  const sections = document.createElement('div');
  sections.className = state === 'existing' ? 'locked' : '';
  body.append(sections);
  for (const s of contract.sections) {
    const fs = document.createElement('fieldset');
    const lg = document.createElement('legend');
    lg.textContent = s.name;
    fs.append(lg);
    // Drawings for exactly what's on screen: the template picks the set for these settings.
    const sheet = s.drawings?.replace(/\{(\w+)\}/g, (_, k) => settings[k]);
    if (sheet && !sheet.includes('-none')) {
      const a = Object.assign(document.createElement('a'), {href: sheet, className: 'drawings', textContent: 'Construction drawings ↗'});
      a.target = '_blank';
      fs.append(a);
    }
    for (const raw of s.fields) {
      const f = fields.get(raw.id);
      if (f.when && Object.entries(f.when).some(([k, v]) => settings[k] !== v)) continue;
      if (f.id.startsWith('door_') && settings.door === 'none') continue;
      const row = document.createElement('div');
      row.className = 'row';
      const label = document.createElement('label');
      label.className = 'label';
      row.append(label);
      if (f.kind === 'color') {
        const opts = fieldOptions(f);
        const current = opts.find(o => o[0] === settings[f.id]);
        label.innerHTML = `${f.label} <span>${current ? current[1] : ''}</span>`;
        const chips = document.createElement('div');
        chips.className = 'chips';
        for (const o of opts) chips.append(swatch(f, o));
        row.append(chips);
      } else if (f.kind === 'swap') {
        label.textContent = f.label;
        const seg = document.createElement('div');
        seg.className = 'seg';
        for (const [key, o] of Object.entries(f.options)) {
          const b = document.createElement('button');
          b.textContent = o.label;
          b.setAttribute('aria-pressed', settings[f.id] === key);
          b.onclick = () => set(f.id, key);
          seg.append(b);
        }
        row.append(seg);
        row.append(note(f));
      } else if (f.kind === 'steps') {
        // A slider over pre-built shapes: each stop is its own GLB (and its own drawing set).
        const vals = f.values.map(String), i = vals.indexOf(settings[f.id]);
        label.innerHTML = `${f.label} <span>${settings[f.id]}${f.unit || ''}</span>`;
        const input = document.createElement('input');
        Object.assign(input, {type: 'range', min: 0, max: vals.length - 1, step: 1, value: i});
        input.setAttribute('aria-label', f.label);
        input.setAttribute('list', f.id + '-ticks');
        input.oninput = () => { label.querySelector('span').textContent = vals[input.value] + (f.unit || ''); };
        input.onchange = () => set(f.id, vals[input.value]);
        const ticks = document.createElement('datalist');
        ticks.id = f.id + '-ticks';
        for (const [k] of vals.entries()) ticks.append(new Option('', k));
        row.append(input, ticks);
        if (f.note) { const n = document.createElement('div'); n.className = 'note'; n.textContent = f.note; row.append(n); }
      } else if (f.kind === 'toggle') {
        label.innerHTML = `<input type="checkbox" ${settings[f.id] ? 'checked' : ''}> ${f.label}`;
        label.querySelector('input').onchange = e => set(f.id, e.target.checked);
      } else if (f.kind === 'range') {
        label.innerHTML = `${f.label} <span>${Math.round(settings[f.id])}${f.unit || ''}</span>`;
        const input = document.createElement('input');
        Object.assign(input, {type: 'range', min: f.min, max: f.max, step: 1, value: settings[f.id]});
        input.setAttribute('aria-label', f.label);
        input.oninput = () => { settings[f.id] = Number(input.value); label.querySelector('span').textContent = input.value + (f.unit || ''); applyRanges(); syncURL(); };
        row.append(input);
      }
      fs.append(row);
    }
    sections.append(fs);
  }
  body.append(...extraSections());
}

// Light, evidence and files: how you look at the house, not what it is.
function extraSections() {
  const out = [];
  const section = name => { const fs = document.createElement('fieldset'); const lg = document.createElement('legend'); lg.textContent = name; fs.append(lg); out.push(fs); return fs; };
  const row = (fs, label) => { const r = document.createElement('div'); r.className = 'row'; const l = document.createElement('label'); l.className = 'label'; l.innerHTML = label; r.append(l); fs.append(r); return r; };
  const slider = (fs, label, key, min, max, step, show, after) => {
    const r = row(fs, `${label} <span>${show(display[key])}</span>`), input = document.createElement('input');
    Object.assign(input, {type: 'range', min, max, step, value: display[key]});
    input.setAttribute('aria-label', label);
    input.oninput = () => { display[key] = Number(input.value); r.querySelector('span').textContent = show(display[key]); (after || applyLight)(); syncURL(); };
    r.append(input);
  };
  const check = (fs, label, key, after) => {
    const r = row(fs, `<input type="checkbox" ${display[key] ? 'checked' : ''}> ${label}`);
    r.querySelector('input').onchange = e => { display[key] = e.target.checked; after(); syncURL(); };
    return r;
  };

  const light = section('Light');
  const seg = document.createElement('div');
  seg.className = 'seg';
  for (const k of Object.keys(LIGHTS)) {
    const b = document.createElement('button');
    b.textContent = k[0].toUpperCase() + k.slice(1);
    b.setAttribute('aria-pressed', display.light === k);
    b.onclick = () => { display.light = k; applyLight(); buildPanel(); syncURL(); };
    seg.append(b);
  }
  row(light, 'Preset').append(seg);
  if (display.light === 'day') {
    const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    slider(light, 'Sun, solar time', 'hour', 6, 20, 0.25, h => `${Math.floor(h)}:${String(Math.round(h % 1 * 60)).padStart(2, '0')}`);
    slider(light, 'Month', 'month', 1, 12, 1, m => months[m - 1]);
  }
  slider(light, 'Exposure', 'exposure', -2, 2, 0.1, e => (e > 0 ? '+' : '') + e.toFixed(1));

  // The lens control is the shared one (viewer-controls): the same on every site.
  if (controls) out.push(controls.fov.element);

  // Reference photos: the list is the shared module's (photos/); a thumbnail stands you in its photo.
  if (refs) out.push(refs.section());

  const ev = section('Evidence & site');
  if (contract.scan) {
    const r = check(ev, 'Scan points', 'scan', applyEvidence);
    const n = document.createElement('div'); n.className = 'note'; n.textContent = contract.scan.note; r.append(n);
  }
  check(ev, 'Ghost the model', 'ghost', applyEvidence);
  const sheets = Object.assign(document.createElement('a'), {href: 'scan/sheets/', className: 'drawings', textContent: 'Scan vs model sheets ↗', target: '_blank'});
  ev.append(sheets);
  const set = Object.assign(document.createElement('a'), {href: 'drawings/set/', className: 'drawings', textContent: 'Drawing set: plans, elevations, sections ↗', target: '_blank'});
  ev.append(set);
  check(ev, 'Lot lines', 'lot', applyEvidence);

  const files = section('Save & share');
  const btn = (label, fn) => { const b = document.createElement('button'); b.className = 'wide'; b.textContent = label; b.onclick = fn; files.append(b); };
  btn('Save choices (.json)', saveChoices);
  const lab = document.createElement('label');
  lab.className = 'wide filepick';
  lab.innerHTML = 'Load choices <input type="file" accept="application/json">';
  lab.querySelector('input').onchange = e => loadChoices(e.target.files[0]);
  files.append(lab);
  btn('Save this view (.png)', savePNG);
  btn('Download this design (.glb)', saveGLB);
  const keys = document.createElement('button');
  keys.className = 'wide';
  keys.textContent = 'Keys and gestures (?)';
  keys.onclick = () => controls?.help.show();
  files.append(keys);
  if (stats) out.push(modelDetails());
  return out;
}

// ---------------------------------------------------------------- model details
// What the model on screen weighs, from site/stats.json (the build writes it), and the work log
// of the sessions that built it when model/worklog.yml exists. A hint over 15 MB or 1,000 draw
// calls, never a cap: nothing here decimates or splits a model.
let stats = null, detailsOpen = false;
const HEAVY_BYTES = 15e6, HEAVY_DRAW_CALLS = 1000;
const bytes = n => n >= 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1e3))} KB`;
const count = n => n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e4 ? `${Math.round(n / 1e3)}k` : n.toLocaleString('en-US');
const dollars = n => n >= 100 ? `$${Math.round(n).toLocaleString('en-US')}` : `$${n.toFixed(2)}`;
const modelName = id => { const m = /^claude-([a-z]+)-(\d+)-(\d+)/.exec(id); return m ? `${m[1][0].toUpperCase()}${m[1].slice(1)} ${m[2]}.${m[3]}` : id; };
function onScreen() {
  // The files the current settings load: the shell, each slot's GLB, and the scan layer when it's on.
  const rels = ['model/house.glb', ...Object.values(contract.slots).map(t => t.replace(/\{(\w+)\}/g, (_, k) => settings[k]))];
  if (display.scan && contract.scan) rels.push(contract.scan.url);
  return rels.map(r => stats.files[r]).filter(Boolean);
}
function refreshDetails() {
  const old = document.querySelector('fieldset.details');
  if (old && stats) old.replaceWith(modelDetails());
}
function modelDetails() {
  const fs = document.createElement('fieldset');
  fs.className = 'details';
  const d = document.createElement('details');
  d.open = detailsOpen;
  d.ontoggle = () => { detailsOpen = d.open; };
  const sum = (rows, k) => rows.reduce((n, r) => n + (r[k] || 0), 0);
  const now = onScreen(), all = Object.values(stats.files);
  const wire = rows => rows.every(r => r.br_bytes) ? `${bytes(sum(rows, 'br_bytes'))} brotli` : `${bytes(sum(rows, 'gz_bytes'))} gzipped`;
  const summary = document.createElement('summary');
  summary.innerHTML = `Model details <span>${bytes(sum(now, 'bytes'))}</span>`;
  d.append(summary);
  if (sum(now, 'bytes') > HEAVY_BYTES || sum(now, 'meshes') > HEAVY_DRAW_CALLS) {
    const h = document.createElement('p'); h.className = 'note heavy'; h.textContent = 'Large model: first load takes longer on a phone.'; d.append(h);
  }
  const facts = [
    ['On screen', `${bytes(sum(now, 'bytes'))}, ${wire(now)}`],
    ['Triangles', count(sum(now, 'triangles'))],
    ['Vertices', count(sum(now, 'vertices'))],
    ['Draw calls', count(sum(now, 'meshes'))],
    ['Materials', count(sum(now, 'materials'))],
    ['Textures', sum(now, 'images') ? `${sum(now, 'images')} (${bytes(sum(now, 'image_bytes'))})` : 'none'],
    ['Scan points', sum(now, 'scan_points') ? count(sum(now, 'scan_points')) : 'off'],
    ['Every option', `${all.length} files, ${bytes(sum(all, 'bytes'))} (${wire(all)})`],
  ];
  const dl = document.createElement('dl');
  for (const [k, v] of facts) {
    const div = document.createElement('div');
    div.innerHTML = `<dt>${k}</dt><dd>${v}</dd>`;
    dl.append(div);
  }
  d.append(dl);
  if (stats.worklog) d.append(workLog(stats.worklog));
  fs.append(d);
  return fs;
}
function workLog(log) {
  const sec = document.createElement('section');
  sec.className = 'worklog';
  sec.setAttribute('aria-label', 'Work log');
  const esc = s => String(s).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  const roles = s => Object.entries(s.roles).map(([r, v]) => `${r} ${[...new Set(v.models.map(modelName))].join(', ')}`).join('; ');
  const rows = log.sessions.map(s => `<tr><td>${esc(s.date)}</td><td>${esc(s.title)}<small>${esc(s.session)} · ${esc(roles(s))} · ${count(s.turns)} turns</small></td>` +
    `<td>${count(s.tokens)}</td><td>${dollars(s.cost)}${s.unpriced ? '+' : ''}</td></tr>`).join('');
  const t = log.total;
  sec.innerHTML = `<h3>Work log</h3><p class="note">Sessions that built this model, as far as they could be attributed. ` +
    `Cost is the API list-price equivalent (prices as of ${esc(log.prices_as_of)}), not a bill.</p>` +
    `<table><thead><tr><th>Date</th><th>Session</th><th>Tokens</th><th>Cost equiv.</th></tr></thead><tbody>${rows}</tbody>` +
    `<tfoot><tr><td colspan="2">Total, ${log.sessions.length} ${log.sessions.length === 1 ? 'session' : 'sessions'}</td>` +
    `<td>${count(t.tokens)}</td><td>${dollars(t.cost)}${t.unpriced ? '+' : ''}</td></tr></tfoot></table>`;
  return sec;
}

// ---------------------------------------------------------------- save and share
function download(blob, name) {
  const a = Object.assign(document.createElement('a'), {href: URL.createObjectURL(blob), download: name});
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
function saveChoices() {
  download(new Blob([JSON.stringify({choices: proposed(), display, view: views[selected].name}, null, 1)], {type: 'application/json'}), 'house-choices.json');
}
async function loadChoices(file) {
  if (!file) return;
  try {
    const d = JSON.parse(await file.text());
    if (touring) playTour(null);
    if (state === 'existing') await setState('proposed');
    Object.assign(settings, d.choices || {});
    Object.assign(display, d.display || {});
    fix(settings);
    buildPanel();
    await applySlots();
    const i = views.findIndex(v => v.name === d.view);
    if (i >= 0) showView(i);
    toast('Choices loaded');
  } catch { toast("That file isn't a choices file"); }
}
function savePNG() {
  renderer.render(scene, camera);   // capture in the same task as the render: no preserveDrawingBuffer needed
  renderer.domElement.toBlob(b => download(b, 'house-view.png'), 'image/png');
}
async function saveGLB() {
  // What's on screen: the shell plus the chosen slot files, with the chosen colors.
  // The exporter (86 KB) is fetched on the first save, not with the page: most visits never save a file.
  let GLTFExporter;
  try { ({GLTFExporter} = await import('./vendor/GLTFExporter.js')); } catch { return toast('Export failed'); }
  new GLTFExporter().parse(root, r => download(new Blob([r], {type: 'model/gltf-binary'}), 'house-design.glb'), () => toast('Export failed'), {binary: true});
}
function note(f) {
  const div = document.createElement('div');
  div.className = 'note';
  const o = f.options[settings[f.id]];
  const spec = f.id === 'door' ? contract.door_specs[settings.door] : null;
  if (spec) {
    div.innerHTML = `<b>${o.maker} ${o.model}</b><br>Unit ${spec.unit}` +
      (spec.rough_opening ? ` · rough opening ${spec.rough_opening}` : '') +
      ` · jamb ${spec.jamb}` + (spec.glass ? `<br>${spec.glass}` : '') +
      (o.note ? `<br>${o.note}` : '') + `<br><a href="${o.url}" target="_blank" rel="noopener">Spec sheet ↗</a>`;
  } else div.textContent = o.note || '';
  return div;
}
async function set(id, value) {
  settings[id] = value;
  if (touring) touring.settings[id] = value;   // your pick outlives the tour
  fix(settings);
  buildPanel();
  applyColors();
  syncURL();
  await applySlots();
}
$('panel-toggle').onclick = () => {
  const open = document.body.classList.toggle('panel-open');
  $('panel-toggle').setAttribute('aria-expanded', open);
};

// ---------------------------------------------------------------- views and links
function showView(i, animate = true) {
  refs?.leave();   // a view is somewhere else: the photo comes off before the camera moves
  selected = (i + views.length) % views.length;
  $('view').value = selected;
  const v = views[selected];
  clip = v.section ?? null;
  applyClip();
  controls.flyTo(v.eye, v.target, {instant: !animate});   // leaves Walk first
  controls.fov.apply();                                     // each view's own angle, wider inside on a phone
  if (document.body.classList.contains('ready')) syncURL();   // the view a page opens on isn't news: a plain link stays plain
}
// Plan cuts: a view with `section` clips everything above that height and shows the cut
// walls from inside (double-sided), so it reads as a floor plan from above.
let clip = null;
const clipPlane = new THREE.Plane(new THREE.Vector3(0, -1, 0), 0);
function applyClip() {
  if (clip != null) clipPlane.constant = clip;
  renderer.clippingPlanes = clip != null ? [clipPlane] : [];
  root.traverse(o => { if (o.isMesh) { o.material.side = clip != null ? THREE.DoubleSide : THREE.FrontSide; } });
}
$('prev-view').onclick = () => showView(selected - 1);
$('next-view').onclick = () => showView(selected + 1);
$('view').onchange = e => showView(Number(e.target.value));

// `exact` keeps the camera in the link even where the view's name says it already: a comment's link.
function linkURL(exact = false) {
  const p = new URLSearchParams();
  const s = proposed();
  for (const f of fields.values()) {
    const v = s[f.id];
    if (v !== (f.default ?? optionKeys(f)[0])) p.set(f.id, f.kind === 'toggle' ? Number(v) : v);
  }
  if (state === 'existing') p.set('state', 'existing');
  for (const [k, v] of Object.entries(display)) if (v !== DISPLAY_DEFAULTS[k]) p.set(k, typeof v === 'boolean' ? Number(v) : v);
  p.set('view', views[selected].name.toLowerCase().replace(/\W+/g, '-'));
  const {cam, ...rest} = camLink.params(), photo = refs?.standing();   // where you are; the view angle, and on foot or not
  if (photo) p.set('photo', photo.id);                                 // a reference photo is its own camera and lens
  else for (const [k, v] of Object.entries(rest)) if (v != null) p.set(k, v);
  if (exact || !photo && !atView()) p.set('cam', cam);
  return location.pathname + '?' + String(p).replaceAll('%2C', ',');
}
// Standing where the chosen view stands, or on the way there: its name says it, and the link stays short.
// The orbit lifts an eye that is lower than what it looks at, so this compares with where the view lands.
function atView() {
  if (controls.walk.on) return false;
  if (controls.moving()) return true;
  const target = new THREE.Vector3(...views[selected].target), eye = new THREE.Vector3(...views[selected].eye).sub(target), at = new THREE.Spherical().setFromVector3(eye);
  at.phi = Math.min(at.phi, orbit.maxPolarAngle);
  return camera.position.distanceTo(eye.setFromSpherical(at).add(target)) < 0.02 && orbit.target.distanceTo(target) < 0.02;
}
// The other way: a link's settings, light and state (at start, and for a comment's "Go there").
function readQuery(q) {
  settings = defaults();
  for (const f of fields.values()) if (q.has(f.id)) settings[f.id] = f.kind === 'range' ? Number(q.get(f.id)) : q.get(f.id);
  fix(settings);
  Object.assign(display, DISPLAY_DEFAULTS);
  for (const k of Object.keys(display)) if (q.has(k)) display[k] = typeof display[k] === 'boolean' ? q.get(k) === '1' : typeof display[k] === 'number' ? Number(q.get(k)) : q.get(k);
  if (!LIGHTS[display.light]) display.light = 'day';
  state = 'proposed'; proposedSettings = null;
  if (q.get('state') === 'existing') { proposedSettings = {...settings}; settings = fix({...settings, ...contract.existing}); state = 'existing'; }
  document.body.dataset.state = state;
}
// The named view, then the link's own place if it has one: looking around, or on foot.
function viewFromQuery(q) {
  const vi = views.findIndex(v => v.name.toLowerCase().replace(/\W+/g, '-') === q.get('view'));
  showView(vi < 0 ? 0 : vi, false);
  if (camLink.open(q)?.floor != null) { clip = null; applyClip(); }   // on foot, a plan cut would take the ceiling away
}
// Safari throws after 100 address writes in 10 seconds, and a slider asks 60 times a second: the first at
// once, then one each 400 ms at most, each saying what the page shows when it is written.
function syncURL() { (syncURL.write ??= linkWriter())(linkURL); }
$('share').onclick = async () => {
  const url = location.origin + linkURL();
  try { if (navigator.share) await navigator.share({url}); else { await navigator.clipboard.writeText(url); toast('Link copied'); } } catch {}
};
function toast(s) {
  $('toast').textContent = s;
  $('toast').classList.add('on');
  clearTimeout(toast.t);
  toast.t = setTimeout(() => $('toast').classList.remove('on'), 2500);
}

// ---------------------------------------------------------------- moving around
// Keys, Walk, the joystick, double-tap to go there, the view angle and the zoom guard are the
// shared controls in viewer-controls/ (the same on every site; press ? for the list). This file
// only tells them what's solid, what the views are and what the site's own hooks do.
const canvas = renderer.domElement, raycaster = new THREE.Raycaster();
let lastTime = 0;
const solid = h => {
  const m = [].concat(h.object.material)[0];
  return h.object.isMesh && h.object.visible && !(m?.transparent && m.opacity < 0.9)   // glass doesn't stop a tap
    && (clip == null || h.point.y <= clip);                                              // nor does what a plan cut removed
};
function pick(cx, cy) {
  const b = canvas.getBoundingClientRect();
  raycaster.setFromCamera(new THREE.Vector2((cx - b.left) / b.width * 2 - 1, -(cy - b.top) / b.height * 2 + 1), camera);
  return raycaster.intersectObject(root, true).find(solid) || null;
}
controls = mountControls({
  THREE, camera, orbit, canvas,
  walkMeshes: () => root,
  solidHit: h => clip == null || h.point.y <= clip,
  pick,
  views: {count: () => views.length, show: i => showView(i)},
  hooks: {
    // standing in a reference photo, the angle is the one that sizes the model to the photo
    baseFov: () => refs?.standing() ? {fov: refs.fov(), fitted: true} : {fov: views[selected]?.fov, inside: views[selected]?.inside},
    blocked: () => noting || !!touring || plans.isOpen,   // commenting, touring or the 2D diagrams: keys and taps belong to them
    reset: () => showView(selected),
    // Walk from the opening view starts at the entrance (the contract says where, and on which floor)
    startAt: () => (opening && camera.position.distanceTo(opening) < 0.05 ? contract.entrance : null),
    nextState: () => setState(state === 'existing' ? 'proposed' : 'existing'),
    // This example's sun clock is solar hour and month: a day is coarser than its month slider,
    // so , and . step a month here. A site with a real date steps days.
    stepTime: ({days, minutes}) => {
      if (days) display.month = ((display.month - 1 + Math.sign(days) + 12) % 12) + 1;
      if (minutes) display.hour = Math.min(20, Math.max(6, display.hour + minutes / 60));
      if (display.light !== 'day') display.light = 'day';
      applyLight(); buildPanel(); syncURL();
    },
    fullscreen: () => document.body.classList.toggle('full'),   // hide the panels: the picture alone
    escape: () => { document.body.classList.remove('full', 'panel-open'); if (refs?.selected()) { refs.leave(); refs.select(null); } },
    onWalk: on => { if (on) refs?.leave(); document.body.classList.toggle('walking', on); $('walk').textContent = on ? 'Finish' : 'Walk'; },
    onChange: () => { if (views.length) syncURL(); },   // a new view angle: in the address at once, before the camera next comes to rest
  },
});
camLink = cameraLink({camera, orbit, controls, onRest: syncURL});
fit();
$('walk').onclick = () => controls.walk.toggle();
// Commenting: a tap drops a pin. The shared controls stand aside while noting (hooks.blocked).
// Otherwise a tap (not a drag) on a reference photo's pin opens that photo's card.
{
  let press = null;
  canvas.addEventListener('pointerdown', e => { press = e.isPrimary && (!noting || tool === 'point') ? {x: e.clientX, y: e.clientY} : null; });
  canvas.addEventListener('pointerup', e => {
    const moved = press ? Math.hypot(e.clientX - press.x, e.clientY - press.y) : Infinity;
    if (noting) { if (moved <= 10) addPin(e.clientX, e.clientY); }
    else if (moved <= 6) refs?.tap(e.clientX, e.clientY);
    press = null;
  });
}

// ---------------------------------------------------------------- reference photos (photos/, docs/photos.md)
// Photos with a solved camera, from model/refs/*.yaml by way of tools/refs.py (the contract's
// `photos`). Standing in one shows the house as it was photographed (`era` is a design state
// here: existing), with nothing else in the way and the picture centred where the viewer
// centres it: left of the design panel on a desktop, lifted clear of the photo's card on a phone.
async function matchEra(p) {
  if (p.era === 'existing' || p.era === 'proposed') await setState(p.era);
}
function mountRefs() {
  if (!contract.photos?.length) return;   // no reference photos built: no section, no pins
  refs = mountPhotos({
    THREE, scene, camera, orbit, controls, canvas,
    photos: contract.photos, eras: {existing: 'Existing', proposed: 'Proposed'}, pins: display.pins,
    area: () => {
      if (innerWidth > 720) return {w: innerWidth - 344, h: innerHeight, cx: (innerWidth - 344) / 2};
      const b = photoBand();
      return {w: innerWidth, h: innerHeight, cx: innerWidth / 2, cy: innerHeight / 2 - photoLift(), maxH: Math.max(120, b.bottom - b.top)};
    },
    matchEra,
    beforeStand() { if (touring) playTour(null); clip = null; applyClip(); document.body.classList.remove('panel-open'); },
    onChange() { fit(); if (views.length) syncURL(); },
    onPins(on) { display.pins = on; syncURL(); },
    blocked: () => noting || !!touring,
  });
}

// ---------------------------------------------------------------- mini map (minimap/, docs/minimap.md)
// The map says where in plan (the model's x and y, meters) and, for a room, the floor's height.
// map-walk/ does the rest: finds the ground where the map doesn't know it, starts Walk there, and
// tells the map where the camera is.
let map = null, toWalk = null;
function mountMap() {
  const data = contract.minimap;
  if (!data) return;
  toWalk = mapWalk({
    THREE, camera, controls, data, root: () => root, say: toast,
    before() { if (touring) playTour(null); clip = null; applyClip(); document.body.classList.remove('panel-open'); },   // a plan cut would hide the room you land in
  });
  map = mountMinimap({data, storageKey: `minimap-${contract.name}`, pose: toWalk.pose, go: toWalk.go, say: toast, follow: true});
}

// ---------------------------------------------------------------- 2D diagrams (diagrams/, docs/diagrams.md)
// Plans, sections and wall views from site/data/diagram.json, over the viewer. On foot it opens on the
// room you stand in. The scene is Y-up meters; the diagrams are the model's own frame in inches.
const plans = diagramsPanel({
  url: 'data/diagram.json', page: 'diagrams/',
  where() { const {x, y, z} = camera.position, k = 1 / 0.0254; return {at: controls.walk.on ? [x * k, -z * k, (y - 1.6) * k] : undefined, era: state}; },
});
$('plans').onclick = e => { if (e.metaKey || e.ctrlKey || e.shiftKey) return; e.preventDefault(); if (touring) playTour(null); plans.open(); };

// ---------------------------------------------------------------- comment
// What a comment panel needs from this viewer, as the options mountComments() takes in the shared one
// (github.com/kylefritz/feedback-skill). The panel after this is an older copy of that. To swap it in,
// delete from "The panel" down to commentsOn(), and where commentsOn() was called:
//   notes = mountComments({...forComments, page: contract.name, button: $('comment')});
// Then notes.isMarking() answers where this file asks `noting`, and notes.tick() replaces placePins().
const pinAt = new THREE.Vector3();
const forComments = {
  target: canvas,
  pick(x, y) { const h = pick(x, y); return h && {x: h.point.x, y: h.point.y, z: h.point.z, ...pieceOf(h.object)}; },   // the scene's meters
  project(p) {   // where a pin is on the screen now, or null when it's out of the picture
    pinAt.set(p.x, p.y, p.z).project(camera);
    if (pinAt.z > 1 || Math.abs(pinAt.x) > 1.1 || Math.abs(pinAt.y) > 1.1) return null;
    const b = canvas.getBoundingClientRect();
    return [b.left + (pinAt.x + 1) / 2 * b.width, b.top + (1 - pinAt.y) / 2 * b.height];
  },
  // This frame, with a reference photo laid over the model drawn in: it's part of what the note is about.
  // Rendered and read in the same task, so the frame is still there without preserveDrawingBuffer.
  frame() {
    renderer.render(scene, camera);
    const ph = refs?.opacity() ? refs.over.querySelector('img') : null;
    if (!ph?.complete || !ph.naturalWidth) return canvas;
    const out = Object.assign(document.createElement('canvas'), {width: canvas.width, height: canvas.height}), g = out.getContext('2d');
    const c = canvas.getBoundingClientRect(), b = ph.getBoundingClientRect(), s = out.width / c.width;
    g.drawImage(canvas, 0, 0);
    g.globalAlpha = refs.opacity();
    g.drawImage(ph, (b.left - c.left) * s, (b.top - c.top) * s, b.width * s, b.height * s);
    return out;
  },
  view: () => linkURL(true).split('?')[1],                              // the design, the light and the camera
  goTo: v => goThere(v.includes('=') ? `?${v}` : `?cam=${v}`),          // an older note's is the camera alone
  link: () => location.origin + linkURL(true),
  hold(on) { orbit.enabled = !on && !controls.walk.on && !touring; },   // the view holds still under ink
};
// What a pin hit. Pieces can carry glTF extras kp_id / kp_label (GLTFLoader puts them in
// userData); without them it's the node's name, which here is the material's (paint.trim), and its slot.
function pieceOf(o) {
  let id = null, label = null, name = null, slot = null;
  for (; o; o = o.parent) { id ??= o.userData.kp_id; label ??= o.userData.kp_label; name ??= o.userData.name; slot ??= o.userData.slot; }
  return {id: id || name || null, label: label || (name ? (slot && slot !== 'shell' ? `${name} (${slot})` : name) : null)};
}
async function goThere(link) {
  const q = new URL(link, location.href).searchParams;
  if (touring) playTour(null);
  refs?.leave();
  readQuery(q);
  refs?.setPins(display.pins);
  buildPanel();
  await applySlots();
  viewFromQuery(q);
  await photoFromQuery(q);
}
// A link to a reference photo opens standing in it, the photo over the model.
async function photoFromQuery(q) {
  const p = q.has('photo') ? refs?.byId(q.get('photo')) : null;
  if (p) await refs.stand(p, {instant: true});
}

// The panel. Tap things to drop numbered pins (each keeps its 3D point and what it hit), or draw with the
// pen, then write a note. Send posts it with a picture of the view to worker/index.js (D1);
// tools/comments.py (make comments) is how an agent reads and answers them. Pen strokes are
// drawn on the screen, not in 3D, so the view holds still while there is drawing on it.
// The button only shows where /api/comments answers: GitHub Pages and `make serve` have no API.
let noting = false, tool = 'point', pins = [], strokes = [], undo = [], inkStroke = null;
const ink = $('ink'), inkCtx = ink.getContext('2d'), INK = '#c4561a';
// The ink is sized and drawn from its own on-screen box, never innerWidth/innerHeight. On a phone
// the fixed box and innerHeight differ while the address bar shows or hides, and strokes sized
// from innerHeight were stretched onto the taller box: they landed below the finger.
let inkBox = {left: 0, top: 0, width: innerWidth, height: innerHeight};
function sizeInk() {
  const b = ink.getBoundingClientRect(), r = Math.min(devicePixelRatio, 2);
  inkBox = b.width && b.height ? b : {left: 0, top: 0, width: innerWidth, height: innerHeight};
  ink.width = Math.round(inkBox.width * r); ink.height = Math.round(inkBox.height * r);
  drawInk();
}
addEventListener('resize', sizeInk);
window.visualViewport?.addEventListener('resize', () => { if (noting) sizeInk(); });
function drawInk() {
  const r = ink.width / inkBox.width;
  inkCtx.setTransform(1, 0, 0, 1, 0, 0);
  inkCtx.clearRect(0, 0, ink.width, ink.height);
  inkCtx.setTransform(r, 0, 0, r, -inkBox.left * r, -inkBox.top * r);   // strokes are in client pixels
  Object.assign(inkCtx, {lineCap: 'round', lineJoin: 'round', lineWidth: 4, strokeStyle: INK});
  for (const st of strokes) {
    inkCtx.beginPath();
    st.forEach(([x, y], i) => i ? inkCtx.lineTo(x, y) : inkCtx.moveTo(x, y));
    if (st.length === 1) inkCtx.lineTo(st[0][0] + 0.1, st[0][1]);   // a dot
    inkCtx.stroke();
  }
}
function hint() {
  $('note-hint').textContent = tool === 'pen' ? 'Draw on the view. It holds still while there is drawing on it; Undo to free it.'
    : strokes.length ? 'Tap things to number them. The view holds still while there is drawing on it.'
    : 'Tap things to number them. Drag to move around; pins stay put.';
  forComments.hold(noting && (tool === 'pen' || strokes.length > 0));
  document.body.classList.toggle('inking', noting && tool === 'pen');
  for (const b of document.querySelectorAll('#note-tool button')) b.setAttribute('aria-pressed', b.dataset.tool === tool);
  $('note-undo').disabled = !undo.length;
}
function setTool(t) { tool = t; hint(); }
function addPin(x, y) {
  const hit = forComments.pick(x, y);
  if (!hit) { if (display.ghost) toast('Turn off “Ghost the model” to point at things'); return; }
  const el = document.createElement('div');
  el.className = 'pin';
  el.textContent = pins.length + 1;
  $('pins').append(el);
  pins.push({...hit, el});
  undo.push('pin');
  if (hit.label) toast(`${pins.length}: ${hit.label}`);
  hint();
}
function placePins() {
  for (const p of pins) {
    const at = forComments.project(p);
    p.el.hidden = !at;
    if (at) { p.el.style.left = at[0] + 'px'; p.el.style.top = at[1] + 'px'; }
  }
}
function clearNote() { for (const p of pins) p.el.remove(); pins = []; strokes = []; undo = []; drawInk(); }
function noteMode(on) {
  noting = on;
  document.body.classList.toggle('noting', on);
  $('note').hidden = !on;
  if (on) {
    controls.walk.stop();
    if (touring) playTour(null);
    document.body.classList.remove('panel-open');
    sizeInk(); setTool('point'); loadNotes();
  } else { clearNote(); orbit.enabled = true; document.body.classList.remove('inking'); }
}
$('comment').onclick = () => noteMode(true);
$('note-cancel').onclick = () => noteMode(false);
for (const b of document.querySelectorAll('#note-tool button')) b.onclick = () => setTool(b.dataset.tool);
$('note-undo').onclick = () => { const last = undo.pop(); if (last === 'pin') pins.pop().el.remove(); else if (last === 'stroke') { strokes.pop(); drawInk(); } hint(); };
ink.addEventListener('pointerdown', e => {
  if (tool !== 'pen') return;
  const b = ink.getBoundingClientRect();
  if (Math.abs(b.height - inkBox.height) > 0.5 || Math.abs(b.top - inkBox.top) > 0.5) sizeInk();   // the address bar moved since
  ink.setPointerCapture(e.pointerId); inkStroke = [[e.clientX, e.clientY]]; strokes.push(inkStroke); undo.push('stroke'); drawInk(); hint(); });
ink.addEventListener('pointermove', e => { if (!inkStroke || !ink.hasPointerCapture(e.pointerId)) return; inkStroke.push([e.clientX, e.clientY]); drawInk(); });
ink.addEventListener('pointerup', () => { inkStroke = null; });
ink.addEventListener('pointercancel', () => { inkStroke = null; });
addEventListener('keydown', e => { if (e.key === 'Escape' && noting) noteMode(false); });
const camKey = () => [...camera.position.toArray(), ...orbit.target.toArray()].map(v => v.toFixed(3)).join(',');
// The picture: this frame, the pen on top, the pins as numbered dots, at most 1600 px wide.
function snapshot() {
  const src = forComments.frame(), k = Math.min(1, 1600 / src.width), w = Math.round(src.width * k), h = Math.round(src.height * k);
  const out = Object.assign(document.createElement('canvas'), {width: w, height: h}), g = out.getContext('2d');
  g.drawImage(src, 0, 0, w, h);
  sizeInk();
  const c = canvas.getBoundingClientRect(), s = w / c.width;   // client px -> picture px, from the frame's own box
  g.drawImage(ink, (inkBox.left - c.left) * s, (inkBox.top - c.top) * s, inkBox.width * s, inkBox.height * s);
  placePins();
  for (const p of pins) {
    if (p.el.hidden) continue;
    const x = (parseFloat(p.el.style.left) - c.left) * s, y = (parseFloat(p.el.style.top) - c.top) * s, r = 13 * s;
    g.fillStyle = '#fff'; g.beginPath(); g.arc(x, y, r + 2 * s, 0, 7); g.fill();
    g.fillStyle = INK; g.beginPath(); g.arc(x, y, r, 0, 7); g.fill();
    Object.assign(g, {fillStyle: '#fff', font: `600 ${13 * s}px system-ui, sans-serif`, textAlign: 'center', textBaseline: 'middle'});
    g.fillText(p.el.textContent, x, y + 0.5);
  }
  return out.toDataURL('image/jpeg', 0.82);
}
try { $('note-author').value = localStorage.getItem('note-author') || ''; } catch {}
$('note-send').onclick = async () => {
  const body = $('note-body').value.trim();
  if (!body && !pins.length && !strokes.length) { toast('Write a note, tap something, or draw first'); return; }
  const author = $('note-author').value.trim();
  try { localStorage.setItem('note-author', author); } catch {}
  const c = {model: contract.name, author, body, link: forComments.link(), show: state, cam: camKey(),
    pins: pins.map(({x, y, z, id, label}) => ({x, y, z, id, label})), strokes: strokes.length,
    image: snapshot(), website: $('note-website').value};
  $('note-send').disabled = true;
  try {
    const r = await fetch('api/comments', {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify(c)});
    if (!r.ok) throw Error((await r.json().catch(() => ({}))).error || r.status);
    // Keep the tool they were using: back in Point, a drag orbits instead of drawing the next circle.
    $('note-body').value = ''; clearNote(); hint(); toast('Sent. Thanks!'); loadNotes(true);
  } catch (e) { console.error(e); toast('That didn’t send. Try again in a moment.'); }
  finally { $('note-send').disabled = false; }
};
// Earlier notes for this model, with the replies; "Go there" restores the design, light and camera.
const esc = s => String(s ?? '').replace(/[&<>"]/g, ch => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'})[ch]);
const fetchNotes = () => fetch(`api/comments?model=${encodeURIComponent(contract.name)}`, {cache: 'no-store'}).then(r => { if (!r.ok) throw Error(r.status); return r.json(); });
async function loadNotes(openList) {
  const list = $('note-list'), ol = list.querySelector('ol');
  try {
    const {comments} = await fetchNotes();
    list.querySelector('summary').textContent = `Earlier notes (${comments.length})`;
    if (openList) list.open = true;
    ol.innerHTML = comments.map(c => `<li><div class="meta">${esc(c.author || 'Someone')} · ${new Date(c.created).toLocaleDateString(undefined, {month: 'short', day: 'numeric'})}` +
      `${c.status === 'open' ? ' · open' : ` · <span class="${c.status === 'done' ? 'done' : ''}">${esc(c.status)}</span>`}</div>${esc(c.body) || '<i>(drawing only)</i>'}` +
      `${c.pins.length ? `<div class="meta">${c.pins.map(p => `${p.n}: ${esc(p.label || 'a spot')}`).join(' · ')}</div>` : ''}` +
      `${c.reply ? `<div class="reply">${esc(c.reply)}</div>` : ''}` +
      `<div class="acts"><button data-link="${esc(c.link)}">Go there</button>${c.has_image ? `<a href="api/comments/${esc(c.id)}.jpg" target="_blank" rel="noopener">Picture</a>` : ''}</div></li>`).join('')
      || '<li class="meta">No notes yet.</li>';
    for (const b of ol.querySelectorAll('[data-link]')) b.onclick = () => goThere(b.dataset.link);
  } catch (e) { console.error(e); list.querySelector('summary').textContent = 'Earlier notes (couldn’t load)'; }
}
function commentsOn() { fetchNotes().then(d => { if (Array.isArray(d.comments)) $('comment').hidden = false; }).catch(() => {}); }

// ---------------------------------------------------------------- tours
// A tour is keyframes: camera eye and target at a time, and optionally settings to apply
// (a slider eases between keys; anything else switches at its key). Catmull-Rom through
// the keys makes the path smooth; the picture depends only on t, so a recording can
// step through it frame by frame (tools/record_tour.py).
let touring = null;
function catmull(p0, p1, p2, p3, u) {
  const u2 = u * u, u3 = u2 * u;
  return p1.map((_, i) => 0.5 * (2 * p1[i] + (-p0[i] + p2[i]) * u + (2 * p0[i] - 5 * p1[i] + 4 * p2[i] - p3[i]) * u2 + (-p0[i] + 3 * p1[i] - 3 * p2[i] + p3[i]) * u3));
}
function tourPose(tour, t) {
  const k = tour.keys, n = k.length;
  let i = 0;
  while (i < n - 2 && t > k[i + 1].at) i++;
  const span = k[i + 1].at - k[i].at, u = Math.min(1, Math.max(0, (t - k[i].at) / span));
  const e = u * u * (3 - 2 * u) * 0.35 + u * 0.65;   // a touch of ease at each key
  const at = j => k[Math.max(0, Math.min(n - 1, j))];
  return {eye: catmull(at(i - 1).eye, at(i).eye, at(i + 1).eye, at(i + 2).eye, e),
          target: catmull(at(i - 1).target, at(i).target, at(i + 1).target, at(i + 2).target, e)};
}
function tourSettings(tour, t) {
  const out = {};
  for (const id of new Set(tour.keys.flatMap(k => Object.keys(k.set || {})))) {
    const with_ = tour.keys.filter(k => k.set && id in k.set);
    const before = with_.filter(k => k.at <= t).pop(), after = with_.find(k => k.at > t);
    if (!before) continue;
    const f = fields.get(id);
    if (f?.kind === 'range' && after) {
      const u = Math.min(1, (t - before.at) / (after.at - before.at)), s = u * u * (3 - 2 * u);
      out[id] = before.set[id] + (after.set[id] - before.set[id]) * s;
    } else out[id] = before.set[id];
  }
  return out;
}
async function tourFrame(tour, t, live = false) {
  const want = tourSettings(tour, t);
  let swap = false;
  for (const [id, raw] of Object.entries(want)) {
    // Compare in the type fix() keeps, or a number in the YAML never matches and rebuilds the panel every frame.
    const {kind} = fields.get(id), v = kind === 'range' ? raw : kind === 'toggle' ? raw === true || raw === '1' || raw === 'true' : String(raw);
    if (settings[id] === v) continue;
    settings[id] = v;
    if (kind !== 'range') swap = true;
  }
  if (swap) { fix(settings); await applySlots(); buildPanel(); } else { applyRanges(); }
  if (live && touring?.tour !== tour) return;   // stopped while a model was loading: don't move the camera after Stop
  const pose = tourPose(tour, t);
  camera.position.set(...pose.eye);
  orbit.target.set(...pose.target);
  camera.lookAt(orbit.target);
}
function playTour(tour) {
  controls.walk.stop();
  if (tour) refs?.leave();
  if (tour && state === 'existing') setState('proposed');
  const was = touring;
  // A tour sets options and flies through what a plan view cuts away; both come back when it stops.
  touring = tour ? {tour, start: performance.now(), busy: false, settings: was?.settings ?? {...settings}, clip: was ? was.clip : clip} : null;
  if (tour) { clip = null; applyClip(); }
  else if (was) { settings = fix(was.settings); clip = was.clip; buildPanel(); applyColors(); applySlots(); }
  $('tour').textContent = touring ? 'Stop' : 'Tour';
  orbit.enabled = !touring;
  refs?.hide(!!touring);   // no photo pins in a tour
}
$('tour').onclick = () => playTour(touring ? null : contract.tours[Number($('tour-pick').value) || 0]);

renderer.setAnimationLoop(time => {
  if (plans.isOpen) return;   // the diagrams cover the whole view
  if (touring) {
    const t = (performance.now() - touring.start) / 1000, end = touring.tour.keys.at(-1).at;
    if (!touring.busy) { touring.busy = true; tourFrame(touring.tour, Math.min(t, end), true).then(() => { if (touring) touring.busy = false; }); }
    if (t > end + 0.5) playTour(null);
    compass?.tick();
    map?.tick();
    renderer.render(scene, camera);
    return;
  }
  const dt = Math.min(0.05, (time - lastTime) / 1000);
  lastTime = time;
  controls.update(dt);   // walk, keys, flights between views, and orbit
  camLink.tick();
  compass?.tick();
  map?.tick();
  refs?.tick();
  renderer.render(scene, camera);
  if (noting) placePins();
});

// ---------------------------------------------------------------- start
(async () => {
  contract = await (await fetch('controls.json')).json();
  stats = await fetch('stats.json').then(r => r.ok ? r.json() : null).catch(() => null);   // optional: no file, no details
  for (const s of contract.sections) for (const f of s.fields) fields.set(f.id, f);
  views = contract.views;
  for (const [i, v] of views.entries()) $('view').add(new Option(v.name, i));
  const q = new URLSearchParams(location.search);
  readQuery(q);
  compass = mountCompass({camera, bearing: contract.site.y_bearing, el: $('compass')});
  buildLamps();
  buildLot();
  mountRefs();
  buildPanel();
  const shell = (await load('model/house.glb')).clone(true);
  shell.userData.slot = 'shell';
  shell.traverse(o => { if (o.isMesh) o.castShadow = o.receiveShadow = true; });
  root.add(shell);
  await applySlots();
  showView(0, false);
  opening = camera.position.clone();   // where the view lands, not its numbers: the orbit lifts a low eye
  viewFromQuery(q);
  mountMap();
  await photoFromQuery(q);
  commentsOn();   // shows the Comment button only where /api/comments answers (not on GitHub Pages)
  for (const [i, t] of (contract.tours || []).entries()) $('tour-pick').add(new Option(t.name, i));
  window.viewer = {THREE, scene, camera, renderer, sun, root, orbit, settings: () => settings, set, setState, state: () => state, display, applyLight, slots: () => Object.fromEntries([...slots].map(([k, v]) => [k, v.url])), controls, map, compass, plans, refs, link: camLink, forComments, groundAt: (x, y) => toWalk?.groundAt(x, y), contract, walkPace: () => controls.walk.pace(), touch: () => controls.touch(), moving: () => controls.moving() || !!touring,   // for tests and the console
    tours: contract.tours,
    // one deterministic frame of a tour, as a JPEG data URL: what tools/record_tour.py captures
    async tourFrame(i, t) { renderer.setAnimationLoop(null); refs?.hide(true); await tourFrame(contract.tours[i], t); renderer.render(scene, camera); return renderer.domElement.toDataURL('image/jpeg', 0.92); }};
  if (q.has('tour')) playTour(contract.tours.find(t => t.name.toLowerCase().replace(/\W+/g, '-') === q.get('tour')) || contract.tours[0]);
  $('loading').remove();
  document.body.classList.add('ready');
})();
