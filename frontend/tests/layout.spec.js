// The page is never wider than the screen: in phone widths with overlong names (120 characters,
// no spaces) every page and the main sheets must fit, document.scrollWidth <= clientWidth.
// Bars that scroll on purpose (plate bar) scroll inside themselves, not the page.
import { test, expect } from '@playwright/test';
import { answer, cubeStl, onboarding, onboardingPost, requesterState, troubleFeedback } from './fixtures/api.js';

const WIDTHS = [
  { width: 320, height: 640 },
  { width: 360, height: 780 },
  { width: 375, height: 812 },
  { width: 412, height: 915 },
];

// every page of the app (hash routes, see App.svelte)
const PAGES = [
  '/',
  '/printer/1',
  '/printer/2',
  '/print',
  '/print/1',
  '/print/1?wish=1',
  '/print/1?pool=1',
  '/queue',
  '/library',
  '/wishes',
  '/search?q=Sehr_langer_Dateiname',
  '/more',
  '/more/account',
  '/more/notifications',
  '/more/tokens',
  '/more/accounts',
  '/more/spools',
  '/more/stats',
  '/more/materials',
  '/more/materials?m=PET-CF',
  '/more/timelapses',
  '/more/timelapses?job=1',
  '/more/profiles',
  '/more/profiles/1',
  '/more/calibrate',
  '/more/calibrate?printer=1&tool=0',
  '/more/calibrate/1',
  '/more/calibrate/2',
  '/more/calibrate/3',
  '/more/calibrate/4',
  '/more/calibrate/5',
  '/more/calibrate/6',
  '/more/calibrate/7',
  '/more/calibrate/8',
  '/more/calibrate/10',
  '/more/calibrate/11',
  '/more/calibrate/12',
  '/more/learn',
  '/more/appearance',
  '/more/hints',
  '/more/users',
  '/more/instance',
  '/more/about',
  '/setup',
];

const missing = new Set();

async function mockApi(page) {
  await page.routeWebSocket('**/ws', () => {}); // live channel: stays open, sends nothing
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname.replace(/^\/api/, '');
    if (/\.(png|jpe?g)$/.test(path)) return route.fulfill({ status: 404, body: '' });
    if (/^\/files\/\d+\/model$/.test(path)) {
      return route.fulfill({ body: cubeStl(), contentType: 'application/octet-stream' });
    }
    if (route.request().method() !== 'GET') return route.fulfill({ json: {} });
    return route.fulfill({ json: answer(path, missing) });
  });
}

/** Width check for the page and (if open) the sheet: lists what sticks out, for the error message. */
async function overflow(page) {
  return page.evaluate(() => {
    const doc = document.documentElement;
    const vw = doc.clientWidth;
    // what sticks out first (its parent still fits); fixed bars stretch with the page and are left out
    const fixed = (el) => {
      for (let e = el; e && e !== document.body; e = e.parentElement) {
        if (getComputedStyle(e).position === 'fixed') return true;
      }
      return false;
    };
    const wide = [];
    for (const el of document.querySelectorAll('main *, dialog[open] *')) {
      const r = el.getBoundingClientRect();
      const pr = el.parentElement.getBoundingClientRect();
      if (r.width && r.right > vw + 1 && pr.right <= vw + 1 && !el.closest('.plates') && !fixed(el)) {
        wide.push(
          `${el.tagName.toLowerCase()}.${[...el.classList].filter((c) => !c.startsWith('svelte-')).join('.')} right=${Math.round(r.right)}`,
        );
      }
    }
    // content that spills out of its box (cut off by a card or overlapping its neighbour)
    const spill = [];
    for (const el of document.querySelectorAll('main *, dialog[open] *')) {
      if (el.closest('.plates, svg, canvas') || el.scrollWidth <= el.clientWidth + 8 || !el.clientWidth) continue;
      const cs = getComputedStyle(el);
      if (cs.overflowX !== 'visible' || cs.display === 'inline') continue;
      spill.push(
        `${el.tagName.toLowerCase()}.${[...el.classList].filter((c) => !c.startsWith('svelte-')).join('.')} ${el.scrollWidth}>${el.clientWidth}`,
      );
    }
    const sheets = [...document.querySelectorAll('dialog[open] .body')].map((b) => b.scrollWidth - b.clientWidth);
    return {
      scrollWidth: doc.scrollWidth,
      clientWidth: vw,
      sheetOver: Math.max(0, ...sheets),
      wide: wide.slice(0, 8),
      spill: spill.slice(0, 8),
    };
  });
}

