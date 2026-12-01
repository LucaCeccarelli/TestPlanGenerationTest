from dataclasses import dataclass
from typing import Callable, Literal, Protocol


@dataclass
class Event:
    kind: Literal["reply", "tool_call", "tool_result"]
    name: str | None
    data: dict | str


@dataclass
class ToolResult:
    text: str
    is_error: bool = False
    ends_session: bool = False              # set by an accepted finish_unit


@dataclass
class Tool:
    name: str
    description: str
    schema: dict                            # JSON Schema, every field required
    handler: Callable[[dict], ToolResult]   # the harness's validation; runs in the harness


@dataclass
class SessionResult:
    stop: Literal["finished", "budget", "error"]
    turns: int
    input_tokens: int
    output_tokens: int
    model_seconds: float
    error: str | None


class Provider(Protocol):
    def run_session(self, system: str, packet: str, tools: list[Tool], max_turns: int,
                    on_event: Callable[[Event], None]) -> SessionResult: ...


class ProviderError(Exception):
    """A failure of the provider itself (outage, login, transport), not of the model's work."""


def get_provider(name: str, model: str) -> Provider:
    # Imported here: the real providers pull in heavy dependencies.
    if name == "ollama":
        from planharness.providers.ollama import OllamaProvider
        return OllamaProvider(model)
    if name == "claude-code":
        from planharness.providers.claude_code import ClaudeCodeProvider
        return ClaudeCodeProvider(model)
    raise ValueError(f"unknown provider: {name}")
