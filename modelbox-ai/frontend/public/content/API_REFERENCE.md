# ModelBox AI — API Reference

_Auto-generated from the live OpenAPI schema (ModelBox AI)._

**Base URL:** `http://<host>:<UI_PORT>/api/v1` — the appliance serves the API
through the UI's own origin and publishes no other port (`UI_PORT` defaults to
3000). The liveness probe is `GET /api/health` on the same port.

## Authentication

Every endpoint except registration/login and `/health` requires authentication. Two schemes are accepted:

- **Session JWT** — `Authorization: Bearer <token>` (from `POST /auth/token`).
  A reset of the account's password ends it, and it is then refused with `401`.
- **API key** — `X-API-Key: mb_live_...` (from `POST /auth/api-keys`), for
  CI/CD pipelines and agents. A key acts as its creating user within its own
  workspace only, at the lower of its `role_cap` (default `VIEWER`; set at
  creation, never above the creator's role) and the creator's current role,
  re-read on every request. A key cannot create keys.

```bash
# Session token
TOKEN=$(curl -s -X POST http://localhost:3000/api/v1/auth/token \
  -d "username=you@example.com&password=secret" | jq -r .access_token)
curl -H "Authorization: Bearer $TOKEN" http://localhost:3000/api/v1/model

# API key (CI/CD)
curl -H "X-API-Key: mb_live_xxx" http://localhost:3000/api/v1/model
```

```python
import requests
BASE = "http://localhost:3000/api/v1"
h = {"X-API-Key": "mb_live_xxx"}
models = requests.get(f"{BASE}/model", headers=h).json()
```

---

## Authentication & API Keys

### `GET /api/v1/auth/api-keys`

List API keys in the caller's workspaces (no secrets)

**Responses:** `200` Successful Response

### `POST /api/v1/auth/api-keys`

Create an API key (ADMIN+); returns the secret ONCE

**Request body:** `ApiKeyCreateRequest`

**Responses:** `201` Successful Response, `422` Validation Error

### `DELETE /api/v1/auth/api-keys/{key_id}`

Revoke an API key (ADMIN+)

| Param | In | Type | Required |
|---|---|---|---|
| `key_id` | path | string | yes |

**Responses:** `204` Successful Response, `422` Validation Error

### `GET /api/v1/auth/me`

Current authenticated user

**Responses:** `200` Successful Response

### `POST /api/v1/auth/register`

Register a local account and personal workspace

**Request body:** `RegisterRequest`

**Responses:** `201` Successful Response, `403` Sign-up is closed (as installed), `409` Email already registered, `422` Validation Error

The password has 12 to 64 characters and takes at most 72 bytes as UTF-8. Any other is a
`422` that says which limit it breaks.
No route changes the password of an account that exists. The server's operator
does, on the host: `docs/AVAILABILITY.md`, "Recover an account".

### `POST /api/v1/auth/token`

Obtain an access token

**Responses:** `200` Successful Response, `422` Validation Error

---

## Workspaces

### `GET /api/v1/workspaces`

List the caller's workspaces and their role in each

**Responses:** `200` Successful Response

### `GET /api/v1/workspaces/{workspace_id}/members`

The workspace's members, with their roles (VIEWER).

**Responses:** `200` Successful Response, `403` Not a member, `404` No such workspace

### `POST /api/v1/workspaces/{workspace_id}/members`

Add an existing appliance user to the workspace (OWNER or ADMIN). **Request
body:** `{"email": ..., "role": ...}`. Users are created by OIDC, SCIM or,
on the server, `create-user`; an email with no user is refused.

**Responses:** `201` Created (the member list), `403` A role above your own, or an ADMIN making an OWNER, `404` No such user, `409` Already a member

### `PATCH /api/v1/workspaces/{workspace_id}/members/{user_id}`

Change a member's role (OWNER or ADMIN). **Request body:** `{"role": ...}`.
Refused for a role above the caller's own, for a member whose role is above
the caller's own, and for the last OWNER. The role acted with is the
effective one: an API key's is the lower of its cap and its creator's role.

**Responses:** `200` The member list, `403` Above your own role, `404` No such member, `409` The last OWNER

### `DELETE /api/v1/workspaces/{workspace_id}/members/{user_id}`

Remove a member (OWNER or ADMIN). Refused for a member whose role is above
the caller's own and for the last OWNER. The member's API keys lose this
workspace at once.

**Responses:** `204` Removed, `403` Above your own role, `404` No such member, `409` The last OWNER

### `GET /api/v1/workspaces/{workspace_id}/actions`

What the caller may start in the workspace now (VIEWER+): `open_decision`,
`import_schema`, `synthesize`, `test_provider` and `compare_deployed`, each with `allowed`,
`exception_available` (always `false` here) and `reason`, the words the act
itself would be refused with. It reports and grants nothing: each act's own route
checks again. **Responses:** `200`, `403`, `404`.

### `GET /api/v1/workspaces/{workspace_id}/overview`

What the workspace holds, and what still stands between it and a final export
(VIEWER+). Every count and reason is worked out from the records when it is
asked for.

| Field | What it holds |
|---|---|
| `title`, `example_data` | The workspace's name, and whether it holds a model imported from one of the evidence pack's invented schemas |
| `ai` | `on`, `reason` when it is off, `local_only`, and the `regions` a request may be sent to |
| `egress` | Over the last `days`: `requests` from this workspace, and `unattributed` ones on the whole appliance |
| `attention` | Items of `kind` `mapping_lapsed`, `blocking_decision` or `drift`, each with `title`, `state`, `reason`, `subject_id` and `since`; a decision has its `proposed_answer` and `evidence_count`, and drift its counts by class |
| `imports`, `decisions`, `mappings`, `approvals`, `exports` | The counts of the five workflow steps |
| `models` | Each model's dialect, version, import status and table count, and whether an export of it is final, with the reason |

A drift item is the latest comparison of that model with a deployed schema, read
from its audit event, because the deployed file is not saved. A comparison made
on v1.14.2 or earlier recorded no counts and gives no item.

**Responses:** `200`, `403`, `404`

### `POST /api/v1/workspaces/{workspace_id}/provider-test`

Ask the AI provider that synthesis asks first whether it answers (MEMBER+). It
sends one request, with a fixed sentence and nothing from the appliance, and
nothing is sent again or to another provider. The request is in the egress ledger
as `provider_test`. The answer has `sent` (whether anything left the appliance),
`answered`, `provider` and `model` (`null` when nothing was sent) and `problem`,
what failed and what to do. A provider that fails is an answer, so it is
reported with `200`. **Responses:** `200`, `403`, `404`.

### `GET /api/v1/workspaces/{workspace_id}/classification`

The workspace's classification scale (VIEWER): its levels, least to most
sensitive, each with `columns_using`. Every workspace starts with Public,
Internal, Confidential and Restricted.

**Responses:** `200` Successful Response, `403` Not a member, `404` No such workspace

### `POST /api/v1/workspaces/{workspace_id}/classification/levels`

Add a level at the top of the scale (ADMIN). **Request body:** `{"name": ...}`.

**Responses:** `201` Created, `409` A level has that name, `422` Validation Error

### `PATCH /api/v1/workspaces/{workspace_id}/classification/levels/{level_id}`

Rename or move a level (ADMIN). **Request body:** `{"name": ...}` and/or
`{"rank": ...}`. Columns hold a level by id, so a rename changes every use.

**Responses:** `200` Successful Response, `404` No such level, `409` A level has that name

### `DELETE /api/v1/workspaces/{workspace_id}/classification/levels/{level_id}`

Delete a level (ADMIN). Refused while any column uses it.

**Responses:** `204` Deleted, `404` No such level, `409` In use

---

## Models, Diff & Exports

### `GET /api/v1/model`

List models in the caller's workspaces

| Param | In | Type | Required |
|---|---|---|---|
| `workspace_id` | query | object | no |

**Responses:** `200` Successful Response, `422` Validation Error

### `POST /api/v1/model/diff`

Diff two models into migration DDL + breaking changes

**Request body:** `DiffRequest`

Columns of two separately saved models are paired by name: a rename between
them is a removal plus an addition, never guessed. Every statement that drops
a column or table is headed by a `-- DATA LOSS:` comment, and `data_loss`
lists the same text.

`dialect` is what the statements are written in: `postgres` unless given. The
two models may be in different dialects, so neither model's is used, and types
are read in SQLGlot's general grammar.

The answer holds migration DDL, so it is recorded before it is sent, as an export
is ("The audit event of every export", below).

**Responses:** `200` Successful Response, `403` Not a member of either workspace,
`404` No such model, `409` One of them has no tables, and `detail` names it,
`422` Validation Error, `503` The audit event could not be written, so no
comparison is sent

### `POST /api/v1/model/synthesize`

Synthesize a data model from natural language or documents

**Request body:** `SynthesizeRequest`

**Responses:** `201` Successful Response, `422` Validation Error, or `content`
holds rows ("Text for an AI provider" below), `500`, `502` or `503` It failed, and
`detail` says why ("Paradigm Transformation" below)

### `DELETE /api/v1/model/{model_id}`

Delete a model (ADMIN or OWNER only)

| Param | In | Type | Required |
|---|---|---|---|
| `model_id` | path | string | yes |

**Responses:** `204` Successful Response, `422` Validation Error

### `GET /api/v1/model/{model_id}`

Retrieve a persisted data model

| Param | In | Type | Required |
|---|---|---|---|
| `model_id` | path | string | yes |

Entities and relationships come back in the order they were saved. Keys and
constraints have one source: each entity's `primary_key` (columns in key
order), `unique_constraints` and `check_constraints` (each with an optional
`name`; a CHECK lists the columns its `expression` reads), and each
relationship's `from_columns` and `to_columns`, paired by position, so a
composite foreign key is one relationship. `from` and `to` name entities. The
column flags `is_primary_key`, `is_unique`, `check_expression`,
`is_foreign_key` and `references` are derived from those lists. A
relationship with no complete column pairing is *unresolved*: kept, and
reported by the linter as `UNRESOLVED_RELATIONSHIP`. `conversion_findings`
lists what the keys-and-constraints migration (0025) kept but could not
convert exactly for this model.

