import pytest

from planharness.providers import ProviderError, Tool, ToolResult, get_provider
from planharness.providers.scripted import ScriptedProvider


def _tools(seen):
    return [Tool("a", "", {}, lambda args: seen.append(args) or ToolResult("ok")),
            Tool("finish_unit", "", {}, lambda args: ToolResult("done", ends_session=True))]


def test_plays_calls_and_stops_on_finish():
    seen = []
    script = lambda s, p, t: [("a", {"x": 1}), ("finish_unit", {}), ("a", {"x": 2})]
    r = ScriptedProvider(script).run_session("s", "p", _tools(seen), 30, lambda e: None)
    assert (r.stop, r.turns, seen) == ("finished", 2, [{"x": 1}])
    assert (r.input_tokens, r.output_tokens, r.model_seconds, r.error) == (0, 0, 0, None)


def test_budget():
    seen = []
    r = ScriptedProvider(lambda s, p, t: [("a", {"x": i}) for i in range(5)]).run_session(
        "s", "p", _tools(seen), 3, lambda e: None)
    assert (r.stop, r.turns, len(seen)) == ("budget", 3, 3)


def test_script_exhausted():
    r = ScriptedProvider(lambda s, p, t: [("a", {})]).run_session("s", "p", _tools([]), 30, lambda e: None)
    assert (r.stop, r.turns) == ("budget", 1)


def test_unknown_tool_reaches_no_handler():
    seen, events = [], []
    r = ScriptedProvider(lambda s, p, t: [("nope", {}), ("a", {"x": 1})]).run_session(
        "s", "p", _tools(seen), 30, events.append)
    assert events[1].kind == "tool_result" and events[1].data == "unknown tool: nope"
    assert (r.turns, seen) == (2, [{"x": 1}])


def test_events_are_reported():
    events = []
    ScriptedProvider(lambda s, p, t: [("a", {"x": 1})]).run_session("s", "p", _tools([]), 30, events.append)
    assert [(e.kind, e.name, e.data) for e in events] == [("tool_call", "a", {"x": 1}), ("tool_result", "a", "ok")]


def test_script_receives_session_inputs_and_errors_propagate():
    got = []
    tools = _tools([])

    def script(s, p, t):
        got.append((s, p, t))
        raise ProviderError("down")

    with pytest.raises(ProviderError):
        ScriptedProvider(script).run_session("sys", "pkt", tools, 30, lambda e: None)
    assert got == [("sys", "pkt", tools)]


def test_unknown_provider():
    with pytest.raises(ValueError):
        get_provider("nope", "m")
