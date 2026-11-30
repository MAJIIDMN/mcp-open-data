"""Template for a new data source. Copy to `<source>.py`, rename, and fill in the TODOs.

One file holds the provider (HTTP calls and parsing) and the toolset (tools the model sees).
Import the new module in `toolsets/__init__.py` and add `- impl: <source>` to the configs.
Then add scenarios to scripts/record_fixtures.py, run `make data`, and write tests that replay them.
"""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server import MCPServer
from pydantic import BaseModel, Field

from mcpkit.errors import InputError
from mcpkit.http import DAY
from mcpkit.registry import TOOLSETS
from mcpkit.security import check_code, clean_text
from mcpkit.server import READ_ONLY, ToolContext
from mcpkit.shape import PageInfo, paginate

HOST = "api.example.org"  # TODO: the only host this toolset may call
BASE = f"https://{HOST}/v1"
LICENSE = "TODO: license of the data"
ATTRIBUTION = "TODO: how users must credit the source"


class TemplateParams(BaseModel):
    """Options settable from YAML: `{impl: template, page_size: 50}`."""

    page_size: int = 100


class Item(BaseModel):
    id: str
    name: str


class ItemList(BaseModel):
    items: list[Item]
    page: PageInfo
    license: str = LICENSE
    attribution: str = ATTRIBUTION


class TemplateToolSet:
    name = "template"  # TODO: also the tool name prefix
    hosts = frozenset({HOST})

    def __init__(self, params: TemplateParams):
        self.params = params

    def register(self, server: MCPServer, ctx: ToolContext) -> None:
        async def fetch_items(query: str) -> list[Item]:
            payload: Any = await ctx.http.get_json(
                f"{BASE}/items", {"q": query, "size": self.params.page_size}, ttl=DAY
            )
            # TODO: detect the API's own error shape here and raise InputError with the fix.
            return [
                Item(id=str(r["id"]), name=clean_text(r.get("name"), 200)) for r in payload.get("items", [])
            ]

        async def template_search_items(
            query: Annotated[
                str, Field(min_length=2, max_length=100, description="Keywords, e.g. 'rainfall'.")
            ],
            limit: Annotated[int, Field(ge=1, le=50)] = 10,
            offset: Annotated[int, Field(ge=0)] = 0,
        ) -> ItemList:
            """TODO: one sentence on what this returns and when to call it."""
            query = check_code(query, r"[\w .,'-]{2,100}", "query", "rainfall")
            found = await fetch_items(query)
            if not found:
                raise InputError(f"Nothing matches {query!r}; try a broader keyword.")
            items, page = paginate(found, offset=offset, limit=limit, budget_tokens=ctx.budget_tokens)
            return ItemList(items=items, page=page)

        server.add_tool(template_search_items, annotations=READ_ONLY)


@TOOLSETS.register("template", params=TemplateParams)
def _template(params: TemplateParams) -> TemplateToolSet:
    return TemplateToolSet(params)
