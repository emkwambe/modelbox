/**
 * The panel starts on the open model's own dialect, and sends what it shows.
 *
 * The panel always names a dialect to the API, so a default that ignored the
 * model would override the model's dialect without anyone choosing to. In the
 * fixture the model's dialect is not the first certified one, so the two rules
 * give different answers. The model reaches the panel through the real store.
 */

import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const { exportArtifact } = vi.hoisted(() => ({ exportArtifact: vi.fn() }));

vi.mock('@/lib/api', () => ({
  listArtifactStatus: () =>
    Promise.resolve([
      { variant: 'postgres', family: 'ddl', status: 'CERTIFIED', reason: 'Executed.' },
      { variant: 'snowflake', family: 'ddl', status: 'CERTIFIED', reason: 'Parsed.' },
      { variant: 'bigquery', family: 'ddl', status: 'PREVIEW', reason: 'Transpiles.' },
    ]),
  exportArtifact,
  exportContract: vi.fn(),
  exportDictionary: vi.fn(),
  exportSemantic: vi.fn(),
  exportSyntheticData: vi.fn(),
  downloadExportZip: vi.fn(),
}));

vi.mock('@/components/editor/CodeEditor', () => ({ default: () => null }));

import { useCanvasStore } from '@/store/canvasStore';

import ExportPanel from './ExportPanel';

function open(exportDialect: string | null | undefined): void {
  useCanvasStore.getState().loadModel({
    model_id: 'm1',
    paradigm: '3NF',
    entities: [],
    relationships: [],
    suggested_metrics: [],
    export_dialect: exportDialect,
  });
  render(<ExportPanel onClose={() => {}} />);
}

async function startsOn(dialect: string): Promise<void> {
  await waitFor(() => expect(screen.getByLabelText('SQL dialect')).toHaveValue(dialect));
}

describe('the export panel starts on the model dialect', () => {
  beforeEach(() => {
    exportArtifact.mockReset().mockResolvedValue({ files: {} });
    useCanvasStore.getState().reset();
  });
  afterEach(cleanup);

  it.each(['snowflake', 'bigquery'])('starts on %s and exports in it', async (dialect) => {
    open(dialect);
    await startsOn(dialect);
    fireEvent.click(screen.getByRole('button', { name: 'Generate' }));
    await waitFor(() => expect(exportArtifact).toHaveBeenCalledWith('m1', 'ddl', dialect, {}));
  });

  it('sends the dialect a person chooses instead', async () => {
    open('snowflake');
    await startsOn('snowflake');
    fireEvent.change(screen.getByLabelText('SQL dialect'), { target: { value: 'bigquery' } });
    fireEvent.click(screen.getByRole('button', { name: 'Generate' }));
    await waitFor(() => expect(exportArtifact).toHaveBeenCalledWith('m1', 'ddl', 'bigquery', {}));
  });

  // Also the control: without the model's dialect the picker starts elsewhere.
  it.each([null, undefined, 'not-offered'])(
    'starts on the first certified dialect when the model has %s',
    async (dialect) => {
      open(dialect);
      await startsOn('postgres');
    },
  );
});