**Responses:** `200` Successful Response, `422` Validation Error

### `PATCH /api/v1/model/{model_id}`

Update model metadata (title / dialect)

| Param | In | Type | Required |
|---|---|---|---|
| `model_id` | path | string | yes |

**Request body:** `ModelUpdateRequest`

Changing `title` or `target_dialect` to a different value makes a new model
version, as a graph edit does, so an approval of the previous version no longer
covers the model: the title names the ODCS contract and heads the data
dictionary. Setting either to the value it already has changes nothing, and
changing both at once makes one new version.

**Responses:** `200` Successful Response, `422` Validation Error

### The approval label on every export

Every export states its standing, as a label and as a response field,
`approval`. It is produced in every state; the label never withholds it.

- `final` when the model is approved at its current version
  (`POST /model/{id}/approve`) and no blocking decision governing it is open,
  or `final (single-operator exceptions: K)` when K decisions governing it
  were settled by a single-operator exception. An export rendered in a SQL
  dialect (DDL, dbt, synthetic seeds) adds `; rendered for D`, because
  approval covers the model and the dialect is chosen when exporting:
  `final; rendered for postgres`.
- Otherwise `draft: open decisions N`, followed by
  `; not approved at version V` if the model is also unapproved, or
  `draft: not approved at version V`.

A blocking decision is open until it is settled (`settled_by` on the
decision): one decided but not yet signed off is open. The label names each
open blocking decision by its question and state, and each decision settled by
a single-operator exception, as "not an independent sign-off". Every label,
draft or final, ends with one line: "Separation of duties limits (PL-032):
people are compared by account; model sign-off is not subject to separation of
duties; a single-operator exception exists." PL-032 is the Proof Log entry on
separation of duties.

`approval` has `label`, `final`, `approved`, `version`, `dialect` (the
dialect the export was rendered in, or `null`), `open_blocking_decisions` and `single_operator_decisions` (each with
`decision_id`, `title`, `state` and `settled_by`), `note` (the line of limits),
and `lines` (the label as the files carry it, the note last). Questions are flattened to one line; in comments,
Jinja delimiters are broken apart (`{{` as `{ {`).

Where the files carry it:
- SQL DDL and SQL INSERT seeds: `--` comments after the export gaps.
- dbt: `#` comments at the top of `schema.yml` and `_sources.yml`, never in
  the staging `.sql` models, which dbt renders through Jinja.
- MetricFlow and LookML: `#` comments. Cube.js and Protobuf: `//` comments.
- ODCS: a root `customProperties` entry, `modelboxApproval`, with the lines in
  `modelboxApprovalLines`. `status` stays `draft`.
