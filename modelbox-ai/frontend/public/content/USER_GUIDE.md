# ModelBox AI — User Guide

ModelBox AI is an LLM-agnostic **data modelling appliance**: generate a first-draft
model from plain language for a modeller to review and edit, reverse-engineer
live warehouses, lint for governance, diff & migrate schemas, and export
artifacts — dbt, data contracts, semantic layers, dictionaries, and seed data.

This guide walks data teams through the seven core workflows in the web UI. They
are also scriptable via the API (see [API_REFERENCE.md](API_REFERENCE.md)), and
where something is done only through the API, this guide says so.

**Getting in:** open the appliance (e.g. `http://localhost:13000`), sign in, and
you land on the home page. If you have no account, ask whoever runs the server: as
installed, the appliance has sign-up closed, and **Create account** says so. They
create one there (`docs/OPERATOR_GUIDE.md`, "Add an account"). If you have forgotten
your password, ask whoever runs the server. They replace it there
(`docs/AVAILABILITY.md`, "Recover an account"), and every session you have open ends.

**The navigation** is at the side of every page; on a phone it opens from
**Menu**. It has the running version, the workspace's name and your role in
full, a list to switch workspace if you have more than one, your account and
**Sign out**, and a link to each page: **Work** (Overview, Models, Import,
Decisions, Mappings, Drift, Canvas), **Evidence** (Egress ledger, Audit),
**Admin** (Members, Connectors, API keys), **Learn** (Trainer) and **Docs**. The
classification scale is linked from Members.

**The home page**, Overview, shows every model, decision and mapping in the
workspace, with what still stands between it and a final export. Its counts and
reasons come from the records themselves:

- **Three actions:** import a schema export, draft a model with AI, and compare a
  model with a deployed schema. If your role does not allow one, the page says
  which role is needed.
- **Three facts:** whether AI assistance is on, and the regions a request may go
  to; what data is handled; and the requests to AI providers in the last 7 days.
  The *unattributed* ones name no workspace, and are counted on the whole
  appliance.
- **Needs attention:** a mapping whose approval has lapsed, an open blocking
  decision, and a model whose latest drift comparison found differences, each
  with its reason and a link. A later comparison that finds none removes the drift
  item. Decisions recorded for someone who has not confirmed them are on the
  Decisions page.
- **The governance workflow**, Import, Decide, Map, Approve and Export, with a
  live count for each step.
- **Models:** the first ten, each with its import status and whether an export of
  it is final or draft, and why.

---

## Workflow 1 — Greenfield AI synthesis & interactive canvas

1. On the home page, choose **Draft a model with AI**, and describe your
   domain in plain language (or paste a PRD). Example: *"Track customers, subscriptions, and monthly recurring
   revenue with tier changes over time."* What you type or paste is kept with the
   job and sent to the AI provider. It is checked first, and refused if it holds
   SQL that carries rows, such as an `INSERT` or a `VALUES` list; the message
   names what was found and its line. The check does not recognise data in
   another form, such as CSV, JSON or a value in a sentence, so leave that out.
   To bring in a DDL file, use **Import a schema export**: it asks no provider,
   and keeps none of the file's rows.
2. Choose a **paradigm** (3NF, Kimball, Data Vault, OBT) and a **dialect**.
3. Click **Synthesize model**. Synthesis runs as an async job and streams to
   completion, then opens the **Canvas**. **The text you typed is kept:** it is stored
   unencrypted in the database, so it is in every backup, and it can't be deleted on
   its own, also not by deleting the model. Leave out what should not be kept.
4. On the canvas: drag entities, edit columns, add relationships, and use
   **Auto-layout**. **Save** persists the graph and re-validates; **Rename** and
   **Delete** manage the model.
   - **Relationships name their columns.** Drag from one entity to another and
     a picker asks which columns the relationship joins: the target's primary
     key is proposed, with source columns of the same name. Pairs can be
     changed, added or removed, so a composite foreign key is one
     relationship. Click a relationship to change its columns. A relationship
     saved before columns could be chosen is drawn dashed until they are.
   - **Leaving with unsaved changes asks first,** whether by a link in the app
     or by closing or reloading the page.
5. Every saved model has its own address, `/canvas/<id>`, and **Models**
   (`/models`) lists them all. A model reopens exactly as it was saved.

> New to the tool? Click **Explore the requirements library** for 6 gold-standard
> starter scenarios — load one onto the canvas instantly (no LLM call) or use it
> as a prompt.

**Is a provider ready?** The same page says "Configured, not tested" when a
key is set, because a key can be wrong and a provider can be down. A MEMBER or
above can choose **Test provider**: it sends one request, with a fixed sentence
and nothing from your models, to the provider synthesis asks first, and says
whether it answered or what to check. The request is in the egress ledger. With
no provider configured, it names the variables that would set one. The
answer is for that moment, and is not kept.

**API:** `POST /api/v1/jobs/synthesize` → poll `GET /api/v1/jobs/{id}` →
`GET /api/v1/model/{id}`.

