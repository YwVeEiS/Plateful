// Slicen auf diesem Gerät (backend/app/engine/device.py): Steht ein Slice auf „device“, holt die WebApp das
// vorbereitete Paket vom Server, lässt es das eingebaute Backend der App slicen und lädt das Ergebnis hoch.
// Danach wertet der Server es aus wie einen eigenen Lauf (Vorschau, Schichten, Drucken bleiben gleich).
import { api } from './api.js';
import { deviceSlicer } from './nativeapp.js';

const running = new Set();

// Desktop-App (Tauri): WKWebView & Co. lassen eine HTTPS-Seite nicht mit http://127.0.0.1 reden (gemischte Inhalte).
// Dort reicht die App das Paket selbst an ihr Backend weiter (apps/tauri/src-tauri/src/local.rs, device_slice).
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

/** Fehler der App (JSON-Text: {code, detail} oder die Antwort des Backends {detail: {code, detail}}) lesen. */
function appError(e) {
  try {
    const d = JSON.parse(String(e));
    const x = d?.detail && typeof d.detail === 'object' ? d.detail : d;
    return { code: x?.code || 'device_failed', detail: x?.detail || '' };
  } catch {
    return { code: 'device_failed', detail: String(e?.message || e || '') };
  }
}

/** Paket auf diesem Gerät slicen; liefert das Ergebnis-Zip als Blob oder {code, detail}. */
async function runOnDevice(dev, job) {
  const invoke = tauriInvoke();
  if (invoke) {
    try {
      // als Base64: von einer Seite vom Server geht Tauris IPC über JSON (local.rs)
      const out = await invoke('device_slice', { zip: await toBase64(await job.blob()) });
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
      body: await job.blob(),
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
    /* der Server bricht nach einer Weile selbst ab */
  }
}

/** Slice `id` (Status „device“) auf diesem Gerät slicen. Mehrfache Aufrufe für dieselbe id laufen einmal. */
export async function sliceOnDevice(id) {
  const dev = deviceSlicer();
  if (running.has(id)) return;
  running.add(id);
  try {
    if (!dev) return await fail(id, 'device_off');
    const job = await api(`/slices/${id}/device-job`, { raw: true });
    if (!job.ok) return; // nicht mehr wartend (abgelöst, schon erledigt)
    const r = await runOnDevice(dev, job);
    if (!r.blob) return await fail(id, r.code, r.detail);
    await api(`/slices/${id}/device-result`, { method: 'POST', form: r.blob });
  } catch (e) {
    await fail(id, 'device_failed', e?.message || e?.code);
  } finally {
    running.delete(id);
  }
}
