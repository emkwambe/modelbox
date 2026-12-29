'use client';

/**
 * A first draft of a model from a description: the form, and the wait for its
 * background job. The draft opens on the canvas for a person to review.
 *
 * "Synthesize this model" on the canvas comes back here with a library
 * template's own description, so the form starts from it.
 */

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';

import TemplateLibraryModal from '@/components/TemplateLibraryModal';
import { NotAvailable } from '@/components/decisions/SettleControl';
import { meta, row, stack, subheading } from '@/components/decisions/styles';
import { Button, Field, Input, Select, StatusText, Textarea } from '@/components/ui';
import { enqueueSynthesis, getJob, getModel } from '@/lib/api';
import { errMessage } from '@/lib/errors';
import type { Template } from '@/lib/templates';
import { useAuthStore } from '@/store/authStore';
import { useCanvasStore } from '@/store/canvasStore';
import type { Offer } from '@/types/decision';
import type { Paradigm, SynthesizeResponse } from '@/types/schema';

const PARADIGMS: Paradigm[] = ['3NF', 'KIMBALL', 'DATA_VAULT', 'OBT'];

const POLL_INTERVAL_MS = 2000;
const POLL_MAX_ATTEMPTS = 150; // ~5 minutes

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** Poll a job to completion and return the finished model. */
async function finished(jobId: string, onProgress: (text: string) => void): Promise<SynthesizeResponse> {
  let last = 'PENDING';
  for (let attempt = 0; attempt < POLL_MAX_ATTEMPTS; attempt += 1) {
    const job = await getJob(jobId);
    if (job.status === 'COMPLETED' && job.result_model_id) return getModel(job.result_model_id);
    if (job.status === 'FAILED') throw new Error(job.error ?? 'Synthesis failed.');
    last = job.status;
    onProgress(job.status === 'PROCESSING' ? 'Synthesizing…' : 'Queued…');
    await sleep(POLL_INTERVAL_MS);
  }
  // A job still queued at the deadline never started, which is a different
  // fault from one that started and ran long, and the status says which.
  const minutes = Math.round((POLL_MAX_ATTEMPTS * POLL_INTERVAL_MS) / 60000);
  throw new Error(
    last === 'PENDING'
      ? `Synthesis never started — the job was still queued after ${minutes} minutes. ` +
        'Nothing is consuming the queue: check that the modelbox-worker container is running.'
      : `Synthesis is still running after ${minutes} minutes. The job has not failed; ` +
        'it may finish on its own, or the provider may be unresponsive — check the worker logs.',
  );
}

interface SynthesisFormProps {
  signedIn: boolean;
  /** Whether the caller may ask for a synthesis here. Null until the server has answered. */
  offer: Offer | null;
}

export default function SynthesisForm({ signedIn, offer }: SynthesisFormProps) {
  const router = useRouter();
  const loadModel = useCanvasStore((s) => s.loadModel);
  const loadGraph = useCanvasStore((s) => s.loadGraph);
  const sourcePrompt = useCanvasStore((s) => s.sourcePrompt);
  const sourceParadigm = useCanvasStore((s) => s.paradigm);
  const openModal = useAuthStore((s) => s.openModal);
  const workspaceId = useAuthStore((s) => s.activeWorkspaceId);
  const [content, setContent] = useState('');
  const [paradigm, setParadigm] = useState<Paradigm>('KIMBALL');
  const [dialect, setDialect] = useState('snowflake');
  const [progress, setProgress] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showLibrary, setShowLibrary] = useState(false);

  // Never overwrite something already typed.
  useEffect(() => {
    if (!sourcePrompt) return;
    setContent((current) => (current.trim() ? current : sourcePrompt));
    if (sourceParadigm) setParadigm(sourceParadigm);
  }, [sourcePrompt, sourceParadigm]);

  function handleUsePrompt(t: Template) {
    setContent(t.rawPrompt);
    setParadigm(t.paradigm);
    setShowLibrary(false);
  }

  function handleLoadGraph(t: Template) {
    // Carry the prompt with the graph: the canvas sends the reader back here with it.
    loadGraph(t.entities, t.relationships, t.paradigm, t.rawPrompt);
    setShowLibrary(false);
    router.push('/canvas');
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!signedIn) {
      openModal();
      return;
    }
    setError(null);
    setProgress('Queued…');
    try {
      const { job_id } = await enqueueSynthesis({
        source_type: 'natural_language',
        content,
        target_paradigm: paradigm,
        dialect,
        workspace_id: workspaceId,
      });
      const model = await finished(job_id, setProgress);
      loadModel(model);
      router.push(`/canvas/${model.model_id}`);
    } catch (err) {
      setError(errMessage(err, 'Synthesis failed.'));
    } finally {
      setProgress(null);
    }
  }

  const refused = signedIn && offer !== null && !offer.allowed;
  return (
    <section id="synthesize" aria-label="Draft a model from a description" style={stack}>
      <h2 style={subheading}>Draft a model from a description</h2>
      <p style={meta}>
        An AI provider writes a first draft from your description, for a modeller to review and edit. The description is
        kept with the job and sent to the provider as written, and the request is in the egress ledger. SQL that carries
        rows, such as INSERT, COPY or a VALUES list, is refused before that. Rows in another form, such as CSV, are not
        recognised, so leave them out. To bring in a schema file,{' '}
        <Link href="/import" className="mb-link">
          import it
        </Link>
        .
      </p>
      <form onSubmit={submit} style={stack}>
        <Field label="What the model must hold">
          <Textarea
            rows={5}
            value={content}
            onChange={(e) => setContent(e.target.value)}
            placeholder="Track customers, orders, subscriptions and monthly recurring revenue"
          />
        </Field>
        <div style={{ ...row, alignItems: 'flex-end' }}>
          {/* Aligned at their labels: the two controls differ in height. */}
          <div style={{ ...row, alignItems: 'flex-start' }}>
            <Field label="Paradigm">
              <Select value={paradigm} onChange={(e) => setParadigm(e.target.value as Paradigm)}>
                {PARADIGMS.map((p) => (
                  <option key={p} value={p}>
                    {p}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Dialect">
              <Input value={dialect} onChange={(e) => setDialect(e.target.value)} />
            </Field>
          </div>
          <Button type="submit" loading={progress !== null} disabled={!content.trim() || refused}>
            {progress ?? (signedIn ? 'Synthesize model' : 'Sign in to synthesize')}
          </Button>
          <Button variant="ghost" onClick={() => setShowLibrary(true)}>
            Explore the requirements library
          </Button>
        </div>
      </form>
      {refused && <NotAvailable offer={offer} />}
      {progress && (
        <p style={meta}>It runs as a background job, so it does not time out. It can take a couple of minutes.</p>
      )}
      {error && <StatusText tone="breaking">{error}</StatusText>}
      {showLibrary && (
        <TemplateLibraryModal
          onClose={() => setShowLibrary(false)}
          onUsePrompt={handleUsePrompt}
          onLoadGraph={handleLoadGraph}
        />
      )}
    </section>
  );
}
