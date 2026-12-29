'use client';

/**
 * A mapping's approval: whether it holds, why it lapsed when it does not, and
 * the control to give it.
 *
 * What lapsed it, when, and whether the caller may approve are the server's
 * answers. A change is linked to where it can be seen: a model's column on the
 * canvas, or the column's row below when the mapping itself changed.
 */

import Link from 'next/link';

import DutiesLimits from '@/components/decisions/DutiesLimits';
import SettleControl from '@/components/decisions/SettleControl';
import { canvasHref } from '@/components/decisions/wording';
import { Banner } from '@/components/ui';
import { utcDate } from '@/lib/dates';
import { NOT_INDEPENDENT } from '@/lib/duties';
import { color, space, type } from '@/styles/tokens';
import type { Offer } from '@/types/decision';
import type { ApprovalLapse, LapseChange, MappingDocument } from '@/types/mapping';

/** Where a target column's row is on the page. */
export function rowAnchor(entity: string, column: string): string {
  return `target-${encodeURIComponent(`${entity}.${column}`)}`;
}

function ChangeLink({ change }: { change: LapseChange }) {
  const label = `See the change to ${change.element}`;
  if (change.model_id) {
    return (
      <Link href={canvasHref(change.model_id, change.entity, change.column)} aria-label={label} style={link}>
        See the change
      </Link>
    );
  }
  if (change.side !== 'document' || !change.entity || !change.column) return null;
  return (
    <a href={`#${encodeURIComponent(rowAnchor(change.entity, change.column))}`} aria-label={label} style={link}>
      See the change
    </a>
  );
}

export function LapseBanner({ lapse }: { lapse: ApprovalLapse }) {
  const returned = lapse.returned_to_draft_at
    ? `Returned to draft on ${utcDate(lapse.returned_to_draft_at)}`
    : 'Returned to draft (date not recorded)';
  const [first, ...others] = lapse.changes;
  const single = first && others.length === 0 && lapse.unexplained.length === 0;
  return (
    <Banner tone="preview">
      {single ? (
        <p style={{ margin: 0 }}>
          <strong>
            {returned}: {first.element} {first.what}.
          </strong>{' '}
          <ChangeLink change={first} />
        </p>
      ) : (
        <>
          <strong>{returned}. Changed since the approval:</strong>
          <ul style={{ margin: `${space.xs}px 0`, paddingLeft: space.lg, listStyle: 'disc' }}>
            {lapse.changes.map((c) => (
              <li key={`${c.side} ${c.element} ${c.what}`}>
                {c.element} {c.what}. <ChangeLink change={c} />
              </li>
            ))}
            {lapse.unexplained.map((u) => (
              <li key={u}>{u}.</li>
            ))}
          </ul>
        </>
      )}
      <p style={{ margin: `${space.xs}px 0 0` }}>
        It was approved by {lapse.approved_by_email} on {utcDate(lapse.approved_at)}
        {lapse.returned_to_draft_by ? `; the change was made by ${lapse.returned_to_draft_by}` : ''}. It needs a new
        approval.
      </p>
    </Banner>
  );
}

interface MappingApprovalProps {
  document: MappingDocument;
  lapse: ApprovalLapse | null;
  /** Null until the server has answered. */
  offer: Offer | null;
  busy: boolean;
  onApprove: (exception: boolean) => void;
}

export default function MappingApproval({ document, lapse, offer, busy, onApprove }: MappingApprovalProps) {
  const approved = document.status === 'approved';
  return (
    <section aria-label="Approval" style={box}>
      {lapse && <LapseBanner lapse={lapse} />}
      {approved ? (
        <p style={{ margin: 0 }}>
          <strong>Approved</strong> by {document.approved_by_email}
          {document.approved_at ? ` on ${utcDate(document.approved_at)}` : ''}
          {document.single_operator_exception ? (
            <>
              , under a single-operator exception: <strong>{NOT_INDEPENDENT}</strong>
            </>
          ) : null}
          .
        </p>
      ) : (
        <>
          <p style={{ margin: 0 }}>
            <strong>Draft.</strong> {lapse ? 'Its approval no longer holds.' : 'It has not been approved.'}
          </p>
          {offer && <SettleControl offer={offer} label="Approve this mapping" busy={busy} onSettle={onApprove} />}
        </>
      )}
      <DutiesLimits rule="Whoever created a mapping or decided an entry in it cannot approve it." />
    </section>
  );
}

const box: React.CSSProperties = {
  display: 'flex',
  flexDirection: 'column',
  gap: space.sm,
  fontSize: type.uiSmall.size,
  color: color.neutral[800],
};

const link: React.CSSProperties = { color: color.blue };
