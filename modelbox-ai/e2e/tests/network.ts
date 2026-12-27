/**
 * Every request the browser makes, held to the appliance's own address.
 *
 * `test` here is Playwright's, with one addition that no test can leave out:
 * each browser context records every request and WebSocket its pages and their
 * workers open, and after the test any to another host fails it. The journey
 * and the page walk import it, so the check covers all they open.
 *
 * What it sees is what Chromium reports to Playwright: documents, scripts,
 * styles, fonts, images, fetches and workers. A DNS lookup or a preconnect that
 * sends no request is not reported. The browser's own traffic is not the
 * application's and is not here either.
 */

import { expect, test as base } from '@playwright/test';
import type { BrowserContext } from '@playwright/test';

export class Requests {
  readonly urls: string[] = [];

  constructor(context: BrowserContext) {
    context.on('request', (request) => this.urls.push(request.url()));
    context.on('page', (page) => page.on('websocket', (socket) => this.urls.push(socket.url())));
  }

  /** The requests to any host but the appliance's; `data:` and `blob:` reach none. */
  outside(appliance: string): string[] {
    const host = new URL(appliance).host;
    return this.urls.filter((url) => !/^(data|blob|about):/.test(url) && new URL(url).host !== host);
  }
}

export const test = base.extend<{ requests: Requests }>({
  requests: [
    async ({ context, baseURL }, use) => {
      const requests = new Requests(context);
      await use(requests);
      expect(requests.urls.length, 'fixture sanity: the test made requests').toBeGreaterThan(0);
      expect(requests.outside(baseURL!), 'requests to a host other than the appliance').toEqual([]);
    },
    { auto: true },
  ],
});

export { expect };
