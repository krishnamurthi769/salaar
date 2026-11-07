"""The tool ladder, and the instructions each agent runs under.

Two promises, both tested here:

- **A tool cannot be talked into more privilege than the run was granted.** The decision is
  Python, made before the call, not a line in a prompt the model can argue with.
- **Each agent is told something different.** A Finance agent and a Marketing agent used to
  receive the same paragraph with two words swapped, which is why their output was
  interchangeable.
"""
from __future__ import annotations

import hashlib

import pytest

from apps.agents.tools import (
    REGISTRY,
    Decision,
    Risk,
    ToolError,
    ToolPolicy,
    outranks,
    privilege_rank,
)
from apps.agents.workers import WORKERS


# ============================================================ the ladder
class TestTheLadder:
    def test_there_is_no_unrestricted_mode(self):
        """open-dot ends at DangerFullAccess because a coding agent sometimes needs it.
        SALAAR never does, so the rung does not exist and no config can reach it."""
        names = {r.name for r in Risk}
        assert "DANGER_FULL_ACCESS" not in names
        assert "danger_full_access" not in {r.value for r in Risk}

    def test_privilege_is_a_named_function_not_declaration_order(self):
        """Reordering the enum must not change what is allowed."""
        assert privilege_rank(Risk.READ_ONLY) < privilege_rank(Risk.WORKSPACE_WRITE)
        assert privilege_rank(Risk.WORKSPACE_WRITE) < privilege_rank(Risk.PROMPT)

    def test_outranks_compares_ranks(self):
        assert outranks(Risk.PROMPT, Risk.READ_ONLY)
        assert not outranks(Risk.READ_ONLY, Risk.PROMPT)
        assert not outranks(Risk.READ_ONLY, Risk.READ_ONLY)

    def test_every_tool_declares_a_risk(self):
        for name, tool in REGISTRY.items():
            assert isinstance(tool.risk, Risk), f"{name} has no declared risk"
            assert tool.summary, f"{name} has no summary"


class TestTheDecision:
    def test_a_read_only_tool_is_allowed(self):
        assert ToolPolicy().decide("calculator", {"expression": "2+2"}).allowed

    def test_an_unknown_tool_is_denied(self):
        verdict = ToolPolicy().decide("drop_tables", {})
        assert verdict.decision is Decision.DENY
        assert "no tool" in verdict.reason

    def test_a_private_url_needs_a_human(self):
        """Not a denial — a question. And ASK is never granted automatically."""
        verdict = ToolPolicy().decide("fetch_url", {"url": "http://127.0.0.1/admin"})
        assert verdict.decision is Decision.ASK

    @pytest.mark.parametrize("url", [
        "http://localhost/x", "http://10.0.0.5/x", "http://192.168.1.1/x",
        "http://169.254.169.254/latest/meta-data", "http://172.16.0.1/x",
        "http://100.64.0.1/x", "file:///etc/passwd", "gopher://x",
    ])
    def test_internal_targets_are_never_read_only(self, url):
        """The metadata endpoint is the one that matters: it hands out cloud credentials."""
        assert ToolPolicy().decide("fetch_url", {"url": url}).decision is Decision.ASK

    def test_a_public_url_is_read_only(self):
        assert ToolPolicy().decide("fetch_url", {"url": "https://example.com/a"}).allowed

    def test_a_blocklisted_tool_is_denied_whatever_the_grant(self):
        policy = ToolPolicy(granted=Risk.PROMPT, denied=frozenset({"calculator"}))
        assert policy.decide("calculator", {"expression": "1"}).decision is Decision.DENY

    def test_always_ask_wins_over_a_generous_grant(self):
        policy = ToolPolicy(granted=Risk.PROMPT, always_ask=frozenset({"calculator"}))
        assert policy.decide("calculator", {"expression": "1"}).decision is Decision.ASK

    def test_a_write_tool_is_denied_when_only_read_was_granted(self):
        from apps.agents import tools as module

        module.REGISTRY["_test_write"] = module.Tool(
            name="_test_write", summary="test only", risk=Risk.WORKSPACE_WRITE,
            execute=lambda args, **_: {"ok": True},
        )
        try:
            verdict = ToolPolicy(granted=Risk.READ_ONLY).decide("_test_write", {})
            assert verdict.decision is Decision.DENY
            assert "workspace_write" in verdict.reason
        finally:
            module.REGISTRY.pop("_test_write", None)


