"""Telegram commands for personal finance entries and summaries."""

import asyncio
import logging

from telegram import Update
from telegram.ext import CommandHandler, ContextTypes


logger = logging.getLogger(__name__)


async def finance_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    message = update.effective_message
    if user is None or message is None:
        return
    start_date = context.args[0] if context.args else None
    end_date = context.args[1] if len(context.args) > 1 else None
    if len(context.args) > 2:
        await message.reply_text("روش استفاده: /finance [تاریخ_شروع] [تاریخ_پایان]")
        return
    try:
        summary = await asyncio.to_thread(
            context.application.bot_data["finance_service"].get_summary,
            user.id,
            start_date,
            end_date,
        )
        if not summary:
            await message.reply_text("برای این بازه تراکنش مالی ثبت نشده است.")
            return
        lines = ["خلاصه مالی:"]
        for currency, values in summary.items():
            lines.append(
                f"{currency}: درآمد {values['income']}، هزینه "
                f"{values['expense']}، خالص {values['net']} "
                f"({values['range_start']} تا {values['range_end']})."
            )
        await message.reply_text("\n".join(lines))
    except Exception as error:
        logger.error("Could not build finance summary (%s).", type(error).__name__)
        await message.reply_text(
            "محاسبه گزارش مالی با خطا روبه‌رو شد؛ قالب تاریخ را بررسی کن."
        )


async def transactions_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    message = update.effective_message
    if user is None or message is None:
        return
    try:
        items = await asyncio.to_thread(
            context.application.bot_data["finance_service"].list_transactions,
            user.id,
            None,
            None,
            None,
            None,
            25,
        )
        if not items:
            await message.reply_text("تراکنشی ثبت نشده است.")
            return
        lines = ["تراکنش‌های اخیر:"]
        for item in items:
            kind = "درآمد" if item.transaction_type == "income" else "هزینه"
            lines.append(
                f"#{item.id} | {kind} {item.amount} {item.currency} | "
                f"{item.category} | {item.transaction_date}"
            )
        await message.reply_text("\n".join(lines))
    except Exception as error:
        logger.error("Could not list transactions (%s).", type(error).__name__)
        await message.reply_text("نمایش تراکنش‌ها با خطا روبه‌رو شد.")


def get_finance_handlers() -> list:
    return [
        CommandHandler("finance", finance_command),
        CommandHandler("transactions", transactions_command),
    ]
