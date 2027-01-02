# ModelBox AI — Security FAQ

*For security reviewers, data-protection officers and platform teams assessing
the appliance. Last reviewed 2026-12-26 against v1.14.0, whose published images
passed the black-box suite the same day (Verify Release, run 51961168445).*

**Every capability statement below carries a `PL-` identifier** pointing at
[`marketing/PROOF_LOG.md`](marketing/PROOF_LOG.md), where the claim is written
out with the named tests that make it true, why it is stronger than it looks,
and its honest limits. A statement here without such an identifier is describing
architecture, not asserting a guarantee. That rule is not decoration: it is
register criterion **E2**, and `test_security_faq_cites_real_proof.py` fails if
this document cites an entry that does not exist.

Where the answer is "no" or "not yet", it says so. A reviewer who finds one
overstatement is right to discount everything else, so nothing here is stated
past its evidence.

---

## 1. What leaves the network?

**By design, the appliance sends out one kind of thing: a prompt to a
language-model provider.** It opens two other connections, each only if you set
it up: to a database you register, to read its schema, and to your identity
provider, to fetch the keys that verify its tokens. ModelBox is a data
*modelling* tool: it works on schemas, not on your rows. In releases after
v1.14.2, an import of a file that holds rows keeps none of their values
(PL-041). Literals inside a definition, such as a default, are part of the
schema and are kept. **The one way a row can reach a provider is text that a
person types or pastes**, which is checked for SQL that carries rows, and for
nothing else (below).

**The web interface loads everything it runs from the appliance (PL-010).** Our
CI records every request the browser makes while it works through the product, and
fails on one to any other host.

~~**Your browser makes one kind of request the appliance does not.** The viewer that shows
generated files loads its editor code from a public content network,
`cdn.jsdelivr.net`. It fetches code and sends no model content. In a
browser that cannot reach that address the viewer does not load; the files can
still be downloaded.~~ **Struck 2026-12-27:** true of v1.14.2 and earlier. In
later releases the editor is part of the frontend image.

**Configuration C proves the appliance needs no outbound connection to start or
run (PL-010).** Our CI installs it with every service except the web UI on a
Docker network that has no gateway, first proving the backend cannot open an
outbound connection, and then shows that it starts, serves its API through the
UI, refuses a request routed to a cloud provider, and records no outbound
attempt.

**On a network that allows outbound traffic, the way to guarantee nothing
leaves is air-gapped mode on a network without a route** (`AIRGAPPED=true`,
§3), for the appliance and for the browsers that use it. That configuration is
what makes the design a guarantee rather than a statement.

These features send a prompt today: synthesising a model from requirements,
transforming a model between paradigms, and the Trainer's Socratic tutor. The
router also holds routes for DDL generation and dictionary enrichment, which no
feature calls (PL-036). Everything else — DDL import, linting, diffing, drift
reports, mapping proposals, PII and time-column suggestions, DDL and dbt
generation, contract, dictionary and semantic-layer export, synthetic seed
data — is local computation and sends no prompt.

**What a prompt contains** depends on the feature. Synthesis sends your
requirements text, and may send a second request with the drafted model and the
linter's findings on it. A transform sends the names and kinds of the model's
tables, the names of their columns, and the options given with the request. The
tutor sends the conversation and the names of the tables on the canvas. An answer
that does not fit the schema is sent back to the provider that gave it, with what
was wrong. **None of these takes anything from a row in an imported file or a
database (PL-041):** they read the model, which holds definitions, and
reverse-engineering reads the database's catalogue, not table contents.

**Text a person types or pastes is checked before it is sent (PL-041).** From
v1.15.0, requirements text, a transform's options and the tutor's conversation are
refused with a `422` if they hold SQL that carries rows: an `INSERT`, `COPY` or
`UPDATE` statement, a `VALUES` list, rows written as `SELECT`, or a query that
compares a column with a literal. The message says what was found and on which
line; the audit trail records who, when, what kind and which line, never the text.
**What it does not cover:** data that is not SQL, such as comma-separated lines,
JSON or a value in a sentence; literals in a definition, such as a default, the
values a `CHECK` allows or a comment; and the names of a saved model's tables and
columns. Text that passes is sent as written.

> **Nothing reaches a provider without being recorded first (PL-008).** This is
> structural, not a matter of remembering to log: no module outside the gateway
> can import a provider SDK, exactly one function inside it reaches the client,
> and the ledger write precedes every statement in that function that does. All
> three are asserted by tests, so another path to a provider added later fails the
> build rather than escaping the record. **Each request that carries a prompt is
> its own attempt**, one after an invalid answer and one sent again after a
> temporary failure (a 429, a 5xx, a timeout or a lost connection) included. A
> provider's redirect is not followed. With an Ollama provider, a library also
> looks up the model's details by name; that lookup carries no prompt and is not
> in the ledger.
>
> ~~A request sent again after a temporary failure stays on its attempt's row, so
> **one row can cover up to four requests**, all with the same prompt to the same
> provider. The ledger is not a count of requests.~~ **Struck 2026-12-27:** true
> of v1.14.2 and earlier, and of the rows they wrote.

