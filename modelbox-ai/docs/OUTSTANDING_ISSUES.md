# Outstanding issues

**As of 2027-01-01, for v1.15.2, which is not released yet.** The latest release
is v1.15.1, tagged at `826803c`, published by the gated release run 52796181192
and verified on the published images by Verify Release run 52797028837. "Releases
after v1.14.2" below means v1.15.0 and later. Companion to
`BUILD_EVIDENCE_REVIEW.md`, which argues the evidence; this one is the list.
The previous edition was written on 2026-09-03 on `sprint/6-product-experience`;
entries that have not been re-measured since say so rather than being carried
forward as current.

Every entry names where it is recorded in the tree, so nothing here depends on
remembering a conversation. Ordered by kind, not priority.

---

## 1. Register criteria not met

| id | state | what is missing |
|---|---|---|
| **D10** | **open, two ways** | The cloud half **ran and failed** (2026-09-03, 12 calls, both models FAIL on all three F1 axes). The **local half has never been attempted**. Since 2026-09-28 (decision 4) no surface makes a quality claim for generated models: they are a first draft a modeller reviews, the 0.80 / 0.70 / 0.60 gate is retired as uncalibrated, and THRESHOLD_VERSION 2 is a tracked metric with no pass/fail claim. A new gate is set only against a cited, published baseline. |
| **G8** | **NOT MET** | Re-specified 2026-09-28 to OIDC end to end (decision 5). Server verification is done and tested; the UI login flow is not built (moved out of Sprint 9, and planned after the modelling work), so a SCIM-provisioned user without a local password cannot sign in. SAML 2.0 is added on a pilot's demand. |
| **F1** | **partial** | Last measured 2026-09-03: colour **22 literals remaining of 332**, type **253 of 254 remaining**, blocked on the type-ramp weights decision (§3). Not re-measured since. |
| **F2** | **4 screens of 8** | Last assessed 2026-09-03: four screens still hand-roll state. Not re-assessed since. |
| **F4** | **no evidence of any kind** | Last assessed 2026-09-03: no test, no 500-entity fixture, no benchmark. Not re-assessed since. |
| **F6** | **MET at a stated breadth** | Token layer only. The remaining colour literals sit outside every contrast assertion by construction, so the WCAG claim does not cover rendered screens. Listed so the limit is not forgotten. |
| **H1, H3** | **deferred, no date** | Trainer work is deferred (2026-09-29); the register's sprint column says so. |

Met and not at issue: D8 (failover classification, through the real
Instructor client), F3, F5, F7, G9 (SCIM), G10 (RBAC) and G11 (audit export),
both MET 2026-09-28 against black-box evidence, and G12 (tested restore).

---

## 2. Open defects with a failing test behind them

These are strict `xfail`s — they turn the suite **red** the moment they are
fixed and the marker is not removed, so the inventory cannot silently overstate
progress.

| where | defect |
|---|---|
| `test_conformance_metric.py` | **A total rename scores 0.000.** A model identical to gold in every entity, type, key and relationship, differing only in vocabulary, is scored as having produced nothing. |
| `test_metric_negative_controls.py` | **F1 is insensitive to deletion on large graphs.** Dropping 2 of 12 entities from the AML model scores entity F1 **0.909**; the same proportional loss on a three-entity graph scores 0.500. |
| ~~`test_suggestions_api.py`~~ | ~~**SQL Server `money` columns are not measures in a semantic-layer export.**~~ **Fixed in Sprint 9 Step 5a.1:** the semantic exporters read the shared type family, so money types are numeric, and keys and integer codes are not summed; the test is a regression test now, and `test_semantic_measures.py` carries the evidence. |

**The fidelity harness's non-preview burn-down is empty.** On `main`'s CI run
36519786048 the harness reported 276 passed, 5 skipped, 22 xfailed, and every
one of the 22 is marked `preview`: 18 are the BigQuery, ClickHouse and
Databricks grammar cases (H3/Q4, labelled Preview and not scheduled for repair)
and 4 are LookML (M3). B6, H11, H12 and M14, open on 2026-09-03, no longer
appear. **Since Sprint 9 Step 5a.1 the 4 LookML cases pass** (M3 fixed: no
semantic exporter sums a key or a foreign key), so 18 preview xfails remain.

---

## 3. Decisions blocking work

Each of these is a judgement call, not a task. Nothing proceeds on them without
an answer. Unchanged since 2026-09-03 except where marked.

