"""Persistence for per-user assistant preferences."""

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from database.connection import DEFAULT_DATABASE_PATH, get_connection


@dataclass(frozen=True)
class UserSettings:
    user_id: int
    assistant_name: str
    user_display_name: str
    language: str
    timezone: str
    currency: str
    daily_report_enabled: bool
    daily_report_time: str
    weekly_report_enabled: bool
    weekly_report_day: int
    weekly_report_time: str
    reminders_enabled: bool
    response_style: str


class SettingsRepository:
    """Persist only whitelisted per-user setting fields."""

    _COLUMNS = {
        "assistant_name",
        "user_display_name",
        "language",
        "timezone",
        "currency",
        "daily_report_enabled",
        "daily_report_time",
        "weekly_report_enabled",
        "weekly_report_day",
        "weekly_report_time",
        "reminders_enabled",
        "response_style",
    }

    def __init__(self, database_path: str | Path = DEFAULT_DATABASE_PATH) -> None:
        self.database_path = database_path

    @staticmethod
    def _to_settings(row: sqlite3.Row) -> UserSettings:
        return UserSettings(
            user_id=row["user_id"],
            assistant_name=row["assistant_name"],
            user_display_name=row["user_display_name"],
            language=row["language"],
            timezone=row["timezone"],
            currency=row["currency"],
            daily_report_enabled=bool(row["daily_report_enabled"]),
            daily_report_time=row["daily_report_time"],
            weekly_report_enabled=bool(row["weekly_report_enabled"]),
            weekly_report_day=row["weekly_report_day"],
            weekly_report_time=row["weekly_report_time"],
            reminders_enabled=bool(row["reminders_enabled"]),
            response_style=row["response_style"],
        )

    def get_settings(
        self,
        user_id: int,
        default_timezone: str = "Asia/Tehran",
        default_currency: str = "IRR",
    ) -> UserSettings:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with get_connection(self.database_path) as connection:
            with connection:
                connection.execute(
                    """
                    INSERT OR IGNORE INTO user_settings
                        (user_id, timezone, currency, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (user_id, default_timezone, default_currency, now, now),
                )
            row = connection.execute(
                "SELECT * FROM user_settings WHERE user_id = ?", (user_id,)
            ).fetchone()
        if row is None:
            raise RuntimeError("User settings could not be retrieved.")
        return self._to_settings(row)

    def update_settings(self, user_id: int, values: dict[str, object]) -> UserSettings:
        unknown = set(values) - self._COLUMNS
        if unknown:
            raise ValueError("تنظیمات درخواستی پشتیبانی نمی‌شود.")
        if not values:
            raise ValueError("حداقل یک تنظیم برای تغییر لازم است.")
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        columns = list(values)
        assignments = ", ".join(f"{column} = ?" for column in columns)
        parameters = [values[column] for column in columns]
        with get_connection(self.database_path) as connection:
            with connection:
                connection.execute(
                    "UPDATE user_settings SET "
                    + assignments
                    + ", updated_at = ? WHERE user_id = ?",
                    (*parameters, now, user_id),
                )
        return self.get_settings(user_id)

    def reset_settings(
        self,
        user_id: int,
        default_timezone: str = "Asia/Tehran",
        default_currency: str = "IRR",
    ) -> UserSettings:
        with get_connection(self.database_path) as connection:
            with connection:
                connection.execute(
                    "DELETE FROM user_settings WHERE user_id = ?", (user_id,)
                )
        return self.get_settings(user_id, default_timezone, default_currency)

    def list_all(self) -> list[UserSettings]:
        with get_connection(self.database_path) as connection:
            rows = connection.execute(
                "SELECT * FROM user_settings ORDER BY user_id"
            ).fetchall()
        return [self._to_settings(row) for row in rows]
