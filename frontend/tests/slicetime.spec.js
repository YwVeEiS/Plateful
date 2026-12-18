// How long slicing took (lib/slicetime.js): the preview shows it under weight and print time, in one line
// on the narrowest phone, "From the cache" for a plate taken from the same run.
import { test, expect } from '@playwright/test';
import { answer, cubeStl } from './fixtures/api.js';

const done = (result, params = {}) => ({
  id: 77,
  status: 'done',
  printer_id: 1,
  file_id: 1,
  params: { plate: 1, ...params },
  result: { seconds: 900, grams_total: 4.2, layers: 120, height: 24, ...result },
});

async function mockApi(page, slice) {
  await page.routeWebSocket('**/ws', () => {});
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname.replace(/^\/api/, '');
    if (/\.(png|jpe?g)$/.test(path)) return route.fulfill({ status: 404, body: '' });
    if (/^\/files\/\d+\/model$/.test(path))
      return route.fulfill({ body: cubeStl(), contentType: 'application/octet-stream' });
    if (path === '/slices' || /^\/slices\/\d+$/.test(path)) return route.fulfill({ json: slice });
    if (route.request().method() !== 'GET') return route.fulfill({ json: {} });
    return route.fulfill({ json: answer(path, new Set()) });
  });
}

async function preview(page) {
  await page.goto('/#/print/1');
  await page.locator('.go-row button:has-text("Vorschau")').click();
  const line = page.locator('.summary .slicetime');
  await line.waitFor();
  return line;
}

const cases = [
  ['server', done({ duration: 4.23, slice_seconds: 3.1 }), 'Gesliced in 4,2 s'],
  ['device', done({ duration: 72.4 }, { device: true }), 'Auf diesem Gerät gesliced in 1 min 12 s'],
  ['cache', done({ cached: true }), 'Aus dem Cache'],
  ['older slice', done({ slice_seconds: 12.6 }), 'Gesliced in 13 s'],
];

for (const [name, slice, text] of cases) {
  test(`slice time: ${name}`, async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 640 });
    await mockApi(page, slice);
    const line = await preview(page);
    await expect(line).toHaveText(text);
    // one line, nothing cut off, the page no wider than the screen
    const m = await line.evaluate((e) => ({
      h: e.getBoundingClientRect().height,
      lh: parseFloat(getComputedStyle(e).lineHeight) || 18,
      sw: e.scrollWidth,
      cw: e.clientWidth,
      doc: document.documentElement.scrollWidth,
      vw: innerWidth,
    }));
    expect(m.h).toBeLessThan(m.lh * 1.5);
    expect(m.sw).toBeLessThanOrEqual(m.cw);
    expect(m.doc).toBeLessThanOrEqual(m.vw);
  });
}

test('slice time: nothing known, no line', async ({ page }) => {
  await mockApi(page, done({}));
  await page.goto('/#/print/1');
  await page.locator('.go-row button:has-text("Vorschau")').click();
  await page.locator('.summary .stats').waitFor();
  await expect(page.locator('.summary .slicetime')).toHaveCount(0);
});
