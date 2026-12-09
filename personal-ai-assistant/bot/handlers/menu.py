"""Inline main menu and concise feature guidance."""

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes


_MENU = InlineKeyboardMarkup(
    [
        [
            InlineKeyboardButton("وظایف", callback_data="menu:tasks"),
            InlineKeyboardButton("یادآورها", callback_data="menu:reminders"),
        ],
        [
            InlineKeyboardButton("یادداشت‌ها", callback_data="menu:notes"),
            InlineKeyboardButton("فایل‌ها", callback_data="menu:files"),
        ],
        [
            InlineKeyboardButton("هزینه‌ها", callback_data="menu:finance"),
            InlineKeyboardButton("گزارش‌ها", callback_data="menu:reports"),
        ],
        [
            InlineKeyboardButton("تنظیمات", callback_data="menu:settings"),
            InlineKeyboardButton("گفتگو", callback_data="menu:chat"),
        ],
    ]
)
_HELP = {
    "tasks": "مدیریت وظایف: /tasks\nیا بنویس: «چه کارهایی انجام‌نشده دارم؟»",
    "reminders": "یادآورها: /reminders\nمثال: «فردا ساعت ۸ تماس با علی را یادآوری کن.»",
    "notes": "یادداشت‌ها: /notes\nمثال: «یادداشت کن که ایده پروژه را با تیم مرور کنم.»",
    "files": "فایل‌ها: /files\nفایل را همین‌جا ارسال کن؛ برای دریافت دوباره /getfile <شناسه> را بزن.",
    "finance": "مالی: /finance و /transactions\nمثال: «امروز ۲۵۰۰۰۰ تومان برای غذا خرج کردم.»",
    "reports": "گزارش: /report today یا /report this_week\nبرای گزارش خودکار، زمان را در گفتگو تنظیم کن.",
    "settings": "تنظیمات: /settings\nمثال: «واحد پول من را روی IRR بگذار.»",
    "chat": "گفتگو با Agent: هر پیام متنی عادی را ارسال کن؛ برای راهنما /ai را بزن.",
}


async def menu_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    del context
    message = update.effective_message
    if message is not None:
        await message.reply_text("بخش موردنظر را انتخاب کن:", reply_markup=_MENU)


async def menu_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    del context
    query = update.callback_query
    await query.answer()
    key = (query.data or "").partition(":")[2]
    text = _HELP.get(key)
    if text is not None:
        await query.edit_message_text(text, reply_markup=_MENU)


def get_menu_handlers() -> list:
    return [
        CommandHandler("menu", menu_command),
        CallbackQueryHandler(menu_callback, pattern=r"^menu:[a-z]+$"),
    ]
