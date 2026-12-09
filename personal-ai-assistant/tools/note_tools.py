"""Function-calling tools for personal notes."""

import asyncio
from typing import Any

from agent.tool_registry import AgentTool
from database.note_repository import Note
from services.note_service import NoteService


def _note_data(note: Note, include_content: bool = True) -> dict[str, Any]:
    result: dict[str, Any] = {
        "note_id": note.id,
        "title": note.title,
        "category": note.category,
        "created_at": note.created_at,
        "updated_at": note.updated_at,
    }
    if include_content:
        result["content"] = note.content
    else:
        result["excerpt"] = note.content[:300]
    return result


def create_note_tools(service: NoteService) -> list[AgentTool]:
    async def create_note(user_id: int, arguments: dict[str, Any]) -> dict[str, Any]:
        note = await asyncio.to_thread(
            service.create_note,
            user_id,
            arguments["title"],
            arguments["content"],
            arguments.get("category", "general"),
        )
        return {"created": True, "note": _note_data(note)}

    async def list_notes(user_id: int, arguments: dict[str, Any]) -> dict[str, Any]:
        notes = await asyncio.to_thread(
            service.list_notes,
            user_id,
            arguments.get("category"),
            arguments.get("limit", 20),
        )
        return {
            "count": len(notes),
            "notes": [_note_data(note, False) for note in notes],
        }

    async def search_notes(user_id: int, arguments: dict[str, Any]) -> dict[str, Any]:
        notes = await asyncio.to_thread(
            service.search_notes,
            user_id,
            arguments["query"],
            arguments.get("limit", 20),
        )
        return {
            "count": len(notes),
            "notes": [_note_data(note) for note in notes],
        }

    async def get_note(user_id: int, arguments: dict[str, Any]) -> dict[str, Any]:
        note = await asyncio.to_thread(
            service.get_note, user_id, arguments["note_id"]
        )
        return {"found": bool(note), "note": _note_data(note) if note else None}

    async def update_note(user_id: int, arguments: dict[str, Any]) -> dict[str, Any]:
        note_id = arguments["note_id"]
        updated = await asyncio.to_thread(
            service.update_note,
            user_id,
            note_id,
            title=arguments.get("title"),
            content=arguments.get("content"),
            category=arguments.get("category"),
        )
        return (
            {"updated": True, "note": _note_data(updated)}
            if updated
            else {"updated": False, "error": "not_found_or_not_owned"}
        )

    async def delete_note(user_id: int, arguments: dict[str, Any]) -> dict[str, Any]:
        note_id = arguments["note_id"]
        deleted = await asyncio.to_thread(
            service.delete_note, user_id, note_id
        )
        return {
            "deleted": deleted,
            "note_id": note_id,
            "error": None if deleted else "not_found_or_not_owned",
        }

    return [
        AgentTool(
            name="create_note",
            description="Create a private note for the current Telegram user.",
            parameters={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "minLength": 1, "maxLength": 200},
                    "content": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 20000,
                    },
                    "category": {"type": "string", "maxLength": 80},
                },
                "required": ["title", "content"],
            },
            handler=create_note,
        ),
        AgentTool(
            name="list_notes",
            description="List recent private notes, optionally filtered by category.",
            parameters={
                "type": "object",
                "properties": {
                    "category": {"type": "string", "maxLength": 80},
                    "limit": {"type": "integer", "minimum": 1},
                },
                "required": [],
            },
            handler=list_notes,
        ),
        AgentTool(
            name="search_notes",
            description="Search the current user's note titles, categories, and contents.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "minLength": 1, "maxLength": 500},
                    "limit": {"type": "integer", "minimum": 1},
                },
                "required": ["query"],
            },
            handler=search_notes,
        ),
        AgentTool(
            name="get_note",
            description="Retrieve one complete note owned by the current user.",
            parameters={
                "type": "object",
                "properties": {"note_id": {"type": "integer", "minimum": 1}},
                "required": ["note_id"],
            },
            handler=get_note,
        ),
        AgentTool(
            name="update_note",
            description="Update one or more fields of the user's note.",
            parameters={
                "type": "object",
                "properties": {
                    "note_id": {"type": "integer", "minimum": 1},
                    "title": {"type": "string", "maxLength": 200},
                    "content": {"type": "string", "maxLength": 20000},
                    "category": {"type": "string", "maxLength": 80},
                },
                "required": ["note_id"],
            },
            handler=update_note,
        ),
        AgentTool(
            name="delete_note",
            description="Delete a note after explicit Telegram confirmation.",
            parameters={
                "type": "object",
                "properties": {"note_id": {"type": "integer", "minimum": 1}},
                "required": ["note_id"],
            },
            handler=delete_note,
            requires_confirmation=True,
        ),
    ]
