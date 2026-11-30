"""Resources and prompts of the worldbank toolset."""

import json

import pytest

pytestmark = pytest.mark.anyio


async def test_indicator_resource_template(client):
    templates = (await client.list_resource_templates()).resource_templates
    assert [t.uri_template for t in templates] == ["worldbank://indicator/{indicator_id}"]
    result = await client.read_resource("worldbank://indicator/NY.GDP.PCAP.CD")
    data = json.loads(result.contents[0].text)
    assert data["name"] == "GDP per capita (current US$)"
    assert data["source_note"] and "CC BY 4.0" in data["license"]


async def test_prompts_mention_the_tools_to_use(client):
    names = {p.name for p in (await client.list_prompts()).prompts}
    assert names == {"compare_countries", "indicator_trend"}
    args = {"indicator": "GDP per capita", "countries": "IDN, VNM"}
    prompt = await client.get_prompt("compare_countries", args)
    text = prompt.messages[0].content.text
    assert "wb_compare_countries" in text and "latest available year" in text
