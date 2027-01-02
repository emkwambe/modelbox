# Changelog

One entry per version. Each release's full notes, breaking changes and upgrade
steps are in `docs/RELEASE_NOTES_v<version>.md`; this file is the index.

## v1.15.2 — 2027-01-02

Full notes: [`docs/RELEASE_NOTES_v1.15.2.md`](docs/RELEASE_NOTES_v1.15.2.md).
Two migrations, `0038` and `0039`, which each admit audit actions. No configuration
change. Supersedes v1.15.1. Drafting, checking, mapping and AI routing are unchanged.

- **An install kit:** one archive, with every image named by its digest and nothing to
  build. As installed it has no AI provider (PL-047). HTTPS with your own certificate is
  one section of the guide (PL-048).
- **An operator guide whose commands are tested as printed**, from installing to removing,
  with what the server needs, the hosts to allow, and how to turn on AI with one provider
  (PL-050).
- **Backup and restore scripts** in place of printed commands that did not work (PL-043).
- **Accounts on the server:** `create-user` (PL-044), `deactivate-user`, `reactivate-user`
  and `list-accounts-to-review` (PL-046). **After upgrading, run the last one**, and
  deactivate anyone who should be gone.
- **A diagnostics file** that holds no value of a setting (PL-049).
- **The audit event of a member change** names the API key that made it (PL-045).
- **The Trainer** is in the side navigation again.

## v1.15.1 — 2026-12-30

Full notes: [`docs/RELEASE_NOTES_v1.15.1.md`](docs/RELEASE_NOTES_v1.15.1.md).
One migration, `0037`. No configuration change. Supersedes v1.15.0.

- **A forgotten password can be replaced**, on the server: `python -m app.cli
  reset-password` in the backend container. It ends the account's open sessions, keeps
  its API keys, and records the account and the time (`PASSWORD_RESET`), never the
  password. No API route or page can do it (PL-042). `--revoke-api-keys` also revokes
  every API key of the account.
- **Create account** shows the server's message when sign-up is closed, in place of
  "Registration failed".
- **A new password has 12 to 64 characters**, and at most 72 bytes, however it is set:
  sign-up (which took 6 to 128), `create-owner` and `reset-password`. Existing passwords
  keep working.
- **The development account's published password** signs in in development only.
- **Docs:** "Recover an account" in `docs/AVAILABILITY.md`; the backup and restore test
  run again on this release's migrations.

## v1.15.0 — 2026-12-29

Full notes: [`docs/RELEASE_NOTES_v1.15.0.md`](docs/RELEASE_NOTES_v1.15.0.md).
Two migrations, `0035` and `0036`, which each admit one more audit action; rolling back
keeps every event. No required configuration change. Supersedes v1.14.2. **Compatibility:**
text for an AI provider that holds SQL rows is refused; a provider's redirect is no longer
followed, so a `base_url` in your router file must be the provider's own address; no AI task runs if `DISABLE_AIOHTTP_TRANSPORT` is set; and Snowflake DDL spells
three timestamp types differently (below).

- **Navigation:** every page has the same navigation at its side, in groups, with the
  version, the workspace and your role in full, and your account. On a phone it is a menu.
- **Home page:** an overview of the chosen workspace: whether AI may be asked and where,
  the egress ledger's last 7 days, what needs attention and why, the five workflow steps
  with live counts, and each model with its import status and export label. Every figure
  is the server's, from the records (`GET /workspaces/{id}/overview`).
- **Drafting a model with AI** has a page of its own, `/synthesize`.
- **Imports keep no rows:** a schema export that also holds rows is read as before, its
  row statements are listed by kind, line and table, and none of their values is kept in
  the report, the database or the log. Reports saved by earlier releases are not rewritten.
- **Text for an AI provider is checked for rows:** a draft's requirements, a transform's
  options and a tutor conversation are refused with `422` if they hold SQL that carries
  rows. The message says what was found and on which line; the audit trail records it
  (`PROMPT_REFUSED`), without the text. Data that is not SQL is not recognised.
