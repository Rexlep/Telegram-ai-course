import logging
import os
from pathlib import Path
from typing import Final

from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

load_dotenv(Path(__file__).resolve().with_name(".env"))

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

MAIN_MENU: Final = "main_menu"
SERVICES_MENU: Final = "services_menu"
SERVICE_CATEGORIES: Final = "service_categories"
SERVICE_LIST: Final = "service_list"
SERVICE_DETAIL: Final = "service_detail"
SETTINGS_MENU: Final = "settings_menu"

PROFILE_BUTTON: Final = "👤 پروفایل کاربری"
SETTINGS_BUTTON: Final = "⚙️ تنظیمات"
SERVICES_BUTTON: Final = "📚 خدمات"
CONTACT_BUTTON: Final = "📞 ارتباط با ما"
ABOUT_BUTTON: Final = "ℹ️ درباره ربات"
MAIN_MENU_BUTTON: Final = "🏠 بازگشت به منوی اصلی"
CANCEL_BUTTON: Final = "❌ لغو"

MAIN_KEYBOARD: Final = ReplyKeyboardMarkup(
    [
        [PROFILE_BUTTON, SETTINGS_BUTTON],
        [SERVICES_BUTTON, CONTACT_BUTTON],
        [ABOUT_BUTTON],
    ],
    resize_keyboard=True,
    is_persistent=True,
)

SERVICE_DATA: Final = {
    "consulting": {
        "title": "مشاوره",
        "services": {
            "planning": ("برنامه‌ریزی", "برای تعیین مسیر و اولویت‌های مناسب، یک برنامه‌ی گام‌به‌گام دریافت کنید."),
            "support": ("پشتیبانی", "راهنمایی عمومی برای پرسش‌ها و چالش‌های شما ارائه می‌شود."),
        },
    },
    "development": {
        "title": "توسعه",
        "services": {
            "website": ("طراحی وب‌سایت", "معرفی فرایند طراحی و پیاده‌سازی وب‌سایت‌های متناسب با نیاز شما."),
            "automation": ("خودکارسازی", "بررسی راهکارهای ساده برای خودکارسازی کارهای تکراری."),
        },
    },
}


def set_stage(context: ContextTypes.DEFAULT_TYPE, stage: str) -> None:
    context.user_data["stage"] = stage


async def show_main_menu(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    text: str = "🏠 منوی اصلی؛ یکی از گزینه‌ها را انتخاب کنید:",
) -> None:
    set_stage(context, MAIN_MENU)
    if update.effective_message:
        await update.effective_message.reply_text(text, reply_markup=MAIN_KEYBOARD)


def services_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("📋 مشاهده خدمات", callback_data="services:categories")],
            [InlineKeyboardButton("ℹ️ اطلاعات بیشتر", callback_data="services:info")],
            [InlineKeyboardButton("🏠 بازگشت به منوی اصلی", callback_data="nav:main")],
        ]
    )


def categories_keyboard() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(category["title"], callback_data=f"category:{key}")]
        for key, category in SERVICE_DATA.items()
    ]
    rows.extend(
        [
            [InlineKeyboardButton("⬅️ بازگشت", callback_data="nav:services")],
            [InlineKeyboardButton("🏠 منوی اصلی", callback_data="nav:main")],
        ]
    )
    return InlineKeyboardMarkup(rows)


def service_list_keyboard(category_key: str) -> InlineKeyboardMarkup:
    category = SERVICE_DATA[category_key]
    rows = [
        [InlineKeyboardButton(title, callback_data=f"service:{category_key}:{service_key}")]
        for service_key, (title, _) in category["services"].items()
    ]
    rows.extend(
        [
            [InlineKeyboardButton("⬅️ بازگشت به دسته‌بندی‌ها", callback_data="nav:categories")],
            [InlineKeyboardButton("🏠 منوی اصلی", callback_data="nav:main")],
        ]
    )
    return InlineKeyboardMarkup(rows)


def detail_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("⬅️ بازگشت به خدمات", callback_data="nav:service_list")],
            [InlineKeyboardButton("🏠 منوی اصلی", callback_data="nav:main")],
        ]
    )


