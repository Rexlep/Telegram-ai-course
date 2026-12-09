"""Parameterized persistence for user-owned long-term memories."""

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
import sqlite3

from database.connection import DEFAULT_DATABASE_PATH, get_connection


@dataclass(frozen=True)
class Memory:
    """A validated, persistent fact or preference belonging to one user."""

    id: int
    user_id: int
    category: str
    key: str
    value: str
    source: str
    confidence: float
    created_at: str
    updated_at: str


class MemorySaveStatus(str, Enum):
    CREATED = "created"
    DUPLICATE = "duplicate"
    CONFLICT = "conflict"


@dataclass(frozen=True)
class MemorySaveResult:
    status: MemorySaveStatus
    memory: Memory


class MemoryRepository:
    """Store, search, update, and delete memories with user-scoped SQL."""

    def __init__(self, database_path: str | Path = DEFAULT_DATABASE_PATH) -> None:
        self.database_path = database_path

    @staticmethod
    def _to_memory(row: sqlite3.Row | None) -> Memory | None:
        if row is None:
            return None
        return Memory(
            id=row["id"],
            user_id=row["user_id"],
            category=row["category"],
            key=row["key"],
            value=row["value"],
            source=row["source"],
            confidence=row["confidence"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def save_memory(
        self,
        user_id: int,
        category: str,
        key: str,
        value: str,
        source: str,
        confidence: float,
    ) -> MemorySaveResult:
        """Insert a new memory, skip identical values, or report a conflict."""
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with get_connection(self.database_path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """
                SELECT * FROM memories
                WHERE user_id = ? AND category = ? AND "key" = ?
                """,
                (user_id, category, key),
            ).fetchone()
            existing = self._to_memory(row)
            if existing is not None:
                connection.rollback()
                status = (
                    MemorySaveStatus.DUPLICATE
                    if existing.value.casefold() == value.casefold()
                    else MemorySaveStatus.CONFLICT
                )
                return MemorySaveResult(status, existing)

            cursor = connection.execute(
                """
                INSERT INTO memories (
                    user_id, category, "key", value, source, confidence,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (user_id, category, key, value, source, confidence, now, now),
            )
            memory_id = cursor.lastrowid
            row = connection.execute(
                "SELECT * FROM memories WHERE id = ? AND user_id = ?",
                (memory_id, user_id),
            ).fetchone()
            connection.commit()
        memory = self._to_memory(row)
        if memory is None:
            raise RuntimeError("The saved memory could not be retrieved.")
        return MemorySaveResult(MemorySaveStatus.CREATED, memory)

    def get_memory(self, user_id: int, memory_id: int) -> Memory | None:
        with get_connection(self.database_path) as connection:
            row = connection.execute(
                "SELECT * FROM memories WHERE id = ? AND user_id = ?",
                (memory_id, user_id),
            ).fetchone()
        return self._to_memory(row)

    def list_memories(
        self,
        user_id: int,
        limit: int = 50,
        offset: int = 0,
        category: str | None = None,
    ) -> list[Memory]:
        query = "SELECT * FROM memories WHERE user_id = ?"
        parameters: list[int | str] = [user_id]
        if category is not None:
            query += " AND category = ?"
            parameters.append(category)
        query += " ORDER BY updated_at DESC, id DESC LIMIT ? OFFSET ?"
        parameters.extend((limit, offset))
        with get_connection(self.database_path) as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [memory for row in rows if (memory := self._to_memory(row)) is not None]

    def search_memories(
        self, user_id: int, terms: list[str], limit: int = 5
    ) -> list[Memory]:
        """Search a user's memory keys, values, and categories using SQL LIKE."""
        if not terms:
            return []
        clauses = [
            '("key" LIKE ? OR value LIKE ? OR category LIKE ?)' for _ in terms
        ]
        parameters: list[int | str] = [user_id]
        for term in terms:
            pattern = f"%{term}%"
            parameters.extend((pattern, pattern, pattern))
        parameters.append(limit)
        query = (
            "SELECT * FROM memories WHERE user_id = ? AND ("
            + " OR ".join(clauses)
            + ") ORDER BY updated_at DESC, id DESC LIMIT ?"
        )
        with get_connection(self.database_path) as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [memory for row in rows if (memory := self._to_memory(row)) is not None]

    def update_memory(
        self, user_id: int, memory_id: int, value: str
    ) -> Memory | None:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with get_connection(self.database_path) as connection:
            with connection:
                connection.execute(
                    """
                    UPDATE memories SET value = ?, source = 'manual',
                        confidence = 1.0, updated_at = ?
                    WHERE id = ? AND user_id = ?
                    """,
                    (value, now, memory_id, user_id),
                )
                row = connection.execute(
                    "SELECT * FROM memories WHERE id = ? AND user_id = ?",
                    (memory_id, user_id),
                ).fetchone()
        return self._to_memory(row)

    def delete_memory(self, user_id: int, memory_id: int) -> bool:
        with get_connection(self.database_path) as connection:
            with connection:
                cursor = connection.execute(
                    "DELETE FROM memories WHERE id = ? AND user_id = ?",
                    (memory_id, user_id),
                )
        return cursor.rowcount == 1

    def clear_memories(self, user_id: int) -> int:
        with get_connection(self.database_path) as connection:
            with connection:
                cursor = connection.execute(
                    "DELETE FROM memories WHERE user_id = ?", (user_id,)
                )
        return cursor.rowcount
