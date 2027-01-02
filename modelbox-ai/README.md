# ModelBox AI

An **LLM-agnostic** data modeling workspace. ModelBox AI drafts a data model from business requirements (PRDs, Jira stories, natural language) for a modeller to review and edit on a visual ERD canvas, then emits artifacts verified by the tools that consume them: DDL, dbt projects, data contracts, and semantic layers. DDL is certified for PostgreSQL, Snowflake, Redshift, and DuckDB; other dialects are Preview. In air-gapped mode, application prompts route only to local providers through a recorded gateway.

## Status

Not for deployment on a shared network before v1.11.0.

> Shipped as a single-node Docker appliance ("The Box").

---

## Architecture

| Layer | Stack |
| :---- | :---- |
| **Frontend** | Next.js 14 (App Router), React 18, TypeScript, `@xyflow/react`, Zustand, Monaco, Tailwind |
| **Backend** | Python 3.11+, FastAPI, Pydantic v2, SQLGlot, NetworkX, Instructor, LiteLLM |
| **Verified against** | `dbt parse`, `dbt build` (DuckDB, and PostgreSQL 16.15 for imported schemas), `protoc`, `fastavro`, `sqlfluff`, DuckDB execution — see `backend/tests/test_artifact_fidelity.py` and `backend/tests/test_dbt_on_postgres.py` |
| **Data** | PostgreSQL 16 (SQLAlchemy 2.0 async + asyncpg), Redis 7 |
| **LLM** | OpenAI · Anthropic · Gemini · Mistral (EU) · Ollama · vLLM — via the engine's in-process gateway (the LiteLLM library) |

```
Next.js UI  ──REST──►  FastAPI Engine  ──►  PostgreSQL 16 / Redis 7
                            │
                            └──►  in-process gateway ──►  Cloud APIs | Local (Ollama/vLLM)
```

There is no separate routing service. The gateway runs inside the engine and
the worker, and it is the only code that reaches a model provider.

## Project layout

```
modelbox-ai/
├── backend/          FastAPI engine (app/), Alembic migrations, requirements.txt
│   └── app/
│       ├── core/     config + async database
│       ├── models/   SQLAlchemy metadata-store ORM
│       ├── schemas/  Pydantic v2 API + LLM schemas
│       ├── services/ graph_engine, llm_gateway, synthesis_engine, paradigm_translator
│       └── api/v1/   routers + endpoints
├── frontend/         Next.js app (src/app, src/components, src/store, src/types)
├── config/           model_router.yaml (task→provider routing)
├── evidence/         A merger scenario on invented schemas, run on a fresh appliance (run_evidence.sh)
└── docker/           Dockerfiles + docker-compose.appliance.yml
```

## Install on a server

Releases after v1.15.1 come with an install kit: one archive, with no source code in it,
that runs the published images by digest. `docs/OPERATOR_GUIDE.md` installs it, turns on
HTTPS, upgrades it and removes it.

## Quick start (Docker appliance)

```bash
# 1. Generate .env with fresh secrets (from this directory; refuses to overwrite an existing .env)
pwsh scripts/init-env.ps1     # Windows (PowerShell 7)
sh scripts/init-env.sh        # Linux / macOS

# 2. Fill in provider API keys in .env, start, and create the first owner
docker compose --env-file .env -f docker/docker-compose.appliance.yml up --build -d
docker compose --env-file .env -f docker/docker-compose.appliance.yml exec modelbox-backend python -m app.cli create-owner --email you@example.com
```

**Step 2 is how anyone first signs in.** The appliance creates no account of
its own and runs with self-registration off, so `create-owner` makes the first
one: it prompts twice for the password (12 to 64 characters), never takes it
as an argument, and makes you OWNER of a new workspace. It refuses once any
owner exists; from then on `create-user` makes accounts
(`docs/OPERATOR_GUIDE.md`, "Add an account"). For scripted installs,
`--password-stdin` reads the password from standard input instead of the
prompt, without the byte-order mark some shells put in front of it. Set
`MODELBOX_ALLOW_REGISTRATION=true` in `.env` only if you want open
self-registration on this appliance.

**A forgotten password** is replaced on the host, with `reset-password` in the
same container: `docs/AVAILABILITY.md`, "Recover an account".