- Avro: each record's `doc` carries the label and the line of limits, but not
  the decisions' questions.
- Data dictionary: Markdown and HTML state it after the header; JSON has an
  `approval` key after `source`.
- **Not in the files:** CSV seeds and the two dictionary CSV files are data,
  so they carry no label. The response's `approval` field does, and the export
  panel shows it.

### The audit event of every export

Every export, of a model, a contract, a semantic layer, a data dictionary,
synthetic seeds, a mapping, decisions or an audit trail, every drift report and
every comparison of two saved models, writes one audit event before its file is
sent: who, what, in which format, and whether an API key was used
(`detail.credential`), never the content. The action is `ARTIFACT_GENERATED` for
a model, a mapping, a drift report or a comparison, and `RECORDS_EXPORTED` for
decisions and audit trails. A drift report's event also has the model's version
and the number of differences in each class. A comparison of models in two workspaces writes an
event in each, which does not name the other model. If the event cannot be
written, the export is refused with `503` and a `detail` that says so, no file is sent, and `/health`
reports the failure.

A model with no tables has nothing to export: each export of a model answers `409`,
with a `detail` that names it, and writes no event.

### `GET /api/v1/model/{model_id}/export`

Export a model as SQL DDL, dbt, or Cube.js artifacts

| Param | In | Type | Required |
|---|---|---|---|
| `model_id` | path | string | yes |
| `format` | query | ExportFormat | no |
| `dialect` | query | string | no |
| `target_has_ltree` | query | boolean | no |
| `target_has_postgis` | query | boolean | no |

`target_has_ltree` and `target_has_postgis` (default `false`, DDL to
PostgreSQL only) state that the target has, or may create, that extension.
With one set, `hierarchyid` or `geography` is written as `LTREE` or PostGIS
`GEOGRAPHY`, and the file starts with `CREATE EXTENSION IF NOT EXISTS`. Unset,
the column is an export gap: no extension is assumed. Set for another format
or dialect, the request is refused with `400`.

DDL states each table's columns, primary key, UNIQUE and CHECK constraints,
foreign keys (composite ones included) and, where the dialect has
`COMMENT ON` (PostgreSQL, DuckDB, Snowflake, Redshift), table and column
descriptions. Anything the model holds that the dialect cannot express, or
that the model does not state completely, is returned in `gaps` (each with a
`kind`, `entity` and `detail`) and listed as comments at the top of the SQL
file; nothing is left out without a gap.

Every export reads the model's types, defaults and CHECKs in the model's own
dialect, as the linter does: the dialect it was imported from, or else its
`target_dialect`. `dialect` chooses what is written. Unset, that is the model's
`target_dialect`, given as `export_dialect` when a model is read, or
`snowflake` where that is not an export target (Oracle, SQL Server, MySQL; for
these `export_dialect` is null). The response's `dialect` says which was used.

A type or default that the model's dialect does not have and Snowflake does is
translated: `TIMESTAMP_TZ` in a PostgreSQL model is `TIMESTAMPTZ`. For any other
type name PostgreSQL or DuckDB does not have, the linter reports
`INVALID_DATA_TYPE` on a model in that dialect, and an export to it writes the
column as `TEXT` and lists it in `gaps`. The finding is an error, or a warning
where the name may be a real type: one that is schema-qualified, or that comes
with a PostgreSQL extension. For Oracle and SQL Server models it is always a
warning.

A Snowflake DDL export writes a structured type without the types inside it:
`ARRAY(INT)` as `ARRAY`, `OBJECT(a INT)` as `OBJECT`, `MAP(VARCHAR, INT)` as
`MAP`. Each such column is listed in `gaps`, and on a Snowflake model the linter
reports it as an `INVALID_DATA_TYPE` warning.

PostgreSQL's `SERIAL` types become identity columns in PostgreSQL and Redshift.
In any other dialect they become their integer type, which is an export gap
because no value is generated.

For `format=dbt`, `dialect` is the warehouse the project will run on: each
staging model casts its columns to the types the DDL export writes for that
dialect, and every name that is not lower snake case is quoted, in the SQL and
in `schema.yml`. A computed column the DDL export cannot create is left out.

**Responses:** `200` Successful Response, `422` Validation Error

### `GET /api/v1/model/{model_id}/export/contract`

Export a governance data contract (ODCS / Avro / Protobuf)

| Param | In | Type | Required |
|---|---|---|---|
| `model_id` | path | string | yes |
| `format` | query | ContractFormat | no |

**Responses:** `200` Successful Response, `422` Validation Error

### `GET /api/v1/model/{model_id}/export/dictionary`

Export a data dictionary (Markdown/HTML/JSON/CSV)

| Param | In | Type | Required |
|---|---|---|---|
| `model_id` | path | string | yes |
| `format` | query | DictionaryFormat | no |

**Responses:** `200` Successful Response, `422` Validation Error

### `GET /api/v1/model/{model_id}/export/semantic`

Export a semantic layer (Cube.js / LookML / MetricFlow)

| Param | In | Type | Required |
|---|---|---|---|
| `model_id` | path | string | yes |
| `engine` | query | SemanticEngine | no |

**Responses:** `200` Successful Response, `422` Validation Error

### `POST /api/v1/model/{model_id}/export/synthetic-data`

Generate referentially-intact synthetic seed data (FR-2.4)

| Param | In | Type | Required |
|---|---|---|---|
| `model_id` | path | string | yes |

**Request body:** `SyntheticSeedRequest`

Rows satisfy every primary key, UNIQUE, foreign key and CHECK constraint the
model declares, and each column is generated for its type in `dialect`. Unset,
`dialect` is chosen as for a DDL export, except that a model whose dialect is
not an export target gets `postgres`. A
generated (computed) column is not written. A row that no values can make
satisfy its constraints is left out, and `rows_skipped` gives the count per
entity; it is empty when every entity has `row_count_per_entity` rows.

**Responses:** `200` Successful Response, `422` Validation Error

### `GET /api/v1/model/{model_id}/export/zip`

Download a multi-file artifact bundle as a .zip

| Param | In | Type | Required |
|---|---|---|---|
| `model_id` | path | string | yes |
| `format` | query | ExportFormat | no |
| `dialect` | query | string | no |

