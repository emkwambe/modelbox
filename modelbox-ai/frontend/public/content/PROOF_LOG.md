# ModelBox AI — Proof Log

**Purpose:** every public claim traces to a named passing test. Marketing copy is
assembled from this file, not written from memory.

**Rule (Blueprint §6, DoD 6):** a sprint appends an entry only when it makes a
claim *demonstrably* true. Entries carry an expiry condition, so a regression
invalidates the copy rather than silently making it false. No claim reaches a
public surface without a `PL-` identifier behind it (register **E2**, **G3**).

**Verifying an entry yourself:**

```bash
cd backend
MODELBOX_FIDELITY_STRICT=1 .venv-tools/Scripts/python -m pytest tests/test_artifact_fidelity.py -v
```

Entries are append-only. When one expires, mark it **EXPIRED** with the date and
reason; do not delete it — the history is the argument.

---

## PL-001 — Certified SQL dialects are certified by two independent grammars

**Claim:** "The four SQL dialects we certify — PostgreSQL, Snowflake, Redshift,
DuckDB — are verified against real dialect grammars on every push, not against
our own parser."

**Evidence:** `test_artifact_fidelity.py::test_ddl_dialect_grammar`, 24/24
certified cases (4 dialects × 6 gold graphs), zero unparsable segments under
`sqlfluff` 4.3.0. The same test marks `bigquery`, `databricks` and `clickhouse`
`@preview`: each rejects the emitted `CREATE TABLE` constraint body, which is why
they are labelled rather than advertised.

**Why it is stronger than it looks:** the certified/preview boundary was
originally an architect's judgement call about which dialects to support.
`sqlfluff` — a second parser with per-dialect grammars, independent of the
`sqlglot` used to *generate* the DDL — reproduces that boundary exactly. The
product line is drawn where the evidence falls, not where convenience put it.

**Verified:** 2026-08-11 · **Sprint:** 1 · **Version:** 1.6.0
**Expires:** on any change to `ExporterService.generate_ddl`, `_entity_create_table`,
the `sqlglot` or `sqlfluff` pin in `requirements.lock`, or the certified-dialect list.
**Usable in:** landing page, export UI dialect labels, enterprise technical review,
"why we advertise four dialects and not seven" post.

---

## PL-002 — Generated DDL executes on a real engine, not just a parser

**Claim:** "Our generated schemas don't just parse — we execute them. Every
release runs all six reference models' DDL against a live DuckDB instance and
asserts the tables that come back are the tables you modelled."

**Evidence:** `test_artifact_fidelity.py::test_ddl_executes_on_duckdb`, 6/6 gold
graphs. Each emits DDL in the `duckdb` dialect, executes it in an in-memory
database, then queries `information_schema.tables` and asserts the created set
equals the model's entity set.

**Why it is stronger than it looks:** every other artifact claim in this file
rests on a *parser* accepting output. This one rests on a database engine
accepting it and reporting back what it built. DuckDB is the only certified
dialect whose engine is embeddable, which is what makes the check possible in
CI with no infrastructure.

**Honest limit:** it proves deployability for DuckDB. PostgreSQL, Snowflake and
Redshift are certified by two grammars (PL-001), not by execution. Do not
generalise this claim to "executes on every certified warehouse."

**Verified:** 2026-08-11 · **Sprint:** 1 · **Version:** 1.6.0
**Expires:** on any change to `generate_ddl`/`_entity_create_table`, the `duckdb`
pin in `requirements.lock`, or the gold graph set.
**Usable in:** landing page hero, technical blog, enterprise security review.

---

## PL-003 — `main` is protected and cannot be merged into on a red build

**Claim** (reworded 2026-09-28): "Nothing reaches our main branch without every
required check passing: backend tests, lint and type checks, the artifact
fidelity harness, strict TypeScript, a production build, migration and version
gates, a leak guard, and the black-box acceptance suite against the running
appliance. A pull request with one red required check cannot be merged."

**Exercised 2026-09-28:** a throwaway pull request (#8) whose only change was a
deliberately failing test read `BLOCKED`, and `gh pr merge` without `--admin`
refused it ("the base branch policy prohibits the merge"). It was closed
unmerged and its branch deleted.

**Evidence:** GitHub branch protection on `emkwambe/modelbox@main` with named
required status checks and `strict: true` (branches must be up to date before
merge). Verify with:

```bash
gh api repos/emkwambe/modelbox/branches/main/protection \
  --jq '.required_status_checks | {strict, contexts}'
```

Workflow: `.github/workflows/ci.yml`. Runs on every branch and every pull
request as of v1.6.0; it previously ran only on `main` and PRs into `main`, so
feature branches were unguarded until a PR opened.

**Why it is stronger than it looks:** CI existed before v1.6.0 and had run 59
times, green. It gated `pytest`, `tsc --noEmit` and `next build` — and the
backend suite asserted exporter output by *substring*, so a semantic-layer
exporter that `dbt parse` rejects on 5/5 models passed every one of those 59
runs. The claim worth making is not "we have CI"; it is "our CI checks each
artifact against the tool that consumes it," and the fidelity job is what makes
that true.

**Honest limit:** ~~`enforce_admins` is off and no reviewer approval is required,
so a repository administrator can still bypass.~~ `enforce_admins` is on as of
2026-09-28 (read back with the command above). No reviewer approval is
required, and an administrator can still change the protection itself.
Suitable for "changes are gated," not for "changes are impossible to force."

**Verified:** 2026-08-11, exercised 2026-09-28 · **Sprint:** 1, 7 · **Version:** 1.6.0
**Expires:** if branch protection is relaxed, a required check is removed from the
context list, or the fidelity job stops running with `MODELBOX_FIDELITY_STRICT=1`.
**Usable in:** enterprise procurement questionnaire, engineering-practices page,
"the audit is the test suite" post.

---

## PL-004 — A tagged release publishes an image that pulls and runs clean

**Claim:** "Tag a release and you get container images on GHCR that start,
migrate, and serve on a host that did not build them."

**Evidence:** tag `v1.6.0` triggered `.github/workflows/release.yml`, which built
and pushed `ghcr.io/emkwambe/modelbox-backend:1.6.0` and
`…-frontend:1.6.0`. Neither image existed locally — `docker rmi` reported *No
such image* before the pull, so the artifact tested is the runner's, not a local
build. Pulled, started against the appliance Postgres, and observed:

- Alembic ran to head inside the container.
- The healthcheck went healthy in ~10s.
- `/health` returned `{"status":"ok", … "version":"1.6.0"}` — the same value
  stamped in `backend/app/__version__.py`, `package.json` and the compose tags.
- The retired masking flag still fails startup *in the published image*, exiting
  1 with the error naming `AIRGAPPED=true`.

**Honest limit:** the *images* were never built on this host, but the *host* has
built the project. This proves the published artifact is self-sufficient — it
does not prove a first-run experience on a machine with no toolchain, no build
cache and no prior Docker layers. Register **A9** is satisfied; the stronger
unassisted-install claim is **G1**, Sprint 5.

**Verified:** 2026-08-11 · **Sprint:** 1 · **Version:** 1.6.0
**Expires:** on any change to `docker/Dockerfile.backend`, `release.yml`, or the
container start command.
**Usable in:** install documentation, enterprise evaluation guide, "how we ship"
post.

---

## PL-005 — Artifact generation is deterministic, and that is tested

**Claim:** "The same model always produces the same bytes. Our exporters are
pure functions of the model — verified across a live database migration on every
release, not assumed."

**Evidence:**
`test_migration_0013_populated.py::test_artifact_generation_is_deterministic`.
All six reference models are exported twice from a real PostgreSQL 16 — DDL
across 7 dialects, dbt, Cube, LookML, MetricFlow, ODCS, Avro, Protobuf, three
dictionary formats, two seed formats — in **separate processes**, and every
artifact compared by SHA-256. Separate processes matter: Python randomises
string hashing per process, so a comparison inside one interpreter would not
detect an emitter that depended on set or dict iteration order.

*Evidence pointer updated 2026-08-11.* This was originally asserted by comparing
against the previous release's output across a migration. That fused
determinism with "no emitter changed since the last release", which is not a
property — see register verification standard 6. Determinism is still tested;
it now has its own test.

**Why it is stronger than it looks:** every other claim in this file depends on
it. "Exports parse in their own toolchain" and "Protobuf tags do not move" both
presuppose that generation is reproducible; if an emitter depended on dictionary
iteration order, an unsorted glob, a clock or a hash seed, every fidelity verdict
would be a coin flip that happened to land the same way twice. That assumption
was load-bearing and untested until now.

**Honest limit:** it proves determinism across a migration on one machine within
one run. It is not a cross-platform or cross-version reproducibility claim.

**Verified:** 2026-08-11 · **Sprint:** 2 · **Version:** unreleased
**Expires:** on any change to `ExporterService`, `SynthesisEngine.get_model`, or
`GraphRepository`, and on any new migration that does not re-run this gate.
**Usable in:** technical blog, enterprise evaluation, "the audit is the test
suite" post.

---

## PL-006 — Column identity is stable, and never reused

**Claim:** "Rename a column, reorder your model, delete a field — the identity
we assign each column never changes and is never handed to a different column.
That is what makes an exported contract safe to depend on."

**Evidence:** `test_ir_roundtrip_sprint2.py`, nine passing properties, of which
three carry the claim: `test_stable_id_is_immutable_across_reorder`,
`test_stable_id_survives_a_rename`, and
`test_stable_id_is_never_reused_after_delete`. Backfill of existing data is
verified separately against real PostgreSQL in
`test_migration_0013_populated.py::test_backfill_assigns_ordinal_ranked_stable_ids`.

**Why it is stronger than it looks — the test was proven to discriminate.**
The no-reuse property is the one a plausible-looking implementation appears to
satisfy: deriving the identity counter from the surviving columns rather than
storing it passes every other assertion and only fails on the sequence *delete
the highest column, save, add a column, save*. That implementation was written
deliberately and run against the suite: **eight of nine tests passed, and only
the no-reuse proof failed.** The test can fail for the reason it claims to
test, which register verification standard 1 requires and which correction C7
showed is not automatic.

**Honest limit:** identity is per entity. Dropping an entity discards its
counter, so an entity recreated under the same name restarts at 1 — asserted
deliberately in `test_dropping_and_recreating_an_entity_restarts_ids`, because
a dropped and recreated table is a new contract rather than a continuation.

**Verified:** 2026-08-11 · **Sprint:** 2 · **Version:** unreleased
**Expires:** on any change to `GraphRepository._persist_columns`,
`_match_existing`, or `_next_free_id`.
**Usable in:** data-contract positioning, Protobuf/wire-compatibility claims
once Sprint 3 consumes the field, "the fix that recreates the bug" post.

---

## PL-007 — Generated dbt projects run as-is, with nothing added

**Claim:** "Export a dbt project and it runs. You supply your warehouse
connection; we supply everything else — models, tests, sources, package
dependencies. No hand-editing to make it parse."

**Evidence:** `test_artifact_fidelity.py::test_dbt_project_is_self_contained`,
6/6 reference models — and a seventh case, the synthetic `quality-rules`
fixture, so the claim is not resting only on graphs chosen to showcase the
product. The project handed to `dbt parse` contains **only**
exporter output plus `dbt_project.yml` and `profiles.yml` — the two files that
are genuinely the consumer's, because only they know their warehouse.

**Why it is stronger than it looks:** the harness previously synthesised a
sources file, because the exporter emitted none and every other dbt defect
would have been masked behind that single failure. When the exporter began
emitting its own, dbt raised `DuplicateResourceNameError` — proving the
scaffolding had been *conflicting*, not merely redundant, and forcing its
deletion rather than its retirement. The property is therefore the strong form:
self-contained because nothing else is present, not because an extra file
happened to agree.

That is also the clearest demonstration of why this suite verifies against real
toolchains rather than assertions. No assertion we could have written would
have distinguished those two cases; dbt distinguished them immediately.

**Imported schemas, since Sprint 9:**
`test_dbt_on_postgres.py::test_dbt_build_succeeds`, 4/4 imported certified
schemas (Oracle HR, Oracle CO, Pagila, AdventureWorks), in the Artifact
Fidelity Harness job, CI run 36760239384 on `main` at `56667b4`. Each project is exported
for PostgreSQL and built with `dbt build` in PostgreSQL 16.15, the version the
appliance ships, against the product's own seed data. Every model is run and
every exported test passes. Until then the evidence above covered only the
reference models and the synthetic fixture. A project exported from an imported
schema cast its columns to the source's own types (Oracle's `NUMBER(4,0)`) and
left mixed-case names unquoted, so it did not build on PostgreSQL. The staging
models now cast to the types the DDL export writes for the chosen dialect, and
quote every name that needs it.

**Honest limit:** `dbt parse` proves the project resolves — models, sources,
tests, dependencies. Execution is proven in two warehouses: DuckDB for the
reference models (PL-014) and PostgreSQL for the imported schemas. For any other
warehouse the project is parsed, not run. Choose the warehouse the project will
run on when you export it, because the casts follow that choice.

**Verified:** 2026-08-11, imported schemas 2026-09-30 · **Sprint:** 3, 9 · **Version:** unreleased
**Expires:** on any change to `generate_dbt_project`, or if the harness ever
writes a file into the project that the exporter did not emit.
**Usable in:** landing page, export UI, "why we test against tools not strings".

---

## PL-008 — Nothing reaches a model provider without being recorded first

**Claim** (restored 2026-12-27, for releases after v1.14.2): "Every request that
carries a prompt to a language model provider is written to a ledger *before* it
is sent: one attempt per request, with a schema re-ask and a request sent again
after a temporary failure each counted. If the attempt cannot be written, the
request is not made. No code outside the single gateway can reach a provider;
that is enforced structurally, not by review. The application cannot rewrite the
ledger: its database role may read and add rows, and nothing else, which is
proven against the running appliance."

~~"Nothing is sent to a language model provider until the attempt is written to a
ledger. A schema re-ask is a new attempt with its own row. A request sent again
after a temporary failure stays on the row of the attempt it repeats, so one row
can cover up to four requests. If the row cannot be written, nothing is
sent."~~ **Struck 2026-12-27:** this wording of 2026-12-26 is the one for
v1.14.2 and earlier. Each request now has an attempt of its own.

~~"Every HTTP request this appliance sends to a language model provider is
written to a ledger *before* it is sent: one row per request, a schema re-ask
included, and if the row cannot be written the request is not made."~~ **Struck
2026-12-26:** this wording of 2026-09-28 did not count a request sent again
after a failure. The claim above replaces it, and says "carries a prompt"
because of the lookup named in the limits.

**Evidence:** `test_egress_choke_point.py`, five tests carrying the structure:

| Property | Test |
| :-- | :-- |
| No module outside the gateway imports a provider SDK | `test_no_module_outside_the_gateway_imports_a_provider_sdk` |
| The scan is not vacuous — the gateway does import one | `test_the_gateway_itself_does_import_one` |
| Exactly one function reaches the provider client | `test_only_one_function_reaches_the_provider_client` |
| The ledger write precedes every statement that reaches it | `test_the_attempt_write_precedes_every_client_statement` |
| A ledger that cannot write stops the request | `test_a_ledger_that_cannot_write_stops_the_request` |

Added in Sprint 7:

| Property | Test |
| :-- | :-- |
| ~~One ledger row per HTTP request:~~ A schema re-ask has its own ledger row: invalid JSON twice then valid is three rows, through the real Instructor client (narrowed 2026-12-26) | `test_gateway_instructor.py::test_invalid_json_twice_then_valid_is_three_attempt_rows`; negative control `test_negative_control_instructor_retries_hide_requests_from_the_ledger` |
| A failure is recorded by class and structured fields, never the model's output | `test_model_output_redaction.py::test_model_output_reaches_no_ledger_error_or_log`; `test_provider_failure_fields.py::test_a_rate_limit_records_status_type_code_and_retry_after` |
| The application's role cannot update, delete or truncate either ledger (Postgres, raw SQL) | `test_ledger_roles_postgres.py::test_the_app_role_appends_but_cannot_rewrite_either_ledger`; negative control `test_negative_control_an_extra_ledger_grant_fails_the_check` |
| The same, against the running appliance | black-box `test_config_b.py::test_b8_the_application_role_cannot_update_the_egress_ledger`, CI run 36501535008 |

Added in v1.14.1, with requests counted at a local HTTP server standing in for
the provider, under the real Instructor and LiteLLM:

| Property | Test |
| :-- | :-- |
| A refusal (400, 401, 403, 404, 413) is one request and one attempt | `test_provider_refusals.py::test_a_refusal_is_one_request_and_says_what_to_check`; negative control `test_negative_control_resending_every_failure_repeats_a_refusal` |
| ~~A 429, a 5xx or a timeout is up to four requests under one attempt~~ A 429, a 5xx or a timeout is up to four requests, each with its own attempt (changed 2026-12-27) | `test_provider_refusals.py::test_a_failure_that_can_pass_is_sent_again_each_with_its_own_row` |

Added 2026-12-27, counted the same way, for each of the six provider types the
router accepts (`test_ledger_counts_requests.py`):

| Property | Test |
| :-- | :-- |
| A refusal: 1 request, 1 attempt | `test_a_refusal_is_one_request_and_one_attempt` |
| A 429, a 5xx, a timeout, a closed or a reset connection: 4 requests, 4 attempts | `test_every_resend_is_an_attempt_of_its_own` |
| A resend whose attempt cannot be written is not sent | `test_a_resend_the_ledger_cannot_record_is_not_sent` |
| A provider's redirect is not followed | `test_a_redirect_is_not_followed` |
| A request with no attempt open is refused by the transport | `test_a_request_with_no_attempt_is_refused` |
| The check fails when the counts differ | `test_negative_control_resends_under_one_row_are_not_counted`, `test_negative_control_a_resend_below_the_gateway_is_not_counted`, `test_negative_control_a_followed_redirect_is_not_counted` |

Schema and durability: `test_migration_0015_egress_audit.py`, against a
populated PostgreSQL 16, verified with raw SQL rather than through the ORM.

**Why it is stronger than it looks:** the register originally asked for "a test
proves no path bypasses the ledger", which is a negative over the whole call
graph. No amount of sampling earns it — a test exercising three call sites says
nothing about a fourth added next year. So the claim was converted from
behavioural to structural: if no module outside the gateway can *import* a
provider SDK, and exactly one function inside it touches the client, and the
ledger write precedes every statement in that function which reaches the
client, then completeness holds by construction. The import scan walks the AST,
so a deferred `import openai` inside a function body — the realistic shape of a
bypass — is caught too, which was confirmed by mutation.

All four structural claims were proven failable by mutation before being
relied on. See `docs/sprint-5-progress.md`.

**Honest limits**, each of which would otherwise be read into the claim:

* ~~**There is no operator-facing view yet.** The ledger is queryable SQL. "An
  operator can answer *what left our network* without engineering help" is D4
  and is not built, so this claim must not be stated as a UI capability.~~
  **Lifted 2026-08-29 — see PL-009.** Struck rather than deleted: the limit was
  true when written and the dates are what make the claim auditable.
