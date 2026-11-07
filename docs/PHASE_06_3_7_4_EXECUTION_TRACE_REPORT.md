# SALAAR — PHASE 06.3.7.4 EXECUTION TRACE REPORT
## UNBROKEN EXECUTION ID LIFECYCLE & MULTI-LAYER TRACEABILITY

**Project:** SALAAR — Starto India  
**Repository:** `D:\salaardev\salaar-agent-wall\salaar`  
**Phase:** 06.3.7.4  
**Date:** November 2026  
**Status:** VERIFIED & DETERMINISTIC  

---

## 1. OBJECTIVE & ARCHITECTURAL OVERVIEW

A critical flaw identified in prior phases was the fragmented lifecycle of execution identity. Execution IDs were generated ad-hoc for certain structured plan deliverables but were absent from intermediate SSE events (`engine`, `plan`, `step`, `token`, `verification`, `usage`). Under concurrent multi-founder traffic, this made correlation ambiguous and left the frontend unable to bind streaming tokens to their validating critic passes.

In Phase 06.3.7.4, SALAAR implements an **Unbroken Execution ID Lifecycle**:
1. A unique, immutable `execution_id` (`exec-{uuid4().hex[:12]}`) is generated immediately upon request receipt.
2. The `execution_id` is passed through all pipeline layers without mutation.
3. Every single Server-Sent Event (SSE) emitted over the wire carries the `execution_id`.
4. The browser client captures `execution_id` and binds it to DOM article datasets (`data-execution-id`) and validation cards.
5. All database records (conversation, assistant messages, deliverables) persist the `execution_id`.

---

## 2. END-TO-END EXECUTION ID FLOW MAP

```
[Founder Browser UI]
       │  POST /v1/chat (JSON payload: message, conversation_id, depth, Idempotency-Key)
       ▼
[apps/pipeline/views.py: ChatView]
       │  1. IdempotencyGuard check (thread-safe in-flight verification)
       │  2. Extract or generate exec_id: exec-7f8a9c2b1e4d
       │  3. SSE Wire: "conversation" { "conversation_id": "...", "execution_id": "exec-7f8a9c2b1e4d" }
       ▼
[apps/pipeline/pipeline.py: ChatPipeline.run]
       │  4. Enforce immutable exec_id = execution_id or correlation_id or f"exec-{uuid4().hex[:12]}"
       │  5. SSE Wire: "engine" { "engine": "salaar-v3-hybrid", "execution_id": "exec-7f8a9c2b1e4d" }
       │  6. SSE Wire: "plan" { "intent": "business_planning", "execution_id": "exec-7f8a9c2b1e4d" }
       │  7. SSE Wire: "step" { "node": "finance", "status": "running", "execution_id": "exec-7f8a9c2b1e4d" }
       ▼
[apps/missions/engine.py: synthesize_business_launch_model]
       │  8. Synthesizes deterministic mathematical model (budget, working capital, capex)
       │  9. Injects authoritative model into Sarvam-105B system prompt with execution binding
       ▼
[apps/llm/routing.py -> Sarvam-105B Primary Orchestrator]
       │  10. Progressive token generation
       │  11. SSE Wire: "token" { "text": chunk, "provisional": True, "execution_id": "exec-7f8a9c2b1e4d" }
       │      Founder browser paints text with dataset.provisional="true"
       ▼
[apps/guardrails/critic.py & apps/ops/financial_invariants.py]
       │  12. Post-generation validation runs: 20 hostile financial invariant checks
       │  
       ├─────────────────────────────────┬─────────────────────────────────┐
       │ PATH A: VALIDATION PASS         │ PATH B: VALIDATION BLOCK        │
       │                                 │                                 │
       ▼                                 ▼                                 ▼
   SSE: "verification"               SSE: "verification"               SSE: "warning"
   { status: "PASS",                 { status: "BLOCK", passed: False, { code: "critic_blocked_deliverable",
     passed: True,                     violations: [...],                execution_id: "exec-7f8a..." }
     execution_id: "exec-7f8a..." }    execution_id: "exec-7f8a..." }          │
       │                                 │                                 ▼
       ▼                                 ▼                             Deliverable Withheld!
   SSE: "deliverable"                Browser: Redacts provisional      (Zero deliverable event)
   { type: "business_blueprint",     DOM text, renders structured              │
     data: {...},                    <div class="invariant-blocked-card">      │
     execution_id: "exec-7f8a..." }  with violations & exec_id.                ▼
       │                                 │                             Database: Persists
       ├─────────────────────────────────┴─────────────────────────────┤ [DELIVERABLE BLOCKED]
       ▼                                                               ▼
   SSE: "usage" { actual_cost_inr: 0.062, execution_id: "exec-7f8a9c2b1e4d" }
       │
       ▼
   SSE: "done" { status: "done" | "failed_verification", verified: True|False, execution_id: "exec-..." }
```