Unset, `dialect` is chosen as for `GET /api/v1/model/{model_id}/export`. The
files inside carry the approval label, and the response header
`X-ModelBox-Approval` states it.

**Responses:** `200` Successful Response, `422` Validation Error

### `PUT /api/v1/model/{model_id}/graph`

Persist canvas edits (replace the model graph)

| Param | In | Type | Required |
|---|---|---|---|
| `model_id` | path | string | yes |

**Request body:** `GraphUpdateRequest`

Send the keys and constraints as lists (see `GET /api/v1/model/{model_id}`).
A payload that also sends a column flag contradicting its lists is refused
with `422`. The older form, with keys only as column flags and relationships
as `"entity.column"` strings, is still accepted and read from its flags.

Dictionary fields ride in the same payload: on a column `business_name`,
`permissible_values` (a JSON list), `unit`, `critical_data_element`
(`null` means not assessed), `authoritative_source` and
`classification_level_id` (a level of the model's workspace scale, else
`422`); on an entity `business_name`, `business_owner`, `it_steward` and
`authoritative_source`. Each value this save changes records the caller as
its provenance and is pending review; a verified field whose value changes
returns to pending. A field's status is never part of the graph: an entity
or column carrying `field_status`, `verification_status`, `attestation` or
`attestations` is refused with `422`.

**Responses:** `200` Successful Response, `422` Validation Error

### `GET /api/v1/model/{model_id}/attestations`

Each dictionary field's status and provenance (VIEWER)

| Param | In | Type | Required |
|---|---|---|---|
| `model_id` | path | string | yes |

Every field that holds a value, with `status` (`verified`, `pending`, or
`recorded` when no provenance is recorded), its `provenance` (`ddl`,
`source_comment`, `person`, `ai_draft`), who supplied it and when, and who
verified it and when. `summary.statement` reads "N of M fields verified,
K pending review".

**Responses:** `200` Successful Response, `422` Validation Error

### `POST /api/v1/model/{model_id}/attestations/verify`

Verify fields whose three conditions hold (APPROVER or higher)

| Param | In | Type | Required |
|---|---|---|---|
| `model_id` | path | string | yes |

**Request body:** `{"fields": [{"entity": ..., "column": ... or null, "field": ...}]}`;
omit `fields` to ask for every field that holds a value.

A field becomes `verified` only when all three hold: the model is a reconciled
import; the field's definition (its column's or table's description) passes
the machine-checkable ISO/IEC 11179-4 rules (present, a phrase or sentence,
not only negative, not the name restated); and its provenance is recorded and
is not an AI draft. Each result carries `conditions` as found, so a field that
stays pending shows why. The request cannot state a status: any other key is
refused with `422`.

**Responses:** `200` Successful Response, `403` Below APPROVER, `422` Validation Error

### `POST /api/v1/model/{model_id}/validate`

Re-run topological/structural validation on a model

| Param | In | Type | Required |
|---|---|---|---|
| `model_id` | path | string | yes |

**Responses:** `200` Successful Response, `422` Validation Error

---

## Async Synthesis Jobs

### Text for an AI provider

Text that a person gives for a provider is checked before it is stored or sent: a
draft's `content`, a transform's `options`, and the tutor's `conversation_history`.
It is refused with `422` if it holds SQL that carries rows or values:

- an `INSERT`, `REPLACE INTO`, `UPDATE` or `COPY … FROM` statement;
- a `VALUES` list, or rows written as `SELECT` with literals;
- a `SELECT` or `DELETE` that compares a column with a literal.

`detail` says what was found and on which line, and quotes none of it. The refusal
is a `PROMPT_REFUSED` audit event, with the feature, the kind and the line. A
literal in a definition is allowed: a `DEFAULT`, a `CHECK`, an `ENUM`, a
partition's bounds, a comment, the filter of a view or an index. Data that is not
SQL, such as CSV, JSON or a value in a sentence, is not recognised.

### `POST /api/v1/jobs/synthesize`

Enqueue an async synthesis job

**Request body:** `SynthesizeRequest`. `content` is kept with the job and sent to
the AI provider, whatever `source_type` says, once it has passed the check above.
`POST /api/v1/import/ddl` reads a schema file without a provider.

**Responses:** `202` Successful Response, `422` Validation Error, or `content`
holds rows

### `GET /api/v1/jobs/{job_id}`

Poll an async synthesis job

| Param | In | Type | Required |
|---|---|---|---|
| `job_id` | path | string | yes |

The response names AI providers by their router names:

- `provider` is the one whose output became the model. It is null until the job
  completes, and on a failed job, which kept no output.
- `also_contacted` lists every other provider the job sent a request to, in order
  of first contact: one that failed, or one whose repair of the model was
  discarded. It is empty when there was no other, and null until the job ends.

Both are null for a job that ran before they were recorded. The egress ledger is
the full record of every attempt.

**Responses:** `200` Successful Response, `422` Validation Error

---

## Paradigm Transformation

### `POST /api/v1/model/{model_id}/transform-paradigm`

Transform a model into another modeling paradigm

| Param | In | Type | Required |
|---|---|---|---|
| `model_id` | path | string | yes |

**Request body:** `TransformParadigmRequest`

**Responses:** `200` Successful Response, `409` The current version is approved,
`422` Validation Error, `options` holds rows ("Text for an AI provider" above), or
the result has linter errors, `500`, `502` or `503` It failed (below). Whatever the
failure, the stored model is unchanged.

**When it fails,** `detail` says what failed and what to do next, as a synthesis
job's `error` does, and ends with a request reference that is also in the backend
log. `502`: the AI provider refused the request, or its answer could not be used.
`503`: nothing could take the request at the moment, such as no provider
configured, provider calls turned off, `DISABLE_AIOHTTP_TRANSPORT` set, a request
the egress ledger could not record, or a provider limiting requests. `500`: an
internal error. `POST /api/v1/model/synthesize` and
`POST /api/v1/trainer/socratic/step` answer in the same way.

---

## Connectors & Introspection

### `GET /api/v1/connectors`

List database connections (URIs masked)

**Responses:** `200` Successful Response

### `POST /api/v1/connectors`

Register an external database connection (ADMIN+)

**Request body:** `ConnectionCreateRequest`

**Responses:** `201` Successful Response, `422` Validation Error

### `POST /api/v1/connectors/introspect`

Introspect a saved connection into a data model

**Request body:** `IntrospectRequest`

**Responses:** `201` Successful Response, `422` Validation Error

