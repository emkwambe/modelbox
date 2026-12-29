'use client';

/**
 * Signing off a decision, or approving a mapping: the one control for an act
 * under separation of duties.
 *
 * It shows what the server offers and nothing else. The exception is offered
 * only when the server says it is available, says what it is before it can be
 * used, and needs its own tick: nobody falls into it from the ordinary button.
 */

import { useId, useState } from 'react';

import { Button } from '@/components/ui';
import { NOT_INDEPENDENT } from '@/lib/duties';
import { color, radius, space, type } from '@/styles/tokens';
import type { Offer } from '@/types/decision';

/** An act the server does not offer, with its reason. Not a live region: it is not news. */
export function NotAvailable({ offer }: { offer: Offer }) {
  return <p className="mb-status">Not available: {offer.reason}</p>;
}

interface SettleControlProps {
  offer: Offer;
  /** The act: `Sign off`, `Approve this mapping`. */
  label: string;
  busy: boolean;
  onSettle: (exception: boolean) => void;
}

export default function SettleControl({ offer, label, busy, onSettle }: SettleControlProps) {
  const [understood, setUnderstood] = useState(false);
  const id = useId();

  if (offer.allowed) {
    return (
      <div>
        <Button variant="primary" loading={busy} onClick={() => onSettle(false)}>
          {label}
        </Button>
      </div>
    );
  }
  if (!offer.exception_available) return <NotAvailable offer={offer} />;
  return (
    <div role="group" aria-label="Single-operator exception" style={box}>
      <p style={{ margin: 0 }}>{offer.reason}</p>
      <p style={{ margin: 0 }}>
        Nobody else in this workspace could settle this, so you may, under a single-operator exception. The act is
        recorded and labelled &ldquo;<strong>{NOT_INDEPENDENT}</strong>&rdquo;, here and on every export label.
      </p>
      <label htmlFor={id} style={{ display: 'flex', gap: space.sm, alignItems: 'flex-start' }}>
        <input id={id} type="checkbox" checked={understood} onChange={(e) => setUnderstood(e.target.checked)} />
        <span>I understand this is {NOT_INDEPENDENT}.</span>
      </label>
      <div>
        <Button variant="danger" loading={busy} disabled={!understood} onClick={() => onSettle(true)}>
          {label} under the exception
        </Button>
      </div>
    </div>
  );
}

const box: React.CSSProperties = {
  display: 'flex',
  flexDirection: 'column',
  gap: space.sm,
  padding: space.md,
  border: `1px solid ${color.neutral[300]}`,
  borderRadius: radius.lg,
  fontSize: type.uiSmall.size,
  lineHeight: type.uiSmall.lineHeight,
  color: color.neutral[700],
};
