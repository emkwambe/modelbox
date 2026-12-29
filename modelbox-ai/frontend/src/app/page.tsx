'use client';

/**
 * Home: every model, decision and mapping of the workspace, with what still
 * stands between it and a final export.
 *
 * Every count, label, state and reason is a field of the server's overview,
 * which reads them from the records. What the caller may start here is the
 * server's answer too, from the checks those routes make.
 */

import { useCallback } from 'react';
import Link from 'next/link';

import { NotAvailable } from '@/components/decisions/SettleControl';
import { heading, lede, meta, page, row, stack } from '@/components/decisions/styles';
import Facts from '@/components/home/Facts';
import NeedsAttention from '@/components/home/NeedsAttention';
import OverviewModels from '@/components/home/OverviewModels';
import Workflow from '@/components/home/Workflow';
import { Button, ErrorState, LinkButton, LoadingState, StatusText } from '@/components/ui';
import { getHealth, getWorkspaceActions, getWorkspaceOverview } from '@/lib/api';
import { ready, useLoaded } from '@/lib/useLoaded';
import { useAuthStatus, useAuthStore } from '@/store/authStore';
import { color, space } from '@/styles/tokens';
import type { WorkspaceActions } from '@/types/decision';

export default function HomePage() {
  const authStatus = useAuthStatus();
  const openModal = useAuthStore((s) => s.openModal);
  const workspaceId = useAuthStore((s) => s.activeWorkspaceId);
  const [health] = useLoaded(getHealth);
  const signedIn = authStatus === 'signed-in';
  const failures = ready(health)?.audit?.write_failures ?? 0;

  return (
    <main className="mb-page" style={{ ...page, maxWidth: 1120, gap: space.xl }}>
      {failures > 0 && (
        <StatusText tone="breaking">
          {failures} audit {failures === 1 ? 'event' : 'events'} could not be written since the backend started. Its log
          says why.
        </StatusText>
      )}
      {signedIn && workspaceId ? (
        // Keyed: nothing of the last workspace's stays on screen.
        <Overview key={workspaceId} workspaceId={workspaceId} />
      ) : (
        <>
          <div style={stack}>
            <h1 style={heading}>A data modelling appliance for teams that review what they ship</h1>
            <p style={lede}>
              Bring in a schema, record the decisions behind it, map one model to another, and export DDL, dbt and data
              contracts that say whether they were approved.
            </p>
          </div>
          {authStatus === 'signed-out' && (
            <div>
              <Button variant="primary" onClick={openModal}>
                Sign in to your workspace
              </Button>
            </div>
          )}
          {signedIn && <StatusText>No workspace is selected yet.</StatusText>}
          <Workflow />
        </>
      )}
      <Footer version={ready(health)?.version ?? null} />
    </main>
  );
}

function Overview({ workspaceId }: { workspaceId: string }) {
  const [overview, reload] = useLoaded(useCallback(() => getWorkspaceOverview(workspaceId), [workspaceId]));
  const [actions] = useLoaded(useCallback(() => getWorkspaceActions(workspaceId), [workspaceId]));
  if (overview.state === 'loading') return <LoadingState label="Reading the workspace…" />;
  if (overview.state === 'failed') {
    return (
      <ErrorState kind={overview.kind} title="The workspace could not be read" onRetry={reload}>
        {overview.message}
      </ErrorState>
    );
  }
  const o = overview.value;
  return (
    <>
      <div style={stack}>
        <span style={meta}>Workspace overview{o.example_data && ' · example data'}</span>
        <h1 style={heading}>{o.title}</h1>
        <p style={lede}>
          Every model, decision and mapping in this workspace, with what still stands between it and a final, signed-off
          export.
        </p>
        {actions.state === 'failed' && (
          <StatusText tone="breaking">What you may do here could not be read. {actions.message}</StatusText>
        )}
        {actions.state === 'ready' && <Actions actions={actions.value} />}
      </div>
      <Facts ai={o.ai} egress={o.egress} />
      <NeedsAttention items={o.attention} />
      <Workflow overview={o} />
      <OverviewModels models={o.models} />
    </>
  );
}

/** What may be started from here. One the caller may not start is named with the reason. */
function Actions({ actions }: { actions: WorkspaceActions }) {
  const all = [
    { name: 'Import a schema export', href: '/import', variant: 'primary', offer: actions.import_schema },
    { name: 'Draft a model with AI', href: '/synthesize', variant: 'secondary', offer: actions.synthesize },
    { name: 'Compare with deployed', href: '/drift', variant: 'secondary', offer: actions.compare_deployed },
  ] as const;
  const refused = all.filter((a) => !a.offer.allowed);
  return (
    <>
      <div style={row}>
        {all
          .filter((a) => a.offer.allowed)
          .map((a) => (
            <LinkButton key={a.name} href={a.href} variant={a.variant}>
              {a.name}
            </LinkButton>
          ))}
      </div>
      {refused.map((a) => (
        <div key={a.name}>
          {a.name}. <NotAvailable offer={a.offer} />
        </div>
      ))}
    </>
  );
}

function Footer({ version }: { version: string | null }) {
  return (
    <footer style={{ ...row, ...meta, gap: space.lg, paddingTop: space.lg, borderTop: `1px solid ${color.neutral[200]}` }}>
      <span>ModelBox AI{version && ` version ${version}`}</span>
      <span>Single-node appliance</span>
      <span>Mpingo Systems LLC</span>
      <Link href="/docs?doc=proof" style={{ color: color.navy }}>
        Proof Log
      </Link>
      <Link href="/docs?doc=security" style={{ color: color.navy }}>
        Security FAQ
      </Link>
    </footer>
  );
}
