'use client';

/**
 * One decision: what was asked, what was answered and by whom, the evidence,
 * and the whole history in order.
 *
 * Every act is the server's to allow. The page asks `/actions` what the caller
 * may do now and shows either the control or the server's reason; the act's
 * route checks again, and a refusal there is shown as it comes.
 */

import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';

import DecisionBadges from '@/components/decisions/DecisionBadges';
import DutiesLimits from '@/components/decisions/DutiesLimits';
import SettleControl, { NotAvailable } from '@/components/decisions/SettleControl';
import {
  actHeading,
  card,
  heading,
  link,
  meta,
  page,
  plainList,
  row,
  stack,
  subheading,
} from '@/components/decisions/styles';
import { canvasHref, elementLabel, eventText, whoSaid } from '@/components/decisions/wording';
import { Badge, Button, ErrorState, Field, Input, LoadingState, Select, StatusText, Textarea } from '@/components/ui';
import {
  citeEvidence,
  decide,
  downloadDecision,
  getDecision,
  getDecisionActions,
  listModels,
  nameDomainOwner,
  proposeAnswer,
  signOff,
} from '@/lib/api';
import { utcDate, utcTime } from '@/lib/dates';
import { errMessage, errorKind } from '@/lib/errors';
import type { ErrorKind } from '@/lib/errors';
import { useAuthStatus, useAuthStore } from '@/store/authStore';
import type { DecisionActions, DecisionDetail, DecisionExportFormat, Offer } from '@/types/decision';

/** An act's controls when the server offers it, and its reason when it does not. */
function Act({ title, offer, children }: { title: string; offer: Offer; children: React.ReactNode }) {
  return (
    <section aria-label={title} style={card}>
      <h3 style={actHeading}>{title}</h3>
      {offer.allowed ? children : <NotAvailable offer={offer} />}
    </section>
  );
}

