import logging
import math
import os
import re
import uuid
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from telegram import Message, Update
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters


PROJECT_DIR = Path(__file__).resolve().parent
DOWNLOAD_DIR = PROJECT_DIR / "downloads"
BOT_API_DOWNLOAD_LIMIT_BYTES = 20 * 1024 * 1024
BLOCKED_EXTENSIONS = {
    ".apk",
    ".app",
    ".bash",
    ".bat",
    ".bin",
    ".cmd",
    ".com",
    ".cpl",
    ".deb",
    ".dll",
    ".dmg",
    ".elf",
    ".exe",
    ".hta",
    ".jar",
    ".js",
    ".jse",
    ".lnk",
    ".msi",
    ".msp",
    ".pif",
    ".ps1",
    ".psm1",
    ".reg",
    ".rpm",
    ".scr",
    ".sh",
    ".so",
    ".url",
    ".vbe",
    ".vbs",
    ".wsh",
    ".wsf",
    ".zsh",
}
BLOCKED_MIME_TYPES = {
    "application/java-archive",
    "application/vnd.android.package-archive",
    "application/x-bat",
    "application/x-dosexec",
    "application/x-executable",
    "application/x-msdownload",
    "application/x-sh",
}

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)
logging.getLogger("httpx").setLevel(logging.WARNING)

load_dotenv(PROJECT_DIR / ".env")
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
try:
    MAX_DOWNLOAD_MB = float(os.getenv("MAX_DOWNLOAD_MB", "10"))
except ValueError as exc:
    raise RuntimeError("MAX_DOWNLOAD_MB must be a positive number.") from exc

if not math.isfinite(MAX_DOWNLOAD_MB) or MAX_DOWNLOAD_MB <= 0:
    raise RuntimeError("MAX_DOWNLOAD_MB must be a positive number.")

MAX_DOWNLOAD_BYTES = int(MAX_DOWNLOAD_MB * 1024 * 1024)


