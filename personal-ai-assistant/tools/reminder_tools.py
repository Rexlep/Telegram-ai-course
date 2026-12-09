"""Function-calling tools for personal reminders."""

import asyncio
from typing import Any

from agent.tool_registry import AgentTool
from database.reminder_repository import Reminder
from services.reminder_service import ReminderService


def _reminder_data(reminder: Reminder) -> dict[str, Any]:
    return {
        "reminder_id": reminder.id,
        "title": reminder.title,
        "scheduled_at": reminder.scheduled_at,
        "timezone": reminder.timezone,
        "recurrence": reminder.recurrence,
        "status": reminder.status,
    }


def create_reminder_tools(service: ReminderService) -> list[AgentTool]:
    async def create_reminder(
        user_id: int, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        reminder = await asyncio.to_thread(
            service.create_reminder,
            user_id,
            arguments["title"],
            arguments["scheduled_at"],
            arguments.get("timezone"),
            arguments.get("recurrence", "none"),
        )
        return {"created": True, "reminder": _reminder_data(reminder)}

    async def list_reminders(
        user_id: int, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        items = await asyncio.to_thread(
            service.list_reminders,
            user_id,
            arguments.get("status"),
            arguments.get("limit", 50),
        )
        return {
            "count": len(items),
            "reminders": [_reminder_data(item) for item in items],
        }

    async def get_reminder(
        user_id: int, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        reminder = await asyncio.to_thread(
            service.get_reminder, user_id, arguments["reminder_id"]
        )
        return (
            {"found": True, "reminder": _reminder_data(reminder)}
            if reminder
            else {"found": False}
        )

    async def cancel_reminder(
        user_id: int, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        reminder_id = arguments["reminder_id"]
        cancelled = await asyncio.to_thread(
            service.cancel_reminder, user_id, reminder_id
        )
        return {
            "cancelled": cancelled,
            "reminder_id": reminder_id,
            "error": None if cancelled else "not_found_or_not_pending",
        }

    async def update_reminder(
        user_id: int, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        reminder_id = arguments["reminder_id"]
        values = {
            key: arguments.get(key)
            for key in ("title", "scheduled_at", "timezone", "recurrence")
        }
        updated = await asyncio.to_thread(
            service.update_reminder,
            user_id,
            reminder_id,
            **values,
        )
        return (
            {"updated": True, "reminder": _reminder_data(updated)}
            if updated
            else {"updated": False, "error": "not_found_or_not_pending"}
        )

    return [
        AgentTool(
            name="create_reminder",
            description=(
                "Create a user reminder. Convert natural-language dates to an ISO local "
                "datetime in the user's timezone. Ask a follow-up if the time is ambiguous."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "minLength": 1, "maxLength": 500},
                    "scheduled_at": {
                        "type": "string",
                        "minLength": 16,
                        "maxLength": 40,
                        "description": "ISO datetime, for example 2026-12-10T08:00:00.",
                    },
                    "timezone": {
                        "type": "string",
                        "maxLength": 80,
                        "description": "IANA timezone; optional, defaults to user settings.",
                    },
                    "recurrence": {
                        "type": "string",
                        "enum": ["none", "daily", "weekly", "monthly"],
                    },
                },
                "required": ["title", "scheduled_at"],
            },
            handler=create_reminder,
        ),
        AgentTool(
            name="list_reminders",
            description="List the current user's reminders, optionally by status.",
            parameters={
                "type": "object",
                "properties": {
                    "status": {
                        "type": "string",
                        "enum": ["pending", "completed", "cancelled", "failed"],
                    },
                    "limit": {"type": "integer", "minimum": 1},
                },
                "required": [],
            },
            handler=list_reminders,
        ),
        AgentTool(
            name="get_reminder",
            description="Get one reminder owned by the current Telegram user.",
            parameters={
                "type": "object",
                "properties": {
                    "reminder_id": {"type": "integer", "minimum": 1}
                },
                "required": ["reminder_id"],
            },
            handler=get_reminder,
        ),
        AgentTool(
            name="cancel_reminder",
            description="Cancel a pending reminder after Telegram confirmation.",
            parameters={
                "type": "object",
                "properties": {
                    "reminder_id": {"type": "integer", "minimum": 1}
                },
                "required": ["reminder_id"],
            },
            handler=cancel_reminder,
            requires_confirmation=True,
        ),
        AgentTool(
            name="update_reminder",
            description="Change the title, time, timezone, or recurrence of a pending reminder.",
            parameters={
                "type": "object",
                "properties": {
                    "reminder_id": {"type": "integer", "minimum": 1},
                    "title": {"type": "string", "maxLength": 500},
                    "scheduled_at": {"type": "string", "maxLength": 40},
                    "timezone": {"type": "string", "maxLength": 80},
                    "recurrence": {
                        "type": "string",
                        "enum": ["none", "daily", "weekly", "monthly"],
                    },
                },
                "required": ["reminder_id"],
            },
            handler=update_reminder,
        ),
    ]
