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

**Checked for:** v1.15.2

| Provider | Default model | Status | Retirement | Checked | Source |
| :-- | :-- | :-- | :-- | :-- | :-- |
| `anthropic_cloud` | `claude-sonnet-5` | offered | not before 2027-06-30 | 2027-01-01 | [model deprecations](https://platform.claude.com/docs/en/about-claude/model-deprecations) |
| `openai_cloud` | `gpt-6-luna` | offered | none announced | 2027-01-01 | [deprecations](https://developers.openai.com/api/docs/deprecations) |
| `gemini_cloud` | `gemini-3.6-flash` | offered | none announced | 2027-01-01 | [deprecations](https://aistudio.google.com/docs/deprecations) |
| `mistral_cloud` | `mistral-large-latest` | offered | none: an alias, which Mistral's chat reference uses; the pages read do not say for which version | 2027-01-01 | [chat reference](https://docs.mistral.ai/api/endpoint/chat) |

DeepSeek and Moonshot have no row: the router stopped shipping them in v1.14.2,
because the models it named, `deepseek-chat` and `kimi-k2-0711-preview`, are no
longer offered. A provider that an operator adds is theirs to check.

The local runtimes (`local_ollama`, `airgapped_vllm`) are not listed: their models
are files the operator holds, and nobody can retire them.

`claude-sonnet-5` was also run once through the appliance before it became the
default: one synthesis, which completed and stored a model. `gpt-6-luna` was run
seven times before it did: five on the same requirement, and two with the currency
and the personal fields stated. All completed; what they left out is in the v1.14.2
notes. It needs two settings beside it in the router (`output_limit_field` and
`reasoning_effort`): without them OpenAI refused the request. When a default
changes, run the same requirement at least three times with the new model first,
and compare what it leaves out.
