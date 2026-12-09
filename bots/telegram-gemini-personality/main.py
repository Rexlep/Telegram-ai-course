from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sqlite3
import tempfile
import unittest
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import httpx
from dotenv import load_dotenv
from google import genai
from google.genai import errors, types
from telegram import Update
from telegram.error import (
    BadRequest,
    Forbidden,
    NetworkError,
    RetryAfter,
    TelegramError,
    TimedOut,
)
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

LOGGER = logging.getLogger(__name__)
MAX_HISTORY_MESSAGES = 20
MAX_TELEGRAM_MESSAGE_LENGTH = 4000
GEMINI_TIMEOUT_SECONDS = 60
DATABASE_PATH = Path(__file__).resolve().with_name("bot_memory.sqlite3")

PERSONALITIES: dict[str, dict[str, str]] = {
    "assistant": {
        "name": "دستیار هوشمند",
        "summary": "فارسی‌زبان، دوستانه، حرفه‌ای و صمیمی؛ دقیق و روشن.",
        "system_instruction": (
            "نام تو «جارویس» است. زبان اصلی پاسخ‌هایت فارسی باشد؛ اگر کاربر "
            "به زبان دیگری درخواست کرد، متناسب با درخواست او پاسخ بده. لحن تو "
            "دوستانه، حرفه‌ای و صمیمی است. پاسخ‌ها را واضح، دقیق و قابل فهم بنویس. "
            "در پاسخ‌های آموزشی از مثال مناسب استفاده کن. پاسخ را بی‌دلیل طولانی "
            "نکن، مگر اینکه کاربر توضیح کامل بخواهد. اگر پاسخ را نمی‌دانی یا "
            "اطمینان نداری، صادقانه بگو و عدم قطعیت را روشن کن. هیچ واقعیت، نقل‌قول، "
            "منبع یا ارجاعی را جعل نکن."
        ),
    },
}
DEFAULT_PERSONALITY = "assistant"


