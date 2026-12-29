/**
 * Typed API client for the ModelBox AI backend.
 *
 * Thin axios wrapper exposing the synthesis + transform endpoints with the
 * shared DTO types from `@/types/schema`.
 */

import axios from 'axios';

import { useAuthStore } from '@/store/authStore';
import type {
  Decision,
  DecisionActions,
  DecisionDetail,
  DecisionExportFormat,
  DecisionExportScope,
  NewDecision,
  WorkspaceActions,
} from '@/types/decision';
import type {
  AuthorEntryBody,
  ColumnPick,
  MappingActions,
  MappingDocument,
  MappingExport,
  MappingExportFormat,
  MappingLineage,
  MappingListItem,
  MappingReport,
} from '@/types/mapping';
import type { WorkspaceOverview } from '@/types/overview';
import type { RunSuggestionsResponse, SuggestionsResponse } from '@/types/suggestion';
import type {
  Assignment,
  GradeResult,
  SocraticStep,
  TrainerGraph,
} from '@/types/trainer';
import type {
  ApiKeyCreatedResponse,
  ApiKeyInfo,
  ArtifactStatusInfo,
  AttestationsResponse,
  AuditEventPage,
  ClassificationScale,
  ConnectionCreateRequest,
  ConnectionInfo,
  ContractExportResponse,
  ContractFormat,
  DictionaryExportResponse,
  DictionaryFormat,
  DiffRequest,
  DiffResponse,
  DriftReport,
  EgressLedgerPage,
  Entity,
  ExportFormat,
  ExportResponse,
  FieldRef,
  ImportDialectInfo,
  ImportResponse,
  IntrospectRequest,
  JobCreatedResponse,
  JobStatus,
  HealthResponse,
  MemberInfo,
  ModelInfo,
  ProviderTestResult,
  Relationship,
  SemanticEngine,
  SemanticExportResponse,
  SyntheticSeedRequest,
  SyntheticSeedResponse,
  SynthesizeRequest,
  SynthesizeResponse,
  TransformParadigmRequest,
  TransformParadigmResponse,
  ValidationReport,
  VerifyResponse,
  WorkspaceInfo,
  WorkspaceRole,
} from '@/types/schema';

// Same origin: the UI's server forwards /api/* to the backend (next.config.js),
// so the browser never needs the backend's address and none is built in.
export const API_BASE_PATH = '/api/v1';

export const apiClient = axios.create({
  baseURL: API_BASE_PATH,
  headers: { 'Content-Type': 'application/json' },
  timeout: 120_000,
});

// Attach the bearer token to every request when authenticated.
apiClient.interceptors.request.use((config) => {
  const { token } = useAuthStore.getState();
  if (token) {
    config.headers.set('Authorization', `Bearer ${token}`);
  }
  return config;
});

// On 401, clear the session and prompt for sign-in. A refused download carries
// its JSON reason as a Blob, because a Blob was asked for: read it, so
// `errMessage` can show it.
apiClient.interceptors.response.use(
  (response) => response,
  async (error) => {
    if (error?.response?.status === 401) {
      const auth = useAuthStore.getState();
      auth.logout();
      auth.openModal();
    }
    if (error?.response?.data instanceof Blob) {
      try {
        error.response.data = JSON.parse(await error.response.data.text());
      } catch {
        // Not JSON: the caller falls back to the status message.
      }
    }
    return Promise.reject(error);
  },
);

// --- Auth ---
export async function login(email: string, password: string): Promise<string> {
  const form = new URLSearchParams();
  form.set('username', email);
  form.set('password', password);
  const { data } = await apiClient.post<{ access_token: string }>(
    '/auth/token',
    form,
    { headers: { 'Content-Type': 'application/x-www-form-urlencoded' } },
  );
  return data.access_token;
}

export async function fetchMe(): Promise<{ email: string }> {
  const { data } = await apiClient.get<{ email: string }>('/auth/me');
  return data;
}

export async function register(
  email: string,
  password: string,
  fullName?: string,
): Promise<string> {
  const { data } = await apiClient.post<{ access_token: string }>(
    '/auth/register',
    { email, password, full_name: fullName ?? null },
  );
  return data.access_token;
}

// --- API keys (programmatic access) ---
export async function listApiKeys(): Promise<ApiKeyInfo[]> {
  const { data } = await apiClient.get<ApiKeyInfo[]>('/auth/api-keys');
  return data;
}