| decision | blocks | the tension |
|---|---|---|
| **Type-ramp weights** | 253 F1 conversions | The ramp has to be settled before 20 files can be converted mechanically. |
| **Violet palette entry** | the last 16 colour literals | They are a brand colour with no token. Either the palette gains an entry or the criterion narrows. |
| **Playwright, or a narrowed F4** | all of F4 | A 500-table benchmark needs a browser harness; the alternative is stating the measured ceiling. **Changed 2026-09-29:** the harness now exists (`e2e/`, Playwright in the required Engagement Journey check), so the benchmark could be built on it; no benchmark is built, and the choice between the two remains open. |
| ~~**SAML for G8**~~ | — | **Decided 2026-09-28** (decision 5): G8 is OIDC end to end; SAML on a pilot's demand. |
| **Severity-ordered repair gate** | nothing; it is a live behaviour question | Ordering on `(errors, warnings)` would accept trading a `DANGLING_REF` for two `MISSING_PK`s. It also makes the gate **more permissive**, and `test_a_repair_that_trades_one_defect_for_two_is_discarded` exists because the opposite was decided deliberately. See `synthesis_engine.py`. |
| **Normalising the lint gate** | nothing yet | `lint_delta_per_entity` is reported; the **gate still uses the raw count**. Switching it is a `THRESHOLD_VERSION` change, and it would move the score in the flattering direction, so it must be argued on its own terms. |
| **Scaling `MIN_ENTITY_F1`** | the xfail in §2 | Fixing deletion-insensitivity means changing a threshold that was fixed before the first provider call. |
| **Embeddings for the matcher** | closing the total-rename defect | The cheap structural alternative was built, measured and rejected. Identifier normalisation, IDF weighting and Hungarian assignment need no embeddings and should be tried first. |

---

## 4. Known-wrong things not yet fixed

