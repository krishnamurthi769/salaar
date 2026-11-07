"""
Task Category Classifier & Cost-Aware Model Router for SALAAR Phase 06.

Routes founder tasks to the least expensive suitable model based on verified capabilities:
- Simple queries / greetings: direct fast execution (zero unnecessary agent hops).
- Financial analysis: deterministic calculations + specialist verification.
- Document Q&A: hybrid semantic retrieval prior to generation.
- Indic languages (kn, te, ta, hi, hinglish): Sarvam-105B / Sarvam-2B.
- Complex multi-step reasoning: strong tier with token budget bounds.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional

from django.conf import settings
from apps.llm.capabilities import REGISTRY


class TaskCategory(str, Enum):
    SIMPLE_QUERY = "SIMPLE_QUERY"
    WRITING = "WRITING"
    SUMMARISATION = "SUMMARISATION"
    TRANSLATION = "TRANSLATION"
    DOCUMENT_QA = "DOCUMENT_QA"
    BUSINESS_RESEARCH = "BUSINESS_RESEARCH"
    FINANCIAL_ANALYSIS = "FINANCIAL_ANALYSIS"
    DATA_ANALYSIS = "DATA_ANALYSIS"
    CODE_AND_TECHNICAL_ANALYSIS = "CODE_AND_TECHNICAL_ANALYSIS"
    LEGAL_RESEARCH = "LEGAL_RESEARCH"
    MULTI_STEP_MISSION = "MULTI_STEP_MISSION"
    COMPLEX_REASONING = "COMPLEX_REASONING"
    IMAGE_UNDERSTANDING = "IMAGE_UNDERSTANDING"
    IMAGE_DOCUMENT_ANALYSIS = "IMAGE_DOCUMENT_ANALYSIS"
    IMAGE_COMPARISON = "IMAGE_COMPARISON"
    IMAGE_AND_TEXT_ANALYSIS = "IMAGE_AND_TEXT_ANALYSIS"
    IMAGE_CREATIVE_ANALYSIS = "IMAGE_CREATIVE_ANALYSIS"
    IMAGE_CONTENT_GENERATION_BRIEF = "IMAGE_CONTENT_GENERATION_BRIEF"
    IMAGE_GENERATION = "IMAGE_GENERATION"
    IMAGE_EDITING = "IMAGE_EDITING"
    PRESENTATION_GENERATION = "PRESENTATION_GENERATION"


@dataclass(frozen=True)
class RouteDecision:
    category: TaskCategory
    tier: str  # "fast", "strong", "reasoning"
    provider: str  # "sarvam", "anthropic", "openai", "gemini"
    model: str  # "sarvam-105b", "sarvam-2b", "claude-3-5-sonnet", etc.
    estimated_input_tokens: int
    estimated_output_tokens: int
    estimated_cost_inr: float
    reason: str
    requires_agents: bool
    requires_retrieval: bool
    requires_tools: List[str]
    is_vision: bool = False


def classify_task(
    prompt: str,
    *,
    deliverables: Optional[List[str]] = None,
    has_documents: bool = False,
    has_images: bool = False,
    image_count: int = 0,
    language: str = "en-IN",
) -> TaskCategory:
    """Classifies an incoming user prompt into formal Task Categories."""
    text = (prompt or "").strip().lower()
    delivs = set(deliverables or [])

    # 0. Presentation Check
    if any(kw in text for kw in (
        "pitch deck", "generate slides", "turn these images into slides", "turn into slides",
        "turn these into slides", "presentation", "powerpoint", "pptx", "slide deck",
        "business review deck", "create a presentation", "make a deck", "5-slide", "5 slide"
    )):
        return TaskCategory.PRESENTATION_GENERATION

    # 0b. Multimodal vision & reference tasks
    if has_images or any(kw in text for kw in ("this image", "attached picture", "the photo", "in the screenshot", "these posters", "this poster", "these images")):
        if any(kw in text for kw in (
            "edit this image", "edit this poster", "modify this image", "new version of this poster",
            "edit image", "edit poster", "modify the poster", "change this poster"
        )):
            return TaskCategory.IMAGE_EDITING
        # Creative concept generation briefs using reference image
        if any(kw in text for kw in ("campaign concept", "generation brief", "design brief", "new campaign", "create a new concept", "reference image")):
            return TaskCategory.IMAGE_CONTENT_GENERATION_BRIEF
        # Creative / social caption tasks
        if any(kw in text for kw in ("caption", "instagram", "social media", "post these", "headline", "ad copy", "creative", "hashtag", "copywriting")):
            return TaskCategory.IMAGE_CREATIVE_ANALYSIS
        # Comparison requires explicit comparative terms, not merely image_count > 1
        if any(kw in text for kw in ("compare", "difference", "versus", "vs", "between the two", "both screenshots", "comparison")):
            return TaskCategory.IMAGE_COMPARISON
        if any(kw in text for kw in ("invoice", "bill", "receipt", "document", "date and total", "subtotal", "tax invoice")):
            return TaskCategory.IMAGE_DOCUMENT_ANALYSIS
        if any(kw in text for kw in ("chart", "graph", "trend", "breakdown", "metrics", "bar", "plot", "dashboard")):
            return TaskCategory.IMAGE_AND_TEXT_ANALYSIS
        return TaskCategory.IMAGE_UNDERSTANDING

    # 0c. Standalone Image Generation & Editing
    if any(kw in text for kw in (
        "generate an image", "create an image", "generate a poster", "create a new poster",
        "draw an image", "generate visual", "design a poster", "generate image", "create image",
        "image generation", "generate social media poster", "generate poster"
    )) or (any(action in text for action in ("generate", "create", "design", "make")) and any(target in text for target in ("poster", "image", "visual", "illustration", "graphic")) and not any(sw in text for sw in ("slide", "deck", "presentation", "pptx"))):
        return TaskCategory.IMAGE_GENERATION

    # 0d. Multi-Step Mission & Execution Plan check (prioritized over single-document Q&A)
    is_multi_step_mission = (
        len(delivs) >= 2
        or any(kw in text for kw in ("90 day plan", "90-day plan", "full launch plan", "launch a cloud kitchen", "launch a business", "roadmap", "milestones", "step by step guide"))
    )
    if is_multi_step_mission and not any(kw in text for kw in ("uploaded doc", "my document", "attached file", "the pdf")):
        return TaskCategory.MULTI_STEP_MISSION

    # 1. Document Q&A check
    if any(kw in text for kw in ("uploaded doc", "my document", "attached file", "the pdf", "the spreadsheet", "runway from doc")) or (has_documents and not is_multi_step_mission):
        return TaskCategory.DOCUMENT_QA

    # 2. Translation check
    if any(kw in text for kw in ("translate", "translation", "anuvad", "tarjuma", "convert to kannada", "convert to telugu", "convert to hindi")):
        return TaskCategory.TRANSLATION

    # 3. Financial Analysis & Unit Economics
    financial_keywords = (
        "unit economics", "budget", "cost", "capex", "opex", "runway", "break-even",
        "breakeven", "revenue", "profit margin", "cogs", "pricing model", "cac", "ltv",
        "₹", "lakh", "crore", "cash flow", "financial plan"
    )
    if "cost_model" in delivs or any(kw in text for kw in financial_keywords):
        return TaskCategory.FINANCIAL_ANALYSIS

    # 3b. Data Analysis
    data_keywords = (
        "data analysis", "dataset", "cohort", "retention rate", "funnel analysis",
        "spreadsheet analysis", "csv analysis", "pivot table", "data breakdown", "churn rate"
    )
    if "data_analysis" in delivs or any(kw in text for kw in data_keywords):
        return TaskCategory.DATA_ANALYSIS

    # 3c. Code & Technical Analysis
    code_keywords = (
        "python", "javascript", "typescript", "sql query", "api endpoint", "backend architecture",
        "database schema", "technical spec", "git commit", "code review", "stack trace", "debug code"
    )
    if "code" in delivs or any(kw in text for kw in code_keywords):
        return TaskCategory.CODE_AND_TECHNICAL_ANALYSIS

    # 4. Legal & Regulatory Research
    legal_keywords = (
        "fssai", "gst", "fire noc", "compliance", "trademark", "roc", "mca",
        "incorporation", "shop and establishment", "labour law", "statutory", "legal"
    )
    if any(kw in text for kw in legal_keywords):
        return TaskCategory.LEGAL_RESEARCH

    # 5. Multi-Step Mission & Execution Plan
    if len(delivs) >= 2 or any(kw in text for kw in ("90 day plan", "90-day plan", "full launch plan", "roadmap", "milestones", "step by step guide")):
        return TaskCategory.MULTI_STEP_MISSION

    # 6. Summarisation
    if any(kw in text for kw in ("summarise", "summarize", "tldr", "brief overview", "key takeaways", "bullet points")):
        return TaskCategory.SUMMARISATION

    # 7. Business Research
    if "market_analysis" in delivs or "competitor_analysis" in delivs or any(kw in text for kw in ("competitor", "market size", "tam", "sam", "market share", "swot")):
        return TaskCategory.BUSINESS_RESEARCH

    # 8. Writing & Drafting
    if any(kw in text for kw in ("write a pitch", "draft an email", "press release", "job description", "cold outreach", "write a post")):
        return TaskCategory.WRITING

    # 9. Simple Query / Opener
    simple_openers = ("hi", "hello", "hey", "namaste", "vanakkam", "namaskara", "who are you", "what can you do", "help")
    if len(text.split()) <= 4 and any(text.startswith(kw) for kw in simple_openers):
        return TaskCategory.SIMPLE_QUERY

    # Default to Complex Reasoning for broad strategy queries
    return TaskCategory.COMPLEX_REASONING


def calculate_cost_inr(
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    cached_input_tokens: int = 0,
) -> float:
    """Calculates model cost in Indian Rupees using registry pricing."""
    key = f"{provider}/{model}"
    cap = REGISTRY.get(key)
    if cap is None:
        # Default baseline Sarvam rates
        rate_in = 0.015 / 1000.0
        rate_cached = 0.005 / 1000.0
        rate_out = 0.060 / 1000.0
    else:
        rate_in = cap.cost_per_1k_input_inr / 1000.0
        rate_cached = cap.cost_per_1k_cached_input_inr / 1000.0
        rate_out = cap.cost_per_1k_output_inr / 1000.0

    net_cost = (
        (input_tokens * rate_in)
        + (cached_input_tokens * rate_cached)
        + (output_tokens * rate_out)
    )
    return round(net_cost, 6)


def route_founder_task(
    prompt: str,
    *,
    language: str = "en-IN",
    has_documents: bool = False,
    has_images: bool = False,
    image_count: int = 0,
    deliverables: Optional[List[str]] = None,
) -> RouteDecision:
    """
    Cost-Aware Model Router:
    Selects the least expensive suitable model without quality degradation.
    """
    category = classify_task(
        prompt,
        deliverables=deliverables,
        has_documents=has_documents,
        has_images=has_images,
        image_count=image_count,
        language=language,
    )

    # 0. Vision Tasks: Must route to a genuine vision-capable model
    if category in (
        TaskCategory.IMAGE_UNDERSTANDING,
        TaskCategory.IMAGE_DOCUMENT_ANALYSIS,
        TaskCategory.IMAGE_COMPARISON,
        TaskCategory.IMAGE_AND_TEXT_ANALYSIS,
        TaskCategory.IMAGE_CREATIVE_ANALYSIS,
        TaskCategory.IMAGE_CONTENT_GENERATION_BRIEF,
    ):
        from apps.llm.vision.service import VisionService
        from apps.llm.vision.base import VisionProviderUnavailable
        try:
            v_provider = VisionService.get_provider()
            provider = v_provider.name
            model = getattr(v_provider, "model", "gpt-4o")
        except VisionProviderUnavailable:
            provider = "unavailable"
            model = "none"

        in_tok = 1200 + (image_count * 800)
        out_tok = 800
        cost = calculate_cost_inr(provider, model, in_tok, out_tok) if provider not in ("unavailable", "simulated") else 0.0
        requires_agents = category in (
            TaskCategory.IMAGE_CREATIVE_ANALYSIS,
            TaskCategory.IMAGE_CONTENT_GENERATION_BRIEF,
            TaskCategory.IMAGE_AND_TEXT_ANALYSIS,
        )
        return RouteDecision(
            category=category,
            tier="strong",
            provider=provider,
            model=model,
            estimated_input_tokens=in_tok,
            estimated_output_tokens=out_tok,
            estimated_cost_inr=cost,
            reason=f"Multimodal {category.value.lower().replace('_', ' ')} routed to vision model ({provider}/{model}).",
            requires_agents=requires_agents,
            requires_retrieval=has_documents,
            requires_tools=["vision_processor"],
            is_vision=True,
        )

    # 0b. Creative Image Generation & Editing: Sarvam-105B reasoning + Image Generation specialist
    if category in (TaskCategory.IMAGE_GENERATION, TaskCategory.IMAGE_EDITING):
        from apps.llm.creative.service import ImageGenerationService
        from apps.llm.creative.base import ImageGenerationProviderUnavailable
        try:
            c_provider = ImageGenerationService.get_provider()
            c_pname = c_provider.name
            c_model = getattr(c_provider, "model", "dall-e-3")
        except ImageGenerationProviderUnavailable:
            c_pname = "unavailable"
            c_model = "none"

        in_tok, out_tok = 500, 300
        cost = 3.44 if c_pname == "openai" else 0.0
        return RouteDecision(
            category=category,
            tier="strong",
            provider="sarvam",
            model="sarvam-105b",
            estimated_input_tokens=in_tok,
            estimated_output_tokens=out_tok,
            estimated_cost_inr=cost,
            reason=f"Creative image task orchestrated via Sarvam-105B with {c_pname} image generator.",
            requires_agents=True,
            requires_retrieval=False,
            requires_tools=["image_generator"],
            is_vision=has_images,
        )

    # 0c. PowerPoint Presentation Generation: Sarvam-105B reasoning + python-pptx builder
    if category == TaskCategory.PRESENTATION_GENERATION:
        provider = "sarvam"
        model = "sarvam-105b"
        in_tok, out_tok = 1500, 1200
        cost = calculate_cost_inr(provider, model, in_tok, out_tok)
        return RouteDecision(
            category=category,
            tier="strong",
            provider=provider,
            model=model,
            estimated_input_tokens=in_tok,
            estimated_output_tokens=out_tok,
            estimated_cost_inr=cost,
            reason="Presentation deck generation orchestrated via Sarvam-105B with python-pptx builder.",
            requires_agents=True,
            requires_retrieval=has_documents,
            requires_tools=["pptx_builder"],
            is_vision=has_images,
        )

    is_indic = language in (
        "kn-IN", "kn", "te-IN", "te", "ta-IN", "ta", "hi-IN", "hi",
        "hi-Latn", "hinglish", "mr-IN", "mr", "bn-IN", "bn", "gu-IN", "gu",
        "ml-IN", "ml", "pa-IN", "pa", "or-IN", "or",
    )

    # 1. Simple query: Fast tier, minimal tokens, zero agents
    if category == TaskCategory.SIMPLE_QUERY:
        provider = "sarvam" if is_indic else "sarvam"
        model = "sarvam-2b" if is_indic else "sarvam-2b"
        in_tok, out_tok = 80, 150
        cost = calculate_cost_inr(provider, model, in_tok, out_tok)
        return RouteDecision(
            category=category,
            tier="fast",
            provider=provider,
            model=model,
            estimated_input_tokens=in_tok,
            estimated_output_tokens=out_tok,
            estimated_cost_inr=cost,
            reason="Simple conversational greeting or query routed to lightweight fast model.",
            requires_agents=False,
            requires_retrieval=False,
            requires_tools=[],
        )

    # 2. Document Q&A: Retrieval required, Sarvam-105B or strong tier
    if category == TaskCategory.DOCUMENT_QA:
        provider = "sarvam"
        model = "sarvam-105b"
        in_tok, out_tok = 1800, 800
        cost = calculate_cost_inr(provider, model, in_tok, out_tok)
        return RouteDecision(
            category=category,
            tier="strong",
            provider=provider,
            model=model,
            estimated_input_tokens=in_tok,
            estimated_output_tokens=out_tok,
            estimated_cost_inr=cost,
            reason="Document Question Answering requires semantic retrieval and grounded reading.",
            requires_agents=False,
            requires_retrieval=True,
            requires_tools=[],
        )

    # 3. Financial Analysis: Calculator tool + Sarvam-105B
    if category == TaskCategory.FINANCIAL_ANALYSIS:
        provider = "sarvam"
        model = "sarvam-105b"
        in_tok, out_tok = 900, 1200
        cost = calculate_cost_inr(provider, model, in_tok, out_tok)
        return RouteDecision(
            category=category,
            tier="strong",
            provider=provider,
            model=model,
            estimated_input_tokens=in_tok,
            estimated_output_tokens=out_tok,
            estimated_cost_inr=cost,
            reason="Financial analysis requires deterministic calculation tools and strict unit economics grounding.",
            requires_agents=True,
            requires_retrieval=True,
            requires_tools=["calculator", "financial_engine"],
        )

    # 3b. Data Analysis: Analysis tools + Sarvam-105B
    if category == TaskCategory.DATA_ANALYSIS:
        provider = "sarvam"
        model = "sarvam-105b"
        in_tok, out_tok = 1200, 1000
        cost = calculate_cost_inr(provider, model, in_tok, out_tok)
        return RouteDecision(
            category=category,
            tier="strong",
            provider=provider,
            model=model,
            estimated_input_tokens=in_tok,
            estimated_output_tokens=out_tok,
            estimated_cost_inr=cost,
            reason="Data analysis requires structured parsing and quantitative cohort/metric evaluation.",
            requires_agents=True,
            requires_retrieval=True,
            requires_tools=["data_parser", "calculator"],
        )

    # 3c. Code & Technical Analysis: Strong tier
    if category == TaskCategory.CODE_AND_TECHNICAL_ANALYSIS:
        provider = "sarvam"
        model = "sarvam-105b"
        in_tok, out_tok = 1000, 1500
        cost = calculate_cost_inr(provider, model, in_tok, out_tok)
        return RouteDecision(
            category=category,
            tier="strong",
            provider=provider,
            model=model,
            estimated_input_tokens=in_tok,
            estimated_output_tokens=out_tok,
            estimated_cost_inr=cost,
            reason="Technical architecture and code evaluation requires strong reasoning capabilities.",
            requires_agents=False,
            requires_retrieval=False,
            requires_tools=["code_analyzer"],
        )

    # 4. Multi-Step Mission: Agent workforce
    if category == TaskCategory.MULTI_STEP_MISSION:
        provider = "sarvam"
        model = "sarvam-105b"
        in_tok, out_tok = 2200, 2000
        cost = calculate_cost_inr(provider, model, in_tok, out_tok)
        return RouteDecision(
            category=category,
            tier="strong",
            provider=provider,
            model=model,
            estimated_input_tokens=in_tok,
            estimated_output_tokens=out_tok,
            estimated_cost_inr=cost,
            reason="Complex multi-deliverable mission requires agent coordination and Critic validation.",
            requires_agents=True,
            requires_retrieval=True,
            requires_tools=["calculator", "statutory_grounding"],
        )

    # 5. Default General & Indic: Sarvam-105B
    provider = "sarvam"
    model = "sarvam-105b"
    in_tok, out_tok = 600, 800
    cost = calculate_cost_inr(provider, model, in_tok, out_tok)
    return RouteDecision(
        category=category,
        tier="standard" if category in (TaskCategory.WRITING, TaskCategory.SUMMARISATION) else "strong",
        provider=provider,
        model=model,
        estimated_input_tokens=in_tok,
        estimated_output_tokens=out_tok,
        estimated_cost_inr=cost,
        reason=f"Task {category.value} routed to {model} for balanced quality and cost efficiency.",
        requires_agents=category in (TaskCategory.BUSINESS_RESEARCH, TaskCategory.LEGAL_RESEARCH),
        requires_retrieval=category in (TaskCategory.BUSINESS_RESEARCH, TaskCategory.LEGAL_RESEARCH),
        requires_tools=["statutory_grounding"] if category == TaskCategory.LEGAL_RESEARCH else [],
    )


# Alias
route_task = route_founder_task