* ~~**Attribution is not yet populated.** `model_id`, `user_id` and
  `workspace_id` exist and are nullable, and the three call sites do not yet
  pass them. Today the ledger answers *what, when, where to* — not *who*.~~
  **Lifted 2026-08-29 — see PL-009.** Rows written before that date carry no
  actor and never will; the view reports them as unattributable rather than
  omitting them.
* ~~**One row can cover up to four requests** (added 2026-12-26). After a 429, a
  5xx, a timeout or a lost connection, the same request is sent again up to three
  times (`num_retries` in `config/model_router.yaml`), under the row already
  written. The row holds the last outcome; the log names each resend. So the
  ledger proves what was sent and where, and is not a count of requests. Up to
  v1.14.0 a refusal was sent again too, also under one row.~~ **Lifted
  2026-12-27** for releases after v1.14.2. Rows written by v1.14.2 or earlier
  keep this limit, and nothing in a row says which release wrote it.
* **An attempt is written before its request, so there can be more attempts than
  requests received** (added 2026-12-27). A connection that never opens, or a
  process that stops in between, leaves an attempt that reached nobody.
* **One lookup is not in the ledger** (added 2026-12-27). For a provider of type
  `ollama`, the LiteLLM library asks an Ollama server for the model's details
  (`/api/show`). The request holds the model's name and no prompt
  (`test_the_lookup_the_ledger_does_not_hold_carries_no_prompt`). It goes to
  `OLLAMA_API_BASE`, or to `localhost:11434` if that is not set, and not to the
  address in the router file.
* **Token counts are best-effort.** Read off the provider response when it is
  shaped as expected, recorded as null when it is not. Recording "unknown"
  honestly beats inventing a number, but they are not a billing record.
* **A failed *outcome* write does not fail the request**, deliberately: by then
  the request has already left, and the ATTEMPT row stands alone saying exactly
  that. A lone ATTEMPT means "we tried and cannot say what happened", not "this
  did not happen".
* **"Cannot rewrite" is about the application.** The database owner can change
  a ledger by a deliberate schema change, shipped as a migration; root on the
  host is out of scope (`SECURITY_FAQ.md` §6).

**Verified:** 2026-08-12, reworded and extended 2026-09-28, corrected 2026-12-26, restored 2026-12-27 · **Sprint:** 5, 7, v1.14.1, 11 · **Version:** unreleased
**Expires:** if any module outside `llm_gateway.py` gains a provider import, if
a second function reaches the provider client, if the ledger write stops
preceding it, or if the requests that arrive stop matching the attempts. All
four are asserted, so expiry is loud rather than silent.
**Usable in:** security FAQ, landing page egress section, regulated-buyer
review. **Not** usable as a claim about a ledger UI.

---

## PL-009 — An operator can see what left the network, and what we cannot account for

**Claim** (first sentence restored 2026-12-27, for releases after v1.14.2): "Open
the egress ledger and see every request this appliance made to have a model
provider answer a prompt: when it went, which provider and residency class,
whether it succeeded, how many tokens it cost, and which of your people caused
it. Where we cannot attribute a request, the page says so and counts it rather
than leaving it out." ~~From 2026-12-26 it read "every attempt", because one
attempt can be up to four requests (PL-008).~~ **Struck 2026-12-27:** each
request is now an attempt of its own. Rows written by v1.14.2 or earlier keep
that limit.

**Evidence:** `test_egress_ledger_view.py`, six passing tests over the
operator-facing endpoint, and `test_egress_attribution.py`, four over the
attribution that fills it. The pair matters: the second says every call site
records an actor, the first says an operator can read it.

The load-bearing ones are `test_rows_scoping_cannot_show_are_counted_not_dropped`
and `test_a_user_with_no_workspaces_still_learns_of_unattributed_egress`, and
`test_every_call_site_attributes_its_request`.

**Why it is stronger than it looks — the view is required to admit its own
blind spot.** The ledger is workspace data, so the page is scoped by
membership, and rows written before an actor was known belong to no workspace:
scoping returns them to nobody. A view that simply omitted them would let an
operator read "one request left the network" from a ledger holding five, and the
omission is invisible exactly where a governance answer must be complete. The
count is asserted, and hard-coding it to zero — the natural way to write the
endpoint if the gap is not front of mind — fails those two tests and nothing
else.

The attribution guard is structural rather than behavioural, for the reason D3
was re-specified in this sprint: a test exercising three call sites says nothing
about a fourth. It walks the AST of every `structured_completion` call in `app/`
and names the file and line of any that omits an actor.

**Verified against the running appliance, not only in tests.** A live synthesis
on 2026-08-29 produced four attributed rows showing failover from
`anthropic_cloud` (invalid key) to `gemini_cloud`, with 2,311 prompt / 8,292
completion tokens recorded on the success — and the page reported four earlier
rows, written before the attribution wiring existed, as unattributable. The
honest case arrived on its own rather than being staged.

**Honest limits:**

* **Rows written before 2026-08-29 carry no actor**, permanently. They are
  counted, not shown, and no backfill can invent who caused them.
* **Scoping is by workspace membership, not by an operator role.** Someone who
  belongs to no workspace sees no rows — only the unattributable count. There is
  no appliance-wide "see everything" view, so a single operator cannot read the
  whole ledger from the UI unless they are a member of every workspace.
* **Metadata only.** The ledger stores a prompt's SHA-256 and length, never its
  text, and this view does not widen that. It answers *that* something was sent
  and *what it cost*, never *what was said*.
* **Token counts remain best-effort**, inherited from PL-008.

**Verified:** 2026-08-29 · **Sprint:** 5 · **Version:** unreleased
**Expires:** if the endpoint stops reporting `unattributed`, if a call site
reaches the gateway without an actor (asserted structurally, so loudly), or if
any prompt content reaches the response.
**Usable in:** security FAQ, regulated-buyer review, landing page egress
section. **Not** usable as a claim that one person can see every workspace's
egress.

---

## PL-010 — There are two independent ways to stop egress, and both are tested

**Claim:** "You can stop this appliance talking to any external model provider in
two ways that do not depend on each other. Set `AIRGAPPED=true` and every task
resolves to a local runtime, with cloud providers stripped at route resolution
rather than declined later. Or set `MODELBOX_ALLOW_PROVIDER_CALLS=0` and the
gateway refuses before it constructs a client at all. Neither requires deleting
your API keys, and the air-gapped path is tested with every key present."

**Evidence:** `test_airgap_routing.py`, nine passing tests, and
`test_egress_choke_point.py` for the fail-closed gate —
`test_provider_call_without_the_opt_in_is_refused` and
`test_the_refusal_precedes_any_network_attempt`.

**Against the running appliance** (black-box configuration C, added
2026-09-28, CI run 36501535008): the appliance with `AIRGAPPED=true`, a
sentinel value in every provider key, and every service but the web UI on a
Docker network with no gateway.

| Property | Test (`tests/blackbox/test_config_c.py`) |
| :-- | :-- |
| Precondition: the backend cannot open an outbound connection | `test_c0_the_backend_cannot_reach_outside` |
| The appliance starts and reports itself air-gapped | `test_c1_the_backend_starts_airgapped` |
| A synthesis that names a cloud provider is refused at route resolution | `test_c2_a_cloud_route_is_refused_at_resolution` |
| No ledger row and no routing line: zero outbound attempts | `test_c3_zero_outbound_attempts` |

The precondition is what makes the rest mean something: a box that merely had
no route out would pass C2 and C3 without any control existing.

**The browser, too** (added 2026-12-27, for releases after v1.14.2): "The web
interface loads everything it runs from the appliance, and asks nothing of any
other host." The file viewer's editor is now part of the frontend image. In the Engagement Journey job, Playwright records every request
that Chromium makes to the running appliance's pages, and a request to any other
host fails the test:

| Property | Test (`e2e/tests/`) |
| :-- | :-- |
| The engagement journey, the file viewer included, asks only the appliance | `journey.spec.ts`, by the check in `network.ts` that every test in it carries |
| So does every page with a fixed address, signed in | `network.spec.ts`, "every page asks only the appliance"; the list is read from the source |
| Negative controls: one outside script, and one request from a worker, are each found | `network.spec.ts`, "negative controls: a request to another host is found" |

**Why it is stronger than it looks — the air-gap suite runs with the keys
loaded.** The obvious way to test air-gapped mode is to unset the credentials,
which proves nothing: a run with no keys cannot reach a provider whatever the
routing does. `test_the_sentinels_are_actually_present` asserts every provider
key is populated with a recognisable sentinel *first*, and
`test_an_airgapped_run_sends_no_cloud_key` then asserts none of them is sent. The
discriminating case is
`test_stripping_is_what_makes_a_fall_through_task_local`: it distinguishes a task
that is local because the routing stripped its cloud options from one that merely
happens to fall through to a local provider, which is the difference between a
control and a coincidence.

`test_a_route_that_would_use_a_cloud_key_is_refused_at_resolution` pins *when*
the refusal happens. Refusing at resolution rather than at the call means the
request is never assembled; the second gate is placed ahead of client
construction for the same reason, since a refusal issued after the SDK has opened
a connection is not a refusal.

**Why the two are independent, and why that matters to a reviewer.**
`AIRGAPPED` is the residency control: it changes which providers a task may
resolve to. The opt-in is a fail-closed library switch: it stops the gateway
regardless of routing or keys. A reviewer can therefore verify one without
trusting the other, and neither is the same mechanism wearing a different name —
`test_airgapped_remains_the_residency_control` asserts the deployment keeps them
distinct.

**Honest limits:**

* **Air-gapped mode needs a local runtime to be useful.** With `AIRGAPPED=true`
  and no local engine running, tasks resolve local-only and then fail. That is
  the correct behaviour and it is not a silent fallback to cloud, but it means
  the mode is a deployment choice, not a switch to flip casually.
* **D7 is about shipping what the defaults name.** Every air-gapped provider
  resolves to a compose service or is declared bring-your-own, and no air-gapped
  primary is BYO — asserted, after a sprint in which the default pointed at a
  container the appliance does not ship.
* **This says nothing about a compromised host.** These are controls over what
  the application does, not a sandbox. An operator with shell on the box can
  make network calls the appliance did not.
* **Neither control encrypts anything.** They govern whether a request is made,
  not what a network observer sees.
* **The browser check covers what the tests open, in Chromium** (added
  2026-12-27). It does not see a DNS lookup, a preconnect that sends no request,
  or the browser's own traffic, and it does not follow links to other sites. Up
  to v1.14.2 the file viewer loads its editor from `cdn.jsdelivr.net`.

**Verified:** 2026-08-29, against the running appliance 2026-09-28, the browser 2026-12-27 · **Sprint:** 5, 7, 11 · **Version:** unreleased
**Expires:** if `AIRGAPPED` stops stripping cloud providers at resolution, if the
opt-in stops preceding client construction, or if the two flags collapse into
one. All three are asserted.
**Usable in:** security FAQ, regulated-buyer review, air-gap positioning.
**Not** usable as a claim about host hardening or transport security.

---

## PL-011 — Semantic layer exports compile in the tools that consume them

**Claim:** "Export a semantic layer and the tool parses it. MetricFlow models
resolve inside a real dbt project; Cube schemas are valid JavaScript. Not
'looks right' — parsed by dbt and by a JS engine."

**Evidence:** `test_artifact_fidelity.py::test_metricflow_parses_in_dbt`, 6/6
reference models, and `::test_cube_is_valid_js`, 6/6. MetricFlow is not checked
in isolation: the semantic models are placed in a generated dbt project and
`dbt parse` resolves them together with the models they reference, so a
semantic model naming a table the project does not contain fails. Nine further
MetricFlow tests hold the details that make the parse meaningful rather than
merely successful — `::test_metricflow_declares_agg_time_dimension`,
`::test_metricflow_measures_require_an_aggregation_time_axis`,
`::test_metricflow_ref_matches_dbt_model_name`,
`::test_metricflow_semantic_model_has_primary_entity`,
`::test_metricflow_foreign_entity_names_parent_primary`,
`::test_metricflow_names_avoid_reserved_granularity`,
`::test_metricflow_agg_vocabulary_is_valid`, `::test_metricflow_metrics_have_label`.

**Why it is stronger than it looks:** this claim was on the "not yet provable"
list from Sprint 3, blocked on finding **B1 — MetricFlow parsed on 0 of 5
graphs**, with 24 xfails behind it. It is listed here now because those xfails
are gone, not because the wording softened: the burn-down is `strict=True` from
creation, so every one of them had to be *removed* by a fix that turned the run
red first. The non-preview fidelity leg stands at **0 xfail**.

The distinction between parsing and resolving is the whole point.
`test_metricflow_ref_matches_dbt_model_name` exists because a semantic model
that parses while pointing at a model name the project never emits is a file
that satisfies a parser and breaks a warehouse.

**Imported schemas, since Sprint 9:** the evidence above covered the reference
models only. On an imported schema with a time column chosen, dbt refused the
MetricFlow semantic model, because dbt checks it in full only once it has
measures. `test_artifact_fidelity.py::test_metricflow_for_an_imported_schema_with_time_columns_parses_in_dbt`
now exports each certified import (Oracle HR, Oracle CO, Pagila,
AdventureWorks) with a time column confirmed on every table that has one, and
requires `dbt parse` to accept it; the negative control
`::test_negative_control_without_the_rename_dbt_refuses_adventureworks` shows
the check can fail. To be accepted, names are written as MetricFlow requires,
in lower snake case, and a name that would collide is given its table's name.
Every such rename is listed in `EXPORT_NOTES.md` beside the file, and each
`expr` keeps the column's own name. A join MetricFlow cannot state, such as a
second foreign key to the same table, is a named export gap, never an
invented join. Money columns are summed as measures, and keys and integer
codes are not (`test_semantic_measures.py`).

**Honest limit:** **LookML is excluded and is not covered by this claim.** It
carries `@pytest.mark.preview`, because no offline parser exists to check it,
and preview dialects are labelled rather than scheduled. Its defect `M3`
(`SUM()` emitted over a foreign key) was fixed in Sprint 9, by the rule that
decides what every semantic exporter sums. "Semantic layer" here means
MetricFlow and Cube. `dbt parse` also resolves rather than executes: it proves
the project is coherent, not that a metric returns the number a business
expects.

**Verified:** 2026-09-01, imported schemas 2026-09-30 · **Sprint:** 3 (fix), 6 (claimed), 9 · **Version:** 1.10.0
**Expires:** if any MetricFlow or Cube test regains an xfail, or if LookML is
folded into the claim without leaving preview.
**Usable in:** landing page, semantic-layer positioning, export UI.
**Not** usable as a claim about LookML.

---

## PL-012 — Data contracts are wire-stable across a schema change

**Claim:** "Insert a column into the middle of a table and your Protobuf
contract does not break. Field tags are assigned from server-side stable ids,
not from column order, so a consumer built against yesterday's contract still
decodes today's data."

**Evidence:** `test_artifact_fidelity.py::test_protobuf_tags_stable_on_insert`
and `::test_protobuf_tags_are_the_stable_ids`, 6/6 reference models each, with
`::test_protobuf_compiles` (6/6) handing the output to `protoc`. The insert test
is the load-bearing one: a column is added mid-table and every pre-existing
field's tag is asserted unchanged.

**Why it is stronger than it looks:** this was blocked on **H6 — Protobuf tags
shift when a column is inserted**, which is the defect that makes wire
compatibility a lie rather than a limitation. Tag stability cannot be asserted
by reading one emitted file; it is a property of two, and only a test that
mutates a schema and re-emits can see it. `stable_id` is allocated once by the
server and never reused, which is what gives the emitter something order-
independent to key on — the same field the diff engine uses to tell a rename
from a drop-plus-add.

**Honest limit:** wire stability is claimed for **Protobuf**, where tags are the
compatibility mechanism. Avro is verified to parse (`::test_avro_parses`) but
its compatibility rules are resolution-based rather than tag-based and are not
asserted here. And this is stability across *insertion*: dropping a column is a
breaking change in any encoding, which is what the diff engine reports rather
than something an exporter can prevent.

**Verified:** 2026-09-01 · **Sprint:** 3 (fix), 6 (claimed) · **Version:** 1.10.0
**Expires:** on any change to tag assignment in the Protobuf exporter, or if
`stable_id` ever becomes reusable.
**Usable in:** landing page, contract/governance positioning, integration docs.

---

## PL-013 — Our data contracts are valid ODCS v3.1.0, and say what they mean

**Claim:** "Contracts export as Open Data Contract Standard v3.1.0 — the current
version, with the required fields, and with quality rules that carry the meaning
of the constraint they came from."

**Evidence:** `test_artifact_fidelity.py::test_odcs_apiversion_is_current` and
`::test_odcs_conforms_to_v3_fundamentals`, 6/6 reference models;
`::test_odcs_required_reflects_nullability` and
`::test_odcs_declares_foreign_keys_as_relationships`, 6/6; and the pair the
register calls out as B15 — `::test_odcs_quality_entries_use_v3_vocabulary`
(conformance) with `::test_odcs_carries_the_meaning_of_each_declared_constraint`
(correctness).

**Why it is stronger than it looks:** blocked on **H2 — stamped v0.9.3, missing
required v3.1.0 fields**, so the previous output was a document claiming a
standard it did not meet, which is worse than emitting nothing.

The conformance/correctness split is the part worth understanding. A contract can
use perfectly valid v3.1.0 quality vocabulary and still say the wrong thing —
and the register records the mutant that proves the two tests are independent: a
mutant emitting a well-formed `nullValues` rule in place of the declared pattern
**passes the vocabulary test and fails the meaning test**. One test alone would
have certified it.

**Honest limit:** validity is asserted against the v3.1.0 schema and vocabulary,
not against a consuming platform's interpretation of it. A contract that is
valid ODCS can still be a contract nobody agreed to — which is why the
synthesis prompt refuses to invent tiers, SLAs, ranges and patterns rather than
relying on this gate to catch them.

**Verified:** 2026-09-01 · **Sprint:** 3 (fix), 6 (claimed) · **Version:** 1.10.0
**Expires:** when ODCS publishes a version beyond 3.1.0, or on any change to the
quality-rule emitter.
**Usable in:** landing page, contract positioning, regulated-buyer review.

---

## PL-014 — Generated test data satisfies the contract generated beside it

**Claim:** "The seed data we generate satisfies the data contract we generate
from the same model — lengths, precision, nullability, uniqueness, check
expressions and quality rules. It loads, and `dbt build` passes its tests."

**Evidence:** `test_artifact_fidelity.py::test_dbt_build_succeeds_on_generated_seed_data`
— generated rows are loaded and `dbt build` runs the generated tests against
them. The per-rule assertions are `::test_seed_respects_declared_length`,
`::test_seed_respects_declared_precision_and_scale`,
`::test_seed_never_nulls_a_non_nullable_column`,
`::test_seed_values_are_unique_where_declared`,
`::test_seed_satisfies_an_enumerated_check_expression`,
`::test_seed_respects_quality_rules`, and `::test_seed_generation_order_is_fk_safe`.

