"""wb_* tools over the World Bank Indicators API."""

from __future__ import annotations

import json
from typing import Annotated

from mcp.server import MCPServer
from mcpkit.errors import InputError
from mcpkit.registry import TOOLSETS
from mcpkit.security import clean_text
from mcpkit.server import READ_ONLY, ToolContext
from mcpkit.shape import PageInfo, ResponseFormat, paginate
from pydantic import BaseModel, Field

from mcp_open_data.providers.worldbank import ATTRIBUTION, HOST, LICENSE, Country, WorldBank

IndicatorId = Annotated[
    str,
    Field(
        min_length=2,
        max_length=60,
        description="World Bank indicator id from wb_search_indicators, e.g. 'NY.GDP.PCAP.CD'.",
    ),
]
Year = Annotated[int, Field(ge=1960, le=2100)]


class WorldBankParams(BaseModel):
    source_id: int = Field(2, description="Catalogue to search; 2 is World Development Indicators.")


class IndicatorSummary(BaseModel):
    id: str
    name: str
    unit: str | None = None
    topics: list[str] | None = None
    source_note: str | None = Field(None, description="Upstream description (untrusted text).")


class IndicatorSearch(BaseModel):
    query: str
    indicators: list[IndicatorSummary]
    page: PageInfo


class Row(BaseModel):
    country_iso3: str
    country: str
    year: int
    value: float | None


class IndicatorData(BaseModel):
    indicator_id: str
    indicator_name: str
    last_updated: str | None
    rows: list[Row]
    countries_without_data: list[str]
    page: PageInfo
    license: str = LICENSE
    attribution: str = ATTRIBUTION


class CountryRow(BaseModel):
    iso3: str
    name: str
    region: str
    income_level: str


class CountryList(BaseModel):
    countries: list[CountryRow]
    page: PageInfo


class RankedRow(BaseModel):
    rank: int
    country_iso3: str
    country: str
    year: int
    value: float


class Comparison(BaseModel):
    indicator_id: str
    indicator_name: str
    year_requested: int | None
    rows: list[RankedRow]
    countries_without_data: list[str]
    license: str = LICENSE
    attribution: str = ATTRIBUTION


