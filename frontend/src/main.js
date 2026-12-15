import './lib/share.js';
import { mount } from 'svelte';
import './app.css';
import './lib/nativeapp.js';
import App from './App.svelte';
import { initLanguage } from './lib/i18n.svelte.js';
import { bootDone } from './lib/boot.js';

// the texts come as their own chunk (only the active language): start once they are there
export default initLanguage()
  .then(() => mount(App, { target: document.getElementById('app') }))
  .catch((e) => {
    bootDone(); // never leave the splash standing
    throw e;
  });
