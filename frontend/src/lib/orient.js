// Automatic orientation (Feature 7): lib/detect.js orientAll in a web worker (lib/orient.worker.js), on the
// spot where there are no workers. list: triangles per object (bed coordinates); returns a result per object.
import { orientAll } from './detect.js';

export function orient(list, opts = {}) {
  const budget = opts.budget ?? 1500;
  return new Promise((resolve, reject) => {
    let w;
    try {
      w = new Worker(new URL('./orient.worker.js', import.meta.url), { type: 'module' });
    } catch {
      resolve(orientAll(list, { ...opts, budget }));
      return;
    }
    // the worker stops itself after the budget; this only catches one that hangs
    const stop = setTimeout(() => {
      w.terminate();
      resolve(list.map(() => null));
    }, budget + 5000);
    const done = (fn) => {
      clearTimeout(stop);
      w.terminate();
      fn();
    };
    w.onmessage = (e) => done(() => (e.data.error ? reject(new Error(e.data.error)) : resolve(e.data.result)));
    w.onerror = (e) => {
      e.preventDefault?.();
      // could not start (e.g. no module workers): work on the spot (the buffers were copied, not handed over)
      done(() => resolve(orientAll(list, { ...opts, budget })));
    };
    w.postMessage({ list, opts: { ...opts, budget } });
  });
}
