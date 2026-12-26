# ModelBox AI — v1.14.0 Release Notes (draft)

**Draft.** Nothing here is released until the `v1.14.0` tag exists.
**Carries:** Sprint 10a and the fix sprint after it, merged to `main` in pull
requests #37 to #47  ·  **Supersedes:** v1.13.0.

**This release records who decided what in a model, and says on every export
whether it is final.** A modelling decision is kept as an append-only history.
Whoever shaped a blocking decision cannot settle it, and whoever shaped a
mapping document cannot approve it, except under a recorded single-operator
exception. Every export is labelled draft or final, with the reason. The release also fixes synthesis jobs in the
background worker, makes AI provider settings plainer, records which provider
wrote each model, and has the linter and the exporters read a model in the same
dialect.

---

## Upgrading an existing install

1. **Read "Compatibility" below first.** Exports of existing models can change,
   and an AI task can reach a provider it did not reach before.
2. **Take a backup.**
3. **Check out `v1.14.0` and start the appliance as before** (`up --build -d`,
   README "Quick start"), or run the published v1.14.0 images (README
   "Releases"). No `.env` change is required. One optional setting is new,
   `MODELBOX_FALLTHROUGH_REGIONS`; to choose it, add it to your `.env`
   before starting.
4. **The migrate service upgrades the database on start.** It runs migrations
   0032 to 0034 in order, then exits; the backend starts after it. Nothing is
   run by hand, and no existing value changes.

   | Migration | What it does |
   | :-- | :-- |
   | 0032 | Adds decisions, what they govern, and three append-only tables: their events, their evidence, and recorded single-operator exceptions. Adds ten audit actions. |
   | 0033 | Lets a decision's domain owner change after it is opened, as an event. |
   | 0034 | Adds to each synthesis job the AI provider whose output it kept and the others it contacted. Earlier jobs are left empty. |

5. **Check the provider report.** `GET /health` lists, under `providers`, which
   AI tasks can run and any setting that is missing or invalid.

---

## Compatibility

### AI providers

**(a) A task can now fall through to a provider it does not list, in allowed
regions only.** A task first uses the providers its route in
`config/model_router.yaml` lists, in order, if their keys are set. After them it
may use another configured provider, but only one in a region on
`MODELBOX_FALLTHROUGH_REGIONS`, which defaults to `us,eu`. In v1.13.0 a task
used only the providers it listed. **To keep that, set the variable to an empty
value** (`MODELBOX_FALLTHROUGH_REGIONS=`).

APAC providers (DeepSeek, Moonshot) are used only for the tasks that list them,
unless you add `apac`. Each task's residency pin and air-gapped mode apply on
top. A provider whose key is unset is no longer tried, so it no longer leaves a
row in the egress ledger.

**(b) Which keys enable which tasks**, each key set alone, under the default
`us,eu`:

| Key | Region | Synthesis | Paradigm transformation | Trainer |
| :-- | :-- | :-- | :-- | :-- |
| `ANTHROPIC_API_KEY` | US | yes | yes | yes |
| `OPENAI_API_KEY` | US | yes | yes | yes |
| `GEMINI_API_KEY` | US | yes | yes, by fall-through | yes, by fall-through |
| `MISTRAL_API_KEY` | EU | yes, by fall-through | yes, by fall-through | yes, by fall-through |
| `DEEPSEEK_API_KEY` | APAC | no | yes | no |
| `MOONSHOT_API_KEY` | APAC | yes | no | no |

With the variable empty, every "by fall-through" is a no. With `apac` added,
either APAC key serves all three tasks.

**(c) `ANTHROPIC_WORKSPACE_ID` is optional.** Set it only for an Anthropic
identity-linked key. A standard key works without it.

### Exports

**(d) Every export carries a label.** DDL, dbt YAML, semantic models, contracts,
dictionaries and mapping exports gain lines saying `draft: …` or `final`. A
script that compares exported files, or expects a fixed first line, will see
them. dbt's `.sql` models and CSV data files are unchanged. An ODCS contract
gains `customProperties`, and its `status` stays `draft`. Until a model is
approved at its current version, its exports read draft.

**(e) An export that names no dialect is written in the model's own.** It was
Snowflake for DDL, dbt and zip, and PostgreSQL for seed data. **Oracle, SQL
Server and MySQL are not export targets, so those models default to Snowflake,
and to PostgreSQL for seed data.** Name a `dialect` to choose. The export
panel also starts on the model's dialect.

**(f) A model is read in its own dialect, not as Snowflake.** This changes some
types in exports of models that were synthesized or read from a database:

