from collections.abc import Awaitable, Callable

from redis.exceptions import AuthenticationError, AuthorizationError
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from taskiq.exceptions import SendTaskError


async def publish_task(send: Callable[..., Awaitable], envelope: dict) -> None:
    """Normalize only transport errors; TaskIQ wraps broker errors in SendTaskError."""
    try:
        await send(envelope)
    except SendTaskError as exc:
        if isinstance(exc.__cause__, (AuthenticationError, AuthorizationError)):
            raise
        if isinstance(exc.__cause__, (RedisConnectionError, RedisTimeoutError)):
            raise ConnectionError("Broker transport unavailable") from exc
        raise
    except (AuthenticationError, AuthorizationError):
        raise
    except (RedisConnectionError, RedisTimeoutError) as exc:
        raise ConnectionError("Broker transport unavailable") from exc