def settings_keyboard(context: ContextTypes.DEFAULT_TYPE) -> InlineKeyboardMarkup:
    notifications = context.user_data.get("notifications_enabled", True)
    notification_label = "🔕 خاموش کردن اعلان‌ها" if notifications else "🔔 روشن کردن اعلان‌ها"
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("🌐 تغییر زبان", callback_data="settings:language")],
            [InlineKeyboardButton(notification_label, callback_data="settings:notifications")],
            [InlineKeyboardButton("🏠 بازگشت به منوی اصلی", callback_data="nav:main")],
        ]
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.setdefault("language", "فارسی")
    context.user_data.setdefault("notifications_enabled", True)
    context.user_data.pop("selected_category", None)
    context.user_data.pop("selected_service", None)
    await show_main_menu(update, context, "سلام! 👋\nبه ربات منوی تعاملی خوش آمدید.")


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.pop("selected_category", None)
    context.user_data.pop("selected_service", None)
    await show_main_menu(update, context, "عملیات لغو شد. به منوی اصلی برگشتید. 🏠")


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    if message is None or message.text is None:
        return

    text = message.text
    if text == CANCEL_BUTTON:
        await cancel(update, context)
    elif text == MAIN_MENU_BUTTON:
        await show_main_menu(update, context)
    elif text == PROFILE_BUTTON:
        set_stage(context, MAIN_MENU)
        user = update.effective_user
        name = user.full_name if user else "کاربر"
        username = f"@{user.username}" if user and user.username else "ثبت نشده"
        await message.reply_text(
            f"👤 پروفایل کاربری\nنام: {name}\nنام کاربری: {username}",
            reply_markup=MAIN_KEYBOARD,
        )
    elif text == SETTINGS_BUTTON:
        set_stage(context, SETTINGS_MENU)
        await message.reply_text(
            "⚙️ تنظیمات دلخواه خود را انتخاب کنید:",
            reply_markup=settings_keyboard(context),
        )
    elif text == SERVICES_BUTTON:
        set_stage(context, SERVICES_MENU)
        context.user_data.pop("selected_category", None)
        context.user_data.pop("selected_service", None)
        await message.reply_text(
            "📚 به بخش خدمات خوش آمدید. از گزینه‌های زیر استفاده کنید:",
            reply_markup=services_keyboard(),
        )
    elif text == CONTACT_BUTTON:
        set_stage(context, MAIN_MENU)
        await message.reply_text(
            "📞 برای ارتباط با ما از این نشانی نمونه استفاده کنید: support@example.com",
            reply_markup=MAIN_KEYBOARD,
        )
    elif text == ABOUT_BUTTON:
        set_stage(context, MAIN_MENU)
        await message.reply_text(
            "ℹ️ این یک ربات آموزشی برای نمایش منوهای تعاملی تلگرام است؛ "
            "از هوش مصنوعی، پایگاه داده یا سرویس خارجی استفاده نمی‌کند.",
            reply_markup=MAIN_KEYBOARD,
        )
    else:
        await message.reply_text(
            "این گزینه معتبر نیست. از دکمه‌های منو استفاده کنید یا /cancel را بفرستید.",
            reply_markup=MAIN_KEYBOARD,
        )


