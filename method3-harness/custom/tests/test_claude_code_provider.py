import asyncio

import pytest
from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock

from planharness.providers import Event, ProviderError, Tool, ToolResult
from planharness.providers import claude_code as cc

SCHEMA = {"type": "object", "properties": {"x": {"type": "string"}}, "required": ["x"]}


def result_msg(subtype="success", is_error=False, **kw):
    base = dict(subtype=subtype, duration_ms=0, duration_api_ms=0, is_error=is_error, num_turns=0, session_id="s")
    base.update(kw)
    return ResultMessage(**base)


def say(text):
    return AssistantMessage(content=[TextBlock(text)], model="m")


class Fake:
    """Replaces the SDK: records options and calls, replays a script of messages and tool calls."""

    def __init__(self, script):
        self.script = script
        self.options = None
        self.prompt = None
        self.interrupted = False
        self.tools = {}
        self.tool_outputs = []
        self.raises = None

    def install(self, monkeypatch):
        def create_server(name, version="1.0.0", tools=None):
            self.tools = {t.name: t for t in tools}
            return {"type": "sdk", "name": name, "tools": tools}

        fake = self

        class Client:
            def __init__(self, options):
                fake.options = options

            async def __aenter__(self):
                if fake.raises:
                    raise fake.raises
                return self

            async def __aexit__(self, *a):
                return False

            async def query(self, prompt):
                fake.prompt = prompt

            async def interrupt(self):
                fake.interrupted = True

            async def receive_response(self):
                for item in fake.script:
                    if isinstance(item, tuple):  # ("call", name, args): the SDK calls the tool
                        out = await fake.tools[item[1]].handler(item[2])
                        fake.tool_outputs.append(out)
                    elif item == "HANG":
                        await asyncio.sleep(60)
                    elif item == "RAISE":
                        raise RuntimeError("cli died")
                    elif fake.interrupted and not isinstance(item, ResultMessage):
                        continue
                    else:
                        yield item

        monkeypatch.setattr(cc, "create_sdk_mcp_server", create_server)
        monkeypatch.setattr(cc, "ClaudeSDKClient", Client)


def run(fake, monkeypatch, tools=None, max_turns=7):
    fake.install(monkeypatch)
    events = []
    tools = tools if tools is not None else [Tool("t", "desc", SCHEMA, lambda a: ToolResult("ok " + a["x"]))]
    res = cc.ClaudeCodeProvider("claude-x").run_session("SYS", "PACKET", tools, max_turns, events.append)
    return res, events


def test_options_isolate_the_session(monkeypatch):
    fake = Fake([result_msg()])
    run(fake, monkeypatch, max_turns=7)
    o = fake.options
    assert o.tools == [] and o.setting_sources == []
    assert o.system_prompt == "SYS" and o.model == "claude-x" and o.max_turns == 7
    assert o.allowed_tools == ["mcp__harness__t"] and o.permission_mode == "dontAsk"
    assert "harness" in o.mcp_servers and o.cwd
    assert fake.prompt == "PACKET"
    assert fake.tools["t"].description == "desc" and fake.tools["t"].input_schema == SCHEMA


def test_handler_result_reaches_the_model_as_text(monkeypatch):
    fake = Fake([say("thinking"), ("call", "t", {"x": "1"}), result_msg()])
    _, events = run(fake, monkeypatch)
    assert fake.tool_outputs == [{"content": [{"type": "text", "text": "ok 1"}], "is_error": False}]
    assert [(e.kind, e.name, e.data) for e in events] == [
        ("reply", None, "thinking"), ("tool_call", "t", {"x": "1"}), ("tool_result", "t", "ok 1")]


def test_refusal_sets_is_error(monkeypatch):
    tool = Tool("t", "d", SCHEMA, lambda a: ToolResult("refused: bad", is_error=True))
    fake = Fake([("call", "t", {"x": "1"}), result_msg()])
    res, _ = run(fake, monkeypatch, [tool])
    assert fake.tool_outputs[0]["is_error"] is True
    assert res.stop == "budget" and not fake.interrupted


