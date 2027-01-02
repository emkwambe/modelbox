# Operator guide

For the person who runs ModelBox AI on a server. It covers installing it from the install
kit, HTTPS, accounts, backing up and restoring, upgrading, and removing it. What the
appliance can and cannot promise about recovery is in `docs/AVAILABILITY.md`.

**The commands on this page are tested as they are printed.** An automated test reads
this file and runs each block below on a running appliance that was installed from the kit
(Proof Log PL-043 and PL-047). Where a line holds a value that is yours to change, the text
above it says so.

You need a Linux server with Docker and its Compose plugin, and a user who may run
`docker`. Run the commands of a section in one terminal.

## What the server needs

| | Minimum | How we know |
| :-- | :-- | :-- |
| Processor | 2, of type x86-64 (amd64) | Measured |
| Memory | 4 GB for ModelBox alone, so a server with 8 GB | The 4 GB are measured. The 8 GB are an estimate: they leave room for the system and Docker |
| Disk | 20 GB free, and room for your backups | Estimated. The images take 1.84 GB, measured |
| System | Ubuntu 24.04 | Measured |
| Docker | Docker Engine 28 with the Compose plugin 2.38 | Measured with 28.0.4 and 2.38.2. Older versions are not tested |
| Ports | 13000 on the server itself, and 443 if you turn on HTTPS | Measured |

**Measured** means that an automated test ran every command on this page with ModelBox's
containers limited to 2 processors and 4 GB in total, without swap. It ran on 1 January 2027,
on a virtual machine of our CI service with 4 processors. The test imported and exported our
largest test schema, 71 tables, backed up and restored. ModelBox used 0.54 GB when nobody was
working, and 0.63 GB at most. One person worked at a time. We have not measured many people at
once, or how the database grows.

**Not tested:** Red Hat Enterprise Linux and other systems, Podman, and ARM processors. The
ModelBox images are for amd64 only.

**With more processors, plan for more memory.** The background worker starts one process for
each processor of the server.

## Hosts to allow

If a firewall limits what the server can reach, allow these, each on port 443.

To download the images, when you install and when you upgrade:

| Host | What comes from it | Who names it |
| :-- | :-- | :-- |
| `ghcr.io` | The two ModelBox images | GitHub |
| `pkg-containers.githubusercontent.com` | The same | GitHub |
| `registry-1.docker.io` | The database, the cache and the HTTPS service | Docker |
| `auth.docker.io` | The same | Docker |
| `production.cloudfront.docker.com` | The same | Docker |
| `docker-images-prod.s3.dualstack.us-east-1.amazonaws.com` | The same | Recorded by our test. Docker's list does not have it |

**This list can become incomplete without notice.** Docker Hub chooses, at each download,
which host sends the files. If a download stops, its error names the host it could not reach.
To depend on none of these hosts, use "Install from your own registry".

To use AI, while it runs: only the provider whose key you set.

| Provider | Key | Host |
| :-- | :-- | :-- |
| Anthropic | `ANTHROPIC_API_KEY` | `api.anthropic.com` |
| OpenAI | `OPENAI_API_KEY` | `api.openai.com` |
| Google Gemini | `GEMINI_API_KEY` | `generativelanguage.googleapis.com` |
| Mistral | `MISTRAL_API_KEY` | `api.mistral.ai` |

ModelBox also connects to a database that you register, to read its schema, and to your
identity provider, if you set one up. Those hosts are yours.

**How we know.** The download hosts are those that [GitHub][github-hosts] and
[Docker][docker-hosts] publish for firewalls, as read on 2 January 2027, and one more that a
real download used. Docker's documentation has [an open report][docker-report] that its list
lacks that one. A test downloads each image and fails if a host is not in the table. The provider hosts
were recorded by asking each provider with a made-up key, where no request can leave. That
the last two connections are made was read in the code.

[github-hosts]: https://docs.github.com/en/actions/reference/runners/self-hosted-runners
[docker-hosts]: https://docs.docker.com/desktop/setup/allow-list/
[docker-report]: https://github.com/docker/docs/issues/26649