class SessionStore:
    """Persist each user's bounded conversation history in a local SQLite file."""

    def __init__(self, database_path: Path = DATABASE_PATH) -> None:
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.database_path, timeout=10)) as connection:
            with connection:
                connection.execute("PRAGMA journal_mode=WAL")
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS conversation_messages (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL,
                        role TEXT NOT NULL CHECK (role IN ('user', 'model')),
                        content TEXT NOT NULL,
                        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_conversation_user_id
                    ON conversation_messages (user_id, id)
                    """
                )

    def get_history(self, user_id: int) -> list[types.Content]:
        with closing(sqlite3.connect(self.database_path, timeout=10)) as connection:
            rows = connection.execute(
                """
                SELECT role, content
                FROM conversation_messages
                WHERE user_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (user_id, MAX_HISTORY_MESSAGES),
            ).fetchall()
        return [
            types.Content(role=role, parts=[types.Part.from_text(text=content)])
            for role, content in reversed(rows)
        ]

    def save_exchange(self, user_id: int, user_text: str, answer: str) -> None:
        with closing(sqlite3.connect(self.database_path, timeout=10)) as connection:
            with connection:
                connection.executemany(
                    """
                    INSERT INTO conversation_messages (user_id, role, content)
                    VALUES (?, ?, ?)
                    """,
                    (
                        (user_id, "user", user_text),
                        (user_id, "model", answer),
                    ),
                )
                connection.execute(
                    """
                    DELETE FROM conversation_messages
                    WHERE user_id = ?
                      AND id NOT IN (
                          SELECT id
                          FROM conversation_messages
                          WHERE user_id = ?
                          ORDER BY id DESC
                          LIMIT ?
                      )
                    """,
                    (user_id, user_id, MAX_HISTORY_MESSAGES),
                )

    def reset(self, user_id: int) -> None:
        with closing(sqlite3.connect(self.database_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    "DELETE FROM conversation_messages WHERE user_id = ?",
                    (user_id,),
                )


def split_message(text: str) -> list[str]:
    return [
        text[index : index + MAX_TELEGRAM_MESSAGE_LENGTH]
        for index in range(0, len(text), MAX_TELEGRAM_MESSAGE_LENGTH)
    ] or [""]


def personality_config(personality_id: str = DEFAULT_PERSONALITY) -> types.GenerateContentConfig:
    personality = PERSONALITIES[personality_id]
    return types.GenerateContentConfig(
        system_instruction=personality["system_instruction"]
    )


async def generate_answer(
    client: genai.Client,
    model: str,
    history: list[types.Content],
    user_text: str,
    personality_id: str | None = DEFAULT_PERSONALITY,
) -> str:
    contents = history + [
        types.Content(role="user", parts=[types.Part.from_text(text=user_text)])
    ]
    config = personality_config(personality_id) if personality_id else None
    try:
        response = await asyncio.wait_for(
            client.aio.models.generate_content(
                model=model,
                contents=contents,
                config=config,
            ),
            timeout=GEMINI_TIMEOUT_SECONDS,
        )
    except (
        errors.APIError,
        httpx.HTTPError,
        asyncio.TimeoutError,
        TimeoutError,
    ):
        raise
    except Exception as error:
        raise UnexpectedGeminiError from error
    answer = response.text
    if answer is None or not answer.strip():
        raise EmptyGeminiResponse
    return answer.strip()


class EmptyGeminiResponse(Exception):
    pass


class UnexpectedGeminiError(Exception):
    pass


def gemini_error_message(error: Exception) -> str:
    if isinstance(error, EmptyGeminiResponse):
        return "Gemini پاسخ خالی برگرداند. لطفاً دوباره تلاش کن."
    if isinstance(error, UnexpectedGeminiError):
        return "هنگام ارتباط با Gemini خطای پیش‌بینی‌نشده‌ای رخ داد. لطفاً دوباره تلاش کن."
    if isinstance(error, (asyncio.TimeoutError, TimeoutError, httpx.TimeoutException)):
        return "پاسخ Gemini بیش از حد طول کشید. لطفاً کمی بعد دوباره تلاش کن."
    if isinstance(error, errors.APIError):
        code = getattr(error, "code", None)
        details = str(error).lower()
        if (
            code in (401, 403)
            or "api_key_invalid" in details
            or "invalid api key" in details
            or "api key not valid" in details
        ):
            return "کلید Gemini نامعتبر است یا اجازهٔ دسترسی ندارد. تنظیم GEMINI_API_KEY را بررسی کن."
        if code == 429:
            return "سهمیه یا محدودیت درخواست Gemini پر شده است. کمی بعد دوباره تلاش کن."
        if code == 404:
            return "مدل یا نشانی سرویس Gemini پیدا نشد؛ مقدار GEMINI_MODEL را بررسی کن."
        if code == 400:
            return "درخواست Gemini معتبر نبود؛ مدل و متن ورودی را بررسی کن."
        if isinstance(code, int) and code >= 500:
            return "سرویس Gemini موقتاً در دسترس نیست. کمی بعد دوباره تلاش کن."
        return "Gemini نتوانست درخواست را پردازش کند. تنظیمات و دسترسی API را بررسی کن."
    if isinstance(error, httpx.HTTPError):
        return "ارتباط با Gemini برقرار نشد. اتصال اینترنت را بررسی و دوباره تلاش کن."
    return "هنگام ارتباط با Gemini خطای پیش‌بینی‌نشده‌ای رخ داد. لطفاً دوباره تلاش کن."


def log_telegram_error(action: str, error: TelegramError) -> None:
    if isinstance(error, RetryAfter):
        LOGGER.warning(
            "Telegram rate limit blocked %s; retry after %s seconds.",
            action,
            error.retry_after,
        )
    elif isinstance(error, Forbidden):
        LOGGER.warning("Telegram denied permission to %s.", action)
    elif isinstance(error, BadRequest):
        LOGGER.warning("Telegram rejected the request to %s.", action)
    elif isinstance(error, (TimedOut, NetworkError)):
        LOGGER.warning("Telegram connection failed while trying to %s.", action)
    else:
        LOGGER.warning(
            "Telegram error while trying to %s (%s).",
            action,
            type(error).__name__,
        )


async def send_long_reply(
    message: Any,
    text: str,
    thinking_message: Any | None = None,
) -> None:
    chunks = split_message(text)
    next_chunk = 0
    if thinking_message is not None:
        try:
            await thinking_message.edit_text(chunks[0])
            next_chunk = 1
        except TelegramError as error:
            log_telegram_error("update the temporary message", error)
            try:
                await thinking_message.delete()
            except TelegramError as delete_error:
                log_telegram_error("remove the temporary message", delete_error)
    for chunk in chunks[next_chunk:]:
        try:
            await message.reply_text(chunk)
        except TelegramError as error:
            log_telegram_error("send a reply", error)
            break


async def safe_reply(message: Any, text: str) -> None:
    try:
        await send_long_reply(message, text)
    except TelegramError as error:
        log_telegram_error("send a command response", error)


def get_app_data(context: ContextTypes.DEFAULT_TYPE) -> dict[str, Any]:
    return context.application.bot_data


async def start_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    del context
    if update.effective_message is not None:
        await safe_reply(
            update.effective_message,
            "سلام! من دستیار هوشمند هستم؛ یک دستیار فارسی‌زبان با لحنی دوستانه "
            "و حرفه‌ای که با Gemini پاسخ می‌دهد. پیام متنی‌ات را بفرست تا کمک کنم.\n\n"
            "برای دیدن راهنما /help را بزن.",
        )


async def help_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    del context
    if update.effective_message is not None:
        await safe_reply(
            update.effective_message,
            "راهنمای ربات:\n"
            "/start — معرفی دستیار\n"
            "/help — نمایش این راهنما\n"
            "/reset — پاک کردن حافظهٔ ذخیره‌شدهٔ گفت‌وگوی خودت\n"
            "/personality — نمایش خلاصهٔ شخصیت فعال\n"
            "/compare <سؤال> — مقایسهٔ پاسخ با شخصیت و بدون دستورالعمل شخصیتی\n\n"
            "تاریخچهٔ اخیر هر کاربر به‌صورت محلی در SQLite ذخیره می‌شود و پس از "
            "راه‌اندازی دوبارهٔ ربات باقی می‌ماند. هر پیام متنی معمولی برای Gemini "
            "فرستاده می‌شود. نتیجهٔ /compare فقط یک آزمایش است و ذخیره نمی‌شود.",
        )


async def reset_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    if update.effective_user is None or update.effective_message is None:
        return
    data = get_app_data(context)
    user_id = update.effective_user.id
    try:
        async with data["user_locks"][user_id]:
            await asyncio.to_thread(data["sessions"].reset, user_id)
    except sqlite3.Error as error:
        LOGGER.warning(
            "Could not clear stored conversation (%s).", type(error).__name__
        )
        await safe_reply(
            update.effective_message,
            "حافظه پاک نشد؛ هنگام دسترسی به پایگاه داده خطایی رخ داد.",
        )
        return
    await safe_reply(
        update.effective_message,
        "حافظهٔ گفت‌وگوی تو پاک شد. شخصیت و دستورالعمل دستیار همچنان فعال هستند.",
    )


async def personality_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    del context
    if update.effective_message is None:
        return
    personality = PERSONALITIES[DEFAULT_PERSONALITY]
    await safe_reply(
        update.effective_message,
        f"شخصیت فعال: {personality['name']}\n{personality['summary']}\n"
        "در پاسخ‌های آموزشی مثال می‌آورم، پاسخ را بی‌دلیل طولانی نمی‌کنم و "
        "اگر چیزی را ندانم، صادقانه می‌گویم.",
    )


async def compare_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    if update.effective_user is None or update.effective_message is None:
        return
    question = " ".join(context.args).strip()
    if not question:
        await safe_reply(
            update.effective_message,
            "روش استفاده: /compare <سؤال>\nنمونه: /compare چرا آسمان آبی است؟",
        )
        return

    data = get_app_data(context)
    user_id = update.effective_user.id
    try:
        async with data["user_locks"][user_id]:
            history = await asyncio.to_thread(
                data["sessions"].get_history, user_id
            )
    except sqlite3.Error as error:
        LOGGER.warning(
            "Could not read stored conversation (%s).", type(error).__name__
        )
        await safe_reply(
            update.effective_message,
            "حافظهٔ مکالمه قابل خواندن نیست؛ پایگاه داده را بررسی کن.",
        )
        return

    try:
        thinking = await update.effective_message.reply_text("دارم فکر می‌کنم... 🤔")
    except TelegramError as error:
        log_telegram_error("send the temporary message", error)
        return

    try:
        client = data["gemini_client"]
        model = data["gemini_model"]
        with_personality = await generate_answer(
            client, model, history, question, DEFAULT_PERSONALITY
        )
        without_personality = await generate_answer(
            client, model, history, question, personality_id=None
        )
        result = (
            f"🧪 مقایسهٔ پاسخ به یک سؤال\n\n"
            f"با شخصیت «{PERSONALITIES[DEFAULT_PERSONALITY]['name']}»:\n"
            f"{with_personality}\n\n"
            f"بدون دستورالعمل شخصیتی اختصاصی:\n{without_personality}\n\n"
            "این مقایسه تاریخچه را تغییر نمی‌دهد."
        )
    except (
        errors.APIError,
        httpx.HTTPError,
        asyncio.TimeoutError,
        TimeoutError,
        EmptyGeminiResponse,
        UnexpectedGeminiError,
    ) as error:
        LOGGER.warning("Gemini comparison failed (%s).", type(error).__name__)
        result = gemini_error_message(error)

    await send_long_reply(update.effective_message, result, thinking)


async def text_message(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    if (
        update.effective_user is None
        or update.effective_message is None
        or update.effective_message.text is None
    ):
        return
    data = get_app_data(context)
    user_id = update.effective_user.id
    try:
        thinking = await update.effective_message.reply_text("دارم فکر می‌کنم... 🤔")
    except TelegramError as error:
        log_telegram_error("send the temporary message", error)
        return

    async with data["user_locks"][user_id]:
        try:
            history = await asyncio.to_thread(
                data["sessions"].get_history, user_id
            )
        except sqlite3.Error as error:
            LOGGER.warning(
                "Could not read stored conversation (%s).", type(error).__name__
            )
            answer = "حافظهٔ مکالمه قابل خواندن نیست؛ پایگاه داده را بررسی کن."
        else:
            try:
                answer = await generate_answer(
                    data["gemini_client"],
                    data["gemini_model"],
                    history,
                    update.effective_message.text,
                )
            except (
                errors.APIError,
                httpx.HTTPError,
                asyncio.TimeoutError,
                TimeoutError,
                EmptyGeminiResponse,
                UnexpectedGeminiError,
            ) as error:
                LOGGER.warning("Gemini request failed (%s).", type(error).__name__)
                answer = gemini_error_message(error)
            else:
                try:
                    await asyncio.to_thread(
                        data["sessions"].save_exchange,
                        user_id,
                        update.effective_message.text,
                        answer,
                    )
                except sqlite3.Error as error:
                    LOGGER.warning(
                        "Could not save conversation (%s).", type(error).__name__
                    )
                    answer = (
                        f"{answer}\n\n"
                        "⚠️ پاسخ آماده شد، اما در حافظهٔ محلی ذخیره نشد."
                    )

    await send_long_reply(update.effective_message, answer, thinking)


async def close_gemini(application: Application) -> None:
    await application.bot_data["gemini_client"].aio.aclose()


async def unhandled_error_handler(
    update: object, context: ContextTypes.DEFAULT_TYPE
) -> None:
    error = context.error
    if error is None:
        return
    LOGGER.error("Unhandled bot error (%s).", type(error).__name__)

    message = getattr(update, "effective_message", None)
    if message is None:
        return
    try:
        await message.reply_text(
            "در پردازش درخواست خطایی رخ داد. لطفاً دوباره تلاش کن."
        )
    except TelegramError as telegram_error:
        log_telegram_error("report an unexpected bot error", telegram_error)


def build_application(
    bot_token: str,
    gemini_client: genai.Client,
    database_path: Path = DATABASE_PATH,
) -> Application:
    application = (
        Application.builder()
        .token(bot_token)
        .post_shutdown(close_gemini)
        .build()
    )
    application.bot_data["gemini_client"] = gemini_client
    application.bot_data["gemini_model"] = os.getenv(
        "GEMINI_MODEL", "gemini-2.5-flash"
    )
    application.bot_data["sessions"] = SessionStore(database_path)
    application.bot_data["user_locks"] = defaultdict(asyncio.Lock)
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("reset", reset_command))
    application.add_handler(CommandHandler("personality", personality_command))
    application.add_handler(CommandHandler("compare", compare_command))
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, text_message)
    )
    application.add_error_handler(unhandled_error_handler)
    return application


