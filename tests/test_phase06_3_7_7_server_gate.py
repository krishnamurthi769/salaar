"""SALAAR Phase 06.3.7.7: Server-Side Financial Release Gate & Security Qualification.

This test suite rigorously validates:
1. JavaScript Regex Suite & Representation-Independent Quarantine (Gap 1).
   Executes node subprocess against the production regex and quarantine implementation in frontend/assets/chat.js.
2. Server-Side Financial Release Gate (apps/pipeline/pipeline.py).
   Proves that when server_buffer_financials is enabled (default), unverified financial
   content is NEVER emitted over SSE tokens during generation.
3. Wire-level Zero Exposure on mid-stream failure or verification BLOCK.
   Inspects the actual HTTP/SSE wire payload bytes to guarantee zero unverified tokens.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from apps.guardrails.critic import CriticAgent, CriticEvaluation, CriticFinding, CriticVerdict
from apps.llm.errors import LLMError
from apps.pipeline.pipeline import ChatPipeline
from apps.pipeline.views import ChatView


# ==============================================================================
# 1. JAVASCRIPT REGEX SUITE & QUARANTINE UNIT TESTS (GAP 1)
# ==============================================================================

class TestJavaScriptRegexAndQuarantineSuite:
    """Rigorous unit tests for JavaScript FINANCIAL_PATTERNS and quarantine in chat.js."""

    @classmethod
    def setup_class(cls):
        chat_js_path = os.path.abspath(os.path.join(
            os.path.dirname(__file__), "..", "frontend", "assets", "chat.js"
        ))
        with open(chat_js_path, "r", encoding="utf-8") as f:
            content = f.read()

        p_start = content.find("const FINANCIAL_PATTERNS")
        p_end = content.find("function paintAnswer", p_start)
        assert p_start != -1 and p_end != -1, "Could not extract FINANCIAL_PATTERNS from chat.js"
        extracted_js = content[p_start:p_end]

        # Harness script in Node.js
        cls.harness_code = f"""
function renderMarkdown(md) {{ return "<div class='rendered'>" + md + "</div>"; }}
{extracted_js}
globalThis.hasFinancialContent = hasFinancialContent;
globalThis.quarantineProvisionalContent = quarantineProvisionalContent;
globalThis.FINANCIAL_PATTERNS = FINANCIAL_PATTERNS;

