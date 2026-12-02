import pytest
from fastapi.testclient import TestClient

from incident_agent.api import create_app
from incident_agent.services import claim_analysis_job, complete_with_stub_result


@pytest.fixture
def client(session_factory):
    with TestClient(create_app(session_factory, profile="local")) as client:
        yield client


def test_api_happy_path_and_result_availability(client, session_factory):
    incident = client.post("/api/v1/incidents", json={"title": "  Synthetic incident  "})
    assert incident.status_code == 201
    assert incident.json()["title"] == "Synthetic incident"
    job_response = client.post(incident.json()["links"]["create_analysis_job"], json={})
    assert job_response.status_code == 202
    job = job_response.json()
    assert job["state"] == "QUEUED"
    assert job["current_stage"] == "WAITING_FOR_PUBLISH"
    assert client.get(job["links"]["result"]).status_code == 409
    with session_factory.begin() as session:
        assert claim_analysis_job(session, job["analysis_job_id"])
    with session_factory.begin() as session:
        complete_with_stub_result(session, job["analysis_job_id"])
    assert client.get(job["links"]["self"]).json()["result_available"] is True
    assert client.get(job["links"]["result"]).json()["generator_type"] == "STUB"
    stream = client.get(job["links"]["events"], headers={"Last-Event-ID": "ignored"})
    assert "event: job.snapshot" in stream.text
    assert '"state": "COMPLETED"' in stream.text
    assert "id:" not in stream.text


@pytest.mark.parametrize("body", [{"title": " "}, {"title": "x", "secret": "x"}, {"title": 1}])
def test_invalid_requests_return_sanitized_400(client, body):
    response = client.post("/api/v1/incidents", json=body)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_missing_resources_and_unknown_job_fields(client):
    assert client.get("/api/v1/analysis-jobs/missing").status_code == 404
    assert client.get("/api/v1/analysis-jobs/missing/events").status_code == 404
    assert client.post("/api/v1/incidents/missing/analysis-jobs").status_code == 404
    incident = client.post("/api/v1/incidents", json={"title": "test"}).json()
    assert (
        client.post(incident["links"]["create_analysis_job"], json={"model": "x"}).status_code
        == 400
    )


def test_authentication_bypass_requires_explicit_local_profile(session_factory):
    with pytest.raises(ValueError, match="local"):
        create_app(session_factory, profile="production")
