from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from pydantic import ValidationError

from incident_agent.domain.result_schema import ResultPayload


class ResultContractError(ValueError):
    pass


FIXED_STUB_RESULT: dict[str, Any] = {
    "schema_version": "1.0",
    "summary": "Stub analysis completed. No external evidence was collected.",
    "root_cause_candidates": [
        {
            "candidate_id": "rc_stub_001",
            "title": "Stub root cause candidate",
            "description": (
                "This candidate exists only to validate the result contract and is not an "
                "AI-derived diagnosis."
            ),
            "evidence_strength": "UNKNOWN",
            "supporting_evidence_ids": [],
            "contradicting_evidence_ids": [],
        }
    ],
    "recommended_actions": [
        {
            "action_id": "action_stub_001",
            "description": "Review the incident details manually.",
            "rationale": (
                "The vertical slice does not execute AI analysis or collect operational evidence."
            ),
        }
    ],
    "limitations": [
        "This result is a fixed fixture and is not an AI-derived diagnosis.",
        "No OpenAI, LangGraph, RAG, GitHub, document, or metric evidence was used.",
    ],
    "evidence_registry": [],
}


def _require_unique(values: Iterable[str], field: str) -> None:
    items = list(values)
    if len(items) != len(set(items)):
        raise ResultContractError(f"{field} values must be unique")


def validate_result(envelope_version: str, generator_type: str, payload: dict[str, Any]) -> None:
    try:
        ResultPayload.model_validate(payload)
    except ValidationError as exc:
        raise ResultContractError("payload fields do not match schema 1.0") from exc
    required = {
        "schema_version",
        "summary",
        "root_cause_candidates",
        "recommended_actions",
        "limitations",
        "evidence_registry",
    }
    if set(payload) != required:
        raise ResultContractError("payload fields do not match schema 1.0")
    if envelope_version != payload["schema_version"] or envelope_version != "1.0":
        raise ResultContractError("envelope and payload schema versions must match 1.0")
    if generator_type != "STUB":
        raise ResultContractError("the first vertical slice only accepts STUB results")
    if not isinstance(payload["summary"], str) or not payload["summary"].strip():
        raise ResultContractError("summary must be a non-empty string")

    candidates = payload["root_cause_candidates"]
    actions = payload["recommended_actions"]
    evidence = payload["evidence_registry"]
    if not all(
        isinstance(value, list) for value in (candidates, actions, evidence, payload["limitations"])
    ):
        raise ResultContractError("result collections must be arrays")

    _require_unique((item["candidate_id"] for item in candidates), "candidate_id")
    _require_unique((item["action_id"] for item in actions), "action_id")
    _require_unique((item["evidence_id"] for item in evidence), "evidence_id")
    evidence_ids = {item["evidence_id"] for item in evidence}

    for candidate in candidates:
        allowed = {
            "candidate_id",
            "title",
            "description",
            "evidence_strength",
            "supporting_evidence_ids",
            "contradicting_evidence_ids",
        }
        if set(candidate) != allowed:
            raise ResultContractError("candidate fields do not match schema 1.0")
        supporting = candidate["supporting_evidence_ids"]
        contradicting = candidate["contradicting_evidence_ids"]
        _require_unique(supporting, "supporting_evidence_ids")
        _require_unique(contradicting, "contradicting_evidence_ids")
        if not set(supporting + contradicting) <= evidence_ids:
            raise ResultContractError("candidate references unknown evidence")
        if set(supporting) & set(contradicting):
            raise ResultContractError("evidence cannot both support and contradict a candidate")
        if not evidence and candidate["evidence_strength"] != "UNKNOWN":
            raise ResultContractError("STUB candidates without evidence must use UNKNOWN strength")
