// Datei hochladen mit Fortschritt (fetch kann keinen Upload-Fortschritt melden, daher XHR).
import { ApiError } from './api.js';

export function uploadFile(file, onProgress, path = '/api/files') {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', path);
    xhr.setRequestHeader('X-Plateful', '1');
    xhr.withCredentials = true;
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress?.(Math.min(0.99, e.loaded / e.total));
    xhr.upload.onload = () => onProgress?.(1);
    xhr.onerror = () => reject(new ApiError(0, 'network', null));
    xhr.onload = () => {
      let data = null;
      try {
        data = JSON.parse(xhr.responseText);
      } catch {
        /* leer */
      }
      if (xhr.status >= 200 && xhr.status < 300) return resolve(data);
      const d = data?.detail;
      const code = d && typeof d === 'object' && d.code ? d.code : `http_${xhr.status}`;
      reject(new ApiError(xhr.status, code, d));
    };
    const form = new FormData();
    form.append('file', file, file.name);
    xhr.send(form);
  });
}
