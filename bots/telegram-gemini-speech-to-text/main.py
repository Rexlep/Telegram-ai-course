import asyncio
import logging
import math
import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from telegram import Message, Update
from telegram.error import InvalidToken, NetworkError, TelegramError, TimedOut
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters


BASE_DIR = Path(__file__).resolve().parent
TEMP_DIR = BASE_DIR / "temp"
START_TEXT = (
    "سلام! 🎙\n\n"
    "به ربات تبدیل گفتار به متن خوش آمدید.\n\n"
    "یک پیام صوتی (Voice) یا فایل صوتی برای من ارسال کن تا با کمک هوش مصنوعی "
    "Gemini آن را به متن تبدیل کنم.\n\n"
    "من می‌توانم گفتار فارسی و زبان‌های دیگر را در صورت پشتیبانی مدل تشخیص بدهم."
)
HELP_TEXT = (
    "📚 راهنمای ربات\n\n"
    "🎙 یک پیام صوتی ارسال کن.\n"
    "🎵 یک فایل صوتی ارسال کن.\n"
    "📝 متن گفتار با کمک Gemini استخراج می‌شود.\n\n"
    "/start - شروع ربات\n"
    "/help - راهنما"
)
PROCESSING_TEXT = (
    "🎧 فایل صوتی دریافت شد.\n\n"
    "در حال تبدیل گفتار به متن با Gemini هستم...\n"
    "لطفاً منتظر بمانید."
)
TRANSCRIPTION_PROMPT = """محتوای صوتی ارائه‌شده را به‌طور دقیق به متن تبدیل کن.

قوانین:

1. متن را به همان زبانی که گوینده صحبت کرده بنویس.
2. کلمات و جملات را تا حد امکان دقیق پیاده‌سازی کن.
3. متن را خلاصه نکن.
4. توضیح اضافی درباره محتوای صوتی ننویس.
5. اگر بخشی از صدا نامفهوم است، آن قسمت را با [نامفهوم] مشخص کن.
6. علائم نگارشی مناسب را اضافه کن.
7. فقط متن پیاده‌سازی‌شده را برگردان."""

SUPPORTED_MIME_TYPES = {
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/wave": ".wav",
    "audio/aiff": ".aiff",
    "audio/x-aiff": ".aiff",
    "audio/aac": ".aac",
    "audio/mp4": ".m4a",
    "audio/ogg": ".ogg",
    "application/ogg": ".ogg",
    "audio/flac": ".flac",
    "audio/x-flac": ".flac",
}
SUPPORTED_EXTENSIONS = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".wave": "audio/wav",
    ".aiff": "audio/aiff",
    ".aif": "audio/aiff",
    ".aac": "audio/aac",
    ".m4a": "audio/mp4",
    ".mp4": "audio/mp4",
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".opus": "audio/ogg",
    ".flac": "audio/flac",
}
TELEGRAM_MESSAGE_LIMIT = 4096
LOGGER = logging.getLogger("speech_to_text_bot")


@dataclass(frozen=True)
class Settings:
    bot_token: str
    gemini_api_key: str
    gemini_model: str
    max_audio_bytes: int


class UserFacingError(Exception):
    pass


def load_settings() -> Settings:
    load_dotenv(BASE_DIR / ".env")

    bot_token = os.getenv("BOT_TOKEN", "").strip()
    gemini_api_key = os.getenv("GEMINI_API_KEY", "").strip()
    gemini_model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    max_audio_value = os.getenv("MAX_AUDIO_MB", "10").strip()

    if not bot_token or bot_token == "YOUR_TELEGRAM_BOT_TOKEN":
        raise ValueError("Set BOT_TOKEN in the project's .env file.")
    if not gemini_api_key or gemini_api_key == "YOUR_GEMINI_API_KEY":
        raise ValueError("Set GEMINI_API_KEY in the project's .env file.")
    if not gemini_model:
        raise ValueError("GEMINI_MODEL must not be empty.")

    try:
        max_audio_mb = float(max_audio_value)
    except ValueError as exc:
        raise ValueError("MAX_AUDIO_MB must be a positive number.") from exc
    if not math.isfinite(max_audio_mb) or max_audio_mb <= 0:
        raise ValueError("MAX_AUDIO_MB must be a positive number.")

    return Settings(
        bot_token=bot_token,
        gemini_api_key=gemini_api_key,
        gemini_model=gemini_model,
        max_audio_bytes=int(max_audio_mb * 1024 * 1024),
    )


def format_file_size(size_bytes: int) -> str:
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes / (1024 * 1024):.2f} MB"


def format_duration(duration_seconds: Optional[int]) -> Optional[str]:
    if duration_seconds is None:
        return None
    minutes, seconds = divmod(duration_seconds, 60)
    return f"{minutes}:{seconds:02d}"