**Why it is stronger than it looks:** blocked on **H1 — seed ignores declared
lengths and quality rules**, and the reason it can be claimed now is one test
that is not about seed data at all:
`::test_seed_fixtures_exercise_every_declared_rule` asserts the fixtures contain
a case for **every** rule the generator claims to honour. Without it the suite
could pass by generating data for constraints no fixture declares — a green run
proving that unexercised rules are unbroken.

That is the difference between "the seed satisfies the contract" and "the seed
satisfies the parts of the contract we happened to test."

**Imported schemas, since Sprint 9:** the evidence above is the reference
models, loaded into DuckDB, which enforces none of the keys. On the four imported
certified schemas the rows are loaded into PostgreSQL 16.15 with every primary
key, UNIQUE, foreign key and CHECK constraint in force.
`test_dbt_on_postgres.py::test_every_seed_row_is_accepted` requires every INSERT
to be accepted, with every table holding the rows asked for. The row counts are
read back by SQL. This test and those named below run in the Artifact Fidelity
Harness job (CI run 36760239384 on `main` at `56667b4`).

That run also shows the generated tests can fail.
`::test_dbt_tests_fail_on_a_duplicate_grain_key` and
`::test_dbt_tests_fail_on_an_orphan_foreign_key` break the loaded copy and
require the guarding test to fail, and every other failure must be on the table
that was changed. There are three controls:

- `::test_control_the_constraints_refuse_a_duplicate_key`: the database refuses
  a duplicate.
- `::test_control_the_seed_unquoted_is_refused`: the same rows with names
  unquoted are refused.
- `::test_control_the_project_with_source_types_does_not_build`: the project
  cast to the source's types does not build.

**Honest limit:** satisfaction is asserted for the constraint families the IR
can express. A CHECK is read from its syntax tree, and every row is evaluated
against it before it is kept. A CHECK the generator cannot evaluate is left to
the database, so it is proven only where a database has checked the rows: the
imported schemas above. A row whose constraints no values can satisfy is left
out and reported, never emitted to be refused. It is synthetic data —
statistically meaningless, and useful for loading and testing rather than for
analysis. `dbt build` runs the generated tests, not a consumer's own.

**Verified:** 2026-09-01, imported schemas 2026-09-30 · **Sprint:** 4 (fix), 6 (claimed), 9 · **Version:** 1.10.0
**Expires:** if a constraint family is added to the IR without a fixture case,
which `test_seed_fixtures_exercise_every_declared_rule` turns red.
**Usable in:** landing page, seed/demo-data positioning, evaluation guide.

---

## PL-015 — An installed appliance refuses the credentials this repository publishes, and publishes one port

**Claim:** "Installed as documented, the appliance will not start until its
four secrets are set, and it names the one that is missing. It has no default
account and no open registration: the first owner is created on the command
line. It refuses a token signed with the development secret published in this
repository. And it publishes one port, the web UI's: the API, the database,
the cache and the local model runtime cannot be reached from the host."

**Evidence against the running appliance** (`tests/blackbox`, CI run
36501535008), with the in-process tests that carry each rule:

| Property | Black-box test | In-process |
| :-- | :-- | :-- |
| Only `.env.example`: compose refuses and names a missing secret, no container is created | `test_config_a.py::test_a_compose_refuses_with_only_the_example_env` | `test_appliance_configuration.py::test_negative_control_a_defaulted_secret_fails_the_check` |
| The development account cannot sign in | `test_config_b.py::test_b1_the_dev_account_cannot_sign_in` | `test_dev_seed.py::test_the_seed_is_refused_outside_development_even_when_asked` |
| A token signed with the shipped secret is refused | `test_config_b.py::test_b2_a_token_signed_with_the_shipped_secret_is_rejected` | `test_config_secrets.py::test_a_shipped_or_short_secret_refuses_to_start` |
| Ports 4000, 8000, 11434, 5432 and 6379 are unreachable from the host | `test_config_b.py::test_b3_only_the_ui_port_is_reachable` | `test_port_surface.py::test_only_the_ui_publishes_a_port` |
| Self-registration is refused | `test_config_b.py::test_b4_self_registration_is_refused` | `test_registration_and_bootstrap.py::test_production_refuses_self_registration` |
| The first owner comes from `create-owner` | the B fixture runs it | `test_registration_and_bootstrap.py::test_create_owner_refuses_a_second_owner` |

**Why it is stronger than it looks — every one of these checks has been seen to
fail.** CI also runs the suite against a committed, test-only insecure profile
that puts the weaknesses back by configuration (development mode, the dev seed,
the shipped JWT secret, open registration, the backend and Ollama ports
published). Against it, B1, B2, B4 and the 8000 and 11434 port checks must
fail, and fail on their own check; a check that passed there would turn the
build red. So none of them is a check that cannot see what it looks for.

**Honest limits:**

* **The web UI's port is plain HTTP.** Terminate TLS in front of it.
* **Root on the host is out of scope.** Someone with root can read `.env`.
* **The shipped database password is refused by settings, not observed from
  outside**: the database publishes no port to probe
  (`test_config_secrets.py`, `test_appliance_configuration.py`).

**Verified:** 2026-09-28 · **Sprint:** 7 · **Version:** unreleased
**Expires:** if any black-box B-check above fails, if the insecure profile stops
making its checks fail, or if the appliance compose file publishes a second port.
**Usable in:** security FAQ, install guide, regulated-buyer review.

---

## PL-016 — Roles and API keys are enforced by the API, and proven from outside

**Claim:** "Every API route declares the minimum role it needs, from VIEWER
through MEMBER, APPROVER and ADMIN to OWNER, and the server enforces it. An API
key acts only in the workspace it was minted in, at no more than the role its
creator gave it and still holds."

**Evidence:**

| Property | Test |
| :-- | :-- |
| Every route, through every included router, declares and enforces a role | `test_route_policy.py::test_every_route_enforces_its_declared_role`; negative control `test_negative_control_an_unguarded_route_in_a_nested_router_fails` |
| Per-role refusals on mutating routes | `test_role_authorization.py::test_editing_the_graph_requires_member`, `test_approving_requires_approver`, `test_deleting_requires_admin` |
| A key is refused outside its workspace, and capped | `test_api_key_scope.py::test_a_key_is_refused_in_another_workspace`, `test_a_viewer_capped_key_cannot_write`; negative control `test_negative_control_without_the_workspace_scope_a_key_reaches_b` |
| A VIEWER's `transform-paradigm` is 403 on the running appliance | black-box `test_config_b.py::test_b5_a_viewer_cannot_transform_a_model` |
| A key minted in workspace A is 403 in workspace B, whose model its creator can read | black-box `test_config_b.py::test_b6_a_key_minted_in_a_is_refused_in_b` |

The authorisation tests sign in with real credentials and never override the
code that decides who the caller is.

**Honest limits:**

* ~~**There is no API or UI to add workspace members or set their roles yet**
  (scheduled for Sprint 8). SCIM provisions people without a role; the
  black-box suite writes its VIEWER membership directly in the database.~~
  **Lifted 2026-09-29 — see PL-024.** Struck rather than deleted: members and
  roles are now managed through the API and the members page, and the
  black-box suite adds its VIEWER through that API.
* **One organisation per appliance.** Workspaces are teams within it; separate
  organisations need separate appliances (`SECURITY_FAQ.md` §5).

**Verified:** 2026-09-28 · **Sprint:** 7 · **Version:** unreleased
**Expires:** if a route lacks a declared role, if B5 or B6 fails, or if a key
acts outside its workspace.
**Usable in:** security FAQ, regulated-buyer review. That roles can be
managed in the product is PL-024's claim.

---

## PL-017 — Sign-ins reach an owner's audit export, and a failed audit write is visible

**Claim:** "Sign-ins and failed sign-ins, SCIM provisioning and the designation
of the appliance owner are recorded, and the appliance owner can export them as
JSONL for a SIEM. If an audit write fails, it is logged as an error and
`/health` reports the appliance as degraded."

**Evidence:**

| Property | Test |
| :-- | :-- |
| The audit sink writes a row with nothing in its path patched | `test_audit_sink_unpatched.py::test_the_unpatched_sink_writes_a_row`; negative control `test_negative_control_without_get_sessionmaker_nothing_is_stored` |
| A failed write is an ERROR and `/health` reads `degraded` | `test_audit_sink_unpatched.py::test_a_failed_write_logs_error_and_degrades_health`; negative control `test_negative_control_without_the_counter_health_stays_ok` |
| Every declared audit action, SCIM provisioning included, is emitted by its code path | `test_audit_actions.py::test_every_declared_action_is_emitted_by_its_path`; negative control `test_negative_control_an_unemitted_action_fails_the_check` |
| The appliance owner reads sign-ins; a plain workspace owner cannot | `test_audit_actions.py::test_the_appliance_owner_reads_logins_and_failed_logins`, `test_a_plain_workspace_owner_is_refused` |
| On the running appliance: `AUTH_LOGIN` and `AUTH_LOGIN_FAILED` in the owner's export, `/health` ok | black-box `test_config_b.py::test_b7_sign_ins_reach_the_owners_export_and_health_is_ok` |
| On a database upgraded from before v1.11.0: `designate-appliance-owner`, then `APPLIANCE_OWNER_DESIGNATED` and `AUTH_LOGIN` in that owner's export | black-box `test_upgrade.py::test_designate_on_an_upgraded_database_reaches_the_owners_export` |

**Honest limits:**

* **The failure count is per process.** The API and the worker each report
  their own; `/health` is the API's.
* **The owner can change the ledgers by a deliberate schema change**, and root
  on the host is out of scope (`SECURITY_FAQ.md` §6).

**Verified:** 2026-09-28 · **Sprint:** 7 · **Version:** unreleased
**Expires:** if the unpatched sink test or B7 fails, or if `/health` stops
reporting audit write failures.
**Usable in:** security FAQ, regulated-buyer review, SIEM integration notes.

---

## PL-018 — DDL import is tested per dialect on genuine exports, and Snowflake is labelled

**Claim:** "ModelBox imports an exported DDL file offline. Oracle and SQL Server
import is certified on genuine exports from those databases' own tools, and
PostgreSQL import on a genuine `pg_dump`. Snowflake import is tested only
against a fixture written from Snowflake's documentation, and is not certified."

**Evidence** (CI run 36644605175 on `main` at `4ea57f7`; the fixtures are
regenerated in fresh containers by the DDL Fixtures workflow, run 36623075855 on
`main`):

| Property | Test |
| :-- | :-- |
| Oracle HR and CO (`DBMS_METADATA`), SQL Server AdventureWorks (SMO) and PostgreSQL Pagila (`pg_dump`) import with no failures and no gaps | `test_ddl_import_fixtures.py::test_the_import_reconciles_with_no_failures_and_no_gaps` |
| What was imported matches each database's own catalog, counted from its catalog views | `test_ddl_import_fixtures.py::test_what_was_imported_agrees_with_the_catalog` |
| AdventureWorks imports identically in UTF-8 and UTF-16, with and without a BOM | `test_ddl_import_fixtures.py::test_adventureworks_imports_identically_in_every_encoding` |
| Every one of AdventureWorks' 1,943 batches is imported or listed; each SQL Server normalizer rule is what makes its case import | `test_ddl_import_sqlserver.py::test_adventureworks_is_1943_batches_each_imported_or_listed`; negative control `test_negative_control_each_rule_disabled_makes_its_case_fail` |
| Only the Snowflake fixture is documentation-derived, and it says so | `test_ddl_fixtures.py::test_only_snowflake_is_documentation_derived`; negative control `test_negative_control_removing_the_documentation_derived_label_fails` |
| Every surface leaves Snowflake import uncertified while its fixture is documentation-derived | `test_ddl_fixtures.py::test_nothing_calls_snowflake_import_certified_while_its_fixture_is_documentation_derived`; negative control `test_negative_control_a_certification_claim_is_found` |
| The Snowflake fixture fails by name on its HYBRID TABLE and is saved unreconciled | `test_ddl_import_fixtures.py::test_the_documentation_derived_snowflake_fixture_fails_by_name_and_is_unreconciled` |

**Honest limits:**

* **The genuine exports are of public sample schemas** (HR, CO, AdventureWorks,
  Pagila), each from the database version its provenance header names. A
  client's schema can use syntax none of them do; the import then names the
  statement it could not read rather than dropping it (PL-019).
* **Tables, columns, keys, constraints, defaults and descriptions are
  imported.** Indexes, sequences, views, procedures and similar objects are
  listed in the report, not imported.
* **Snowflake is not certified**, and cannot be until a genuine `GET_DDL`
  export replaces the documentation-derived fixture.

**Verified:** 2026-09-29 · **Sprint:** 8 · **Version:** unreleased
**Expires:** if any fixture stops reconciling, if the DDL Fixtures workflow stops
reproducing the committed exports, or if the Snowflake fixture is replaced (the
claim is then re-scoped, not extended).
**Usable in:** import page, engagement proposal, technical review, capability
statement, one-pager. **Not** usable as a claim about Snowflake certification.

---

## PL-019 — Every import is reconciled against the file, by a counter that shares no code with the parser

**Claim:** "Every DDL import is checked against counts taken from the file
itself by an independent counter. A model is saved *reconciled* only when every
count matches; otherwise it is saved *unreconciled*, and the report names each
gap by statement and line. The report downloads as Markdown or JSON."

**Evidence** (CI run 36644605175 on `main` at `4ea57f7`):

| Property | Test |
| :-- | :-- |
| The independent counter agrees with each database's catalog | `test_ddl_import_fixtures.py::test_the_independent_counter_agrees_with_the_catalog` |
| A statement the importer drops is a gap, named by its statement | `test_ddl_import_core.py::test_negative_control_a_statement_the_importer_drops_is_a_gap_by_statement` |
| An import with a gap is saved unreconciled; a clean one reconciled | `test_ddl_import_api.py::test_an_import_with_gaps_is_saved_unreconciled`, `test_a_member_imports_oracle_hr_and_it_is_stored_reconciled` |
| The report downloads as Markdown and JSON | `test_ddl_import_api.py::test_the_report_downloads_as_markdown_and_json_for_a_viewer` |
| On the running appliance, over HTTP: HR and AdventureWorks show zero gaps in the response, the stored report and the database row read with SQL | black-box `test_config_b.py::test_b10_a_genuine_export_imports_with_zero_gaps` |
| Air-gapped, with no route out: HR reconciles, and nothing is recorded in the egress ledger | black-box `test_config_c.py::test_c4_a_ddl_import_needs_no_route_out` |

**Honest limits:**

* **Reconciliation compares counts**: tables, columns, primary keys, foreign
  keys, UNIQUE and CHECK constraints, and descriptions. Matching counts do not
  prove that every imported value is right; the fixture tests above compare
  values against the catalog, a client's import is compared by count.

**Verified:** 2026-09-29 · **Sprint:** 8 · **Version:** unreleased
**Expires:** if a dropped statement stops being a gap, or if B10 or C4 fails.
**Usable in:** import page, engagement proposal, regulated-buyer review.

---

## PL-020 — Exported PostgreSQL DDL is applied to a real PostgreSQL, and what it cannot state is named

**Claim:** "The PostgreSQL DDL ModelBox exports for an imported schema is run
on a real PostgreSQL 16 in CI, and the resulting catalog is compared with the
source's. Anything the export cannot state is listed as a named gap at the top
of the file, and the shortfall in the catalog equals those gaps."

**Evidence** (Backend Pytest (Postgres) job, CI run 36644605175 on `main` at
`4ea57f7`):

| Property | Test |
| :-- | :-- |
| The job has its PostgreSQL server; the check cannot skip there | `test_ddl_on_postgres.py::test_the_postgres_job_has_its_server` |
| HR, CO, Pagila and AdventureWorks: PostgreSQL accepts the export, and its catalog matches the manifest less the named gaps | `test_ddl_on_postgres.py::test_postgresql_accepts_the_export_and_its_catalog_matches_the_manifest` |
| An invalid export makes the check fail | `test_ddl_on_postgres.py::test_negative_control_an_invalid_export_makes_the_check_fail` |

**Honest limits:**

* **Execution is PostgreSQL only.** Other certified dialects are checked by
  grammar (PL-001), not run.
* **Named gaps are real losses**, for example AdventureWorks' computed
  columns, and sequence defaults and user-defined types the model does not
  hold. They are stated in the file; they are not supplied.

**Verified:** 2026-09-29 · **Sprint:** 8 · **Version:** unreleased
**Expires:** if PostgreSQL refuses an exported file, if the shortfall differs
from the named gaps, or if the PostgreSQL image pin changes without a re-run.
**Usable in:** export UI, technical review.

---

## PL-021 — "Verified" in a data dictionary means three stated conditions, checked by the server

**Claim:** "A dictionary field is marked verified only when an approver asks,
the model is a reconciled import, the field's definition passes the
machine-checkable rules of ISO/IEC 11179-4, and its provenance is recorded and
is not an AI draft. A verified value that changes returns to pending review.
No one can set 'verified' directly."

**Evidence** (CI run 36644605175 on `main` at `4ea57f7`):

| Property | Test |
| :-- | :-- |
| All three conditions verify a field | `test_dictionary_verification.py::test_a_reconciled_import_with_a_sound_definition_and_provenance_verifies` |
| Each condition alone refuses, and each refusal is its own condition | `test_an_unreconciled_import_keeps_a_field_unverified`, `test_a_definition_failing_the_11179_rules_keeps_a_field_unverified`, `test_a_value_without_provenance_keeps_a_field_unverified`, `test_an_ai_draft_is_never_verified`; negative control `test_negative_control_each_refusal_is_its_condition` |
| An edited verified value returns to pending | `test_dictionary_verification.py::test_editing_a_verified_value_makes_it_pending` |
| A request that states a status is refused | `test_dictionary_verification.py::test_setting_verified_directly_is_refused` |
| The database refuses a verified row without a reviewer, time and provenance | `test_the_database_refuses_a_verified_row_without_a_reviewer`; negative control `test_negative_control_without_the_provenance_condition_the_database_refuses` |
| The dictionary says verified only where the attestation does | `test_dictionary_verification.py::test_the_dictionary_shows_verified_only_where_the_attestation_says_so` |
| In a browser, on the running appliance: verify a field, see the counts change, edit it back to pending; an unreconciled import's fields are refused | Engagement Journey (PL-025) |

**Honest limits:**

* **Only the machine-checkable rules of ISO/IEC 11179-4 are applied.** The rest
  of the standard is judgement; passing these rules does not claim it, and
  "verified" does not claim a definition is correct for the business.
* **Values saved before this release are "recorded"**, with no provenance, and
  cannot be verified until someone supplies them again.

