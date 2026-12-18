// Explanations for the settings (components/FieldList.svelte + InfoSheet.svelte): every field in the profile
// editor and in "Advanced" has an ⓘ, a tap opens a sheet with what / when / effect / example in plain language,
// in German and English, light and dark, on phones and the desktop, without widening the page.
import { test, expect } from '@playwright/test';
import { answer, cubeStl } from './fixtures/api.js';

const PROCESS_FIELDS = [
  { key: 'layer_height', group: 'quality', type: 'float', min: 0.04, max: 0.4, step: 0.02, unit: 'mm' },
  { key: 'elefant_foot_compensation', group: 'quality', type: 'float', min: 0, max: 1, step: 0.05, unit: 'mm' },
  { key: 'wall_loops', group: 'strength', type: 'int', min: 1, max: 20 },
  { key: 'sparse_infill_density', group: 'strength', type: 'percent', min: 0, max: 100, step: 5, unit: '%' },
  { key: 'sparse_infill_speed', group: 'speed', type: 'int', min: 10, max: 1000, step: 10, unit: 'mm/s' },
  { key: 'support_type', group: 'support', type: 'enum', options: ['tree(auto)', 'normal(auto)'] },
  { key: 'enable_prime_tower', group: 'other', type: 'bool' },
  { key: 'unknown_orca_key', group: 'other', type: 'bool' },
];
const FILAMENT_FIELDS = [
  { key: 'nozzle_temperature', group: 'temperature', type: 'int', min: 150, max: 350, step: 5, unit: '°C' },
  { key: 'textured_plate_temp', group: 'temperature', type: 'int', min: 0, max: 130, step: 5, unit: '°C' },
  { key: 'filament_max_volumetric_speed', group: 'flow', type: 'float', min: 0.5, max: 80, step: 0.5, unit: 'mm³/s' },
  { key: 'filament_cost', group: 'material', type: 'float', min: 0, max: 1000, step: 0.5, unit: '€/kg' },
];
const DEFAULTS = { layer_height: 0.2, wall_loops: 2, sparse_infill_density: 15, nozzle_temperature: 220 };
const SIZES = {
  phone: { width: 320, height: 640, mobile: true },
  desktop: { width: 1280, height: 800, mobile: false },
};

function profile(kind) {
  const base = answer('/profiles/1');
  return {
    ...base,
    kind,
    fields: kind === 'process' ? PROCESS_FIELDS : FILAMENT_FIELDS,
    defaults: DEFAULTS,
    set: { wall_loops: 4 },
    other: [],
  };
}

async function mockApi(page, { kind = 'process', theme = 'light', lang = 'de' } = {}) {
  await page.routeWebSocket('**/ws', () => {});
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname.replace(/^\/api/, '');
    if (/\.(png|jpe?g)$/.test(path)) return route.fulfill({ status: 404, body: '' });
    if (/^\/files\/\d+\/model$/.test(path))
      return route.fulfill({ body: cubeStl(), contentType: 'application/octet-stream' });
    if (route.request().method() !== 'GET') return route.fulfill({ json: {} });
    let json = answer(path);
    if (path === '/profiles/1') json = profile(kind);
    if (path === '/advanced') json = { fields: PROCESS_FIELDS, defaults: DEFAULTS, filament: 'PLA' };
    const body = JSON.stringify(json)
      .replaceAll('"theme":"light"', `"theme":"${theme}"`)
      .replaceAll('"language":"de"', `"language":"${lang}"`);
    return route.fulfill({ contentType: 'application/json', body });
  });
}

/** Screenshots only once sheets and the start screen have finished moving. */
async function settled(page) {
  await page.evaluate(() => Promise.all(document.getAnimations().map((a) => a.finished.catch(() => {}))));
}

/** Tap an ⓘ in the middle of the screen (not under the tab bar). */
async function tapHelp(page, key) {
  const help = page.locator(`[data-help="${key}"]`);
  await help.evaluate((el) => el.scrollIntoView({ block: 'center' }));
  await help.click();
}

/** No ⓘ runs into the input or select of its row (long labels on narrow phones). */
async function iconsBeforeInputs(page, fields) {
  for (const f of fields.filter((x) => x.type !== 'bool' && x.key !== 'unknown_orca_key')) {
    const row = page.locator('.field', { has: page.locator(`[data-help="${f.key}"]`) });
    const i = await row.locator('.help').boundingBox();
    const c = await row.locator('input, select').first().boundingBox();
    expect(i.x + i.width, `${f.key}: ⓘ vor dem Eingabefeld`).toBeLessThanOrEqual(c.x);
  }
}

async function noOverflow(page) {
  const w = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(w).toBeLessThanOrEqual(0);
}

