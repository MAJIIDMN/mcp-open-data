"""Tool-calling loop over any OpenAI-compatible chat endpoint, e.g. a local Ollama or llama.cpp server.

Needs the `llm` extra (`openai`). Defaults come from MCPKIT_LLM_* environment variables.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field

from mcpkit.agents.base import ToolSession
from mcpkit.config import Environment
from mcpkit.registry import AGENTS
from mcpkit.schemas import Task, Trajectory

SYSTEM = (
    "You answer questions by calling the provided tools. Use the tools; do not answer "
    "from memory. When you are done, end with one line 'ANSWER: <value>' holding only the answer "
    "(a code, a name, or a number)."
)


class OpenAICompatParams(BaseModel):
    base_url: str | None = Field(None, description="Defaults to MCPKIT_LLM_BASE_URL.")
    model: str | None = Field(None, description="Defaults to MCPKIT_LLM_MODEL.")
    max_steps: int = Field(8, ge=1, le=30)
    max_retries: int = Field(6, ge=0, le=20, description="Retries on 429/5xx; free tiers rate-limit often.")
    temperature: float = 0.0
    system_prompt: str = Field(SYSTEM, description="Must keep the 'ANSWER: <value>' instruction.")


def extract_answer(text: str) -> str:
    for line in reversed(text.strip().splitlines()):
        if line.strip().upper().startswith("ANSWER:"):
            return line.split(":", 1)[1].strip()
    return text.strip()


def tool_specs(tools: list[Any]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {"name": t.name, "description": t.description or "", "parameters": t.input_schema},
        }
        for t in tools
    ]


class OpenAICompatAgent:
    name = "openai_compat"

    def __init__(self, params: OpenAICompatParams, client: Any = None):
        env = Environment()
        self.params = params
        self.model = params.model or env.llm_model
        if client is None:
            from openai import AsyncOpenAI

            client = AsyncOpenAI(
                base_url=params.base_url or env.llm_base_url,
                api_key=env.llm_api_key,
                max_retries=params.max_retries,
            )
        self.client = client

    async def run(self, task: Task, session: ToolSession) -> Trajectory:
        tools = tool_specs(await session.list_tools())
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self.params.system_prompt},
            {"role": "user", "content": task.question},
        ]
        for _ in range(self.params.max_steps):
            response = await self.client.chat.completions.create(
                model=self.model, messages=messages, tools=tools, temperature=self.params.temperature
            )
            message = response.choices[0].message
            calls = message.tool_calls or []
            if not calls:
                return Trajectory(answer=extract_answer(message.content or ""), calls=session.calls)
            messages.append(
                {
                    "role": "assistant",
                    "content": message.content or "",
                    "tool_calls": [
                        {
                            "id": c.id,
                            "type": "function",
                            "function": {"name": c.function.name, "arguments": c.function.arguments},
                        }
                        for c in calls
                    ],
                }
            )
            for call in calls:
                try:
                    args = json.loads(call.function.arguments or "{}")
                    text = (await session.call(call.function.name, args)).text
                except json.JSONDecodeError:
                    text = "Arguments were not valid JSON; send a JSON object."
                messages.append({"role": "tool", "tool_call_id": call.id, "content": text})
        return Trajectory(calls=session.calls, error=f"No final answer after {self.params.max_steps} steps")


@AGENTS.register("openai_compat", params=OpenAICompatParams)
def _openai_compat(params: OpenAICompatParams, client: Any = None) -> OpenAICompatAgent:
    return OpenAICompatAgent(params, client)