**Verified:** 2026-09-29 · **Sprint:** 8 · **Version:** unreleased
**Expires:** if any condition can be bypassed, or if an edited value stays
verified.
**Usable in:** dictionary export, engagement proposal, regulated-buyer review,
in the words "definitions, owners, sources and validation rules of the kind
BCBS 239 expects". **Not** usable as a compliance claim.

---

## PL-022 — The drift report finds exactly the drift a real database was given, classified by written rules

**Claim:** "The drift report compares a saved model with a DDL export of the
deployed schema. On real Oracle, SQL Server and PostgreSQL databases altered by
committed scripts, it reports exactly the drifts each script makes, and
classifies each as breaking, non-breaking or informational by nineteen rules
published in the user guide. A drift touching a verified dictionary field is
flagged, and an unreconciled import is warned about first."

**Evidence** (CI run 36644605175 on `main` at `4ea57f7`; the drifted exports are
produced by the DDL Fixtures workflow, run 36623075855 on `main`):

| Property | Test |
| :-- | :-- |
| HR (Oracle), AdventureWorks (SQL Server), Pagila (PostgreSQL): exactly the expected drifts, each classified as its hand-written manifest says | `test_drift_fixtures.py::test_the_report_finds_exactly_the_expected_drifts`; negative controls `test_negative_control_a_suppressed_drift_category_fails`, `test_negative_control_a_broken_classification_rule_fails` |
| A baseline against itself has no drift | `test_drift_fixtures.py::test_a_baseline_against_itself_has_no_drift` |
| The drifted exports are genuine tool output | `test_drift_fixtures.py::test_the_drift_fixtures_are_genuine_tool_output` |
| Every rule has a case and every drift kind a rule; the user guide lists each rule with its text and class | `test_drift_rules.py::test_each_rule_classifies_its_case`, `test_every_rule_has_a_case_and_every_kind_a_rule`, `test_the_user_guide_lists_every_rule_with_its_text_and_class`; negative control `test_negative_control_a_broken_rule_changes_its_class` |
| Columns pair by name, never by internal identity | `test_drift_report.py::test_column_identity_is_never_used_to_pair` |
| The verified-field flag, and the unreconciled warning first in every format | `test_drift_report.py::test_a_drift_on_a_verified_field_is_flagged`, `test_an_unreconciled_import_says_so_at_the_top_of_every_format`; negative control `test_negative_control_an_unverified_field_is_not_flagged` |
| In a browser: the drifted HR export's rows match the manifest by kind, place and class, and only the drift on a verified field is flagged | Engagement Journey (PL-025) |

**Honest limits:**

* **Renames are not detected.** A renamed column is a removal and an addition;
  a "possible rename" hint is only a hint.
* **It compares what DDL states**: tables, columns, types, nullability,
  defaults, keys, constraints and descriptions. Data, indexes and grants are
  not compared.

**Verified:** 2026-09-29 · **Sprint:** 8 · **Version:** unreleased
**Expires:** if a fixture's report differs from its manifest, or if a rule
changes class without its manifest and the user guide changing with it.
**Usable in:** engagement proposal, drift report page, technical review,
capability statement, one-pager.

---

## PL-023 — A migration says, in the DDL and on screen, which statements drop data

**Claim:** "Every statement in a generated migration that drops data says so in
the SQL and in the diff panel. A column is renamed only between versions of the
same model; between separately saved models, columns pair by name, so an
uncertain rename is shown as a removal and an addition, with the removal's data
loss stated."

**Evidence** (CI run 36644605175 on `main` at `4ea57f7`):

| Property | Test |
| :-- | :-- |
| Separately saved models pair by name, so an added column is an addition | `test_diff_engine.py::test_separately_saved_models_pair_by_name_so_an_added_column_is_an_addition`; negative control `test_negative_control_id_pairing_across_models_brings_the_false_rename_back` |
| The endpoint never renames across separately saved models | `test_diff_engine.py::test_the_diff_endpoint_never_renames_across_separately_saved_models` |
| An uncertain rename is a drop and an add, and the migration says so | `test_diff_engine.py::test_an_uncertain_rename_is_a_drop_and_an_add_and_the_migration_says_so` |
| A dropped table says its data goes too | `test_diff_engine.py::test_a_dropped_table_says_its_data_goes_too` |
| The diff panel names each column whose data is dropped | `DiffPanel.test.tsx` "says the migration drops data, naming each column"; negative control "no alert when nothing is dropped" |

**Honest limits:**

* **The migration is generated, not run.** Whether to apply a statement that
  drops data is the reader's decision; the product states the loss, it does not
  prevent it.

**Verified:** 2026-09-29 · **Sprint:** 8 · **Version:** unreleased
**Expires:** if a dropping statement lacks its data-loss line, or if the diff
renames across separately saved models.
**Usable in:** migration page, technical review.

---

## PL-024 — Workspace members and roles are managed in the product, within guards the server enforces

**Claim:** "A workspace OWNER or ADMIN adds existing users, changes their roles
and removes them, through the API and the members page. No one grants a role
above their own, an ADMIN cannot make an OWNER, a workspace always keeps an
OWNER, and a removed member's API keys stop at once."

**Evidence** (CI run 36644605175 on `main` at `4ea57f7`; authorisation tests sign
in with real credentials):

| Property | Test |
| :-- | :-- |
| An owner adds an existing user; an email with no user is refused by name | `test_members.py::test_an_owner_adds_an_existing_user`, `test_an_email_with_no_user_is_refused_by_name` |
| An admin changes a role and removes a member; a member cannot manage members | `test_members.py::test_an_admin_changes_a_role_and_removes_a_member`, `test_a_member_cannot_manage_members` |
| An admin cannot make an owner | `test_members.py::test_an_admin_cannot_make_an_owner`; negative control `test_negative_control_without_the_rule_an_admin_makes_an_owner` |
| The last owner can never be demoted or removed | `test_members.py::test_the_last_owner_can_never_be_demoted_or_removed`; negative control `test_negative_control_without_the_guard_the_last_owner_goes` |
| A removed member's keys stop at once | `test_members.py::test_a_removed_members_keys_stop_at_once`; negative control `test_negative_control_a_membership_read_once_would_keep_the_key` |
| The members page: its controls follow the viewer's role | `src/app/settings/members/page.test.tsx` (7 tests) |
| On the running appliance, the black-box suite adds its VIEWER through the members API | black-box `conftest.py` `world`, used by B5 and B6 (PL-016) |

**Honest limits:**

* **The members API adds existing users only.** Users come from OIDC, SCIM,
  `create-owner` or, after v1.15.1, `create-user` (PL-044).
* **One organisation per appliance**, as in PL-016.

**Verified:** 2026-09-29 · **Sprint:** 8 · **Version:** unreleased
**Expires:** if any guard above can be bypassed, or if a removed member's key
still acts.
**Usable in:** security FAQ, regulated-buyer review, admin guide.

---

## PL-025 — One consultant engagement runs end to end in a real browser on every change

**Claim:** "On every change, CI starts the appliance as installed, and a
browser walks one engagement: sign in, import the genuine Oracle HR export
(zero gaps), edit and save dictionary fields that survive a reload, verify a
field and see it lapse on edit, compare a drifted export, and export
PostgreSQL DDL. The same run shows a documentation-derived Snowflake import
warned about first and refused verification."

**Evidence:** `e2e/tests/journey.spec.ts`, run by the required **Engagement
Journey** check against the appliance in configuration B, with the owner made
by `create-owner`; on `main` at `4ea57f7`, CI run 36644605175: `2 passed`, no
retries.

**Honest limits:**

* **One browser (Chromium), one engagement.** It exercises the path a
  consultant takes, not every screen.
* **It runs in CI**, against images built from the commit; published images are
  checked by the Verify Release workflow.

**Verified:** 2026-09-29 · **Sprint:** 8 · **Version:** unreleased
**Expires:** if the Engagement Journey check fails or stops being required.
**Usable in:** engagement proposal, technical review, capability statement,
one-pager.

---

## PL-026 — SQL Server and Oracle types, identities and sequences are exported to PostgreSQL as PostgreSQL runs them

**Claim:** "A PostgreSQL export of a SQL Server or Oracle model writes `money`,
`smallmoney` and `bit` as exact PostgreSQL types, keeps identity columns with
their seed and increment, and creates a PostgreSQL model's sequences with their
defaults. `hierarchyid` and `geography` are written as `ltree` and PostGIS
`geography` only when the export is told the target has the extension;
otherwise, and wherever a mapping is not exact, the column is a named gap. Each
mapping is applied to a real PostgreSQL in CI."

**Evidence** (Backend Pytest (Postgres) job, CI run 36760239384 on `main` at
`56667b4`):

| Property | Test |
| :-- | :-- |
| The job has its PostgreSQL and PostGIS servers; the PostGIS image is pinned by digest | `test_type_mappings_on_postgres.py::test_the_postgres_job_has_its_servers`, `test_the_postgis_image_is_pinned_by_digest`; negative control `test_negative_control_a_tag_alone_is_not_a_pin` |
| SQL Server types and identities are accepted, and read back from the catalog | `test_type_mappings_on_postgres.py::test_sql_server_types_and_identity_on_postgresql`; negative control `test_negative_control_without_the_bit_mapping_postgresql_refuses_the_check` |
| Oracle identities, a PostgreSQL sequence default, `ltree` and PostGIS `geography` | `test_type_mappings_on_postgres.py::test_oracle_identity_columns_on_postgresql`, `test_a_postgresql_sequence_default_on_postgresql`, `test_hierarchyid_as_ltree_on_postgresql`, `test_geography_as_postgis_geography` |
| Plain mappings are exact and not gaps; without the options, `hierarchyid` and `geography` are named gaps | `test_type_mappings.py::test_money_smallmoney_and_bit_are_exact_and_not_gaps`, `test_without_the_options_hierarchyid_and_geography_are_named_gaps`; negative control `test_negative_control_without_the_mapping_the_column_is_a_named_gap` |
| Every identity and sequence the importer read is emitted or named | `test_type_mappings.py::test_every_identity_and_sequence_is_emitted_or_named`; negative controls `test_negative_control_an_importer_that_loses_identity_fails_the_count`, `test_negative_control_an_importer_that_skips_sequences_fails_the_count` |
| A column an Oracle trigger fills from a sequence is a named gap | `test_type_mappings.py::test_a_column_an_oracle_trigger_fills_is_a_named_gap` |

**Honest limits:**

* **PostgreSQL is the only target executed.** Other targets are parsed (PL-001).
* **An Oracle identity on `NUMBER(*,0)`** is exported as a sequence default,
  because PostgreSQL allows identity only on integer types; the file says so.
* **An extension is never assumed.** Without the option, `hierarchyid` and
  `geography` columns are named gaps, not typed.

**Verified:** 2026-09-30 · **Sprint:** 9 · **Version:** unreleased
**Expires:** if PostgreSQL refuses a mapped column, if a mapping stops being
exact without becoming a named gap, or if the PostGIS pin changes without a
re-run.
**Usable in:** export UI, technical review, migration engagements.

---

## PL-027 — SQL Server computed columns become PostgreSQL generated columns where the expression carries over, and are named where it does not

**Claim:** "A SQL Server computed column is exported to PostgreSQL as a
generated column when every part of its expression is on a stated list:
column references, literals, arithmetic, `ISNULL` written as `COALESCE`, and
`CONVERT` written as `CAST`, with `+` on strings written as `||`. Anything else
is a named gap quoting the expression. Each generated column says whether the
source stored it. On a real PostgreSQL, each one computes what the source
computes."

**Evidence** (CI run 36760239384 on `main` at `56667b4`; the PostgreSQL tests in
the Backend Pytest (Postgres) job):

| Property | Test |
| :-- | :-- |
| AdventureWorks: seven generated columns and three named gaps, counted from the file | `test_generated_columns.py::test_adventureworks_is_seven_emitted_and_three_gaps`, `test_each_computed_column_is_emitted_or_a_gap_quoting_the_file` |
| Each is labelled by where the source stores it | `test_generated_columns.py::test_every_generated_column_is_labelled_by_where_the_source_stores_it` |
| A string `+` is written as `||`, a numeric one is not | `test_generated_columns.py::test_string_plus_is_written_as_concatenation_and_numeric_plus_is_not`; negative control `test_negative_control_without_the_rewrite_a_string_plus_remains`, and `test_sqlglot_itself_keeps_the_string_plus` |
| PostgreSQL accepts every AdventureWorks generated column, and computes the source's values | `test_generated_columns_on_postgres.py::test_every_adventureworks_generated_column_is_accepted`, `test_postgresql_computes_what_the_source_computes`; negative control `test_negative_control_without_the_rewrite_postgresql_refuses_sales_order_number` |

**Honest limits:**

* **A computed column that SQL Server computes on read is stored in
  PostgreSQL.** The label says "virtual in source, stored in target".
* **Three AdventureWorks computed columns are named gaps**: two call a
  `hierarchyid` method and one a user function the model does not hold.

**Verified:** 2026-09-30 · **Sprint:** 9 · **Version:** unreleased
**Expires:** if PostgreSQL refuses a generated column, computes a different
value, or if the emitted and named counts stop being derived from the file.
**Usable in:** export UI, technical review, migration engagements.

---

## PL-028 — A T-SQL `LIKE` character class keeps its meaning in a PostgreSQL CHECK

**Claim:** "A SQL Server CHECK whose `LIKE` pattern uses a character class
(`[A-Za-z]`, `[0-9]`, ranges and sets, with `%` and `_`) is written for
PostgreSQL as `SIMILAR TO`, which reads the brackets the same way. A pattern
outside that subset is a named gap quoting it. On a real PostgreSQL, the
exported CHECK accepts and refuses what SQL Server's does."

**Evidence** (CI run 36760239384 on `main` at `56667b4`; the PostgreSQL tests in
the Artifact Fidelity Harness job):

| Property | Test |
| :-- | :-- |
| A character class is written as `SIMILAR TO`; `NOT LIKE` keeps its negation; a `LIKE` with no class stays `LIKE` | `test_ddl_export.py::test_a_tsql_character_class_is_written_as_similar_to_for_postgres`, `test_not_like_keeps_its_negation`, `test_a_like_without_a_character_class_stays_like` |
| A pattern outside the subset is a named gap; a target without `SIMILAR TO` names it too | `test_ddl_export.py::test_a_pattern_outside_the_translated_subset_is_a_named_gap`, `test_a_character_class_is_a_gap_for_targets_without_similar_to` |
| AdventureWorks: the one such CHECK is translated, and no other CHECK changes | `test_ddl_export.py::test_adventureworks_shelf_check_is_translated_and_no_other_is_affected` |
| On PostgreSQL 16.15: one letter or `'N/A'` is accepted, two letters or a digit refused | `test_dbt_on_postgres.py::test_the_shelf_check_means_what_sql_server_means`; control `test_control_without_the_translation_a_valid_letter_is_refused` |

**Honest limits:**

* **Collation is not captured.** SQL Server's default collations compare text
  case-insensitively and PostgreSQL's does not, so an export of a SQL Server
  model names a `collation` gap on each table with text keys, a UNIQUE on text
  or a pattern CHECK
  (`test_ddl_export.py::test_sql_server_text_comparisons_are_a_named_collation_gap_in_postgres`).
  The translated CHECK above means the same only under the same comparison.

**Verified:** 2026-09-30 · **Sprint:** 9 · **Version:** unreleased
**Expires:** if PostgreSQL's result for any shelf value differs from SQL
Server's, or if a pattern outside the subset is exported without a gap.
**Usable in:** export UI, technical review, migration engagements.

---

## PL-029 — A source-to-target mapping accounts for every target column, and every decision in it is a person's

**Claim:** "A mapping document lists every column of the target model as
mapped, explicitly unmapped, pending, silent or in drift, and states 'N of M
target columns mapped, K explicitly unmapped, S silent'. It is complete only
when nothing is pending, silent or in drift. ModelBox proposes candidates with
their scores; a proposal counts as nothing until a person decides. Every
decision records who made it, when, and what was shown, and is kept in an
append-only record. A column that disappears is flagged, never dropped."

**Evidence** (CI run 36760239384 on `main` at `56667b4`; API tests sign in with
real credentials and read stored rows back by SQL):

| Property | Test |
| :-- | :-- |
| Oracle HR mapped to a target derived from it, every target column accounted for | `test_mapping_api.py::test_hr_to_a_derived_target_accounts_for_every_target_column` |
| A pending proposal is never counted as mapped | `test_mapping_api.py::test_control_a_pending_proposal_is_never_counted_as_mapped` |
| Deleting one accepted mapping is reported as missing | `test_mapping_api.py::test_control_deleting_one_accepted_mapping_is_reported_as_missing` |
| Removing a mapped source column raises the drift flag; a gone target is kept and flagged | `test_mapping_api.py::test_control_removing_a_mapped_source_column_raises_the_drift_flag`, `test_mapping.py::test_an_entry_whose_target_column_is_gone_is_kept_and_flagged` |
| A decision needs a person: no credentials, an API key and a body naming a decider are refused | `test_mapping_api.py::test_control_a_proposal_cannot_be_accepted_without_a_person` |
| An accepted proposal records the person and the evidence shown | `test_mapping_api.py::test_accepting_a_proposal_records_the_person_and_the_evidence_shown` |
| The decisions record is append-only for every role, and outlives the document | `test_ledger_roles_postgres.py::test_the_mapping_decisions_ledger_is_append_only_for_everyone`, `test_mapping_api.py::test_deleting_the_document_keeps_its_decisions` |
| Exports in CSV, Markdown, HTML and JSON carry the completeness line and every target column; a lineage per column | `test_mapping_api.py::test_the_exports_are_served_in_every_format`, `test_mapping.py::test_every_export_carries_the_completeness_line_and_every_target_column`, `test_mapping_api.py::test_the_lineage_of_a_target_column_names_its_sources_and_decisions` |
| A downgrade keeps the decisions record, and upgrading again adopts it | `test_migration_0015_to_head_populated.py::test_0030_downgrade_keeps_the_decisions_and_a_re_upgrade_adopts_them` |

**Honest limits:**

* **Transformations are stated, not run.** A mapping's logic is recorded as
  written; no test executes it against data.
* **Proposals come from names and types only.** Their scores rank candidates;
  they are not a measure of how often a proposal is right.
* **Columns are picked from lists.** The panel does not yet pick columns on
  the canvas.

**Verified:** 2026-09-30 · **Sprint:** 9 · **Version:** unreleased
**Expires:** if a target column can be left out of the document without being
reported, if a proposal counts as mapped, or if a decision can be made without
a person.
**Usable in:** engagement proposal, mapping page, technical review, capability
statement, one-pager, in the words "attribute-level lineage from source to
target".

---

## PL-030 — PII and time-column suggestions are guesses a person decides, and never become "verified" by themselves

