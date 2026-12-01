import pytest
from ollama import ChatResponse, Message

from planharness.providers import Event, ProviderError, Tool, ToolResult
from planharness.providers.ollama import OllamaProvider

NUDGE = "Call a tool, or finish_unit when the unit is complete."


def reply(content="", calls=(), prompt=0, out=0, ns=0, thinking=None):
    tool_calls = [Message.ToolCall(function=Message.ToolCall.Function(name=n, arguments=a)) for n, a in calls]
    return ChatResponse(model="m", message=Message(role="assistant", content=content, thinking=thinking,
                                                   tool_calls=tool_calls or None),
                        prompt_eval_count=prompt, eval_count=out, total_duration=ns)


class FakeClient:
    def __init__(self, *replies):
        self.replies, self.requests = list(replies), []

    def chat(self, **kwargs):
        self.requests.append({**kwargs, "messages": [dict(m) for m in kwargs["messages"]]})
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def tools(seen=None):
    def echo(args):
        if seen is not None:
            seen.append(args)
        return ToolResult(f"echo {args}")

    return [Tool("echo", "echo it", {"type": "object", "properties": {}, "required": []}, echo),
            Tool("finish_unit", "done", {"type": "object", "properties": {}, "required": []},
                 lambda a: ToolResult("accepted", ends_session=True))]


def run(client, max_turns=10, tool_list=None, num_ctx=32768):
    events = []
    result = OllamaProvider("m", client=client, num_ctx=num_ctx).run_session(
        "SYS", "PACKET", tool_list or tools(), max_turns, events.append)
    return result, events


def test_tool_calls_are_executed_and_returned():
    seen = []
    client = FakeClient(reply(calls=[("echo", {"x": 1})]), reply(calls=[("finish_unit", {})]))
    result, events = run(client, tool_list=tools(seen))
    assert seen == [{"x": 1}] and result.stop == "finished" and result.turns == 2
    second = client.requests[1]["messages"]
    assert second[0] == {"role": "system", "content": "SYS"}
    assert second[1] == {"role": "user", "content": "PACKET"}
    assert second[2]["role"] == "assistant" and second[2]["tool_calls"][0]["function"]["name"] == "echo"
    assert second[3] == {"role": "tool", "content": "echo {'x': 1}", "tool_name": "echo"}
    assert [e.kind for e in events] == ["reply", "tool_call", "tool_result", "reply", "tool_call", "tool_result"]
    assert events[1] == Event("tool_call", "echo", {"x": 1})


def test_thinking_is_not_sent_back():
    client = FakeClient(reply(calls=[("echo", {})], thinking="secret"), reply(calls=[("finish_unit", {})]))
    run(client)
    assert "thinking" not in client.requests[1]["messages"][2]


def test_text_reply_gets_a_nudge_and_counts_a_turn():
    client = FakeClient(reply("hmm"), reply(calls=[("finish_unit", {})]))
    result, events = run(client)
    assert result.turns == 2 and result.stop == "finished"
    msgs = client.requests[1]["messages"]
    assert msgs[2]["content"] == "hmm" and msgs[3] == {"role": "user", "content": NUDGE}
    assert events[0] == Event("reply", None, "hmm")


def test_finish_ends_the_session():
    seen = []
    client = FakeClient(reply(calls=[("finish_unit", {}), ("echo", {})]))
    result, _ = run(client, tool_list=tools(seen))
    assert result.stop == "finished" and seen == [] and len(client.requests) == 1


def test_budget():
    client = FakeClient(reply("a"), reply("b"), reply("c"))
    result, _ = run(client, max_turns=2)
    assert result.stop == "budget" and result.turns == 2 and len(client.requests) == 2


def test_tokens_and_time_are_summed():
    client = FakeClient(reply(calls=[("echo", {})], prompt=10, out=3, ns=2_000_000_000),
                        reply(calls=[("finish_unit", {})], prompt=20, out=4, ns=500_000_000))
    result, _ = run(client)
    assert (result.input_tokens, result.output_tokens, result.model_seconds) == (30, 7, 2.5)
    assert result.error is None


