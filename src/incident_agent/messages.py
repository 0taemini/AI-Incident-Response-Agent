from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Identifiers(BaseModel):
    model_config = ConfigDict(extra="forbid")
    analysis_job_id: str = Field(min_length=1)
    incident_id: str = Field(min_length=1)


class JobRequested(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: str = Field(min_length=1)
    event_type: Literal["analysis.job.requested.v1"]
    schema_version: Literal["1"]
    occurred_at: datetime
    aggregate_type: Literal["ANALYSIS_JOB"]
    aggregate_id: str = Field(min_length=1)
    correlation_id: str = Field(min_length=1)
    payload: Identifiers

    @model_validator(mode="after")
    def matching_aggregate(self):
        if self.aggregate_id != self.payload.analysis_job_id:
            raise ValueError("aggregate_id must match analysis_job_id")
        return self
