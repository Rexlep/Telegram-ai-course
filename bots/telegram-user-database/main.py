import asyncio
import logging
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from dotenv import load_dotenv
from telegram import (
    KeyboardButton,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    Update,
)
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)


BASE_DIR = Path(__file__).resolve().parent
DATABASE_PATH = BASE_DIR / "bot_database.db"
CHOOSING, DISPLAY_NAME, PHONE, BIO = range(4)

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def open_database() -> sqlite3.Connection:
    connection = sqlite3.connect(DATABASE_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 10000")
    return connection


@contextmanager
def database_connection() -> Iterator[sqlite3.Connection]:
    connection = open_database()
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_database() -> None:
    with database_connection() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                telegram_user_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT NOT NULL,
                last_name TEXT,
                registered_at TEXT NOT NULL,
                last_activity TEXT NOT NULL,
                display_name TEXT,
                phone_number TEXT,
                bio TEXT
            )
            """
        )


def register_user(user: Any) -> None:
    now = utc_now()
    with database_connection() as connection:
        connection.execute(
            """
            INSERT INTO users (
                telegram_user_id, username, first_name, last_name,
                registered_at, last_activity
            )
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(telegram_user_id) DO UPDATE SET
                username = excluded.username,
                first_name = excluded.first_name,
                last_name = excluded.last_name,
                last_activity = excluded.last_activity
            """,
            (
                user.id,
                user.username,
                user.first_name or "",
                user.last_name,
                now,
                now,
            ),
        )


def get_user(user_id: int) -> sqlite3.Row | None:
    with database_connection() as connection:
        return connection.execute(
            "SELECT * FROM users WHERE telegram_user_id = ?",
            (user_id,),
        ).fetchone()


def update_activity(user_id: int) -> bool:
    with database_connection() as connection:
        cursor = connection.execute(
            "UPDATE users SET last_activity = ? WHERE telegram_user_id = ?",
            (utc_now(), user_id),
        )
        return cursor.rowcount > 0


def update_profile_field(user_id: int, field: str, value: str) -> bool:
    allowed_fields = {"display_name", "phone_number", "bio"}
    if field not in allowed_fields:
        raise ValueError("Unsupported profile field")
    with database_connection() as connection:
        cursor = connection.execute(
            f"UPDATE users SET {field} = ?, last_activity = ? "
            "WHERE telegram_user_id = ?",
            (value, utc_now(), user_id),
        )
        return cursor.rowcount > 0


def get_user_stats() -> tuple[int, int, int, int]:
    now = datetime.now(timezone.utc)
    cutoffs = [
        (now - timedelta(hours=24)).isoformat(timespec="seconds"),
        (now - timedelta(days=7)).isoformat(timespec="seconds"),
        (now - timedelta(days=30)).isoformat(timespec="seconds"),
    ]
    with database_connection() as connection:
        total = connection.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        counts = [
            connection.execute(
                "SELECT COUNT(*) FROM users WHERE registered_at >= ?",
                (cutoff,),
            ).fetchone()[0]
            for cutoff in cutoffs
        ]
    return total, counts[0], counts[1], counts[2]


async def db_call(function, *args):
    return await asyncio.to_thread(function, *args)


async def database_error(update: Update) -> None:
    logger.exception("Database operation failed")
    if update.effective_message:
        await update.effective_message.reply_text(
            "خطایی هنگام دسترسی به پایگاه داده رخ داد. لطفاً کمی بعد دوباره تلاش کنید."
        )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if user is None or update.effective_message is None:
        return
    try:
        await db_call(register_user, user)
    except sqlite3.Error:
        await database_error(update)
        return
    await update.effective_message.reply_text(
        "سلام! اطلاعات اولیه شما ثبت یا به‌روزرسانی شد.\n"
        "برای دیدن پروفایل /profile و برای تکمیل یا ویرایش آن /edit را بزنید."
    )


async def profile(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if user is None or update.effective_message is None:
        return
    try:
        await db_call(update_activity, user.id)
        record = await db_call(get_user, user.id)
    except sqlite3.Error:
        await database_error(update)
        return
    if record is None:
        await update.effective_message.reply_text(
            "هنوز ثبت‌نام نکرده‌اید. ابتدا دستور /start را ارسال کنید."
        )
        return
    full_name = " ".join(
        part for part in (record["first_name"], record["last_name"]) if part
    )
    username = f"@{record['username']}" if record["username"] else "ثبت نشده"
    await update.effective_message.reply_text(
        "پروفایل شما\n"
        f"شناسه کاربر: {record['telegram_user_id']}\n"
        f"نام و نام خانوادگی: {full_name or 'ثبت نشده'}\n"
        f"نام کاربری: {username}\n"
        f"نام نمایشی: {record['display_name'] or 'ثبت نشده'}\n"
        f"توضیحات: {record['bio'] or 'ثبت نشده'}\n"
        f"تاریخ عضویت: {record['registered_at']}\n"
        f"آخرین فعالیت: {record['last_activity']}"
    )


async def edit_profile(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    user = update.effective_user
    message = update.effective_message
    if user is None or message is None:
        return ConversationHandler.END
    try:
        exists = await db_call(get_user, user.id)
        if exists is not None:
            await db_call(update_activity, user.id)
    except sqlite3.Error:
        await database_error(update)
        return ConversationHandler.END
    if exists is None:
        await message.reply_text("ابتدا با دستور /start ثبت‌نام کنید.")
        return ConversationHandler.END
    keyboard = InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("نام نمایشی", callback_data="edit:name")],
            [InlineKeyboardButton("شماره تلفن", callback_data="edit:phone")],
            [InlineKeyboardButton("توضیحات کوتاه", callback_data="edit:bio")],
        ]
    )
    await message.reply_text("کدام بخش پروفایل را می‌خواهید ویرایش کنید؟", reply_markup=keyboard)
    return CHOOSING


async def choose_edit_field(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    query = update.callback_query
    if query is None:
        return ConversationHandler.END
    await query.answer()
    field = query.data.split(":", maxsplit=1)[1]
    prompts = {
        "name": ("نام نمایشی را بفرستید (۱ تا ۶۴ نویسه):", DISPLAY_NAME),
        "phone": ("شماره تلفن خود را با دکمهٔ زیر به‌صورت Contact ارسال کنید.", PHONE),
        "bio": ("توضیح کوتاهی دربارهٔ خود بفرستید (حداکثر ۳۰۰ نویسه):", BIO),
    }
    prompt, next_state = prompts[field]
    if field == "phone":
        await query.message.reply_text(prompt, reply_markup=contact_keyboard())
    else:
        await query.message.reply_text(prompt)
    return next_state


def contact_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [[KeyboardButton("ارسال شماره تلفن من", request_contact=True)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def valid_text(value: str, maximum: int) -> str | None:
    cleaned = value.strip()
    if not cleaned or len(cleaned) > maximum:
        return None
    if any(ord(character) < 32 and character not in "\n\t" for character in cleaned):
        return None
    return cleaned


async def save_text_field(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    field: str,
    maximum: int,
    label: str,
    retry_hint: str,
) -> int:
    message = update.effective_message
    user = update.effective_user
    if message is None or user is None or message.text is None:
        return ConversationHandler.END
    value = valid_text(message.text, maximum)
    if value is None:
        await message.reply_text(retry_hint)
        return DISPLAY_NAME if field == "display_name" else BIO
    try:
        saved = await db_call(update_profile_field, user.id, field, value)
    except sqlite3.Error:
        await database_error(update)
        return ConversationHandler.END
    if not saved:
        await message.reply_text("ابتدا با دستور /start ثبت‌نام کنید.")
        return ConversationHandler.END
    await message.reply_text(f"{label} با موفقیت ذخیره شد.")
    return ConversationHandler.END


async def save_display_name(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    return await save_text_field(
        update,
        context,
        "display_name",
        64,
        "نام نمایشی",
        "نام باید بین ۱ تا ۶۴ نویسه باشد. دوباره تلاش کنید:",
    )


async def save_bio(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    return await save_text_field(
        update,
        context,
        "bio",
        300,
        "توضیحات",
        "توضیحات باید بین ۱ تا ۳۰۰ نویسه باشد. دوباره تلاش کنید:",
    )


async def save_phone(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    message = update.effective_message
    user = update.effective_user
    if message is None or user is None:
        return ConversationHandler.END
    contact = message.contact
    if contact is None or contact.user_id != user.id:
        await message.reply_text(
            "لطفاً فقط شماره تلفن متعلق به خودتان را با دکمهٔ اشتراک‌گذاری ارسال کنید.",
            reply_markup=contact_keyboard(),
        )
        return PHONE
    phone = contact.phone_number.strip()
    if not re.fullmatch(r"\+?[0-9][0-9\s()-]{4,24}", phone):
        await message.reply_text(
            "قالب شماره تلفن معتبر نیست. دوباره با دکمهٔ اشتراک‌گذاری ارسال کنید.",
            reply_markup=contact_keyboard(),
        )
        return PHONE
    try:
        saved = await db_call(update_profile_field, user.id, "phone_number", phone)
    except sqlite3.Error:
        await database_error(update)
        return ConversationHandler.END
    if not saved:
        await message.reply_text("ابتدا با دستور /start ثبت‌نام کنید.")
        return ConversationHandler.END
    await message.reply_text(
        "شماره تلفن شما ذخیره شد و برای دیگر کاربران نمایش داده نمی‌شود.",
        reply_markup=ReplyKeyboardRemove(),
    )
    return ConversationHandler.END


async def cancel_edit(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    if update.effective_message:
        await update.effective_message.reply_text(
            "ویرایش لغو شد.", reply_markup=ReplyKeyboardRemove()
        )
    return ConversationHandler.END


def is_admin(user_id: int, admin_id: int) -> bool:
    return user_id == admin_id


async def find_user(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    message = update.effective_message
    admin_id = context.application.bot_data["admin_id"]
    if user is None or message is None:
        return
    if not is_admin(user.id, admin_id):
        await message.reply_text("این دستور فقط برای مدیر در دسترس است.")
        return
    if (
        len(context.args) != 1
        or not context.args[0].isdigit()
        or len(context.args[0]) > 19
    ):
        await message.reply_text("روش استفاده: /find <Telegram_User_ID>")
        return
    target_id = int(context.args[0])
    if target_id <= 0 or target_id > 9223372036854775807:
        await message.reply_text("شناسهٔ کاربر باید یک عدد مثبت باشد.")
        return
    try:
        record = await db_call(get_user, target_id)
    except sqlite3.Error:
        await database_error(update)
        return
    if record is None:
        await message.reply_text("کاربری با این شناسه پیدا نشد.")
        return
    name = " ".join(
        part for part in (record["first_name"], record["last_name"]) if part
    )
    username = f"@{record['username']}" if record["username"] else "ثبت نشده"
    await message.reply_text(
        f"شناسه: {record['telegram_user_id']}\n"
        f"نام: {name or 'ثبت نشده'}\n"
        f"نام کاربری: {username}\n"
        f"تاریخ عضویت: {record['registered_at']}\n"
        f"آخرین فعالیت: {record['last_activity']}"
    )


async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    message = update.effective_message
    admin_id = context.application.bot_data["admin_id"]
    if user is None or message is None:
        return
    if not is_admin(user.id, admin_id):
        await message.reply_text("این دستور فقط برای مدیر در دسترس است.")
        return
    try:
        total, last_day, last_week, last_month = await db_call(get_user_stats)
    except sqlite3.Error:
        await database_error(update)
        return
    await message.reply_text(
        "آمار کاربران\n"
        f"تعداد کل: {total}\n"
        f"کاربران جدید در ۲۴ ساعت گذشته: {last_day}\n"
        f"کاربران جدید در ۷ روز گذشته: {last_week}\n"
        f"کاربران جدید در ۳۰ روز گذشته: {last_month}"
    )


async def post_init(application: Application) -> None:
    await db_call(initialize_database)


async def error_handler(
    update: object, context: ContextTypes.DEFAULT_TYPE
) -> None:
    logger.error("Unhandled bot error", exc_info=context.error)
    if isinstance(update, Update) and update.effective_message:
        await update.effective_message.reply_text(
            "خطای پیش‌بینی‌نشده‌ای رخ داد. لطفاً دوباره تلاش کنید."
        )


def main() -> None:
    load_dotenv(BASE_DIR / ".env")
    token = os.getenv("BOT_TOKEN", "").strip()
    admin_value = os.getenv("ADMIN_ID", "").strip()
    if not token:
        raise RuntimeError("BOT_TOKEN را در فایل .env تنظیم کنید.")
    if not admin_value.isdigit() or int(admin_value) <= 0:
        raise RuntimeError("ADMIN_ID باید در فایل .env یک شناسهٔ عددی مثبت باشد.")
    admin_id = int(admin_value)

    application = (
        Application.builder()
        .token(token)
        .post_init(post_init)
        .build()
    )
    application.bot_data["admin_id"] = admin_id
    edit_conversation = ConversationHandler(
        entry_points=[CommandHandler("edit", edit_profile)],
        states={
            CHOOSING: [
                CallbackQueryHandler(
                    choose_edit_field, pattern=r"^edit:(name|phone|bio)$"
                )
            ],
            DISPLAY_NAME: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, save_display_name)
            ],
            PHONE: [MessageHandler(filters.CONTACT, save_phone)],
            BIO: [MessageHandler(filters.TEXT & ~filters.COMMAND, save_bio)],
        },
        fallbacks=[CommandHandler("cancel", cancel_edit)],
        per_chat=True,
        per_user=True,
        per_message=False,
    )
    application.add_handler(edit_conversation)
    application.add_handler(CommandHandler("start", start), group=1)
    application.add_handler(CommandHandler("profile", profile), group=1)
    application.add_handler(CommandHandler("find", find_user), group=1)
    application.add_handler(CommandHandler("stats", stats), group=1)
    application.add_error_handler(error_handler)
    application.run_polling()


if __name__ == "__main__":
    main()
