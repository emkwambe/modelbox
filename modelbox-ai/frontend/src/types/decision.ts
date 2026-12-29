/**
 * The decision ledger, as the decision routes return it. A decision's history
 * is its events; every field on the decision itself is read from them by the
 * server, and nothing here works one out again.
 */

/** Whether the caller may do an act now, as the act's own route would answer. */
export interface Offer {
  allowed: boolean;
  /** Refused, but a single-operator exception may be asked for: nobody else is eligible. */
  exception_available: boolean;
  /** Why it is refused, in the server's words. */
  reason: string | null;
}

export interface DecisionActions {
  propose: Offer;
  cite_evidence: Offer;
  name_domain_owner: Offer;
  decide: Offer;
  sign_off: Offer;
}

/** What the caller may start in a workspace. */
export interface WorkspaceActions {
  open_decision: Offer;
  import_schema: Offer;
  synthesize: Offer;
  test_provider: Offer;
  compare_deployed: Offer;
}

/** What a question is about: a whole model, one of its tables, or a column. */
export interface GovernedElement {
  model_id: string;
  entity_name: string | null;
  column_name: string | null;
}

export interface NewDecision {
  question: string;
  blocking: boolean;
  domain_owner: string | null;
  elements: GovernedElement[];
}

export interface DecisionElement {
  model_id: string;
  entity_name: string | null;
  column_name: string | null;
  column_stable_id: number | null;
  relationship_ref: string | null;
}

export type DecisionStatus = 'open' | 'proposed' | 'decided' | 'superseded';
export type SettledBy = 'sign_off' | 'attestation' | 'single_operator_exception';

export interface Decision {
  decision_id: string;
  workspace_id: string;
  question: string;
  status: DecisionStatus;
  blocking: boolean;
  origin: 'person' | 'ai';
  hypothesis: string | null;
  confidence: number | null;
  domain_owner: string | null;
  decided_event_id: string | null;
  attestation_status: 'recorded' | 'attested' | 'rejected' | null;
  settled_by: SettledBy | null;
  /** Whether the workshop agenda lists it: it still needs an answer or a settlement. */
  is_open: boolean;
  superseded_by: string | null;
  created_by_email: string;
  created_at: string;
  updated_at: string;
  elements: DecisionElement[];
}

export interface DecisionEvent {
  event_id: string;
  kind: string;
  refers_to_event_id: string | null;
  actor_kind: 'person' | 'named' | 'ai';
  actor_user_id: string | null;
  actor_email: string | null;
  actor_name: string | null;
  recorder_user_id: string;
  recorder_email: string;
  credential: 'bearer' | 'api_key';
  channel: string;
  attestation_status: string | null;
  recorded_at: string;
  occurred_on: string | null;
  payload: Record<string, unknown>;
}

export interface DecisionEvidence {
  evidence_id: string;
  kind: string;
  ref_id: string | null;
  ref_text: string | null;
  added_by_email: string;
  added_at: string;
  withdrawn: boolean;
}

export interface DecisionDetail extends Decision {
  events: DecisionEvent[];
  evidence: DecisionEvidence[];
}

export type DecisionExportFormat = 'markdown' | 'json';
export type DecisionExportScope = 'all' | 'open';