**Claim:** "ModelBox suggests which columns hold PII, from named rules that read
column names, types, source comments and CHECK constraints, each anchored on
NIST SP 800-122 §2.2 or GLBA's definition of nonpublic personal information. It
also ranks every date or time column as a candidate for a table's aggregation
time column, flagging row-audit columns. A suggestion is stored beside the
model and never changes it. A person accepts or rejects it; an accepted PII
value is pending review, and only an approver can verify it. A table's
semantic-layer measures appear only once a person has chosen its time column."

**Evidence** (CI run 36760239384 on `main` at `56667b4`; API tests sign in with
real credentials and read stored rows back by SQL):

| Property | Test |
| :-- | :-- |
| Each of the 42 rules suggests its category from its signal, and is silent without it | `test_suggestion_rules.py::test_each_rule_suggests_its_category_from_its_signal`; negative control `test_negative_control_each_rule_without_its_signal_is_silent`; `test_every_rule_has_an_example` |
| A phrase qualified into something else is not suggested | `test_suggestion_rules.py::test_a_phrase_followed_by_a_qualifier_is_not_the_thing_itself`; negative control `test_negative_control_without_the_qualifier_words_they_are_suggested` |
| Every category is anchored on the text that lists it | `test_suggestion_rules.py::test_every_category_is_anchored_on_the_text_that_lists_it` |
| AdventureWorks' SalesOrderHeader offers OrderDate, DueDate, ShipDate and ModifiedDate, ranked, with ModifiedDate flagged; an audit-only table offers its column flagged | `test_suggestion_rules.py::test_sales_order_header_offers_every_temporal_column_with_modified_date_flagged`, `test_an_audit_only_table_offers_its_column_flagged_low`; negative control `test_negative_control_without_the_audit_flag_the_check_fails` |
| Running the rules changes no model and no export | `test_suggestions_api.py::test_running_the_rules_stores_pending_guesses_and_changes_nothing` |
| A suggestion never reaches "verified" without an approver; no credentials, a viewer, an API key, or a body naming a status or decider is refused | `test_suggestions_api.py::test_a_suggestion_never_reaches_verified_without_an_approver` |
| The database refuses a verified or non-heuristic suggestion | `test_suggestions_api.py::test_negative_control_the_database_refuses_a_verified_or_non_heuristic_suggestion`; on PostgreSQL, `test_migration_0015_to_head_populated.py::test_0031_downgrade_clears_only_the_newer_pii_types_and_lists_each` |
| AdventureWorks gets MetricFlow measures only after a person confirms its time column | `test_suggestions_api.py::test_adventureworks_gets_metricflow_measures_only_after_a_person_confirms_the_time_column` |
| With time columns confirmed, each certified import's semantic model is accepted by `dbt parse` (PL-011) | `test_artifact_fidelity.py::test_metricflow_for_an_imported_schema_with_time_columns_parses_in_dbt` |
| A bad client rules file stops the backend | `test_suggestion_rules.py::test_the_backend_does_not_start_on_a_bad_rules_file`; control `test_control_the_backend_starts_on_a_good_rules_file` |

**Honest limits:**

* **No accuracy figure is claimed for the PII rules**, and none is measured. A
  suggestion is a guess for a person to decide.
* **A time column's confidence is a ranking from written rules**, not a
  probability.
* **Concurrent decisions are not tested.** A test shows that a decision reads
  the suggestion as the database holds it; decisions on one model take a lock,
  but no test runs two requests at once.

**Verified:** 2026-09-30 · **Sprint:** 9 · **Version:** unreleased
**Expires:** if a suggestion can change a model without a person, if one can
become verified, or if an accuracy figure appears on a public surface.
**Usable in:** dictionary page, engagement proposal, regulated-buyer review.

---

## PL-031 — A modelling decision is an append-only history, and an AI can propose but not decide

**Claim:** "ModelBox records a modelling decision as a series of events: who
opened the question, who proposed an answer, who decided, on what evidence, and
who entered each step. The events are append-only for both database roles the
appliance creates, the application's and the owner's. A decision's current state is what its events add up
to. The person who entered an event is always the signed-in caller, and an AI
actor may open, propose and comment, never decide."

**Evidence** (CI run 51901662461 on `main` at `1eea5e9`; API tests sign in with
real credentials and read stored rows back by SQL):

| Property | Test |
| :-- | :-- |
| Every decision's row is rebuilt from its events alone, in the store and over HTTP | `test_decision_store.py::test_every_decision_row_is_rederived_from_its_events`, `test_decisions_api.py::test_a_history_driven_over_http_stays_re_derivable_and_human`; negative control `test_negative_control_a_row_changed_without_an_event_fails_the_check` |
| Every decided row points at a decided event by a person; the AI cannot decide | `test_decision_store.py::test_every_decided_row_points_at_a_human_decided_event`, `test_the_ai_cannot_decide`; negative control `test_negative_control_a_row_decided_on_an_ai_proposal_fails_the_check` |
| The three ledgers refuse UPDATE, DELETE and TRUNCATE, by grant for the application's role and by trigger for the owner | `test_ledger_roles_postgres.py::test_the_decision_ledgers_are_append_only_for_everyone`; negative control `test_negative_control_without_the_revoke_or_the_trigger_a_decision_event_is_rewritten` |
| Each database CHECK refuses its case, and accepts it once dropped | `test_migration_0015_to_head_populated.py::test_0032_every_check_refuses_its_case_and_accepts_it_once_dropped` |
| The recorder is the caller, never a field in the request | `test_decisions_api.py::test_the_recorder_is_the_caller_and_never_a_body_field` |
| Each act writes its audit event, and a rolled-back act leaves neither | `test_decision_store.py::test_each_act_writes_its_audit_event_with_the_recorder`, `test_a_rolled_back_act_leaves_neither_its_event_nor_its_audit_event` |
| A downgrade keeps every decision, and upgrading again adopts the tables | `test_migration_0015_to_head_populated.py::test_0032_downgrade_keeps_every_table_and_a_re_upgrade_adopts_them`, `test_0033_widens_the_kind_check_and_a_downgrade_keeps_it` |
| Each act on the decision page is refused by the server below its minimum role and accepted at it, and the page is told the same (added 2026-12-28) | `test_screen_actions.py::test_each_act_is_enforced_by_its_route_and_the_page_is_told_the_same`, `test_every_write_the_pages_make_to_these_records_is_covered`; negative controls `test_negative_control_without_the_role_check_a_refused_act_lands`, `test_negative_control_an_offer_that_does_not_ask_disagrees` |
| A question is opened on its own page, at MEMBER and above, and holds what the page sent and who sent it (added 2026-12-29) | `test_workspace_actions.py::test_each_act_is_enforced_by_its_route_and_the_page_is_told_the_same`, `test_an_opened_decision_holds_what_the_page_sent_and_who_sent_it`, `test_every_write_the_pages_make_to_a_workspace_is_tried_or_named_here`; negative controls `test_workspace_actions.py::test_negative_control_without_the_role_check_a_refused_act_lands`, `test_workspace_actions.py::test_negative_control_an_offer_that_does_not_ask_disagrees`; the page, `frontend/src/app/decisions/new/page.test.tsx` |
| Every act on a decision takes its lock before it reads, so two at once leave one answer and two places in the history (added 2026-12-29) | `test_decision_lock.py::test_every_act_takes_the_lock_before_it_looks`, `test_two_answers_at_once_leave_one_decision`, `test_two_comments_at_once_take_two_places`; negative controls `test_negative_control_an_act_that_looks_first_is_found`, `test_negative_control_without_the_lock_both_answers_land`, `test_negative_control_without_the_lock_two_comments_share_a_place` |
| The page shows every event in the server's order, with who said it and who entered it (added 2026-12-28) | `frontend/src/app/decisions/[id]/page.test.tsx`; in a browser, with two people, `e2e/tests/decisions-and-mapping.spec.ts` |

**Honest limits:**

* ~~**Decisions are reached through the API.** No screen lists or edits them
  yet.~~ **Narrowed 2026-12-27**, for releases after v1.14.2: a decision can also
  be taken away as a file, with its whole history (PL-039;
  `test_decision_export.py::test_an_export_matches_the_fixture_s_history_byte_for_byte`,
  `test_every_member_may_export_and_nobody_else`).
* ~~**No screen lists, edits or exports decisions yet.** All of it is done through
  the API.~~ **Struck 2026-12-28**, for releases after v1.14.2: the Decisions
  pages list, show, propose, cite evidence, name the domain owner, decide, sign
  off and export (`test_screen_actions.py::test_each_act_is_enforced_by_its_route_and_the_page_is_told_the_same`,
  and in a browser `e2e/tests/decisions-and-mapping.spec.ts`).
* ~~**Some acts are still done through the API only:** opening a decision,
  commenting, recording what someone else said, confirming or rejecting it as
  that person, withdrawing evidence, linking a change, changing the assignee,
  turning `blocking` off, removing governed elements, and superseding.~~
  **Narrowed 2026-12-29**, for releases after v1.14.2: a page opens a decision,
  and offers it only to someone the route would accept
  (`test_workspace_actions.py::test_each_act_is_enforced_by_its_route_and_the_page_is_told_the_same`,
  and in a browser `e2e/tests/decisions-and-mapping.spec.ts`). The list below
  replaces this one, which left four acts out.
* **These acts are done through the API only:** commenting; recording what
  someone else said, and confirming or rejecting it as that person; dating a
  decision; giving a proposal a confidence; citing a mapping decision, an audit
  event, a suggestion or a model element as evidence; withdrawing evidence;
  linking a change; assigning the decision; turning `blocking` off; governing a
  relationship; removing a governed element; and superseding.
* **Once a question is open, it cannot be made blocking, and nothing can be added
  to what it governs,** on screen or through the API. Another question can be
  opened.
* **No AI writes a decision today.** The rule exists in the database so that a
  later feature starts under it.
* **A database superuser can remove a trigger.** The claim covers the roles the
  appliance creates, not an administrator of the database server.

**Verified:** 2026-12-26 · **Sprint:** 10a · **Version:** unreleased
**Expires:** if a decision's row can differ from its events, if a ledger accepts
a change, or if an AI actor can decide.
**Usable in:** engagement proposal, regulated-buyer review, technical review.

---

## PL-032 — Whoever shaped a blocking decision cannot settle it, and the one exception is recorded and shown

**Claim:** "A blocking decision is settled by someone other than the people who
shaped it, whatever their role, an owner included. Where nobody else in the
workspace could settle it, the one approver may ask for a single-operator
exception: it is refused while anyone else is eligible, recorded with the
workspace's members at that moment, and never shown as an independent
sign-off."

This is a process control (separation of duties) with the limits below, not a
security boundary.

**Evidence** (CI run 51901662461 on `main` at `1eea5e9`; the two concurrency
tests in the Backend Pytest (Postgres) job):

| Property | Test |
| :-- | :-- |
| On each of the four settling routes the proposer is refused and a second approver succeeds | `test_separation.py::test_the_proposer_is_refused_and_a_second_approver_settles`; negative control `test_negative_control_without_the_check_the_proposer_settles` |
| An owner who shaped the decision is refused too | `test_separation.py::test_an_owner_who_shaped_it_is_refused_too` |
| People are compared, not credentials: a proposal through one's own API key still excludes them; a key cannot settle | `test_separation.py::test_a_proposal_made_through_the_proposer_s_own_key_still_excludes_them`, `test_a_key_cannot_settle_and_its_creator_signed_in_can`; negative control `test_negative_control_without_the_guard_a_key_settles` |
| Before it is decided, everyone who opened it or proposed an answer is excluded | `test_separation.py::test_an_undecided_decision_excludes_everyone_who_shaped_it` |
| The exception is explicit, recorded and labelled, and refused while anyone else is eligible | `test_separation.py::test_the_single_operator_exception_is_explicit_recorded_and_labelled`, `test_the_exception_is_refused_while_anyone_else_is_eligible`; negative control `test_negative_control_with_eligibility_emptied_the_exception_is_granted` |
| It never becomes an ordinary sign-off, though one may follow it | `test_separation.py::test_an_exception_never_becomes_a_normal_sign_off_but_can_be_followed_by_one` |
| Two sign-offs at once record exactly one | `test_separation.py::test_two_concurrent_sign_offs_record_exactly_one`; negative control `test_negative_control_without_the_lock_both_sign_offs_land` |

**Honest limits:**

* **People are compared by account.** One person with two unlinked accounts
  counts as two. One account per person is for the organisation's identity
  provider to enforce.
* **Model sign-off is not subject to separation of duties.** Whoever edited a
  model may approve it, and every export label says so (PL-033).
* **Only blocking decisions and mapping documents (PL-034) are covered.** A
  non-blocking decision is superseded or narrowed without a second person, and
  the act is recorded.

**Verified:** 2026-12-26 · **Sprint:** 10a · **Version:** unreleased
**Expires:** if anyone who shaped a blocking decision can settle it without a
recorded exception, or if an exception is granted while someone else is
eligible.
**Usable in:** engagement proposal, regulated-buyer review, always with the
three limits (the claims guard checks each document that uses the term).

---

## PL-033 — Every export says whether it is draft or final, and why

**Claim:** "Every export is labelled. It reads final only when the model is
approved at its current version and no blocking decision about it is open;
otherwise it reads draft and names what is open. A decision settled by a
single-operator exception is named as not an independent sign-off. The label
never withholds a file. A later edit, rename or change of dialect makes a new
version, and the exports read draft again."

**Evidence** (CI run 51901662461 on `main` at `1eea5e9`; the labelled-artifact
tests in the Artifact Fidelity Harness job, and `ExportPanel.approval.test.tsx`
in the Frontend Lint job):

| Property | Test |
| :-- | :-- |
| An open blocking decision makes every export draft, and is named | `test_export_label.py::test_an_open_blocking_decision_makes_every_export_draft_and_is_named`; negative control `test_negative_control_without_the_open_decision_check_it_reads_final` |
| After a second person's sign-off and model approval, it reads final | `test_export_label.py::test_a_sign_off_clears_the_decision_and_model_approval_makes_it_final` |
| A single-operator exception is named in every export | `test_export_label.py::test_a_single_operator_exception_is_labelled_in_every_export`; negative control `test_negative_control_without_the_single_operator_list_it_reads_independently_signed` |
| A new dialect or title makes a new version, and the export is draft again | `test_export_label.py::test_changing_the_dialect_makes_a_new_version_and_the_export_draft_again`, `test_a_retitle_makes_a_new_version_and_the_export_draft_again`; negative controls `test_negative_control_without_the_bump_the_old_approval_still_reads_final`, `test_negative_control_without_the_bump_a_retitled_model_still_reads_final` |
| A final label names the dialect the file was written in | `test_export_label.py::test_a_final_label_names_the_dialect_it_was_rendered_in` |
| The label is deterministic, and a decision's title cannot end a comment or run as a template | `test_export_label.py::test_two_exports_of_one_state_are_byte_identical`, `test_a_question_cannot_escape_a_comment_or_reach_jinja`; negative control `test_negative_control_without_breaking_jinja_a_comment_carries_it` |
| Labelled files are still accepted by the tools that read them | `test_artifact_fidelity.py::test_labelled_ddl_reparses_and_lints`, `test_labelled_ddl_executes_on_duckdb`, `test_labelled_dbt_project_with_metricflow_parses`, `test_labelled_cube_executes`, `test_labelled_odcs_keeps_its_shape`, `test_labelled_avro_parses`, `test_labelled_protobuf_compiles_with_the_same_tags` |

**Honest limits:**

* **Some files cannot carry a label:** dbt's `.sql` models, CSV seeds and the
  dictionary's CSV files. The API response and the export panel show it for
  those.
* **Separation of duties keeps its three limits** (PL-032): people are compared
  by account, model sign-off is not subject to separation of duties, and a
  single-operator exception exists. For releases after v1.14.2 (added
  2026-12-28), every label, draft or final, of a model or a mapping, states the
  three on one line
  (`test_export_label.py::test_every_label_draft_or_final_states_the_three_limits`;
  negative control `test_negative_control_a_label_missing_a_limit_is_found`).
  Up to v1.14.2, only a final label of a model stated a limit, the second.
* **An ODCS contract's `status` stays `draft`**, with the label in its
  `customProperties`: the standard has no value that means "approved".

**Verified:** 2026-12-26 · **Sprint:** 10a · **Version:** unreleased
**Expires:** if an export reads final with a blocking decision open or without
an approval of the current version, or if a format loses its label.
**Usable in:** export UI, engagement proposal, technical review, capability
statement, one-pager.

---

## PL-034 — Whoever shaped a mapping document cannot approve it without a recorded exception, and the approval lapses when what it covers changes

**Claim:** "A complete source-to-target mapping is approved by an approver who
neither created it nor decided any of its entries, or, where nobody else is
eligible, under a recorded single-operator exception. The approval covers the
document and the schema of both models: a changed table, column, type, key or
constraint returns the mapping to draft and the export says which changed. A
rename alone does not. An approved export keeps the titles it was approved
with."

**Evidence** (CI run 51901662461 on `main` at `1eea5e9`; the two concurrency
tests in the Backend Pytest (Postgres) job):

| Property | Test |
| :-- | :-- |
| An approver who did not shape it approves, and the export reads final | `test_mapping_approval.py::test_an_approver_who_did_not_shape_it_approves_and_the_export_reads_final` |
| Whoever shaped it is refused, an owner included | `test_mapping_approval.py::test_whoever_shaped_it_is_refused_an_owner_included`; negative control `test_negative_control_without_the_separation_check_the_creator_approves` |
| An API key cannot approve; an incomplete document is refused | `test_mapping_approval.py::test_an_api_key_cannot_approve_and_the_same_person_signed_in_can`, `test_an_incomplete_document_is_refused`; negative control `test_negative_control_without_the_completeness_check_it_is_approved` |
| A content change or a source column change lapses the approval | `test_mapping_approval.py::test_a_content_change_lapses_the_approval_and_a_new_approval_restores_it`, `test_a_column_change_in_the_source_model_lapses_the_approval` |
| A rename, a description or a dialect change does not | `test_mapping_rename.py::test_a_target_retitle_leaves_the_mapping_approved_and_final`, `test_a_source_retitle_leaves_the_mapping_approved_and_final`, `test_a_description_only_graph_save_leaves_the_mapping_approved`, `test_a_retitle_and_dialect_change_together_leave_the_mapping_approved`; negative control `test_negative_control_comparing_versions_a_target_retitle_lapses_the_mapping` |
| An approved export keeps the approved titles and notes a rename | `test_mapping_rename.py::test_an_approved_export_keeps_the_approved_titles_and_notes_a_retitle`; negative control `test_negative_control_reading_the_titles_live_names_the_new_title` |
| The only approver uses a recorded exception, and the export says so | `test_mapping_approval.py::test_the_only_approver_approves_under_a_recorded_exception_and_the_export_says_so` |
| Two approvals at once record exactly one | `test_mapping_approval.py::test_two_concurrent_approvals_record_exactly_one`; negative control `test_negative_control_without_the_lock_both_approvals_land` |
| A lapse names the column, what changed, the save that did it and its date (added 2026-12-28) | `test_mapping_approval.py::test_a_lapse_names_the_column_what_changed_and_the_save_that_did_it`, `test_a_change_to_the_mapping_itself_names_its_column_and_its_decision`, `test_every_part_of_a_schema_an_approval_covers_has_words_for_its_change` |
| The page is offered the exception only where the route grants it, and is told the same as the route decides (added 2026-12-28) | `test_screen_actions.py::test_the_exception_is_offered_only_where_the_route_grants_it`, `test_whoever_shaped_it_is_offered_nothing_while_someone_else_can`; negative control `test_negative_control_without_the_separation_check_the_author_settles_it` |

