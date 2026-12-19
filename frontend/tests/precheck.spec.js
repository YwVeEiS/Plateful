// Pre-print check (B3): the card above the print button. Notes with a reason, a fix button that changes the
// setting, "Don't show again" that sticks, Orca's own warnings after slicing, and never a blocked print.
import { test, expect } from '@playwright/test';
import { answer, cubeStl, CAPS } from './fixtures/api.js';

// a P1S with TPU in a damp AMS slot, PLA on the external holder, smooth plate chosen
const p1s = (tools) => ({
  id: 3,
  name: 'P1S',
  model: 'bambu_p1s',
  protocol: 'bambu',
  host: 'printer.invalid',
  serial: null,
  has_access_code: false,
  settings: { plate: 'smooth' },
  plate_clear: true,
  power_w_default: 120,
  capabilities: CAPS.bambu_p1s,
  cameras: [],
  state: {
    status: 'idle',
    temps: { nozzle: [{ cur: 25, target: 0 }], bed: { cur: 25, target: 0 } },
    tools,
    updated: 1,
    fans: {},
    skipped_objects: [],
    nozzle: null,
  },
});
const ams = (index, label, type, color, extra = {}) => ({
  index,
  label,
  type,
  color,
  sub_type: null,
  vendor: null,
  loaded: null,
  empty: false,
  remain: 80,
  spool_id: null,
  ...extra,
});
const TOOLS = [
  ams(0, 'A1', 'TPU', '#FF3B30', { humidity_level: 1, humidity: null }),
  ams(1, 'A2', 'PLA', '#34C759', { humidity_level: 1, humidity: null }),
  ams(254, 'ext', 'PLA', '#FFFFFF'),
];

// `account`: the account settings on the "server"; PUT /me/settings changes them, so a reload reads them back
async function mockApi(page, { slice = null, theme = 'light', account = {} } = {}) {
  const saved = account;
  saved.theme ??= theme;
  await page.routeWebSocket('**/ws', () => {});
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname.replace(/^\/api/, '');
    if (/\.(png|jpe?g)$/.test(path)) return route.fulfill({ status: 404, body: '' });
    if (/^\/files\/\d+\/model$/.test(path))
      return route.fulfill({ body: cubeStl(), contentType: 'application/octet-stream' });
    if (path === '/printers') return route.fulfill({ json: { printers: [p1s(TOOLS)] } });
    if (path === '/files/1') {
      const f = answer(path, new Set());
      return route.fulfill({
        json: { ...f, analysis: { ...f.analysis, filaments: [{ color: '#FF3B30', type: 'TPU' }] } },
      });
    }
    if (path === '/auth/state') {
      const s = answer(path, new Set());
      return route.fulfill({ json: { ...s, user: { ...s.user, settings: { ...s.user.settings, ...saved } } } });
    }
    if (path === '/me/settings' && route.request().method() === 'PUT') {
      Object.assign(saved, route.request().postDataJSON().settings);
      return route.fulfill({ json: { settings: saved } });
    }
    if (slice && (path === '/slices' || /^\/slices\/\d+$/.test(path))) return route.fulfill({ json: slice });
    if (route.request().method() !== 'GET') return route.fulfill({ json: {} });
    return route.fulfill({ json: answer(path, new Set()) });
  });
}

const card = (page) => page.locator('#precheck');
const note = (page, id) => page.locator(`#precheck li[data-check="${id}"]`);

test('pre-check: notes with reasons, fix buttons change the setting', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 });
  await mockApi(page);
  await page.goto('/#/print/1');
  await expect(card(page)).toBeVisible();
  await expect(card(page).locator('h2')).toHaveText('Vor dem Druck: 3 Hinweise');
  await expect(note(page, 'bed:TPU:smooth')).toContainText('TPU passt nicht gut zu Glatt (PEI).');
  await expect(note(page, 'bed:TPU:smooth').locator('.why')).toContainText('Klebestift');
  await expect(note(page, 'ams:TPU')).toContainText('TPU in A1');
  await expect(note(page, 'damp:TPU')).toContainText('Das AMS mit A1 ist feucht');
  await expect(page.locator('.go .checkchip')).toHaveText('3');

  // never blocked: printing stays possible
  await expect(page.locator('.go-row button:has-text("Drucken")')).toBeEnabled();

  // the card fits the narrowest phone
  const m = await page.evaluate(() => ({ doc: document.documentElement.scrollWidth, vw: innerWidth }));
  expect(m.doc).toBeLessThanOrEqual(m.vw);

  // plate: one tap to textured
  await note(page, 'bed:TPU:smooth').getByRole('button', { name: 'Texturiert (PEI) nehmen' }).click();
  await expect(page.locator('select.inline-select')).toHaveValue('textured');
  await expect(note(page, 'bed:TPU:smooth')).toHaveCount(0);

  // TPU: external spool (PLA is loaded there, so the damp AMS and the soft filament are both gone)
  await note(page, 'ams:TPU').getByRole('button', { name: 'Externe Spule nehmen' }).click();
  await expect(card(page)).toHaveCount(0);
  await expect(page.locator('.go .checkchip')).toHaveCount(0);
});