## Check and unpack the kit

The kit is one archive, `modelbox-` and the version, with a file beside it that ends in
`.sha256`. It holds no source code, and nothing is built on your server.

Change the three values to yours: the folder you put the two files in, the archive's name
without `.tar.gz`, and the folder to install into, which must exist.

<!-- set: KIT_FOLDER -->
```bash
KIT_FOLDER=/tmp/modelbox-kit
```

<!-- set: KIT -->
```bash
KIT=modelbox-1.15.2
```

<!-- set: INSTALL_TO -->
```bash
INSTALL_TO=/opt/modelbox
```

```bash
cd "$KIT_FOLDER" && sha256sum --check "$KIT.tar.gz.sha256" && tar -xzf "$KIT.tar.gz" -C "$INSTALL_TO"
```

```bash
cd "$INSTALL_TO/$KIT" && sha256sum --check --quiet SHA256SUMS && cat IMAGES
```

The last line prints the two ModelBox images, each named by its digest. Compare them with
the digests in the release notes. **If any line reports an error, stop:** the kit is not
complete, or was changed. These checks find a changed file. They do not prove who made the
kit.

## Install from your own registry

**Leave this section out if the server may reach the hosts above.** If it may reach only a
registry of your own, copy the images there first. Each keeps its digest, so the server
still runs exactly the images that the kit names.

Do this each time you unpack a kit, before you go on to "Install", "Upgrade to a new
release" or "Restore on a new server".

Begin in the folder you unpacked. Change the value to your registry and a path in it.

<!-- set: REGISTRY -->
```bash
REGISTRY=registry.example.com/modelbox
```

Copy the images. Run this on a computer that reaches both the hosts above and your registry.
It needs the unpacked kit, and Docker with its Buildx plugin. If your registry asks who you
are, run `docker login` with its name first.

```bash
for image in $(sed -nE 's/^ *image: *//p' docker/docker-compose.appliance.yml | sort -u); do
  name=${image##*/}
  docker buildx imagetools create --prefer-index=false \
    --tag "$REGISTRY/${name%%[:@]*}:sha256-${image##*:}" "$image"
done
```

**Go on only if no line reports an error.** It copies five images, for every type of
processor they are made for, so it takes longer and more space than an installation does.

Then, on the server, in the kit's folder there and with `REGISTRY` set to the same value,
name your registry in the compose file, and look at the result:

```bash
sed -i -E "s#^( *image: )(.*/)?#\1$REGISTRY/#" docker/docker-compose.appliance.yml
grep 'image:' docker/docker-compose.appliance.yml
```

Each line names your registry and ends with the digest it had. From now on, the kit's own
check, `sha256sum --check SHA256SUMS`, reports that this one file was changed. Docker still
refuses an image that does not match its digest, whichever registry sends it.

## Install

Begin in the folder you unpacked. These lines write `.env` with new secrets, download the
images and start the appliance:

```bash
sh scripts/init-env.sh
docker compose --env-file .env -f docker/docker-compose.appliance.yml pull
docker compose --env-file .env -f docker/docker-compose.appliance.yml up -d
```

Docker downloads each image by its digest, and refuses one that does not match. See that
each service is up:

```bash
docker compose --env-file .env -f docker/docker-compose.appliance.yml ps
```

The web page is at `http://127.0.0.1:13000`, on the server itself and nowhere else. To
change the port, set `UI_PORT` in `.env`. To open the page from other computers, turn on
HTTPS, below.

**No AI provider is set up.** Each AI feature says so, and tries none. Importing a schema,
checking it, mapping and exporting need no provider.

**Never set `LOCAL_OLLAMA_KEY`.** This setup offers no local model. The kit's
`config/model_router.yaml` names that variable so that, while it has no value, ModelBox
does not try a local model server.

## Create the first owner

Change the email to yours.

<!-- set: OWNER -->
```bash
OWNER=owner@example.com
```

```bash
docker compose --env-file .env -f docker/docker-compose.appliance.yml \
  exec modelbox-backend python -m app.cli create-owner --email "$OWNER"
```

