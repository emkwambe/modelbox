# ModelBox AI — v1.14.2 Release Notes

**Status:** draft, not released  ·  **Supersedes:** v1.14.1  ·  **Upgrade:** no
migration. If you use a DeepSeek or a Moonshot key, one configuration change (below).

**This release removes two AI providers whose default models are no longer
offered.** Up to v1.14.1 the router named `deepseek-chat` (retired 2026-07-24)
for DeepSeek and `kimi-k2-0711-preview` (discontinued 2026-05-25) for Moonshot, so
neither key worked as shipped.

---

## Compatibility

**(a) DeepSeek and Moonshot are no longer in `config/model_router.yaml`.** With
Anthropic, OpenAI, Gemini, Mistral or a local runtime, nothing changes. With
`DEEPSEEK_API_KEY` or `MOONSHOT_API_KEY` set:

- **The key is no longer read.** Leaving it in `.env` does no harm. If it is your
  only key, no AI task has a provider, and start-up and `/health` say so.
- **To go on using the provider, add it back** as the README describes under
  "Adding a provider": an entry in `config/model_router.yaml` with a model the
  provider offers today, its name in the chain of each task that may use it, and
  the key in `.env`. We have not tried a current model from either provider.
- **If you keep your own copy of the router file**, it goes on working as it
  does. Check that the model it names is still offered.

**(b) As shipped, no task can reach an APAC provider**, whatever
`MODELBOX_FALLTHROUGH_REGIONS` says. The `cloud_apac` egress class and the `apac`
region still exist, for a provider that you add.

---

## Upgrading

1. **Take a backup.**
2. **If you use either key, add its provider back** to this version's
   `config/model_router.yaml`, as in (a).
3. **Check out `v1.14.2` and start the appliance as before** (`up --build -d`,
   README "Quick start"), or run the published v1.14.2 images (README
   "Releases") with this version's `config/model_router.yaml`.
4. **Check `GET /health`**: `providers.tasks` names the providers each task can
   use, and `problems` names a setting that is wrong.

## Rolling back to v1.14.1

Tested in CI on every change (`tests/blackbox/test_rollback.py`): v1.14.1's
published images start on this release's database, report healthy, and read a
decision, a model, an approved mapping and a synthesis job with its providers.

This release has no migration, so there is no schema to downgrade and nothing is
lost. Check out the `v1.14.1` tag, keeping the same `.env`, and start the
appliance. If you added DeepSeek or Moonshot back, set its model again, because
that tag's router file names the one that is no longer offered.

---

## Known limits

- **OpenAI's `gpt-4o` shuts down on 2027-01-14.** It is still the OpenAI default.
  Set another `default_model` before then.
- **`claude-sonnet-5-6` cannot be set yet.** It refuses the way ModelBox asks for
  a structured answer.
- **"Ready" means a provider is configured**, not that its key or its model was
  tried.
- The other limits in the v1.14.1 notes still apply.
