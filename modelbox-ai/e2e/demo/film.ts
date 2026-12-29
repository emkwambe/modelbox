/**
 * What the filmed demonstration needs beside the page: captions, cards, a mark
 * on each control before it is used, and a record of what was said and when.
 *
 * A caption is drawn over the page in a closed shadow root, so no locator can
 * read it: a check always reads the application, never the film's own words.
 */

import { writeFileSync } from 'node:fs';
import path from 'node:path';

import type { Locator, Page } from '@playwright/test';

interface Overlay {
  kind: 'caption' | 'card' | 'file';
  title: string;
  lines: string[];
}

/** Draw one overlay, in place of the last. */
function draw({ kind, title, lines }: Overlay) {
  document.getElementById('demo-overlay')?.remove();
  const host = document.createElement('div');
  host.id = 'demo-overlay';
  Object.assign(host.style, {
    position: 'fixed', left: '0', right: '0', bottom: '0', top: kind === 'caption' ? 'auto' : '0',
    zIndex: '5000', pointerEvents: 'none',
  });
  const box = document.createElement('div');
  Object.assign(box.style, {
    font: '500 22px/1.45 system-ui, sans-serif', color: '#ffffff', background: '#0f172a',
    padding: kind === 'caption' ? '16px 48px' : '64px 120px', boxSizing: 'border-box',
    height: kind === 'caption' ? 'auto' : '100%', display: 'flex', flexDirection: 'column',
    justifyContent: 'center', textAlign: kind === 'caption' ? 'center' : 'left',
  });
  const part = (text: string, style: Partial<CSSStyleDeclaration>) => {
    const el = document.createElement('div');
    el.textContent = text;
    Object.assign(el.style, style);
    box.append(el);
  };
  if (title) part(title, { fontSize: kind === 'card' ? '40px' : '24px', fontWeight: '700', marginBottom: '20px' });
  for (const line of lines) {
    part(line, kind === 'file'
      ? { font: '15px/1.5 ui-monospace, monospace', whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }
      : { marginTop: kind === 'card' ? '10px' : '0' });
  }
  host.attachShadow({ mode: 'closed' }).append(box);
  document.documentElement.append(host);
}

export class Film {
  private readonly started = Date.now();
  private readonly said: string[] = [];
  private now: Overlay | null = null;
  private stills = 0;

  constructor(readonly page: Page, private readonly out: string, private readonly pace: number) {}

  private async show(overlay: Overlay, words: string) {
    this.now = overlay;
    await this.page.evaluate(draw, overlay);
    const at = Math.round((Date.now() - this.started) / 1000);
    this.said.push(`| ${Math.floor(at / 60)}:${String(at % 60).padStart(2, '0')} | ${words} |`);
    // About three words a second, and never less than three seconds.
    await this.page.waitForTimeout(Math.max(3000, words.split(/\s+/).length * 340) * this.pace);
  }

  /** A caption along the bottom, kept until the next. */
  async say(text: string) {
    await this.show({ kind: 'caption', title: '', lines: [text] }, text);
  }

  /** A full-screen card: the start of a part, or its limits. */
  async card(title: string, ...lines: string[]) {
    await this.show({ kind: 'card', title, lines }, [/[.?]$/.test(title) ? title : `${title}.`, ...lines].join(' '));
    await this.still();
    await this.clear();
  }

  /** The first lines of a file the application gave, as they are. */
  async file(name: string, text: string, lines: number) {
    const shown = text.split('\n').slice(0, lines);
    await this.show({ kind: 'file', title: name, lines: shown }, `The file ${name}, its first ${shown.length} lines.`);
    await this.page.waitForTimeout(6000 * this.pace);
    await this.still();
    await this.clear();
  }

  async clear() {
    this.now = null;
    await this.page.evaluate(() => document.getElementById('demo-overlay')?.remove());
  }

  /** Open an address; a caption that was up stays up. */
  async go(url: string) {
    await this.page.goto(url);
    if (this.now) await this.page.evaluate(draw, this.now);
  }

  /** Put what a caption is about where the caption does not cover it. */
  async look(at: Locator, block: 'start' | 'center' = 'center') {
    await at.evaluate((el: HTMLElement, where) => el.scrollIntoView({ block: where, behavior: 'instant' }), block);
  }

  /** Mark a control, so a viewer sees what is about to be used. */
  private async mark(control: Locator) {
    await control.scrollIntoViewIfNeeded();
    if (!this.pace) return;
    await control.evaluate((el: HTMLElement) => {
      el.style.boxShadow = '0 0 0 4px #f59e0b';
      setTimeout(() => (el.style.boxShadow = ''), 900);
    });
    await this.page.waitForTimeout(700 * this.pace);
  }

  async click(control: Locator) {
    await this.mark(control);
    await control.click();
  }

  async type(control: Locator, text: string) {
    await this.mark(control);
    if (this.pace) await control.pressSequentially(text, { delay: 22 });
    else await control.fill(text);
  }

  async pick(control: Locator, option: string | string[] | { label: string }) {
    await this.mark(control);
    await control.selectOption(option);
  }

  /** A numbered picture of what is on screen, for a person to review. */
  async still() {
    const name = `${String(++this.stills).padStart(2, '0')}.png`;
    await this.page.screenshot({ path: path.join(this.out, 'stills', name) });
  }

  /** Every caption, with the minute it appears at. */
  writeCaptions() {
    writeFileSync(path.join(this.out, 'CAPTIONS.md'),
      ['# What the recording says, and when', '', '| At | Caption |', '| :-- | :-- |', ...this.said, ''].join('\n'));
  }
}