def test_unknown_tool_is_an_error_result_not_an_exception():
    client = FakeClient(reply(calls=[("nope", {})]), reply(calls=[("finish_unit", {})]))
    _, events = run(client)
    text = client.requests[1]["messages"][3]["content"]
    assert text == "ERROR: unknown tool: nope. Available: echo, finish_unit"
    assert events[2] == Event("tool_result", "nope", "unknown tool: nope. Available: echo, finish_unit")


def test_string_arguments_are_parsed_and_bad_ones_refused():
    seen = []
    client = FakeClient(reply(calls=[("echo", {})]), reply(calls=[("echo", {})]),
                        reply(calls=[("finish_unit", {})]))
    # The pydantic type only allows mappings, so set the strings after validation.
    for r, a in zip(client.replies[:2], ['{"a": 2}', "not json"]):
        r.message.tool_calls[0].function.arguments = a
    run(client, tool_list=tools(seen))
    assert seen == [{"a": 2}]
    assert client.requests[2]["messages"][-1]["content"].startswith("ERROR: ")
    assert "JSON object" in client.requests[2]["messages"][-1]["content"]


def test_client_exception_becomes_provider_error():
    with pytest.raises(ProviderError, match="ollama: boom"):
        run(FakeClient(RuntimeError("boom")))


def test_old_results_are_stubbed_past_60_percent():
    client = FakeClient(*[reply(calls=[("echo", {"i": i})], prompt=10) for i in range(5)],
                        reply(calls=[("echo", {"i": 5})], prompt=70),  # 70 of 100: over 60 %
                        reply(calls=[("finish_unit", {})]))
    run(client, num_ctx=100)
    tool_msgs = [m for m in client.requests[-1]["messages"] if m["role"] == "tool"]
    assert len(tool_msgs) == 6
    assert [m["content"] for m in tool_msgs[:2]] == ["[result removed to save space]"] * 2
    assert all("echo" in m["content"] for m in tool_msgs[2:])


def test_session_ends_on_the_budget_past_85_percent_after_the_tool_calls():
    seen = []
    client = FakeClient(reply(calls=[("echo", {"i": 0})], prompt=80),  # 80 of 100: trimmed, not over 85 %
                        reply(calls=[("echo", {"i": 1}), ("echo", {"i": 2})], prompt=86),
                        reply(calls=[("finish_unit", {})]))
    result, _ = run(client, tool_list=tools(seen), num_ctx=100)
    assert seen == [{"i": 0}, {"i": 1}, {"i": 2}]  # the over-limit reply's calls are still executed
    assert result.stop == "budget" and result.turns == 2 and len(client.requests) == 2


def test_no_trimming_under_the_threshold():
    client = FakeClient(*[reply(calls=[("echo", {"i": i})], prompt=10) for i in range(6)],
                        reply(calls=[("finish_unit", {})]))
    run(client, num_ctx=100)
    tool_msgs = [m for m in client.requests[-1]["messages"] if m["role"] == "tool"]
    assert all("removed" not in m["content"] for m in tool_msgs)


def test_every_request_sets_num_ctx_and_thinking():
    client = FakeClient(reply("a"), reply(calls=[("finish_unit", {})]))
    run(client, num_ctx=4096)
    for req in client.requests:
        assert req["model"] == "m" and req["think"] is True and not req.get("stream")
        assert req["options"] == {"num_ctx": 4096, "temperature": 0}
        assert req["tools"][0] == {"type": "function", "function": {
            "name": "echo", "description": "echo it",
            "parameters": {"type": "object", "properties": {}, "required": []}}}


def test_num_ctx_argument_wins_over_the_environment(monkeypatch):
    monkeypatch.setenv("PLANHARNESS_NUM_CTX", "2048")
    assert OllamaProvider("m", client=FakeClient(), num_ctx=4096).num_ctx == 4096
    assert OllamaProvider("m", client=FakeClient()).num_ctx == 2048
    monkeypatch.delenv("PLANHARNESS_NUM_CTX")
    assert OllamaProvider("m", client=FakeClient()).num_ctx == 32768


def test_tool_call_with_empty_name_is_an_error_result():
    client = FakeClient(reply(calls=[("", {})]), reply(calls=[("finish_unit", {})]))
    result, _ = run(client)
    assert result.stop == "finished"
    assert client.requests[1]["messages"][3]["content"].startswith("ERROR: unknown tool: ")
