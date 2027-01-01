# Operator guide

For the person who runs ModelBox AI on a server. It covers backing up and restoring.
What the appliance can and cannot promise about recovery is in `docs/AVAILABILITY.md`;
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
