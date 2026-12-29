'use client';

/**
 * What a signed-in person is told about synthesis before they try it:
 * configured, or what is missing and where to set it. Read from `/health`,
 * which reports per AI task whether a configured provider can run it.
 *
 * Nothing is claimed until the answer is known, and configured is not called
 * ready: a key can be wrong and a provider can be down. The test asks the
 * provider, with one request, and shows what came back.
 */

import { useState } from 'react';

import { NotAvailable } from '@/components/decisions/SettleControl';
import { Button } from '@/components/ui';
import { errMessage } from '@/lib/errors';
import { color, semantic, space, type } from '@/styles/tokens';
import type { Offer } from '@/types/decision';
import type { HealthResponse, ProviderTestResult } from '@/types/schema';

/** The router task that synthesis runs as. */
export const SYNTHESIS_TASK = 'unstructured_doc_parsing';

export interface Readiness {
  /** A provider is configured. Not that it answers. */
  ready: boolean;
  /** Variables that would configure a provider synthesis can use. */
  keys: string[];
  /** Who synthesis asks first, and for which model. */
  first?: string;
  /** What stops it, in the server's words, when that is not a missing key. */
  problem?: string;
}

/** Synthesis readiness from `/health`, or null while it is unknown. */
export function synthesisReadiness(health: HealthResponse | null): Readiness | null {
  const task = health?.providers?.tasks?.[SYNTHESIS_TASK];
  if (!task) return null;
  const keys = task.supports.map((s) => s.key).filter((k): k is string => Boolean(k));
  const label = task.supports.find((s) => s.provider === task.providers[0])?.label;
  const first = label && named(label, task.model ?? null);
  return { ready: task.ready, keys, first, problem: task.problem };
}

/** `Anthropic (claude-sonnet-5)`. */
function named(label: string, model: string | null): string {
  return model ? `${label} (${model})` : label;
}

interface SynthesisReadinessProps {
  signedIn: boolean;
  health: HealthResponse | null;
  /** Whether the caller may test the provider. Null until the server has answered. */
  offer?: Offer | null;
  onTest?: () => Promise<ProviderTestResult>;
  /** The rule, replaceable so a test can show the old one fails its check. */
  readinessOf?: (health: HealthResponse | null) => Readiness | null;
}

export default function SynthesisReadiness({
  signedIn,
  health,
  offer = null,
  onTest,
  readinessOf = synthesisReadiness,
}: SynthesisReadinessProps) {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ProviderTestResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  if (!signedIn) return null;
  const readiness = readinessOf(health);
  if (!readiness) return null;

  if (!readiness.ready) {
    return (
      <p role="status" style={{ ...line, color: semantic.preview.onLight }}>
        {readiness.problem ? (
          <>Synthesis cannot run. {readiness.problem}</>
        ) : (
          <>
            No AI provider configured for synthesis.{' '}
            {readiness.keys.length > 0
              ? `Set one of ${readiness.keys.join(', ')} in the appliance's `
              : "Configure a provider in the appliance's "}
            <code>.env</code> file, then restart the backend and worker.
          </>
        )}
      </p>
    );
  }

  async function test() {
    if (!onTest) return;
    setBusy(true);
    setResult(null);
    setError(null);
    try {
      setResult(await onTest());
    } catch (e) {
      setError(errMessage(e, 'The test could not be run.'));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: space.sm }}>
      <p role="status" style={{ ...line, color: standingColour(result, error) }}>
        {standing(readiness, result, error)}
      </p>
      {offer?.allowed && onTest && (
        <>
          <div>
            <Button size="sm" loading={busy} onClick={() => void test()}>
              Test provider
            </Button>
          </div>
          <p style={{ ...line, color: color.neutral[600] }}>
            Sends one request with a fixed sentence and nothing from your models. It is in the egress ledger.
          </p>
        </>
      )}
      {offer && !offer.allowed && (
        <div>
          Test provider. <NotAvailable offer={offer} />
        </div>
      )}
    </div>
  );
}

function standing({ first }: Readiness, result: ProviderTestResult | null, error: string | null): string {
  if (error) return `Configured, not tested. ${error}`;
  if (!result) return `Configured, not tested.${first ? ` Synthesis asks ${first} first.` : ''}`;
  if (result.answered) return `${named(result.provider ?? 'The provider', result.model)} answered the test.`;
  const asked = result.sent ? `${named(result.provider ?? 'The provider', result.model)} did not answer the test.` : 'The test was not sent.';
  return `${asked} ${result.problem ?? ''}`.trim();
}

function standingColour(result: ProviderTestResult | null, error: string | null): string {
  if (error || (result && !result.answered)) return semantic.breaking.onLight;
  return result ? semantic.validated.onLight : color.neutral[700];
}

const line: React.CSSProperties = {
  margin: 0,
  fontSize: type.uiSmall.size,
  lineHeight: type.uiSmall.lineHeight,
};
