import json
import os
from typing import Callable

from planharness.providers import Event, ProviderError, SessionResult, Tool, ToolResult

NUDGE = "Call a tool, or finish_unit when the unit is complete."
STUB = "[result removed to save space]"
TRIM = 0.6  # share of num_ctx past which old tool results are stubbed
OVERFLOW = 0.85  # share of num_ctx past which the session ends on the budget, after the reply's tool calls


class OllamaProvider:
    """The harness's own agent loop over Ollama's native chat API with tools."""

    def __init__(self, model: str, host: str | None = None, num_ctx: int | None = None,
                 timeout: float = 3600, client=None):
        self.model = model
        self.host = host or os.environ.get("OLLAMA_HOST")
        self.num_ctx = num_ctx or int(os.environ.get("PLANHARNESS_NUM_CTX", 32768))
        self.timeout = timeout
        self._client = client

    @property
    def client(self):
        if self._client is None:
            import ollama
            self._client = ollama.Client(host=self.host, timeout=self.timeout)
        return self._client

    def run_session(self, system: str, packet: str, tools: list[Tool], max_turns: int,
                    on_event: Callable[[Event], None]) -> SessionResult:
        by_name = {t.name: t for t in tools}
        specs = [{"type": "function",
                  "function": {"name": t.name, "description": t.description, "parameters": t.schema}}
                 for t in tools]
        messages = [{"role": "system", "content": system}, {"role": "user", "content": packet}]
        turns = tokens_in = tokens_out = 0
        nanos = 0
        stop = "budget"
        while turns < max_turns:
            try:
                response = self.client.chat(
                    model=self.model, messages=messages, tools=specs, think=True,
                    options={"num_ctx": self.num_ctx, "temperature": 0})
            except Exception as error:
                raise ProviderError(f"ollama: {error}") from error
            turns += 1
            prompt_tokens = response.prompt_eval_count or 0
            tokens_in += prompt_tokens
            tokens_out += response.eval_count or 0
            nanos += response.total_duration or 0
            message = response.message
            content = message.content or ""
            on_event(Event("reply", None, content))
            calls = message.tool_calls or []
            # Thinking is not sent back.
            assistant = {"role": "assistant", "content": content}
            if calls:
                assistant["tool_calls"] = [
                    {"function": {"name": c.function.name, "arguments": c.function.arguments}} for c in calls]
            messages.append(assistant)
            if not calls:
                messages.append({"role": "user", "content": NUDGE})
            for call in calls:
                name, arguments = call.function.name, call.function.arguments
                on_event(Event("tool_call", name, arguments))
                result = self._run_tool(by_name, name, arguments)
                on_event(Event("tool_result", name, result.text))
                messages.append({"role": "tool", "tool_name": name,
                                 "content": ("ERROR: " if result.is_error else "") + result.text})
                if result.ends_session:
                    stop = "finished"
                    break
            if stop == "finished":
                break
            if prompt_tokens > OVERFLOW * self.num_ctx:  # the next prompt may not fit: a fresh session continues
                break
            if prompt_tokens > TRIM * self.num_ctx:
                for m in [m for m in messages if m["role"] == "tool"][:-4]:
                    m["content"] = STUB
        return SessionResult(stop, turns, tokens_in, tokens_out, nanos / 1e9, None)

    @staticmethod
    def _run_tool(by_name: dict[str, Tool], name: str, arguments) -> ToolResult:
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except ValueError:
                arguments = None
        if not isinstance(arguments, dict):
            return ToolResult("the arguments were not a JSON object: send them as a JSON object", is_error=True)
        tool = by_name.get(name)
        if tool is None:
            return ToolResult(f"unknown tool: {name}. Available: {', '.join(by_name)}", is_error=True)
        return tool.handler(arguments)
