"""Parameterized persistence operations for personal tasks."""

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from database.connection import DEFAULT_DATABASE_PATH, get_connection


@dataclass(frozen=True)
class Task:
    """A task stored for a Telegram user."""

    id: int
    user_id: int
    title: str
    description: str
    status: str
    created_at: str
    due_date: str | None
    completed_at: str | None = None


class TaskRepository:
    """Read and write tasks while always scoping operations by user ID."""

    def __init__(self, database_path: str | Path = DEFAULT_DATABASE_PATH) -> None:
        self.database_path = database_path

    @staticmethod
    def _to_task(row: sqlite3.Row | None) -> Task | None:
        if row is None:
            return None
        return Task(
            id=row["id"],
            user_id=row["user_id"],
            title=row["title"],
            description=row["description"],
            status=row["status"],
            created_at=row["created_at"],
            due_date=row["due_date"],
            completed_at=row["completed_at"],
        )

    def create_task(
        self,
        user_id: int,
        title: str,
        description: str = "",
        due_date: str | None = None,
    ) -> Task:
        """Insert a task and return the persisted record."""
        created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with get_connection(self.database_path) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    INSERT INTO tasks (user_id, title, description, created_at, due_date)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (user_id, title, description, created_at, due_date),
                )
                task_id = cursor.lastrowid
            row = connection.execute(
                "SELECT * FROM tasks WHERE id = ? AND user_id = ?",
                (task_id, user_id),
            ).fetchone()
        task = self._to_task(row)
        if task is None:
            raise RuntimeError("The newly created task could not be retrieved.")
        return task

    def get_task(self, user_id: int, task_id: int) -> Task | None:
        """Retrieve a task only when it belongs to the requesting user."""
        with get_connection(self.database_path) as connection:
            row = connection.execute(
                "SELECT * FROM tasks WHERE id = ? AND user_id = ?",
                (task_id, user_id),
            ).fetchone()
        return self._to_task(row)

    def list_tasks(
        self,
        user_id: int,
        status: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[Task]:
        """List a user's tasks, optionally filtering and paginating results."""
        query = "SELECT * FROM tasks WHERE user_id = ?"
        parameters: list[int | str] = [user_id]
        if status is not None:
            query += " AND status = ?"
            parameters.append(status)
        query += " ORDER BY id DESC"
        if limit is not None:
            query += " LIMIT ? OFFSET ?"
            parameters.extend((limit, offset))
        with get_connection(self.database_path) as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [task for row in rows if (task := self._to_task(row)) is not None]

    def count_tasks(self, user_id: int, status: str | None = None) -> int:
        """Count a user's tasks with an optional status filter."""
        query = "SELECT COUNT(*) FROM tasks WHERE user_id = ?"
        parameters: tuple[int, ...] | tuple[int, str]
        if status is None:
            parameters = (user_id,)
        else:
            query += " AND status = ?"
            parameters = (user_id, status)
        with get_connection(self.database_path) as connection:
            row = connection.execute(query, parameters).fetchone()
        return int(row[0])

    def complete_task(self, user_id: int, task_id: int) -> bool:
        """Mark a user's task completed; return whether a row was updated."""
        with get_connection(self.database_path) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE tasks SET status = 'completed', completed_at = ?
                    WHERE id = ? AND user_id = ? AND status = 'pending'
                    """,
                    (datetime.now(timezone.utc).isoformat(timespec="seconds"), task_id, user_id),
                )
        return cursor.rowcount == 1

    def delete_task(self, user_id: int, task_id: int) -> bool:
        """Delete a task only when it belongs to the requesting user."""
        with get_connection(self.database_path) as connection:
            with connection:
                cursor = connection.execute(
                    "DELETE FROM tasks WHERE id = ? AND user_id = ?",
                    (task_id, user_id),
                )
        return cursor.rowcount == 1
