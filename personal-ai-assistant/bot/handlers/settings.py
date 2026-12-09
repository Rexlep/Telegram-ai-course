"""Telegram command for viewing personal assistant preferences."""

import asyncio
import logging

from telegram import Update
from telegram.ext import CommandHandler, ContextTypes


logger = logging.getLogger(__name__)
_WEEKDAYS = ("دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه", "شنبه", "یکشنبه")


async def settings_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    message = update.effective_message
    if user is None or message is None:
        return
    try:
        settings = await asyncio.to_thread(
            context.application.bot_data["settings_service"].get_settings,
            user.id,
        )
        await message.reply_text(
            "تنظیمات شما:\n"
            f"نام دستیار: {settings.assistant_name}\n"
            f"نام نمایشی شما: {settings.user_display_name or 'تنظیم نشده'}\n"
            f"زبان: {settings.language}\n"
            f"منطقه زمانی: {settings.timezone}\n"
            f"ارز: {settings.currency}\n"
            f"سبک پاسخ: {settings.response_style}\n"
            f"یادآورها: {'فعال' if settings.reminders_enabled else 'غیرفعال'}\n"
            f"گزارش روزانه: "
            f"{settings.daily_report_time if settings.daily_report_enabled else 'خاموش'}\n"
            f"گزارش هفتگی: "
            f"{_WEEKDAYS[settings.weekly_report_day]} "
            f"{settings.weekly_report_time if settings.weekly_report_enabled else 'خاموش'}\n\n"
            "برای تغییر، درخواستت را به زبان عادی بنویس؛ مثلاً "
            "«منطقه زمانی من را تهران تنظیم کن» یا "
            "«گزارش روزانه را ساعت ۲۱ فعال کن»."
        )
    except Exception as error:
        logger.error("Could not retrieve user settings (%s).", type(error).__name__)
        await message.reply_text("نمایش تنظیمات با خطا روبه‌رو شد.")


def get_settings_handlers() -> list:
    return [CommandHandler("settings", settings_command)]
