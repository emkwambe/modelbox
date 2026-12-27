/**
 * What a signed-in person is told about synthesis before they try it: ready,
 * or what is missing and where to set it. Read from `/health`, which reports
 * per AI task whether a configured provider can run it.
 *
 * Nothing is claimed until the answer is known. "Ready" used to follow from
 * being signed in alone, and an appliance with no provider key said it.
 */

import type { HealthResponse } from '@/types/schema';
import { semantic, type } from '@/styles/tokens';

/** The router task that synthesis runs as. */
export const SYNTHESIS_TASK = 'unstructured_doc_parsing';

export interface Readiness {
  ready: boolean;
  /** Variables that would configure a provider synthesis can use. */
  keys: string[];
  /** What stops it, in the server's words, when that is not a missing key. */
  problem?: string;
}

/** Synthesis readiness from `/health`, or null while it is unknown. */
export function synthesisReadiness(health: HealthResponse | null): Readiness | null {
  const task = health?.providers?.tasks?.[SYNTHESIS_TASK];
  if (!task) return null;
  const keys = task.supports.map((s) => s.key).filter((k): k is string => Boolean(k));
  return { ready: task.ready, keys, problem: task.problem };
}

export default function SynthesisReadiness({
  signedIn,
  health,
  readinessOf = synthesisReadiness,
}: {
  signedIn: boolean;
  health: HealthResponse | null;
  /** The rule, replaceable so a test can show the old one fails its check. */
  readinessOf?: (health: HealthResponse | null) => Readiness | null;
}) {
  if (!signedIn) return null;
  const readiness = readinessOf(health);
  if (!readiness) return null;

  const style = {
    marginTop: 8,
    fontSize: type.uiSmall.size,
    lineHeight: type.uiSmall.lineHeight,
  };

  if (readiness.ready) {
    return (
      <p role="status" style={{ ...style, color: semantic.validated.onLight }}>
        ✓ Signed in — ready to synthesize.
      </p>
    );
  }
  if (readiness.problem) {
    return (
      <p role="status" style={{ ...style, color: semantic.preview.onLight }}>
        Signed in, but synthesis cannot run. {readiness.problem}
      </p>
    );
  }
  return (
    <p role="status" style={{ ...style, color: semantic.preview.onLight }}>
      Signed in, but synthesis has no AI provider configured.{' '}
      {readiness.keys.length > 0
        ? `Set one of ${readiness.keys.join(', ')} in the appliance's `
        : "Configure a provider in the appliance's "}
      <code>.env</code> file, then restart the backend and worker.
    </p>
  );
}
