// Quick bar above the 3D view (components/QuickEdit.svelte): opens its panels without widening the page,
// suggests "Fit to bed" for a model that is too big, keyboard shortcuts on the desktop, orients automatically,
// centers with one tap and puts a single object in the middle when opened.
import { test, expect } from '@playwright/test';
import { zipSync, strToU8 } from 'three/examples/jsm/libs/fflate.module.js';
import { answer, cubeStl } from './fixtures/api.js';

/** The 20 mm test cube, scaled by f (f = 20 → 400 mm, bigger than every bed). */
function cube(f = 1) {
  const buf = Buffer.from(cubeStl());
  const n = buf.readUInt32LE(80);
  for (let i = 0; i < n; i++) {
    for (let k = 0; k < 9; k++) {
      const o = 84 + i * 50 + 12 + k * 4;
      buf.writeFloatLE(buf.readFloatLE(o) * f, o);
    }
  }
  return buf;
}

// closed box as triangles (outward faces)
function box(x0, y0, z0, x1, y1, z1) {
  const v = [
    [x0, y0, z0],
    [x1, y0, z0],
    [x1, y1, z0],
    [x0, y1, z0],
    [x0, y0, z1],
    [x1, y0, z1],
    [x1, y1, z1],
    [x0, y1, z1],
  ];
  const f = [
    [0, 2, 1],
    [0, 3, 2],
    [4, 5, 6],
    [4, 6, 7],
    [0, 1, 5],
    [0, 5, 4],
    [1, 2, 6],
    [1, 6, 5],
    [2, 3, 7],
    [2, 7, 6],
    [3, 0, 4],
    [3, 4, 7],
  ];
  return f.map((t) => t.map((i) => v[i]));
}

/** A T standing on its stem: the arms need support until it is turned. Binary STL. */
function tee() {
  const tris = [...box(-5, -5, 0, 5, 5, 20), ...box(-30, -5, 20, 30, 5, 25)];
  const buf = Buffer.alloc(84 + tris.length * 50);
  buf.writeUInt32LE(tris.length, 80);
  tris.forEach((t, i) => t.flat().forEach((v, k) => buf.writeFloatLE(v, 84 + i * 50 + 12 + k * 4)));
  return buf;
}

/** 3MF (file 2) with 20 mm cubes as build items at the given spots: [x, y] each. → {model, scene} */
function project(spots) {
  const v = [
    [0, 0, 0],
    [20, 0, 0],
    [20, 20, 0],
    [0, 20, 0],
    [0, 0, 20],
    [20, 0, 20],
    [20, 20, 20],
    [0, 20, 20],
  ];
  const f = [
    [0, 2, 1],
    [0, 3, 2],
    [4, 5, 6],
    [4, 6, 7],
    [0, 1, 5],
    [0, 5, 4],
    [1, 2, 6],
    [1, 6, 5],
    [2, 3, 7],
    [2, 7, 6],
    [3, 0, 4],
    [3, 4, 7],
  ];
  const mesh =
    `<mesh><vertices>${v.map(([x, y, z]) => `<vertex x="${x}" y="${y}" z="${z}"/>`).join('')}</vertices>` +
    `<triangles>${f.map(([a, b, c]) => `<triangle v1="${a}" v2="${b}" v3="${c}"/>`).join('')}</triangles></mesh>`;
  const NS = 'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"';
  const objs = spots.map((_, i) => `<object id="${i + 1}" type="model">${mesh}</object>`).join('');
  const items = spots
    .map(([x, y], i) => `<item objectid="${i + 1}" transform="1 0 0 0 1 0 0 0 1 ${x} ${y} 0"/>`)
    .join('');
  const main = `<?xml version="1.0"?><model unit="millimeter" ${NS}><resources>${objs}</resources><build>${items}</build></model>`;
  const model = Buffer.from(zipSync({ '3D/3dmodel.model': strToU8(main) }));
  const scene = {
    bed: null,
    origin: [0, 0],
    plates: 1,
    item_count: spots.length,
    items: spots.map(([x, y], i) => ({ index: i, m: [1, 0, 0, 0, 1, 0, 0, 0, 1, x, y, 0], name: `Würfel ${i + 1}` })),
  };
  return { model, scene };
}

