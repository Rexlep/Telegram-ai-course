"""Idempotency records for scheduled personal reports."""

from datetime import datetime, timezone
from pathlib import Path

from database.connection import DEFAULT_DATABASE_PATH, get_connection


class ReportDispatchRepository:
    def __init__(self, database_path: str | Path = DEFAULT_DATABASE_PATH) -> None:
        self.database_path = database_path

    def claim(self, user_id: int, report_type: str, period_key: str) -> bool:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with get_connection(self.database_path) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    INSERT OR IGNORE INTO report_dispatches
                        (user_id, report_type, period_key, status, created_at, updated_at)
                    VALUES (?, ?, ?, 'sending', ?, ?)
                    """,
                    (user_id, report_type, period_key, now, now),
                )
        return cursor.rowcount == 1

    def finish(
        self, user_id: int, report_type: str, period_key: str, success: bool
    ) -> bool:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        status = "sent" if success else "failed"
        with get_connection(self.database_path) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE report_dispatches SET status = ?, updated_at = ?
                    WHERE user_id = ? AND report_type = ? AND period_key = ?
                      AND status = 'sending'
                    """,
                    (status, now, user_id, report_type, period_key),
                )
        return cursor.rowcount == 1

    def recover_inflight(self) -> int:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with get_connection(self.database_path) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE report_dispatches SET status = 'failed', updated_at = ?
                    WHERE status = 'sending'
                    """,
                    (now,),
                )
        return cursor.rowcount