def get_audio_mime_type(media, remote_file_path: Optional[str], is_voice: bool):
    filename = getattr(media, "file_name", None)
    candidates = [filename, remote_file_path]

    for candidate in candidates:
        if candidate:
            extension = Path(candidate).suffix.lower()
            if extension in SUPPORTED_EXTENSIONS:
                return SUPPORTED_EXTENSIONS[extension]

    declared_mime = (getattr(media, "mime_type", None) or "").lower().split(";", 1)[0]
    mime_aliases = {
        "audio/mp3": "audio/mpeg",
        "audio/x-wav": "audio/wav",
        "audio/wave": "audio/wav",
        "audio/x-aiff": "audio/aiff",
        "audio/x-m4a": "audio/mp4",
        "application/ogg": "audio/ogg",
        "audio/x-flac": "audio/flac",
    }
    normalized_mime = mime_aliases.get(declared_mime, declared_mime)
    if normalized_mime in SUPPORTED_MIME_TYPES:
        return normalized_mime

    if is_voice and not declared_mime:
        return "audio/ogg"
    return None


def split_text(text: str, max_length: int):
    remaining = text.strip()
    while remaining:
        if len(remaining) <= max_length:
            yield remaining
            break
        split_at = remaining.rfind(" ", 0, max_length + 1)
        if split_at <= 0:
            split_at = max_length
        yield remaining[:split_at].rstrip()
        remaining = remaining[split_at:].lstrip()


