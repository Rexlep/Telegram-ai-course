"""Telegram image analysis bot powered by the official Google Gen AI SDK."""

# 1. Imports
import asyncio
import io
import logging
import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from dotenv import load_dotenv
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from telegram import Message, Update
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

# 2. Load settings from the project's .env file.
load_dotenv(Path(__file__).with_name(".env"))

DEFAULT_PROMPT: Final = (
    "این تصویر را با دقت بررسی کن و محتوای آن را به زبان فارسی توضیح بده. "
    "اشیای قابل مشاهده، جزئیات مهم و متن‌های قابل خواندن را شرح بده. "
    "اگر درباره بخشی مطمئن نیستی، عدم اطمینان خود را بیان کن."
)
TELEGRAM_MESSAGE_LIMIT: Final = 4000
ALLOWED_EXTENSIONS: Final = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
ALLOWED_MIME_TYPES: Final = frozenset(ALLOWED_EXTENSIONS.values())

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)
logging.getLogger("httpx").setLevel(logging.WARNING)


# 3. Validate application settings.
@dataclass(frozen=True)
class Settings:
    bot_token: str
    gemini_api_key: str
    gemini_model: str
    max_image_bytes: int


def load_settings() -> Settings:
    """Read required credentials and validate the image-size limit."""
    bot_token = os.getenv("BOT_TOKEN", "").strip()
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    max_image_mb_text = os.getenv("MAX_IMAGE_MB", "10").strip()

    missing = [
        name
        for name, value in (
            ("BOT_TOKEN", bot_token),
            ("GEMINI_API_KEY", api_key),
            ("GEMINI_MODEL", model),
        )
        if not value or value.startswith("YOUR_")
    ]
    if missing:
        raise ValueError(
            "تنظیمات کامل نیست. مقدارهای واقعی این متغیرها را در فایل .env وارد کنید: "
            + ", ".join(missing)
        )

    try:
        max_image_mb = float(max_image_mb_text)
    except ValueError as exc:
        raise ValueError("MAX_IMAGE_MB باید یک عدد مثبت باشد.") from exc
    if not math.isfinite(max_image_mb) or max_image_mb <= 0:
        raise ValueError("MAX_IMAGE_MB باید بزرگ‌تر از صفر باشد.")

    return Settings(
        bot_token=bot_token,
        gemini_api_key=api_key,
        gemini_model=model.removeprefix("models/"),
        max_image_bytes=int(max_image_mb * 1024 * 1024),
    )


# 4. Initialize the official Gemini client and verify model availability.
def verify_gemini_model(client: genai.Client, model_name: str) -> None:
    """Fail clearly rather than silently switching to a different model."""
    target_name = model_name.removeprefix("models/")
    try:
        available_models = client.models.list()
        for model in available_models:
            listed_name = (getattr(model, "name", "") or "").removeprefix("models/")
            supported_actions = getattr(model, "supported_actions", None) or []
            if (
                listed_name == target_name
                and "generateContent" in supported_actions
            ):
                return
    except genai_errors.APIError as exc:
        status_code = getattr(exc, "code", None)
        if status_code in (401, 403):
            raise RuntimeError(
                "Gemini API Key نامعتبر است یا اجازه دسترسی به Gemini API ندارد."
            ) from None
        raise RuntimeError(
            "بررسی مدل Gemini ناموفق بود؛ اتصال اینترنت و دسترسی API را بررسی کنید."
        ) from None
    except Exception as exc:
        logger.error("Gemini model check failed (%s).", type(exc).__name__)
        raise RuntimeError(
            "بررسی مدل Gemini ناموفق بود؛ اتصال اینترنت و دسترسی API را بررسی کنید."
        ) from None

    raise RuntimeError(
        f"مدل «{target_name}» در دسترس نیست یا از تولید محتوا پشتیبانی نمی‌کند. "
        "شناسه GEMINI_MODEL را در فایل .env بررسی کنید؛ مدل دیگری خودکار انتخاب نشد."
    )


class ImageTooLargeError(Exception):
    """Raised when a Telegram download exceeds the configured byte limit."""


class LimitedBytesIO(io.BytesIO):
    """In-memory download destination that refuses data above the configured cap."""

    def __init__(self, maximum_bytes: int) -> None:
        super().__init__()
        self.maximum_bytes = maximum_bytes

    def write(self, data: bytes) -> int:
        if self.tell() + len(data) > self.maximum_bytes:
            raise ImageTooLargeError
        return super().write(data)


class UnsupportedImageError(Exception):
    """Raised for unsupported, mismatched, or non-image file content."""


# 6. /start command.
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    del context
    if update.message:
        await update.message.reply_text(
            "سلام! 👋\n\n"
            "به ربات تحلیل تصاویر با هوش مصنوعی خوش آمدید.\n\n"
            "من از مدل Gemini استفاده می‌کنم و می‌توانم تصاویر شما را بررسی و تحلیل کنم.\n\n"
            "کافی است یک تصویر برای من ارسال کنید و اگر سؤال خاصی دارید، آن را همراه تصویر بنویسید. 🖼️"
        )