It asks for a password twice and does not show it: 12 to 64 characters. It works once: when
the appliance has an owner, add other people as in "Add an account".

## Turn on HTTPS

The kit can serve HTTPS with a certificate from your own authority. You need the
certificate and its key as two PEM files, the key without a passphrase. If the authority
gave you intermediate certificates, they go in the certificate's file, after it.

Change the two paths to yours.

<!-- set: CERTIFICATE -->
```bash
CERTIFICATE=/etc/ssl/modelbox/certificate.pem
```

<!-- set: CERTIFICATE_KEY -->
```bash
CERTIFICATE_KEY=/etc/ssl/modelbox/key.pem
```

```bash
install -d -m 700 tls
install -m 600 "$CERTIFICATE" tls/certificate.pem
install -m 600 "$CERTIFICATE_KEY" tls/key.pem
```

Check them. This starts nothing that stays running:

```bash
docker compose --env-file .env -f docker/docker-compose.appliance.yml --profile tls \
  run --rm --no-deps modelbox-tls caddy validate --config /etc/caddy/Caddyfile
```

**Go on only if it ends with `Valid configuration`.** If not, its last line says what is
wrong: a file that is missing, or a key that does not belong to the certificate.

```bash
grep -q '^COMPOSE_PROFILES=.*tls' .env || printf '\nCOMPOSE_PROFILES=tls\n' >> .env
docker compose --env-file .env -f docker/docker-compose.appliance.yml up -d
docker compose --env-file .env -f docker/docker-compose.appliance.yml restart modelbox-tls
```

The appliance now answers on port 443, at the name in your certificate. To use another
port, set `HTTPS_PORT` in `.env`. No certificate is requested from anyone, and nobody is
asked about the status of yours.

**When you renew the certificate, run this section again.** Nothing here warns you before it
expires.

**To use a proxy of your own instead,** leave this section out and let the proxy, on the
same server, do the following:

- Serve HTTPS, and send every path, unchanged, to `http://127.0.0.1:13000`, or your
  `UI_PORT`.
- Pass on the `Authorization` and `X-API-Key` headers, and keep them out of its logs.
- Accept uploads of 10 MB, the largest file that can be imported, and a little more for
  the form around it.
- Wait at least 5 minutes for an answer: an AI request can take minutes.

## Apply a change to the settings

After you change `.env` or `config/model_router.yaml`:

```bash
docker compose --env-file .env -f docker/docker-compose.appliance.yml up -d
docker compose --env-file .env -f docker/docker-compose.appliance.yml restart modelbox-backend modelbox-worker
```

After the server itself restarts, the appliance starts with Docker.

## Open the appliance's folder

Every section below begins in the appliance's own folder: the one that holds `docker`,
`config` and `.env`. Each time you open a terminal, run these two lines first. Change the
path to yours.

<!-- set: MODELBOX_DIR -->
```bash
MODELBOX_DIR=/opt/modelbox/modelbox-1.15.2
```

```bash
cd "$MODELBOX_DIR"
```

## Turn on AI

As installed, no AI provider is set up. Before you set one up, read "What leaves the
network?" in `docs/SECURITY_FAQ.md`: it says what each AI feature sends. If a firewall limits
the server, allow the provider's host ("Hosts to allow", above).

**Set the key of one provider only.** If two are set, a request that fails at one can go to
the other. Leave `config/model_router.yaml` as it is: the kit's own line in it already keeps
ModelBox from trying a local model server.

Change the name to your provider's, from the table in "Hosts to allow".

<!-- set: PROVIDER_KEY -->
```bash
PROVIDER_KEY=ANTHROPIC_API_KEY
```

This asks for the key, does not show it, and writes it to `.env`:

```bash
read -rsp "Key for $PROVIDER_KEY: " VALUE && echo &&
  (umask 077 && grep -v "^$PROVIDER_KEY=" .env > .env.new &&
   printf '%s=%s\n' "$PROVIDER_KEY" "$VALUE" >> .env.new && mv .env.new .env)
unset VALUE
```

Then run "Apply a change to the settings", above.

