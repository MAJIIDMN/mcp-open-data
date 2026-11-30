"""Eurostat dissemination API: JSON-stat statistics endpoint and the table-of-contents catalogue."""

from __future__ import annotations

import csv
import io
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from pydantic import BaseModel

from mcpkit.errors import InputError, UpstreamError
from mcpkit.http import DAY, HttpClient
from mcpkit.jsonstat import Dataset, decode
from mcpkit.search import Hit, KeywordIndex
from mcpkit.security import check_code, clean_text

HOST = "ec.europa.eu"
BASE = "https://ec.europa.eu/eurostat/api/dissemination"
LICENSE = "Eurostat reuse policy: free reuse with acknowledgement (Commission Decision 2011/833/EU)"
ATTRIBUTION = "Source: Eurostat (https://ec.europa.eu/eurostat)"
DATASET_CODE = r"[A-Za-z0-9_]{2,40}"
DIMENSION = r"[A-Za-z_][A-Za-z0-9_]{0,30}"
FILTER_VALUE = r"[A-Za-z0-9_.\-]{1,40}"
PERIOD = r"[0-9]{4}(-[A-Z0-9]{2,3})?"


class DatasetInfo(BaseModel):
    code: str
    title: str
    last_update: str
    data_start: str
    data_end: str


def parse_toc(text: str) -> list[DatasetInfo]:
    """Datasets and tables from the tab-separated TOC; folders and duplicate codes are skipped."""
    seen: set[str] = set()
    out: list[DatasetInfo] = []
    for row in csv.DictReader(io.StringIO(text), delimiter="\t"):
        code = (row.get("code") or "").strip()
        if row.get("type", "").strip() not in {"dataset", "table"} or not code or code in seen:
            continue
        seen.add(code)
        out.append(
            DatasetInfo(
                code=code,
                title=clean_text(row.get("title"), 200),
                last_update=(row.get("last update of data") or "").strip(),
                data_start=(row.get("data start") or "").strip(),
                data_end=(row.get("data end") or "").strip(),
            )
        )
    return out


def _error_label(body: Any) -> str:
    if isinstance(body, dict) and body.get("error"):
        errors = body["error"] if isinstance(body["error"], list) else [body["error"]]
        return "; ".join(clean_text(e.get("label"), 300) for e in errors if isinstance(e, dict))
    return ""


class Eurostat:
    def __init__(self, http: Callable[[], HttpClient]):
        self._http = http
        self._index: KeywordIndex[DatasetInfo] | None = None

    async def catalogue(self) -> KeywordIndex[DatasetInfo]:
        if self._index is None:
            text = await self._http().get_text(f"{BASE}/catalogue/toc/txt", {"lang": "en"}, ttl=7 * DAY)
            items = parse_toc(text)
            self._index = KeywordIndex(items, [f"{d.title} {d.code}" for d in items], [d.code for d in items])
        return self._index

    async def search(self, query: str) -> list[Hit[DatasetInfo]]:
        return (await self.catalogue()).search(query)

    async def dataset(
        self,
        code: str,
        filters: Mapping[str, Sequence[str]] | None = None,
        *,
        since: str | None = None,
        until: str | None = None,
        last_periods: int | None = None,
    ) -> Dataset:
        code = check_code(code, DATASET_CODE, "dataset code", "nama_10_pc").lower()
        params: list[tuple[str, Any]] = [("format", "JSON"), ("lang", "EN")]
        for dim, values in (filters or {}).items():
            dim = check_code(dim, DIMENSION, "dimension", "geo").lower()
            for value in values:
                params.append((dim, check_code(value, FILTER_VALUE, f"{dim} code", "DE")))
        if last_periods:
            params.append(("lastTimePeriod", last_periods))
        if since:
            params.append(("sinceTimePeriod", check_code(since, PERIOD, "period", "2020-Q1")))
        if until:
            params.append(("untilTimePeriod", check_code(until, PERIOD, "period", "2023")))
        try:
            payload = await self._http().get_json(f"{BASE}/statistics/1.0/data/{code}", params, ttl=DAY)
        except UpstreamError as e:
            label = _error_label(e.body)
            if e.status == 404:
                raise InputError(
                    f"Unknown Eurostat dataset {code!r}; find codes with eurostat_search_datasets."
                ) from e
            if e.status == 413:
                raise InputError(self._too_large(code)) from e
            if e.status == 400:
                raise InputError(
                    f"Eurostat rejected the query: {label or 'bad parameters'}. "
                    f"Check dimension names and codes with eurostat_describe_dataset('{code}')."
                ) from e
            raise
        if isinstance(payload, dict) and "warning" in payload:
            raise InputError(self._too_large(code))
        try:
            return decode(payload)
        except (ValueError, KeyError) as e:
            raise UpstreamError(f"Eurostat returned an unreadable answer for {code}.", body=payload) from e

    @staticmethod
    def _too_large(code: str) -> str:
        return (
            f"The {code} selection is too large for a synchronous answer. Add filters (for example geo and "
            "unit) or use last_periods, then call again."
        )
