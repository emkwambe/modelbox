'use client';

/**
 * Open a decision: put a question on the record, with what it is about, so
 * that a workshop's questions can be entered here and not through the API.
 *
 * Whether the caller may is the server's answer, from the check the route
 * itself makes; the form is shown only when it is yes, and the reason when it
 * is no. Opening a question answers nothing and settles nothing.
 */

import { useCallback, useId, useRef, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';

import SignedInWorkspace from '@/components/SignedInWorkspace';
import GovernedPicker, { NOTHING, governed } from '@/components/decisions/GovernedPicker';
import type { Choice } from '@/components/decisions/GovernedPicker';
import { NotAvailable } from '@/components/decisions/SettleControl';
import { heading, lede, link, meta, page, stack, subheading } from '@/components/decisions/styles';
import { Button, ErrorState, Field, Input, LoadingState, StatusText, Textarea } from '@/components/ui';
import { getWorkspaceActions, listModels, openDecision } from '@/lib/api';
import { errMessage } from '@/lib/errors';
import { ready, useLoaded } from '@/lib/useLoaded';
import { space } from '@/styles/tokens';

export default function OpenDecisionPage() {
  return (
    <main className="mb-page" style={page}>
      <Link href="/decisions" style={link}>
        ← Decisions
      </Link>
      <h1 style={heading}>Open a decision</h1>
      <p style={lede}>
        Put a question on the record: what must be decided, and which model, table or column it is about. Somebody then
        proposes an answer, and it is decided on its own page.
      </p>
      <SignedInWorkspace to="open a decision">
        {/* Keyed: one workspace's half-written question is not another's. */}
        {(workspaceId) => <IfOffered key={workspaceId} workspaceId={workspaceId} />}
      </SignedInWorkspace>
    </main>
  );
}

function IfOffered({ workspaceId }: { workspaceId: string }) {
  const [actions, reload] = useLoaded(useCallback(() => getWorkspaceActions(workspaceId), [workspaceId]));
  if (actions.state === 'loading') return <LoadingState label="Asking what you may do here…" />;
  if (actions.state === 'failed') {
    return (
      <ErrorState kind={actions.kind} title="This page could not be loaded" onRetry={reload}>
        {actions.message}
      </ErrorState>
    );
  }
  const offer = actions.value.open_decision;
  return offer.allowed ? <QuestionForm workspaceId={workspaceId} /> : <NotAvailable offer={offer} />;
}

function QuestionForm({ workspaceId }: { workspaceId: string }) {
  const router = useRouter();
  const blockingId = useId();
  const nextKey = useRef(1);
  const [question, setQuestion] = useState('');
  const [blocking, setBlocking] = useState(false);
  const [owner, setOwner] = useState('');
  const [rows, setRows] = useState<{ key: number; choice: Choice }[]>([{ key: 0, choice: NOTHING }]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [models] = useLoaded(
    useCallback(async () => (await listModels()).filter((m) => m.workspace_id === workspaceId), [workspaceId]),
  );
  const elements = governed(rows.map((r) => r.choice));

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const made = await openDecision(workspaceId, {
        question: question.trim(),
        blocking,
        domain_owner: owner.trim() || null,
        elements,
      });
      router.push(`/decisions/${made.decision_id}`);
    } catch (err) {
      setError(errMessage(err, 'The decision could not be opened.'));
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} style={{ ...stack, gap: space.lg }}>
      <Field label="Question" required description="One question, in the words the people answering it would use.">
        <Textarea rows={2} value={question} onChange={(e) => setQuestion(e.target.value)} />
      </Field>

      <section aria-label="What it governs" style={stack}>
        <h2 style={subheading}>What it governs</h2>
        <p style={meta}>Nothing can be added to this list once the question is open.</p>
        {models.state === 'failed' && (
          <StatusText tone="breaking">The models could not be read. {models.message}</StatusText>
        )}
        {models.state === 'ready' && models.value.length === 0 && (
          <p style={meta}>This workspace has no models yet. The question can still be opened.</p>
        )}
        {rows.map(({ key, choice }, i) => (
          <GovernedPicker
            key={key}
            position={i + 1}
            models={ready(models) ?? []}
            choice={choice}
            onChange={(next) => setRows((all) => all.map((r) => (r.key === key ? { key, choice: next } : r)))}
            onRemove={rows.length > 1 ? () => setRows((all) => all.filter((r) => r.key !== key)) : undefined}
          />
        ))}
        <div>
          <Button
            onClick={() => {
              const key = nextKey.current++;
              setRows((all) => [...all, { key, choice: NOTHING }]);
            }}
          >
            Add another table or column
          </Button>
        </div>
      </section>

      <div style={stack}>
        <label htmlFor={blockingId} style={{ display: 'flex', gap: space.sm, alignItems: 'flex-start' }}>
          <input id={blockingId} type="checkbox" checked={blocking} onChange={(e) => setBlocking(e.target.checked)} />
          <span>Blocking</span>
        </label>
        <p style={meta}>
          Until a blocking decision is settled, every export of the models it governs is labelled a draft.
          A question cannot be made blocking later.
          {blocking && elements.length === 0 && ' With no model chosen above, it holds back no export.'}
        </p>
      </div>

      <Field label="Domain owner" description="The domain that owns the question: Finance, Sales. Empty for none.">
        <Input maxLength={255} value={owner} onChange={(e) => setOwner(e.target.value)} />
      </Field>

      <div>
        <Button type="submit" variant="primary" loading={busy} disabled={!question.trim()}>
          Open the decision
        </Button>
      </div>
      <p style={meta}>It is recorded as opened by you.</p>
      {error && <StatusText tone="breaking">{error}</StatusText>}
    </form>
  );
}