- **A model with no tables:** comparing or exporting one answers `409` and says so.
- **Docs:** the Proof Log and the Security FAQ can be read at `/docs`.
- **Pages for mappings, drift and the audit trail:** every mapping with its approval, a
  model compared with a deployed schema, and an ADMIN's view of the workspace's audit
  events, with the whole trail as a file.
- **AI provider:** the page that drafts a model says "Configured, not tested" where the home page said "ready", and
  **Test provider** asks the provider with one recorded request that holds nothing of yours.
- **Plain failures:** a paradigm transform, a Trainer tutor turn or a synthesis made in the
  request says what failed and what to do next, with a reference that is in the log.
- **Model comparison:** recorded in the audit trail before it is shown, and refused with
  `503` if it cannot be.
- **Canvas:** the findings are in a bar under the canvas, which says "Structure valid" with
  the number of findings, and a measure's row shows its type beside its aggregation. A
  drawing opens with every table in view, on a phone too.
- **Decisions:** two people acting on one decision at once are taken one after the other.
- **Decisions on screen:** a list filtered by open, blocking and settled, and a page for each
  decision with its full history, where people propose, cite evidence, name the domain
  owner, decide and sign off, and a page to open one. Each page offers only what the server
  would accept from the person signed in, and says why when it would not.
- **Mapping approval on screen:** approve in the mapping panel or on the mapping's own page,
  or under the recorded single-operator exception, shown as "not an independent sign-off".
  When an approval lapses, a banner names the column, what changed, the date and who
  changed it, with a link. Approvals given on v1.14.2 or earlier name only the model,
  because that release kept a fingerprint of it and not its content.
- **API:** `GET /decisions/{id}/actions`, `GET /mappings/{id}/actions` and
  `GET /workspaces/{id}/actions` say what the caller may do now;
  `GET /workspaces/{id}/mappings` lists a workspace's mappings; and
  `POST /workspaces/{id}/provider-test` tests the AI provider; a decision has `is_open`, and a mapping has `lapse`.
- **Decision export:** one decision, or every decision in a workspace, as Markdown or
  JSON, with its proposals, evidence, sign-off and full event history. Any member of the
  workspace can export. With `scope=open` it is a workshop agenda: the open decisions,
  blocking first, then oldest.
- **Evidence pack:** `evidence/run_evidence.sh` installs a fresh appliance with AI off, runs
  a credit-union merger on two invented schemas, and writes the artifacts that answer six
  questions a buyer asks, with an index. It stops if a demonstration no longer holds. It
  can also run on published images, named by digest, and records which images it ran on.
- **Exports in the audit trail:** one rule for every export and drift report. Its audit event is written
  before the file is sent: who, when, what and in which format, never the content. If the
  event cannot be written, the export is refused with status `503` and a message that says
  why. Exporting decisions, or an audit trail itself, now writes an event too,
  `RECORDS_EXPORTED`; for a model, a mapping or a drift report it is `ARTIFACT_GENERATED`,
  as before.
- **Export labels:** every label, draft or final, of a model or a mapping, ends with one
  line on the limits of separation of duties: people are compared by account, model
  sign-off is not subject to separation of duties, and a single-operator exception exists.
- **Egress ledger:** each request that carries a prompt is an attempt of its own, one sent
  again after a temporary failure included. Rows written by earlier releases can cover up
  to four requests.
- **Provider redirects are no longer followed.** A redirect counts as a refusal: the
  next provider in the task's chain is tried, if there is one, and the log says to set
  `base_url` if the provider's address has changed.
- **`DISABLE_AIOHTTP_TRANSPORT`:** with it set, nothing is sent to an AI provider, because
  the requests could not be counted. Each AI task fails with a message that names the
  variable, and so do `/health` and the start-up log.
- **File viewer:** its editor is part of the frontend image, and the web interface loads
  nothing from another host. The editor adds about 4 MB of files, fetched when a viewer
  is first opened.
