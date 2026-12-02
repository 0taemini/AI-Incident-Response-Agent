"""TaskIQ adapter. Redis Streams retain unacknowledged deliveries."""

import os

from taskiq_redis import RedisStreamBroker

from incident_agent.db import build_engine, build_session_factory
from incident_agent.worker import execute_job

broker = RedisStreamBroker(
    os.environ["REDIS_URL"],
    queue_name=os.environ.get("TASK_QUEUE_NAME", "taskiq"),
    consumer_id="0",
)


@broker.task(task_name="analysis.job.requested.v1")
def analyze_incident(envelope: dict) -> bool:
    engine = build_engine(os.environ["DATABASE_URL"])
    try:
        return execute_job(build_session_factory(engine), envelope)
    finally:
        engine.dispose()
