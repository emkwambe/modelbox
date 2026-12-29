/**
 * What a person has to look at, one card each, with its reason and the one
 * place to go. Which items there are, and why, is the server's answer.
 */

import Link from 'next/link';

import { card, meta, stack, subheading } from '@/components/decisions/styles';
import { Badge, StatusText } from '@/components/ui';
import { utcDate } from '@/lib/dates';
import { color, space } from '@/styles/tokens';
import type { AttentionItem } from '@/types/overview';

const ACTIONS: Record<AttentionItem['kind'], { name: string; href: (id: string) => string }> = {
  mapping_lapsed: { name: 'Review the change', href: (id) => `/mappings/${id}` },
  blocking_decision: { name: 'Open the decision', href: (id) => `/decisions/${id}` },
  drift: { name: 'Read the drift report', href: (id) => `/drift?model=${id}` },
};

export default function NeedsAttention({ items }: { items: readonly AttentionItem[] }) {
  return (
    <section aria-label="Needs attention" style={stack}>
      <h2 style={subheading}>Needs attention</h2>
      {items.length === 0 ? (
        <StatusText>
          Nothing needs attention: no mapping approval has lapsed, no blocking decision is open, and the latest drift
          comparisons found no difference.
        </StatusText>
      ) : (
        <ul aria-label="Needs attention" style={cards}>
          {items.map((item) => (
            <Item key={`${item.kind}-${item.subject_id}`} item={item} />
          ))}
        </ul>
      )}
    </section>
  );
}

function Item({ item }: { item: AttentionItem }) {
  const action = ACTIONS[item.kind];
  return (
    <li style={{ ...card, justifyContent: 'space-between' }}>
      <div style={stack}>
        <span>
          <Badge tone="preview">{item.state}</Badge>
        </span>
        <strong>{item.title}</strong>
        {item.drift && (
          <span>
            {item.drift.breaking} breaking, {item.drift.non_breaking} non-breaking, {item.drift.informational}{' '}
            informational
          </span>
        )}
        {item.proposed_answer && <span>Proposed: {item.proposed_answer}</span>}
        {item.evidence_count !== null && <span style={meta}>Evidence cited: {item.evidence_count}</span>}
        <p style={meta}>{item.reason}</p>
        {item.since && <span style={meta}>Since {utcDate(item.since)}</span>}
      </div>
      {/* Named with its subject, so that two cards' links are told apart when heard. */}
      <Link href={action.href(item.subject_id)} aria-label={`${action.name}: ${item.title}`} style={goTo}>
        {action.name}
      </Link>
    </li>
  );
}

const cards: React.CSSProperties = {
  display: 'grid',
  gridTemplateColumns: 'repeat(auto-fit, minmax(min(280px, 100%), 1fr))',
  gap: space.md,
  listStyle: 'none',
  margin: 0,
  padding: 0,
};

const goTo: React.CSSProperties = { color: color.navy };
