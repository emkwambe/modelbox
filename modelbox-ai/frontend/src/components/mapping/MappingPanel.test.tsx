import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import MappingPanel from './MappingPanel';
import { useCanvasStore } from '@/store/canvasStore';
import { DUTIES_LIMITS } from '@/lib/duties';
import type { Offer } from '@/types/decision';
import type { ApprovalLapse, MappingReport } from '@/types/mapping';

const api = vi.hoisted(() => ({
  acceptProposal: vi.fn(),
  approveMapping: vi.fn(),
  authorEntry: vi.fn(),
  createMapping: vi.fn(),
  exportMapping: vi.fn(),
  getLineage: vi.fn(),
  getMapping: vi.fn(),
  getMappingActions: vi.fn(),
  getModel: vi.fn(),
  listMappings: vi.fn(),
  listModels: vi.fn(),
  listWorkspaces: vi.fn(),
  proposeMappings: vi.fn(),
  rejectProposal: vi.fn(),
  removeEntry: vi.fn(),
}));
vi.mock('@/lib/api', () => api);

const DOC = {
  document_id: 'd1', workspace_id: 'w1', title: 'HR to dim', target_model_id: 'm1', source_model_id: 's1',
  source_model_title: 'HR', source_system: null, target_system: null, version: 1, status: 'draft',
  created_by_email: 'member@example.com', created_at: '2026-09-30T00:00:00Z',
};

function report(overrides: Partial<MappingReport> = {}): MappingReport {
  return {
    document: DOC,
    completeness: {
      total: 2, mapped: 0, explicitly_unmapped: 0, pending: 1, silent: 1, in_drift: 0, orphaned: 0,
      accepted_entries: 0, pending_proposals: 1, complete: false,
      summary: '0 of 2 target columns mapped, 0 explicitly unmapped, 1 silent; 1 pending review (1 proposals), 0 in drift; 0 accepted entries',
    },
    rows: [
      {
        target: { entity: 'dim_employee', column: 'email', exists: true, type: 'VARCHAR(25)' },
        status: 'pending', entry: null, drift: [],
        proposals: [{ proposal_id: 'p1', sources: [{ entity: 'EMPLOYEES', column: 'EMAIL', exists: true }],
                      name_similarity: 0.93, type_compatibility: 1, confidence: 0.951, method: 'name-type', method_version: '1' }],
      },
      {
        target: { entity: 'dim_employee', column: 'load_batch', exists: true, type: 'VARCHAR(20)' },
        status: 'silent', entry: null, drift: [], proposals: [],
      },
    ],
    ...overrides,
  };
}

function withRole(role: string) {
  api.listWorkspaces.mockResolvedValue([{ workspace_id: 'w1', name: 'W', role }]);
}

/** What the server says about approving it. */
function offered(offer: Partial<Offer>) {
  api.getMappingActions.mockResolvedValue({
    approve: { allowed: false, exception_available: false, reason: null, ...offer },
  });
}

beforeEach(() => {
  Object.values(api).forEach((fn) => fn.mockReset());
  useCanvasStore.setState({ modelId: 'm1', workspaceId: 'w1' });
  api.listMappings.mockResolvedValue([DOC]);
  api.getMapping.mockResolvedValue(report());
  offered({ allowed: false, reason: 'the document is not complete' });
  api.listModels.mockResolvedValue([{ model_id: 's1', workspace_id: 'w1', title: 'HR', target_dialect: 'postgres', version_number: 1 }]);
  api.getModel.mockResolvedValue({ entities: [{ entity_name: 'EMPLOYEES', columns: [{ name: 'EMAIL' }, { name: 'BATCH' }] }] });
});

