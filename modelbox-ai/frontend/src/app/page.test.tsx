/**
 * The home page: what needs attention is read from the records, a record that
 * could not be read is never shown as "nothing", and what may be started is the
 * server's answer.
 */

import { existsSync } from 'node:fs';
import { join } from 'node:path';

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { NAVIGATION } from '@/components/home/HomeHeader';
import { SYNTHESIS_TASK } from '@/components/SynthesisReadiness';
import { useAuthStore } from '@/store/authStore';
import { useCanvasStore } from '@/store/canvasStore';
import type { Decision, Offer } from '@/types/decision';

import HomePage from './page';

const api = vi.hoisted(() => ({
  enqueueSynthesis: vi.fn(),
  getHealth: vi.fn(),
  getJob: vi.fn(),
  getModel: vi.fn(),
  getWorkspaceActions: vi.fn(),
  listDecisions: vi.fn(),
  listEgressEvents: vi.fn(),
  listModels: vi.fn(),
  listWorkspaceMappings: vi.fn(),
  testProvider: vi.fn(),
}));
const push = vi.hoisted(() => vi.fn());
vi.mock('@/lib/api', () => api);
vi.mock('next/navigation', () => ({ useRouter: () => ({ push }) }));

const YES: Offer = { allowed: true, exception_available: false, reason: null };
const NO: Offer = { allowed: false, exception_available: false, reason: 'Action requires minimum role of MEMBER.' };

const offers = (offer: Offer) =>
  api.getWorkspaceActions.mockResolvedValue({
    open_decision: offer, import_schema: offer, synthesize: offer, test_provider: offer,
  });

function decision(question: string, over: Partial<Decision>): Decision {
  return {
    decision_id: question, workspace_id: 'w1', question, status: 'open', blocking: false, origin: 'person',
    hypothesis: null, confidence: null, domain_owner: null, decided_event_id: null, attestation_status: null,
    settled_by: null, is_open: true, superseded_by: null, created_by_email: 'author@example.com',
    created_at: '2026-12-20T10:00:00Z', updated_at: '2026-12-20T10:00:00Z', elements: [], ...over,
  };
}

const mapping = (title: string, status: string, approval_lapsed: string[] = []) => ({
  document_id: title, workspace_id: 'w1', title, status, approval_lapsed, target_model_title: 'Warehouse',
  source_model_title: 'Shop', version: 1, created_at: '2026-12-20T10:00:00Z',
});

const model = (model_id: string, title: string, workspace_id = 'w1') => ({
  model_id, workspace_id, title, current_paradigm: '3NF', target_dialect: 'postgres', version_number: 2,
});

const HEALTH = {
  status: 'ok', version: '1.15.0', airgapped: false, audit: { write_failures: 0, last_write_failure: null },
  providers: {
    problems: [],
    tasks: {
      [SYNTHESIS_TASK]: {
        label: 'synthesis', ready: true, providers: ['a'], model: 'a-model',
        supports: [{ provider: 'a', label: 'Anthropic', key: 'ANTHROPIC_API_KEY' }],
      },
    },
  },
};

beforeEach(() => {
  Object.values(api).forEach((fn) => fn.mockReset());
  push.mockReset();
  offers(YES);
  api.getHealth.mockResolvedValue(HEALTH);
  api.listDecisions.mockResolvedValue([]);
  api.listEgressEvents.mockResolvedValue({ events: [], total: 3, unattributed: 0 });
  api.listModels.mockResolvedValue([model('m1', 'Warehouse'), model('m9', 'Another workspace’s', 'w2')]);
  api.listWorkspaceMappings.mockResolvedValue([]);
  useCanvasStore.setState({ sourcePrompt: null, paradigm: null });
  useAuthStore.setState({
    token: 'a-token', email: 'dev@modelbox.ai', activeWorkspaceId: 'w1',
    workspaces: [{ workspace_id: 'w1', name: 'A Consultancy With A Long Name, Northern Region', role: 'APPROVER' }],
  });
});

const region = (name: string) => screen.findByRole('region', { name });
const NOTHING = /^Nothing: no open blocking decision/;