- **Snowflake export:** timestamps are written `TIMESTAMP_NTZ`, `TIMESTAMP_LTZ` and
  `TIMESTAMP_TZ`, as Snowflake documents them, in DDL, dbt and migration scripts. A
  structured type that the DDL export writes without the types inside it, such as
  `ARRAY(INT)`, is a named export gap, and a lint warning on a Snowflake model.

## v1.14.2 — 2026-12-26

Full notes: [`docs/RELEASE_NOTES_v1.14.2.md`](docs/RELEASE_NOTES_v1.14.2.md).
No migration. Supersedes v1.14.1. **Compatibility:** the default OpenAI model changed,
because its provider shuts the old one down on 2027-01-14; a router file of your own needs
two settings beside the new model. DeepSeek and Moonshot are no longer in the shipped
router, and an appliance that uses either key must add the provider back.

- **Default model:** `gpt-6-luna` for OpenAI, in place of `gpt-4o`.
- **Router:** a provider can name the request field for its output limit
  (`output_limit_field`) and set `reasoning_effort`.
- **Providers:** DeepSeek and Moonshot removed, because the models the router named are no
  longer offered. Any OpenAI-compatible provider is added by configuration, and the README
  says how.
- **Rollback:** tested to v1.14.1.

## v1.14.1 — 2026-12-26

Full notes: [`docs/RELEASE_NOTES_v1.14.1.md`](docs/RELEASE_NOTES_v1.14.1.md).
No migration and no required configuration change. Supersedes v1.14.0.
**Compatibility:** the default Anthropic model changed, because its provider retired the
one v1.14.0 names. With an Anthropic key, upgrade, or set the model.

- **Default model:** `claude-sonnet-5`. Start-up and `/health` name each task's model.
- **Refusals:** a 400, 401, 403, 404 or 413 is reported as what it is, with what to check,
  and is not sent again. A 429, a 5xx, a timeout or a lost connection is, up to three times.
- **Limits:** one request may take 180 seconds (was 60), and each provider's output limit is
  set in the router and sent.
- **Claims corrected:** one egress ledger row can cover up to four requests.
- **Rollback:** tested to v1.14.0, with nothing lost.

## v1.14.0 — 2026-12-26

Full notes: [`docs/RELEASE_NOTES_v1.14.0.md`](docs/RELEASE_NOTES_v1.14.0.md).
Sprint 10a and the fix sprint, pull requests #37 to #48 and the release preparation;
migrations 0032 to 0034, run by the migrate service on start, with no required
configuration change. Supersedes v1.13.0. **Compatibility:** an AI task can fall through
to another configured provider in an allowed region, every export carries a draft or
final label, exports default to the model's own dialect, a decimal with no precision keeps
its decimal places, and the linter checks a model in its own dialect (the notes'
"Compatibility" section).

- **Decisions (API):** an append-only record of who proposed and decided what in a model.
  Whoever shaped a blocking decision cannot settle it, except under a recorded
  single-operator exception.
- **Mapping approval (API):** by an approver who did not shape the document, or under the
  same recorded exception; it lapses when the mapping or either model's schema changes.
- **Draft or final:** every export says which, and why.
- **AI providers:** fall-through only to regions on `MODELBOX_FALLTHROUGH_REGIONS` (`us,eu`
  by default); settings checked at start-up and reported on `/health`; a standard Anthropic
  key needs no workspace id.
- **Synthesis jobs:** the background worker runs job after job, a failed job is reported as
  failed in plain language, and each job names the provider whose output it kept.
- **Dialects:** the linter and the exporters read a model in one dialect, its own. A type
  PostgreSQL or DuckDB does not have is a lint finding, and is exported there as `TEXT` with
  a named gap.
- **Rollback:** a tested downgrade to v1.13.0, which keeps every decision and approval and
  loses only each job's provider fields.

## v1.13.0 — 2026-09-30

