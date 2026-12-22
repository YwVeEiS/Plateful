// Filament colours in the layer preview (components/LayerView.svelte, lib/layerColors.js): a switch on the view,
// filament colours by default for multi-colour prints, the choice remembered, a legend with colour, material and slot
// taken from the slot each filament is mapped to (not from the G-code).
import { test, expect } from '@playwright/test';
import { answer, cubeStl } from './fixtures/api.js';

const slice = {
  id: 77,
  status: 'done',
  printer_id: 1,
  file_id: 1,
  params: { plate: 1 },
  result: { seconds: 900, grams_total: 4.2, layers: 20, height: 4, duration: 3 },
};

// layers.bin (format PLL2, backend/app/engine/layers.py): a square per layer, tools as given,
// G-code colours deliberately different from the spools'
function layersBin(toolsPerLayer, gcodeColors = ['#00AE42', '#F2F2F2']) {
  const L = toolsPerLayer.length;
  const N = L * 4;
  const off = 12 + 8 * L;
  const buf = Buffer.alloc(off + 10 * N + 1 + 3 * gcodeColors.length);
  buf.write('PLL2', 0, 'latin1');
  buf.writeUInt32LE(L, 4);
  buf.writeUInt32LE(N, 8);
  const sq = [
    [100, 100, 150, 100],
    [150, 100, 150, 150],
    [150, 150, 100, 150],
    [100, 150, 100, 100],
  ];
  for (let l = 0; l < L; l++) {
    buf.writeFloatLE(0.2 * (l + 1), 12 + 8 * l);
    buf.writeUInt32LE(4 * l, 16 + 8 * l);
    for (let k = 0; k < 4; k++) {
      const i = 4 * l + k;
      sq[k].forEach((v, j) => buf.writeInt16LE(v * 100, off + 8 * i + 2 * j));
      buf.writeUInt8(k % 2, off + 8 * N + i); // outer / inner wall
      buf.writeUInt8(toolsPerLayer[l], off + 9 * N + i);
    }
  }
  const c = off + 10 * N;
  buf.writeUInt8(gcodeColors.length, c);
  gcodeColors.forEach((h, i) => Buffer.from(h.slice(1), 'hex').copy(buf, c + 1 + 3 * i));
  return buf;
}

async function mockApi(page, bin) {
  await page.routeWebSocket('**/ws', () => {});
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname.replace(/^\/api/, '');
    if (/\.(png|jpe?g)$/.test(path)) return route.fulfill({ status: 404, body: '' });
    if (/^\/files\/\d+\/model$/.test(path))
      return route.fulfill({ body: cubeStl(), contentType: 'application/octet-stream' });
    if (/^\/slices\/\d+\/layers\.bin$/.test(path))
      return route.fulfill({ body: bin, contentType: 'application/octet-stream' });
    if (path === '/slices' || /^\/slices\/\d+$/.test(path)) return route.fulfill({ json: slice });
    if (route.request().method() !== 'GET') return route.fulfill({ json: {} });
    return route.fulfill({ json: answer(path, new Set()) });
  });
}

async function preview(page) {
  await page.goto('/#/print/1');
  await page.locator('.go-row button:has-text("Vorschau")').click();
  const sw = page.getByRole('radiogroup', { name: 'Färben nach' });
  await sw.waitFor();
  return sw;
}

const multi = layersBin(Array.from({ length: 20 }, (_, l) => (l < 10 ? 0 : 1)));
const single = layersBin(
  Array.from({ length: 20 }, () => 0),
  ['#00AE42'],
);
const rgb = (h) => `rgb(${[1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16)).join(', ')})`;

test('multi-colour: filament colours of the mapped slots, legend, switch on the view', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 });
  await mockApi(page, multi);
  const sw = await preview(page);
  await expect(sw.getByRole('radio', { name: 'Filament' })).toHaveAttribute('aria-checked', 'true');

  // the switch sits on the 3D view, inside the screen
  const v = await page.locator('.view:has(.modes)').boundingBox();
  const s = await sw.boundingBox();
  expect(s.y).toBeGreaterThanOrEqual(v.y);
  expect(s.y + s.height).toBeLessThanOrEqual(v.y + v.height);
  expect(s.x + s.width).toBeLessThanOrEqual(320);

  // red file colour → slot 1 (red), blue → slot 3 (blue): colours from the slots, not the G-code's green/white
  const items = page.locator('.legend.fil > span');
  await expect(items).toHaveCount(2);
  await expect(items.nth(0)).toContainText('PLA');
  await expect(items.nth(0)).toContainText('Slot 1');
  await expect(items.nth(1)).toContainText('Slot 3');
  await expect(items.nth(0).locator('i')).toHaveCSS('background-color', rgb('#FF3B30'));
  await expect(items.nth(1).locator('i')).toHaveCSS('background-color', rgb('#007AFF'));
  const doc = await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
  expect(doc).toBe(true);

  // features: their own legend instead
  await sw.getByRole('radio', { name: 'Bereiche' }).click();
  await expect(items).toHaveCount(0);
  await expect(page.locator('.legend')).toContainText('Außenwand');
});

test('the choice is remembered, separately for single- and multi-colour prints', async ({ page }) => {
  await mockApi(page, multi);
  let sw = await preview(page);
  await sw.getByRole('radio', { name: 'Bereiche' }).click();
  await page.reload();
  sw = await preview(page);
  await expect(sw.getByRole('radio', { name: 'Bereiche' })).toHaveAttribute('aria-checked', 'true');

  // a single-colour print still starts with the features
  await page.unroute('**/api/**');
  await mockApi(page, single);
  await page.reload();
  sw = await preview(page);
  await expect(sw.getByRole('radio', { name: 'Bereiche' })).toHaveAttribute('aria-checked', 'true');
  await sw.getByRole('radio', { name: 'Filament' }).click();
  await expect(page.locator('.legend.fil')).toHaveCount(0); // one filament: no legend
  await page.reload();
  sw = await preview(page);
  await expect(sw.getByRole('radio', { name: 'Filament' })).toHaveAttribute('aria-checked', 'true');
  const stored = await page.evaluate(() => JSON.parse(localStorage.getItem('plateful-layer-colors')));
  expect(stored).toEqual({ multi: 'type', single: 'tool' });
});
