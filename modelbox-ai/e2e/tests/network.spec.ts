/**
 * The browser asks nothing of any host but the appliance: every page, and the
 * check itself seen to fail. The journey (`journey.spec.ts`) holds the same
 * check over what a person does on those pages, the file viewer included.
 */

import { readdirSync } from 'node:fs';
import path from 'node:path';

import { expect, test as plain } from '@playwright/test';

import { Requests, test } from './network';
import { signIn } from './signIn';

const APP = path.resolve(__dirname, '..', '..', 'frontend', 'src', 'app');

/** Every route with a page, read from the source so that a new one is included. */
const ROUTES = readdirSync(APP, { recursive: true, encoding: 'utf8' })
  .map((file) => file.replace(/\\/g, '/'))
  .filter((file) => /(^|\/)page\.tsx$/.test(file))
  .map((file) => `/${file.replace(/\/?page\.tsx$/, '')}`)
  // A model's canvas needs a model: the journey opens those.
  .filter((route) => !route.includes('['))
  .sort();

test('every page asks only the appliance', async ({ page }) => {
  expect(ROUTES, 'fixture sanity: the walk finds the pages').toEqual(
    expect.arrayContaining(['/', '/canvas', '/docs', '/import', '/settings/egress', '/trainer']),
  );
  await signIn(page);
  for (const route of ROUTES) {
    await test.step(route, async () => {
      const response = await page.goto(route);
      expect(response?.status(), route).toBe(200);
      await page.waitForLoadState('networkidle');
    });
  }
});

// Playwright's own `test`, because the shared one would fail these, as it should.
plain.describe('negative controls: a request to another host is found', () => {
  const OUTSIDE = 'https://outside.invalid/editor.js';

  plain('one outside script', async ({ context, page, baseURL }) => {
    const requests = new Requests(context);
    // Answered here, so that nothing leaves the machine running the test.
    await context.route(OUTSIDE, (route) =>
      route.fulfill({ contentType: 'text/javascript', body: 'window.outsideRan = true;' }),
    );
    await page.goto('/');
    expect(requests.outside(baseURL!)).toEqual([]);
    await page.addScriptTag({ url: OUTSIDE });
    expect(await page.evaluate('window.outsideRan'), 'the script loaded and ran').toBe(true);
    expect(requests.outside(baseURL!)).toEqual([OUTSIDE]);
  });

  plain('one request from a worker, where the editor runs code too', async ({ context, page, baseURL }) => {
    const requests = new Requests(context);
    await context.route(OUTSIDE, (route) =>
      route.fulfill({ headers: { 'access-control-allow-origin': '*' }, body: 'x' }),
    );
    await page.goto('/');
    await page.evaluate(
      (url) =>
        new Promise<void>((resolve, reject) => {
          const code = `fetch(${JSON.stringify(url)}).then(() => postMessage(1), () => postMessage(0))`;
          const worker = new Worker(URL.createObjectURL(new Blob([code], { type: 'text/javascript' })));
          worker.onmessage = () => resolve();
          worker.onerror = () => reject(new Error('the worker failed'));
        }),
      OUTSIDE,
    );
    expect(requests.outside(baseURL!)).toEqual([OUTSIDE]);
  });
});
