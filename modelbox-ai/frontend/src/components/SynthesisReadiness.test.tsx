/**
 * "Configured, not tested" only when a provider is configured; otherwise what
 * is missing and where to set it. A test says what came back, and only an
 * answer is shown as one.
 *
 * Negative control: the old rule, ready whenever signed in, fails the check on
 * an appliance with no provider.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import type { Offer } from '@/types/decision';
import type { HealthResponse, ProviderTestResult } from '@/types/schema';

import SynthesisReadiness, { SYNTHESIS_TASK } from './SynthesisReadiness';

function health(ready: boolean): HealthResponse {
  return {
    status: 'ok',
    providers: {
      problems: [],
      tasks: {
        [SYNTHESIS_TASK]: {
          label: 'synthesis',
          ready,
          providers: ready ? ['anthropic_cloud'] : [],
          model: ready ? 'a-model' : null,
          supports: [
            { provider: 'anthropic_cloud', label: 'Anthropic', key: 'ANTHROPIC_API_KEY' },
            { provider: 'gemini_cloud', label: 'Google Gemini', key: 'GEMINI_API_KEY' },
            { provider: 'local_ollama', label: 'Ollama', key: null },
          ],
        },
      },
    },
  };
}

/** The check, shared by the test and its negative control. */
function expectWhatIsMissing() {
  const status = screen.getByRole('status');
  expect(status).not.toHaveTextContent('Configured, not tested');
  expect(status).toHaveTextContent('No AI provider configured');
  expect(status).toHaveTextContent('Set one of ANTHROPIC_API_KEY, GEMINI_API_KEY');
  expect(status).toHaveTextContent('.env');
}

/** An appliance with a key, on which a setting stops every AI task. */
function stopped(): HealthResponse {
  const answer = health(true);
  const task = answer.providers!.tasks[SYNTHESIS_TASK]!;
  task.ready = false;
  task.problem = 'DISABLE_AIOHTTP_TRANSPORT is set on this appliance.';
  return answer;
}

/** The check, shared by the test and its negative control. */
function expectWhatStopsIt() {
  const status = screen.getByRole('status');
  expect(status).toHaveTextContent('Synthesis cannot run');
  expect(status).toHaveTextContent('DISABLE_AIOHTTP_TRANSPORT is set');
  expect(status).not.toHaveTextContent('Set one of');
}

describe('SynthesisReadiness', () => {
  it('says what stops it when that is not a missing key', () => {
    render(<SynthesisReadiness signedIn health={stopped()} />);
    expectWhatStopsIt();
  });

  it('negative control: without the problem, it asks for a key that is there', () => {
    render(
      <SynthesisReadiness
        signedIn
        health={stopped()}
        readinessOf={() => ({ ready: false, keys: ['ANTHROPIC_API_KEY'] })}
      />,
    );
    expect(expectWhatStopsIt).toThrow();
  });

  it('says a configured provider has not been tested, and never that it is ready', () => {
    render(<SynthesisReadiness signedIn health={health(true)} />);
    const status = screen.getByRole('status');
    expect(status).toHaveTextContent('Configured, not tested. Synthesis asks Anthropic (a-model) first.');
    expect(status).not.toHaveTextContent(/ready/i);
  });

  it('says what is missing and where to set it when none is', () => {
    render(<SynthesisReadiness signedIn health={health(false)} />);
    expectWhatIsMissing();
  });

  it('claims nothing while the answer is unknown', () => {
    render(<SynthesisReadiness signedIn health={null} />);
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('says nothing to someone not signed in', () => {
    render(<SynthesisReadiness signedIn={false} health={health(true)} />);
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('negative control: ready whenever signed in fails the check', () => {
    render(
      <SynthesisReadiness
        signedIn
        health={health(false)}
        readinessOf={() => ({ ready: true, keys: [] })}
      />,
    );
    expect(expectWhatIsMissing).toThrow();
  });
});

const YES: Offer = { allowed: true, exception_available: false, reason: null };
const NO: Offer = { allowed: false, exception_available: false, reason: 'Action requires minimum role of MEMBER.' };

async function tested(result: ProviderTestResult) {
  const onTest = vi.fn().mockResolvedValue(result);
  render(<SynthesisReadiness signedIn health={health(true)} offer={YES} onTest={onTest} />);
  fireEvent.click(screen.getByRole('button', { name: 'Test provider' }));
  await waitFor(() => expect(screen.getByRole('status')).not.toHaveTextContent('Configured, not tested'));
  expect(onTest).toHaveBeenCalledTimes(1);
  return screen.getByRole('status');
}

describe('the provider test', () => {
  it('says who answered', async () => {
    const status = await tested({ sent: true, answered: true, provider: 'Anthropic', model: 'a-model', problem: null });
    expect(status).toHaveTextContent('Anthropic (a-model) answered the test.');
  });

  it('says who did not, and why', async () => {
    const status = await tested({
      sent: true, answered: false, provider: 'Anthropic', model: 'a-model', problem: 'The key was refused.',
    });
    expect(status).toHaveTextContent('Anthropic (a-model) did not answer the test. The key was refused.');
  });

  it('says nothing was sent when nothing was', async () => {
    const status = await tested({
      sent: false, answered: false, provider: null, model: null, problem: 'Calls are turned off.',
    });
    expect(status).toHaveTextContent('The test was not sent. Calls are turned off.');
  });

  it('is offered only as the server offers it', () => {
    const { rerender } = render(<SynthesisReadiness signedIn health={health(true)} offer={NO} onTest={vi.fn()} />);
    expect(screen.queryByRole('button')).toBeNull();
    expect(screen.getByText('Not available: Action requires minimum role of MEMBER.')).toBeInTheDocument();
    // Before the server has answered, neither the control nor a refusal.
    rerender(<SynthesisReadiness signedIn health={health(true)} offer={null} onTest={vi.fn()} />);
    expect(screen.queryByRole('button')).toBeNull();
    expect(screen.queryByText(/Not available/)).toBeNull();
  });
});
