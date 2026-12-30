# ModelBox AI — v1.15.0 Release Notes

**Tag:** `v1.15.0`, on `main`, published by the gated release workflow  ·
**Carries:** Sprint 11, pull requests #56 to #62 and the release preparation  ·
**Supersedes:** v1.14.2  ·  **Upgrade:** two migrations, run by the appliance on
start. No required configuration change; read "Compatibility" first.

**This release puts the review work on screen.** Up to v1.14.2, a decision was
made and a mapping approved through the API. Now the people who answer for a model
do both in the browser, and the home page shows what still stands between each
model and a final export.

---

## What you can do now

**Settle a question about the data, and show later why.** Someone opens a question,
such as what identifies a member after a merger, and says which tables and columns
it governs. People propose an answer, cite evidence, name the domain owner and
decide, each from the decision's own page. For a blocking question, someone who did
not shape the answer signs it off. The whole history exports as one document
(PL-031, PL-032, PL-039).

**Run a workshop from the open questions.** One export lists the workspace's open
decisions, blocking first, then oldest (PL-039).

**Approve a source-to-target mapping, and find out when the approval stops
holding.** An approver approves it on the mapping's page. If a table it covers
changes, the approval lapses, and a banner names the column, what changed, the date
and who changed it, with a link to it (PL-034).

**See what needs attention first.** The home page shows approvals that lapsed, open
blocking questions and schemas that drifted, each with its reason and a link; the
work's five steps with live counts; and, for each model, whether an export of it
would be final or a draft, and why.

**Bring in a schema export that also holds rows.** The import keeps the definitions
and lists the other statements by kind, line and table. It keeps no value of a row,
in the report, the database or the log (PL-041).

**Be stopped before you send rows to an AI provider.** Requirements for a draft,
the options of a transform and a tutor conversation are checked first. If the text
holds SQL that carries rows, it is refused, and the message says what was found and
on which line. The check does not recognise data in another form, such as CSV, JSON
or a value in a sentence (PL-041).

**Show a reviewer the evidence.** One script installs a fresh ModelBox with AI off,
runs an invented credit-union merger through it, and writes the documents that
answer six questions a buyer asks, with an index that states what each one does not
show. It runs on a build of your checkout, or on the published images, named by
digest (PL-040).

**Read who exported what.** Every export is in the audit trail before its file is
sent, and an ADMIN reads the trail on a page of its own.

Separation of duties has three limits: people are compared by account, model
sign-off is not subject to separation of duties, and a single-operator exception
exists. Every export label says so.

---

## Compatibility

**(a) Text with SQL rows is refused before it reaches a provider.**
`POST /jobs/synthesize`, `POST /model/synthesize`,
`POST /model/{id}/transform-paradigm` and `POST /trainer/socratic/step` answer
`422` if the text holds an `INSERT`, `REPLACE INTO`, `UPDATE` or `COPY … FROM`
statement, a `VALUES` list, rows written as `SELECT`, or a query that compares a
column with a literal. A script that sends a whole schema dump as requirements text
will see this: import the file instead. **Literals in a definition are allowed**: a
default, the values a `CHECK` or an `ENUM` permits, a partition's bounds, a comment,
the filter of a view or an index. They are rules of the schema, the same for every
row, and an import keeps them too. A job already queued when you upgrade is checked
before it is sent.

**(b) A provider's redirect is no longer followed.** It counts as a refusal, and the
next provider in the task's chain is tried, if there is one. If you set a `base_url`
in your router file, it must be the provider's own address.

**(c) With `DISABLE_AIOHTTP_TRANSPORT` set, no AI task runs**, because its requests
could not be counted. The task's message, `/health` and the start-up log name the
variable.

**(d) Snowflake DDL, dbt and migration scripts write timestamps as
`TIMESTAMP_NTZ`, `TIMESTAMP_LTZ` and `TIMESTAMP_TZ`.** A script that compares
exported files will see it. A structured type that loses its element types, such as
`ARRAY(INT)`, is now a named export gap.