**When a synthesis fails,** the job's `error`, shown under the form, says in
plain words what failed and what to do next, such as a provider refusing the
appliance's key, and ends with a job reference. The technical detail is not
shown; it is in the worker log, under that job's id. A paradigm transform and a
Trainer tutor turn say what failed in the same words, with a request reference
that is in the backend log.

**The findings.** A bar under the canvas says "Structure valid · 3 findings", or
how many errors make the structure not valid. **Show findings** opens the list,
and choosing a finding goes to its table. A measure's row shows both its type and
its aggregation, such as `Σ SUM`.

## Workflow 2 — Brownfield database introspection

Reverse-engineer an existing schema onto the canvas.

1. Go to **Connectors** (`/settings/connectors`).
2. **Add connection**: name, engine, and a connection URI. Supported engines:
   **PostgreSQL, Snowflake, BigQuery, MySQL**. URIs are stored **AES-256-GCM
   encrypted** and never shown again.
   - PostgreSQL / MySQL: `postgresql://user:pass@host:5432/db`, `mysql://user:pass@host:3306/db`
   - Snowflake: `snowflake://user:pass@account/DB/SCHEMA?warehouse=WH`
   - BigQuery: paste the service-account JSON key as the URI.
3. Click **Introspect →**, enter the schema/dataset, and ModelBox builds a model:
   entities, columns, PK/FK, and inferred FACT/DIMENSION/TABLE types — then opens
   it on the canvas.

**API:** `POST /api/v1/connectors` then `POST /api/v1/connectors/introspect`.

### Workflow 2b — Import an exported DDL file

Build a model from a schema file, with no connection to the database it came
from: the file is read on the appliance.

1. Go to **Import** (`/import`).
2. Choose the workspace, the file's dialect and the file. The dialect list says
   what each import has been tested against: Oracle (`DBMS_METADATA.GET_DDL`
   output), PostgreSQL (`pg_dump --schema-only`) and SQL Server (SSMS or SMO
   scripting, split at `GO`) against genuine exports; Snowflake only against a
   fixture written from its documentation. Files may be UTF-8 or UTF-16 (as
   SSMS saves them), with or without a byte-order mark.
3. Click **Import**. The result says whether the import **reconciled**: the
   file's own counts of tables, columns, keys, constraints and descriptions
   beside what was imported, with partitions counted apart from tables. A
   difference, or a statement the parser did not understand, is listed with
   its statement number and line, and the model is saved **unreconciled**.
4. **Open on the canvas**, or download the report as Markdown or JSON. A
   DDL file holds no diagram positions, so the canvas lays the tables out
   when the model first opens; **Save** keeps that layout.

Not imported, and listed in the report: indexes, views, procedures,
functions, triggers, ownership, privileges, session settings and `USE`.
If the file holds rows as well as definitions, they are listed by statement and
line, and none of their values is kept. Export the schema without data if you
can.
`CREATE SEQUENCE` is imported: the model keeps each sequence's start,
increment, bounds, cache and cycle. It also keeps an identity column's seed
and increment. A trigger is still only listed, but when an Oracle trigger
fills a column from a sequence on insert, the column records which trigger
and which sequence. A
partition is kept as metadata of its parent table. Composite primary and
foreign keys, and UNIQUE and CHECK constraints over several columns, are in
the model. A computed column keeps its expression exactly as the file declared
it, and whether SQL Server stores its value (`PERSISTED`).

Each column keeps its type and its DEFAULT exactly as the file declared them,
beside their normalized forms, which exports and comparisons use. From SQL
Server: constraints added by `ALTER TABLE`, with `WITH CHECK` or
`WITH NOCHECK`, are in the model (a `NOCHECK` constraint is listed as not
validated against existing rows); `MS_Description` properties on tables and
columns become descriptions, and other extended properties are listed; a
user-defined type resolves to the base type its `CREATE TYPE … FROM` names.

**API:** `POST /api/v1/import/ddl`, then `GET /api/v1/model/{id}/import-report`.

## Workflow 3 — Governance linting & PII classification

Every validation run includes the **governance lint pack** (advisory warnings —
they never block a model). On the canvas, affected nodes show an amber badge +
tooltip, and unclassified-PII columns get a `🔓` highlight.

