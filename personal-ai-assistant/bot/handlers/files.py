"""Telegram file upload, listing, and owner-checked downloads."""

import asyncio
import logging
from pathlib import Path
import sqlite3

from telegram import Update
from telegram.ext import CommandHandler, ContextTypes, MessageHandler, filters

from services.file_service import MAX_FILE_SIZE


logger = logging.getLogger(__name__)


async def receive_file(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    user = update.effective_user
    if message is None or user is None:
        return
    document = message.document
    if document is not None:
        telegram_file = document
        filename = document.file_name or "uploaded_file"
        mime_type = document.mime_type
        declared_size = document.file_size
    elif message.photo:
        telegram_file = message.photo[-1]
        filename = f"photo_{telegram_file.file_unique_id}.jpg"
        mime_type = "image/jpeg"
        declared_size = telegram_file.file_size
    else:
        return
    if declared_size is not None and declared_size > MAX_FILE_SIZE:
        await message.reply_text("حداکثر حجم فایل قابل‌پذیرش ۲۰ مگابایت است.")
        return
    try:
        remote_file = await context.bot.get_file(telegram_file.file_id)
        raw = bytes(await remote_file.download_as_bytearray())
        stored = await asyncio.to_thread(
            context.application.bot_data["file_service"].store_file,
            user.id,
            filename,
            raw,
            mime_type,
        )
        await message.reply_text(
            f"فایل «{stored.original_filename}» ذخیره شد.\n"
            f"شناسه: {stored.id} | نوع: {stored.file_type} | "
            f"حجم: {stored.file_size} بایت\n"
            f"برای دریافت دوباره: /getfile {stored.id}"
        )
    except ValueError as error:
        await message.reply_text(str(error))
    except (OSError, sqlite3.Error) as error:
        logger.error("File storage failed (%s).", type(error).__name__)
        await message.reply_text("ذخیره فایل با خطا روبه‌رو شد.")
    except Exception as error:
        logger.error("Telegram file download failed (%s).", type(error).__name__)
        await message.reply_text("دریافت فایل از تلگرام انجام نشد.")


async def files_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    message = update.effective_message
    if user is None or message is None:
        return
    file_type = context.args[0] if context.args else None
    query = " ".join(context.args[1:]) if len(context.args) > 1 else None
    try:
        items = await asyncio.to_thread(
            context.application.bot_data["file_service"].list_files,
            user.id,
            file_type,
            query,
            30,
        )
        if not items:
            await message.reply_text("فایلی پیدا نشد.")
            return
        lines = ["فایل‌های شما:"]
        lines.extend(
            f"#{item.id} | {item.original_filename} | {item.file_type} | "
            f"{item.file_size} بایت | {item.created_at[:10]}"
            for item in items
        )
        await message.reply_text("\n".join(lines))
    except ValueError as error:
        await message.reply_text(str(error))
    except Exception as error:
        logger.error("Could not list files (%s).", type(error).__name__)
        await message.reply_text("نمایش فایل‌ها با خطا روبه‌رو شد.")


async def get_file_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    message = update.effective_message
    if user is None or message is None:
        return
    if len(context.args) != 1 or not context.args[0].isdigit():
        await message.reply_text("روش استفاده: /getfile <شناسه>")
        return
    file_id = int(context.args[0])
    service = context.application.bot_data["file_service"]
    try:
        stored = await asyncio.to_thread(service.get_file, user.id, file_id)
        path: Path | None = await asyncio.to_thread(
            service.get_local_path, user.id, file_id
        )
        if stored is None or path is None or not path.is_file():
            await message.reply_text("فایل پیدا نشد یا دیگر در دسترس نیست.")
            return
        with path.open("rb") as handle:
            await message.reply_document(
                document=handle,
                filename=stored.original_filename,
                caption=f"فایل شما #{stored.id}",
            )
    except (OSError, ValueError) as error:
        logger.error("File retrieval failed (%s).", type(error).__name__)
        await message.reply_text("ارسال فایل با خطا روبه‌رو شد.")


def get_file_handlers() -> list:
    return [
        CommandHandler("files", files_command),
        CommandHandler("getfile", get_file_command),
        MessageHandler(filters.Document.ALL | filters.PHOTO, receive_file),
    ]
