from types import SimpleNamespace as NS

import pytest
from mcp import Client

from mcpkit.agents.base import ToolSession, fill_refs, resolve_path
from mcpkit.agents.openai_compat import extract_answer
from mcpkit.config import HttpConfig, ServerConfig
from mcpkit.registry import AGENTS
from mcpkit.schemas import Task
from mcpkit.server import build_server
from tests.echo_toolset import echo_transport

pytestmark = pytest.mark.anyio


@pytest.fixture
async def session():
    transport = echo_transport()
    config = ServerConfig(toolsets=[{"impl": "echo"}], http=HttpConfig(cache=False))
    server, _ = build_server(config, transport=transport)
    async with Client(server) as client:
        yield ToolSession(client)


def test_paths_and_refs():
    data = {"rows": [{"id": "A"}, {"id": "B"}]}
    assert resolve_path(data, "rows.1.id") == "B"
    assert fill_refs({"x": "$0.rows.0.id", "y": ["$1.v", 3]}, [data, {"v": 9}]) == {"x": "A", "y": [9, 3]}
    with pytest.raises(KeyError):
        resolve_path(data, "rows.0.missing")


async def test_scripted_agent_chains_steps_and_reads_answer(session):
    task = Task(
        id="t",
        question="?",
        expected="hi",
        plan=[
            {"tool": "echo_fetch", "args": {"word": "hi"}},
            {"tool": "echo_fetch", "args": {"word": "$0.value"}},
        ],
        answer_path="value",
    )
    trajectory = await AGENTS.create("scripted").run(task, session)
    assert trajectory.answer == "hi" and trajectory.error is None
    assert [c.args for c in trajectory.calls] == [{"word": "hi"}, {"word": "hi"}]
    assert all(c.output_tokens > 0 for c in trajectory.calls)


async def test_scripted_agent_stops_on_tool_error(session):
    task = Task(
        id="t",
        question="?",
        expected=1,
        plan=[{"tool": "echo_fetch", "args": {"word": ""}}],
        answer_path="value",
    )
    trajectory = await AGENTS.create("scripted").run(task, session)
    assert trajectory.answer is None and "must not be empty" in trajectory.error
    assert trajectory.calls[0].is_error


class FakeChat:
    """Replays scripted model turns: first a tool call, then a final answer."""

    def __init__(self, turns):
        self.turns = iter(turns)
        self.requests = []
        self.chat = NS(completions=NS(create=self.create))

    async def create(self, **kwargs):
        self.requests.append(kwargs)
        return NS(choices=[NS(message=next(self.turns))])


async def test_openai_compat_agent_runs_the_tool_loop(session):
    call = NS(id="c1", function=NS(name="echo_fetch", arguments='{"word": "THA"}'))
    fake = FakeChat(
        [NS(content="", tool_calls=[call]), NS(content="It is Thailand.\nANSWER: THA", tool_calls=None)]
    )
    agent = AGENTS.create({"impl": "openai_compat", "model": "m"}, client=fake)
    trajectory = await agent.run(Task(id="t", question="Which?", expected="THA"), session)
    assert trajectory.answer == "THA"
    assert [c.tool for c in trajectory.calls] == ["echo_fetch"]
    assert fake.requests[0]["tools"][0]["function"]["name"] == "echo_fetch"
    assert fake.requests[1]["messages"][-1]["role"] == "tool"


async def test_openai_compat_agent_gives_up_after_max_steps(session):
    call = NS(id="c", function=NS(name="echo_fetch", arguments="not json"))
    fake = FakeChat([NS(content="", tool_calls=[call])] * 2)
    agent = AGENTS.create({"impl": "openai_compat", "model": "m", "max_steps": 2}, client=fake)
    trajectory = await agent.run(Task(id="t", question="?", expected=1), session)
    assert "No final answer after 2 steps" in trajectory.error
    assert "not valid JSON" in fake.requests[1]["messages"][-1]["content"]


def test_extract_answer():
    assert extract_answer("thinking\nANSWER: 42.5") == "42.5"
    assert extract_answer("just text") == "just text"


async def test_openai_compat_system_prompt_comes_from_params(session):
    fake = FakeChat([NS(content="ANSWER: x", tool_calls=None)])
    agent = AGENTS.create(
        {"impl": "openai_compat", "model": "m", "system_prompt": "Open data. ANSWER: <v>"}, client=fake
    )
    await agent.run(Task(id="t", question="?", expected="x"), session)
    assert fake.requests[0]["messages"][0]["content"] == "Open data. ANSWER: <v>"


def test_openai_compat_client_retries_rate_limits():
    agent = AGENTS.create(
        {"impl": "openai_compat", "model": "m", "base_url": "http://127.0.0.1:9/v1", "max_retries": 9}
    )
    assert agent.client.max_retries == 9
