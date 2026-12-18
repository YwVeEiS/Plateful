// Long file and model names (components/Name.svelte): on phones (320, 390 px) and the desktop every name
// takes at most its lines (2, or 1 cut in the middle), keeps the full name in the tooltip, and a tap on
// a cut name shows it whole. Once with the fixture's names without spaces, once with a typical long name.
import { test, expect } from '@playwright/test';
import { answer, cubeStl, LONG } from './fixtures/api.js';

const EXAMPLE = 'Super_Long_Model_Name_with_many_parts_v2_final_FINAL_0.2mm_PLA_U1_4colors.3mf';
const NAMES = { 'no spaces': LONG, example: EXAMPLE };
const PAGES = [
  '/',
  '/printer/1',
  '/print',
  '/print/1',
  '/queue',
  '/library',
  '/wishes',
  '/more/stats',
  '/more/timelapses',
  '/search?q=x',
];
const SIZES = [
  { width: 320, height: 640, mobile: true },
  { width: 390, height: 844, mobile: true },
  { width: 1280, height: 800, mobile: false },
];

async function mockApi(page, name) {
  await page.routeWebSocket('**/ws', () => {});
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname.replace(/^\/api/, '');
    if (/\.(png|jpe?g)$/.test(path)) return route.fulfill({ status: 404, body: '' });
    if (/^\/files\/\d+\/model$/.test(path))
      return route.fulfill({ body: cubeStl(), contentType: 'application/octet-stream' });
    if (route.request().method() !== 'GET') return route.fulfill({ json: {} });
    return route.fulfill({
      contentType: 'application/json',
      body: JSON.stringify(answer(path)).replaceAll(LONG, name),
    });
  });
}

/** Every name on the page: lines it takes, whether it was cut, whether its end is visible. */
function measure(page) {
  return page.evaluate(() =>
    [...document.querySelectorAll('main [data-lines]')]
      .filter((el) => el.getClientRects().length)
      .map((el) => {
        const lines = Number(el.dataset.lines);
        const lh = parseFloat(getComputedStyle(el).lineHeight) || parseFloat(getComputedStyle(el).fontSize) * 1.3;
        const r = el.getBoundingClientRect();
        const tail = el.querySelector('.tail')?.getBoundingClientRect();
        return {
          text: el.title.slice(0, 30),
          lines,
          open: el.classList.contains('open'),
          height: r.height,
          max: lines * lh + 2,
          title: el.title,
          tailInside: !tail || (tail.right <= r.right + 1 && tail.left >= r.left - 1),
        };
      }),
  );
}

for (const size of SIZES) {
  test.describe(`names ${size.width} px`, () => {
    test.use({ viewport: { width: size.width, height: size.height }, isMobile: size.mobile, hasTouch: size.mobile });

    for (const [kind, name] of Object.entries(NAMES)) {
      for (const path of PAGES) {
        test(`${path} (${kind})`, async ({ page }) => {
          const errors = [];
          page.on('pageerror', (e) => errors.push(e.message));
          await mockApi(page, name);
          await page.goto(`/#${path}`);
          await page.locator('main.main').waitFor();
          await page.waitForLoadState('networkidle');
          await page.waitForTimeout(300);
          const names = await measure(page);
          expect(names.length, 'names on the page').toBeGreaterThan(0);
          for (const n of names) {
            expect(n.height, `${n.text}… takes at most ${n.lines} line(s)`).toBeLessThanOrEqual(n.max);
            expect(n.title, 'full name in the tooltip').not.toBe('');
            expect(n.tailInside, `${n.text}…: the end stays visible`).toBe(true);
          }
          // never sideways
          const w = await page.evaluate(() => [
            document.documentElement.scrollWidth,
            document.documentElement.clientWidth,
          ]);
          expect(w[0]).toBeLessThanOrEqual(w[1]);
          expect(errors).toEqual([]);
        });
      }

      test(`tap or click shows the whole name (${kind})`, async ({ page }) => {
        await mockApi(page, name);
        // the first page with a cut name that is not inside a link or button (on the desktop more fits)
        const n = page.locator('main [data-lines][role="button"]:visible').first();
        for (const path of ['/print/1', '/queue', '/wishes', '/printer/1', '/']) {
          await page.goto(`/#${path}`);
          await page.locator('main [data-lines]:visible').first().waitFor();
          await page.waitForTimeout(300);
          if (await n.count()) break;
        }
        await n.scrollIntoViewIfNeeded();
        await expect(n).toHaveAttribute('aria-expanded', 'false');
        const cut = await n.evaluate((el) => el.getBoundingClientRect().height);
        await n.click();
        await expect(n).toHaveAttribute('aria-expanded', 'true');
        const [height, text, title] = await n.evaluate((el) => [
          el.getBoundingClientRect().height,
          el.textContent.trim(),
          el.title,
        ]);
        expect(height).toBeGreaterThan(cut);
        expect(text).toBe(title);
        expect(title).toContain(name.replace(/\.3mf$/, ''));
        await n.press('Enter'); // keyboard: cut again
        await expect(n).toHaveAttribute('aria-expanded', 'false');
      });
    }

    test('one-line names keep their end (queue on the printer card)', async ({ page }) => {
      await mockApi(page, EXAMPLE);
      await page.goto('/#/');
      const q = page.locator('.qname [data-lines="1"]').first();
      await q.waitFor();
      // the ending always, the version before it where there is room (390 px and wider)
      const tail = (await q.locator('.tail').textContent()).trim();
      expect(EXAMPLE.endsWith(tail) && tail.endsWith('.3mf')).toBe(true);
      if (size.width >= 390) expect(tail).toContain('4colors');
      await expect(q).toHaveAttribute('title', EXAMPLE);
    });

    test('names in a link only show the tooltip (the tap opens the link)', async ({ page }) => {
      await mockApi(page, LONG);
      await page.goto('/#/library');
      const n = page.locator('a.open [data-lines]').first();
      await n.waitFor();
      await expect(n).not.toHaveAttribute('role', 'button');
      await expect(n).toHaveAttribute('title', /Sehr_langer/);
    });
  });
}