**The ledger stores a prompt's SHA-256 and its length, never its text**
(`test_the_ledger_does_not_store_the_prompt`). You can prove two requests
carried the same prompt; you cannot read either from the audit trail. **Nor
does it store what the model said:** a failed request is recorded by provider,
model, error class, HTTP status, the provider's error type or code, and
retry-after seconds, as validated fields, never as the model's output or free
text (PL-008).

**The database does keep requirement text.** What a person types to draft a model is
stored unencrypted with the drafting job, whether or not the draft succeeds, so it is
in every backup. **It can't be deleted on its own:** no page, API route or command
does that, and deleting the drafted model leaves it in place (PL-043).

---

## 2. Where does it go?

First to the provider the router puts first for that task, among those that are
configured. If the request fails there, the same prompt can go to the next
configured provider, as described below and in
[Known limitations](#8-known-limitations).
Routing is declared in `config/model_router.yaml`, which you can read and change
before first start.

Providers are grouped by **egress class** — `local`, `cloud_eu`, `cloud_apac`,
`cloud` — and each task declares which classes it may reach:

```yaml
egress_policy:
  local:      ["local"]
  cloud_eu:   ["local", "cloud_eu"]
  cloud_apac: ["local", "cloud_apac"]
  cloud:      ["local", "cloud_eu", "cloud_apac", "cloud"]
```

**As shipped, every task is set to `cloud`, so this setting excludes no provider
until you tighten a task.** What limits a task by default is which keys you set
and the regions you allow, below.

**The permitted set is declared, never inferred from an ordering.** This matters
more than it looks. Any ranking of those four names asserts either
`cloud_eu ≤ cloud_apac` or the reverse, and both are false as residency
controls: an EU-pinned task must not fail over to APAC, and an APAC-pinned task
must not fail over to the EU. A scalar comparison gets exactly one of the two
wrong, silently, in the permissive direction. So the policy is a map, the
residency check runs again inside the function that reaches the provider, and a
task with no pin is a configuration error at load rather than an implicit
allowance.

**A failover is a second attempt, at a second provider, and the ledger shows it
as one.** If a call to a US provider fails and the chain moves to an EU one,
that is two attempts that left your network and two rows.

**A key is not consent to send every task to that provider (PL-036).** A task uses the
providers its chain lists, in order, if their keys are set. After them it may
fall through to a provider it does not list only if that provider's region is
on `MODELBOX_FALLTHROUGH_REGIONS`, which you set, and which defaults to
`us,eu`. No APAC provider ships. One that you add serves only the tasks that
list it, unless you also add `apac`. A provider whose key is unset is never
contacted. The residency pin applies to the whole list as well, so neither a
key nor the allow-list widens a task's permitted classes. The egress ledger
records which provider each attempt went to. To keep a provider out of every
task, leave its key unset.

---

## 3. How do we stop it?

> **Two independent controls, both tested (PL-010).**
>
> **`AIRGAPPED=true`** — every task resolves to a local runtime, with cloud
> providers stripped at route resolution rather than declined later. The test
> suite runs this path with **every provider key present and populated**, then
> asserts none is sent; a test with the keys removed would prove nothing.
>
> **`MODELBOX_ALLOW_PROVIDER_CALLS=0`** — the gateway refuses before it
> constructs a client at all. A refusal issued after the SDK has opened a
> connection is not a refusal.

They are independent on purpose, so you can verify one without trusting the
other, and they are not the same switch renamed: one is a residency control, the
other a fail-closed library gate.

Air-gapped mode needs a local engine to be useful — the appliance ships one
(`ollama-engine`, compose profile `airgap`). With `AIRGAPPED=true` and no local
engine running, tasks resolve local-only and then fail. That is the correct
behaviour: it fails rather than quietly reaching for a cloud provider.

**You do not have to delete your API keys to turn egress off**, which is what
makes the control auditable — a system that only stops calling out because it
has no credentials has not demonstrated a control.

---

## 4. What is recorded, and who can see it?

> **An operator can see what left the network, and what we cannot account for
> (PL-009).** `/settings/egress` shows every recorded attempt: when, which
> provider, which egress class, whether it succeeded, its token count where the
> provider reported one, and which user and workspace caused it.

Each attempt produces an `ATTEMPT` row before anything is sent and a `SUCCESS`
or `FAILURE` row after. A lone `ATTEMPT` means "we tried and cannot say what
happened" — never "this did not happen". The table is append-only.

The view is **scoped by workspace membership**, like every other listing. Rows
that carry no workspace — written before attribution existed — are **counted and
reported as unshowable rather than omitted**, because "this is what left" and
"this is what left that we can attribute" are different answers and only one is
true.

Two consequences a reviewer should weigh:

- There is **no appliance-wide "see everything" role**. Someone who is not a
  member of every workspace cannot read the whole ledger from the UI. For a
  complete picture today, query `egress_audit` directly.
- Rows written before 2026-08-29 carry no actor, permanently. No backfill can
  invent who caused them.

Two other records are kept. The first is read through the API; up to v1.14.2 the
second is too, and after it the Decisions pages show and export it, as Markdown
or JSON (PL-031, PL-039):

- **A synthesis job names the provider whose output it kept**, and every other
  provider it contacted (PL-037).
- **A modelling decision is an append-only history** of who proposed, who
  decided and on what evidence (PL-031).

---

## 5. Authentication, secrets and multi-tenancy

- **One organisation per appliance.** Workspaces are teams within a single
  organisation; two organisations need two appliances. Two things are
  appliance-wide by design as a result: the SCIM token, and the sign-in events
  only the appliance owner reads.
- **The installed appliance refuses the credentials this repository publishes
  (PL-015).** It will not start until its four secrets are set, and names the
  one that is missing. It has no default account and no open registration; the
  first owner is created on the command line (`python -m app.cli
  create-owner`). A token signed with the development secret is refused. Each
  of these is checked against the running appliance, and each check has been
  seen to fail against a test-only profile that puts the weakness back.
- **One port is published: the web UI's (PL-015).** The API, the database, the
  cache and the local model runtime are unreachable from the host. The UI port
  is plain HTTP, so terminate TLS in front of it. The install kit, which comes with
  releases after v1.15.1, publishes that port on the server itself only, and can serve
  HTTPS with your own certificate (PL-048).
- **Authentication** is JWT. A token from your identity provider is checked for
  audience and issuer as well as signature, and is refused unless you have
  configured both (register D9). A token the appliance issues itself is checked
  against its own secret, and for audience and issuer if you set them. The UI
  signs people in with an email and password; it has no single sign-on button
  yet.
- **A forgotten password is replaced on the server, and nowhere else (PL-042).**
  From v1.15.1, whoever controls the host runs one command in the backend
  container. No API route or page can set the password of an account that exists.
  The command reads the new password from standard input, ends every session the
  account has open, and records the account and the time in the audit trail, never
  the password or its hash. The record names nobody as having run it. The account's
  API keys are separate credentials and keep working until they are revoked. **If the
  account may be compromised, use `--revoke-api-keys`**, which revokes every one of them
  with the reset. The procedure is in `docs/AVAILABILITY.md`, "Recover an account".
- **A new password has 12 to 64 characters (PL-042)**, from v1.15.1, at sign-up, in
  `create-owner` and in a reset. It takes at most 72 bytes, which is what bcrypt reads,
  so every character counts. One set under an earlier rule still signs in.
- **The development account's password works in development only.** It is published in
  the repository. The appliance runs in production mode, where the account is not
  created and that password does not sign in.
- **Roles are enforced by the API (PL-016).** Every route declares its minimum
  role (VIEWER, MEMBER, APPROVER, ADMIN or OWNER). An API key acts only in the
  workspace it was minted in, at no more than the role its creator gave it and
  still holds, and a key cannot mint another key.
- **Members and roles are managed in the product (PL-024).** A workspace OWNER or
  ADMIN adds existing users, changes their roles and removes them, through the
  API and the members page. No one grants a role above their own, a workspace
  always keeps an OWNER, and a removed member's API keys stop at once. The users
  themselves come from your identity provider, from SCIM, or from a command on the
  server.
- **Without an identity provider, accounts are created on the server (PL-044).** After
  v1.15.1, whoever controls the host runs one command, which gives a new account a
  password and a role. The audit trail records the account, its role, the time and the
  name the operator gave. That name is not checked, because the appliance cannot know
  who is at the host. The command does not make an OWNER.
- **When someone leaves, their account can be deactivated on the server with one command
  (PL-046)**, after v1.15.1, or through SCIM. They cannot sign in, their open sessions end and their API
  keys are revoked, also if they sign in through an identity provider. Removing them from
  a workspace ends their access to it, and does not deactivate the account. One command
  lists the active accounts that share no workspace with another.
- **Where sign-up is closed, nobody is given a workspace of their own (PL-046)**, after
  v1.15.1. Someone in no workspace is told to ask an owner or admin.
- **The audit event of a member change names the API key that made it, if one did
  (PL-045)**, beside the person the key belongs to, after v1.15.1. Earlier events do not
  say whether a key was used.
- **Sign-ins are audited (PL-017).** Sign-ins, failed sign-ins, SCIM changes and,
  from v1.15.1, password resets reach the appliance owner's JSONL export. A failed audit write is logged as an
  error, and `/health` reports the appliance as degraded.
- **Provider credentials** are supplied by environment file and are never
  written to the ledger, the database, or any exported artifact.
- **Connection strings** for reverse-engineering are encrypted at rest with
  `ENCRYPTION_KEY`. The compose file has no default for it, and the appliance
  refuses to start while it is unset or equal to the development value in this
  repository, because a default encryption key is not encryption.

---

## 6. What we do not claim

Stated plainly, because a security document that only lists strengths is not a
security document.

- **No prompt masking.** An earlier version of this product advertised it; the
  implementation was an identity function and has been deleted along with the
  claim (register D1). Use `AIRGAPPED` if metadata must not leave.
- **No host hardening claim.** The egress controls govern what the application
  does. An operator with shell access can make network calls the appliance did
  not, and nothing here is a sandbox.
- **What append-only means here, and where it stops.** Three statements, each
  exact:
  - *The application cannot rewrite the ledgers.* The backend and worker
    connect as `modelbox_app`, which may read and add rows in the ledgers and
    may not update, delete or truncate them, or switch triggers off. The ledgers
    are `audit_event`, `egress_audit`, `mapping_decisions`, `decision_events`,
    `decision_evidence` and `separation_exceptions`. This holds for anyone using
    the application's credentials.
  - *Changing a ledger needs the database owner, as a deliberate schema
    change.* A trigger refuses updates, deletes and truncation for every role,
    the owner included. Altering a ledger means dropping or replacing that
    trigger, which is a schema change the owner must make on purpose, and
    which the appliance only ships as a migration, recorded in its migration
    history.
  - *Root on the host is out of scope.* Someone with root on the host can read
    `.env`, act as the database superuser, or edit the data files directly,
    and none of the above stops them. Protecting the host is the operator's
    responsibility.
- **No transport-security claim beyond TLS to the provider.** These controls
  decide whether a request is made, not what an observer sees.
- **No formal certification.** No SOC 2, ISO 27001 or comparable audit has been
  performed. This document describes tested engineering controls, which is a
  different thing and should not be read as a substitute.
- **No claim about provider-side retention.** Where your prompt goes after it
  reaches a provider is governed by that provider's terms. The
  `enforce_zero_retention` setting in the router config records an intent and
  is read by no code in this appliance; it is **not** something this appliance
  can enforce or verify, and it must not be read as a guarantee about a third
  party.
- **Preview dialects are labelled, not certified.** Three SQL dialects and
  LookML are marked Preview in the export UI and excluded from the artifact
  fidelity burn-down.

---

## 7. How to verify any of this yourself

Every claim above is reproducible without taking our word for it:

```bash
# The egress controls, the ledger, and the choke point
cd backend
.venv/Scripts/python -m pytest tests/test_egress_choke_point.py \
  tests/test_airgap_routing.py tests/test_egress_residency_and_failover.py \
  tests/test_egress_attribution.py tests/test_egress_ledger_view.py -v

# One attempt per request, counted at a local server standing in for the provider
.venv/Scripts/python -m pytest tests/test_ledger_counts_requests.py -v

# The ledgers against a real PostgreSQL, by raw SQL rather than through the ORM
.venv/Scripts/python -m pytest tests/test_migration_0015_egress_audit.py \
  tests/test_ledger_roles_postgres.py -v
```

The Proof Log entry for each claim names its tests, its expiry condition, and
what it may not be used to say. If a test named there no longer exists, treat the
claim as withdrawn.

---

## 8. Known limitations

**Four settings in `config/model_router.yaml` have no effect.** No code reads them,
in v1.15.1 and earlier, so changing one changes nothing:

- `default_fallback_enabled` does not turn fallback on or off.
- `cost_optimization_mode` does not change routing, and `air_gapped` there does
  not turn on air-gapped mode. Air-gapped behaviour is read from the environment
  (`.env`), not from this file.
- `airgapped_mode_env` does not change which variable turns on air-gapped mode.
- `enforce_zero_retention` asks nothing of a provider. Its own terms decide what
  it keeps (section 6).

**To keep a prompt from going on to a second cloud provider, set only one
provider key.** Fallback tries only providers that are configured, and one that
names a key variable is configured only when that variable is set (PL-036).

**The limit of that workaround:** a provider that names no key variable always
counts as configured. As shipped, that is `local_ollama`, a local runtime that
counts as configured because it names no key variable. The trainer tries it after
the cloud provider, and any task whose chain lists it can use it. The same holds
for a provider you add without `api_key_env`.
