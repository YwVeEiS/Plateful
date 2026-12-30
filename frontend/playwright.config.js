// Layout test (npm run test:layout): builds the web app into its own folder, serves it with vite preview
// and opens every page in phone widths with fixtures instead of a backend (tests/fixtures/api.js).
import { defineConfig } from '@playwright/test';
import { existsSync } from 'node:fs';
import { chromium, webkit } from '@playwright/test';

const PORT = 4179;

// Playwright's own Chromium if installed (npx playwright install chromium), otherwise the installed Chrome
let channel;
try {
  if (!existsSync(chromium.executablePath())) channel = 'chrome';
} catch {
  channel = 'chrome';
}

// the camera also in WebKit (Safari, the Mac app) when it is installed (npx playwright install webkit)
let withWebkit = false;
try {
  withWebkit = existsSync(webkit.executablePath());
} catch {
  /* not installed */
}

export default defineConfig({
  testDir: 'tests',
  testMatch: '*.spec.js',
  fullyParallel: true,
  reporter: 'list',
  outputDir: '.layout-results',
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    isMobile: true,
    hasTouch: true,
    deviceScaleFactor: 2,
    locale: 'de-DE',
    timezoneId: 'Europe/Berlin',
  },
  projects: [
    { name: 'chromium', use: { browserName: 'chromium', channel } },
    ...(withWebkit
      ? [{ name: 'webkit', testMatch: 'camera.spec.js', use: { browserName: 'webkit', isMobile: false } }]
      : []),
  ],
  webServer: {
    command: `vite build --outDir .layout-dist --emptyOutDir --logLevel warn && vite preview --outDir .layout-dist --host 127.0.0.1 --port ${PORT} --strictPort`,
    url: `http://127.0.0.1:${PORT}`,
    reuseExistingServer: false,
    timeout: 120_000,
  },
});