Rules: `NAMING_CONVENTION`, `MISSING_GRAIN`, `MISSING_DESCRIPTION`,
`PII_EXPOSURE` (columns that look like PII but aren't classified),
`ORPHAN_ENTITY`, and `UNRESOLVED_RELATIONSHIP` (a relationship that does not
say which columns it joins). Structural errors (`CYCLIC_FK`, `MISSING_PK`,
`DANGLING_REF`, which also covers a relationship naming a column that does not
exist) still invalidate a model.

Fix findings by adding descriptions, declaring FACT grains, renaming to
conventions (`dim_`/`fact_`/… prefixes, `_id`/`_sk` key suffixes), and tagging
PII columns. Re-validate to confirm. **Suggestions** (below) can propose which
columns hold PII, for a person to accept or reject.

**API:** `POST /api/v1/model/{id}/validate`.

## Workflow 4 — Schema diffing & breaking-change migration

Compare two model versions into migration DDL.

1. On the canvas, open **Diff & migrate**.
2. Pick a **target model** (V2) from the dropdown and a **dialect**.
3. **Compute diff** renders the `ALTER`/`CREATE`/`DROP` DDL and a color-coded
   list of **breaking changes** (dropped tables/columns, type alterations).
4. **Copy** the DDL into your migration tool.

**Renames are never guessed between two saved models.** Columns of two
separately saved models are matched by name, so a column renamed between them
appears as a removal and an addition. Every statement that drops a column or
a table is headed in the DDL by a `-- DATA LOSS:` comment naming what it
drops, and the panel lists the same statements above the DDL under **This
migration drops data**. If a dropped column was really renamed, replace its
`DROP` and the matching `ADD` with a `RENAME` before you run the migration.

**API:** `POST /api/v1/model/diff` with `{source_model_id, target_model_id, dialect}`;
the response's `data_loss` lists the statements that drop data. Each comparison is
recorded in the audit trail before it is shown, and refused if it cannot be.

### Drift report: the design against the deployed schema

A drift report compares a saved model, the documented design, with a DDL
export of the schema actually deployed, imported fresh and never saved. It
uses the same comparison as the migration diff and reports:

- tables and columns added and removed;
- for each column both sides hold: its type (the normalized type, with the
  type as declared on each side), nullability, and default (shown in its
  original text; a default respelled with the same meaning is not a drift);
- primary keys, UNIQUE, foreign-key and CHECK constraints added, removed or
  changed, composite ones included, and a primary key whose column order
  changed;
- table and column descriptions.

**No renames are guessed.** Columns are matched by name, so a renamed column
is reported as a removal and an addition. When a removed and an added column
of one table have the same type at the same position, the report adds a
**possible rename** hint naming them; it is only a hint, and both drifts stand.

The header names both sources: the saved model with its version, and the
imported file with the time it was imported. It states both reconciliation
statuses; a report built on an unreconciled import says so at the top. A drift
that touches a field the dictionary holds as **verified** is flagged **verified
field affected by drift**, with the fields named.

Every drift is classified by the first of these rules that applies:

| Rule | When | Class |
|---|---|---|
| D1 | A table is removed. | breaking |
| D2 | A table is added. | non-breaking |
| D3 | A column is removed (a renamed column is a removal and an addition). | breaking |
| D4 | A NOT NULL column with no default is added: existing inserts that omit it fail. | breaking |
| D5 | A nullable column, or a NOT NULL column with a default, is added. | non-breaking |
| D6 | A type is widened: every value of the old type fits the new one. | non-breaking |
| D7 | A type is narrowed, or changed to another kind of type. | breaking |
| D8 | The declared type's text changed and its normalized type did not. | informational |
| D9 | A nullable column becomes NOT NULL. | breaking |
| D10 | A NOT NULL column becomes nullable. | non-breaking |
| D11 | A default is added, changed or removed: only rows inserted later are affected. | non-breaking |
| D12 | The primary key is added, removed, or its columns or their order change. | breaking |
| D13 | A UNIQUE constraint is added: writes the design allows can be refused. | breaking |
| D14 | A UNIQUE constraint is removed: consumers relying on uniqueness lose it. | breaking |
| D15 | A foreign key is added: writes the design allows can be refused. | breaking |
| D16 | A foreign key is removed: consumers relying on the reference lose it. | breaking |
| D17 | A CHECK constraint is added: writes the design allows can be refused. | breaking |
| D18 | A CHECK constraint is removed: the deployed schema accepts more. | non-breaking |
| D19 | A table or column description is added, changed or removed. | informational |

**Breaking** means something that works against the design can fail against
the deployed schema; **non-breaking**, nothing that works today can fail;
**informational**, only text a person reads changed. A type counts as widened
(D6) only when every value provably fits: a larger integer, a decimal with at
least as many digits each side of the point, a longer or unbounded string of
the same kind (fixed to varying and ASCII to Unicode also widen), a larger
float, more fractional seconds. Any other type change, including one ModelBox
cannot read, is D7.

Open **Drift** in the navigation and choose the model there, or open **Drift
report** on that model's canvas. The deployed schema's file is not saved, so only
the counts of a model's latest comparison are kept, and shown again there. Then choose the deployed schema's DDL file
and its dialect, and **Compare**. The panel shows any unreconciled-import
warning first, then both sources, the counts by class, each drift with its
class, rule and flag, and the possible renames.

**API:** `POST /api/v1/model/{id}/drift`, multipart, with the file, its
`dialect` (as for import) and `format` (`markdown`, `html` or `json`).

## Workflow 5 — Exporting data contracts & dbt

**Draft or final.** Every export says whether it is final. It is final only
when the model is approved at its current version and no blocking decision
governing it is still open; otherwise it is labelled draft, with the reason and
the question of each open blocking decision. You can always export: the label
never withholds a file. A decision settled by a single-operator exception is
named on the label as "not an independent sign-off". Every label ends with one
line on the limits of separation of duties: people are compared by account,
model sign-off is not subject to separation of duties, and a single-operator
exception exists. A final
label on a DDL, dbt or seed export also names the dialect it was rendered in.
Renaming the model or changing its target dialect makes a new version, so an
earlier approval no longer covers it. The export panel shows the label above the files, including for CSV
files, which cannot carry it themselves. See the API reference for where each
format carries it.

**Every export is recorded, and every drift report.** Before a file is sent, the audit trail records who
took it, when, what it was and in which format, never its content. If the
appliance cannot write that record, it refuses the export and says so. Try
again; if it is refused again, tell whoever runs the appliance. Comparing two
saved models is recorded in the same way.

**The audit trail.** **Audit**, in the navigation, shows an ADMIN of the workspace
who did what in it, newest first, 50 events at a time. **Export the trail** takes
all of it as JSON Lines, one event on each line, and that export is an event too.
An event says what kind of act it was and what it was done to, not what the
record contains. Sign-ins belong to no workspace, so they are not listed here.

**Decisions.** A decision is a question about the model, its proposed answers
and who decided, kept as a history. While a *blocking* decision about a model is
open, that model's exports read draft. Whoever shaped a blocking decision cannot
settle it, whatever their role. This is a process control, and people are
compared by account: one person with two unlinked accounts counts as two, so
give each person one account. Where nobody else could settle a decision, the one
approver can ask for a single-operator exception, which is recorded.

**Opening a decision.** A MEMBER or above chooses **Open a decision** on the
Decisions page and enters the question, what it governs (a model, one of its
tables or one of its columns, and more than one if needed), whether it is
blocking, and the domain that owns it. Only the question is required, and one
with no model chosen holds back no export. It is recorded as opened by you, and
opening a question answers nothing. Someone without the role is told which role
is needed. Choose carefully: once a question is open, it cannot be made blocking,
and nothing can be added to what it governs. Open another question instead.

Open **Decisions** in the navigation. The list shows the *open* ones first,
and can show the *blocking* ones, the *settled* ones or all of them. A
decision's own page has its question, what it governs (each a link to the
canvas), its evidence and every event, oldest first, with who said it and who
entered it. A MEMBER can propose an answer, cite evidence, name the domain owner
and record their decision there; an APPROVER can sign it off. The page offers
only what the server would accept from you now, and says why when it would
not. The single-operator exception appears only where nobody else could settle
the decision, and has to be acknowledged first: it is **not an independent
sign-off**, and is shown as that from then on. Model sign-off is not subject to
separation of duties.

