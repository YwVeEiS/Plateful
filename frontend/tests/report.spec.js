// "What does this message mean?" (B2): the printer card shows the explained message instead of the code,
// "What to do?" opens steps and the wiki link. Phone and desktop, nothing sticks out.
import { test, expect } from '@playwright/test';
import { answer } from './fixtures/api.js';

const HMS = '03000200_00010001';
const hmsText = 'Die Düsentemperatur ist abnormal; Das Heizelement hat möglicherweise einen Kurzschluss.';

function withState(p, state) {
  return { ...p, state: { ...p.state, ...state } };
}

async function mockApi(page) {
  const base = answer('/printers', new Set()).printers;
  const bambu = withState(base[1], { status: 'paused', error: null, message: HMS, progress: 0.42, remaining: 3000 });
  const klipper = withState(base[0], {
    status: 'error',
    error: 'Heater extruder not heating at expected rate',
    message: null,
    stage: null,
    refills: [],
    refill: null,
  });
  const printers = [klipper, bambu, base[2]];
  const explain = {
    1: {
      items: [{ kind: 'klipper', key: 'heater_not_heating', params: { heater: 'extruder' }, raw: klipper.state.error }],
    },
    2: {
      items: [
        {
          kind: 'hms',
          code: '0300020000010001',
          display: '0300_0200_0001_0001',
          text: hmsText,
          topic: 'nozzle_heater',
          wiki: 'https://e.bambulab.com/index.php?e=0300020000010001&s=device_hms&lang=de',
        },
      ],
    },
  };
  await page.routeWebSocket('**/ws', () => {});
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname.replace(/^\/api/, '');
    if (/\.(png|jpe?g)$/.test(path)) return route.fulfill({ status: 404, body: '' });
    if (route.request().method() !== 'GET') return route.fulfill({ json: {} });
    if (path === '/printers') return route.fulfill({ json: { printers } });
    const m = /^\/printers\/(\d+)(\/explain)?$/.exec(path);
    if (m && m[2]) return route.fulfill({ json: explain[m[1]] ?? { items: [] } });
    if (m) return route.fulfill({ json: printers.find((p) => p.id === Number(m[1])) });
    return route.fulfill({ json: answer(path, new Set()) });
  });
}

async function fits(page) {
  return page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth);
}

for (const [name, size] of [
  ['phone', { width: 360, height: 780 }],
  ['desktop', { width: 1280, height: 900 }],
]) {
  test(`printer card explains the message (${name})`, async ({ page }, info) => {
    await page.setViewportSize(size);
    await mockApi(page);
    await page.goto('/#/');
    const bambu = page.locator('.card', { hasText: hmsText });
    await expect(bambu.locator('.stage.err')).toHaveText(hmsText);
    await expect(page.locator('.card').filter({ hasText: '0300-0200' }).locator('.stage')).toHaveCount(0);
    await bambu.locator('button.what').click();
    await expect(bambu.locator('.what-body li')).toHaveCount(3);
    await expect(bambu.locator('a.wiki')).toHaveAttribute('href', /e=0300020000010001/);
    await expect(bambu.locator('.report-code')).toHaveText('Code 0300-0200-0001-0001');

    const klipper = page.locator('.card', { hasText: 'Düse heizt nicht schnell genug' });
    await expect(klipper.locator('.stage.err')).toHaveText(
      'Düse heizt nicht schnell genug. Zur Sicherheit hat der Drucker abgeschaltet.',
    );
    await klipper.locator('button.what').click();
    await expect(klipper.locator('a.wiki')).toHaveCount(0);
    await expect(klipper.locator('.report-code')).toContainText('Heater extruder not heating');
    expect(await fits(page)).toBe(true);
    await page.screenshot({ path: info.outputPath(`cards-${name}.png`), fullPage: true });

    // printer page
    await page.goto('/#/printer/2');
    await page.locator('button.what').click();
    await expect(page.locator('.what-body li').first()).toBeVisible();
    expect(await fits(page)).toBe(true);
    await page.screenshot({ path: info.outputPath(`printer-${name}.png`), fullPage: true });
  });
}

test('unknown message stays raw text', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 });
  await mockApi(page);
  await page.route('**/api/printers/1/explain*', (r) =>
    r.fulfill({ json: { items: [{ kind: 'unknown', raw: 'Something odd' }] } }),
  );
  await page.route('**/api/printers', async (r) => {
    const base = answer('/printers', new Set()).printers;
    r.fulfill({
      json: {
        printers: [
          withState(base[0], {
            status: 'error',
            error: 'Something odd',
            message: null,
            stage: null,
            refills: [],
            refill: null,
          }),
        ],
      },
    });
  });
  await page.goto('/#/');
  await expect(page.locator('.card .stage.err')).toHaveText('Something odd');
  await expect(page.locator('button.what')).toHaveCount(0);
});