To turn AI off, run both again and press Enter when it asks for the key.

### See which providers are set up

```bash
docker compose --env-file .env -f docker/docker-compose.appliance.yml \
  exec modelbox-backend python -c "from app.services.llm_gateway import LLMGateway
gateway = LLMGateway()
print('Set up:', ', '.join(n for n in gateway.providers if gateway.is_configured(n)) or 'none')"
```

It must name your provider and no other. This sends nothing, so it does not show that the key
works. To find that out, choose **Test provider** on the page that drafts a model: it sends
the provider one fixed sentence.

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

Someone who signs in through your identity provider can sign in that way again.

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

**Keep backups on encrypted storage with restricted access.** The folder holds `.env`, and
with it any provider key. It also holds, unencrypted, the requirement text that people typed
to draft models.

**Copy it to another machine.** A backup on the server it protects is lost with the
server.

**Nothing schedules this for you.** Run the same command every night from your own
scheduler, and have it tell you when the command exits with an error. What you can lose
is what was recorded since the last good backup.

**Not in the backup:** the certificate and key you gave it for HTTPS, model weights
downloaded for local inference, and synthesis jobs still waiting to run.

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

Use this when the server is lost. On the new server, follow "Check and unpack the kit" with
the kit of the release the backup was made on. Do not go on to "Install": the keys come from
the backup, so do not create a `.env`. Copy the backup there, and begin in the folder you
unpacked.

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

If HTTPS was on, run "Turn on HTTPS" again. Until then its service cannot start, and the
page answers on the server itself only.

## Upgrade to a new release

Read the release notes first. Nobody can use the appliance while it upgrades.

Follow "Check and unpack the kit" with the new kit. It makes a new folder beside the old
one. Do not go on to "Install". Begin in the new folder. If the images come from a registry of
your own, follow "Install from your own registry" there first.

Change the two paths to yours: the folder the appliance runs from now, and the folder you
keep backups in.

<!-- set: OLD_DIR -->
```bash
OLD_DIR=/opt/modelbox/modelbox-ai
```

<!-- set: BACKUPS -->
```bash
BACKUPS=/var/backups/modelbox
```

Bring your settings, and your certificate if you gave one:

```bash
install -m 600 "$OLD_DIR/.env" .env
sh scripts/init-env.sh --add-missing
if [ -d "$OLD_DIR/tls" ]; then cp -Rp "$OLD_DIR/tls" .; fi
```

**If you changed `config/model_router.yaml` in the old folder, make the same changes in the
new one now.** Keep the new file's line that names `LOCAL_OLLAMA_KEY`.

Back up, download the new images, and start the new release on the same database:

```bash
sh scripts/backup.sh "$BACKUPS"
```

**Go on only if it printed `Backup written to`.**

```bash
docker compose --env-file .env -f docker/docker-compose.appliance.yml pull
docker compose --env-file .env -f docker/docker-compose.appliance.yml up -d
```

Look at the appliance with `ps`, as in "Install", and sign in. Keep the old folder and its
images until you are sure of the new release: going back needs both.

**From v1.15.1 or earlier,** two things change:

- The page was open to other computers over plain HTTP. It now answers on the server itself
  only, until you turn on HTTPS.
- Look for accounts to close, as in the section of that name.

**If you run a local model in the appliance** (the `airgap` profile), do not upgrade with
the kit: it has no local model server.

## Go back to the release before

This takes the v1.15.2 database back to what v1.15.1 reads, and starts v1.15.1 from its own
folder. What people made since the upgrade stays. Back up first.

Begin in the new folder.

**v1.15.1 has no command to deactivate an account, or to open one again.** Do both here, before
you go back. List the accounts that are deactivated now:

```bash
docker compose --env-file .env -f docker/docker-compose.appliance.yml \
  exec modelbox-backend python -m app.cli list-accounts-to-review --deactivated
```

- **These stay closed on v1.15.1.** Their API keys are gone, and it refuses every request from
  them. Its sign-in does accept their password, and records a sign-in, but it refuses the
  session that gives.
