/**
 * What this appliance is set to do, on one strip: its AI provider, what it has
 * sent out, air-gapped mode, and whether the audit trail is being written.
 * Each is read from the appliance; one that could not be read says so.
 */

import Link from 'next/link';

import SynthesisReadiness, { synthesisReadiness } from '@/components/SynthesisReadiness';
import type { Loaded } from '@/lib/useLoaded';
import { color, radius, semantic, space, type } from '@/styles/tokens';
import type { Offer } from '@/types/decision';
import type { EgressLedgerPage, HealthResponse, ProviderTestResult } from '@/types/schema';

interface ControlsStripProps {
  health: Loaded<HealthResponse>;
  /** The ledger's requests: only its total is read. */
  egress: Loaded<EgressLedgerPage>;
  testOffer: Offer | null;
  onTest: () => Promise<ProviderTestResult>;
}

export default function ControlsStrip({ health, egress, testOffer, onTest }: ControlsStripProps) {
  return (
    <section aria-label="Controls" style={strip}>
      <Control name="AI provider">
        <Read from={health}>
          {(h) =>
            synthesisReadiness(h) ? (
              <SynthesisReadiness signedIn health={h} offer={testOffer} onTest={onTest} />
            ) : (
              'Not reported.'
            )
          }
        </Read>
      </Control>
      <Control name="Egress">
        <Read from={egress}>
          {(page) => (
            <>
              {page.total === 0
                ? 'No request to an AI provider is recorded in your workspaces.'
                : `${page.total} ${page.total === 1 ? 'request' : 'requests'} to AI providers recorded in your workspaces.`}{' '}
              <Link href="/settings/egress" style={{ color: color.blue }}>
                Egress ledger
              </Link>
            </>
          )}
        </Read>
      </Control>
      <Control name="Air-gapped mode">
        <Read from={health}>
          {(h) => (h.airgapped === undefined ? 'Not reported.' : h.airgapped ? 'On: only a local AI provider can be asked.' : 'Off.')}
        </Read>
      </Control>
      <Control name="Audit trail">
        <Read from={health}>{(h) => <AuditHealth audit={h.audit} />}</Read>
      </Control>
    </section>
  );
}

function AuditHealth({ audit }: { audit: HealthResponse['audit'] }) {
  if (!audit) return <>Not reported.</>;
  if (audit.write_failures === 0) return <>No failed write since the backend started.</>;
  return (
    <span style={{ color: semantic.breaking.onLight }}>
      {audit.write_failures} {audit.write_failures === 1 ? 'event' : 'events'} could not be written since the backend
      started. Its log says why.
    </span>
  );
}

function Control({ name, children }: { name: string; children: React.ReactNode }) {
  return (
    <div role="group" aria-label={name} style={{ display: 'flex', flexDirection: 'column', gap: space.xs }}>
      <strong>{name}</strong>
      <div>{children}</div>
    </div>
  );
}

function Read<T>({ from, children }: { from: Loaded<T>; children: (value: T) => React.ReactNode }) {
  if (from.state === 'loading') return <>Reading…</>;
  if (from.state === 'failed') return <>Could not be read. {from.message}</>;
  return <>{children(from.value)}</>;
}

const strip: React.CSSProperties = {
  display: 'grid',
  gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))',
  gap: space.lg,
  padding: space.lg,
  border: `1px solid ${color.neutral[200]}`,
  borderRadius: radius.lg,
  background: color.white,
  fontSize: type.uiSmall.size,
  lineHeight: type.uiSmall.lineHeight,
  color: color.neutral[700],
};