test('pre-check: "Don\'t show again" sticks, "Show again" brings it back', async ({ page }) => {
  const account = {};
  await mockApi(page, { account });
  await page.goto('/#/print/1');
  await note(page, 'damp:TPU').getByRole('button', { name: 'Nicht mehr zeigen' }).click();
  await expect(note(page, 'damp:TPU')).toHaveCount(0);
  await expect(card(page).locator('.foot')).toContainText('1 Hinweis ausgeblendet');
  await expect(card(page).locator('h2')).toHaveText('Vor dem Druck: 2 Hinweise');

  // kept on the account (server), not in this browser
  await expect.poll(() => account.precheck_hidden).toEqual(['damp:TPU']);
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  await expect(note(page, 'ams:TPU')).toBeVisible();
  await expect(note(page, 'damp:TPU')).toHaveCount(0);

  await card(page).getByRole('button', { name: 'Wieder zeigen' }).click();
  await expect(note(page, 'damp:TPU')).toBeVisible();
  await expect(card(page).locator('.foot')).toHaveCount(0);
});

test("pre-check: Orca's own warnings after slicing, the nozzle note cannot be hidden", async ({ page }) => {
  const slice = {
    id: 77,
    status: 'done',
    printer_id: 3,
    file_id: 1,
    params: { plate: 1 },
    result: {
      seconds: 900,
      grams_total: 4.2,
      layers: 120,
      height: 24,
      warnings: [
        { code: 'nozzle_too_soft', filaments: [0], hrc: 0 },
        { code: 'orca', msg: 'bed_temperature_too_high_than_filament', error_code: '1000C001', level: 1 },
      ],
    },
  };
  await mockApi(page, { slice });
  await page.goto('/#/print/1');
  await expect(note(page, 'orca:orca_bed_hot')).toHaveCount(0); // only known after slicing
  await page.locator('.go-row button:has-text("Vorschau")').click();
  await expect(note(page, 'orca:orca_bed_hot')).toContainText('Das Bett ist heißer, als das Filament verträgt.');
  await expect(note(page, 'orca:orca_bed_hot').locator('.why')).toContainText('Tür öffnen');
  await expect(note(page, 'nozzle')).toBeVisible();
  await expect(note(page, 'nozzle').getByRole('button', { name: 'Nicht mehr zeigen' })).toHaveCount(0);
  // the summary no longer repeats it
  await expect(page.locator('.summary .err')).toHaveCount(0);
});

test('pre-check: notes switched off in Help & notes, real problems still show', async ({ page }) => {
  const slice = {
    id: 77,
    status: 'done',
    printer_id: 3,
    file_id: 1,
    params: { plate: 1 },
    result: {
      seconds: 900,
      grams_total: 4.2,
      layers: 120,
      height: 24,
      warnings: [{ code: 'nozzle_too_soft', filaments: [0], hrc: 0 }],
    },
  };
  const account = {};
  await mockApi(page, { slice, account });
  await page.goto('/#/more/hints');
  const sw = page.getByRole('switch', { name: 'Hinweise vor dem Druck zeigen' });
  await expect(sw).toHaveAttribute('aria-checked', 'true');
  await sw.click();
  await expect(sw).toHaveAttribute('aria-checked', 'false');
  await expect.poll(() => account.precheck).toBe(false);

  await page.goto('/#/print/1');
  await expect(page.locator('.go-row button:has-text("Vorschau")')).toBeVisible();
  await expect(card(page)).toHaveCount(0);
  await expect(page.locator('.go .checkchip')).toHaveCount(0);
  await page.locator('.go-row button:has-text("Vorschau")').click();
  await expect(note(page, 'nozzle')).toBeVisible();
  await expect(card(page).locator('li')).toHaveCount(1);
  await expect(card(page).locator('.foot')).toHaveCount(0);
});

test('pre-check: "Show hidden notes again" in Help & notes; notes hidden in this browser move to the account', async ({
  page,
}) => {
  const account = { precheck_hidden: ['ams:TPU'] };
  await mockApi(page, { account });
  await page.addInitScript(() => localStorage.setItem('plateful-precheck-hidden', '["damp:TPU"]'));
  await page.goto('/#/print/1');
  await expect(note(page, 'bed:TPU:smooth')).toBeVisible();
  await expect(note(page, 'damp:TPU')).toHaveCount(0);
  await expect(note(page, 'ams:TPU')).toHaveCount(0);
  await expect.poll(() => account.precheck_hidden).toEqual(['ams:TPU', 'damp:TPU']);

  await page.goto('/#/more/hints');
  const row = page.getByRole('button', { name: /Ausgeblendete wieder zeigen/ });
  await expect(row).toContainText('2');
  await row.click();
  await expect(row).toHaveCount(0);
  await expect.poll(() => account.precheck_hidden).toEqual([]);
  await page.goto('/#/print/1');
  await expect(note(page, 'damp:TPU')).toBeVisible();
  await expect(note(page, 'ams:TPU')).toBeVisible();
});
