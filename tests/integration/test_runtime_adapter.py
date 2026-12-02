import asyncio
import importlib
import os
from uuid import uuid4

import pytest
from redis.asyncio import Redis
from sqlalchemy import text
from taskiq.receiver import Receiver

from incident_agent.domain.models import AnalysisJob
from incident_agent.relay import relay_once
from incident_agent.services import create_analysis_job, create_incident


def test_production_task_adapter_uses_its_own_database_session(session_factory, monkeypatch):
    if not os.environ.get("TEST_DATABASE_URL") or not os.environ.get("TEST_REDIS_URL"):
        pytest.skip("TEST_DATABASE_URL and TEST_REDIS_URL required")
    with session_factory() as session:
        schema = session.scalar(text("select current_schema()"))
        url = session.get_bind().url.update_query_dict({"options": f"-csearch_path={schema}"})
    monkeypatch.setenv("DATABASE_URL", url.render_as_string(hide_password=False))
    monkeypatch.setenv("REDIS_URL", os.environ["TEST_REDIS_URL"])
    queue_name = "test_adapter_" + uuid4().hex
    monkeypatch.setenv("TASK_QUEUE_NAME", queue_name)
    tasks = importlib.import_module("incident_agent.tasks")
    tasks = importlib.reload(tasks)
    with session_factory.begin() as session:
        incident = create_incident(session, title="Production adapter synthetic")
        job, _ = create_analysis_job(
            session, incident_id=incident.id, correlation_id="adapter-test"
        )

    async def exercise():
        await tasks.broker.startup()
        receiver = Receiver(tasks.broker)
        messages = tasks.broker.listen()
        try:

            async def publish(envelope):
                await tasks.analyze_incident.kiq(envelope)

            assert await relay_once(session_factory, publish) == 1
            message = await asyncio.wait_for(anext(messages), timeout=10)
            await receiver.callback(message, raise_err=True)
        finally:
            await messages.aclose()
            await tasks.broker.shutdown()
            async with Redis.from_url(os.environ["TEST_REDIS_URL"]) as redis:
                await redis.delete(queue_name)

    asyncio.run(exercise())
    with session_factory() as session:
        stored = session.get(AnalysisJob, job.id)
        assert stored.state == "COMPLETED"
        assert stored.result.generator_type == "STUB"
