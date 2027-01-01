# ModelBox evidence index

One scenario, a credit-union merger, run from start to finish on a freshly
installed ModelBox with AI switched off. Each row is a question a buyer or a
reviewer asks, the file that answers it, the
[Proof Log](https://github.com/emkwambe/modelbox/blob/main/modelbox-ai/docs/marketing/PROOF_LOG.md)
entry with the tests behind it, and what the answer does not cover.

**Both schemas are invented.** "Example Legacy CU" is the credit union being merged
in, and "Example Core CU" is the continuing credit union's target. We wrote them
for this pack. They describe no real institution or product, and hold no
institution's schema or data.

The links open in the folder a run produces, where a copy of this page sits
beside the artifacts. [CHECKS.md](CHECKS.md) lists what that run checked, and
the ModelBox version it ran on. [IMAGES.md](IMAGES.md) names the images it ran:
published ones by their digest, or ones built from a checkout.

| # | Question | Artifact | Proof Log | What this does not show |
| :-- | :-- | :-- | :-- | :-- |
| 1 | Is this mapping complete, and is it still right after the tables changed? | [the mapping](03-mapping/mapping.md) ([CSV](03-mapping/mapping.csv), [JSON](03-mapping/mapping.json)); [with one column silent](03-mapping/with_one_column_silent.md), when its approval [is refused](03-mapping/incomplete_mapping_refused.json); [its approval, before and after each change](04-approval/before_and_after.md), from the exports [approved](04-approval/1_approved.md), [after a type change](04-approval/2_after_the_type_change.md), [approved again](04-approval/3_approved_again.md) and [after a retitle](04-approval/4_after_a_retitle.md); [the author's own approval, refused](04-approval/own_approval_refused.json) | PL-029, PL-034 | The mapping's rules are stated, not run against data. The approval lapses when the documented model changes, not when a database does: comparing the two is question 4. |
| 2 | Why was this decided, by whom, and on what evidence? | [the decision's history](02-decision/decision_history.md) ([JSON](02-decision/decision_history.json)); [the author's own sign-off, refused](02-decision/own_sign_off_refused.json); [the open decisions, before the sign-off](02-decision/open_decisions_agenda.md) | PL-031, PL-032, PL-039 | Separation of duties has three limits: people are compared by account, model sign-off is not subject to separation of duties, and a single-operator exception exists. The export is a copy, and is not signed. |
| 3 | What does this database actually contain? | the import reports of [Example Legacy CU](01-import/example_legacy_cu_import_report.md) ([JSON](01-import/example_legacy_cu_import_report.json)) and [Example Core CU](01-import/example_core_cu_import_report.md) ([JSON](01-import/example_core_cu_import_report.json)); [a file with one unreadable statement, named by line](01-import/unreadable_statement_import_report.md) ([JSON](01-import/unreadable_statement_import_report.json)) | PL-018, PL-019 | Counts are compared, not every value. An import keeps the schema and passes over a file's rows (PL-041), so this says nothing about the quality of the data. |
| 4 | Has what is deployed drifted from what is documented? | [the drift report](05-drift/drift_report.md) ([JSON](05-drift/drift_report.json)) | PL-022 | It compares the documented model with an export you supply; ModelBox does not watch the database. A renamed column is reported as one removed and one added. |
| 5 | Is this deliverable final, or a draft? | [what each export said about itself](06-exports/labels.md), from the exports [with a decision open](06-exports/draft/), [after the model changed](06-exports/changed_since_approval/) and [signed off](06-exports/final/) | PL-033 | dbt's `.sql` files cannot carry the label, and its `schema.yml` does. SQL Server is not an export dialect, so these are PostgreSQL. Whoever edited a model may approve it. |
| 6 | What left our network? | [the egress ledger, empty](07-egress/egress_ledger.json); [the two AI controls, read from the running services](07-egress/configuration.json); [an AI request, refused](07-egress/ai_request_refused.json) | PL-008, PL-009, PL-010 | The ledger records requests to AI providers, not every network connection. The machine this ran on was not itself cut off from the internet. |

## How it was run

* **Through the API,** not the screens, so that each step can be rerun exactly.
* **Two people**, with an account each. The one who writes the mapping and
  proposes the decision is the workspace's owner, so what is refused is refused
  to its highest role. ModelBox has no page that creates accounts. After v1.15.1 the
  second account is made on the server, with `create-user`. For v1.15.1 and earlier it
  was written to the database, and then added to the workspace.
* **The schemas are small**, three tables each, and simpler than a real core
  system. PL-018 names the larger public schemas the import is tested on.
* **"Genuine export" in an import report is about the dialect, not the file.** It
  means ModelBox's import of that dialect is tested on real exports. These two
  files were written by hand, in the layout those tools write.
* **AI is not shown.** It was off, and nothing here depends on it.

## Run it yourself

From a fresh clone, with Docker and Python 3:

```bash
sh modelbox-ai/evidence/run_evidence.sh
```

It builds ModelBox, starts it with AI off, runs the seven steps, writes this
folder and removes the appliance. A demonstration that no longer holds stops it
with the step's name. ModelBox's own build runs it on every change, and fails if
it does.

To run it on a release's published images, and build nothing, check out that
release's tag and name both images by digest:

```bash
EVIDENCE_BACKEND_IMAGE=ghcr.io/emkwambe/modelbox-backend@sha256:… \
EVIDENCE_FRONTEND_IMAGE=ghcr.io/emkwambe/modelbox-frontend@sha256:… \
  sh modelbox-ai/evidence/run_evidence.sh
```

A tag in place of a digest is refused, because a tag can move. The run stops if a
service is not running the image you named.

The images published for v1.15.1 are:

* `ghcr.io/emkwambe/modelbox-backend@sha256:4a626fd913b6d334865884e1dd4f10980e44a2165fd01a41f87d123d00395ba4`
* `ghcr.io/emkwambe/modelbox-frontend@sha256:3fed959d26eba24cde3e37f680870605029b37d81119410b8f399ce4b9edd62d`

This scenario passed on them in ModelBox's Verify Release run 52797028837. For the
images behind the copy you are reading, see [IMAGES.md](IMAGES.md).