export async function createApiKey(payload: {
  name: string;
  workspace_id?: string;
  role_cap?: string;
  expires_at?: string | null;
}): Promise<ApiKeyCreatedResponse> {
  const { data } = await apiClient.post<ApiKeyCreatedResponse>(
    '/auth/api-keys',
    payload,
  );
  return data;
}

export async function revokeApiKey(keyId: string): Promise<void> {
  await apiClient.delete(`/auth/api-keys/${keyId}`);
}

// --- ModelBox Trainer (Pillar 3) ---
export async function listAssignments(): Promise<Assignment[]> {
  const { data } = await apiClient.get<Assignment[]>('/trainer/assignments');
  return data;
}

export async function getAssignment(id: string): Promise<Assignment> {
  const { data } = await apiClient.get<Assignment>(
    `/trainer/assignments/${id}`,
  );
  return data;
}

export async function submitSocraticStep(payload: {
  assignment_id: string;
  conversation_history: { role: string; content: string }[];
  current_graph: TrainerGraph;
}): Promise<SocraticStep> {
  const { data } = await apiClient.post<SocraticStep>(
    '/trainer/socratic/step',
    payload,
  );
  return data;
}

export async function gradeSubmission(payload: {
  assignment_id: string;
  submitted_graph: TrainerGraph;
}): Promise<GradeResult> {
  const { data } = await apiClient.post<GradeResult>('/trainer/grade', payload);
  return data;
}

// --- Workspaces & model management (RBAC) ---
export async function listWorkspaces(): Promise<WorkspaceInfo[]> {
  const { data } = await apiClient.get<WorkspaceInfo[]>('/workspaces');
  return data;
}

/** What the caller may start in a workspace, and why not: each act's own route answers the same. */
export async function getWorkspaceActions(workspaceId: string): Promise<WorkspaceActions> {
  const { data } = await apiClient.get<WorkspaceActions>(`/workspaces/${workspaceId}/actions`);
  return data;
}

/** What a workspace holds, and what still stands between it and a final export. */
export async function getWorkspaceOverview(workspaceId: string): Promise<WorkspaceOverview> {
  const { data } = await apiClient.get<WorkspaceOverview>(`/workspaces/${workspaceId}/overview`);
  return data;
}

/** Sends one minimal request to the AI provider synthesis asks first. */
export async function testProvider(workspaceId: string): Promise<ProviderTestResult> {
  const { data } = await apiClient.post<ProviderTestResult>(`/workspaces/${workspaceId}/provider-test`);
  return data;
}

// --- The audit trail. ADMIN or higher; the server refuses anyone else ---
export async function listAuditEvents(workspaceId: string, limit: number, offset: number): Promise<AuditEventPage> {
  const { data } = await apiClient.get<AuditEventPage>('/audit/events', {
    params: { workspace_id: workspaceId, limit, offset },
  });
  return data;
}

/** The whole trail as JSON Lines. The export is itself recorded, before the file is sent. */
export async function downloadAuditTrail(workspaceId: string): Promise<void> {
  await downloadRecords('/audit/export', { workspace_id: workspaceId }, 'audit.jsonl');
}

// --- Workspace members (Sprint 8 Step 6) ---
export async function listMembers(workspaceId: string): Promise<MemberInfo[]> {
  const { data } = await apiClient.get<MemberInfo[]>(`/workspaces/${workspaceId}/members`);
  return data;
}

/** Adds an existing appliance user; refused (404) when no user has the email. */
export async function addMember(
  workspaceId: string,
  email: string,
  role: WorkspaceRole,
): Promise<MemberInfo[]> {
  const { data } = await apiClient.post<MemberInfo[]>(`/workspaces/${workspaceId}/members`, {
    email,
    role,
  });
  return data;
}

export async function changeMemberRole(
  workspaceId: string,
  userId: string,
  role: WorkspaceRole,
): Promise<MemberInfo[]> {
  const { data } = await apiClient.patch<MemberInfo[]>(
    `/workspaces/${workspaceId}/members/${userId}`,
    { role },
  );
  return data;
}

export async function removeMember(workspaceId: string, userId: string): Promise<void> {
  await apiClient.delete(`/workspaces/${workspaceId}/members/${userId}`);
}

// --- Classification scale (Sprint 8 Step 4b) ---
export async function getClassificationScale(workspaceId: string): Promise<ClassificationScale> {
  const { data } = await apiClient.get<ClassificationScale>(`/workspaces/${workspaceId}/classification`);
  return data;
}