async def start_command(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message:
        await update.effective_message.reply_text(START_TEXT)


async def help_command(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message:
        await update.effective_message.reply_text(HELP_TEXT)


async def id_command(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    if not message:
        return
    user_id = update.effective_user.id if update.effective_user else "نامشخص"
    chat_id = update.effective_chat.id if update.effective_chat else "نامشخص"
    await message.reply_text(f"Telegram User ID: {user_id}\nChat ID: {chat_id}")


async def transcribe_audio(
    audio_path: Path, mime_type: str, settings: Settings
) -> str:
    audio_data = await asyncio.to_thread(audio_path.read_bytes)
    client = genai.Client(
        api_key=settings.gemini_api_key,
        http_options=types.HttpOptions(timeout=120_000),
    )
    async with client.aio as async_client:
        response = await async_client.models.generate_content(
            model=settings.gemini_model,
            contents=[
                TRANSCRIPTION_PROMPT,
                types.Part.from_bytes(data=audio_data, mime_type=mime_type),
            ],
        )
    return (response.text or "").strip()


def build_result_header(metadata_lines) -> str:
    details = "\n".join(metadata_lines)
    if details:
        return f"📝 متن استخراج‌شده از فایل صوتی:\n{details}\n\n"
    return "📝 متن استخراج‌شده از فایل صوتی:\n\n"


async def send_transcription(message: Message, transcript: str, metadata_lines) -> None:
    header = build_result_header(metadata_lines)
    available = TELEGRAM_MESSAGE_LIMIT - len(header)
    chunks = list(split_text(transcript, available))
    if not chunks:
        raise UserFacingError("متنی از فایل صوتی استخراج نشد.")
    await message.reply_text(header + chunks[0])
    for chunk in chunks[1:]:
        await message.reply_text(chunk)


async def safe_reply(message: Message, text: str) -> None:
    try:
        await message.reply_text(text)
    except TelegramError as exc:
        LOGGER.error("Could not send an error message to Telegram (%s).", type(exc).__name__)


async def handle_audio(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    if not message:
        return

    media = message.voice or message.audio
    if not media:
        return

    is_voice = message.voice is not None
    settings: Settings = context.application.bot_data["settings"]
    temp_path = None

    try:
        known_size = getattr(media, "file_size", None)
        if known_size is not None and known_size > settings.max_audio_bytes:
            raise UserFacingError(
                f"حجم فایل از سقف مجاز {format_file_size(settings.max_audio_bytes)} بیشتر است."
            )

        telegram_file = await context.bot.get_file(media.file_id)
        file_size = known_size or telegram_file.file_size
        if file_size is not None and file_size > settings.max_audio_bytes:
            raise UserFacingError(
                f"حجم فایل از سقف مجاز {format_file_size(settings.max_audio_bytes)} بیشتر است."
            )

        mime_type = get_audio_mime_type(media, telegram_file.file_path, is_voice)
        if not mime_type:
            raise UserFacingError(
                "فرمت این فایل پشتیبانی نمی‌شود. از MP3، WAV، AIFF، AAC، OGG یا FLAC استفاده کنید."
            )

        await message.reply_text(PROCESSING_TEXT)
        TEMP_DIR.mkdir(parents=True, exist_ok=True)
        temp_path = TEMP_DIR / f"{uuid.uuid4().hex}{SUPPORTED_MIME_TYPES[mime_type]}"
        await telegram_file.download_to_drive(custom_path=temp_path)

        actual_size = temp_path.stat().st_size
        if actual_size > settings.max_audio_bytes:
            raise UserFacingError(
                f"حجم فایل از سقف مجاز {format_file_size(settings.max_audio_bytes)} بیشتر است."
            )
        if actual_size == 0:
            raise UserFacingError("فایل صوتی خالی یا خراب است و قابل پردازش نیست.")

        try:
            transcript = await asyncio.wait_for(
                transcribe_audio(temp_path, mime_type, settings),
                timeout=150,
            )
        except asyncio.TimeoutError as exc:
            LOGGER.error("Gemini transcription timed out (%s).", type(exc).__name__)
            raise UserFacingError("پردازش صوت بیش از حد طول کشید. لطفاً دوباره تلاش کنید.") from exc
        except genai_errors.APIError as exc:
            code = getattr(exc, "code", None)
            LOGGER.error("Gemini API request failed (code=%s).", code)
            if code in (401, 403):
                raise UserFacingError("کلید Gemini معتبر نیست یا اجازه دسترسی ندارد.") from exc
            if code == 404:
                raise UserFacingError("مدل Gemini انتخاب‌شده در دسترس نیست.") from exc
            if code == 429:
                raise UserFacingError("محدودیت درخواست Gemini پر شده است. کمی بعد دوباره تلاش کنید.") from exc
            if code == 400:
                raise UserFacingError("فایل صوتی خراب یا برای پردازش Gemini نامعتبر است.") from exc
            if isinstance(code, int) and code >= 500:
                raise UserFacingError("سرویس Gemini موقتاً در دسترس نیست.") from exc
            raise UserFacingError("ارتباط با Gemini ناموفق بود. لطفاً بعداً دوباره تلاش کنید.") from exc
        except (TimeoutError, OSError) as exc:
            LOGGER.error("Gemini network request failed (%s).", type(exc).__name__)
            raise UserFacingError("ارتباط با Gemini برقرار نشد. اتصال اینترنت را بررسی کنید.") from exc

        if not transcript:
            raise UserFacingError("Gemini متنی از این فایل صوتی برنگرداند.")

        metadata_lines = [
            f"نوع پیام: {'Voice' if is_voice else 'Audio'}",
            f"حجم فایل: {format_file_size(actual_size)}",
        ]
        duration = format_duration(getattr(media, "duration", None))
        if duration:
            metadata_lines.append(f"مدت زمان: {duration}")
        filename = getattr(media, "file_name", None)
        if filename:
            metadata_lines.append(f"نام فایل: {filename}")

        await send_transcription(message, transcript, metadata_lines)
    except UserFacingError as exc:
        await safe_reply(message, str(exc))
    except (TimedOut, NetworkError) as exc:
        LOGGER.error("Telegram file operation failed (%s).", type(exc).__name__)
        await safe_reply(message, "دریافت فایل از تلگرام ناموفق بود. لطفاً دوباره تلاش کنید.")
    except TelegramError as exc:
        LOGGER.error("Telegram operation failed (%s).", type(exc).__name__)
        await safe_reply(message, "ارسال یا دریافت پیام با تلگرام ناموفق بود.")
    except OSError as exc:
        LOGGER.error("Temporary audio file operation failed (%s).", type(exc).__name__)
        await safe_reply(message, "ذخیره یا خواندن فایل صوتی ناموفق بود. لطفاً دوباره تلاش کنید.")
    except Exception as exc:
        LOGGER.error("Unexpected audio processing error (%s).", type(exc).__name__)
        await safe_reply(message, "در پردازش فایل صوتی خطایی رخ داد. لطفاً دوباره تلاش کنید.")
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError as exc:
                LOGGER.error("Could not remove temporary audio file (%s).", type(exc).__name__)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        settings = load_settings()
    except ValueError as exc:
        LOGGER.error("Configuration error: %s", exc)
        raise SystemExit(1) from exc

    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    application = Application.builder().token(settings.bot_token).build()
    application.bot_data["settings"] = settings
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("id", id_command))
    application.add_handler(
        MessageHandler(filters.VOICE | filters.AUDIO, handle_audio)
    )

    try:
        LOGGER.info("Starting Telegram speech-to-text bot.")
        application.run_polling(allowed_updates=Update.ALL_TYPES)
    except InvalidToken:
        LOGGER.error("Telegram rejected BOT_TOKEN. Check the value in .env.")
        raise SystemExit(1)
    except (TimedOut, NetworkError) as exc:
        LOGGER.error("Could not connect to Telegram (%s).", type(exc).__name__)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