These are done only through the API (the API reference, "Decisions"): commenting;
recording what someone else said, and confirming or rejecting it as that person;
dating a decision, and giving a proposal a confidence; citing a mapping decision,
an audit event, a suggestion or a model element as evidence, and withdrawing
evidence; linking a change to a decision; assigning it to someone; turning
`blocking` off; governing a relationship; removing something it governs; and
superseding.

**Taking decisions away as a file.** Anyone who is a member of the workspace
can export one decision, or all of them, as Markdown to read or JSON to
process. Each file holds the question, the proposals, the evidence, who decided
and who signed off, any single-operator exception (labelled "not an independent
sign-off"), and every event in order. **Export decisions** on the Decisions page
takes them all, and **Export this decision** on a decision's page takes that one.
**Workshop agenda** takes only the decisions still open, blocking ones first,
then the oldest. A script can do the same with an API key, made by an
administrator; `scope=open` is the agenda:

```bash
curl -H "X-API-Key: $MODELBOX_KEY" -o agenda.md \
  "http://localhost:3000/api/v1/workspaces/<workspace id>/decisions/export?scope=open"
```

The file is a copy made at the time it states, and it holds the email addresses
of the people who took part. Share it as you would share those.

Open **Export artifacts** on the canvas. Tabs:

- **Artifacts** — multi-dialect SQL DDL, a **dbt** project (staging models +
  `schema.yml` with `unique`/`not_null`/`relationships` and `accepted_values`
  tests), and Cube.js. Download individual files or the dbt/Cube project `.zip`.
  The dialect starts as the model's own, or as the first certified one if the
  model's is not an export target (Oracle, SQL Server, MySQL), and you can
  choose another. DDL states composite keys, composite foreign keys, UNIQUE and CHECK
  constraints and, where the dialect has `COMMENT ON`, descriptions. Whatever
  a dialect cannot express is listed as an **export gap** at the top of the
  file, by table and reason — for example a CHECK in Snowflake, which has no
  CHECK constraints, a Snowflake `ARRAY(INT)`, which is written `ARRAY`
  without the type inside it, or a relationship whose columns were never chosen.
  When tables reference each other in a cycle, the foreign key that cannot be
  declared with its table is added by `ALTER TABLE` after every table exists
  (PostgreSQL, Snowflake, Redshift, Databricks); other dialects list it as an
  export gap. For PostgreSQL:
  - SQL Server `money` and `smallmoney` are written as `NUMERIC(19, 4)` and
    `NUMERIC(10, 4)`, which hold them exactly, and `bit` as `BOOLEAN`, with
    the 0 and 1 in its defaults and CHECK constraints written `FALSE` and
    `TRUE`. These are exact, so none is an export gap.
  - `hierarchyid` is written as `LTREE`, and `geography` as PostGIS
    `GEOGRAPHY`, only when the export says the target has that extension
    (`target_has_ltree`, `target_has_postgis`). The file then starts with
    `CREATE EXTENSION IF NOT EXISTS`. Otherwise the column is written as
    `VARCHAR` or `TEXT` and listed as an export gap. Converting stored
    `hierarchyid` values (`/1/3/`) to `ltree` paths (`1.3`) is a data
    migration step, not part of the DDL.
  - An identity column keeps its seed and increment as
    `GENERATED BY DEFAULT AS IDENTITY`. `BY DEFAULT` means a data migration
    can still load existing values, and a source `GENERATED ALWAYS` is
    listed as an export gap saying so. PostgreSQL allows an identity column
    only on `smallint`, `integer` or `bigint`. An Oracle `NUMBER(*,0)`
    identity is therefore written as a sequence default,
    `DEFAULT nextval(...)`, with the same start and increment, and listed as
    an export gap. A column an Oracle trigger fills from a sequence is an
    export gap too, because the trigger is not in the model.
  - A PostgreSQL model's sequences are created at the top of the file, so
    its `nextval` defaults keep working. A default that calls a sequence the
    model does not hold is left out, and a sequence from any other source
    dialect is not created. Each is listed as an export gap.
  - A SQL Server computed column is written as a generated column,
    `GENERATED ALWAYS AS (...) STORED`, where every part of its expression
    translates. The parts that translate are column references, numeric and
    string literals, arithmetic, `ISNULL` (written `COALESCE`) and `CONVERT`
    (written `CAST`). A `+` with a string on either side is written `||`.
    Any other call, such as a user function or a `hierarchyid` method, makes
    the column an export gap that quotes the expression as the file declared
    it. PostgreSQL 16 stores every generated column, so each one is listed
    with a label: `virtual in source, stored in target`, or
    `stored in source, stored in target` for a `PERSISTED` one. The label
    also gives the column's type and how it was chosen. An integer or money
    result keeps its type where the operands make it exact, a string is
    `TEXT`, and any other number is an unbounded `NUMERIC`.
  - A type PostgreSQL does not have, such as a user-defined type the model
    does not define, is written as `TEXT`, without the default's cast to
    it, and listed as an export gap. The linter also reports it on a
    PostgreSQL model. A Snowflake type with a PostgreSQL equivalent is
    translated instead: `TIMESTAMP_TZ` is written `TIMESTAMPTZ`.
  - A SQL Server CHECK whose `LIKE` pattern has a character class, such as
    `[A-Za-z]` (one letter), `[0-9]` or a set like `[ABC]`, is written with
    `SIMILAR TO`, which reads those brackets the same way. PostgreSQL's own
    `LIKE` would read them as literal text. A pattern outside those forms
    (a negated class `[^…]`, an `ESCAPE` clause, or a character `SIMILAR TO`
    treats as special) makes the CHECK an export gap that quotes it. Other
    targets name every such CHECK as a gap.
  - Collation is not in the model. SQL Server's default collations compare
    text case-insensitively and PostgreSQL compares it case-sensitively, so
    each table with a text primary or foreign key, a UNIQUE constraint on
    text, or a `LIKE` CHECK is listed as a `collation` export gap naming
    them. For example, a UNIQUE that refuses `'abc'` beside `'ABC'` in SQL
    Server accepts both in PostgreSQL.

  For **dbt**, choose the warehouse the project will run on. Each staging
  model casts its columns to the types the DDL export writes for that dialect,
  not the types the source declared: an Oracle `NUMBER(4,0)` becomes
  PostgreSQL's `DECIMAL(4, 0)`. Every name that is not lower snake case is
  quoted, in the SQL and in `schema.yml`. A computed column the DDL export
  cannot create is left out. The project is built with `dbt build` in DuckDB
  for the reference models, and in PostgreSQL 16.15 for the four imported
  certified schemas. For other warehouses it is parsed by dbt, not run.
- **Seed data** — synthetic rows as SQL `INSERT`s or CSV, parents before
  children. The rows satisfy every primary key, UNIQUE, foreign key and CHECK
  constraint the model declares, and each column is generated for its type in
  the chosen dialect. A foreign key repeats a real parent row. Where a
  foreign key that may be NULL closes a cycle, or a table references itself,
  it is NULL until a parent row exists. A row whose constraints no values can
  satisfy is left out, and the response says how many (`rows_skipped`). The
  data is synthetic, for loading and testing, not for analysis.
- **Contracts** — **OpenDataContract** YAML, **Apache Avro**, **Protobuf**.
- **Semantic** — Cube.js, **LookML**, **dbt MetricFlow**. A MetricFlow entity
  is one column and has one type, so a table with a composite primary key
  declares a `primary_entity` instead (its key columns that are foreign keys
  still join). What MetricFlow cannot state is an **export gap**, listed at the
  head of `semantic_models.yml` and in `EXPORT_GAPS.md`: a composite foreign
  key (no join), a composite primary key (nothing joins to it by that key), a
  one-column key that is also a foreign key (its join is not stated), a second
  foreign key to the same table or one to the table itself (named after its
  column, so it does not join), and a relationship whose columns were never
  chosen.

  **What is summed.** Numeric columns, money types included, are measures.
  Keys, foreign keys and integer codes are dimensions, never summed: an integer
  with permissible values, a CHECK allowing few values, or a name that reads as
  a code or an identifier (`Status`, `TypeCode`, `RevisionNumber`). A column
  you declare a metric is a measure unless it is a key. In MetricFlow a table
  has measures only once its aggregation time column is chosen.

  **Names.** MetricFlow names are lower snake case, so an imported schema's
  names are written that way (`SalesOrderHeader` as `sales_order_header`),
  and a name that would collide is given its table's name. Each `expr` keeps
  the column's own name. `EXPORT_NOTES.md`, beside the files, lists every
  column that is not summed and why, says how many names were written in
  snake case, and lists each name changed to avoid a collision.

**API:** `GET /api/v1/model/{id}/export?format=…`,
`…/export/contract?format=…`, `…/export/semantic?engine=…`.

## Workflow 6 — Generating data dictionaries

Open **Export artifacts → Dictionary**. Choose a format:

- **Markdown** — per-entity column tables and a relationships table.
- **HTML** — a self-contained, styled documentation page.
- **JSON** — machine-readable metadata; feed it to AI agents or a catalog.
- **CSV** — two files: `data_dictionary.csv`, one row per column with its
  table's fields, and a `<field>_status` column beside each field; and
  `data_dictionary_relationships.csv`.

Every format shows the same fields, read from the model, in this order:
column name, position, type, the type as declared in the source DDL,
nullable, default (in its original text), primary-key position, UNIQUE
constraints (including composite ones), foreign-key target, CHECK
constraints, description, business name, permissible values, unit,
classification, PII, critical data element, authoritative source, and
validation rules (min, max, regex). Each table shows its business name,
description, grain, type, business owner, IT steward and authoritative
source.

**Every field that holds a value shows its status**, and the dictionary's
header counts them: "N of M fields verified, K pending review".

- **verified** — an approver asked, and all three conditions held (below).
- **pending review** — where the value came from is recorded (the DDL, a
  source comment, a named person on a date, or an AI draft), and nobody has
  verified it yet.
- **recorded** — the value is there, but nothing records where it came from
  (values saved before this release, including PII flags).

A field is marked verified only where its attestation says so; apart from
those fields, the word appears only in the header's count and the legend.

### Supplying and verifying dictionary fields

Select a column on the canvas to edit its definition, business name,
permissible values (one per line), unit, classification, critical data
element (not assessed, yes, or no) and authoritative source; select an entity
for its business name, owners and authoritative source. Save the model. A
value you change is recorded as supplied by you, on that date, and is
pending review. A model's synthesis never fills these fields: a business
name or an owner the model guessed would read as fact.

Open **Dictionary** on the canvas to review them: every field that holds a
value, with its status and the "N of M fields verified, K pending review"
count, filterable by table. An **APPROVER**, admin or owner sees a **Verify**
button on each field not yet verified, and a checkbox to verify a selection
with **Verify selected**; a member or viewer sees neither, and the server
refuses them. The API is `POST /api/v1/model/{id}/attestations/verify`. A
field becomes verified only when all three hold:

1. the model was imported from a DDL file and **reconciled**;
2. its **definition** (the column's or table's description) passes the
   ISO/IEC 11179-4 rules a tool can check: it is present, it is a phrase or
   sentence rather than one word, it does not state only what the concept is
   not, and it is not the name restated;
3. its **provenance** is recorded, and it is not an AI draft.

Each field is answered with the three conditions as found, so a field that
stays pending shows what it lacks; the Dictionary panel lists them under
**Verification results**, with the reason a field stayed pending. The rest of ISO/IEC 11179-4 is judgement,
and passing these rules does not claim it. **A verified field returns to
pending when its value changes**, as a model's approval lapses when the model
is edited. Every status change is written to the audit log, which is the
review history.

### The classification scale

Each workspace has one classification scale, least to most sensitive: Public,
Internal, Confidential and Restricted to begin with. A workspace owner or
admin changes it at **Classification** (`/settings/classification`): add,
rename, move and delete levels. Columns refer to a level, not its name, so a
rename changes it everywhere at once. A level any column uses cannot be
deleted; reclassify those columns first. PII type stays a separate field.

The dictionary starts by stating where the model came from. A model imported
from a DDL file that did not reconcile with its source says so at the top, in
every format (in the CSV, in the `source_reconciliation` column), so the
dictionary is not read as describing the source database exactly.

The relationships table lists each relationship's column pairs. A
relationship whose columns have not been chosen is shown as **unresolved**,
so you can see which still need them.

**API:** `GET /api/v1/model/{id}/export/dictionary?format=markdown|html|json|csv`.

## Workspace members and roles

A workspace OWNER or ADMIN manages its members at **Members**
(`/settings/members`): add a person who already has an account on this
appliance, by email; change a member's role; remove a member. Accounts are
created by OIDC sign-in, by SCIM provisioning or on the server with `create-user`
(`docs/OPERATOR_GUIDE.md`, "Add an account"), never here: an email with no account
is refused and the message says so.

The rules, which the server enforces whatever the page offers:

- **No one grants a role above their own.** An ADMIN can grant up to ADMIN and
  cannot make an OWNER.
- **No one changes or removes a member whose role is above their own.** An
  ADMIN cannot demote or remove an OWNER.
- **The last OWNER of a workspace can never be demoted or removed.** Make
  someone else an OWNER first.
- **A removed or demoted member's API keys lose that access at once**: a key
  acts at its creator's role as it is at the moment of each request.
- **Removing someone from a workspace does not close their account.** When someone
  leaves, whoever runs the server deactivates it there (`docs/OPERATOR_GUIDE.md`, "When
  someone leaves").

Adding a member, changing a role and removing a member are each recorded in
the audit log (`MEMBER_ADDED`, `MEMBER_ROLE_CHANGED`, `MEMBER_REMOVED`). The event
names who made the change and whom it was made to. After v1.15.1 it also says whether
the person was signed in or one of their API keys did it, and which key. An account
created on the server with a role is `USER_CREATED`.

**API:** `GET`/`POST /api/v1/workspaces/{id}/members`,
`PATCH`/`DELETE /api/v1/workspaces/{id}/members/{user_id}`.

## Source-to-target mapping

Open **Mapping** on the canvas of the model you are mapping *into*. A MEMBER
or above picks the source model and starts a mapping. The panel lists every
column of the target and its status:

- **mapped**, from one source column, or from several with the transformation
  stated;
- **explicitly unmapped**: a constant, derived, or not yet mapped, each stated
  by a person;
- **pending review**: ModelBox has proposed candidates, and no person has
  decided;
- **silent**: nothing at all, which the document reports as an error;
- **in drift**: its source or target column no longer exists. The entry is
  kept and flagged, never dropped.

The top line reads "N of M target columns mapped, K explicitly unmapped, S
silent", followed by the pending and drift counts. The mapping is complete
only when nothing is pending, silent or in drift.

**Propose mappings** asks ModelBox for candidates. Each shows its **name
similarity** and **type compatibility** scores and an overall **confidence**.
A proposal counts as nothing until a person accepts or rejects it. You can
also write an entry yourself, choosing the kind, the source columns and a rule
in plain language. Every decision records who made it, when, and what was
shown. Decisions need a person signed in, so an API key cannot make one.

**Lineage** on a column shows its sources as they stand now, any drift, and
every decision about it. **Export** gives CSV, Markdown, HTML or JSON, one row
per target column, with the completeness line at the top. The columns cover
the mapping, the target and the source, the transformation and its rule and
logic, joins and filters, lookups, null handling, SCD type, the control and
reconciliation fields, masking, and the classification and CDE carried from
the dictionary.

**Approval.** A complete mapping is approved by an APPROVER who did not shape
it: nobody who created it or decided any of its entries can approve it, an
OWNER included. In a workspace where nobody else could, the one approver can
ask for a single-operator exception, which is recorded, and every export then
says the approval was single-operator. The approval lapses back to draft when
the mapping changes or the schema of either model changes (a table, column,
type, key or constraint), and the export says which; renaming a model does not
lapse it. An approved export keeps the model titles it was approved with, and
notes a model renamed since, for example "(target model since retitled to
Sales orders)".

Approve it in the **Approval** section of the mapping, in the panel or on the
mapping's own page (**Open on its own page**). The section offers **Approve this
mapping** only when the server would accept it from you, and otherwise says why.
Where the single-operator exception applies, you acknowledge first that it is
not an independent sign-off. When an approval has lapsed, a banner says so:
"Returned to draft on 28 December 2026: orders.total changed type (NUMERIC(10, 2) to
INT)", with a link to the change and who made it. If several things changed, it
lists each. For an approval given on v1.14.2 or earlier it names which model
changed and not the column, and says why: that release kept a fingerprint of each
model, not its content. Where the records do not hold the date it says so.

