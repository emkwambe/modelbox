/**
 * Drafting a model with AI: the provider is tested in this workspace, a draft
 * opens on the canvas, a failure says why, and nothing the server refuses is
 * offered.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { SYNTHESIS_TASK } from '@/components/SynthesisReadiness';
import { useAuthStore } from '@/store/authStore';
import { useCanvasStore } from '@/store/canvasStore';
import type { Offer } from '@/types/decision';

import SynthesizePage from './page';

const api = vi.hoisted(() => ({
  enqueueSynthesis: vi.fn(),
  getHealth: vi.fn(),
  getJob: vi.fn(),
  getModel: vi.fn(),
  getWorkspaceActions: vi.fn(),
  testProvider: vi.fn(),
}));
const push = vi.hoisted(() => vi.fn());
vi.mock('@/lib/api', () => api);
vi.mock('next/navigation', () => ({ useRouter: () => ({ push }) }));

const YES: Offer = { allowed: true, exception_available: false, reason: null };
const NO: Offer = { allowed: false, exception_available: false, reason: 'Action requires minimum role of MEMBER.' };

const offers = (offer: Offer) =>
  api.getWorkspaceActions.mockResolvedValue({
    open_decision: offer, import_schema: offer, synthesize: offer, test_provider: offer, compare_deployed: offer,
  });

beforeEach(() => {
  Object.values(api).forEach((fn) => fn.mockReset());
  push.mockReset();
  offers(YES);
  api.getHealth.mockResolvedValue({
    status: 'ok', version: '1.15.0',
    providers: {
      problems: [],
      tasks: {
        [SYNTHESIS_TASK]: {
          label: 'synthesis', ready: true, providers: ['a'], model: 'a-model',
          supports: [{ provider: 'a', label: 'Anthropic', key: 'ANTHROPIC_API_KEY' }],
        },
      },
    },
  });
  useCanvasStore.setState({ sourcePrompt: null, paradigm: null });
  useAuthStore.setState({ token: 'a-token', email: 'dev@modelbox.ai', activeWorkspaceId: 'w1', modalOpen: false });
});

const content = () => screen.findByLabelText('What the model must hold');

describe('the AI provider', () => {
  it('is tested in this workspace', async () => {
    api.testProvider.mockResolvedValue({ sent: true, answered: true, provider: 'Anthropic', model: 'a-model', problem: null });
    render(<SynthesizePage />);
    const provider = await screen.findByRole('region', { name: 'AI provider' });
    expect(await within(provider).findByText(/^Configured, not tested/)).toBeInTheDocument();
    fireEvent.click(await within(provider).findByRole('button', { name: 'Test provider' }));
    expect(await screen.findByText('Anthropic (a-model) answered the test.')).toBeInTheDocument();
    expect(api.testProvider).toHaveBeenCalledWith('w1');
  });

  it('is not called configured when the appliance did not answer', async () => {
    api.getHealth.mockRejectedValue(new Error('down'));
    render(<SynthesizePage />);
    expect(await screen.findByRole('alert')).toHaveTextContent('could not be read. down');
    expect(screen.queryByText(/Configured/)).toBeNull();
  });
});

describe('the form', () => {
  it('starts from the prompt a library model came with, and opens the finished draft', async () => {
    useCanvasStore.setState({ sourcePrompt: 'Track orders', paradigm: '3NF' });
    api.enqueueSynthesis.mockResolvedValue({ job_id: 'j1' });
    api.getJob.mockResolvedValue({ job_id: 'j1', status: 'COMPLETED', result_model_id: 'm5' });
    api.getModel.mockResolvedValue({
      model_id: 'm5', paradigm: '3NF', entities: [], relationships: [], suggested_metrics: [],
    });
    render(<SynthesizePage />);
    expect(await content()).toHaveValue('Track orders');
    fireEvent.click(screen.getByRole('button', { name: 'Synthesize model' }));
    await waitFor(() => expect(push).toHaveBeenCalledWith('/canvas/m5'));
    expect(api.enqueueSynthesis).toHaveBeenCalledWith(expect.objectContaining({
      content: 'Track orders', target_paradigm: '3NF', workspace_id: 'w1',
    }));
  });

  it('says, before anything is sent, what is refused, what goes as written, and where a schema file goes', async () => {
    render(<SynthesizePage />);
    await content();
    const form = screen.getByRole('region', { name: 'Draft a model from a description' });
    expect(form).toHaveTextContent('kept with the job and sent to the provider as written');
    expect(form).toHaveTextContent('SQL that carries rows, such as INSERT, COPY or a VALUES list, is refused before that');
    expect(form).toHaveTextContent('Rows in another form, such as CSV, are not recognised, so leave them out');
    expect(within(form).getByRole('link', { name: 'import it' })).toHaveAttribute('href', '/import');
  });

  it('shows the server’s reason when the text is refused, and waits for no job', async () => {
    const reason = 'Not sent to an AI provider: the text holds an INSERT statement (line 2).';
    api.enqueueSynthesis.mockRejectedValue({ response: { status: 422, data: { detail: reason } } });
    render(<SynthesizePage />);
    fireEvent.change(await content(), { target: { value: 'INSERT INTO t VALUES (1)' } });
    fireEvent.click(screen.getByRole('button', { name: 'Synthesize model' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(reason);
    expect(await content()).toHaveValue('INSERT INTO t VALUES (1)');
    expect(api.getJob).not.toHaveBeenCalled();
  });

  it('says why a job failed', async () => {
    api.enqueueSynthesis.mockResolvedValue({ job_id: 'j1' });
    api.getJob.mockResolvedValue({ job_id: 'j1', status: 'FAILED', error: 'The key was refused.' });
    render(<SynthesizePage />);
    fireEvent.change(await content(), { target: { value: 'orders' } });
    fireEvent.click(screen.getByRole('button', { name: 'Synthesize model' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('The key was refused.');
  });

  it('is not offered when the server refuses it, nor is the test, each with the reason', async () => {
    offers(NO);
    render(<SynthesizePage />);
    await waitFor(() =>
      expect(screen.getAllByText('Not available: Action requires minimum role of MEMBER.')).toHaveLength(2));
    expect(screen.queryByRole('button', { name: 'Test provider' })).toBeNull();
    fireEvent.change(await content(), { target: { value: 'orders' } });
    expect(screen.getByRole('button', { name: 'Synthesize model' })).toBeDisabled();
  });

  it('asks for sign-in first', async () => {
    useAuthStore.setState({ token: null, email: null, activeWorkspaceId: null });
    render(<SynthesizePage />);
    fireEvent.change(await content(), { target: { value: 'orders' } });
    fireEvent.click(screen.getByRole('button', { name: 'Sign in to synthesize' }));
    expect(useAuthStore.getState().modalOpen).toBe(true);
    expect(api.enqueueSynthesis).not.toHaveBeenCalled();
  });
});
