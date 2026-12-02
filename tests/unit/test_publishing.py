import asyncio

import pytest
from redis.exceptions import AuthenticationError, AuthorizationError
from redis.exceptions import ConnectionError as RedisConnectionError
from taskiq.exceptions import SendTaskError

from incident_agent.publishing import publish_task


def test_taskiq_wrapped_connection_error_is_transport_failure():
    async def send(_envelope):
        raise SendTaskError from RedisConnectionError("synthetic secret")

    with pytest.raises(ConnectionError, match="Broker transport unavailable"):
        asyncio.run(publish_task(send, {}))


def test_taskiq_serialization_error_is_not_blindly_classified_as_transport():
    async def send(_envelope):
        raise SendTaskError from TypeError("invalid serialization")

    with pytest.raises(SendTaskError):
        asyncio.run(publish_task(send, {}))


@pytest.mark.parametrize("failure", [AuthenticationError, AuthorizationError])
def test_authentication_and_authorization_are_not_transport_repetition(failure):
    async def wrapped(_envelope):
        raise SendTaskError from failure("denied")

    async def direct(_envelope):
        raise failure("denied")

    with pytest.raises(SendTaskError):
        asyncio.run(publish_task(wrapped, {}))
    with pytest.raises(failure):
        asyncio.run(publish_task(direct, {}))
