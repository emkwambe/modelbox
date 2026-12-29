/**
 * The decisions list: its filters follow the server's own fields, the exports
 * call the server's own routes, and an exception never reads as a sign-off.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { DUTIES_LIMITS } from '@/lib/duties';
import { useAuthStore } from '@/store/authStore';
import type { Decision } from '@/types/decision';

import DecisionsPage from './page';

const api = vi.hoisted(() => ({ downloadDecisions: vi.fn(), getWorkspaceActions: vi.fn(), listDecisions: vi.fn() }));
vi.mock('@/lib/api', () => api);

function decision(question: string, over: Partial<Decision>): Decision {
  return {
    decision_id: question, workspace_id: 'w1', question, status: 'open', blocking: false, origin: 'person',
    hypothesis: null, confidence: null, domain_owner: null, decided_event_id: null, attestation_status: null,
    settled_by: null, is_open: true, superseded_by: null, created_by_email: 'author@example.com',
    created_at: '2026-12-20T10:00:00Z', updated_at: '2026-12-20T10:00:00Z', elements: [], ...over,
  };
}

const ROWS = [
  decision('Open, not blocking', {}),
  decision('Decided, still blocking', { status: 'decided', blocking: true }),
  decision('Signed off', { status: 'decided', blocking: true, is_open: false, settled_by: 'sign_off' }),
  decision('Under an exception', {
    status: 'decided', blocking: true, is_open: false, settled_by: 'single_operator_exception',
  }),
  decision('Superseded', { status: 'superseded', blocking: true, is_open: false }),
];

/** The server's answer to whether the caller may open a decision. */
function mayOpen(allowed: boolean) {
  const offer = { allowed, exception_available: false, reason: allowed ? null : 'Action requires minimum role of MEMBER.' };
  api.getWorkspaceActions.mockResolvedValue({
    open_decision: offer, import_schema: offer, synthesize: offer, test_provider: offer, compare_deployed: offer,
  });
}

beforeEach(() => {
  Object.values(api).forEach((fn) => fn.mockReset());
  api.listDecisions.mockResolvedValue(ROWS);
  mayOpen(true);
  useAuthStore.setState({ token: 'a-token', email: 'dev@modelbox.ai', activeWorkspaceId: 'w1' });
});

function shown(): string[] {
  const list = screen.queryByRole('list', { name: 'Decisions' });
  return list ? within(list).getAllByRole('link').map((a) => a.textContent ?? '') : [];
}

describe('the decisions list', () => {
  it('leads to opening a decision when the server allows it, and gives its reason when not', async () => {
    const { unmount } = render(<DecisionsPage />);
    expect(await screen.findByRole('link', { name: 'Open a decision' })).toHaveAttribute('href', '/decisions/new');
    unmount();
    mayOpen(false);
    render(<DecisionsPage />);
    expect(await screen.findByText('Not available: Action requires minimum role of MEMBER.')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Open a decision' })).toBeNull();
  });

  it('filters by open, blocking and settled, and counts each', async () => {
    render(<DecisionsPage />);
    expect(await screen.findByRole('button', { name: 'All (5)' })).toBeInTheDocument();
    const expected: Record<string, string[]> = {
      'Open (2)': ['Open, not blocking', 'Decided, still blocking'],
      'Blocking (1)': ['Decided, still blocking'],
      'Settled (2)': ['Signed off', 'Under an exception'],
      'All (5)': ROWS.map((d) => d.question),
    };
    for (const [name, questions] of Object.entries(expected)) {
      fireEvent.click(screen.getByRole('button', { name }));
      expect(screen.getByRole('button', { name })).toHaveAttribute('aria-pressed', 'true');
      expect(shown()).toEqual(questions);
    }
  });

  it('shows an exception as not an independent sign-off', async () => {
    render(<DecisionsPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Settled (2)' }));
    const [signed, excepted] = screen.getAllByRole('listitem').filter((li) => within(li).queryByRole('link'));
    expect(signed).toHaveTextContent('signed off');
    expect(signed).not.toHaveTextContent('not an independent sign-off');
    expect(excepted).toHaveTextContent('not an independent sign-off');
  });

  it('exports every decision, and the open ones as the workshop agenda', async () => {
    api.downloadDecisions.mockResolvedValue(undefined);
    render(<DecisionsPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Export decisions' }));
    await waitFor(() => expect(api.downloadDecisions).toHaveBeenLastCalledWith('w1', 'all', 'markdown'));
    fireEvent.change(screen.getByLabelText('File format'), { target: { value: 'json' } });
    await waitFor(() => expect(screen.getByRole('button', { name: 'Workshop agenda' })).toBeEnabled());
    fireEvent.click(screen.getByRole('button', { name: 'Workshop agenda' }));
    await waitFor(() => expect(api.downloadDecisions).toHaveBeenLastCalledWith('w1', 'open', 'json'));
  });

  it('shows why an export was refused', async () => {
    api.downloadDecisions.mockRejectedValue(
      Object.assign(new Error('x'), { response: { status: 503, data: { detail: 'the export could not be recorded' } } }));
    render(<DecisionsPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Export decisions' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('the export could not be recorded');
  });

  it('states the three limits of separation of duties', async () => {
    render(<DecisionsPage />);
    const duties = await screen.findByRole('region', { name: 'Separation of duties' });
    for (const limit of DUTIES_LIMITS) expect(duties).toHaveTextContent(limit);
  });
});
