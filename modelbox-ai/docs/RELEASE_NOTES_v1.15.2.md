# ModelBox AI — v1.15.2 Release Notes

**Tag:** `v1.15.2`, on `main`, published by the gated release workflow  ·
**Supersedes:** v1.15.1  ·  **Upgrade:** two migrations, run by the appliance on
start. No configuration change. **One step for you: look for accounts to close**
(below).

**This release is about running ModelBox, not about modelling.** It adds an install
kit, an operator guide whose commands are tested as they are printed, and commands to
add and close accounts on the server. How a model is drafted, checked or mapped, and how
a request to an AI provider is routed, is as in v1.15.1: a check in CI compares the code.

---

## What you can do now

**Install without source code.** The install kit is one archive, attached to this
release. It names every image by its digest and builds nothing on your server. As
installed it has no AI provider and offers no local model (PL-047).

**Follow one guide.** `docs/OPERATOR_GUIDE.md` covers installing, HTTPS, accounts,
backing up, restoring, upgrading, going back and removing. An automated test reads the
page and runs its own lines on an appliance that was installed from the kit.

- **What the server needs**, with each figure marked as measured or estimated, and the
  hosts a firewall must allow (PL-050).
- **HTTPS with your own certificate** (PL-048).
- **Turning on AI** with one provider, and a command that shows which are set up (PL-050).
- **Backup and restore.** The commands that earlier releases printed did not work.
  Two scripts replace them, and a backup that is cut off or changed is refused before
  anything is removed (PL-043).
- **A diagnostics file** that names your settings and never holds their values (PL-049).

**Add an account on the server**, with a role, when you have no identity provider:
`create-user` (PL-044).

**Close an account when someone leaves**: `deactivate-user`. They cannot sign in, their
open sessions end and their API keys are revoked, also if they sign in through an identity
provider. `reactivate-user` opens it again, and `list-accounts-to-review` finds active
accounts that share no workspace with anyone (PL-046).

**Open the Trainer from the side navigation**, under **Learn**.

## What changed

- **A deactivated account's password no longer signs in.** Up to v1.15.1 the sign-in
  accepted it, and every request after it was refused.
- **Where sign-up is closed, nobody is given a workspace of their own.** Someone in no
  workspace is told to ask an owner or admin (PL-046).
- **The audit event of a member change names the API key that made it**, if one did
  (PL-045).

---

## Upgrading

1. **Take a backup.** If you back up with the commands that `docs/AVAILABILITY.md`
   printed up to v1.15.1, check that the files are not empty.
2. **Upgrade.** With the kit, follow "Upgrade to a new release" in
   `docs/OPERATOR_GUIDE.md`. From source, check out `v1.15.2` and start the appliance as
   before (`up --build -d`, README "Quick start").
3. **The migrate service upgrades the database on start**, then exits; the backend
   starts after it.

   | Migration | What it does |
   | :-- | :-- |
   | 0038 | Admits the audit action `USER_CREATED`. |
   | 0039 | Admits the audit actions `USER_DEACTIVATED` and `USER_REACTIVATED`. |

4. **Look for accounts to close.** Up to v1.15.1, removing someone from a workspace did
   not close their account. This lists the active accounts that share no workspace with
   anyone:

   ```bash
   docker compose --env-file .env -f docker/docker-compose.appliance.yml \
     exec modelbox-backend python -m app.cli list-accounts-to-review
   ```

   Deactivate everyone on it who should be gone:

   ```bash
   docker compose --env-file .env -f docker/docker-compose.appliance.yml \
     exec modelbox-backend python -m app.cli deactivate-user --email leaver@example.com \
     --deactivated-by "Your name"
   ```

   Someone who left and is still in a workspace with others is not on the list: look at
   the **Members** page too.

Sessions that are open when you upgrade stay open.

## Going back to v1.15.1

Follow "Go back to the release before" in `docs/OPERATOR_GUIDE.md`. Tested in CI on every
change, in two ways: by those printed lines, and by `tests/blackbox/test_rollback.py`. The
database returns to `0037_password_reset`, v1.15.1's published images start on it, and every
decision, mapping, job and audit event is kept.

**v1.15.1 has no command to deactivate an account, or to open one again.** Do both before
you go back. An account that is deactivated stays closed there: its password is accepted at
sign-in, and every request after that is refused.

---

## Known issues

- **The kit and the images are not signed.** The digests and `SHA256SUMS` find a changed
  file. They do not prove who made it: compare the digests with the ones in these notes.
- **Requirement text is stored unencrypted in the database**, so it is in every backup, and
  it can't be deleted on its own.
- **A backup holds `.env`, with any provider key, unencrypted.** Keep backups on encrypted
  storage with restricted access.
- **Ubuntu 24.04 on amd64 is what is tested.** Red Hat Enterprise Linux, Podman and ARM
  processors are not.
- **Who created, deactivated or reactivated an account is recorded as typed**, and not
  checked.
- **Installed from source with no AI provider, the Trainer's tutor gives the wrong
  reason.** The kit's configuration prevents it.
- **The default models were not run again for this release.** Each was looked up on its
  provider's pages on 2027-01-01.
- The limits in the v1.15.1 notes still apply. The full list is
  `docs/OUTSTANDING_ISSUES.md`.
