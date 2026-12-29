/** A workspace on one page, as `GET /workspaces/{id}/overview` answers. */

export interface AttentionItem {
  kind: 'mapping_lapsed' | 'blocking_decision' | 'drift';
  title: string;
  state: string;
  reason: string;
  proposed_answer: string | null;
  evidence_count: number | null;
  drift: { breaking: number; non_breaking: number; informational: number } | null;
  /** The mapping, the decision or the model, by `kind`. */
  subject_id: string;
  since: string | null;
}

export interface OverviewModel {
  model_id: string;
  title: string;
  dialect: string;
  version: number;
  /** `reconciled`, `unreconciled`, or null for a model not imported from a file. */
  import_status: string | null;
  tables: number;
  export_final: boolean;
  export_reason: string;
}

export interface WorkspaceOverview {
  workspace_id: string;
  title: string;
  example_data: boolean;
  ai: { on: boolean; reason: string | null; local_only: boolean; regions: string[] };
  /** `unattributed` counts the whole appliance; `requests` this workspace. */
  egress: { days: number; requests: number; unattributed: number };
  attention: AttentionItem[];
  imports: { imported: number; reconciled: number; not_imported: number };
  decisions: { open: number; settled: number };
  mappings: {
    documents: number;
    total: number;
    mapped: number;
    explicitly_unmapped: number;
    pending: number;
    silent: number;
    in_drift: number;
  };
  approvals: { approved: number; lapsed: number; draft: number };
  exports: { final: number; draft: number };
  models: OverviewModel[];
}
