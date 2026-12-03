// Shared link (web share target in the manifest): /?url=…&text=… → #/print?link=…
// Separate module that main.js imports first: imports run before the rest of the code, the router reads the address
// already while loading.
const q = new URLSearchParams(location.search);
const shared = q.get('url') || q.get('text') || '';
if (shared) history.replaceState(null, '', `${location.pathname}#/print?link=${encodeURIComponent(shared)}`);
