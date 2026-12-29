// camera-link.js: the camera in the page's link. Where you are, which way you look, the view angle and
// whether you're on foot, written into the address and read back. Plain JS, no three.js of its own.
//
//   import {cameraLink} from './camera-link/camera-link.js';
//   const link = cameraLink({
//     camera, orbit, controls,       // controls: what mountControls() returned (viewer-controls/)
//     zUp: false,                    // the numbers' frame: false the scene's (Y up), true the model's (Z up)
//     key: 'cam',                    // what this site's links call the camera
//     onRest() { writeLink(); },     // the camera came to rest, or has been moving for a second: write the link again
//   });
//   link.params()                    // {cam, walk, lens, fov} for your link; null means leave that key out
//   link.open(query)                 // on load, after the opening view: go where the link says, on foot if it was
//   link.tick()                      // every frame: calls onRest
//
// Looking around:  cam=<eye x,y,z>,<target x,y,z>
// On foot:         cam=<eye x,y,z>,<heading>,<pitch>&walk=<height of the floor you stand on>
//                  The eye is as high as E raised it or Q lowered it, so a link comes back at that height.
// Metres to the centimetre; degrees to a tenth, the heading clockwise from the model's +Y (the scene's -Z).
// Older links open too: see read().

const REST = 400;   // ms: the camera has come to rest when it hasn't moved for this long
const EVERY = 1000; // ms: while it keeps moving, it's told this often (Safari takes 100 new addresses in 30 s)
const DEG = Math.PI / 180;
const round = (v, d = 2) => +v.toFixed(d);
const numbers = s => { const n = (s ?? '').split(',').map(v => v.trim() ? Number(v) : NaN); return n.every(Number.isFinite) ? n : []; };

export function cameraLink({camera, orbit, controls, key = 'cam', zUp = false, eye: EYE = 1.6, groundAt = null, onRest = null}) {
  const toLink = v => (zUp ? [v.x, -v.z, v.y] : [v.x, v.y, v.z]).map(n => round(n));
  const toScene = ([x, y, z]) => zUp ? [x, z, -y] : [x, y, z];
  const spot = (eye, target, floor) => {   // under 2 cm of lift is only the rounding of the two heights
    const lift = floor == null ? 0 : round(eye[1] - floor - EYE);
    return {eye, target, floor, lift: Math.abs(lift) < 0.02 ? 0 : lift};
  };
  const facing = ([x, y, z], heading, pitch, floor) => {   // a point 3 m ahead stands in for the direction
    const h = heading * DEG, p = pitch * DEG;
    return spot([x, y, z], [x + 3 * Math.sin(h) * Math.cos(p), y + 3 * Math.sin(p), z - 3 * Math.cos(h) * Math.cos(p)], floor);
  };
  const dir = camera.position.clone();

  function params() {
    const p = {lens: null, fov: null, ...controls.fov.params(), walk: null};
    if (!controls.walk.on) return {...p, [key]: [...toLink(camera.position), ...toLink(orbit.target)].join(',')};
    camera.getWorldDirection(dir);
    const heading = round(Math.atan2(dir.x, -dir.z) / DEG + 360, 1) % 360, pitch = round(Math.asin(Math.max(-1, Math.min(1, dir.y))) / DEG, 1);
    const {floorY, lift = 0} = controls.walk.probe(), {x, y, z} = camera.position, floor = floorY ?? y - EYE;
    const eye = {x, y: floorY == null ? y : floor + EYE + lift, z};   // where it comes to rest: on the stairs the eye trails the floor
    return {...p, walk: round(floor), [key]: [...toLink(eye), round(heading, 1), pitch].join(',')};
  }

  // Where a link stands: {eye, target, floor, lift} in the scene's coordinates, floor null when it isn't on
  // foot, lift how far E or Q took you from standing height. Null when the link doesn't say (a plain link,
  // or a `cam` that means something else here).
  // Also opened: six or five numbers to any precision, and `walk=X,Y[,floor[,heading[,pitch]]]` in the
  // model's frame, how some viewers wrote a place on foot. One without a floor needs groundAt(x, y).
  function read(q) {
    const walk = numbers(q.get('walk')), cam = numbers(q.get(key));
    if (walk.length > 1) {
      const [x, y, floor = groundAt?.(x, y), heading = 180, pitch = 0] = walk;
      if (floor != null) return facing([x, floor + EYE, -y], heading, pitch, floor);
    }
    if (cam.length !== 5 && cam.length !== 6) return null;
    const from = toScene(cam), floor = q.has('walk') ? (walk.length === 1 ? walk[0] : from[1] - EYE) : null;
    return cam.length === 5 ? facing(from, cam[3], cam[4], floor) : spot(from, toScene(cam.slice(3)), floor);
  }

  let told = null, seen = null, since = 0;   // the place onRest last heard of, the place last frame, and since when
  let from = null;                           // when it left `told`, or landed from a flight
  const place = () => JSON.stringify(params());

  // Go where a link stands, at once, with its view angle. A link that doesn't say moves nothing, so
  // a plain link stays on the view the page opened with and never starts on foot.
  function open(q) {
    controls.fov.read(q);
    const at = read(q);
    if (at) at.floor == null ? controls.flyTo(at.eye, at.target, {instant: true}) : controls.walk.start(at);
    // Where a plain link opens isn't news: it stays plain until you move. A link with a place or a view angle
    // in it is told once, since setting the opening view may have taken them out of the address.
    told = at || params().lens ? '' : told ?? place();
    return at;
  }
  function tick(now = performance.now()) {
    if (told == null) return;   // still loading
    const here = place();
    if (here !== seen) { seen = here; since = now; }
    // A flight: only where it lands counts, and that is always told, also where you were before. What the page
    // wrote as it took off, or left until it landed (a view's name, a step), isn't what was told here last.
    if (controls.moving()) { told = ''; since = from = now; return; }
    if (here === told) { from = now; return; }   // nothing new
    if (now - since < REST && now - (from ??= now) < EVERY) return;   // a drag can glide on for seconds: frames end it, not time
    told = here; from = now;
    onRest?.();
  }
  return {params, read, open, tick};
}

// Write the page's link without tripping Safari, which lets a page call history.replaceState 100 times
// in 10 seconds (Safari 27, measured; older ones counted over 30 seconds) and throws a SecurityError for
// every call after that. A slider calls its handler 60 times a second, so a site that writes the link on
// each one is over the limit in two seconds, and the error lands in whatever called it: the handler stops
// there, and Share or a comment's link in the next seconds throws too.
//
//   const writeLink = linkWriter();
//   writeLink('?' + query);          // as often as you like: the first one at once, then one each `every` ms
//   writeLink(() => '?' + query());  // or a function, asked when the link is written
//   writeLink.now();                 // write what is waiting, before reading location.href
//
// The newest link always lands. One each 400 ms is 25 in 10 seconds and 75 in 30, under either count, with
// room left for another writer on the same page (onRest's, the diagrams panel's).
export function linkWriter({every = 400, history: h = globalThis.history, clock = () => performance.now()} = {}) {
  let next = null, timer = null, last = -Infinity;
  function now() {
    clearTimeout(timer);
    timer = null;
    if (next == null) return true;
    const url = typeof next === 'function' ? next() : next;
    next = null;
    last = clock();
    try { h.replaceState(h.state, '', url); return true; } catch { return false; }   // over the limit anyway: the page carries on
  }
  function write(url) {
    next = url;
    if (timer != null) return;
    const wait = last + every - clock();
    if (wait <= 0) now(); else timer = setTimeout(now, wait);
  }
  write.now = now;
  return write;
}
