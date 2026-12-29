'use client';

/**
 * The audit trail of the workspace: who did what, newest first, and the whole
 * of it as a file. For its admins; the server refuses anyone else, and the
 * page shows that answer. Reading changes nothing. Taking the file out is an
 * event of its own, recorded before the file is sent.
 */

import { useCallback, useState } from 'react';
import Link from 'next/link';

import SignedInWorkspace from '@/components/SignedInWorkspace';
import { card, heading, lede, link, meta, page, plainList, row } from '@/components/decisions/styles';
import { Badge, Button, ErrorState, LoadingState, StatusText } from '@/components/ui';
import { downloadAuditTrail, listAuditEvents } from '@/lib/api';
import { utcTime } from '@/lib/dates';
import { errMessage } from '@/lib/errors';
import { useLoaded } from '@/lib/useLoaded';
import type { AuditEvent } from '@/types/schema';

const PAGE_SIZE = 50;

export default function AuditPage() {
  return (
    <main className="mb-page" style={page}>
      <Link href="/" style={link}>
        ← ModelBox AI
      </Link>
      <h1 style={heading}>Audit</h1>
      <p style={lede}>
        Who did what in this workspace, newest first. An event says what kind of act it was and what it was done to,
        and not what the record contains. Sign-ins belong to no workspace and are not here.
      </p>
      <SignedInWorkspace to="see the audit trail">
        {(workspaceId) => <Trail key={workspaceId} workspaceId={workspaceId} />}
      </SignedInWorkspace>
    </main>
  );
}

function Trail({ workspaceId }: { workspaceId: string }) {
  const [offset, setOffset] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [found, reload] = useLoaded(
    useCallback(() => listAuditEvents(workspaceId, PAGE_SIZE, offset), [workspaceId, offset]),
  );

  async function save() {
    setBusy(true);
    setError(null);
    try {
      await downloadAuditTrail(workspaceId);
      reload(); // The export is an event too.
    } catch (e) {
      setError(errMessage(e, 'The export failed.'));
    } finally {
      setBusy(false);
    }
  }

  if (found.state === 'loading') return <LoadingState label="Loading the audit trail…" />;
  if (found.state === 'failed') {
    return (
      <ErrorState kind={found.kind} title="The audit trail could not be shown" onRetry={reload}>
        {found.message}
      </ErrorState>
    );
  }
  const { events, total } = found.value;
  return (
    <>
      <div style={row}>
        <Button loading={busy} onClick={() => void save()}>
          Export the trail (JSON Lines)
        </Button>
        <span style={meta}>Every event of this workspace, and not only this page.</span>
      </div>
      {error && <StatusText tone="breaking">{error}</StatusText>}
      {events.length === 0 ? (
        <StatusText>No events.</StatusText>
      ) : (
        <ol aria-label="Audit events" style={plainList}>
          {events.map((e) => (
            <li key={e.audit_id} style={card}>
              <div style={row}>
                <strong>{e.action.replace(/_/g, ' ').toLowerCase()}</strong>
                <Badge tone={e.outcome === 'SUCCESS' ? 'neutral' : 'breaking'}>{e.outcome.toLowerCase()}</Badge>
              </div>
              <p style={meta}>
                {e.actor_email ?? 'no account'} · {utcTime(e.occurred_at)}
              </p>
              {(e.resource_type || e.detail) && <p style={meta}>{about(e)}</p>}
            </li>
          ))}
        </ol>
      )}
      <div style={row}>
        <Button disabled={offset === 0} onClick={() => setOffset((o) => Math.max(0, o - PAGE_SIZE))}>
          Newer
        </Button>
        <Button disabled={offset + events.length >= total} onClick={() => setOffset((o) => o + PAGE_SIZE)}>
          Older
        </Button>
        <span style={meta}>
          {events.length > 0 ? `${offset + 1} to ${offset + events.length} of ${total}` : `${total} in all`}
        </span>
      </div>
    </>
  );
}

/** What it was done to, then the recorded detail: `data model 1f2e…: artifact ddl, dialect postgres`. */
function about(e: AuditEvent): string {
  const what = [e.resource_type?.replace(/_/g, ' '), e.resource_id].filter(Boolean).join(' ');
  const detail = Object.entries(e.detail ?? {})
    .filter(([, value]) => value !== null)
    .map(([key, value]) => `${key.replace(/_/g, ' ')} ${typeof value === 'object' ? JSON.stringify(value) : String(value)}`)
    .join(', ');
  return [what, detail].filter(Boolean).join(': ');
}
