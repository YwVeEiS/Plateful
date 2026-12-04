// Reads a 3MF off the main thread (lib/threemf.js read3mf); the geometry buffers are handed over, not copied.
import { read3mf } from './threemf.js';

self.onmessage = (e) => {
  try {
    const data = read3mf(e.data.buf, e.data.opts);
    const transfer = [];
    for (const m of data.meshes.values()) {
      if (!m) continue;
      transfer.push(m.pos.buffer, m.nor.buffer);
      if (m.paint) transfer.push(m.paint.color.buffer, m.paint.supports.buffer, m.paint.seam.buffer);
    }
    self.postMessage({ data }, transfer);
  } catch (err) {
    self.postMessage({ error: String(err?.message || err) });
  }
};
