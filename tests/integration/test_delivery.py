import asyncio

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from incident_agent.domain.models import AnalysisJob, AnalysisResult, OutboxEvent
from incident_agent.messages import JobRequested
from incident_agent.relay import relay_once
from incident_agent.services import create_analysis_job, create_incident
from incident_agent.worker import PermanentAnalysisError, execute_job


@pytest.fixture
def queued(session_factory):
    with session_factory.begin() as session:
        incident = create_incident(session, title="Synthetic delivery case")
        job, event = create_analysis_job(session, incident_id=incident.id, correlation_id="test")
        message = JobRequested(
            event_id=event.id,
            event_type=event.event_type,
            schema_version=event.schema_version,
            occurred_at=event.occurred_at,
            aggregate_type=event.aggregate_type,
            aggregate_id=event.aggregate_id,
            correlation_id=event.correlation_id,
            payload=event.payload,
        ).model_dump(mode="json")
    return job.id, event.id, message


def test_consumer_finishes_before_publication_record_without_regression(session_factory, queued):
    job_id, event_id, _ = queued

    async def publish(message):
        assert execute_job(session_factory, message)
        assert not execute_job(session_factory, message)

    assert asyncio.run(relay_once(session_factory, publish)) == 1
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        assert (job.state, job.current_stage, job.attempt_count) == ("COMPLETED", "DONE", 1)
        assert session.get(OutboxEvent, event_id).published_at is not None
        assert session.scalar(select(func.count()).select_from(AnalysisResult)) == 1


def test_publish_ack_loss_causes_same_event_republication_without_duplicate_result(
    session_factory, queued
):
    job_id, event_id, _ = queued
    delivered = []

    async def lost_ack(message):
        delivered.append(message["event_id"])
        execute_job(session_factory, message)
        raise ConnectionError("injected publication acknowledgement loss")

    with pytest.raises(ConnectionError):
        asyncio.run(relay_once(session_factory, lost_ack))
    with session_factory() as session:
        assert session.get(OutboxEvent, event_id).published_at is None

    async def recovered_publish(message):
        delivered.append(message["event_id"])
        assert execute_job(session_factory, message) is False

    asyncio.run(relay_once(session_factory, recovered_publish))
    assert delivered == [event_id, event_id]
    with session_factory() as session:
        assert session.get(AnalysisJob, job_id).state == "COMPLETED"
        assert session.scalar(select(func.count()).select_from(AnalysisResult)) == 1


def test_permanent_analysis_failure_is_sanitized(session_factory, queued):
    job_id, _, message = queued

    def failure():
        raise PermanentAnalysisError("secret must not be persisted")

    assert execute_job(session_factory, message, analyze=failure)
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        assert job.state == "FAILED"
        assert "secret" not in job.last_error
        assert job.result is None
    assert not execute_job(session_factory, message)


def test_unknown_message_version_rejected_before_claim(session_factory, queued):
    job_id, _, message = queued
    message["schema_version"] = "2"
    with pytest.raises(ValidationError):
        execute_job(session_factory, message)
    with session_factory() as session:
        assert session.get(AnalysisJob, job_id).attempt_count == 0


def test_publication_without_consumer_updates_only_queued_stage(session_factory, queued):
    async def publish(_message):
        pass

    asyncio.run(relay_once(session_factory, publish))
    with session_factory() as session:
        job = session.get(AnalysisJob, queued[0])
        assert (job.state, job.current_stage) == ("QUEUED", "WAITING_FOR_WORKER")
