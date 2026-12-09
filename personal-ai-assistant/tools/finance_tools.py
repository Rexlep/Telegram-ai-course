"""Function-calling tools for personal income and expenses."""

import asyncio
from typing import Any

from agent.tool_registry import AgentTool
from database.transaction_repository import Transaction
from services.finance_service import FinanceService


def _transaction_data(item: Transaction) -> dict[str, Any]:
    return {
        "transaction_id": item.id,
        "type": item.transaction_type,
        "amount": item.amount,
        "currency": item.currency,
        "category": item.category,
        "description": item.description,
        "date": item.transaction_date,
    }


def create_finance_tools(service: FinanceService) -> list[AgentTool]:
    async def add_transaction(
        user_id: int, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        item = await asyncio.to_thread(
            service.add_transaction,
            user_id,
            arguments["transaction_type"],
            arguments["amount"],
            arguments.get("category", "سایر"),
            arguments.get("description", ""),
            arguments.get("transaction_date"),
            arguments.get("currency"),
        )
        return {"created": True, "transaction": _transaction_data(item)}

    async def list_transactions(
        user_id: int, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        items = await asyncio.to_thread(
            service.list_transactions,
            user_id,
            arguments.get("transaction_type"),
            arguments.get("category"),
            arguments.get("start_date"),
            arguments.get("end_date"),
            arguments.get("limit", 50),
        )
        return {
            "count": len(items),
            "transactions": [_transaction_data(item) for item in items],
        }

    async def get_transaction(
        user_id: int, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        item = await asyncio.to_thread(
            service.get_transaction, user_id, arguments["transaction_id"]
        )
        return {
            "found": bool(item),
            "transaction": _transaction_data(item) if item else None,
        }

    async def update_transaction(
        user_id: int, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        transaction_id = arguments["transaction_id"]
        values = {
            key: arguments.get(key)
            for key in (
                "transaction_type",
                "amount",
                "currency",
                "category",
                "description",
                "transaction_date",
            )
        }
        updated = await asyncio.to_thread(
            service.update_transaction,
            user_id,
            transaction_id,
            **values,
        )
        return (
            {"updated": True, "transaction": _transaction_data(updated)}
            if updated
            else {"updated": False, "error": "not_found_or_not_owned"}
        )

    async def delete_transaction(
        user_id: int, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        transaction_id = arguments["transaction_id"]
        deleted = await asyncio.to_thread(
            service.delete_transaction, user_id, transaction_id
        )
        return {
            "deleted": deleted,
            "transaction_id": transaction_id,
            "error": None if deleted else "not_found_or_not_owned",
        }

    async def get_financial_summary(
        user_id: int, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        summary = await asyncio.to_thread(
            service.get_summary,
            user_id,
            arguments.get("start_date"),
            arguments.get("end_date"),
        )
        return {"summary": summary}

    return [
        AgentTool(
            name="add_transaction",
            description="Record an income or expense in the user's configured currency.",
            parameters={
                "type": "object",
                "properties": {
                    "transaction_type": {
                        "type": "string",
                        "enum": ["income", "expense"],
                    },
                    "amount": {
                        "type": "string",
                        "pattern": r"\d+(?:\.\d{1,2})?",
                        "description": "Positive decimal amount, not a localized currency phrase.",
                    },
                    "category": {"type": "string", "maxLength": 80},
                    "description": {"type": "string", "maxLength": 1000},
                    "transaction_date": {
                        "type": "string",
                        "pattern": r"\d{4}-\d{2}-\d{2}",
                    },
                    "currency": {"type": "string", "pattern": r"[A-Za-z]{3}"},
                },
                "required": ["transaction_type", "amount", "category"],
            },
            handler=add_transaction,
        ),
        AgentTool(
            name="list_transactions",
            description="List the current user's income and expense entries.",
            parameters={
                "type": "object",
                "properties": {
                    "transaction_type": {
                        "type": "string",
                        "enum": ["income", "expense"],
                    },
                    "category": {"type": "string", "maxLength": 80},
                    "start_date": {"type": "string", "pattern": r"\d{4}-\d{2}-\d{2}"},
                    "end_date": {"type": "string", "pattern": r"\d{4}-\d{2}-\d{2}"},
                    "limit": {"type": "integer", "minimum": 1},
                },
                "required": [],
            },
            handler=list_transactions,
        ),
        AgentTool(
            name="get_transaction",
            description="Get one transaction owned by the current user.",
            parameters={
                "type": "object",
                "properties": {
                    "transaction_id": {"type": "integer", "minimum": 1}
                },
                "required": ["transaction_id"],
            },
            handler=get_transaction,
        ),
        AgentTool(
            name="update_transaction",
            description="Update one or more values of a user's transaction.",
            parameters={
                "type": "object",
                "properties": {
                    "transaction_id": {"type": "integer", "minimum": 1},
                    "transaction_type": {
                        "type": "string",
                        "enum": ["income", "expense"],
                    },
                    "amount": {"type": "string", "pattern": r"\d+(?:\.\d{1,2})?"},
                    "currency": {"type": "string", "pattern": r"[A-Za-z]{3}"},
                    "category": {"type": "string", "maxLength": 80},
                    "description": {"type": "string", "maxLength": 1000},
                    "transaction_date": {
                        "type": "string",
                        "pattern": r"\d{4}-\d{2}-\d{2}",
                    },
                },
                "required": ["transaction_id"],
            },
            handler=update_transaction,
        ),
        AgentTool(
            name="delete_transaction",
            description="Delete a personal financial transaction after Telegram confirmation.",
            parameters={
                "type": "object",
                "properties": {
                    "transaction_id": {"type": "integer", "minimum": 1}
                },
                "required": ["transaction_id"],
            },
            handler=delete_transaction,
            requires_confirmation=True,
        ),
        AgentTool(
            name="get_financial_summary",
            description="Calculate exact income, expenses, net balance and categories for a date range.",
            parameters={
                "type": "object",
                "properties": {
                    "start_date": {"type": "string", "pattern": r"\d{4}-\d{2}-\d{2}"},
                    "end_date": {"type": "string", "pattern": r"\d{4}-\d{2}-\d{2}"},
                },
                "required": [],
            },
            handler=get_financial_summary,
        ),
    ]
