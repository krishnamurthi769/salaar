# Phase 0 design (approved)

The full Phase 0 deliverable — requirements, domain and scope, the eight-layer
architecture with per-layer contracts, tech-stack decisions, the data model and ER
diagram, the API contract, the LangGraph agent graph, the security and privacy
plan, the evaluation plan and the roadmap — is the approved design document.

This repository implements **Phase 1** of that roadmap. The schema here matches the
data model in that document. The following are deliberately deferred:

| Deferred | Arrives in |
| --- | --- |
| Provider abstraction, guardrail layer, intent, router, streaming | Phase 2 |
| Ingestion, pgvector, hybrid retrieval, rerank, freshness | Phase 3 |
| LangGraph orchestrator, workers, critic, memory, durability | Phase 4 |
| Token metering logic, subscriptions, Razorpay, usage UI | Phase 5 |
| Frontend | Phase 6 |

The interfaces for each are named in the Phase 0 document so Phase 1 does not
pre-empt them.
