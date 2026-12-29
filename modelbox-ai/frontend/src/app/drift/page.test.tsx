/** Drift on its own page: the model compared is the one chosen here, whatever is on the canvas. */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { useAuthStore } from '@/store/authStore';
import { useCanvasStore } from '@/store/canvasStore';

import DriftPage from './page';

const api = vi.hoisted(() => ({
  driftReport: vi.fn(), getWorkspaceOverview: vi.fn(), listImportDialects: vi.fn(), listModels: vi.fn(),
}));
const at = vi.hoisted(() => ({ search: '' }));
vi.mock('@/lib/api', () => api);
vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams(at.search) }));

const model = (model_id: string, title: string, workspace_id = 'w1') => ({
  model_id, workspace_id, title, target_dialect: 'postgres', version_number: 1,
});

beforeEach(() => {
  Object.values(api).forEach((fn) => fn.mockReset());
  api.listImportDialects.mockResolvedValue([{ dialect: 'oracle', label: 'Oracle', evidence: '', tool: '' }]);
  api.listModels.mockResolvedValue([model('m1', 'Shop'), model('m2', 'Warehouse'), model('m9', 'Theirs', 'w2')]);
  api.driftReport.mockRejectedValue(new Error('stopped here'));
  at.search = '';
  api.getWorkspaceOverview.mockResolvedValue({ attention: [
    { kind: 'drift', subject_id: 'm2', title: 'Warehouse', reason: '3 differences.', since: '2026-12-20T10:00:00Z',
      drift: { breaking: 1, non_breaking: 0, informational: 2 } },
  ] });
  useCanvasStore.setState({ modelId: 'on-the-canvas' });
  useAuthStore.setState({ token: 'a-token', email: 'dev@modelbox.ai', activeWorkspaceId: 'w1' });
});

describe('the drift page', () => {
  it('compares the chosen model', async () => {
    render(<DriftPage />);
    fireEvent.change(await screen.findByLabelText('Model'), { target: { value: 'm2' } });
    expect(screen.queryByRole('option', { name: 'Theirs' })).toBeNull();
    await screen.findByRole('option', { name: 'Oracle' });
    fireEvent.change(screen.getByLabelText('Deployed schema DDL file'), {
      target: { files: [new File(['CREATE TABLE t (a int);'], 'hr.sql')] },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Compare' }));
    await waitFor(() => expect(api.driftReport).toHaveBeenCalledWith('m2', expect.any(File), 'oracle'));
    // Nothing to close here.
    expect(screen.queryByRole('button', { name: 'Close drift report' })).toBeNull();
  });

  it('starts at the model the address names, with what its latest comparison counted', async () => {
    at.search = 'model=m2';
    render(<DriftPage />);
    expect(await screen.findByLabelText('Model')).toHaveValue('m2');
    expect(await screen.findByRole('region', { name: 'Latest comparison' })).toHaveTextContent(
      '1 breaking, 0 non-breaking, 2 informational3 differences.Compared 20 December 2026.');
    // Control: another model's counts are not shown under this one's name.
    fireEvent.change(screen.getByLabelText('Model'), { target: { value: 'm1' } });
    expect(screen.queryByRole('region', { name: 'Latest comparison' })).toBeNull();
  });

  it('starts at the first model when the address names another workspace’s', async () => {
    at.search = 'model=m9';
    render(<DriftPage />);
    expect(await screen.findByLabelText('Model')).toHaveValue('m1');
  });

  it('says what to do when there is no model to compare', async () => {
    api.listModels.mockResolvedValue([]);
    render(<DriftPage />);
    expect(await screen.findByRole('link', { name: 'Import a schema export' })).toHaveAttribute('href', '/import');
  });
});