**Mappings**, in the navigation, lists every mapping in the workspace with its two
models and whether its approval holds. For one that has lapsed it says whether the
mapping or one of its models changed; the mapping's own page has the detail. To
start a mapping, open its target model and choose **Mapping** on the canvas.

**API:** `/api/v1/model/{id}/mappings` and `/api/v1/mappings/{document_id}/…`
(the API reference lists every route).

## Suggestions: PII and the aggregation time column

Open **Suggestions** on the canvas. A MEMBER or above chooses **Run the rules**.
ModelBox reads the model's structure (column names, types, the source's
comments and CHECK constraints) and suggests two things:

- **Which columns hold PII**, and of what kind. Each suggestion names the rule
  that made it, the category, the text the category rests on, and what the
  rule read: the column name, the comment or the CHECK, and the type.
- **Which column each table's measures should be aggregated over.** Every date
  or time column of a table with none chosen is a candidate, ranked.

A suggestion is a guess, and the panel shows it as one: "suggested, not
confirmed". It is not part of the model, and no export shows it. Nothing is
ever set by the rules themselves.

**Deciding.** A MEMBER or above accepts or rejects each suggestion. Accepting
writes the value into the saved model as yours, exactly as if you had set it
in the editor, so a PII value accepted this way is **pending review** in the
dictionary. Only an APPROVER can verify it, when the three dictionary
conditions hold. A rejected suggestion is not made again for the same column
and rule. A suggestion whose column is gone is shown as stale, and one whose
field you filled in another way is superseded; neither can be accepted.
Decisions need a person signed in, so an API key cannot make one. Save the
canvas before deciding: a decision changes the saved model, and the canvas
reloads it.

