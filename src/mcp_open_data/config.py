"""The configuration `uvx mcp-open-data` runs with; configs/default.yaml mirrors it for mcpkit."""

from __future__ import annotations

from mcpkit.config import ServerConfig

INSTRUCTIONS = (
    "Open data from the World Bank and Eurostat. Search for an indicator or dataset id first, "
    "then fetch or compare values. Cite the license and attribution returned with the data."
)


def default_config() -> ServerConfig:
    return ServerConfig(
        name="mcp-open-data",
        instructions=INSTRUCTIONS,
        plugins=["mcp_open_data.toolsets"],
        toolsets=[{"impl": "worldbank"}, {"impl": "eurostat"}],
        output_token_budget=6000,
    )
