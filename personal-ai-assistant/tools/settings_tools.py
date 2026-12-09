"""Function-calling tools for per-user assistant settings."""

import asyncio
from dataclasses import asdict
from typing import Any

from agent.tool_registry import AgentTool
from services.settings_service import SettingsService


def create_settings_tools(service: SettingsService) -> list[AgentTool]:
    async def get_user_settings(
        user_id: int, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        del arguments
        settings = await asyncio.to_thread(service.get_settings, user_id)
        return {"settings": asdict(settings)}

    async def update_user_settings(
        user_id: int, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        values = dict(arguments)
        values.pop("user_id", None)
        for key in (
            "daily_report_enabled",
            "weekly_report_enabled",
            "reminders_enabled",
        ):
            if key in values:
                values[key] = bool(values[key])
        settings = await asyncio.to_thread(
            service.update_settings, user_id, values
        )
        return {"updated": True, "settings": asdict(settings)}

    async def reset_user_settings(
        user_id: int, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        del arguments
        settings = await asyncio.to_thread(service.reset_settings, user_id)
        return {"reset": True, "settings": asdict(settings)}

    update_properties = {
        "assistant_name": {"type": "string", "maxLength": 60},
        "user_display_name": {"type": "string", "maxLength": 100},
        "language": {"type": "string", "enum": ["fa", "en"]},
        "timezone": {"type": "string", "maxLength": 80},
        "currency": {"type": "string", "pattern": r"[A-Za-z]{3}"},
        "daily_report_enabled": {"type": "boolean"},
        "daily_report_time": {"type": "string", "pattern": r"\d{2}:\d{2}"},
        "weekly_report_enabled": {"type": "boolean"},
        "weekly_report_day": {"type": "integer", "minimum": 0},
        "weekly_report_time": {"type": "string", "pattern": r"\d{2}:\d{2}"},
        "reminders_enabled": {"type": "boolean"},
        "response_style": {
            "type": "string",
            "enum": ["friendly", "concise", "detailed"],
        },
    }
    return [
        AgentTool(
            name="get_user_settings",
            description="Get the current user's personal assistant preferences.",
            parameters={"type": "object", "properties": {}, "required": []},
            handler=get_user_settings,
        ),
        AgentTool(
            name="update_user_settings",
            description=(
                "Update only preferences explicitly requested by the current user. "
                "Use IANA timezones and 24-hour HH:MM report times."
            ),
            parameters={
                "type": "object",
                "properties": update_properties,
                "required": [],
            },
            handler=update_user_settings,
        ),
        AgentTool(
            name="reset_user_settings",
            description="Reset the current user's settings to project defaults.",
            parameters={"type": "object", "properties": {}, "required": []},
            handler=reset_user_settings,
        ),
    ]
