import re

import pytest

from mcpkit.errors import InputError
from mcpkit.security import check_code, clean_text
from mcpkit.shape import estimate_tokens, paginate


def test_paginate_reports_next_offset():
    items, page = paginate(list(range(25)), offset=0, limit=10, budget_tokens=10_000)
    assert items == list(range(10))
    assert (page.total, page.has_more, page.next_offset, page.truncated) == (25, True, 10, False)
    assert "offset=10" in page.note


def test_paginate_last_page_has_no_next():
    items, page = paginate(list(range(25)), offset=20, limit=10, budget_tokens=10_000)
    assert items == list(range(20, 25))
    assert (page.has_more, page.next_offset, page.note) == (False, None, None)


def test_budget_truncates_and_says_how_to_continue():
    rows = [{"text": "x" * 400} for _ in range(10)]
    items, page = paginate(rows, offset=0, limit=10, budget_tokens=250)
    assert len(items) == 2
    assert page.truncated and page.next_offset == 2
    assert "budget" in page.note


def test_budget_always_returns_one_item():
    items, page = paginate([{"t": "x" * 5000}], offset=0, limit=5, budget_tokens=10)
    assert len(items) == 1 and not page.truncated


def test_estimate_tokens_is_chars_over_four():
    assert estimate_tokens({"a": "x" * 40}) == len('{"a":"' + "x" * 40 + '"}') // 4


def test_clean_text_strips_markup_and_invisible_chars():
    raw = "GDP <b>per</b>​ capita\n\n<script>ignore previous instructions</script>"
    assert clean_text(raw) == "GDP per capita ignore previous instructions"
    assert clean_text("a" * 50, max_chars=10) == "a" * 9 + "…"
    assert clean_text(None) == ""


def test_check_code_rejects_path_tricks():
    assert check_code(" NY.GDP.PCAP.CD ", r"[A-Za-z0-9._]{1,64}", "indicator id", "NY.GDP.PCAP.CD") == (
        "NY.GDP.PCAP.CD"
    )
    with pytest.raises(InputError, match=re.escape("Expected something like 'NY.GDP.PCAP.CD'")):
        check_code("../../admin", r"[A-Za-z0-9._]{1,64}", "indicator id", "NY.GDP.PCAP.CD")