export async function addClassificationLevel(
  workspaceId: string,
  name: string,
): Promise<ClassificationScale> {
  const { data } = await apiClient.post<ClassificationScale>(
    `/workspaces/${workspaceId}/classification/levels`,
    { name },
  );
  return data;
}

export async function updateClassificationLevel(
  workspaceId: string,
  levelId: string,
  patch: { name?: string; rank?: number },
): Promise<ClassificationScale> {
  const { data } = await apiClient.patch<ClassificationScale>(
    `/workspaces/${workspaceId}/classification/levels/${levelId}`,
    patch,
  );
  return data;
}

/** Refused (409) while any column uses the level. */
export async function deleteClassificationLevel(workspaceId: string, levelId: string): Promise<void> {
  await apiClient.delete(`/workspaces/${workspaceId}/classification/levels/${levelId}`);
}

export async function listArtifactStatus(): Promise<ArtifactStatusInfo[]> {
  const { data } = await apiClient.get<ArtifactStatusInfo[]>('/export/status');
  return data;
}

export async function listEgressEvents(params?: {
  provider?: string;
  event?: string;
  limit?: number;
}): Promise<EgressLedgerPage> {
  const { data } = await apiClient.get<EgressLedgerPage>('/egress/events', {
    params: { limit: 200, ...params },
  });
  return data;
}

export async function listModels(): Promise<ModelInfo[]> {
  const { data } = await apiClient.get<ModelInfo[]>('/model');
  return data;
}

export async function deleteModel(modelId: string): Promise<void> {
  await apiClient.delete(`/model/${modelId}`);
}

export async function updateModel(
  modelId: string,
  payload: { title?: string; target_dialect?: string },
): Promise<ModelInfo> {
  const { data } = await apiClient.patch<ModelInfo>(
    `/model/${modelId}`,
    payload,
  );
  return data;
}

export async function synthesizeModel(
  request: SynthesizeRequest,
): Promise<SynthesizeResponse> {
  const { data } = await apiClient.post<SynthesizeResponse>(
    '/model/synthesize',
    request,
  );
  return data;
}

export async function getModel(
  modelId: string,
): Promise<SynthesizeResponse> {
  const { data } = await apiClient.get<SynthesizeResponse>(`/model/${modelId}`);
  return data;
}

// --- Async synthesis jobs (FR-1.1) ---
export async function enqueueSynthesis(
  request: SynthesizeRequest,
): Promise<JobCreatedResponse> {
  const { data } = await apiClient.post<JobCreatedResponse>(
    '/jobs/synthesize',
    request,
  );
  return data;
}

export async function getJob(jobId: string): Promise<JobStatus> {
  const { data } = await apiClient.get<JobStatus>(`/jobs/${jobId}`);
  return data;
}

/** The backend's `/health`, through the same-origin rewrite at `/api/health`. */
export async function getHealth(): Promise<HealthResponse> {
  const { data } = await axios.get<HealthResponse>('/api/health', { timeout: 10_000 });
  return data;
}

export async function transformParadigm(
  modelId: string,
  request: TransformParadigmRequest,
): Promise<TransformParadigmResponse> {
  const { data } = await apiClient.post<TransformParadigmResponse>(
    `/model/${modelId}/transform-paradigm`,
    request,
  );
  return data;
}

/**
 * What the target PostgreSQL has, stated by the person exporting; never
 * assumed. Each one set maps its type (hierarchyid to ltree, geography to
 * PostGIS) and makes the file create the extension first.
 */
export interface TargetExtensions {
  targetHasLtree?: boolean;
  targetHasPostgis?: boolean;
}

export async function exportArtifact(
  modelId: string,
  format: ExportFormat,
  dialect = 'snowflake',
  extensions: TargetExtensions = {},
): Promise<ExportResponse> {
  const params: Record<string, string | boolean> = { format, dialect };
  if (extensions.targetHasLtree) params.target_has_ltree = true;
  if (extensions.targetHasPostgis) params.target_has_postgis = true;
  const { data } = await apiClient.get<ExportResponse>(
    `/model/${modelId}/export`,
    { params },
  );
  return data;
}

export async function validateModel(
  modelId: string,
): Promise<ValidationReport> {
  const { data } = await apiClient.post<ValidationReport>(
    `/model/${modelId}/validate`,
  );
  return data;
}

/** Validate an unsaved graph (Trainer labs / pre-save checks). */
export async function validateGraph(payload: {
  entities: Entity[];
  relationships: Relationship[];
}): Promise<ValidationReport> {
  const { data } = await apiClient.post<ValidationReport>(
    '/model/validate-graph',
    payload,
  );
  return data;
}