export default function DecisionPage() {
  const { id } = useParams<{ id: string }>();
  const authStatus = useAuthStatus();
  const openModal = useAuthStore((s) => s.openModal);
  const signedIn = authStatus === 'signed-in';

  const [decision, setDecision] = useState<DecisionDetail | null>(null);
  const [actions, setActions] = useState<DecisionActions | null>(null);
  const [titles, setTitles] = useState<Record<string, string>>({});
  const [failure, setFailure] = useState<{ kind: ErrorKind; message: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [answer, setAnswer] = useState('');
  const [evidenceKind, setEvidenceKind] = useState<'document' | 'note'>('document');
  const [evidence, setEvidence] = useState('');
  const [owner, setOwner] = useState('');
  const [accepted, setAccepted] = useState('');
  const [format, setFormat] = useState<DecisionExportFormat>('markdown');

  const load = useCallback(async () => {
    try {
      const [found, offered] = await Promise.all([getDecision(id), getDecisionActions(id)]);
      setDecision(found);
      setActions(offered);
      setOwner(found.domain_owner ?? '');
      setFailure(null);
    } catch (e) {
      setFailure({ kind: errorKind(e), message: errMessage(e, 'The decision could not be loaded.') });
    }
  }, [id]);

  useEffect(() => {
    if (!signedIn) return;
    void load();
    listModels()
      .then((all) => setTitles(Object.fromEntries(all.map((m) => [m.model_id, m.title]))))
      .catch(() => setTitles({}));
  }, [signedIn, load]);

  /** Do one act, then read the record and the offers again: both may have moved. */
  async function run(action: () => Promise<unknown>, done?: () => void) {
    setBusy(true);
    setError(null);
    try {
      await action();
      done?.();
    } catch (e) {
      setError(errMessage(e));
    }
    await load();
    setBusy(false);
  }

  async function save() {
    setError(null);
    try {
      await downloadDecision(id, format);
    } catch (e) {
      setError(errMessage(e, 'The export failed.'));
    }
  }

  const proposals = decision?.events.filter((e) => e.kind === 'proposed') ?? [];
  // The latest proposal is the one on the table; an earlier one can be picked.
  const chosen = accepted || proposals[proposals.length - 1]?.event_id || '';

  return (
    <main className="mb-page" style={page}>
      <Link href="/decisions" style={link}>
        ← Decisions
      </Link>
      {authStatus === 'signed-out' && (
        <div style={card}>
          <p style={{ margin: 0 }}>Sign in to see this decision.</p>
          <div>
            <Button variant="primary" onClick={openModal}>
              Sign in
            </Button>
          </div>
        </div>
      )}
      {failure && (
        <ErrorState kind={failure.kind} title="The decision could not be loaded" onRetry={() => void load()}>
          {failure.message}
        </ErrorState>
      )}
      {authStatus !== 'signed-out' && !failure && (!decision || !actions) && <LoadingState label="Loading the decision…" />}

      {decision && actions && !failure && (
        <>
          <h1 style={heading}>{decision.question}</h1>
          <DecisionBadges decision={decision} />
          <p style={meta}>
            {decision.domain_owner ? `Domain owner: ${decision.domain_owner}` : 'No domain owner'} · opened{' '}
            {utcDate(decision.created_at)} by {decision.created_by_email}
          </p>
          {decision.hypothesis && (
            <p style={{ margin: 0 }}>
              <strong>{decision.status === 'decided' ? 'Answer' : 'Proposed answer'}:</strong> {decision.hypothesis}
            </p>
          )}
          {decision.superseded_by && (
            <p style={{ margin: 0 }}>
              Superseded by{' '}
              <Link href={`/decisions/${decision.superseded_by}`} style={link}>
                its replacement
              </Link>
              .
            </p>
          )}

          <section aria-label="What it governs" style={stack}>
            <h2 style={subheading}>What it governs</h2>
            {decision.elements.length === 0 ? (
              <p style={meta}>No model or column.</p>
            ) : (
              <ul style={{ margin: 0 }}>
                {decision.elements.map((e) => (
                  <li key={`${e.model_id} ${elementLabel(e)}`}>
                    <Link href={canvasHref(e.model_id, e.entity_name, e.column_name)} style={link}>
                      {elementLabel(e)}
                    </Link>{' '}
                    in {titles[e.model_id] ?? 'a model'}
                  </li>
                ))}
              </ul>
            )}
          </section>

          {error && <StatusText tone="breaking">{error}</StatusText>}

          <section aria-label="What you can do" style={stack}>
            <h2 style={subheading}>What you can do</h2>

            <section aria-label="Sign off" style={card}>
              <h3 style={actHeading}>Sign off</h3>
              <SettleControl
                offer={actions.sign_off}
                label="Sign off"
                busy={busy}
                onSettle={(exception) => void run(() => signOff(id, exception))}
              />
              <DutiesLimits rule="Whoever proposed or recorded a decision cannot sign it off." />
            </section>

            <Act title="Decide" offer={actions.decide}>
              <Field label="Proposal to accept">
                <Select value={chosen} onChange={(e) => setAccepted(e.target.value)}>
                  {proposals.map((p) => (
                    <option key={p.event_id} value={p.event_id}>
                      {String(p.payload.hypothesis)} ({whoSaid(p)})
                    </option>
                  ))}
                </Select>
              </Field>
              <p style={meta}>It is recorded as your own decision.</p>
              <div>
                <Button variant="primary" loading={busy} onClick={() => void run(() => decide(id, chosen))}>
                  Record my decision
                </Button>
              </div>
            </Act>

            <Act title="Propose an answer" offer={actions.propose}>
              <Field label="Your answer">
                <Textarea rows={2} value={answer} onChange={(e) => setAnswer(e.target.value)} />
              </Field>
              <div>
                <Button
                  loading={busy}
                  disabled={!answer.trim()}
                  onClick={() => void run(() => proposeAnswer(id, answer.trim()), () => setAnswer(''))}
                >
                  Propose
                </Button>
              </div>
            </Act>

            <Act title="Cite evidence" offer={actions.cite_evidence}>
              <Field label="Kind of evidence">
                <Select value={evidenceKind} onChange={(e) => setEvidenceKind(e.target.value as 'document' | 'note')}>
                  <option value="document">Document</option>
                  <option value="note">Note</option>
                </Select>
              </Field>
              <Field label="Evidence" description="Where to find the document, or what the note says.">
                <Input value={evidence} onChange={(e) => setEvidence(e.target.value)} />
              </Field>
              <div>
                <Button
                  loading={busy}
                  disabled={!evidence.trim()}
                  onClick={() => void run(() => citeEvidence(id, evidenceKind, evidence.trim()), () => setEvidence(''))}
                >
                  Cite
                </Button>
              </div>
            </Act>

            <Act title="Name the domain owner" offer={actions.name_domain_owner}>
              <Field label="Domain owner" description="The domain that owns the question: Finance, Sales. Empty for none.">
                <Input maxLength={255} value={owner} onChange={(e) => setOwner(e.target.value)} />
              </Field>
              <div>
                <Button
                  loading={busy}
                  disabled={owner.trim() === (decision.domain_owner ?? '')}
                  onClick={() => void run(() => nameDomainOwner(id, owner.trim() || null))}
                >
                  Save domain owner
                </Button>
              </div>
            </Act>
          </section>

          <section aria-label="Evidence cited" style={stack}>
            <h2 style={subheading}>Evidence</h2>
            {decision.evidence.length === 0 ? (
              <p style={meta}>None cited.</p>
            ) : (
              <ul style={plainList}>
                {decision.evidence.map((e) => (
                  <li key={e.evidence_id} style={card}>
                    <div style={row}>
                      <Badge>{e.kind.replace(/_/g, ' ')}</Badge>
                      {e.withdrawn && <Badge tone="preview">withdrawn</Badge>}
                    </div>
                    <span>{e.ref_text ?? e.ref_id}</span>
                    <span style={meta}>
                      cited by {e.added_by_email}, {utcTime(e.added_at)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section aria-label="History" style={stack}>
            <h2 style={subheading}>History</h2>
            <p style={meta}>Every event, oldest first. Events are added, never changed.</p>
            <ol style={plainList}>
              {decision.events.map((e, i) => {
                const { title, detail } = eventText(e);
                return (
                  <li key={e.event_id} style={card}>
                    <span style={meta}>
                      Event {i + 1} of {decision.events.length} · {utcTime(e.recorded_at)}
                    </span>
                    <strong>{title}</strong>
                    {detail && <span>{detail}</span>}
                    <span style={meta}>{whoSaid(e)}</span>
                  </li>
                );
              })}
            </ol>
          </section>

          <section aria-label="Export" style={{ ...row, alignItems: 'flex-end' }}>
            <Field label="File format">
              <Select value={format} onChange={(e) => setFormat(e.target.value as DecisionExportFormat)}>
                <option value="markdown">Markdown</option>
                <option value="json">JSON</option>
              </Select>
            </Field>
            <Button onClick={() => void save()}>Export this decision</Button>
          </section>
        </>
      )}
    </main>
  );
}
