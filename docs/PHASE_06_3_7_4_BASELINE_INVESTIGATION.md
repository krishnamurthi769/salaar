# SALAAR — PHASE 06.3.7.4 BASELINE INVESTIGATION REPORT
## ADVERSARIAL STREAMING, EXECUTION TRACEABILITY & FAILURE RECOVERY

**Project:** SALAAR — Starto India  
**Repository:** `D:\salaardev\salaar-agent-wall\salaar`  
**Phase:** 06.3.7.4  
**Date:** November 2026  
**Auditor / Architect:** Principal Backend Architect & SRE Lead  

---

## 1. EXECUTIVE SUMMARY & INVESTIGATION CONTEXT

Phase 06.3.7.4 challenges SALAAR's core architectural reliability under adversarial streaming, concurrent founder workloads, model and network interruptions, and hostile financial inputs.

Prior milestone (Phase 06.3.7.3) established:
1. Unified deterministic business launch model (`apps/missions/engine.py`).
2. Authoritative financial plan injection into Sarvam-105B reasoning directives.
3. Final-response financial integrity scanning (`FinancialInvariantValidator`).
4. Structured business blueprint deliverable dispatch.
5. Baseline test suite passing **255 tests** (with 6 postgres-specific tests skipped).

However, an independent inspection of the live request execution path, streaming pipeline, error-recovery mechanisms, and browser event consumption uncovered critical vulnerabilities where the non-negotiable principle—*"SALAAR must never release an unverified critical deliverable to a founder"*—can be breached.

---

## 2. EXISTING ARCHITECTURE & LIFECYCLE MAPS

### 2.1 Streaming Lifecycle Map
```
[Founder Browser UI] 
       │ 
       ▼ POST /v1/chat (JSON payload: message, conversation_id, depth, etc.)
[apps/pipeline/views.py: ChatView]
       │ 
       ▼ StreamingHttpResponse(event_stream(), content_type="text/event-stream")
       │ ──> SSE: "conversation" {conversation_id, title}
[apps/pipeline/pipeline.py: ChatPipeline.run]
       │
       ├─ Layer 01/02: Guardrails & Screening ──(Refusal)──> SSE: "refusal", "done"
       ├─ Intent Analysis & Planning ──────────────> SSE: "engine", "plan"
       ├─ Layer 04: Retrieval & Evidence Quarantine ──> SSE: "citation", "verification"
       ├─ Layer 05: Agent Specialists ─────────────> SSE: "step"
       ├─ Deterministic Blueprint Synthesis (if budget present)
       │    └── synthesize_business_launch_model()
       │
       ├─ Layer 08: Model Routing to Sarvam-105B (Primary Orchestrator)
       │    └── router.stream(messages)
       │         │
       │         ▼  ⚠️ HOLE 1: PROGRESSIVE TOKEN STREAMING DIRECT TO DOM
       │         │  For chunk in router.stream:
       │         │      yield ("token", {"text": chunk})
       │         │
       │         ▼  Founder browser executes paintAnswer() live.
       │            Unverified numbers, hallucinated allocations, or partial tables
       │            are immediately painted on founder's screen.
       │
       ├─ Layer 07: Output Verification (Runs AFTER model finishes)
       │    └── verify(text_out) + CriticAgent.evaluate()
       │         │
       │         ▼  ⚠️ HOLE 2: INSUFFICIENT REMEDIATION ON VERIFICATION FAILURE
       │         │  If Critic verdict is BLOCK:
       │         │      yield ("verification", {verdict: "BLOCK", passed: False})
       │         │      (Blueprint deliverable is withheld)
       │         │  BUT the invalid chat bubble is NOT redacted or retracted!
       │         │  Frontend only adds: "The critic flagged this answer..."
       │         │  Invalid narrative remains visible and persisted in database.
       │
       ├─ Usage & Metering ────────────────────────> SSE: "usage"
       └─ Completion ──────────────────────────────> SSE: "done"
```

### 2.2 Execution ID Lifecycle Map
```
[Founder Request]
       │
       ▼
[ChatView] ───────────────> correlation_id extracted from request (or None)
       │
       ▼
[pipeline.run] ───────────> plan_execution_id = conversation.id or correlation_id or "exec-standalone"
       │
       ├── SSE: "engine"        --> ❌ Missing execution_id
       ├── SSE: "plan"          --> ❌ Missing execution_id
       ├── SSE: "step"          --> ❌ Missing execution_id
       ├── SSE: "citation"      --> ❌ Missing execution_id
       ├── SSE: "lifecycle"     --> ❌ Missing execution_id
       ├── SSE: "token"         --> ❌ Missing execution_id
       ├── SSE: "verification"  --> ❌ Missing execution_id
       ├── SSE: "deliverable"   --> ⚠️ execution_id present ONLY on business_blueprint
       ├── SSE: "usage"         --> ❌ Missing execution_id
       └── SSE: "done"          --> ⚠️ execution_id present ONLY if structured_plan exists
```

### 2.3 Upstream Sarvam Failure & Recovery Map
```
[ChatPipeline.run]
       │
       ▼ router.stream(messages)
       │
       ├── Exception: LLMError (Timeout, ConnectError, HTTP 5xx, Rate Limit)
       │    └── Catches exception
       │    └── yield ("error", {"code": exc.code, "message": exc.message, "retryable": exc.retryable})
       │    └── _persist_assistant(conversation, "The model returned no answer...")
       │    └── yield ("done", {"status": "failed"})
       │
       ▼ ⚠️ GAPS:
         1. No bounded automatic retry with exponential backoff on transient errors (HTTP 502/503/504, Timeout).
         2. No server-side idempotency guard to prevent duplicate token charges or duplicate runs on founder retry.
         3. Partial tokens streamed prior to the error remain painted in the browser.
```

