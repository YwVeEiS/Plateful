// Share target (Feature 4): a Thingiverse link can't be downloaded by Plateful, the sheet shows the steps
// open → download → hand over. In the Android app the last step is "Share", otherwise drop or choose the file.
// The sheet fits phone widths like every other one.
import { test, expect } from '@playwright/test';
import { answer } from './fixtures/api.js';

const LINK = 'https://www.thingiverse.com/thing:123456';

async function mockApi(page) {
  await page.routeWebSocket('**/ws', () => {});
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname.replace(/^\/api/, '');
    if (path === '/import/resolve') {
      return route.fulfill({
        json: {
          source: 'thingiverse',
          title: '',
          files: [],
          needs_browser: true,
          reason: 'thingiverse_blocked',
          link: LINK,
          url: LINK,
        },
      });
    }
    if (route.request().method() !== 'GET') return route.fulfill({ json: {} });
    return route.fulfill({ json: answer(path, new Set()) });
  });
}

async function openSheet(page) {
  await mockApi(page);
  await page.goto(`/#/print?link=${encodeURIComponent(LINK)}`);
  const sheet = page.locator('dialog[open]');
  await sheet.locator('ol.steps li').first().waitFor();
  return sheet;
}

for (const width of [320, 412]) {
  test.describe(`${width} px`, () => {
    test.use({ viewport: { width, height: 800 } });

    test('Browser: Schritte mit Ablegen', async ({ page }) => {
      const errors = [];
      page.on('pageerror', (e) => errors.push(e.message));
      const sheet = await openSheet(page);
      const steps = sheet.locator('ol.steps li');
      await expect(steps).toHaveCount(3);
      await expect(steps.nth(0)).toContainText('Auf Thingiverse öffnen');
      await expect(steps.nth(1)).toContainText('Download all files');
      await expect(steps.nth(2)).toContainText('Drucken');
      await expect(sheet).not.toContainText('„Teilen“');
      await expect(sheet.locator('a:has-text("Auf Thingiverse öffnen")')).toHaveAttribute('href', LINK);
      const over = await page.evaluate(() => {
        const b = document.querySelector('dialog[open] .body');
        return Math.max(
          document.documentElement.scrollWidth - document.documentElement.clientWidth,
          b.scrollWidth - b.clientWidth,
        );
      });
      expect(over).toBeLessThanOrEqual(0);
      expect(errors).toEqual([]);
    });

    test('Android-App: Schritt „Teilen“', async ({ page }) => {
      await page.addInitScript(() =>
        localStorage.setItem('plateful-app-origin', 'https://appassets.androidplatform.net'),
      );
      const sheet = await openSheet(page);
      await expect(sheet.locator('ol.steps li').nth(2)).toContainText('„Teilen“');
      await expect(sheet.locator('.note')).toContainText('Downloads');
    });
  });
}
