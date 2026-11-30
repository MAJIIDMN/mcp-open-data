from pathlib import Path

import pytest
from mcp import Client

from mcpkit.config import load_config
from mcpkit.server import build_server

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
async def client():
    config = load_config(ROOT / "configs" / "offline.yaml")
    config.http.fixtures_dir = str(ROOT / "tests" / "fixtures")
    server, _ = build_server(config)
    async with Client(server) as c:
        yield c
