import json

import httpx2
import pytest

from mcpkit.config import HttpConfig
from mcpkit.errors import UpstreamError
from mcpkit.fixtures import FixtureTransport, request_key, save_fixture
from mcpkit.http import HttpClient, _retry_after, _Retryable

pytestmark = pytest.mark.anyio
HOST = "api.example.org"


def client(handler, **config) -> HttpClient:
    return HttpClient(HttpConfig(cache=False, **config), {HOST}, transport=httpx2.MockTransport(handler))


async def test_get_json_sends_params_and_user_agent():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx2.Response(200, json={"ok": True})

    http = client(handler)
    assert await http.get_json(f"https://{HOST}/v2/x", {"format": "json"}) == {"ok": True}
    assert seen[0].url.params["format"] == "json"
    assert seen[0].headers["user-agent"].startswith("mcpkit")


async def test_refuses_hosts_outside_allowlist_and_plain_http():
    http = client(lambda r: httpx2.Response(200, json={}))
    with pytest.raises(ValueError, match="allowlist"):
        await http.get_json("https://evil.example.com/x")
    with pytest.raises(ValueError, match="allowlist"):
        await http.get_json(f"http://{HOST}/x")


async def test_retries_5xx_then_succeeds():
    responses = iter([httpx2.Response(503), httpx2.Response(200, json=[1])])
    http = client(lambda r: next(responses))
    assert await http.get_json(f"https://{HOST}/x") == [1]
    assert http.requests_sent == 2


async def test_gives_up_with_actionable_error():
    http = client(lambda r: httpx2.Response(503))
    with pytest.raises(UpstreamError, match=r"unavailable.*try again") as info:
        await http.get_json(f"https://{HOST}/x")
    assert info.value.status == 503
    assert http.requests_sent == 3


async def test_client_errors_are_not_retried_and_keep_the_body():
    http = client(lambda r: httpx2.Response(404, json={"error": "nope"}))
    with pytest.raises(UpstreamError) as info:
        await http.get_json(f"https://{HOST}/x")
    assert (info.value.status, info.value.body, http.requests_sent) == (404, {"error": "nope"}, 1)


async def test_non_json_body_is_an_upstream_error():
    http = client(lambda r: httpx2.Response(200, text="<xml/>"))
    with pytest.raises(UpstreamError, match="non-JSON"):
        await http.get_json(f"https://{HOST}/x")


def test_retry_after_hook():
    assert _retry_after(_Retryable(httpx2.Response(429, headers={"retry-after": "7"}))) == 7.0
    assert _retry_after(_Retryable(httpx2.Response(503))) is True
    assert _retry_after(ValueError()) is False


async def test_disk_cache_serves_repeat_requests(tmp_path):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx2.Response(200, json={"n": len(calls)})

    http = HttpClient(HttpConfig(cache_dir=str(tmp_path)), {HOST}, transport=httpx2.MockTransport(handler))
    first = await http.get_json(f"https://{HOST}/x", {"a": 1})
    second = await http.get_json(f"https://{HOST}/x", {"a": 1})
    await http.aclose()
    assert first == second == {"n": 1}
    assert len(calls) == 1


async def test_fixture_transport_roundtrip(tmp_path):
    request = httpx2.Request("GET", f"https://{HOST}/v2/x?b=2&a=1")
    save_fixture(tmp_path, httpx2.Response(200, json={"v": 1}, request=request), "x.json")
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert request_key("get", f"https://{HOST}/v2/x?a=1&b=2") in manifest

    http = HttpClient(HttpConfig(fixtures_dir=str(tmp_path)), {HOST})
    assert await http.get_json(f"https://{HOST}/v2/x", [("a", 1), ("b", 2)]) == {"v": 1}
    missing = await FixtureTransport(tmp_path).handle_async_request(
        httpx2.Request("GET", f"https://{HOST}/y")
    )
    assert missing.status_code == 599 and b"make data" in missing.content


async def test_recording_transport_saves_trimmed_body(tmp_path):
    from mcpkit.fixtures import RecordingTransport

    inner = httpx2.MockTransport(lambda r: httpx2.Response(200, json={"big": list(range(5))}))
    recorder = RecordingTransport(inner, tmp_path, trim=lambda req, body: b'{"big": []}')
    async with httpx2.AsyncClient(transport=recorder) as c:
        live = (await c.get(f"https://{HOST}/v2/x?a=1")).json()
    assert live == {"big": [0, 1, 2, 3, 4]}
    replay = await FixtureTransport(tmp_path).handle_async_request(
        httpx2.Request("GET", f"https://{HOST}/v2/x?a=1")
    )
    assert json.loads(replay.content) == {"big": []}
