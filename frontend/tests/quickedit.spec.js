// Quick bar above the 3D view (components/QuickEdit.svelte): opens its panels without widening the page,
// suggests "Fit to bed" for a model that is too big, keyboard shortcuts on the desktop.
import { test, expect } from '@playwright/test';
import { answer, cubeStl } from './fixtures/api.js';

/** The 20 mm test cube, scaled by f (f = 20 → 400 mm, bigger than every bed). */
function cube(f = 1) {
  const buf = Buffer.from(cubeStl());
  const n = buf.readUInt32LE(80);
  for (let i = 0; i < n; i++) {
    for (let k = 0; k < 9; k++) {
      const o = 84 + i * 50 + 12 + k * 4;
      buf.writeFloatLE(buf.readFloatLE(o) * f, o);
    }
  }
  return buf;
}

async function mockApi(page, factor = 1) {
  await page.routeWebSocket('**/ws', () => {});
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname.replace(/^\/api/, '');
    if (/\.(png|jpe?g)$/.test(path)) return route.fulfill({ status: 404, body: '' });
    if (/^\/files\/\d+\/model$/.test(path)) return route.fulfill({ body: cube(factor), contentType: 'application/octet-stream' });
    if (route.request().method() !== 'GET') return route.fulfill({ json: {} });
    return route.fulfill({ json: answer(path, new Set()) });
  });
}

async function openPrint(page, factor = 1) {
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await mockApi(page, factor);
  await page.goto('/#/print/1');
  await page.locator('.quick .bar').waitFor();
  return errors;
}

async function fits(page) {
  const o = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }));
  expect(o.sw).toBeLessThanOrEqual(o.cw);
}

for (const viewport of [{ width: 320, height: 640 }, { width: 412, height: 915 }]) {
  test(`quick bar panels ${viewport.width} px`, async ({ page }) => {
    await page.setViewportSize(viewport);
    const errors = await openPrint(page);
    const bar = page.locator('.quick .bar button');
    await expect(bar).toHaveCount(4);
    for (const [i, check] of [[0, '.presets'], [1, '.rot'], [2, '.tap'], [3, '.copies']]) {
      await bar.nth(i).click();
      await expect(page.locator(`.quick .panel ${check}`)).toBeVisible();
      await fits(page);
    }
    // copies: arrange 3 → all on the plate
    await page.locator('.quick .copies input').fill('3');
    await page.locator('.quick .copies button').click();
    await expect(page.locator('.quick .panel .hint')).toContainText('3');
    // size → "More …" opens the full panel on the size tab, the quick bar steps aside
    await bar.nth(0).click();
    await page.locator('.quick .foot button', { hasText: 'Mehr' }).click();
    await expect(page.locator('.tools.tabs button.on')).toHaveText('Größe');
    await expect(page.locator('.quick')).toHaveCount(0);
    await fits(page);
    // "Done" ends editing, the quick bar is back
    await page.locator('button.done').click();
    await expect(page.locator('.quick .bar')).toBeVisible();
    expect(errors).toEqual([]);
  });
}

test('too big when opened: fit to bed', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 });
  const errors = await openPrint(page, 20);
  const box = page.locator('.quick .fitbox');
  await expect(box).toContainText('größer als das Bett');
  await box.locator('button').click();
  await expect(box).toHaveCount(0);
  await expect(page.locator('.quick .hint.ok')).toContainText('%');
  await fits(page);
  expect(errors).toEqual([]);
});

test.describe('desktop', () => {
  test.use({ isMobile: false, hasTouch: false, viewport: { width: 1280, height: 900 } });

  test('keyboard shortcuts', async ({ page }) => {
    const errors = await openPrint(page);
    await page.locator('body').click({ position: { x: 5, y: 5 } });
    await page.keyboard.press('s');
    await expect(page.locator('.quick .panel .presets')).toBeVisible();
    await page.keyboard.press('l');
    await expect(page.locator('.quick .panel .tap')).toBeVisible();
    await page.locator('.quick .foot button', { hasText: 'Schließen' }).click();
    await expect(page.locator('.quick .panel')).toHaveCount(0);
    // R turns the cube on the plate: now it counts as edited
    await page.keyboard.press('r');
    await expect(page.locator('button.editbtn.mod')).toBeVisible();
    await page.keyboard.press('Control+z');
    await expect(page.locator('button.editbtn.mod')).toHaveCount(0);
    // typing into a field is no shortcut
    await page.locator('.quick .bar button').nth(3).click();
    await page.locator('.quick .copies input').fill('');
    await page.locator('.quick .copies input').pressSequentially('5');
    await expect(page.locator('.quick .panel .copies')).toBeVisible();
    expect(errors).toEqual([]);
  });
});
