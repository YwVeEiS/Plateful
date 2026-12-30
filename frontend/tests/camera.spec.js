// Camera: the live picture on the printer page comes frame by frame from the MJPEG stream (fetch, decoded off-screen,
// then swapped in), asks for fewer frames with "save data", greys its badge when the stream breaks off and shows
// still images while the stream brings nothing; the printer card keeps its last still image when a refresh fails and
// ends in "camera off" instead of an endless spinner when the camera never answers. Also runs in WebKit (Safari, the
// Mac app), whose fetch rejects multipart/x-mixed-replace: the app asks for raw=1.
import { test, expect } from '@playwright/test';
import { answer } from './fixtures/api.js';

// tall window: the picture stays in view (out of view it pauses on purpose) while the page below fills in
test.use({ viewport: { width: 1280, height: 1800 } });

const RED = Buffer.from(
  '/9j/4AAQSkZJRgABAQAASABIAAD/4QBMRXhpZgAATU0AKgAAAAgAAYdpAAQAAAABAAAAGgAAAAAAA6ABAAMAAAABAAEAAKACAAQAAAABAAAAEKADAAQAAAABAAAACQAAAAD/7QA4UGhvdG9zaG9wIDMuMAA4QklNBAQAAAAAAAA4QklNBCUAAAAAABDUHYzZjwCyBOmACZjs+EJ+/8AAEQgACQAQAwEiAAIRAQMRAf/EAB8AAAEFAQEBAQEBAAAAAAAAAAABAgMEBQYHCAkKC//EALUQAAIBAwMCBAMFBQQEAAABfQECAwAEEQUSITFBBhNRYQcicRQygZGhCCNCscEVUtHwJDNicoIJChYXGBkaJSYnKCkqNDU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6g4SFhoeIiYqSk5SVlpeYmZqio6Slpqeoqaqys7S1tre4ubrCw8TFxsfIycrS09TV1tfY2drh4uPk5ebn6Onq8fLz9PX29/j5+v/EAB8BAAMBAQEBAQEBAQEAAAAAAAABAgMEBQYHCAkKC//EALURAAIBAgQEAwQHBQQEAAECdwABAgMRBAUhMQYSQVEHYXETIjKBCBRCkaGxwQkjM1LwFWJy0QoWJDThJfEXGBkaJicoKSo1Njc4OTpDREVGR0hJSlNUVVZXWFlaY2RlZmdoaWpzdHV2d3h5eoKDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uLj5OXm5+jp6vLz9PX29/j5+v/bAEMAAgICAgICAwICAwUDAwMFBgUFBQUGCAYGBgYGCAoICAgICAgKCgoKCgoKCgwMDAwMDA4ODg4ODw8PDw8PDw8PD//bAEMBAgICBAQEBwQEBxALCQsQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEP/dAAQAAf/aAAwDAQACEQMRAD8A+X6KKK/Ez/UA/9k=',
  'base64',
);
const GREEN = Buffer.from(
  '/9j/4AAQSkZJRgABAQAASABIAAD/4QBMRXhpZgAATU0AKgAAAAgAAYdpAAQAAAABAAAAGgAAAAAAA6ABAAMAAAABAAEAAKACAAQAAAABAAAAEKADAAQAAAABAAAACQAAAAD/7QA4UGhvdG9zaG9wIDMuMAA4QklNBAQAAAAAAAA4QklNBCUAAAAAABDUHYzZjwCyBOmACZjs+EJ+/8AAEQgACQAQAwEiAAIRAQMRAf/EAB8AAAEFAQEBAQEBAAAAAAAAAAABAgMEBQYHCAkKC//EALUQAAIBAwMCBAMFBQQEAAABfQECAwAEEQUSITFBBhNRYQcicRQygZGhCCNCscEVUtHwJDNicoIJChYXGBkaJSYnKCkqNDU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6g4SFhoeIiYqSk5SVlpeYmZqio6Slpqeoqaqys7S1tre4ubrCw8TFxsfIycrS09TV1tfY2drh4uPk5ebn6Onq8fLz9PX29/j5+v/EAB8BAAMBAQEBAQEBAQEAAAAAAAABAgMEBQYHCAkKC//EALURAAIBAgQEAwQHBQQEAAECdwABAgMRBAUhMQYSQVEHYXETIjKBCBRCkaGxwQkjM1LwFWJy0QoWJDThJfEXGBkaJicoKSo1Njc4OTpDREVGR0hJSlNUVVZXWFlaY2RlZmdoaWpzdHV2d3h5eoKDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uLj5OXm5+jp6vLz9PX29/j5+v/bAEMAAgICAgICAwICAwUDAwMFBgUFBQUGCAYGBgYGCAoICAgICAgKCgoKCgoKCgwMDAwMDA4ODg4ODw8PDw8PDw8PD//bAEMBAgICBAQEBwQEBxALCQsQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEP/dAAQAAf/aAAwDAQACEQMRAD8A2KKKK/is/wA8z//Z',
  'base64',
);

