# Availability, backup and restore

*The appliance's honest availability position (register G12). Written
2026-09-02; restore last tested 2026-12-30. Every number here is either a measurement or a stated limitation —
there are no targets in this document that nothing has been tested against.*

**This is not a high-availability claim, and it is deliberately not written as
one.** ModelBox AI is a single-node Docker appliance. It has no clustering, no
automatic failover, and no replica. A reviewer who needs an HA answer should get
"no" from this page in the first paragraph rather than after three.

What a single-node deployment *can* offer is a bounded, tested recovery — and
that is a reviewable answer. Silence is not.

---

## The shape of the deployment

Six services, of which **two hold state that matters** and one holds state that
does not:

| Service | State | If it is lost |
| :-- | :-- | :-- |
| `postgres-db` | **All of it.** Users, workspaces, models, entities, columns, relationships, jobs, connections, API keys, trainer progress, the egress ledger, the audit trail | Everything. This is the backup target |
| `ollama-engine` (air-gap only) | Downloaded model weights | Re-pullable, but not over an air gap — treat as a restore input, not as data |
| `redis-cache` | Job queue and cache | Nothing durable. In-flight synthesis jobs are lost and must be re-run |
| `modelbox-backend`, `modelbox-worker`, `modelbox-ui` | None | Nothing |

So the recovery question is a single question: **can `postgres-db` be restored
from a dump into a new volume, at a revision the application will start
against.**

---

## The position

| | |
| :-- | :-- |
| **Architecture** | Single node. No HA, no failover, no replica |
| **RPO** — data you can lose | **Your backup interval.** The appliance takes no backups of its own; the operator schedules `pg_dump`. At the recommended nightly cadence, up to 24 hours |
| **RTO** — time to be running again | **Minutes, bounded by the restore and by your ability to obtain the images.** The verified restore below completes in well under a minute on a laptop against a small database; the honest constraint is image availability in an air-gapped estate, not the database |
| **Failure modes not covered** | Host loss with no off-host backup. Volume corruption with no backup. A hardware failure during a synthesis job loses that job |

**RPO is the operator's choice and we should say so plainly rather than quote a
number we do not control.** An appliance that claims a 24-hour RPO while taking
no backups is claiming something about a cron job somebody else has to write.

---

## What has actually been tested

`backend/scripts/verify_restore.py`, run on demand. It is a script rather than a
runbook because a restore that is expensive to re-test is a restore nobody
re-tests, and this one has to be re-run whenever a migration lands.

The loop:

1. Start PostgreSQL 16 — the same image the appliance ships.
2. Bring it to head with the **real** Alembic migrations.
3. Write a known row.
4. `pg_dump`.
5. **Destroy the container and its volume entirely.**
6. Start a new database, restore the dump, and verify.

**Step 5 is the whole point.** A restore tested by dropping a table proves the
dump contains that table. A restore tested by destroying the volume proves the
dump is sufficient on its own, which is the claim an operator actually needs.

**Step 6 checks two things, and the second is the one that matters.** The row is
the obvious assertion. The Alembic revision is the one that catches the real
failure: a database restored at the wrong revision accepts connections, serves
reads, and then fails the *next* deployment — so the damage surfaces days later
and looks like a release problem.

### Result, 2026-12-30, for v1.15.1

Schema head `0037_password_reset`, the migrations v1.15.1 ships.

```
1. starting a database
2. migrating to head
   at revision 0037_password_reset
3. writing a known row
4. pg_dump
   2431 lines, 89008 bytes
5. destroying the database AND its volume
6. restoring into a new database
   marker rows: 1 (want 1)
   revision:    0037_password_reset (want 0037_password_reset)
RESTORE VERIFIED
```

Docker 29.6.1, `postgres:16.15-alpine` at the digest the compose file pins,
Windows host. Exit code 0.

**What this run covers:** the database, its schema and its data. It does not
start the rest of the appliance on the restored database.

Earlier results, each `RESTORE VERIFIED`: 2026-12-26 at revision
`0034_synthesis_job_provider`, and 2026-09-02 at `0017_extend_roles`.

---

## Operator runbook

### Back up

```bash
docker compose -f docker/docker-compose.appliance.yml exec -T postgres-db \
  pg_dump -U modelbox -d modelbox_metadata > modelbox-$(date +%F).sql
```

