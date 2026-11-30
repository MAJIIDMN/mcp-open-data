"""Async HTTP client for upstream APIs: host allowlist, per-host rate limit, retries and a disk cache."""

from __future__ import annotations

import email.utils
import json
import time
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import urlsplit

import httpx2
import stamina
from aiolimiter import AsyncLimiter
from hishel import AsyncSqliteStorage
from hishel.httpx2 import AsyncCacheTransport

from mcpkit.config import HttpConfig
from mcpkit.errors import UpstreamError
from mcpkit.fixtures import FixtureTransport

Params = Mapping[str, Any] | Sequence[tuple[str, Any]]
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
DAY = 86_400.0


class _Retryable(Exception):
    def __init__(self, response: httpx2.Response):
        super().__init__(f"HTTP {response.status_code}")
        self.response = response


def _retry_after(exc: BaseException) -> bool | float:
    """stamina hook: retry transport errors and retryable statuses, honouring Retry-After."""
    if isinstance(exc, httpx2.TransportError):
        return True
    if not isinstance(exc, _Retryable):
        return False
    header = exc.response.headers.get("retry-after")
    if not header:
        return True
    if header.isdigit():
        return min(float(header), 60.0)
    parsed = email.utils.parsedate_to_datetime(header)
    return min(max(parsed.timestamp() - time.time(), 0.0), 60.0) if parsed else True


class HttpClient:
    """GET JSON or text from allowlisted hosts. Tools never pass URLs through to here."""

    def __init__(
        self,
        config: HttpConfig,
        allowed_hosts: set[str] | frozenset[str],
        transport: httpx2.AsyncBaseTransport | None = None,
    ):
        self.config = config
        self.allowed_hosts = frozenset(allowed_hosts)
        if transport is None:
            transport = (
                FixtureTransport(config.fixtures_dir) if config.fixtures_dir else httpx2.AsyncHTTPTransport()
            )
        cache_dir = config.resolved_cache_dir()
        if cache_dir is not None:
            cache_dir.mkdir(parents=True, exist_ok=True)
            storage = AsyncSqliteStorage(database_path=cache_dir / "http-cache.db", default_ttl=DAY)
            transport = AsyncCacheTransport(transport, storage=storage)
        self._client = httpx2.AsyncClient(
            transport=transport,
            timeout=config.timeout,
            follow_redirects=False,
            headers={"user-agent": config.user_agent},
        )
        self._limiters: dict[str, AsyncLimiter] = {}
        self.requests_sent = 0

    async def get_json(self, url: str, params: Params = (), *, ttl: float = DAY) -> Any:
        response = await self._get(url, params, ttl)
        try:
            return response.json()
        except json.JSONDecodeError as e:
            raise UpstreamError(
                f"{urlsplit(url).hostname} returned a non-JSON response; try again later.",
                status=response.status_code,
            ) from e

    async def get_text(self, url: str, params: Params = (), *, ttl: float = DAY) -> str:
        return (await self._get(url, params, ttl)).text

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _get(self, url: str, params: Params, ttl: float) -> httpx2.Response:
        host = urlsplit(url).hostname or ""
        if urlsplit(url).scheme != "https" or host not in self.allowed_hosts:
            raise ValueError(f"Refusing request to {url!r}: host is not in the allowlist")
        limiter = self._limiters.setdefault(host, AsyncLimiter(self.config.requests_per_second, 1))
        try:
            async for attempt in stamina.retry_context(
                on=_retry_after, attempts=self.config.max_attempts, timeout=self.config.timeout * 4
            ):
                with attempt:
                    async with limiter:
                        self.requests_sent += 1
                        response = await self._client.get(
                            url, params=params, extensions={"caching": {"ttl": ttl}}
                        )
                    if response.status_code in RETRY_STATUSES:
                        raise _Retryable(response)
        except _Retryable as e:
            raise UpstreamError(
                f"{host} is unavailable (HTTP {e.response.status_code}) after "
                f"{self.config.max_attempts} attempts; try again in a minute.",
                status=e.response.status_code,
            ) from e
        except httpx2.TransportError as e:
            raise UpstreamError(f"Could not reach {host}: {type(e).__name__}. Try again later.") from e
        if response.status_code >= 400:
            raise UpstreamError(
                f"{host} answered HTTP {response.status_code}.",
                status=response.status_code,
                body=_body(response),
            )
        return response


def _body(response: httpx2.Response) -> object:
    try:
        return response.json()
    except ValueError:
        return response.text[:2000]
