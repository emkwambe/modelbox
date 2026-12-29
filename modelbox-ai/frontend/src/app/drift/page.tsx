'use client';

/**
 * Drift: one of the workspace's models, as designed, against a DDL export of
 * what is deployed. The same panel as on the canvas, with the model chosen
 * here instead of opened first.
 */

import { Suspense, useCallback, useState } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';

import SignedInWorkspace from '@/components/SignedInWorkspace';
import { card, heading, lede, link, meta, page } from '@/components/decisions/styles';
import DriftPanel from '@/components/drift/DriftPanel';
import { ErrorState, Field, LoadingState, Select, StatusText } from '@/components/ui';
import { getWorkspaceOverview, listModels } from '@/lib/api';
import { utcDate } from '@/lib/dates';
import { ready, useLoaded } from '@/lib/useLoaded';

export default function DriftPage() {
  return (
    <main className="mb-page" style={page}>
      <h1 style={heading}>Drift</h1>
      <p style={lede}>
        Compare a model with a DDL export of the deployed schema. The file is read on this appliance and not saved, and
        nothing connects to the deployed database.
      </p>
      <SignedInWorkspace to="compare a model">
        {(workspaceId) => (
          <Suspense fallback={<LoadingState label="Loading the models…" />}>
            <Compare key={workspaceId} workspaceId={workspaceId} />
          </Suspense>
        )}
      </SignedInWorkspace>
    </main>
  );
}

/** What the latest comparison of this model counted. Its report is not kept. */
function LastComparison({ workspaceId, model }: { workspaceId: string; model: string }) {
  const [overview] = useLoaded(useCallback(() => getWorkspaceOverview(workspaceId), [workspaceId]));
  if (overview.state === 'failed') {
    return <StatusText tone="breaking">The latest comparison could not be read. {overview.message}</StatusText>;
  }
  const item = ready(overview)?.attention.find((a) => a.kind === 'drift' && a.subject_id === model);
  if (!item?.drift) return null;
  return (
    <section aria-label="Latest comparison" style={card}>
      <strong>
        {item.drift.breaking} breaking, {item.drift.non_breaking} non-breaking, {item.drift.informational} informational
      </strong>
      <span>{item.reason}</span>
      <span style={meta}>
        {item.since && `Compared ${utcDate(item.since)}. `}The deployed schema&apos;s file is not saved, so to read each
        difference, compare it again below.
      </span>
    </section>
  );
}

function Compare({ workspaceId }: { workspaceId: string }) {
  const asked = useSearchParams().get('model');
  const [picked, setPicked] = useState('');
  const [models, reload] = useLoaded(
    useCallback(async () => (await listModels()).filter((m) => m.workspace_id === workspaceId), [workspaceId]),
  );
  if (models.state === 'loading') return <LoadingState label="Loading the models…" />;
  if (models.state === 'failed') {
    return (
      <ErrorState kind={models.kind} title="The models could not be loaded" onRetry={reload}>
        {models.message}
      </ErrorState>
    );
  }
  // `/drift?model=…` starts at that model, if it is one of this workspace's.
  const linked = models.value.find((m) => m.model_id === asked)?.model_id;
  const model = picked || linked || models.value[0]?.model_id;
  if (!model) {
    return (
      <StatusText>
        No models in this workspace yet.{' '}
        <Link href="/import" style={link}>
          Import a schema export
        </Link>{' '}
        first.
      </StatusText>
    );
  }
  return (
    <>
      <Field label="Model">
        <Select value={model} onChange={(e) => setPicked(e.target.value)}>
          {models.value.map((m) => (
            <option key={m.model_id} value={m.model_id}>
              {m.title}
            </option>
          ))}
        </Select>
      </Field>
      <LastComparison workspaceId={workspaceId} model={model} />
      <div style={{ ...card, padding: 0, overflow: 'hidden' }}>
        {/* Keyed: one model's report is not shown under another's name. */}
        <DriftPanel key={model} model={model} />
      </div>
    </>
  );
}