describe('the header', () => {
  it('groups the pages, and every link leads to a page there is', () => {
    render(<HomePage />);
    const nav = screen.getByRole('navigation', { name: 'Pages' });
    for (const [group, pages] of Object.entries(NAVIGATION)) {
      const links = within(within(nav).getByRole('group', { name: group })).getAllByRole('link');
      expect(links.map((a) => [a.textContent, a.getAttribute('href')])).toEqual(pages.map((p) => [...p]));
      for (const [, href] of pages) expect(existsSync(join(__dirname, href, 'page.tsx')), href).toBe(true);
    }
    expect(Object.keys(NAVIGATION)).toEqual(['Work', 'Evidence', 'Admin']);
  });

  it('gives the version, and the workspace and role in full', async () => {
    render(<HomePage />);
    expect(await screen.findByText('version 1.15.0')).toBeInTheDocument();
    expect(screen.getByText('A Consultancy With A Long Name, Northern Region')).toBeInTheDocument();
    expect(screen.getByText('APPROVER')).toBeInTheDocument();
  });

  it('has no emoji anywhere on the page', async () => {
    const { container } = render(<HomePage />);
    await screen.findByText('version 1.15.0');
    expect(container.textContent).not.toMatch(/\p{Extended_Pictographic}/u);
    expect('🔒').toMatch(/\p{Extended_Pictographic}/u); // The check finds one.
  });
});

describe('needs attention', () => {
  it('lists what waits for somebody, and nothing that does not', async () => {
    api.listDecisions.mockResolvedValue([
      decision('Open and blocking', { blocking: true }),
      decision('Open, not blocking', {}),
      decision('Decided, not signed off', { blocking: true, status: 'decided' }),
      decision('Recorded for somebody', { status: 'decided', is_open: false, attestation_status: 'recorded' }),
      decision('Settled', { blocking: true, status: 'decided', is_open: false, settled_by: 'sign_off' }),
    ]);
    api.listWorkspaceMappings.mockResolvedValue([
      mapping('Lapsed', 'draft', ['source model schema changed']), mapping('Holds', 'approved'), mapping('New', 'draft'),
    ]);
    render(<HomePage />);
    const list = await within(await region('Needs attention')).findByRole('list', { name: 'Waiting' });
    await waitFor(() => expect(within(list).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      'Open and blockingBlocking decision, no answer yet.',
      'Decided, not signed offBlocking decision, awaiting sign-off.',
      'Recorded for somebodyNot yet confirmed by the person who decided.',
      'LapsedMapping approval lapsed: source model schema changed.',
    ]));
    expect(screen.queryByText(NOTHING)).toBeNull();
  });

  it('says there is nothing only when both lists were read', async () => {
    const { unmount } = render(<HomePage />);
    expect(await screen.findByText(NOTHING)).toBeInTheDocument();
    unmount();
    // Control: the same empty decisions beside mappings that could not be read.
    api.listWorkspaceMappings.mockRejectedValue(new Error('down'));
    render(<HomePage />);
    expect(await screen.findByText('The mappings could not be read. down')).toBeInTheDocument();
    expect(screen.queryByText(NOTHING)).toBeNull();
  });
});