export async function saveGraph(
  modelId: string,
  payload: { entities: Entity[]; relationships: Relationship[] },
): Promise<ValidationReport> {
  const { data } = await apiClient.put<ValidationReport>(
    `/model/${modelId}/graph`,
    payload,
  );
  return data;
}

// --- Connectors & brownfield introspection (FR-2.1) ---
export async function listConnections(): Promise<ConnectionInfo[]> {
  const { data } = await apiClient.get<ConnectionInfo[]>('/connectors');
  return data;
}

export async function createConnection(
  payload: ConnectionCreateRequest,
): Promise<ConnectionInfo> {
  const { data } = await apiClient.post<ConnectionInfo>('/connectors', payload);
  return data;
}

export async function introspectConnection(
  payload: IntrospectRequest,
): Promise<SynthesizeResponse> {
  const { data } = await apiClient.post<SynthesizeResponse>(
    '/connectors/introspect',
    payload,
  );
  return data;
}

export async function deleteConnection(connectionId: string): Promise<void> {
  await apiClient.delete(`/connectors/${connectionId}`);
}

// --- Offline DDL import (Sprint 8) ---
export async function listImportDialects(): Promise<ImportDialectInfo[]> {
  const { data } = await apiClient.get<ImportDialectInfo[]>('/import/dialects');
  return data;
}

