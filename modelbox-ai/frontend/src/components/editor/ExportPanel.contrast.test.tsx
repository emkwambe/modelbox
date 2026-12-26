/**
 * Every picker in the export panel is readable on its dark ground.
 *
 * `styles/tokens.test.ts` holds each pair declared in `PAIRS` to its WCAG
 * floor, but it cannot see a control that states no colour at all: such a
 * select inherits the panel's light text and keeps the browser's white ground.
 * So this renders the panel, resolves the two colours each select ends up with,
 * and asks two things of them: that they meet the body floor (4.5:1, AA), and
 * that they are a declared pair, so the token test holds them there too.
 *
 * jsdom applies no user-agent colours to a select, so the browser's white is
 * supplied here where the select sets no ground of its own.
 */

import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { CONTRAST_FLOOR, PAIRS, color, contrastRatio } from '@/styles/tokens';

vi.mock('@/lib/api', () => ({
  listArtifactStatus: () =>
    Promise.resolve([
      { variant: 'duckdb', family: 'ddl', status: 'CERTIFIED', reason: 'Executed.' },
      { variant: 'clickhouse', family: 'ddl', status: 'PREVIEW', reason: 'Transpiles.' },
    ]),
  exportArtifact: () => Promise.resolve({ files: { 'a.sql': 'x', 'b.sql': 'y' } }),
  exportContract: vi.fn(),
  exportDictionary: vi.fn(),
  exportSemantic: vi.fn(),
  exportSyntheticData: vi.fn(),
  downloadExportZip: vi.fn(),
}));

vi.mock('@/components/editor/CodeEditor', () => ({ default: () => null }));

vi.mock('@/store/canvasStore', () => ({
  useCanvasStore: (selector: (s: unknown) => unknown) => selector({ modelId: 'm1' }),
}));

import ExportPanel from './ExportPanel';

const BROWSER_SELECT_GROUND = color.white;

/** `rgb(1, 2, 3)` or `#010203`, as jsdom reports it, to `#010203`. */
function toHex(value: string): string {
  if (value.startsWith('#')) return value.toUpperCase();
  const channels = value.match(/\d+/g);
  if (channels?.length !== 3) throw new Error(`not an opaque colour: '${value}'`);
  return `#${channels.map((c) => Number(c).toString(16).padStart(2, '0')).join('')}`.toUpperCase();
}

/** The text colour an element ends up with: its own, or the nearest ancestor's. */
function textColour(element: HTMLElement): string {
  for (let at: HTMLElement | null = element; at; at = at.parentElement) {
    if (at.style.color) return toHex(at.style.color);
  }
  throw new Error('no ancestor states a text colour');
}

function coloursOf(select: HTMLElement): { fg: string; bg: string } {
  const own = select.style.backgroundColor || select.style.background;
  return { fg: textColour(select), bg: own ? toHex(own) : BROWSER_SELECT_GROUND };
}

/** The check, shared by the tests and the negative control. */
function checkReadable(select: HTMLElement): void {
  const { fg, bg } = coloursOf(select);
  expect(contrastRatio(fg, bg), `${fg} on ${bg}`).toBeGreaterThanOrEqual(CONTRAST_FLOOR.body);
  expect(
    PAIRS.some((p) => p.role === 'body' && p.fg.toUpperCase() === fg && p.bg.toUpperCase() === bg),
    `${fg} on ${bg} is not declared in PAIRS`,
  ).toBe(true);
}

async function renderPanel(): Promise<void> {
  render(<ExportPanel onClose={() => {}} />);
  await waitFor(() => expect(screen.getByRole('option', { name: 'duckdb' })).toBeInTheDocument());
}

describe('the export panel pickers', () => {
  beforeEach(renderPanel);
  afterEach(cleanup);

  it('holds the format and dialect pickers to AA', () => {
    expect(CONTRAST_FLOOR.body).toBe(4.5);
    checkReadable(screen.getByLabelText('Artifact format'));
    checkReadable(screen.getByLabelText('SQL dialect'));
  });

  it.each(['Artifacts', 'Seed data', 'Contracts', 'Semantic', 'Dictionary'])(
    'holds every picker on the %s tab to AA',
    (tab) => {
      fireEvent.click(screen.getByRole('button', { name: tab }));
      const selects = screen.getAllByRole('combobox');
      expect(selects.length).toBeGreaterThan(0);
      selects.forEach(checkReadable);
    },
  );

  it('holds the file picker to AA', async () => {
    fireEvent.click(screen.getByRole('button', { name: 'Generate' }));
    await waitFor(() => expect(screen.getByRole('option', { name: 'b.sql' })).toBeInTheDocument());
    const selects = screen.getAllByRole('combobox');
    expect(selects).toHaveLength(3);
    selects.forEach(checkReadable);
  });

  it('negative control: a picker that states no colour fails the check', () => {
    const select = screen.getByLabelText('Artifact format');
    select.style.removeProperty('background');
    select.style.removeProperty('background-color');
    select.style.removeProperty('color');
    expect(coloursOf(select)).toEqual({ fg: color.neutral[200], bg: BROWSER_SELECT_GROUND });
    expect(() => checkReadable(select)).toThrow(/#E2E8F0 on #FFFFFF/);
  });
});
