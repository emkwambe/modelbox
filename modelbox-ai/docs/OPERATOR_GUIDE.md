# Operator guide

For the person who runs ModelBox AI on a server. It covers adding accounts, closing them,
backing up and restoring. What the appliance can and cannot promise about recovery is in `docs/AVAILABILITY.md`;
installing it is in the README.

**The commands on this page are tested as they are printed.** An automated test reads
this file and runs each block below, in order, on a running appliance (Proof Log
PL-043). Where a line holds a value that is yours to change, the text above it says so.

## Before you start

You need a Linux server with Docker and its Compose plugin, a user who may run
`docker`, and the appliance already installed and started.

Run the commands in one terminal, from the appliance's own folder: the one that holds
`docker`, `config` and `.env`. Each time you open a terminal, begin here. Change the
path to yours.

<!-- set: MODELBOX_DIR -->
```bash
MODELBOX_DIR=/opt/modelbox/modelbox-ai
```

```bash
cd "$MODELBOX_DIR"
```

## Add an account

Everyone who uses the appliance needs an account of their own. When someone approves a
mapping, ModelBox compares their account with the accounts of those who wrote it, so two
people must never share one.

Where no identity provider creates accounts for you, create them here. Change the three
values to yours: the person's email, their role (`VIEWER`, `MEMBER`, `APPROVER` or
`ADMIN`), and your own name.

<!-- set: EMAIL -->
```bash
EMAIL=colleague@example.com
```

<!-- set: ROLE -->
```bash
ROLE=APPROVER
```

<!-- set: CREATED_BY -->
```bash
CREATED_BY="Your name"
```

```bash
docker compose --env-file .env -f docker/docker-compose.appliance.yml \
  exec modelbox-backend python -m app.cli create-user \
  --email "$EMAIL" --role "$ROLE" --created-by "$CREATED_BY"
```

It asks for a password twice and does not show it: 12 to 64 characters, and at most 72
bytes, as in every other place that sets one. Give it to the person privately. They cannot
change it in the product: you replace it here, with `reset-password`
(`docs/AVAILABILITY.md`, "Recover an account").

If the appliance has more than one workspace, the command changes nothing and lists them.
Run it again with `--workspace` and the name or id of one.

**It does not create an OWNER.** Create the account with another role; an owner can then
change it on the Members page.

**What it records:** one audit event, `USER_CREATED`, in the workspace's audit trail, with
the account, its role, the time and the name you gave. **The name is recorded as you typed
it and is not checked**, because the appliance cannot know who is at the server: keep your
own record of who can sign in there. The password is not recorded. If the event cannot be
written, the account is not created.

## When someone leaves

**Deactivate their account here.** Removing someone on the Members page ends their access to
that workspace, but leaves their account open.

Change the two values to yours: the person's email and your own name.

<!-- set: LEAVER -->
```bash
LEAVER=leaver@example.com
```

<!-- set: DEACTIVATED_BY -->
```bash
DEACTIVATED_BY="Your name"
```

```bash
docker compose --env-file .env -f docker/docker-compose.appliance.yml \
  exec modelbox-backend python -m app.cli deactivate-user \
  --email "$LEAVER" --deactivated-by "$DEACTIVATED_BY"
```

They can no longer sign in. Every session they had open ends, and every API key of theirs
is revoked. A draft they asked for just before may still finish. Their account, their
workspaces and roles, what they made and what is recorded about them stay.

**If they sign in through your identity provider, run the same command.** It refuses their
sign-ins here, also while the provider still accepts them, and revokes their API keys.
Disabling them at the provider does not revoke the keys they made here, and neither does
removing them from every workspace. If you use SCIM, your provider can do here what the
command does.

If a workspace is left with no active owner, or the person was the appliance's owner, the
command says so.

**What it records:** one audit event, `USER_DEACTIVATED`, with the account, the time, how many
API keys were revoked and the name you gave, which is not checked. The appliance's owner reads
it with sign-ins, at `GET /api/v1/audit/appliance-events`. If the event cannot be written,
nothing is changed.

## When someone comes back

Change the two values to yours.

<!-- set: RETURNING -->
```bash
RETURNING=leaver@example.com
```

<!-- set: REACTIVATED_BY -->
```bash
REACTIVATED_BY="Your name"
```

```bash
docker compose --env-file .env -f docker/docker-compose.appliance.yml \
  exec modelbox-backend python -m app.cli reactivate-user \
  --email "$RETURNING" --reactivated-by "$REACTIVATED_BY"
```

