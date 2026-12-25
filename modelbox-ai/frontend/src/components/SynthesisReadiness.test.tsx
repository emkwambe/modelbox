/**
 * "Ready to synthesize" only when a provider is configured; otherwise what is
 * missing and where to set it.
 *
 * Negative control: the old rule, ready whenever signed in, fails the check on
 * an appliance with no provider.
 */

import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import type { HealthResponse } from '@/types/schema';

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
  expect(status).not.toHaveTextContent(/ready to synthesize/i);
  expect(status).toHaveTextContent('no AI provider configured');
  expect(status).toHaveTextContent('Set one of ANTHROPIC_API_KEY, GEMINI_API_KEY');
  expect(status).toHaveTextContent('.env');
}

describe('SynthesisReadiness', () => {
  it('says ready when a provider is configured', () => {
    render(<SynthesisReadiness signedIn health={health(true)} />);
    expect(screen.getByRole('status')).toHaveTextContent('✓ Signed in — ready to synthesize.');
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
