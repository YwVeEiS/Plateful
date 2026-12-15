// All English texts in one chunk: base file plus the area files locales/en/*.js (see merge.js).
// i18n.svelte.js loads it only when the language is needed.
import base from './en.js';
import { mergeAreas } from './merge.js';

export default mergeAreas(base, import.meta.glob('./en/*.js', { eager: true, import: 'default' }));
