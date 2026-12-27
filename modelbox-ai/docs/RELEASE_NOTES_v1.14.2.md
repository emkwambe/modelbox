# ModelBox AI — v1.14.2 Release Notes

**Tag:** `v1.14.2`, on `main`, published by the gated release workflow  ·
**Supersedes:** v1.14.1  ·  **Upgrade:** no migration. If you use a DeepSeek or a
Moonshot key, or keep your own router file with an OpenAI key, one configuration
change (below).

**This release changes the OpenAI default model before its provider retires the
old one, and removes two providers whose default models are already gone.**
OpenAI shuts down `gpt-4o`, the default up to v1.14.1, on 2027-01-14. The default
is now `gpt-6-luna`, the replacement OpenAI names. For DeepSeek and Moonshot, the
router named `deepseek-chat` (retired 2026-07-24) and `kimi-k2-0711-preview`
(discontinued 2026-05-25) up to v1.14.1, so neither key worked as shipped.

---

## Compatibility

**(a) The OpenAI default model is `gpt-6-luna`.** With an OpenAI key and this
version's `config/model_router.yaml`, there is nothing to do. Results can differ
from `gpt-4o`'s, and so can the price: see OpenAI's page.

- **If you keep your own copy of the router file**, changing `default_model` is not
  enough. `gpt-6-luna` also needs these two settings beside it, which v1.14.1 and
  earlier do not read:

  ```yaml
  output_limit_field: "max_completion_tokens"
  reasoning_effort: "none"
  ```

- **If you set another OpenAI model**, check both settings on its own page. A model
  that does not reason refuses `reasoning_effort`; with `gpt-4o`, remove that line.

**(b) DeepSeek and Moonshot are no longer in `config/model_router.yaml`.** With
`DEEPSEEK_API_KEY` or `MOONSHOT_API_KEY` set:

- **The key is no longer read.** Leaving it in `.env` does no harm. If it is your
  only key, no AI task has a provider, and start-up and `/health` say so.
- **To go on using the provider, add it back** as the README describes under
  "Adding a provider": an entry in `config/model_router.yaml` with a model the
  provider offers today, its name in the chain of each task that may use it, and
  the key in `.env`. We have not tried a current model from either provider.
- **If you keep your own copy of the router file**, it goes on working as it
  does. Check that the model it names is still offered.

**(c) As shipped, no task can reach an APAC provider**, whatever
`MODELBOX_FALLTHROUGH_REGIONS` says. The `cloud_apac` egress class and the `apac`
region still exist, for a provider that you add.

With Anthropic, Gemini, Mistral or a local runtime, nothing changes.

---

## What's new

**Two optional settings for a provider in the router file.** `output_limit_field`
names the request field that carries `max_output_tokens`: `max_tokens`, which is
the default, or `max_completion_tokens`. `reasoning_effort` is sent as written.
A provider that declares neither is asked exactly as before.

---

## Upgrading

1. **Take a backup.**
2. **If you use a DeepSeek or Moonshot key, add its provider back** to this
   version's `config/model_router.yaml`, as in (b).
3. **Check out `v1.14.2` and start the appliance as before** (`up --build -d`,
   README "Quick start"), or run the published v1.14.2 images (README
   "Releases") with this version's `config/model_router.yaml`.
4. **Check `GET /health`**: `providers.tasks` names the providers each task can
   use and the model it asks for, and `problems` names a setting that is wrong.

## Rolling back to v1.14.1

Tested in CI on every change (`tests/blackbox/test_rollback.py`): v1.14.1's
published images start on this release's database, report healthy, and read a
decision, a model, an approved mapping and a synthesis job with its providers.

This release has no migration, so there is no schema to downgrade and nothing is
lost. Check out the `v1.14.1` tag, keeping the same `.env`, and start the
appliance. Two provider settings go back with it:

- **OpenAI:** that tag asks for `gpt-4o`, which stops working on 2027-01-14, and it
  cannot use `gpt-6-luna`.
- **DeepSeek or Moonshot:** if you added one back, set its model again, because that
  tag's router file names the one that is no longer offered.

---

## Known limits

- **`gpt-6-luna` is OpenAI's small, low-cost model.** In three runs of one requirement
  it gave a sound structure each time, but left the currency out twice and never
  proposed a customer name or email. `claude-sonnet-5` included all three in each of
  its three runs. Of two earlier `gpt-6-luna` runs, one also left the currency out,
  and one proposed a customer name.
- **State the currency and the personal fields you need in the requirement.** With both
  stated, two of two `gpt-6-luna` runs put the currency on the fact table and flagged
  the name and the email as personal data.
- **`gpt-6-luna` has been tried on synthesis only**: those seven runs, on one requirement
  with and without that addition. All completed and stored a model. The other AI tasks
  ask in the same way and have not been tried with it.
- **ModelBox uses `gpt-6-luna` with its reasoning turned off.** OpenAI accepts the way
  ModelBox asks for a structured answer only then.
- **`claude-sonnet-5-6` cannot be set yet.** It refuses the way ModelBox asks for
  a structured answer.
- **"Ready" means a provider is configured**, not that its key or its model was
  tried.
- The other limits in the v1.14.1 notes still apply.
