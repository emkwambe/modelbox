'use client';

/**
 * Home: where the work stands in this workspace, and where to go next.
 *
 * Every figure is read from the record its own page shows. What the caller may
 * start here (an import, a synthesis, a provider test) is the server's answer,
 * from the checks those routes make.
 */

import { useCallback } from 'react';
import Link from 'next/link';

import ModelsTable from '@/components/ModelsTable';
import { NotAvailable } from '@/components/decisions/SettleControl';
import { heading, lede, link, page, row, stack, subheading } from '@/components/decisions/styles';
import ControlsStrip from '@/components/home/ControlsStrip';
import HomeHeader from '@/components/home/HomeHeader';
import NeedsAttention from '@/components/home/NeedsAttention';
import SynthesisForm from '@/components/home/SynthesisForm';
import Workflow from '@/components/home/Workflow';
import { Button, LinkButton, StatusText } from '@/components/ui';
import {
  getHealth,
  getWorkspaceActions,
  listDecisions,
  listEgressEvents,
  listModels,
  listWorkspaceMappings,
  testProvider,
} from '@/lib/api';
import { ready, useLoaded } from '@/lib/useLoaded';
import type { Loaded } from '@/lib/useLoaded';
import { useAuthStatus, useAuthStore } from '@/store/authStore';
import type { ModelInfo } from '@/types/schema';

/** The models listed here; the rest are on /models. */
const MODELS_SHOWN = 10;

/** One row is enough: the page shows the ledger's total. */
const countRequests = () => listEgressEvents({ event: 'ATTEMPT', limit: 1 });

export default function HomePage() {
  const authStatus = useAuthStatus();
  const openModal = useAuthStore((s) => s.openModal);
  const workspaceId = useAuthStore((s) => s.activeWorkspaceId);
  const workspace = useAuthStore((s) => s.workspaces.find((w) => w.workspace_id === s.activeWorkspaceId) ?? null);
  const signedIn = authStatus === 'signed-in';
  const [health] = useLoaded(getHealth);

  return (
    <main className="mb-page" style={{ ...page, maxWidth: 1120 }}>
      <HomeHeader version={ready(health)?.version ?? null} workspace={signedIn ? workspace : null} />
      {signedIn && workspaceId ? (
        // Keyed: nothing of the last workspace's stays on screen.
        <Overview key={workspaceId} workspaceId={workspaceId} health={health} />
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
            <div style={row}>
              <LinkButton href="/import">Import a schema export</LinkButton>
              <Button onClick={openModal}>Sign in</Button>
            </div>
          )}
          {signedIn && <StatusText>No workspace is selected yet.</StatusText>}
          <Workflow />
          <SynthesisForm signedIn={signedIn} offer={null} />
        </>
      )}
    </main>
  );
}

function Overview({
  workspaceId,
  health,
}: {
  workspaceId: string;
  health: React.ComponentProps<typeof ControlsStrip>['health'];
}) {
  const [actions] = useLoaded(useCallback(() => getWorkspaceActions(workspaceId), [workspaceId]));
  const [decisions] = useLoaded(useCallback(() => listDecisions(workspaceId), [workspaceId]));
  const [mappings] = useLoaded(useCallback(() => listWorkspaceMappings(workspaceId), [workspaceId]));
  const [models] = useLoaded(
    useCallback(async () => (await listModels()).filter((m) => m.workspace_id === workspaceId), [workspaceId]),
  );
  const [egress, readEgress] = useLoaded(countRequests);
  const offers = ready(actions);

  /** The test is a request like any other, so the count is read again after it. */
  const test = async () => {
    const result = await testProvider(workspaceId);
    readEgress();
    return result;
  };

  return (
    <>
      <div style={{ ...row, justifyContent: 'space-between' }}>
        <h1 style={heading}>Overview</h1>
        {offers?.import_schema.allowed && <LinkButton href="/import">Import a schema export</LinkButton>}
        {offers && !offers.import_schema.allowed && (
          <div>
            Import a schema export. <NotAvailable offer={offers.import_schema} />
          </div>
        )}
      </div>
      {actions.state === 'failed' && (
        <StatusText tone="breaking">What you may do here could not be read. {actions.message}</StatusText>
      )}
      <ControlsStrip health={health} egress={egress} testOffer={offers?.test_provider ?? null} onTest={test} />
      <NeedsAttention decisions={decisions} mappings={mappings} />
      <Workflow models={ready(models)} decisions={ready(decisions)} mappings={ready(mappings)} />
      <Models models={models} />
      <SynthesisForm signedIn offer={offers?.synthesize ?? null} />
    </>
  );
}

function Models({ models }: { models: Loaded<ModelInfo[]> }) {
  return (
    <section aria-label="Models" style={stack}>
      <h2 style={subheading}>Models</h2>
      {models.state === 'loading' && <StatusText>Loading the models…</StatusText>}
      {models.state === 'failed' && (
        <StatusText tone="breaking">The models could not be loaded. {models.message}</StatusText>
      )}
      {models.state === 'ready' && models.value.length === 0 && (
        <StatusText>No models yet. Import a schema export to make the first.</StatusText>
      )}
      {models.state === 'ready' && models.value.length > 0 && (
        <>
          <ModelsTable models={models.value.slice(0, MODELS_SHOWN)} />
          {models.value.length > MODELS_SHOWN && (
            <Link href="/models" style={link}>
              All {models.value.length} models
            </Link>
          )}
        </>
      )}
    </section>
  );
}