**PII categories** follow the examples of PII in NIST SP 800-122 §2.2 (name;
personal identification numbers such as a social security, passport, driver's
license, taxpayer, patient, financial account or credit card number; address
information, including e-mail; asset information such as IP and MAC
addresses; telephone numbers; personal characteristics such as biometric data;
information identifying personally owned property; and information linked to
an individual, such as date and place of birth), and GLBA's definition of
nonpublic personal information, 15 U.S.C. § 6809(4)(A), for personally
identifiable financial information. The rules carry no accuracy figure: none
is measured, and a suggestion is always a person's to decide.

**The time column.** Each candidate shows a rank and a confidence. The
confidence is a ranking computed from written rules, not a measured
probability: 0.5, plus 0.2 if the column is never NULL, plus 0.2 if its name
reads as a business event (an order, a transaction, a payment). A column
whose name reads as a row-audit timestamp (`ModifiedDate`, `created_at`,
`updated_at`, a row version) stays in the list, flagged **likely an audit
column**, at 0.1. Until a person accepts one, the table declares no measures
in a semantic-layer export; once accepted, it does.

**Adding your own PII rules (operators).** Set `PII_RULES_PATH` on the backend
to a YAML file of client rules, mounted read-only into the container. Each rule
has a `name` starting `client.`, a `category` (a built-in one, or your own with
a `label`), an `anchor` naming the policy or text it rests on, a `signal`
(`name` or `comment`), the `phrases` it looks for and the column `types` it
applies to (`text`, `numeric`, `temporal`, `binary`). A file that does not
validate stops the backend at start-up, with the reason, rather than being
ignored.