### `DELETE /api/v1/connectors/{connection_id}`

Delete a database connection (ADMIN+)

| Param | In | Type | Required |
|---|---|---|---|
| `connection_id` | path | string | yes |

**Responses:** `204` Successful Response, `422` Validation Error

---

## Offline DDL Import

An exported DDL file becomes a model without the appliance connecting to
anything. Every import is reconciled against counts read from the file by a
counter that shares no code with the parser; the model is stored with
`reconciliation_status` `reconciled` or `unreconciled` and the full report.

### `GET /api/v1/import/dialects`

The dialects a file can be imported from, each with `evidence`: `genuine
export` (tested on fixtures written by the database's own export tool) or
`documentation-derived` (tested only on a fixture written from the vendor's
documentation). Signed-in callers.

**Responses:** `200` Successful Response

### `POST /api/v1/import/ddl`

Import an exported DDL file into a new model (MEMBER+). Multipart form.

| Param | In | Type | Required |
|---|---|---|---|
| `workspace_id` | query | string | yes |
| `file` | form | file (UTF-8 or UTF-16, with or without a BOM; at most 10 MB) | yes |
| `dialect` | form | `oracle`, `postgres`, `tsql` (SQL Server) or `snowflake` | yes |
| `title` | form | string | no |

The response carries `model_id`, `status` (`reconciled` or `unreconciled`), the
entity and relationship counts, and the report. A statement the parser does not
understand is a named failure in the report, never skipped. Rows in the file
(`INSERT`, `COPY`) are listed by statement and line, and none of their values is
kept. Each imported
column carries `source_data_type`, its type exactly as the file declared it
(`VARCHAR2(255 CHAR)`, `[dbo].[Name]`), beside the normalized `data_type`, and
`source_default_value`, its DEFAULT as declared (`now()`, `(getdate())`),
beside the normalized `default_value`, which exports and comparisons use; a
SQL Server user-defined type resolves to its base type from the file's
`CREATE TYPE … FROM`. Composite keys, composite foreign keys, and UNIQUE and
CHECK constraints over several columns are in the model.

**Responses:** `201` Model created (reconciled or not), `403` Below MEMBER,
`413` File too large, `422` Unknown dialect, or nothing in the file could be
imported (the report is in `detail`)

### `POST /api/v1/model/{model_id}/drift`

Compare a saved model with a freshly imported DDL file of the deployed schema (VIEWER+)

| Param | In | Type | Required |
|---|---|---|---|
| `model_id` | path | string | yes |
| `file` | form (multipart) | file | yes |
| `dialect` | form | string, as for `/import/ddl` | yes |
| `format` | form | `markdown`, `html` or `json` | no (default `markdown`) |

The file is imported in memory and never saved. The response carries
`summary` (breaking, non-breaking, informational, total, verified fields
affected) and `files` (`drift_report.md`, `.html` or `.json`). Columns are
matched by name, so a rename is a removal and an addition; each drift names
its classification rule (D1-D19, listed in the user guide).

**Responses:** `200` Successful Response, `403` Below VIEWER, `413` File too large, `422` Nothing importable or unknown dialect, `503` The report's audit event could not be written, so no report is sent

### `GET /api/v1/model/{model_id}/import-report`

The import's reconciliation report (VIEWER+): counts from the file and counts
imported, for tables and partitions separately; every gap and failure by
statement; what was not imported and why; what the model cannot hold yet.

| Param | In | Type | Required |
|---|---|---|---|
| `model_id` | path | string | yes |
| `format` | query | `markdown` (default) or `json` | no |

**Responses:** `200` Successful Response, `404` The model was not imported from a file

---

## Source-to-Target Mapping

A mapping document maps a source model's columns to a target model's, both in
one workspace. Every response that returns a document gives every target
column with its status, completeness and drift:

- **Status:** `mapped`, explicitly unmapped (`constant`, `derived`,
  `not_yet_mapped`), `pending` (only proposals), `silent` (nothing), or
  `drift`.
- **Completeness:** "N of M target columns mapped, K explicitly unmapped, S
  silent", with pending proposals and accepted entries counted separately. A
  pending proposal never counts as mapped, and the document is complete only
  when nothing is pending, silent or in drift.
- **Drift:** an entry whose source or target column no longer exists is
  flagged and kept, never dropped.

Reading is VIEWER. Proposing and deciding is MEMBER. **Every decision** (accept,
reject, write, change, remove) takes the decider from the signed-in caller and
records who decided, when, and the evidence shown, in an append-only record. A
request with an API key is refused with `403`, because a decision needs a
person. No request body can name a decider (`422`).

### `GET /api/v1/workspaces/{workspace_id}/mappings`

Every mapping document in the workspace, newest first (VIEWER+), each with its
status now, both models' titles and, when an approval has lapsed, which of the
mapping and its two models changed.
**Responses:** `200`, `403`, `404`.

### `GET /api/v1/model/{model_id}/mappings`

The mapping documents whose target is this model (VIEWER+).

### `POST /api/v1/model/{model_id}/mappings`

Start a mapping into this model (MEMBER+). Body: `source_model_id`, `title`,
and optionally `source_system` and `target_system`. A source model in another
workspace answers `404`. **Responses:** `201`, `403`, `404`.

### `GET /api/v1/mappings/{document_id}`

The document, as above (VIEWER+). When its last approval no longer holds, `lapse`
says why; otherwise it is `null`:

- `approved_by_email` and `approved_at`: the approval that lapsed.
- `changes`: each thing that differs from what was approved. `element` and `what`
  read as a sentence (`orders.total`, `changed type (NUMERIC(10, 2) to INT)`);
  `side` is `document`, `source` or `target`; `model_id`, `entity` and `column`
  say where it is.
- `unexplained`: what moved without a record of its detail. For a model covered by
  an approval given on v1.14.2 or earlier it says why the column is not named:
  that release kept a fingerprint of each model, not its content.
- `returned_to_draft_at` and `returned_to_draft_by`: the change that returned it
  to draft, or `null` when the records do not say.

### `GET /api/v1/mappings/{document_id}/actions`

What the caller may do to the document now (VIEWER+): `approve`, with `allowed`,
`exception_available` (the approval is refused, and a single-operator exception
may be asked for) and `reason`, the words the approval itself would be refused
with. It reports and grants nothing: `POST …/approve` checks again. **Responses:**
`200`, `403`, `404`.

### `DELETE /api/v1/mappings/{document_id}`

Delete the document, with its entries and proposals. Its decisions stay in the
record (MEMBER+). **Responses:** `204`.

### `POST /api/v1/mappings/{document_id}/approve`

Approve a complete document (APPROVER+, a person signed in). **Separation of
duties:** nobody who created the document or made a content decision on it
(accepted, edited, authored, declared unmapped, changed or removed an entry)
may approve it, whatever their role, OWNER included. Rejecting a proposal does
not count. When nobody else eligible exists (an active member at APPROVER or
above, outside that set), the body `{"single_operator_exception": true}` asks
for the exception explicitly; it is refused while anyone else is eligible, and
when granted it is recorded and shown on every export as single-operator.

An approval covers the document's version and a fingerprint of each model's
schema content: tables, columns, types, keys and constraints. It lapses back
to draft when the document changes or either model's schema changes, and the
document's `approval_lapsed` and the export label name which. A model's title,
target dialect, descriptions or dictionary fields alone do not lapse it.
Approving does not change the document's version.

The approval also records both models' titles. While it holds, the export
names the models by those titles, and a model retitled since is noted beside
its approved title: `Orders (target model since retitled to Sales orders)`;
the JSON export lists such models in `document.since_retitled`. A draft export
shows the source title from when the document was made and the target's
current title.

The response is the document as above, with `status` (`approved` only while an
approval holds), `approved_by_email`, `approved_at`,
`single_operator_exception` and `approval_lapsed`. **Responses:** `200`, `403`
(an API key, below APPROVER, or someone who shaped the document), `409` (the
document is incomplete, is already approved as it stands, or an exception is
asked for while someone else is eligible, or by someone who needs none).

### `POST /api/v1/mappings/{document_id}/proposals`

Propose candidates for each target column that has no entry (MEMBER+). Each
proposal gives its source columns, a **name similarity** and a **type
compatibility** (each 0 to 1) and a **confidence** (0.7 × name + 0.3 × type),
with the method and its version. Proposals under 0.6 are not made, and each
column gets at most three. A proposal is `pending` and counts as nothing until
a person decides it.

### `POST /api/v1/mappings/{document_id}/proposals/{proposal_id}/accept`

Accept a pending proposal (MEMBER+, a person). An optional body, `sources` and
`fields`, edits it first, and is recorded as `edited`. **Responses:** `200`,
`403` (an API key), `404`, `422` (not pending, or refused by the rules).

### `POST /api/v1/mappings/{document_id}/proposals/{proposal_id}/reject`

Reject a pending proposal (MEMBER+, a person).

### `POST /api/v1/mappings/{document_id}/entries`

Write an entry for one target column (MEMBER+, a person). Body: `target`
(`entity`, `column`) and `kind` (`mapped`, `constant`, `derived`,
`not_yet_mapped`). A `mapped` entry also has `sources` (one for one-to-one,
several for many-to-one, which must state `rule_description` or `logic`). The
optional `fields` are the STTM fields:

- `transformation_type`, one of OpenLineage's `IDENTITY`, `TRANSFORMATION`,
  `AGGREGATION`, `JOIN`, `GROUP_BY`, `FILTER`, `SORT`, `WINDOW`,
  `CONDITIONAL`;
- `rule_description`, `logic`, `join_filter`, `lookup`,
  `default_null_handling`;
- `scd_type` (0–6) and `step_kind` (`manual` or `automated`);
- `control_rule`, and the three reconciliation fields;
- `masking`.

A person's entry is accepted by being written, recorded as `authored`, or
`declared_unmapped` for the three unmapped kinds. **Responses:** `201`, `403`,
`422` (with the reason).

### `PUT /api/v1/mappings/{document_id}/entries/{mapping_key}`

Change an entry (MEMBER+, a person): `kind`, `sources` and `fields`, as above.

### `DELETE /api/v1/mappings/{document_id}/entries/{mapping_key}`

Remove an entry (MEMBER+, a person). Its target column is reported silent.

### `GET /api/v1/mappings/{document_id}/export`

The document as `format` = `csv` (default), `markdown`, `html` or `json`
(VIEWER+). Each has one row per target column, with the completeness line at
the top, followed by the approval label (CSV `#` lines, Markdown and HTML
lines, and an `approval` key in JSON; also the response's `approval` field). A
mapping export is final only when the document's approval holds and its
target model has no open blocking decision; otherwise it reads `draft: …
mapping document not approved at version V`, or `draft: … mapping document
approval lapsed (…)` naming what moved, and names the target model's open
blocking decisions. A single-operator approval is listed as "not an
independent sign-off". The columns are:

- the mapping's ID, version, status, approver, approval date and last
  decision;
- the target's system, table, column, type, nullable and key;
- the source's system, schema, table, column and type;
- the transformation type, rule, logic, join and filter, lookup, and default
  and null handling;
- SCD type, manual or automated, the control rule, and the three
  reconciliation fields;
- masking, and the classification and CDE carried from the source columns'
  dictionary fields;
- drift, and any pending proposals with their scores.

**Responses:** `200` (`{format, filename, content}`), `422` for another format.

### `GET /api/v1/mappings/{document_id}/lineage`

One target column's lineage (VIEWER+), with `entity` and `column` in the query:
its entry, its source columns as they stand now, its drift flags, and every
decision about it with its evidence.

---

## Suggestions

ModelBox's guesses about a model: which columns hold PII (`kind` `pii`), and
which column each table's measures should be aggregated over (`kind`
`agg_time_column`). A suggestion is stored beside the model, never in it, with
`provenance` `heuristic`; its `status` is `pending`, `accepted`, `rejected` or
`superseded`, and never `verified`. Each gives its `rule_name` and
`rule_source` (`builtin` or `client`), its `category` and `category_label`,
the `anchor` the category rests on, the `signals` the rule read, and what
accepting would write (`suggested`). A PII suggestion has no `confidence`; a
time-column candidate has one, a ranking from written rules (see the user
guide), with `signals.rank`, `signals.of` and, for a row-audit name,
`signals.flag` = `likely an audit column`. `stale` says why a suggestion can
no longer be accepted (its column is gone, or no longer temporal), and
`resolved_elsewhere` that its field already holds a value.

Reading is VIEWER. Running the rules and deciding is MEMBER. **A decision needs
a person**: accept and reject take the decider from the signed-in caller, an
API key is refused with `403`, and a body naming a decider or a status is
refused with `422`. Verifying a value that an accepted suggestion wrote is a
separate request, `POST /api/v1/model/{model_id}/attestations/verify`, which
needs an APPROVER.

### `GET /api/v1/model/{model_id}/suggestions`

Every suggestion on the model, with `counts` (`pending`, `accepted`,
`rejected`, `superseded`, and the `statement` "N suggestions pending review")
and the `ruleset_digest` of the rules in force (VIEWER+).

### `POST /api/v1/model/{model_id}/suggestions`

Run the rules (MEMBER+). New guesses are stored `pending`; the model is not
changed. A column already marked PII, and a table with its time column chosen,
get none. A pending suggestion whose field has since been given a value is
marked `superseded`. A rejected suggestion is not made again for the same
column, category and rule. **Responses:** `200`, with `created` and
`superseded_now` beside the list.

### `POST /api/v1/model/{model_id}/suggestions/{suggestion_id}/accept`

Accept a pending suggestion (MEMBER+, a person). Its value is written into the
model as the caller's, through the same path as a canvas save: the model's
version goes up, and a PII value's dictionary field is `pending`, with
provenance `person`. Accepting a time column supersedes the table's other
candidates; accepting a PII type supersedes the column's other PII
suggestions. **Responses:** `200`, `401`, `403` (a VIEWER, or an API key),
`404`, `409` (not pending, stale, or the field already holds a value), `422`
(a body).

### `POST /api/v1/model/{model_id}/suggestions/{suggestion_id}/reject`

Reject a pending suggestion (MEMBER+, a person). **Responses:** as for accept;
the model is not changed.

---

## Decisions

A decision is a modelling question and its answer, kept as a history: every
change is an event, and the decision's current state (`status` `open`,
`proposed`, `decided` or `superseded`) is what its events add up to. Nothing is
edited or deleted; a decision is replaced by superseding it, and cited
evidence is withdrawn by marking it so.

