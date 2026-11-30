"""Keep tool results small: pagination envelopes, a token budget and explicit truncation notes."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from typing import Any, Literal, TypeVar

from pydantic import BaseModel

T = TypeVar("T")
ResponseFormat = Literal["concise", "detailed"]


class PageInfo(BaseModel):
    total: int
    offset: int
    returned: int
    has_more: bool
    next_offset: int | None = None
    truncated: bool = False
    note: str | None = None


def estimate_tokens(value: Any) -> int:
    """Rough count (4 characters per token) of the JSON a client will show the model."""
    if isinstance(value, BaseModel):
        text = value.model_dump_json()
    else:
        text = json.dumps(value, default=str, separators=(",", ":"))
    return max(1, len(text) // 4)


def paginate(
    items: Sequence[T],
    *,
    offset: int,
    limit: int,
    budget_tokens: int,
    measure: Callable[[T], Any] = lambda item: item,
    total: int | None = None,
) -> tuple[list[T], PageInfo]:
    """Slice `items[offset:offset+limit]`, then drop from the end until the slice fits the budget.

    `total` overrides len(items) when the caller already sliced upstream.
    """
    total = len(items) if total is None else total
    page = list(items[offset : offset + limit])
    used = 0
    kept: list[T] = []
    for item in page:
        cost = estimate_tokens(measure(item))
        if kept and used + cost > budget_tokens:
            break
        kept.append(item)
        used += cost
    truncated = len(kept) < len(page)
    end = offset + len(kept)
    has_more = end < total
    note = None
    if truncated:
        note = (
            f"Output budget reached after {len(kept)} of {len(page)} requested items. "
            f"Call again with offset={end}, or narrow the request."
        )
    elif has_more:
        note = f"{total - end} more items; call again with offset={end}."
    return kept, PageInfo(
        total=total,
        offset=offset,
        returned=len(kept),
        has_more=has_more,
        next_offset=end if has_more else None,
        truncated=truncated,
        note=note,
    )
