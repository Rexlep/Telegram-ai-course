"""Metadata-only Agent tools for the user's local files."""

import asyncio
from typing import Any

from agent.tool_registry import AgentTool
from database.file_repository import StoredFile
from services.file_service import ALLOWED_EXTENSIONS, FileService


def _file_data(stored: StoredFile) -> dict[str, Any]:
    return {
        "file_id": stored.id,
        "filename": stored.original_filename,
        "type": stored.file_type,
        "size_bytes": stored.file_size,
        "category": stored.category,
        "created_at": stored.created_at,
        "download_command": f"/getfile {stored.id}",
    }


def create_file_tools(service: FileService) -> list[AgentTool]:
    async def list_files(user_id: int, arguments: dict) -> dict:
        files = await asyncio.to_thread(
            service.list_files,
            user_id,
            arguments.get("file_type"),
            arguments.get("query"),
            arguments.get("limit", 30),
        )
        return {"count": len(files), "files": [_file_data(item) for item in files]}

    async def search_files(user_id: int, arguments: dict) -> dict:
        files = await asyncio.to_thread(
            service.list_files,
            user_id,
            arguments.get("file_type"),
            arguments["query"],
            arguments.get("limit", 30),
        )
        return {"count": len(files), "files": [_file_data(item) for item in files]}

    async def get_file(user_id: int, arguments: dict) -> dict:
        stored = await asyncio.to_thread(
            service.get_file, user_id, arguments["file_id"]
        )
        return (
            {"found": True, "file": _file_data(stored)}
            if stored
            else {"found": False}
        )

    async def delete_file(user_id: int, arguments: dict) -> dict:
        file_id = arguments["file_id"]
        deleted = await asyncio.to_thread(service.delete_file, user_id, file_id)
        return {
            "deleted": deleted,
            "file_id": file_id,
            "error": None if deleted else "not_found_or_not_owned",
        }

    file_type_schema = {
        "type": "string",
        "enum": sorted(extension.lstrip(".") for extension in ALLOWED_EXTENSIONS),
    }
    return [
        AgentTool(
            name="list_files",
            description="List the current user's uploaded files and download commands.",
            parameters={
                "type": "object",
                "properties": {
                    "file_type": file_type_schema,
                    "query": {"type": "string", "maxLength": 255},
                    "limit": {"type": "integer", "minimum": 1},
                },
                "required": [],
            },
            handler=list_files,
        ),
        AgentTool(
            name="search_files",
            description="Search the current user's files by original filename and optional type.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "minLength": 1, "maxLength": 255},
                    "file_type": file_type_schema,
                    "limit": {"type": "integer", "minimum": 1},
                },
                "required": ["query"],
            },
            handler=search_files,
        ),
        AgentTool(
            name="get_file",
            description="Get metadata and a Telegram download command for an owned file.",
            parameters={
                "type": "object",
                "properties": {"file_id": {"type": "integer", "minimum": 1}},
                "required": ["file_id"],
            },
            handler=get_file,
        ),
        AgentTool(
            name="delete_file",
            description="Delete a local file owned by the user after confirmation.",
            parameters={
                "type": "object",
                "properties": {"file_id": {"type": "integer", "minimum": 1}},
                "required": ["file_id"],
            },
            handler=delete_file,
            requires_confirmation=True,
        ),
    ]
