'use client';

/**
 * What a page of one workspace's records shows before it has any: a session
 * still being read, nobody signed in, or no workspace chosen. Each is said in
 * words, and the records are asked for only once there is a workspace.
 */

import type { ReactNode } from 'react';

import { card, lede } from '@/components/decisions/styles';
import { Button, LoadingState, StatusText } from '@/components/ui';
import { useAuthStatus, useAuthStore } from '@/store/authStore';

interface SignedInWorkspaceProps {
  /** The rest of "Sign in to …": `see the mappings`. */
  to: string;
  children: (workspaceId: string) => ReactNode;
}

export default function SignedInWorkspace({ to, children }: SignedInWorkspaceProps) {
  const authStatus = useAuthStatus();
  const openModal = useAuthStore((s) => s.openModal);
  const workspaceId = useAuthStore((s) => s.activeWorkspaceId);
  if (authStatus === 'unknown') return <LoadingState label="Checking your session…" />;
  if (authStatus === 'signed-out') {
    return (
      <div style={card}>
        <p style={lede}>Sign in to {to}.</p>
        <div>
          <Button variant="primary" onClick={openModal}>
            Sign in
          </Button>
        </div>
      </div>
    );
  }
  if (!workspaceId) return <StatusText>No workspace is selected yet.</StatusText>;
  return <>{children(workspaceId)}</>;
}
