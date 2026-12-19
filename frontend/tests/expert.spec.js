// Experienced mode (Help & notes): per account, hides the help for beginners (ⓘ, purpose chips, learning card,
// tips of the pre-print check), while real problems and Orca's warnings still show. Off by default.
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
async function mockApi(page, { slice = null, theme = 'light', account = {}, printers = null } = {}) {
  const saved = account;
  saved.theme ??= theme;
  await page.routeWebSocket('**/ws', () => {});
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname.replace(/^\/api/, '');
    if (/\.(png|jpe?g)$/.test(path)) return route.fulfill({ status: 404, body: '' });
    if (/^\/files\/\d+\/model$/.test(path))
      return route.fulfill({ body: cubeStl(), contentType: 'application/octet-stream' });
    if (path === '/printers' && printers) return route.fulfill({ json: { printers } });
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

test('expert: off by default, help and tips show', async ({ page }) => {
  await mockApi(page, { slice });
  await page.goto('/#/more/hints');
  await expect(page.getByRole('switch', { name: 'Hilfen für Einsteiger ausblenden' })).toHaveAttribute(
    'aria-checked',
    'false',
  );
  await page.goto('/#/print/1');
  await expect(card(page)).toBeVisible();
  await expect(note(page, 'damp:TPU')).toBeVisible();
  await expect(page.locator('.purpose')).toBeVisible();
  await expect(page.locator('button[data-help]').first()).toBeVisible();
  await page.goto('/#/printers');
  await expect(page.locator('section.learn')).toBeVisible();
});

for (const theme of ['light', 'dark']) {
  test(`expert: switched on in Help & notes hides the help, real problems stay (${theme})`, async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 640 });
    const account = {};
    await mockApi(page, { slice, account, theme });
    await page.goto('/#/more/hints');
    const sw = page.getByRole('switch', { name: 'Hilfen für Einsteiger ausblenden' });
    await sw.click();
    await expect(sw).toHaveAttribute('aria-checked', 'true');
    await expect.poll(() => account.expert).toBe(true);
    // the notes switch itself keeps its value, its footer says the tips are hidden
    await expect(page.getByRole('switch', { name: 'Hinweise vor dem Druck zeigen' })).toHaveAttribute(
      'aria-checked',
      'true',
    );
    await expect(page.getByText('Im erfahrenen Modus sind die Tipps ausgeblendet.', { exact: false })).toBeVisible();
    const over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(over).toBeLessThanOrEqual(0);

    await page.goto('/#/print/1');
    await expect(page.locator('.go-row button:has-text("Vorschau")')).toBeVisible();
    await expect(page.locator('.purpose')).toHaveCount(0);
    await expect(page.locator('button[data-help]')).toHaveCount(0);
    await expect(note(page, 'damp:TPU')).toHaveCount(0);
    await expect(note(page, 'bed:TPU:smooth')).toHaveCount(0);
    await page.locator('.go-row button:has-text("Vorschau")').click();
    await expect(note(page, 'nozzle')).toBeVisible();
    await expect(note(page, 'orca:orca_bed_hot')).toBeVisible();
    await expect(card(page).locator('li')).toHaveCount(2);
  });
}

test('expert: no learning card on the printer page, First steps stays under More', async ({ page }) => {
  await mockApi(page, { account: { expert: true } });
  await page.goto('/#/printers');
  await expect(page.locator('.card, article').first()).toBeVisible();
  await expect(page.locator('section.learn')).toHaveCount(0);
  await page.goto('/#/more/learn');
  await expect(page.locator('h1').first()).toBeVisible();
});
