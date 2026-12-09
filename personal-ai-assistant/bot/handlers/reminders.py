"""Telegram commands for listing and inspecting reminders."""

import asyncio
from datetime import datetime
import logging
from zoneinfo import ZoneInfo

from telegram import Update
from telegram.ext import CommandHandler, ContextTypes


logger = logging.getLogger(__name__)


async def reminders_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    message = update.effective_message
    if user is None or message is None:
        return
    service = context.application.bot_data["reminder_service"]
    try:
        reminders = await asyncio.to_thread(service.list_reminders, user.id, None, 50)
        if not reminders:
            await message.reply_text("یادآوری‌ای ثبت نشده است.")
            return
        lines = ["یادآورهای شما:"]
        for item in reminders:
            local = datetime.fromisoformat(item.scheduled_at).astimezone(
                ZoneInfo(item.timezone)
            )
            lines.append(
                f"#{item.id} | {item.title} | {local:%Y-%m-%d %H:%M} "
                f"| {item.recurrence} | {item.status}"
            )
        await message.reply_text("\n".join(lines))
    except Exception as error:
        logger.error("Could not list reminders (%s).", type(error).__name__)
        await message.reply_text("نمایش یادآورها با خطا روبه‌رو شد.")


async def reminder_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    message = update.effective_message
    if user is None or message is None:
        return
    if len(context.args) != 1 or not context.args[0].isdigit():
        await message.reply_text("روش استفاده: /reminder <شناسه>")
        return
    service = context.application.bot_data["reminder_service"]
    try:
        item = await asyncio.to_thread(
            service.get_reminder, user.id, int(context.args[0])
        )
        if item is None:
            await message.reply_text("یادآور پیدا نشد.")
            return
        local = datetime.fromisoformat(item.scheduled_at).astimezone(
            ZoneInfo(item.timezone)
        )
        await message.reply_text(
            f"یادآور #{item.id}\n{item.title}\n"
            f"زمان: {local:%Y-%m-%d %H:%M} ({item.timezone})\n"
            f"تکرار: {item.recurrence}\nوضعیت: {item.status}"
        )
    except Exception as error:
        logger.error("Could not retrieve reminder (%s).", type(error).__name__)
        await message.reply_text("نمایش یادآور با خطا روبه‌رو شد.")


def get_reminder_handlers() -> list:
    return [
        CommandHandler("reminders", reminders_command),
        CommandHandler("reminder", reminder_command),
    ]
