"""Telegram command for listing recent personal notes."""

import asyncio
import logging

from telegram import Update
from telegram.ext import CommandHandler, ContextTypes


logger = logging.getLogger(__name__)


async def notes_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    message = update.effective_message
    if user is None or message is None:
        return
    try:
        notes = await asyncio.to_thread(
            context.application.bot_data["note_service"].list_notes,
            user.id,
            None,
            20,
        )
        if not notes:
            await message.reply_text("یادداشتی ثبت نشده است.")
            return
        lines = ["یادداشت‌های اخیر شما:"]
        lines.extend(
            f"#{note.id} | {note.title} | {note.category} | "
            f"{note.content[:160].replace(chr(10), ' ')}"
            for note in notes
        )
        await message.reply_text("\n".join(lines))
    except Exception as error:
        logger.error("Could not list notes (%s).", type(error).__name__)
        await message.reply_text("نمایش یادداشت‌ها با خطا روبه‌رو شد.")


def get_note_handlers() -> list:
    return [CommandHandler("notes", notes_command)]