describe('MappingPanel', () => {
  it('states completeness, and a pending proposal as pending with its scores', async () => {
    withRole('MEMBER');
    render(<MappingPanel onClose={() => {}} />);
    expect(await screen.findByRole('status')).toHaveTextContent('0 of 2 target columns mapped, 0 explicitly unmapped, 1 silent');
    expect(screen.getByLabelText('Completeness')).toHaveTextContent('Not complete');
    expect(screen.getByLabelText('Status of dim_employee.email')).toHaveTextContent('pending review');
    expect(screen.getByLabelText('Status of dim_employee.load_batch')).toHaveTextContent('silent');
    expect(screen.getByLabelText('Proposal for dim_employee.email')).toHaveTextContent(
      'EMPLOYEES.EMAIL · name 0.93 · type 1.00 · confidence 0.95');
  });

  it('accepts a proposal through the API, sending no decider', async () => {
    withRole('MEMBER');
    api.acceptProposal.mockResolvedValue(report());
    render(<MappingPanel onClose={() => {}} />);
    const proposal = await screen.findByLabelText('Proposal for dim_employee.email');
    await waitFor(() => expect(within(proposal).getByRole('button', { name: 'Accept' })).toBeInTheDocument());
    fireEvent.click(within(proposal).getByRole('button', { name: 'Accept' }));
    await waitFor(() => expect(api.acceptProposal).toHaveBeenCalledWith('d1', 'p1'));
    expect(api.acceptProposal.mock.calls[0]).toHaveLength(2);
  });

  it('writes an explicit unmapped entry for a silent column', async () => {
    withRole('MEMBER');
    api.authorEntry.mockResolvedValue(report());
    render(<MappingPanel onClose={() => {}} />);
    const kind = await screen.findByLabelText('Kind for dim_employee.load_batch');
    fireEvent.change(kind, { target: { value: 'constant' } });
    fireEvent.change(screen.getByLabelText('Rule for dim_employee.load_batch'), { target: { value: 'batch id' } });
    const entry = screen.getByLabelText('Entry for dim_employee.load_batch');
    fireEvent.click(within(entry).getByRole('button', { name: 'Save entry' }));
    await waitFor(() => expect(api.authorEntry).toHaveBeenCalledWith('d1', {
      target: { entity: 'dim_employee', column: 'load_batch' }, kind: 'constant', sources: [],
      fields: { rule_description: 'batch id' },
    }));
  });

  it('shows drift on an entry whose source column is gone', async () => {
    withRole('MEMBER');
    api.getMapping.mockResolvedValue(report({
      rows: [{
        target: { entity: 'dim_employee', column: 'email', exists: true },
        status: 'drift', drift: ['source column missing: EMPLOYEES.EMAIL'], proposals: [],
        entry: { entry_id: 'e1', mapping_key: 'M-0001', kind: 'mapped', revision: 1,
                 sources: [{ entity: 'EMPLOYEES', column: 'EMAIL', exists: false }], fields: {},
                 provenance_by: 'member@example.com', provenance_at: null },
      }],
    }));
    render(<MappingPanel onClose={() => {}} />);
    expect(await screen.findByRole('note')).toHaveTextContent('Drift: source column missing: EMPLOYEES.EMAIL');
    expect(screen.getByLabelText('Status of dim_employee.email')).toHaveTextContent('in drift');
  });

  it('gives a viewer no controls', async () => {
    withRole('VIEWER');
    render(<MappingPanel onClose={() => {}} />);
    await screen.findByText(/Only a member or above/);
    expect(screen.queryByRole('button', { name: 'Accept' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Propose mappings' })).toBeNull();
    expect(screen.queryByLabelText('Kind for dim_employee.load_batch')).toBeNull();
    // Control: the viewer still sees the document and can export it.
    expect(screen.getByRole('button', { name: 'Export' })).toBeInTheDocument();
  });
});

const LAPSE: ApprovalLapse = {
  approved_by_email: 'approver@example.com', approved_at: '2026-12-20T10:00:00Z',
  changes: [{ side: 'source', element: 'EMPLOYEES.EMAIL', what: 'changed type (VARCHAR(25) to INT)',
              model_id: 's1', entity: 'EMPLOYEES', column: 'EMAIL' }],
  unexplained: [], returned_to_draft_at: '2026-12-28T09:30:00Z', returned_to_draft_by: 'member@example.com',
};

describe('approval', () => {
  it('offers what the server offers, whatever the caller’s role: only the reason when it refuses', async () => {
    withRole('OWNER');
    render(<MappingPanel onClose={() => {}} />);
    const approval = await screen.findByLabelText('Approval');
    expect(await within(approval).findByText('Not available: the document is not complete')).toBeInTheDocument();
    expect(within(approval).queryByRole('button')).toBeNull();
  });

  it('approves without an exception, and asks again what may be done', async () => {
    withRole('APPROVER');
    offered({ allowed: true });
    api.approveMapping.mockResolvedValue(report({
      document: { ...DOC, status: 'approved', approved_by_email: 'approver@example.com', approved_at: '2026-12-20T10:00:00Z' },
    }));
    render(<MappingPanel onClose={() => {}} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Approve this mapping' }));
    await waitFor(() => expect(api.approveMapping).toHaveBeenCalledWith('d1', false));
    expect(await screen.findByText('Approved')).toBeInTheDocument();
    expect(screen.getByLabelText('Approval')).toHaveTextContent('by approver@example.com on 20 December 2026.');
    expect(screen.queryByRole('button', { name: 'Approve this mapping' })).toBeNull();
    await waitFor(() => expect(api.getMappingActions).toHaveBeenCalledTimes(2));
  });

  it('gives the exception only once it is understood for what it is', async () => {
    withRole('OWNER');
    offered({ exception_available: true, reason: 'you cannot approve a mapping document you shaped' });
    api.approveMapping.mockResolvedValue(report({
      document: { ...DOC, status: 'approved', approved_by_email: 'solo@example.com', single_operator_exception: true },
    }));
    render(<MappingPanel onClose={() => {}} />);
    const button = await screen.findByRole('button', { name: 'Approve this mapping under the exception' });
    expect(button).toBeDisabled();
    expect(screen.queryByRole('button', { name: 'Approve this mapping' })).toBeNull();
    fireEvent.click(screen.getByLabelText('I understand this is not an independent sign-off.'));
    fireEvent.click(button);
    await waitFor(() => expect(api.approveMapping).toHaveBeenCalledWith('d1', true));
    await waitFor(() => expect(screen.getByLabelText('Approval')).toHaveTextContent(
      'under a single-operator exception: not an independent sign-off.'));
  });

  it('shows the server’s refusal when it comes at the act', async () => {
    withRole('APPROVER');
    offered({ allowed: true });
    api.approveMapping.mockRejectedValue(
      Object.assign(new Error('x'), { response: { status: 409, data: { detail: 'already approved at version 3' } } }));
    render(<MappingPanel onClose={() => {}} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Approve this mapping' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('already approved at version 3');
  });

  it('says what returned it to draft, when, and links to the change', async () => {
    withRole('MEMBER');
    api.getMapping.mockResolvedValue(report({ lapse: LAPSE }));
    render(<MappingPanel onClose={() => {}} />);
    expect(await screen.findByText(
      'Returned to draft on 28 December 2026: EMPLOYEES.EMAIL changed type (VARCHAR(25) to INT).')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'See the change to EMPLOYEES.EMAIL' }))
      .toHaveAttribute('href', '/canvas/s1?table=EMPLOYEES&column=EMAIL');
  });

  it('lists several changes, links a change in the mapping to its row, and claims no date it was not given', async () => {
    withRole('MEMBER');
    api.getMapping.mockResolvedValue(report({ lapse: {
      ...LAPSE,
      returned_to_draft_at: null,
      changes: [...LAPSE.changes, { side: 'document', element: 'dim_employee.email', what: 'changed mapping',
                                     model_id: null, entity: 'dim_employee', column: 'email' }],
    } }));
    render(<MappingPanel onClose={() => {}} />);
    expect(await screen.findByText('Returned to draft (date not recorded). Changed since the approval:')).toBeInTheDocument();
    const href = screen.getByRole('link', { name: 'See the change to dim_employee.email' }).getAttribute('href')!;
    const target = document.getElementById(decodeURIComponent(href.slice(1)));
    expect(target).toHaveTextContent('dim_employee.email');
  });

  it('gives the server’s reason when it cannot name the column', async () => {
    withRole('MEMBER');
    const why = 'source model schema changed. Which column is not known: this approval kept a fingerprint';
    api.getMapping.mockResolvedValue(report({ lapse: { ...LAPSE, changes: [], unexplained: [why] } }));
    render(<MappingPanel onClose={() => {}} />);
    expect(await screen.findByText(`${why}.`)).toBeInTheDocument();
  });

  it('states the three limits of separation of duties beside it', async () => {
    withRole('VIEWER');
    render(<MappingPanel onClose={() => {}} />);
    const duties = await screen.findByRole('region', { name: 'Separation of duties' });
    for (const limit of DUTIES_LIMITS) expect(duties).toHaveTextContent(limit);
  });

  it('on its own page shows the one document, whatever is on the canvas', async () => {
    withRole('MEMBER');
    render(<MappingPanel documentId="d9" />);
    expect(await screen.findByRole('heading', { level: 1, name: 'Mapping: HR to dim' })).toBeInTheDocument();
    expect(api.getMapping).toHaveBeenCalledWith('d9');
    expect(api.listMappings).not.toHaveBeenCalled();
    expect(screen.queryByRole('button', { name: 'Close mapping' })).toBeNull();
    expect(screen.queryByLabelText('New mapping')).toBeNull();
    // The counts are outside the part that scrolls.
    const counts = screen.getByText(/0 of 2 target columns mapped/);
    expect(screen.getByRole('list', { name: 'Target columns' }).parentElement).not.toContainElement(counts);
  });
});
