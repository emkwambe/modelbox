/**
 * One decision's page: the whole history in the server's order, each act's
 * control only when the server offers it, and the exception never reachable
 * without being told what it is.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { DUTIES_LIMITS } from '@/lib/duties';
import { useAuthStore } from '@/store/authStore';
import type { DecisionActions, DecisionDetail, DecisionEvent, Offer } from '@/types/decision';

import DecisionPage from './page';

const api = vi.hoisted(() => ({
  citeEvidence: vi.fn(),
  decide: vi.fn(),
  downloadDecision: vi.fn(),
  getDecision: vi.fn(),
  getDecisionActions: vi.fn(),
  listModels: vi.fn(),
  nameDomainOwner: vi.fn(),
  proposeAnswer: vi.fn(),
  signOff: vi.fn(),
}));
vi.mock('@/lib/api', () => api);
vi.mock('next/navigation', () => ({ useParams: () => ({ id: 'd1' }) }));

function event(id: string, kind: string, payload: Record<string, unknown>, over: Partial<DecisionEvent> = {}): DecisionEvent {
  return {
    event_id: id, kind, refers_to_event_id: null, actor_kind: 'person', actor_user_id: 'u1',
    actor_email: 'author@example.com', actor_name: null, recorder_user_id: 'u1', recorder_email: 'author@example.com',
    credential: 'bearer', channel: 'portal', attestation_status: null, recorded_at: '2026-12-20T10:00:00Z',
    occurred_on: null, payload, ...over,
  };
}

const EVENTS = [
  event('e1', 'opened', { question: 'What is an order?', blocking: true }),
  event('e2', 'proposed', { hypothesis: 'one row per basket', confidence: 0.4 }),
  event('e3', 'proposed', { hypothesis: 'one row per order' }, {
    actor_user_id: null, actor_kind: 'named', actor_email: null, actor_name: 'Head of Sales', channel: 'workshop',
  }),
];

function detail(over: Partial<DecisionDetail> = {}): DecisionDetail {
  return {
    decision_id: 'd1', workspace_id: 'w1', question: 'What is an order?', status: 'proposed', blocking: true,
    origin: 'person', hypothesis: 'one row per order', confidence: null, domain_owner: 'Sales', decided_event_id: null,
    attestation_status: null, settled_by: null, is_open: true, superseded_by: null,
    created_by_email: 'author@example.com', created_at: '2026-12-20T10:00:00Z', updated_at: '2026-12-20T10:00:00Z',
    elements: [{ model_id: 'm1', entity_name: 'orders', column_name: 'total', column_stable_id: 2, relationship_ref: null }],
    events: EVENTS, evidence: [], ...over,
  };
}

const NO: Offer = { allowed: false, exception_available: false, reason: 'Action requires minimum role of MEMBER.' };
const YES: Offer = { allowed: true, exception_available: false, reason: null };

function offers(over: Partial<DecisionActions> = {}) {
  api.getDecisionActions.mockResolvedValue({
    propose: NO, cite_evidence: NO, name_domain_owner: NO, decide: NO, sign_off: NO, ...over,
  });
}

beforeEach(() => {
  Object.values(api).forEach((fn) => fn.mockReset());
  api.getDecision.mockResolvedValue(detail());
  api.listModels.mockResolvedValue([{ model_id: 'm1', title: 'Sales orders' }]);
  offers();
  useAuthStore.setState({ token: 'a-token', email: 'dev@modelbox.ai', activeWorkspaceId: 'w1' });
});

describe('the decision page', () => {
  it('shows every event in the server’s order, and who said each and who entered it', async () => {
    render(<DecisionPage />);
    const items = within(await screen.findByRole('region', { name: 'History' })).getAllByRole('listitem');
    expect(items).toHaveLength(EVENTS.length);
    expect(items[0]).toHaveTextContent('Event 1 of 3 · 2026-12-20 10:00 UTCOpened, blockingWhat is an order?');
    expect(items[1]).toHaveTextContent('Proposed, confidence 0.40one row per basketauthor@example.com');
    expect(items[2]).toHaveTextContent('Head of Sales, by workshop, entered by author@example.com');
  });

  it('links a governed column to it on the canvas', async () => {
    render(<DecisionPage />);
    expect(await screen.findByRole('link', { name: 'orders.total' }))
      .toHaveAttribute('href', '/canvas/m1?table=orders&column=total');
    expect(await screen.findByText(/in Sales orders/)).toBeInTheDocument();
  });

  it('gives no controls the server does not offer, and says why', async () => {
    render(<DecisionPage />);
    const acts = await screen.findByRole('region', { name: 'What you can do' });
    expect(within(acts).queryByRole('button')).toBeNull();
    expect(within(acts).getAllByText(`Not available: ${NO.reason}`)).toHaveLength(5);
  });

  it('proposes, cites evidence, names the domain owner and decides through the API', async () => {
    offers({ propose: YES, cite_evidence: YES, name_domain_owner: YES, decide: YES });
    render(<DecisionPage />);
    const idle = (name: string) => waitFor(() => {
      const button = screen.getByRole('button', { name });
      expect(button).toBeEnabled();
      return button;
    });

    fireEvent.change(await screen.findByLabelText('Your answer'), { target: { value: ' one row per line ' } });
    fireEvent.click(await idle('Propose'));
    await waitFor(() => expect(api.proposeAnswer).toHaveBeenCalledWith('d1', 'one row per line'));

    fireEvent.change(screen.getByLabelText('Evidence'), { target: { value: 'Order policy, section 2' } });
    fireEvent.click(await idle('Cite'));
    await waitFor(() => expect(api.citeEvidence).toHaveBeenCalledWith('d1', 'document', 'Order policy, section 2'));

    await waitFor(() => expect(screen.getByLabelText('Evidence')).toHaveValue(''));
    fireEvent.change(screen.getByLabelText('Domain owner'), { target: { value: 'Finance' } });
    fireEvent.click(await idle('Save domain owner'));
    await waitFor(() => expect(api.nameDomainOwner).toHaveBeenCalledWith('d1', 'Finance'));

    // The latest proposal unless another is picked.
    expect(screen.getByLabelText('Proposal to accept')).toHaveValue('e3');
    fireEvent.change(screen.getByLabelText('Proposal to accept'), { target: { value: 'e2' } });
    fireEvent.click(await idle('Record my decision'));
    await waitFor(() => expect(api.decide).toHaveBeenCalledWith('d1', 'e2'));
  });

  it('signs off without an exception', async () => {
    offers({ sign_off: YES });
    api.signOff.mockResolvedValue(undefined);
    render(<DecisionPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Sign off' }));
    await waitFor(() => expect(api.signOff).toHaveBeenCalledWith('d1', false));
  });

  it('needs the exception to be understood before it can be used', async () => {
    offers({ sign_off: { allowed: false, exception_available: true, reason: 'you cannot settle a decision you shaped' } });
    api.signOff.mockResolvedValue(undefined);
    render(<DecisionPage />);
    const button = await screen.findByRole('button', { name: 'Sign off under the exception' });
    expect(button).toBeDisabled();
    // Before it is used: that it is recorded, and what as. The third limit's own words.
    const notice = screen.getByRole('group', { name: 'Single-operator exception' });
    expect(notice).toHaveTextContent('The act is recorded and labelled “not an independent sign-off”');
    expect(DUTIES_LIMITS[2]).toContain('the act is recorded and labelled "not an independent sign-off"');
    expect(screen.queryByRole('button', { name: 'Sign off' })).toBeNull();
    fireEvent.click(screen.getByLabelText('I understand this is not an independent sign-off.'));
    fireEvent.click(button);
    await waitFor(() => expect(api.signOff).toHaveBeenCalledWith('d1', true));
  });

  it('shows a sign-off under an exception as not an independent sign-off, in its state and its history', async () => {
    api.getDecision.mockResolvedValue(detail({
      status: 'decided', is_open: false, settled_by: 'single_operator_exception',
      events: [...EVENTS, event('e4', 'signed_off', { single_operator_exception: true })],
    }));
    render(<DecisionPage />);
    const items = within(await screen.findByRole('region', { name: 'History' })).getAllByRole('listitem');
    expect(items[3]).toHaveTextContent('Signed off under a single-operator exception: not an independent sign-off');
    expect(screen.queryByText('signed off')).toBeNull();
    expect(screen.getByText('not an independent sign-off', { selector: '.mb-badge' })).toBeInTheDocument();
  });

  it('shows a refusal that comes at the act, and reads the record again', async () => {
    offers({ sign_off: YES });
    api.signOff.mockRejectedValue(
      Object.assign(new Error('x'), { response: { status: 409, data: { detail: 'already signed off' } } }));
    render(<DecisionPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Sign off' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('already signed off');
    await waitFor(() => expect(api.getDecision).toHaveBeenCalledTimes(2));
  });

  it('states the three limits of separation of duties beside the sign-off', async () => {
    render(<DecisionPage />);
    const duties = await screen.findByRole('region', { name: 'Separation of duties' });
    for (const limit of DUTIES_LIMITS) expect(duties).toHaveTextContent(limit);
  });

  it('exports this decision', async () => {
    api.downloadDecision.mockResolvedValue(undefined);
    render(<DecisionPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Export this decision' }));
    await waitFor(() => expect(api.downloadDecision).toHaveBeenCalledWith('d1', 'markdown'));
  });
});