- **A decimal with no precision keeps its decimal places.** A `NUMERIC`,
  `DECIMAL` or `NUMBER` without a precision was written as `DECIMAL(38, 0)`
  outside Snowflake, which has none. **Re-export any such model**, and check
  tables already created from an earlier export.
- `FLOAT` in DuckDB, ClickHouse and Databricks models, and `TIMESTAMP` in
  BigQuery and MySQL models, take that dialect's meaning.
- PostgreSQL's `SERIAL` types become identity columns in PostgreSQL and
  Redshift. Elsewhere they become their integer type, listed as an export gap.
- Snowflake types with an equivalent are still translated: `TIMESTAMP_TZ` in a
  PostgreSQL model is written `TIMESTAMPTZ`.

### The linter

v1.13.0 checked every model's types and defaults as Snowflake. This release
checks them in the model's own dialect, so findings can appear and disappear.

**(g) Some Snowflake-only text is now refused in other dialects' models.**
`TIMESTAMP_TZ` in MySQL, BigQuery, Databricks, Redshift and ClickHouse models,
and `SYSDATE()` in Redshift and Oracle models, are now errors, and a paradigm
transformation that produces one is refused. The list comes from trying 21 common types and 8
defaults, so it may not be complete. In the other direction, a PostgreSQL model
that uses `BIGSERIAL` is no longer flagged.

**(h) PostgreSQL and DuckDB models can gain errors.** A type name the model's
dialect does not have is reported (`INVALID_DATA_TYPE`) even if Snowflake has
it: `VARIANT` or `OBJECT` in a PostgreSQL model passed before, and is now an
error. It is a warning where the name may be real: a schema-qualified type, or
one from a PostgreSQL extension. An export to PostgreSQL or DuckDB writes such a
column as `TEXT` and lists it as a gap. A paradigm transformation that produces
such an error is refused.

**(i) An imported model is linted in the dialect of its file**, even if its
target dialect is changed later.

### Approvals and the API

**(j) Renaming a model, or changing its target dialect, makes a new version.**
An approval of the earlier version no longer covers it. Setting the same value
again changes nothing.

**(k) Synthesis jobs have two new fields.** `GET /api/v1/jobs/{id}` returns
`provider` and `also_contacted`. Both are null until the job ends, and for jobs
that ran before this release. A failed job has a null `provider`.

**(l) A failed job's message has changed.** It is a plain explanation ending in
`Reference: job <id>`; the technical detail is in the worker's log. Celery
records the task as `FAILURE`, where it recorded `SUCCESS`.

---

## What's new

### Decisions, and who may settle them (API)

