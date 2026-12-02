"""Execution lifecycle only; no Incident/Document commands or broker publication."""

from collections.abc import Callable

from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker

from incident_agent.domain.models import AnalysisJob, utc_now
from incident_agent.messages import JobRequested
from incident_agent.services import claim_analysis_job, complete_with_stub_result


class PermanentAnalysisError(Exception):
    """Known permanent analysis failure; infrastructure errors propagate."""


def execute_job(
    factory: sessionmaker[Session], envelope: dict, *, analyze: Callable[[], None] = lambda: None
) -> bool:
    message = JobRequested.model_validate(envelope)
    job_id = message.payload.analysis_job_id
    with factory.begin() as session:
        if not claim_analysis_job(session, job_id):
            return False
    try:
        analyze()
    except PermanentAnalysisError:
        with factory.begin() as session:
            session.execute(
                update(AnalysisJob)
                .where(AnalysisJob.id == job_id, AnalysisJob.state == "RUNNING")
                .values(
                    state="FAILED",
                    current_stage="FAILED",
                    completed_at=utc_now(),
                    last_error="WORKER_EXECUTION_FAILED: permanent stub analysis failure",
                )
            )
        return True
    # Persistence failures propagate; do not misclassify infrastructure as permanent analysis failure.
    with factory.begin() as session:
        complete_with_stub_result(session, job_id)
    return True
