"""SALAAR Phase 06.3.7.5: Adversarial Qualification Test Suite.

Workstreams Tested:
A: Verify-before-release security (DOM provisional masking & DB sanitization)
B: Financial precision & Decimal-based canonical half-up rounding
C: Retry correctness & attempt-level isolation (no merged generations)
D: Distributed idempotency (multi-process & multi-thread concurrency protection)
E: Unique immutable execution ID lifecycle across all event streams
"""
from __future__ import annotations

import concurrent.futures
import os
import subprocess
import sys
import tempfile
import time
import uuid
from decimal import Decimal
from typing import Any

import pytest
from apps.guardrails.critic import CriticAgent, CriticVerdict
from apps.llm.errors import ProviderTimeout, ProviderUnavailable
from apps.ops.financial_invariants import (
    FinancialInvariantValidator,
    InvariantSeverity,
    parse_budget_allocations,
    parse_inr_amount,
    to_inr_int,
)
from apps.pipeline.idempotency import (
    DistributedIdempotencyGuard,
    IdempotencyDecision,
    hash_payload,
)
from apps.pipeline.pipeline import ChatPipeline
from apps.pipeline.views import IdempotencyGuard


# ==============================================================================
# WORKSTREAM B: FINANCIAL PRECISION & CANONICAL DECIMAL ROUNDING
# ==============================================================================

class TestWorkstreamBFinancialPrecision:
    """Rigorous audit of to_inr_int and monetary canonical representation."""

    @pytest.mark.parametrize(
        "input_val, expected",
        [
            ("0.01", 0),
            (0.01, 0),
            ("0.49", 0),
            (0.49, 0),
            ("0.50", 1),
            (0.50, 1),
            ("0.99", 1),
            (0.99, 1),
            ("1.50", 2),
            (1.50, 2),
            ("2.50", 3),   # Standard half-up: 2.50 -> 3 (Banker's rounding would round down to 2!)
            (2.50, 3),
            ("3.50", 4),
            ("1,50,000", 150000),
            ("1,50,000.50", 150001),
            ("-0.50", -1),
            (-0.50, -1),
            ("-1.50", -2),
            (-1.50, -2),
            ("-2.50", -3),
            ("-10000", -10000),
            ("-₹10,000", -10000),
            ("500000000", 500000000),
            ("500000000.49", 500000000),
            ("500000000.50", 500000001),
            (None, 0),
            ("", 0),
        ],
    )
    def test_to_inr_int_canonical_half_up(self, input_val, expected):
        """Audit that to_inr_int adheres to exact Decimal half-up rounding without banker's drift."""
        result = to_inr_int(input_val)
        assert result == expected, f"Failed on {input_val}: expected {expected}, got {result}"

    def test_large_crore_precision_no_float_overflow(self):
        """Ensure multi-crore values do not suffer IEEE-754 precision clipping."""
        crore_val = "1000000000.50"  # ₹100 crore + 50 paise
        result = to_inr_int(crore_val)
        assert result == 1000000001

    def test_parse_inr_amount_with_ranges_and_scales(self):
        """Test parse_inr_amount across Indian numerical tokens."""
        assert parse_inr_amount("₹1.5 lakh") == 150000.0
        assert parse_inr_amount("₹75k") == 75000.0
        assert parse_inr_amount("₹2 crore") == 20000000.0
        assert parse_inr_amount("-₹25,000") == -25000.0
        assert parse_inr_amount("₹40k - ₹50k") == 50000.0  # upper bound

    def test_line_sum_integer_reconciliation_zero_drift(self):
        """Sum of lines with fractional paise must reconcile without cumulative loss."""
        # 4 items of ₹125,000.25 sum to ₹500,001.00
        items = [
            ("Ovens", 125000.25),
            ("Counters", 125000.25),
            ("Ingredients", 125000.25),
            ("Reserve", 125000.25),
        ]
        exact_sum = sum(amt for _, amt in items)
        assert to_inr_int(exact_sum) == 500001


# ==============================================================================
# WORKSTREAM A: VERIFY-BEFORE-RELEASE SECURITY & FAIL-CLOSED GATING
# ==============================================================================

