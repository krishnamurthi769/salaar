"""`python manage.py check_provider` — make a real call and report what happened.

This is the difference between believing a provider is configured and knowing it.
It reports the resolved provider, base URL and model, whether a key is present, then
sends one small prompt and prints the reply — or the exact failure.

    python manage.py check_provider
    python manage.py check_provider --provider sarvam --tier strong --stream
"""
from __future__ import annotations

import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.llm.errors import LLMError
from apps.llm.registry import provider_is_usable, resolve_provider
from apps.llm.types import ChatMessage

PROMPT = "Reply with exactly the word: OK"


def _mask(key: str) -> str:
    if not key:
        return "MISSING"
    return f"present ({len(key)} chars, ends …{key[-4:]})" if len(key) > 8 else "present"


class Command(BaseCommand):
    help = "Send one real request to the configured model provider and report the result."

    def add_arguments(self, parser):
        parser.add_argument("--provider", default=None,
                            help="Which provider to test. Defaults to LLM_DEFAULT_PROVIDER.")
        parser.add_argument("--tier", default="fast", choices=["fast", "strong"])
        parser.add_argument("--stream", action="store_true",
                            help="Also exercise the streaming path the chat actually uses.")
        parser.add_argument("--prompt", default=PROMPT)
        parser.add_argument("--raw", action="store_true",
                            help="Print the provider's raw response body as well.")
        parser.add_argument("--max-tokens", type=int, default=256,
                            help="Token budget for the test call. Reasoning models need "
                                 "room to think before they answer; 32 is too small.")

    def handle(self, *args, **options):
        name = options["provider"] or settings.LLM_DEFAULT_PROVIDER
        tier = options["tier"]

        if name not in settings.LLM_PROVIDERS:
            raise CommandError(
                f"Unknown provider '{name}'. Configured: "
                f"{', '.join(sorted(settings.LLM_PROVIDERS))}"
            )

        config = settings.LLM_PROVIDERS[name]
        models = config.get("models") or {}
        model = models.get(tier) or settings.LLM_TIERS[tier].get("model", "")
        kind = config.get("kind", "?")

        self.stdout.write(f"provider   {name}  ({kind})")
        if kind != "fake":
            self.stdout.write(f"base url   {config.get('base_url', '-')}")
        self.stdout.write(f"model      {model}   [tier: {tier}]")
        self.stdout.write(f"api key    {_mask(config.get('api_key', ''))}")

        if kind == "fake":
            self.stdout.write("")
            self.stdout.write(
                self.style.WARNING(
                    "This is the deterministic placeholder — it answers from a fixed script,\n"
                    "not from a model. Set a real provider to get real output."
                )
            )
        elif not provider_is_usable(name):
            raise CommandError(
                f"{name} has no API key. Set "
                f"{name.upper()}_API_KEY in your .env and restart."
            )

        provider = resolve_provider(name)
        messages = [ChatMessage(role="user", content=options["prompt"])]

        self.stdout.write("")
        self.stdout.write("sending one request…")
        started = time.monotonic()
        try:
            completion = provider.complete(messages, model=model,
                                           max_tokens=options["max_tokens"])
        except LLMError as exc:
            self.stdout.write(self.style.ERROR(f"FAILED  {exc.code}: {exc.message}"))
            self._hint(exc.code, name)
            raise SystemExit(1) from exc
        except Exception as exc:  # noqa: BLE001 - report anything unexpected verbatim
            self.stdout.write(self.style.ERROR(f"FAILED  {type(exc).__name__}: {exc}"))
            raise SystemExit(1) from exc

        elapsed = int((time.monotonic() - started) * 1000)
        self.stdout.write(self.style.SUCCESS(
            f"OK      {elapsed} ms   tokens in {completion.usage.input_tokens} / "
            f"out {completion.usage.output_tokens}"
        ))
        self.stdout.write(f"model    {completion.model}")
        self.stdout.write(f"reply    {completion.text.strip()[:300]!r}")
        if completion.reasoning and not completion.text.strip():
            self.stdout.write(self.style.WARNING(
                "         (empty answer — the model used its whole budget thinking)"
            ))
        elif completion.reasoning:
            self.stdout.write(f"thinking {len(completion.reasoning)} chars of reasoning "
                              "were returned separately from the answer")

        if options["raw"] or not completion.text.strip():
            self._dump_raw(provider, model)

        if options["stream"]:
            self.stdout.write("")
            self.stdout.write("exercising the streaming path…")
            started = time.monotonic()
            chunks: list[str] = []
            try:
                for chunk in provider.stream(messages, model=model,
                                             max_tokens=options["max_tokens"]):
                    chunks.append(chunk)
            except LLMError as exc:
                self.stdout.write(self.style.ERROR(f"STREAM FAILED  {exc.code}: {exc.message}"))
                raise SystemExit(1) from exc
            elapsed = int((time.monotonic() - started) * 1000)
            if not chunks:
                if getattr(provider, "last_stream_had_reasoning", False):
                    self.stdout.write(self.style.WARNING(
                        "STREAM INCOMPLETE  the model streamed only reasoning, then "
                        "stopped. Raise --max-tokens and try again."
                    ))
                else:
                    self.stdout.write(self.style.ERROR(
                        "STREAM FAILED  no chunks arrived — the endpoint may not support SSE."
                    ))
                raise SystemExit(1)
            self.stdout.write(self.style.SUCCESS(
                f"OK      {len(chunks)} chunks in {elapsed} ms"
            ))
            self.stdout.write(f"text     {''.join(chunks).strip()[:200]!r}")

        if kind == "fake":
            return
        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS(
            "This provider works. Answers will come from it, not the placeholder."
        ))

    def _dump_raw(self, provider, model: str) -> None:
        """Print exactly what the provider returned. Guessing at a response shape wastes
        an afternoon; reading it takes a second."""
        import json

        try:
            import httpx

            payload = {
                "model": model,
                "messages": [{"role": "user", "content": PROMPT}],
                "temperature": 0.2,
                "max_tokens": 256,
            }
            with httpx.Client(timeout=60) as client:
                response = client.post(f"{provider.base_url}/chat/completions",
                                       json=payload, headers=provider.headers())
            self.stdout.write("")
            self.stdout.write(f"raw HTTP {response.status_code}")
            body = response.text
            try:
                body = json.dumps(response.json(), indent=2)[:2000]
            except Exception:  # noqa: BLE001 - not JSON; show it as-is
                body = body[:2000]
            self.stdout.write(body)
        except Exception as exc:  # noqa: BLE001 - the dump is a courtesy, not the point
            self.stdout.write(f"raw dump failed: {exc}")

    def _hint(self, code: str, name: str) -> None:
        hints = {
            "provider_auth": f"The key was rejected. Check {name.upper()}_API_KEY is correct "
                             "and has credit.",
            "provider_bad_request": "The provider rejected the request shape — most often the "
                                    "model name. Check the model id against their docs.",
            "provider_timeout": "The provider did not answer in time. Check your network.",
            "provider_unavailable": "The provider is unreachable or returning server errors.",
        }
        hint = hints.get(code)
        if hint:
            self.stdout.write("")
            self.stdout.write(self.style.WARNING(f"hint: {hint}"))
