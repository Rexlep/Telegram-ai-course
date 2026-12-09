"""Validate model-provided arguments and dispatch only registered tools."""

import logging
import re
import sqlite3
import time
from typing import Any

from agent.tool_registry import AgentTool, ToolRegistry


logger = logging.getLogger(__name__)
_SAFE_TOOL_NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


class ToolInvocationError(Exception):
    """A tool call is unknown or has invalid arguments."""


class ToolExecutor:
    """Execute registered tools with server-supplied user identity."""

    def __init__(self, registry: ToolRegistry) -> None:
        self.registry = registry

    def prepare(
        self, name: str, arguments: Any
    ) -> tuple[AgentTool, dict[str, Any]]:
        if not isinstance(name, str) or not _SAFE_TOOL_NAME.fullmatch(name):
            raise ToolInvocationError("درخواست ابزار معتبر نیست.")
        tool = self.registry.get(name)
        if tool is None:
            raise ToolInvocationError("این ابزار در دسترس نیست.")
        if not isinstance(arguments, dict):
            raise ToolInvocationError("پارامترهای ابزار باید یک شیء معتبر باشند.")
        return tool, self._validate_arguments(tool, arguments)

    @staticmethod
    def _validate_arguments(
        tool: AgentTool, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        schema = tool.parameters
        properties = schema.get("properties", {})
        required = schema.get("required", [])
        if not isinstance(properties, dict) or not isinstance(required, list):
            raise ToolInvocationError("تعریف پارامترهای ابزار معتبر نیست.")

        unknown = set(arguments) - set(properties)
        if unknown:
            raise ToolInvocationError("پارامتر ناشناخته برای این ابزار ارسال شد.")
        missing = [key for key in required if key not in arguments]
        if missing:
            raise ToolInvocationError("پارامترهای الزامی ابزار کامل نیستند.")

        validated: dict[str, Any] = {}
        for name, value in arguments.items():
            spec = properties[name]
            expected_type = spec.get("type")
            if expected_type == "string":
                if not isinstance(value, str):
                    raise ToolInvocationError("نوع یکی از پارامترهای ابزار معتبر نیست.")
                minimum = spec.get("minLength", 0)
                maximum = spec.get("maxLength")
                if len(value) < minimum or (
                    maximum is not None and len(value) > maximum
                ):
                    raise ToolInvocationError("طول یکی از پارامترهای ابزار معتبر نیست.")
                pattern = spec.get("pattern")
                if pattern is not None and re.fullmatch(pattern, value) is None:
                    raise ToolInvocationError("قالب یکی از پارامترهای ابزار معتبر نیست.")
                choices = spec.get("enum")
                if choices is not None and value not in choices:
                    raise ToolInvocationError("مقدار یکی از پارامترهای ابزار معتبر نیست.")
            elif expected_type == "boolean":
                if not isinstance(value, bool):
                    raise ToolInvocationError("مقدار بولی ابزار معتبر نیست.")
            elif expected_type == "integer":
                if isinstance(value, bool) or not isinstance(value, int):
                    raise ToolInvocationError("شناسه ابزار باید عدد صحیح باشد.")
                if value < spec.get("minimum", 0):
                    raise ToolInvocationError("شناسه ابزار معتبر نیست.")
            else:
                raise ToolInvocationError("نوع پارامتر ابزار پشتیبانی نمی‌شود.")
            validated[name] = value
        return validated

    async def execute(
        self,
        user_id: int,
        tool: AgentTool,
        arguments: dict[str, Any],
        request_id: str,
    ) -> dict[str, Any]:
        start = time.perf_counter()
        success = False
        try:
            if self.registry.get(tool.name) is not tool:
                raise ToolInvocationError("این ابزار در دسترس نیست.")
            validated_arguments = self._validate_arguments(tool, arguments)
            if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
                raise ToolInvocationError("شناسه کاربر معتبر نیست.")
            result = await tool.handler(user_id, validated_arguments)
            if not isinstance(result, dict):
                raise TypeError("Tool handlers must return a dictionary.")
            success = not bool(result.get("error"))
            return result
        except ToolInvocationError as error:
            return {"error": str(error)}
        except ValueError as error:
            return {"error": str(error)}
        except sqlite3.Error as error:
            logger.warning(
                "Agent request=%s tool=%s failed (%s).",
                request_id,
                tool.name,
                type(error).__name__,
            )
            return {"error": "عملیات پایگاه داده انجام نشد."}
        except Exception as error:
            logger.error(
                "Agent request=%s tool=%s failed (%s).",
                request_id,
                tool.name,
                type(error).__name__,
            )
            return {"error": "اجرای ابزار با خطای داخلی روبه‌رو شد."}
        finally:
            duration_ms = int((time.perf_counter() - start) * 1000)
            logger.info(
                "Agent request=%s tool=%s success=%s duration_ms=%d.",
                request_id,
                tool.name,
                success,
                duration_ms,
            )
