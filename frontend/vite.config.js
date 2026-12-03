import { defineConfig } from 'vite';
import { svelte } from '@sveltejs/vite-plugin-svelte';

// Development: npm run dev, backend locally on :8321 (see README)
export default defineConfig({
  plugins: [svelte()],
  build: { outDir: 'dist', emptyOutDir: true, chunkSizeWarningLimit: 900 },
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://127.0.0.1:8321',
      '/ws': { target: 'ws://127.0.0.1:8321', ws: true },
    },
  },
});
