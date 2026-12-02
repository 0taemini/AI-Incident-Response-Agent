import json
import os
import socket
import threading
import time

import httpx
import pytest
import uvicorn

from incident_agent.api import create_app
from incident_agent.services import claim_analysis_job, complete_with_stub_result


def next_event(lines):
    name = None
    for line in lines:
        if line.startswith("event: "):
            name = line.removeprefix("event: ")
        if line.startswith("data: "):
            return name, json.loads(line.removeprefix("data: "))
    raise AssertionError("stream ended without event")


def test_live_sse_progress_disconnect_and_reconnect(session_factory):
    if not os.environ.get("TEST_DATABASE_URL"):
        pytest.skip("live concurrent HTTP test requires TEST_DATABASE_URL")
    app = create_app(session_factory, profile="local", poll_seconds=0.02)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 5
        while not server.started:
            if not thread.is_alive() or time.monotonic() > deadline:
                raise AssertionError("test HTTP server failed to start")
            time.sleep(0.01)
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=5) as client:
            incident = client.post("/api/v1/incidents", json={"title": "Live SSE synthetic"}).json()
            job = client.post(incident["links"]["create_analysis_job"], json={}).json()
            with client.stream("GET", job["links"]["events"]) as response:
                lines = response.iter_lines()
                name, data = next_event(lines)
                assert name == "job.snapshot" and data["state"] == "QUEUED"
                with session_factory.begin() as session:
                    assert claim_analysis_job(session, job["analysis_job_id"])
                name, data = next_event(lines)
                assert name == "job.progress" and data["stage"] == "STUB_ANALYSIS"
                assert "percentage" not in data
            # Closing the HTTP stream must not cancel execution or change persistent state.
            with client.stream("GET", job["links"]["events"]) as response:
                lines = response.iter_lines()
                name, data = next_event(lines)
                assert name == "job.snapshot" and data["state"] == "RUNNING"
                with session_factory.begin() as session:
                    complete_with_stub_result(session, job["analysis_job_id"])
                name, data = next_event(lines)
                assert name == "job.terminal" and data["state"] == "COMPLETED"
            assert client.get(job["links"]["self"]).json()["state"] == "COMPLETED"
            with client.stream(
                "GET", job["links"]["events"], headers={"Last-Event-ID": "old"}
            ) as response:
                name, data = next_event(response.iter_lines())
                assert name == "job.snapshot"
                assert data["state"] == "COMPLETED" and data["result_available"] is True
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        listener.close()
        assert not thread.is_alive()