// what the relay sends: boundary first, then each frame with its length and the boundary right after it
const multipart = (frames) =>
  Buffer.concat([
    Buffer.from('--frame\r\n'),
    ...frames.flatMap((f) => [
      Buffer.from(`Content-Type: image/jpeg\r\nContent-Length: ${f.length}\r\n\r\n`),
      f,
      Buffer.from('\r\n--frame\r\n'),
    ]),
  ]);

// like the relay: raw=1 sends the same bytes as application/octet-stream
const streamType = (url) =>
  url.searchParams.get('raw') === '1' ? 'application/octet-stream' : 'multipart/x-mixed-replace; boundary=frame';

async function mockApi(page, { stream, snapshot }) {
  await page.routeWebSocket('**/ws', () => {});
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname.replace(/^\/api/, '');
    if (path.endsWith('/stream.mjpeg')) return stream(route, url);
    if (path.endsWith('/snapshot.jpg')) return snapshot(route, url);
    if (/\.(png|jpe?g)$/.test(path)) return route.fulfill({ status: 404, body: '' });
    if (route.request().method() !== 'GET') return route.fulfill({ json: {} });
    return route.fulfill({ json: answer(path, new Set()) });
  });
}

test('live picture: frames from the stream, badge greys when it breaks off', async ({ page }) => {
  const asked = [];
  await mockApi(page, {
    stream: (route, url) => {
      asked.push(url.searchParams.get('fps'));
      if (asked.length > 1) return route.fulfill({ status: 503, body: '' }); // camera gone
      return route.fulfill({ body: multipart([RED, GREEN]), contentType: streamType(url) });
    },
    snapshot: (route) => route.fulfill({ body: RED, contentType: 'image/jpeg' }),
  });
  await page.goto('/#/printer/1');
  const img = page.locator('.cam.live img:not(.fallback)');
  await expect(img).toHaveAttribute('src', /^blob:/);
  await expect(page.getByTestId('cam-badge')).toBeVisible();
  // the picture shows the newest frame (green)
  await expect
    .poll(() =>
      img.evaluate((el) => {
        const c = document.createElement('canvas');
        c.width = el.naturalWidth;
        c.height = el.naturalHeight;
        const g = c.getContext('2d');
        g.drawImage(el, 0, 0);
        const [r, gr] = g.getImageData(8, 4, 1, 1).data;
        return gr > r ? 'green' : 'red';
      }),
    )
    .toBe('green');
  // the stream ended and the next attempt brings nothing: badge greys, still images fill in, attempts go on
  await expect(page.getByTestId('cam-badge')).toHaveClass(/stale/);
  await expect(img).toHaveAttribute('src', /snapshot\.jpg/);
  await expect.poll(() => asked.length).toBeGreaterThan(1);
  expect(asked[0]).toBe('8');
});