| issue | why it matters |
|---|---|
| **The conformance harness bypasses the product.** `run_provider_conformance.py` calls the gateway directly; `SynthesisEngine.synthesize()` runs four steps and the harness runs one. The next D10 measurement runs through the product pipeline (`build_graph`). | Every existing D10 number describes a bare model with a good prompt, not this product. |
| **`test_conformance_sends_the_prompt.py` is too narrow.** It asserts an argument at a call site; the call site itself is not the product's entry point. | The guard written to stop this class of error did not stop the next instance of it. |
| ~~**Our thresholds were never calibrated.**~~ | **Resolved 2026-09-28** (decision 4): the gate is retired; a new one is set only against a cited baseline. |
| **`aml-financial-crime` produces substantive errors.** +1.1 findings per entity on both models, including `CYCLIC_FK` and unmarked `PII_EXPOSURE`. | Unmarked PII in an AML schema is the most expensive thing this product can get wrong. |
| ~~**Three pre-existing lint errors** in `backend/scripts/refresh_dbt_packages.py`.~~ | **Resolved:** Ruff runs over the whole backend as a required check, green on `main` (run 36519786048). |
| **The repair pass never fires.** Across 48 draws, zero of its six target codes occurred. | It addresses failures this model does not make. |
| **`PII_EXPOSURE` is unaddressed and recurring.** 18 of 48 draws, 10 of 10 on AML. | A **flagging** pass that surfaces suspected PII for a human to confirm is not ruled out by the argument that classification is the user's decision. **Since Sprint 9 Step 4** such a pass exists: suggestions from named rules, which a person accepts or rejects (user guide, "Suggestions"). Whether it reduces this lint finding on generated models has not been measured. |
| **`agg_time_column` is discarded on nearly every fact table.** The model points it at an INTEGER surrogate date key; the schema requires a date/time type. | The semantic-layer export loses its time dimension. |
| **The reference-free instrument is severity-blind.** `findings_per_entity` weights a missing description equal to unmarked PII. | The same defect as the raw-count problem, one level up. |
| ~~**`EntitySchema.entity_type` defaults to the enum member, not its value.** A model whose entities omit the field is persisted as `"EntityType.TABLE"` and fails to reload.~~ | **Resolved in Sprint 8 Step 3** (PR #19): the default is validated into its value, the repository stores enum values, and migration 0025 repairs rows stored as enum names and lists each (`test_a_provider_response_without_entity_type_saves_and_reopens`). |
| **`users.email` has a redundant index.** Migration 0002 created both `uq_users_email` and a plain `ix_users_email`. | Harmless but wasteful; removing it needs a new migration. |
| ~~**The migration diff can report a rename that did not happen.** `POST /model/diff` paired columns by `stable_id` before name, but each saved model numbers its columns from 1, so two separately saved models of one table shared ids on different columns.~~ | **Resolved in Sprint 8 Step 6:** columns are paired by internal id only between versions of the same model and by name otherwise; an uncertain rename is a removal plus an addition, and the migration and the diff panel say what data each drop destroys (`test_the_diff_endpoint_never_renames_across_separately_saved_models`). |
| **Snowflake import is not certified.** Its only fixture is written from Snowflake's `GET_DDL` documentation, and it fails by name on a HYBRID TABLE; while that stands, a test keeps Snowflake import uncertified on every surface (`test_nothing_calls_snowflake_import_certified_while_its_fixture_is_documentation_derived`). | A client on Snowflake gets an import that is tested against documentation, not against the tool's real output. A genuine export is needed. |
| **Conversion findings are not shown on the canvas.** Migration 0025 lists, per model, what it could not convert exactly, and the API returns it with the model (`conversion_findings`); the canvas does not display it. | An owner upgrading from v1.11.x must read it from the API or the database (the v1.12.0 notes give the query). |
| ~~**A rollback below migration 0030 loses every mapping and keeps the decisions record.**~~ | **Carried into the v1.13.0 release notes** ("Rolling back to v1.12.0"), where the rollback test (`test_rollback.py`) asserts it by SQL. 0030's downgrade drops the mapping documents, entries and proposals and keeps `mapping_decisions`; upgrading again adopts it (`test_0030_downgrade_keeps_the_decisions_and_a_re_upgrade_adopts_them`). |
| ~~**A rollback below migration 0031 loses every suggestion, and clears the PII types the earlier release cannot read.**~~ | **Carried into the v1.13.0 release notes** ("Rolling back to v1.12.0"), asserted by `test_rollback.py`. A newer PII type is cleared with `is_pii` kept, a verified field returns to pending with an audit event, and each is listed (`test_0031_downgrade_clears_only_the_newer_pii_types_and_lists_each`). |
| **A rollback to v1.11.1 loses this release's data.** The downgrade is tested (`test_rollback.py`), and what it deletes is listed in the v1.12.0 notes: composite keys beyond the first pair, multi-column constraints, dictionary fields and every field status. | Stated so a rollback is a decision taken knowing the cost, after a backup. |
| **Three computed columns are not exported.** A PostgreSQL DDL export writes a SQL Server computed column as a generated column where its expression translates. Seven of AdventureWorks' ten are written that way (`test_generated_columns`, `test_generated_columns_on_postgres`), each labelled as stored in the target. The other three are named export gaps that quote their expressions: two call the `hierarchyid` method `GetLevel()`, and one calls a user function (`dbo.ufnLeadingZeros`) that the model does not hold. Other targets name every computed column as a gap. | Those three columns' definitions are not in the export, and a column that SQL Server computes on read is stored in PostgreSQL. |
| **Collation is not captured.** The importer does not record a column's collation. SQL Server's default collations compare text case-insensitively and PostgreSQL's default compares it case-sensitively. A PostgreSQL export of a SQL Server model therefore names a `collation` export gap on each table with a text key, a UNIQUE constraint on text, or a pattern CHECK: 16 of AdventureWorks' 71 tables (`test_sql_server_text_comparisons_are_a_named_collation_gap_in_postgres`). Capturing collations and mapping them to PostgreSQL's ICU collations is in the backlog. | The difference runs both ways: a UNIQUE on a case-insensitive column refuses `'abc'` beside `'ABC'` in SQL Server, and PostgreSQL accepts both; a pattern or `=` comparison can be stricter in PostgreSQL. |
| **A type word borrowed from another dialect is not flagged outside PostgreSQL and DuckDB.** Only those two have a type list checked against the engine (`test_the_postgresql_types_are_the_ones_postgresql_has`, `test_the_duckdb_types_are_the_ones_duckdb_has`). In BigQuery, MySQL, Redshift, Databricks and ClickHouse models an invented name is refused, but `VARIANT`, for example, is not. Oracle and SQL Server names are warnings only. | Such a model lints clean and exports a type its database refuses. |
| **An unknown function in a default or a CHECK is not flagged**, in any dialect, and a CHECK is not translated from Snowflake. | The same: clean in the linter, refused by the database. |
| **Under separation of duties, people are compared by account.** One person with two unlinked accounts counts as two. Model sign-off is not subject to separation of duties, and a workspace with one approver can use a recorded single-operator exception. | It is a process control. One account per person is for the organisation's identity provider to enforce. |
| **Some acts on a decision have no screen.** Up to v1.14.2 that is all of them, and mapping approval too. After it, the Decisions pages and the mapping page cover reading, proposing, citing evidence, naming the domain owner, deciding, signing off, exporting and approving, and since 2026-12-29 opening a decision (`test_workspace_actions.py`). Commenting, recording what someone else said, confirming it, withdrawing evidence, assigning, turning `blocking` off, superseding and the others in PL-031's list are done through the API. | A workshop can be run on screen by people who each sign in. Recording an answer on behalf of someone who does not needs the API. |
| **Once a decision is open, it cannot be made blocking, and nothing can be added to what it governs.** No route does either. | The page that opens one says so. Another question can be opened instead. |
| **Import reports saved by v1.14.2 or earlier are not rewritten.** Since 2026-12-29, for later releases, an import keeps none of the values in a file's rows (PL-041). A report saved before that stays as it was saved. | If an earlier file held rows, import it again and delete the earlier model. |
| **A drift report is not kept, only its counts.** The deployed schema's file is read in memory and not saved. | The home page and the Drift page show the latest counts. To read each difference again, compare the file again. |
| ~~**A model with no tables cannot be compared.** Deleting every table on the canvas and saving leaves one, and a comparison with it answers with a plain server error (500). Found 2026-12-29 by a test; the fault is older.~~ **Struck 2026-12-29**, for releases after v1.14.2: comparing or exporting one answers `409` and names it (`test_comparing_a_model_with_no_tables_says_so`, `test_exporting_a_model_with_no_tables_says_so`). | Add a table, or delete the model. |
| **The check on text for an AI provider recognises SQL and nothing else** (PL-041). Data as CSV, JSON or a value in a sentence is sent as written (`test_the_limit_data_that_is_not_sql_is_not_recognised`). A comment can hold anything, so it is not checked for data. The names of a saved model's tables and columns, and a drafted model sent back for repair, are not checked. | A person must still leave data out of what they type. |
| **The same check can refuse text that holds no client's data**, such as a function whose body has an `INSERT`. Of the schema files in the tests, one is refused for that (`test_real_schema_files_and_the_shipped_requirements_pass`). | Import the file, or take the function out. |
| ~~**A meeting agenda of open decisions is not built.**~~ **Struck 2026-12-27**, for releases after v1.14.2: the decision export with `scope=open` is the agenda (`test_an_agenda_lists_only_open_decisions_blocking_first_then_oldest`). | ~~Open decisions can be listed through the API, one workspace at a time, not exported as a document.~~ |
| ~~**Two acts on one decision at the same moment can hold the same place in its history.** An event's place is counted when it is written, without a lock on the decision for the acts that do not settle it.~~ **Struck 2026-12-29**, for releases after v1.14.2: every act takes the decision's lock before it reads (`test_every_act_takes_the_lock_before_it_looks`, `test_two_comments_at_once_take_two_places`). | Where v1.14.2 or earlier recorded two in one place, both events are kept, and an export orders them by their time and then their ID. |
| **A completed synthesis linked to no model was reported once and has not been reproduced.** Two consecutive jobs in one worker each link to a stored model (`test_two_consecutive_jobs_in_one_worker_both_complete_on_the_real_ledger`). The one known way to lose the link is deleting the model afterwards, by design. | It stays open until it is reproduced or explained. |
| ~~**The home page does not link Import, Mapping or Drift.**~~ **Struck 2026-12-29**, for releases after v1.14.2: the navigation on every page links each page a person can start from (`SideNavigation.test.tsx`). | ~~They are reached by address or from the canvas.~~ |
| **A rollback to v1.13.0 loses each synthesis job's provider fields, and that release does not lapse a mapping approval.** Asserted by v1.14.0's `test_rollback.py` and stated in the v1.14.0 notes. Every decision, exception and approval is kept. | On v1.13.0 a mapping edited after its approval still reads `approved`. |
| **Only the kept-table checks of the rollback test have negative controls.** They have been seen to fail on a downgrade that drops a kept table and on one that changes a kept table's rows (`test_rollback_control.py`). The checks made after the previous release's images start have not been seen to fail. | Those later checks pass in CI, but nothing shows yet that they would catch a fault. |
| ~~**One egress ledger row can cover up to four requests.** A request sent again after a 429, a 5xx, a timeout or a lost connection stays on its attempt's row. PL-008 states it, and the claims guard bars wording that says otherwise.~~ **Struck 2026-12-27**, for releases after v1.14.2: each request is an attempt of its own (`test_every_resend_is_an_attempt_of_its_own`). | ~~The ledger shows every prompt sent and where, and is not a count of requests. A row for each resend is planned.~~ Rows written by v1.14.2 or earlier keep the limit. |
| **For an Ollama provider, a library looks up the model's details outside the ledger.** The request holds the model's name and no prompt (`test_the_lookup_the_ledger_does_not_hold_carries_no_prompt`), and goes to `OLLAMA_API_BASE` or `localhost:11434`, not to the router file's address (PL-008). | Set `OLLAMA_API_BASE` to your Ollama server if it is not on `localhost`. |
| **A Snowflake structured type loses its element types in the DDL export.** `ARRAY(INT)` is written `ARRAY`, `OBJECT(a INT)` is written `OBJECT`, and `MAP(VARCHAR, INT)` is written `MAP`. Strict expected failures in `test_snowflake_type_round_trip.py` hold the three cases. | The file names each one as an export gap, and the linter warns on a Snowflake model (`test_a_structured_type_that_loses_its_types_is_a_named_gap_and_a_warning`). Restore the element types by hand: Snowflake documents `MAP` only with its key and value types. |
| ~~**When a provider call fails, a paradigm transform or a tutor turn answers with a plain server error (500).** A synthesis job says what failed and what to check; these two do so only for `DISABLE_AIOHTTP_TRANSPORT` (`test_a_feature_that_answers_in_the_request_names_the_variable`).~~ **Struck 2026-12-29**, for releases after v1.14.2: each says what failed and what to do next (`test_a_failure_is_answered_in_plain_words`). | The backend log names the failure, and the egress ledger holds each attempt. |
| **The OpenAI default has been tried on synthesis only.** `gpt-6-luna`, the default from v1.14.2, completed seven syntheses, with its reasoning turned off. It left the currency out of three of the five whose requirement did not state it (PL-036). Up to v1.14.1 the default is `gpt-4o`, which shuts down on 2027-01-14 (`docs/RELEASE_CHECKLIST.md`). | Paradigm transformation and the trainer ask in the same way and have not been tried with it. From 2027-01-14 an OpenAI key needs v1.14.2 or another `default_model`. |
| **No model from DeepSeek or Moonshot has been tried.** Both left the shipped router in v1.14.2, because the models it named are no longer offered. README "Adding a provider" adds one back, and a test runs that example with the provider client replaced. | An operator who adds one is the first to try its model. |
| **`claude-sonnet-5-6` cannot be used.** It refuses a forced tool call, which is how the gateway asks for a structured answer. | The default stays on `claude-sonnet-5`, retired no sooner than 2027-06-30. |
| **A provider that never answers can hold a job for 12 minutes**: four requests of 180 seconds. The page that asked stops waiting after 5. | The job goes on, and its page or the API shows how it ended. |
| **A person cannot change their own password in the product.** From v1.15.1 an operator replaces a forgotten one on the server (`reset-password`, PL-042); up to v1.15.0 nothing does. | Someone who knows their password and wants another has to ask the operator. |
| **A password reset's audit event does not say who ran it**, only the account and the time (PL-042). | The appliance cannot know who is at the host. The operator keeps that record. |
| **v1.15.1 and earlier cannot deactivate an account, or open one again.** After going back to v1.15.1, an account that was deactivated stays closed: every request from it is refused. Its password is still accepted at sign-in, and the session that gives is refused (PL-046). | Before going back, run `list-accounts-to-review --deactivated`, then close or reopen accounts there. On v1.15.1, `reset-password` with a password that nobody keeps and `--revoke-api-keys` locks someone who has a password. Someone who signs in through an identity provider is closed at the provider; no command there revokes their API keys, so remove them from every workspace. |
| **Up to v1.15.1, removing a person from a workspace does not close their account.** They can still sign in, and can work in a workspace of their own. They no longer reach what the workspace they left holds. | Later releases deactivate an account with one command, list the accounts that were left open, and give nobody a workspace of their own where sign-up is closed (PL-046). On v1.15.1, run `reset-password` with a password that nobody keeps and `--revoke-api-keys`, and remove the person from every workspace. That command refuses someone who signs in through an identity provider: upgrade to deactivate them. On v1.15.0 and earlier there is no such command: upgrade first. |
| **Requirement text typed to draft a model can't be deleted on its own**, not even by deleting the model (PL-043). It is stored unencrypted in the database, and stays in every backup. | **An item for v1.16.** An authorized person must be able to delete it, with an audit event, and the documents must say what backups made before the deletion still hold. Until then, leave out of that text what should not be kept. |
| **Who created an account on the server is recorded as typed, and not checked** (PL-044). The event says so. | The same: the operator keeps that record. |
| **Up to v1.15.1, the audit event of a member change does not say whether an API key made it.** It names the person the key belongs to. Later releases also name the key (PL-045); events already written are not changed. | To tell a person's change from a key's in an earlier event, compare it with the keys that person had, in `API_KEY_CREATED` and `API_KEY_REVOKED`. |
| **With no AI provider configured, the Trainer's tutor gives the wrong reason.** On the shipped configuration it tries the appliance's optional local model server, which isn't running, then says that the provider is limiting requests and to wait. The labs don't use the tutor and work without a provider. | The install kit's configuration, for releases after v1.15.1, has a line that prevents it: there the tutor says that no provider is configured (PL-047). Elsewhere, add `api_key_env: "LOCAL_OLLAMA_KEY"` under `local_ollama` in `config/model_router.yaml`, and never set that variable. |
| **A full downgrade to an empty schema does not work** from migration 0032 on: the decision tables are kept, and their foreign keys stop the earliest migrations. | Rollback to a released version is what is supported and tested. |

---

## 5. Never run

- **The local half of D10.** No accuracy evidence of any kind for local
  inference.
- **Relationship normalisation, measured.** Whether it moves relationship F1 is
  still unknown.
- ~~**The whole backend suite against PostgreSQL.** CI runs the full suite on
  SQLite; only the migration and ledger modules run against a real PostgreSQL.~~
  **Struck 2026-09-29:** the required Backend Pytest (Postgres) job runs the whole
  suite on a real PostgreSQL (`tests/_test_db.py`; `test_test_database.py` fails
  on a module that builds its own SQLite engine). On `main` at `4ea57f7`, run
  36644605175: 1,573 passed, 73 skipped, 24 xfailed.

Struck on 2026-09-03, recorded rather than deleted:

- ~~The repair pass against a real provider.~~ Run — 28 pipeline draws, and it
  never fired.
- ~~A size-versus-domain experiment.~~ Run — 48 draws. Size drives finding
  *volume*, the domain drives *severity*. `BUILD_EVIDENCE_REVIEW.md` §12.

---

## 6. Unvalidated assumptions (the uncertainty register)

- **2026-09-28: Sprint 9's D10 re-measure must pin the linter version.** D10's
  instrument is the product's own linter, and its code set changed from 13 to 15
  in Sprint 7 (`INVALID_DATA_TYPE` and `INVALID_DEFAULT`, both errors). The run
  records the linter's code set and version beside its numbers. Not critical:
  nothing is claimed from D10 (decision 4).
- **H2 is load-bearing and rests on one engineer's reading.** The claim that
  `saas-subscription`'s 0.000 is a good model badly scored has never been checked
  by anyone who did not build this. The negative-control suite does **not** test
  it. If that reading is wrong, several conclusions in `BUILD_EVIDENCE_REVIEW.md`
  go with it.
- **No benchmark exists** for dimensional, Data Vault or OBT model generation;
  no AML data-modelling evidence of any kind; no validated result on grounding
  in a financial reference ontology. Confirmed by three literature reviews.
- The reviews hit their search budget and worked by direct fetch, so non-arXiv
  venues — OAEI in particular — are thinner than ideal.

---

## 7. What to do next

Priorities are set sprint by sprint. The 2026-09-03 ordering, which put the D10
measurement work first, is superseded by decision 4: generated models carry no
quality claim, and the D10 re-measure is planned through the product pipeline
with the linter version pinned. The judgement calls in §3 and the defects in
§2 and §4 remain the backlog they came from.
