"""Agent tools for personal tasks, implemented through TaskService."""

import asyncio
from typing import Any

from agent.tool_registry import AgentTool
from database.task_repository import Task
from services.task_service import TaskService


_TASK_STATUSES = ["all", "pending", "completed"]
_TASK_ID_SCHEMA = {
    "type": "integer",
    "minimum": 1,
    "description": "The task ID shown in the user's task list.",
}


def _task_data(task: Task) -> dict[str, Any]:
    return {
        "task_id": task.id,
        "title": task.title,
        "description": task.description,
        "status": task.status,
        "created_at": task.created_at,
        "due_date": task.due_date,
    }


def create_task_tools(task_service: TaskService) -> list[AgentTool]:
    async def create_task(user_id: int, arguments: dict[str, Any]) -> dict[str, Any]:
        task = await asyncio.to_thread(
            task_service.create_task,
            user_id,
            arguments["title"],
            arguments.get("description", ""),
            arguments.get("due_date"),
        )
        return {"created": True, "task": _task_data(task)}

    async def list_tasks(user_id: int, arguments: dict[str, Any]) -> dict[str, Any]:
        status = arguments["status"]
        service_status = None if status == "all" else status
        total = await asyncio.to_thread(
            task_service.count_tasks, user_id, service_status
        )
        tasks = await asyncio.to_thread(
            task_service.list_tasks,
            user_id,
            service_status,
            20,
            0,
        )
        return {
            "status": status,
            "total": total,
            "truncated": total > len(tasks),
            "tasks": [_task_data(task) for task in tasks],
        }

    async def complete_task(
        user_id: int, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        task_id = arguments["task_id"]
        completed = await asyncio.to_thread(
            task_service.complete_task, user_id, task_id
        )
        return {
            "completed": completed,
            "task_id": task_id,
            "error": None if completed else "not_found_or_already_completed",
        }

    async def delete_task(
        user_id: int, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        task_id = arguments["task_id"]
        deleted = await asyncio.to_thread(task_service.delete_task, user_id, task_id)
        return {
            "deleted": deleted,
            "task_id": task_id,
            "error": None if deleted else "not_found_or_not_owned",
        }

    async def get_task_details(
        user_id: int, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        task = await asyncio.to_thread(
            task_service.get_task, user_id, arguments["task_id"]
        )
        if task is None:
            return {"found": False}
        return {"found": True, "task": _task_data(task)}

    return [
        AgentTool(
            name="create_task",
            description="Create a task for the current Telegram user.",
            parameters={
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 200,
                        "description": "Short task title.",
                    },
                    "description": {
                        "type": "string",
                        "maxLength": 2000,
                        "description": "Optional task description.",
                    },
                    "due_date": {
                        "type": "string",
                        "pattern": r"\d{4}-\d{2}-\d{2}",
                        "description": "Optional due date in YYYY-MM-DD format.",
                    },
                },
                "required": ["title"],
            },
            handler=create_task,
        ),
        AgentTool(
            name="list_tasks",
            description="List the current user's tasks by status.",
            parameters={
                "type": "object",
                "properties": {
                    "status": {
                        "type": "string",
                        "enum": _TASK_STATUSES,
                        "description": "Use all, pending, or completed.",
                    }
                },
                "required": ["status"],
            },
            handler=list_tasks,
        ),
        AgentTool(
            name="complete_task",
            description="Mark one of the current user's pending tasks completed.",
            parameters={
                "type": "object",
                "properties": {"task_id": _TASK_ID_SCHEMA},
                "required": ["task_id"],
            },
            handler=complete_task,
        ),
        AgentTool(
            name="delete_task",
            description="Delete one of the current user's tasks after Telegram confirmation.",
            parameters={
                "type": "object",
                "properties": {"task_id": _TASK_ID_SCHEMA},
                "required": ["task_id"],
            },
            handler=delete_task,
            requires_confirmation=True,
        ),
        AgentTool(
            name="get_task_details",
            description="Get full details for one of the current user's tasks.",
            parameters={
                "type": "object",
                "properties": {"task_id": _TASK_ID_SCHEMA},
                "required": ["task_id"],
            },
            handler=get_task_details,
        ),
    ]
