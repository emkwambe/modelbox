/**
 * The panel shows an export's approval label from the response, not from the
 * files. A CSV dictionary carries no label in its files, so without the banner
 * a draft would be downloaded looking exactly like a final export.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { ExportApproval } from '@/types/schema';

const exportDictionary = vi.fn();
const downloadExportZip = vi.fn();

vi.mock('@/lib/api', () => ({
  listArtifactStatus: () => Promise.resolve([]),
  exportArtifact: vi.fn(),
  exportContract: vi.fn(),
  exportDictionary: (...args: unknown[]) => exportDictionary(...args),
  exportSemantic: vi.fn(),
  exportSyntheticData: vi.fn(),
  downloadExportZip: (...args: unknown[]) => downloadExportZip(...args),
}));

vi.mock('@/components/editor/CodeEditor', () => ({
  default: () => null,
}));

vi.mock('@/store/canvasStore', () => ({
  useCanvasStore: (selector: (s: unknown) => unknown) => selector({ modelId: 'm1' }),
}));

import ExportPanel from './ExportPanel';

const LIMITS =
  'Separation of duties limits (PL-032): people are compared by account; model sign-off is not subject to ' +
  'separation of duties; a single-operator exception exists.';

const DRAFT: ExportApproval = {
  label: 'draft: open decisions 1; not approved at version 4',
  final: false,
  approved: false,
  version: 4,
  open_blocking_decisions: [
    { decision_id: 'd1', title: 'What is an order?', state: 'proposed', settled_by: null },
  ],
  single_operator_decisions: [
    { decision_id: 'd2', title: 'What is a month?', state: 'settled', settled_by: 'single_operator_exception' },
  ],
  note: LIMITS,
  lines: [
    'Approval: draft: open decisions 1; not approved at version 4',
    'Open blocking decision: What is an order? (proposed)',
    'Settled by single-operator exception, not an independent sign-off: What is a month?',
    LIMITS,
  ],
};

const CSV = { 'data_dictionary_columns.csv': 'source_reconciliation,verification\n' };

async function generateCsvDictionary() {
  render(<ExportPanel onClose={() => {}} />);
  fireEvent.click(screen.getByRole('button', { name: 'Dictionary' }));
  fireEvent.click(screen.getByRole('button', { name: 'Generate' }));
  await waitFor(() => expect(exportDictionary).toHaveBeenCalled());
}

describe('export approval', () => {
  beforeEach(() => {
    exportDictionary.mockReset();
    downloadExportZip.mockReset();
  });

  it('shows a draft label and every line of it for a format whose files cannot carry it', async () => {
    exportDictionary.mockResolvedValue({ model_id: 'm1', format: 'csv', files: CSV, approval: DRAFT });
    await generateCsvDictionary();
    const banner = await screen.findByRole('status', { name: 'Export approval' });
    for (const line of DRAFT.lines) expect(banner).toHaveTextContent(line);
    expect(banner).toHaveTextContent('not an independent sign-off');
  });

  it('shows nothing when the response carries no label (control: the banner is the response)', async () => {
    exportDictionary.mockResolvedValue({ model_id: 'm1', format: 'csv', files: CSV });
    await generateCsvDictionary();
    // The response has been applied once the prompt gives way to the files.
    await waitFor(() => expect(screen.queryByText('Choose options and click Generate.')).toBeNull());
    expect(screen.queryByRole('status', { name: 'Export approval' })).toBeNull();
  });

  it('states the label of a downloaded bundle', async () => {
    downloadExportZip.mockResolvedValue('draft: not approved at version 2');
    render(<ExportPanel onClose={() => {}} />);
    fireEvent.change(screen.getByRole('combobox', { name: 'Artifact format' }), { target: { value: 'dbt' } });
    fireEvent.click(screen.getByRole('button', { name: '.ZIP' }));
    const banner = await screen.findByRole('status', { name: 'Download approval' });
    expect(banner).toHaveTextContent('Approval: draft: not approved at version 2');
  });
});
