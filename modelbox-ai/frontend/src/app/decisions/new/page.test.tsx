/**
 * Opening a decision: the form is there only when the server offers the act,
 * and sends what was entered and nothing else. That the offer and the route
 * agree for every role is `backend/tests/test_workspace_actions.py`.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { useAuthStore } from '@/store/authStore';
import type { Offer } from '@/types/decision';

import OpenDecisionPage from './page';

const api = vi.hoisted(() => ({
  getModel: vi.fn(),
  getWorkspaceActions: vi.fn(),
  listModels: vi.fn(),
  openDecision: vi.fn(),
}));
const push = vi.hoisted(() => vi.fn());
vi.mock('@/lib/api', () => api);
vi.mock('next/navigation', () => ({ useRouter: () => ({ push }) }));

const YES: Offer = { allowed: true, exception_available: false, reason: null };
const NO: Offer = { allowed: false, exception_available: false, reason: 'Action requires minimum role of MEMBER.' };

function offered(open_decision: Offer) {
  // The other acts get the opposite answer: the page must read its own.
  const other = open_decision.allowed ? NO : YES;
  api.getWorkspaceActions.mockResolvedValue({
    open_decision, import_schema: other, synthesize: other, test_provider: other, compare_deployed: other,
  });
}

const model = (model_id: string, title: string, workspace_id = 'w1') => ({
  model_id, workspace_id, title, target_dialect: 'postgres', version_number: 1,
});

beforeEach(() => {
  Object.values(api).forEach((fn) => fn.mockReset());
  push.mockReset();
  offered(YES);
  api.listModels.mockResolvedValue([model('m1', 'Warehouse'), model('m9', 'Another workspace’s', 'w2')]);
  api.getModel.mockResolvedValue({
    entities: [
      { entity_name: 'orders', columns: [{ name: 'order_id' }, { name: 'total' }] },
      { entity_name: 'customers', columns: [{ name: 'email' }] },
    ],
  });
  api.openDecision.mockResolvedValue({ decision_id: 'd1' });
  useAuthStore.setState({ token: 'a-token', email: 'dev@modelbox.ai', activeWorkspaceId: 'w1' });
});

const pick = (label: string, value: string, group = 'Governs 1') =>
  fireEvent.change(within(screen.getByRole('group', { name: group })).getByLabelText(label), { target: { value } });

describe('opening a decision', () => {
  it('sends the question, what it governs, and goes to its page', async () => {
    render(<OpenDecisionPage />);
    fireEvent.change(await screen.findByLabelText(/^Question/), { target: { value: '  Does a total include tax? ' } });
    await screen.findByRole('option', { name: 'Warehouse' });
    expect(screen.queryByRole('option', { name: 'Another workspace’s' })).toBeNull();
    pick('Model', 'm1');
    await screen.findByRole('option', { name: 'orders' });
    pick('Table', 'orders');
    pick('Column', 'total');
    fireEvent.click(screen.getByLabelText('Blocking'));
    fireEvent.change(screen.getByLabelText('Domain owner'), { target: { value: 'Finance' } });
    fireEvent.click(screen.getByRole('button', { name: 'Open the decision' }));
    await waitFor(() => expect(push).toHaveBeenCalledWith('/decisions/d1'));
    expect(api.openDecision).toHaveBeenCalledWith('w1', {
      question: 'Does a total include tax?',
      blocking: true,
      domain_owner: 'Finance',
      elements: [{ model_id: 'm1', entity_name: 'orders', column_name: 'total' }],
    });
  });

  it('governs several elements, each once, and leaves out one with no model', async () => {
    render(<OpenDecisionPage />);
    fireEvent.change(await screen.findByLabelText(/^Question/), { target: { value: 'What is an order?' } });
    await screen.findByRole('option', { name: 'Warehouse' });
    for (let i = 0; i < 3; i += 1) fireEvent.click(screen.getByRole('button', { name: 'Add another table or column' }));
    for (const group of ['Governs 1', 'Governs 2', 'Governs 3']) pick('Model', 'm1', group);
    await waitFor(() => expect(screen.getAllByRole('option', { name: 'orders' })).toHaveLength(3));
    pick('Table', 'orders', 'Governs 1');
    pick('Table', 'orders', 'Governs 2');
    // The third is the whole model, and the fourth was never filled in.
    fireEvent.click(screen.getByRole('button', { name: 'Open the decision' }));
    await waitFor(() => expect(api.openDecision).toHaveBeenCalled());
    expect(api.openDecision.mock.calls[0]![1].elements).toEqual([
      { model_id: 'm1', entity_name: 'orders', column_name: null },
      { model_id: 'm1', entity_name: null, column_name: null },
    ]);
  });

  it('says that a blocking decision with no model holds back nothing', async () => {
    render(<OpenDecisionPage />);
    fireEvent.click(await screen.findByLabelText('Blocking'));
    expect(screen.getByText(/With no model chosen above, it holds back no export/)).toBeInTheDocument();
    await screen.findByRole('option', { name: 'Warehouse' });
    pick('Model', 'm1');
    expect(screen.queryByText(/it holds back no export/)).toBeNull();
  });

  it('needs a question', async () => {
    render(<OpenDecisionPage />);
    const button = await screen.findByRole('button', { name: 'Open the decision' });
    expect(button).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/^Question/), { target: { value: '   ' } });
    expect(button).toBeDisabled();
  });

  it('shows the server’s reason and no form when it is not offered', async () => {
    offered(NO);
    render(<OpenDecisionPage />);
    expect(await screen.findByText('Not available: Action requires minimum role of MEMBER.')).toBeInTheDocument();
    expect(screen.queryByLabelText(/^Question/)).toBeNull();
    expect(screen.queryByRole('button', { name: 'Open the decision' })).toBeNull();
  });

  it('shows a refusal that comes at the act, and keeps what was entered', async () => {
    api.openDecision.mockRejectedValue(
      Object.assign(new Error('x'), { response: { status: 409, data: { detail: 'model m1 is not in this workspace' } } }));
    render(<OpenDecisionPage />);
    fireEvent.change(await screen.findByLabelText(/^Question/), { target: { value: 'What is an order?' } });
    fireEvent.click(screen.getByRole('button', { name: 'Open the decision' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('model m1 is not in this workspace');
    expect(screen.getByLabelText(/^Question/)).toHaveValue('What is an order?');
    expect(push).not.toHaveBeenCalled();
  });
});