async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if query is None:
        return

    data = query.data or ""
    stage = context.user_data.get("stage", MAIN_MENU)
    expected_stage = None

    if data in ("services:categories", "services:info"):
        expected_stage = SERVICES_MENU
    elif data.startswith("category:"):
        expected_stage = SERVICE_CATEGORIES
    elif data.startswith("service:"):
        expected_stage = SERVICE_LIST
    elif data == "nav:services":
        if stage not in (SERVICES_MENU, SERVICE_CATEGORIES, SERVICE_LIST, SERVICE_DETAIL):
            expected_stage = SERVICES_MENU
    elif data == "nav:categories":
        expected_stage = SERVICE_LIST
    elif data == "nav:service_list":
        expected_stage = SERVICE_DETAIL
    elif data in ("settings:language", "settings:notifications"):
        expected_stage = SETTINGS_MENU

    if expected_stage is not None and stage != expected_stage:
        await query.answer("این دکمه قدیمی است؛ از منوی فعلی دوباره انتخاب کنید.", show_alert=True)
        return

    await query.answer()

    if data == "nav:main":
        context.user_data.pop("selected_category", None)
        context.user_data.pop("selected_service", None)
        await query.edit_message_text("به منوی اصلی برگشتید. 🏠 از دکمه‌های پایین استفاده کنید.")
        set_stage(context, MAIN_MENU)
    elif data == "nav:services":
        context.user_data.pop("selected_category", None)
        context.user_data.pop("selected_service", None)
        set_stage(context, SERVICES_MENU)
        await query.edit_message_text(
            "📚 بخش خدمات؛ یکی از گزینه‌ها را انتخاب کنید:",
            reply_markup=services_keyboard(),
        )
    elif data == "services:categories":
        set_stage(context, SERVICE_CATEGORIES)
        await query.edit_message_text("مرحله ۱ از ۳: یک دسته‌بندی انتخاب کنید:", reply_markup=categories_keyboard())
    elif data == "services:info":
        set_stage(context, SERVICES_MENU)
        await query.edit_message_text(
            "ℹ️ خدمات نمونه‌ی آموزشی در دسته‌های مشاوره و توسعه قرار دارند. "
            "برای دیدن جزئیات، ابتدا «مشاهده خدمات» را انتخاب کنید.",
            reply_markup=InlineKeyboardMarkup(
                [
                    [InlineKeyboardButton("📋 مشاهده خدمات", callback_data="services:categories")],
                    [InlineKeyboardButton("⬅️ بازگشت", callback_data="nav:services")],
                    [InlineKeyboardButton("🏠 منوی اصلی", callback_data="nav:main")],
                ]
            ),
        )
    elif data.startswith("category:"):
        category_key = data.partition(":")[2]
        category = SERVICE_DATA.get(category_key)
        if category is None:
            await query.edit_message_text("این دسته‌بندی معتبر نیست. دوباره دسته‌بندی را انتخاب کنید:", reply_markup=categories_keyboard())
            set_stage(context, SERVICE_CATEGORIES)
            return
        context.user_data["selected_category"] = category_key
        context.user_data.pop("selected_service", None)
        set_stage(context, SERVICE_LIST)
        await query.edit_message_text(
            f"مرحله ۲ از ۳: یک خدمت از دسته‌ی «{category['title']}» انتخاب کنید:",
            reply_markup=service_list_keyboard(category_key),
        )
    elif data.startswith("service:"):
        parts = data.split(":")
        if len(parts) != 3:
            await query.edit_message_text("گزینه نامعتبر است. لطفاً دسته‌بندی را دوباره انتخاب کنید:", reply_markup=categories_keyboard())
            set_stage(context, SERVICE_CATEGORIES)
            return
        _, category_key, service_key = parts
        category = SERVICE_DATA.get(category_key)
        service = category["services"].get(service_key) if category else None
        if service is None or context.user_data.get("selected_category") != category_key:
            set_stage(context, SERVICE_CATEGORIES)
            await query.edit_message_text("این انتخاب معتبر نیست یا منقضی شده است. دسته‌بندی را انتخاب کنید:", reply_markup=categories_keyboard())
            return
        context.user_data["selected_service"] = service_key
        set_stage(context, SERVICE_DETAIL)
        await query.edit_message_text(
            f"مرحله ۳ از ۳: {service[0]}\n\n{service[1]}",
            reply_markup=detail_keyboard(),
        )
    elif data == "nav:categories":
        context.user_data.pop("selected_category", None)
        context.user_data.pop("selected_service", None)
        set_stage(context, SERVICE_CATEGORIES)
        await query.edit_message_text("مرحله ۱ از ۳: یک دسته‌بندی انتخاب کنید:", reply_markup=categories_keyboard())
    elif data == "nav:service_list":
        category_key = context.user_data.get("selected_category")
        if category_key not in SERVICE_DATA:
            set_stage(context, SERVICE_CATEGORIES)
            await query.edit_message_text("ابتدا یک دسته‌بندی انتخاب کنید:", reply_markup=categories_keyboard())
            return
        context.user_data.pop("selected_service", None)
        set_stage(context, SERVICE_LIST)
        await query.edit_message_text(
            f"مرحله ۲ از ۳: یک خدمت از دسته‌ی «{SERVICE_DATA[category_key]['title']}» انتخاب کنید:",
            reply_markup=service_list_keyboard(category_key),
        )
    elif data == "settings:language":
        current = context.user_data.get("language", "فارسی")
        selected = "English" if current == "فارسی" else "فارسی"
        context.user_data["language"] = selected
        set_stage(context, SETTINGS_MENU)
        await query.edit_message_text(
            f"زبان موقت شما تغییر کرد: {selected} 🌐\nبرای تغییر دوباره همین گزینه را بزنید.",
            reply_markup=settings_keyboard(context),
        )
    elif data == "settings:notifications":
        enabled = not context.user_data.get("notifications_enabled", True)
        context.user_data["notifications_enabled"] = enabled
        set_stage(context, SETTINGS_MENU)
        status = "فعال" if enabled else "غیرفعال"
        await query.edit_message_text(
            f"اعلان‌ها اکنون {status} هستند. 🔔",
            reply_markup=settings_keyboard(context),
        )
    else:
        await query.edit_message_text(
            "این دکمه معتبر یا فعال نیست. لطفاً از منوی اصلی دوباره شروع کنید:",
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("🏠 منوی اصلی", callback_data="nav:main")]]
            ),
        )


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    if context.error:
        logger.error(
            "An error occurred while handling an update",
            exc_info=(type(context.error), context.error, context.error.__traceback__),
        )
    else:
        logger.error("An error occurred while handling an update without exception details")
    if isinstance(update, Update) and update.effective_message:
        await update.effective_message.reply_text(
            "متأسفانه خطایی رخ داد. لطفاً دوباره تلاش کنید یا /start را بفرستید."
        )


def main() -> None:
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token or token == "YOUR_TELEGRAM_BOT_TOKEN":
        raise RuntimeError(
            "توکن ربات تنظیم نشده است. مقدار BOT_TOKEN را در فایل .env قرار دهید."
        )

    application = Application.builder().token(token).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("cancel", cancel))
    application.add_handler(CallbackQueryHandler(handle_callback))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    application.add_error_handler(error_handler)
    logger.info("Bot is starting")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