async function mockApi(page, factor = 1, model = null, scene = null) {
  await page.routeWebSocket('**/ws', () => {});
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname.replace(/^\/api/, '');
    if (/\.(png|jpe?g)$/.test(path)) return route.fulfill({ status: 404, body: '' });
    if (scene && path === '/files/2/scene') return route.fulfill({ json: scene });
    if (scene && path === '/files/2') {
      const f = answer('/files/1', new Set());
      return route.fulfill({
        json: {
          ...f,
          id: 2,
          name: 'Würfel.3mf',
          ext: '.3mf',
          analysis: { ...f.analysis, plates: f.analysis.plates.slice(0, 1) },
        },
      });
    }
    if (/^\/files\/\d+\/model$/.test(path))
      return route.fulfill({ body: model ?? cube(factor), contentType: 'application/octet-stream' });
    if (route.request().method() !== 'GET') return route.fulfill({ json: {} });
    return route.fulfill({ json: answer(path, new Set()) });
  });
}

async function openPrint(page, factor = 1, model = null, { id = 1, scene = null } = {}) {
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await mockApi(page, factor, model, scene);
  await page.goto(`/#/print/${id}`);
  await page.locator('.quick .bar').waitFor();
  return errors;
}

async function fits(page) {
  const o = await page.evaluate(() => ({
    sw: document.documentElement.scrollWidth,
    cw: document.documentElement.clientWidth,
  }));
  expect(o.sw).toBeLessThanOrEqual(o.cw);
}

for (const viewport of [
  { width: 320, height: 640 },
  { width: 412, height: 915 },
]) {
  test(`quick bar panels ${viewport.width} px`, async ({ page }) => {
    await page.setViewportSize(viewport);
    const errors = await openPrint(page);
    const bar = page.locator('.quick .bar button');
    await expect(bar).toHaveCount(6);
    // narrow: two rows of three, nothing cut off or wider than the page
    const rows = await bar.evaluateAll(
      (els) => new Set(els.map((e) => Math.round(e.getBoundingClientRect().top))).size,
    );
    expect(rows).toBe(2);
    await fits(page);
    for (const [i, check] of [
      [0, '.presets'],
      [1, '.rot'],
      [2, '.tap'],
      [3, '.copies'],
    ]) {
      await bar.nth(i).click();
      await expect(page.locator(`.quick .panel ${check}`)).toBeVisible();
      await fits(page);
    }
    // copies: arrange 3 → all on the plate
    await page.locator('.quick .copies input').fill('3');
    await page.locator('.quick .copies button').click();
    await expect(page.locator('.quick .panel .hint')).toContainText('3');
    // size → "More …" opens the full panel on the size tab, the quick bar steps aside
    await bar.nth(0).click();
    await page.locator('.quick .foot button', { hasText: 'Mehr' }).click();
    await expect(page.locator('.tools.tabs button.on')).toHaveText('Größe');
    await expect(page.locator('.quick')).toHaveCount(0);
    await fits(page);
    // "Done" ends editing, the quick bar is back
    await page.locator('button.done').click();
    await expect(page.locator('.quick .bar')).toBeVisible();
    expect(errors).toEqual([]);
  });
}

test('too big when opened: fit to bed', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 });
  const errors = await openPrint(page, 20);
  const box = page.locator('.quick .fitbox');
  await expect(box).toContainText('größer als das Bett');
  await box.locator('button').click();
  await expect(box).toHaveCount(0);
  await expect(page.locator('.quick .hint.ok')).toContainText('%');
  await fits(page);
  expect(errors).toEqual([]);
});

test('one tap: orient automatically and center, the cube is already fine', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 });
  const errors = await openPrint(page);
  const orient = page.locator('.quick .bar button', { hasText: 'Ausrichten' });
  await expect(orient).toBeVisible();
  await orient.click();
  await expect(page.locator('.toast')).toContainText('schon gut ausgerichtet');
  await expect(page.locator('.quick .panel')).toHaveCount(0);
  await page.locator('.quick .bar button', { hasText: 'Zentrieren' }).click();
  await expect(page.locator('.toast').last()).toContainText('schon mittig');
  await expect(page.locator('button.editbtn.mod')).toHaveCount(0);
  await fits(page);
  expect(errors).toEqual([]);
});

