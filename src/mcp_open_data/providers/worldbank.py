"""World Bank Indicators API v2 (https://datahelpdesk.worldbank.org/knowledgebase/articles/889392)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from pydantic import BaseModel

from mcpkit.errors import InputError, UpstreamError
from mcpkit.http import DAY, HttpClient
from mcpkit.search import Hit, KeywordIndex
from mcpkit.security import check_code, clean_text

BASE = "https://api.worldbank.org/v2"
HOST = "api.worldbank.org"
LICENSE = "CC BY 4.0 (https://datacatalog.worldbank.org/public-licenses#cc-by)"
ATTRIBUTION = "The World Bank, World Development Indicators (https://data.worldbank.org)"
INDICATOR_ID = r"[A-Za-z0-9][A-Za-z0-9._]{1,63}"
COUNTRY_CODE = r"[A-Za-z0-9]{2,3}"
MAX_PAGES = 10


class Indicator(BaseModel):
    id: str
    name: str
    unit: str = ""
    source: str = ""
    source_note: str = ""
    topics: list[str] = []


class Country(BaseModel):
    iso3: str
    iso2: str
    name: str
    region: str
    region_id: str
    income_level: str
    income_level_id: str
    is_aggregate: bool


class Observation(BaseModel):
    country_iso3: str
    country: str
    year: int
    value: float | None


class Series(BaseModel):
    indicator_id: str
    indicator_name: str
    last_updated: str | None
    observations: list[Observation]


def _check_error(payload: Any, what: str) -> None:
    """The API reports bad input as HTTP 200 with `[{"message": [...]}]`."""
    if isinstance(payload, list) and payload and isinstance(payload[0], dict) and "message" in payload[0]:
        messages = payload[0]["message"] or [{}]
        detail = "; ".join(f"{m.get('key', 'Error')}: {m.get('value', '')}".strip() for m in messages)
        if any(str(m.get("id")) == "120" for m in messages):
            raise InputError(
                f"World Bank rejected {what} ({detail}). Check the indicator id with wb_search_indicators "
                "and country codes with wb_list_countries."
            )
        raise UpstreamError(f"World Bank error for {what}: {detail}", body=payload)
    if not (isinstance(payload, list) and len(payload) == 2 and isinstance(payload[0], dict)):
        raise UpstreamError(f"Unexpected World Bank response for {what}.", body=payload)


def _indicator(raw: dict[str, Any]) -> Indicator:
    return Indicator(
        id=raw["id"],
        name=clean_text(raw.get("name"), 200),
        unit=clean_text(raw.get("unit"), 60),
        source=clean_text((raw.get("source") or {}).get("value"), 100),
        source_note=clean_text(raw.get("sourceNote"), 2000),
        topics=[clean_text(t.get("value"), 60) for t in raw.get("topics") or [] if t.get("value")],
    )


def _country(raw: dict[str, Any]) -> Country:
    region = raw.get("region") or {}
    income = raw.get("incomeLevel") or {}
    return Country(
        iso3=raw["id"],
        iso2=raw.get("iso2Code", ""),
        name=clean_text(raw.get("name"), 100),
        region=clean_text(region.get("value"), 60),
        region_id=region.get("id", ""),
        income_level=clean_text(income.get("value"), 60),
        income_level_id=income.get("id", ""),
        is_aggregate=region.get("value", "").strip() == "Aggregates",
    )


class WorldBank:
    def __init__(self, http: Callable[[], HttpClient], source_id: int = 2):
        self._http = http
        self.source_id = source_id
        self._indexes: dict[int, KeywordIndex[Indicator]] = {}
        self._countries: list[Country] | None = None

    async def _pages(self, path: str, params: dict[str, Any], what: str, ttl: float) -> tuple[dict, list]:
        rows: list[dict] = []
        page, meta = 1, {}
        while page <= MAX_PAGES:
            payload = await self._http().get_json(
                f"{BASE}/{path}", {**params, "format": "json", "page": page}, ttl=ttl
            )
            _check_error(payload, what)
            meta = payload[0]
            pages = int(meta.get("pages") or 1)
            if pages > MAX_PAGES:
                raise InputError(
                    f"The {what} request spans {pages} pages; narrow it with fewer countries or a shorter "
                    "date range."
                )
            rows.extend(payload[1] or [])
            if page >= pages:
                break
            page += 1
        return meta, rows

    async def indicators(self, source_id: int | None = None) -> KeywordIndex[Indicator]:
        source_id = source_id or self.source_id
        if source_id not in self._indexes:
            _, rows = await self._pages(
                f"source/{source_id}/indicator", {"per_page": 20000}, f"source {source_id}", 7 * DAY
            )
            items = [_indicator(r) for r in rows]
            self._indexes[source_id] = KeywordIndex(
                items, [f"{i.name} {i.id} {' '.join(i.topics)}" for i in items], [i.id for i in items]
            )
        return self._indexes[source_id]

    async def search(self, query: str, source_id: int | None = None) -> list[Hit[Indicator]]:
        return (await self.indicators(source_id)).search(query)

    async def indicator(self, indicator_id: str) -> Indicator:
        indicator_id = check_code(indicator_id, INDICATOR_ID, "indicator id", "NY.GDP.PCAP.CD")
        _, rows = await self._pages(f"indicator/{indicator_id}", {}, f"indicator {indicator_id}", 7 * DAY)
        if not rows:
            raise InputError(f"Unknown indicator {indicator_id!r}; find ids with wb_search_indicators.")
        return _indicator(rows[0])

    async def countries(self) -> list[Country]:
        if self._countries is None:
            _, rows = await self._pages("country", {"per_page": 400}, "country list", 7 * DAY)
            self._countries = [_country(r) for r in rows]
        return self._countries

    async def resolve_countries(self, codes: Sequence[str]) -> list[Country]:
        """Map ISO2/ISO3 codes to countries; unknown codes become one InputError listing all of them."""
        by_code: dict[str, Country] = {}
        for c in await self.countries():
            by_code[c.iso3] = c
            if c.iso2:
                by_code.setdefault(c.iso2, c)
        resolved, unknown = [], []
        for code in codes:
            code = check_code(code, COUNTRY_CODE, "country code", "IDN").upper()
            if code in by_code:
                if by_code[code] not in resolved:
                    resolved.append(by_code[code])
            else:
                unknown.append(code)
        if unknown:
            raise InputError(
                f"Unknown country codes: {', '.join(unknown)}. Use ISO3 (IDN) or ISO2 (ID) codes; "
                "wb_list_countries lists them."
            )
        return resolved

    async def series(
        self,
        indicator_id: str,
        countries: Sequence[Country],
        *,
        date: str | None = None,
        mrv: int | None = None,
        mrnev: int | None = None,
    ) -> Series:
        indicator_id = check_code(indicator_id, INDICATOR_ID, "indicator id", "NY.GDP.PCAP.CD")
        params: dict[str, Any] = {"per_page": 1000}
        if date:
            params["date"] = date
        if mrv:
            params["mrv"] = mrv
        if mrnev:
            params["mrnev"] = mrnev
        codes = ";".join(c.iso3 for c in countries)
        meta, rows = await self._pages(
            f"country/{codes}/indicator/{indicator_id}", params, f"indicator {indicator_id}", DAY
        )
        observations = [
            Observation(
                country_iso3=r.get("countryiso3code") or r["country"]["id"],
                country=clean_text(r["country"]["value"], 100),
                year=int(str(r["date"])[:4]),
                value=r.get("value"),
            )
            for r in rows
        ]
        name = clean_text(rows[0]["indicator"]["value"], 200) if rows else indicator_id
        return Series(
            indicator_id=indicator_id,
            indicator_name=name,
            last_updated=meta.get("lastupdated"),
            observations=observations,
        )
