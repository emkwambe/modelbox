# ModelBox AI — v1.14.1 Release Notes

**Tag:** `v1.14.1`, on `main`, published by the gated release workflow  ·
**Supersedes:** v1.14.0  ·  **Upgrade:** no migration and no required
configuration change.

**This release makes AI tasks work again with an Anthropic key.** Anthropic
retired the model v1.14.0 asks for on 2026-11-30, so on v1.14.0 as shipped every
request to Anthropic fails. The default is now `claude-sonnet-5`. The release
also reads a provider's refusal correctly, says plainly what to check, and does
not send a refused request again.

---

## Compatibility

**(a) The default Anthropic model changed**, from `claude-sonnet-4-5-20250929` to
`claude-sonnet-5`. **If you run v1.14.0 with an Anthropic key, upgrade, or set the
model yourself:** in `config/model_router.yaml`, under `anthropic_cloud`, set
`default_model: "claude-sonnet-5"`, then restart the backend and the worker. If
you keep your own copy of that file, make the same change in it when you
upgrade. A new model can answer the same requirements differently.

**(b) A refusal is no longer sent again.** When a provider refuses a request
(400, 401, 403, 404 or 413), the job fails at once, or moves to the next
configured provider. Only a failure that can pass is sent again, up to three
times: a 429, a 5xx, a timeout or a lost connection. v1.14.0 sent every failed
request again.

**(c) The time limit for one request is 180 seconds**; it was 60. It is
`request_timeout_seconds` in `config/model_router.yaml`. A provider that never
answers can now hold a job for up to 12 minutes, four requests of 180 seconds,
before it fails or moves on. The home page stops waiting after 5 minutes; the job
goes on, and `GET /api/v1/jobs/{id}` shows how it ended.

**(d) Each provider now has an output limit**, `max_output_tokens` in
`config/model_router.yaml`, sent with every request: 8,192 tokens for DeepSeek,
32,000 for Gemini and 16,000 for the rest. Before, the client library chose one,
or the provider did. If you set another model, check that it accepts the limit.
In a router file without the setting, nothing changes.

**(e) `/health` has a new field.** Under `providers.tasks`, each task has `model`,
the model it asks for first, and each provider it supports has its own.

---

## What's new

- **A refusal is read by the provider's own HTTP status**, and its message says
  what an operator should check (PL-035):

  | Status | What the job says |
  | :-- | :-- |
  | 400 | The request was refused as invalid: check that the configured model accepts it, and that the account has credit |
  | 401 | The key was refused |
  | 403 | The key was accepted, and may not do this: check what the key, its account and its workspace are allowed to use |
  | 404 | The model or the workspace was not found: check that the provider still offers the model, and the workspace ID if one is set |
  | 413 | The request was too large: shorten the description |

  Before this release a 400, a 404 or a 413 was reported as an answer that did
  not fit the model's format, and a 403 as a provider limiting requests.
- **Start-up and `/health` name the model each task asks for**, so a retired one
  can be recognised (PL-036).
- **A release checklist** (`docs/RELEASE_CHECKLIST.md`) records when each default
  model was last checked against its provider's own pages.

## Corrected claims

- **The egress ledger is not a count of requests** (PL-008). Every prompt is
  recorded before it is sent, one row per attempt. A request sent again after a
  temporary failure stays on its attempt's row, so one row can cover up to four
  requests. Earlier documents, the v1.11.0 and v1.14.0 notes among them, said
  more than that, and have been corrected. In v1.14.0 and earlier a refused
  request sent again was under one row too.
- **"Any US or EU key makes every AI task available"** holds while the provider
  still offers the model configured for it (PL-036).

---

## Upgrading

1. **Take a backup.**
2. **Check out `v1.14.1` and start the appliance as before** (`up --build -d`,
   README "Quick start"), or run the published v1.14.1 images (README
   "Releases") with this version's `config/model_router.yaml`. The default model
   is in that file, not in the images.
3. **Check `GET /health`**: under `providers.tasks`, synthesis names
   `claude-sonnet-5` if Anthropic is its first configured provider.

## Rolling back to v1.14.0

Tested in CI on every change (`tests/blackbox/test_rollback.py`): v1.14.0's
published images start on this release's database, report healthy, and read a
decision, a model, an approved mapping and a synthesis job with its providers.

This release has no migration, so there is no schema to downgrade and nothing is
lost. Check out the `v1.14.0` tag, keeping the same `.env`, and start the
appliance. **Set the Anthropic model as in (a)**, because that tag's file names
the retired one.

---

## Known limits

- **Two other default models are no longer offered**, checked 2026-12-26:
  DeepSeek's `deepseek-chat` (retired 2026-07-24) and Moonshot's
  `kimi-k2-0711-preview` (discontinued 2026-05-25). To use either provider, set a
  model it offers as its `default_model`.
- **OpenAI's `gpt-4o` shuts down on 2027-01-14.** It is still the OpenAI default.
  Set another `default_model` before then.
- **`claude-sonnet-5-6` cannot be set yet.** It refuses the way ModelBox asks for
  a structured answer.
- **"Ready" means a provider is configured**, not that its key or its model was
  tried.
- **A 404 does not say which was not found**, the model or the workspace. The
  provider's reply is in the worker's log.
- The limits in the v1.14.0 notes still apply.
