import { expect } from '@playwright/test';
import type { Page } from '@playwright/test';

export function required(name: string): string {
  const value = process.env[name];
  // Loud, not skipped: a journey that cannot sign in has verified nothing.
  if (!value) throw new Error(`${name} is not set; the journey runs against a real appliance`);
  return value;
}

/** Sign in as the owner, or as another account the job made with the same password. */
export async function signIn(page: Page, email = required('E2E_EMAIL')) {
  // A save leaves nothing dirty, so this should never fire; if it does, the
  // navigation still happens and the assertion after it decides.
  page.on('dialog', (dialog) => void (dialog.type() === 'beforeunload' ? dialog.accept() : dialog.dismiss()));
  await page.goto('/import');
  await page.getByRole('main').getByRole('button', { name: 'Sign in' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('Email').fill(email);
  await dialog.getByLabel('Password').fill(required('E2E_PASSWORD'));
  await dialog.locator('form').getByRole('button', { name: 'Sign in' }).click();
  await expect(dialog).toBeHidden();
}
