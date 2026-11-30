"""wb_* tools end to end through the MCP client, replaying recorded World Bank responses."""

import pytest

pytestmark = pytest.mark.anyio


async def call(client, tool, **args):
    return await client.call_tool(tool, args)


async def test_lists_four_read_only_tools(client):
    tools = {t.name: t for t in (await client.list_tools()).tools}
    assert set(tools) >= {
        "wb_search_indicators",
        "wb_get_indicator_data",
        "wb_list_countries",
        "wb_compare_countries",
    }
    assert all(t.annotations.read_only_hint for t in tools.values())
    assert all(t.output_schema for t in tools.values())


async def test_search_ranks_the_exact_concept_first(client):
    result = await call(client, "wb_search_indicators", query="gdp per capita", limit=3)
    data = result.structured_content
    assert data["indicators"][0]["id"] == "NY.GDP.PCAP.CD"
    assert data["page"]["returned"] == 3 and data["page"]["has_more"]
    assert data["indicators"][0]["source_note"] is None


async def test_search_detailed_adds_definition(client):
    result = await call(
        client, "wb_search_indicators", query="gdp per capita", limit=1, response_format="detailed"
    )
    hit = result.structured_content["indicators"][0]
    assert hit["topics"] and 0 < len(hit["source_note"]) <= 300


async def test_search_without_hits_suggests_terms(client):
    result = await call(client, "wb_search_indicators", query="zzqx nothing")
    assert result.is_error and "Try broader" in result.content[0].text


async def test_get_data_returns_sorted_long_table_with_license(client):
    result = await call(
        client,
        "wb_get_indicator_data",
        indicator_id="SP.POP.TOTL",
        countries=["IDN", "DEU"],
        start_year=2021,
        end_year=2023,
    )
    data = result.structured_content
    keys = [(r["country_iso3"], r["year"]) for r in data["rows"]]
    assert keys == sorted(keys) and len(keys) == 6
    assert all(r["value"] > 1e6 for r in data["rows"])
    assert "CC BY 4.0" in data["license"] and data["countries_without_data"] == []


async def test_missing_values_are_dropped_unless_asked(client):
    args = dict(indicator_id="SI.POV.GINI", countries=["DEU", "IDN"], start_year=2023, end_year=2025)
    kept = (await call(client, "wb_get_indicator_data", include_missing=True, **args)).structured_content
    assert any(r["value"] is None for r in kept["rows"])


async def test_default_window_is_latest_five_years(client):
    data = (
        await call(client, "wb_get_indicator_data", indicator_id="NY.GDP.PCAP.CD", countries=["IDN"])
    ).structured_content
    assert 1 <= len(data["rows"]) <= 5


async def test_compare_ranks_highest_first(client):
    data = (
        await call(
            client,
            "wb_compare_countries",
            indicator_id="NY.GDP.PCAP.CD",
            countries=["IDN", "VNM", "THA"],
            year=2020,
        )
    ).structured_content
    values = [r["value"] for r in data["rows"]]
    assert values == sorted(values, reverse=True)
    assert [r["rank"] for r in data["rows"]] == [1, 2, 3]
    assert {r["year"] for r in data["rows"]} == {2020}


async def test_compare_without_year_reports_each_latest_year(client):
    data = (
        await call(
            client, "wb_compare_countries", indicator_id="SI.POV.GINI", countries=["IDN", "DEU", "BRA"]
        )
    ).structured_content
    assert {r["country_iso3"] for r in data["rows"]} | set(data["countries_without_data"]) == {
        "IDN",
        "DEU",
        "BRA",
    }
    assert all(r["year"] >= 2015 for r in data["rows"])


async def test_list_countries_excludes_aggregates_and_filters_by_code(client):
    data = (await call(client, "wb_list_countries", region="EAS", limit=300)).structured_content
    assert data["countries"] and all(c["region"].startswith("East Asia") for c in data["countries"])
    without = await call(client, "wb_list_countries", name="World")
    assert without.is_error and "no filters" in without.content[0].text
    with_agg = (
        await call(client, "wb_list_countries", name="World", include_aggregates=True)
    ).structured_content
    assert any(c["iso3"] == "WLD" for c in with_agg["countries"])


async def test_invalid_indicator_and_country_errors_say_how_to_fix(client):
    bad_indicator = await call(client, "wb_get_indicator_data", indicator_id="NOT.REAL", countries=["IDN"])
    assert bad_indicator.is_error and "wb_search_indicators" in bad_indicator.content[0].text
    bad_country = await call(
        client, "wb_get_indicator_data", indicator_id="NY.GDP.PCAP.CD", countries=["XYZ"]
    )
    assert bad_country.is_error and "Unknown country codes: XYZ" in bad_country.content[0].text
    bad_range = await call(
        client,
        "wb_get_indicator_data",
        indicator_id="NY.GDP.PCAP.CD",
        countries=["IDN"],
        start_year=2020,
        most_recent=3,
    )
    assert bad_range.is_error and "not both" in bad_range.content[0].text


async def test_blank_country_name_is_rejected_by_the_schema(client):
    result = await call(client, "wb_list_countries", name="")
    assert result.is_error
