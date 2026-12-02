from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from incident_agent.domain.models import AnalysisJob, AnalysisResult, OutboxEvent
from incident_agent.services import (
    claim_analysis_job,
    complete_with_stub_result,
    create_analysis_job,
    create_incident,
)


def test_atomic_claim_preserves_existing_first_started_at(session_factory):
    initial = datetime(2026, 1, 1, tzinfo=UTC)
    with session_factory.begin() as session:
        incident = create_incident(session, title="First start timestamp")
        job, _ = create_analysis_job(session, incident_id=incident.id, correlation_id="test")
        job.started_at = initial
    with session_factory.begin() as session:
        assert claim_analysis_job(session, job.id)
    with session_factory() as session:
        assert session.get(AnalysisJob, job.id).started_at.replace(tzinfo=UTC) == initial


def test_job_and_outbox_are_created_in_one_transaction(session_factory) -> None:
    with session_factory.begin() as session:
        incident = create_incident(session, title="Order API returns 500")
        job, event = create_analysis_job(
            session, incident_id=incident.id, correlation_id="request_test"
        )

    with session_factory() as session:
        stored_job = session.get(AnalysisJob, job.id)
        stored_event = session.get(OutboxEvent, event.id)
        assert stored_job.state == "QUEUED"
        assert stored_job.current_stage == "WAITING_FOR_PUBLISH"
        assert stored_event.payload == {
            "analysis_job_id": job.id,
            "incident_id": incident.id,
        }
        assert stored_event.published_at is None


def test_job_and_outbox_both_rollback_on_failure(session_factory) -> None:
    with pytest.raises(RuntimeError, match="injected"), session_factory.begin() as session:
        incident = create_incident(session, title="Injected failure")
        create_analysis_job(session, incident_id=incident.id, correlation_id="request_test")
        raise RuntimeError("injected outbox transaction failure")

    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(AnalysisJob)) == 0
        assert session.scalar(select(func.count()).select_from(OutboxEvent)) == 0


def test_duplicate_delivery_only_claims_once(session_factory) -> None:
    with session_factory.begin() as session:
        incident = create_incident(session, title="Duplicate delivery")
        job, _ = create_analysis_job(
            session, incident_id=incident.id, correlation_id="request_test"
        )

    with session_factory.begin() as session:
        assert claim_analysis_job(session, job.id) is True
    with session_factory.begin() as session:
        assert claim_analysis_job(session, job.id) is False

    with session_factory() as session:
        stored = session.get(AnalysisJob, job.id)
        assert stored.state == "RUNNING"
        assert stored.current_stage == "STUB_ANALYSIS"
        assert stored.attempt_count == 1


def test_result_and_completion_are_persisted_together(session_factory) -> None:
    with session_factory.begin() as session:
        incident = create_incident(session, title="Complete stub")
        job, _ = create_analysis_job(
            session, incident_id=incident.id, correlation_id="request_test"
        )
    with session_factory.begin() as session:
        assert claim_analysis_job(session, job.id)
    with session_factory.begin() as session:
        result = complete_with_stub_result(session, job.id)

    with session_factory() as session:
        stored_job = session.get(AnalysisJob, job.id)
        stored_result = session.get(AnalysisResult, result.id)
        assert stored_job.state == "COMPLETED"
        assert stored_job.current_stage == "DONE"
        assert stored_result.payload["schema_version"] == "1.0"


def test_one_result_per_job_is_enforced(session_factory) -> None:
    with session_factory.begin() as session:
        incident = create_incident(session, title="Unique result")
        job, _ = create_analysis_job(
            session, incident_id=incident.id, correlation_id="request_test"
        )
    with session_factory.begin() as session:
        assert claim_analysis_job(session, job.id)
    with session_factory.begin() as session:
        result = complete_with_stub_result(session, job.id)

    with pytest.raises(IntegrityError), session_factory.begin() as session:
        session.add(
            AnalysisResult(
                id="result_duplicate",
                analysis_job_id=job.id,
                schema_version="1.0",
                generator_type="STUB",
                payload=result.payload,
            )
        )
