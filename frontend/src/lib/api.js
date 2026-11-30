// Kleiner Wrapper um fetch für die JSON-API.
// Fehler kommen vom Backend als {detail: {code, ...}} und werden in der Oberfläche übersetzt.
export class ApiError extends Error {
  constructor(status, code, data) {
    super(code);
    this.status = status;
    this.code = code;
    this.data = data;
  }
}

let onUnauthorized = () => {};
export function setUnauthorizedHandler(fn) {
  onUnauthorized = fn;
}

export async function api(path, { method = 'GET', body, form, raw = false, quiet401 = false, signal } = {}) {
  const headers = { 'X-Plateful': '1' };
  let payload;
  if (form) {
    payload = form;
  } else if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
    payload = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(`/api${path}`, { method, headers, body: payload, credentials: 'same-origin', signal });
  } catch (e) {
    if (e.name === 'AbortError') throw e;
    throw new ApiError(0, 'network', null);
  }
  if (raw) return res;
  let data = null;
  const text = await res.text();
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  }
  if (!res.ok) {
    if (res.status === 401 && !quiet401) onUnauthorized();
    const detail = data && typeof data === 'object' ? data.detail : null;
    const code =
      detail && typeof detail === 'object' && !Array.isArray(detail) && detail.code
        ? detail.code
        : res.status === 422
          ? 'invalid_input'
          : `http_${res.status}`;
    throw new ApiError(res.status, code, detail);
  }
  return data;
}

export const get = (p, o) => api(p, o);
export const post = (p, body, o) => api(p, { ...o, method: 'POST', body: body ?? {} });
export const put = (p, body, o) => api(p, { ...o, method: 'PUT', body: body ?? {} });
export const patch = (p, body, o) => api(p, { ...o, method: 'PATCH', body: body ?? {} });
export const del = (p, o) => api(p, { ...o, method: 'DELETE' });
