from copy import deepcopy

import pytest
from sqlalchemy import event, func, select

from incident_agent.domain.models import AnalysisJob, AnalysisResult, OutboxEvent
from incident_agent.domain.result_contract import FIXED_STUB_RESULT, ResultContractError
from incident_agent.services import (
    claim_analysis_job,
    complete_with_stub_result,
    create_analysis_job,
    create_incident,
)


def test_outbox_insert_failure_rolls_back_job(session_factory):
    with session_factory.begin() as session:
        incident = create_incident(session, title="Synthetic insert failure")

    def fail_insert(*_args):
        raise RuntimeError("injected outbox insert failure")

    event.listen(OutboxEvent, "before_insert", fail_insert)
    try:
        with pytest.raises(RuntimeError, match="injected"), session_factory.begin() as session:
            create_analysis_job(session, incident_id=incident.id, correlation_id="failure-test")
    finally:
        event.remove(OutboxEvent, "before_insert", fail_insert)
    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(AnalysisJob)) == 0
        assert session.scalar(select(func.count()).select_from(OutboxEvent)) == 0


def test_completion_update_failure_rolls_back_inserted_result(session_factory):
    with session_factory.begin() as session:
        incident = create_incident(session, title="Synthetic completion failure")
        job, _ = create_analysis_job(
            session, incident_id=incident.id, correlation_id="failure-test"
        )
    with session_factory.begin() as session:
        assert claim_analysis_job(session, job.id)

    def fail_completion(_mapper, _connection, target):
        if target.state == "COMPLETED":
            raise RuntimeError("injected completion update failure")

    event.listen(AnalysisJob, "before_update", fail_completion)
    try:
        with pytest.raises(RuntimeError, match="injected"), session_factory.begin() as session:
            complete_with_stub_result(session, job.id)
    finally:
        event.remove(AnalysisJob, "before_update", fail_completion)
    with session_factory() as session:
        stored = session.get(AnalysisJob, job.id)
        assert (stored.state, stored.current_stage) == ("RUNNING", "STUB_ANALYSIS")
        assert session.scalar(select(func.count()).select_from(AnalysisResult)) == 0


def test_terminal_job_rejects_duplicate_claim_and_completion(session_factory):
    with session_factory.begin() as session:
        incident = create_incident(session, title="Synthetic terminal state")
        job, _ = create_analysis_job(session, incident_id=incident.id, correlation_id="test")
    with session_factory.begin() as session:
        assert claim_analysis_job(session, job.id)
        complete_with_stub_result(session, job.id)
    with session_factory.begin() as session:
        assert not claim_analysis_job(session, job.id)
    with pytest.raises(ValueError, match="RUNNING"), session_factory.begin() as session:
        complete_with_stub_result(session, job.id)


def test_invalid_result_never_persists_or_completes_job(session_factory, monkeypatch):
    with session_factory.begin() as session:
        incident = create_incident(session, title="Invalid result injection")
        job, _ = create_analysis_job(session, incident_id=incident.id, correlation_id="test")
    with session_factory.begin() as session:
        assert claim_analysis_job(session, job.id)
    invalid = deepcopy(FIXED_STUB_RESULT)
    invalid["root_cause_candidates"][0]["supporting_evidence_ids"] = ["missing"]
    monkeypatch.setattr("incident_agent.services.FIXED_STUB_RESULT", invalid)
    with pytest.raises(ResultContractError), session_factory.begin() as session:
        complete_with_stub_result(session, job.id)
    with session_factory() as session:
        assert session.get(AnalysisJob, job.id).state == "RUNNING"
        assert session.scalar(select(func.count()).select_from(AnalysisResult)) == 0
