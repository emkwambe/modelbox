/**
 * The home page shows the server's overview and nothing of its own: a changed
 * answer changes the page, a workspace that could not be read is never shown
 * as an empty one, and what may be started is the server's answer.
 */

import { render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { MODELS_SHOWN } from '@/components/home/OverviewModels';
import { useAuthStore } from '@/store/authStore';
import type { Offer } from '@/types/decision';
import type { AttentionItem, OverviewModel, WorkspaceOverview } from '@/types/overview';

import HomePage from './page';

const api = vi.hoisted(() => ({ getHealth: vi.fn(), getWorkspaceActions: vi.fn(), getWorkspaceOverview: vi.fn() }));
vi.mock('@/lib/api', () => api);

const YES: Offer = { allowed: true, exception_available: false, reason: null };
const NO: Offer = { allowed: false, exception_available: false, reason: 'Action requires minimum role of MEMBER.' };

const offers = (offer: Offer, compare_deployed = offer) =>
  api.getWorkspaceActions.mockResolvedValue({
    open_decision: offer, import_schema: offer, synthesize: offer, test_provider: offer, compare_deployed,
  });

const item = (over: Partial<AttentionItem>): AttentionItem => ({
  kind: 'mapping_lapsed', title: 'Shop to warehouse', state: 'approval lapsed', reason: 'orders.total changed type.',
  proposed_answer: null, evidence_count: null, drift: null, subject_id: 'd1', since: null, ...over,
});

const model = (over: Partial<OverviewModel>): OverviewModel => ({
  model_id: 'm1', title: 'Warehouse', dialect: 'postgres', version: 4, import_status: 'reconciled', tables: 7,
  export_final: false, export_reason: 'open decisions 1', ...over,
});

const overview = (over: Partial<WorkspaceOverview> = {}): WorkspaceOverview => ({
  workspace_id: 'w1', title: 'The merger', example_data: false,
  ai: { on: true, reason: null, local_only: false, regions: ['us', 'eu'] },
  egress: { days: 7, requests: 12, unattributed: 3 },
  attention: [],
  imports: { imported: 5, reconciled: 4, not_imported: 0 },
  decisions: { open: 2, settled: 9 },
  mappings: { documents: 1, total: 18, mapped: 15, explicitly_unmapped: 1, pending: 2, silent: 0, in_drift: 0 },
  approvals: { approved: 1, lapsed: 6, draft: 8 },
  exports: { final: 3, draft: 11 },
  models: [model({})],
  ...over,
});

beforeEach(() => {
  Object.values(api).forEach((fn) => fn.mockReset());
  offers(YES);
  api.getHealth.mockResolvedValue({ status: 'ok', version: '1.15.0', audit: { write_failures: 0, last_write_failure: null } });
  api.getWorkspaceOverview.mockResolvedValue(overview());
  useAuthStore.setState({
    token: 'a-token', email: 'dev@modelbox.ai', activeWorkspaceId: 'w1', modalOpen: false,
    workspaces: [{ workspace_id: 'w1', name: 'The merger', role: 'APPROVER' }],
  });
});

const region = (name: string) => screen.findByRole('region', { name });

describe('the header', () => {
  it('names the workspace, and says "example data" only when the server does', async () => {
    const { unmount } = render(<HomePage />);
    expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent('The merger');
    expect(screen.getByText('Workspace overview')).toBeInTheDocument();
    unmount();
    api.getWorkspaceOverview.mockResolvedValue(overview({ example_data: true }));
    render(<HomePage />);
    expect(await screen.findByText('Workspace overview · example data')).toBeInTheDocument();
  });

  it('offers three actions, the import first', async () => {
    render(<HomePage />);
    const primary = await screen.findByRole('link', { name: 'Import a schema export' });
    expect(primary).toHaveAttribute('href', '/import');
    expect(screen.getByRole('link', { name: 'Draft a model with AI' })).toHaveAttribute('href', '/synthesize');
    expect(screen.getByRole('link', { name: 'Compare with deployed' })).toHaveAttribute('href', '/drift');
    expect(Array.from(screen.getByRole('main').querySelectorAll('.mb-btn--primary'))).toEqual([primary]);
  });

  it('offers only what the server does, and gives the reason for the rest', async () => {
    offers(NO, YES);
    render(<HomePage />);
    await waitFor(() =>
      expect(screen.getAllByText('Not available: Action requires minimum role of MEMBER.')).toHaveLength(2));
    expect(screen.queryByRole('link', { name: 'Import a schema export' })).toBeNull();
    expect(screen.queryByRole('link', { name: 'Draft a model with AI' })).toBeNull();
    expect(screen.getByRole('link', { name: 'Compare with deployed' })).toBeInTheDocument();
  });
});

describe('the three facts', () => {
  it('are the server’s states and counts', async () => {
    render(<HomePage />);
    const facts = await region('Facts');
    const ai = within(facts).getByRole('group', { name: 'AI assistance' });
    expect(ai).toHaveTextContent(/^AI assistanceOnAllowed regions: us, eu\./);
    expect(within(facts).getByRole('group', { name: 'Egress ledger, last 7 days' })).toHaveTextContent(
      '12 requests, 3 unattributed');
    expect(within(facts).getByRole('link', { name: 'Open the egress ledger' })).toHaveAttribute('href', '/settings/egress');
  });

  it('say what is read, what is checked before text is sent, and what the check does not recognise', async () => {
    render(<HomePage />);
    const data = within(await region('Facts')).getByRole('group', { name: 'Data handled' });
    expect(data).toHaveTextContent('Schema metadata, not table rows');
    expect(data).toHaveTextContent('An import keeps none of a file’s rows');
    expect(data).toHaveTextContent(
      'Text for a draft, a transform or the tutor is checked before it goes to the AI provider, and refused if it ' +
        'holds SQL that carries rows. Otherwise it is sent as written.');
    expect(data).toHaveTextContent(
      'The check does not recognise data in another form, such as CSV, JSON or a value in a sentence. Leave that out.');
    expect(data).not.toHaveTextContent('no data values');
  });

  it('say why the AI is off, and name no region on an appliance that asks only its own runtime', async () => {
    api.getWorkspaceOverview.mockResolvedValue(
      overview({ ai: { on: false, reason: 'No AI provider is configured.', local_only: true, regions: ['local'] } }));
    render(<HomePage />);
    const ai = within(await region('Facts')).getByRole('group', { name: 'AI assistance' });
    expect(ai).toHaveTextContent('OffNo AI provider is configured.');
    expect(ai).toHaveTextContent('Only a model runtime inside this appliance’s own network');
    expect(ai).not.toHaveTextContent('Allowed regions');
  });
});

describe('needs attention', () => {
  it('gives each item its reason and one way to its record', async () => {
    api.getWorkspaceOverview.mockResolvedValue(overview({
      attention: [
        item({ since: '2026-12-20T10:00:00Z' }),
        item({ kind: 'blocking_decision', title: 'Which key?', state: 'answer proposed', reason: 'It needs sign-off.',
          proposed_answer: 'member_no', evidence_count: 2, subject_id: 'q1' }),
        item({ kind: 'drift', title: 'Warehouse', state: 'drift found', reason: '6 differences.', subject_id: 'm1',
          drift: { breaking: 1, non_breaking: 2, informational: 3 } }),
      ],
    }));
    render(<HomePage />);
    const cards = within(await region('Needs attention')).getAllByRole('listitem');
    expect(cards.map((c) => c.textContent)).toEqual([
      'approval lapsedShop to warehouseorders.total changed type.Since 20 December 2026Review the change',
      'answer proposedWhich key?Proposed: member_noEvidence cited: 2It needs sign-off.Open the decision',
      'drift foundWarehouse1 breaking, 2 non-breaking, 3 informational6 differences.Read the drift report',
    ]);
    expect(cards.map((c) => within(c).getByRole('link').getAttribute('href'))).toEqual([
      '/mappings/d1', '/decisions/q1', '/drift?model=m1',
    ]);
    expect(screen.queryByText(/^Nothing needs attention/)).toBeNull();
  });

  it('says there is nothing only when the workspace was read', async () => {
    const { unmount } = render(<HomePage />);
    expect(await screen.findByText(/^Nothing needs attention/)).toBeInTheDocument();
    unmount();
    api.getWorkspaceOverview.mockRejectedValue(new Error('down'));
    render(<HomePage />);
    expect(await screen.findByRole('alert')).toHaveTextContent('The workspace could not be read');
    expect(screen.queryByText(/^Nothing needs attention/)).toBeNull();
    expect(screen.queryByRole('region', { name: 'The governance workflow' })).toBeNull();
  });
});

describe('the governance workflow', () => {
  it('numbers its five steps, each with its live count', async () => {
    render(<HomePage />);
    const steps = within(await region('The governance workflow')).getAllByRole('listitem');
    expect(steps.map((li) => li.querySelector('strong')?.textContent)).toEqual([
      '4 of 5 imported models reconciled',
      '2 open, 9 settled',
      '18 target columns: 15 mapped, 1 explicitly unmapped, 2 pending, 0 silent',
      '1 approved, 6 lapsed, 8 draft',
      '3 final, 11 draft',
    ]);
    expect(steps.map((li) => li.textContent!.slice(0, 5))).toEqual(['01 Im', '02 De', '03 Ma', '04 Ap', '05 Ex']);
  });
});

describe('the models', () => {
  it('carry their import, table count and export label with its reason', async () => {
    api.getWorkspaceOverview.mockResolvedValue(overview({
      models: [
        model({}),
        model({ model_id: 'm2', title: 'Shop', import_status: null, tables: 1, export_final: true, export_reason: 'approved at version 4' }),
      ],
    }));
    render(<HomePage />);
    const rows = within(await region('Models')).getAllByRole('row').map((r) =>
      Array.from(r.children, (cell) => cell.textContent));
    expect(rows).toEqual([
      ['Model', 'Dialect', 'Version', 'Import', 'Export label'],
      ['Warehouse', 'postgres', '4', 'reconciled, 7 tables', 'Draftopen decisions 1'],
      ['Shop', 'postgres', '4', 'not imported from a file, 1 table', 'Finalapproved at version 4'],
    ]);
    expect(screen.getByRole('link', { name: 'Warehouse' })).toHaveAttribute('href', '/canvas/m1');
  });

  it('beyond the first ones are a link away', async () => {
    api.getWorkspaceOverview.mockResolvedValue(overview({
      models: Array.from({ length: MODELS_SHOWN + 3 }, (_, i) => model({ model_id: `m${i}`, title: `Model ${i}` })),
    }));
    render(<HomePage />);
    expect(await screen.findByRole('link', { name: '3 more models' })).toHaveAttribute('href', '/models');
    expect(within(await region('Models')).getAllByRole('row')).toHaveLength(MODELS_SHOWN + 1);
  });
});

describe('the page', () => {
  it('ends with the version, the maker and the documents behind its claims', async () => {
    render(<HomePage />);
    // By its text: a footer inside `main` has no landmark role of its own.
    const footer = screen.getByText('Mpingo Systems LLC').closest('footer')!;
    await waitFor(() => expect(footer).toHaveTextContent('ModelBox AI version 1.15.0'));
    expect(footer).toHaveTextContent('Single-node appliance');
    expect(within(footer).getByRole('link', { name: 'Proof Log' })).toHaveAttribute('href', '/docs?doc=proof');
    expect(within(footer).getByRole('link', { name: 'Security FAQ' })).toHaveAttribute('href', '/docs?doc=security');
  });

  it('reports audit events that could not be written, and nothing when all were', async () => {
    const { unmount } = render(<HomePage />);
    await region('Facts');
    expect(screen.queryByRole('alert')).toBeNull();
    unmount();
    api.getHealth.mockResolvedValue({ status: 'ok', version: '1.15.0', audit: { write_failures: 2, last_write_failure: 'x' } });
    render(<HomePage />);
    expect(await screen.findByRole('alert')).toHaveTextContent('2 audit events could not be written');
  });

  it('has no emoji', async () => {
    render(<HomePage />);
    await region('Facts');
    expect(screen.getByRole('main').textContent).not.toMatch(/\p{Extended_Pictographic}/u);
    expect('🔒').toMatch(/\p{Extended_Pictographic}/u); // The check finds one.
  });

  it('signed out, asks for no record and shows the steps without counts', async () => {
    useAuthStore.setState({ token: null, email: null, activeWorkspaceId: null, workspaces: [] });
    render(<HomePage />);
    const steps = within(await region('The governance workflow')).getAllByRole('listitem');
    expect(steps).toHaveLength(5);
    expect(steps.filter((li) => li.querySelector('strong'))).toEqual([]);
    expect(api.getWorkspaceOverview).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Sign in to your workspace' })).toBeInTheDocument();
  });
});