test('live picture shows still images while the stream brings nothing, then goes live again', async ({ page }) => {
  let ok = false;
  await mockApi(page, {
    stream: (route, url) =>
      ok
        ? route.fulfill({ body: multipart([GREEN]), contentType: streamType(url) })
        : route.fulfill({ status: 503, body: '' }),
    snapshot: (route) => route.fulfill({ body: RED, contentType: 'image/jpeg' }),
  });
  await page.goto('/#/printer/1');
  const img = page.locator('.cam.live img:not(.fallback)');
  await expect(img).toHaveAttribute('src', /snapshot\.jpg/);
  await expect(page.getByTestId('cam-badge')).toHaveClass(/stale/);
  await expect(page.locator('.cam.live .placeholder')).toHaveCount(0);
  ok = true; // the stream works again (next attempt after the pause)
  await expect(img).toHaveAttribute('src', /^blob:/, { timeout: 10_000 });
});

test('live picture shows still images while the stream stays silent', async ({ page }) => {
  await mockApi(page, {
    stream: () => {}, // opens, never brings a frame
    snapshot: (route) => route.fulfill({ body: RED, contentType: 'image/jpeg' }),
  });
  await page.goto('/#/printer/1');
  const img = page.locator('.cam.live img:not(.fallback)');
  await expect(img).toHaveAttribute('src', /snapshot\.jpg/, { timeout: 10_000 });
  await expect(page.getByTestId('cam-badge')).toHaveClass(/stale/);
});

test('printer card of a camera that never answers ends in "camera off"', async ({ page }) => {
  await page.clock.install();
  let asked = 0;
  await mockApi(page, {
    stream: (route) => route.fulfill({ status: 404, body: '' }),
    snapshot: () => asked++, // never answers
  });
  await page.goto('/#/');
  await expect(page.locator('.cam-link .spin').first()).toBeVisible();
  await expect.poll(() => asked).toBeGreaterThan(0); // the card asked (its deadline runs from here)
  await page.clock.runFor(16_000);
  await expect(page.locator('.cam-link .placeholder').first()).toContainText('Kamera');
  await expect(page.locator('.cam-link .spin')).toHaveCount(0);
});

test('live picture asks for fewer frames with "save data"', async ({ page }) => {
  await page.addInitScript(() =>
    Object.defineProperty(navigator, 'connection', { value: { saveData: true, type: 'wifi' } }),
  );
  let fps = null;
  await mockApi(page, {
    stream: (route, url) => {
      fps = url.searchParams.get('fps');
      return route.fulfill({ body: multipart([GREEN]), contentType: streamType(url) });
    },
    snapshot: (route) => route.fulfill({ body: RED, contentType: 'image/jpeg' }),
  });
  await page.goto('/#/printer/1');
  await expect(page.locator('.cam.live img:not(.fallback)')).toHaveAttribute('src', /^blob:/);
  expect(fps).toBe('3');
});

test('printer card keeps its last still image when a refresh fails', async ({ page }) => {
  await page.clock.install();
  let n = 0;
  await mockApi(page, {
    stream: (route) => route.fulfill({ status: 404, body: '' }),
    snapshot: (route) => {
      n++;
      return n === 1
        ? route.fulfill({ body: RED, contentType: 'image/jpeg' })
        : route.fulfill({ status: 503, body: '' });
    },
  });
  await page.goto('/#/');
  const img = page.locator('.cam-link .cam img:not(.fallback)').first();
  await expect(img).toHaveAttribute('src', /snapshot\.jpg/);
  const first = await img.getAttribute('src');
  await page.clock.runFor(16_000); // next refresh (card of a printing printer: every 5 s, idle: 15 s)
  await expect.poll(() => n).toBeGreaterThan(1);
  await expect(img).toHaveAttribute('src', first);
  await expect(img).not.toHaveClass(/hidden/);
  await expect(page.locator('.cam-link .placeholder')).toHaveCount(0);
});