**Honest limits:**

* ~~**Approval is available through the API.** The mapping panel does not offer
  it yet.~~ **Struck 2026-12-28**, for releases after v1.14.2: the mapping panel
  and the mapping's own page offer it, or the recorded exception, where the
  server would accept it
  (`test_screen_actions.py::test_each_act_is_enforced_by_its_route_and_the_page_is_told_the_same`,
  and in a browser `e2e/tests/decisions-and-mapping.spec.ts`).
* **What lapsed an approval is named in detail only for approvals given after
  v1.14.2.** For an earlier one the page names the model that changed, not the
  column, and says why: that release kept a fingerprint of each model, not its
  content. Where the records do not hold the date, it says so
  (`test_mapping_approval.py::test_what_the_records_do_not_say_is_not_said`).
* **The limits of PL-032 apply:** people are compared by account, and a
  single-operator exception is possible where nobody else is eligible.
* **Rejecting a proposal does not count as shaping the document.**

**Verified:** 2026-12-26 · **Sprint:** 10a · **Version:** unreleased
**Expires:** if someone who shaped a mapping can approve it without a recorded
exception, or if a schema change leaves an approval standing.
**Usable in:** engagement proposal, mapping page, technical review, capability
statement, one-pager.

---

## PL-035 — A background worker runs one synthesis job after another, and a failed job says so

**Claim:** "Synthesis jobs run in a background worker, one after another in the
same process, each recorded in the egress ledger and each linked to the model
it stored. A job that fails is reported as failed, with a plain explanation and
a reference; the technical detail goes to the worker's log."

**Evidence** (CI run 51901662461 on `main` at `1eea5e9`; the consecutive-job
tests in the Backend Pytest (Postgres) job). Each test runs the worker's own
task, with only the AI provider replaced:

| Property | Test |
| :-- | :-- |
| Two consecutive jobs in one process both complete, each with its ledger rows and its stored model | `test_worker_jobs.py::test_two_consecutive_jobs_in_one_worker_both_complete_on_the_real_ledger`; negative control `test_negative_control_the_process_wide_pool_fails_the_second_job` |
| A failed job is recorded as failed by the queue too | `test_worker_jobs.py::test_a_failed_job_is_reported_to_celery_as_failed`; negative control `test_negative_control_returning_after_a_failure_reads_as_success` |
| It stores a plain account, and the detail goes to the log | `test_worker_jobs.py::test_a_failed_job_stores_a_plain_account_and_logs_the_detail`; negative control `test_negative_control_storing_the_exception_text_shows_developer_detail` |
| Each kind of failure has its own account, never the error's text | `test_worker_jobs.py::test_each_failure_gets_its_own_account_and_never_its_text` |
| From v1.14.1, a provider's refusal is read by its own HTTP status, and its account names what to check | `test_provider_refusals.py::test_a_refusal_is_one_request_and_says_what_to_check`; negative control `test_negative_control_without_the_status_a_refusal_is_misread` |

**Honest limits:**

* **Before v1.14.1, real provider refusals were misreported** (added
  2026-12-26). A 400, a 404 or a 413 was shown as an answer that did not fit the
  model's format, and a 403 as a provider limiting requests. The tests of that
  time used stand-ins for the error, not a provider's HTTP response. The "plain
  explanation" half of the claim holds for refusals from v1.14.1 only.
* **A 404 does not say which.** The model and the workspace share one account,
  which names both.
* **The provider is a stand-in.** The tests show what the worker, the ledger
  and the database do with an answer, not the quality of one.
* **Two jobs, one process.** No load or concurrency figure is claimed.

**Verified:** 2026-12-26 · **Sprint:** fix sprint after 10a · **Version:** unreleased
**Expires:** if a second job in one worker process fails for a reason the first
did not, or if a failed job is reported as succeeded.
**Usable in:** technical review, operations guide.

---

## PL-036 — Which AI provider a task may use is the operator's choice, and a missing setting is named

**Claim:** "A task uses the providers its route lists, in order, if their keys
are set. Beyond those it may fall through only to a provider in a region the
operator allows, `us` and `eu` by default. With that default, any single US or
EU key makes every AI task available, as long as its provider still offers the
model configured for it. No APAC provider ships, and one that an operator adds
serves only the tasks that list it, unless the operator also allows its region.
When nothing usable is configured, the task fails before any request
and names the variables to set. Start-up and `/health` name the model each task
asks for." (The model condition was added 2026-12-26. The APAC sentence was
reworded for v1.14.2: DeepSeek and Moonshot shipped up to v1.14.1.)

**Evidence** (CI run 51901662461 on `main` at `1eea5e9`; the tests run the
shipped `config/model_router.yaml` with every key cleared, then set exactly the
ones each case names):

| Property | Test |
| :-- | :-- |
| Each single US or EU key makes every task ready under the default allow-list | `test_provider_config.py::test_any_single_us_or_eu_key_makes_every_task_available` |
| From v1.14.2, no APAC provider ships, and no task lists a provider the router lacks | `test_provider_config.py::test_no_apac_provider_ships_and_every_listed_provider_exists` |
| The README's example of adding a provider works as written, and that provider serves only the tasks that list it | `test_provider_config.py::test_the_documented_provider_serves_only_the_tasks_that_list_it`, `test_the_documented_provider_is_asked_as_the_readme_says`; negative control `test_negative_control_listed_nowhere_the_documented_provider_serves_nothing` |
| An unlisted APAC provider is not contacted by default, and is once `apac` is allowed | `test_provider_config.py::test_an_unlisted_apac_provider_is_not_a_fallthrough_by_default`, `test_with_apac_allowed_the_task_falls_through_and_the_ledger_names_it`; negative control `test_negative_control_without_the_allow_list_check_it_falls_through` |
| Every cloud provider declares a region, and an added provider never widens a residency pin | `test_provider_config.py::test_every_cloud_provider_declares_a_region`, `test_an_added_provider_never_widens_a_residency_pin` |
| A standard Anthropic key works without a workspace id | `test_provider_config.py::test_a_standard_anthropic_key_synthesizes_with_no_workspace_id`; negative control `test_negative_control_a_required_workspace_header_refuses_a_standard_key` |
| With no provider, synthesis fails before any request and names what it supports | `test_provider_config.py::test_with_no_provider_configured_synthesis_names_what_it_supports` |
| Problems are named at start-up and on `/health`, by variable and never by value | `test_provider_config.py::test_startup_logs_each_problem`, `test_health_carries_the_problems_and_the_readiness`, `test_a_padded_key_is_named_and_its_value_is_never_quoted`; negative control `test_negative_control_quoting_a_value_is_caught` |
| From v1.14.1, start-up and `/health` name the model each task asks for | `test_provider_config.py::test_health_names_the_model_each_task_asks_for`, `test_startup_names_the_model_each_task_asks_for`, `test_startup_logs_each_problem` |
| Every default model has a dated check against its provider's own pages, and one no longer offered is named in the release notes | `test_release_checklist.py::test_every_default_model_was_checked_for_this_version`, `test_a_model_no_longer_offered_is_named_in_the_release_notes` |
| From v1.14.2, the request to OpenAI carries the two settings its default model requires, read where the request arrives | `test_openai_request_shape.py::test_the_shipped_openai_entry_sends_a_request_its_model_accepts`; negative controls `test_negative_control_without_either_setting_the_request_is_refused`, `test_negative_control_without_the_permission_the_setting_never_arrives` |

After v1.14.2 the page that drafts a model says "Configured, not tested" when synthesis has a
configured provider, and offers a test of it to a MEMBER or above
(`SynthesisReadiness.test.tsx`, in the Frontend Lint job; added 2026-12-29). The
test is one request, with nothing from the appliance in it, recorded in the
egress ledger, and a failure says what to check
(`test_workspace_actions.py::test_an_answer_is_one_request_reported_and_in_the_ledger`,
`test_a_failure_is_one_request_and_says_what_to_do`,
`test_a_request_the_ledger_cannot_record_is_not_sent`; negative control
`test_negative_control_sent_as_a_synthesis_is_it_is_several_requests`). Up to
v1.14.2 the page said "ready to synthesize" there.

After v1.14.2 a paradigm transform, a tutor turn and a synthesis made in the
request say what failed, in a synthesis job's words, with a reference that is also
in the log (`test_ai_failures.py::test_a_failure_is_answered_in_plain_words`,
`test_a_failed_transform_leaves_the_model_as_it_was`; negative controls
`test_negative_control_without_the_account_it_is_a_plain_server_error`,
`test_negative_control_an_answer_with_the_exceptions_text_fails_the_check`; added
2026-12-29).

**Honest limits:**

* **"Any US or EU key" holds under the default allow-list.** With a region
  removed, a key from it serves only the tasks that list its provider.
* **The model must still be offered** (added 2026-12-26). A provider can retire a
  model, and then every task that asks for it fails, with a working key. This
  happened: v1.14.0's Anthropic default was retired on 2026-11-30, so an
  Anthropic key alone ran no task on that release as shipped. v1.14.1 uses
  `claude-sonnet-5`. `docs/RELEASE_CHECKLIST.md` gives each default's status and
  the date it was checked.
* **OpenAI's default is `gpt-6-luna` from v1.14.2**, because `gpt-4o`, the default
  before it, shuts down on 2027-01-14. The stand-in server in the tests refuses
  what OpenAI refused on 2026-12-26; it cannot show what OpenAI requires later.
* **`gpt-6-luna` is OpenAI's small, low-cost model.** In three runs of one
  requirement it gave a sound structure each time, but left the currency out
  twice and never proposed a customer name or email. `claude-sonnet-5` included
  all three in each of its three runs. Of two earlier `gpt-6-luna` runs, one also
  left the currency out, and one proposed a customer name. State the currency and
  the personal fields you need in the requirement: with both stated, two of two
  runs put the currency on the fact table and flagged the name and the email as
  personal data. These runs were made by hand on 2026-12-26, with its reasoning
  turned off. They are not a benchmark, and no other task has been tried with it.
* **No model from DeepSeek or Moonshot has been tried.** The models named up to
  v1.14.1, `deepseek-chat` and `kimi-k2-0711-preview`, are no longer offered, so
  v1.14.2 removed both providers. The tests on an added provider replace the
  provider client: they show how it is routed and asked, not that it answers.
* **Ready means configured, not checked.** ~~Nothing calls a provider to test a
  key or a model before a task uses it.~~ **Narrowed 2026-12-29**, for releases
  after v1.14.2: nothing does so until a person chooses **Test provider**. The
  test asks only the provider that synthesis asks first, says what it answered at
  that moment, and does not show that it can write a model.
* **Two routes in the router, DDL generation and dictionary enrichment, are
  called by no feature today.** No claim is made for them.

**Verified:** 2026-12-26 · **Sprint:** fix sprint after 10a · **Version:** unreleased
**Expires:** if a task contacts a provider its route does not list outside the
allowed regions, if the shipped router's lists or regions change, if a key's
value appears in a report, or when a provider retires a default model.
**Usable in:** installation guide, security FAQ, regulated-buyer review. Never
shortened to a claim about any key: the US or EU condition stays with it.

---

## PL-037 — A synthesis job names the AI provider whose output it kept, and every other it contacted

**Claim:** "Each finished synthesis job records which AI provider's output became
the model, and lists every other provider it sent a request to, including one
that failed or whose repair was discarded. A failed job names no provider and
lists every one contacted. The egress ledger remains the full record."

**Evidence** (CI run 51901662461 on `main` at `1eea5e9`):

| Property | Test |
| :-- | :-- |
| The job names the provider that wrote the stored model and lists the others, in seven cases | `test_job_provider.py::test_the_job_names_the_provider_whose_output_was_kept_and_lists_the_others`; negative controls `test_negative_control_naming_the_last_provider_to_answer_fails_the_check`, `test_negative_control_naming_the_first_provider_tried_fails_the_check` |
| A job that fails after an answer names none and lists every one | `test_job_provider.py::test_a_job_that_fails_after_an_answer_names_no_provider_and_lists_every_one` |
| A job that has not run names nothing | `test_job_provider.py::test_a_job_that_has_not_run_names_nothing` |
| Earlier jobs are left as they were, with no provider guessed | `test_migration_0015_to_head_populated.py::test_0034_keeps_every_earlier_job_and_names_no_provider` |

**Honest limits:**

* **The job record is served by the API** (`GET /api/v1/jobs/{id}`). No screen
  shows it yet.
* **Only synthesis jobs carry it.** A paradigm transformation or a trainer
  session is recorded in the egress ledger alone.

**Verified:** 2026-12-26 · **Sprint:** fix sprint after 10a · **Version:** unreleased
**Expires:** if a job names a provider whose output it did not keep, or omits one
it contacted.
**Usable in:** security FAQ, regulated-buyer review, technical review.

---

## PL-038 — The linter and every SQL export read a model in one dialect, its own

**Claim:** "The linter and the exporters take a model's dialect from one rule: the
dialect it was imported from, or else its target dialect. A synthesized
PostgreSQL model that uses PostgreSQL's own types lints clean, exports, and the
exported file runs on a real PostgreSQL. A Snowflake type in it is translated.
A type name PostgreSQL or DuckDB does not have is a lint finding, and is
exported as `TEXT` with a named gap."

**Evidence** (CI run 51901662461 on `main` at `1eea5e9`; the tests on a real
PostgreSQL in the Backend Pytest (Postgres) job):

| Property | Test |
| :-- | :-- |
| A PostgreSQL model with `BIGSERIAL` raises no dialect finding, in the linter, the API, synthesis and transformation | `test_lint_dialect.py::test_a_postgresql_model_with_bigserial_raises_no_dialect_finding`, `test_saving_and_reading_a_postgresql_model_raise_no_dialect_finding`, `test_synthesis_and_transformation_lint_in_the_models_dialect`; negative controls `test_negative_control_the_snowflake_default_raises_it`, `test_negative_control_a_linter_that_ignores_the_dialect_raises_it` |
| The same model exports as DDL, dbt, zip and seeds | `test_export_dialect.py::test_a_synthesized_postgresql_model_lints_clean_and_exports_as_postgresql`; negative control `test_negative_control_reading_the_model_as_snowflake_refuses_the_export` |
| PostgreSQL runs the exported file and numbers its rows | `test_ddl_on_postgres.py::test_postgresql_accepts_a_synthesized_models_export_and_numbers_its_rows` |
| PostgreSQL runs the export of a model holding Snowflake's types | `test_ddl_on_postgres.py::test_postgresql_accepts_a_model_holding_snowflakes_types`; negative controls `test_negative_control_without_the_translation_the_types_are_lost`, `test_negative_control_with_neither_rule_postgresql_refuses_the_file` |
| An invented type name is a lint error in PostgreSQL and DuckDB models, and is exported as `TEXT` with a gap | `test_dialect_types.py::test_an_invented_type_name_is_a_lint_error`, `test_an_export_writes_an_unknown_type_as_text_and_names_it`; negative control `test_negative_control_accepting_unknown_names_finds_nothing` |
| Both type lists are the engines' own | `test_ddl_on_postgres.py::test_the_postgresql_types_are_the_ones_postgresql_has`, `test_dialect_types.py::test_the_duckdb_types_are_the_ones_duckdb_has` |
| A dialect chosen at export wins; one not named is the model's; an imported model keeps the dialect of its file | `test_export_dialect.py::test_a_dialect_chosen_at_export_overrides_the_models`, `test_an_export_that_names_no_dialect_is_written_in_the_models`, `test_an_imported_model_lints_and_exports_alike_after_its_dialect_is_changed` |

**Honest limits:**

* **A lint-clean model can still be refused by its database.** Outside
  PostgreSQL and DuckDB, a type word that belongs to another dialect, such as
  `VARIANT` in BigQuery, is not flagged. In every dialect, a function the
  database does not have is not flagged in a default or a CHECK.
* **Oracle and SQL Server type names are only warned about**: no engine in CI
  checks those lists.
* **Oracle, SQL Server and MySQL are not export targets.** A model in one of
  them is written as Snowflake unless another dialect is named.

**Verified:** 2026-12-26 · **Sprint:** fix sprint after 10a · **Version:** unreleased
**Expires:** if the linter and an exporter read one model in two dialects, if
PostgreSQL refuses either tested export, or if a type list stops matching its
engine.
**Usable in:** export UI, technical review. Not "every clean model runs": the
first limit bars it.

---

## PL-039 — A decision can be taken away as a file, with its whole history

**Claim** (2026-12-27, for releases after v1.14.2): "Any member of a workspace
can export one of its decisions, or all of them, as Markdown or JSON. The file
carries the question, every proposal, the evidence cited, who decided and who
signed off, and every event in order, with who said it, who entered it and when.
A sign-off under a single-operator exception is labelled as not an independent
sign-off. The same export, limited to open decisions with the blocking ones
first and then the oldest, is a workshop agenda."

**Evidence** (`test_decision_export.py`, over HTTP with real credentials, on
SQLite and on PostgreSQL in CI):

