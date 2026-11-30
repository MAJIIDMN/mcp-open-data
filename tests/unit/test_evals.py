import pytest

from mcpkit.evals.checkers import to_number
from mcpkit.evals.harness import render_markdown, summarise
from mcpkit.registry import CHECKERS
from mcpkit.schemas import TaskResult, ToolCallRecord


def check(spec, answer, expected):
    return CHECKERS.create(spec).check(answer, expected)


def test_exact_is_case_and_space_insensitive_with_aliases():
    assert check("exact", " tha ", "THA")
    assert check({"impl": "exact", "also": ["Thailand"]}, "thailand", "THA")
    assert not check("exact", None, "THA")
    assert not check("exact", "VNM", "THA")


def test_numeric_parses_text_and_applies_tolerance():
    assert check({"impl": "numeric", "rel_tol": 0.001}, "about 281,190,067 people", 281190067)
    assert check("numeric", 28.5, 28.468)
    assert not check({"impl": "numeric", "rel_tol": 0.0001}, 28.5, 28.468)
    assert not check("numeric", "no number", 1)
    assert to_number(True) is None


def test_set_accepts_lists_and_delimited_text():
    assert check("set", ["ind", "BGD"], ["BGD", "IND"])
    assert check("set", "BGD, IND", ["IND", "BGD"])
    assert not check("set", ["BGD"], ["BGD", "IND"])


def call(tool, error=False, tokens=10, ms=5.0):
    return ToolCallRecord(tool=tool, args={}, is_error=error, latency_ms=ms, output_tokens=tokens)


def result(task_id, success, trace, ms=10.0):
    return TaskResult(
        task_id=task_id,
        success=success,
        answer="x",
        expected="y",
        calls=len(trace),
        tool_errors=sum(c.is_error for c in trace),
        latency_ms=ms,
        output_tokens=sum(c.output_tokens for c in trace),
        trace=trace,
    )


def test_summary_metrics_and_report():
    results = [
        result("a", True, [call("search", tokens=20), call("get")], ms=10),
        result("b", False, [call("get", error=True, tokens=30)], ms=30),
    ]
    summary = summarise("scripted", results)
    assert summary.success_rate == 0.5
    assert summary.tool_calls_per_task == 1.5
    assert summary.tool_error_rate == pytest.approx(0.333, abs=1e-3)
    assert summary.output_tokens_per_call == 20.0
    assert summary.per_tool["get"]["calls"] == 2 and summary.per_tool["get"]["error_rate"] == 0.5
    report = render_markdown(summary, results)
    assert "| Task success rate | 50.0% |" in report and "`b`" in report