- **A decision ledger.** A question about a model ("What identifies a
  customer?"), its proposed answers, the evidence for them, and the decision,
  each recorded with who said it and who entered it. A decision may name the
  tables and columns it governs, an assignee and a domain owner. Its history is
  append-only, and it is replaced rather than edited (PL-031).
- **Separation of duties on blocking decisions.** Whoever proposed or recorded
  the answer cannot sign it off, turn off its blocking flag, supersede it or
  narrow it, whatever their role. An API key counts as the person who created
  it, and cannot settle a decision (PL-032).
- **A single-operator exception.** Where nobody else in the workspace could
  settle a decision, its one approver can ask for an exception. It is refused
  while anyone else is eligible, recorded when granted, and shown as "not an
  independent sign-off" on every export it affects.
- **Mapping documents can be approved**, by an approver who neither created the
  document nor decided any of its entries, or under the same recorded
  exception. The approval lapses when the mapping
  or either model's schema changes, and the export says which. A rename does
  not lapse it (PL-034).

### Draft and final exports

- **Every export says whether it is draft or final, and why.** Final means the
  model is approved at its current version and no blocking decision about it is
  open. The label names each open decision, and a final DDL, dbt or seed export
  names its dialect. The export panel shows the label for every format, and a
  zip download returns it in the `X-ModelBox-Approval` header (PL-033).

### Synthesis and AI providers

- **The background worker runs job after job.** Each job uses its own database
  connections, so a second job in the same worker completes like the first
  (PL-035).
- **Failures are reported as failures**, in plain language (PL-035).
- **Each job names the AI provider whose output it kept**, and the others it
  contacted (PL-037).
- **Provider settings are checked at start-up** and reported on `/health`, by
  variable name and never by value. The home page says "ready to synthesize"
  only when synthesis has a configured provider, and otherwise names what to
  set (PL-036).
- **A synthesis request over the API may omit `target_paradigm`**; it is stored
  as `KIMBALL`, the default.

### Dialects

- **The linter and the exporters read a model in one dialect, its own**, so a
  synthesized PostgreSQL model with PostgreSQL's types lints clean and exports.
  The exported file is run on a real PostgreSQL in CI (PL-038).

### Smaller changes

- `create-owner --password-stdin` drops a leading byte-order mark, which some
  shells add to piped text.
- The export panel's pickers are readable: their text meets a contrast of 4.5:1.

### Verified in CI

- **The rollback below** runs on every change: the database is downgraded to
  v1.13.0's schema and v1.13.0's published images run on it.
- The **claims guard** reads every text file in the repository. It bars a claim
  that a provider key enables every AI task without the US or EU condition, and
  requires any document on separation of duties to state its limits.

---

## Rolling back to v1.13.0

Tested in CI on every change (`tests/blackbox/test_rollback.py`): this
release's database is downgraded to v1.13.0's schema, and v1.13.0's published
images start on it, report healthy, and read a model, a mapping and a synthesis
job.

1. Stop the application, keeping the database:

   ```bash
   docker compose --env-file .env -f docker/docker-compose.appliance.yml stop modelbox-ui modelbox-backend modelbox-worker
   ```

2. Downgrade the schema **while still on v1.14.0**: its image holds the
   downgrade steps, and v1.13.0's does not. Take a backup first.

   ```bash
   docker compose --env-file .env -f docker/docker-compose.appliance.yml run --rm --no-deps modelbox-migrate python -m alembic downgrade 0031_suggestions
   ```

3. Check out the `v1.13.0` tag, keeping the same `.env`, and start the
   appliance as its README describes. Its migrate service finds the database
   already at its head and changes nothing.

**What the downgrade loses:** each synthesis job's `provider` and
`also_contacted` (0034). The jobs themselves stay, and the egress ledger still
records every request. Upgrading again brings the two fields back empty.

**What it keeps:**

- **the whole decision ledger** (0032, 0033): every decision, what it governs,
  its events and evidence, and every recorded single-operator exception;
- **every mapping approval**, on the document and in the record of mapping
  decisions;
- models and their approvals, workspaces, members, API keys, and the audit
  trail, including the audit events of this release's actions.

Upgrading again takes the decision ledger over as it was.

**What v1.13.0 does with what is kept:**

- **It does not show decisions.** The rows stay in the database, unread. They
  stay append-only: the database refuses a change to them.
- **It shows a mapping approved in v1.14.0 as `approved`, and goes on showing
  that after the mapping is edited**, because it has no rule for an approval
  lapsing. Do not rely on that status while on v1.13.0. After you upgrade
  again, v1.14.0 works out whether the approval still holds.
- **Its exports carry no draft or final label**, and read a synthesized model
  as Snowflake again.
- **It does not read `MODELBOX_FALLTHROUGH_REGIONS`:** a task uses only the
  providers it lists. It needs `ANTHROPIC_WORKSPACE_ID` to use Anthropic.

**Only a rollback to a released version is supported.** Downgrading all the way
to an empty schema does not work: the decision tables are kept, and they refer
to tables the earliest migrations would remove.

The test asserts by SQL that the two job columns are gone; that every row of the
decision, exception and mapping tables is unchanged; that the audit events
stay; and that the three decision ledgers refuse a DELETE on v1.13.0. Over
HTTP it asserts that v1.13.0 is healthy, reads the Oracle HR model, the mapping
and the job, serves no decision, and leaves an edited mapping `approved`. The
rest is read from the migrations and from v1.13.0's own code.

---

## Known limits

- **Decisions and mapping approval have no screen.** They are used through the
  API.
- **Separation of duties is a process control.** People are compared by
  account, so one person with two unlinked accounts counts as two. Model
  sign-off is not subject to separation of duties, and every final label says
  so.
- **A model that lints clean can still be refused by its database.** Outside
  PostgreSQL and DuckDB, a type word that belongs to another dialect, such as
  `VARIANT` in BigQuery, is not flagged. In every dialect, an unknown function
  in a default or a CHECK is not flagged, and a CHECK is not translated from
  Snowflake.
- **Oracle and SQL Server type names are only warned about.**
- **Introspected MySQL and BigQuery models** hold both `DATETIME` and
  `TIMESTAMP` as `TIMESTAMP`, so an export cannot tell them apart.
- **"Ready" means a provider is configured**, not that its key was tried.
- **Home page:** Import, Mapping and Drift are not linked from it.
- **Collation is not captured**, only named as a gap.
- **Snowflake import is not certified.** Its fixture is written from
  documentation.
- **OIDC sign-in in the UI is not built.** Server verification exists.
- **LookML stays Preview.** No offline parser exists to check it.