# 7. /help command.
async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    del context
    if update.message:
        await update.message.reply_text(
            "📚 راهنمای ربات\n\n"
            "🖼 یک تصویر ارسال کنید تا آن را تحلیل کنم.\n\n"
            "💬 می‌توانید سؤال خود را همراه تصویر بنویسید.\n\n"
            "مثال:\n\n"
            "- داخل این تصویر چه چیزی وجود دارد؟\n"
            "- چه متنی در این عکس نوشته شده؟\n"
            "- این تصویر را توصیف کن.\n"
            "- چه جزئیاتی در این تصویر قابل مشاهده است؟\n"
            "/start - شروع مجدد\n"
            "/help - راهنما"
        )


def get_image_mime_type(data: bytes) -> str:
    """Detect supported formats from file signatures rather than filenames."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    raise UnsupportedImageError


async def download_image(
    message: Message, context: ContextTypes.DEFAULT_TYPE
) -> tuple[bytes, str]:
    """Validate metadata, then download a supported image into bounded memory."""
    if message.photo:
        telegram_file = await context.bot.get_file(
            max(message.photo, key=lambda photo: (photo.width * photo.height, photo.file_size or 0))
        )
        declared_mime = None
    elif message.document:
        document = message.document
        suffix = Path(document.file_name or "").suffix.lower()
        expected_mime = ALLOWED_EXTENSIONS.get(suffix)
        declared_mime = document.mime_type
        if expected_mime is None or (
            declared_mime is not None
            and declared_mime not in ALLOWED_MIME_TYPES
        ):
            raise UnsupportedImageError
        if declared_mime is not None and declared_mime != expected_mime:
            raise UnsupportedImageError
        telegram_file = await context.bot.get_file(document.file_id)
    else:
        raise UnsupportedImageError

    settings: Settings = context.application.bot_data["settings"]
    if telegram_file.file_size is not None and telegram_file.file_size > settings.max_image_bytes:
        raise ImageTooLargeError

    buffer = LimitedBytesIO(settings.max_image_bytes)
    await telegram_file.download_to_memory(out=buffer)
    image_data = buffer.getvalue()
    mime_type = get_image_mime_type(image_data)
    if declared_mime is not None and mime_type != declared_mime:
        raise UnsupportedImageError
    return image_data, mime_type


# 9. Send the image and prompt to Gemini using its asynchronous API.
async def analyze_image(
    client: genai.Client,
    model_name: str,
    image_data: bytes,
    mime_type: str,
    prompt: str,
) -> str:
    response = await client.aio.models.generate_content(
        model=model_name,
        contents=[
            prompt,
            types.Part.from_bytes(data=image_data, mime_type=mime_type),
        ],
    )
    answer = (response.text or "").strip()
    if not answer:
        raise ValueError("Gemini پاسخ متنی ارائه نکرد.")
    return answer


# 10. Split long responses into Telegram-safe messages.
def split_telegram_text(text: str, limit: int = TELEGRAM_MESSAGE_LIMIT) -> list[str]:
    chunks: list[str] = []
    remaining = text.strip()
    while len(remaining) > limit:
        split_at = remaining.rfind("\n", 0, limit + 1)
        if split_at < limit // 2:
            split_at = remaining.rfind(" ", 0, limit + 1)
        if split_at < limit // 2:
            split_at = limit
        chunks.append(remaining[:split_at].strip())
        remaining = remaining[split_at:].strip()
    if remaining:
        chunks.append(remaining)
    return chunks


async def send_answer(status_message: Message, answer: str) -> None:
    """Replace the progress message with the first answer part and send the rest."""
    chunks = split_telegram_text(answer)
    await status_message.edit_text(chunks[0])
    for chunk in chunks[1:]:
        await status_message.reply_text(chunk)


def user_facing_gemini_error(error: Exception) -> str:
    if isinstance(error, (TimeoutError, asyncio.TimeoutError)):
        return "⏱️ زمان انتظار برای پاسخ Gemini تمام شد. لطفاً کمی بعد دوباره تلاش کنید."
    if isinstance(error, genai_errors.APIError):
        status_code = getattr(error, "code", None)
        if status_code in (401, 403):
            return "🔑 دسترسی Gemini برقرار نشد. مدیر ربات باید Gemini API Key را بررسی کند."
        if status_code == 404:
            return "⚙️ مدل انتخاب‌شده در دسترس نیست. مدیر ربات باید GEMINI_MODEL را بررسی کند."
        if status_code == 429:
            return "🚦 درخواست‌های Gemini به محدودیت رسیده‌اند. لطفاً کمی بعد دوباره تلاش کنید."
    return "⚠️ ارتباط با Gemini ناموفق بود. اتصال اینترنت یا وضعیت سرویس را بررسی و دوباره تلاش کنید."


# 8. Receive and process Telegram photos and image documents.
async def handle_image(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    if message is None:
        return

    try:
        image_data, mime_type = await download_image(message, context)
    except ImageTooLargeError:
        await message.reply_text(
            "⚠️ حجم تصویر از حد مجاز ربات بیشتر است. لطفاً تصویر کوچک‌تری ارسال کنید."
        )
        return
    except UnsupportedImageError:
        await message.reply_text(
            "⚠️ این فایل تصویر پشتیبانی‌شده‌ای نیست. فقط JPEG، JPG، PNG و WEBP پذیرفته می‌شوند."
        )
        return
    except TelegramError as exc:
        logger.error("Telegram image download failed (%s).", type(exc).__name__)
        await message.reply_text(
            "⚠️ دریافت تصویر از تلگرام ناموفق بود. لطفاً دوباره ارسال کنید."
        )
        return
    except Exception as exc:
        logger.error("Image preparation failed (%s).", type(exc).__name__)
        await message.reply_text("⚠️ آماده‌سازی تصویر ناموفق بود. لطفاً دوباره تلاش کنید.")
        return

    try:
        status_message = await message.reply_text(
            "🖼 تصویر دریافت شد!\n\n"
            "در حال بررسی تصویر با Gemini هستم. لطفاً کمی صبر کنید..."
        )
    except TelegramError as exc:
        logger.error("Could not send image status (%s).", type(exc).__name__)
        return

    caption = (message.caption or "").strip()
    prompt = caption or DEFAULT_PROMPT
    client: genai.Client = context.application.bot_data["gemini_client"]
    settings: Settings = context.application.bot_data["settings"]
    analysis_task = asyncio.create_task(
        analyze_image(
            client,
            settings.gemini_model,
            image_data,
            mime_type,
            prompt,
        )
    )

    try:
        done, _ = await asyncio.wait({analysis_task}, timeout=15)
        if not done:
            try:
                await status_message.edit_text(
                    "⏳ تحلیل تصویر کمی بیشتر طول کشیده؛ هنوز در حال بررسی است..."
                )
            except TelegramError as exc:
                logger.warning("Could not update progress message (%s).", type(exc).__name__)
        answer = await asyncio.wait_for(analysis_task, timeout=105)
        await send_answer(status_message, answer)
    except (TimeoutError, asyncio.TimeoutError) as exc:
        analysis_task.cancel()
        logger.error("Gemini request timed out (%s).", type(exc).__name__)
        await status_message.edit_text(user_facing_gemini_error(exc))
    except genai_errors.APIError as exc:
        logger.error(
            "Gemini API request failed (status=%s).",
            getattr(exc, "code", "unknown"),
        )
        await status_message.edit_text(user_facing_gemini_error(exc))
    except ValueError as exc:
        logger.error("Gemini returned no usable text (%s).", type(exc).__name__)
        await status_message.edit_text(
            "⚠️ پاسخ متنی معتبری از Gemini دریافت نشد. لطفاً دوباره تلاش کنید."
        )
    except TelegramError as exc:
        logger.error("Telegram response delivery failed (%s).", type(exc).__name__)
    except Exception as exc:
        logger.error("Image analysis failed (%s).", type(exc).__name__)
        try:
            await status_message.edit_text(user_facing_gemini_error(exc))
        except TelegramError as send_exc:
            logger.error("Could not send error message (%s).", type(send_exc).__name__)
    finally:
        if not analysis_task.done():
            analysis_task.cancel()


# 11. Report uncaught handler errors without logging private message data.
async def handle_unexpected_error(
    update: object, context: ContextTypes.DEFAULT_TYPE
) -> None:
    del update
    error = context.error
    logger.error(
        "Unhandled Telegram update error (%s).",
        type(error).__name__ if error is not None else "unknown",
    )


# 12. Validate services and start polling.
async def main() -> None:
    try:
        settings = load_settings()
    except ValueError as exc:
        logger.error("%s", exc)
        raise SystemExit(1) from None

    client = genai.Client(
        api_key=settings.gemini_api_key,
        http_options=types.HttpOptions(timeout=120_000),
    )
    try:
        await asyncio.to_thread(verify_gemini_model, client, settings.gemini_model)
    except RuntimeError as exc:
        logger.error("%s", exc)
        await client.aio.aclose()
        raise SystemExit(1) from None

    application = Application.builder().token(settings.bot_token).build()
    application.bot_data["settings"] = settings
    application.bot_data["gemini_client"] = client
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(
        MessageHandler(filters.PHOTO | filters.Document.ALL, handle_image)
    )
    application.add_error_handler(handle_unexpected_error)

    try:
        await application.initialize()
        try:
            await application.bot.get_me()
        except TelegramError as exc:
            logger.error("Telegram bot authentication failed (%s).", type(exc).__name__)
            raise SystemExit(
                "Telegram Bot Token نامعتبر است یا اتصال به تلگرام برقرار نشد؛ "
                "BOT_TOKEN و اینترنت را بررسی کنید."
            ) from None
        logger.info("Bot is running with the configured Gemini model.")
        await application.start()
        await application.updater.start_polling()
        try:
            await asyncio.Event().wait()
        finally:
            await application.updater.stop()
            await application.stop()
    finally:
        await application.shutdown()
        await client.aio.aclose()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Bot stopped by user.")