- **If one of them should come back,** reactivate them now, as in "When someone comes back".
- **If someone who is not on the list should be gone,** deactivate them now, as in "When
  someone leaves".

Then go back. Change the path to the old folder.

<!-- set: OLD_DIR -->
```bash
OLD_DIR=/opt/modelbox/modelbox-ai
```

```bash
docker compose --env-file .env -f docker/docker-compose.appliance.yml stop modelbox-ui modelbox-backend modelbox-worker
docker compose --env-file .env -f docker/docker-compose.appliance.yml \
  run --rm --no-deps modelbox-migrate python -m alembic downgrade 0037_password_reset
```

**Go on only if that reported no error.**

```bash
docker compose --env-file .env -f docker/docker-compose.appliance.yml --profile tls down
cd "$OLD_DIR"
docker compose --env-file .env -f docker/docker-compose.appliance.yml up -d
```

If the old folder is not from a kit, HTTPS from the kit stops, and the page is open to other
computers over plain HTTP again.

### If someone leaves while v1.15.1 runs

For someone with a password, set one that nobody keeps. Begin in the old folder. Change the
email to theirs.

<!-- set: LEAVER -->
```bash
LEAVER=leaver@example.com
```

```bash
docker compose --env-file .env -f docker/docker-compose.appliance.yml \
  exec modelbox-backend python -m app.cli reset-password --email "$LEAVER" --revoke-api-keys
```

**Someone who signs in through your identity provider can only be closed at the provider.**
v1.15.1 has no command that revokes their API keys. Remove them from every workspace on the
Members page: their keys then reach nothing. If you use SCIM, your provider can deactivate
them there, and that revokes their keys.

After you upgrade again, deactivate each of them.

## Collect diagnostics

When you ask for help, this writes one text file about the appliance. Nothing is sent: read
the file, then decide whom to give it to. Change the path to yours. The file must not exist
yet.

<!-- set: REPORT -->
```bash
REPORT=/tmp/modelbox-report.txt
```

```bash
sh scripts/diagnostics.sh "$REPORT"
```

It holds the versions of the server's system, Docker and ModelBox, the images and the state
of each container, health, the database's migration and how many rows each table has, free
disk and memory, and the name of each setting in `.env`, with whether it has a value. It
never holds the value.

If you are asked for the logs too:

```bash
sh scripts/diagnostics.sh "$REPORT-with-logs" --with-logs
```

This adds the last 500 lines of each service's log. Every value in `.env` that is a secret,
email addresses, API keys and session tokens are removed. **Names of tables and columns, and
other text people entered, can remain.** Read it before you give it to anyone.

## Remove ModelBox

**This deletes every record, and nothing brings them back but a backup.** First make a
backup, as above, and export from the product what people need to read without ModelBox.

Run "Open the appliance's folder" first. This deletes the containers, the database and the
images. An image that something else on the server uses is kept.

```bash
docker compose --env-file .env -f docker/docker-compose.appliance.yml --profile tls \
  down --volumes --rmi all --remove-orphans
```

See what is left. Each of these should print nothing below its heading:

```bash
docker ps -a --filter label=com.docker.compose.project=modelbox-ai
docker volume ls --filter label=com.docker.compose.project=modelbox-ai
docker network ls --filter label=com.docker.compose.project=modelbox-ai
docker image ls --digests --format 'table {{.Repository}}\t{{.Digest}}' | grep -iE 'repository|modelbox'
```

If you upgraded, something of an earlier release can be listed. Remove it by its name, with
`docker rm`, `docker volume rm` or `docker image rm`.

**The next line deletes the appliance's folder, with `.env` and its keys.** The stored
connection secrets cannot be read without them, so be sure that a backup holds them or that
nobody needs them.

```bash
cd / && rm -r -- "${MODELBOX_DIR:?}"
```

**What remains is yours to delete:**

- your backups, and every copy of them on other machines. Each holds `.env` and the whole
  database;
- the kit's archive, the folder of an earlier release, and diagnostics reports;
- files people exported or downloaded;
- the original certificate and key, and the proxy, firewall and name settings you made;
- logs, if Docker sends them to another system.