class TestExecution:
    def test_a_denied_call_raises_and_never_reaches_the_tool(self):
        calls = []
        from apps.agents import tools as module

        module.REGISTRY["_test_write"] = module.Tool(
            name="_test_write", summary="test only", risk=Risk.WORKSPACE_WRITE,
            execute=lambda args, **_: calls.append(1),
        )
        try:
            with pytest.raises(ToolError) as caught:
                ToolPolicy(granted=Risk.READ_ONLY).run("_test_write", {})
            assert caught.value.code == "tool_deny"
            assert calls == [], "the tool ran despite being denied"
        finally:
            module.REGISTRY.pop("_test_write", None)


# ============================================================ the calculator
class TestCalculator:
    @pytest.mark.parametrize("expression,expected", [
        ("2+2", 4), ("180*0.35", pytest.approx(63.0)),
        ("(500000-60000)/12", pytest.approx(36666.6667)),
        ("-5+3", -2), ("2**10", 1024),
    ])
    def test_it_computes(self, expression, expected):
        from apps.agents.tools import _calculator

        assert _calculator({"expression": expression})["value"] == expected

    @pytest.mark.parametrize("expression", [
        "__import__('os').system('rm -rf /')",
        "open('/etc/passwd').read()",
        "exec('print(1)')",
        "().__class__.__bases__[0].__subclasses__()",
        "2**999",
        "",
    ])
    def test_it_refuses_anything_that_is_not_arithmetic(self, expression):
        """A calculator that can reach the filesystem is not a calculator."""
        from apps.agents.tools import _calculator

        with pytest.raises(ToolError):
            _calculator({"expression": expression})


# ============================================================ the instructions
class TestAgentInstructions:
    def test_every_agent_has_instructions_of_its_own(self):
        bodies = {name: hashlib.sha256(spec.instructions.encode()).hexdigest()
                  for name, spec in WORKERS.items()}
        assert len(set(bodies.values())) == len(bodies), (
            "two agents share the same instructions — they will produce interchangeable output"
        )

    def test_the_instructions_are_substantial(self):
        for name, spec in WORKERS.items():
            assert len(spec.instructions) > 250, (
                f"{name}'s instructions are too thin to change its behaviour"
            )

    def test_the_prompt_carries_the_role_the_instructions_and_the_contract(self):
        for name, spec in WORKERS.items():
            prompt = spec.system_prompt()
            assert spec.role in prompt
            assert spec.instructions.strip()[:40] in prompt
            assert "JSON" in prompt, f"{name} is not told what shape to return"
            assert "untrusted" in prompt, f"{name} is not warned about injected content"

    def test_each_agent_is_versioned(self):
        for name, spec in WORKERS.items():
            assert spec.version >= 1
            assert spec.fingerprint == f"{name}@v{spec.version}"

    def test_a_different_agent_gets_different_guidance(self):
        """The behaviour the audit asked for, stated as a test."""
        finance = WORKERS["analysis"].system_prompt()
        marketing = WORKERS["marketing"].system_prompt()
        assert "arithmetic" in finance.lower() or "assumption" in finance.lower()
        assert "channel" in marketing.lower() or "experiment" in marketing.lower()
        assert finance != marketing

    def test_the_fingerprint_is_recorded_on_the_step_model(self):
        """So a change to how an agent thinks can be compared against earlier answers."""
        from apps.agents.models import AgentStep

        assert "prompt_version" in {f.name for f in AgentStep._meta.get_fields()}
