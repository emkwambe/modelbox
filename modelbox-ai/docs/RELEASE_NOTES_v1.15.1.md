# ModelBox AI — v1.15.1 Release Notes

**Tag:** `v1.15.1`, on `main`, published by the gated release workflow  ·
**Supersedes:** v1.15.0  ·  **Upgrade:** one migration, run by the appliance on
start. No configuration change.

**This release adds a way back in for someone who has forgotten their password.**
Up to v1.15.0 there was none, for the appliance's owner included.

---

## What you can do now

**Replace a forgotten password, on the server.** Whoever controls the host runs one
command in the backend container:

```bash
docker compose --env-file .env -f docker/docker-compose.appliance.yml \
  exec modelbox-backend python -m app.cli reset-password --email you@example.com
```

It asks for the new password twice and does not show it. The old password stops
working, every session the account has open ends, and the audit trail records the
account and the time (`PASSWORD_RESET`), never the password or its hash. No API
route or page can do this (PL-042). The procedure is in `docs/AVAILABILITY.md`,
"Recover an account".

**The account's API keys keep working.** They are separate credentials, and a
forgotten password should not stop a pipeline. The command says how many still work.
If somebody else may have had the password, revoke them too, on the **API keys**
page.

**Create account says why it cannot make one.** On an appliance whose sign-up is
closed, as installed, it now shows the server's own message: "Self-registration is
disabled on this appliance. Ask an owner for access." It said "Registration failed.
Check your details and try again."

**A new password has 12 to 128 characters, however it is set**: at sign-up, in
`create-owner` and in `reset-password`. Sign-up took 6 before, and `create-owner` had
no upper limit. **Existing passwords keep working**, shorter ones included: the rule
applies only when a new one is set. **Create account** says the minimum under the field.

---

## Upgrading

1. **Take a backup.**
2. **Check out `v1.15.1` and start the appliance as before** (`up --build -d`,
   README "Quick start"), or run the published v1.15.1 images (README "Releases").
   Nobody needs to sign in to upgrade, so an appliance whose owner is locked out can
   be upgraded and the password reset after it.
3. **The migrate service upgrades the database on start**, then exits; the backend
   starts after it.

   | Migration | What it does |
   | :-- | :-- |
   | 0037 | Adds `users.session_version`, 0 for every account, which a session must match. Admits the audit action `PASSWORD_RESET`. |

Sessions that are open when you upgrade stay open. If you call
`POST /api/v1/auth/register` or `create-owner` from a script, check that the password it
gives has 12 to 128 characters.

## Rolling back to v1.15.0

Tested in CI on every change (`tests/blackbox/test_rollback.py`): the database is
taken to v1.15.0's migration head, `0036_prompt_refused_action`, and v1.15.0's
published images start on it, report healthy, read a decision, a model, an approved
mapping, a synthesis job and the reset's audit event, and accept the password that
was set.

With the application stopped, run this release's downgrade, then check out the
`v1.15.0` tag, keeping the same `.env`, and start the appliance:

```bash
docker compose --env-file .env -f docker/docker-compose.appliance.yml \
  stop modelbox-ui modelbox-backend modelbox-worker
docker compose --env-file .env -f docker/docker-compose.appliance.yml \
  run --rm --no-deps modelbox-migrate python -m alembic downgrade 0036_prompt_refused_action
```

The downgrade drops the new column and nothing else. v1.15.0 has no reset, and does
not read the number that a reset changes: a session that a reset ended works again
there until its token expires, an hour after the sign-in.

---

## Known issues

- **The audit event does not say who ran the reset.** The appliance cannot know who
  is at the host. Keep your own record.
- **A person cannot change their own password in the product.** The command is the
  only way.
- **An account that signs in through your identity provider is refused**, because its
  password is not here; so is a deactivated account.
- **The default models were not run again for this release.** Each was looked up on
  its provider's pages on 2026-12-30.
- The limits in the v1.15.0 notes still apply. The full list is
  `docs/OUTSTANDING_ISSUES.md`.
