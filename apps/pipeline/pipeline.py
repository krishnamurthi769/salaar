"""The request pipeline.

Layers run in order and each one logs its decision. Three boundaries matter:

  * **Entitlement and cost** are checked before retrieval and before any agent runs,
    so an exhausted or runaway account cannot spend on work it cannot pay for.
  * **Retrieved content is quarantined** before it reaches a prompt. A document
    that contains instructions is not admitted as evidence at all.
  * **The answer is verified** against the evidence it was given, and the verdict is
    put on the wire, so uncertainty is visible rather than implied.
"""
from __future__ import annotations

import logging
import re
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from django.conf import settings

from apps.agents.services import reset_status, set_status
from apps.guardrails.service import Action, GuardService
from apps.llm.errors import LLMError
from apps.llm.router import ModelRouter
from apps.llm.usage import UsageRecord, estimate_tokens
from apps.llm.task_router import TaskCategory, calculate_cost_inr, route_founder_task
from apps.ops import metrics
from apps.pipeline import composer
from apps.pipeline.context import build_messages
from apps.pipeline.intent import analyze
from apps.pipeline.lookup import is_narrow_lookup
from apps.pipeline.planner import DEPTHS, build_plan

logger = logging.getLogger("salaar.pipeline")

Event = tuple[str, dict[str, Any]]


# ---- DEF-CC-036 (SIGN-18): a request is sized before any paid call ----------------------------------------------
def _request_too_large(needed: int, limit: int) -> str:
    """What the founder reads, and what the conversation stores, when a request is over the limit."""
    return (f"This request is too large to answer in one go: it would need about {needed:,} tokens, and the limit for "
            f"one request is {limit:,}. Ask about one part at a time, choose fewer specialists, or start a new "
            "conversation.")


def _specialist_tokens(*, workers, owner, goal: str, deliverables, evidence) -> int:
    """The specialists' share of a request before they run: each one's prompt as the orchestrator will build it from
    this evidence (memory and earlier findings are added at run time, so this is a floor), plus its output cap."""
    if not workers:
        return 0
    from apps.agents.workers import build_worker_messages, resolve_workers

    payload = [{"title": item.title, "source": item.source, "source_ref": item.source_ref,
                "as_of": item.source_date.date().isoformat() if item.source_date else None, "text": item.text}
               for item in (evidence or [])]
    state = {"goal": goal, "deliverables": deliverables, "evidence": payload, "memory": [], "worker_results": {}}
    total = 0
    for spec in resolve_workers(list(workers), owner=owner).values():
        prompt = "\n".join(m.text_content for m in build_worker_messages(spec, state))
        total += estimate_tokens(prompt) + int(spec.max_tokens or settings.AGENTS_WORKER_MAX_TOKENS)
    return total


def _estimate_request_tokens(*, messages, reply_cap: int, workers, owner, goal: str, deliverables, evidence) -> int:
    """Checkpoint 1: the whole request in tokens - the main reply's prompt as far as it is known before the
    specialists run, its output cap, and every specialist's prompt and output cap. Script-aware (DEF-CC-018)."""
    main = estimate_tokens("\n".join(m.text_content for m in messages)) + int(reply_cap or 0)
    return main + _specialist_tokens(workers=workers, owner=owner, goal=goal, deliverables=deliverables,
                                     evidence=evidence)


def _finish_timing(timing: dict, started: float, exec_id) -> dict:
    """Option A (SIGN-25): the measured timings of one answer, sent with its ending and logged as `answer_timing`."""
    timing = dict(timing, total_ms=round((time.monotonic() - started) * 1000, 1))
    logger.info("answer timing", extra={"event": "answer_timing", "execution_id": exec_id, **timing})
    return timing


def _wire_verdict(payload: dict) -> dict:
    """DEF-009-C (SIGN-24): what the browser receives of the answer check's result.

    A delivered answer's result is sent whole: its text is on screen anyway. A BLOCKED answer's result is sent without
    any of the answer's text - the unsupported and unsourced-money sentences become counts, and a note that quotes the
    answer loses its quote - so a blocked answer reaches the browser nowhere, not even in this event. The verdict and
    the block's causes are decided from the full result before this is called; this only shapes what is sent.
    """
    if payload.get("passed", True):
        return payload
    wire = dict(payload)
    wire["unsupported_count"] = len(payload.get("unsupported") or [])
    wire["unsupported"] = []
    wire["unsourced_money_count"] = len(payload.get("unsourced_money") or [])
    wire["unsourced_money"] = []
    quoted = re.compile(r':\s*"[^"]*"\s*$')
    wire["notes"] = [quoted.sub(".", note) for note in (payload.get("notes") or [])]
    return wire


def judge_applicability(evidence, business_context):
    """DEF-CC-055 (SIGN-42): the evidence applicability engine judges the knowledge library only.

    The founder's own attachments for this message (evidence with an `attachment_id`) are never judged: the engine's
    keyword rules (a city with "rent", "FSSAI", "kitchen") against a business guessed from the question dropped the
    very pages a founder asked about, and the answer then said the document did not mention them. Attachments pass
    through whole, after the library evidence, in their original order. Returns (assessment or None, evidence to use);
    the assessment, its directive line and its rejected list cover library evidence only.
    """
    from apps.knowledge.applicability import evaluate_evidence_applicability

    attached = [ev for ev in evidence if getattr(ev, "attachment_id", "")]
    library = [ev for ev in evidence if not getattr(ev, "attachment_id", "")]
    if not library:
        return None, list(evidence)
    assessment = evaluate_evidence_applicability(library, business_context)
    return assessment, assessment.applicable_evidence + assessment.partially_applicable_evidence + attached


#: DEF-CC-060 (SIGN-47, CC_TABLE_CHECK_SPEC.md T3): the Critic's findings that mean "a table could not be read", not
#: "figures contradict each other": nothing was compared.
UNREADABLE_TABLE_RULES = frozenset({"MALFORMED_JSON_TABLE", "TRUNCATED_MARKDOWN_TABLE"})


def _block_causes(answer_status, payload, critic_eval) -> tuple[list[str], list[str]]:
    """DEF-CC-030 (SIGN-10): why the release gate blocked, as (reason codes, one plain sentence per cause).

    Built only from what the gate already decided: the answer check's own status, its leak and scope findings, and
    the Critic's findings. It explains a block; it never decides one.
    """
    payload = payload or {}
    reasons: list[str] = []
    sentences: list[str] = []
    leaked = bool(payload.get("pii_leaks"))
    drifted = payload.get("scope_ok") is False
    if leaked:
        reasons.append("data_leak")
        sentences.append("SALAAR blocked this answer because it contained data that must not leave the system.")
    echoed = bool(payload.get("instructions_echoed"))
    if echoed:
        # DEF-CC-053 (SIGN-40): first, because it is what happened; any other failed check follows from the copy.
        reasons.append("instructions_echoed")
        sentences.append("SALAAR blocked this answer because it repeated SALAAR's own working instructions "
                         "instead of answering. Ask again.")
    if drifted:
        reasons.append("out_of_scope")
        sentences.append("SALAAR blocked this answer because it drifted outside what SALAAR covers.")
    contradicted = int(payload.get("contradicted_count") or 0)
    if contradicted:
        # DEF-CC-025 (SIGN-49): a money figure that the founder's documents give for something else.
        reasons.append("contradicted_figure")
        sentences.append(f"SALAAR blocked this answer because {contradicted} figure(s) in it differ from what your "
                         "documents state for the same thing.")
    money = list(payload.get("unsourced_money") or [])
    if money:
        # DEF-CC-032 (SIGN-13): money that no source states and no shown working produces.
        reasons.append("unsourced_money")
        sentences.append(f"SALAAR blocked this answer because {len(money)} money claim(s) appear in no source and "
                         "are not worked out from sourced figures.")
    if critic_eval is not None and not critic_eval.passed:
        findings = list(getattr(critic_eval, "findings", None) or [])
        financial = [f for f in findings if f.dimension == "financial" and f.severity == "ERROR"]
        if financial and all(getattr(f, "issue", "") in UNREADABLE_TABLE_RULES for f in financial):
            # DEF-CC-060: only unreadable tables failed; nothing was compared, so no figures "contradict".
            reasons.append("unreadable_table")
            sentences.append("SALAAR held this answer back because a budget table in it could not be read, so its "
                             "figures could not be checked.")
        elif financial:
            reasons.append("mathematical_contradiction")
            sentences.append(f"SALAAR blocked this answer because {len(financial)} financial check(s) failed: "
                             "the figures contradict each other.")
        else:
            reasons.append("invariant_violation")
            sentences.append(f"SALAAR blocked this answer because {len(findings)} of the Critic's checks failed."
                             if findings else "SALAAR blocked this answer because the Critic's checks failed.")
    # Only when the ratio rule itself blocked; older payloads without the flag fall back to the previous behaviour.
    if (answer_status == "BLOCK" and not leaked and not drifted and not echoed
            and payload.get("faithfulness_blocked", not money)):
        checked = payload.get("checked") or 0
        unsupported = payload.get("unsupported_count", len(payload.get("unsupported") or []))
        reasons.append("unsupported_claims")
        sentences.append(f"SALAAR blocked this answer because {unsupported} of its {checked} checked claims are not "
                         "supported by the sources it was given.")
    if not reasons:
        reasons.append("verification_failed")
        sentences.append("SALAAR blocked this answer because it did not pass verification.")
    return reasons, sentences


