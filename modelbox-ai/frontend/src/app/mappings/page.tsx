'use client';

/**
 * Mappings: every source-to-target mapping in the workspace, and whether its
 * approval holds. "Approved" is the server's answer for this moment: a mapping
 * whose approval has lapsed is listed as a draft, with the reason.
 */

import { useCallback } from 'react';
import Link from 'next/link';

import SignedInWorkspace from '@/components/SignedInWorkspace';
import { card, heading, lede, link, meta, page, plainList, row } from '@/components/decisions/styles';
import { Badge, ErrorState, LoadingState, StatusText } from '@/components/ui';
import { listWorkspaceMappings } from '@/lib/api';
import { utcDate } from '@/lib/dates';
import { NOT_INDEPENDENT } from '@/lib/duties';
import { useLoaded } from '@/lib/useLoaded';
import type { MappingListItem } from '@/types/mapping';

export default function MappingsPage() {
  return (
    <main className="mb-page" style={page}>
      <Link href="/" style={link}>
        ← ModelBox AI
      </Link>
      <h1 style={heading}>Mappings</h1>
      <p style={lede}>
        Which source column fills each column of a target model. An approval covers one version of a mapping and the two
        models as they were: a change to any of them returns it to draft.
      </p>
      <SignedInWorkspace to="see the mappings">
        {(workspaceId) => <MappingList workspaceId={workspaceId} />}
      </SignedInWorkspace>
    </main>
  );
}

function MappingList({ workspaceId }: { workspaceId: string }) {
  const [mappings, reload] = useLoaded(useCallback(() => listWorkspaceMappings(workspaceId), [workspaceId]));
  if (mappings.state === 'loading') return <LoadingState label="Loading the mappings…" />;
  if (mappings.state === 'failed') {
    return (
      <ErrorState kind={mappings.kind} title="The mappings could not be loaded" onRetry={reload}>
        {mappings.message}
      </ErrorState>
    );
  }
  return (
    <>
      {mappings.value.length === 0 ? (
        <StatusText>No mappings yet.</StatusText>
      ) : (
        <ul aria-label="Mappings" style={plainList}>
          {mappings.value.map((m) => (
            <li key={m.document_id} style={card}>
              <Link href={`/mappings/${m.document_id}`} style={link}>
                {m.title}
              </Link>
              <Standing mapping={m} />
              <p style={meta}>
                From {m.source_model_title} to {m.target_model_title} · version {m.version}
              </p>
              <p style={meta}>
                Started {utcDate(m.created_at)}
                {m.created_by_email ? ` by ${m.created_by_email}` : ''}
              </p>
            </li>
          ))}
        </ul>
      )}
      <p style={meta}>
        To start one, open its target model from{' '}
        <Link href="/models" style={link}>
          Models
        </Link>{' '}
        and choose Mapping on the canvas.
      </p>
    </>
  );
}

function Standing({ mapping }: { mapping: MappingListItem }) {
  if (mapping.status === 'approved') {
    return (
      <div style={row}>
        <Badge tone="validated">approved</Badge>
        {mapping.single_operator_exception && <Badge tone="preview">{NOT_INDEPENDENT}</Badge>}
        <span style={meta}>
          by {mapping.approved_by_email}
          {mapping.approved_at ? ` on ${utcDate(mapping.approved_at)}` : ''}
        </span>
      </div>
    );
  }
  const lapsed = mapping.approval_lapsed ?? [];
  return (
    <div style={row}>
      <Badge>draft</Badge>
      {lapsed.length > 0 && <Badge tone="preview">approval lapsed</Badge>}
      {lapsed.length > 0 && <span style={meta}>Since the approval: {lapsed.join('; ')}.</span>}
    </div>
  );
}
