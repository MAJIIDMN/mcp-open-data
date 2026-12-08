import mcpkit

import mcp_open_data


def test_versions_match_pyproject():
    assert mcpkit.__version__ == mcp_open_data.__version__ == "0.2.0"