| Property | Test |
| :-- | :-- |
| The exported history is a fixed fixture's, byte for byte in JSON and event by event in Markdown, for every kind of event | `test_an_export_matches_the_fixture_s_history_byte_for_byte`, `test_the_fixture_covers_every_kind_of_event_and_every_field`; negative controls `test_negative_control_an_export_that_drops_or_reorders_an_event_fails`, `test_negative_control_events_in_stored_order_fail` |
| Each Markdown file is the expected one, whole | `test_the_markdown_file_is_the_expected_one` |
| The file carries the proposals, evidence, domain owner, decider and signer, the time and the running version | `test_an_export_carries_what_a_reader_needs`, `test_the_file_names_the_running_version_and_the_time` |
| An agenda lists only open decisions, blocking first, then oldest | `test_an_agenda_lists_only_open_decisions_blocking_first_then_oldest`; negative controls `test_negative_control_an_agenda_with_a_settled_decision_fails`, `test_negative_control_an_agenda_in_another_order_fails` |
| It calls the same blocking decisions open as a model's export label does | `test_the_agenda_and_the_export_label_agree_on_what_blocks` |
| Every act under a single-operator exception is labelled, and an ordinary sign-off is not | `test_every_act_under_an_exception_is_labelled`, `test_an_ordinary_sign_off_is_not_labelled_an_exception` |
| Every file states the three limits of separation of duties | `test_every_export_states_the_three_limits`; negative control `test_negative_control_an_export_missing_a_limit_fails` |
| Every role in the workspace may export, and nobody outside it | `test_every_member_may_export_and_nobody_else`, `test_a_member_who_is_removed_can_no_longer_export`, `test_a_key_exports_its_own_workspace_only`; negative control `test_negative_control_without_the_role_check_an_outsider_exports` |
| Text someone entered cannot add a heading or an event to a Markdown file | `test_entered_text_adds_no_line_to_a_markdown_file`; negative control `test_negative_control_unescaped_text_adds_an_event` |
| Every export, of a model, a contract, a semantic layer, a data dictionary, seeds, a mapping, decisions or an audit trail, and every drift report, in each of its formats, and every comparison of two saved models (since 2026-12-29), writes one audit event naming who; the event says what was taken and never what it holds (added 2026-12-28) | `test_export_audit.py::test_every_export_writes_one_event_naming_who`, `test_the_event_says_what_was_taken_and_not_what_it_holds`, `test_every_export_route_is_driven_here`; negative control `test_negative_control_an_export_that_skips_the_event_is_found` |
| Any of them that cannot be recorded is refused with a plain message, and no file is sent (added 2026-12-28) | `test_export_audit.py::test_an_export_that_cannot_be_recorded_is_refused_plainly`; negative control `test_negative_control_a_recorder_that_carries_on_delivers_unrecorded`. On screen, for a zip: `frontend/src/lib/downloadRefusal.test.ts` |
| Rolling back to the previous release keeps the export's event, and that release reads it (added 2026-12-28) | black-box `test_rollback.py::test_the_previous_release_runs_on_a_downgraded_database`; negative control `test_rollback_control.py::test_the_rollback_check_fails_on_a_downgrade_that_loses_history` |

**Honest limits:**

* ~~**Two things a person can keep are not recorded:** reading an import report,
  and comparing two saved models, whose answer holds migration DDL.~~ **Narrowed
  2026-12-29**, for releases after v1.14.2: a comparison is recorded before it is
  sent, in the workspace of each model, or refused
  (`test_export_audit.py::test_every_export_writes_one_event_naming_who`,
  `test_a_comparison_across_workspaces_is_recorded_in_each_without_naming_the_other`).
  Reading an import report is still not recorded.
* **An event says the file was released, not that it arrived.** It is written
  before the file is sent.
* ~~**Through the API only.** No screen exports a decision yet.~~ **Struck
  2026-12-28**, for releases after v1.14.2: the Decisions page exports all of
  them and the workshop agenda, and a decision's page exports that one
  (`frontend/src/app/decisions/page.test.tsx`, `frontend/src/app/decisions/[id]/page.test.tsx`,
  and in a browser `e2e/tests/decisions-and-mapping.spec.ts`).
* **The file is a copy, and it is not signed.** It shows what the appliance held
  at the time it states. Someone can edit it afterwards, so check it against the
  appliance when it matters.
* ~~**Exporting is not recorded in the audit trail**, as reading a decision is
  not.~~ Lifted 2026-12-28: each export writes one event (below). Reading a
  decision in the API is still not recorded.
* **It holds the email addresses** of the people who took part.
* **Markdown puts entered text on one line.** JSON carries it exactly.
* ~~**Two acts recorded at the same moment can hold one place in the history.**
  Both are listed, by time and then ID.~~ **Narrowed 2026-12-29:** this holds only
  for acts recorded by v1.14.2 or earlier. After it, each act takes its own place
  (`test_decision_lock.py::test_two_comments_at_once_take_two_places`).
* **Separation of duties keeps its three limits** (PL-032): people are compared
  by account, model sign-off is not subject to separation of duties, and a
  single-operator exception exists.

**Verified:** 2026-12-27 · **Sprint:** 11 · **Version:** unreleased
**Expires:** if an export omits, adds or reorders an event, if an exception is
exported without its label, if an agenda lists a settled decision, or if anyone
outside the workspace can export.
**Usable in:** engagement proposal, regulated-buyer review, workshop material.

---

## PL-040 — The evidence pack is produced by a script that anyone can rerun, and a demonstration that stops holding fails the build

**Claim** (2026-12-28, for releases after v1.14.2): "One script installs a fresh
ModelBox with AI off, runs a credit-union merger through it on two invented
schemas, and writes the artifacts that answer six questions a buyer asks. It
checks every artifact as it goes: if a demonstration no longer holds, the script
stops and names the step. The index gives each question its artifact, its Proof
Log entry and its limit. The same script runs in our build on every change."

**Evidence** (`evidence/run_evidence.sh`, run on a fresh appliance by the
Evidence Pack job; the artifacts are kept with each run):

| Property | Test |
| :-- | :-- |
| The seven steps hold, and each writes its artifacts | `test_evidence_pack.py::test_every_demonstration_holds_and_the_index_matches_its_artifacts`, and the Evidence Pack job on the appliance |
| One wrong answer stops the scenario at its step: an import, a sign-off, a history, a label, a silent column, a lapse, a drift, the ledger | negative control `test_evidence_pack.py::test_negative_control_a_wrong_answer_stops_the_scenario_at_its_step`, `test_negative_control_an_ai_control_left_on_or_an_unseen_ledger_row_stops_step_7`; on the appliance, the job's control, which leaves one AI control on and requires step 7 to fail |
| No question in the index lacks an artifact, a Proof Log entry or a limit, and no artifact is left out of it | `test_an_index_row_needs_an_artifact_an_entry_and_a_limit`, `test_a_missing_empty_or_unlisted_artifact_is_found` |
| Every schema says that it is invented | `test_every_schema_says_in_its_first_lines_that_it_is_invented` |
| No password, token or key is in an artifact | `run.py` searches every artifact for each one it used, and `test_a_secret_in_an_artifact_is_found` |
| It can run on published images, building nothing. An image must be named by its digest, a service that runs another one stops the run, and the pack names the images it ran on | `test_a_published_image_not_named_by_its_digest_is_refused`, `test_a_service_that_runs_another_image_than_the_one_asked_for_is_found`, and the Evidence Pack job, which publishes its images to a registry of its own, removes them, and runs the pack again by digest |

**Honest limits:**

* **The schemas are invented and small**, three tables each: "Example Legacy CU"
  and "Example Core CU", which are no real institutions. The pack shows how
  ModelBox behaves on them, not how it copes with a real core system.
* **It runs through the API,** not the screens. The screens for decisions and
  mapping approval are tested in a browser by the engagement journey (PL-031,
  PL-034).
* **The second person's account is written to the database**, because ModelBox
  has no page that creates one. Joining the workspace and everything after it go
  through the API.
* **`IMAGES.md` names what a run used.** A pack built from a checkout says so, and
  is not evidence about a release's published images.
* **"No AI request" is what the egress ledger says**, with the limits of PL-008.
  The machine is not cut off from the internet during the run; PL-010 has the
  test on a network with no way out.
* **Each limit of the entries behind it still applies**, and the index states one
  beside each question.

**Verified:** 2026-12-28 · **Sprint:** 11 · **Version:** unreleased
**Expires:** if the Evidence Pack job fails or stops running, or if a question
in the index loses its artifact.
**Usable in:** engagement proposal, regulated-buyer review, technical review,
always with the index's limits and the word "invented".

---

## PL-041 — An import keeps the schema and none of the file's rows

**Claim** (2026-12-29, for releases after v1.14.2): "ModelBox works on schema
metadata, not table rows. A schema export may hold rows as well as definitions.
An import keeps the definitions, lists the other statements by their kind, line
and table, and keeps no value of a row: not in the model, its report, the
database or the log. Reading a connected database's schema reads its catalogs
and no table. No export of the model, and no drift report, holds a value of a
row. Text that a person gives for a draft, a transform or the tutor is checked
before it goes to an AI provider, and refused if it holds SQL that carries rows.
The check does not recognise data in another form, such as CSV, JSON or a value in
a sentence."

**Evidence** (`backend/tests/test_import_keeps_no_rows.py`):

| Property | Test |
| :-- | :-- |
| No value of a row is in what an import returns, for files with rows in eight dialects | `test_no_value_of_a_row_is_in_what_an_import_returns` |
| Nor in any table of the database after the import is saved | `test_no_value_of_a_row_is_in_any_table_of_the_database` |
| A statement that cannot be read is reported, and logged, without its values | `test_a_statement_that_fails_is_reported_without_its_values`, `test_a_statement_that_fails_is_not_written_to_the_log` |
| The file still reconciles, and its other statements are still listed; `COPY` rows with no end line are a gap | `test_a_file_with_rows_still_reconciles_and_its_statements_are_still_listed`, `test_a_copy_with_no_end_line_is_a_gap_and_not_a_silent_loss` |
| Reading a database's schema reads its catalogs only | `test_reading_a_database_reads_its_catalog_and_no_table` |
| The checks find what they look for | negative controls `test_negative_control_quoting_every_statements_first_words_keeps_rows`, `test_negative_control_a_statement_that_reads_a_table_is_found` |

And in `backend/tests/test_rows_stay_out.py`, against the running code:

| Property | Test |
| :-- | :-- |
| Every statement each connector sends (PostgreSQL 6, Snowflake 5, BigQuery 3, MySQL 7), recorded by a driver double and parsed, reads a catalog | `test_every_statement_a_connector_sends_reads_the_catalog` |
| One route opens a client's database. The drift report is given a file | `test_only_the_connector_route_reads_a_clients_database` |
| No export of a model, no drift report and no comparison holds a value of a row, and a drift report's file leaves none in the database. A new export route fails the test until it is added | `test_no_export_or_report_holds_a_value_of_a_row` |
| A provider is asked from four places. A prompt about a model holds names, and not even a literal of a definition | `test_a_provider_is_asked_from_four_places`, `test_a_prompt_about_a_model_holds_its_names_and_no_literal` |
| Text from a person is checked at each of the four | `test_text_a_person_gives_is_checked_for_rows_wherever_a_provider_is_asked` |

And in `backend/tests/test_row_guard.py`, on the text a person gives. The routes
are a draft as a job, a draft made in the request, a transform and the tutor, and
the provider is a double that records what it is sent:

| Property | Test |
| :-- | :-- |
| On each route, text with a row statement gets `422`, a message with the kind and line of what was found, and is not sent: `INSERT`, `COPY`, `VALUES`, `UPDATE`, rows written as `SELECT`, a query that compares with a literal | `test_text_that_holds_rows_is_refused_and_not_sent` |
| A refusal is in the audit trail (`PROMPT_REFUSED`), and the refused text is in no table, message or log | `test_a_refusal_is_audited_and_its_text_is_kept_nowhere` |
| A job stored by an earlier release is checked before it is sent | `test_a_job_queued_by_an_earlier_release_is_checked_before_it_is_sent` |
| Definitions without rows, and plain sentences, are sent as given | `test_text_without_rows_is_sent_as_it_was_given`, `test_real_schema_files_and_the_shipped_requirements_pass` |
| The check is what stops them: without it the rows are sent on every route, and one that refused every literal would refuse ordinary definitions | `test_negative_control_without_the_check_the_rows_are_sent`, `test_negative_control_a_check_that_refuses_every_literal_refuses_a_definition` |

**Honest limits:**

* **A definition can hold literals, and they are kept, exported and, in text for a
  provider, sent**: a column's default, the values a `CHECK` allows, a comment
  (`test_what_a_definition_says_is_kept`). They are part of the schema, and the
  same for every row.
* **The check on text for a provider recognises SQL, by fixed patterns.** It does
  not recognise data in another form: comma-separated lines, JSON, a value in a
  sentence (`test_the_limit_data_that_is_not_sql_is_not_recognised`). Such text is
  sent as written.
* **A comment can hold anything, so it is not checked for data.** What someone wrote
  in one is sent as written (the same test). Only a row statement inside a comment,
  such as an `INSERT`, is found (`test_text_that_holds_rows_is_refused_and_not_sent`).
* **It reads what a person writes for the provider.** The names of a saved model's
  tables and columns, which a transform and the tutor send, are not checked; nor
  are a drafted model and the linter's findings, which a repair sends back.
* **It can refuse text that holds no client's data**, such as a function whose body
  has an `INSERT`. Import reads such a file.
* **Other text that people type is kept as written, and not checked**: a
  description, an answer to a decision, evidence. No provider is asked with it. A
  job stored by an earlier release keeps its text.
* **The connectors' statements are recorded from driver doubles**, not from live
  servers. A driver's own session set-up, such as a character set or a type
  lookup, is not in the record.
* **It covers imports made on a release after v1.14.2.** A report saved earlier
  is not rewritten. To replace one, import the file again and delete the earlier
  model.
* **The rows are read, in memory, to be passed over.** An export made without
  rows holds nothing to pass over, and is the better file to ask for.

**Verified:** 2026-12-29 · **Sprint:** 11 · **Version:** 1.15.0
**Expires:** if a value of a row in an imported file is found in the import's
report, in the database, in the log or in an export, if introspection reads a
table, or if a feature sends a person's text to a provider without the check.
**Usable in:** the home page, regulated-buyer review, security review.

---

## PL-042 — A forgotten password is replaced on the server, and the reset ends the account's sessions and is recorded

**Claim** (2026-12-30, for releases after v1.15.0): "Whoever controls the server can
replace a forgotten password, with one command in the backend container. No API
route or page can. The new password is read from standard input. The reset ends
every session the account has open, and the audit trail records the account and the
time, never the password or its hash. The account's API keys keep working until
they are revoked, which the same command does if asked."

**Evidence** (`backend/tests/test_password_reset.py`, which runs the real command
and signs in through the real route):

| Property | Test |
| :-- | :-- |
| The old password fails and the new one signs in | `test_the_old_password_fails_and_the_new_one_signs_in` |
| Every session open for the account ends, one issued by v1.15.0 included. Another account's does not | `test_every_open_session_ends_at_a_reset` |
| The account's API keys still work, and the command counts them | `test_api_keys_survive_a_reset_and_are_counted` |
| With `--revoke-api-keys` every key of the account is refused afterwards, and the command and the event say how many. Another account's still works | `test_a_reset_can_revoke_every_api_key_of_the_account`, `test_a_refused_reset_revokes_nothing` |
| No user, member, SCIM or sign-in route changes a password, asked by nobody, the owner, an API key and the SCIM token | `test_no_user_or_auth_route_can_set_a_password` |
| In the whole application, only the command sets the password of an account that exists | `test_only_the_command_sets_the_password_of_an_existing_account` |
| The password is in no log, output, table or audit event, and in no output of the test run itself | `test_the_password_is_in_no_log_output_or_table`, `test_the_password_is_in_no_output_of_the_test_run` |
| It is not an argument. A person at a terminal is asked twice | `test_the_password_is_never_an_argument`, `test_a_person_is_asked_twice_and_a_mismatch_changes_nothing` |
| It has 12 to 64 characters and at most 72 bytes, the same rule as sign-up and `create-owner`, and a refusal says which limit it breaks. A shorter one set earlier still signs in | `test_every_way_of_setting_a_password_has_one_rule`, `test_a_password_that_is_too_long_is_told_why`, `test_a_shorter_password_set_before_the_rule_still_signs_in` |
| Every character counts: with the last one of the longest password changed, sign-in fails, for characters of 1, 2, 3 and 4 bytes | `test_every_character_of_the_longest_password_counts` |
| An unknown email, or an account that a password would not open, changes nothing | `test_an_unknown_email_changes_nothing`, `test_an_account_a_password_would_not_open_is_refused` |
| One audit event, with the account and the time. If it cannot be written, the password is not changed | `test_a_reset_is_one_audit_event_with_the_account_and_the_time`, `test_a_reset_that_cannot_be_recorded_does_not_happen` |
| The checks find what they look for | negative controls `test_negative_control_a_reset_that_keeps_the_old_password_fails_the_check`, `test_negative_control_without_the_option_the_keys_are_not_revoked`, `test_negative_control_without_the_session_check_they_stay_open`, `test_negative_control_a_password_left_in_each_place_is_found`, `test_negative_control_a_test_run_that_prints_it_is_found`, `test_negative_control_a_route_that_sets_one_is_found`, `test_negative_control_each_way_of_setting_one_is_found` |

On the running appliance, `test_config_b.py::test_b11_an_operator_resets_a_password_and_it_appears_nowhere`
does the same with `docker compose exec`, and searches the containers' logs, a dump of
the database and the audit export. The migration goes up, down and up again in
`test_0037_adds_its_column_and_a_downgrade_drops_only_it`.

**Honest limits:**

* **Whoever controls the host can reset any account that has a password.** The host
  is the boundary: that person can already read the database and `.env`.
* **The audit event does not say who ran it.** The appliance cannot know who is at
  the host.
* **It revokes API keys only with `--revoke-api-keys`.** Use it if the account may be
  compromised.
* **The rule on length is for new passwords.** One set on an earlier release still signs
  in, and nothing asks for it to be changed. If it takes more than 72 bytes, the first 72
  are what is compared.
* **The development account that `MODELBOX_SEED_DEV_USER=true` creates keeps its
  published password, of 11 characters.** It signs in in development only
  (`backend/tests/test_dev_seed.py`).
* **A person cannot change their own password in the product.** The command is the
  only way.
* **An account from an identity provider is refused**, because its password is not
  here.
* **After a rollback to v1.15.0**, a session that a reset ended works again until its
  token expires, an hour after the sign-in: that release does not read the number a
  reset changes.

**Verified:** 2026-12-30 · **Version:** 1.15.1
**Expires:** if a route can set the password of an account that exists, if a session
outlives a reset, or if a password is found in a log, an output or the audit trail.
**Usable in:** security review, operator documentation.

---

## PL-043 — A backup restores the appliance, by the commands the operator guide prints

**Claim** (2026-12-31, for releases after v1.15.1): "The operator guide's backup and
restore commands are tested as printed. A restored appliance has every record the backup
held, people sign in and work on it, and a backup that is cut off is refused before
anything is removed."

**Evidence** (`tests/blackbox/test_printed_guide.py`, which reads
`docs/OPERATOR_GUIDE.md` and runs its own lines on a running appliance):

| Property | Test |
| :-- | :-- |
| The guide's commands for accounts, backing up and restoring run as printed | `test_the_operator_guide_works_as_printed` |
| After a change, a restore brings back every table: the same rows, by count and by digest | the same test |
| Two people sign in. One's new mapping is refused to its author, approved by the other, and exported | the same test |
| The application's database account has the privileges it had, and cannot change or delete a row of any of the six ledgers | the same test |
| A lost server, with no volume and no `.env`, is restored from the backup | the same test |
| When someone leaves, the guide's command ends their password, their open session and their API key, each of which worked before it, and a request for AI leaves no attempt in the egress ledger | the same test |
| A backup that is cut off, changed, made with another key or from a later release reaches no command that removes anything | `test_a_restore_is_refused_before_anything_is_removed` |
| Checking a backup changes nothing | `test_checking_a_backup_changes_nothing` |
| A backup that does not finish leaves no folder | `test_a_backup_that_does_not_finish_leaves_nothing` |
| A command that fails in the middle of a block is reported, and a block that cannot be accounted for is refused | `test_a_failure_in_the_middle_of_a_block_is_reported`, `test_a_block_the_runner_cannot_account_for_is_refused` |
| The checks find what they look for | negative control `test_negative_control_the_commands_v1_15_1_printed_do_not_work` |
| Requirement text that a person typed is read back from a backup's file, and is still in the database after its model is deleted | `test_the_operator_guide_works_as_printed` |

