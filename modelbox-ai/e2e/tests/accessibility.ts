/**
 * Accessibility basics, measured on the page as the browser drew it: controls
 * that are real and named, text at 4.5:1 or better, a visible focus ring on
 * everything the keyboard reaches, and nothing wider than the screen.
 *
 * Each check returns what it found wrong, so that a test can show it finding
 * something (`decisions-and-mapping.spec.ts`, negative controls). These are the
 * basics and not a conformance audit: no screen reader is run, and what a name
 * or an order means is for a person to judge.
 */

import path from 'node:path';

import type { Page } from '@playwright/test';

import { expect } from './network';

export const SHOTS = path.resolve(__dirname, '..', 'screens');

/** The basics on this page at full width, then at 375 px, with a screenshot of each. */
export async function expectAccessible(page: Page, shot: string) {
  for (const [width, height, suffix] of [[1600, 1000, ''], [375, 812, '-375']] as const) {
    await page.setViewportSize({ width, height });
    expect(await tooWide(page), `wider than the screen at ${width} px`).toEqual([]);
    expect(await brokenHeadings(page), `table headings at ${width} px`).toEqual([]);
    expect(await lowContrast(page), `below 4.5:1 at ${width} px`).toEqual([]);
    expect(await unnamedOrUnreal(page), `controls at ${width} px`).toEqual([]);
    expect(await focusProblems(page), `keyboard focus at ${width} px`).toEqual([]);
    await page.evaluate(() => {
      (document.activeElement as HTMLElement | null)?.blur();
      window.scrollTo(0, 0);
      document.querySelectorAll('main *').forEach((el) => el.scrollTo(0, 0));
    });
    await page.screenshot({ path: path.join(SHOTS, `${shot}${suffix}.png`), fullPage: true });
  }
  await page.setViewportSize({ width: 1600, height: 1000 });
}

/** Text below 4.5:1 against what is behind it, large text included. Disabled controls are exempt. */
export function lowContrast(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    type Rgba = [number, number, number, number];
    const parse = (css: string): Rgba => {
      const [r = 0, g = 0, b = 0, a = 1] = (css.match(/[\d.]+/g) ?? []).map(Number);
      return [r, g, b, a];
    };
    const over = (top: Rgba, under: Rgba): Rgba => {
      const mix = (i: 0 | 1 | 2) => top[i] * top[3] + under[i] * (1 - top[3]);
      return [mix(0), mix(1), mix(2), 1];
    };
    const behind = (el: Element | null): Rgba =>
      el ? over(parse(getComputedStyle(el).backgroundColor), behind(el.parentElement)) : [255, 255, 255, 1];
    const luminance = (c: Rgba) => {
      const [r, g, b] = [c[0], c[1], c[2]].map((v) => {
        const s = v / 255;
        return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
      }) as [number, number, number];
      return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const found: string[] = [];
    for (const el of document.querySelectorAll('main *, .mb-nav *')) {
      const own = Array.from(el.childNodes, (n) => (n.nodeType === Node.TEXT_NODE ? n.textContent : '')).join('').trim();
      const typed = el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement ? el.value : '';
      if ((!own && !typed) || el.closest('option, :disabled') || !el.checkVisibility()) continue;
      const ground = behind(el);
      const ink = over(parse(getComputedStyle(el).color), ground);
      const [a, b] = [luminance(ink), luminance(ground)];
      const ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
      if (ratio < 4.5) found.push(`${ratio.toFixed(2)}:1 "${(own || typed).slice(0, 40)}"`);
    }
    return found;
  });
}

/** Controls with no name, and things that take a click without being a control. */
export function unnamedOrUnreal(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const found: string[] = [];
    for (const el of document.querySelectorAll<HTMLElement>(':is(main, .mb-nav) :is(button, a, input, select, textarea)')) {
      if (!el.checkVisibility()) continue;
      const labels = 'labels' in el ? Array.from((el as HTMLInputElement).labels ?? [], (l) => l.textContent) : [];
      const text = el.matches('button, a') ? el.textContent : '';
      const name = [el.getAttribute('aria-label'), text, ...labels].map((s) => s?.trim()).find(Boolean);
      if (!name) found.push(`no name: ${el.outerHTML.slice(0, 80)}`);
      if (el.matches('a:not([href])')) found.push(`a link to nowhere: ${el.outerHTML.slice(0, 80)}`);
    }
    for (const el of document.querySelectorAll('main [role=button]:not(button), main [onclick]:not(button, a)')) {
      found.push(`not a real control: ${el.outerHTML.slice(0, 80)}`);
    }
    return found;
  });
}

/**
 * Whatever reaches past either side of the screen, the navigation included.
 * What is inside a table box or a document's code block is exempt, because
 * those scroll; the box itself is not.
 */
export function tooWide(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const width = document.documentElement.clientWidth;
    return Array.from(document.querySelectorAll('body *'))
      .filter((el) => el.checkVisibility() && !el.closest('option') && !el.parentElement?.closest('.mb-table-box, .markdown-body pre'))
      .map((el) => ({ el, box: el.getBoundingClientRect() }))
      .filter(({ box }) => box.left < -0.5 || box.right > width + 0.5)
      .map(({ el, box }) => `${Math.round(box.left)} to ${Math.round(box.right)} of ${width}: ${el.outerHTML.slice(0, 80)}`);
  });
}

/** Table headings of one word that are broken over two lines. */
export function brokenHeadings(page: Page): Promise<string[]> {
  return page.evaluate(() =>
    Array.from(document.querySelectorAll<HTMLElement>('main th'))
      .filter((th) => th.checkVisibility() && !/\s/.test(th.textContent!.trim()))
      .filter((th) => {
        const text = document.createRange();
        text.selectNodeContents(th);
        return new Set(Array.from(text.getClientRects(), (r) => Math.round(r.top))).size > 1;
      })
      .map((th) => `broken: ${th.textContent}`));
}

/** Tab through the page: every control is reached, and shows a ring when it is. */
export async function focusProblems(page: Page): Promise<string[]> {
  const expected = await page.evaluate(() => {
    (document.activeElement as HTMLElement | null)?.blur();
    const controls = Array.from(
      document.querySelectorAll<HTMLElement>(':is(main, .mb-nav) :is(a[href], button, input, select, textarea)'),
    ).filter((el) => el.checkVisibility() && !el.matches(':disabled'));
    controls.forEach((el, i) => el.setAttribute('data-tab-stop', String(i)));
    return controls.length;
  });
  const reached = new Set<string>();
  const found: string[] = [];
  // The link that skips the navigation and the browser's own stops come first.
  for (let press = 0; press < expected + 15 && reached.size < expected; press += 1) {
    await page.keyboard.press('Tab');
    const at = await page.evaluate(() => {
      const el = document.activeElement as HTMLElement | null;
      const stop = el?.getAttribute('data-tab-stop');
      if (!el || stop == null) return null;
      const s = getComputedStyle(el);
      return { stop, ring: s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) >= 2, html: el.outerHTML.slice(0, 80) };
    });
    if (!at || reached.has(at.stop)) continue;
    reached.add(at.stop);
    if (!at.ring) found.push(`no focus ring: ${at.html}`);
  }
  if (reached.size < expected) found.push(`the keyboard reached ${reached.size} of ${expected} controls`);
  return found;
}
