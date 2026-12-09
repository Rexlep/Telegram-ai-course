"""Persistent, bounded conversation history stored independently of memories."""

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from database.connection import DEFAULT_DATABASE_PATH, get_connection


@dataclass(frozen=True)
class ConversationMessage:
    id: int
    user_id: int
    role: str
    content: str
    created_at: str


class ConversationRepository:
    """Persist recent user/model messages and remove older messages by user."""

    def __init__(self, database_path: str | Path = DEFAULT_DATABASE_PATH) -> None:
        self.database_path = database_path

    @staticmethod
    def _to_message(row: sqlite3.Row) -> ConversationMessage:
        return ConversationMessage(
            id=row["id"],
            user_id=row["user_id"],
            role=row["role"],
            content=row["content"],
            created_at=row["created_at"],
        )

    def get_recent_messages(
        self, user_id: int, limit: int
    ) -> list[ConversationMessage]:
        if limit < 1:
            raise ValueError("History limit must be positive.")
        with get_connection(self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT * FROM conversation_history
                WHERE user_id = ? ORDER BY id DESC LIMIT ?
                """,
                (user_id, limit),
            ).fetchall()
        return [self._to_message(row) for row in reversed(rows)]

    def add_turn(
        self,
        user_id: int,
        user_content: str,
        assistant_content: str,
        max_messages: int,
    ) -> None:
        """Persist a successful turn and trim old rows in one transaction."""
        if max_messages < 2 or max_messages % 2:
            raise ValueError("History limit must be an even number of at least two.")
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with get_connection(self.database_path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.executemany(
                """
                INSERT INTO conversation_history (user_id, role, content, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (
                    (user_id, "user", user_content, now),
                    (user_id, "model", assistant_content, now),
                ),
            )
            connection.execute(
                """
                DELETE FROM conversation_history
                WHERE user_id = ? AND id NOT IN (
                    SELECT id FROM conversation_history
                    WHERE user_id = ? ORDER BY id DESC LIMIT ?
                )
                """,
                (user_id, user_id, max_messages),
            )
            connection.commit()

    def clear_history(self, user_id: int) -> int:
        with get_connection(self.database_path) as connection:
            with connection:
                cursor = connection.execute(
                    "DELETE FROM conversation_history WHERE user_id = ?",
                    (user_id,),
                )
        return cursor.rowcount