export async function importDdl(payload: {
  workspaceId: string;
  file: File;
  dialect: string;
  title?: string;
}): Promise<ImportResponse> {
  const form = new FormData();
  form.append('file', payload.file);
  form.append('dialect', payload.dialect);
  if (payload.title) form.append('title', payload.title);
  // The instance default is JSON, under which axios would serialise the form
  // to JSON; multipart lets it add the boundary itself.
  const { data } = await apiClient.post<ImportResponse>('/import/ddl', form, {
    params: { workspace_id: payload.workspaceId },
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return data;
}

// --- Field attestations and verification (Sprint 8 Step 7) ---
export async function listAttestations(modelId: string): Promise<AttestationsResponse> {
  const { data } = await apiClient.get<AttestationsResponse>(`/model/${modelId}/attestations`);
  return data;
}

/** Ask for fields to be verified; the server decides, and says why for each. APPROVER or higher. */
export async function verifyFields(modelId: string, fields: FieldRef[]): Promise<VerifyResponse> {
  const { data } = await apiClient.post<VerifyResponse>(`/model/${modelId}/attestations/verify`, { fields });
  return data;
}

/** The drift report: the saved model against a fresh import of the deployed schema's DDL. */
export async function driftReport(modelId: string, file: File, dialect: string): Promise<DriftReport> {
  const form = new FormData();
  form.append('file', file);
  form.append('dialect', dialect);
  form.append('format', 'json');
  const { data } = await apiClient.post<{ files: Record<string, string> }>(`/model/${modelId}/drift`, form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return JSON.parse(data.files['drift_report.json'] ?? '{}') as DriftReport;
}

export async function getImportReport(
  modelId: string,
  format: 'markdown' | 'json',
): Promise<string> {
  const { data } = await apiClient.get<string>(`/model/${modelId}/import-report`, {
    params: { format },
    responseType: 'text',
    transformResponse: (raw) => raw,
  });
  return data;
}

// --- Schema diffing (FR-2.2) ---
export async function diffModels(payload: DiffRequest): Promise<DiffResponse> {
  const { data } = await apiClient.post<DiffResponse>('/model/diff', payload);
  return data;
}

// --- Synthetic seed data (FR-2.4) ---
export async function exportSyntheticData(
  modelId: string,
  payload: SyntheticSeedRequest,
): Promise<SyntheticSeedResponse> {
  const { data } = await apiClient.post<SyntheticSeedResponse>(
    `/model/${modelId}/export/synthetic-data`,
    payload,
  );
  return data;
}

// --- Data contracts & semantic layers (FR-2.3, Phase 3) ---
export async function exportContract(
  modelId: string,
  format: ContractFormat,
): Promise<ContractExportResponse> {
  const { data } = await apiClient.get<ContractExportResponse>(
    `/model/${modelId}/export/contract`,
    { params: { format } },
  );
  return data;
}

export async function exportSemantic(
  modelId: string,
  engine: SemanticEngine,
): Promise<SemanticExportResponse> {
  const { data } = await apiClient.get<SemanticExportResponse>(
    `/model/${modelId}/export/semantic`,
    { params: { engine } },
  );
  return data;
}

export async function exportDictionary(
  modelId: string,
  format: DictionaryFormat,
): Promise<DictionaryExportResponse> {
  const { data } = await apiClient.get<DictionaryExportResponse>(
    `/model/${modelId}/export/dictionary`,
    { params: { format } },
  );
  return data;
}

/** Hand the browser a file to save. */
function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

/**
 * Fetch a zipped artifact bundle and trigger a browser download. Returns the
 * bundle's approval label (`X-ModelBox-Approval`), or null if none was sent.
 */
export async function downloadExportZip(
  modelId: string,
  format: ExportFormat,
  dialect = 'snowflake',
): Promise<string | null> {
  const response = await apiClient.get(`/model/${modelId}/export/zip`, {
    params: { format, dialect },
    responseType: 'blob',
  });
  const blob = new Blob([response.data as BlobPart], {
    type: 'application/zip',
  });
  saveBlob(blob, `modelbox_${format}_${modelId}.zip`);
  const label: unknown = response.headers?.['x-modelbox-approval'];
  return typeof label === 'string' ? label : null;
}

// --- Source-to-target mapping (Sprint 9 Step 3) ---
// The decider of every decision is the signed-in caller; no request names one.
export async function listMappings(modelId: string): Promise<MappingDocument[]> {
  const { data } = await apiClient.get<MappingDocument[]>(`/model/${modelId}/mappings`);
  return data;
}

/** Every mapping document in a workspace, newest first, each with its standing. */
export async function listWorkspaceMappings(workspaceId: string): Promise<MappingListItem[]> {
  const { data } = await apiClient.get<MappingListItem[]>(`/workspaces/${workspaceId}/mappings`);
  return data;
}

export async function createMapping(
  targetModelId: string,
  body: { source_model_id: string; title: string },
): Promise<MappingReport> {
  const { data } = await apiClient.post<MappingReport>(`/model/${targetModelId}/mappings`, body);
  return data;
}

export async function getMapping(documentId: string): Promise<MappingReport> {
  const { data } = await apiClient.get<MappingReport>(`/mappings/${documentId}`);
  return data;
}

/** ModelBox's candidates for unmapped columns: pending until a person decides. */
export async function proposeMappings(documentId: string): Promise<MappingReport> {
  const { data } = await apiClient.post<MappingReport>(`/mappings/${documentId}/proposals`);
  return data;
}

export async function acceptProposal(documentId: string, proposalId: string): Promise<MappingReport> {
  const { data } = await apiClient.post<MappingReport>(`/mappings/${documentId}/proposals/${proposalId}/accept`);
  return data;
}

export async function rejectProposal(documentId: string, proposalId: string): Promise<MappingReport> {
  const { data } = await apiClient.post<MappingReport>(`/mappings/${documentId}/proposals/${proposalId}/reject`);
  return data;
}

export async function authorEntry(documentId: string, body: AuthorEntryBody): Promise<MappingReport> {
  const { data } = await apiClient.post<MappingReport>(`/mappings/${documentId}/entries`, body);
  return data;
}

export async function removeEntry(documentId: string, mappingKey: string): Promise<MappingReport> {
  const { data } = await apiClient.delete<MappingReport>(`/mappings/${documentId}/entries/${mappingKey}`);
  return data;
}

export async function exportMapping(documentId: string, format: MappingExportFormat): Promise<MappingExport> {
  const { data } = await apiClient.get<MappingExport>(`/mappings/${documentId}/export`, { params: { format } });
  return data;
}

export async function getLineage(documentId: string, target: ColumnPick): Promise<MappingLineage> {
  const { data } = await apiClient.get<MappingLineage>(`/mappings/${documentId}/lineage`, { params: target });
  return data;
}

/** Whether the caller may approve this mapping now, and why not. */
export async function getMappingActions(documentId: string): Promise<MappingActions> {
  const { data } = await apiClient.get<MappingActions>(`/mappings/${documentId}/actions`);
  return data;
}

/** `exception` asks for a single-operator exception, in so many words. */
export async function approveMapping(documentId: string, exception: boolean): Promise<MappingReport> {
  const { data } = await apiClient.post<MappingReport>(`/mappings/${documentId}/approve`, {
    single_operator_exception: exception,
  });
  return data;
}

// --- The decision ledger ---
// Whoever is signed in is the one recorded; no request names anyone else.
export async function listDecisions(workspaceId: string): Promise<Decision[]> {
  const { data } = await apiClient.get<{ decisions: Decision[] }>(`/workspaces/${workspaceId}/decisions`);
  return data.decisions;
}

/** Opens a question as the caller. Refused if an element is in another workspace. */
export async function openDecision(workspaceId: string, body: NewDecision): Promise<DecisionDetail> {
  const { data } = await apiClient.post<DecisionDetail>(`/workspaces/${workspaceId}/decisions`, body);
  return data;
}

export async function getDecision(decisionId: string): Promise<DecisionDetail> {
  const { data } = await apiClient.get<DecisionDetail>(`/decisions/${decisionId}`);
  return data;
}

/** What the caller may do to this decision now, and why not. */
export async function getDecisionActions(decisionId: string): Promise<DecisionActions> {
  const { data } = await apiClient.get<DecisionActions>(`/decisions/${decisionId}/actions`);
  return data;
}

export async function proposeAnswer(decisionId: string, hypothesis: string): Promise<DecisionDetail> {
  const { data } = await apiClient.post<DecisionDetail>(`/decisions/${decisionId}/proposals`, { hypothesis });
  return data;
}

export async function citeEvidence(
  decisionId: string,
  kind: 'document' | 'note',
  text: string,
): Promise<DecisionDetail> {
  const { data } = await apiClient.post<DecisionDetail>(`/decisions/${decisionId}/evidence`, { kind, ref_text: text });
  return data;
}

export async function nameDomainOwner(decisionId: string, owner: string | null): Promise<DecisionDetail> {
  const { data } = await apiClient.put<DecisionDetail>(`/decisions/${decisionId}/domain-owner`, { domain_owner: owner });
  return data;
}

/** Records the caller's own decision, accepting one of the decision's proposals. */
export async function decide(decisionId: string, proposalEventId: string): Promise<DecisionDetail> {
  const { data } = await apiClient.post<DecisionDetail>(`/decisions/${decisionId}/decide`, { accepts: proposalEventId });
  return data;
}

/** `exception` asks for a single-operator exception, in so many words. */
export async function signOff(decisionId: string, exception: boolean): Promise<DecisionDetail> {
  const { data } = await apiClient.post<DecisionDetail>(`/decisions/${decisionId}/sign-off`, {
    single_operator_exception: exception,
  });
  return data;
}

/** Save a file under the name the server gives it, or `fallback` if it gives none. */
async function downloadRecords(path: string, params: Record<string, string>, fallback: string): Promise<void> {
  const response = await apiClient.get<Blob>(path, { params, responseType: 'blob' });
  const named = /filename="([^"]+)"/.exec(String(response.headers?.['content-disposition'] ?? ''));
  saveBlob(response.data, named?.[1] ?? fallback);
}

const decisionsFile = (format: DecisionExportFormat) => `decisions.${format === 'json' ? 'json' : 'md'}`;

/** Every decision in the workspace, or with `open` the workshop agenda. */
export async function downloadDecisions(
  workspaceId: string,
  scope: DecisionExportScope,
  format: DecisionExportFormat,
): Promise<void> {
  await downloadRecords(`/workspaces/${workspaceId}/decisions/export`, { scope, format }, decisionsFile(format));
}

export async function downloadDecision(decisionId: string, format: DecisionExportFormat): Promise<void> {
  await downloadRecords(`/decisions/${decisionId}/export`, { format }, decisionsFile(format));
}

// --- PII and aggregation-time suggestions (Sprint 9 Step 4) ---
// Guesses, pending until a person decides; the decider is the signed-in caller.
export async function listSuggestions(modelId: string): Promise<SuggestionsResponse> {
  const { data } = await apiClient.get<SuggestionsResponse>(`/model/${modelId}/suggestions`);
  return data;
}

/** Runs the rules. Stores guesses as pending; never changes the model. */
export async function runSuggestions(modelId: string): Promise<RunSuggestionsResponse> {
  const { data } = await apiClient.post<RunSuggestionsResponse>(`/model/${modelId}/suggestions`);
  return data;
}

/** Writes the suggested value into the model as the caller's. It is then pending review, not verified. */
export async function acceptSuggestion(modelId: string, suggestionId: string): Promise<SuggestionsResponse> {
  const { data } = await apiClient.post<SuggestionsResponse>(`/model/${modelId}/suggestions/${suggestionId}/accept`);
  return data;
}

export async function rejectSuggestion(modelId: string, suggestionId: string): Promise<SuggestionsResponse> {
  const { data } = await apiClient.post<SuggestionsResponse>(`/model/${modelId}/suggestions/${suggestionId}/reject`);
  return data;
}