```yaml
version: 1
rules:
  - name: client.member_number.name
    category: MEMBER_NUMBER
    label: Credit union member number
    anchor: Data policy DP-7, section 3
    pii_type: FINANCIAL_ACCOUNT
    signal: name
    phrases: ["member number", "member no"]
    types: [text, numeric]
```

**API:** `GET`/`POST /api/v1/model/{id}/suggestions`,
`POST /api/v1/model/{id}/suggestions/{suggestion_id}/accept` and `/reject`.

## Workflow 7 — CI/CD integration via API keys

Automate ModelBox from pipelines and agents.

1. Go to **API keys** (`/settings/api-keys`).
2. **Generate key** with a name. Copy the `mb_live_...` secret shown **once**.
3. Store it as a CI secret. Send it as an `X-API-Key` header — no interactive
   login. The key acts as its creating user, but only in its own workspace and
   only up to its cap: VIEWER unless a higher cap was chosen at creation via the
   API (`role_cap`), never above the creator's own role, and never above the
   creator's role *today*. A key cannot create keys. Revoke anytime from the
   same page.

```bash
# Example: export a data contract in CI
curl -H "X-API-Key: $MODELBOX_KEY" \
  "http://modelbox.internal:3000/api/v1/model/$MODEL_ID/export/contract?format=avro"
```

**API:** `POST /api/v1/auth/api-keys`, `GET /api/v1/auth/api-keys`,
`DELETE /api/v1/auth/api-keys/{id}`.

---

## Roles & access

Workspaces are multi-tenant with `OWNER > ADMIN > MEMBER`. Members synthesize and
edit models; ADMIN+ manage connectors and API keys and delete models. See the
[API Reference](API_REFERENCE.md) for per-endpoint requirements.

## Learn by doing — ModelBox Trainer

The **Trainer** (`/trainer`) teaches modeling with a Socratic tutor,
"Spot the Flaw" challenges, and auto-graded rubrics — and can load Requirements
Library scenarios straight into the sandbox.
