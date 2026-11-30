"""Deterministic answer checkers. Each takes the agent's answer and the task's expected value."""

from __future__ import annotations

import math
import re
from typing import Any, Protocol

from pydantic import BaseModel, Field

from mcpkit.registry import CHECKERS

_NUMBER = re.compile(r"-?\d[\d,]*\.?\d*(?:[eE][-+]?\d+)?")


class Checker(Protocol):
    def check(self, answer: Any, expected: Any) -> bool: ...


def _norm(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value)).strip().lower()


class ExactParams(BaseModel):
    also: list[str] = Field(
        default_factory=list, description="Other accepted spellings, e.g. a country name."
    )


class Exact:
    def __init__(self, params: ExactParams):
        self.accepted = {_norm(a) for a in params.also}

    def check(self, answer: Any, expected: Any) -> bool:
        return answer is not None and _norm(answer) in {_norm(expected), *self.accepted}


class NumericParams(BaseModel):
    rel_tol: float = Field(0.01, ge=0, description="Relative tolerance; 0.01 is 1%.")


class Numeric:
    def __init__(self, params: NumericParams):
        self.rel_tol = params.rel_tol

    def check(self, answer: Any, expected: Any) -> bool:
        value = to_number(answer)
        return value is not None and math.isclose(value, float(expected), rel_tol=self.rel_tol, abs_tol=1e-9)


def to_number(answer: Any) -> float | None:
    if isinstance(answer, bool) or answer is None:
        return None
    if isinstance(answer, int | float):
        return float(answer)
    match = _NUMBER.search(str(answer))
    return float(match.group().replace(",", "")) if match else None


class SetMatch:
    def __init__(self, params: BaseModel):
        pass

    def check(self, answer: Any, expected: Any) -> bool:
        if answer is None:
            return False
        items = answer if isinstance(answer, list) else re.split(r"[,;\s]+", str(answer))
        return {_norm(a) for a in items if str(a).strip()} == {_norm(e) for e in expected}


CHECKERS.register("exact", params=ExactParams)(Exact)
CHECKERS.register("numeric", params=NumericParams)(Numeric)
CHECKERS.register("set")(SetMatch)
