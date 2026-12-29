'use client';

/**
 * Models — every saved model the signed-in user can see, each reopening at
 * `/canvas/<id>` exactly as it was saved (Sprint 8 Step 3).
 *
 * Until this page, a model could be reached only straight after creating it:
 * the canvas held its id in memory, so a reload or a new tab lost it, and
 * `listModels` was used by the diff panel alone.
 */

import { useEffect, useState } from 'react';
import Link from 'next/link';

import ModelsTable from '@/components/ModelsTable';
import { heading, link, page } from '@/components/decisions/styles';
import { ErrorState, LoadingState } from '@/components/ui';
import { listModels } from '@/lib/api';
import { errMessage } from '@/lib/errors';
import type { ModelInfo } from '@/types/schema';

export default function ModelsPage() {
  const [models, setModels] = useState<ModelInfo[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    const load = async () => {
      try {
        const found = await listModels();
        if (live) setModels(found);
      } catch (e) {
        if (live) setError(errMessage(e, 'The models could not be loaded.'));
      }
    };
    void load();
    return () => {
      live = false;
    };
  }, []);

  return (
    <main className="mb-page" style={page}>
      <Link href="/" style={link}>
        ← ModelBox AI
      </Link>
      <h1 style={heading}>Models</h1>
      {error && <ErrorState title="Models unavailable">{error}</ErrorState>}
      {!error && models === null && <LoadingState label="Loading models…" />}
      {models !== null && models.length === 0 && (
        <p>
          No saved models yet.{' '}
          <Link href="/import" style={link}>
            Import a schema export
          </Link>{' '}
          or{' '}
          <Link href="/" style={link}>
            synthesize one
          </Link>
          .
        </p>
      )}
      {models !== null && models.length > 0 && (
        <ModelsTable models={models} />
      )}
    </main>
  );
}
