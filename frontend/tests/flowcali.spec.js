// X1's own flow dynamics calibration: the switch at the print start only for printers with a lidar (catalog
// auto_flow), always off by default (the hint says when the slot's profile has a pressure advance); no switch for the P1S. The calibration screen tells X1 owners the printer can measure PA.
import { test, expect } from '@playwright/test';
import { answer, cubeStl, CAPS } from './fixtures/api.js';

const tool = (index, color) => ({
  index,
  label: `A${index + 1}`,
  type: 'PLA',
  color,
  sub_type: null,
  vendor: null,
  loaded: null,
  empty: false,
  remain: 80,
  spool_id: null,
});
const printerOf = (model) => ({
  id: 3,
  name: model === 'bambu_x1c' ? 'X1C' : 'P1S',
  model,
  protocol: 'bambu',
  host: 'printer.invalid',
  serial: null,
  has_access_code: false,
  settings: { plate: 'textured' },
  plate_clear: true,
  power_w_default: 120,
  capabilities: CAPS[model],
  cameras: [],
  state: {
    status: 'idle',
    temps: { nozzle: [{ cur: 25, target: 0 }], bed: { cur: 25, target: 0 } },
    updated: 1,
    fans: {},
    skipped_objects: [],
    nozzle: null,
    tools: [tool(0, '#34C759'), tool(1, '#FF3B30')],
  },
});
const MODELS = {
  bambu_x1c: {
    label: 'Bambu Lab X1 Carbon',
    machine: 'Bambu Lab X1 Carbon 0.4 nozzle',
    protocol: 'bambu',
    auto_flow: true,
    capabilities: CAPS.bambu_x1c,
    plates: ['textured', 'smooth'],
    default_plate: 'textured',
    tools: 4,
    vendor: 'BBL',
    nozzle: '0.4',
  },
  bambu_p1s: {
    label: 'Bambu Lab P1S',
    machine: 'Bambu Lab P1S 0.4 nozzle',
    protocol: 'bambu',
    auto_flow: false,
    capabilities: CAPS.bambu_p1s,
    plates: ['textured', 'smooth'],
    default_plate: 'textured',
    tools: 4,
    vendor: 'BBL',
    nozzle: '0.4',
  },
};

async function mockApi(page, { model, pa = {}, lang = 'de', bodies = [] }) {
  await page.routeWebSocket('**/ws', () => {});
  await page.route('**/api/**', async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname.replace(/^\/api/, '');
    if (/\.(png|jpe?g)$/.test(path)) return route.fulfill({ status: 404, body: '' });
    if (/^\/files\/\d+\/model$/.test(path))
      return route.fulfill({ body: cubeStl(), contentType: 'application/octet-stream' });
    if (path === '/printers') return route.fulfill({ json: { printers: [printerOf(model)] } });
    if (path === '/calibrations/pressure-advance')
      return route.fulfill({ json: { auto_flow: MODELS[model].auto_flow, tools: pa } });
    if (req.method() === 'POST' && path === '/slices') bodies.push(req.postDataJSON());
    if (req.method() !== 'GET') return route.fulfill({ json: {} });
    let body = answer(path, new Set());
    if (path === '/catalog') body = { ...body, models: { ...body.models, ...MODELS } };
    if (path === '/calibrations/tests') {
      body = {
        ...body,
        printer: { ...body.printer, id: 3, model, flavor: 'bambu', bambu: true, auto_flow: MODELS[model].auto_flow },
      };
    }
    const text = JSON.stringify(body).replaceAll('"language":"de"', `"language":"${lang}"`);
    return route.fulfill({ contentType: 'application/json', body: text });
  });
}

const flowSwitch = (page, name) => page.getByRole('switch', { name, exact: true });

async function openMore(page) {
  const more = page.locator('.morebtn');
  if ((await more.getAttribute('aria-expanded')) !== 'true') await more.click();
}

test.use({ viewport: { width: 320, height: 640 }, isMobile: true, hasTouch: true });

test('X1C ohne kalibrierten PA: Schalter aus', async ({ page }) => {
  await mockApi(page, { model: 'bambu_x1c', pa: { 0: false, 1: false } });
  await page.goto('/#/print/1');
  await openMore(page);
  const sw = flowSwitch(page, 'Flow Dynamics vom Drucker messen lassen');
  await expect(sw).toHaveAttribute('aria-checked', 'false');
  await expect(page.getByText('Der Drucker misst Pressure Advance vor dem Druck selbst')).toBeVisible();
  const w = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(w).toBeLessThanOrEqual(0);
});

test('X1C mit kalibriertem PA im Slot: Schalter aus, von Hand wieder an', async ({ page }) => {
  await mockApi(page, { model: 'bambu_x1c', pa: { 0: true, 1: true }, lang: 'en' });
  await page.goto('/#/print/1');
  await openMore(page);
  const sw = flowSwitch(page, 'Let the printer measure flow dynamics');
  await expect(sw).toHaveAttribute('aria-checked', 'false');
  await expect(page.getByText('the filament profile already has a calibrated pressure advance')).toBeVisible();
  await sw.click();
  await expect(sw).toHaveAttribute('aria-checked', 'true');
});

test('P1S: kein Schalter', async ({ page }) => {
  await mockApi(page, { model: 'bambu_p1s' });
  await page.goto('/#/print/1');
  await openMore(page);
  await expect(page.getByRole('switch', { name: 'Bett vorher vermessen', exact: true })).toBeVisible();
  await expect(flowSwitch(page, 'Flow Dynamics vom Drucker messen lassen')).toHaveCount(0);
});

test('Kalibrieren: Hinweis nur beim X1C', async ({ page }) => {
  await mockApi(page, { model: 'bambu_x1c' });
  await page.goto('/#/more/calibrate?printer=3&tool=0');
  await expect(page.getByText('Dein X1C kann PA selbst messen')).toBeVisible();
  await page.unrouteAll({ behavior: 'ignoreErrors' });
  await mockApi(page, { model: 'bambu_p1s' });
  await page.goto('/#/more/calibrate?printer=3&tool=1');
  await expect(page.getByText(/Pressure|Ecken/).first()).toBeVisible();
  await expect(page.getByText('Dein X1C kann PA selbst messen')).toHaveCount(0);
});
