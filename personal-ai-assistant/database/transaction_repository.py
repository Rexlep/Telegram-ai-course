"""Persistence for exact-decimal personal income and expense entries."""

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from database.connection import DEFAULT_DATABASE_PATH, get_connection


@dataclass(frozen=True)
class Transaction:
    id: int
    user_id: int
    transaction_type: str
    amount: str
    currency: str
    category: str
    description: str
    transaction_date: str
    created_at: str


class TransactionRepository:
    def __init__(self, database_path: str | Path = DEFAULT_DATABASE_PATH) -> None:
        self.database_path = database_path

    @staticmethod
    def _to_transaction(row: sqlite3.Row | None) -> Transaction | None:
        if row is None:
            return None
        return Transaction(
            id=row["id"],
            user_id=row["user_id"],
            transaction_type=row["transaction_type"],
            amount=row["amount"],
            currency=row["currency"],
            category=row["category"],
            description=row["description"],
            transaction_date=row["transaction_date"],
            created_at=row["created_at"],
        )

    def create(
        self,
        user_id: int,
        transaction_type: str,
        amount: str,
        currency: str,
        category: str,
        description: str,
        transaction_date: str,
    ) -> Transaction:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with get_connection(self.database_path) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    INSERT INTO transactions
                        (user_id, transaction_type, amount, currency, category,
                         description, transaction_date, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        transaction_type,
                        amount,
                        currency,
                        category,
                        description,
                        transaction_date,
                        now,
                    ),
                )
                transaction_id = cursor.lastrowid
            row = connection.execute(
                "SELECT * FROM transactions WHERE id = ? AND user_id = ?",
                (transaction_id, user_id),
            ).fetchone()
        transaction = self._to_transaction(row)
        if transaction is None:
            raise RuntimeError("The new transaction could not be retrieved.")
        return transaction

    def get(self, user_id: int, transaction_id: int) -> Transaction | None:
        with get_connection(self.database_path) as connection:
            row = connection.execute(
                "SELECT * FROM transactions WHERE id = ? AND user_id = ?",
                (transaction_id, user_id),
            ).fetchone()
        return self._to_transaction(row)

    def list_for_user(
        self,
        user_id: int,
        transaction_type: str | None = None,
        category: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        limit: int | None = 100,
    ) -> list[Transaction]:
        query = "SELECT * FROM transactions WHERE user_id = ?"
        parameters: list[object] = [user_id]
        for column, value in (
            ("transaction_type", transaction_type),
            ("category", category),
        ):
            if value is not None:
                query += f" AND {column} = ?"
                parameters.append(value)
        if start_date is not None:
            query += " AND transaction_date >= ?"
            parameters.append(start_date)
        if end_date is not None:
            query += " AND transaction_date <= ?"
            parameters.append(end_date)
        query += " ORDER BY transaction_date DESC, id DESC"
        if limit is not None:
            query += " LIMIT ?"
            parameters.append(limit)
        with get_connection(self.database_path) as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [
            item
            for row in rows
            if (item := self._to_transaction(row)) is not None
        ]

    def update(
        self,
        user_id: int,
        transaction_id: int,
        transaction_type: str,
        amount: str,
        currency: str,
        category: str,
        description: str,
        transaction_date: str,
    ) -> Transaction | None:
        with get_connection(self.database_path) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE transactions
                    SET transaction_type = ?, amount = ?, currency = ?,
                        category = ?, description = ?, transaction_date = ?
                    WHERE id = ? AND user_id = ?
                    """,
                    (
                        transaction_type,
                        amount,
                        currency,
                        category,
                        description,
                        transaction_date,
                        transaction_id,
                        user_id,
                    ),
                )
            if cursor.rowcount != 1:
                return None
            row = connection.execute(
                "SELECT * FROM transactions WHERE id = ? AND user_id = ?",
                (transaction_id, user_id),
            ).fetchone()
        return self._to_transaction(row)

    def delete(self, user_id: int, transaction_id: int) -> bool:
        with get_connection(self.database_path) as connection:
            with connection:
                cursor = connection.execute(
                    "DELETE FROM transactions WHERE id = ? AND user_id = ?",
                    (transaction_id, user_id),
                )
        return cursor.rowcount == 1

    def count_between(self, user_id: int, start: str, end: str) -> int:
        with get_connection(self.database_path) as connection:
            row = connection.execute(
                """
                SELECT COUNT(*) FROM transactions
                WHERE user_id = ? AND transaction_date >= ? AND transaction_date < ?
                """,
                (user_id, start, end),
            ).fetchone()
        return int(row[0])
