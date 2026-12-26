# Release checklist

What a person checks for a release that a build cannot. The checks that CI makes
are not repeated here.

## Every default model is still offered

`config/model_router.yaml` names one `default_model` per provider. A provider can
retire a model, and then every task that asks for it fails with a working key.
The build cannot see that, because no test calls a provider.

For each release:

1. Look up every default below on its provider's own page, and update its row:
   the status, the date, and the version being released.
2. Change a default that is retired, or retires before the next release is
   expected.
3. If a retired default stays, name it in the release notes, with the setting an
   operator changes.

`backend/tests/test_release_checklist.py` fails if a default in the router has no
row, if a row was not checked for the version in the code, or if a model marked
"no longer offered" is missing from that version's release notes. It holds the
table to the code. It cannot tell whether a row is true.

**Checked for:** v1.14.1

| Provider | Default model | Status | Retirement | Checked | Source |
| :-- | :-- | :-- | :-- | :-- | :-- |
| `anthropic_cloud` | `claude-sonnet-5` | offered | not before 2027-06-30 | 2026-12-26 | [model deprecations](https://platform.claude.com/docs/en/about-claude/model-deprecations) |
| `openai_cloud` | `gpt-4o` | offered, deprecated | 2027-01-14 | 2026-12-26 | [deprecations](https://developers.openai.com/api/docs/deprecations) |
| `gemini_cloud` | `gemini-3.6-flash` | offered | none announced | 2026-12-26 | [deprecations](https://ai.google.dev/gemini-api/docs/deprecations) |
| `mistral_cloud` | `mistral-large-latest` | offered | none: an alias for the current model | 2026-12-26 | [models](https://docs.mistral.ai/getting-started/models/models_overview/) |
| `deepseek_cloud` | `deepseek-chat` | no longer offered | 2026-07-24 | 2026-12-26 | [updates](https://api-docs.deepseek.com/updates) |
| `kimi_cloud` | `kimi-k2-0711-preview` | no longer offered | 2026-05-25 | 2026-12-26 | [models](https://platform.kimi.ai/docs/models) |

The local runtimes (`local_ollama`, `airgapped_vllm`) are not listed: their models
are files the operator holds, and nobody can retire them.

`claude-sonnet-5` was also run once through the appliance before it became the
default: one synthesis, which completed and stored a model.
