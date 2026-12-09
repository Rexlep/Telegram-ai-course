"""Metadata persistence for user-owned local files."""

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from database.connection import DEFAULT_DATABASE_PATH, get_connection


@dataclass(frozen=True)
class StoredFile:
    id: int
    user_id: int
    original_filename: str
    stored_filename: str
    file_type: str
    file_size: int
    file_path: str
    category: str
    extracted_text: str | None
    created_at: str


class FileRepository:
    def __init__(self, database_path: str | Path = DEFAULT_DATABASE_PATH) -> None:
        self.database_path = database_path

    @staticmethod
    def _to_file(row: sqlite3.Row | None) -> StoredFile | None:
        if row is None:
            return None
        return StoredFile(
            id=row["id"],
            user_id=row["user_id"],
            original_filename=row["original_filename"],
            stored_filename=row["stored_filename"],
            file_type=row["file_type"],
            file_size=row["file_size"],
            file_path=row["file_path"],
            category=row["category"],
            extracted_text=row["extracted_text"],
            created_at=row["created_at"],
        )

    def create(
        self,
        user_id: int,
        original_filename: str,
        stored_filename: str,
        file_type: str,
        file_size: int,
        file_path: str,
        category: str,
        extracted_text: str | None,
    ) -> StoredFile:
        created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with get_connection(self.database_path) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    INSERT INTO files
                        (user_id, original_filename, stored_filename, file_type,
                         file_size, file_path, category, extracted_text, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        original_filename,
                        stored_filename,
                        file_type,
                        file_size,
                        file_path,
                        category,
                        extracted_text,
                        created_at,
                    ),
                )
                file_id = cursor.lastrowid
            row = connection.execute(
                "SELECT * FROM files WHERE id = ? AND user_id = ?",
                (file_id, user_id),
            ).fetchone()
        stored = self._to_file(row)
        if stored is None:
            raise RuntimeError("The new file metadata could not be retrieved.")
        return stored

    def get(self, user_id: int, file_id: int) -> StoredFile | None:
        with get_connection(self.database_path) as connection:
            row = connection.execute(
                "SELECT * FROM files WHERE id = ? AND user_id = ?",
                (file_id, user_id),
            ).fetchone()
        return self._to_file(row)

    def list_for_user(
        self,
        user_id: int,
        file_type: str | None = None,
        query: str | None = None,
        limit: int = 100,
    ) -> list[StoredFile]:
        sql = "SELECT * FROM files WHERE user_id = ?"
        parameters: list[object] = [user_id]
        if file_type:
            sql += " AND file_type = ?"
            parameters.append(file_type)
        if query:
            sql += " AND instr(lower(original_filename), lower(?)) > 0"
            parameters.append(query.casefold())
        sql += " ORDER BY created_at DESC, id DESC LIMIT ?"
        parameters.append(limit)
        with get_connection(self.database_path) as connection:
            rows = connection.execute(sql, parameters).fetchall()
        return [item for row in rows if (item := self._to_file(row)) is not None]

    def delete(self, user_id: int, file_id: int) -> bool:
        with get_connection(self.database_path) as connection:
            with connection:
                cursor = connection.execute(
                    "DELETE FROM files WHERE id = ? AND user_id = ?",
                    (file_id, user_id),
                )
        return cursor.rowcount == 1

    def count_created_between(self, user_id: int, start: str, end: str) -> int:
        with get_connection(self.database_path) as connection:
            row = connection.execute(
                """
                SELECT COUNT(*) FROM files
                WHERE user_id = ? AND created_at >= ? AND created_at < ?
                """,
                (user_id, start, end),
            ).fetchone()
        return int(row[0])
