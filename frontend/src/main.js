import './lib/share.js';
import { mount } from 'svelte';
import './app.css';
import './lib/nativeapp.js';
import App from './App.svelte';

export default mount(App, { target: document.getElementById('app') });
