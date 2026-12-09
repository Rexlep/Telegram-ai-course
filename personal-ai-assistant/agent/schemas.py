"""Typed values shared by the agent loop and Telegram confirmation flow."""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ToolCall:
    call_id: str
    name: str
    arguments: Any


@dataclass(frozen=True)
class PendingAgentTurn:
    user_id: int
    user_message: str
    interaction_id: str
    system_instruction: str
    calls: tuple[ToolCall, ...]
    next_call_index: int
    function_results: tuple[dict[str, Any], ...]
    tool_summaries: tuple[dict[str, Any], ...]
    processed_call_ids: tuple[str, ...]
    iterations: int
    request_id: str


@dataclass(frozen=True)
class AgentConfirmation:
    call: ToolCall
    turn: PendingAgentTurn


@dataclass(frozen=True)
class AgentResult:
    text: str | None
    confirmation: AgentConfirmation | None
    user_message: str
    request_id: str
