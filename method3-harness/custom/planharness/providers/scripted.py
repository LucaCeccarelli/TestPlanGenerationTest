from typing import Callable, Iterable

from planharness.providers import Event, SessionResult, Tool, ToolResult


class ScriptedProvider:
    """Replays a list of (tool name, arguments) calls, one turn each; for the tests."""

    def __init__(self, script: Callable[[str, str, list[Tool]], Iterable[tuple[str, dict]]]):
        self.script = script

    def run_session(self, system: str, packet: str, tools: list[Tool], max_turns: int,
                    on_event: Callable[[Event], None]) -> SessionResult:
        by_name = {t.name: t for t in tools}
        turns, stop = 0, "budget"
        for name, arguments in self.script(system, packet, tools):
            if turns >= max_turns:
                break
            turns += 1
            on_event(Event("tool_call", name, arguments))
            tool = by_name.get(name)
            result = tool.handler(arguments) if tool else ToolResult(f"unknown tool: {name}", is_error=True)
            on_event(Event("tool_result", name, result.text))
            if result.ends_session:
                stop = "finished"
                break
        return SessionResult(stop, turns, 0, 0, 0.0, None)