class WorldBankToolSet:
    name = "worldbank"
    hosts = frozenset({HOST})

    def __init__(self, params: WorldBankParams):
        self.params = params

    def register(self, server: MCPServer, ctx: ToolContext) -> None:
        wb = WorldBank(lambda: ctx.http, self.params.source_id)

        async def wb_search_indicators(
            query: Annotated[
                str, Field(min_length=2, max_length=100, description="Keywords, e.g. 'gdp per capita'.")
            ],
            limit: Annotated[int, Field(ge=1, le=50)] = 10,
            offset: Annotated[int, Field(ge=0)] = 0,
            response_format: ResponseFormat = "concise",
        ) -> IndicatorSearch:
            """Find World Bank indicator ids by keyword (World Development Indicators by default).

            Use this first when you do not know the exact indicator id. Results are ranked by relevance.
            'detailed' adds topics and the upstream definition of each indicator.
            """
            hits = await wb.search(query)
            if not hits:
                raise InputError(
                    f"No indicators match {query!r}. Try broader or more common terms, "
                    "e.g. 'gdp', 'population', 'life expectancy', 'co2 emissions'."
                )
            detailed = response_format == "detailed"
            summaries = [
                IndicatorSummary(
                    id=h.item.id,
                    name=h.item.name,
                    unit=h.item.unit or None,
                    topics=h.item.topics if detailed else None,
                    source_note=clean_text(h.item.source_note, 300) if detailed else None,
                )
                for h in hits
            ]
            items, page = paginate(summaries, offset=offset, limit=limit, budget_tokens=ctx.budget_tokens)
            return IndicatorSearch(query=query, indicators=items, page=page)

        async def wb_get_indicator_data(
            indicator_id: IndicatorId,
            countries: Annotated[
                list[str],
                Field(min_length=1, max_length=20, description="ISO3 or ISO2 codes, e.g. ['IDN', 'VNM']."),
            ],
            start_year: Year | None = None,
            end_year: Year | None = None,
            most_recent: Annotated[
                int | None, Field(ge=1, le=60, description="Latest N years instead of a year range.")
            ] = None,
            include_missing: Annotated[
                bool, Field(description="Keep years with no value as null rows.")
            ] = False,
            limit: Annotated[int, Field(ge=1, le=500)] = 200,
            offset: Annotated[int, Field(ge=0)] = 0,
        ) -> IndicatorData:
            """Get yearly values of one indicator for up to 20 countries as a compact long table.

            Give either start_year/end_year or most_recent; with neither, the latest 5 years are returned.
            Rows are sorted by country, then year.
            """
            if most_recent and (start_year or end_year):
                raise InputError("Use either most_recent or start_year/end_year, not both.")
            date = None
            if start_year or end_year:
                start, end = start_year or end_year, end_year or start_year
                if start > end:
                    raise InputError(f"start_year {start} is after end_year {end}.")
                date = f"{start}:{end}"
            resolved = await wb.resolve_countries(countries)
            series = await wb.series(
                indicator_id, resolved, date=date, mrv=None if date else most_recent or 5
            )
            rows = [Row(**o.model_dump()) for o in series.observations]
            with_data = {r.country_iso3 for r in rows if r.value is not None}
            if not include_missing:
                rows = [r for r in rows if r.value is not None]
            rows.sort(key=lambda r: (r.country_iso3, r.year))
            items, page = paginate(rows, offset=offset, limit=limit, budget_tokens=ctx.budget_tokens)
            return IndicatorData(
                indicator_id=series.indicator_id,
                indicator_name=series.indicator_name,
                last_updated=series.last_updated,
                rows=items,
                countries_without_data=[c.iso3 for c in resolved if c.iso3 not in with_data],
                page=page,
            )

        async def wb_list_countries(
            region: Annotated[
                str | None,
                Field(
                    min_length=1,
                    max_length=60,
                    description="Region code or name part, e.g. 'EAS' or 'East Asia'.",
                ),
            ] = None,
            income_level: Annotated[
                str | None,
                Field(
                    min_length=1,
                    max_length=60,
                    description="Income code or name part, e.g. 'HIC' or 'upper middle'.",
                ),
            ] = None,
            name: Annotated[
                str | None, Field(min_length=1, max_length=60, description="Part of the country name.")
            ] = None,
            include_aggregates: Annotated[
                bool, Field(description="Include regional and income-group aggregates such as WLD.")
            ] = False,
            limit: Annotated[int, Field(ge=1, le=300)] = 50,
            offset: Annotated[int, Field(ge=0)] = 0,
        ) -> CountryList:
            """List countries with ISO3 codes, region and income level, optionally filtered."""

            def matches(value: str, code: str, wanted: str | None, min_text: int = 4) -> bool:
                # Short inputs are codes ('EAS'); matching them as text would hit "Middle East".
                if wanted is None or wanted.strip().upper() == code:
                    return True
                return len(wanted.strip()) >= min_text and wanted.strip().lower() in value.lower()

            countries: list[Country] = [
                c
                for c in await wb.countries()
                if (include_aggregates or not c.is_aggregate)
                and matches(c.region, c.region_id, region)
                and matches(c.income_level, c.income_level_id, income_level)
                and matches(c.name, c.iso3, name, min_text=1)
            ]
            if not countries:
                raise InputError("No countries match these filters. Call wb_list_countries with no filters.")
            rows = [
                CountryRow(iso3=c.iso3, name=c.name, region=c.region, income_level=c.income_level)
                for c in countries
            ]
            items, page = paginate(rows, offset=offset, limit=limit, budget_tokens=ctx.budget_tokens)
            return CountryList(countries=items, page=page)

        async def wb_compare_countries(
            indicator_id: IndicatorId,
            countries: Annotated[
                list[str], Field(min_length=2, max_length=20, description="ISO3 or ISO2 codes.")
            ],
            year: Annotated[
                Year | None, Field(description="Year to compare; default is each country's latest value.")
            ] = None,
        ) -> Comparison:
            """Rank countries by one indicator, highest value first, in a single call.

            Without a year, each country's most recent non-empty value is used and its year is reported.
            """
            resolved = await wb.resolve_countries(countries)
            series = await wb.series(
                indicator_id, resolved, date=f"{year}:{year}" if year else None, mrnev=None if year else 1
            )
            latest: dict[str, RankedRow] = {}
            for o in series.observations:
                if o.value is None:
                    continue
                current = latest.get(o.country_iso3)
                if current is None or o.year > current.year:
                    latest[o.country_iso3] = RankedRow(
                        rank=0, country_iso3=o.country_iso3, country=o.country, year=o.year, value=o.value
                    )
            rows = sorted(latest.values(), key=lambda r: -r.value)
            for i, row in enumerate(rows, 1):
                row.rank = i
            return Comparison(
                indicator_id=series.indicator_id,
                indicator_name=series.indicator_name,
                year_requested=year,
                rows=rows,
                countries_without_data=[c.iso3 for c in resolved if c.iso3 not in latest],
            )

        for tool in (wb_search_indicators, wb_get_indicator_data, wb_list_countries, wb_compare_countries):
            server.add_tool(tool, annotations=READ_ONLY)

        @server.resource(
            "worldbank://indicator/{indicator_id}",
            name="worldbank-indicator",
            description="Definition, unit, source and topics of one World Bank indicator.",
            mime_type="application/json",
        )
        async def indicator_metadata(indicator_id: str) -> str:
            indicator = await wb.indicator(indicator_id)
            return json.dumps(
                {**indicator.model_dump(), "license": LICENSE, "attribution": ATTRIBUTION}, indent=2
            )

        @server.prompt(
            name="compare_countries",
            description="Compare countries on an indicator and explain the ranking with sources.",
        )
        def compare_prompt(indicator: str, countries: str, year: str = "") -> str:
            when = f"in {year}" if year else "using each country's latest available year"
            return (
                f"Compare {countries} on '{indicator}' {when}.\n"
                "1. Find the indicator id with wb_search_indicators unless it is already an id.\n"
                "2. Rank the countries with wb_compare_countries.\n"
                "3. Answer with a short table (country, year, value), one sentence on the spread, "
                "and the license and attribution returned by the tool. Say which countries had no data."
            )

        @server.prompt(
            name="indicator_trend",
            description="Describe how an indicator changed over a period for one or more countries.",
        )
        def trend_prompt(indicator: str, countries: str, start_year: str, end_year: str) -> str:
            return (
                f"Describe how '{indicator}' changed for {countries} from {start_year} to {end_year}.\n"
                "Find the id with wb_search_indicators, fetch values with wb_get_indicator_data, then report "
                "the start and end values, the change in percent, and any gaps in the series. "
                "Do not estimate missing years."
            )


@TOOLSETS.register("worldbank", params=WorldBankParams)
def _worldbank(params: WorldBankParams) -> WorldBankToolSet:
    return WorldBankToolSet(params)
