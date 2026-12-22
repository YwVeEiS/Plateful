// Deutsche Texte. Ton: locker, freundlich, ohne Fachbegriffe.
// Collection point only: the texts live in the area files locales/de/**/*.js (see merge.js).
// i18n.svelte.js loads this file as one chunk, only when the language is needed.
import { mergeAreas } from './merge.js';

export default mergeAreas({}, import.meta.glob('./de/**/*.js', { eager: true, import: 'default' }));
