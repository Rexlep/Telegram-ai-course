import asyncio
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from dotenv import load_dotenv
from google import genai
from google.genai import errors, types
from telegram import Message, Update
from telegram.error import InvalidToken, NetworkError, TelegramError
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

TELEGRAM_MESSAGE_LIMIT = 4000
MAX_HISTORY_MESSAGES = 20
THINKING_MESSAGE = "در حال فکر کردن... 🤔"
EMPTY_RESPONSE = "پاسخی دریافت نکردم. لطفاً دوباره تلاش کن."

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

gemini_client: genai.Client | None = None
gemini_model = "gemini-2.5-flash"


@dataclass
class UserSession:
    history: list[types.Content] = field(default_factory=list)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


user_sessions: dict[int, UserSession] = {}


def get_session(user_id: int) -> UserSession:
    return user_sessions.setdefault(user_id, UserSession())


def load_configuration() -> tuple[str, str, str]:
    load_dotenv(Path(__file__).with_name(".env"))

    bot_token = os.getenv("BOT_TOKEN", "").strip()
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()

    missing = []
    if not bot_token or bot_token.startswith("YOUR_"):
        missing.append("BOT_TOKEN")
    if not api_key or api_key.startswith("YOUR_"):
        missing.append("GEMINI_API_KEY")

    if missing:
        names = " و ".join(missing)
        raise ValueError(
            f"مقدار معتبر {names} در فایل .env تنظیم نشده است. "
            "فایل .env.example را راهنما قرار بده."
        )

    if not model:
        model = "gemini-2.5-flash"
    return bot_token, api_key, model


def trim_history(history: list[types.Content]) -> list[types.Content]:
    bounded_history = history[-MAX_HISTORY_MESSAGES:]
    if bounded_history and bounded_history[0].role != "user":
        bounded_history = bounded_history[1:]
    return bounded_history


def _send_to_gemini(
    history: list[types.Content], message_text: str
) -> tuple[str | None, list[types.Content]]:
    if gemini_client is None:
        raise RuntimeError("Gemini client is not initialized")

    chat = gemini_client.chats.create(model=gemini_model, history=history)
    response = chat.send_message(message_text)
    return response.text, chat.get_history()


async def request_gemini(
    history: list[types.Content], message_text: str
) -> tuple[str | None, list[types.Content]]:
    return await asyncio.to_thread(_send_to_gemini, history, message_text)


def split_message(text: str, limit: int = TELEGRAM_MESSAGE_LIMIT) -> list[str]:
    remaining = text.strip()
    chunks = []

    while remaining:
        if len(remaining) <= limit:
            chunks.append(remaining)
            break

        split_at = remaining.rfind("\n", 0, limit + 1)
        if split_at < limit // 2:
            split_at = remaining.rfind(" ", 0, limit + 1)
        if split_at < limit // 2:
            split_at = limit

        chunk = remaining[:split_at].strip()
        if not chunk:
            chunk = remaining[:limit]
            split_at = limit
        chunks.append(chunk)
        remaining = remaining[split_at:].strip()

    return chunks


async def send_chunks(
    message: Message, thinking_message: Message | None, text: str
) -> None:
    chunks = split_message(text or EMPTY_RESPONSE)
    first_chunk_sent = False

    if thinking_message is not None:
        try:
            await thinking_message.edit_text(chunks[0])
            first_chunk_sent = True
        except TelegramError as error:
            logger.warning(
                "Could not update the thinking message (%s)", type(error).__name__
            )

    if not first_chunk_sent:
        try:
            await message.reply_text(chunks[0])
        except TelegramError as error:
            logger.error("Could not send a reply (%s)", type(error).__name__)
            return

    for chunk in chunks[1:]:
        try:
            await message.reply_text(chunk)
        except TelegramError as error:
            logger.error("Could not send a reply chunk (%s)", type(error).__name__)
            return


def gemini_error_message(error: errors.APIError) -> str:
    status_code = getattr(error, "code", None)
    error_message = str(getattr(error, "message", "")).casefold()

    if status_code in (401, 403) or (
        "api key" in error_message
        and ("invalid" in error_message or "not valid" in error_message)
    ):
        return "کلید Gemini معتبر نیست. مقدار GEMINI_API_KEY را در فایل .env بررسی کن."
    if status_code == 429:
        return "درخواست‌ها زیاد شده‌اند. لطفاً کمی بعد دوباره تلاش کن."
    if isinstance(status_code, int) and status_code >= 500:
        return "سرویس Gemini موقتاً در دسترس نیست. کمی بعد دوباره تلاش کن."
    return "در ارتباط با Gemini مشکلی پیش آمد. لطفاً دوباره تلاش کن."


