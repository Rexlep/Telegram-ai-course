"""SQLite persistence for the assistant."""

from database.connection import DEFAULT_DATABASE_PATH, get_connection, initialize_database
from database.conversation_repository import ConversationMessage, ConversationRepository
from database.memory_repository import (
    Memory,
    MemoryRepository,
    MemorySaveResult,
    MemorySaveStatus,
)
from database.task_repository import Task, TaskRepository

__all__ = [
    "ConversationMessage",
    "ConversationRepository",
    "DEFAULT_DATABASE_PATH",
    "Memory",
    "MemoryRepository",
    "MemorySaveResult",
    "MemorySaveStatus",
    "Task",
    "TaskRepository",
    "get_connection",
    "initialize_database",
]
