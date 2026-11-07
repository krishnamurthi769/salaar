"""Prove the product against the real Sarvam API, capability by capability.

Everything in this project has been tested against a fake. That was honest, and it left one
question open: does the real API answer the way the fake does? Until someone holds a key,
nobody knows — and "we think it works" is not a claim you can put in front of a partner.

So this makes **one real call per capability** and reports what came back. It is deliberately
blunt: a failure is a failure, with the provider's own words attached, because a verifier
that softens bad news is worse than none.

    python manage.py verify_sarvam              # every capability
    python manage.py verify_sarvam --only chat  # one
    python manage.py verify_sarvam --json       # machine-readable

Exit code is 0 only if everything passed, so it can gate a deploy.
"""
from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass, field

import httpx
from django.conf import settings


@dataclass
class Result:
    capability: str
    ok: bool
    detail: str = ""
    latency_ms: int = 0
    #: What the provider actually sent back, trimmed. The point of the exercise.
    sample: str = ""
    skipped: bool = False


@dataclass
class Report:
    results: list[Result] = field(default_factory=list)

    @property
    def passed(self) -> int:
        return sum(1 for r in self.results if r.ok and not r.skipped)

    @property
    def failed(self) -> int:
        return sum(1 for r in self.results if not r.ok and not r.skipped)

    @property
    def skipped_count(self) -> int:
        return sum(1 for r in self.results if r.skipped)

    @property
    def healthy(self) -> bool:
        return self.failed == 0


def _model(config: dict) -> str:
    """The model name, whether the config stores one string or a fast/strong pair."""
    models = config.get("models") or {}
    return (models.get("fast") or models.get("strong")
            or config.get("model") or "")


def _provider_config() -> dict:
    """The **Sarvam** provider's settings.

    Not the app's default provider. This command is called `verify_sarvam`, so it must
    check Sarvam even when `LLM_DEFAULT_PROVIDER` points somewhere else — otherwise a
    project configured for OpenAI reports "openai is unreachable" and tells you nothing
    about Sarvam, which is the one thing you asked.
    """
    providers = getattr(settings, "LLM_PROVIDERS", None) or {}
    for config in providers.values():
        if "sarvam" in str(config.get("base_url", "")).lower():
            return config
    # No Sarvam entry at all — fall back so the failure names something real.
    name = (getattr(settings, "LLM_FAST_PROVIDER", "")
            or getattr(settings, "LLM_DEFAULT_PROVIDER", ""))
    return providers.get(name, {})


def _key() -> str:
    """Find the Sarvam key wherever this build happens to keep it.

    The key lives inside `LLM_PROVIDERS[...]["api_key"]`, read from `SARVAM_API_KEY` in
    `.env`. It is not a top-level setting, which is why an earlier version of this file
    looked in the wrong place and reported "no key" while a perfectly good key sat in
    `.env`. Look in both shapes so a future refactor cannot silently break verification.
    """
    direct = (getattr(settings, "SARVAM_API_KEY", "") or "").strip()
    if direct:
        return direct

    providers = getattr(settings, "LLM_PROVIDERS", None) or {}
    # Prefer a provider that is actually Sarvam, then the one this build uses.
    for config in providers.values():
        if "sarvam" in str(config.get("base_url", "")).lower() or config.get("kind") == "sarvam":
            key = str(config.get("api_key") or "").strip()
            if key:
                return key

    name = (getattr(settings, "LLM_FAST_PROVIDER", "")
            or getattr(settings, "LLM_DEFAULT_PROVIDER", ""))
    active = providers.get(name) or {}
    return str(active.get("api_key") or "").strip()


def diagnose() -> str:
    """The most likely reason the key is missing, in one line.

    Guessing wrong here wastes the most time of any error in this project, so check the
    three things that actually happen: no .env at all, a key typed into the template, or a
    key that is present but empty.
    """
    from pathlib import Path

    from django.conf import settings as dj

    env = Path(dj.BASE_DIR) / ".env"
    template = Path(dj.BASE_DIR) / ".env.example"

    if not env.exists():
        if template.exists():
            return ("There is no .env file. Only .env.example, which is a template and is "
                    "never read.\n  Run: copy .env.example .env   (then edit .env)")
        return "There is no .env file in the project root at all."

    try:
        body = env.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return f".env exists but could not be read: {exc}"

    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        if stripped.startswith("SARVAM_API_KEY"):
            _, _, value = stripped.partition("=")
            if value.strip():
                return ("A value is set in .env but settings did not pick it up — restart the "
                        "shell so the file is re-read.")
            return "The line is in .env but the value after = is empty."

    return ("A .env file exists but has no SARVAM_API_KEY line. Add:\n"
            "      SARVAM_API_KEY=sk_your_key_here")