async function expectFits(page, what) {
  // measure without the global clip on html/body (app.css): otherwise it would hide what sticks out
  await page.addStyleTag({ content: 'html, body { overflow-x: visible !important; }' });
  // scroll right as far as possible: if the page is wider, scrollX moves
  await page.evaluate(() => window.scrollTo(10000, 0));
  const o = await overflow(page);
  const scrollX = await page.evaluate(() => window.scrollX);
  const info = `${what}: ${JSON.stringify(o)} scrollX=${scrollX}`;
  expect(o.scrollWidth, info).toBeLessThanOrEqual(o.clientWidth);
  expect(scrollX, info).toBe(0);
  expect(o.sheetOver, info).toBe(0);
  expect(o.spill, info).toEqual([]);
}

for (const size of WIDTHS) {
  test.describe(`${size.width} px`, () => {
    test.use({ viewport: size });

    for (const path of PAGES) {
      test(`page ${path}`, async ({ page }) => {
        const errors = [];
        page.on('pageerror', (e) => errors.push(e.message));
        await mockApi(page);
        await page.goto(`/#${path}`);
        await page.locator('main.main').waitFor();
        await page.waitForLoadState('networkidle');
        await page.waitForTimeout(300);
        await expectFits(page, path);
        expect(errors, `${path}: JS errors`).toEqual([]);
      });
    }

    // the main sheets: page, button that opens it
    const SHEETS = [
      ['/library', 'button.more'],
      ['/', 'button.tool'],
      ['/', 'button.gear'],
      ['/', '.card button:has-text("Abbrechen")'],
      ['/printer/1', 'button.tool'],
      ['/printer/1', 'button:has-text("Letzte Treffer")'],
      ['/printer/1', 'button.open:has-text("Druckbett reinigen")'],
      ['/printer/1', 'button.open:has-text("Hotend getauscht")'],
      ['/printer/1', '.banner button:has-text("Ansehen")'],
      ['/print', '.samples button'],
      ['/more/timelapses', 'button.card'],
      ['/print/1?pool=1', 'button:has-text("Nur auf")'],
      ['/print/1?pool=1', '.right button:has-text("Farbe")'],
    ];
    for (const [path, button] of SHEETS) {
      test(`sheet ${path} ${button}`, async ({ page }) => {
        const errors = [];
        page.on('pageerror', (e) => errors.push(e.message));
        await mockApi(page);
        await page.goto(`/#${path}`);
        await page.locator(button).first().click();
        await page.locator('dialog[open]').first().waitFor();
        await page.waitForTimeout(400);
        await expectFits(page, `sheet ${path} ${button}`);
        expect(errors, 'JS errors').toEqual([]);
      });
    }

    // family mode: what a wish account sees (wishes, finding, wishing, library, more) and the decline sheet
    for (const path of ['/wishes', '/print', '/print/1', '/library', '/more', '/more/notifications']) {
      test(`wish account ${path}`, async ({ page }) => {
        const errors = [];
        page.on('pageerror', (e) => errors.push(e.message));
        await mockApi(page);
        await page.route('**/api/auth/state', (route) => route.fulfill({ json: requesterState }));
        await page.goto(`/#${path}`);
        await page.locator('main.main').waitFor();
        await page.waitForLoadState('networkidle');
        if (path === '/print/1') {
          await page.locator('button:has-text("Farbe wählen")').click();
          await page.locator('button.dot').first().click();
        }
        await page.waitForTimeout(300);
        await expectFits(page, `wish account ${path}`);
        expect(errors, `${path}: JS errors`).toEqual([]);
      });
    }

    test('wishes: decline sheet', async ({ page }) => {
      await mockApi(page);
      await page.goto('/#/wishes');
      await page.locator('.card button:has-text("Ablehnen")').first().click();
      await page.locator('dialog[open]').first().waitFor();
      await page.waitForTimeout(400);
      await expectFits(page, 'decline sheet');
    });

    // setup assistant: every step with long names (search → connect via the first hit)
    for (const step of ['search', 'check', 'plate', 'test', 'done']) {
      test(`setup step ${step}`, async ({ page }) => {
        const errors = [];
        page.on('pageerror', (e) => errors.push(e.message));
        await mockApi(page);
        await page.route(/\/api\/(onboarding|printers\/discover|samples\/[^/]+|slices)$/, (route) => {
          const path = new URL(route.request().url()).pathname.replace(/^\/api/, '');
          if (route.request().method() === 'GET')
            return route.fulfill({ json: path === '/onboarding' ? onboarding(step) : answer(path) });
          return route.fulfill({ json: onboardingPost(path) });
        });
        await page.goto('/#/setup');
        await page.locator('.wizard .ob-title').waitFor();
        await page.waitForLoadState('networkidle');
        await page.waitForTimeout(300);
        await expectFits(page, `setup ${step}`);
        if (step === 'search') {
          await page.locator('.wizard button.row').first().click(); // Bambu with LAN mode off: instructions first
          await page.locator('.wizard img[src$="bambu-lan.svg"]').waitFor();
          await expectFits(page, 'setup connect lan');
          await page.locator('.wizard button:has-text("Erledigt")').click();
          await page.locator('.wizard img[src$="bambu-code.svg"]').waitFor();
          await expectFits(page, 'setup connect code');
        }
        if (step === 'test') {
          await page.getByRole('button', { name: 'Drucken', exact: true }).click();
          await page.locator('dialog[open]').waitFor();
          await expectFits(page, 'setup plate question');
        }
        expect(errors, 'JS errors').toEqual([]);
      });
    }

    test('toast with a long name', async ({ page }) => {
      await mockApi(page);
      await page.goto('/#/library');
      await page.locator('button.more').first().click();
      await page.locator('dialog[open] button:has-text("Aus der Bibliothek löschen")').click();
      await page.locator('dialog[open] button:has-text("Löschen")').last().click();
      const toast = page.locator('.toast').first();
      await toast.waitFor();
      const box = await toast.boundingBox();
      expect(box.x).toBeGreaterThanOrEqual(0);
      expect(box.x + box.width).toBeLessThanOrEqual(size.width);
      await expectFits(page, 'toast');
    });

    test('library: filter chips and model history', async ({ page }) => {
      const errors = [];
      page.on('pageerror', (e) => errors.push(e.message));
      await mockApi(page);
      await page.goto('/#/library');
      await page.locator('.chip').nth(3).click();
      await page.locator('button.star').first().click();
      await expectFits(page, 'library chips');
      await page.locator('button.more').first().click();
      await page.locator('dialog[open] button:has-text("Verlauf")').click();
      await page.locator('dialog[open] .item').first().waitFor();
      await page.waitForTimeout(400);
      await expectFits(page, 'model history');
      expect(errors, 'JS errors').toEqual([]);
    });

    test('print failed help: pictures, question, suggestion, hint on the print page', async ({ page }) => {
      const errors = [];
      page.on('pageerror', (e) => errors.push(e.message));
      await mockApi(page);
      await page.route(/\/api\/jobs\/\d+\/feedback$/, (route) =>
        route.request().method() === 'POST'
          ? route.fulfill({ json: { feedback: troubleFeedback } })
          : route.fulfill({ json: { feedback: null } }),
      );
      await page.goto('/#/more/stats');
      await expect(page.locator('.badge.bad').first()).toBeAttached();
      await page.locator('button.trouble').first().click();
      await page.locator('dialog[open] .grid img').first().waitFor();
      await page.waitForTimeout(400);
      await expectFits(page, 'trouble pictures');
      for (const n of ['Fäden', 'Ecken heben sich', 'Schichten verschoben'])
        await page.locator(`dialog[open] .card:has-text("${n}")`).click();
      await page.locator('dialog[open] button:has-text("Weiter")').click();
      await page.locator('dialog[open] .answer').first().click();
      await expectFits(page, 'trouble question');
      await page.locator('dialog[open] button:has-text("Weiter")').click();
      await page.locator('dialog[open] .sug').nth(2).waitFor();
      await page.waitForTimeout(300);
      await expect(page.locator('dialog[open] .change strong').first()).toContainText('0,8 mm → 1,2 mm');
      await expectFits(page, 'trouble suggestion');
      await page.goto('/#/print/1');
      await page.locator('.next').waitFor();
      await expect(page.locator('.next')).toContainText('Rand (Brim): Automatisch → An');
      await expectFits(page, 'trouble hint');
      expect(errors, 'JS errors').toEqual([]);
    });

    test('toolchanger: the card shows the active nozzle only, the heater list every nozzle', async ({ page }) => {
      const errors = [];
      page.on('pageerror', (e) => errors.push(e.message));
      await mockApi(page);
      await page.goto('/#/printer/1'); // U1 fixture: four nozzles, tool 2 active
      const temps = page.locator('.temps').first();
      await temps.waitFor();
      await expect(temps.locator('[data-temp^="nozzle"]')).toHaveCount(1);
      await expect(temps.locator('[data-temp="nozzle1"]')).toContainText('Düse 2');
      await expect(temps.locator('[data-temp="nozzle1"]')).toContainText('215° / 215°');
      await expect(temps.locator('[data-temp="nozzle1"] .dot')).toHaveCSS('background-color', 'rgb(52, 199, 89)');
      await expect(temps.locator('[data-temp="bed"]')).toBeVisible();
      for (const n of [1, 2, 3, 4])
        await expect(page.getByText(`Düse ${n}`, { exact: true })).toHaveCount(n === 2 ? 2 : 1);
      await expectFits(page, 'toolchanger temps');
      // one nozzle (P1S): as before, no colour dot
      await page.goto('/#/printer/2');
      await page.locator('.temps').first().waitFor();
      await expect(page.locator('.temps').first().locator('.dot')).toHaveCount(0);
      expect(errors, 'JS errors').toEqual([]);
    });

    test('statistics with electricity cost and printer power', async ({ page }) => {
      const errors = [];
      page.on('pageerror', (e) => errors.push(e.message));
      await mockApi(page);
      await page.goto('/#/more/stats');
      await page.locator('.legend').waitFor();
      await expect(page.locator('.tile .split').first()).toContainText('Strom');
      await expect(page.locator('.stack .pw').first()).toBeAttached();
      await expectFits(page, 'stats electricity');
      await page.goto('/#/printer/1');
      await page.locator('button[aria-label="Drucker-Einstellungen"]').first().click();
      await page.locator('dialog[open] input[placeholder="120"]').waitFor();
      await expectFits(page, 'printer power');
      expect(errors, 'JS errors').toEqual([]);
    });

    // phones (one column): the print page scrolls as a whole and the title moves into the bar, as on
    // every page; only the two-column layout keeps the window still (see below)
    for (const path of ['/printer/1', '/print/1', '/more/profiles/1']) {
      test(`bar title ${path} does not run under the buttons`, async ({ page }) => {
        await mockApi(page);
        await page.goto(`/#${path}`);
        await page.locator('.bar-title').waitFor({ state: 'attached' });
        await page.waitForLoadState('networkidle');
        await page.evaluate(() => {
          document.body.style.paddingBottom = '2000px'; // short pages must scroll too
          window.scrollTo(0, 400);
        });
        await page.locator('.bar-title.visible').waitFor();
        const r = await page.evaluate(() => {
          const box = (sel) => document.querySelector(sel)?.getBoundingClientRect();
          const title = box('.bar-title');
          const back = box('.back');
          const actions = [...document.querySelectorAll('.bar-actions > *')].map((e) => e.getBoundingClientRect());
          return {
            title: [title.left, title.right],
            back: back ? back.right : null,
            actions: actions.length ? Math.min(...actions.map((a) => a.left)) : null,
            vw: document.documentElement.clientWidth,
          };
        });
        if (r.back != null) expect(r.title[0]).toBeGreaterThanOrEqual(r.back - 1);
        if (r.actions != null) expect(r.title[1]).toBeLessThanOrEqual(r.actions + 1);
        expect(r.title[1]).toBeLessThanOrEqual(r.vw);
      });
    }

    test('plate bar scrolls inside itself', async ({ page }) => {
      await mockApi(page);
      await page.goto('/#/print/1');
      const bar = page.locator('.plates').first();
      await bar.waitFor();
      const m = await bar.evaluate((el) => {
        el.scrollLeft = 10000;
        return { sw: el.scrollWidth, cw: el.clientWidth, left: el.scrollLeft };
      });
      expect(m.sw).toBeGreaterThan(m.cw); // 8 plates do not fit next to each other
      expect(m.left).toBeGreaterThan(0); // … and the bar scrolls
      await expectFits(page, 'plate bar');
      // the action bar below: every button shows its whole label
      const cut = await page.locator('.go-row > .btn').evaluateAll((bs) =>
        bs
          .filter((b) => {
            const r = b.getBoundingClientRect();
            const l = (b.querySelector('.label') ?? b).getBoundingClientRect();
            return l.left < r.left - 1 || l.right > r.right + 1;
          })
          .map((b) => b.textContent.trim()),
      );
      expect(cut).toEqual([]);
    });
  });
}

