/**
 * Three facts about what leaves this appliance and what it holds: whether an AI
 * may be asked and where, what kind of data is handled, and what the egress
 * ledger recorded lately.
 *
 * The states and counts are the server's. The sentences about recording and
 * about data say what their Proof Log entries say (PL-008, PL-041) and no more.
 */

import Link from 'next/link';

import { meta, stack } from '@/components/decisions/styles';
import { color, radius, space } from '@/styles/tokens';
import type { WorkspaceOverview } from '@/types/overview';

export default function Facts({ ai, egress }: Pick<WorkspaceOverview, 'ai' | 'egress'>) {
  return (
    <section aria-label="Facts" style={strip}>
      <Fact name="AI assistance" value={ai.on ? 'On' : 'Off'}>
        {ai.reason && <p style={meta}>{ai.reason}</p>}
        {ai.local_only ? (
          <p style={meta}>Only a model runtime inside this appliance’s own network may be asked.</p>
        ) : (
          ai.regions.length > 0 && <p style={meta}>Allowed regions: {ai.regions.join(', ')}.</p>
        )}
        <p style={meta}>
          Every request that carries a prompt is written to a ledger before it is sent. If that cannot be written, the
          request is not made.
        </p>
      </Fact>
      <Fact name="Data handled" value="Schema metadata, not table rows">
        <p style={meta}>
          An import keeps none of a file’s rows, and reading a database’s schema reads only its catalogs.
        </p>
        <p style={meta}>
          Text for a draft, a transform or the tutor is checked before it goes to the AI provider, and refused if it
          holds SQL that carries rows. Otherwise it is sent as written.
        </p>
        <p style={meta}>
          The check does not recognise data in another form, such as CSV, JSON or a value in a sentence. Leave that out.
        </p>
      </Fact>
      <Fact
        name={`Egress ledger, last ${egress.days} days`}
        value={`${egress.requests} ${egress.requests === 1 ? 'request' : 'requests'}, ${egress.unattributed} unattributed`}
      >
        <p style={meta}>Requests from this workspace. The unattributed are counted on the whole appliance.</p>
        <Link href="/settings/egress" className="mb-link">
          Open the egress ledger
        </Link>
      </Fact>
    </section>
  );
}

function Fact({ name, value, children }: { name: string; value: string; children: React.ReactNode }) {
  return (
    <div role="group" aria-label={name} style={{ ...stack, gap: space.xs }}>
      <span style={meta}>{name}</span>
      <strong>{value}</strong>
      {children}
    </div>
  );
}

const strip: React.CSSProperties = {
  display: 'grid',
  gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))',
  gap: space.lg,
  padding: space.lg,
  border: `1px solid ${color.neutral[200]}`,
  borderRadius: radius.md,
  background: color.white,
};
