"""Actual Redis Streams + TaskIQ receiver + PostgreSQL + FastAPI contract path."""

import asyncio
import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis
from taskiq.receiver import Receiver
from taskiq_redis import RedisStreamBroker

from incident_agent.api import create_app
from incident_agent.relay import relay_once
from incident_agent.worker import execute_job


def test_api_relay_redis_taskiq_worker_result(session_factory):
    redis_url = os.environ.get("TEST_REDIS_URL")
    if not redis_url or not os.environ.get("TEST_DATABASE_URL"):
        pytest.skip("TEST_REDIS_URL and TEST_DATABASE_URL required")
    stream_name = "test_incident_" + uuid4().hex
    with TestClient(create_app(session_factory, profile="local")) as client:
        incident = client.post("/api/v1/incidents", json={"title": "Redis E2E synthetic"}).json()
        job = client.post(incident["links"]["create_analysis_job"], json={}).json()

        async def exercise():
            broker = RedisStreamBroker(redis_url, queue_name=stream_name, consumer_id="0")

            @broker.task(task_name="analysis.job.requested.v1")
            async def task(envelope: dict):
                return execute_job(session_factory, envelope)

            await broker.startup()
            receiver = Receiver(broker)
            iterator = broker.listen()
            try:

                async def publish(message):
                    await task.kiq(message)
                    # Force consumer completion before Relay's publication transaction.
                    incoming = await asyncio.wait_for(anext(iterator), timeout=10)
                    await receiver.callback(incoming, raise_err=True)
                    assert client.get(job["links"]["self"]).json()["state"] == "COMPLETED"
                    # Real second broker delivery must not execute the same job again.
                    await task.kiq(message)
                    duplicate = await asyncio.wait_for(anext(iterator), timeout=10)
                    await receiver.callback(duplicate, raise_err=True)

                assert await relay_once(session_factory, publish) == 1
                async with Redis.from_url(redis_url) as redis:
                    pending = await redis.xpending(stream_name, "taskiq")
                    assert pending["pending"] == 0
            finally:
                await iterator.aclose()
                await broker.shutdown()
                async with Redis.from_url(redis_url) as redis:
                    await redis.delete(stream_name)

        asyncio.run(exercise())
        completed = client.get(job["links"]["self"]).json()
        assert completed["state"] == "COMPLETED"
        assert completed["current_stage"] == "DONE"
        assert completed["attempt_count"] == 1
        assert client.get(job["links"]["result"]).json()["payload"]["evidence_registry"] == []