class ChatPipeline:
    def __init__(self, *, guard: GuardService | None = None,
                 router: ModelRouter | None = None, retriever=None,
                 orchestrator=None, agents_enabled: bool | None = None,
                 metering_enabled: bool | None = None,
                 persist_enabled: bool | None = None,
                 verify_enabled: bool | None = None,
                 cost_guard=None,
                 server_buffer_financials: bool | None = None) -> None:
        self.guard = guard or GuardService()
        self.router = router or ModelRouter()
        self.retriever = retriever
        self.orchestrator = orchestrator
        self.agents_enabled = settings.AGENTS_ENABLED if agents_enabled is None else agents_enabled
        self.metering_enabled = settings.METERING_ENABLED if metering_enabled is None else metering_enabled
        self.persist_enabled = settings.PERSIST_CONVERSATIONS if persist_enabled is None else persist_enabled
        self.verify_enabled = settings.OUTPUT_VERIFICATION_ENABLED if verify_enabled is None else verify_enabled
        self._cost_guard = cost_guard
        import os
        from apps.core.errors import SecurityConfigurationError
        if server_buffer_financials is False or os.environ.get("SALAAR_DISABLE_RELEASE_GATE") == "1":
            raise SecurityConfigurationError("Bypassing the mandatory server-side financial release gate is strictly prohibited.")
        self.server_buffer_financials = True

    # -- collaborators -----------------------------------------------------
    def _retrieve(self, query: str, owner):
        if owner is None:
            return None
        if self.retriever is not None:
            return self.retriever(query=query, owner=owner)
        from apps.knowledge.retrieval import retrieve

        return retrieve(query=query, owner=owner)

    def _orchestrator(self):
        if self.orchestrator is not None:
            return self.orchestrator
        from apps.agents.orchestrator import AgentOrchestrator

        self.orchestrator = AgentOrchestrator(router=self.router)
        return self.orchestrator

    def _cost(self):
        if self._cost_guard is None:
            from apps.ops.cost import CostGuard

            self._cost_guard = CostGuard()
        return self._cost_guard

    # -- public ------------------------------------------------------------
    def run(self, text: str, **kwargs) -> Iterator[Event]:
        """Run one turn (`_run_turn`).

        DEF-CC-012 (SIGN-49): however the turn ends - an answer, a block, an error, a clarifying question, or the
        founder's Stop (the stream closed mid-run) - the account's agents are left idle, so the wall never shows an
        agent "working" on a turn that is over. The answer and block paths already reset them; this covers the rest.
        """
        try:
            yield from self._run_turn(text, **kwargs)
        except GeneratorExit:
            # DEF-CC-067 (SIGN-49): Stop before the answer was being written (while the specialists worked) saved
            # nothing, so after a reload the question stood alone. The writing-phase Stop already saves this note;
            # here it is saved only when the turn's question still has no reply.
            self._note_unanswered_stop(kwargs.get("conversation"))
            raise
        finally:
            owner = kwargs.get("owner")
            if owner is not None and self.agents_enabled:
                try:
                    reset_status(owner)
                except Exception as exc:          # never let the clean-up hide what really happened
                    logger.warning("agent status not reset", extra={"event": "agent_reset_failed",
                                                                    "error": type(exc).__name__})

    def _note_unanswered_stop(self, conversation) -> None:
        """DEF-CC-067: the same "Stopped by you" note the writing-phase Stop saves, when the last message is still the
        founder's question. Never raises: a failed note must not hide the Stop itself."""
        if not (self.persist_enabled and conversation is not None):
            return
        try:
            last = conversation.messages.filter(replaced_at__isnull=True).order_by("-seq").first()
            if last is not None and last.role == "user":
                self._persist_assistant(conversation, "[GENERATION INTERRUPTED - EXECUTION stopped]: Stopped by you.")
        except Exception as exc:
            logger.warning("stop note not saved", extra={"event": "stop_note_failed", "error": type(exc).__name__})

    def _run_turn(self, text: str, *, owner=None, conversation=None,
            correlation_id: str | None = None,
            only_agents: list[str] | None = None,
            depth: str | None = None,
            language: str | None = None,
            skip_clarify: bool = False,
            attachments: list | None = None,
            idem_key: str | None = None,
            regenerate_question=None,
            edit_of=None,
            server_buffer_financials: bool | None = None,
            link_attachments: list | None = None) -> Iterator[Event]:
        """Run one turn.

        `skip_clarify` exists for missions. In a conversation, stopping to ask one better
        question is the right move — the person is there to answer it. A mission is a batch
        job: it already stated its objective, and asking a follow-up into the void produces
        a draft that says "could you tell me more?" instead of a plan.
        """
        started = time.monotonic()
        import os, hashlib, uuid
        from apps.core.errors import SecurityConfigurationError
        if server_buffer_financials is False or os.environ.get("SALAAR_DISABLE_RELEASE_GATE") == "1":
            raise SecurityConfigurationError("Bypassing the mandatory server-side financial release gate is strictly prohibited.")
        exec_id = str(correlation_id or (conversation.id if conversation else None) or f"exec-{uuid.uuid4().hex[:12]}")
        # DEF-CC-018 (SIGN-15): a fresh record of every model call this request makes (composer and agents share the
        # router), with the provider that served it. Only its real-provider calls are charged.
        # A router without a record (a duck-typed test double) contributes nothing billable: the safe direction.
        start_record = getattr(self.router, "start_usage_record", None)
        usage_record = start_record() if callable(start_record) else UsageRecord()

        # Layer 01/02 — guardrails. Nothing downstream runs if this refuses.
        guard = self.guard.screen(text)
        metrics.record_event("guardrail", action=guard.action.value)
        logger.info("guardrail", extra={
            "event": "layer_guardrail", "action": guard.action.value,
            "scope_confidence": round(guard.scope.confidence, 2),
            "pii": ",".join(guard.pii.kinds),
        })
        if guard.action is not Action.ALLOW:
            ref_payload = composer.refusal(guard)
            ref_payload["execution_id"] = exec_id
            yield ("refusal", ref_payload)
            yield ("done", {"status": "refused", "execution_id": exec_id})
            return

        user_message = None
        # Read the conversation BEFORE appending this turn, so the history is genuinely
        # what came before and the current question is not sent twice.
        prior_turns: list[dict] = []
        if self.persist_enabled and conversation is not None:
            from django.db import transaction

            from apps.conversations.services import (
                STALE_MESSAGE, StaleConversation, append_message, history, replace_for_edit, replace_for_regenerate)

            try:
                with transaction.atomic():
                    # Item 5 (SIGN-29): an edit or a regenerate replaces the old messages when the new answer starts
                    # (D2 a), in the transaction that stores the new question - and only once the screen allowed it.
                    if regenerate_question is not None:
                        replace_for_regenerate(conversation=conversation, question=regenerate_question)
                    elif edit_of is not None:
                        replace_for_edit(conversation=conversation, question=edit_of)
                    # Replaced messages are never history, and a regenerated question is not sent twice.
                    prior_turns = [
                        {"role": m.role, "content": m.content}
                        for m in history(conversation)
                        if regenerate_question is None or m.pk != regenerate_question.pk
                    ]
                    user_message = regenerate_question if regenerate_question is not None else append_message(
                        conversation=conversation, role="user", content=text, replaces=edit_of)
                    if edit_of is not None:
                        # Item 6 (SIGN-30, D1 a): the edited question keeps the files the original was sent with.
                        from apps.conversations.models import ConversationAttachment
                        ConversationAttachment.objects.filter(message=edit_of).update(message=user_message)
            except StaleConversation:
                yield ("error", {"code": "conversation_changed", "message": STALE_MESSAGE, "retryable": False,
                                 "execution_id": exec_id})
                yield ("done", {"status": "failed", "execution_id": exec_id})
                return
            # The live page learns the stored question's id, so it can offer Edit and Regenerate on it.
            yield ("question", {"question_id": str(user_message.id), "edited": edit_of is not None,
                                "execution_id": exec_id})
            # DEF-CC-008: the files the person sent WITH this message belong to it, so a
            # restored thread shows them on the right turn. Only files explicitly attached to
            # this send are passed here (never ones inherited from earlier turns), and a file
            # already tied to an earlier message is never re-pointed.
            if link_attachments:
                from apps.conversations.models import ConversationAttachment
                # DEF-CC-051 (SIGN-46): the order the founder picked them in (the send keeps it) is kept as `position`.
                for position, att in enumerate(link_attachments, start=1):
                    ConversationAttachment.objects.filter(
                        id=att.id,
                        conversation=conversation,
                        message__isnull=True,
                    ).update(message=user_message, position=position)

        # Attachment classification: direct argument or retrieve from active conversation
        effective_attachments = list(attachments or [])
        if not effective_attachments and conversation:
            try:
                # Item 6 (SIGN-30, D2 a): only files sent with a live question - what the conversation shows.
                effective_attachments = list(conversation.attachments.filter(
                    message__isnull=False, message__replaced_at__isnull=True))
            except Exception:
                effective_attachments = []

        def _check_is_image(att) -> bool:
            if getattr(att, "is_image", False):
                return True
            ct = getattr(att, "content_type", "") or ""
            fn = getattr(att, "filename", "") or ""
            return ct.startswith("image/") or Path(fn).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")

        image_attachments = [a for a in effective_attachments if _check_is_image(a)]
        doc_attachments = [a for a in effective_attachments if not _check_is_image(a)]
        has_images = bool(image_attachments)
        image_count = len(image_attachments)

        if has_images or doc_attachments:
            yield ("lifecycle", {"stage": "PROCESSING_ATTACHMENTS", "status": "completed", "execution_id": exec_id,
                                 "message": f"Verified {len(effective_attachments)} attachment(s) ({image_count} visual)"})

        # DEF-CC-039: a document with no readable text (a scan: chat uploads run no OCR) used to be
        # dropped silently, and a paid answer said no document had been provided. Name it instead.
        from apps.pipeline.context import attachment_readability
        # Item 8 (SIGN-46): a scanned PDF (no readable page) is read with Sarvam Document AI, once; its pages are
        # kept on the file, so later questions reuse them. A failure leaves it unreadable, as before (DEF-CC-039).
        sarvam_key = (getattr(settings, "LLM_PROVIDERS", {}).get("sarvam") or {}).get("api_key", "")
        if doc_attachments and sarvam_key and getattr(settings, "SARVAM_DOC_AI_ENABLED", False):
            from apps.knowledge.sarvam_parse import ParseError, parse_pdf
            for att in doc_attachments:
                readable, parts = attachment_readability(att)
                if readable or not (att.filename or "").lower().endswith(".pdf"):
                    continue
                cap = int(getattr(settings, "SARVAM_PARSE_MAX_PAGES", 20))
                n = min(parts, cap)
                yield ("lifecycle", {"stage": "PROCESSING_ATTACHMENTS", "status": "running", "step": "reading_scan",
                                     "message": f"Reading your scanned file ({n} page{'s' if n != 1 else ''})…",
                                     "execution_id": exec_id})
                try:
                    with att.file.open("rb") as fh:
                        data = fh.read()
                    read = parse_pdf(data, filename=att.filename, api_key=sarvam_key, max_pages=cap)
                except (ParseError, OSError, ValueError) as exc:
                    logger.info("scan not read", extra={"event": "ocr_parse_failed", "reason": str(exc)[:80]})
                    continue
                segments = [{"text": text, "index": i, "method": "sarvam_parse", "page": page,
                             "confidence": None, "needs_ocr": False} for i, (page, text) in enumerate(read["pages"])]
                for page in range(read["sent"] + 1, read["total"] + 1):     # past the cap: said, never hidden
                    segments.append({"text": "", "index": len(segments), "method": "pdf_ocr_needed", "page": page,
                                     "confidence": 0.0, "needs_ocr": True})
                att.segments = segments
                att.extracted_text = "\n\n".join(f"--- Page {page} ---\n{text}" for page, text in read["pages"])
                att.save(update_fields=["segments", "extracted_text"])
        unreadable_files = [a.filename for a in doc_attachments if attachment_readability(a)[0] == 0]
        if attachments and doc_attachments and not has_images and len(unreadable_files) == len(doc_attachments):
            # Nothing attached to this message can be read: stop before any model call, with no charge.
            names = ", ".join(f"'{name}'" for name in unreadable_files)
            one = len(unreadable_files) == 1
            message = (
                f"I can't read {names}: {'it has' if one else 'they have'} no text in "
                f"{'it' if one else 'them'} (a scan or pictures of pages), and SALAAR could not read its pages this time. "
                "Upload the original document (Word, Excel, or a PDF saved from it), or paste the text."
            )
            logger.info("document unreadable", extra={"event": "document_unreadable",
                                                      "files": len(unreadable_files)})
            metrics.record_event("document_unreadable")
            yield ("error", {"code": "document_unreadable", "message": message, "retryable": False,
                             "files": unreadable_files, "execution_id": exec_id})
            self._persist_assistant(conversation, message)
            yield ("done", {"status": "unreadable", "execution_id": exec_id})
            return
        if unreadable_files:
            names = ", ".join(f"'{name}'" for name in unreadable_files)
            it = "it" if len(unreadable_files) == 1 else "them"
            yield ("warning", {
                "code": "document_unreadable",
                "message": f"Could not read {names}: no text in {it} (a scan or pictures of pages). "
                           f"This answer does not use {it}.",
                "files": unreadable_files,
            })

        # If the previous assistant turn was a clarification, this message is the answer
        # to it. Asking again would loop.
        answered_clarification = bool(prior_turns) and prior_turns[-1].get("role") == "assistant"
        intent = analyze(guard.sanitized_text,
                         answered_clarification=answered_clarification,
                         language=language,
                         prior_turns=prior_turns)

        # Attachments override clarify/greet so questions with files are answered directly
        plan_mode = "answer" if (has_images or doc_attachments) else ("clarify" if intent.needs_clarification else "answer")
        plan = build_plan(intent, max_tokens=settings.CHAT_DEFAULT_MAX_TOKENS,
                          mode=plan_mode,
                          only_agents=only_agents, depth=depth)

        # For pure image analysis & visual collateral workflows, ground in visual attachments
        # rather than pulling unrelated knowledge base documents
        if has_images and not doc_attachments and not any(kw in guard.sanitized_text.lower() for kw in ("knowledge base", "my document", "uploaded doc", "from documents")):
            plan.retrieval = False

        logger.info("plan", extra={
            "event": "layer_plan", "mode": plan.mode, "tier": plan.tier,
            "agents": ",".join(plan.agents),
        })
        if plan.mode == "greet" and not (has_images or doc_attachments):
            # No model call: an opener costs nothing and answers instantly.
            payload = composer.greet(intent, name=getattr(owner, "full_name", "") or "")
            yield ("clarify", payload)
            self._persist_assistant(conversation, payload.get("message", ""))
            yield ("done", {"status": "greet"})
            return

        if plan.mode == "clarify" and not skip_clarify and not (has_images or doc_attachments):
            payload = composer.clarify(intent)
            yield ("clarify", payload)
            self._persist_assistant(conversation, payload.get("message", ""))
            yield ("done", {"status": "clarify"})
            return

        # Layer 03 — entitlement and cost. Before retrieval, before agents.
        if owner is not None:
            gate = self._admission(owner)
            if gate is not None:
                metrics.record_event("admission_blocked", code=gate["code"])
                yield ("limit", gate)
                yield ("done", {"status": "limit"})
                return

        # Accurate document grounding check: actual uploaded files or explicit document queries
        has_actual_documents = bool(doc_attachments) or any(
            kw in guard.sanitized_text.lower() for kw in (
                "uploaded doc", "my document", "attached file", "the pdf",
                "the spreadsheet", "according to the doc", "from documents"
            )
        )
        route = route_founder_task(
            guard.sanitized_text,
            language=intent.language,
            has_documents=has_actual_documents,
            has_images=has_images,
            image_count=image_count,
            deliverables=intent.deliverables,
        )

        # DEF-CC-041 (owner-approved 2026-11-17): a narrow question about an attached document ("What's my monthly
        # rent?") gets the `lookup` answer shape, and (Part B) no specialists, as the router's
        # `requires_agents=False` for DOCUMENT_QA already says. Never over a depth the founder chose, never
        # without a document. The verification gate is untouched: this only changes what the model is asked for.
        lookup = (route.category == TaskCategory.DOCUMENT_QA and bool(doc_attachments) and depth is None
                  and is_narrow_lookup(guard.sanitized_text))
        if lookup:
            plan.depth = "lookup"
            plan.max_tokens = DEPTHS["lookup"]["max_tokens"]
            plan.agents = []   # Part B: the plan must not announce a specialist that will not run
            # Command Centre item 3 (SIGN-23): shown to the founder as "SALAAR's planner: ...", in plain English.
            plan.reason = ("You asked for one detail from your document, so SALAAR read it directly. "
                           "No specialists were needed.")

        if has_images and route.provider == "unavailable":
            yield ("error", {
                "code": "vision_unavailable",
                "message": (
                    "No vision-capable AI model is currently configured to analyse images. "
                    "Please configure a vision provider or connect an API key with vision support."
                ),
                "retryable": False,
            })
            yield ("done", {"status": "failed"})
            return

        if route.category.value == "IMAGE_CREATIVE_ANALYSIS":
            plan.agents = ["marketing"]
        elif route.category.value == "IMAGE_DOCUMENT_ANALYSIS":
            plan.agents = ["analysis"]
        elif route.category.value == "IMAGE_AND_TEXT_ANALYSIS":
            plan.agents = ["retrieval"]

        yield ("lifecycle", {"stage": "AGENT_SELECTION", "status": "completed", "execution_id": exec_id,
                             "message": f"Selected model: {route.provider}/{route.model} ({route.category.value})"})

        eng_data = self._engine_payload(plan)
        eng_data["execution_id"] = exec_id
        yield ("engine", eng_data)
        yield ("plan", {
            "mode": plan.mode, "tier": plan.tier, "retrieval": plan.retrieval,
            "agents": plan.agents, "reason": plan.reason,
            "task_category": route.category.value,
            "provider": route.provider,
            "model": route.model,
            "estimated_cost_inr": route.estimated_cost_inr,
            "estimated_tokens": route.estimated_input_tokens + route.estimated_output_tokens,
            "is_vision": route.is_vision,
            "execution_id": exec_id,
        })

        # Layer 04 — retrieval, then quarantine before anything is prompted.
        evidence: list = []
        as_of = None
        quarantined: list[str] = []

        # Admitting document attachments into conversation evidence via structured segment retrieval
        att_evidence = []
        if doc_attachments:
            from apps.knowledge.attachment_retrieval import retrieve_attachment_segments
            att_evidence = retrieve_attachment_segments(
                attachments=doc_attachments,
                query=guard.sanitized_text,
                top_k=settings.KNOWLEDGE_TOP_K * 2,
            )
            evidence.extend(att_evidence)
            for ev in att_evidence:
                yield ("citation", ev.citation())

        # Structured Visual Findings Extraction & Evidence Quarantine
        vision_analysis = None
        if has_images:
            from apps.llm.vision.service import VisionService
            from apps.llm.vision.base import VisionError, VisionProviderUnavailable
            yield ("lifecycle", {
                "stage": "VISION_ANALYSIS", "status": "running",
                "message": f"Analyzing {image_count} image(s) for visual content ({route.provider}/{route.model})"
            })
            try:
                vision_analysis = VisionService.analyze(
                    image_attachments,
                    prompt=guard.sanitized_text,
                    task=route.category.value,
                    language=intent.language,
                )
            except VisionProviderUnavailable as exc:
                yield ("error", {
                    "code": "VISION_PROVIDER_UNAVAILABLE",
                    "message": str(exc),
                    "retryable": False,
                })
                yield ("done", {"status": "failed"})
                return
            except VisionError as exc:
                yield ("error", {
                    "code": exc.code,
                    "message": f"Visual analysis failed: {exc.message}",
                    "retryable": exc.retryable,
                })
                yield ("done", {"status": "failed"})
                return

            yield ("lifecycle", {
                "stage": "VISION_ANALYSIS", "status": "completed",
                "message": f"Visual analysis completed ({len(vision_analysis.findings)} findings extracted)"
            })

            from apps.knowledge.retrieval import Evidence
            for finding in vision_analysis.findings:
                evidence.append(Evidence(
                    chunk_id=f"vis-{finding.image_id}",
                    document_id=finding.image_id,
                    title=f"Image #{finding.image_order} ({finding.image_type}): {finding.main_subject}",
                    source=f"Visual Evidence: {finding.image_type.title()}",
                    source_ref=f"Attachment: {finding.filename}",
                    source_date=None,
                    score=1.0,
                    text=finding.evidence_summary,
                ))
                yield ("citation", {
                    "title": f"Image #{finding.image_order}: {finding.filename}",
                    "source": f"Visual Evidence: {finding.image_type}",
                    "text": finding.evidence_summary[:300],
                })

        if plan.retrieval:
            # Retrieval is an enhancement, not a prerequisite. If the index is unreachable
            # or the embedder is misconfigured, answer from the model and say plainly that
            # the documents could not be searched — never fail the request. A search
            # outage becoming an answer outage is how one broken setting took down four
            # features at once.
            try:
                result = self._retrieve(guard.sanitized_text, owner)
            except Exception as exc:  # noqa: BLE001 - any search failure degrades the same way
                logger.warning("retrieval unavailable", extra={
                    "event": "retrieval_unavailable", "error": str(exc)[:200]})
                metrics.record_event("retrieval", kept=0, dropped=0, failed=1)
                result = None
                yield ("warning", {
                    "code": "retrieval_unavailable",
                    "message": "Your documents could not be searched for this answer.",
                })
            if result is not None:
                quarantine = self.guard.quarantine(result.evidence)
                evidence = evidence + quarantine.kept
                quarantined = quarantine.findings
                from django.utils import timezone as dj_tz
                dates = [
                    dj_tz.make_aware(item.source_date, dj_tz.get_current_timezone())
                    if dj_tz.is_naive(item.source_date) else item.source_date
                    for item in evidence if item.source_date
                ]
                as_of = max(dates, default=None)
                metrics.record_event("retrieval", kept=len(evidence), dropped=len(quarantine.dropped))
                for item in evidence:
                    yield ("citation", item.citation())
                if not evidence:
                    yield ("citation", {"none": True, "message": "No company sources matched."})
                if quarantined:
                    yield ("verification", {
                        "stage": "evidence",
                        "quarantined": [getattr(d, "title", "document") for d in quarantined],
                        "quarantined_count": len(quarantined),
                        "message": (
                            f"{len(quarantined)} source(s) were excluded because they contained "
                            "instructions rather than verifiable information."
                        ),
                    })

        # Phase 06.3.7: Evidence Applicability Engine (Layer 04.5)
        applicability_assessment = None
        if getattr(intent, "business_context", None) and evidence:
            applicability_assessment, evidence = judge_applicability(evidence, intent.business_context)
            if applicability_assessment and applicability_assessment.rejected_evidence:
                yield ("verification", {
                    "stage": "evidence_applicability",
                    "rejected_count": len(applicability_assessment.rejected_evidence),
                    "rejected_titles": [ev.title for ev, _ in applicability_assessment.rejected_evidence],
                    "message": f"Excluded {len(applicability_assessment.rejected_evidence)} irrelevant document(s) not applicable to {intent.business_context.subtype}.",
                })

        # DEF-CC-036 (SIGN-18), checkpoint 1: size the whole request BEFORE any paid call - the main reply's prompt
        # as far as it is known now (question, history, evidence, the depth directive and the document context), its
        # output cap, and each planned specialist's prompt and output cap. Over the limit: no model is called at all.
        request_limit = int(settings.CHAT_MAX_TOKENS_PER_REQUEST)
        runs_specialists = self.agents_enabled and owner is not None and not lookup
        from apps.pipeline.language import SUPPORTED as _LANGS
        from apps.pipeline.language import directive as _language_rule

        early_directive = DEPTHS.get(plan.depth, {}).get("directive", "")
        if doc_attachments and att_evidence:
            from apps.knowledge.attachment_retrieval import build_multi_document_context

            early_directive = f"{early_directive}\n\n{build_multi_document_context(att_evidence, query=guard.sanitized_text)}"
        estimated_request = _estimate_request_tokens(
            messages=build_messages(question=guard.sanitized_text, evidence=evidence, history=prior_turns,
                                    directive=early_directive,
                                    language=_language_rule(_LANGS.get(intent.language, _LANGS["en-IN"])),
                                    unreadable=unreadable_files),
            reply_cap=plan.max_tokens, workers=plan.agents if runs_specialists else [], owner=owner,
            goal=guard.sanitized_text, deliverables=intent.deliverables, evidence=evidence)
        if estimated_request > request_limit:
            yield from self._refuse_too_large(conversation, estimated_request, request_limit, exec_id)
            return

        # Layer 05 — the agent workforce.
        agent_status = "skipped"
        agent_summary = ""
        agent_run_id = None
        agent_tokens = 0
        # DEF-CC-041 Part B: a narrow document lookup runs no specialists (agent_status stays "skipped").
        if self.agents_enabled and owner is not None and not lookup:
            orchestrator = self._orchestrator()
            try:
                for event, data in orchestrator.run(
                    owner=owner, goal=guard.sanitized_text, workers=plan.agents,
                    deliverables=intent.deliverables, evidence=evidence,
                    correlation_id=correlation_id, message=user_message,
                    language=getattr(intent, "language", "") or "",
                ):
                    if event == "run":
                        agent_run_id = data.get("run_id")
                    elif event == "step":
                        # Keep the account's agents in step with the run, so the wall
                        # tells the truth about who is working.
                        if owner is not None and self.agents_enabled:
                            set_status(owner, worker=data.get("node"),
                                       status=("working" if data.get("status") == "running"
                                               else "idle"),
                                       activity=data.get("label", ""))
                        yield ("step", data)
                    elif event == "result":
                        agent_status = data.get("status", "failed")
                        agent_summary = data.get("summary", "")
                        agent_tokens = int(data.get("tokens_used", 0) or 0)
                        if data.get("error"):
                            yield ("step", {"node": "run", "status": data["status"],
                                            "error": data["error"]})
            except Exception as exc:  # noqa: BLE001 - degrade, but say so
                logger.warning("orchestration unavailable", extra={"event": "agents_error"})
                agent_status = "failed"
                yield ("step", {"node": "run", "status": "failed", "error": str(exc)})

        # Creative Specialist Execution: Presentations & Image Generation (Phase 06.3.3)
        pptx_artifact = None
        if route.category == TaskCategory.PRESENTATION_GENERATION:
            from apps.llm.presentation.service import PresentationService
            yield ("lifecycle", {
                "stage": "PRESENTATION_GENERATION", "status": "running",
                "message": "Generating structured PowerPoint presentation via python-pptx"
            })
            try:
                is_brand_context = False
                if has_images and vision_analysis and vision_analysis.findings:
                    # Check if findings describe SALAAR brand collateral / posters
                    for f in vision_analysis.findings:
                        f_text = f"{f.main_subject} {f.key_message} {' '.join(getattr(f, 'visible_text', []))}".lower()
                        if "salaar" in f_text or "sarvam" in f_text or "break-even" in f_text or "workforce" in f_text or "poster" in f_text:
                            is_brand_context = True
                            break

                if is_brand_context or (has_images and vision_analysis and "pitch" in guard.sanitized_text.lower()):
                    pptx_artifact = PresentationService.create_grounded_brand_pitch_deck(
                        vision_analysis.findings if vision_analysis else [],
                        conversation_id=str(conversation.id) if conversation else None,
                        owner_id=str(owner.id) if owner else None,
                    )
                elif has_images and vision_analysis and vision_analysis.findings:
                    pptx_artifact = PresentationService.create_slides_from_images(
                        vision_analysis.findings,
                        title="Visual Brand & Strategy Deck",
                        conversation_id=str(conversation.id) if conversation else None,
                        owner_id=str(owner.id) if owner else None,
                    )
                else:
                    # DEF-CC-071 (SIGN-49): with no pictures to build from, the only decks on offer were fixed
                    # templates: SALAAR's own "Starto India" investor deck (for any request that said "pitch") or a
                    # "Q3 2026 Business Review" with invented revenue and burn figures. Neither is about the person's
                    # request, and its figures were never checked. No deck is attached; the answer itself gives the
                    # slide-by-slide content. (A deck built from the person's own content is a recorded follow-up.)
                    logger.info("deck not built", extra={"event": "deck_not_built", "reason": "no_grounded_content"})
                if pptx_artifact is not None:
                    yield ("lifecycle", {
                        "stage": "PRESENTATION_GENERATION", "status": "completed",
                        "message": f"Generated {pptx_artifact.slide_count}-slide deck ({pptx_artifact.filename})"
                    })
                    # Deliverable release is gated through Critic verification below
                    agent_summary += (
                        f"\n[PRESENTATION ARTIFACT STAGED]: {pptx_artifact.title}\n"
                        f"Slide Count: {pptx_artifact.slide_count}\n"
                        f"Download Link: {pptx_artifact.download_url}\n"
                        f"Outline: {', '.join(pptx_artifact.outline)}\n"
                    )
                else:
                    yield ("lifecycle", {
                        "stage": "PRESENTATION_GENERATION", "status": "completed",
                        "message": "Writing the slide-by-slide content in the answer",
                    })
            except Exception as p_exc:
                logger.error("Presentation generation error: %s", p_exc)
                yield ("warning", {"code": "pptx_generation_failed", "message": f"Could not generate PowerPoint: {p_exc}"})

        creative_image_artifact = None
        if route.category in (TaskCategory.IMAGE_GENERATION, TaskCategory.IMAGE_EDITING):
            from apps.llm.creative.service import ImageGenerationService
            from apps.llm.creative.base import ImageGenerationError, ImageGenerationProviderUnavailable
            yield ("lifecycle", {
                "stage": "IMAGE_GENERATION", "status": "running",
                "message": "Executing creative visual generation via Creative Studio specialist"
            })
            try:
                if route.category == TaskCategory.IMAGE_EDITING and image_attachments:
                    img_bytes = image_attachments[0].file.read()
                    image_attachments[0].file.seek(0)
                    creative_image_artifact = ImageGenerationService.edit(
                        img_bytes,
                        guard.sanitized_text,
                        conversation_id=str(conversation.id) if conversation else None,
                        owner_id=str(owner.id) if owner else None,
                    )
                else:
                    creative_image_artifact = ImageGenerationService.generate(
                        guard.sanitized_text,
                        conversation_id=str(conversation.id) if conversation else None,
                        owner_id=str(owner.id) if owner else None,
                    )
                yield ("lifecycle", {
                    "stage": "IMAGE_GENERATION", "status": "completed",
                    "message": f"Generated visual asset ({creative_image_artifact.filename})"
                })
                # Deliverable release is gated through Critic verification below
                agent_summary += (
                    f"\n[IMAGE ARTIFACT STAGED]: {creative_image_artifact.filename}\n"
                    f"URL: {creative_image_artifact.url}\n"
                    f"Dimensions: {creative_image_artifact.width}x{creative_image_artifact.height}\n"
                )
            except ImageGenerationProviderUnavailable as ig_exc:
                yield ("error", {
                    "code": "IMAGE_GENERATION_PROVIDER_UNAVAILABLE",
                    "message": str(ig_exc),
                    "retryable": False,
                })
                yield ("done", {"status": "failed"})
                return
            except ImageGenerationError as ig_exc:
                yield ("error", {
                    "code": ig_exc.code,
                    "message": f"Creative image generation failed: {ig_exc.message}",
                    "retryable": ig_exc.retryable,
                })
                yield ("done", {"status": "failed"})
                return

        # Layer 08 — compose and stream.
        from apps.pipeline.language import SUPPORTED
        from apps.pipeline.language import directive as language_rule

        language_directive = language_rule(
            SUPPORTED.get(intent.language, SUPPORTED["en-IN"]))

        image_parts = []
        if has_images:
            import base64
            for img in image_attachments:
                try:
                    raw = img.file.read()
                    b64 = base64.b64encode(raw).decode("ascii")
                    data_uri = f"data:{img.content_type};base64,{b64}"
                    image_parts.append({
                        "type": "image_url",
                        "image_url": {"url": data_uri},
                    })
                    img.file.seek(0)
                except Exception as exc:
                    logger.warning("Error reading attachment file: %s", exc)

        send_image_parts = image_parts if (has_images and route.provider in ("openai", "fake", "simulated")) else None

        # Append applicability guidance to ensure Sarvam does not hallucinate
        effective_directive = DEPTHS.get(plan.depth, {}).get("directive", "")
        if applicability_assessment and applicability_assessment.guidance_for_reasoning:
            effective_directive = f"{effective_directive}\n\n[CRITICAL EVIDENCE GUIDANCE]:\n{applicability_assessment.guidance_for_reasoning}".strip()

        if doc_attachments and att_evidence:
            from apps.knowledge.attachment_retrieval import build_multi_document_context
            doc_ctx = build_multi_document_context(att_evidence, query=guard.sanitized_text)
            if doc_ctx:
                effective_directive = f"{effective_directive}\n\n{doc_ctx}".strip()

        structured_plan = None
        # DEF-CC-079 (SIGN-49): the template launch plan (a fixed split by business type, a modelled 90-day cash flow and
        # a modelled monthly burn) was laid over EVERY question that named an amount, as "AUTHORITATIVE ... you MUST
        # reproduce", so a person's own prices and costs were overridden ("your fixed running costs are Rs 22,500, not
        # Rs 70,000") and answers that kept them were held back. It is for launch-budget questions only: never when the
        # person gave their own operating figures, which the specialists then work from.
        from apps.pipeline.intent import own_operating_figures
        own_figures = own_operating_figures(f"{intent.goal} {guard.sanitized_text}")
        if own_figures:
            logger.info("launch template not used", extra={"event": "launch_template_skipped", "reason": "own_figures"})
            # DEF-CC-019 (SIGN-49): their own figures, computed in code, so the writer never does the arithmetic.
            from apps.pipeline import unit_economics
            computed = unit_economics.compute(self.router, f"{intent.goal}")
            if computed:
                effective_directive = f"{effective_directive}\n\n{unit_economics.directive(computed)}".strip()
        if getattr(intent, "business_context", None) and intent.business_context.budget_inr and not own_figures:
            from apps.missions.engine import synthesize_business_launch_model
            structured_plan = synthesize_business_launch_model(intent.business_context, execution_id=exec_id)
            b_val = intent.business_context.budget_inr
            if "rendered_allocations" in structured_plan:
                alloc_table_md = "\n".join(
                    f"| {name} | {amt_str} | {pct:.2f}% | {purpose} |"
                    for name, amt_str, pct, purpose in structured_plan["rendered_allocations"]
                )
            else:
                alloc_table_md = "\n".join(
                    f"| {name} | ₹{amt:,} | {pct:.2f}% | {purpose} |"
                    for name, amt, pct, purpose in structured_plan["allocations"]
                )
            cf_table_md = "\n".join(
                f"| Month {s['month']} | ₹{s['opening']:,} | ₹{s['inflow']:,} | ₹{s['outflow']:,} | {s['net']:+,} | ₹{s['closing']:,} |"
                for s in structured_plan["cash_flow_steps"]
            )
            reg_table_md = "\n".join(
                f"| {r['requirement']} | {r['authority']} | {r['legislation']} | {'Verified' if r['is_verified'] else 'Unverified'} |"
                for r in structured_plan["regulatory_matrix"]
            )
            effective_directive = (
                f"{effective_directive}\n\n"
                f"[AUTHORITATIVE BUSINESS BLUEPRINT & DETERMINISTIC FINANCIAL INVARIANTS] (Execution ID: {structured_plan['execution_id']}):\n"
                f"You are SALAAR, the primary reasoning and orchestration engine powered by Sarvam-105B. A deterministic financial and jurisdictional blueprint has been synthesized. You MUST strictly ground your response in these exact reconciled allocations:\n\n"
                f"### Mandatory Startup Budget Allocation (Total: ₹{b_val:,.0f} — 100.0% Closed):\n"
                f"| Capital Allocation Category | Budget (₹) | % of Total | Specific Detail |\n"
                f"|---|---:|---:|---|\n"
                f"{alloc_table_md}\n"
                f"| **Total Startup Capital Outlay** | **₹{b_val:,.0f}** | **100.0%** | **100% Reconciled with zero mathematical variance** |\n\n"
                f"### Baseline Operating Expenses & Cash Flow:\n"
                f"- Monthly Fixed Burn: ₹{structured_plan['monthly_fixed_burn']:,.2f}/month\n"
                f"- Working Capital Reserve: ₹{structured_plan['working_capital_reserve']:,}\n"
                f"- Working Capital Runway: Exactly {structured_plan['runway_months']:.2f} Months of fixed burn coverage (do not claim 4 months or unverified runway).\n\n"
                f"### 90-Day Cash Flow Waterfall:\n"
                f"| Month | Opening Balance (₹) | Collections (₹) | Operating Outflows (₹) | Net Cash Flow (₹) | Closing Balance (₹) |\n"
                f"|---|---:|---:|---:|---:|---:|\n"
                f"{cf_table_md}\n\n"
                f"### Local Statutory Matrix:\n"
                f"{reg_table_md}\n\n"
                f"CRITICAL RULES FOR SARVAM-105B:\n"
                f"1. Reproduce the exact Setup Budget Allocation table in your response. Do not alter line item amounts or invent conflicting totals.\n"
                f"2. Clearly separate one-time startup capital outlays from recurring monthly OpEx.\n"
                f"3. State working capital runway strictly as (Working Capital Reserve) / (Monthly Fixed Burn), matching the {structured_plan['runway_months']:.2f} months calculation basis."
            ).strip()

        messages = build_messages(
            question=guard.sanitized_text,
            evidence=evidence,
            history=prior_turns,
            directive=effective_directive,
            language=language_directive,
            agent_summary=agent_summary,
            image_parts=send_image_parts,
            unreadable=unreadable_files,
        )
        # DEF-CC-036 (SIGN-18), checkpoint 2: before the main reply, what the specialists actually used (recorded
        # by the router) plus this exact prompt and the reply's output cap. Over the limit: the main reply is never
        # called. There is no check after the call: a paid answer is never discarded.
        spent_tokens = usage_record.total_tokens
        prompt_tokens = estimate_tokens("\n".join(m.text_content for m in messages))
        needed_tokens = spent_tokens + prompt_tokens + int(plan.max_tokens or 0)
        if needed_tokens > request_limit:
            yield from self._refuse_too_large(conversation, needed_tokens, request_limit, exec_id)
            return
        effective_max_tokens = plan.max_tokens

        if has_images:
            yield ("lifecycle", {"stage": "RESPONSE_ASSEMBLY", "status": "running",
                                 "message": f"Synthesizing final deliverable grounded in visual evidence"})

        produced: list[str] = []
        stream_started = time.monotonic()
        # Option A (SIGN-24/25): honest progress while the answer is written - a word count, never a word of it.
        progress_every = float(getattr(settings, "CHAT_PROGRESS_INTERVAL_SECONDS", 0.5))
        timing = {"first_progress_ms": None, "generation_ms": None, "checking_ms": None, "total_ms": None}
        stream_kwargs: dict[str, Any] = {
            "reasoning_effort": settings.LLM_REASONING_EFFORT or None,
            "tier": plan.tier,
            "max_tokens": effective_max_tokens,
        }
        if has_images and route.provider in ("openai", "fake", "simulated"):
            stream_kwargs["provider"] = "fake" if route.provider == "simulated" else route.provider
            stream_kwargs["model"] = "fake-vision" if route.provider == "simulated" else route.model

        is_provisional = structured_plan is not None
        should_buffer = True  # Complete Response Quarantine (Phase 06.3.7.8): mandatory server-side release gate

        def _stream_with_bounded_retries():
            max_attempts = 2
            for attempt in range(max_attempts):
                try:
                    yield from self.router.stream(messages, **stream_kwargs)
                    return
                except LLMError:
                    if produced:
                        raise
                    if attempt == max_attempts - 1:
                        raise
                    logger.warning("Transient model stream error on attempt %d; retrying...", attempt + 1)
                    time.sleep(0.5)

        writing = _stream_with_bounded_retries()
        last_progress = None
        try:
            for chunk in writing:
                produced.append(chunk)
                now = time.monotonic()
                if last_progress is None or now - last_progress >= progress_every:
                    last_progress = now
                    if timing["first_progress_ms"] is None:
                        timing["first_progress_ms"] = round((now - started) * 1000, 1)
                    words = len("".join(produced).split())
                    # Each progress write is also how the server learns the founder's browser has gone (Stop).
                    yield ("lifecycle", {
                        "stage": "GENERATION",
                        "status": "running",
                        "step": "writing",
                        "words": words,
                        "message": f"Writing your answer — about {words} words so far.",
                        "execution_id": exec_id,
                    })
        except GeneratorExit:
            # Stop really stops (SIGN-24): close the model's stream; charge what it used, estimated (SIGN-27, (i));
            # tell the conversation what happened. Nothing is checked or released.
            writing.close()
            if self.metering_enabled and owner is not None and usage_record.billable_tokens:
                self._meter(owner, tokens=usage_record.billable_tokens, run_id=agent_run_id,
                            # Its own key: a same-key retry runs again in full and is charged for that too.
                            idem_key=f"usage:{idem_key}:stopped" if idem_key else "",
                            usage_basis=usage_record.basis or "estimated")
            self._persist_assistant(conversation, f"[GENERATION INTERRUPTED - EXECUTION {exec_id}]: Stopped by you.")
            logger.info("answer stopped", extra={"event": "answer_stopped", "execution_id": exec_id,
                                                  "words_written": len("".join(produced).split())})
            raise
        except LLMError as exc:
            produced.clear()
            logger.warning("provider error", extra={"event": "layer_error", "code": exc.code})
            metrics.record_event("provider_error", code=exc.code)
            yield ("error", {"code": exc.code, "message": exc.message, "retryable": exc.retryable, "execution_id": exec_id})
            self._persist_assistant(
                conversation,
                f"[GENERATION INTERRUPTED - EXECUTION {exec_id}]: {exc.message}",
            )
            yield ("done", {"status": "failed", "execution_id": exec_id})
            return
        metrics.record_latency("generation", time.monotonic() - stream_started)
        timing["generation_ms"] = round((time.monotonic() - stream_started) * 1000, 1)

        text_out = "".join(produced)
        if not text_out.strip():
            # A hybrid-reasoning model can spend its whole budget thinking and return
            # nothing. An empty bubble looks like a broken app; say what happened.
            logger.warning("empty completion", extra={
                "event": "layer_empty_completion", "provider": plan.tier})
            metrics.record_event("empty_completion")
            yield ("error", {
                "code": "empty_completion",
                "message": (
                    "The model returned no answer — it may have used its whole token "
                    "budget thinking. Raise CHAT_DEFAULT_MAX_TOKENS and try again."
                ),
                "retryable": True,
            })
            self._persist_assistant(
                conversation,
                "The model returned no answer. If it is a reasoning model, raise "
                "CHAT_DEFAULT_MAX_TOKENS and try again.",
            )
            yield ("done", {"status": "failed"})
            return

        # DEF-CC-018 (SIGN-15): usage comes from the router's record of what served each call: provider tokens where
        # reported, the script-aware estimate where not. The composer is the last completed stream; every other call
        # (the agents) is tokens_agents. Only real-provider calls are billable.
        composer_calls = [c for c in usage_record.calls if c.kind == "stream"]
        composer_call = composer_calls[-1] if composer_calls else None
        usage = {
            "tokens_in": composer_call.input_tokens if composer_call else 0,
            "tokens_out": composer_call.output_tokens if composer_call else 0,
        }
        usage["tokens_agents"] = max(0, usage_record.total_tokens - usage["tokens_in"] - usage["tokens_out"])
        usage["total"] = usage["tokens_in"] + usage["tokens_out"] + usage["tokens_agents"]
        usage["billable_tokens"] = usage_record.billable_tokens
        usage["usage_basis"] = usage_record.basis
        usage["estimated"] = usage_record.estimated
        usage["served_providers"] = usage_record.served_providers
        # DEF-CC-036: the measured request is never refused after the fact; it is logged when it ran over the
        # up-front estimate, so the estimate can be corrected.
        if usage_record.total_tokens > estimated_request:
            logger.info("request over its estimate", extra={
                "event": "request_size_over_estimate", "estimated_tokens": estimated_request,
                "measured_tokens": usage_record.total_tokens, "limit_tokens": request_limit})


        # DEF-CC-056 (SIGN-44): [n] numbers point at a passage that supports the sentence. Before the check, so the
        # text checked, released, hashed and saved is one text. The check strips the numbers before every support
        # test, so no verdict moves (pinned in test_def_cc_056_citations.py).
        from apps.pipeline.citations import correct_citations
        text_out, citation_fixes = correct_citations(text_out, evidence)
        if citation_fixes:
            logger.info("citations corrected", extra={"event": "citations_corrected", "count": len(citation_fixes),
                                                      "execution_id": exec_id})

        # Layer 07 — verify the answer against the evidence it was given.
        verdict_payload = None
        retried = False             # DEF-CC-043 (SIGN-46): released after one retry with the checks' feedback
        answer_gate_status = None   # DEF-CC-030: the answer check's own status, before the Critic can override it
        checking_started = time.monotonic()
        if self.verify_enabled and text_out:
            yield ("lifecycle", {"stage": "VERIFICATION", "status": "running", "step": "checking",
                                 "message": "Checking the answer against your sources.", "execution_id": exec_id})
            from apps.guardrails.figures import figures
            from apps.guardrails.output import verify

            # DEF-CC-022: figures the founder gave, and figures the authoritative plan holds, are
            # restated inputs rather than new claims when they appear in an otherwise-exempt line.
            # DEF-CC-024 (SIGN-06, SIGN-07): check against every segment of the attached documents, each a
            # separate source; the prompt kept the retrieved segments. A document too large to check in full
            # is said, never silently narrowed.
            from apps.knowledge.verification_sources import build_support_evidence
            support = build_support_evidence(doc_attachments, retrieved=att_evidence, kept=evidence)
            for message in support.limited:
                yield ("warning", {"code": "verification_limited", "message": message})
            # DEF-CC-058 (SIGN-46): the founder's own words and files, so their own email or phone is not a leak.
            founder_inputs = "\n".join([text or ""] + [getattr(a, "extracted_text", "") or "" for a in doc_attachments])

            def _check(candidate):
                """The answer check and the Critic on one exact text. DEF-CC-043 (SIGN-46): the same two checks,
                unchanged, for the first draft and for the retried one."""
                v = verify(
                    candidate, evidence=evidence, scope_classifier=self.guard.classifier,
                    given_figures=figures(guard.sanitized_text),
                    plan_figures=figures(structured_plan["blueprint_markdown"]) if structured_plan else frozenset(),
                    support_evidence=support.evidence, support_limited=support.limited,
                    founder_inputs=founder_inputs,
                )
                c = None
                # Phase 06.3.7: Multi-Dimensional Critic Agent Verification
                if getattr(intent, "business_context", None):
                    from apps.guardrails.critic import CriticAgent
                    c = CriticAgent.evaluate(
                        candidate,
                        context=intent.business_context,
                        applicability=applicability_assessment,
                        total_budget=float(intent.budget_inr) if intent.budget_inr else None,
                        authoritative_plan=structured_plan,
                        deliverables=getattr(intent, "deliverables", []),
                        goal=guard.sanitized_text,
                    )
                return v, c

            verdict, critic_eval = _check(text_out)
            metrics.record_event("output_verification", passed=str(verdict.passed).lower())
            metrics.observe("salaar_output_faithfulness", verdict.faithfulness)

            # DEF-CC-043 (SIGN-46): held back ONLY for unsourced money, budget arithmetic and/or unsupported claims ->
            # write the answer once more with what failed, then the same two checks on the exact new text. The first
            # draft is never released, sent or saved; only rule names and counts are logged.
            from apps.pipeline import retry as _retry
            first_payload = verdict.as_dict()
            if critic_eval is not None and not critic_eval.passed:
                first_payload["status"] = "BLOCK"
            retry_causes = _retry.causes(verdict, first_payload, critic_eval)
            if retry_causes:
                fix_event = {"stage": "VERIFICATION", "status": "running", "step": "fixing",
                             "message": _retry.progress_message(retry_causes), "execution_id": exec_id}
                first_rules = sorted({f.issue for f in _retry._financial_errors(critic_eval)})
                retry_stream = self.router.stream(
                    _retry.messages(messages, text_out, _retry.feedback(verdict, critic_eval, retry_causes)),
                    **stream_kwargs)
                chunks: list[str] = []
                failed = ""
                last_fix = time.monotonic()
                try:
                    yield ("lifecycle", dict(fix_event))
                    for chunk in retry_stream:
                        chunks.append(chunk)
                        if time.monotonic() - last_fix >= progress_every:
                            last_fix = time.monotonic()
                            # Also how the server learns the founder's browser has gone (Stop).
                            yield ("lifecycle", dict(fix_event))
                except GeneratorExit:
                    # Stop really stops (SIGN-24), during the retry too: charged as used (SIGN-27), nothing released.
                    retry_stream.close()
                    if self.metering_enabled and owner is not None and usage_record.billable_tokens:
                        self._meter(owner, tokens=usage_record.billable_tokens, run_id=agent_run_id,
                                    idem_key=f"usage:{idem_key}:stopped" if idem_key else "",
                                    usage_basis=usage_record.basis or "estimated")
                    self._persist_assistant(conversation,
                                            f"[GENERATION INTERRUPTED - EXECUTION {exec_id}]: Stopped by you.")
                    raise
                except LLMError as exc:          # a failed retry leaves the answer held back, as today
                    chunks, failed = [], f"model error ({exc.code})"
                new_text = "".join(chunks)
                passed_again = False
                if new_text.strip():
                    new_text, _ = correct_citations(new_text, evidence)
                    yield ("lifecycle", {"stage": "VERIFICATION", "status": "running", "step": "checking",
                                         "message": "Checking the answer again.", "execution_id": exec_id})
                    # The second check is final, whatever it says (at most one retry).
                    text_out = new_text
                    verdict, critic_eval = _check(text_out)
                    second = verdict.as_dict()
                    passed_again = (second.get("status") != "BLOCK" and verdict.passed
                                    and (critic_eval is None or critic_eval.passed))
                    retried = passed_again
                else:
                    failed = failed or "empty answer"
                logger.info("answer retried", extra={
                    "event": "answer_retried", "execution_id": exec_id, "causes": retry_causes, "rules": first_rules,
                    "passed_second_check": passed_again, "failed": failed})
                # The retry is charged like any model call (SIGN-27): the totals from the router's record.
                composer_calls = [c for c in usage_record.calls if c.kind == "stream"]
                usage["tokens_in"] = sum(c.input_tokens or 0 for c in composer_calls)
                usage["tokens_out"] = sum(c.output_tokens or 0 for c in composer_calls)
                usage["tokens_agents"] = max(0, usage_record.total_tokens - usage["tokens_in"] - usage["tokens_out"])
                usage["total"] = usage["tokens_in"] + usage["tokens_out"] + usage["tokens_agents"]
                usage["billable_tokens"] = usage_record.billable_tokens
                usage["usage_basis"] = usage_record.basis
                usage["estimated"] = usage_record.estimated
                usage["served_providers"] = usage_record.served_providers

            verdict_payload = verdict.as_dict()
            answer_gate_status = verdict_payload.get("status")
            claims = int(verdict_payload.get("checked") or 0)
            yield ("lifecycle", {"stage": "VERIFICATION", "status": "completed", "step": "checked", "claims": claims,
                                 "message": f"Checked {claims} claims against your sources.",
                                 "execution_id": exec_id})

            if critic_eval is not None:
                yield ("verification", {
                    "stage": "critic_agent",
                    "verdict": critic_eval.verdict.value,
                    "passed": critic_eval.passed,
                    "findings_count": len(critic_eval.findings),
                    "violations": [
                        {"rule_id": f.issue, "description": f.detail, "severity": f.severity}
                        for f in critic_eval.findings
                    ],
                    "summary": critic_eval.summary_rationale,
                    "execution_id": exec_id,
                })
                if not critic_eval.passed:
                    verdict_payload["passed"] = False
                    verdict_payload["status"] = "BLOCK"

            verdict_payload["execution_id"] = exec_id
            yield ("verification", {"stage": "answer", **_wire_verdict(verdict_payload)})

        timing["checking_ms"] = round((time.monotonic() - checking_started) * 1000, 1)

        # Deliverable Release Gate: Hard Critic Gate (PASS / PASS_WITH_DISCLOSURES vs BLOCK)
        critic_status = verdict_payload.get("status", "PASS") if verdict_payload else "PASS"
        is_blocked = (critic_status == "BLOCK" or (verdict_payload and not verdict_payload.get("passed", True)))

        # DEF-CC-018: priced per call from the SERVED model; the fake model costs nothing.
        usage["actual_cost_inr"] = usage_record.billable_cost_inr
        usage["model"] = route.model
        usage["provider"] = route.provider
        usage["execution_id"] = exec_id

        if self.metering_enabled and owner is not None:
            # The idempotency key ties this usage charge to one logical request, so a
            # retry or crash-replay of the same request cannot charge the owner twice.
            charge_key = f"usage:{idem_key}" if idem_key else ""
            # DEF-CC-018: only real-provider tokens are charged; a run with none writes no ledger row.
            usage["balance_after"] = self._meter(owner, tokens=usage["billable_tokens"],
                                                 run_id=agent_run_id, idem_key=charge_key,
                                                 usage_basis=usage["usage_basis"] or "unknown")
        metrics.record_tokens("input", usage["tokens_in"])
        metrics.record_tokens("output", usage["tokens_out"])
        metrics.record_tokens("agents", usage["tokens_agents"])
        logger.info("usage", extra={"event": "layer_usage", **usage})

        citations = [item.citation() for item in evidence]

        if is_blocked:
            produced.clear()
            # FAIL-CLOSED: Block release of all critical deliverables & redact unverified storage
            violations_count = len(critic_eval.findings) if critic_eval else 1
            # DEF-CC-030 (SIGN-10): say the real cause. The marker prefix stays: the frontend and the release-gate
            # tests recognise a blocked answer by it.
            reasons, explanation = _block_causes(answer_gate_status, verdict_payload, critic_eval)
            block_message = " ".join(explanation)
            # DEF-CC-002 (SIGN-49): every block leaves an audit record - its causes and the Critic's rule names, as
            # counts and codes only. Never any answer text (DEF-009-C).
            logger.info("answer held back", extra={
                "event": "answer_blocked", "execution_id": exec_id, "reasons": reasons,
                "answer_check": answer_gate_status,
                "critic_rules": sorted({str(getattr(f, "issue", "")) for f in (getattr(critic_eval, "findings", None) or [])
                                        if getattr(f, "severity", "") == "ERROR"}),
                "unsupported": len((verdict_payload or {}).get("unsupported") or []),
                "unsourced_money": len((verdict_payload or {}).get("unsourced_money") or []),
                "contradicted": int((verdict_payload or {}).get("contradicted_count") or 0),
            })
            metrics.record_event("answer_blocked", reason=reasons[0])
            yield ("warning", {
                "code": "critic_blocked_deliverable",
                "reason": reasons[0],
                "reasons": reasons,
                "message": block_message,
                "execution_id": exec_id,
            })
            self._persist_assistant(
                conversation,
                f"[DELIVERABLE BLOCKED - EXECUTION {exec_id}]: {block_message}",
                as_of=as_of,
                citations=citations,
                tokens_in=usage["tokens_in"],
                tokens_out=usage["tokens_out"],
            )
            if owner is not None and self.agents_enabled:
                reset_status(owner)
            yield ("usage", usage)
            yield ("done", {
                "status": "failed_verification",
                "verified": False,
                "execution_id": exec_id,
                "agent_status": agent_status,
                "provenance": {
                    "evidence": len(evidence),
                    "basis": "documents" if evidence else "general knowledge",
                    "unreadable": unreadable_files,
                },
                "duration_ms": round((time.monotonic() - started) * 1000, 2),
            "timing": _finish_timing(timing, started, exec_id),
                "timing": _finish_timing(timing, started, exec_id),
                "violations_count": violations_count,
                **composer.answer_meta(citations=citations,
                                       as_of=as_of.date().isoformat() if as_of else None),
            })
            return

        # Verification Passed: Release deliverables and commit response
        content_hash = hashlib.sha256(text_out.encode("utf-8")).hexdigest()
        if produced:
            # Option A (SIGN-24): the whole verified answer, released at once, now that every check has passed.
            yield ("token", {
                "text": text_out,
                "provisional": False,
                "verified": True,
                "execution_id": exec_id,
                "content_hash": content_hash,
            })

        if structured_plan is not None:
            yield ("deliverable", {
                "kind": "business_blueprint",
                "title": f"90-Day Launch Blueprint: {(intent.business_context.subtype or intent.business_context.sector or 'Business').replace('_', ' ').title()}",
                "filename": f"blueprint_{structured_plan['execution_id']}.md",
                "execution_id": structured_plan["execution_id"],
                "budget": structured_plan["total_budget"],
                "summary": f"Deterministic launch plan, 100% closed budget split (₹{int(structured_plan['total_budget']):,}), and 3-month cash flow waterfall.",
                "content": structured_plan["blueprint_markdown"],
            })

        if pptx_artifact is not None:
            yield ("deliverable", {
                "kind": "presentation",
                "title": pptx_artifact.title,
                "filename": pptx_artifact.filename,
                "download_url": pptx_artifact.download_url,
                "slide_count": pptx_artifact.slide_count,
                "outline": pptx_artifact.outline,
                "execution_id": exec_id,
            })
        if creative_image_artifact is not None:
            yield ("deliverable", {
                "kind": "image",
                "title": creative_image_artifact.prompt,
                "filename": creative_image_artifact.filename,
                "url": creative_image_artifact.url,
                "width": creative_image_artifact.width,
                "height": creative_image_artifact.height,
                "is_simulated": creative_image_artifact.is_simulated,
                "execution_id": exec_id,
            })

        self._persist_assistant(
            conversation, text_out, as_of=as_of, citations=citations,
            tokens_in=usage["tokens_in"], tokens_out=usage["tokens_out"],
        )

        if owner is not None and self.agents_enabled:
            reset_status(owner)
        yield ("usage", usage)
        yield ("done", {
            "status": "done",
            "agent_status": agent_status,
            "provenance": {
                "evidence": len(evidence),
                "basis": "documents" if evidence else "general knowledge",
                "unreadable": unreadable_files,
            },
            "duration_ms": round((time.monotonic() - started) * 1000, 2),
            "timing": _finish_timing(timing, started, exec_id),
            "verified": True,
            "execution_id": exec_id,
            "content_hash": content_hash,
            # DEF-CC-043 (SIGN-46): only when released after the retry, so every other stream is unchanged.
            **({"retried": True} if retried else {}),
            **composer.answer_meta(citations=citations,
                                   as_of=as_of.date().isoformat() if as_of else None),
        })

    def _engine_payload(self, plan) -> dict:
        """What is about to do the work, so the interface can show it rather than
        leave the user guessing which model and which specialists are involved."""
        from apps.agents.workers import WORKERS
        from apps.ops.engine import agent_roster

        try:
            choice = self.router.choose(plan.tier)
            provider, model = choice.provider, choice.model
        except Exception:  # noqa: BLE001 - report it, do not fail the request
            provider, model = "unavailable", ""

        roster = agent_roster()
        active = set(plan.agents)
        return {
            "provider": provider,
            "model": model,
            "tier": plan.tier,
            "roster": roster,
            "active": sorted(active) if self.agents_enabled else [],
            "retrieval": plan.retrieval,
            "capabilities": {
                "agents": self.agents_enabled,
                "metering": self.metering_enabled,
                "verification": self.verify_enabled,
                "sources": len(WORKERS),
            },
        }

    # -- gates -------------------------------------------------------------
    def _admission(self, owner) -> dict | None:
        """Entitlement first (a user's own balance), then the platform's budget."""
        if self.metering_enabled:
            from apps.billing.services import resolve_entitlements, upgrade_options

            entitlements = resolve_entitlements(owner)
            if entitlements.exhausted:
                return {
                    "code": "tokens_exhausted",
                    "message": (
                        "You have used your token allowance for the "
                        f"{entitlements.plan_name} plan. Upgrade to keep going."
                    ),
                    "balance": entitlements.balance,
                    "plan": entitlements.plan_code,
                    "upgrade_options": upgrade_options(entitlements.plan_code),
                }

        decision = self._cost().check(owner)
        if not decision.allowed:
            return {"code": "usage_limited", "message": decision.reason,
                    "retry_after_seconds": decision.retry_after_seconds,
                    "upgrade_options": []}
        return None

    # -- persistence -------------------------------------------------------
    def _refuse_too_large(self, conversation, needed: int, limit: int, exec_id) -> Iterator[Event]:
        """DEF-CC-036 (SIGN-18): a request over the limit stops before the call it would pay for, says why, and the
        conversation keeps that explanation (never the empty-answer text)."""
        message = _request_too_large(needed, limit)
        logger.warning("request too large", extra={"event": "request_too_large", "needed_tokens": needed,
                                                   "limit_tokens": limit})
        metrics.record_event("request_too_large")
        yield ("error", {"code": "request_too_large", "message": message, "retryable": False,
                         "needed_tokens": needed, "limit_tokens": limit, "execution_id": exec_id})
        self._persist_assistant(conversation, message)
        yield ("done", {"status": "failed", "execution_id": exec_id})

    def _persist_assistant(self, conversation, content: str, *, as_of=None,
                           citations=None, tokens_in: int = 0, tokens_out: int = 0) -> None:
        if not (self.persist_enabled and conversation is not None and content):
            return
        from apps.conversations.services import append_message

        append_message(conversation=conversation, role="assistant", content=content,
                       as_of=as_of, citations=citations or [],
                       tokens_in=tokens_in, tokens_out=tokens_out)

    @staticmethod
    def _meter(owner, *, tokens: int, run_id: str | None, idem_key: str = "",
               usage_basis: str = "unknown") -> int:
        from apps.agents.models import AgentRun
        from apps.billing.services import TokenService

        if tokens > 0:
            ref_run = AgentRun.objects.filter(id=run_id).first() if run_id else None
            TokenService.charge(owner, tokens=tokens, ref_run=ref_run, note="chat", idem_key=idem_key,
                                usage_basis=usage_basis)
        return TokenService.balance(owner)
