/**
 * The governance workflow: five steps in their order, each with its page, its
 * rule in one line and, once the workspace is read, its live count. Without a
 * workspace the counts are left out, not shown as zero.
 */

import Link from 'next/link';

import { meta, stack, subheading } from '@/components/decisions/styles';
import { color, radius, space } from '@/styles/tokens';
import type { WorkspaceOverview } from '@/types/overview';

interface Step {
  name: string;
  href: string;
  rule: string;
  count: (o: WorkspaceOverview) => string;
}

const STEPS: readonly Step[] = [
  {
    name: 'Import',
    href: '/import',
    rule: 'What was read is counted against the file by an independent counter.',
    count: ({ imports: i }) =>
      `${i.reconciled} of ${i.imported} imported models reconciled${i.not_imported ? `, ${i.not_imported} not from a file` : ''}`,
  },
  {
    name: 'Decide',
    href: '/decisions',
    rule: 'The record is append-only. An AI may propose; a person decides.',
    count: ({ decisions: d }) => `${d.open} open, ${d.settled} settled`,
  },
  {
    name: 'Map',
    href: '/mappings',
    rule: 'Every target column is counted, silent ones included.',
    count: ({ mappings: m }) =>
      `${m.total} target columns: ${m.mapped} mapped, ${m.explicitly_unmapped} explicitly unmapped, ` +
      `${m.pending} pending${m.in_drift ? `, ${m.in_drift} in drift` : ''}, ${m.silent} silent`,
  },
  {
    name: 'Approve',
    href: '/mappings',
    rule: 'An approval lapses when the schema it covers changes.',
    count: ({ approvals: a }) => `${a.approved} approved, ${a.lapsed} lapsed, ${a.draft} draft`,
  },
  {
    name: 'Export',
    href: '/models',
    rule: 'Final only when approved, with no blocking decision open. Otherwise draft.',
    count: ({ exports: e }) => `${e.final} final, ${e.draft} draft`,
  },
];

export default function Workflow({ overview }: { overview?: WorkspaceOverview }) {
  return (
    <section aria-label="The governance workflow" style={stack}>
      <h2 style={subheading}>The governance workflow</h2>
      <ol style={list}>
        {STEPS.map((s, i) => (
          <li key={s.name} style={step}>
            <span>
              <span style={meta}>{String(i + 1).padStart(2, '0')}</span>{' '}
              <Link href={s.href} className="mb-link">
                {s.name}
              </Link>
            </span>
            {overview && <strong>{s.count(overview)}</strong>}
            <span style={meta}>{s.rule}</span>
          </li>
        ))}
      </ol>
    </section>
  );
}

const list: React.CSSProperties = {
  display: 'grid',
  gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))',
  gap: space.md,
  listStyle: 'none',
  margin: 0,
  padding: 0,
};

const step: React.CSSProperties = {
  ...stack,
  padding: space.md,
  border: `1px solid ${color.neutral[200]}`,
  borderRadius: radius.md,
  background: color.white,
};
