'use client';

/**
 * Draft a model with AI: whether a provider is configured, a test of it, and
 * the form. What the caller may start is the server's answer.
 */

import { useCallback } from 'react';

import SynthesisReadiness from '@/components/SynthesisReadiness';
import { card, heading, page } from '@/components/decisions/styles';
import SynthesisForm from '@/components/home/SynthesisForm';
import { LoadingState, StatusText } from '@/components/ui';
import { getHealth, getWorkspaceActions, testProvider } from '@/lib/api';
import { ready, useLoaded } from '@/lib/useLoaded';
import { useAuthStatus, useAuthStore } from '@/store/authStore';

export default function SynthesizePage() {
  const authStatus = useAuthStatus();
  const workspaceId = useAuthStore((s) => s.activeWorkspaceId);
  return (
    <main className="mb-page" style={page}>
      <h1 style={heading}>Draft a model with AI</h1>
      {authStatus === 'unknown' && <LoadingState label="Checking your session…" />}
      {authStatus === 'signed-out' && <SynthesisForm signedIn={false} offer={null} />}
      {authStatus === 'signed-in' &&
        (workspaceId ? (
          <Draft key={workspaceId} workspaceId={workspaceId} />
        ) : (
          <StatusText>No workspace is selected yet.</StatusText>
        ))}
    </main>
  );
}

function Draft({ workspaceId }: { workspaceId: string }) {
  const [health] = useLoaded(getHealth);
  const [actions] = useLoaded(useCallback(() => getWorkspaceActions(workspaceId), [workspaceId]));
  const offers = ready(actions);
  return (
    <>
      <section aria-label="AI provider" style={card}>
        {health.state === 'loading' && 'Reading…'}
        {health.state === 'failed' && (
          <StatusText tone="breaking">The AI provider&apos;s state could not be read. {health.message}</StatusText>
        )}
        {health.state === 'ready' && (
          <SynthesisReadiness
            signedIn
            health={health.value}
            offer={offers?.test_provider ?? null}
            onTest={() => testProvider(workspaceId)}
          />
        )}
      </section>
      {actions.state === 'failed' && (
        <StatusText tone="breaking">What you may do here could not be read. {actions.message}</StatusText>
      )}
      <SynthesisForm signedIn offer={offers?.synthesize ?? null} />
    </>
  );
}