// print page in two columns (Mac, desktop, tablet across): the window does not scroll, the plate stays
// where it is, only the settings column scrolls inside itself
for (const viewport of [
  { width: 1024, height: 700 },
  { width: 1280, height: 800 },
  { width: 1920, height: 1080 },
]) {
  test.describe(`print page ${viewport.width}×${viewport.height}`, () => {
    test.use({ viewport, isMobile: false, hasTouch: false });

    test('only the settings column scrolls', async ({ page }) => {
      const errors = [];
      page.on('pageerror', (e) => errors.push(e.message));
      await mockApi(page);
      await page.goto('/#/print/1');
      await page.locator('.right').waitFor();
      await page.waitForLoadState('networkidle');
      await page.waitForTimeout(300);
      const top = () => page.evaluate(() => document.querySelector('.left .view').getBoundingClientRect().top);
      const before = await top();
      const right = page.locator('.right');
      const box = await right.boundingBox();
      await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
      await page.mouse.wheel(0, 3000);
      await page.waitForTimeout(300);
      const r = await page.evaluate(() => {
        const doc = document.scrollingElement;
        const right = document.querySelector('.right');
        window.scrollTo(0, 10000);
        return {
          scrollY: window.scrollY,
          docOver: doc.scrollHeight - doc.clientHeight,
          rightOver: right.scrollHeight - right.clientHeight,
          rightTop: right.scrollTop,
          goBottom: document.querySelector('.go').getBoundingClientRect().bottom,
          vh: innerHeight,
        };
      });
      expect(r.scrollY, JSON.stringify(r)).toBe(0);
      expect(r.docOver, JSON.stringify(r)).toBeLessThanOrEqual(0);
      if (viewport.width < 1900) {
        expect(r.rightOver).toBeGreaterThan(0); // the fixture has more settings than fit …
        expect(r.rightTop).toBeGreaterThan(0); // … and the wheel scrolls them
      }
      expect(r.goBottom).toBeLessThanOrEqual(r.vh); // print buttons visible without scrolling
      expect(await top()).toBe(before);
      await expect(page.locator('.bar-title.visible')).toHaveCount(0);
      await expectFits(page, `print page ${viewport.width}`);
      expect(errors, 'JS errors').toEqual([]);
    });
  });
}

test('global clip is active', async ({ page }) => {
  await mockApi(page);
  await page.goto('/#/');
  await page.locator('main.main').waitFor();
  const o = await page.evaluate(() => [
    getComputedStyle(document.documentElement).overflowX,
    getComputedStyle(document.body).overflowX,
  ]);
  expect(o).toEqual(['clip', 'clip']);
});

test.afterAll(() => {
  if (missing.size) console.log('API paths without fixture:', [...missing].sort().join(', '));
});