**Step 1 comes first.** The init script writes `.env` from `.env.example`
with a generated 64-character hex value for `JWT_SECRET`, `ENCRYPTION_KEY`,
`POSTGRES_PASSWORD` and `MODELBOX_APP_DB_PASSWORD`, and prints only their
names. It never overwrites an existing `.env`: a new `ENCRYPTION_KEY` would make
every stored connection secret unreadable, and a new `POSTGRES_PASSWORD` would
lock the appliance out of its own database. `scripts/backup.sh` keeps a copy of
`.env` in each backup (see `docs/OPERATOR_GUIDE.md`). When upgrading, `--add-missing` (`-AddMissing` in
PowerShell) adds only the secrets an existing `.env` lacks, and never changes
one already there.

**Two database accounts.** `POSTGRES_PASSWORD` belongs to the database owner,
used only by the one-shot `modelbox-migrate` service, which applies migrations
and then sets the password of `modelbox_app` from `MODELBOX_APP_DB_PASSWORD`.
The backend and worker connect as `modelbox_app`, which cannot change the
schema and can only add to the audit trail and egress ledger, never change
them. To rotate its password, change it in `.env` and start the appliance
again.

`.env` belongs here, beside this README, and **`--env-file .env` is not
optional.** Two different mechanisms read that file and only one of them finds
it on its own:

- **Provider credentials** reach the containers through `env_file:` entries in
  the compose file, whose paths resolve relative to the compose file itself. These
  work from any directory, with or without the flag.
- **Everything written as `${VAR}` in the compose file** — `JWT_SECRET`,
  `ENCRYPTION_KEY`, `POSTGRES_PASSWORD`, `UI_PORT`, `AIRGAPPED` — is substituted
  by Compose *before* any service is created, and that substitution reads
  Compose's project directory, which is `docker/`. Without the flag the three
  secrets have no value and Compose refuses to start, naming each one; `UI_PORT`
  and `AIRGAPPED` silently fall back to their defaults, so the UI binds port
  3000 rather than your `UI_PORT`.

**The appliance runs with `ENVIRONMENT=production`, and outside
`ENVIRONMENT=development` the backend refuses to start on a shipped secret.** If `JWT_SECRET`, `ENCRYPTION_KEY` or the database password is the
value in this repository, or `JWT_SECRET` is shorter than 32 bytes, startup
fails with an error that names each variable and never prints its value.

If synthesis fails with *"All providers exhausted"*, check that the file exists
and that the keys in it are current — a retired model identifier surfaces as a
404 and reads like a bad credential. If the UI fails to start with *"ports are
not available"*, the `--env-file` flag is missing and `UI_PORT` never applied.

- Web UI → http://localhost:3000 (or your `UI_PORT`)
- API → http://localhost:3000/api/v1, through the UI's own origin
- Health → http://localhost:3000/api/health (the backend's `/health`, for monitoring)

**The UI port is the only port the appliance publishes.** The UI forwards
`/api/*` to the backend over the compose network, so the backend, Postgres,
Redis and Ollama are not reachable from the host. For the interactive API docs
(`/docs`) on this machine, add the debug override, which publishes the backend
on `127.0.0.1:8000` only:

```bash
docker compose --env-file .env -f docker/docker-compose.appliance.yml -f docker/docker-compose.debug.yml up --build
```

Enable the optional local inference engine (offline / air-gapped):

```bash
docker compose --env-file .env -f docker/docker-compose.appliance.yml --profile airgap up --build
```

## Local development

**Backend**

```bash
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
alembic revision --autogenerate -m "initial schema"   # first run only
alembic upgrade head
uvicorn app.main:app --reload
```

The development account (`dev@modelbox.ai`, an OWNER of "Dev Workspace") is
created at startup only when `ENVIRONMENT=development` **and**
`MODELBOX_SEED_DEV_USER=true`. Its password is in this repository, so no other
environment creates it, whatever the flag says, and in no other environment does
that password sign in.

**Frontend**

```bash
cd frontend
npm ci
MODELBOX_BACKEND_URL=http://localhost:8000 npm run dev   # PowerShell: $env:MODELBOX_BACKEND_URL='http://localhost:8000'; npm run dev
```