---

## 3. VULNERABILITY REGISTER & RISK CLASSIFICATION

| ID | Severity | Category | Description | Exact Location |
|---|---|---|---|---|
| **VULN-01** | **P0** | Data Integrity / Delivery | **Unverified Streaming Exposure:** Streaming tokens paint unverified numbers directly to the founder DOM. If verification fails (`BLOCK`), the invalid response remains visible on screen and is persisted in the database. | `apps/pipeline/pipeline.py:628-641`, `frontend/assets/chat.js:1255-1264` |
| **VULN-02** | **P1** | Observability / Traceability | **Broken Execution ID Lifecycle:** SSE events (`engine`, `plan`, `step`, `token`, `verification`, `usage`) lack `execution_id`. Cross-founder stream correlation is ambiguous under concurrent load. | `apps/pipeline/pipeline.py:228-350, 630, 706, 783` |
| **VULN-03** | **P1** | Financial Validation | **Adversarial Input Vulnerabilities:** `FinancialInvariantValidator` fails on negative budget values (`-₹10,000`), zero-value allocations (`₹0`), duplicate line items, Indian comma edge-cases, and decimal drift because regex only matches positive integers/floats without capturing sign or zero-allocation invariants. | `apps/ops/financial_invariants.py:58-96, 427-440, 514-537` |
| **VULN-04** | **P1** | Resilience / SRE | **Missing Transient Retry & Idempotency:** Upstream Sarvam timeouts or 503 transient errors immediately fail the turn without bounded backoff, and subsequent founder retries lack idempotency checks against duplicate ledger deductions. | `apps/pipeline/views.py:43-124`, `apps/llm/providers/http.py:150-170` |
| **VULN-05** | **P2** | Concurrency Isolation | **Concurrent Context Bleed Risk:** Request-scoped execution state relies on loosely passed parameters rather than an immutable execution context, creating potential race conditions in high-concurrency environments. | `apps/pipeline/pipeline.py:83-111` |
| **VULN-06** | **P2** | Frontend UX / Recovery | **Missing Visual Verification State Machine:** Frontend does not distinctly transition through `generating` ➔ `awaiting_verification` ➔ `verified` / `failed_verification` / `interrupted`, allowing founders to assume streaming text is final. | `frontend/assets/chat.js:1235-1243, 1371-1405` |

---

## 4. ROOT CAUSE ANALYSIS

1. **Root Cause 1 (Stream-First vs Verify-First Conflict):**  
   Modern chat applications prioritize low Time-To-First-Token (TTFT) by piping LLM chunks straight to the client socket. In a domain where outputs carry consequential financial recommendations (working capital, startup allocations, statutory compliance), streaming unverified tokens creates a fundamental data hazard. A fail-closed protocol requires provisional rendering or held-delivery of critical financial blocks until post-generation invariant checks complete.

2. **Root Cause 2 (Fragmented Execution Identity):**  
   `execution_id` was historically introduced as a property of `structured_plan` rather than being the fundamental primary key of the entire request turn. Non-blueprint turns or intermediate SSE events do not inherit it.

3. **Root Cause 3 (Permissive Invariant Regex & Float Arithmetic):**  
   The regex in `parse_inr_amount` and `parse_budget_allocations` was designed for cooperative model outputs rather than adversarial or buggy inputs. It ignored negative signs, skipped zero-value lines (`amt >= 500`), and lacked precision-safe integer INR reconciliation.

---

## 5. BASELINE TEST STATUS

- **Total Existing Tests:** 261 collected
- **Passing:** 255 passed
- **Skipped:** 6 (PostgreSQL-specific)
- **Failed:** 0
- **Regression Time:** ~36.35s

---

## 6. REQUIRED ARCHITECTURAL INTERVENTIONS FOR STAGE 3

1. **Fail-Closed Critical Output Delivery:**
   - In `apps/pipeline/pipeline.py`: If a turn generates a structured financial deliverable, emit tokens marked with `provisional: true` or hold critical financial cards in provisional state.
   - If Critic verification fails (`BLOCK`), emit a `verification_blocked` event, retract/replace provisional output with a structured violation report, and prevent database persistence of the invalid response.
2. **Global Execution ID Lifecycle:**
   - Generate a deterministic `execution_id` (`exec-{uuid4().hex[:12]}`) at the entry of `pipeline.run`.
   - Propagate `execution_id` across every SSE event (`conversation`, `engine`, `plan`, `step`, `token`, `verification`, `deliverable`, `usage`, `done`, `error`).
3. **Adversarial Financial Invariant Engine:**
   - Update `apps/ops/financial_invariants.py` with integer INR arithmetic, explicit negative-amount detection, zero-value allocation checks, duplicate line detection, and narrative vs structured reconciliation.
4. **Sarvam Resilience & Idempotency:**
   - Introduce bounded retry with exponential backoff for transient Sarvam HTTP errors.
   - Add server-side idempotency guard to prevent duplicate execution or billing.
5. **Frontend State Machine & Recovery:**
   - In `frontend/assets/chat.js`: Implement states: `generating`, `awaiting_verification`, `verified`, `failed_verification`, `interrupted`.
   - Redact or replace blocked provisional content upon `BLOCK` verification event.