Nightly is the recommended cadence. **Store it off the host** — a backup on the
volume you are protecting against is not a backup.

Three things the dump does *not* contain:

- **`.env`, and `ENCRYPTION_KEY` above all.** Connection secrets are encrypted
  with it. A database restored without the original key gives you every row and
  no usable warehouse connection. Back up `.env` with the dump.
- **Ollama model weights**, in air-gapped installs. They are re-pullable on a
  connected host and are not re-pullable on the host that most needs them.
- **The `modelbox_app` database role.** Roles belong to the Postgres cluster,
  not the database, so a dump restored into a fresh volume has none, and the
  dump's `GRANT ... TO modelbox_app` lines report errors during the restore.
  That is expected: the `modelbox-migrate` service recreates the role and its
  grants on the next start, before the backend connects.

### Restore

```bash
docker compose --env-file .env -f docker/docker-compose.appliance.yml down
docker volume rm modelbox_pgdata
docker compose --env-file .env -f docker/docker-compose.appliance.yml up -d postgres-db
docker compose --env-file .env -f docker/docker-compose.appliance.yml exec -T postgres-db \
  psql -U modelbox -d modelbox_metadata < modelbox-2026-09-02.sql
docker compose --env-file .env -f docker/docker-compose.appliance.yml up -d
```

Then verify the revision matches the release you are running:

```bash
docker compose -f docker/docker-compose.appliance.yml exec -T postgres-db \
  psql -U modelbox -d modelbox_metadata -tAc \
  "SELECT version_num FROM alembic_version"
```

### Recover an account

From v1.15.1. For someone who has forgotten their password, the appliance's owner
included:

```bash
docker compose --env-file .env -f docker/docker-compose.appliance.yml \
  exec modelbox-backend python -m app.cli reset-password --email you@example.com
```

It asks for the new password twice and does not show it. The password must have
12 to 64 characters, as at sign-up and in `create-owner`, and take at most 72 bytes:
an accented letter takes 2 or more, and an emoji 4 or more. For a script, add `-T`
after `exec` and pipe the password in: it is then read once, from standard input.
It is never an argument or an environment variable, because both can be read by
others and kept in a history.

**If the account may be compromised, use `--revoke-api-keys`**: add it to the end of the
command, and every API key of the account is revoked with the reset. Give the pipelines
that used them new keys. Without it the keys keep working.

**Who can run it: whoever controls the host.** That person can already read the
database and `.env`, so the command gives them nothing new. There is no page and
no API route for it, so nobody can do it over the network, whatever their role.

**What it changes:**

- The account's password. The old one stops working at once.
- Its open sessions. Every one ends, in every browser, and the person signs in again.
- Its API keys, only with `--revoke-api-keys`: every one, in every workspace. Without it
  they keep working, so a forgotten password does not stop a pipeline. The command says
  how many it revoked and how many still work.

**What it records:** one audit event, `PASSWORD_RESET`, with the account, the time, and
how many API keys were revoked and how many still work. It never holds the password or its hash. It names nobody as having done it,
because the appliance cannot know who is at the host: keep your own record of that.
The appliance owner reads it with sign-ins, at `GET /api/v1/audit/appliance-events`.
If the event cannot be written, the password is not changed.

**What it refuses, changing nothing:** an email with no account; an account that
signs in through your identity provider, which has no password here; and an account
that is deactivated.

On v1.15.0 and earlier there is no such command. Upgrade first: no account has to
sign in for that.

### Re-test after every migration

```bash
cd backend && .venv/Scripts/python -m scripts.verify_restore
```

A migration that breaks restorability is not a broken migration on the day it
lands — it is a broken *recovery*, discovered on the worst day.

---

## What this page does not claim

- **No HA.** No clustering, no failover, no replica. Planned maintenance is
  downtime.
- **No point-in-time recovery.** `pg_dump` is a snapshot; WAL archiving and PITR
  are not configured. RPO is the backup interval, not a moment.
- **No tested restore of a large database.** The verified run used a small one.
  Dump and restore time grow with data, and the RTO above is a laptop
  measurement, not a capacity plan.
- **No backup scheduling in the product.** The operator writes the cron job. We
  should not imply otherwise while shipping nothing that runs it.
