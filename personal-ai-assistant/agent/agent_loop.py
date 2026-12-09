"""Bounded Gemini Function Calling loop with explicit local tool execution."""

import asyncio
import json
import logging
from typing import Any

from agent.schemas import (
    AgentConfirmation,
    AgentResult,
    PendingAgentTurn,
    ToolCall,
)
from agent.tool_executor import ToolExecutor, ToolInvocationError
from agent.tool_registry import ToolRegistry
from integrations.gemini_client import GeminiClient, GeminiClientError
from services.ai_service import EmptyAIResponseError


logger = logging.getLogger(__name__)


class AgentLoop:
    """Run Gemini interactions, execute approved tools, and bound model turns."""

    def __init__(
        self,
        client: GeminiClient,
        registry: ToolRegistry,
        executor: ToolExecutor,
        max_iterations: int,
    ) -> None:
        if isinstance(max_iterations, bool) or not 1 <= max_iterations <= 10:
            raise ValueError("Agent iteration limit must be between 1 and 10.")
        self.client = client
        self.registry = registry
        self.executor = executor
        self.max_iterations = max_iterations

    async def run(
        self,
        user_id: int,
        user_message: str,
        input_steps: list[dict[str, Any]],
        system_instruction: str,
        request_id: str,
    ) -> AgentResult:
        interaction = await asyncio.to_thread(
            self.client.start_agent_interaction,
            input_steps,
            self.registry.declarations(),
            system_instruction,
        )
        return await self._process_interaction(
            interaction=interaction,
            user_id=user_id,
            user_message=user_message,
            system_instruction=system_instruction,
            request_id=request_id,
            iterations=1,
            tool_summaries=(),
            processed_call_ids=(),
        )

    async def resume(
        self,
        user_id: int,
        confirmation: AgentConfirmation,
        approved: bool,
    ) -> AgentResult:
        turn = confirmation.turn
        if user_id != turn.user_id:
            raise ValueError("This confirmation does not belong to this user.")

        try:
            tool, arguments = self.executor.prepare(
                confirmation.call.name, confirmation.call.arguments
            )
        except ToolInvocationError as error:
            result = {"error": str(error)}
            is_error = True
        else:
            if approved:
                result = await self.executor.execute(
                    user_id,
                    tool,
                    arguments,
                    turn.request_id,
                )
                is_error = bool(result.get("error"))
            else:
                result = {"cancelled_by_user": True}
                is_error = False

        call = confirmation.call
        function_results = turn.function_results + (
            self._function_result(call, result, is_error),
        )
        summaries = turn.tool_summaries + (
            {"tool": call.name, "result": result},
        )
        processed_call_ids = turn.processed_call_ids + (call.call_id,)
        return await self._process_calls(
            turn=turn,
            start_index=turn.next_call_index,
            function_results=function_results,
            tool_summaries=summaries,
            processed_call_ids=processed_call_ids,
        )

    async def _process_interaction(
        self,
        interaction: Any,
        user_id: int,
        user_message: str,
        system_instruction: str,
        request_id: str,
        iterations: int,
        tool_summaries: tuple[dict[str, Any], ...],
        processed_call_ids: tuple[str, ...],
    ) -> AgentResult:
        calls = self._extract_calls(interaction)
        calls = tuple(call for call in calls if call.call_id not in processed_call_ids)
        interaction_id = getattr(interaction, "id", None)
        if calls and (not isinstance(interaction_id, str) or not interaction_id):
            raise RuntimeError("Gemini omitted the interaction ID for a tool call.")

        if not calls:
            return self._final_result(
                interaction,
                user_message,
                request_id,
            )

        turn = PendingAgentTurn(
            user_id=user_id,
            user_message=user_message,
            interaction_id=interaction_id,
            system_instruction=system_instruction,
            calls=calls,
            next_call_index=0,
            function_results=(),
            tool_summaries=tool_summaries,
            processed_call_ids=processed_call_ids,
            iterations=iterations,
            request_id=request_id,
        )
        return await self._process_calls(
            turn=turn,
            start_index=0,
            function_results=(),
            tool_summaries=tool_summaries,
            processed_call_ids=processed_call_ids,
        )

    async def _process_calls(
        self,
        turn: PendingAgentTurn,
        start_index: int,
        function_results: tuple[dict[str, Any], ...],
        tool_summaries: tuple[dict[str, Any], ...],
        processed_call_ids: tuple[str, ...],
    ) -> AgentResult:
        for index in range(start_index, len(turn.calls)):
            call = turn.calls[index]
            try:
                tool, arguments = self.executor.prepare(call.name, call.arguments)
            except ToolInvocationError as error:
                logger.warning(
                    "Agent request=%s rejected an unknown or invalid tool call.",
                    turn.request_id,
                )
                return AgentResult(
                    text=self._invalid_tool_message(
                        str(error), tool_summaries
                    ),
                    confirmation=None,
                    user_message=turn.user_message,
                    request_id=turn.request_id,
                )

            logger.info(
                "Agent request=%s selected tool=%s.",
                turn.request_id,
                tool.name,
            )
            if tool.requires_confirmation:
                pending_turn = PendingAgentTurn(
                    user_id=turn.user_id,
                    user_message=turn.user_message,
                    interaction_id=turn.interaction_id,
                    system_instruction=turn.system_instruction,
                    calls=turn.calls,
                    next_call_index=index + 1,
                    function_results=function_results,
                    tool_summaries=tool_summaries,
                    processed_call_ids=processed_call_ids,
                    iterations=turn.iterations,
                    request_id=turn.request_id,
                )
                return AgentResult(
                    text=None,
                    confirmation=AgentConfirmation(call, pending_turn),
                    user_message=turn.user_message,
                    request_id=turn.request_id,
                )

            result = await self.executor.execute(
                turn.user_id,
                tool,
                arguments,
                turn.request_id,
            )
            is_error = bool(result.get("error"))
            function_results += (self._function_result(call, result, is_error),)
            tool_summaries += ({"tool": call.name, "result": result},)
            processed_call_ids += (call.call_id,)

        if turn.iterations >= self.max_iterations:
            return AgentResult(
                text=self._iteration_limit_message(tool_summaries),
                confirmation=None,
                user_message=turn.user_message,
                request_id=turn.request_id,
            )

        try:
            interaction = await asyncio.to_thread(
                self.client.continue_agent_interaction,
                turn.interaction_id,
                list(function_results),
                self.registry.declarations(),
                turn.system_instruction,
            )
            return await self._process_interaction(
                interaction=interaction,
                user_id=turn.user_id,
                user_message=turn.user_message,
                system_instruction=turn.system_instruction,
                request_id=turn.request_id,
                iterations=turn.iterations + 1,
                tool_summaries=tool_summaries,
                processed_call_ids=processed_call_ids,
            )
        except GeminiClientError as error:
            logger.warning(
                "Agent request=%s could not continue after tools (%s).",
                turn.request_id,
                type(error).__name__,
            )
            return AgentResult(
                text=self._tool_result_message(
                    tool_summaries,
                    prefix=(
                        "ابزارها اجرا شدند، اما Gemini نتوانست پاسخ نهایی بسازد. "
                        "نتیجه واقعی عملیات: "
                    ),
                ),
                confirmation=None,
                user_message=turn.user_message,
                request_id=turn.request_id,
            )
        except (EmptyAIResponseError, RuntimeError) as error:
            logger.warning(
                "Agent request=%s stopped after tools (%s).",
                turn.request_id,
                type(error).__name__,
            )
            return AgentResult(
                text=self._tool_result_message(
                    tool_summaries,
                    prefix=(
                        "ابزارها اجرا شدند، اما پاسخ نهایی آماده نشد. "
                        "نتیجه واقعی عملیات: "
                    ),
                ),
                confirmation=None,
                user_message=turn.user_message,
                request_id=turn.request_id,
            )

    @staticmethod
    def _extract_calls(interaction: Any) -> tuple[ToolCall, ...]:
        calls: list[ToolCall] = []
        for step in getattr(interaction, "steps", None) or ():
            if AgentLoop._field(step, "type") != "function_call":
                continue
            call_id = AgentLoop._field(step, "id")
            name = AgentLoop._field(step, "name")
            if not isinstance(call_id, str) or not call_id:
                raise RuntimeError("Gemini returned a function call without an ID.")
            if not isinstance(name, str) or not name:
                raise RuntimeError("Gemini returned a function call without a name.")
            calls.append(
                ToolCall(
                    call_id=call_id,
                    name=name,
                    arguments=AgentLoop._field(step, "arguments"),
                )
            )
        return tuple(calls)

    @staticmethod
    def _field(value: Any, name: str) -> Any:
        if isinstance(value, dict):
            return value.get(name)
        return getattr(value, name, None)

    @staticmethod
    def _function_result(
        call: ToolCall, result: dict[str, Any], is_error: bool
    ) -> dict[str, Any]:
        return {
            "type": "function_result",
            "call_id": call.call_id,
            "name": call.name,
            "result": result,
            "is_error": is_error,
        }

    @staticmethod
    def _final_result(
        interaction: Any, user_message: str, request_id: str
    ) -> AgentResult:
        text = getattr(interaction, "output_text", None)
        if not isinstance(text, str) or not text.strip():
            raise EmptyAIResponseError("Gemini returned an empty agent response.")
        return AgentResult(
            text=text.strip(),
            confirmation=None,
            user_message=user_message,
            request_id=request_id,
        )

    @staticmethod
    def _iteration_limit_message(
        tool_summaries: tuple[dict[str, Any], ...]
    ) -> str:
        results = json.dumps(
            [item["result"] for item in tool_summaries], ensure_ascii=False
        )
        return (
            "برای جلوگیری از ادامه چرخه، به سقف مراحل Agent رسیدم. "
            f"نتیجه ابزارهای اجراشده: {results}"
        )

    @staticmethod
    def _invalid_tool_message(
        error: str, tool_summaries: tuple[dict[str, Any], ...]
    ) -> str:
        if not tool_summaries:
            return error
        return AgentLoop._tool_result_message(
            tool_summaries,
            prefix=(
                f"{error} بخشی از عملیات قبلی اجرا شد؛ نتیجه واقعی: "
            ),
        )

    @staticmethod
    def _tool_result_message(
        tool_summaries: tuple[dict[str, Any], ...], prefix: str
    ) -> str:
        results = json.dumps(
            [item["result"] for item in tool_summaries], ensure_ascii=False
        )
        return f"{prefix}{results}"