def format_size(size_bytes: int | None) -> str:
    if size_bytes is None:
        return "نامشخص"
    size = float(size_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{size:.1f} TB"


def format_duration(seconds: int | None) -> str:
    if seconds is None:
        return "نامشخص"
    minutes, remaining_seconds = divmod(max(seconds, 0), 60)
    if minutes:
        return f"{minutes}:{remaining_seconds:02d}"
    return f"{remaining_seconds} ثانیه"


def display_filename(filename: str) -> str:
    printable = "".join(character for character in filename if character.isprintable())
    return (printable.strip() or "بدون نام")[:160]


def filename_extension(filename: str) -> str:
    normalized = filename.replace("\\", "/")
    suffix = Path(normalized).suffix.lower()
    if re.fullmatch(r"\.[a-z0-9]{1,10}", suffix):
        return suffix
    return ""


def is_blocked_file(filename: str, mime_type: str | None) -> bool:
    normalized_name = filename.replace("\\", "/")
    extensions = {suffix.lower() for suffix in Path(normalized_name).suffixes}
    normalized_mime = (mime_type or "").split(";", maxsplit=1)[0].strip().lower()
    return bool(extensions & BLOCKED_EXTENSIONS) or normalized_mime in BLOCKED_MIME_TYPES


async def reply(message: Message, text: str) -> None:
    await message.reply_text(text)


async def save_telegram_file(
    message: Message,
    bot: Any,
    media: Any,
    original_name: str,
    mime_type: str | None = None,
) -> tuple[Path, int] | None:
    if is_blocked_file(original_name, mime_type):
        logger.warning("Rejected a potentially unsafe file type")
        await reply(
            message,
            "⛔ این نوع فایل در فهرست محدودیت‌ها قرار دارد و دانلود نمی‌شود.",
        )
        return None

    file_id = getattr(media, "file_id", None)
    if not file_id:
        await reply(message, "⚠️ اطلاعات فایل در پیام موجود نیست؛ لطفاً دوباره ارسال کنید.")
        return None

    reported_size = getattr(media, "file_size", None)
    if reported_size is not None:
        if reported_size > MAX_DOWNLOAD_BYTES:
            await reply(
                message,
                f"📦 حجم فایل از سقف مجاز {format_size(MAX_DOWNLOAD_BYTES)} بیشتر است؛ دانلود نشد.",
            )
            return None
        if reported_size > BOT_API_DOWNLOAD_LIMIT_BYTES:
            await reply(
                message,
                "📦 این فایل از محدودیت دانلود Telegram Bot API (۲۰ مگابایت) بزرگ‌تر است.",
            )
            return None

    destination: Path | None = None
    try:
        DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
        telegram_file = await bot.get_file(file_id)
        file_size = getattr(telegram_file, "file_size", None)
        if file_size is None:
            file_size = reported_size
        if file_size is None:
            await reply(
                message,
                "⚠️ اندازه فایل از تلگرام دریافت نشد؛ برای امنیت دانلود انجام نشد.",
            )
            return None
        if file_size > MAX_DOWNLOAD_BYTES:
            await reply(
                message,
                f"📦 حجم فایل از سقف مجاز {format_size(MAX_DOWNLOAD_BYTES)} بیشتر است؛ دانلود نشد.",
            )
            return None
        if file_size > BOT_API_DOWNLOAD_LIMIT_BYTES:
            await reply(
                message,
                "📦 این فایل از محدودیت دانلود Telegram Bot API (۲۰ مگابایت) بزرگ‌تر است.",
            )
            return None

        extension = filename_extension(original_name)
        destination = DOWNLOAD_DIR / f"{uuid.uuid4().hex}{extension}"
        await telegram_file.download_to_drive(custom_path=destination)

        actual_size = destination.stat().st_size
        if actual_size > MAX_DOWNLOAD_BYTES:
            cleanup_partial_file(destination)
            await reply(
                message,
                f"📦 حجم دریافتی از سقف مجاز {format_size(MAX_DOWNLOAD_BYTES)} بیشتر بود؛ فایل حذف شد.",
            )
            return None
        if actual_size > BOT_API_DOWNLOAD_LIMIT_BYTES:
            cleanup_partial_file(destination)
            await reply(
                message,
                "📦 حجم دریافتی از محدودیت دانلود Telegram Bot API بیشتر بود؛ فایل حذف شد.",
            )
            return None

        logger.info("Saved media file (%s bytes)", actual_size)
        return destination, actual_size
    except TelegramError:
        if destination is not None:
            cleanup_partial_file(destination)
        logger.exception("Telegram API failed while retrieving a media file")
        await reply(
            message,
            "⚠️ دریافت فایل از تلگرام ناموفق بود. لطفاً کمی بعد دوباره تلاش کنید.",
        )
    except OSError:
        if destination is not None:
            cleanup_partial_file(destination)
        logger.exception("Could not access the downloads directory or saved file")
        await reply(message, "⚠️ ذخیره فایل ممکن نشد؛ دسترسی پوشه دانلودها را بررسی کنید.")
    except Exception:
        if destination is not None:
            cleanup_partial_file(destination)
        logger.exception("Unexpected error while processing a media file")
        await reply(message, "⚠️ هنگام دریافت فایل خطای غیرمنتظره‌ای رخ داد.")
    return None


def cleanup_partial_file(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        logger.warning("Could not remove an incomplete download")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message:
        await reply(
            update.message,
            "سلام! 👋\n"
            "به ربات مدیریت فایل‌های تلگرامی خوش آمدید.\n\n"
            "می‌توانی برای من تصویر، ویدیو، فایل، پیام صوتی یا سایر انواع پیام ارسال کنی "
            "تا آن‌ها را بررسی کنم.",
        )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message:
        await reply(
            update.message,
            "راهنمای ربات 📚\n\n"
            "🖼 تصویر، 📄 سند، 🎙 پیام صوتی، 🎵 فایل صوتی و 🎬 ویدیو: "
            "بررسی و ذخیره در پوشه دانلودها\n"
            "🎭 استیکر: نمایش شناسه و نوع\n"
            "📍 موقعیت مکانی و 👤 مخاطب: نمایش اطلاعات پیام\n\n"
            "دستورها:\n"
            "/start - پیام خوشامدگویی\n"
            "/help - همین راهنما\n"
            "/id - نمایش شناسه کاربر و گفتگو\n"
            "/stats - آمار فایل‌های ذخیره‌شده\n\n"
            f"سقف هر دانلود: {format_size(MAX_DOWNLOAD_BYTES)}. "
            "فایل‌های اجرایی و انواع محدودشده دانلود نمی‌شوند.",
        )


async def id_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message:
        user_id = update.effective_user.id if update.effective_user else "نامشخص"
        chat_id = update.effective_chat.id if update.effective_chat else "نامشخص"
        await reply(
            update.message,
            f"🆔 شناسه کاربر: {user_id}\n💬 شناسه گفتگو: {chat_id}",
        )


async def stats_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    try:
        DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
        files = [path for path in DOWNLOAD_DIR.iterdir() if path.is_file()]
        total_size = sum(path.stat().st_size for path in files)
        await reply(
            update.message,
            "📊 آمار دانلودها\n\n"
            f"📁 تعداد فایل‌ها: {len(files)}\n"
            f"📦 حجم کلی: {format_size(total_size)}",
        )
    except OSError:
        logger.exception("Could not read the downloads directory for statistics")
        await reply(update.message, "⚠️ خواندن آمار پوشه دانلودها ممکن نشد.")


async def photo_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    if not message or not message.photo:
        return
    photo = max(
        message.photo,
        key=lambda item: (item.width * item.height, item.file_size or 0),
    )
    result = await save_telegram_file(
        message, context.bot, photo, "image.jpg", "image/jpeg"
    )
    if result:
        path, size = result
        await reply(
            message,
            "🖼 تصویر دریافت شد!\n\n"
            f"📁 نام فایل: {display_filename('image.jpg')}\n"
            f"📦 حجم: {format_size(size)}\n"
            f"🆔 شناسه فایل: {photo.file_id}\n"
            f"🗂 نام ذخیره‌شده: {path.name}\n"
            "✅ فایل با موفقیت ذخیره شد.",
        )


async def document_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    document = message.document if message else None
    if not message or not document:
        return
    original_name = document.file_name or "document"
    result = await save_telegram_file(
        message, context.bot, document, original_name, document.mime_type
    )
    if result:
        path, size = result
        extension = filename_extension(original_name) or "ندارد"
        await reply(
            message,
            "📄 فایل دریافت شد!\n\n"
            f"📁 نام فایل: {display_filename(original_name)}\n"
            f"🧩 پسوند: {extension}\n"
            f"🔎 MIME Type: {document.mime_type or 'نامشخص'}\n"
            f"📦 حجم: {format_size(size)}\n"
            f"🗂 نام ذخیره‌شده: {path.name}\n"
            "✅ فایل با موفقیت ذخیره شد.",
        )


async def voice_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    voice = message.voice if message else None
    if not message or not voice:
        return
    result = await save_telegram_file(
        message, context.bot, voice, "voice.ogg", voice.mime_type
    )
    if result:
        path, size = result
        await reply(
            message,
            "🎙 پیام صوتی دریافت شد!\n\n"
            f"⏱ مدت زمان: {format_duration(voice.duration)}\n"
            f"📦 حجم: {format_size(size)}\n"
            f"🗂 نام ذخیره‌شده: {path.name}\n"
            "✅ فایل صوتی ذخیره شد.",
        )


async def audio_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    audio = message.audio if message else None
    if not message or not audio:
        return
    original_name = audio.file_name or "audio"
    result = await save_telegram_file(
        message, context.bot, audio, original_name, audio.mime_type
    )
    if result:
        path, size = result
        await reply(
            message,
            "🎵 فایل صوتی دریافت شد!\n\n"
            f"📁 نام فایل: {display_filename(original_name)}\n"
            f"🎼 عنوان: {audio.title or 'نامشخص'}\n"
            f"🎤 خواننده: {audio.performer or 'نامشخص'}\n"
            f"⏱ مدت زمان: {format_duration(audio.duration)}\n"
            f"📦 حجم: {format_size(size)}\n"
            f"🗂 نام ذخیره‌شده: {path.name}\n"
            "✅ فایل صوتی ذخیره شد.",
        )


async def video_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    video = message.video if message else None
    if not message or not video:
        return
    original_name = getattr(video, "file_name", None) or "video.mp4"
    result = await save_telegram_file(
        message, context.bot, video, original_name, video.mime_type
    )
    if result:
        path, size = result
        await reply(
            message,
            "🎬 ویدیو دریافت شد!\n\n"
            f"📁 نام فایل: {display_filename(original_name)}\n"
            f"⏱ مدت زمان: {format_duration(video.duration)}\n"
            f"📐 ابعاد: {video.width} × {video.height}\n"
            f"📦 حجم: {format_size(size)}\n"
            f"🗂 نام ذخیره‌شده: {path.name}\n"
            "✅ ویدیو ذخیره شد.",
        )


async def sticker_handler(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    sticker = message.sticker if message else None
    if not message or not sticker:
        return
    if sticker.is_animated:
        sticker_type = "متحرک (TGS)"
    elif sticker.is_video:
        sticker_type = "ویدیویی (WEBM)"
    else:
        sticker_type = "ثابت"
    await reply(
        message,
        "🎭 استیکر دریافت شد!\n\n"
        f"🆔 شناسه فایل: {sticker.file_id}\n"
        f"🎨 نوع استیکر: {sticker_type}\n"
        f"😀 Emoji: {sticker.emoji or 'نامشخص'}",
    )


async def location_handler(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    location = message.location if message else None
    if not message or not location:
        return
    await reply(
        message,
        "📍 موقعیت مکانی دریافت شد!\n\n"
        f"🌐 Latitude: {location.latitude}\n"
        f"🌐 Longitude: {location.longitude}",
    )


async def contact_handler(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    contact = message.contact if message else None
    if not message or not contact:
        return
    await reply(
        message,
        "👤 مخاطب دریافت شد!\n\n"
        f"نام: {contact.first_name or 'نامشخص'}\n"
        f"نام خانوادگی: {contact.last_name or 'نامشخص'}\n"
        f"📞 شماره تلفن: {contact.phone_number or 'نامشخص'}",
    )


async def other_message_handler(
    update: Update, _context: ContextTypes.DEFAULT_TYPE
) -> None:
    if update.message:
        await reply(
            update.message,
            "💬 این نوع پیام در این نسخه پشتیبانی نمی‌شود. برای دیدن انواع قابل دریافت /help را بفرست.",
        )


async def error_handler(
    update: object, context: ContextTypes.DEFAULT_TYPE
) -> None:
    error = context.error
    if error:
        logger.error(
            "Unhandled error while processing an update",
            exc_info=(type(error), error, error.__traceback__),
        )
    else:
        logger.error("Unhandled error while processing an update")
    if isinstance(update, Update) and update.message:
        try:
            await reply(update.message, "⚠️ خطایی رخ داد؛ لطفاً دوباره تلاش کنید.")
        except TelegramError:
            logger.warning("Could not send an error notification to the user")


async def post_init(_application: Application) -> None:
    try:
        DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        logger.exception("Could not create the downloads directory")
        raise


def main() -> None:
    if not BOT_TOKEN or BOT_TOKEN == "YOUR_TELEGRAM_BOT_TOKEN":
        raise SystemExit(
            "توکن ربات را در فایل .env و در مقدار BOT_TOKEN قرار دهید."
        )

    application = Application.builder().token(BOT_TOKEN).post_init(post_init).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("id", id_command))
    application.add_handler(CommandHandler("stats", stats_command))
    application.add_handler(MessageHandler(filters.PHOTO, photo_handler))
    application.add_handler(MessageHandler(filters.Document.ALL, document_handler))
    application.add_handler(MessageHandler(filters.VOICE, voice_handler))
    application.add_handler(MessageHandler(filters.AUDIO, audio_handler))
    application.add_handler(MessageHandler(filters.VIDEO, video_handler))
    application.add_handler(MessageHandler(filters.Sticker.ALL, sticker_handler))
    application.add_handler(MessageHandler(filters.LOCATION, location_handler))
    application.add_handler(MessageHandler(filters.CONTACT, contact_handler))
    application.add_handler(
        MessageHandler(filters.ALL & ~filters.COMMAND, other_message_handler)
    )
    application.add_error_handler(error_handler)
    logger.info("Telegram media handler is starting")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
