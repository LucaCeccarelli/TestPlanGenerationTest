import asyncio
import tempfile
from typing import Callable

from claude_agent_sdk import (AssistantMessage, ClaudeAgentOptions, ClaudeSDKClient, ResultMessage,
                              TextBlock, create_sdk_mcp_server, tool)

from planharness.providers import Event, ProviderError, SessionResult, Tool, ToolResult


SESSION_TIMEOUT = 3600  # seconds, a whole session before an accepted finish_unit
FINISH_GRACE = 30       # seconds to wait for the result message after an accepted finish_unit


class ClaudeCodeProvider:
    """One session through the Claude Agent SDK, which drives the installed Claude Code (stored login)."""

    def __init__(self, model: str):
        self.model = model

    def run_session(self, system: str, packet: str, tools: list[Tool], max_turns: int,
                    on_event: Callable[[Event], None]) -> SessionResult:
        try:
            return asyncio.run(self._session(system, packet, tools, max_turns, on_event))
        except ProviderError:
            raise
        except Exception as e:
            raise ProviderError(f"claude-code: {e}") from e

    async def _session(self, system, packet, tools, max_turns, on_event) -> SessionResult:
        ended, limit = False, None

        def sdk_tool(t: Tool):
            @tool(t.name, t.description, t.schema)
            async def call(args: dict) -> dict:
                nonlocal ended
                on_event(Event("tool_call", t.name, args))
                try:  # handlers run synchronously on the event loop and must stay short
                    result = t.handler(args)
                except Exception as e:  # by contract handlers never raise; keep the events paired
                    result = ToolResult(f"internal error: {type(e).__name__}", is_error=True)
                on_event(Event("tool_result", t.name, result.text))
                if result.ends_session:
                    ended = True
                    if limit:  # from now on the session may only take FINISH_GRACE more
                        limit.reschedule(asyncio.get_running_loop().time() + FINISH_GRACE)
                return {"content": [{"type": "text", "text": result.text}], "is_error": result.is_error}
            return call

        server = create_sdk_mcp_server("harness", tools=[sdk_tool(t) for t in tools])
        final = None
        try:
            with tempfile.TemporaryDirectory() as cwd:
                options = ClaudeAgentOptions(
                    system_prompt=system, tools=[], setting_sources=[], model=self.model, max_turns=max_turns,
                    mcp_servers={"harness": server}, allowed_tools=[f"mcp__harness__{t.name}" for t in tools],
                    permission_mode="dontAsk",  # only the pre-approved harness tools run; nothing else prompts
                    cwd=cwd)
                async with asyncio.timeout(SESSION_TIMEOUT) as limit_:
                    limit = limit_
                    async with ClaudeSDKClient(options) as client:
                        await client.query(packet)
                        interrupted = False
                        async for message in client.receive_response():
                            if isinstance(message, ResultMessage):
                                final = message
                            elif isinstance(message, AssistantMessage) and not ended:
                                text = "".join(b.text for b in message.content if isinstance(b, TextBlock))
                                if text:
                                    on_event(Event("reply", None, text))
                            if ended and final is None and not interrupted:
                                interrupted = True
                                await client.interrupt()  # the model must not go on after an accepted finish_unit
        except TimeoutError:
            if not ended:
                raise ProviderError("claude-code: session timed out") from None
        except Exception:
            if not ended:  # after an accepted finish_unit the unit is in the store: the session is finished
                raise
        if final is None:
            if not ended:
                raise ProviderError("claude-code: the session ended without a result")
            return SessionResult("finished", 0, 0, 0, 0.0, None)
        usage = final.usage or {}
        counts = dict(
            turns=final.num_turns or 0,
            input_tokens=sum(usage.get(k) or 0 for k in
                             ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")),
            output_tokens=usage.get("output_tokens") or 0,
            model_seconds=(final.duration_api_ms or 0) / 1000)
        if ended:
            return SessionResult("finished", **counts, error=None)
        if final.subtype == "error_max_turns":
            return SessionResult("budget", **counts, error=None)
        if final.is_error:
            raise ProviderError(f"claude-code: {final.result or '; '.join(final.errors or []) or final.subtype}")
        return SessionResult("budget", **counts, error=None)  # answered in text and stopped: the runner decides
