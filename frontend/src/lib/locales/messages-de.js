// All German texts in one chunk: base file plus the area files locales/de/*.js (see merge.js).
// i18n.svelte.js loads it only when the language is needed.
import base from './de.js';
import { mergeAreas } from './merge.js';

export default mergeAreas(base, import.meta.glob('./de/*.js', { eager: true, import: 'default' }));
