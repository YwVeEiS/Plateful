// English strings. Tone: casual, friendly, no jargon.
// Collection point only: the texts live in the area files locales/en/**/*.js (see merge.js).
// i18n.svelte.js loads this file as one chunk, only when the language is needed.
import { mergeAreas } from './merge.js';

export default mergeAreas({}, import.meta.glob('./en/**/*.js', { eager: true, import: 'default' }));
