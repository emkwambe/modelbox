/**
 * Creating an account on an appliance whose sign-up is closed, as installed:
 * the dialog says what the server says, which is whom to ask. Each window has
 * its width before the first page loads, and is never resized. The screenshot
 * is kept for a person to judge.
 */

import path from 'node:path';

import { SHOTS, tooWide } from './accessibility';
import { expect, test } from './network';

const CLOSED = 'Self-registration is disabled on this appliance. Ask an owner for access.';
const GENERIC = 'Registration failed. Check your details and try again.';

for (const [width, height, shot] of [
  [375, 812, 'create-account-closed-cold-375'],
  [1600, 1000, 'create-account-closed-cold'],
] as const) {
  test.describe(`a window ${width} px wide from the start`, () => {
    test.use({ viewport: { width, height } });

    test('Create account says that sign-up is closed', async ({ page }) => {
      await page.goto('/import');
      await page.getByRole('main').getByRole('button', { name: 'Sign in' }).click();
      const dialog = page.getByRole('dialog');
      await dialog.getByRole('button', { name: 'Create account', pressed: false }).click();
      await dialog.getByLabel('Email').fill('newcomer@journey.test');
      await dialog.getByLabel('Password').fill('invented-for-this-test');
      const submit = dialog.locator('form').getByRole('button', { name: 'Create account' });

      const answered = page.waitForResponse('**/api/v1/auth/register');
      await submit.click();
      expect((await answered).status(), 'fixture sanity: this appliance has sign-up closed').toBe(403);
      const alert = dialog.getByRole('alert');
      await expect(alert).toHaveText(CLOSED);
      await expect(alert).toBeInViewport({ ratio: 1 });
      expect(await tooWide(page)).toEqual([]);
      await page.screenshot({ path: path.join(SHOTS, `${shot}.png`) });

      // Negative control: another refusal keeps the general message.
      await page.route('**/api/v1/auth/register', (route) =>
        route.fulfill({ status: 500, json: { detail: 'Internal Server Error' } }));
      await submit.click();
      await expect(alert).toHaveText(GENERIC);
    });
  });
}
