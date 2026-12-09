"""SQLite connection and schema management."""

from contextlib import contextmanager
from pathlib import Path
import sqlite3
from typing import Iterator


DEFAULT_DATABASE_PATH = Path(__file__).resolve().parents[1] / "assistant.db"


@contextmanager
def get_connection(
    database_path: str | Path = DEFAULT_DATABASE_PATH,
) -> Iterator[sqlite3.Connection]:
    """Open and reliably close a configured SQLite connection."""
    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield connection
    finally:
        connection.close()


def initialize_database(
    database_path: str | Path = DEFAULT_DATABASE_PATH,
) -> None:
    """Apply additive, idempotent schema migrations without dropping existing data."""
    with get_connection(database_path) as connection:
        with connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    title TEXT NOT NULL CHECK (length(trim(title)) > 0),
                    description TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending', 'completed')),
                    created_at TEXT NOT NULL,
                    due_date TEXT
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_tasks_user_status "
                "ON tasks (user_id, status, id)"
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    category TEXT NOT NULL CHECK (
                        category IN (
                            'personal', 'interests', 'skills', 'work',
                            'education', 'goals', 'preferences', 'projects', 'notes'
                        )
                    ),
                    "key" TEXT NOT NULL
                        CHECK (length(trim("key")) BETWEEN 1 AND 64),
                    value TEXT NOT NULL CHECK (length(trim(value)) BETWEEN 1 AND 500),
                    source TEXT NOT NULL
                        CHECK (source IN ('conversation', 'manual')),
                    confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE (user_id, category, "key")
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_memories_user_updated "
                "ON memories (user_id, updated_at DESC)"
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS conversation_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('user', 'model')),
                    content TEXT NOT NULL CHECK (length(trim(content)) > 0),
                    created_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_conversation_user_id "
                "ON conversation_history (user_id, id DESC)"
            )
            task_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(tasks)")
            }
            if "completed_at" not in task_columns:
                connection.execute("ALTER TABLE tasks ADD COLUMN completed_at TEXT")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS user_settings (
                    user_id INTEGER PRIMARY KEY,
                    assistant_name TEXT NOT NULL DEFAULT 'دستیار',
                    user_display_name TEXT NOT NULL DEFAULT '',
                    language TEXT NOT NULL DEFAULT 'fa'
                        CHECK (language IN ('fa', 'en')),
                    timezone TEXT NOT NULL DEFAULT 'Asia/Tehran',
                    currency TEXT NOT NULL DEFAULT 'IRR'
                        CHECK (length(currency) = 3),
                    daily_report_enabled INTEGER NOT NULL DEFAULT 0
                        CHECK (daily_report_enabled IN (0, 1)),
                    daily_report_time TEXT NOT NULL DEFAULT '21:00',
                    weekly_report_enabled INTEGER NOT NULL DEFAULT 0
                        CHECK (weekly_report_enabled IN (0, 1)),
                    weekly_report_day INTEGER NOT NULL DEFAULT 5
                        CHECK (weekly_report_day BETWEEN 0 AND 6),
                    weekly_report_time TEXT NOT NULL DEFAULT '10:00',
                    reminders_enabled INTEGER NOT NULL DEFAULT 1
                        CHECK (reminders_enabled IN (0, 1)),
                    response_style TEXT NOT NULL DEFAULT 'friendly'
                        CHECK (response_style IN ('friendly', 'concise', 'detailed')),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    title TEXT NOT NULL CHECK (length(trim(title)) BETWEEN 1 AND 500),
                    scheduled_at TEXT NOT NULL,
                    timezone TEXT NOT NULL,
                    recurrence TEXT NOT NULL DEFAULT 'none'
                        CHECK (recurrence IN ('none', 'daily', 'weekly', 'monthly')),
                    status TEXT NOT NULL DEFAULT 'pending'
                        CHECK (status IN (
                            'pending', 'completed', 'cancelled', 'failed', 'sending'
                        )),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    last_sent_at TEXT
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_reminders_due "
                "ON reminders (status, scheduled_at)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_reminders_user "
                "ON reminders (user_id, status, scheduled_at)"
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    title TEXT NOT NULL CHECK (length(trim(title)) BETWEEN 1 AND 200),
                    content TEXT NOT NULL CHECK (length(trim(content)) BETWEEN 1 AND 20000),
                    category TEXT NOT NULL DEFAULT 'general'
                        CHECK (length(trim(category)) BETWEEN 1 AND 80),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_notes_user_updated "
                "ON notes (user_id, updated_at DESC)"
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS files (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    original_filename TEXT NOT NULL,
                    stored_filename TEXT NOT NULL,
                    file_type TEXT NOT NULL,
                    file_size INTEGER NOT NULL CHECK (file_size >= 0),
                    file_path TEXT NOT NULL,
                    category TEXT NOT NULL,
                    extracted_text TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_files_user_created "
                "ON files (user_id, created_at DESC)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_files_user_type "
                "ON files (user_id, file_type)"
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS transactions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    transaction_type TEXT NOT NULL
                        CHECK (transaction_type IN ('income', 'expense')),
                    amount TEXT NOT NULL,
                    currency TEXT NOT NULL CHECK (length(currency) = 3),
                    category TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    transaction_date TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_transactions_user_date "
                "ON transactions (user_id, transaction_date DESC, id DESC)"
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS report_dispatches (
                    user_id INTEGER NOT NULL,
                    report_type TEXT NOT NULL
                        CHECK (report_type IN ('daily', 'weekly')),
                    period_key TEXT NOT NULL,
                    status TEXT NOT NULL
                        CHECK (status IN ('sending', 'sent', 'failed')),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, report_type, period_key)
                )
                """
            )