**Who entered it, and who said it.** The person who entered an event is always
the signed-in caller; no request body can name them (`422`). A body may name
who *said* it, in `actor`, as a workspace member (`user_id`) or as a person by
`name`, and must then name the `channel` they used: `workshop`, `email` or
`imported_document`. Omit both to record it as your own. A decision recorded
for someone else has `attestation_status` `recorded` until that person attests
it, and `attested` at once when it is your own.

**Roles.** Reading is VIEWER. Opening, proposing, commenting, deciding, citing
evidence, reassigning, naming the domain owner, linking a change and
superseding a non-blocking decision are MEMBER. Attesting
and rejecting are VIEWER, and only the person recorded as deciding may do
either (`409` for anyone else). Settling a decision is APPROVER: signing it
off, turning `blocking` off, superseding a blocking decision, and removing
elements.

**API keys** may open, propose, comment and cite evidence; each event records
that a key was used, and which. Every other write needs a person signed in
(`403` with a key).

**Separation of duties.** Whoever shaped a decision cannot settle it, whatever
their role, an OWNER included (`403`, naming why, and how many other people
could). For a decided decision that is whoever proposed or recorded the answer
decided, and whoever recorded the decision; for one not yet decided, whoever
opened it or proposed an answer, or recorded either. People are compared by
account, so an API key counts as the person who created it. Each decision
shows `settled_by`: `sign_off` (by someone outside that set), `attestation`
(the person recorded as deciding confirmed it, and did not also shape it),
`single_operator_exception`, or `null`. A decision you entered as your own is
`attested` but not settled until someone else signs it off.

