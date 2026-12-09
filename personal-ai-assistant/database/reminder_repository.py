"""Persistence operations for user-owned reminders."""

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from database.connection import DEFAULT_DATABASE_PATH, get_connection


@dataclass(frozen=True)
class Reminder:
    id: int
    user_id: int
    title: str
    scheduled_at: str
    timezone: str
    recurrence: str
    status: str
    created_at: str
    updated_at: str
    last_sent_at: str | None


class ReminderRepository:
    """Keep every reminder read and mutation scoped to its Telegram owner."""

    def __init__(self, database_path: str | Path = DEFAULT_DATABASE_PATH) -> None:
        self.database_path = database_path

    @staticmethod
    def _to_reminder(row: sqlite3.Row | None) -> Reminder | None:
        if row is None:
            return None
        return Reminder(
            id=row["id"],
            user_id=row["user_id"],
            title=row["title"],
            scheduled_at=row["scheduled_at"],
            timezone=row["timezone"],
            recurrence=row["recurrence"],
            status=row["status"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            last_sent_at=row["last_sent_at"],
        )

    def create(
        self,
        user_id: int,
        title: str,
        scheduled_at: str,
        timezone_name: str,
        recurrence: str,
    ) -> Reminder:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with get_connection(self.database_path) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    INSERT INTO reminders
                        (user_id, title, scheduled_at, timezone, recurrence,
                         created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        title,
                        scheduled_at,
                        timezone_name,
                        recurrence,
                        now,
                        now,
                    ),
                )
                reminder_id = cursor.lastrowid
            row = connection.execute(
                "SELECT * FROM reminders WHERE id = ? AND user_id = ?",
                (reminder_id, user_id),
            ).fetchone()
        reminder = self._to_reminder(row)
        if reminder is None:
            raise RuntimeError("The new reminder could not be retrieved.")
        return reminder

    def get(self, user_id: int, reminder_id: int) -> Reminder | None:
        with get_connection(self.database_path) as connection:
            row = connection.execute(
                "SELECT * FROM reminders WHERE id = ? AND user_id = ?",
                (reminder_id, user_id),
            ).fetchone()
        return self._to_reminder(row)

    def list_for_user(
        self, user_id: int, status: str | None = None, limit: int = 100
    ) -> list[Reminder]:
        query = "SELECT * FROM reminders WHERE user_id = ?"
        parameters: list[object] = [user_id]
        if status is not None:
            query += " AND status = ?"
            parameters.append(status)
        query += " ORDER BY scheduled_at, id LIMIT ?"
        parameters.append(limit)
        with get_connection(self.database_path) as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [
            reminder
            for row in rows
            if (reminder := self._to_reminder(row)) is not None
        ]

    def due(self, now_utc: str, limit: int = 200) -> list[Reminder]:
        with get_connection(self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT * FROM reminders
                WHERE status = 'pending' AND scheduled_at <= ?
                ORDER BY scheduled_at, id LIMIT ?
                """,
                (now_utc, limit),
            ).fetchall()
        return [
            reminder
            for row in rows
            if (reminder := self._to_reminder(row)) is not None
        ]

    def list_scheduled_between(
        self, user_id: int, start_utc: str, end_utc: str
    ) -> list[Reminder]:
        with get_connection(self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT * FROM reminders
                WHERE user_id = ? AND scheduled_at >= ? AND scheduled_at < ?
                ORDER BY scheduled_at, id
                """,
                (user_id, start_utc, end_utc),
            ).fetchall()
        return [
            reminder
            for row in rows
            if (reminder := self._to_reminder(row)) is not None
        ]

    def claim(self, reminder: Reminder) -> bool:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with get_connection(self.database_path) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE reminders SET status = 'sending', updated_at = ?
                    WHERE id = ? AND user_id = ? AND status = 'pending'
                      AND scheduled_at = ?
                    """,
                    (now, reminder.id, reminder.user_id, reminder.scheduled_at),
                )
        return cursor.rowcount == 1

    def complete_delivery(
        self, reminder_id: int, next_scheduled_at: str | None
    ) -> bool:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        status = "pending" if next_scheduled_at is not None else "completed"
        with get_connection(self.database_path) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE reminders
                    SET status = ?, scheduled_at = COALESCE(?, scheduled_at),
                        last_sent_at = ?, updated_at = ?
                    WHERE id = ? AND status = 'sending'
                    """,
                    (status, next_scheduled_at, now, now, reminder_id),
                )
        return cursor.rowcount == 1

    def fail_delivery(self, reminder_id: int) -> bool:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with get_connection(self.database_path) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE reminders SET status = 'failed', updated_at = ?
                    WHERE id = ? AND status = 'sending'
                    """,
                    (now, reminder_id),
                )
        return cursor.rowcount == 1

    def recover_inflight(self) -> int:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with get_connection(self.database_path) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE reminders SET status = 'failed', updated_at = ?
                    WHERE status = 'sending'
                    """,
                    (now,),
                )
        return cursor.rowcount

    def cancel(self, user_id: int, reminder_id: int) -> bool:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with get_connection(self.database_path) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE reminders SET status = 'cancelled', updated_at = ?
                    WHERE id = ? AND user_id = ? AND status = 'pending'
                    """,
                    (now, reminder_id, user_id),
                )
        return cursor.rowcount == 1

    def update(
        self,
        user_id: int,
        reminder_id: int,
        title: str,
        scheduled_at: str,
        timezone_name: str,
        recurrence: str,
    ) -> Reminder | None:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with get_connection(self.database_path) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE reminders
                    SET title = ?, scheduled_at = ?, timezone = ?,
                        recurrence = ?, updated_at = ?
                    WHERE id = ? AND user_id = ? AND status = 'pending'
                    """,
                    (
                        title,
                        scheduled_at,
                        timezone_name,
                        recurrence,
                        now,
                        reminder_id,
                        user_id,
                    ),
                )
            if cursor.rowcount != 1:
                return None
            row = connection.execute(
                "SELECT * FROM reminders WHERE id = ? AND user_id = ?",
                (reminder_id, user_id),
            ).fetchone()
        return self._to_reminder(row)
