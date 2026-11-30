import pytest
import stamina


@pytest.fixture(autouse=True, scope="session")
def _no_retry_waits():
    # Retries still happen (so they can be counted) but without sleeping.
    with stamina.set_testing(True, attempts=3):
        yield


@pytest.fixture
def anyio_backend():
    return "asyncio"
