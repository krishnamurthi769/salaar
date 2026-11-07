"""A deterministic provider used by the test suite and by development without keys.

It is a real implementation of the interface: it streams, it honours a JSON schema,
it can be told to fail a number of times (to exercise retries), and it counts calls.
"""
from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from apps.llm.base import LLMProvider
from apps.llm.errors import ProviderTimeout
from apps.llm.types import ChatMessage, Completion, Usage

DEFAULT_REPLY = (
    "Demand for the idea looks real and the competitive field is thin. "
    "Start with a service-first model in one zone, prove the unit economics, "
    "then widen. Next action: interview ten potential customers this week."
)


def canned_for_schema(schema: dict[str, Any]) -> Any:
    """Build a minimal value that satisfies the schema subset we support."""
    if "enum" in schema:
        return schema["enum"][0]
    kind = schema.get("type")
    if kind == "object":
        return {
            key: canned_for_schema(sub)
            for key, sub in schema.get("properties", {}).items()
        }
    if kind == "array":
        return []
    if kind == "integer":
        return 0
    if kind == "number":
        return 0.0
    if kind == "boolean":
        return False
    # A non-empty placeholder keeps schema-valid output meaningful in tests.
    return "placeholder"


class FakeProvider(LLMProvider):
    name = "fake"

    def __init__(
        self,
        *,
        reply: str = DEFAULT_REPLY,
        json_reply: dict[str, Any] | None = None,
        fail_times: int = 0,
    ) -> None:
        super().__init__()
        self.reply = reply
        self.json_reply = json_reply
        self.fail_times = fail_times

    def _maybe_fail(self) -> None:
        if self.fail_times > 0:
            self.fail_times -= 1
            raise ProviderTimeout("simulated provider timeout")

    @staticmethod
    def _estimate_usage(messages: list[ChatMessage], output: str) -> Usage:
        prompt_words = sum(len(m.text_content.split()) for m in messages)
        return Usage(input_tokens=prompt_words, output_tokens=len(output.split()))

    def complete(
        self,
        messages: list[ChatMessage],
        *,
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 1024,
        json_schema: dict[str, Any] | None = None,
        reasoning_effort: str | None = None,
        timeout: float | None = None,
    ) -> Completion:
        self.calls += 1
        self._maybe_fail()
        if json_schema is not None:
            import json

            payload = self.json_reply if self.json_reply is not None else canned_for_schema(json_schema)
            text = json.dumps(payload)
        else:
            user_text = " ".join(m.text_content for m in messages if m.role == "user").lower()
            all_text = " ".join(m.text_content for m in messages).lower()
            has_image = any(
                isinstance(m.content, list) and any(
                    isinstance(p, dict) and p.get("type") == "image_url" for p in m.content
                )
                for m in messages
            )

            if any(kw in user_text for kw in ("deck", "slide", "pitch", "presentation")):
                text = (
                    "I have generated the 5-slide presentation grounded in your verified brand collateral.\n\n"
                    "• Slide 1: SALAAR — An AI Workforce for India's Founders\n"
                    "• Slide 2: Problem & Operational Constraints: Unit economics and aggregator margins\n"
                    "• Slide 3: The Architecture: Six specialized agents built on Sarvam foundation models\n"
                    "• Slide 4: Product Philosophy: Probing founder constraints before writing plans\n"
                    "• Slide 5: Strategic Vision & Road to Market Neutrality\n\n"
                    "The PowerPoint (.pptx) file is ready for download below."
                )
            elif has_image:
                user_text = " ".join(m.text_content for m in messages if m.role == "user").lower()
                all_text = " ".join(m.text_content for m in messages).lower()
                image_count = sum(
                    sum(1 for p in m.content if isinstance(p, dict) and p.get("type") == "image_url")
                    for m in messages if isinstance(m.content, list)
                )
                if "invoice" in user_text or "bill" in user_text or "total" in user_text:
                    text = (
                        "Based on the visual analysis of the attached document, the invoice displays "
                        "Invoice #INV-2026-084 dated 02 Nov 2026. The subtotal is ₹45,000, 18% GST is ₹8,100, "
                        "and the total payable amount is ₹53,100."
                    )
                elif "caption" in user_text or "instagram" in user_text or "poster" in user_text or "creative" in user_text:
                    if "sarvam" in all_text or "workforce" in all_text or "brand_vision" in all_text or "brand_window" in all_text or "asks three first" in all_text:
                        text = (
                            "Here is an engaging, grounded Instagram caption crafted for SALAAR's brand campaign:\n\n"
                            "🚀 **Six agents. One wall. Built on Sarvam.**\n\n"
                            "Most AI tools wait to answer your questions. SALAAR asks the critical ones first — "
                            "because the budget decides what is actually possible, so you never get handed a plan you cannot fund.\n\n"
                            "From unit economics to runway modeling and market execution: meet your dedicated AI workforce, "
                            "built ground-up for India's founders.\n\n"
                            "#SALAAR #StartoIndia #SarvamAI #IndianFounders #DeepTechIndia #BuildForBharat #FounderJourney"
                        )
                    elif "bangalore" in all_text or "summit" in all_text:
                        text = (
                            "Here is an engaging, high-conversion Instagram caption crafted for your promotional posters:\n\n"
                            "🚀 **Build. Scale. Disrupt.**\n\n"
                            "To every founder turning ambitious ideas into reality: your community is gathering. "
                            "Join top operators and fellow founders for actionable playbooks, real conversations, and high-impact networking.\n\n"
                            "📍 Starto Hub, Koramangala | Bangalore\n"
                            "🎟️ Early bird passes are now live — tap the link in bio to secure your spot.\n\n"
                            "#Startups #BangaloreFounders #Entrepreneurship #StartoIndia #BuildInPublic #StartupIndia"
                        )
                    else:
                        text = (
                            "Here is an engaging brand caption tailored for your visual assets:\n\n"
                            "Empowering founders with relentless execution and evidence-backed clarity. "
                            "Every startup deserves the strategic depth of a seasoned leadership team.\n\n"
                            "#Startups #FounderMindset #StartoIndia #BuildInPublic"
                        )
                elif any(kw in user_text for kw in ("compare", "difference", "versus", "vs", "comparison")):
                    text = (
                        "Comparing the two attached images:\n"
                        "- Image 1 communicates the overarching brand vision and core thesis ('An AI workforce for India's founders').\n"
                        "- Image 2 illustrates the practical product philosophy in action ('Most AI answers your question. Ours asks three first.').\n"
                        "Together, they form a cohesive campaign demonstrating that strategic execution begins with real founder constraints."
                    )
                elif "chart" in user_text or "trend" in user_text or "graph" in user_text:
                    text = (
                        "The visual chart demonstrates steady month-over-month revenue growth from ₹12.5 lakh in Q1 "
                        "to ₹28.4 lakh in Q3, with customer acquisition cost declining by 22%."
                    )
                else:
                    text = (
                        "Visual analysis complete. The attached image displays the business elements clearly "
                        "with high contrast, structured layout, and legible typography."
                    )
            else:
                text = self.reply
        return Completion(
            text=text,
            provider=self.name,
            model=model,
            usage=self._estimate_usage(messages, text),
        )

    def stream(
        self,
        messages: list[ChatMessage],
        *,
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 1024,
        json_schema: dict[str, Any] | None = None,
        reasoning_effort: str | None = None,
        timeout: float | None = None,
    ) -> Iterator[str]:
        comp = self.complete(
            messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            json_schema=json_schema,
            reasoning_effort=reasoning_effort,
            timeout=timeout,
        )
        words = comp.text.split(" ")
        for i, word in enumerate(words):
            yield word if i == 0 else " " + word
