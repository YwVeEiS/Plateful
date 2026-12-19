// Purpose chips and help for the basic settings (B8): a chip only sets quality and strength (decor also seam
// and ironing, outdoors suggests ASA), changing a value by hand turns the chip off, ⓘ at quality, supports,
// brim, strength and build plate opens a sheet. German and English, light and dark, 320 px and desktop.
import { test, expect } from '@playwright/test';
import { answer, cubeStl, CAPS } from './fixtures/api.js';

const printer = {
  id: 3,
  name: 'P1S',
  model: 'bambu_p1s',
  protocol: 'bambu',
  host: 'printer.invalid',
  serial: null,
  has_access_code: false,
  settings: { plate: 'textured' },
  plate_clear: true,
  power_w_default: 120,
  capabilities: CAPS.bambu_p1s,
  cameras: [],
  state: {
    status: 'idle',
    temps: { nozzle: [{ cur: 25, target: 0 }], bed: { cur: 25, target: 0 } },
    updated: 1,
    fans: {},
    skipped_objects: [],
    nozzle: null,
    tools: [
      {
        index: 0,
        label: 'A1',
        type: 'PLA',
        color: '#34C759',
        sub_type: null,
        vendor: null,
        loaded: null,
        empty: false,
        remain: 80,
        spool_id: null,
      },
    ],
  },
};
const SIZES = { phone: { width: 320, height: 640 }, desktop: { width: 1280, height: 800 } };

async function mockApi(page, { theme = 'light', lang = 'de', bodies = [] } = {}) {
  await page.routeWebSocket('**/ws', () => {});
  await page.route('**/api/**', async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname.replace(/^\/api/, '');
    if (/\.(png|jpe?g)$/.test(path)) return route.fulfill({ status: 404, body: '' });
    if (/^\/files\/\d+\/model$/.test(path))
      return route.fulfill({ body: cubeStl(), contentType: 'application/octet-stream' });
    if (path === '/printers') return route.fulfill({ json: { printers: [printer] } });
    if (req.method() === 'POST' && path === '/slices') bodies.push(req.postDataJSON());
    if (req.method() !== 'GET') return route.fulfill({ json: {} });
    const body = JSON.stringify(answer(path, new Set()))
      .replaceAll('"theme":"light"', `"theme":"${theme}"`)
      .replaceAll('"language":"de"', `"language":"${lang}"`);
    return route.fulfill({ contentType: 'application/json', body });
  });
}

async function settled(page) {
  await page.evaluate(() => Promise.all(document.getAnimations().map((a) => a.finished.catch(() => {}))));
}

async function noOverflow(page) {
  const w = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(w).toBeLessThanOrEqual(0);
}

const chip = (page, id) => page.locator(`[data-purpose="${id}"]`);
const seg = (page, name) => page.getByRole('radiogroup', { name, exact: true });

async function openMore(page) {
  const more = page.locator('.morebtn');
  if ((await more.getAttribute('aria-expanded')) !== 'true') await more.click();
}

