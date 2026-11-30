"""Deterministic agent: runs each task's planned tool calls and reads the answer from a path.

It measures the server and the harness, not a model's tool choice.
"""

from __future__ import annotations

from mcpkit.agents.base import ToolSession, fill_refs, resolve_path
from mcpkit.registry import AGENTS, NoParams
from mcpkit.schemas import Task, Trajectory


class ScriptedAgent:
    name = "scripted"

    async def run(self, task: Task, session: ToolSession) -> Trajectory:
        if not task.plan:
            return Trajectory(error=f"Task {task.id} has no plan for the scripted agent")
        results = []
        for step in task.plan:
            try:
                args = fill_refs(step.args, results)
            except (KeyError, IndexError, ValueError) as e:
                return Trajectory(calls=session.calls, error=f"Bad reference in {step.tool}: {e}")
            record = await session.call(step.tool, args)
            results.append(record.structured)
            if record.is_error:
                return Trajectory(calls=session.calls, error=record.text[:300])
        answer = None
        if task.answer_path:
            try:
                answer = (
                    fill_refs(task.answer_path, results)
                    if task.answer_path.startswith("$")
                    else (resolve_path(results[-1], task.answer_path))
                )
            except (KeyError, IndexError, ValueError, TypeError) as e:
                return Trajectory(calls=session.calls, error=f"answer_path {task.answer_path!r}: {e}")
        return Trajectory(answer=answer, calls=session.calls)


@AGENTS.register("scripted", params=NoParams)
def _scripted(params: NoParams) -> ScriptedAgent:
    return ScriptedAgent()
