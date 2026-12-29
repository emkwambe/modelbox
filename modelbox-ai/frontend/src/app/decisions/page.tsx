'use client';

/**
 * Decisions: every question this workspace has recorded, filtered by what is
 * still open, what blocks an export, and what is settled.
 *
 * "Open" is the server's `is_open`, the rule the workshop agenda uses, so the
 * list and the agenda cannot disagree about what is left to answer.
 */

import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';

import DecisionBadges from '@/components/decisions/DecisionBadges';
import DutiesLimits from '@/components/decisions/DutiesLimits';
import { NotAvailable } from '@/components/decisions/SettleControl';
import { actHeading, card, heading, lede, link, meta, page, plainList, row } from '@/components/decisions/styles';
import { Button, ErrorState, Field, LinkButton, LoadingState, Select, StatusText } from '@/components/ui';
import { downloadDecisions, getWorkspaceActions, listDecisions } from '@/lib/api';
import { utcDate } from '@/lib/dates';
import { errMessage, errorKind } from '@/lib/errors';
import type { ErrorKind } from '@/lib/errors';
import { useLoaded } from '@/lib/useLoaded';
import { useAuthStatus, useAuthStore } from '@/store/authStore';
import type { Decision, DecisionExportFormat, DecisionExportScope } from '@/types/decision';

const FILTERS: { name: string; keep: (d: Decision) => boolean }[] = [
  { name: 'All', keep: () => true },
  { name: 'Open', keep: (d) => d.is_open },
  { name: 'Blocking', keep: (d) => d.is_open && d.blocking },
  { name: 'Settled', keep: (d) => d.settled_by !== null },
];

export default function DecisionsPage() {
  const authStatus = useAuthStatus();
  const openModal = useAuthStore((s) => s.openModal);
  const workspaceId = useAuthStore((s) => s.activeWorkspaceId);
  const [decisions, setDecisions] = useState<Decision[] | null>(null);
  const [failure, setFailure] = useState<{ kind: ErrorKind; message: string } | null>(null);
  const [filter, setFilter] = useState('Open');
  const [format, setFormat] = useState<DecisionExportFormat>('markdown');
  const [busy, setBusy] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const signedIn = authStatus === 'signed-in';

  const load = useCallback(() => {
    if (!signedIn || !workspaceId) return undefined;
    let live = true;
    setDecisions(null);
    setFailure(null);
    listDecisions(workspaceId)
      .then((found) => live && setDecisions(found))
      .catch((e) => live && setFailure({ kind: errorKind(e), message: errMessage(e, 'The decisions could not be loaded.') }));
    return () => {
      live = false;
    };
  }, [signedIn, workspaceId]);

  useEffect(load, [load]);

  const actionsOf = useCallback(() => getWorkspaceActions(workspaceId ?? ''), [workspaceId]);
  const [actions] = useLoaded(signedIn && workspaceId ? actionsOf : null);

  async function save(scope: DecisionExportScope) {
    if (!workspaceId) return;
    setBusy(true);
    setExportError(null);
    try {
      await downloadDecisions(workspaceId, scope, format);
    } catch (e) {
      setExportError(errMessage(e, 'The export failed.'));
    } finally {
      setBusy(false);
    }
  }

  const keep = FILTERS.find((f) => f.name === filter)!.keep;
  const shown = decisions?.filter(keep) ?? [];

  return (
    <main className="mb-page" style={page}>
      <Link href="/" style={link}>
        ← ModelBox AI
      </Link>
      <h1 style={heading}>Decisions</h1>
      <p style={lede}>
        The questions behind this workspace&apos;s models, who answered them, and on what evidence. An open blocking
        decision keeps the exports of the models it governs in draft.
      </p>

      {authStatus === 'unknown' && <LoadingState label="Checking your session…" />}
      {authStatus === 'signed-out' && (
        <div style={card}>
          <p style={lede}>Sign in to see the decisions.</p>
          <div>
            <Button variant="primary" onClick={openModal}>
              Sign in
            </Button>
          </div>
        </div>
      )}
      {signedIn && !workspaceId && <StatusText>No workspace is selected yet.</StatusText>}
      {signedIn && workspaceId && failure && (
        <ErrorState kind={failure.kind} title="The decisions could not be loaded" onRetry={load}>
          {failure.message}
        </ErrorState>
      )}
      {signedIn && workspaceId && !failure && !decisions && <LoadingState label="Loading the decisions…" />}

      {signedIn && decisions && (
        <>
          <section aria-label="Open a decision">
            {actions.state === 'failed' && (
              <StatusText tone="breaking">
                Whether you may open a decision could not be read. {actions.message}
              </StatusText>
            )}
            {actions.state === 'ready' &&
              (actions.value.open_decision.allowed ? (
                <LinkButton href="/decisions/new">Open a decision</LinkButton>
              ) : (
                <>
                  <h2 style={actHeading}>Open a decision</h2>
                  <NotAvailable offer={actions.value.open_decision} />
                </>
              ))}
          </section>

          <div role="group" aria-label="Show" style={row}>
            {FILTERS.map((f) => (
              <Button key={f.name} pressed={filter === f.name} onClick={() => setFilter(f.name)}>
                {f.name} ({decisions.filter(f.keep).length})
              </Button>
            ))}
          </div>

          {shown.length === 0 ? (
            <StatusText>
              {decisions.length === 0
                ? 'No decisions recorded yet.'
                : `No ${filter.toLowerCase()} decisions.`}
            </StatusText>
          ) : (
            <ul aria-label="Decisions" style={plainList}>
              {shown.map((d) => (
                <li key={d.decision_id} style={card}>
                  <Link href={`/decisions/${d.decision_id}`} style={link}>
                    {d.question}
                  </Link>
                  <DecisionBadges decision={d} />
                  {d.hypothesis && <p style={meta}>{d.status === 'decided' ? 'Answer' : 'Proposed'}: {d.hypothesis}</p>}
                  <p style={meta}>
                    {d.domain_owner ? `Domain owner: ${d.domain_owner}` : 'No domain owner'} · opened{' '}
                    {utcDate(d.created_at)} by {d.created_by_email}
                  </p>
                </li>
              ))}
            </ul>
          )}

          <section aria-label="Export" style={{ ...row, alignItems: 'flex-end' }}>
            <Field label="File format">
              <Select value={format} onChange={(e) => setFormat(e.target.value as DecisionExportFormat)}>
                <option value="markdown">Markdown</option>
                <option value="json">JSON</option>
              </Select>
            </Field>
            <Button disabled={busy} onClick={() => void save('all')}>
              Export decisions
            </Button>
            <Button disabled={busy} onClick={() => void save('open')}>
              Workshop agenda
            </Button>
          </section>
          {exportError && <StatusText tone="breaking">{exportError}</StatusText>}

          <DutiesLimits rule="Whoever proposed or recorded a decision cannot settle it." />
        </>
      )}
    </main>
  );
}
