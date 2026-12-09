"""Reminder validation, timezone handling, and recurrence calculations."""

import calendar
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from database.reminder_repository import Reminder, ReminderRepository
from services.settings_service import SettingsService


_RECURRENCES = {"none", "daily", "weekly", "monthly"}


class ReminderService:
    def __init__(
        self,
        repository: ReminderRepository,
        settings_service: SettingsService,
    ) -> None:
        self.repository = repository
        self.settings_service = settings_service

    @staticmethod
    def _parse_local_datetime(value: str, timezone_name: str) -> datetime:
        normalized = value.strip()
        if normalized.endswith("Z"):
            normalized = normalized[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(normalized)
        except ValueError as error:
            raise ValueError(
                "زمان یادآور باید تاریخ و ساعت ISO مانند 2026-12-10T08:00 باشد."
            ) from error
        zone = ZoneInfo(timezone_name)
        if parsed.tzinfo is not None:
            return parsed.astimezone(zone)

        first = parsed.replace(tzinfo=zone, fold=0)
        second = parsed.replace(tzinfo=zone, fold=1)
        if first.utcoffset() != second.utcoffset():
            raise ValueError(
                "این ساعت به‌دلیل تغییر ساعت رسمی مبهم است؛ زمان دیگری انتخاب کن."
            )
        if first.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None) != parsed:
            raise ValueError(
                "این ساعت به‌دلیل تغییر ساعت رسمی وجود ندارد؛ زمان دیگری انتخاب کن."
            )
        return first

    @staticmethod
    def _to_utc_iso(value: datetime) -> str:
        return value.astimezone(timezone.utc).isoformat(timespec="seconds")

    def _validated_values(
        self,
        title: str,
        scheduled_at: str,
        timezone_name: str,
        recurrence: str,
        *,
        require_future: bool = True,
    ) -> tuple[str, str, str, str]:
        normalized_title = title.strip()
        if not normalized_title or len(normalized_title) > 500:
            raise ValueError("عنوان یادآور باید بین ۱ تا ۵۰۰ نویسه باشد.")
        normalized_timezone = SettingsService.validate_timezone(timezone_name)
        if recurrence not in _RECURRENCES:
            raise ValueError("تکرار باید none، daily، weekly یا monthly باشد.")
        local_datetime = self._parse_local_datetime(
            scheduled_at, normalized_timezone
        )
        if require_future and local_datetime <= datetime.now(
            ZoneInfo(normalized_timezone)
        ):
            raise ValueError("زمان یادآور گذشته است؛ لطفاً زمان آینده‌ای انتخاب کن.")
        return (
            normalized_title,
            self._to_utc_iso(local_datetime),
            normalized_timezone,
            recurrence,
        )

    def create_reminder(
        self,
        user_id: int,
        title: str,
        scheduled_at: str,
        timezone_name: str | None = None,
        recurrence: str = "none",
    ) -> Reminder:
        SettingsService.validate_user_id(user_id)
        settings = self.settings_service.get_settings(user_id)
        if not settings.reminders_enabled:
            raise ValueError("یادآورها در تنظیمات شما غیرفعال هستند.")
        values = self._validated_values(
            title,
            scheduled_at,
            timezone_name or settings.timezone,
            recurrence,
        )
        return self.repository.create(user_id, *values)

    def get_reminder(self, user_id: int, reminder_id: int) -> Reminder | None:
        SettingsService.validate_user_id(user_id)
        self._validate_id(reminder_id)
        return self.repository.get(user_id, reminder_id)

    def list_reminders(
        self, user_id: int, status: str | None = None, limit: int = 100
    ) -> list[Reminder]:
        SettingsService.validate_user_id(user_id)
        if status not in {None, "pending", "completed", "cancelled", "failed"}:
            raise ValueError("وضعیت یادآور معتبر نیست.")
        if isinstance(limit, bool) or not 1 <= limit <= 500:
            raise ValueError("تعداد یادآورها باید بین ۱ تا ۵۰۰ باشد.")
        return self.repository.list_for_user(user_id, status, limit)

    def cancel_reminder(self, user_id: int, reminder_id: int) -> bool:
        SettingsService.validate_user_id(user_id)
        self._validate_id(reminder_id)
        return self.repository.cancel(user_id, reminder_id)

    def update_reminder(
        self,
        user_id: int,
        reminder_id: int,
        *,
        title: str | None = None,
        scheduled_at: str | None = None,
        timezone_name: str | None = None,
        recurrence: str | None = None,
    ) -> Reminder | None:
        SettingsService.validate_user_id(user_id)
        self._validate_id(reminder_id)
        current = self.repository.get(user_id, reminder_id)
        if current is None or current.status != "pending":
            return None
        parsed_current = datetime.fromisoformat(current.scheduled_at).astimezone(
            ZoneInfo(current.timezone)
        )
        values = self._validated_values(
            title if title is not None else current.title,
            scheduled_at if scheduled_at is not None else parsed_current.isoformat(),
            timezone_name if timezone_name is not None else current.timezone,
            recurrence if recurrence is not None else current.recurrence,
        )
        return self.repository.update(user_id, reminder_id, *values)

    @staticmethod
    def next_occurrence(reminder: Reminder) -> str | None:
        if reminder.recurrence == "none":
            return None
        zone = ZoneInfo(reminder.timezone)
        current_local = datetime.fromisoformat(reminder.scheduled_at).astimezone(zone)
        naive = current_local.replace(tzinfo=None)
        if reminder.recurrence == "daily":
            candidate = naive + timedelta(days=1)
        elif reminder.recurrence == "weekly":
            candidate = naive + timedelta(days=7)
        elif reminder.recurrence == "monthly":
            next_month = naive.month % 12 + 1
            next_year = naive.year + (naive.month // 12)
            day = min(naive.day, calendar.monthrange(next_year, next_month)[1])
            candidate = naive.replace(year=next_year, month=next_month, day=day)
        else:
            raise ValueError("Unsupported reminder recurrence.")
        aware = candidate.replace(tzinfo=zone, fold=0)
        if aware.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None) != candidate:
            aware = (candidate + timedelta(hours=1)).replace(tzinfo=zone, fold=0)
        return aware.astimezone(timezone.utc).isoformat(timespec="seconds")

    @staticmethod
    def _validate_id(reminder_id: int) -> None:
        if isinstance(reminder_id, bool) or not isinstance(reminder_id, int) or reminder_id <= 0:
            raise ValueError("شناسه یادآور باید عدد صحیح مثبت باشد.")
