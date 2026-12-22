// Start: the splash from index.html stays until the session is known and the first page is there. Signed in,
// the sign-in page never shows, not even for a frame on a slow network; without a session it does; if the
// server doesn't answer, the message with "Retry" follows. Also the start page of the apps (apps/tauri/src,
// also used by Android): with a saved server only the logo, the address form only when it is needed.
import { test, expect } from '@playwright/test';
import { answer } from './fixtures/api.js';

const signedOut = {
  setup_needed: false,
  user: null,
  app: { instance_name: 'Plateful', default_language: 'de', accent: 'blue' },
  version: 'test',
  local: false,
};
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

// slow network: the session answer after 1.2 s, every script/style chunk 300 ms late
async function slowApi(page, state) {
  await page.routeWebSocket('**/ws', () => {});
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname.replace(/^\/api/, '');
    if (path === '/auth/state') {
      await wait(1200);
      if (state === 'error') return route.fulfill({ status: 502, body: '' });
      return route.fulfill({ json: state === 'out' ? signedOut : answer(path, new Set()) });
    }
    if (route.request().method() !== 'GET') return route.fulfill({ json: {} });
    return route.fulfill({ json: answer(path, new Set()) });
  });
  await page.route('**/assets/**', async (route) => {
    await wait(300);
    return route.continue();
  });
}

// records every state of the screen from the first frame on: splash, sign-in, app
async function watch(page) {
  await page.addInitScript(() => {
    window.__seen = [];
    const snap = () => {
      if (!document.body) return;
      const boot = document.getElementById('boot');
      const s =
        boot && !boot.classList.contains('done')
          ? 'splash'
          : document.querySelector('#app input[type=password]')
            ? 'login'
            : document.querySelector('#app > main')
              ? 'app'
              : 'other';
      if (window.__seen.at(-1) !== s) window.__seen.push(s);
    };
    new MutationObserver(snap).observe(document, { subtree: true, childList: true, attributes: true });
    const frame = () => {
      snap();
      requestAnimationFrame(frame);
    };
    requestAnimationFrame(frame);
  });
}

for (const [label, viewport] of [
  ['Handy', { width: 390, height: 800 }],
  ['Desktop', { width: 1280, height: 800 }],
]) {
  test.describe(label, () => {
    test.use({ viewport, isMobile: viewport.width < 768, hasTouch: viewport.width < 768 });

    test('angemeldet: nie die Anmeldung, auch nicht beim Neuladen', async ({ page }) => {
      await slowApi(page, 'in');
      await watch(page);
      await page.goto('/');
      await expect(page.locator('#boot')).toBeVisible();
      await expect(page.locator('#app > main')).toBeVisible({ timeout: 10_000 });
      await expect(page.locator('#boot')).toHaveCount(0);
      await page.reload();
      await expect(page.locator('#app > main')).toBeVisible({ timeout: 10_000 });
      const seen = await page.evaluate(() => window.__seen);
      expect(seen).not.toContain('login');
      expect(seen[0]).toBe('splash');
      expect(seen.at(-1)).toBe('app');
    });

    test('ohne Sitzung: Splash, dann die Anmeldung', async ({ page }) => {
      await slowApi(page, 'out');
      await watch(page);
      await page.goto('/');
      await expect(page.locator('#app input[type=password]')).toBeVisible({ timeout: 10_000 });
      await expect(page.locator('#boot')).toHaveCount(0);
      const seen = await page.evaluate(() => window.__seen);
      expect(seen[0]).toBe('splash');
      expect(seen).not.toContain('app');
    });

    test('Server antwortet nicht: Meldung mit „Nochmal versuchen“', async ({ page }) => {
      await slowApi(page, 'error');
      await page.goto('/');
      await expect(page.getByRole('button', { name: 'Nochmal versuchen' })).toBeVisible({ timeout: 10_000 });
      await expect(page.locator('#boot')).toHaveCount(0);
      await expect(page.locator('#app input[type=password]')).toHaveCount(0);
    });

    for (const scheme of ['light', 'dark']) {
      test(`Splash im ${scheme === 'light' ? 'hellen' : 'dunklen'} Modus`, async ({ page }) => {
        await page.emulateMedia({ colorScheme: scheme });
        await slowApi(page, 'in');
        await page.goto('/');
        const bg = await page.locator('#boot').evaluate((el) => getComputedStyle(el).backgroundColor);
        expect(bg).toBe(scheme === 'light' ? 'rgb(245, 245, 247)' : 'rgb(0, 0, 0)');
        const img = page.locator('#boot img');
        await expect(img).toBeVisible();
        const box = await img.boundingBox();
        // centred like the splash of the app (App.svelte, LazyPage)
        expect(Math.abs(box.x + box.width / 2 - viewport.width / 2)).toBeLessThan(4);
        expect(Math.abs(box.y + box.height / 2 - viewport.height / 2)).toBeLessThan(4);
      });
    }

    test('Splash folgt dem gewählten Aussehen des Kontos', async ({ page }) => {
      await page.emulateMedia({ colorScheme: 'light' });
      await page.addInitScript(() => localStorage.setItem('plateful-theme', 'dark'));
      await slowApi(page, 'in');
      await page.goto('/');
      const bg = await page.locator('#boot').evaluate((el) => getComputedStyle(el).backgroundColor);
      expect(bg).toBe('rgb(0, 0, 0)');
    });
  });
}

// Start page of the Mac and Android app, opened as a file (as the app does with its built-in page)
const START = new URL('../../apps/tauri/src/index.html', import.meta.url).href;

test.describe('Startseite der Apps', () => {
  test.use({ viewport: { width: 390, height: 800 } });

  test('gespeicherter Server: nur das Logo, kein Adressformular', async ({ page, baseURL }) => {
    await page.addInitScript((server) => localStorage.setItem('plateful-server', server), baseURL);
    // the later route wins: the web app's answers first, the slow health check on top
    await page.route('**/api/**', (route) => route.fulfill({ json: signedOut }));
    await page.route('**/api/health', async (route) => {
      await wait(800);
      return route.fulfill({ json: { ok: true } });
    });
    await page.goto(START);
    await expect(page.locator('main img')).toBeVisible();
    await expect(page.locator('#form')).toBeHidden();
    await expect(page.locator('#title')).toBeHidden();
    await page.waitForURL(`${baseURL}/**`);
  });

  test('Server nicht erreichbar: das Formular mit Hinweis kommt', async ({ page, baseURL }) => {
    await page.addInitScript((server) => localStorage.setItem('plateful-server', server), baseURL);
    await page.route('**/api/health', (route) => route.abort());
    await page.goto(START);
    await expect(page.locator('#form')).toBeVisible();
    await expect(page.locator('#anyway')).toBeVisible();
    await expect(page.locator('#error')).not.toBeEmpty();
  });

  test('ohne Server und bei „Server wechseln“: das Formular', async ({ page, baseURL }) => {
    await page.goto(START);
    await expect(page.locator('#form')).toBeVisible();
    await page.evaluate((server) => localStorage.setItem('plateful-server', server), baseURL);
    await page.goto(`${START}?change=1`);
    await expect(page.locator('#form')).toBeVisible();
  });
});
