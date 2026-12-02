"""Publish outside DB transaction; record success without regressing consumer progress."""

from collections.abc import Awaitable, Callable

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from incident_agent.domain.models import AnalysisJob, OutboxEvent, utc_now
from incident_agent.messages import JobRequested


async def relay_once(
    factory: sessionmaker[Session],
    publish: Callable[[dict], Awaitable[None]],
    *,
    batch_size: int = 50,
) -> int:
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")
    with factory() as session:
        events = session.scalars(
            select(OutboxEvent)
            .where(OutboxEvent.published_at.is_(None))
            .order_by(OutboxEvent.occurred_at, OutboxEvent.id)
            .limit(batch_size)
        ).all()
        messages = [
            JobRequested(
                event_id=e.id,
                event_type=e.event_type,
                schema_version=e.schema_version,
                occurred_at=e.occurred_at,
                aggregate_type=e.aggregate_type,
                aggregate_id=e.aggregate_id,
                correlation_id=e.correlation_id,
                payload=e.payload,
            ).model_dump(mode="json")
            for e in events
        ]
    count = 0
    for message in messages:
        await publish(message)  # Failure leaves unpublished record for a later publication attempt.
        with factory.begin() as session:
            session.execute(
                update(OutboxEvent)
                .where(OutboxEvent.id == message["event_id"], OutboxEvent.published_at.is_(None))
                .values(published_at=utc_now())
            )
            session.execute(
                update(AnalysisJob)
                .where(
                    AnalysisJob.id == message["aggregate_id"],
                    AnalysisJob.state == "QUEUED",
                    AnalysisJob.current_stage == "WAITING_FOR_PUBLISH",
                )
                .values(current_stage="WAITING_FOR_WORKER")
            )
        count += 1
    return count
