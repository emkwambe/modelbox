'use client';

/**
 * Drift: one of the workspace's models, as designed, against a DDL export of
 * what is deployed. The same panel as on the canvas, with the model chosen
 * here instead of opened first.
 */

import { useCallback, useState } from 'react';
import Link from 'next/link';

import SignedInWorkspace from '@/components/SignedInWorkspace';
import { card, heading, lede, link, page } from '@/components/decisions/styles';
import DriftPanel from '@/components/drift/DriftPanel';
import { ErrorState, Field, LoadingState, Select, StatusText } from '@/components/ui';
import { listModels } from '@/lib/api';
import { useLoaded } from '@/lib/useLoaded';

export default function DriftPage() {
  return (
    <main className="mb-page" style={page}>
      <Link href="/" style={link}>
        ← ModelBox AI
      </Link>
      <h1 style={heading}>Drift</h1>
      <p style={lede}>
        Compare a model with a DDL export of the deployed schema. The file is read on this appliance and not saved, and
        nothing connects to the deployed database.
      </p>
      <SignedInWorkspace to="compare a model">
        {(workspaceId) => <Compare key={workspaceId} workspaceId={workspaceId} />}
      </SignedInWorkspace>
    </main>
  );
}

function Compare({ workspaceId }: { workspaceId: string }) {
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
  const model = picked || models.value[0]?.model_id;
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
      <div style={{ ...card, padding: 0, overflow: 'hidden' }}>
        {/* Keyed: one model's report is not shown under another's name. */}
        <DriftPanel key={model} model={model} />
      </div>
    </>
  );
}
