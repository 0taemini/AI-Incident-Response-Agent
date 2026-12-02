import asyncio

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from incident_agent.domain.models import AnalysisJob, OutboxEvent
from incident_agent.relay import relay_once
from incident_agent.services import create_analysis_job, create_incident


@pytest.mark.parametrize(
    "state,stage",
    [
        ("QUEUED", "DONE"),
        ("RUNNING", "WAITING_FOR_WORKER"),
        ("COMPLETED", "STUB_ANALYSIS"),
        ("FAILED", "DONE"),
    ],
)
def test_invalid_state_stage_rejected_by_database(session_factory, state, stage):
    with session_factory.begin() as session:
        incident = create_incident(session, title="Synthetic state constraint")
        job, _ = create_analysis_job(session, incident_id=incident.id, correlation_id="test")
    with pytest.raises(IntegrityError), session_factory.begin() as session:
        session.execute(
            update(AnalysisJob)
            .where(AnalysisJob.id == job.id)
            .values(state=state, current_stage=stage)
        )
    with session_factory() as session:
        assert session.get(AnalysisJob, job.id).state == "QUEUED"


def test_transport_failure_persists_sanitized_metadata_and_defers_publication(session_factory):
    with session_factory.begin() as session:
        incident = create_incident(session, title="Synthetic broker failure")
        _, event = create_analysis_job(session, incident_id=incident.id, correlation_id="test")

    async def unavailable(_message):
        raise ConnectionError("credential must never be persisted")

    assert asyncio.run(relay_once(session_factory, unavailable)) == 0
    assert asyncio.run(relay_once(session_factory, unavailable)) == 0
    with session_factory() as session:
        stored = session.scalar(select(OutboxEvent).where(OutboxEvent.id == event.id))
        assert stored.publish_attempt_count == 1
        assert stored.last_publish_error == "BROKER_TRANSPORT_FAILURE"
        assert stored.next_publish_attempt_at is not None
        assert stored.published_at is None
