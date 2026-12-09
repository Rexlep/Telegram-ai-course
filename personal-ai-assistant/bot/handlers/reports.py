"""Telegram command for on-demand database-derived reports."""

import asyncio
import logging

from telegram import Update
from telegram.ext import CommandHandler, ContextTypes


logger = logging.getLogger(__name__)
_PERIOD_ALIASES = {
    "امروز": "today",
    "دیروز": "yesterday",
    "فردا": "tomorrow",
    "این_هفته": "this_week",
    "هفته_گذشته": "last_week",
    "این_ماه": "this_month",
}


async def report_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    message = update.effective_message
    if user is None or message is None:
        return
    period = context.args[0] if context.args else "today"
    period = _PERIOD_ALIASES.get(period, period)
    if period not in {
        "today",
        "yesterday",
        "tomorrow",
        "this_week",
        "last_week",
        "this_month",
    }:
        await message.reply_text(
            "بازه: today، yesterday، tomorrow، this_week، last_week یا this_month"
        )
        return
    try:
        text = await asyncio.to_thread(
            context.application.bot_data["report_service"].format_report,
            user.id,
            period,
        )
        await message.reply_text(text)
    except Exception as error:
        logger.error("Could not build report (%s).", type(error).__name__)
        await message.reply_text("ساخت گزارش با خطا روبه‌رو شد.")


def get_report_handlers() -> list:
    return [CommandHandler("report", report_command)]