---

## 3. SSE EVENT WIRE PAYLOAD AUDIT

| SSE Event | Required Payload Schema | `execution_id` Status | Phase 06.3.7.4 Verification Evidence |
|---|---|---|---|
| `conversation` | `{"conversation_id": str, "execution_id": str, "title": str}` | **PRESENT** | Emitted by `ChatView` before pipeline begins. |
| `engine` | `{"engine": str, "execution_id": str, "roster": list, ...}` | **PRESENT** | Emitted in `pipeline.py:230`. |
| `plan` | `{"intent": str, "mode": str, "execution_id": str, ...}` | **PRESENT** | Emitted in `pipeline.py:270`. |
| `step` | `{"node": str, "status": str, "execution_id": str, ...}` | **PRESENT** | Emitted during agent specialist execution. |
| `token` | `{"text": str, "provisional": bool, "execution_id": str}` | **PRESENT** | Emitted for every streamed LLM chunk. |
| `verification` | `{"status": str, "passed": bool, "execution_id": str, "violations": list}` | **PRESENT** | Authoritative gate for deliverable release. |
| `deliverable` | `{"type": str, "data": dict, "execution_id": str}` | **PRESENT** | Released strictly when `status == "PASS"`. |
| `warning` | `{"code": str, "message": str, "execution_id": str}` | **PRESENT** | Emitted on non-fatal issues or blocked deliverables. |
| `usage` | `{"actual_cost_inr": float, "execution_id": str, ...}` | **PRESENT** | Metering ledger event. |
| `done` | `{"status": str, "verified": bool, "execution_id": str}` | **PRESENT** | Final terminal wire event. |
| `error` | `{"code": str, "message": str, "retryable": bool, "execution_id": str}` | **PRESENT** | Error terminal wire event. |

---

## 4. COMPARATIVE EXECUTION PROFILES

```
┌───────────────────────────────────────┬───────────────────────────────────────┬───────────────────────────────────────┐
│ NORMAL VERIFIED TURN                  │ INVARIANT VIOLATION BLOCKED TURN      │ UPSTREAM TIMEOUT / 500 TURN           │
├───────────────────────────────────────┼───────────────────────────────────────┼───────────────────────────────────────┤
│ Execution ID: exec-01a2b3c4d5e6       │ Execution ID: exec-bad8821ff001       │ Execution ID: exec-to9901aa8822       │
│                                       │                                       │                                       │
│ 1. Engine & Planning: Dispatched      │ 1. Engine & Planning: Dispatched      │ 1. Engine & Planning: Dispatched      │
│ 2. Synthesis: 100% Deterministic      │ 2. Synthesis: 100% Deterministic      │ 2. Synthesis: 100% Deterministic      │
│ 3. Streaming: Tokens (provisional)    │ 3. Streaming: Tokens (provisional)    │ 3. Streaming: Upstream Timeout        │
│ 4. Critic: PASS (0 violations)        │ 4. Critic: BLOCK (1 violation)        │ 4. Router: ProviderTimeout raised     │
│ 5. Deliverable: business_blueprint    │ 5. Deliverable: WITHHELD (None)       │ 5. Deliverable: WITHHELD (None)       │
│ 6. DOM: Replaces provisional status   │ 6. DOM: Redacts text; renders         │ 6. DOM: Renders timeout alert banner  │
│    with "Verified" + Blueprint Card.  │    <div class="invariant-blocked-card"│    with retry button.                 │
│ 7. DB: Full response persisted        │ 7. DB: Sanitized blocked notice       │ 7. DB: Provider timeout notice saved  │
│ 8. Wire Done: status="done",          │ 8. Wire Done:                         │ 8. Wire Done:                         │
│    verified=True                      │    status="failed_verification",      │    status="failed",                   │
│                                       │    verified=False                     │    verified=False                     │
└───────────────────────────────────────┴───────────────────────────────────────┴───────────────────────────────────────┘
```

---

## 5. AUDIT CONCLUSION

The implementation of `execution_id` lifecycle management in Phase 06.3.7.4 achieves:
1. **Zero execution ambiguity:** Across multiple browser tabs, mobile apps, or concurrent users, every event is cleanly tagged.
2. **Deterministic UI State Binding:** The frontend can assert that the deliverable card matches the exact execution ID of the streamed text.
3. **Idempotent Retry Safety:** Upstream retry tokens cannot contaminate previous execution ledgers.
