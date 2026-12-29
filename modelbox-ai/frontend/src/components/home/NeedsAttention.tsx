/**
 * What is waiting for somebody in this workspace: open blocking decisions,
 * decisions recorded for a person who has not confirmed them, and mappings
 * whose approval has lapsed. Read from the same records as their own pages.
 *
 * "Nothing" is said only when both lists were read. One that could not be read
 * is named, because an empty list and an unread one look alike.
 */

import Link from 'next/link';

import { card, link, meta, plainList, stack, subheading } from '@/components/decisions/styles';
import { standing } from '@/components/decisions/wording';
import { StatusText } from '@/components/ui';
import { ready } from '@/lib/useLoaded';
import type { Loaded } from '@/lib/useLoaded';
import type { Decision } from '@/types/decision';
import type { MappingListItem } from '@/types/mapping';

/** Shown here; the rest are on their own page. */
const SHOWN = 5;

interface Item {
  key: string;
  href: string;
  title: string;
  why: string;
}

/** Decided on somebody's behalf, and they have not said so themselves. */
const unconfirmed = (d: Decision) => d.status === 'decided' && d.attestation_status === 'recorded';

function decisionItems(decisions: readonly Decision[]): Item[] {
  return decisions
    .filter((d) => (d.is_open && d.blocking) || unconfirmed(d))
    .map((d) => {
      const waits = [
        d.is_open && d.blocking && `Blocking decision, ${standing(d)?.text ?? (d.status === 'proposed' ? 'proposed, not decided' : 'no answer yet')}`,
        unconfirmed(d) && 'Not yet confirmed by the person who decided',
      ].filter(Boolean);
      return { key: d.decision_id, href: `/decisions/${d.decision_id}`, title: d.question, why: `${waits.join('. ')}.` };
    });
}

function mappingItems(mappings: readonly MappingListItem[]): Item[] {
  return mappings
    .filter((m) => m.approval_lapsed?.length)
    .map((m) => ({
      key: m.document_id,
      href: `/mappings/${m.document_id}`,
      title: m.title,
      why: `Mapping approval lapsed: ${m.approval_lapsed!.join('; ')}.`,
    }));
}

interface NeedsAttentionProps {
  decisions: Loaded<Decision[]>;
  mappings: Loaded<MappingListItem[]>;
}

export default function NeedsAttention({ decisions, mappings }: NeedsAttentionProps) {
  const waiting = [
    { items: decisionItems(ready(decisions) ?? []), all: '/decisions', name: 'decisions' },
    { items: mappingItems(ready(mappings) ?? []), all: '/mappings', name: 'mappings' },
  ];
  const nothing = waiting.every((w) => w.items.length === 0);
  const read = decisions.state === 'ready' && mappings.state === 'ready';
  return (
    <section aria-label="Needs attention" style={stack}>
      <h2 style={subheading}>Needs attention</h2>
      {(decisions.state === 'loading' || mappings.state === 'loading') && <StatusText>Reading…</StatusText>}
      {decisions.state === 'failed' && (
        <StatusText tone="breaking">The decisions could not be read. {decisions.message}</StatusText>
      )}
      {mappings.state === 'failed' && (
        <StatusText tone="breaking">The mappings could not be read. {mappings.message}</StatusText>
      )}
      {read && nothing && (
        <StatusText>
          Nothing: no open blocking decision, none waiting to be confirmed, and no lapsed mapping approval.
        </StatusText>
      )}
      {!nothing && (
        <ul aria-label="Waiting" style={plainList}>
          {waiting.flatMap(({ items }) =>
            items.slice(0, SHOWN).map((item) => (
              <li key={item.key} style={card}>
                <Link href={item.href} style={link}>
                  {item.title}
                </Link>
                <p style={meta}>{item.why}</p>
              </li>
            )),
          )}
        </ul>
      )}
      {waiting
        .filter(({ items }) => items.length > SHOWN)
        .map(({ items, all, name }) => (
          <Link key={name} href={all} style={link}>
            {items.length - SHOWN} more {name}
          </Link>
        ))}
    </section>
  );
}
