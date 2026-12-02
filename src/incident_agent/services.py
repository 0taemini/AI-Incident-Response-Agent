from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from uuid import uuid4

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from incident_agent.domain.models import AnalysisJob, AnalysisResult, Incident, OutboxEvent, utc_now
from incident_agent.domain.result_contract import FIXED_STUB_RESULT, validate_result


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"


def create_incident(session: Session, *, title: str, description: str | None = None) -> Incident:
    normalized = title.strip()
    if not normalized:
        raise ValueError("title must not be empty")
    incident = Incident(id=new_id("inc"), title=normalized, description=description)
    session.add(incident)
    session.flush()
    return incident


def create_analysis_job(
    session: Session, *, incident_id: str, correlation_id: str
) -> tuple[AnalysisJob, OutboxEvent]:
    if session.get(Incident, incident_id) is None:
        raise LookupError("incident not found")
    now = utc_now()
    job = AnalysisJob(
        id=new_id("job"),
        incident_id=incident_id,
        state="QUEUED",
        current_stage="WAITING_FOR_PUBLISH",
        attempt_count=0,
        created_at=now,
        updated_at=now,
    )
    event = OutboxEvent(
        id=new_id("outbox"),
        event_type="analysis.job.requested.v1",
        schema_version="1",
        occurred_at=now,
        aggregate_type="ANALYSIS_JOB",
        aggregate_id=job.id,
        correlation_id=correlation_id,
        payload={"analysis_job_id": job.id, "incident_id": incident_id},
    )
    session.add_all([job, event])
    session.flush()
    return job, event


def claim_analysis_job(
    session: Session, analysis_job_id: str, *, now: datetime | None = None
) -> bool:
    claimed_at = now or utc_now()
    statement = (
        update(AnalysisJob)
        .where(AnalysisJob.id == analysis_job_id, AnalysisJob.state == "QUEUED")
        .values(
            state="RUNNING",
            current_stage="STUB_ANALYSIS",
            attempt_count=AnalysisJob.attempt_count + 1,
            started_at=func.coalesce(AnalysisJob.started_at, claimed_at),
            updated_at=claimed_at,
        )
    )
    return session.execute(statement).rowcount == 1


def complete_with_stub_result(session: Session, analysis_job_id: str) -> AnalysisResult:
    job = session.scalar(
        select(AnalysisJob).where(AnalysisJob.id == analysis_job_id).with_for_update()
    )
    if job is None:
        raise LookupError("analysis job not found")
    if job.state != "RUNNING":
        raise ValueError("only a RUNNING job can be completed")

    payload = deepcopy(FIXED_STUB_RESULT)
    validate_result("1.0", "STUB", payload)
    now = utc_now()
    result = AnalysisResult(
        id=new_id("result"),
        analysis_job_id=job.id,
        schema_version="1.0",
        generator_type="STUB",
        payload=payload,
        created_at=now,
    )
    session.add(result)
    job.current_stage = "PERSISTING_RESULT"
    session.flush()
    job.state = "COMPLETED"
    job.current_stage = "DONE"
    job.completed_at = now
    job.updated_at = now
    session.flush()
    return result
