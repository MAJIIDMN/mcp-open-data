import mcp_open_data
import mcpkit


def test_versions_match_pyproject():
    assert mcpkit.__version__ == mcp_open_data.__version__ == "0.2.0"
