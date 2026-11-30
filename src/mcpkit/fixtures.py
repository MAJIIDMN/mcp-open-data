"""Recorded upstream responses, served by a transport so tests and offline evals need no network.

A fixtures dir holds `manifest.json` ({"<METHOD> <url-without-query> ?<sorted query>": file}) and
the response bodies. Query parameter order does not matter when matching.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from pathlib import Path
from urllib.parse import parse_qsl, urlencode

import httpx2

MANIFEST = "manifest.json"


def request_key(method: str, url: str | httpx2.URL) -> str:
    url = httpx2.URL(str(url))
    query = urlencode(sorted(parse_qsl(url.query.decode() if isinstance(url.query, bytes) else url.query)))
    base = str(url.copy_with(query=None))
    return f"{method.upper()} {base}?{query}" if query else f"{method.upper()} {base}"


class FixtureTransport(httpx2.AsyncBaseTransport):
    def __init__(self, directory: str | Path):
        self.directory = Path(directory)
        manifest = self.directory / MANIFEST
        self.routes: dict[str, dict] = json.loads(manifest.read_text()) if manifest.exists() else {}

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        key = request_key(request.method, request.url)
        route = self.routes.get(key)
        if route is None:
            return httpx2.Response(
                599,
                text=f"No recorded fixture for {key}. Run `make data` to record it.",
                request=request,
            )
        body = (self.directory / route["file"]).read_bytes()
        headers = {"content-type": route.get("content_type", "application/json")}
        return httpx2.Response(route.get("status", 200), content=body, headers=headers, request=request)


def save_fixture(
    directory: str | Path, response: httpx2.Response, name: str, body: bytes | None = None
) -> None:
    """Store one response under `name` and index it in the manifest."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_bytes(response.content if body is None else body)
    manifest_path = directory / MANIFEST
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    manifest[request_key(response.request.method, response.request.url)] = {
        "file": name,
        "status": response.status_code,
        "content_type": response.headers.get("content-type", "application/json").split(";")[0],
    }
    manifest_path.write_text(json.dumps(dict(sorted(manifest.items())), indent=2) + "\n")


class RecordingTransport(httpx2.AsyncBaseTransport):
    """Pass requests through and save each response, optionally trimmed (large catalogues)."""

    def __init__(
        self,
        inner: httpx2.AsyncBaseTransport,
        directory: str | Path,
        trim: Callable[[httpx2.Request, bytes], bytes] | None = None,
    ):
        self.inner = inner
        self.directory = Path(directory)
        self.trim = trim
        self.saved: list[str] = []

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        response = await self.inner.handle_async_request(request)
        body = await response.aread()
        # The body is already decoded, so the encoding headers no longer describe it.
        headers = {
            k: v
            for k, v in response.headers.items()
            if k.lower() not in {"content-encoding", "content-length", "transfer-encoding"}
        }
        if response.status_code < 500:
            name = _fixture_name(request)
            stored = self.trim(request, body) if self.trim else body
            saved = httpx2.Response(response.status_code, content=stored, headers=headers, request=request)
            save_fixture(self.directory, saved, name)
            self.saved.append(name)
        return httpx2.Response(response.status_code, content=body, headers=headers, request=request)


def _fixture_name(request: httpx2.Request) -> str:
    digest = hashlib.sha256(request_key(request.method, request.url).encode()).hexdigest()[:12]
    stem = re.sub(r"[^A-Za-z0-9]+", "_", f"{request.url.host}{request.url.path}").strip("_")[-60:]
    return f"{stem}_{digest}.json"