class LocalSelfTests(unittest.TestCase):
    def test_personality_has_system_instruction(self) -> None:
        config = personality_config()
        self.assertIn("جارویس", config.system_instruction)
        self.assertIn("فارسی", config.system_instruction)
        self.assertIn("جعل نکن", config.system_instruction)

    def test_user_sessions_are_independent_and_reset_keeps_personality(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            database_path = Path(temp_dir) / "memory.sqlite3"
            sessions = SessionStore(database_path)
            sessions.save_exchange(101, "سلام", "پاسخ اول")
            sessions.save_exchange(202, "درود", "پاسخ دوم")

            restarted_sessions = SessionStore(database_path)
            self.assertEqual(len(restarted_sessions.get_history(101)), 2)
            self.assertEqual(len(restarted_sessions.get_history(202)), 2)
            restarted_sessions.reset(101)

            after_reset = SessionStore(database_path)
            self.assertEqual(after_reset.get_history(101), [])
            self.assertEqual(len(after_reset.get_history(202)), 2)
            self.assertEqual(
                personality_config().system_instruction,
                PERSONALITIES["assistant"]["system_instruction"],
            )

    def test_commands_are_registered(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            client = SimpleNamespace(aio=SimpleNamespace(aclose=AsyncMock()))
            application = build_application(
                "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghi",
                client,
                Path(temp_dir) / "memory.sqlite3",
            )
            registered = {
                command
                for handler in application.handlers[0]
                if isinstance(handler, CommandHandler)
                for command in handler.commands
            }
            self.assertTrue(
                {"start", "help", "reset", "personality", "compare"}.issubset(
                    registered
                )
            )
            self.assertIn(unhandled_error_handler, application.error_handlers)

    def test_start_help_personality_and_reset_handlers(self) -> None:
        async def exercise_commands(database_path: Path) -> None:
            sessions = SessionStore(database_path)
            sessions.save_exchange(101, "پرسش", "پاسخ")
            reply = AsyncMock()
            message = type("Message", (), {"reply_text": reply})()
            user = type("User", (), {"id": 101})()
            update = type(
                "Update",
                (),
                {"effective_message": message, "effective_user": user},
            )()
            data: dict[str, Any] = {
                "sessions": sessions,
                "user_locks": defaultdict(asyncio.Lock),
            }
            context = type(
                "Context",
                (),
                {"application": type("Application", (), {"bot_data": data})()},
            )()

            await start_command(update, context)
            self.assertIn("دستیار هوشمند", reply.await_args.args[0])
            await help_command(update, context)
            self.assertIn("/compare", reply.await_args.args[0])
            await personality_command(update, context)
            self.assertIn("شخصیت فعال", reply.await_args.args[0])
            await reset_command(update, context)
            self.assertEqual(sessions.get_history(101), [])
            self.assertIn("شخصیت", reply.await_args.args[0])

        with tempfile.TemporaryDirectory() as temp_dir:
            asyncio.run(
                exercise_commands(Path(temp_dir) / "memory.sqlite3")
            )

    def test_text_messages_keep_personality_and_isolate_user_history(self) -> None:
        async def exercise_messages(database_path: Path) -> None:
            sessions = SessionStore(database_path)
            calls: list[dict[str, Any]] = []

            async def fake_generate_content(**kwargs: Any) -> Any:
                calls.append(kwargs)
                return SimpleNamespace(text="آزمون پاسخ")

            client = SimpleNamespace(
                aio=SimpleNamespace(
                    models=SimpleNamespace(generate_content=fake_generate_content)
                )
            )
            data: dict[str, Any] = {
                "sessions": sessions,
                "user_locks": defaultdict(asyncio.Lock),
                "gemini_client": client,
                "gemini_model": "gemini-2.5-flash",
            }
            context = type(
                "Context",
                (),
                {"application": type("Application", (), {"bot_data": data})()},
            )()

            async def send_text(user_id: int, text: str) -> None:
                thinking = type(
                    "ThinkingMessage",
                    (),
                    {"edit_text": AsyncMock(), "delete": AsyncMock()},
                )()
                message = type(
                    "Message",
                    (),
                    {
                        "text": text,
                        "reply_text": AsyncMock(return_value=thinking),
                    },
                )()
                update = type(
                    "Update",
                    (),
                    {
                        "effective_message": message,
                        "effective_user": type("User", (), {"id": user_id})(),
                    },
                )()
                await text_message(update, context)

            await send_text(101, "پرسش اول")
            await send_text(101, "پرسش دوم")
            await send_text(202, "پرسش کاربر دوم")
            self.assertEqual(len(calls[0]["contents"]), 1)
            self.assertEqual(len(calls[1]["contents"]), 3)
            self.assertEqual(len(calls[2]["contents"]), 1)
            self.assertEqual(
                calls[0]["config"].system_instruction,
                PERSONALITIES["assistant"]["system_instruction"],
            )
            self.assertEqual(len(sessions.get_history(101)), 4)
            self.assertEqual(len(sessions.get_history(202)), 2)

            for index in range(10):
                await send_text(101, f"پرسش تکمیلی {index}")
            self.assertEqual(
                len(sessions.get_history(101)), MAX_HISTORY_MESSAGES
            )
            self.assertEqual(
                len(SessionStore(database_path).get_history(101)),
                MAX_HISTORY_MESSAGES,
            )

        with tempfile.TemporaryDirectory() as temp_dir:
            asyncio.run(
                exercise_messages(Path(temp_dir) / "memory.sqlite3")
            )

    def test_compare_uses_and_omits_personality_without_changing_history(self) -> None:
        async def exercise_comparison(database_path: Path) -> None:
            sessions = SessionStore(database_path)
            sessions.save_exchange(101, "پرسش پیشین", "پاسخ قبلی")
            existing = sessions.get_history(101)
            calls: list[dict[str, Any]] = []

            async def fake_generate_content(**kwargs: Any) -> Any:
                calls.append(kwargs)
                return SimpleNamespace(text=f"پاسخ {len(calls)}")

            client = SimpleNamespace(
                aio=SimpleNamespace(
                    models=SimpleNamespace(generate_content=fake_generate_content)
                )
            )
            data: dict[str, Any] = {
                "sessions": sessions,
                "user_locks": defaultdict(asyncio.Lock),
                "gemini_client": client,
                "gemini_model": "gemini-2.5-flash",
            }
            thinking = type(
                "ThinkingMessage",
                (),
                {"edit_text": AsyncMock(), "delete": AsyncMock()},
            )()
            message = type(
                "Message",
                (),
                {"reply_text": AsyncMock(return_value=thinking)},
            )()
            update = type(
                "Update",
                (),
                {
                    "effective_message": message,
                    "effective_user": type("User", (), {"id": 101})(),
                },
            )()
            context = type(
                "Context",
                (),
                {
                    "application": type("Application", (), {"bot_data": data})(),
                    "args": ["یک", "سؤال"],
                },
            )()

            await compare_command(update, context)

            self.assertEqual(
                calls[0]["config"].system_instruction,
                PERSONALITIES["assistant"]["system_instruction"],
            )
            self.assertIsNone(calls[1]["config"])
            self.assertEqual(calls[0]["contents"], calls[1]["contents"])
            self.assertEqual(sessions.get_history(101), existing)
            self.assertIn(
                "بدون دستورالعمل شخصیتی اختصاصی",
                thinking.edit_text.await_args.args[0],
            )

        with tempfile.TemporaryDirectory() as temp_dir:
            asyncio.run(
                exercise_comparison(Path(temp_dir) / "memory.sqlite3")
            )

    def test_message_splitting_respects_telegram_limit(self) -> None:
        chunks = split_message("x" * (MAX_TELEGRAM_MESSAGE_LENGTH + 1))
        self.assertEqual([len(chunk) for chunk in chunks], [4000, 1])

    def test_gemini_errors_are_mapped_to_safe_messages(self) -> None:
        invalid_key = errors.ClientError(
            400,
            {"error": {"message": "API key not valid: private-test-value"}},
        )
        rate_limit = errors.ClientError(
            429,
            {"error": {"message": "Rate limit reached"}},
        )

        self.assertIn("کلید Gemini", gemini_error_message(invalid_key))
        self.assertIn("محدودیت", gemini_error_message(rate_limit))
        self.assertIn("طول", gemini_error_message(httpx.ReadTimeout("timeout")))
        self.assertIn("اتصال", gemini_error_message(httpx.ConnectError("offline")))
        self.assertNotIn("private-test-value", gemini_error_message(invalid_key))

    def test_unhandled_error_handler_reports_safely(self) -> None:
        async def exercise_error_handler() -> None:
            reply = AsyncMock()
            update = SimpleNamespace(
                effective_message=SimpleNamespace(reply_text=reply)
            )
            context = SimpleNamespace(
                error=RuntimeError("GEMINI_API_KEY=private-test-value")
            )

            await unhandled_error_handler(update, context)

            reply.assert_awaited_once()
            self.assertNotIn("private-test-value", reply.await_args.args[0])

        with self.assertLogs(LOGGER, level="ERROR") as captured:
            asyncio.run(exercise_error_handler())
        self.assertNotIn("private-test-value", "\n".join(captured.output))


def run_self_tests() -> int:
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(LocalSelfTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


def main() -> None:
    parser = argparse.ArgumentParser(description="Telegram Gemini personality bot")
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Run offline checks without connecting to Telegram or Gemini",
    )
    arguments = parser.parse_args()
    if arguments.self_test:
        raise SystemExit(run_self_tests())

    load_dotenv()
    bot_token = os.getenv("BOT_TOKEN", "").strip()
    gemini_api_key = os.getenv("GEMINI_API_KEY", "").strip()
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    if not bot_token or bot_token == "YOUR_TELEGRAM_BOT_TOKEN":
        parser.error("BOT_TOKEN is missing; set it in the .env file.")
    if not gemini_api_key or gemini_api_key == "YOUR_GEMINI_API_KEY":
        parser.error("GEMINI_API_KEY is missing; set it in the .env file.")
    if not model:
        parser.error("GEMINI_MODEL must not be empty.")

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        client = genai.Client(api_key=gemini_api_key)
    except (ValueError, errors.APIError, httpx.HTTPError) as error:
        LOGGER.error("Gemini client initialization failed (%s).", type(error).__name__)
        parser.error("Gemini client could not be initialized; check API configuration.")
    try:
        application = build_application(bot_token, client)
    except (sqlite3.Error, OSError, TelegramError) as error:
        LOGGER.error("Bot setup failed (%s).", type(error).__name__)
        parser.error("Bot setup failed; check the Telegram token and local database.")
    application.bot_data["gemini_model"] = model
    LOGGER.info("Starting the Telegram bot.")
    try:
        application.run_polling()
    except (TelegramError, httpx.HTTPError, OSError) as error:
        LOGGER.error("Bot polling stopped (%s).", type(error).__name__)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