The UI calls `/api/v1` on its own origin and the Next.js server forwards it.
`MODELBOX_BACKEND_URL` tells `next dev` where the backend is; the Docker image
forwards to `modelbox-backend:8000`.

## Key API endpoints

| Method | Path | Description |
| :----- | :--- | :---------- |
| `POST` | `/api/v1/model/synthesize` | Synthesize a data model from natural language / documents |
| `GET`  | `/api/v1/model/{model_id}` | Retrieve a persisted model |
| `POST` | `/api/v1/model/{model_id}/transform-paradigm` | Transform between 3NF / Kimball / Data Vault 2.0 / OBT |
| `GET`  | `/health` | Liveness / readiness probe |

## LLM providers & regional routing

`config/model_router.yaml` ships with **US** (OpenAI, Anthropic, Gemini),
**EU-sovereign** (Mistral) and **local/air-gapped** (Ollama, vLLM) providers. No
APAC provider ships. Another provider is configuration, not code: see
[Adding a provider](#adding-a-provider).

**One US or EU key is enough.** A task uses every provider its chain in the
router lists that has a key set, in that order. After them it may fall through
to a cloud provider it does not list, but only one in a region on
`MODELBOX_FALLTHROUGH_REGIONS`, an operator-set allow-list that defaults to
`us,eu`. Having a key configured is not consent to send every task there. So
any single US or EU provider key (Anthropic, OpenAI, Gemini, Mistral) makes
every AI task available, as long as the provider still offers the model set for
it as `default_model`. Providers retire models: `docs/RELEASE_CHECKLIST.md`
lists each default and when it was last checked. A local runtime (Ollama) is tried only where a task
lists it. With no usable provider a task fails before any request, naming the
providers it supports and the variable for each. The egress ledger records
which provider each attempt went to, including the one that answered.
`ANTHROPIC_WORKSPACE_ID` is needed only for an Anthropic identity-linked key; a
standard key works without it.

`GET /health` reports, under `providers`, which AI tasks can run, the model each
asks for, and any missing or invalid provider setting, named by variable and
never by value. The backend
logs the same at start-up.

> **Data-residency note:** as shipped, no task can reach an APAC provider. One
> that you add is used only by the tasks whose chains list it, unless you also
> add `apac` to `MODELBOX_FALLTHROUGH_REGIONS`. Each task's residency pin
> (`max_egress_class`) still applies on top. Sending schema metadata to any third-party cloud
> has residency/compliance implications — use `AIRGAPPED=true` with local
> open-weights.

### Adding a provider

Any OpenAI-compatible endpoint can be added. DeepSeek and Moonshot were defaults
up to v1.14.1 and are added back this way. **ModelBox has not been tried with a
model either of them offers today**, so try yours before you rely on it.

1. **In `config/model_router.yaml`**, add the provider under `providers:`, and its
   name to the `fallback` list of each task that may use it. This adds DeepSeek
   for synthesis only; everything not shown stays as it is:

   ```yaml
   providers:
     deepseek_cloud:
       label: "DeepSeek"
       region: "apac"
       type: "openai_compatible"
       base_url: "https://api.deepseek.com"
       api_key_env: "DEEPSEEK_API_KEY"
       default_model: "a-model-deepseek-offers"  # from the provider's own page
       max_output_tokens: 16000  # no more than the model's own maximum
       egress: "cloud_apac"

   task_routing:
     unstructured_doc_parsing:
       fallback: ["gemini_cloud", "openai_cloud", "deepseek_cloud", "airgapped_vllm"]
   ```

   For Moonshot, use a name such as `kimi_cloud`, `base_url:
   "https://api.moonshot.ai/v1"` and `api_key_env: "MOONSHOT_API_KEY"`; the
   region and egress class are the same. `base_url` must be the provider's own
   address: a redirect from it is not followed.
2. **Add the key to `.env`**, on a line of its own, under the name `api_key_env`
   gives: `DEEPSEEK_API_KEY=` and the key.
3. **Recreate the backend and the worker**, which read both files when they start:

   ```bash
   docker compose --env-file .env -f docker/docker-compose.appliance.yml up -d --force-recreate modelbox-backend modelbox-worker
   ```
4. **Check `GET /health`**: under `providers.tasks`, synthesis lists the provider,
   and `problems` names a setting that is wrong.

The model must accept a **forced tool call**, which is how ModelBox asks for a
structured answer, and return at least 8,000 tokens. Some models refuse a forced
call while their thinking is on; Moonshot documents this for its own. Two optional
settings in the provider's entry help with models that need them:
`reasoning_effort`, sent as written, and `output_limit_field:
"max_completion_tokens"`, for a model that refuses `max_tokens`. The shipped
OpenAI entry uses both. A provider that no task lists, in a region that is not on `MODELBOX_FALLTHROUGH_REGIONS`, is
never used.

## Known limitations

**Four settings in `config/model_router.yaml` have no effect**, in v1.15.2 and
earlier. No code reads them:

- `default_fallback_enabled` does not turn fallback on or off.
- `cost_optimization_mode` does not change routing, and `air_gapped` there does
  not turn on air-gapped mode. Air-gapped behaviour is read from the environment
  (`.env`), not from this file.
- `airgapped_mode_env` does not change which variable turns on air-gapped mode.
- `enforce_zero_retention` asks nothing of a provider. Its own terms decide what
  it keeps.

**To keep a prompt from going on to a second cloud provider, set only one
provider key.** Fallback tries only providers that are configured. The limit of
this: a provider that names no key variable always counts as configured. As
shipped that is `local_ollama`, a local runtime that counts as configured because
it names no key variable. The trainer tries it after the cloud provider. More in the
[Security FAQ](docs/SECURITY_FAQ.md#8-known-limitations).

## SQL dialects

**Certified** — verified on every push by two independent dialect grammars, and
for DuckDB by executing the emitted DDL against the engine itself:
`postgres`, `snowflake`, `redshift`, `duckdb`.

**Preview — not deployment-verified:** `bigquery`, `databricks`, `clickhouse`.
These transpile and re-parse, but the emitted DDL is not accepted by those
engines as written: BigQuery requires `NOT ENFORCED` on key constraints,
Databricks requires `NOT NULL` on primary keys, ClickHouse requires an `ENGINE`
clause and forbids `Nullable` in a key. LookML is Preview for a different
reason — no offline parser exists, so we cannot verify it at all.

The distinction is shown **in the export picker, before you generate**, not in
a note afterwards: certified and preview dialects are grouped separately and
choosing a preview dialect raises a standing warning. Promotion out of Preview
is gated on the fidelity harness proving deployability, not on a decision.

## Governance & air-gap

Prompt masking (`MASK_METADATA_IN_PROMPTS`) was **retired in v1.6.0**. It was
documented but never implemented, and is not being built: obfuscating column
names while the same request carries the source requirements document verbatim
leaks the same semantics. Setting the flag now fails startup. Use air-gapped
mode, which is a real control.

Set `AIRGAPPED=true` for air-gapped mode. In air-gapped mode, application
prompts route only to local providers through a recorded gateway: the LLM gateway
strips every cloud provider from each task's routing chain and pins execution to
local runtimes (Ollama / vLLM). Routing is keyed off the explicit `egress:`
classification in `config/model_router.yaml` (any non-`local` egress — including
`cloud_apac` — is stripped in air-gapped mode), so the policy is deterministic.

The backend image sets `LITELLM_LOCAL_MODEL_COST_MAP=True`, so the LiteLLM
library uses its bundled model cost map instead of fetching one from GitHub
when it loads.

## Releases (container images)

Tagging a commit with a semver tag publishes versioned images to GHCR via the
`Release Images` workflow (`.github/workflows/release.yml`). Cut tags from a
green `main`.

CI (`.github/workflows/ci.yml`) runs on every branch and pull request, and every
required check must pass before merging to `main`: backend tests, lint and type
checks, the artifact fidelity harness, strict TypeScript, a production build,
migration and version gates, a leak guard, the black-box acceptance suite
against the running appliance, and an engagement journey in a real browser.

```bash
git tag v1.2.0
git push origin v1.2.0
```

Produces (per tag): `ghcr.io/emkwambe/modelbox-backend:{1.2.0,1.2,latest}` and
`ghcr.io/emkwambe/modelbox-frontend:{1.2.0,1.2,latest}`.

## Development

ModelBox was developed with Claude Code.

## License

Proprietary — ModelBox AI. All rights reserved.