**The single-operator exception.** When nobody else in the workspace is an
active APPROVER, ADMIN or OWNER outside that set, a settling request may ask
for it with `"single_operator_exception": true`. It is refused (`409`, with
the count) while anyone else could settle the decision, or when you need no
exception. When granted, the act and a separation exception are both recorded,
with who was excluded and the workspace's members at the time; it never
becomes an ordinary sign-off, and anyone eligible later may still sign off.

**Not yet available:** adding elements to a decision after it is opened.

### `GET /api/v1/workspaces/{workspace_id}/decisions`

The workspace's decisions, newest first (VIEWER+).

### `GET /api/v1/workspaces/{workspace_id}/decisions/export`

The workspace's decisions as a file (VIEWER+). An API key may export the
workspace it was made for.

- `format`: `markdown` (default) or `json`.
- `scope`: `all` (default), oldest first; or `open`, **the workshop agenda**:
  the same export with only the open decisions, blocking first, then oldest.

A decision is open while it is `open` or `proposed`, and a blocking one stays
open until it is settled, which is the rule the export label uses. A decided
decision that does not block is not open.

Both formats carry, for each decision: the question, whether it is blocking,
the elements it concerns and its domain owner; every proposal; the evidence
cited, each marked withdrawn or not; who decided, who entered it and who signed
it off; every single-operator exception, labelled `not an independent
sign-off`; and every event, in order, with its actor, the person who entered it
and its time in UTC. The file states when it was exported, by which ModelBox
version, and the three limits of separation of duties: people are compared by
account, model sign-off is not subject to separation of duties, and a
single-operator exception exists.

- **JSON** carries text exactly as it was entered. `decisions[].events` holds
  the events with the fields of `GET /api/v1/decisions/{decision_id}`, and each
  event's `payload.seq` is its place in the history. `format_version` is `1`.
- **Markdown** puts entered text on one line and escapes it, so a comment
  cannot look like one of the file's own headings or events.

The file is a copy made at the time it states. It is not signed: the record is
the one in the appliance. Each export writes a `RECORDS_EXPORTED` audit event
(who, the scope, the format, how many decisions, and whether an API key was
used) before the file is sent. **Responses:** `200`, `403`, `404`, `422`, `503`
(the event could not be written, so no file is sent).

### `POST /api/v1/workspaces/{workspace_id}/decisions`

Open a decision (MEMBER+). Body: `question`, and optionally `blocking`,
`elements` (each a `model_id`, optionally narrowed by `entity_name`,
`column_name`, `column_stable_id` or `relationship_ref`), `assignee_user_id`
(a member), `domain_owner`, and `actor` with `channel`. **Responses:** `201`
with the decision and its history, `403`, `409` (a model in another
workspace, or an assignee who is not a member), `422`.

### `GET /api/v1/decisions/{decision_id}`

