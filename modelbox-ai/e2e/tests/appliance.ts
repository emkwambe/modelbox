/** What the specs ask of the running appliance through its API, as whoever is signed in. */

import path from 'node:path';

import type { Page } from '@playwright/test';

import { expect } from './network';

const APP = path.resolve(__dirname, '..', '..');
/** The evidence pack's invented schemas. */
export const SCHEMAS = path.join(APP, 'evidence', 'schemas');
/** The fixtures of the backend's own tests. */
export const FIXTURES = path.join(APP, 'backend', 'tests', 'fixtures');

/** Call the API as whoever is signed in on ``page``; ``{ws}`` is their active workspace. */
export async function api<T>(page: Page, method: string, url: string, body: object = {}): Promise<T> {
  const signedIn = () => page.evaluate(() => JSON.parse(localStorage.getItem('modelbox-auth')!).state);
  // The page learns the workspace after the sign-in dialog has closed.
  if (url.includes('{ws}')) await expect.poll(async () => (await signedIn()).activeWorkspaceId).toBeTruthy();
  const session = await signedIn();
  const response = await page.request.fetch(`/api/v1${url.replace('{ws}', session.activeWorkspaceId)}`, {
    method,
    headers: { Authorization: `Bearer ${session.token}` },
    ...body,
  });
  expect(response.ok(), `${method} ${url}: ${response.status()} ${await response.text()}`).toBe(true);
  return (response.status() === 204 ? undefined : await response.json()) as T;
}

/** Import a schema export and return the model's id. */
export async function importModel(
  page: Page,
  title: string,
  ddl: string,
  { dialect = 'postgres', name = 'model.sql' } = {},
): Promise<string> {
  const made = await api<{ model_id: string }>(page, 'POST', '/import/ddl?workspace_id={ws}', {
    multipart: { title, dialect, file: { name, mimeType: 'application/sql', buffer: Buffer.from(ddl) } },
  });
  return made.model_id;
}
