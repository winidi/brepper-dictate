# A cloud model instead of a local one

Recall's answers and the PC control need a language model. The rule is a model on this computer or in the person's own
network. For a computer without a graphics card a person can choose a cloud model with their own key instead. This page
says how that works, what leaves the computer, what it costs, and where each fact comes from.

As of **23 December 2026**. Everything about the providers was read that day in their own documentation, linked below.
**No provider was asked for real: there was no key.** What that leaves open is said under
[What was tried](#what-was-tried-and-what-was-not).

## The rules

- **Off until chosen.** `assist_where` is `here` (this computer, the default), `server` (the person's own server) or
  `cloud`. There is no way from a local model to a cloud one but this choice: when the local model does not answer,
  the person is told so (`local_model.for_config`, `cloud_client.for_config`).
- **Three things have to be there:** the choice, a key, and a yes to the text that says what leaves the computer. The
  yes counts for one provider (or one address); another one, or pictures on top, asks again.
- **Visible.** The answer window shows "Cloud: Mistral" in its upper right corner while a cloud model works
  (`cloud_ui.sign_for`), and "Outside: …" for a server of one's own that is outside the own network.
- **A limit.** € 1 a day unless set otherwise. When it is reached the PC control asks whether to go on; Recall says so
  and searches by the words alone, as it does when the key or the credit is the trouble. A task that is under way may go over by a quarter of the limit, then it ends as well.

## What leaves the computer

| | goes to the provider | |
|---|---|---|
| the sentence said | yes | |
| text of the window or page in front | yes, what `pc_agent.screen_text` shows a local model | PC control |
| passages of pages read before | only the few that fit the question, with title, site and day | Recall |
| a picture of the window | only if allowed separately, and off at first | PC control |
| the person's own notes | no: Recall finds them by their words and shows them itself (`recall_talk.notes_stay`), also when asked about them again | Recall |
| the list of a day's pages ("What did I read yesterday?") | no, the answer then names no topics | Recall |
| anything else in Recall's database | no | |

Kept back, in this order:

1. **Whole pages and programs** (`cloud_guard.cloud_kind`): banking, payment, health portals, password managers, sign-in
   pages, messengers, translators, private browser windows, and the person's own list. These are the kinds of
   `blocklist.json`. A kind switched on for Recall stays closed for a cloud model. PC control still knows that such a
   window is there and can open another one, but the model gets neither its title, nor its text, nor a picture.
2. **Secrets inside a text** (`cloud_guard.Cover`): card numbers and IBANs that pass their check sum, passwords and codes
   after a word that announces them, keys and tokens, and long random pieces in addresses. The model sees `[card-1]` and the
   like. When it uses such a name in its answer, Brepper puts the real value back in on this computer.
3. **A last look** (`CloudModel._last_look`): the places named in our own questions are judged once more in the model
   layer, whoever asks.

What this cannot do: recognise a secret that looks like an ordinary word, or a private matter on an ordinary page. That
is why the text before the yes says plainly that the window's text goes out.

**The key** is stored under `cloud_keys` in `config.json`. On Windows it is encrypted for the Windows account (DPAPI,
`CryptProtectData`): another account or another computer cannot read it. Elsewhere it is as readable as the file, which
only the user's account can open. Brepper's other keys (speech, bot) are stored in plain text as before.

## Providers

`dialect` is the language `cloud_client.py` speaks: `openai` = chat completions, `anthropic` = messages, `gemini` =
interactions. "First choice" is what is set when the person chooses the provider. Prices are US dollars per million
tokens, in / out, without tax.

| provider | dialect | first choice | for pictures | strict JSON | thinking off |
|---|---|---|---|---|---|
| Mistral | openai | `mistral-small-2603` | the same | `json_schema`, `strict` | `reasoning_effort: none` |
| Anthropic | anthropic | `claude-haiku-5-5` | the same | `output_config.format` | `thinking: disabled` |
| OpenAI | openai | `gpt-6-luna` | `gpt-6.1-terra` | `json_schema`, `strict` | `reasoning_effort: none` |
| Google Gemini | gemini | `gemini-3.5-flash-lite` | the same | `response_format` schema | `thinking_level: minimal` |
| OpenRouter | openai | `qwen/qwen4-35b-a3b` | the same | `json_schema`, `strict` | `reasoning: {effort: none}` |
| Groq | openai | `openai/gpt-oss-120b` | `qwen/qwen3.8-27b` | `json_schema`, `strict` | gpt-oss: `low` only |
| another address | openai | typed by the person | the same | tried; without it if refused | as the server is set |

### Mistral

- `mistral-small-2603` (Mistral Small 4): 0.15 / 0.60, sees, 256K tokens, `reasoning_effort` `none` or `high`.
  `mistral-large-4-0`: 0.70 / 2.10, always thinks, `low` at least.
  [model](https://docs.mistral.ai/llms/models/mistral-small-4-0-26-03/llms.txt),
  [model](https://docs.mistral.ai/llms/models/mistral-large-4-0/llms.txt),
  [prices](https://docs.mistral.ai/llms/inference/pricing/llms.txt)
- `mistral-5-nano` and `mistral-5-flash` are newer and cheaper but a public preview since 17 December 2026. Not offered
  yet; the name can be typed.
- EU: `api.eu.mistral.ai` works in the EU and EFTA at 1.1 times the price. This address is the first choice. Account and
  billing data may be kept elsewhere. Not every model is there.
  [regional inference](https://docs.mistral.ai/llms/inference/regional-inference/llms.txt)
- Data: kept 30 days against misuse. **Training: yes, unless switched off** (Admin, Privacy). Mistral's pages do not agree
  on what is set at first, so Brepper tells the person to switch it off.
  [opt out](https://help.mistral.ai/en/articles/455207-can-i-opt-out-of-my-input-or-output-data-being-used-for-training),
  [training](https://help.mistral.ai/en/articles/347617-do-you-use-my-user-data-to-train-your-artificial-intelligence-models),
  [privacy](https://legal.mistral.ai/terms/privacy-policy)

### Anthropic

- `claude-haiku-5-5`: 0.10 / 0.50 for questions up to 100,000 tokens (Brepper's stay far below), reading the store 0.01,
  writing it 0.125, from 512 tokens on. `claude-sonnet-5-6`: 2 / 10, always thinks, asked with effort `low`.
  [models](https://platform.claude.com/docs/en/about-claude/models/overview),
  [prices](https://platform.claude.com/docs/en/about-claude/pricing),
  [effort](https://platform.claude.com/docs/en/build-with-claude/effort)
- Asked with `anthropic-version: 2026-10-21`, where `temperature` is an error, so none is sent.
  [versions](https://platform.claude.com/docs/en/api/versioning),
  [strict JSON](https://platform.claude.com/docs/en/build-with-claude/structured-outputs),
  [errors](https://platform.claude.com/docs/en/api/errors)
- Pictures: a tile of 28 x 28 pixels is a token. [vision](https://platform.claude.com/docs/en/build-with-claude/vision)
- Data: not used for training without permission, deleted within 30 days, stored in the USA only.
  [storage](https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data),
  [data residency](https://platform.claude.com/docs/en/manage-claude/data-residency)

### OpenAI

- `gpt-6-luna`: 0.10 / 0.50 (store 0.01, writing it 0.125). `gpt-6.1-terra`: 1 / 5 (store 0.05, writing 1.25), described
  as the one for looking at pictures and for operating a computer.
  [models](https://developers.openai.com/api/docs/models), [prices](https://developers.openai.com/api/docs/pricing)
- `max_completion_tokens`, `store: false`, `stream_options.include_usage`.
  [strict JSON](https://developers.openai.com/api/docs/guides/structured-outputs),
  [pictures](https://developers.openai.com/api/docs/guides/images-vision),
  [errors](https://developers.openai.com/api/docs/guides/error-codes),
  [store](https://developers.openai.com/api/docs/guides/prompt-caching)
- Data: not used for training, kept up to 30 days against misuse. EU storage (`eu.api.openai.com`, +10 %) only for
  accounts OpenAI has approved. [data](https://developers.openai.com/api/docs/guides/your-data),
  [data residency](https://developers.openai.com/api/docs/guides/data-residency)

### Google Gemini

- `gemini-3.5-flash-lite`: 0.30 / 2.50 (store 0.03). `gemini-helium`: 1.50 / 7.50 (store 0.075). Both think at least
  `minimal`. [models](https://ai.google.dev/gemini-api/docs/models), [prices](https://ai.google.dev/gemini-api/docs/pricing),
  [thinking](https://ai.google.dev/gemini-api/docs/thinking)
- Asked through the Interactions API with `store: false`; without it Google keeps the exchange for 55 days (1 day in the
  free tier). [interactions](https://ai.google.dev/api/interactions-api),
  [strict JSON](https://ai.google.dev/gemini-api/docs/structured-output)
- Terms: for professional use, not for private use; from 18; in the EEA, Switzerland and the UK only the paid service may
  be offered to users. There the data terms of the paid service hold in any case: no training. Stored in any country.
  [terms](https://ai.google.dev/gemini-api/terms). **This makes Gemini a poor choice for a private person in Europe,** and
  the settings say so.

### OpenRouter

- `qwen/qwen4-35b-a3b` is the model Brepper is tested with locally. The price depends on the company behind it: 0.02 to
  0.12 in, 0.15 to 0.72 out; 0.06 / 0.36 is used for the estimate. The real cost comes with every answer (`usage.cost`)
  and is what Brepper counts. Buying credit by card costs 5.5 % more, at least $ 0.80.
  [model](https://openrouter.ai/qwen/qwen4-35b-a3b),
  [cost](https://openrouter.ai/docs/guides/administration/usage-accounting), [fees](https://openrouter.ai/docs/faq)
- Brepper asks only for companies that store nothing and train on nothing and know every field sent:
  `provider: {data_collection: deny, zdr: true, require_parameters: true}`. 15 of them offered this model.
  [choice of provider](https://openrouter.ai/docs/guides/routing/provider-selection),
  [nothing stored](https://openrouter.ai/docs/guides/features/zdr),
  [the list](https://openrouter.ai/api/v1/endpoints/zdr)
- EU only with a Business plan. [regions](https://openrouter.ai/docs/guides/features/in-region-routing)
- Errors can come with status 200. [errors](https://openrouter.ai/docs/api/reference/errors-and-debugging)

### Groq

- `openai/gpt-oss-120b`: 0.33 / 0.71 at about 500 tokens a second, text only. `openai/gpt-oss-20b`: 0.17 / 0.36.
  `qwen/qwen3.8-27b`: 0.80 / 4.00, sees, but a preview that Groq may withdraw.
  [models](https://console.groq.com/docs/models), [vision](https://console.groq.com/docs/vision),
  [reasoning](https://console.groq.com/docs/reasoning)
- No streaming together with strict JSON; Brepper streams only plain text.
  [strict JSON](https://console.groq.com/docs/structured-outputs), [errors](https://console.groq.com/docs/errors)
- Data: not stored as a rule, up to 30 days in the USA when a fault or misuse is looked into; can be switched off in the
  account. [data](https://console.groq.com/docs/your-data)

## What it costs

Measured with whole tasks: 61 tasks of the PC control on small made-up pages, 71 questions to Recall, and 6 tasks on
public websites. The answers came from Qwen4 35B behind a stand-in for each provider, so the tokens are Qwen's; another
model counts the same text a little differently.

| | questions to the model | tokens in | of these repeated | tokens out |
|---|---|---|---|---|
| a task of the PC control | 8.1 | 8,014 | 4,777 | 619 |
| a question to Recall | 3.6 | 9,048 | 1,479 | 445 |
| a task on a public website | 4.5 | 6,741 | 2,209 | 198 |

100 of them in **euro cents** (1 € = 1.0690 $, European Central Bank, 22 December 2026,
[source](https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml)). Nothing is taken off for what a provider's store
saves. For models that always think, 200 more tokens a question are assumed, not measured.

| provider | model | $ in / out | 100 PC tasks | 100 Recall questions | 100 pictures on top |
|---|---|---|---|---|---|
| Mistral (EU) | `mistral-small-2603` | 0.15 / 0.60 | 16 | 17 | 2.9 |
| | `mistral-large-4-0` | 0.70 / 2.10 | 106 | 90 | 14 |
| Anthropic | `claude-haiku-5-5` | 0.10 / 0.50 | 10 | 11 | 1.6 |
| | `claude-sonnet-5-6` | 2.00 / 10.00 | 359 | 278 | 32 |
| OpenAI | `gpt-6-luna` | 0.10 / 0.50 | 10 | 11 | 1.5 |
| | `gpt-6.1-terra` | 1.00 / 5.00 | 104 | 105 | 15 |
| Google Gemini | `gemini-3.5-flash-lite` | 0.30 / 2.50 | 37 | 36 | 3.1 |
| | `gemini-helium` | 1.50 / 7.50 | 270 | 209 | 16 |
| OpenRouter | `qwen/qwen4-35b-a3b` | 0.06 / 0.36 | 7 | 7 | 0.7 |
| Groq | `openai/gpt-oss-120b` | 0.33 / 0.71 | 40 | 36 | |
| | `openai/gpt-oss-20b` | 0.17 / 0.36 | 20 | 18 | |
| | `qwen/qwen3.8-27b` | 0.80 / 4.00 | 83 | 84 | 15 |

So a person who asks 30 times a day pays 2 to 5 cents a day with the first choice of Mistral, Anthropic, OpenAI or
OpenRouter. The limit of € 1 is there for the case that something runs away. For an address of the person's own, and for
a model whose name was typed, Brepper knows no price: the settings say that the limit does not hold there. OpenRouter is
the exception, it tells the cost itself.

## What was tried, and what was not

Each language was tried against a stand-in (`tests/fake_cloud.py`) that behaves as the documentation says: it refuses
unknown fields, schemas with features the provider does not know, a missing `max_tokens`, a wrong key; it streams in the
provider's format and gives its errors. In bridge mode it passes the question on to a real Qwen4, so whole tasks ran
through each language (`Bridge` in the same file):

| through | 10 tasks of the PC control | 10 questions to Recall |
|---|---|---|
| Qwen4 directly, no cloud layer | 10 | 10 |
| OpenAI | 10 | 10 |
| Anthropic | 10 | 10 |
| Gemini | 10 | 10 |
| Mistral | 10 | 10 |
| OpenRouter | 10 | 9 |
| Groq | 10 | 10 |
| another address | 9 | 10 |

The two that failed were run three more times: right every time through the cloud layer; the purchase task failed once in
three without it too. The Recall questions with the larger OpenAI model's settings gave 9 of 10; that miss was not run
again. Of the six tasks on public websites (through Mistral's language) five succeeded; in the sixth the test answered a
question of Brepper's with no. These numbers show that nothing gets lost on the way. **They say nothing about how well the
providers' own models do.**

Open until somebody tries it with a key:

- whether the real services take every field exactly as documented (a field one refuses is left out from then on, and
  the question is sent again),
- how fast they answer, and how well their models work out the tasks,
- the token counts of their own tokenizers and pictures (for OpenAI's two models the factor for pictures is assumed),
- whether `mistral-small-2603` is offered at the EU address (the test button shows it).

The button **Test** in the settings does the first check with a made-up question: seconds, whether the answer is right,
the cost of 100 tasks, and with pictures allowed whether it sees.

## Files

| | |
|---|---|
| `cloud_models.py` | providers, models, prices, the choice, the text before the yes |
| `cloud_guard.py` | what may go out, covering secrets, keeping keys, counting the money |
| `cloud_client.py` | the three languages, errors, repeating, streaming; `CloudModel` has the interface of `LocalModel` |
| `cloud_ui.py` | the part of the settings page, the sign for the answer window |
| `tests/fake_cloud.py` | the stand-in and the bridge |

Settings: `assist_where`, `cloud_provider`, `cloud_url`, `cloud_model`, `cloud_keys`, `cloud_eu`, `cloud_pictures`,
`cloud_limit`, `cloud_agreed`. What was used is counted by day in `cloud_spent.json` in Brepper's state folder: numbers only.
