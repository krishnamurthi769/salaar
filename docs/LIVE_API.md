# The live Sarvam API — what the first real run taught us

Every test in this project ran against a fake. On 2 Nov 2026 the first real key was used,
and `verify_sarvam` found three things the fake could never have caught.

**This file records them so the next person does not learn them the same way.**

## 1. `complete()` takes `ChatMessage`, not dicts

The verifier passed:

```python
provider.complete([{"role": "user", "content": "Reply with exactly: ok"}], ...)
```

and got `AttributeError: 'dict' object has no attribute 'to_dict'` at **0 ms** — before any
HTTP request. The provider builds its payload with `[m.to_dict() for m in messages]`, so the
messages must be `apps.llm.types.ChatMessage` objects.

```python
from apps.llm.types import ChatMessage
provider.complete([ChatMessage(role="user", content="Reply with exactly: ok")], ...)
```

Worth noting: the failure was instant and offline. A 0 ms failure is never the network — it
is always the shape of what you passed in.

## 2. `bulbul:v3` does not accept the v2 speaker list

```
Speaker 'anushka' is not compatible with model bulbul:v3.
Available speakers for bulbul:v3: aditya, ritu, ashutosh, priya, neha, rahul,
pooja, rohan, simran, kavya, amit, dev, ...
```

`anushka` was a `bulbul:v2` voice. The default is now **`priya`**, and `.env.example` lists
the full set so the choice is visible rather than guessed.

## 3. `saaras:v2` is not a valid speech-to-text model

```
body.model : Input should be 'saarika:v2.5', 'saaras:v3', 'saaras:v3-realtime',
'saaras:v4', 'saaras-multispeaker', 'saaras:v4-multispk', 'saarika:v1', 'saarika:v2' ...
```

The default was `saaras:v2`, which is not on the list. It is now **`saaras:v3`**.

## 4. The verifier was checking the wrong provider

Second live run, after the three fixes above:

```
FAIL  chat      ProviderUnavailable: openai is unreachable.
FAIL  stream    ProviderUnavailable: openai is unreachable.
PASS  translate / text-to-speech / speech-to-text
```

`verify_sarvam` was using the app's *default* provider, which the `.env` had set to
`openai` — with no OpenAI key. So the command reported a failure that had nothing to do
with Sarvam.

Fixed: `_provider_config()` now picks the provider whose base URL contains `sarvam`,
whatever `LLM_DEFAULT_PROVIDER` says. A command called `verify_sarvam` should verify
Sarvam.

**And the same trap hits the product.** A build with `LLM_DEFAULT_PROVIDER=openai` and no
OpenAI key looks perfectly healthy until the first question, then fails. `preflight` now
checks it, and `.env.example` says so next to the setting.

## 5. A 400 was hiding its own reason

Third live run: four of five passed. `chat` returned:

```
FAIL  chat  625ms  ProviderBadRequest: openai rejected the request (400).
```

Two problems in one line:

**It named the wrong provider.** `OpenAICompatibleProvider` calls itself "openai" even
when it is pointed at `api.sarvam.ai`. The class name leaked into a user-facing message.

**It threw away the body.** `translate_http_error` built its message from the status code
alone. Sarvam had explained exactly which field was wrong; we discarded it. Three earlier
bugs were found the slow way because of this.

Both fixed. The message now reads:

```
sarvam rejected the request (400). It said: {"error":{"message":"body.max_tokens : ..."}}
```

## 6. The endpoint rejects `stream: false`

The logs showed the pattern plainly: the non-streaming call got `400`, the streaming call
got `200` with the same model, in the same run.

So `complete()` now falls back to collecting the stream when the endpoint refuses
`stream: false`. An auth failure or a timeout still propagates — only a rejected
non-streaming request is retried this way, so a genuine bad request is not masked.

## 7. A bare 400 with an empty body

Fourth live run: the stream fallback fired, and **the fallback's own stream also got 400** —
while the standalone `stream` check in the same run got `200`.

The response body was empty, so even after fixing the error reporting there was nothing to
read. Guessing which field Sarvam dislikes had already cost two rounds.

So the verifier grew a probe:

```powershell
python manage.py verify_sarvam --probe
```

It sends progressively richer payloads to `/chat/completions` — model + messages, then
`max_tokens`, then `temperature`, then `stream: false`, then `reasoning_effort: null` —
and reports which one is accepted. The first field that turns a 200 into a 400 is the
answer, without needing the docs.

## 8. The provider called itself "openai"

`OpenAICompatibleProvider` had `name = "openai"` hard-coded, so a Sarvam failure read
`openai rejected the request (400)`. The name is now derived from the base URL host:
`sarvam` for `api.sarvam.ai`, `provider` for anything unrecognised.

## What already worked

`translate` passed first time — 1296 ms, returning
`'ఒక టీ దుకాణం ప్రారంభించడానికి తగినదా?'` for an English input. So the key, the auth
header, the base URL and the response shape were all correct; only the per-capability
details were wrong.

## The lesson

A fake provider proves the *wiring*. It cannot prove the *vocabulary* — model names, speaker
names, accepted values. Those live in the provider's catalogue, and the only way to learn
them is one real call each.

That is exactly why `verify_sarvam` exists, and why it should be run **before** a deploy, not
after a bug report.

## Re-running

```powershell
python manage.py verify_sarvam            # all five
python manage.py verify_sarvam --only tts # one
```

Exit code is 0 only if every capability answered, so it can gate CI.