def test_finish_interrupts(monkeypatch):
    tool = Tool("finish_unit", "d", SCHEMA, lambda a: ToolResult("accepted", ends_session=True))
    fake = Fake([("call", "finish_unit", {"x": "1"}), say("more talk"),
                 result_msg("error_during_execution", is_error=True, num_turns=2)])
    res, events = run(fake, monkeypatch, [tool])
    assert fake.interrupted and res.stop == "finished" and res.error is None and res.turns == 2
    assert [e.kind for e in events] == ["tool_call", "tool_result"]


def test_turn_cap_is_budget(monkeypatch):
    fake = Fake([result_msg("error_max_turns", is_error=True, num_turns=7)])
    res, _ = run(fake, monkeypatch)
    assert res.stop == "budget" and res.turns == 7


def test_text_only_end_is_budget(monkeypatch):
    res, events = run(Fake([say("done, I think"), result_msg()]), monkeypatch)
    assert res.stop == "budget" and events == [Event("reply", None, "done, I think")]


def test_sdk_error_becomes_provider_error(monkeypatch):
    fake = Fake([])
    fake.raises = RuntimeError("not logged in")
    with pytest.raises(ProviderError, match="claude-code: not logged in"):
        run(fake, monkeypatch)


def test_error_result_becomes_provider_error(monkeypatch):
    fake = Fake([result_msg("success", is_error=True, result="rate limit", api_error_status=429)])
    with pytest.raises(ProviderError, match="claude-code: rate limit"):
        run(fake, monkeypatch)


def test_usage_is_mapped(monkeypatch):
    usage = {"input_tokens": 10, "cache_read_input_tokens": 5, "cache_creation_input_tokens": 3, "output_tokens": 4}
    fake = Fake([result_msg(num_turns=3, duration_api_ms=2500, usage=usage)])
    res, _ = run(fake, monkeypatch)
    assert (res.turns, res.input_tokens, res.output_tokens, res.model_seconds) == (3, 18, 4, 2.5)


def test_missing_usage_counts_as_zero(monkeypatch):
    res, _ = run(Fake([result_msg()]), monkeypatch)
    assert (res.turns, res.input_tokens, res.output_tokens, res.model_seconds) == (0, 0, 0, 0.0)


FINISH = Tool("finish_unit", "d", SCHEMA, lambda a: ToolResult("accepted", ends_session=True))
CALL = ("call", "finish_unit", {"x": "1"})


def test_no_result_after_finish_is_still_finished(monkeypatch):
    monkeypatch.setattr(cc, "FINISH_GRACE", 0.05)
    res, _ = run(Fake([CALL, "HANG"]), monkeypatch, [FINISH])
    assert res.stop == "finished" and res.turns == 0


def test_sdk_error_after_finish_is_still_finished(monkeypatch):
    res, _ = run(Fake([CALL, "RAISE"]), monkeypatch, [FINISH])
    assert res.stop == "finished"


def test_hung_session_times_out(monkeypatch):
    monkeypatch.setattr(cc, "SESSION_TIMEOUT", 0.05)
    with pytest.raises(ProviderError, match="session timed out"):
        run(Fake(["HANG"]), monkeypatch)


def test_result_already_after_finish_needs_no_interrupt(monkeypatch):
    fake = Fake([CALL, result_msg(num_turns=4)])
    res, _ = run(fake, monkeypatch, [FINISH])
    assert not fake.interrupted and res.stop == "finished" and res.turns == 4


def test_session_without_result_is_provider_error(monkeypatch):
    with pytest.raises(ProviderError, match="without a result"):
        run(Fake([say("hi")]), monkeypatch)


def test_raising_handler_returns_error_result(monkeypatch):
    def boom(a):
        raise ValueError("x")
    fake = Fake([("call", "t", {"x": "1"}), result_msg()])
    _, events = run(fake, monkeypatch, [Tool("t", "d", SCHEMA, boom)])
    assert fake.tool_outputs[0] == {"content": [{"type": "text", "text": "internal error: ValueError"}],
                                    "is_error": True}
    assert [e.kind for e in events] == ["tool_call", "tool_result"]
