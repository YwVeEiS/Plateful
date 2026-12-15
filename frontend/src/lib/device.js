// Slicing on this device (backend/app/engine/device.py): if a slice is on "device", the web app fetches the
// prepared package from the server, lets the app's built-in backend slice it and uploads the result.
// The server then evaluates it like its own run (preview, layers, printing stay the same).
import { api } from './api.js';
import { deviceSlicer } from './nativeapp.js';
import { sliceWithReuse } from './devicereuse.js';

const running = new Set();

// Desktop app (Tauri): WKWebView & co. don't let an HTTPS page talk to http://127.0.0.1 (mixed content).
// There the app hands the package to its backend itself (apps/tauri/src-tauri/src/local.rs, device_slice).
function tauriInvoke() {
  return window.__TAURI__?.core?.invoke || window.__TAURI_INTERNALS__?.invoke || null;
}

function toBase64(blob) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).slice(String(r.result).indexOf(',') + 1));
    r.onerror = () => reject(r.error);
    r.readAsDataURL(blob);
  });
}

/** Read an app error (JSON text: {code, detail} or the backend's answer {detail: {code, detail}}). */
function appError(e) {
  try {
    const d = JSON.parse(String(e));
    const x = d?.detail && typeof d.detail === 'object' ? d.detail : d;
    return { code: x?.code || 'device_failed', detail: x?.detail || '' };
  } catch {
    return { code: 'device_failed', detail: String(e?.message || e || '') };
  }
}

/** Slice a package (Blob) on this device; returns the result zip as a Blob or {code, detail}. */
async function runOnDevice(dev, pkg) {
  const invoke = tauriInvoke();
  if (invoke) {
    try {
      // as Base64: from a page served by the server, Tauri's IPC goes over JSON (local.rs)
      const out = await invoke('device_slice', { zip: await toBase64(pkg) });
      return { blob: await (await fetch(`data:application/zip;base64,${out}`)).blob() };
    } catch (e) {
      return appError(e);
    }
  }
  let res;
  try {
    res = await fetch(`${dev.base}/api/device/slice`, {
      method: 'POST',
      headers: { 'X-Plateful': '1', 'X-Plateful-Device': dev.key },
      body: pkg,
    });
  } catch (e) {
    return { code: 'device_unreachable', detail: e?.message || '' };
  }
  if (res.ok) return { blob: await res.blob() };
  try {
    const d = (await res.json()).detail;
    return { code: d?.code || 'device_failed', detail: d?.detail || '' };
  } catch {
    return { code: 'device_failed', detail: `HTTP ${res.status}` };
  }
}

async function fail(id, code, detail = '') {
  try {
    await api(`/slices/${id}/device-fail`, { method: 'POST', body: { code, detail: String(detail).slice(0, 400) } });
  } catch {
    /* the server gives up by itself after a while */
  }
}

/** Slice `id` (status "device") on this device. Repeated calls for the same id run once. */
export async function sliceOnDevice(id) {
  const dev = deviceSlicer();
  if (running.has(id)) return;
  running.add(id);
  try {
    if (!dev) return await fail(id, 'device_off');
    // the model usually stays on the device from the last slice: first the package without it (devicereuse.js)
    const stats = {};
    const r = await sliceWithReuse(
      (lean) => api(`/slices/${id}/device-job${lean ? '-lean' : ''}`, { raw: true }),
      (pkg) => runOnDevice(dev, pkg),
      stats,
    );
    if (!r) return; // no longer waiting (replaced, already done)
    console.info('Plateful: package for the device', stats);
    if (!r.blob) return await fail(id, r.code, r.detail);
    await api(`/slices/${id}/device-result`, { method: 'POST', form: r.blob });
  } catch (e) {
    await fail(id, 'device_failed', e?.message || e?.code);
  } finally {
    running.delete(id);
  }
}
