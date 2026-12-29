/**
 * Source-to-target mapping (Sprint 9 Step 3): the shapes the mapping routes
 * return. A proposal is inference and counts as nothing; an entry is a
 * person's decision.
 */

import type { Offer } from './decision';
import type { ExportApproval } from './schema';

export type EntryKind = 'mapped' | 'constant' | 'derived' | 'not_yet_mapped';
export type RowStatus = EntryKind | 'drift' | 'pending' | 'silent';
export type MappingExportFormat = 'csv' | 'markdown' | 'html' | 'json';

export interface ColumnPick {
  entity: string;
  column: string;
}

export interface MappingColumn extends ColumnPick {
  stable_id?: number | null;
  exists: boolean;
  type?: string | null;
  nullable?: boolean | null;
  key?: string | null;
}

export interface MappingDocument {
  document_id: string;
  workspace_id: string;
  title: string;
  target_model_id: string;
  source_model_id: string | null;
  source_model_title: string;
  source_system: string | null;
  target_system: string | null;
  version: number;
  /** `approved` only while an approval covers the document and both models' schemas. */
  status: string;
  created_by_email: string | null;
  created_at: string;
  approved_by_email?: string | null;
  approved_at?: string | null;
  single_operator_exception?: boolean;
  /** When an earlier approval no longer holds: what moved since. */
  approval_lapsed?: string[];
}

/** A mapping document in its workspace's list. */
export interface MappingListItem extends MappingDocument {
  target_model_title: string;
}

export interface Completeness {
  total: number;
  mapped: number;
  explicitly_unmapped: number;
  pending: number;
  silent: number;
  in_drift: number;
  orphaned: number;
  accepted_entries: number;
  pending_proposals: number;
  complete: boolean;
  summary: string;
}

export interface MappingEntryView {
  entry_id: string | null;
  mapping_key: string;
  kind: EntryKind;
  revision: number;
  sources: MappingColumn[];
  fields: Record<string, unknown>;
  provenance_by: string | null;
  provenance_at: string | null;
}

export interface MappingProposalView {
  proposal_id: string | null;
  sources: MappingColumn[];
  name_similarity: number;
  type_compatibility: number;
  confidence: number;
  method: string;
  method_version: string;
}

export interface MappingRow {
  target: MappingColumn;
  status: RowStatus;
  entry: MappingEntryView | null;
  proposals: MappingProposalView[];
  drift: string[];
}

/** One thing that differs from what was approved. */
export interface LapseChange {
  side: 'document' | 'source' | 'target';
  /** What changed: `orders.total`. */
  element: string;
  /** The rest of the sentence: `changed type (NUMERIC(10, 2) to INT)`. */
  what: string;
  model_id: string | null;
  entity: string | null;
  column: string | null;
}

/** Why the last approval no longer holds, and since when. */
export interface ApprovalLapse {
  approved_by_email: string;
  approved_at: string;
  changes: LapseChange[];
  /** What moved with no record of its detail. */
  unexplained: string[];
  /** Null when the records do not say. */
  returned_to_draft_at: string | null;
  returned_to_draft_by: string | null;
}

export interface MappingActions {
  approve: Offer;
}

export interface MappingReport {
  document: MappingDocument;
  /** Null while an approval holds, and when there has never been one. */
  lapse?: ApprovalLapse | null;
  completeness: Completeness;
  rows: MappingRow[];
}

export interface MappingDecisionView {
  decision_id: string;
  decision: string;
  mapping_key: string | null;
  proposal_id: string | null;
  decided_by_email: string;
  decided_at: string;
  evidence: Record<string, unknown>;
}

export interface MappingLineage {
  document_id: string;
  row: MappingRow;
  decisions: MappingDecisionView[];
}

export interface MappingExport {
  document_id: string;
  format: MappingExportFormat;
  filename: string;
  content: string;
  /** The mapping's standing, also written into `content`. */
  approval?: ExportApproval | null;
}

export interface AuthorEntryBody {
  target: ColumnPick;
  kind: EntryKind;
  sources: ColumnPick[];
  fields: Record<string, unknown>;
}
