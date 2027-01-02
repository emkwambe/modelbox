# ModelBox AI — state

*Brought up to date 2027-01-01 on `feat/release-1.15.2`, from `main` at `1a90741`. This file is rewritten at every stop, merge, deploy and
tag; a figure here is the output of a command run for it, not a copy from
another document.*

## Where the code is

| Ref | Commit | Notes |
| :-- | :-- | :-- |
| `main` | `1a90741` | on the install kit (#71), on deactivating an account (#70), on creating an account on the server (#69), on backup and restore as printed (#68), on known limitations in the README (#67), on the records for the released v1.15.1 (#66), on the v1.15.1 release preparation (#65), on the records for the released v1.15.0 (#64), on the v1.15.0 release preparation (#63), on the home page, opening a decision, and imports that keep no rows (#62), one sentence in the README on how ModelBox is developed (#61), on decisions and mapping approval on screen (#60), on the evidence pack, audited exports and the limits on every label (#59), on the decision export and the workshop agenda (#58), on a named setting and a named export gap (#57), on the egress ledger, the file viewer and Snowflake types (#56), on the records for the released v1.14.2 (#55), on the v1.14.2 patch (#54), on the records for the released v1.14.1 (#53), on the v1.14.1 patch (#52), on public documents brought up to date with v1.14.0 (#51), on the records for the released v1.14.0 (#50), on the v1.14.0 release preparation (#49), on claims, a tested rollback to v1.13.0 and the records for v1.14.0 (#48), on one dialect for linting and export (#47), on the polish fixes (#46), the provider each synthesis job used (#45), provider configuration (#44), the background worker (#43), mapping approval (#42), draft and final labels (#41), who may settle a decision (#40), a decision's domain owner (#39), the decision API (#38), the decision record (#37), the v1.13.0 release preparation (#36), what the semantic exports sum, and MetricFlow on imported schemas (#35), on claims, a tested rollback to v1.12.0 and the records for v1.13.0 (#34), on PII and aggregation-time suggestions (#33), on source-to-target mapping with proposals, and the collation gap (#32), on T-SQL `LIKE` character classes kept in PostgreSQL (#31), on the dbt export on imported schemas and seed data under every constraint (#30), on computed columns as PostgreSQL generated columns (#29), on type, identity and sequence mappings to PostgreSQL (#28), on STATE.md and OUTSTANDING_ISSUES.md for the released v1.12.0 (#27), on the v1.12.0 release preparation (#26), on claims, a tested rollback to v1.11.1 and the records for v1.12.0 (#25), the engagement journey, the Verify control and the drift panel (#24), two silent-loss fixes and workspace members (#23), the drift report (#22), dictionary fields, a classification scale and per-field verification (#21), exported DDL applied to PostgreSQL and the data dictionary rebuilt (#20), keys, constraints and the saved-model journey (#19), SQL Server import and original type text (#18), the offline DDL import for Oracle, PostgreSQL and Snowflake (#17), the PostgreSQL and Snowflake fixtures (#16), the Oracle and SQL Server fixtures (#15) and records and CI hygiene (#14) |
| `v1.15.1` | `826803c` | the latest release; tagged 2026-12-30 11:52 -05:00; published by the gated release workflow (run 52796181192: gate, backend and frontend images all green); verified on the published images (run 52797028837, below) |
| `v1.15.0` | `633d175` | tagged 2026-12-29 10:28 -05:00, published by run 52552584840; superseded by v1.15.1, tag and images kept |
| `v1.14.2` | `0f63b55` | tagged 2026-12-26 22:23 -05:00, published by run 52050225201; superseded by v1.15.0, tag and images kept |
| `v1.14.1` | `37b33a3` | tagged 2026-12-26 15:59 -05:00, published by run 52007849043; superseded by v1.14.2, tag and images kept |
| `v1.14.0` | `c682bde` | tagged 2026-12-26 09:23 -05:00, published by run 51960685182; superseded by v1.14.1, tag and images kept |
| `v1.13.0` | `038e882` | published by run 36783660978; superseded by v1.14.0, tag and images kept |
| `v1.12.0` | `d38d6ec` | tagged 2026-09-29 22:28 -04:00, published by run 36659993511; superseded by v1.13.0, tag and images kept |
| `v1.11.1` | `e8d9ac1` | tagged 2026-09-29 (UTC), published by run 36516574170; superseded by v1.12.0, tag and images kept |
| `v1.11.0` | `d5822f1` | tagged 2026-09-29 (UTC), published by run 36511971512; superseded by v1.11.1, tag and images kept |
| `feat/release-1.15.2` | this branch | the v1.15.2 release preparation (below) |
| `feat/install-kit`, `feat/deactivate-user`, `feat/create-user`, `fix/backup-restore-as-printed`, `docs/known-limitations` | kept | #71, #70, #69, #68 and #67, merged |
| `records/v1.15.1` | kept | the records for the released v1.15.1 (#66, merged) |
| `release/v1.15.1` | `7683040` | the v1.15.1 release preparation (#65, merged) |
| `records/v1.15.0` | `4a58c4c` | the records for the released v1.15.0 (#64, merged) |
| `release/v1.15.0` | `99b1305` | the v1.15.0 release preparation (#63, merged) |
| `feat/sprint-11-step-4b` | `2ab0254` | the home page, the page that opens a decision, and plain answers when AI fails (#62, merged) |
| `records/readme-development` | `4200295` | one sentence in the README on how ModelBox is developed (#61, merged) |
| `feat/sprint-11-step-4a`, `feat/sprint-11-step-3`, `feat/sprint-11-step-2`, `fix/sprint-11-step-1b`, `fix/sprint-11-step-1`, `records/v1.14.2`, `fix/v1.14.2`, `records/v1.14.1`, `fix/v1.14.1`, `records/sales-readiness`, `release/v1.14.0-records`, `release/v1.14.0`, `release/v1.14.0-claims`, `sprint-10a/step-2-decision-ledger`, `sprint-10a/step-3-decision-api`, `sprint-10a/step-3b-domain-owner`, `sprint-10a/step-4-separation`, `sprint-10a/step-5-draft-labels`, `sprint-10a/step-6-mapping-approval`, `fix/worker-path`, `fix/provider-config`, `fix/job-provider`, `fix/polish`, `fix/export-dialect`, `scratch/rename-interactions`, `release/v1.13.0`, `sprint-9/step-5a1-money-measures`, `sprint-9/step-5a-claims-and-records`, `sprint-9/step-4-suggestions`, `sprint-9/step-3-mapping`, `sprint-9/step-2c-like-patterns`, `sprint-9/step-2b-dbt-export`, `sprint-9/step-1b-computed-columns`, `sprint-9/step-1a-type-mappings`, `sprint-9/step-0-state`, `release/v1.12.0`, `sprint-8/step-8a-claims-and-records`, `sprint-8/step-7-engagement-journey`, `sprint-8/step-6-members-and-fixes`, `sprint-8/step-5-drift-report`, `sprint-8/step-4b-dictionary-verification`, `sprint-8/step-4a-dictionary-export`, `sprint-8/step-3-journey`, `sprint-8/step-2b-sqlserver`, `sprint-8/step-2a-import-core`, `sprint-8/step-1-5-pg-snowflake-fixtures`, `sprint-8/step-1-export-fixtures`, `sprint-8/engagement-toolkit`, `sprint-7/secure-by-default`, `sprint-7/records`, `release/v1.11.0`, `fix/v1.11.1`, `sprint-7/close` | kept | the records cite their commits and runs |

## In progress on this branch: the v1.15.2 release preparation

- **Going back to v1.15.1** is followed by the guide's own printed lines. Two deactivated
  people stay out (PL-046).
- **The operator guide** states what the server needs, the hosts to allow and how to turn
  on AI (PL-050). The Install Kit job limits all containers together to the stated
  processors and memory, and measures what they use.
- **Requirement text** is said to be stored unencrypted, and is read back from a backup.
- **The Trainer** is in the side navigation again.
- **Two migrations** since v1.15.1, 0038 and 0039, which admit audit actions. The rollback
  test returns to v1.15.1. The restore test was run at 0039.
- **Release checklist** checked for v1.15.2: no default model is deprecated.
- Not tagged. The latest release is v1.15.1.

## Delivery without source code (on `main`, #68 to #71)

- **#68:** the printed backup and restore commands replaced by two tested scripts (PL-043).
- **#69:** `create-user` (PL-044). **#70:** `deactivate-user`, `reactivate-user`,
  `list-accounts-to-review` (PL-046), and the API key named in a member change (PL-045).
- **#71:** the install kit, HTTPS, diagnostics and removal (PL-047 to PL-049).

## Records for the released v1.15.1 (on `main`, #66)

- **This file and OUTSTANDING_ISSUES.md** name v1.15.1 as the latest release.
- **The release notes and the evidence index** give the published images' digests.
- No change to the application.

## The v1.15.1 release preparation (on `main`, #65)

- **A forgotten password can be replaced on the server**, with `python -m app.cli
  reset-password` (`test_password_reset.py`, PL-042). It ends the account's open
  sessions, keeps its API keys unless `--revoke-api-keys` is given, and commits a
  `PASSWORD_RESET` audit event with the change. No route does it.
- **Create account** shows the server's message when sign-up is closed
  (`AuthModal.test.tsx`, `create-account.spec.ts`).
- **One rule for a new password**, 12 to 64 characters and at most 72 bytes, at sign-up,
  `create-owner` and `reset-password`. Existing passwords keep working.
- **The development account's published password** signs in in development only
  (`test_dev_seed.py`).
- **One migration** since v1.15.0, 0037: `users.session_version`, and the audit action.
  The rollback test returns to v1.15.0. The restore test was run at 0037.
- **Release checklist** checked for v1.15.1: no default model is deprecated.

## Records for the released v1.15.0 (on `main`, #64)

- **PL-041 names comments** among what the check on text for a provider does not
  check for data, with two more cases in `test_row_guard.py`. The check itself is
  as released.
- **The release notes and the evidence index** give the published images' digests.
  The index says of an import what PL-041 says.
- **This file and OUTSTANDING_ISSUES.md** name v1.15.0 as the latest release.
- No change to the application.

## The v1.15.0 release preparation (on `main`, #63)

- **Text for an AI provider is checked for rows** before it is stored or sent, on the
  four routes that take a person's text (`row_guard.py`, `test_row_guard.py`). A
  refusal is a `422` and a `PROMPT_REFUSED` audit event. It recognises SQL and
  nothing else (PL-041).
- **A model with no tables** is a `409` when it is compared or exported
  (`test_model_without_tables.py`).
- **Two migrations** since v1.14.2, 0035 and 0036, which each admit an audit action.
  The rollback test returns to v1.14.2.
- **The evidence pack** can run on published images named by digest, and records the
  images it ran on. The demonstration path can be recorded on the same appliance.
- **Release checklist** checked for v1.15.0: no default model is deprecated.

## The home page, opening a decision, and plain failures (on `main`, #62)

- **Navigation** on every page (`SideNavigation.tsx`): every page in groups, the
  version, the workspace and role in full, the account; a menu on a phone.
- **Home page** (`/`): every count, label, state and reason is a field of
  `GET /workspaces/{id}/overview` (`workspace_overview.py`). Import is the first
  action; drafting with AI moved to `/synthesize`.
- **An import keeps none of a file's rows** in its report, the database or the log
  (PL-041, `test_import_keeps_no_rows.py`), and no connector, prompt about a model or
  export holds one (`test_rows_stay_out.py`).
- **The canvas from a cold start** at 375 px shows every table
  (`e2e/tests/phone-canvas.spec.ts`).
- **New pages:** `/decisions/new` opens a decision; `/mappings` lists a workspace's
  mappings; `/drift` compares a model with a deployed schema; `/settings/audit`
  shows an ADMIN the workspace's audit trail and exports it.
- **What a page offers is what the route enforces.** `GET /workspaces/{id}/actions`
  answers from the routes' own checks, and `test_workspace_actions.py` drives each
  act at every role, with negative controls.
- **AI provider:** "Configured, not tested" until someone runs the test, which is
  one recorded request (`POST /workspaces/{id}/provider-test`).
- **Plain failures.** A paradigm transform, a tutor turn and a synthesis made in the
  request answer in a job's words, with a log reference (`ai_failures.py`).
- **One lock per act.** Every act on a decision takes the decision's lock before it
  reads (`test_decision_lock.py`).
- **A comparison of two models is audited** before it is sent, or refused.
- **Canvas:** the findings are in a bar under the drawing, and a measure's type is
  shown beside its aggregation.
- **The engagement journey** opens its questions on the new page, and photographs
  each new page at full width and at 375 px.
- What is still done only through the API is listed in PL-031.
- No migration. First released in v1.15.0.

## Decisions and mapping approval on screen (on `main`, #60)

- **Decisions pages** (`/decisions`, `/decisions/<id>`). A list filtered by open,
  blocking and settled, and a page with every event, where people propose, cite
  evidence, name the domain owner, decide and sign off, and export the decision.
  The list exports them all, and the workshop agenda.
- **Mapping approval**, in the mapping panel and on `/mappings/<id>`: approve, or
  under the recorded exception, shown as "not an independent sign-off". A lapsed
  approval says which column changed, how, when and by whom, with a link
  (`app/services/mapping_lapse.py`).
- **The server decides.** Two GET routes at VIEWER say what the caller may do
  now, from the checks the acts themselves use; each act checks again.
  `test_screen_actions.py` drives each act at every role, with negative controls.
- **Separation of duties** is shown with its three limits wherever it appears:
  people are compared by account, model sign-off is not subject to separation of
  duties, and a single-operator exception exists.
- **The engagement journey** covers both screens in a browser with two people,
  checks contrast, labels, focus and a width of 375 px, and keeps its screenshots
  with the run.
- No migration. First released in v1.15.0.

## The evidence pack (on `main`, #59)

- **Export labels.** Every label, draft or final, of a model or a mapping, ends
  with one line stating the three limits of separation of duties: people are
  compared by account, model sign-off is not subject to separation of duties,
  and a single-operator exception exists.
- **Exports are audited, under one rule.** Every export, of a model, a contract,
  a semantic layer, a dictionary, seeds, a mapping, decisions or an audit trail,
  and every drift report, writes its event before the file is sent, and is refused with a plain message
  if it cannot (`ExportRecorder` in `dependencies.py`; `test_export_audit.py`
  drives every route in every format). Decision and audit trail exports are
  `RECORDS_EXPORTED`, which migration 0035 admits. Rolling back keeps the event,
  and its negative control removes it.
- **Evidence pack** (`evidence/`). `run_evidence.sh` runs a merger scenario on
  two invented schemas, on a fresh appliance with AI off, and writes a folder
  for each of seven steps and `EVIDENCE_INDEX.md`. `test_evidence_pack.py` runs
  the same scenario in process, with a wrong answer for each step as negative
  controls. Claim: PL-040.
- **CI** has a thirteenth job, Evidence Pack. It keeps the artifacts with the
  run. Branch protection requires it, as it does the other twelve.
- First released in v1.15.0.

## The decision export and the workshop agenda (on `main`, #58)

- **Export.** One decision, or every decision in a workspace, as Markdown or
  JSON, through two GET routes at VIEWER (`app/services/decision_export.py`). It
  carries the question, elements, proposals, evidence, domain owner, decider,
  sign-off, exceptions and every event in order, with the export time and the
  ModelBox version.
- **Agenda.** The same export with `scope=open`: open decisions only, blocking
  first, then oldest.
- **Tests:** `test_decision_export.py`, against a fixed history of every kind of
  event, on SQLite and on PostgreSQL, with negative controls. Claim: PL-039.
- No migration. First released in v1.15.0.

## A named setting and a named export gap (on `main`, #57)

- **`DISABLE_AIOHTTP_TRANSPORT`.** With it set, nothing is sent to a provider. A
  synthesis job, a paradigm transform, a tutor turn, `/health` and the start-up
  log each name the variable (`test_provider_transport_setting.py`, with a
  negative control).
- **Snowflake structured types.** A type that the DDL export writes without the
  types inside it is a named export gap in the file, and a lint warning on a
  Snowflake model. PostgreSQL array export is unchanged.
- **The CHANGELOG and the README** say that a provider's redirect is not followed.
- No migration. First released in v1.15.0.

## The egress ledger, the file viewer and Snowflake types (on `main`, #56)

- **One attempt per request.** A request sent again after a temporary failure is
  a new attempt in the egress ledger, written before it is sent. The transport
  under the provider clients sends one request per attempt and follows no
  redirect (`app/services/provider_transport.py`). `test_ledger_counts_requests.py`
  counts what arrives at a local server, for the six provider types.
- **The file viewer's editor is in the frontend image.** Every end-to-end test
  records the browser's requests and fails on one to another host (`e2e/tests/network.ts`),
  with two negative controls.
- **Snowflake types.** Each documented type the exporter writes is linted and
  read back, in DDL, dbt and migration scripts
  (`test_snowflake_type_round_trip.py`). Timestamps are written `TIMESTAMP_NTZ`,
  `TIMESTAMP_LTZ` and `TIMESTAMP_TZ`. Three structured types lose their element
  types in the DDL export, held as strict expected failures.
- **Claims.** PL-008 and PL-009 say "every request" again, PL-010 covers the
  browser, the old limits are struck, and the claims guard no longer bars that
  wording.
- No migration. First released in v1.15.0.

## Records for the released v1.14.2 (on `main`, #55)

- **This file and OUTSTANDING_ISSUES.md** name v1.14.2 as the latest release.
- **A flaky test is fixed.** `test_worker_jobs.py` looks for a status code in a
  message that ends with a job ID. The ID was random and could contain the code:
  about 5% of suite runs since v1.14.1, which looks for six codes, and fewer in
  v1.14.0, which looks for two. The test now uses a set ID, with a negative
  control for each case. No product code changes.

## The v1.14.2 patch (on `main`, #54)

- **OpenAI's default model** is `gpt-6-luna`: `gpt-4o` shuts down on 2027-01-14.
  A provider's router entry can now name the request field for its output limit
  (`output_limit_field`) and set `reasoning_effort`, and OpenAI's declares both.
  `test_openai_request_shape.py` reads the request where it arrives. Seven
  real syntheses completed with the model; what it leaves out is in PL-036 and the
  notes. No other task has been tried with it.
- **DeepSeek and Moonshot** are no longer in the shipped router, because the
  models it named are no longer offered. README "Adding a provider" adds one back,
  and a test runs its example.
- **Release checklist** checked for v1.14.2: no default is deprecated.
- **Rollback to v1.14.1.** No migration is added.

## Records for the released v1.14.1 (on `main`, #53)

- **This file and OUTSTANDING_ISSUES.md** name v1.14.1 as the latest release.
- **`VALUE_NARRATIVE.md` and `proof-it-loads.html`** say what the Proof Log says
  now: roles, member management and the audit export are there (PL-016, PL-024,
  PL-017), single sign-on is not, and LookML is Preview because no offline
  parser exists to check it (PL-011).

## The v1.14.1 patch (on `main`, #52)

- **Default model.** The Anthropic default is `claude-sonnet-5`: v1.14.0's was
  retired by its provider on 2026-11-30. Start-up and `/health` name the model
  each task asks for.
- **Refusals.** A 400, 401, 403, 404 or 413 is read by the provider's own HTTP
  status, has its own plain message, and is one request. A 429, a 5xx, a timeout
  or a lost connection is sent again, up to three times, under one ledger row
  (`test_provider_refusals.py`, requests counted at a local HTTP server).
- **Limits.** One request may take 180 seconds, and each provider's
  `max_output_tokens` is sent.
- **Claims.** PL-008, PL-009, PL-035 and PL-036 are narrowed, and the claims guard
  bars wording that reads the egress ledger as a count of requests.
- **Release checklist** (`docs/RELEASE_CHECKLIST.md`): every default model with
  the date it was checked. DeepSeek's and Moonshot's defaults are no longer
  offered, and `gpt-4o` shuts down on 2027-01-14; none of the three is changed
  in v1.14.1.
- **Rollback to v1.14.0.** No migration is added, so the check runs v1.14.0's
  published images on this release's database, with nothing given up.

## Records for the released v1.14.0 and public documents (on `main`, #50, #51)

STATE.md and OUTSTANDING_ISSUES.md name v1.14.0 as the latest release, and
OUTSTANDING_ISSUES.md states which rollback checks have a negative control. The
README, the Security FAQ, the availability page and the Proof Log were brought
up to date with it.

## The v1.14.0 release preparation (on `main`, #49)

- **Version stamps** read 1.14.0, `docs/RELEASE_NOTES_v1.14.0.md` is final, and
  the CHANGELOG's v1.14.0 entry is dated 2026-12-26.
- **A negative control for the rollback check**
  (`tests/blackbox/test_rollback_control.py`), in the Black-box Acceptance job:
  the same check, given a downgrade that also drops a kept table, then one that
  changes a kept table's rows, must fail and name the table. The checks made
  after v1.13.0's images start have no negative control.

## Claims, rollback and records for v1.14.0 (on `main`, #48)

- **Proof Log:** PL-031 to PL-038, one per claim of the release. Every cited
  test was read as PASSED in CI run 51901662461 on `main` at `1eea5e9`.
- **Claims guard:** `test_claims_guard.py` reads every text file in the
  repository, with rules on what may be said of AI keys and of who may settle a
  decision.
- **Rollback to v1.13.0**, in the Black-box Acceptance job
  (`tests/blackbox/test_rollback.py`): the database is given what 0032 to 0034
  add, downgraded to `0031_suggestions`, and run by v1.13.0's published images.
- **Records:** a draft of the v1.14.0 notes, the CHANGELOG, the register's D8
  and G10 rows, and OUTSTANDING_ISSUES.

## Decisions, approvals and export labels (Sprint 10a, on `main`, #37 to #42)

- **Decisions.** A question about a model, its proposals, evidence and outcome,
  through the API. Its events are append-only (migrations 0032 and 0033).
- **Who may settle one.** Whoever shaped a blocking decision cannot decide,
  sign off, overturn or withdraw it, whatever their role. A workspace with
  nobody else able to can use a recorded single-operator exception. People are
  compared by account, and model sign-off is not subject to separation of
  duties.
- **Export labels.** Every export says draft or final, and why.
- **Mapping approval.** A mapping document is approved by an approver who did
  not shape it, or under the same recorded exception. The approval lapses when the mapping or either model's schema
  changes.

In v1.14.2, decisions and mapping approval are used through the API.

## The fix sprint (on `main`, #43 to #47)

- **Worker (#43).** The background worker runs job after job on the real
  database, and a failed job is reported as failed, in plain language.
- **Providers (#44).** A task falls through only to regions on
  `MODELBOX_FALLTHROUGH_REGIONS` (`us,eu` by default). Settings are checked at
  start-up, and `/health` lists the tasks that can run.
- **Job provider (#45).** Each synthesis job names the provider whose output it
  kept and the others it contacted (migration 0034).
- **Polish (#46).** Defaults for a job's paradigm and dialect, pickers that
  show their choice, and a piped password read without its byte-order mark.
- **Dialect (#47).** The linter and every exporter read a model in one dialect,
  its own. A type PostgreSQL or DuckDB does not have is a lint finding.

## What the semantic exports sum, and MetricFlow on imported schemas (on `main`, #35)

- **Money is numeric.** The MetricFlow, Cube and LookML exporters read the
  shared type family (`app.schemas.data_model.type_family`), so SQL Server
  `money` and `smallmoney` and PostgreSQL `money` are summed as measures.
- **Codes are not summed.** Keys, foreign keys and integer codes (permissible
  values, a CHECK allowing few values, a code-like name) are dimensions, each
  listed in `EXPORT_NOTES.md`. LookML's defect M3 is fixed with it, so the four
  preview xfails it carried are gone (18 remain, all preview grammar cases).
- **MetricFlow on imported schemas.** With a time column chosen, dbt refused
  an imported schema's semantic model (on `main` too). Names are now lower
  snake case, a colliding name takes its table's name, a second foreign key to
  one table is named after its column and listed as an export gap, and
  measure names are unique; each `expr` keeps the column's own name, and the
  notes list every change. `dbt parse` accepts each certified import with its
  time columns confirmed, in the Artifact Fidelity Harness job, with a negative
  control.

AdventureWorks' SalesOrderHeader, with OrderDate confirmed: `SubTotal`,
`TaxAmt` and `Freight` are sum measures in MetricFlow and Cube; `Status` and
`RevisionNumber` are dimensions and in the notes (`test_semantic_measures.py`).

## Claims, rollback and records for v1.13.0 (on `main`, #34)

- **Proof Log:** PL-026 (types, identities and sequences to PostgreSQL),
  PL-027 (computed columns), PL-028 (`LIKE` character classes), PL-029
  (source-to-target mapping) and PL-030 (suggestions); PL-007 and PL-014 cite
  `main`'s run for their imported-schema evidence. Every cited test was read as
  PASSED in CI run 36760239384 on `main` at `56667b4`.
- **Rollback to v1.12.0**, tested by the Black-box Acceptance job
  (`tests/blackbox/test_rollback.py`): the database is given what 0028–0031
  add, downgraded to `0027_member_audit_actions`, and run by v1.12.0's
  published images, which serve `/health` and read the models. What is lost
  and kept is asserted by SQL and stated in the notes.
- **Records:** the v1.13.0 release notes, the CHANGELOG, the register's G8 row, and OUTSTANDING_ISSUES.

## PII and aggregation-time suggestions (on `main`, #33)

ModelBox suggests which columns hold PII, and which column each table's
measures should be aggregated over. A suggestion is a guess, stored beside the
model and never in it: provenance `heuristic`, status pending, accepted,
rejected or superseded, never verified. No export shows one, and running the
rules changes nothing in the model.

- **PII:** 42 named rules over 20 categories, each reading one signal (a
  column-name pattern, a source comment, or a CHECK) for the type families its
  category holds; a phrase followed by a qualifier (`CreditCardID`) is not the
  thing itself. Categories are anchored on NIST SP 800-122 §2.2 and GLBA NPI,
  15 U.S.C. § 6809(4)(A). No score, and no accuracy figure anywhere (a claims
  guard pattern bars one). `PIIType` gains 13 types. Clients add rules in a
  YAML file named by `PII_RULES_PATH`; one that does not validate stops the
  backend at start-up.
- **Time column** (owner, H3): every temporal column of a table with none
  chosen is a candidate, ranked by a confidence from written rules, with a
  row-audit name flagged "likely an audit column" at 0.1. AdventureWorks'
  SalesOrderHeader offers OrderDate, DueDate, ShipDate and ModifiedDate, with
  ModifiedDate flagged.
- **Deciding:** MEMBER, a person, never an API key. Accepting writes the value
  through the canvas save path, so a PII value is pending with provenance
  `person`, and only an APPROVER's verify request can verify it. A canvas
  panel runs the rules and decides.

**Migration 0031** (additive, owner-approved) adds `model_suggestions` and the
`SUGGESTION_DECIDED` audit action. A downgrade loses every suggestion, and
clears the PII types the earlier release cannot read (`is_pii` kept, a
verified field back to pending, each listed). Tests: `test_suggestion_rules`,
`test_suggestions_api` (real credentials; SalesOrderHeader declares MetricFlow
measures only after a person confirms OrderDate), and `test_0031_…` in
`test_migration_0015_to_head_populated`. A strict `xfail` records a defect
found on the way: the semantic exporters do not read `MONEY` as numeric.

## Source-to-target mapping, with proposals (on `main`, #32)

A mapping document maps a source model's columns to a target model's. Every
target column is one of:

- **mapped**, one-to-one or many-to-one, with the transformation stated;
- **explicitly unmapped**: a constant, derived, or not yet mapped;
- **pending**: only proposals, no decision;
- **silent**: nothing;
- **in drift**: its source or target column is gone. The entry is flagged and
  kept, never dropped.

The document states "N of M target columns mapped, K explicitly unmapped, S
silent", with accepted and pending counted separately. It is complete only
when nothing is pending, silent or in drift.

**Proposals.** ModelBox proposes candidates with a name-similarity score, a
type-compatibility score and a confidence. A proposal counts as nothing until
a person accepts, edits or rejects it. Every decision records who made it,
when, and the evidence shown, in an append-only record. API keys cannot
decide. There is a canvas panel with an editor, exports (CSV, Markdown, HTML,
JSON) and a lineage view per target column.

**Migration 0030** (additive, owner-approved) adds four mapping tables and
the `mapping_decisions` ledger. Columns are referenced by name and stable id,
not by foreign key, so drift is computed on read. A downgrade loses every
mapping and keeps the decisions record, which a re-upgrade adopts. Tests:

- `test_mapping` and `test_mapping_api`, where the Oracle HR import is mapped
  to a target derived from it with every column accounted for, plus the four
  negative controls;
- `test_ledger_roles_postgres`;
- `test_0030_…` in `test_migration_0015_to_head_populated`.

The first commit of #32 names a `collation` export gap for a SQL
Server model exported to PostgreSQL, on each table with text keys, a UNIQUE on
text or a pattern CHECK (16 of AdventureWorks' 71 tables).

## T-SQL LIKE character classes (on `main`, #31)

A SQL Server CHECK whose `LIKE` pattern has a character class (`[A-Za-z]`,
`[0-9]`, ranges and sets, with `%` and `_`) is written for PostgreSQL as
`SIMILAR TO`, which reads the brackets the same way. PostgreSQL's `LIKE`
reads them as literal text, so the CHECK copied verbatim was stricter than
the source's. A pattern outside that subset is a named export gap quoting
it, and other targets name such a CHECK as a gap. The seed generator draws
from the `LIKE` branch again.

On PostgreSQL 16.15, in the Artifact Fidelity Harness job
(`test_dbt_on_postgres`), AdventureWorks' `CK_ProductInventory_Shelf`
accepts one letter and `'N/A'` and refuses two letters. The seed's one-letter
shelves load, and the same CHECK without the translation refuses `'B'` (the
negative control). On `73c5680`, run 36715872452: 32 passed, 1 skipped.

## dbt on imported schemas, and seed data (on `main`, #30)

A dbt project exported from an imported schema did not build on
PostgreSQL. Its staging models cast to the source's own types (Oracle's
`NUMBER(4,0)`) and left mixed-case names unquoted. The execution evidence
behind the dbt claims covered only the reference models, in DuckDB. Now, with
a dialect, each staging model casts to the type the DDL export writes for it,
and every name that is not lower snake case is quoted in the SQL and in
`schema.yml`. The export panel shows the dialect picker for dbt.

The seed generator's rows satisfy every primary key, UNIQUE, foreign key and
CHECK constraint the model declares. Each column is generated for its target
type, and computed columns are not written. A row no values can satisfy is
left out and counted in the response's `rows_skipped`.

`test_dbt_on_postgres` runs in the Artifact Fidelity Harness job against the
appliance's PostgreSQL 16.15, for Oracle HR, Oracle CO, Pagila and
AdventureWorks. The product's seed rows load with none refused and every
table full. `dbt build` passes, and a duplicate grain key and an orphan
foreign key each fail the test that guards them. There are three controls: a
duplicate refused by the database, the seed unquoted refused, and the project
cast to the source's types failing to build. On `a3dad48`, run 36711138855:
29 passed, 1 skipped (Pagila's unquoted control: every name there is lower
case). PL-007 and PL-014 state the new evidence and its limit.

## Computed columns as generated columns (on `main`, #29)

A SQL Server computed column is exported to PostgreSQL as
`GENERATED ALWAYS AS (...) STORED` where every part of its expression is on
the export's allowlist: column references, numeric and string literals,
arithmetic, `ISNULL` written as `COALESCE`, and `CONVERT` written as `CAST`. A
`+` with a string on either side is written `||`. Any other call is a named
export gap quoting the expression as the file declared it. Each generated
column is labelled "virtual in source, stored in target", or "stored in
source" for a `PERSISTED` one, with its type and how it was chosen.
AdventureWorks exports 7 generated columns and names 3 gaps, both counts
derived in the tests from the file's own text. Migration 0029 (additive,
nullable) stores each expression and its `PERSISTED` flag. The Backend
Pytest (Postgres) job applies the export and checks the computed values
against values computed from the same inputs
(`test_generated_columns_on_postgres`).

Also in #29: comments and docs that cited documents kept outside this
repository now state their reasons themselves.

## Type, identity and sequence mappings (on `main`, #28)

What changes in a PostgreSQL export of a SQL Server or Oracle model:
- **Plain mappings.** SQL Server `money`, `smallmoney` and `bit` are written
  as `NUMERIC(19, 4)`, `NUMERIC(10, 4)` and `BOOLEAN`. A `bit` column's 0
  and 1 in defaults and CHECK constraints are written `FALSE` and `TRUE`.
  These are exact, so none is a gap.
- **Extension options.** `hierarchyid` is written as `LTREE`, and
  `geography` as PostGIS `GEOGRAPHY`, only when the export says the target
  has the extension (`target_has_ltree`, `target_has_postgis`, off by
  default, in the API and the export panel). The file then starts with
  `CREATE EXTENSION IF NOT EXISTS`; otherwise the column is a named gap.
- **Identity columns** keep their seed and increment:
  - on an integer type, as `GENERATED BY DEFAULT AS IDENTITY`;
  - on Oracle's `NUMBER(*,0)`, which PostgreSQL cannot make an identity
    column, as a sequence default with the same start and increment, named
    as a gap.

  A column an Oracle trigger fills from a sequence is a named gap.
- **Sequences.** A PostgreSQL model's sequences are created, and its
  `nextval` defaults kept.

The importer keeps what it dropped before: identity seeds and increments,
`CREATE SEQUENCE` with its options, and which Oracle trigger fills a column
from which sequence. Migration 0028 (additive, nullable) stores them in
`entity_columns.identity` and `data_models.sequences`.

The Backend Pytest (Postgres) job applies each mapping case to the
appliance's PostgreSQL 16.15, and the geography case to a PostGIS image
pinned by digest. It reads the result back from the catalog
(`test_type_mappings_on_postgres`). On `3907f36`, run 36678387171, every
one of those tests passed in that job, as did 0028's upgrade and downgrade
tests. Negative controls remove each mapping,
and simulate an importer that loses identity columns or sequences
(`test_type_mappings`).

## Offline DDL import (v1.12.0)

An exported DDL file (Oracle, PostgreSQL, or Snowflake as documentation-derived)
is uploaded at `/import` and becomes a model, with nothing connected to. Every
import is reconciled against counts taken from the file by a counter that shares
no code with the parser; the model is saved `reconciled` or `unreconciled`
(migration 0023) with its report, served as Markdown or JSON. A statement the
parser returns as an opaque `Command` is a named failure. Partitions are
metadata of their parent. The genuine Pagila, Oracle HR and Oracle CO fixtures
import with zero gaps against their catalog manifests (Pagila as 15 tables and
55 partitions); the Snowflake fixture fails by name on its HYBRID TABLE and is
saved unreconciled.

## Claims, rollback and records (v1.12.0)

The Proof Log gains PL-018 to PL-025, one per claim of the release (DDL import
per dialect, reconciliation, DDL applied to PostgreSQL, what "verified" means,
the drift report, the migration diff's data-loss labelling, member management,
the engagement journey), each citing tests read as passed on `main` at
`4ea57f7` (run 36644605175); PL-016's "no API or UI to manage members" is
struck. A claims-guard test keeps barred wording off every public surface.
For v1.12.0, the Black-box Acceptance job downgraded the database to v1.11.1's
migration head and ran v1.11.1's published images on it (`test_rollback.py`);
what that downgrade loses is stated in `docs/RELEASE_NOTES_v1.12.0.md`.

## The engagement journey (v1.12.0)

The canvas gains two panels. **Dictionary** lists every field holding a value
with its status and the verified count; an APPROVER, ADMIN or OWNER verifies
one field or a selection and sees each of the three conditions as the server
found it, and why a field stayed pending; a MEMBER or VIEWER sees no control.
**Drift report** uploads a deployed schema's DDL and lists each drift with its
class, rule and verified-field flag, an unreconciled import warned about first.
Two defects the journey found are fixed: an imported model stored no
positions and opened with every table stacked at one point (it is now laid
out on open, an unsaved change that Save keeps), and the column editor grew
past the top of the canvas once it held the dictionary fields, leaving its
close button out of reach (both editors now scroll within the canvas).

`e2e/` is a Playwright spec, run in CI by the Engagement Journey job
against the appliance in configuration B: import the genuine Oracle HR export
(zero gaps), edit a column's business name and a table's owner and see them
survive a reload, verify a field and see the counts change, edit it back to
pending, compare the drifted HR export against its expected manifest, and
export PostgreSQL DDL (no gaps header for HR; AdventureWorks names its
computed-column gaps). The same spec imports the documentation-derived
Snowflake fixture and asserts the unreconciled warning comes first and that
its fields cannot be verified. The black-box suite adds B10 (HR and
AdventureWorks import over HTTP with zero gaps) and C4 (HR imports air-gapped).

## Two silent-loss fixes, and workspace members (v1.12.0)

The migration diff pairs columns by internal id only between versions of the
same model, and by name between separately saved models; an uncertain rename
is a removal plus an addition, and every statement that drops data says so in
the DDL and in the diff panel. The MetricFlow export states a composite
primary key as a `primary_entity`, keeps its members' one-column foreign keys
as joins, and names every key it cannot state as an export gap (composite
foreign keys, composite primary keys, a key that is also a foreign key).

Workspace OWNERs and ADMINs add existing users, change roles and remove
members (API and `/settings/members`): no role above your own, an ADMIN
cannot make an OWNER, the last OWNER stays, and a removed member's keys stop
at once. MEMBER_ROLE_CHANGED and MEMBER_REMOVED are back in the audit
vocabulary (migration 0027). The black-box suite adds its VIEWER through the
API.

## The drift report (v1.12.0)

A drift report compares a saved model (the documented design) with a fresh,
unsaved import of a DDL export of the deployed schema, through the schema-diff
engine's one comparison core, pairing columns by name: a rename is a removal
and an addition, with a "possible rename" hint only where type and position
match. Each drift is classified by nineteen written rules (D1-D19) listed in
the user guide; the header names both sources, the model's version, the
import's time and both reconciliation statuses; a drift on a verified
dictionary field is flagged. Markdown, HTML and JSON from
`POST /model/{id}/drift`. The DDL Fixtures workflow applies committed ALTER
scripts to the real Oracle, SQL Server and PostgreSQL databases and exports
them again (`backend/tests/fixtures/ddl_drift/`); the report finds exactly the
drifts each script's hand-written manifest expects. The first drifted Oracle
export found an importer gap (a key declared inside CREATE TABLE), now fixed.

## Dictionary fields and per-field verification (v1.12.0)

Migration 0026 adds, additively, the dictionary fields a person supplies
(on columns: business name, permissible values, unit, critical data element,
authoritative source, a classification level; on tables: business name,
business owner, IT steward, authoritative source), a classification scale
per workspace (Public, Internal, Confidential, Restricted by default,
editable by its admins; a level in use cannot be deleted), and
`field_attestations`, each field's status and provenance. Existing PII values
are mapped across as "recorded". A field is verified only when an APPROVER
asks and the model is a reconciled import, its definition passes the
machine-checkable ISO/IEC 11179-4 rules, and its provenance is recorded and
is not an AI draft; a verified value that changes returns to pending, and
every status change is an audit event. Synthesis never fills these fields.
The dictionary shows each field's status and "N of M fields verified, K
pending review". The canvas edits the new fields; `/settings/classification`
edits the scale.

## DDL applied to PostgreSQL, and the dictionary (v1.12.0)

Each certified fixture's exported PostgreSQL DDL (HR, CO, Pagila,
AdventureWorks) is applied to the appliance's own PostgreSQL 16.15 in CI
(`test_ddl_on_postgres`), and tables, columns, keys, checks and descriptions
are counted from that database's catalog and compared with the manifest; the
shortfall must equal the one the export's named gaps predict. Doing so found
statements PostgreSQL refuses: a foreign-key cycle (HR), now closed with
`ALTER TABLE` after every table exists; serial defaults naming sequences and
user-defined types the model does not hold (Pagila); and SQL Server `money`,
`smallmoney`, `bit` and `geography` (AdventureWorks), now written as types
PostgreSQL accepts. Each is a named export gap.

The data dictionary is built once and rendered as Markdown, HTML, JSON and
CSV, with every column field the model holds in a fixed order, relationships with their column pairs
(unresolved ones shown as such), and the source model's reconciliation stated
at the top. HR's and AdventureWorks' dictionaries match their catalog
manifests table by table (`test_dictionary_evidence`).

## Keys, constraints and the saved-model journey (v1.12.0)

Keys and constraints have one representation: each entity's primary key (in
key order), UNIQUE and CHECK constraints, and each relationship's column
pairs, so composite keys, composite foreign keys and multi-column constraints
are in the model; the column flags are derived from them. Migration 0025
moves stored models to that representation, keeps what it cannot convert
exactly (a relationship saved without columns stays, unresolved) and lists it
per model; it also adds each imported column's DEFAULT as declared. The DDL
importer, the linter (`UNRESOLVED_RELATIONSHIP`), and every exporter read it;
DDL export states composite keys and foreign keys, UNIQUE, CHECK and
`COMMENT ON`, and names each gap. Saved models have an address,
`/canvas/<id>`, and a list at `/models`; a relationship's columns are chosen
when it is drawn; leaving unsaved changes asks first. The round trip (import,
save, reopen, export PostgreSQL DDL, re-import) matches the catalog manifests
of HR, CO and Pagila exactly, and AdventureWorks except for its ten computed
columns, each a named gap.

## SQL Server import (v1.12.0)

SQL Server joins the import. A script is split at `GO`; `SET` and `USE` are
listed, procedures are listed, and a batch a skip rule matches cannot carry a
table statement with it. A normalizer removes the physical clauses SSMS writes
(ROWGUIDCOL, NOT FOR REPLICATION, index options, filegroups, TEXTIMAGE_ON,
clustering, key order, XML schema collections), keeps a partition scheme as
metadata, and records `WITH NOCHECK`; each rule has a case and a negative
control, and a clustered primary key with options on `[PRIMARY]` is a named
regression test. Constraints added by `ALTER TABLE`, defaults added by
`ADD … DEFAULT … FOR`, `MS_Description` properties and `CREATE TYPE … FROM`
aliases are in the model; other extended properties are listed. Every imported
column in every dialect keeps its declared type text in `source_data_type`
(migration 0024), carried through save and reload. AdventureWorks imports with
zero gaps against its catalog manifest (71 tables, 486 columns, 90 foreign keys,
89 checks, 556 descriptions) in UTF-8 and UTF-16, each with and without a BOM.

## DDL fixtures (v1.12.0)

`backend/tests/fixtures/ddl/` holds the importer's evidence base. Oracle
(`DBMS_METADATA`, HR and CO, populated), SQL Server (SMO, AdventureWorks2022)
and PostgreSQL (`pg_dump` from the appliance's own 16.15
image, Pagila) are genuine tool output: the DDL Fixtures workflow regenerates
them in fresh containers and fails unless the committed copies match. Each
has a manifest counted from its catalog views. Snowflake is the exception:
one fixture hand-written from Snowflake's `GET_DDL` documentation, labelled
documentation-derived in its header and manifest, with a test that fails if
the label goes or if anything calls Snowflake import certified while it
stands.

Migration head: `0039_user_deactivated_actions`.

## Versions

- Latest tag on the remote: **`v1.15.1`**, at `826803c`.
- Version stamp in the code: **1.15.2**, not released yet (`scripts/check_versions.py`: all version
  stamps agree).
- Published images: `ghcr.io/emkwambe/modelbox-backend` and
  `ghcr.io/emkwambe/modelbox-frontend`, `1.15.1` (also `1.15` and `latest`).
  `1.15.0`, `1.14.2`, `1.14.1`, `1.14.0`, `1.13.0`, `1.12.0`, `1.11.1` and `1.11.0` remain published and are superseded.

## Status

Not for deployment on a shared network before v1.11.0 (README, Status).
v1.15.1 is the latest release, and the one to use. DeepSeek and Moonshot are not
in its router: to use either, add it with a model that provider offers (README
"Adding a provider").

## Repository contents

Sprint prompts, sprint plans and research documents moved out of this
repository on 2026-09-28. Git history is unchanged.

## What v1.15.1 ships

The section above for #65: a password reset run on the server, one rule for a new
password, Create account's own message when sign-up is closed, and the development
account's published password accepted in development only. Upgrading runs migration
0037 through the migrate service. Notes: `docs/RELEASE_NOTES_v1.15.1.md`. Index:
`CHANGELOG.md`.

## What v1.15.0 ships

The sections above for #56 to #63: decisions and mapping approval on screen, a
home page and navigation, the decision export and the workshop agenda, the
evidence pack, audited exports, one egress ledger row for each request that
carries a prompt, imports that keep none of a file's rows, and a check for SQL
rows on text for a provider. Upgrading runs migrations 0035 and 0036 through the
migrate service. Notes: `docs/RELEASE_NOTES_v1.15.0.md`. Index: `CHANGELOG.md`.

## What v1.14.2 ships

The v1.14.2 patch above: a current OpenAI default model, two optional request
settings for a provider in the router file, and a router without DeepSeek and
Moonshot. No migration. Notes: `docs/RELEASE_NOTES_v1.14.2.md`. Index:
`CHANGELOG.md`.

## What v1.14.1 ships

The v1.14.1 patch above: a current Anthropic default model, a plain message and
a single request when a provider refuses, a time limit and an output limit on
each request, and a release checklist for the default models. No migration.
Notes: `docs/RELEASE_NOTES_v1.14.1.md`. Index: `CHANGELOG.md`.

## What v1.14.0 ships

The sections above for Sprint 10a and the fix sprint: decisions recorded in an
append-only history, with separation of duties on blocking ones; mapping
approval; a draft or final label on every export; synthesis jobs that run one
after another, report failure plainly and name their AI provider; provider
settings checked at start-up; one dialect for linting and export; and a tested
rollback to v1.13.0. Decisions and mapping approval are used through the API.
Upgrading runs migrations 0032–0034 through the migrate service. Notes:
`docs/RELEASE_NOTES_v1.14.0.md`. Index: `CHANGELOG.md`.

## What v1.13.0 ships

The sections above for Sprint 9: exports to PostgreSQL that keep types,
identities, sequences, computed columns and `LIKE` patterns, or name what they
cannot, and name the collation gap; dbt projects that build on PostgreSQL for
imported schemas, with seed data under every constraint; source-to-target
mapping with proposals a person decides and an append-only decisions record;
PII and aggregation-time suggestions; semantic exports that sum money and not
keys or codes, with MetricFlow accepted by dbt for imported schemas; and a
tested rollback to v1.12.0. Upgrading runs migrations 0028–0031 through the
migrate service. Notes: `docs/RELEASE_NOTES_v1.13.0.md`. Index: `CHANGELOG.md`.

## What v1.12.0 ships

The sections above: offline DDL import for Oracle, SQL Server and PostgreSQL
(Snowflake documentation-derived and uncertified), each import reconciled;
one representation for keys and constraints, with saved models that reopen as
saved; DDL export applied to a real PostgreSQL, gaps named; a data dictionary
with per-field verification and a classification scale; a drift report;
workspace members and roles; and the engagement journey run in CI. Upgrading
runs migrations 0023–0027 through the migrate service. Notes:
`docs/RELEASE_NOTES_v1.12.0.md`. Index: `CHANGELOG.md`.

## What v1.11.x shipped

Secure by default, proven against the running appliance: secrets required at
start-up, the first account from `create-owner`, no self-registration in
production, one published port, a declared minimum role on every route with API
keys scoped to their workspace, an audit trail with an appliance owner and
failed writes reported on `/health`, append-only ledgers under a
least-privilege database role, and a gateway that records every attempt at a
provider and records failures as fields (v1.11.0). Every API request that writes
commits, or fails, before its response is sent, and the frontend image runs
package install scripts after every package is installed (v1.11.1).

The black-box acceptance suite (`tests/blackbox/`) proves these against the
containers in CI, including a read-your-writes check fifty times over, and
redacts every credential from its reports. The Security FAQ, the Proof Log and
the acceptance register state what those tests prove.

Notes: `docs/RELEASE_NOTES_v1.11.1.md`, `docs/RELEASE_NOTES_v1.11.0.md`
(superseded).

## Published-image verification

`.github/workflows/verify-release.yml` runs the black-box suite against the
images a release published, pulled on a runner that never built them, after
every successful release and on demand.

For v1.15.1 it ran on the release's completion (run 52797028837, on `main` at
`826803c`, success). The images it ran have the digests release run 52796181192
pushed:
`modelbox-frontend@sha256:3fed959d26eba24cde3e37f680870605029b37d81119410b8f399ce4b9edd62d`
and
`modelbox-backend@sha256:4a626fd913b6d334865884e1dd4f10980e44a2165fd01a41f87d123d00395ba4`.
Configuration A passed (1 test), B passed (16), the upgrade passed (1), the
insecure profile had 11 passed and 5 expected failures, and C passed (5). The
second job ran the evidence scenario on the same images by digest (44 checks
passed) and recorded the demonstration on them; it keeps both with the run until
2027-03-30. The rollback, its negative control and the journey are not part of this
workflow; they ran on the release commit in CI run 52791000143.

For v1.15.0 it ran on the release's completion (run 52553520364, on `main` at
`633d175`, success). The images it ran have the digests release run 52552584840
pushed:
`modelbox-frontend@sha256:7ac3d8990c03e8c9c66f9a785da4fc07c30d4ab2d215bde26aad52c55bab7a94`
and
`modelbox-backend@sha256:15ec018132b1abc5713b8229932041569bdbd8c0c7548a9b2b779331a664b111`.
Configuration A passed (1 test), B passed (15), the upgrade passed (1), the
insecure profile had 10 passed and 5 expected failures, and C passed (5). A
second job, new in this release, ran the evidence scenario on the same images by
digest (44 checks passed) and recorded the demonstration on them; it keeps both
with the run until 2027-03-29. The rollback, its negative control and the journey
are not part of this workflow; they ran on the release commit in CI run
52547505908.

For v1.14.2 it ran on the release's completion (run 52050588756, on `main` at
`0f63b55`, success). The compose file matched the tag's. It pulled the images
by the digests release run 52050225201 pushed and built none:
`modelbox-frontend@sha256:2c3c56180fc4d2a6bc5566558db80f9e7ea99fb0f670d2c457081046699112fa`
and
`modelbox-backend@sha256:df1c796d65d54435a1e72c49c27dc771f491ff6956388f82025fd4608fc13171`.
Configuration A passed (1 test), B passed (15), the upgrade passed (1), the
insecure profile had 10 passed and 5 expected failures, and C passed (5). The
rollback, its negative control and the journey are not part of this workflow;
they ran on the release commit in CI run 52048441038.

For v1.14.1 it ran on the release's completion (run 52008276257, on `main` at
`37b33a3`, success). It pulled the images by the digests release run 52007849043
pushed and built none:
`modelbox-frontend@sha256:eee21d71caa6a07d9895ec7103ecd6c18bfd078f53307ef8d0ce87a8c69c7608`
and
`modelbox-backend@sha256:b4d5ada828b5e9f3ce277171021adee3e5632a8fcc88e58df17d929fbf97d4af`.
Configuration A passed (1 test), B passed (15), the upgrade passed (1), the
insecure profile had 10 passed and 5 expected failures, and C passed (5). The
rollback, its negative control and the journey are not part of this workflow;
they ran on the release commit in CI run 52005924336.

For v1.14.0 it ran on the release's completion (run 51961168445, on `main` at
`c682bde`, success). The compose file matched the tag's. It pulled the images
by the digests release run 51960685182 pushed and built none:
`modelbox-frontend@sha256:39e8bfb678b78c858813474506294fa1b4cc48473c9bac32194cf8db8ffbfd08`
and
`modelbox-backend@sha256:2a0857b4dadb2401a41a17a33c4337cabbb372286e497897cba9079e13a8cac1`.
Configuration A passed (1 test), B passed (15), the upgrade passed (1), the
insecure profile had 10 passed and 5 expected failures, and C passed (5). The
rollback, its negative control and the journey are not part of this workflow;
they ran on the release commit in CI run 51958717372.

For v1.13.0 it ran on the release's completion (run 36784012173, on `main` at
`038e882`, success). It pulled the images by the digests release run 36783660978
pushed and built none:
`modelbox-frontend@sha256:0db85968228f2e7755fd0add95d201b2ef039155f409e10381e67d07643af2a4`
and
`modelbox-backend@sha256:6756b9e080338a46f0e5104c103b0273e9a7b92756f46f0e8be554ffea003e34`.
Configuration A passed (1 test), B passed (15), the upgrade passed (1), the
insecure profile had 10 passed and 5 expected failures, and C passed (5).

For v1.12.0 it ran on the release's completion (run 36660321337, on `main` at
`d38d6ec`, success). The compose file matched the tag's. It pulled the images
by the digests release run 36659993511 pushed and built none:
`modelbox-frontend@sha256:2a862f9f297ebdb4a643fbadc6b3cbadf1ba85863bf782e8b29d0d50f7ba9eaf`
and
`modelbox-backend@sha256:4bc5c3e28e34871c6e4b72942bddc40b948c052fd0ee222bce76a6ea92c96689`.
Configuration A passed (1 test), B passed (15), the upgrade passed (1), the
insecure profile had 10 passed and 5 expected failures, and C passed (5). The
rollback and journey checks are not part of this workflow; they ran on the
release commit in CI run 36659466821.

For v1.11.1 it ran on `main` at `627686d` (run 36518642808, success): A 1, B 13,
upgrade 1, insecure profile 8 passed and 5 expected failures, C 4.