test.describe('desktop', () => {
  test.use({ isMobile: false, hasTouch: false, viewport: { width: 1280, height: 900 } });

  test('keyboard shortcuts', async ({ page }) => {
    const errors = await openPrint(page);
    await page.locator('body').click({ position: { x: 5, y: 5 } });
    await page.keyboard.press('s');
    await expect(page.locator('.quick .panel .presets')).toBeVisible();
    await page.keyboard.press('l');
    await expect(page.locator('.quick .panel .tap')).toBeVisible();
    await page.locator('.quick .foot button', { hasText: 'Schließen' }).click();
    await expect(page.locator('.quick .panel')).toHaveCount(0);
    // R turns the cube on the plate: now it counts as edited
    await page.keyboard.press('r');
    await expect(page.locator('button.editbtn.mod')).toBeVisible();
    await page.keyboard.press('Control+z');
    await expect(page.locator('button.editbtn.mod')).toHaveCount(0);
    // typing into a field is no shortcut
    await page.locator('.quick .bar button').nth(3).click();
    await page.locator('.quick .copies input').fill('');
    await page.locator('.quick .copies input').pressSequentially('5');
    await expect(page.locator('.quick .panel .copies')).toBeVisible();
    expect(errors).toEqual([]);
  });

  test('orient automatically: a T is turned when opened and by the button, undo brings it back', async ({ page }) => {
    const errors = await openPrint(page, 1, tee());
    // STL: turned quietly when opened (clearly better)
    await expect(page.locator('button.editbtn.mod')).toBeVisible();
    await page.locator('body').click({ position: { x: 5, y: 5 } });
    await page.keyboard.press('Control+z');
    await expect(page.locator('button.editbtn.mod')).toHaveCount(0);
    // the button in the bar turns it again and says what it saved
    await page.locator('.quick .bar button', { hasText: 'Ausrichten' }).click();
    await expect(page.locator('.toast')).toContainText('→ 0 cm²');
    await expect(page.locator('button.editbtn.mod')).toBeVisible();
    await page.keyboard.press('Control+z');
    await expect(page.locator('button.editbtn.mod')).toHaveCount(0);
    expect(errors).toEqual([]);
  });

  test('all six in one row', async ({ page }) => {
    const errors = await openPrint(page);
    const bar = page.locator('.quick .bar button');
    await expect(bar).toHaveCount(6);
    const rows = await bar.evaluateAll(
      (els) => new Set(els.map((e) => Math.round(e.getBoundingClientRect().top))).size,
    );
    expect(rows).toBe(1);
    await fits(page);
    expect(errors).toEqual([]);
  });

  test('3MF with one object off-centre: centred when opened, undo and the button', async ({ page }) => {
    const { model, scene } = project([[30, 40]]);
    const errors = await openPrint(page, 1, model, { id: 2, scene });
    await expect(page.locator('button.editbtn.mod')).toBeVisible();
    await page.locator('body').click({ position: { x: 5, y: 5 } });
    await page.keyboard.press('Control+z');
    await expect(page.locator('button.editbtn.mod')).toHaveCount(0);
    // a manual undo is not centred back by itself
    await page.waitForTimeout(300);
    await expect(page.locator('button.editbtn.mod')).toHaveCount(0);
    await page.locator('.quick .bar button', { hasText: 'Zentrieren' }).click();
    await expect(page.locator('button.editbtn.mod')).toBeVisible();
    await page.keyboard.press('Control+z');
    await expect(page.locator('button.editbtn.mod')).toHaveCount(0);
    // C on the keyboard
    await page.keyboard.press('c');
    await expect(page.locator('button.editbtn.mod')).toBeVisible();
    expect(errors).toEqual([]);
  });

  test('3MF with several objects: the arrangement stays', async ({ page }) => {
    const { model, scene } = project([
      [30, 40],
      [80, 40],
    ]);
    const errors = await openPrint(page, 1, model, { id: 2, scene });
    await page.waitForTimeout(500);
    await expect(page.locator('button.editbtn.mod')).toHaveCount(0);
    expect(errors).toEqual([]);
  });
});