class TestWorkstreamAVerifyBeforeRelease:
    """Audit that unverified financial content is guarded and blocked on failure."""

    def test_provisional_flag_attached_to_all_business_plan_tokens(self):
        """Verify that attempting to bypass release gate fails closed and complete response is quarantined until PASS."""
        from apps.core.errors import SecurityConfigurationError
        with pytest.raises(SecurityConfigurationError):
            ChatPipeline(server_buffer_financials=False)

        pipeline = ChatPipeline(agents_enabled=False, metering_enabled=False, persist_enabled=False)
        events = list(pipeline.run("I want to start a cloud kitchen in Hyderabad with ₹5 lakh.", skip_clarify=True))
        
        token_events = [d for e, d in events if e == "token"]
        assert len(token_events) > 0
        for t in token_events:
            assert t.get("verified") is True
            assert t.get("provisional") is False
            assert t.get("execution_id")

    def test_invariant_block_withholds_deliverable_and_sanitizes_db(self, monkeypatch):
        """When output violates invariants:
        1. Deliverable SSE event is NOT emitted.
        2. Done event status is 'failed_verification'.
        3. Database persists [DELIVERABLE BLOCKED] instead of invalid numbers.
        """
        bad_response = """
## Setup Costs & Working Capital (Total: ₹5,00,000)
| Category | Budget (₹) | Specific Detail |
|---|---:|---|
| Equipment | ₹3,00,000 | Ovens |
| Working Capital Reserve | ₹1,00,000 | 1 month |
"""     # Only ₹4,00,000 allocated out of ₹5,00,000 (₹1L gap!)

        class MockRouter:
            def stream(self, *args, **kwargs):
                for line in bad_response.splitlines(keepends=True):
                    yield line

        persisted = []
        pipeline = ChatPipeline(agents_enabled=False, metering_enabled=False, persist_enabled=True)
        pipeline.router = MockRouter()
        monkeypatch.setattr(pipeline, "_persist_assistant", lambda conv, text, **kwargs: persisted.append(text))

        events = list(pipeline.run("Cloud kitchen in Hyderabad with ₹5 lakh budget.", skip_clarify=True))
        event_names = [e for e, _ in events]

        # 1. Deliverable must NOT be released
        assert "deliverable" not in event_names, "Unverified deliverable was released despite violation!"

        # 2. Verification event must have BLOCK
        verif_data = [d for e, d in events if e == "verification" and d.get("stage") == "answer"][0]
        assert verif_data["status"] == "BLOCK"
        assert verif_data["passed"] is False

        # 3. Done event must reflect failed verification
        done_data = [d for e, d in events if e == "done"][0]
        assert done_data["status"] == "failed_verification"
        assert done_data["verified"] is False

        # 4. Database persisted text must be sanitized
        assert len(persisted) == 1
        assert "[DELIVERABLE BLOCKED" in persisted[0]
        assert "₹3,00,000" not in persisted[0], "Raw unverified table leaked into database!"


# ==============================================================================
# WORKSTREAM C: RETRY CORRECTNESS & ATTEMPT ISOLATION
# ==============================================================================

class TestWorkstreamCRetryCorrectness:
    """Audit that connection failures do not concatenate partial streams or release unverified output."""

    def test_connection_failure_after_first_token_fails_closed_without_merging(self):
        """If model stream crashes halfway through a table, it must abort cleanly without merging."""
        token_count = 0

        class CrashingRouter:
            def stream(self, *args, **kwargs):
                nonlocal token_count
                yield "## Setup Costs\n| Category | Budget |\n"
                token_count += 1
                raise ProviderTimeout("Sarvam connection dropped mid-table")

        pipeline = ChatPipeline(agents_enabled=False, metering_enabled=False, persist_enabled=False)
        pipeline.router = CrashingRouter()

        events = list(pipeline.run("Start a bakery in Thrissur with ₹7 lakh budget.", skip_clarify=True))
        event_names = [e for e, _ in events]

        assert "error" in event_names
        error_data = [d for e, d in events if e == "error"][0]
        assert error_data["code"] == "provider_timeout"
        assert error_data["retryable"] is True

        # Deliverable must be withheld
        assert "deliverable" not in event_names
        done_data = [d for e, d in events if e == "done"][0]
        assert done_data["status"] == "failed"


# ==============================================================================
# WORKSTREAM D: DISTRIBUTED IDEMPOTENCY
# ==============================================================================

