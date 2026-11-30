"""Types shared by the server adapter, agents and the eval harness."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from mcpkit.registry import Spec


class ToolStep(BaseModel):
    """One planned call for the scripted agent."""

    tool: str
    args: dict[str, Any] = Field(default_factory=dict)


class Task(BaseModel):
    id: str
    question: str
    expected: Any
    checker: Spec = Spec(impl="exact")
    plan: list[ToolStep] = Field(default_factory=list, description="Used by the scripted agent only.")
    answer_path: str | None = Field(None, description="Dotted path into the last structured result.")
    tags: list[str] = Field(default_factory=list)


class ToolCallRecord(BaseModel):
    tool: str
    args: dict[str, Any]
    is_error: bool
    latency_ms: float
    output_tokens: int
    text: str = ""
    structured: dict[str, Any] | None = None


class Trajectory(BaseModel):
    answer: Any = None
    calls: list[ToolCallRecord] = Field(default_factory=list)
    error: str | None = None


class TaskResult(BaseModel):
    task_id: str
    success: bool
    answer: Any
    expected: Any
    calls: int
    tool_errors: int
    latency_ms: float
    output_tokens: int
    error: str | None = None
    trace: list[ToolCallRecord] = Field(default_factory=list, exclude=True)
