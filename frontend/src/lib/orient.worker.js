// Finds the best orientation of each object off the main thread (lib/detect.js orientAll), so big meshes
// don't freeze the page.
import { orientAll } from './detect.js';

self.onmessage = (e) => {
  try {
    self.postMessage({ result: orientAll(e.data.list, e.data.opts) });
  } catch (err) {
    self.postMessage({ error: String(err?.message || err) });
  }
};