class TestWorkstreamDDistributedIdempotency:
    """Audit distributed idempotency across threads and independent OS processes."""

    def test_multi_thread_concurrent_idempotency_race(self):
        """Across 10 concurrent threads with the same key, exactly 1 must succeed."""
        guard = DistributedIdempotencyGuard()
        key = f"thread-test-{uuid.uuid4().hex}"
        payload = {"message": "Start a cloud kitchen"}

        results = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
            futures = [executor.submit(guard.acquire, key, payload, 30) for _ in range(10)]
            for f in concurrent.futures.as_completed(futures):
                results.append(f.result().allowed)

        assert results.count(True) == 1, f"Expected exactly 1 acquired, got {results.count(True)}"
        assert results.count(False) == 9
        guard.release(key)

    def test_multi_process_concurrent_idempotency_race(self):
        """Across 4 independent OS subprocesses with the same key, exactly 1 must succeed."""
        with tempfile.TemporaryDirectory() as tmpdir:
            key = f"process-test-{uuid.uuid4().hex}"
            payload = "test-payload-500k"
            worker_script = os.path.join(os.path.dirname(__file__), "idempotency_proc_worker.py")

            # Launch 4 independent OS processes concurrently
            procs = [
                subprocess.Popen(
                    [sys.executable, worker_script, tmpdir, key, payload],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                for _ in range(4)
            ]

            outputs = []
            for p in procs:
                stdout, _ = p.communicate(timeout=10)
                outputs.append(stdout.strip())

            acquired_count = sum(1 for o in outputs if "ACQUIRED" in o)
            rejected_count = sum(1 for o in outputs if "REJECTED" in o)

            assert acquired_count == 1, f"Multi-process race allowed {acquired_count} concurrent runs! Outputs: {outputs}"
            assert rejected_count == 3, f"Expected 3 rejections, got {rejected_count}! Outputs: {outputs}"

    def test_same_key_different_payload_rejected_as_mismatch(self):
        """Reusing an idempotency key with different parameters must be rejected."""
        guard = DistributedIdempotencyGuard()
        key = f"mismatch-test-{uuid.uuid4().hex}"
        dec1 = guard.acquire(key, {"budget": 100000}, ttl_seconds=30)
        assert dec1.allowed is True

        # Second call with different budget
        dec2 = guard.acquire(key, {"budget": 200000}, ttl_seconds=30)
        assert dec2.allowed is False
        assert dec2.status == "payload_mismatch"
        guard.release(key)

    def test_completed_execution_idempotent_recognition(self):
        """Completed execution marks key as completed and references execution_id."""
        guard = DistributedIdempotencyGuard()
        key = f"comp-test-{uuid.uuid4().hex}"
        payload = {"query": "Nizamabad tea stall"}

        dec1 = guard.acquire(key, payload, 30)
        assert dec1.allowed is True

        exec_id = "exec-test-finished-001"
        guard.complete(key, exec_id, payload, ttl_seconds=60)

        # Subsequent call with same payload recognized as completed
        dec2 = guard.acquire(key, payload, 30)
        assert dec2.allowed is False
        assert dec2.status == "completed"
        assert dec2.execution_id == exec_id
        guard.release(key)


# ==============================================================================
# WORKSTREAM E: UNIQUE IMMUTABLE EXECUTION ID INTEGRITY
# ==============================================================================

class TestWorkstreamEExecutionIdIntegrity:
    """Audit unique immutable execution ID across all SSE events."""

    def test_unbroken_unique_immutable_execution_id_lifecycle(self):
        """Every single SSE event must carry the exact same unique immutable execution_id."""
        pipeline = ChatPipeline(agents_enabled=False, metering_enabled=False, persist_enabled=False)
        events = list(pipeline.run("I want to start a tea stall in Warangal with ₹80,000.", skip_clarify=True))

        exec_ids = set()
        for evt, data in events:
            if isinstance(data, dict) and "execution_id" in data:
                exec_ids.add(data["execution_id"])

        assert len(exec_ids) == 1, f"Multiple execution IDs detected across stream: {exec_ids}"
        assert list(exec_ids)[0].startswith("exec-")

    def test_distinct_founder_sessions_generate_unique_execution_ids(self):
        """Independent executions must produce distinct, non-overlapping execution IDs."""
        pipeline = ChatPipeline(agents_enabled=False, metering_enabled=False, persist_enabled=False)
        events1 = list(pipeline.run("Prompt 1", skip_clarify=True))
        events2 = list(pipeline.run("Prompt 2", skip_clarify=True))

        id1 = [d["execution_id"] for e, d in events1 if "execution_id" in d][0]
        id2 = [d["execution_id"] for e, d in events2 if "execution_id" in d][0]

        assert id1 != id2, "Different founder executions shared the same execution ID!"