def where_it_looked() -> list[str]:
    """Say exactly what was checked, so a failure explains itself."""
    providers = getattr(settings, "LLM_PROVIDERS", None) or {}
    lines = ["settings.SARVAM_API_KEY (not set)"]
    for name, config in providers.items():
        has = "has a key" if str(config.get("api_key") or "").strip() else "empty"
        lines.append(f"LLM_PROVIDERS['{name}'].api_key — {has}")
    lines.append("then .env in the project root, read by config/settings/base.py")
    return lines


def _time(call) -> tuple[Result, float]:
    started = time.monotonic()
    result = call()
    return result, (time.monotonic() - started) * 1000


# ---------------------------------------------------------------- capabilities
def check_chat() -> Result:
    """One non-streaming completion. The capability the whole product rests on."""
    from apps.llm.providers.openai import OpenAICompatibleProvider
    from apps.llm.types import ChatMessage

    config = _provider_config()
    provider = OpenAICompatibleProvider(
        api_key=_key(),
        base_url=config.get("base_url", ""),
        timeout=45.0,
    )
    try:
        completion = provider.complete(
            [ChatMessage(role="user", content="Reply with exactly: ok")],
            model=_model(config),
            max_tokens=256,
            reasoning_effort="off",
        )
    except Exception as exc:  # noqa: BLE001 - the message is the result
        return Result("chat", False, detail=f"{type(exc).__name__}: {exc}"[:220])

    text = (completion.text or "").strip()
    if not text:
        return Result(
            "chat", False,
            detail="the model returned an empty answer — check the token budget",
            sample=json.dumps(completion.reasoning or "")[:120],
        )
    return Result("chat", True, sample=text[:120],
                  detail=f"model={completion.model} tokens={completion.usage.total}")


def check_stream() -> Result:
    """Streaming. The product streams every answer; a broken stream is a broken product."""
    from apps.llm.providers.openai import OpenAICompatibleProvider
    from apps.llm.types import ChatMessage

    config = _provider_config()
    provider = OpenAICompatibleProvider(
        api_key=_key(), base_url=config.get("base_url", ""), timeout=45.0)
    try:
        chunks = []
        for chunk in provider.stream(
            [ChatMessage(role="user", content="Count from 1 to 5.")],
            model=_model(config), max_tokens=64, reasoning_effort="off",
        ):
            chunks.append(chunk)
            if len(chunks) >= 40:
                break
    except Exception as exc:  # noqa: BLE001
        return Result("stream", False, detail=f"{type(exc).__name__}: {exc}"[:220])

    if not chunks:
        return Result("stream", False, detail="no chunks arrived")
    return Result("stream", True, sample="".join(chunks)[:120],
                  detail=f"{len(chunks)} chunks")


def check_translate() -> Result:
    """Translation. Used to move the clarify copy into Indian languages."""
    url = getattr(settings, "TRANSLATE_URL", "") or "https://api.sarvam.ai/translate"
    try:
        response = httpx.post(
            url,
            headers={"api-subscription-key": _key(), "Content-Type": "application/json"},
            json={
                "input": "Is a tea stall worth starting?",
                "source_language_code": "en-IN",
                "target_language_code": "te-IN",
                "model": getattr(settings, "TRANSLATE_MODEL", "mayura:v1"),
            },
            timeout=30.0,
        )
    except Exception as exc:  # noqa: BLE001
        return Result("translate", False, detail=f"{type(exc).__name__}: {exc}"[:220])

    if response.status_code != 200:
        return Result("translate", False,
                      detail=f"HTTP {response.status_code}: {response.text[:200]}")
    body = response.json()
    text = body.get("translated_text") or body.get("output") or ""
    if not text:
        return Result("translate", False, detail=f"200 but no text: {str(body)[:200]}")
    return Result("translate", True, sample=str(text)[:120])


def check_tts() -> Result:
    """Text to speech. Returns base64 audio or a link — accept either."""
    url = getattr(settings, "TEXT_TO_SPEECH_URL", "")
    try:
        response = httpx.post(
            url,
            headers={"api-subscription-key": _key(), "Content-Type": "application/json"},
            json={
                "text": "Salaar is ready.",
                "target_language_code": "en-IN",
                "speaker": getattr(settings, "TEXT_TO_SPEECH_SPEAKER", "anushka"),
                "model": getattr(settings, "TEXT_TO_SPEECH_MODEL", "bulbul:v3"),
            },
            timeout=45.0,
        )
    except Exception as exc:  # noqa: BLE001
        return Result("text-to-speech", False, detail=f"{type(exc).__name__}: {exc}"[:220])

    if response.status_code != 200:
        return Result("text-to-speech", False,
                      detail=f"HTTP {response.status_code}: {response.text[:200]}")
    body = response.json()
    clips = body.get("audios") or body.get("audio") or []
    if isinstance(clips, str):
        clips = [clips]
    if not clips:
        return Result("text-to-speech", False, detail=f"200 but no audio: {str(body)[:160]}")

    audio = base64.b64decode(clips[0]) if isinstance(clips[0], str) else b""
    return Result("text-to-speech", True,
                  detail=f"{len(audio)} bytes of audio",
                  sample=f"speaker={body.get('speaker', '?')}")


