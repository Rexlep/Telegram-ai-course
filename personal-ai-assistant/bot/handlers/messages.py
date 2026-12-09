"""Handlers for incoming text messages."""

from telegram import Update
from telegram.ext import ContextTypes


async def handle_text_message(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Reply to a text message with the current placeholder response."""
    del context
    await update.effective_message.reply_text(
        "پیامت دریافت شد! در نسخه‌های بعدی می‌توانم به‌عنوان دستیار "
        "هوشمند به آن پاسخ بدهم."
    )