Full notes: [`docs/RELEASE_NOTES_v1.13.0.md`](docs/RELEASE_NOTES_v1.13.0.md).
Sprint 9, pull requests #27 to #35 and the release preparation; migrations 0028
to 0031, run by the migrate service on start, with no required configuration change.
Supersedes v1.12.0. **Compatibility:** an imported schema's MetricFlow names may change,
dbt exports with no dialect named are cast to Snowflake types, and semantic exports sum
money columns and not keys or codes (the notes' "Compatibility" section).

- **Exports to PostgreSQL:** SQL Server and Oracle types, identities and sequences carry
  over; computed columns become generated columns where their expression does; a T-SQL
  `LIKE` character class keeps its meaning as `SIMILAR TO`; collation is named as a gap.
  What cannot carry over is a named gap. Each is applied to a real PostgreSQL in CI.
- **dbt:** projects from imported schemas build on PostgreSQL. Staging models cast to the
  chosen warehouse's types, so an export that names no dialect is cast to Snowflake types.
- **Seed data:** rows satisfy every primary key, UNIQUE, foreign key and CHECK the model
  declares; a row none can satisfy is left out and counted.
- **Source-to-target mapping:** every target column is accounted for, with proposals a
  person decides, an append-only decisions record, exports in four formats, lineage, and
  a canvas panel.
- **Semantic exports:** money types are summed as measures, and keys and integer codes are
  not, with each choice listed in `EXPORT_NOTES.md`. An imported schema's MetricFlow semantic
  model is accepted by `dbt parse`: names in lower snake case, collisions renamed and noted,
  and a join MetricFlow cannot state named as an export gap.
- **Suggestions:** PII categories and aggregation time columns suggested by named rules,
  stored beside the model, decided by a person; client rules with `PII_RULES_PATH`.
- **Rollback:** a tested downgrade to v1.12.0, with what it loses and keeps listed in the
  notes.

## v1.12.0 — 2026-09-29

Full notes: [`docs/RELEASE_NOTES_v1.12.0.md`](docs/RELEASE_NOTES_v1.12.0.md).
Sprint 8, pull requests #14 to #25 and the release preparation; migrations 0023
to 0027, run by the migrate service on start, with no configuration change.
Supersedes v1.11.1.

- **DDL import:** an exported DDL file becomes a model at `/import`, read on the appliance.
  Oracle and SQL Server are certified on genuine exports and PostgreSQL on a genuine
  `pg_dump`; Snowflake is documentation-derived and not certified. Every import is
  reconciled against the file by an independent counter, and saved reconciled or
  unreconciled with its report.
- **Keys and constraints:** composite primary and foreign keys and multi-column UNIQUE and
  CHECK constraints are held in the model and stated in DDL export, with what a dialect
  cannot express named as an export gap; exported PostgreSQL DDL is applied to a real
  PostgreSQL in CI. Saved models open at `/canvas/<id>` and are listed at `/models`.
- **Repair:** models stored with an enumeration's name instead of its value, which could
  not be reopened in v1.11.x, are repaired by migration 0025 and listed.
- **Data dictionary:** Markdown, HTML, JSON and CSV; person-supplied fields, a
  classification scale per workspace, and a status per field. A field is verified only
  under stated conditions, and lapses to pending when its value changes. Dictionary
  review with a Verify control on the canvas.
- **Drift report:** a saved model against a DDL export of the deployed schema, classified
  by nineteen published rules, in the API and on the canvas.
- **Migration diff:** the migration diff no longer pairs columns across separately saved models by internal id.
  Every statement that drops data says so, in the SQL and in the diff panel.
- **Semantic export:** MetricFlow composite keys, and keys it cannot join, are named export gaps.
- **Members:** workspace owners and admins add members, change roles and remove members,
  through the API and `/settings/members`.
- **Rollback:** a tested downgrade to v1.11.1, with what it loses listed in the notes.

## v1.11.1

Tagged 2026-09-29 (UTC) at `e8d9ac1` on `main` (pull request #12), and
published by the gated release workflow (run 36516574170) as
`ghcr.io/emkwambe/modelbox-backend` and `modelbox-frontend`, `1.11.1`. Full
notes: [`docs/RELEASE_NOTES_v1.11.1.md`](docs/RELEASE_NOTES_v1.11.1.md).
Supersedes v1.11.0; upgrade by pulling the new images, with no migration and no
configuration change.

- **Transactions:** every API request that writes commits, or fails, before its response is
  sent, so a success always describes committed work and a failed commit is a
  500. The JSONL audit exports read through a read-only session that stays
  open while they stream.
- **Black-box reports:** the acceptance suite redacts every credential it handles from its
  failure reports, enforced by a test, and checks read-your-writes against the
  running appliance fifty times over.
- **Frontend image build:** package install scripts run after every package is
  installed (`npm ci --ignore-scripts && npm rebuild`); the installed set is
  unchanged.

## v1.11.0

**Superseded by v1.11.1.** Tagged 2026-09-29 (UTC) at `d5822f1` on `main`,
published by the gated release workflow (run 36511971512); the tag and its
images remain. The merge that carries the work is `d81f569` (pull request #9).
Full notes: [`docs/RELEASE_NOTES_v1.11.0.md`](docs/RELEASE_NOTES_v1.11.0.md).

Secure by default, and proven against the running appliance. It carries Sprints
5, 6, 6.5 and 7, the first merge to `main` since v1.9.0.

- **Installation:** the appliance starts only with generated secrets, creates its first account
  with `create-owner` (or `designate-appliance-owner` after an upgrade), and
  offers no self-registration in production.
- **Network:** one published port, the web UI's; the API is served at `/api` on that port.
- **Access:** every route declares its minimum role (VIEWER, MEMBER, APPROVER, ADMIN,
  OWNER). API keys act within their own workspace, capped at a role no higher
  than their creator's.
- **Audit:** sign-ins and SCIM events reach an appliance owner's JSONL export, and
  `/health` reports any failed audit write.
- **Ledgers:** the egress ledger and audit trail are append-only, and the
  application uses a least-privilege database role.
- **Gateway:** one ledger row per provider attempt, failures classified by cause and
  recorded as structured fields, never the model's output.
- **Enterprise access (Sprint 6.5):** OIDC verification with key rotation, SCIM provisioning and
  de-provisioning, a tested restore.
- **Governance (Sprint 5):** per-task residency pins, typed failover, and
  air-gapped mode tested with every provider key present.
- **CI:** a black-box acceptance suite runs against the containers; Ruff, mypy
  and a leak guard are required; a release is published only from a green
  `main`.

**Breaking:** the API's port, a fourth generated secret, registration closed in
production, existing API keys reduced to VIEWER, the `/health` body, and the
ledger's failure text. See the release notes' upgrade steps before upgrading.

## v1.10.0

Never tagged; superseded by v1.11.0, which ships its changes.
[`docs/RELEASE_NOTES_v1.10.0.md`](docs/RELEASE_NOTES_v1.10.0.md)

## Earlier versions

| Version | Notes |
| :-- | :-- |
| v1.9.0 | [`docs/RELEASE_NOTES_v1.9.0.md`](docs/RELEASE_NOTES_v1.9.0.md) |
| v1.8.0 | [`docs/RELEASE_NOTES_v1.8.0.md`](docs/RELEASE_NOTES_v1.8.0.md) |
| v1.7.0 | [`docs/RELEASE_NOTES_v1.7.0.md`](docs/RELEASE_NOTES_v1.7.0.md) |
| v1.6.0 | [`docs/RELEASE_NOTES_v1.6.0.md`](docs/RELEASE_NOTES_v1.6.0.md) |
| v1.5.0 | [`docs/RELEASE_NOTES_v1.5.0.md`](docs/RELEASE_NOTES_v1.5.0.md) |
| v1.4.0 | [`docs/RELEASE_NOTES_v1.4.0.md`](docs/RELEASE_NOTES_v1.4.0.md) |
| v1.3.0 | [`docs/RELEASE_NOTES_v1.3.0.md`](docs/RELEASE_NOTES_v1.3.0.md) |