for (const [size, vp] of Object.entries(SIZES)) {
  test.describe(size, () => {
    test.use({ viewport: { width: vp.width, height: vp.height }, isMobile: vp.mobile, hasTouch: vp.mobile });

    for (const theme of ['light', 'dark']) {
      test(`Profil-Editor: ⓘ öffnet die Erklärung (${theme})`, async ({ page }, info) => {
        await mockApi(page, { theme });
        await page.goto('/#/more/profiles/1');
        const help = page.locator('[data-help="wall_loops"]');
        await expect(help).toBeVisible();
        await expect(help).toHaveAttribute('aria-label', 'Erklärung zu Wände');
        // every known field has one, the unknown key not
        for (const f of PROCESS_FIELDS) {
          await expect(page.locator(`[data-help="${f.key}"]`)).toHaveCount(f.key === 'unknown_orca_key' ? 0 : 1);
        }
        await noOverflow(page);
        await iconsBeforeInputs(page, PROCESS_FIELDS);
        await settled(page);
        await page.screenshot({ path: info.outputPath(`fields-${size}-${theme}.png`) });
        await tapHelp(page, await help.getAttribute('data-help'));
        const sheet = page.locator('dialog[open]');
        await expect(sheet).toBeVisible();
        await expect(sheet.locator('.headline')).toContainText('Wände');
        await expect(sheet.locator('.group')).toHaveText('Wände und Füllung');
        await expect(sheet.locator('h3')).toHaveText([
          'Was macht das?',
          'Wann ändern?',
          'Was passiert dann?',
          'Beispiel',
        ]);
        await expect(sheet).toContainText('4–5 für Halter');
        const box = await sheet.locator('.sheet').boundingBox();
        expect(box.width).toBeLessThanOrEqual(vp.width);
        expect(box.y).toBeGreaterThanOrEqual(0);
        await settled(page);
        await page.screenshot({ path: info.outputPath(`profile-${size}-${theme}.png`) });
        await noOverflow(page);
        await sheet.getByRole('button', { name: 'Schließen' }).click();
        await expect(page.locator('dialog[open]')).toHaveCount(0);
        // the value didn't change by opening the explanation
        await expect(page.getByRole('spinbutton', { name: 'Wände' })).toHaveValue('4');
      });
    }

    test('Profil-Editor: gleiche Bezeichnung in zwei Gruppen zeigt die Gruppe', async ({ page }) => {
      await mockApi(page);
      await page.goto('/#/more/profiles/1');
      await tapHelp(page, 'sparse_infill_speed');
      const sheet = page.locator('dialog[open]');
      await expect(sheet.locator('.headline')).toContainText('Füllung');
      await expect(sheet.locator('.group')).toHaveText('Geschwindigkeit');
      await expect(sheet).toContainText('Wie schnell die Füllung');
    });

    test('Filamentprofil: Felder des Profil-Editors haben Erklärungen', async ({ page }, info) => {
      await mockApi(page, { kind: 'filament' });
      await page.goto('/#/more/profiles/1');
      for (const f of FILAMENT_FIELDS) await expect(page.locator(`[data-help="${f.key}"]`)).toHaveCount(1);
      await iconsBeforeInputs(page, FILAMENT_FIELDS);
      await page
        .locator('[data-help="filament_max_volumetric_speed"]')
        .evaluate((el) => el.scrollIntoView({ block: 'center' }));
      await settled(page);
      await page.screenshot({ path: info.outputPath(`filament-${size}.png`) });
      await tapHelp(page, 'filament_max_volumetric_speed');
      await expect(page.locator('dialog[open]')).toContainText('mm³/s');
    });

    test('Englisch', async ({ page }) => {
      await mockApi(page, { lang: 'en' });
      await page.addInitScript(() => localStorage.setItem('plateful-lang', 'en'));
      await page.goto('/#/more/profiles/1');
      const help = page.locator('[data-help="wall_loops"]');
      await expect(help).toHaveAttribute('aria-label', 'About Walls');
      await tapHelp(page, await help.getAttribute('data-help'));
      const sheet = page.locator('dialog[open]');
      await expect(sheet.locator('h3')).toHaveText([
        'What does it do?',
        'When to change it?',
        'What happens then?',
        'Example',
      ]);
      await expect(sheet).toContainText('4–5 for brackets');
    });

    test('Erweitert beim Drucken: ⓘ an den Feldern', async ({ page }, info) => {
      await mockApi(page);
      await page.addInitScript(() => localStorage.setItem('plateful-advanced-on', '1'));
      await page.goto('/#/print/1');
      await page.getByRole('button', { name: /Mehr Einstellungen/ }).click();
      const help = page.locator('[data-help="layer_height"]');
      await help.scrollIntoViewIfNeeded();
      await expect(help).toBeVisible();
      await noOverflow(page);
      await tapHelp(page, await help.getAttribute('data-help'));
      // opens on top of the settings sheet
      const sheet = page.locator('dialog[open]:has([data-explain])');
      await expect(sheet.locator('.headline')).toContainText('Schichthöhe');
      await expect(sheet).toContainText('0,2 mm passt fast immer');
      await settled(page);
      await page.screenshot({ path: info.outputPath(`advanced-${size}.png`) });
    });
  });
}
