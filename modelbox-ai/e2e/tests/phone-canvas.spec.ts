/**
 * The canvas opened cold: a browser whose window has the width under test
 * before the first page loads, and is never resized. A drawing is fitted to
 * its window when it opens, so a page opened wide and narrowed afterwards says
 * nothing about one opened on a phone.
 *
 * Every table must be on the screen, inside the drawing, with nothing over it.
 * The screenshot is kept for a person to judge.
 */

import { readFileSync } from 'node:fs';
import path from 'node:path';

import type { Page } from '@playwright/test';

import { FIXTURES, SCHEMAS, importModel } from './appliance';
import { expect, test } from './network';
import { signIn } from './signIn';

const SHOTS = path.resolve(__dirname, '..', 'screens');
/** A small model, and one with more tables than fit at the size they are drawn. */
const MODELS = [
  { title: 'Example Core CU (invented)', file: path.join(SCHEMAS, 'example_core_cu.sql'), dialect: 'tsql', tables: 3, suffix: '' },
  { title: 'HR', file: path.join(FIXTURES, 'ddl', 'oracle', 'hr.sql'), dialect: 'oracle', tables: 7, suffix: '-hr' },
] as const;

/** The tables that a person looking at the drawing cannot see whole, and why. */
function hidden(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const drawing = document.querySelector('.react-flow')!.getBoundingClientRect();
    const seen = {
      left: Math.max(drawing.left, 0),
      top: Math.max(drawing.top, 0),
      right: Math.min(drawing.right, window.innerWidth),
      bottom: Math.min(drawing.bottom, window.innerHeight),
    };
    return Array.from(document.querySelectorAll('.react-flow__node')).flatMap((node) => {
      const box = node.getBoundingClientRect();
      const name = node.getAttribute('data-id');
      if (box.width < 1 || !node.checkVisibility({ visibilityProperty: true })) return [`${name}: not drawn`];
      if (box.left < seen.left - 1 || box.top < seen.top - 1 || box.right > seen.right + 1 || box.bottom > seen.bottom + 1) {
        const at = [box.left, box.top, box.right, box.bottom].map(Math.round).join(', ');
        return [`${name}: at ${at}, outside ${Object.values(seen).map(Math.round).join(', ')}`];
      }
      const top = document.elementFromPoint((box.left + box.right) / 2, (box.top + box.bottom) / 2);
      return node.contains(top) ? [] : [`${name}: under ${top?.outerHTML.slice(0, 80)}`];
    });
  });
}

for (const [width, height, shot] of [[375, 812, 'canvas-cold-375'], [1600, 1000, 'canvas-cold']] as const) {
  test.describe(`a window ${width} px wide from the start`, () => {
    test.use({ viewport: { width, height } });

    for (const { title, file, dialect, tables, suffix } of MODELS) {
      test(`the canvas shows all ${tables} tables of ${title} when it opens`, async ({ page }) => {
        await signIn(page);
        const id = await importModel(page, title, readFileSync(file, 'utf8'), { dialect, name: path.basename(file) });

        await page.goto(`/canvas/${id}`);
        await expect(page.locator('.react-flow__node')).toHaveCount(tables);
        // Photographed whatever the check finds, once the drawing is at rest.
        await page.waitForTimeout(1500);
        await page.screenshot({ path: path.join(SHOTS, `${shot.replace('cold', `cold${suffix}`)}.png`) });
        expect(await hidden(page)).toEqual([]);

        // Negative control: the same drawing moved off its window is found, table by table.
        await page.locator('.react-flow__viewport').evaluate((el) => {
          (el as HTMLElement).style.transform = 'translate(5000px, 0)';
        });
        expect(await hidden(page)).toHaveLength(tables);
      });
    }
  });
}
