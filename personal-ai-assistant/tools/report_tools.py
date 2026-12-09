"""Function-calling tool for reports calculated from local SQLite records."""

import asyncio

from agent.tool_registry import AgentTool
from services.report_service import ReportService


def create_report_tools(service: ReportService) -> list[AgentTool]:
    async def get_report(user_id: int, arguments: dict) -> dict:
        report = await asyncio.to_thread(
            service.get_report, user_id, arguments.get("period", "today")
        )
        return {"report": report}

    return [
        AgentTool(
            name="get_report",
            description=(
                "Build a report using actual task, reminder, note, file and finance "
                "records; do not estimate or invent counts."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "period": {
                        "type": "string",
                        "enum": [
                            "today",
                            "yesterday",
                            "tomorrow",
                            "this_week",
                            "last_week",
                            "this_month",
                        ],
                    }
                },
                "required": ["period"],
            },
            handler=get_report,
        )
    ]