describe('the controls', () => {
  it('reads each from the appliance', async () => {
    render(<HomePage />);
    const strip = await region('Controls');
    expect(await within(strip).findByText(/^Configured, not tested/)).toBeInTheDocument();
    await waitFor(() => expect(within(strip).getByRole('group', { name: 'Egress' })).toHaveTextContent('3 requests'));
    expect(within(strip).getByRole('group', { name: 'Air-gapped mode' })).toHaveTextContent('Off.');
    expect(within(strip).getByRole('group', { name: 'Audit trail' })).toHaveTextContent('No failed write');
    expect(api.listEgressEvents).toHaveBeenCalledWith({ event: 'ATTEMPT', limit: 1 });
  });

  it('reports audit events that could not be written, and air-gapped mode when it is on', async () => {
    api.getHealth.mockResolvedValue({ ...HEALTH, airgapped: true, audit: { write_failures: 2, last_write_failure: 'x' } });
    render(<HomePage />);
    const strip = await region('Controls');
    await waitFor(() =>
      expect(within(strip).getByRole('group', { name: 'Audit trail' })).toHaveTextContent('2 events could not be written'));
    expect(within(strip).getByRole('group', { name: 'Air-gapped mode' })).toHaveTextContent('On');
  });

  it('claims nothing about an appliance that did not answer', async () => {
    api.getHealth.mockRejectedValue(new Error('down'));
    render(<HomePage />);
    const strip = await region('Controls');
    await waitFor(() => expect(within(strip).getAllByText(/^Could not be read. down/)).toHaveLength(3));
    expect(within(strip).queryByText(/Configured/)).toBeNull();
  });

  it('tests the provider in this workspace, and counts the requests again', async () => {
    api.testProvider.mockResolvedValue({ sent: true, answered: true, provider: 'Anthropic', model: 'a-model', problem: null });
    render(<HomePage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Test provider' }));
    expect(await screen.findByText('Anthropic (a-model) answered the test.')).toBeInTheDocument();
    expect(api.testProvider).toHaveBeenCalledWith('w1');
    await waitFor(() => expect(api.listEgressEvents).toHaveBeenCalledTimes(2));
  });
});

describe('what may be started', () => {
  it('makes the import the primary action', async () => {
    render(<HomePage />);
    const primary = await screen.findByRole('link', { name: 'Import a schema export' });
    expect(primary).toHaveAttribute('href', '/import');
    const main = screen.getByRole('main');
    expect(Array.from(main.querySelectorAll('.mb-btn--primary'))).toEqual([primary]);
  });

  it('offers none of it when the server does not, and gives the reason for each', async () => {
    offers(NO);
    render(<HomePage />);
    // The import, the provider test and the synthesis.
    await waitFor(() =>
      expect(screen.getAllByText('Not available: Action requires minimum role of MEMBER.')).toHaveLength(3));
    expect(screen.queryByRole('link', { name: 'Import a schema export' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Test provider' })).toBeNull();
    fireEvent.change(screen.getByLabelText('What the model must hold'), { target: { value: 'orders' } });
    expect(screen.getByRole('button', { name: 'Synthesize model' })).toBeDisabled();
  });
});

describe('the models and the steps', () => {
  it('lists this workspace’s models only, and counts what the steps have reached', async () => {
    api.listDecisions.mockResolvedValue([decision('Open', {}), decision('Done', { status: 'decided', is_open: false })]);
    api.listWorkspaceMappings.mockResolvedValue([mapping('A', 'approved'), mapping('B', 'draft')]);
    render(<HomePage />);
    const models = await region('Models');
    expect(await within(models).findByRole('link', { name: 'Warehouse' })).toHaveAttribute('href', '/canvas/m1');
    expect(screen.queryByText('Another workspace’s')).toBeNull();
    const steps = within(await region('The work in five steps')).getAllByRole('listitem');
    expect(steps.map((li) => within(li).getByRole('link').textContent)).toEqual([
      'Import', 'Decide', 'Map', 'Approve', 'Export',
    ]);
    await waitFor(() => {
      expect(steps[0]).toHaveTextContent('1 model');
      expect(steps[1]).toHaveTextContent('1 open decision');
      expect(steps[2]).toHaveTextContent('2 mappings');
      expect(steps[3]).toHaveTextContent('1 of 2 mappings approved');
    });
  });
});

describe('the synthesis form', () => {
  it('starts from the prompt a library model came with, and opens the finished draft', async () => {
    useCanvasStore.setState({ sourcePrompt: 'Track orders', paradigm: '3NF' });
    api.enqueueSynthesis.mockResolvedValue({ job_id: 'j1' });
    api.getJob.mockResolvedValue({ job_id: 'j1', status: 'COMPLETED', result_model_id: 'm5' });
    api.getModel.mockResolvedValue({
      model_id: 'm5', paradigm: '3NF', entities: [], relationships: [], suggested_metrics: [],
    });
    render(<HomePage />);
    expect(await screen.findByLabelText('What the model must hold')).toHaveValue('Track orders');
    const button = screen.getByRole('button', { name: 'Synthesize model' });
    fireEvent.click(button);
    await waitFor(() => expect(push).toHaveBeenCalledWith('/canvas/m5'));
    expect(api.enqueueSynthesis).toHaveBeenCalledWith(expect.objectContaining({
      content: 'Track orders', target_paradigm: '3NF', workspace_id: 'w1',
    }));
  });

  it('says why a job failed', async () => {
    api.enqueueSynthesis.mockResolvedValue({ job_id: 'j1' });
    api.getJob.mockResolvedValue({ job_id: 'j1', status: 'FAILED', error: 'The key was refused.' });
    render(<HomePage />);
    fireEvent.change(await screen.findByLabelText('What the model must hold'), { target: { value: 'orders' } });
    fireEvent.click(screen.getByRole('button', { name: 'Synthesize model' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('The key was refused.');
  });
});

describe('signed out', () => {
  it('asks the appliance for no record, and asks for sign-in to synthesize', async () => {
    useAuthStore.setState({ token: null, email: null, activeWorkspaceId: null, workspaces: [], modalOpen: false });
    render(<HomePage />);
    await screen.findByText('version 1.15.0');
    for (const read of [api.listDecisions, api.listModels, api.listWorkspaceMappings, api.listEgressEvents]) {
      expect(read).not.toHaveBeenCalled();
    }
    fireEvent.change(screen.getByLabelText('What the model must hold'), { target: { value: 'orders' } });
    fireEvent.click(screen.getByRole('button', { name: 'Sign in to synthesize' }));
    expect(useAuthStore.getState().modalOpen).toBe(true);
    expect(api.enqueueSynthesis).not.toHaveBeenCalled();
  });
});
