// iOS app: replaces the Tauri calls of the start page (apps/tauri/src/connect.js) with messages to the app
// (WebViewController.swift). The app answers only this built-in page (plateful://app, main frame); a page from
// the server can reach the handler too, but the app turns it away.
(() => {
  const h = window.webkit?.messageHandlers?.plateful;
  if (!h) return;
  // postMessage of a reply handler returns a promise with the app's answer
  window.__TAURI__ = { core: { invoke: (cmd, args) => h.postMessage({ cmd, args: args || {} }) } };
  window.platefulDevice = 'ios';
})();
