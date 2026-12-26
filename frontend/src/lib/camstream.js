// Live camera of a printer: reads the relay's MJPEG stream with fetch (instead of an <img> on the stream) so the
// page sees every frame: it can show each frame at once (no frame lag of the browser's multipart decoder), notice a
// stream that silently stopped and reconnect with a growing pause. Shared by the web app and the Mac and Android app.
// The stream is asked for with raw=1 (application/octet-stream, same bytes): WebKit (Safari, the Mac app) fails a
// fetch whose answer is multipart/x-mixed-replace with "Load failed".

export const FPS_FAST = 8; // Wi-Fi / LAN
export const FPS_SAVE = 3; // mobile data or "save data": fewer bytes and less battery
export const STALL_MS = 6000; // no frame for this long: the picture counts as stuck
export const RECONNECT_MS = 15000; // … and after this long the stream is opened again
export const STILL_TIMEOUT_MS = 15000; // a still image that takes longer counts as missing (the relay gives up at 10 s)

// Frame rate for this device: low on mobile data, slow networks or with "save data" on.
export function pickFps(nav = globalThis.navigator) {
  const c = nav?.connection;
  if (!c) return FPS_FAST;
  if (c.saveData || c.type === 'cellular' || ['slow-2g', '2g', '3g'].includes(c.effectiveType)) return FPS_SAVE;
  return FPS_FAST;
}

// Pause before the n-th reconnect in a row (n from 0): 1 s, 2 s, 4 s … up to 30 s.
export function backoff(n) {
  return Math.min(30000, 1000 * 2 ** Math.max(0, n));
}

const enc = new TextEncoder();
const CRLF2 = enc.encode('\r\n\r\n');

function indexOf(buf, pat, from = 0) {
  outer: for (let i = from; i <= buf.length - pat.length; i++) {
    for (let j = 0; j < pat.length; j++) if (buf[i + j] !== pat[j]) continue outer;
    return i;
  }
  return -1;
}

function join(chunks, len) {
  if (chunks.length === 1) return chunks[0];
  const out = new Uint8Array(len);
  let at = 0;
  for (const c of chunks) {
    out.set(c, at);
    at += c.length;
  }
  return out;
}

// Cuts the parts out of a multipart/x-mixed-replace body. Uses each part's Content-Length (the relay always sends
// it), so a frame is complete as soon as its last byte is there. Chunks are only joined once a frame is complete
// (one copy per frame). push(chunk) → list of Uint8Array frames.
export class MultipartReader {
  constructor(limit = 8_000_000) {
    this.chunks = [];
    this.len = 0;
    this.need = -1; // size of the current frame after its headers, -1: reading headers
    this.limit = limit;
  }

  take() {
    const buf = join(this.chunks, this.len);
    this.chunks = [buf];
    return buf;
  }

  rest(buf, from) {
    const r = buf.subarray(from);
    this.chunks = r.length ? [r] : [];
    this.len = r.length;
  }

  push(chunk) {
    this.chunks.push(chunk);
    this.len += chunk.length;
    const out = [];
    for (;;) {
      if (this.need < 0) {
        const buf = this.take();
        const end = indexOf(buf, CRLF2);
        if (end < 0) {
          if (buf.length > 4096) this.rest(buf, buf.length - 3); // no headers in sight
          break;
        }
        const m = /content-length:\s*(\d+)/i.exec(new TextDecoder().decode(buf.subarray(0, end)));
        this.rest(buf, end + 4);
        if (!m || Number(m[1]) > this.limit) continue; // boundary-only block or nonsense: next headers
        this.need = Number(m[1]);
      }
      if (this.len < this.need) break;
      const buf = this.take();
      out.push(buf.slice(0, this.need));
      this.rest(buf, this.need);
      this.need = -1;
    }
    return out;
  }
}

// Opens the stream and calls onFrame(Uint8Array) per frame until signal aborts or the stream ends (resolves) or
// fails (rejects). Only the newest frame matters: the caller shows it and drops older ones.
export async function readStream(url, { signal, onFrame, fetchFn = globalThis.fetch }) {
  const r = await fetchFn(url, { signal, cache: 'no-store', credentials: 'same-origin' });
  if (!r.ok || !r.body) throw new Error(`camera ${r.status}`);
  const reader = r.body.getReader();
  const parts = new MultipartReader();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    for (const f of parts.push(value)) onFrame(f);
  }
}
