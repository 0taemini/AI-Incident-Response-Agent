"""Strict executable payload schema 1.0; cross-references live in result_contract."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

NonEmpty = Annotated[str, Field(min_length=1)]


class SchemaModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Candidate(SchemaModel):
    candidate_id: NonEmpty
    title: NonEmpty
    description: NonEmpty
    evidence_strength: Literal["UNKNOWN", "LOW", "MEDIUM", "HIGH"]
    supporting_evidence_ids: list[NonEmpty]
    contradicting_evidence_ids: list[NonEmpty]


class Action(SchemaModel):
    action_id: NonEmpty
    description: NonEmpty
    rationale: NonEmpty = Field(default="", validate_default=False)


class Evidence(SchemaModel):
    evidence_id: NonEmpty
    source_type: Literal["LOG", "RUNBOOK", "GITHUB", "PAST_INCIDENT", "METRIC"]
    source_reference: NonEmpty
    excerpt: str = ""
    content_hash: NonEmpty = Field(default="", validate_default=False)


class ResultPayload(SchemaModel):
    schema_version: Literal["1.0"]
    summary: NonEmpty
    root_cause_candidates: list[Candidate]
    recommended_actions: list[Action]
    limitations: list[NonEmpty]
    evidence_registry: list[Evidence]
