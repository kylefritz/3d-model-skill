// worker.js: draws in a worker so a big model never freezes the page. The same file is both ends of it.
//
//   createDrawer(json) -> {draw(view, opts) -> Promise<Drawing|null>, drawNow(view, opts) -> Drawing, model, destroy()}
//     draw     only the newest request comes back with a Drawing; one that was overtaken comes back null
//     drawNow  at once, on this thread
// Where a module worker can't start (an old browser, a strict page, node) it draws on this thread instead,
// a turn later, and everything else is the same. `model` is a loadModel() of the same json.

import {loadModel} from './model.js';
import {drawView} from './project.js';

const inWorker = typeof WorkerGlobalScope !== 'undefined' && self instanceof WorkerGlobalScope;
if (inWorker) {
  let model = null;
  self.onmessage = ({data: {id, json, view, opts}}) => {
    try {
      if (json) { model = loadModel(json); self.postMessage({ready: true}); return; }
      self.postMessage({id, drawing: drawView(model, view, opts)});
    } catch (e) { self.postMessage({id, error: String(e?.message || e)}); }
  };
}

export function createDrawer(json, {worker = true} = {}) {
  const model = loadModel(json), drawNow = (view, opts) => drawView(model, view, opts);
  let w = null, busy = null, next = null, seq = 0, dead = false;
  const here = job => setTimeout(() => {   // on this thread, unless a newer request came in meanwhile
    if (dead || job !== busy) return;
    let d; try { d = drawNow(job.view, job.opts); } catch (e) { return done(job, null, e); }
    done(job, d);
  }, 0);
  const send = job => { busy = job; if (w) w.postMessage({id: job.id, view: job.view, opts: job.opts}); else here(job); };
  const done = (job, drawing, error) => {
    if (job !== busy) return;
    busy = null; const n = next; next = null;
    if (error) job.reject(error); else job.resolve(n ? null : drawing);
    if (n) send(n);
  };
  const giveUp = () => { if (!w) return; w.terminate(); w = null; if (busy) here(busy); };   // it never started, or it broke
  if (worker && typeof Worker !== 'undefined') {
    try {
      w = new Worker(new URL('./worker.js', import.meta.url), {type: 'module'});
      w.onerror = e => { e.preventDefault?.(); giveUp(); };
      w.onmessageerror = giveUp;
      w.onmessage = ({data}) => { if (data.ready) return; if (data.error) giveUp(); else if (busy && data.id === busy.id) done(busy, data.drawing); };
      w.postMessage({json});
    } catch { w = null; }
  }
  return {
    model, drawNow,
    draw(view, opts = {}) {
      return new Promise((resolve, reject) => {
        if (dead) return resolve(null);
        const job = {id: ++seq, view, opts, resolve, reject};
        if (!busy) return send(job);
        next?.resolve(null); next = job;
      });
    },
    destroy() { dead = true; w?.terminate(); w = null; busy?.resolve(null); next?.resolve(null); busy = next = null; },
  };
}
