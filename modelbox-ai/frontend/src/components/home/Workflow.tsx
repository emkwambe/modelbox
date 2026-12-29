/**
 * The work, in its order: five steps, each with its page and, once the records
 * are read, how far this workspace has got. A count not read is left out.
 */

import Link from 'next/link';

import { link, meta, stack, subheading } from '@/components/decisions/styles';
import { color, radius, space } from '@/styles/tokens';
import type { Decision } from '@/types/decision';
import type { MappingListItem } from '@/types/mapping';
import type { ModelInfo } from '@/types/schema';

interface WorkflowProps {
  models?: readonly ModelInfo[] | null;
  decisions?: readonly Decision[] | null;
  mappings?: readonly MappingListItem[] | null;
}

const count = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export default function Workflow({ models, decisions, mappings }: WorkflowProps) {
  const approved = mappings?.filter((m) => m.status === 'approved').length;
  const steps = [
    {
      name: 'Import',
      href: '/import',
      what: 'Bring in a schema export. Its counts are reconciled with the file.',
      so: models && count(models.length, 'model'),
    },
    {
      name: 'Decide',
      href: '/decisions',
      what: 'Put the open questions on the record, answer them, and have them signed off.',
      so: decisions && count(decisions.filter((d) => d.is_open).length, 'open decision'),
    },
    {
      name: 'Map',
      href: '/mappings',
      what: 'Say which source column fills each target column.',
      so: mappings && count(mappings.length, 'mapping'),
    },
    {
      name: 'Approve',
      href: '/mappings',
      what: 'Have a mapping approved. A later change to it or to its models returns it to draft.',
      so: mappings && `${approved} of ${count(mappings.length, 'mapping')} approved`,
    },
    {
      name: 'Export',
      href: '/models',
      what: 'Take DDL, dbt, contracts and the dictionary from a model, each labelled final or draft.',
      so: null,
    },
  ];
  return (
    <section aria-label="The work in five steps" style={stack}>
      <h2 style={subheading}>The work in five steps</h2>
      <ol style={list}>
        {steps.map((s, i) => (
          <li key={s.name} style={step}>
            <span>
              {i + 1}.{' '}
              <Link href={s.href} style={link}>
                {s.name}
              </Link>
            </span>
            <span style={meta}>{s.what}</span>
            {s.so && <strong>{s.so}</strong>}
          </li>
        ))}
      </ol>
    </section>
  );
}

const list: React.CSSProperties = {
  display: 'grid',
  gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))',
  gap: space.md,
  listStyle: 'none',
  margin: 0,
  padding: 0,
};

const step: React.CSSProperties = {
  ...stack,
  padding: space.md,
  border: `1px solid ${color.neutral[200]}`,
  borderRadius: radius.lg,
  background: color.white,
};
