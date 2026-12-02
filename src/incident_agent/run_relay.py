import asyncio
import os

from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError

from incident_agent.db import build_engine, build_session_factory
from incident_agent.relay import relay_once
from incident_agent.tasks import analyze_incident, broker


async def main():
    engine = build_engine(os.environ["DATABASE_URL"])
    interval = float(os.environ.get("RELAY_POLL_SECONDS", "1"))
    if interval <= 0:
        raise ValueError("RELAY_POLL_SECONDS must be positive")
    await broker.startup()
    try:

        async def publish(envelope):
            try:
                await analyze_incident.kiq(envelope)
            except (RedisConnectionError, RedisTimeoutError) as exc:
                raise ConnectionError("Broker transport unavailable") from exc

        while True:
            await relay_once(build_session_factory(engine), publish)
            await asyncio.sleep(interval)
    finally:
        await broker.shutdown()
        engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