async def start_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    if update.effective_message is not None:
        await reply_safely(
            update.effective_message,
            "سلام! 👋\n"
            "من دستیار هوشمند شما هستم که با Gemini کار می‌کنم.\n\n"
            "هر سؤالی داری بپرس تا با کمک هوش مصنوعی بهت پاسخ بدم.",
        )


async def help_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    if update.effective_message is not None:
        await reply_safely(
            update.effective_message,
            "راهنمای دستورات:\n"
            "/start شروع کار\n"
            "/help راهنما\n"
            "/reset پاک کردن حافظه مکالمه",
        )


async def reply_safely(message: Message, text: str) -> None:
    try:
        await message.reply_text(text)
    except TelegramError as error:
        logger.error("Could not send a Telegram message (%s)", type(error).__name__)


async def reset_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    message = update.effective_message
    if user is None or message is None:
        return

    session = get_session(user.id)
    async with session.lock:
        session.history.clear()
    await reply_safely(message, "حافظه‌ی مکالمه پاک شد. می‌توانیم از نو شروع کنیم!")


async def telegram_error_handler(
    update: object, context: ContextTypes.DEFAULT_TYPE
) -> None:
    error = context.error
    if isinstance(error, TelegramError):
        logger.error("Unhandled Telegram API error (%s)", type(error).__name__)
    elif error is not None:
        logger.error("Unhandled bot error (%s)", type(error).__name__)


async def handle_text_message(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    message = update.effective_message
    if user is None or message is None or not message.text:
        return

    message_text = message.text.strip()
    if not message_text or message_text.startswith("/"):
        return

    session = get_session(user.id)
    async with session.lock:
        thinking_message = None
        try:
            thinking_message = await message.reply_text(THINKING_MESSAGE)
        except TelegramError as error:
            logger.warning(
                "Could not send the thinking message (%s)", type(error).__name__
            )

        try:
            response_text, updated_history = await request_gemini(
                session.history, message_text
            )
        except errors.APIError as error:
            logger.warning(
                "Gemini API request failed (status=%s)", getattr(error, "code", None)
            )
            await send_chunks(message, thinking_message, gemini_error_message(error))
            return
        except httpx.TimeoutException:
            logger.warning("Gemini API request timed out")
            await send_chunks(
                message,
                thinking_message,
                "پاسخ‌گویی Gemini بیش از حد طول کشید. لطفاً دوباره تلاش کن.",
            )
            return
        except (httpx.HTTPError, TimeoutError) as error:
            logger.warning(
                "Gemini connection failed (%s)", type(error).__name__
            )
            await send_chunks(
                message,
                thinking_message,
                "اتصال به Gemini برقرار نشد. اتصال اینترنت را بررسی و دوباره تلاش کن.",
            )
            return
        except Exception as error:
            logger.error("Gemini request failed (%s)", type(error).__name__)
            await send_chunks(
                message,
                thinking_message,
                "هنگام دریافت پاسخ مشکلی پیش آمد. لطفاً دوباره تلاش کن.",
            )
            return

        if not response_text or not response_text.strip():
            logger.warning("Gemini returned an empty response")
            await send_chunks(message, thinking_message, EMPTY_RESPONSE)
            return

        session.history = trim_history(updated_history)
        await send_chunks(message, thinking_message, response_text)


async def validate_bot_token(application: Application) -> None:
    try:
        await application.bot.get_me()
    except InvalidToken:
        logger.error("Telegram rejected BOT_TOKEN; check the value in .env")
        raise
    except NetworkError as error:
        logger.error("Could not connect to Telegram (%s)", type(error).__name__)
        raise


def main() -> None:
    global gemini_client, gemini_model

    try:
        bot_token, api_key, gemini_model = load_configuration()
    except ValueError:
        print(
            "Configuration error: set valid BOT_TOKEN and GEMINI_API_KEY "
            "values in the .env file."
        )
        raise SystemExit(1) from None

    gemini_client = genai.Client(api_key=api_key)
    application = (
        Application.builder()
        .token(bot_token)
        .post_init(validate_bot_token)
        .build()
    )
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("reset", reset_command))
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_message)
    )
    application.add_error_handler(telegram_error_handler)

    try:
        application.run_polling()
    except InvalidToken:
        print("Error: Telegram rejected BOT_TOKEN. Check its value in .env.")
        raise SystemExit(1) from None
    except NetworkError as error:
        logger.error("Telegram connection failed (%s)", type(error).__name__)
        print("Error: Could not connect to Telegram. Check your internet connection.")
        raise SystemExit(1) from None
    finally:
        if gemini_client is not None:
            gemini_client.close()


if __name__ == "__main__":
    main()
