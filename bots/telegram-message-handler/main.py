import logging
import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
)
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)


logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

HELP_TEXT = (
    "دستورات قابل استفاده:\n"
    "/start - شروع کار با ربات\n"
    "/help - نمایش این راهنما\n"
    "/about - معرفی ربات\n"
    "/id - نمایش شناسه کاربر و گفتگو\n\n"
    "می‌توانید متن، عکس، فایل، پیام صوتی، ویدئو، موسیقی، "
    "استیکر، موقعیت مکانی یا مخاطب بفرستید."
)


def build_main_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("راهنما", callback_data="help"),
                InlineKeyboardButton("درباره ربات", callback_data="about"),
            ]
        ]
    )


async def reply_to_update(
    update: Update,
    text: str,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
) -> None:
    message = update.effective_message
    if message is None:
        logger.warning("Cannot reply because the update has no effective message.")
        return

    await message.reply_text(text, reply_markup=reply_markup)


async def start(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    await reply_to_update(
        update,
        "سلام! به ربات مدیریت پیام خوش آمدید.\n"
        "برای دیدن قابلیت‌ها از /help استفاده کنید.",
        reply_markup=build_main_keyboard(),
    )


async def help_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    await reply_to_update(update, HELP_TEXT)


async def about_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    await reply_to_update(
        update,
        "من یک ربات ساده برای دریافت و تشخیص پیام‌های تلگرام هستم. "
        "پیام شما را پردازش می‌کنم و متناسب با نوع آن پاسخ می‌دهم.",
    )


async def id_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    chat = update.effective_chat
    if user is None or chat is None:
        logger.warning("The /id command was received without user or chat data.")
        await reply_to_update(update, "اطلاعات کاربر یا گفتگو در دسترس نیست.")
        return

    await reply_to_update(
        update,
        f"شناسه کاربر: {user.id}\nشناسه گفتگو: {chat.id}",
    )


async def unknown_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    await reply_to_update(
        update,
        "این دستور را نمی‌شناسم. برای دیدن دستورات از /help استفاده کنید.",
    )


async def handle_text(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    message = update.effective_message
    if message is None or message.text is None:
        logger.warning("The text handler received an update without text.")
        return

    await reply_to_update(update, f"پیام متنی شما دریافت شد:\n{message.text}")


async def handle_media(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    message = update.effective_message
    if message is None:
        logger.warning("The media handler received an update without a message.")
        return

    if message.photo:
        response = "عکس شما دریافت شد."
    elif message.document:
        response = "فایل شما دریافت شد."
    elif message.voice:
        response = "پیام صوتی شما دریافت شد."
    elif message.video:
        response = "ویدئوی شما دریافت شد."
    elif message.audio:
        response = "فایل صوتی شما دریافت شد."
    elif message.sticker:
        response = "استیکر شما دریافت شد."
    elif message.location:
        response = "موقعیت مکانی شما دریافت شد."
    elif message.contact:
        response = "مخاطب شما دریافت شد."
    else:
        logger.warning("The media handler received an unsupported message type.")
        await reply_to_update(update, "نوع این پیام پشتیبانی نمی‌شود.")
        return

    await reply_to_update(update, response)


async def handle_callback_query(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    query = update.callback_query
    if query is None:
        logger.warning("The callback handler received an update without a query.")
        return

    if query.data == "help":
        await query.answer()
        await query.edit_message_text(
            HELP_TEXT,
            reply_markup=build_main_keyboard(),
        )
    elif query.data == "about":
        await query.answer()
        await query.edit_message_text(
            "این ربات پیام‌های معمول تلگرام را دریافت و نوع آن‌ها را تشخیص می‌دهد.",
            reply_markup=build_main_keyboard(),
        )
    else:
        await query.answer("این گزینه شناخته‌شده نیست.", show_alert=True)


async def handle_invalid_message(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    await reply_to_update(
        update,
        "این نوع پیام معتبر یا پشتیبانی‌شده نیست. "
        "برای راهنمایی بیشتر /help را بفرستید.",
    )


async def error_handler(
    update: object, context: ContextTypes.DEFAULT_TYPE
) -> None:
    error = context.error
    if error is None:
        logger.error("An update error occurred without exception details.")
        return

    logger.error(
        "Unhandled exception while processing update %r",
        update,
        exc_info=(type(error), error, error.__traceback__),
    )


def main() -> None:
    load_dotenv(Path(__file__).with_name(".env"))
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit(
            "توکن ربات تنظیم نشده است. مقدار BOT_TOKEN را در فایل .env وارد کنید."
        )

    application = Application.builder().token(token).build()

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("about", about_command))
    application.add_handler(CommandHandler("id", id_command))
    application.add_handler(MessageHandler(filters.COMMAND, unknown_command))

    media_filter = (
        filters.PHOTO
        | filters.Document.ALL
        | filters.VOICE
        | filters.VIDEO
        | filters.AUDIO
        | filters.Sticker.ALL
        | filters.LOCATION
        | filters.CONTACT
    )
    application.add_handler(MessageHandler(media_filter, handle_media))
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text)
    )

    invalid_message_filter = (
        filters.UpdateType.MESSAGE & ~(filters.TEXT | media_filter)
    )
    application.add_handler(
        MessageHandler(invalid_message_filter, handle_invalid_message)
    )
    application.add_handler(CallbackQueryHandler(handle_callback_query))
    application.add_error_handler(error_handler)

    logger.info("Starting Telegram message handler bot.")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