def check_stt() -> Result:
    """Speech to text. A short silent WAV is enough to prove the endpoint answers."""
    url = getattr(settings, "SPEECH_TO_TEXT_URL", "")
    # 0.5s of 16kHz mono silence, written by hand so the check needs no asset file.
    sample_rate, seconds = 16000, 1
    pcm = b"\x00\x00" * (sample_rate * seconds)
    wav = (b"RIFF" + (36 + len(pcm)).to_bytes(4, "little") + b"WAVEfmt "
           + (16).to_bytes(4, "little") + (1).to_bytes(2, "little")
           + (1).to_bytes(2, "little") + sample_rate.to_bytes(4, "little")
           + (sample_rate * 2).to_bytes(4, "little") + (2).to_bytes(2, "little")
           + (16).to_bytes(2, "little") + b"data" + len(pcm).to_bytes(4, "little") + pcm)
    try:
        response = httpx.post(
            url,
            headers={"api-subscription-key": _key()},
            files={"file": ("silence.wav", wav, "audio/wav")},
            data={"model": getattr(settings, "SPEECH_TO_TEXT_MODEL", "saarika:v2")},
            timeout=45.0,
        )
    except Exception as exc:  # noqa: BLE001
        return Result("speech-to-text", False, detail=f"{type(exc).__name__}: {exc}"[:220])

    if response.status_code != 200:
        return Result("speech-to-text", False,
                      detail=f"HTTP {response.status_code}: {response.text[:200]}")
    body = response.json()
    return Result("speech-to-text", True,
                  sample=str(body.get("transcript", ""))[:80] or "(silence)",
                  detail=f"language={body.get('language_code', '?')}")


#: Payload shapes to try, smallest first. Each adds one field.
#:
#: Sarvam's V1 endpoint returns a bare 400 with no body for a non-streaming completion,
#: while streaming the same model works. Rather than guess which field it dislikes, send
#: progressively richer payloads and see which one is accepted. Empirical beats inferred.
_PROBES: list[tuple[str, dict]] = [
    ("model + messages", {}),
    ("+ max_tokens", {"max_tokens": 64}),
    ("+ temperature", {"max_tokens": 64, "temperature": 0.2}),
    ("+ stream: false", {"max_tokens": 64, "temperature": 0.2, "stream": False}),
    ("+ reasoning_effort: null",
     {"max_tokens": 64, "temperature": 0.2, "stream": False, "reasoning_effort": None}),
]


def probe_chat() -> list[tuple[str, int, str]]:
    """Find out which field the API objects to, by sending it one field at a time."""
    from apps.llm.providers.openai import OpenAICompatibleProvider

    config = _provider_config()
    model = _model(config)
    provider = OpenAICompatibleProvider(
        api_key=_key(), base_url=config.get("base_url", ""), timeout=45.0)

    base = {
        "model": model,
        "messages": [{"role": "user", "content": "Reply with exactly: ok"}],
    }
    results = []
    for label, extra in _PROBES:
        try:
            provider.post_json("/chat/completions", {**base, **extra})
            results.append((label, 200, ""))
        except Exception as exc:  # noqa: BLE001 - the message is the finding
            results.append((label, 0, f"{type(exc).__name__}: {exc}"[:200]))
    return results


CHECKS = {
    "chat": check_chat,
    "stream": check_stream,
    "translate": check_translate,
    "tts": check_tts,
    "stt": check_stt,
}


def run(only: list[str] | None = None) -> Report:
    """Run every capability. Without a key, everything is skipped rather than failed."""
    report = Report()
    if not _key():
        for name in (only or CHECKS):
            report.results.append(Result(
                name, False, skipped=True,
                detail="SARVAM_API_KEY is not set — nothing to verify against",
            ))
        return report

    for name in (only or CHECKS):
        # Resolved at call time, not import time, so a caller (or a test) can substitute a
        # check without the registry holding a stale reference.
        check = globals().get(f"check_{name}")
        if check is None:
            report.results.append(Result(name, False, detail="unknown capability"))
            continue
        result, elapsed = _time(check)
        result.latency_ms = int(elapsed)
        report.results.append(result)
    return report
