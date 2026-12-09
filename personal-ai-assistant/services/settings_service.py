"""Validation and behavior for personal assistant settings."""

from datetime import time
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from database.settings_repository import SettingsRepository, UserSettings


_CURRENCY_PATTERN = re.compile(r"^[A-Z]{3}$")
_TIMEZONE_ALIASES = {
    "tehran": "Asia/Tehran",
    "تهران": "Asia/Tehran",
    "utc": "UTC",
}
_UPDATABLE_FIELDS = {
    "assistant_name",
    "user_display_name",
    "language",
    "timezone",
    "currency",
    "daily_report_enabled",
    "daily_report_time",
    "weekly_report_enabled",
    "weekly_report_day",
    "weekly_report_time",
    "reminders_enabled",
    "response_style",
}


class SettingsService:
    """Apply user-scoped validation before changing stored preferences."""

    def __init__(
        self,
        repository: SettingsRepository,
        default_timezone: str = "Asia/Tehran",
        default_currency: str = "IRR",
    ) -> None:
        self.repository = repository
        self.default_timezone = self.validate_timezone(default_timezone)
        self.default_currency = self.validate_currency(default_currency)

    @staticmethod
    def validate_user_id(user_id: int) -> None:
        if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
            raise ValueError("شناسه کاربر معتبر نیست.")

    @staticmethod
    def validate_timezone(value: str) -> str:
        normalized = value.strip()
        normalized = _TIMEZONE_ALIASES.get(normalized.casefold(), normalized)
        try:
            ZoneInfo(normalized)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError(
                "منطقه زمانی معتبر نیست؛ نمونه: Asia/Tehran یا Europe/Berlin."
            ) from error
        return normalized

    @staticmethod
    def validate_currency(value: str) -> str:
        normalized = value.strip().upper()
        if not _CURRENCY_PATTERN.fullmatch(normalized):
            raise ValueError("واحد پول باید کد سه‌حرفی مانند IRR یا USD باشد.")
        return normalized

    @staticmethod
    def validate_time(value: str) -> str:
        normalized = value.strip()
        try:
            parsed = time.fromisoformat(normalized)
        except ValueError as error:
            raise ValueError("ساعت باید با قالب ۲۴ساعته HH:MM باشد.") from error
        if parsed.second or parsed.microsecond or len(normalized) != 5:
            raise ValueError("ساعت باید با قالب ۲۴ساعته HH:MM باشد.")
        return parsed.strftime("%H:%M")

    def get_settings(self, user_id: int) -> UserSettings:
        self.validate_user_id(user_id)
        return self.repository.get_settings(
            user_id, self.default_timezone, self.default_currency
        )

    def update_settings(self, user_id: int, values: dict[str, object]) -> UserSettings:
        self.validate_user_id(user_id)
        if not values or set(values) - _UPDATABLE_FIELDS:
            raise ValueError("تنظیمات درخواستی معتبر نیست.")

        normalized: dict[str, object] = {}
        for key, value in values.items():
            if key in {
                "assistant_name",
                "user_display_name",
                "language",
                "timezone",
                "currency",
                "daily_report_time",
                "weekly_report_time",
                "response_style",
            }:
                if not isinstance(value, str):
                    raise ValueError("مقدار یکی از تنظیمات باید متن باشد.")
                text = value.strip()
                if key == "timezone":
                    normalized[key] = self.validate_timezone(text)
                elif key == "currency":
                    normalized[key] = self.validate_currency(text)
                elif key in {"daily_report_time", "weekly_report_time"}:
                    normalized[key] = self.validate_time(text)
                elif key == "language":
                    language = text.casefold()
                    if language not in {"fa", "en"}:
                        raise ValueError("زبان پاسخ باید fa یا en باشد.")
                    normalized[key] = language
                elif key == "response_style":
                    if text not in {"friendly", "concise", "detailed"}:
                        raise ValueError(
                            "سبک پاسخ باید friendly، concise یا detailed باشد."
                        )
                    normalized[key] = text
                else:
                    maximum = 60 if key == "assistant_name" else 100
                    if len(text) > maximum:
                        raise ValueError("مقدار تنظیم بیش از حد طولانی است.")
                    normalized[key] = text
            elif key in {
                "daily_report_enabled",
                "weekly_report_enabled",
                "reminders_enabled",
            }:
                if not isinstance(value, bool):
                    raise ValueError("مقدار فعال/غیرفعال باید درست یا نادرست باشد.")
                normalized[key] = int(value)
            elif key == "weekly_report_day":
                if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 6:
                    raise ValueError("روز هفتگی باید عددی بین ۰ تا ۶ باشد.")
                normalized[key] = value
        self.repository.get_settings(
            user_id, self.default_timezone, self.default_currency
        )
        return self.repository.update_settings(user_id, normalized)

    def reset_settings(self, user_id: int) -> UserSettings:
        self.validate_user_id(user_id)
        return self.repository.reset_settings(
            user_id, self.default_timezone, self.default_currency
        )