Their password works again, with the workspaces and roles they had: check those on the
Members page. Their old sessions and API keys do not come back. If the password may be known
to someone else, replace it with `reset-password` (`docs/AVAILABILITY.md`, "Recover an
account"). It records `USER_REACTIVATED` in the same way.

## Look for accounts to close

**Do this once after upgrading from v1.15.1 or earlier,** and whenever you check who has
access. Removing someone on the Members page leaves their account open, and this finds
those that were never closed.

```bash
docker compose --env-file .env -f docker/docker-compose.appliance.yml \
  exec modelbox-backend python -m app.cli list-accounts-to-review
```

It changes nothing. It lists each active account that shares no workspace with another
active account:

<!-- example: what it prints for one account -->
```text
Active accounts in no shared workspace: 1.

leaver@example.com
  Workspaces: leaver@example.com's Workspace (OWNER, other members: 0)
  Account made: 2026-11-03 08:15 UTC
  Last sign-in: 2026-12-18 16:40 UTC
  API keys that still work: 1, last used 2026-12-19 02:00 UTC
```

**Deactivate each one that should be gone,** as in "When someone leaves". Being listed does
not mean that an account should be closed: someone who has not been added to a workspace yet
is listed, and so is an owner who works alone.

- A workspace that sign-up, or someone's first request, made for one person counts as their
  own, also when others are in it.
- A key that still works is one that has not expired or been revoked.
- For someone who signs in through your identity provider, the last sign-in is not recorded
  here. Ask the provider.
- Someone who has left but is still in a shared workspace is not listed: look on the Members
  page.

## Back up

Choose the folder to keep backups in. Change the path to yours.

<!-- set: BACKUPS -->
```bash
BACKUPS=/var/backups/modelbox
```

```bash
sh scripts/backup.sh "$BACKUPS"
```

The appliance keeps running. The command makes one new folder, named for the time in
UTC, and prints its path. The folder holds:

- `database.sql`: every record in the database.
- `env`: your `.env`. Its `ENCRYPTION_KEY` is what reads the stored connection secrets,
  so a database without it is not enough.
- `model_router.yaml`: your router file.
- `SHA256SUMS`: what a restore checks the other three against.

If the backup cannot be completed, the command says so, exits with an error and leaves
no folder.

**The folder holds the appliance's secrets.** Only the user who ran the command can
read it. Protect every copy as you protect `.env`.

**Copy it to another machine.** A backup on the server it protects is lost with the
server.

**Nothing schedules this for you.** Run the same command every night from your own
scheduler, and have it tell you when the command exits with an error. What you can lose
is what was recorded since the last good backup.

**Not in the backup:** model weights downloaded for local inference, and synthesis jobs
still waiting to run.

## Restore

A restore replaces the whole database. **Every record made since the backup is lost**,
and nobody can use the appliance while it runs. If the appliance still works, make a new
backup first.

Name the backup to restore. Change the path to yours.

<!-- set: BACKUP -->
```bash
BACKUP=/var/backups/modelbox/modelbox-20270101T020000Z
```

Check it. This changes nothing:

```bash
sh scripts/restore.sh "$BACKUP"
```

It checks that the files are the ones that were backed up, that the copy of the database
is complete, that `.env` holds the encryption key it was made with, and that this release
can read its version. If any of these fails, it says which.

Then replace the database. The same checks are made again first, and if one fails nothing
is removed:

```bash
sh scripts/restore.sh "$BACKUP" --replace-database
```

It stops the appliance, deletes its database, loads the backup into a new one and starts
the appliance. It is finished when it prints `Restored from` and the folder. See that each
service is up:

```bash
docker compose --env-file .env -f docker/docker-compose.appliance.yml ps
```

People sign in with the passwords they had when the backup was made.

If it stops part of the way through, it says so, and the appliance is not ready for use.
The backup is unchanged: put right what it reports, and run the same command again.

Your router file is left as it is. If it differs from the backup's, the check says so.

## Restore on a new server

Use this when the server is lost. Install the same release on the new server as the one
the backup was made on, but do not create a `.env` and do not start it: the keys come from
the backup. Copy the backup there, and begin with "Before you start", above.

Name the backup. Change the path to yours.

<!-- set: BACKUP -->
```bash
BACKUP=/var/backups/modelbox/modelbox-20270101T020000Z
```

Put its keys and its router file in place, then restore:

```bash
install -m 600 "$BACKUP/env" .env
install -m 644 "$BACKUP/model_router.yaml" config/model_router.yaml
sh scripts/restore.sh "$BACKUP" --replace-database
```
