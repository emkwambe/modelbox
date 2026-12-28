'use client';

/**
 * /mappings/<id>: a mapping on a page of its own, so that an approver can be
 * sent a link to what they are asked to approve. The same panel as on the
 * canvas, filling the page: its counts stay in view while the columns scroll.
 */

import { useParams } from 'next/navigation';

import MappingPanel from '@/components/mapping/MappingPanel';
import { Button, LoadingState } from '@/components/ui';
import { useAuthStatus, useAuthStore } from '@/store/authStore';

export default function MappingPage() {
  const { id } = useParams<{ id: string }>();
  const authStatus = useAuthStatus();
  const openModal = useAuthStore((s) => s.openModal);

  return (
    // The top padding clears the fixed account badge.
    <main className="mb-page" style={{ height: '100dvh', paddingTop: 48, maxWidth: 960, margin: '0 auto' }}>
      {authStatus === 'unknown' && <LoadingState label="Checking your session…" />}
      {authStatus === 'signed-out' && (
        <div className="mb-state">
          <p>Sign in to see this mapping.</p>
          <Button variant="primary" onClick={openModal}>
            Sign in
          </Button>
        </div>
      )}
      {authStatus === 'signed-in' && <MappingPanel key={id} documentId={id} />}
    </main>
  );
}
