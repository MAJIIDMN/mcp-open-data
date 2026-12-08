"""eurostat_* tools over the Eurostat dissemination API."""

from __future__ import annotations

from typing import Annotated

from mcp.server import MCPServer
from mcpkit.errors import InputError
from mcpkit.registry import TOOLSETS, NoParams
from mcpkit.server import READ_ONLY, ToolContext
from mcpkit.shape import PageInfo, paginate
from pydantic import BaseModel, Field

from mcp_open_data.providers.eurostat import ATTRIBUTION, HOST, LICENSE, Eurostat

DatasetCode = Annotated[
    str,
    Field(
        min_length=2,
        max_length=40,
        description="Eurostat dataset code from eurostat_search_datasets, e.g. 'nama_10_pc'.",
    ),
]
Filters = Annotated[
    dict[str, Annotated[list[str], Field(min_length=1, max_length=50)]],
    Field(
        max_length=10, description="Dimension -> codes, e.g. {'geo': ['DE', 'FR'], 'unit': ['CP_EUR_HAB']}."
    ),
]
Period = Annotated[str | int | None, Field(description="Time period, e.g. 2015, '2020-Q1' or '2021-03'.")]


class DatasetSummary(BaseModel):
    code: str
    title: str
    data_start: str
    data_end: str
    last_update: str


class DatasetSearch(BaseModel):
    query: str
    datasets: list[DatasetSummary]
    page: PageInfo


class DimensionInfo(BaseModel):
    id: str
    label: str
    total_codes: int
    codes: dict[str, str] = Field(description="Code -> label; capped by max_codes_per_dimension.")


class DatasetStructure(BaseModel):
    code: str
    title: str
    updated: str | None
    dimensions: list[DimensionInfo]
    note: str


class DataRow(BaseModel):
    coords: dict[str, str]
    value: float | None
    status: str | None = Field(None, description="Eurostat flag, e.g. 'p' provisional, 'e' estimated.")


class EurostatData(BaseModel):
    code: str
    title: str
    updated: str | None
    labels: dict[str, dict[str, str]] = Field(description="Labels for the codes that appear in rows.")
    rows: list[DataRow]
    page: PageInfo
    license: str = LICENSE
    attribution: str = ATTRIBUTION


class EurostatToolSet:
    name = "eurostat"
    hosts = frozenset({HOST})

    def register(self, server: MCPServer, ctx: ToolContext) -> None:
        es = Eurostat(lambda: ctx.http)

        async def eurostat_search_datasets(
            query: Annotated[
                str, Field(min_length=2, max_length=100, description="Keywords, e.g. 'gdp per capita'.")
            ],
            limit: Annotated[int, Field(ge=1, le=50)] = 10,
            offset: Annotated[int, Field(ge=0)] = 0,
        ) -> DatasetSearch:
            """Find Eurostat dataset codes by keyword in the Eurostat catalogue (EU and EFTA statistics)."""
            hits = await es.search(query)
            if not hits:
                raise InputError(
                    f"No Eurostat datasets match {query!r}. Try broader terms, e.g. 'unemployment'."
                )
            rows = [DatasetSummary(**h.item.model_dump()) for h in hits]
            items, page = paginate(rows, offset=offset, limit=limit, budget_tokens=ctx.budget_tokens)
            return DatasetSearch(query=query, datasets=items, page=page)

        async def eurostat_describe_dataset(
            code: DatasetCode,
            max_codes_per_dimension: Annotated[int, Field(ge=1, le=200)] = 40,
            filters: Annotated[
                Filters | None, Field(description="Optional; narrows a dataset too large to describe whole.")
            ] = None,
        ) -> DatasetStructure:
            """List a dataset's dimensions and their codes, needed to build filters for eurostat_get_data.

            If the dataset is too large, call again with a filter such as {'geo': ['DE']}.
            """
            ds = await es.dataset(code, filters, last_periods=1)
            dims = [
                DimensionInfo(
                    id=d.id,
                    label=d.label,
                    total_codes=len(d.codes),
                    codes={c: d.labels[c] for c in d.codes[:max_codes_per_dimension]},
                )
                for d in ds.dimensions
                if d.id != "time"
            ]
            return DatasetStructure(
                code=code.lower(),
                title=ds.label,
                updated=ds.updated,
                dimensions=dims,
                note="Codes come from the latest period; pass them in eurostat_get_data filters.",
            )

        async def eurostat_get_data(
            code: DatasetCode,
            filters: Filters,
            since: Period = None,
            until: Period = None,
            last_periods: Annotated[
                int | None, Field(ge=1, le=50, description="Latest N periods instead.")
            ] = None,
            limit: Annotated[int, Field(ge=1, le=500)] = 200,
            offset: Annotated[int, Field(ge=0)] = 0,
        ) -> EurostatData:
            """Get observations of one Eurostat dataset, filtered by dimension codes, as flat rows.

            Filter at least geo, plus a time limit (since/until or last_periods), to keep the answer small.
            """
            if not filters:
                raise InputError(
                    f"Give at least one filter, e.g. {{'geo': ['DE']}}. eurostat_describe_dataset('{code}') "
                    "lists the dimensions and codes."
                )
            if last_periods and (since or until):
                raise InputError("Use either last_periods or since/until, not both.")
            # Models often send years as integers; Eurostat wants the period as text.
            since, until = (None if p is None else str(p)[:10] for p in (since, until))
            ds = await es.dataset(code, filters, since=since, until=until, last_periods=last_periods)
            if ds.is_empty:
                empty = ds.empty_dimensions()
                where = f" No codes matched for: {', '.join(empty)}." if empty else ""
                raise InputError(
                    f"No data for these filters.{where} Check codes with eurostat_describe_dataset('{code}')."
                )
            rows = [DataRow(coords=o.coords, value=o.value, status=o.status) for o in ds.observations]
            items, page = paginate(rows, offset=offset, limit=limit, budget_tokens=ctx.budget_tokens)
            used = {(dim, c) for r in items for dim, c in r.coords.items()}
            labels = {
                d.id: {c: d.labels[c] for c in d.codes if (d.id, c) in used and d.labels[c] != c}
                for d in ds.dimensions
            }
            return EurostatData(
                code=code.lower(),
                title=ds.label,
                updated=ds.updated,
                labels={k: v for k, v in labels.items() if v},
                rows=items,
                page=page,
            )

        for tool in (eurostat_search_datasets, eurostat_describe_dataset, eurostat_get_data):
            server.add_tool(tool, annotations=READ_ONLY)


@TOOLSETS.register("eurostat", params=NoParams)
def _eurostat(params: NoParams) -> EurostatToolSet:
    return EurostatToolSet()
