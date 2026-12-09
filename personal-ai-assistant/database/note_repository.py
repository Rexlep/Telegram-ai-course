"""Parameterized persistence for private user notes."""

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from database.connection import DEFAULT_DATABASE_PATH, get_connection


@dataclass(frozen=True)
class Note:
    id: int
    user_id: int
    title: str
    content: str
    category: str
    created_at: str
    updated_at: str


class NoteRepository:
    def __init__(self, database_path: str | Path = DEFAULT_DATABASE_PATH) -> None:
        self.database_path = database_path

    @staticmethod
    def _to_note(row: sqlite3.Row | None) -> Note | None:
        if row is None:
            return None
        return Note(
            id=row["id"],
            user_id=row["user_id"],
            title=row["title"],
            content=row["content"],
            category=row["category"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def create(
        self, user_id: int, title: str, content: str, category: str
    ) -> Note:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with get_connection(self.database_path) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    INSERT INTO notes
                        (user_id, title, content, category, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (user_id, title, content, category, now, now),
                )
                note_id = cursor.lastrowid
            row = connection.execute(
                "SELECT * FROM notes WHERE id = ? AND user_id = ?",
                (note_id, user_id),
            ).fetchone()
        note = self._to_note(row)
        if note is None:
            raise RuntimeError("The new note could not be retrieved.")
        return note

    def get(self, user_id: int, note_id: int) -> Note | None:
        with get_connection(self.database_path) as connection:
            row = connection.execute(
                "SELECT * FROM notes WHERE id = ? AND user_id = ?",
                (note_id, user_id),
            ).fetchone()
        return self._to_note(row)

    def list_for_user(
        self, user_id: int, category: str | None = None, limit: int = 50
    ) -> list[Note]:
        query = "SELECT * FROM notes WHERE user_id = ?"
        parameters: list[object] = [user_id]
        if category:
            query += " AND category = ?"
            parameters.append(category)
        query += " ORDER BY updated_at DESC, id DESC LIMIT ?"
        parameters.append(limit)
        with get_connection(self.database_path) as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [note for row in rows if (note := self._to_note(row)) is not None]

    def search(self, user_id: int, query: str, limit: int = 50) -> list[Note]:
        needle = query.casefold()
        with get_connection(self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT * FROM notes
                WHERE user_id = ?
                  AND (instr(lower(title), lower(?)) > 0
                       OR instr(lower(content), lower(?)) > 0
                       OR instr(lower(category), lower(?)) > 0)
                ORDER BY updated_at DESC, id DESC LIMIT ?
                """,
                (user_id, needle, needle, needle, limit),
            ).fetchall()
        return [note for row in rows if (note := self._to_note(row)) is not None]

    def update(
        self,
        user_id: int,
        note_id: int,
        title: str,
        content: str,
        category: str,
    ) -> Note | None:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with get_connection(self.database_path) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE notes SET title = ?, content = ?, category = ?, updated_at = ?
                    WHERE id = ? AND user_id = ?
                    """,
                    (title, content, category, now, note_id, user_id),
                )
            if cursor.rowcount != 1:
                return None
            row = connection.execute(
                "SELECT * FROM notes WHERE id = ? AND user_id = ?",
                (note_id, user_id),
            ).fetchone()
        return self._to_note(row)

    def delete(self, user_id: int, note_id: int) -> bool:
        with get_connection(self.database_path) as connection:
            with connection:
                cursor = connection.execute(
                    "DELETE FROM notes WHERE id = ? AND user_id = ?",
                    (note_id, user_id),
                )
        return cursor.rowcount == 1

    def count_created_between(self, user_id: int, start: str, end: str) -> int:
        with get_connection(self.database_path) as connection:
            row = connection.execute(
                """
                SELECT COUNT(*) FROM notes
                WHERE user_id = ? AND created_at >= ? AND created_at < ?
                """,
                (user_id, start, end),
            ).fetchone()
        return int(row[0])