**Honest limits:**

* **Nothing schedules a backup or copies it off the server.** The operator does both.
* **The database in the test is small.** The time to back up and restore grows with the
  data, and is not measured.
* **Tested on Linux only**, with Docker and its Compose plugin.
* **A restore replaces the whole database.** One workspace or one model cannot be
  restored alone, and what was recorded since the backup is lost.
* **The lost-server restore was tested on the same machine after it was wiped, not on a
  second machine.**
* **The backup folder holds the appliance's secrets, unencrypted.** Only file permissions
  protect it. It also holds the requirement text that people typed, which can't be deleted
  on its own.
* **It does not hold model weights**, or synthesis jobs still waiting to run.

**Verified:** 2026-12-31 · **Version:** 1.15.2
**Expires:** if a command in the guide is not run by the test, if a restored table differs
from the one backed up, or if a refused restore changes anything.
**Usable in:** security review, operator documentation.

---

## PL-044 — An account is created on the server, with a role, and the audit trail records it

**Claim** (2027-01-01, for releases after v1.15.1): "Whoever controls the server can create
an account with a password and a role, with one command in the backend container. The
account and its audit event are written together, or neither is. The event records the role
and the name the operator gave, and says that the name was not checked. The password is
never recorded."

**Evidence** (`backend/tests/test_create_user.py`, which runs the real command and signs
in through the real route):

| Property | Test |
| :-- | :-- |
| The account signs in with the role it was given: VIEWER, MEMBER, APPROVER or ADMIN | `test_the_account_signs_in_with_the_role_it_was_given` |
| One audit event, with the account, the role, the workspace, the time and the stated name, marked as not checked | `test_it_is_one_audit_event_with_the_role_and_who_is_said_to_have_run_it` |
| The workspace's owner reads it | `test_the_workspaces_owner_reads_it` |
| No API route creates the event, so no API key can | `test_no_route_makes_the_event_so_no_api_key_can` |
| If it cannot be recorded, the account is not created | `test_an_account_that_cannot_be_recorded_is_not_made` |
| It refuses an OWNER, an unknown role, a blank name, a bad address, an email already in use and a password outside the rule, and changes nothing | `test_what_it_refuses_changes_nothing` |
| With more than one workspace it changes nothing until one is named | `test_with_two_workspaces_it_asks_which_and_takes_a_name_or_an_id` |
| The password is not an argument, is asked for twice at a terminal, and is in no log, output, table or audit event | `test_the_password_is_never_an_argument`, `test_a_person_is_asked_twice`, `test_the_password_is_in_no_log_output_or_table` |
| Sign-up is as it was | `test_self_registration_is_as_it_was` |
| The checks find what they look for | negative control `test_negative_control_a_password_left_in_each_place_is_found` |

On the running appliance, `test_config_b.py::test_b12_an_operator_creates_an_account_and_the_password_appears_nowhere`
does the same with `docker compose exec`. `test_the_operator_guide_works_as_printed` runs
the guide's own lines at a terminal, and the person they create then approves a mapping.

**Honest limits:**

* **The name of who ran it is what was typed.** The appliance cannot know who is at the
  server.
* **The operator chooses the first password, and the person cannot change it in the
  product.** An operator replaces it, with `reset-password` (PL-042).
* **Whoever controls the server can create any number of accounts**, and separation of
  duties compares people by account. Model sign-off is not subject to separation of
  duties, and a single-operator exception exists.

**Verified:** 2027-01-01 · **Version:** 1.15.2
**Expires:** if an account can be created by this command without its event, if an API
route can do it, or if the password is found in a log, an output or the audit trail.
**Usable in:** security review, operator documentation.

---

## PL-045 — The audit event of a member change names the API key that made it, if one did

**Claim** (2027-01-01, for releases after v1.15.1): "When a member is added, given another
role or removed, the audit event names the person whose sign-in or API key made the
change. If it was a key, the event also names the key."

**Evidence** (`backend/tests/test_members.py`, through the real routes with a real session
and a real key):

| Property | Test |
| :-- | :-- |
| A person makes an owner: the event names both people, the role before and after, and that a person was signed in | `test_making_an_owner_records_who_did_it_and_to_whom` |
| A key adds an owner, makes one and removes a member: each event names the key, by id and name, and the person it belongs to. A second key of the same person is not the one named | `test_a_member_change_made_by_an_api_key_records_which_key` |

**Honest limits:**

* **Events written by v1.15.1 and earlier do not say** whether a key was used, and are not
  changed.
* **A key acts for its owner.** The event does not say who held the key.

**Verified:** 2027-01-01 · **Version:** 1.15.2
**Expires:** if a member change made with a key has an event that does not name it.
**Usable in:** security review.

---

## PL-046 — An account is deactivated on the server, and nothing of it works after that

**Claim** (2027-01-01, for releases after v1.15.1): "Whoever controls the server can
deactivate an account with one command. The person can then not sign in, their open sessions
have ended, their API keys are revoked, and a request of theirs for AI reaches no provider.
One command reactivates the account, without the old sessions and keys. Each is in the
audit trail, or is not done. All of this holds for a person who signs in through an identity
provider. One more command lists the active accounts that share no workspace with another."

**Evidence** (`backend/tests/test_deactivate_user.py`, which runs the real commands and uses
the account through the real routes; the AI provider is a fake that records each call):

| Property | Test |
| :-- | :-- |
| The password, an open session and an API key each work before, and are refused after | `test_a_deactivated_account_has_no_way_in` |
| A draft asked for with the session or the key calls the provider before, and does not after | `test_a_deactivated_person_triggers_no_provider_call` |
| Reactivating brings back the password and the role, and neither the session nor the key | `test_reactivating_brings_back_the_password_and_neither_session_nor_key` |
| A change that cannot be recorded is not made | `test_a_change_that_cannot_be_recorded_is_not_made` |
| It says which workspaces are left with no active owner | `test_it_names_what_is_left_without_an_owner` |
| No API route writes either event | `test_no_route_makes_either_event` |
| SCIM ends and brings back the same | `test_scim_ends_and_brings_back_the_same` |
| For a person who signs in through an identity provider: the token they hold, a new one and an API key are refused, and none causes a provider call | `test_an_identity_providers_person_is_closed_out_by_the_command` |
| That person can come back | `test_an_identity_providers_person_can_come_back` |
| An account that was removed from its workspace is listed, with or without a workspace of its own, and no longer once it is deactivated | `test_an_account_removed_before_the_upgrade_is_found_and_closed` |
| Adding someone to a workspace made for one person does not take its owner off the list | `test_someone_else_in_a_personal_workspace_does_not_hide_its_owner` |
| A deactivated colleague does not count as sharing a workspace, nor an expired key as working | `test_what_the_list_counts` |
| Where sign-up is closed, a person in no workspace is given none, and is told whom to ask | `test_a_person_in_no_workspace_is_told_whom_to_ask` |
| After going back to v1.15.1 by the printed lines, two deactivated people stay out, one with a password and one of an identity provider: session, API key and provider token are refused, and so is the session that the password gives | `test_an_upgrade_and_the_way_back_work_as_printed` |

On the running appliance, `test_the_operator_guide_works_as_printed` runs the guide's own
lines, and checks the same ways in and the egress ledger. It also closes the account of a
person whose tokens an identity provider signs (RS256, with a key made for the test), and
finds and closes one that was removed from its workspace and has one of its own.

**Honest limits:**

* **A draft asked for before the account was deactivated may still run.** It is already in
  the queue, and the egress ledger records it.
* **The name of who ran it is what was typed.** The appliance cannot know who is at the
  server.
* **Removing a person from a workspace does not deactivate their account.** They can still
  sign in, and see no workspace they are not in.
* **The list does not say who should be gone.** It shows accounts that share no workspace,
  which someone not yet added also does. Someone who left and is still a member is not on it.
* **A sign-in through an identity provider is recorded the first time only**, so the list
  gives no last sign-in for those accounts.
* **v1.15.1 cannot deactivate or reactivate an account.** After going back to it, a deactivated
  account stays closed. Its sign-in accepts the password, records a sign-in, and gives a
  session that every request refuses. Someone who leaves while it runs can be locked there only
  if they have a password.
* **Reactivating brings back the roles the person had.** Someone has to check them.
* **An identity provider's own token that has not expired works again once the account is
  reactivated.** It is refused while the account is deactivated.

**Verified:** 2027-01-01 · **Version:** 1.15.2
**Expires:** if a deactivated account can sign in, use a key or reach a provider, or if
either command changes an account without its event.
**Usable in:** security review, operator documentation.

---

## PL-047 — The install kit installs, upgrades, goes back and is removed by the commands it prints

**Claim** (2027-01-01, for releases after v1.15.1): "The install kit needs no source code and
builds nothing. It runs the published images by digest. Its guide's commands for installing,
upgrading from v1.15.1, going back and removing are tested as printed. As installed, it has no
AI provider, each AI feature says so, and no call is attempted."

**Evidence** (`tests/blackbox/test_printed_guide.py`, which takes the kit from its archive to
its removal, and `backend/tests/test_install_kit.py`):

| Property | Test |
| :-- | :-- |
| From the archive to a running appliance. Each container runs the image that the kit names by digest. A changed archive, a changed file and a changed digest are each refused | `test_the_kit_installs_as_printed` |
| As installed, no provider is configured. The tutor, a draft and a drafting job each say so, and the egress ledger holds nothing | `test_the_default_setup_has_no_provider_and_calls_none` |
| Setting one provider's key configures that provider and no other | `test_only_a_provider_whose_key_is_set_is_configured` |
| An appliance of v1.15.1, with a signed-off decision and an approved mapping, is upgraded and then taken back. Each of those records is the same row, and a mapping made in between is kept | `test_an_upgrade_and_the_way_back_work_as_printed` |
| Removal leaves no container, volume, network, image or folder of ModelBox. The backup and the kit's archive remain, and another Compose project runs on | `test_removal_leaves_what_the_guide_says` |
| The kit's compose file is this repository's but for the differences it states | `test_the_compose_file_differs_from_the_appliances_only_as_stated` |
| No command in the guide is left unrun | `test_no_command_in_the_guide_was_left_unrun` |

**Negative controls:** without the line that the kit adds to the router file, the tutor does
attempt a call, in the same test. The commands v1.15.1 printed fail when they are run the same
way (`test_negative_control_the_commands_v1_15_1_printed_do_not_work`).

**Honest limits:**

* **The checksums find a changed file. They do not prove who made the kit.**
* **The server must reach a registry that holds the images:** the public ones, or one of your
  own (PL-051).
* **It has no local model server.**
* **Going back is tested to the release before, and no further.**
* **Tested on one Linux system**, Ubuntu 24.04, with Docker and its Compose plugin.

**Verified:** 2027-01-01 · **Version:** 1.15.2
**Expires:** if a container runs an image that the kit does not name, if the kit as installed
attempts a call to a provider, or if a command in the guide is not run by the test.
**Usable in:** security review, operator documentation.

---

## PL-048 — The install kit serves HTTPS with the operator's own certificate

**Claim** (2027-01-01, for releases after v1.15.1): "The install kit can serve HTTPS with your
own certificate. The plain port answers on the server itself only."

**Evidence** (`tests/blackbox/test_printed_guide.py`, `test_https_works_as_printed`, with a
certificate from a test authority, and a client in a container outside the appliance's network):

| Property | Test |
| :-- | :-- |
| The client signs in, imports a schema and exports it over HTTPS | `test_https_works_as_printed` |
| The client cannot connect to the plain port | the same test |
| A client that does not trust the authority is refused | the same test |
| A missing certificate, and a key of another certificate, are each named, and the service does not start | the same test |
| After the section is run again with a renewed certificate, that one is served | the same test |

**Honest limits:**

* **HTTPS is off until the operator turns it on.**
* **Nothing warns before the certificate expires**, and nothing renews it.
* **Between the HTTPS service and the page, inside the server, requests are plain HTTP.**
* **The TLS versions and ciphers are the defaults of Caddy 2.11.9.** They are not tested here.
* **The status of the certificate is not looked up or stapled.**

**Verified:** 2027-01-01 · **Version:** 1.15.2
**Expires:** if the plain port answers another computer, or if the service starts with a key
that does not belong to its certificate.
**Usable in:** security review, operator documentation.

---

## PL-049 — A diagnostics file holds a fixed list, and no value of a setting

**Claim** (2027-01-01, for releases after v1.15.1): "One command writes a diagnostics file that
you read before you send it. It names each setting and whether it has a value, never the
value. Logs are left out unless you ask, and then secrets, email addresses and session tokens
are removed."

**Evidence:** on a running appliance, `test_diagnostics_hold_no_secret` in
`tests/blackbox/test_printed_guide.py` plants secrets in `.env` and in the logs, and first shows
that both hold them. It then finds none of them in either file, nor any eight characters of one.

| Property | Test |
| :-- | :-- |
| Planted provider keys, generated secrets, a password, a session token, an API key and an email address: none is found, nor a piece of one, with and without logs | `test_diagnostics_hold_no_secret` |
| A setting that this release does not know is named as not listed, without its value | `test_it_says_whether_a_setting_has_a_value_and_never_the_value` |
| An error from Docker or the database is not copied | the same test |
| If secrets cannot be removed from the logs, no file is left | `test_no_file_is_left_when_secrets_cannot_be_removed` |
| What is removed from a line of a log, and what stays | `test_what_is_removed_from_a_line` |

**Negative control:** with the patterns taken out, an email address remains
(`test_negative_control_without_the_patterns_an_email_remains`).

**Honest limits:**

* **Logs can still hold names of tables and columns, and other text that people entered.** A
  password typed where a name belongs is not recognised.
* **A secret of fewer than four characters in `.env` is not looked for in the logs.**
* **The name of a setting is shown**, including one the operator added.

**Verified:** 2027-01-01 · **Version:** 1.15.2
**Expires:** if a planted secret, or eight characters of one, is found in the file.
**Usable in:** security review, operator documentation.

---

## PL-050 — What the appliance needs, whom it connects to, and how AI is turned on

**Claim** (2027-01-01, for releases after v1.15.1): "The operator guide states what the
server needs, and marks each figure as measured or estimated. It lists the hosts that the
images and each AI provider are reached at. Its commands for turning on AI set up the one
provider you choose and no other."

**Evidence:**

| Property | Test |
| :-- | :-- |
| Every command in the guide works with the containers limited to the stated processors and memory in total, without swap | every test of `tests/blackbox/test_printed_guide.py`, which reads the limit from the guide |
| The largest test schema is imported and exported, and the database backed up and restored, without the limit and within it. Nothing is stopped for want of memory | `test_it_works_within_what_the_guide_states` |
| A real download of each image asks no host that is not on the list | `test_registry_hosts.py::test_a_download_asks_only_the_hosts_that_the_guide_lists` |
| With a made-up key and no way out, each provider is asked for at the host listed, and at no other | `test_a_provider_is_asked_at_the_host_that_the_guide_lists` |
| The printed commands, applied to a running appliance, leave its gateway with the chosen provider and no other. The key is not shown | `test_ai_is_turned_on_as_printed` |

**Negative controls:** with a second key in `.env`, the same printed check names two providers
(`test_ai_is_turned_on_as_printed`). For each host that a download asked, a list without it is
refused, in the same test.

**Honest limits:**

* **One person at a time was measured**, on a virtual machine of our CI service.
* **No key was tried against a provider.** The key in the test is made up.
* **The list of download hosts can become incomplete without notice.** Docker Hub chooses the
  host at each download, and one that it uses is not in the list Docker publishes. The guide in
  v1.15.2's kit lacks that host: `docker-images-prod.s3.dualstack.us-east-1.amazonaws.com`.
* **A passing test shows that one download asked no other host**, not that none ever will.

**Verified:** 2027-01-02 · **Version:** after 1.15.2
**Expires:** if a container is stopped for want of memory within the limit, if a host that is
not listed is asked, or if the printed commands set up a provider that was not chosen.
**Usable in:** security review, operator documentation.

---

## PL-051 — The appliance installs from a registry of the operator's own, by the same digests

**Claim** (2027-01-02, for releases after v1.15.2): "You can copy the images to a registry of
your own and install from there. The guide's commands for it are tested as printed, and the
server runs the same digests that the kit names."

**Evidence** (`tests/blackbox/test_printed_guide.py`, with a registry in a container):

| Property | Test |
| :-- | :-- |
| The printed commands copy the five images, and each is then found there by the digest it had | `test_it_installs_from_a_registry_of_ones_own_as_printed` |
| The appliance is installed with none of the images on the machine. Every container runs an image named in that registry, and the registry was asked for each digest | the same test |

**Negative control:** before the copy, each of the five is refused by that registry, in the same
test.

**Honest limits:**

* **Tested with one registry**, the open-source `registry` 2.8.3, without a sign-in and over
  plain HTTP on the same machine. Products such as Harbor and Artifactory are not tested.
* **The copy needs a computer that reaches both** the public registries and yours.
* **Not for a place with no registry at all.** The kit does not hold the images.

**Verified:** 2027-01-02 · **Version:** after 1.15.2
**Expires:** if an image in the operator's registry has another digest than the kit names, or if a
container runs an image from elsewhere.
**Usable in:** security review, operator documentation.

---

## Claims explicitly NOT yet provable

Recorded so nobody reaches for them early. Each becomes an entry when its test
passes. Brought up to date 2026-12-26.

| Prospective claim | Blocked on |
| :-- | :-- |
| "LookML exports are verified" | No offline LookML parser exists, so LookML stays Preview. **PL-011** covers MetricFlow and Cube only |

### Listed here once, and since proven

Each is now claimed by its entry, in that entry's words and within its limits.

| Prospective claim, as listed | Now | Scope |
| :-- | :-- | :-- |
| "Semantic layer exports compile in dbt" | **PL-011** (2026-09-01) | MetricFlow and Cube only |
| "Data contracts are wire-stable" | **PL-012** (2026-09-01) | Protobuf tags across a column *insert*. Avro parses, but its compatibility rules are not asserted |
| "Our contracts are valid ODCS" | **PL-013** (2026-09-01) | Conformance and correctness are asserted separately |
| "Generated test data satisfies the generated contract" | **PL-014** (2026-09-01) | As the entry states |
| "We can *show you* everything that left your network" | **PL-009** (2026-08-29) | Requests to model providers, in the workspaces you belong to, plus a count of what cannot be attributed |
| "Governed contracts and semantic layers, not just schemas" | **PL-013** and **PL-011** | No entry of its own: each half is claimed by its entry |
