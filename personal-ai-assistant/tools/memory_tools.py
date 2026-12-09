"""Agent tools for the current user's long-term memories."""

from typing import Any

from agent.tool_registry import AgentTool
from services.memory_extractor import MEMORY_CATEGORIES
from services.memory_service import MemoryService
from database.memory_repository import Memory, MemorySaveStatus


def _memory_data(memory: Memory) -> dict[str, Any]:
    return {
        "memory_id": memory.id,
        "category": memory.category,
        "key": memory.key,
        "value": memory.value,
        "updated_at": memory.updated_at,
    }


def create_memory_tools(memory_service: MemoryService) -> list[AgentTool]:
    async def save_memory(
        user_id: int, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        result = await memory_service.save_memory(
            user_id,
            arguments["category"],
            arguments["key"],
            arguments["value"],
        )
        if result.status == MemorySaveStatus.CREATED:
            return {"saved": True, "memory": _memory_data(result.memory)}
        if result.status == MemorySaveStatus.DUPLICATE:
            return {"saved": False, "duplicate": True, "memory": _memory_data(result.memory)}
        return {
            "saved": False,
            "conflict": True,
            "current": _memory_data(result.memory),
            "requested_value": arguments["value"],
        }

    async def search_memory(
        user_id: int, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        memories = await memory_service.search_memories(
            user_id, arguments["query"]
        )
        return {
            "count": len(memories),
            "memories": [_memory_data(memory) for memory in memories],
        }

    async def update_memory(
        user_id: int, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        memory = await memory_service.update_memory(
            user_id, arguments["memory_id"], arguments["new_value"]
        )
        if memory is None:
            return {"updated": False, "error": "not_found_or_not_owned"}
        return {"updated": True, "memory": _memory_data(memory)}

    async def delete_memory(
        user_id: int, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        memory_id = arguments["memory_id"]
        deleted = await memory_service.delete_memory(user_id, memory_id)
        return {
            "deleted": deleted,
            "memory_id": memory_id,
            "error": None if deleted else "not_found_or_not_owned",
        }

    async def list_memories(
        user_id: int, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        memories = await memory_service.list_memories(
            user_id, limit=30, category=arguments.get("category")
        )
        return {
            "count": len(memories),
            "memories": [_memory_data(memory) for memory in memories],
        }

    return [
        AgentTool(
            name="save_memory",
            description="Save a fact or preference that the user explicitly asked the assistant to remember.",
            parameters={
                "type": "object",
                "properties": {
                    "category": {
                        "type": "string",
                        "enum": sorted(MEMORY_CATEGORIES),
                    },
                    "key": {
                        "type": "string",
                        "pattern": r"[a-z][a-z0-9_]{1,63}",
                        "description": "Short lowercase English snake_case key.",
                    },
                    "value": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 500,
                    },
                },
                "required": ["category", "key", "value"],
            },
            handler=save_memory,
        ),
        AgentTool(
            name="search_memory",
            description="Search the current user's stored memories for a query.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 1000,
                    }
                },
                "required": ["query"],
            },
            handler=search_memory,
        ),
        AgentTool(
            name="update_memory",
            description="Update the value of one of the current user's stored memories.",
            parameters={
                "type": "object",
                "properties": {
                    "memory_id": {"type": "integer", "minimum": 1},
                    "new_value": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 500,
                    },
                },
                "required": ["memory_id", "new_value"],
            },
            handler=update_memory,
        ),
        AgentTool(
            name="delete_memory",
            description="Delete one of the current user's memories after Telegram confirmation.",
            parameters={
                "type": "object",
                "properties": {
                    "memory_id": {"type": "integer", "minimum": 1}
                },
                "required": ["memory_id"],
            },
            handler=delete_memory,
            requires_confirmation=True,
        ),
        AgentTool(
            name="list_memories",
            description="List the current user's stored memories, optionally by category.",
            parameters={
                "type": "object",
                "properties": {
                    "category": {
                        "type": "string",
                        "enum": sorted(MEMORY_CATEGORIES),
                    }
                },
                "required": [],
            },
            handler=list_memories,
        ),
    ]