for (const [size, vp] of Object.entries(SIZES)) {
  test.describe(size, () => {
    test.use({ viewport: vp, isMobile: size === 'phone', hasTouch: size === 'phone' });

    for (const theme of ['light', 'dark']) {
      test(`Zweck-Chips setzen nur vorhandene Werte (${theme})`, async ({ page }, info) => {
        await page.addInitScript(() => localStorage.removeItem('plateful-basic'));
        await mockApi(page, { theme });
        await page.goto('/#/print/1');
        await expect(chip(page, 'decor')).toBeVisible();
        await expect(page.locator('[data-purpose][aria-pressed="true"]')).toHaveCount(0);
        await openMore(page);

        await chip(page, 'decor').click();
        await expect(chip(page, 'decor')).toHaveAttribute('aria-pressed', 'true');
        await expect(page.locator('.purpose .note').first()).toHaveText(
          'Stellt ein: Qualität Fein, Stabilität Leicht, Naht hinten, Oberseite gebügelt. Alles bleibt einzeln änderbar.',
        );
        await expect(seg(page, 'Qualität').getByRole('radio', { name: 'Fein' })).toHaveAttribute(
          'aria-checked',
          'true',
        );
        await expect(seg(page, 'Stabilität').getByRole('radio', { name: 'Leicht' })).toHaveAttribute(
          'aria-checked',
          'true',
        );
        await noOverflow(page);
        await settled(page);
        await page.screenshot({ path: info.outputPath(`chips-${size}-${theme}.png`) });

        // by hand → the chip goes out (no state of its own)
        await seg(page, 'Qualität').getByRole('radio', { name: 'Normal' }).click();
        await expect(page.locator('[data-purpose][aria-pressed="true"]')).toHaveCount(0);
        await expect(page.locator('.purpose .note')).toHaveCount(0);

        // outdoors: PLA in the printer → ASA suggested
        await chip(page, 'outdoor').click();
        await expect(chip(page, 'outdoor')).toHaveAttribute('aria-pressed', 'true');
        await expect(chip(page, 'part')).toHaveAttribute('aria-pressed', 'false');
        await expect(page.locator('.purpose [data-material="ASA"]')).toContainText('besser ASA');
        await expect(seg(page, 'Stabilität').getByRole('radio', { name: 'Stabil' })).toHaveAttribute(
          'aria-checked',
          'true',
        );
        await noOverflow(page);
      });
    }

    test('ⓘ an den Grundeinstellungen', async ({ page }, info) => {
      await mockApi(page);
      await page.goto('/#/print/1');
      await openMore(page);
      for (const k of ['quality', 'supports', 'adhesion', 'strength', 'bed'])
        await expect(page.locator(`[data-help="${k}"]`)).toHaveCount(1);
      const help = page.locator('[data-help="supports"]');
      await expect(help).toHaveAttribute('aria-label', 'Erklärung zu Stützen');
      await help.evaluate((el) => el.scrollIntoView({ block: 'center' }));
      await help.click();
      const sheet = page.locator('dialog[open]');
      await expect(sheet).toBeVisible();
      await expect(sheet.locator('h3')).toHaveText([
        'Was macht das?',
        'Wann ändern?',
        'Was passiert dann?',
        'Beispiel',
      ]);
      await expect(sheet).toContainText('Überhänge');
      const box = await sheet.locator('.sheet').boundingBox();
      expect(box.width).toBeLessThanOrEqual(vp.width);
      await settled(page);
      await page.screenshot({ path: info.outputPath(`help-${size}.png`) });
      await sheet.getByRole('button', { name: 'Schließen' }).click();
      await expect(page.locator('dialog[open]')).toHaveCount(0);
      // opening the help didn't change the setting
      await expect(seg(page, 'Stützen').getByRole('radio', { checked: true })).toHaveCount(1);
      await page.locator('[data-help="bed"]').click();
      await expect(page.locator('dialog[open]')).toContainText('glatte Platte');
      await noOverflow(page);
    });
  });
}

test('Deko schickt Naht und Bügeln mit, Englisch', async ({ page }) => {
  const bodies = [];
  await page.addInitScript(() => localStorage.setItem('plateful-lang', 'en'));
  await mockApi(page, { lang: 'en', bodies });
  await page.goto('/#/print/1');
  await chip(page, 'decor').click();
  await expect(page.locator('.purpose .note').first()).toHaveText(
    'Sets: Quality Fine, Strength Light, Seam at the back, top ironed. You can still change each one.',
  );
  await page.locator('[data-help="quality"]').click();
  await expect(page.locator('dialog[open] h3')).toHaveText([
    'What does it do?',
    'When to change it?',
    'What happens then?',
    'Example',
  ]);
  await page.locator('dialog[open]').getByRole('button', { name: 'Close' }).click();
  // the slice gets finish: decor (catalog.basic_overrides: seam at the back, ironing on top)
  await page.locator('.go-row button').first().click();
  await expect
    .poll(() => bodies.find((b) => b.basic)?.basic)
    .toMatchObject({ quality: 'fine', strength: 'light', finish: 'decor' });
  // reload keeps decor (quality, strength and finish are remembered with the slice)
  await page.reload();
  await expect(chip(page, 'decor')).toHaveAttribute('aria-pressed', 'true');
  expect(await page.evaluate(() => JSON.parse(localStorage.getItem('plateful-basic')))).toMatchObject({
    quality: 'fine',
    strength: 'light',
    finish: 'decor',
  });
});
