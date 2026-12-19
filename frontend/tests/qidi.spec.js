// QIDI Box (experimental): a Plus4 with two boxes shows its eight lanes (1A … 2D) and the note that the box is
// experimental and the lane mapping is stored in the printer; the page fits a phone.
import { test, expect } from '@playwright/test';
import { answer, CAPS } from './fixtures/api.js';

const lane = (index, type, color, extra = {}) => ({
  index,
  label: `${Math.floor(index / 4) + 1}${'ABCD'[index % 4]}`,
  type,
  color,
  sub_type: null,
  vendor: 'QIDI',
  loaded: null,
  empty: !type,
  detected: !!type,
  remain: null,
  spool_id: null,
  ...extra,
});
const qidi = (changer) => ({
  id: 4,
  name: 'Plus4',
  model: 'orca:Qidi X-Plus 4 0.4 nozzle',
  protocol: 'moonraker',
  host: 'printer.invalid',
  serial: null,
  has_access_code: false,
  settings: {},
  plate_clear: true,
  power_w_default: 120,
  // the connected printer reports the box (moonraker.py capabilities())
  capabilities: changer
    ? { ...CAPS.klipper, can_remap: true, filament_system: 'qidi_box', experimental: 'qidi' }
    : CAPS.klipper,
  cameras: [],
  state: {
    status: 'idle',
    temps: { nozzle: [{ cur: 25, target: 0 }], bed: { cur: 25, target: 0 } },
    updated: 1,
    fans: {},
    skipped_objects: [],
    nozzle: null,
    changer,
    tools: changer
      ? [
          lane(0, 'PLA', '#FAFAFA', { loaded: true }),
          lane(1, 'PLA', '#FF3B30'),
          lane(2, 'PETG', '#060606'),
          lane(3, null, null),
          lane(4, 'PLA', '#34C759'),
          lane(5, null, null),
          lane(6, 'ABS', '#007AFF'),
          lane(7, 'PLA', '#FFCC00'),
        ]
      : [lane(0, null, null)],
  },
});

async function mockApi(page, printer) {
  await page.routeWebSocket('**/ws', () => {});
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname.replace(/^\/api/, '');
    if (/\.(png|jpe?g)$/.test(path)) return route.fulfill({ status: 404, body: '' });
    if (path === '/printers') return route.fulfill({ json: { printers: [printer] } });
    if (path === '/printers/4') return route.fulfill({ json: printer });
    if (route.request().method() !== 'GET') return route.fulfill({ json: {} });
    return route.fulfill({ json: answer(path.replace(/^\/printers\/4\//, '/printers/1/'), new Set()) });
  });
}

test('printer with a QIDI Box: lanes and the experimental note, fits 320 px', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 });
  await mockApi(page, qidi('qidi_box'));
  await page.goto('/#/printer/4');
  await expect(page.getByText('Die QIDI Box ist experimentell', { exact: false })).toBeVisible();
  await expect(page.getByText('bleibt im Drucker gespeichert', { exact: false }).first()).toBeVisible();
  await expect(page.getByText('2D', { exact: true }).first()).toBeAttached();
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(wide).toBeLessThanOrEqual(0);
});

test('QIDI printer without a box: no note', async ({ page }) => {
  await mockApi(page, qidi(null));
  await page.goto('/#/printer/4');
  await expect(page.getByText('Plus4').first()).toBeVisible();
  await expect(page.getByText('Die QIDI Box ist experimentell', { exact: false })).toHaveCount(0);
});