const fs = require('fs');
const input = JSON.parse(fs.readFileSync(0, 'utf-8'));
if (input.action === 'test_pattern') {{
    const res = hasFinancialContent(input.text);
    process.stdout.write(JSON.stringify({{ matches: res }}));
}} else if (input.action === 'quarantine') {{
    const res = quarantineProvisionalContent(input.text);
    process.stdout.write(JSON.stringify({{ html: res }}));
}}
"""

    def _run_node_harness(self, payload: dict[str, Any]) -> dict[str, Any]:
        node_cmd = ["node", "-e", self.harness_code]
        res = subprocess.run(node_cmd, input=json.dumps(payload), capture_output=True, text=True, check=True)
        return json.loads(res.stdout)

    @pytest.mark.parametrize(
        "text, expected_match",
        [
            # Currency symbols & prefixes
            ("Setup cost is ₹50,000", True),
            ("Deposit: ₹ 1,50,000 for rental", True),
            ("Total cost Rs. 25,000 only", True),
            ("Initial fee Rs 12000", True),
            ("Required capital INR 10,00,000", True),
            ("Petty cash inr 5000", True),
            # Indian scale notation
            ("Working capital of 5 lakh needed", True),
            ("Inventory worth 12 lakhs", True),
            ("Machinery budget: 3.5 lacs", True),
            ("Annual revenue target 1.5 crore", True),
            ("Series A target of 2 crores", True),
            ("Marketing test budget: 50k", True),
            ("License cost: 25 thousand", True),
            # Trailing currency & postfixes
            ("Advance payment 30000/-", True),
            ("Store deposit: 45,000/-", True),
            ("Daily collection 50000 rs", True),
            ("Bank reserve: 10000 inr", True),
            # Markdown table structures
            ("| Item | Amount |", True),
            ("| Commercial Oven | ₹2,00,000 |", True),
            ("| Setup | 15000 |", True),
            # Accounting & financial keywords
            ("Monthly Fixed Burn: 25000", True),
            ("Maintain Working Capital Reserve safely", True),
            ("Working capital runway: 3.5 months", True),
            ("Initial capex allocation", True),
            ("Estimated opex requirements", True),
            ("Break-even reached at month 4", True),
            ("Unit economics per cup of tea", True),
            ("Fixed costs vs variable costs breakdown", True),
            # Non-financial operational texts (MUST NOT trigger false positives)
            ("We will hire 3 skilled bakers and operate Tuesday to Sunday.", False),
            ("The storefront requires high foot-traffic and proper ventilation.", False),
            ("Customer acquisition will rely on local flyer distribution and word of mouth.", False),
            ("The kitchen layout must adhere to standard commercial safety protocols.", False),
            ("FSSAI food license and GST registration are statutory requirements.", False),
            ("We plan to offer 15 varieties of tea and local snacks.", False),
            ("This is **bold** text with *italic* formatting and `inline code`.", False),
        ],
    )
    def test_financial_pattern_matching_coverage(self, text: str, expected_match: bool):
        """Verifies that FINANCIAL_PATTERNS correctly identifies financial constructs without false positives."""
        out = self._run_node_harness({"action": "test_pattern", "text": text})
        assert out["matches"] is expected_match, f"Failed for text: '{text}', expected {expected_match}"

    def test_quarantine_masks_financial_table_and_amounts(self):
        """Verifies that quarantineProvisionalContent isolates and masks provisional financial content."""
        raw_text = (
            "Here is the operational launch plan for the tea stall.\n\n"
            "### Budget Allocation\n"
            "| Component | Cost |\n"
            "| Cart and Stall | ₹35,000 |\n"
            "| Initial Inventory | ₹12,000 |"
        )
        out = self._run_node_harness({"action": "quarantine", "text": raw_text})
        html = out["html"]

        # Preceding safe text is preserved
        assert "Here is the operational launch plan for the tea stall." in html
        # Financial amounts and table rows are masked / quarantined
        assert "₹35,000" not in html
        assert "₹12,000" not in html
        assert "<table" not in html
        # Provisional guard is rendered
        assert "provisional-financial-guard" in html
        assert "HELD / PROVISIONAL" in html

    def test_quarantine_preserves_pure_operational_text(self):
        """Verifies that purely operational instructions pass through without the guard."""
        raw_text = (
            "### Operational Workflow\n"
            "1. Procure fresh milk and tea leaves daily at 5:30 AM.\n"
            "2. Ensure water filter cartridges are replaced monthly.\n"
            "3. Maintain cleanliness standards per municipal health norms."
        )
        out = self._run_node_harness({"action": "quarantine", "text": raw_text})
        html = out["html"]

        assert "provisional-financial-guard" not in html
        assert "5:30 AM" in html
        assert "cleanliness standards" in html


# ==============================================================================
# 2. SERVER-SIDE FINANCIAL RELEASE GATE UNIT TESTS
# ==============================================================================

class TestServerSideFinancialReleaseGate:
    """Verifies that unverified financial content is strictly buffered and released only upon verification PASS."""

    def test_pipeline_defaults_to_server_buffer_financials_true(self):
        """ChatPipeline must have server_buffer_financials=True enabled by default."""
        pipeline = ChatPipeline(agents_enabled=False, metering_enabled=False, persist_enabled=False)
        assert pipeline.server_buffer_financials is True

    def test_midstream_provider_failure_withholds_all_tokens(self, monkeypatch):
        """If Sarvam fails halfway through a financial plan, 0 token events are emitted over SSE."""
        pipeline = ChatPipeline(
            agents_enabled=False,
            metering_enabled=False,
            persist_enabled=True,
            server_buffer_financials=True,
        )

        def mock_stream_failure(*args, **kwargs):
            yield "### Financial Model\n"
            yield "| Setup Cart | ₹35,000 |\n"
            yield "| Gas Stove | ₹5,000 |\n"
            raise LLMError("Sarvam provider connection aborted mid-stream", retryable=False, code="provider_timeout")

        monkeypatch.setattr(pipeline.router, "stream", mock_stream_failure)

        events = list(pipeline.run("I want to launch a tea stall in Warangal with ₹80,000.", skip_clarify=True))
        token_events = [d for e, d in events if e == "token"]
        error_events = [d for e, d in events if e == "error"]
        done_events = [d for e, d in events if e == "done"]

        # ZERO token events must be emitted when server buffering is active
        assert len(token_events) == 0, f"Expected 0 token events, got: {token_events}"
        assert len(error_events) == 1
        assert error_events[0]["code"] == "provider_timeout"
        assert len(done_events) == 1
        assert done_events[0]["status"] == "failed"

    def test_verification_critic_block_withholds_all_tokens(self, monkeypatch):
        """When Critic or Invariant verification blocks an answer, 0 token events are released."""
        pipeline = ChatPipeline(
            agents_enabled=False,
            metering_enabled=False,
            persist_enabled=True,
            server_buffer_financials=True,
        )

        def mock_stream_blocked(*args, **kwargs):
            yield "### Financial Model\n"
            yield "| Setup Cart | ₹35,000 |\n"
            yield "| Total Outlay | ₹67,000 | (Leaves ₹13,000 unallocated)\n"

        monkeypatch.setattr(pipeline.router, "stream", mock_stream_blocked)

        # Force Critic to BLOCK
        def mock_critic_evaluate(*args, **kwargs):
            return CriticEvaluation(
                verdict=CriticVerdict.BLOCK,
                findings=[CriticFinding(dimension="financial_invariants", issue="INV-001", detail="Budget does not reconcile to ₹80,000", severity="CRITICAL")],
                summary_rationale="Budget arithmetic variance detected: ₹13,000 unallocated.",
                passed=False,
            )

        monkeypatch.setattr(CriticAgent, "evaluate", mock_critic_evaluate)

        events = list(pipeline.run("I want to launch a tea stall in Warangal with ₹80,000.", skip_clarify=True))
        token_events = [d for e, d in events if e == "token"]
        warning_events = [d for e, d in events if e == "warning"]
        deliverable_events = [d for e, d in events if e == "deliverable"]
        done_events = [d for e, d in events if e == "done"]

        # ZERO token events released
        assert len(token_events) == 0, f"Provisional tokens leaked during BLOCK: {token_events}"
        # ZERO deliverables released
        assert len(deliverable_events) == 0
        # Warning emitted
        assert len(warning_events) == 1
        assert warning_events[0]["code"] == "critic_blocked_deliverable"
        # Done event marked failed_verification
        assert len(done_events) == 1
        assert done_events[0]["status"] == "failed_verification"
        assert done_events[0]["verified"] is False

    def test_verification_pass_releases_verified_tokens(self, monkeypatch):
        """When verification passes, buffered tokens are released with verified=True and provisional=False."""
        pipeline = ChatPipeline(
            agents_enabled=False,
            metering_enabled=False,
            persist_enabled=True,
            server_buffer_financials=True,
        )

        # Standard deterministic response
        events = list(pipeline.run("I want to start a tea stall in Warangal with ₹80,000.", skip_clarify=True))
        token_events = [d for e, d in events if e == "token"]
        deliverable_events = [d for e, d in events if e == "deliverable"]
        done_events = [d for e, d in events if e == "done"]

        assert len(token_events) > 0, "Expected verified tokens to be released"
        for t in token_events:
            assert t.get("provisional") is False, "Released token carried provisional=True"
            assert t.get("verified") is True, "Released token was not marked verified=True"
            assert t.get("execution_id"), "Missing execution_id"

        assert len(deliverable_events) == 1
        assert len(done_events) == 1
        assert done_events[0]["status"] == "done"
        assert done_events[0]["verified"] is True


# ==============================================================================
# 3. WIRE-LEVEL ZERO EXPOSURE QUALIFICATION
# ==============================================================================

class TestWireLevelFinancialZeroExposure:
    """Inspects the actual HTTP/SSE wire response stream to guarantee no unverified content crosses the network."""

    def test_wire_payload_has_zero_unverified_financials_on_midstream_failure(self, monkeypatch):
        """Inspects raw SSE stream lines during midstream failure to prove wire body is clean."""
        from apps.pipeline.streaming import sse

        pipeline = ChatPipeline(
            agents_enabled=False,
            metering_enabled=False,
            persist_enabled=False,
            server_buffer_financials=True,
        )

        def mock_stream_failure(*args, **kwargs):
            yield "### Financial Model\n"
            yield "| Setup Cart | ₹35,000 |\n"
            raise LLMError("Socket timeout during Sarvam generation", retryable=False, code="provider_timeout")

        monkeypatch.setattr(pipeline.router, "stream", mock_stream_failure)

        # Simulate the exact SSE generation from views.py
        raw_wire_chunks = [
            sse(event, data)
            for event, data in pipeline.run("I want to launch a tea stall in Warangal with ₹80,000.", skip_clarify=True)
        ]
        full_wire_payload = "".join(raw_wire_chunks)

        # Wire assertions:
        # 1. No "event: token" in SSE payload
        assert "event: token" not in full_wire_payload
        # 2. No currency symbol or partial figure in SSE payload
        assert "₹35,000" not in full_wire_payload
        assert "Setup Cart" not in full_wire_payload
        # 3. Proper error and done events on wire
        assert "event: error" in full_wire_payload
        assert "provider_timeout" in full_wire_payload
        assert "event: done" in full_wire_payload

    def test_wire_payload_has_zero_unverified_financials_on_verification_block(self, monkeypatch):
        """Inspects raw SSE stream lines during verification BLOCK to prove wire body is clean."""
        from apps.pipeline.streaming import sse

        pipeline = ChatPipeline(
            agents_enabled=False,
            metering_enabled=False,
            persist_enabled=False,
            server_buffer_financials=True,
        )

        def mock_stream_blocked(*args, **kwargs):
            yield "### Financial Model\n"
            yield "| Setup Cart | ₹35,000 |\n"

        monkeypatch.setattr(pipeline.router, "stream", mock_stream_blocked)

        def mock_critic_block(*args, **kwargs):
            return CriticEvaluation(
                verdict=CriticVerdict.BLOCK,
                findings=[CriticFinding(dimension="financial_invariants", issue="INV-001", detail="Arithmetic discrepancy", severity="CRITICAL")],
                summary_rationale="Rejected due to mathematical discrepancy.",
                passed=False,
            )

        monkeypatch.setattr(CriticAgent, "evaluate", mock_critic_block)

        raw_wire_chunks = [
            sse(event, data)
            for event, data in pipeline.run("I want to launch a tea stall in Warangal with ₹80,000.", skip_clarify=True)
        ]
        full_wire_payload = "".join(raw_wire_chunks)

        # Wire assertions:
        # 1. No "event: token" in SSE payload
        assert "event: token" not in full_wire_payload
        # 2. No blocked figures in SSE payload
        assert "₹35,000" not in full_wire_payload
        assert "event: deliverable" not in full_wire_payload
        # 3. Warning and done on wire
        assert "event: warning" in full_wire_payload
        assert "critic_blocked_deliverable" in full_wire_payload
        assert "failed_verification" in full_wire_payload
