"""eurostat_* tools end to end, replaying recorded Eurostat responses."""

import pytest

from mcp_open_data.providers.eurostat import parse_toc

pytestmark = pytest.mark.anyio
NAMA = {"geo": ["DE", "FR"], "unit": ["CP_EUR_HAB"], "na_item": ["B1GQ"]}


async def call(client, tool, **args):
    return await client.call_tool(tool, args)


async def test_search_finds_gdp_per_capita_dataset(client):
    data = (await call(client, "eurostat_search_datasets", query="gdp per capita")).structured_content
    assert "nama_10_pc" in [d["code"] for d in data["datasets"]]
    assert all(d["title"] for d in data["datasets"])


async def test_describe_lists_dimensions_without_time(client):
    data = (
        await call(client, "eurostat_describe_dataset", code="nama_10_pc", max_codes_per_dimension=5)
    ).structured_content
    dims = {d["id"]: d for d in data["dimensions"]}
    assert set(dims) == {"freq", "unit", "na_item", "geo"}
    assert dims["geo"]["total_codes"] > 5 and len(dims["geo"]["codes"]) == 5
    assert dims["unit"]["codes"]["CP_EUR_HAB"].startswith("Current prices")


async def test_get_data_returns_flat_rows_labels_and_flags(client):
    data = (
        await call(client, "eurostat_get_data", code="nama_10_pc", filters=NAMA, since="2022")
    ).structured_content
    assert {r["coords"]["geo"] for r in data["rows"]} == {"DE", "FR"}
    assert all(r["coords"]["time"] >= "2022" for r in data["rows"])
    assert data["labels"]["geo"] == {"DE": "Germany", "FR": "France"}
    assert "Eurostat" in data["attribution"]


async def test_get_data_accepts_years_as_integers(client):
    as_int = await call(client, "eurostat_get_data", code="nama_10_pc", filters=NAMA, since=2022)
    as_str = await call(client, "eurostat_get_data", code="nama_10_pc", filters=NAMA, since="2022")
    assert not as_int.is_error
    assert as_int.structured_content["rows"] == as_str.structured_content["rows"]


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ({"code": "nama_10_pc", "filters": {"geo": ["ZZ"]}, "last_periods": 1}, "No codes matched for: geo"),
        (
            {"code": "nama_10_pc", "filters": {"foo": ["bar"]}, "last_periods": 1},
            'Dimension "FOO" is not defined',
        ),
        ({"code": "notadataset", "filters": {"geo": ["DE"]}}, "eurostat_search_datasets"),
        ({"code": "nama_10_pc", "filters": {}}, "at least one filter"),
        ({"code": "nama_10_pc", "filters": {"geo": ["DE"]}, "since": "2020", "last_periods": 2}, "not both"),
        ({"code": "nama_10_pc", "filters": {"geo": ["DE&x=1"]}}, "Invalid geo code"),
        ({"code": "nama_10_pc", "filters": {"geo": ["DE"]}, "since": "2020&x"}, "Invalid period"),
    ],
)
async def test_errors_explain_the_fix(client, args, expected):
    result = await call(client, "eurostat_get_data", **args)
    assert result.is_error and expected in result.content[0].text


def test_toc_parser_skips_folders_and_duplicates():
    toc = (
        '"title"\t"code"\t"type"\t"last update of data"\t"last table structure change"\t"data start"\t"data end"\t"values"\n'
        '"Database by themes"\t"data"\t"folder"\t" "\t" "\t" "\t" "\t\n'
        '"  GDP per capita"\t"nama_10_pc"\t"dataset"\t"27.11.2026"\t"20.10.2026"\t"1975"\t"2025"\t140541\n'
        '"  GDP per capita"\t"nama_10_pc"\t"dataset"\t"27.11.2026"\t"20.10.2026"\t"1975"\t"2025"\t140541\n'
    )
    items = parse_toc(toc)
    assert [(i.code, i.title, i.data_end) for i in items] == [("nama_10_pc", "GDP per capita", "2025")]