The decision with every event, in order, and its evidence, each marked
`withdrawn` or not (VIEWER+). `is_open`, here and in the list, says whether the
workshop agenda would list it, by the rule above.

### `GET /api/v1/decisions/{decision_id}/actions`

What the caller may do to the decision now (VIEWER+): `propose`,
`cite_evidence`, `name_domain_owner`, `decide` and `sign_off`, each with
`allowed`, `exception_available` (the act is refused, and a single-operator
exception may be asked for) and `reason`, the words the act itself would be
refused with. It reports and grants nothing: each act's own route checks again.
**Responses:** `200`, `403`, `404`.

### `GET /api/v1/decisions/{decision_id}/export`

One decision as a file (VIEWER+), with the content above. `format`: `markdown`
(default) or `json`. **Responses:** `200`, `403`, `404`, `422`, `503`.

### `POST /api/v1/decisions/{decision_id}/proposals`

Propose an answer (MEMBER+): `hypothesis`, optionally `confidence` (0 to 1),
and `actor` with `channel`. A proposal decides nothing. **Responses:** `200`,
`409` (superseded, or already decided).

### `POST /api/v1/decisions/{decision_id}/comments`

Comment (MEMBER+): `text`, optionally `actor` with `channel`.

### `POST /api/v1/decisions/{decision_id}/evidence`

Cite evidence (MEMBER+): `kind` and either `ref_id` (`mapping_decision`,
`audit_event`, `model_suggestion`, `model_element`) or `ref_text` (`document`,
`note`). A `model_suggestion` or `model_element` also needs `snapshot`, what
was shown, because the row can change after it is cited. **Responses:** `200`,
`404` (a row this workspace does not have), `409`.

### `POST /api/v1/decisions/{decision_id}/decide`

Record a decision (MEMBER+, a person): `accepts`, the id of one of this
decision's `proposed` events, and optionally `actor` with `channel` and
`occurred_on`. **Responses:** `200`, `403` (an API key), `404`, `409` (not
proposed, superseded, or an actor who is not a member), `422`.

### `POST /api/v1/decisions/{decision_id}/attest`

Confirm that a decision recorded for you is what you decided (VIEWER+, a
person, and only the person recorded as deciding). **Responses:** `200`, `403`,
`409`.

### `POST /api/v1/decisions/{decision_id}/reject`

Say that a decision recorded for you is not what you decided, optionally with a
`reason` (VIEWER+, a person, and only the person recorded as deciding). The
decision returns to `proposed`. **Responses:** `200`, `403`, `409`.

### `POST /api/v1/decisions/{decision_id}/supersede`

Replace a non-blocking decision with a new open one (MEMBER+, a person):
`question`, and optionally `elements` (otherwise it governs what the old one
did). The replacement keeps the assignee and domain owner. **Responses:** `201`
with the replacement, `403`, `409` (blocking: use `supersede-blocking`, or
already superseded).

### `POST /api/v1/decisions/{decision_id}/sign-off`

Sign off a decided decision (APPROVER+, a person, outside its excluded set).
Optional body: `single_operator_exception`. A decided answer is signed off
once; a sign-off under the exception may be followed by an ordinary one.
**Responses:** `200`, `403` (an API key, below APPROVER, or you shaped it),
`409` (not decided, already signed off, or an exception refused).

### `POST /api/v1/decisions/{decision_id}/unblock`

Turn `blocking` off (APPROVER+, a person, outside its excluded set). Optional
body: `single_operator_exception`. **Responses:** `200`, `403`, `409` (not
blocking, superseded, or an exception refused).

### `POST /api/v1/decisions/{decision_id}/supersede-blocking`

Replace a blocking decision with a new open one, itself blocking (APPROVER+, a
person, outside its excluded set): `question`, optionally `elements` and
`single_operator_exception`. **Responses:** `201` with the replacement, `403`,
`409` (not blocking: use `supersede`, superseded, or an exception refused).

### `POST /api/v1/decisions/{decision_id}/elements/remove`

Stop governing some of a decision's elements (APPROVER+, a person): `elements`,
each as listed on the decision, and optionally `single_operator_exception`. On
a blocking decision this settles part of it, so the excluded set is refused.
**Responses:** `200`, `403`, `409` (an element it does not govern, superseded,
or an exception refused).

### `POST /api/v1/decisions/{decision_id}/evidence/{evidence_id}/withdraw`

Mark cited evidence withdrawn (MEMBER+, a person). It stays in the record.
**Responses:** `200`, `403`, `404`, `409` (already withdrawn).

### `PUT /api/v1/decisions/{decision_id}/assignee`

Assign the decision to a member, or to nobody with `null` (MEMBER+, a person).
**Responses:** `200`, `403`, `409`.

### `PUT /api/v1/decisions/{decision_id}/domain-owner`

Name the domain that owns the question, in `domain_owner`, or clear it with
`null` (MEMBER+, a person). It is recorded as an event, and changes which group
the decision falls in; it settles nothing. **Responses:** `200`, `403` (an API
key, or below MEMBER), `409` (unchanged, blank, or superseded).

### `POST /api/v1/decisions/{decision_id}/changes`

Record the model version a decided change landed in (MEMBER+, a person):
`model_id` and `version`. **Responses:** `200`, `403`, `409`.

---

## ModelBox Trainer

### `GET /api/v1/trainer/assignments`

List assignments in the caller's workspaces

**Responses:** `200` Successful Response

### `POST /api/v1/trainer/assignments`

Create a data-modeling assignment

**Request body:** `AssignmentCreateRequest`

**Responses:** `201` Successful Response, `422` Validation Error

### `GET /api/v1/trainer/assignments/{assignment_id}`

Fetch an assignment

| Param | In | Type | Required |
|---|---|---|---|
| `assignment_id` | path | string | yes |

**Responses:** `200` Successful Response, `422` Validation Error

### `POST /api/v1/trainer/grade`

Auto-grade a student ERD against expected invariants

**Request body:** `GradeRequest`

**Responses:** `200` Successful Response, `422` Validation Error

### `POST /api/v1/trainer/socratic/step`

Get the tutor's next guiding question

**Request body:** `SocraticStepRequest`

**Responses:** `200` Successful Response, `422` Validation Error, or the
conversation holds rows ("Text for an AI provider" above), `500`, `502` or `503` It
failed, and `detail` says why ("Paradigm Transformation" above)

---

## System

### `GET /health`

Liveness & readiness probe

**Responses:** `200` Successful Response

---

