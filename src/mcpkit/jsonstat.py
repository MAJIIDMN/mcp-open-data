"""Decoder for JSON-stat 2.0 datasets (https://json-stat.org/full/) into flat observations.

`value` and `status` may be dense arrays or sparse {"flat index": x} objects, laid out in
row-major order over `id`/`size`.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from mcpkit.security import clean_text


class Dimension(BaseModel):
    id: str
    label: str
    codes: list[str]
    labels: dict[str, str]


class Observation(BaseModel):
    coords: dict[str, str]
    value: float | None
    status: str | None = None


class Dataset(BaseModel):
    label: str
    updated: str | None
    dimensions: list[Dimension]
    observations: list[Observation]

    @property
    def is_empty(self) -> bool:
        return not self.observations

    def empty_dimensions(self) -> list[str]:
        return [d.id for d in self.dimensions if not d.codes]


def _ordered_codes(category: dict[str, Any]) -> list[str]:
    index = category.get("index")
    if index is None:
        return list(category.get("label", {}))
    if isinstance(index, list):
        return list(index)
    return [code for code, _ in sorted(index.items(), key=lambda kv: kv[1])]


def _cells(raw: Any) -> dict[int, Any]:
    if raw is None:
        return {}
    if isinstance(raw, list):
        return {i: v for i, v in enumerate(raw) if v is not None}
    if isinstance(raw, dict):
        return {int(k): v for k, v in raw.items()}
    return {}


def decode(data: dict[str, Any]) -> Dataset:
    if data.get("class", "dataset") != "dataset" or "id" not in data or "size" not in data:
        raise ValueError("Not a JSON-stat 2.0 dataset (needs class=dataset, id and size)")
    ids: list[str] = data["id"]
    sizes: list[int] = data["size"]
    dimensions = []
    for dim_id, size in zip(ids, sizes, strict=True):
        raw = data["dimension"][dim_id]
        category = raw.get("category", {})
        codes = _ordered_codes(category)
        if len(codes) != size:
            raise ValueError(f"Dimension {dim_id!r} has {len(codes)} codes but size {size}")
        labels = {c: clean_text(category.get("label", {}).get(c, c), 200) for c in codes}
        dimensions.append(
            Dimension(id=dim_id, label=clean_text(raw.get("label", dim_id), 200), codes=codes, labels=labels)
        )

    strides = [1] * len(sizes)
    for i in range(len(sizes) - 2, -1, -1):
        strides[i] = strides[i + 1] * sizes[i + 1]

    values = _cells(data.get("value"))
    raw_status = data.get("status")
    statuses = _cells(raw_status) if not isinstance(raw_status, str) else {}
    observations = []
    for flat in sorted(values):
        coords = {}
        for dim, stride, size in zip(dimensions, strides, sizes, strict=True):
            coords[dim.id] = dim.codes[(flat // stride) % size]
        value = values[flat]
        status = raw_status if isinstance(raw_status, str) else statuses.get(flat)
        status = clean_text(status, 20) or None
        observations.append(
            Observation(coords=coords, value=None if value is None else float(value), status=status)
        )
    return Dataset(
        label=clean_text(data.get("label", ""), 300),
        updated=data.get("updated"),
        dimensions=dimensions,
        observations=observations,
    )