**(e) Every export label has one more line**, the limits of separation of duties.

**(f) An export or a model comparison is refused with `503` if its audit event
cannot be written.**

**(g) Comparing or exporting a model with no tables answers `409`** and names the
model. It was a plain server error.

**(h) The page that drafts a model is `/synthesize`.** It was on the home page.

---

## Upgrading

1. **Take a backup.**
2. **Check your router file** if you keep your own: (b) above.
3. **Check out `v1.15.0` and start the appliance as before** (`up --build -d`,
   README "Quick start"), or run the published v1.15.0 images (README "Releases").
4. **The migrate service upgrades the database on start**, then exits; the backend
   starts after it.

   | Migration | What it does |
   | :-- | :-- |
   | 0035 | Admits the audit action `RECORDS_EXPORTED`: decisions or an audit trail were exported. |
   | 0036 | Admits the audit action `PROMPT_REFUSED`: text for an AI provider was refused. |

5. **Import again any file that held rows**, if its import report should hold none
   of their values. A report saved by an earlier release is not rewritten. Then
   delete the earlier model.

### The published images

Both were published by the gated release workflow (run 52552584840) from the tagged
commit, `633d175`, and are named here by digest, because a tag can move:

```text
ghcr.io/emkwambe/modelbox-backend@sha256:15ec018132b1abc5713b8229932041569bdbd8c0c7548a9b2b779331a664b111
ghcr.io/emkwambe/modelbox-frontend@sha256:7ac3d8990c03e8c9c66f9a785da4fc07c30d4ab2d215bde26aad52c55bab7a94
```

Verify Release run 52553520364 pulled them on a machine that had not built them, ran
the appliance's tests on them, and built the evidence pack from them.

## Rolling back to v1.14.2

Tested in CI on every change (`tests/blackbox/test_rollback.py`): the database is
taken to v1.14.2's migration head, `0034_synthesis_job_provider`, and v1.14.2's
published images start on it, report healthy, and read a decision, a model, an
approved mapping, a synthesis job with its providers and both new audit events.

Nothing is lost: every decision, exception, mapping, approval, job and audit event is
as it was. With the application stopped, run this release's downgrade, then check out
the `v1.14.2` tag, keeping the same `.env`, and start the appliance:

```bash
docker compose --env-file .env -f docker/docker-compose.appliance.yml \
  stop modelbox-ui modelbox-backend modelbox-worker
docker compose --env-file .env -f docker/docker-compose.appliance.yml \
  run --rm --no-deps modelbox-migrate python -m alembic downgrade 0034_synthesis_job_provider
```

v1.14.2 has no screens for decisions and mapping approval, and does not check text
for a provider: what is typed or pasted is sent as written.

---

## Known limits

- **The check on text for a provider recognises SQL and nothing else.** Data as CSV,
  JSON or a value in a sentence is sent. A comment can hold anything, so it is not
  checked for data. The names of a saved model's tables and columns, which a transform and the tutor send, are not checked. The check also
  refuses a function whose body has an `INSERT`, even though it holds no row.
- **Some acts on a decision have no screen**: commenting, recording what someone
  else said, withdrawing evidence, superseding a decision and the others PL-031
  lists go through the API.
- **Once a decision is open, it cannot be made blocking**, and nothing can be added
  to what it governs. Open another question.
- **An approval given on v1.14.2 or earlier names only the model that changed**, not
  the column, when it lapses.
- **A drift report is not kept, only its counts.** Compare the file again to read it.
- **The evidence pack's schemas are invented and small**, three tables each.
- **The default models were not run again for this release.** Each was looked up on
  its provider's pages on 2026-12-29. OpenAI's default, `gpt-6-luna`, has been
  tried on synthesis only.
- The full list is `docs/OUTSTANDING_ISSUES.md`, and the other limits in the v1.14.2
  notes still apply.
