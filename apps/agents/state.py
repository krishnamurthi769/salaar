"""The shared graph state.

LangGraph owns the transitions; this module owns the shape. Three fields use a
merge reducer because independent workers write to them in the same superstep.
"""
from __future__ import annotations

from typing import Annotated, TypedDict


def merge_dicts(left: dict, right: dict) -> dict:
    """Reducer for the per-node maps: later writes win, earlier keys survive."""
    merged = dict(left or {})
    merged.update(right or {})
    return merged


def merge_lists(left: list, right: list) -> list:
    return list(left or []) + list(right or [])


class AgentState(TypedDict, total=False):
    # identity
    run_id: str
    goal: str
    correlation_id: str

    # plan
    deliverables: list[str]
    workers: list[str]
    success_criteria: list[str]

    # inputs available to workers
    evidence: list[dict]
    memory: list[dict]
    pending_tools: list[dict]
    intent_data: dict
    delegations: list[dict]
    agent_messages: list[dict]
    current_stage: str

    # working set
    worker_results: Annotated[dict, merge_dicts]
    steps: Annotated[dict, merge_dicts]
    attempts: Annotated[dict, merge_dicts]
    critique: dict
    pending_approval: dict

    # control
    rework: int
    max_rework: int
    tokens_used: int
    token_budget: int
    status: str
    error: str
    result: dict


class NodeOutcome(TypedDict, total=False):
    """What a node hands back to the graph."""

    steps: dict
    worker_results: dict
    attempts: dict
    critique: dict
    pending_approval: dict
    pending_tools: list[dict]
    intent_data: dict
    delegations: list[dict]
    agent_messages: list[dict]
    current_stage: str
    rework: int
    tokens_used: int
    status: str
    error: str
    result: dict
