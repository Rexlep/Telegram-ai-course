"""JobQueue callbacks for durable reminders and automatic reports."""

from datetime import datetime, time, timezone
import logging
from zoneinfo import ZoneInfo

from telegram import Bot

from database.reminder_repository import Reminder, ReminderRepository
from database.report_repository import ReportDispatchRepository
from database.settings_repository import SettingsRepository, UserSettings
from services.reminder_service import ReminderService
from services.report_service import ReportService


logger = logging.getLogger(__name__)


class SchedulerService:
    def __init__(
        self,
        reminder_repository: ReminderRepository,
        reminder_service: ReminderService,
        settings_repository: SettingsRepository,
        report_repository: ReportDispatchRepository,
        report_service: ReportService,
    ) -> None:
        self.reminder_repository = reminder_repository
        self.reminder_service = reminder_service
        self.settings_repository = settings_repository
        self.report_repository = report_repository
        self.report_service = report_service

    async def recover(self) -> None:
        reminders = self.reminder_repository.recover_inflight()
        reports = self.report_repository.recover_inflight()
        if reminders or reports:
            logger.warning(
                "Marked %d uncertain reminder and %d report dispatches failed after restart.",
                reminders,
                reports,
            )

    async def tick(self, bot: Bot) -> None:
        await self._dispatch_due_reminders(bot)
        await self._dispatch_due_reports(bot)

    async def _dispatch_due_reminders(self, bot: Bot) -> None:
        now = datetime.now(timezone.utc)
        due = self.reminder_repository.due(now.isoformat(timespec="seconds"))
        for reminder in due:
            try:
                await self._deliver_reminder(bot, reminder, now)
            except Exception as error:
                logger.error(
                    "Reminder id=%d delivery failed (%s).",
                    reminder.id,
                    type(error).__name__,
                )
                self.reminder_repository.fail_delivery(reminder.id)

    async def _deliver_reminder(
        self, bot: Bot, reminder: Reminder, now_utc: datetime
    ) -> None:
        settings = self.settings_repository.get_settings(reminder.user_id)
        if not settings.reminders_enabled:
            return
        if not self.reminder_repository.claim(reminder):
            return
        scheduled = datetime.fromisoformat(reminder.scheduled_at)
        local_time = scheduled.astimezone(ZoneInfo(reminder.timezone))
        delayed = scheduled < now_utc
        text = f"یادآوری: {reminder.title}"
        if delayed:
            text = f"یادآوری معوق (ربات هنگام موعد در دسترس نبود): {reminder.title}"
        await bot.send_message(chat_id=reminder.user_id, text=text)
        next_time = self.reminder_service.next_occurrence(reminder)
        if next_time is not None and datetime.fromisoformat(next_time) <= now_utc:
            raise RuntimeError("The next reminder occurrence is not in the future.")
        if not self.reminder_repository.complete_delivery(reminder.id, next_time):
            raise RuntimeError("Reminder delivery state could not be committed.")
        logger.info(
            "Reminder id=%d delivered for user_id=%d at local date %s.",
            reminder.id,
            reminder.user_id,
            local_time.date().isoformat(),
        )

    async def _dispatch_due_reports(self, bot: Bot) -> None:
        now_utc = datetime.now(timezone.utc)
        for settings in self.settings_repository.list_all():
            try:
                await self._dispatch_user_reports(bot, settings, now_utc)
            except Exception as error:
                logger.error(
                    "Scheduled report dispatch failed for user_id=%d (%s).",
                    settings.user_id,
                    type(error).__name__,
                )

    async def _dispatch_user_reports(
        self, bot: Bot, settings: UserSettings, now_utc: datetime
    ) -> None:
        zone = ZoneInfo(settings.timezone)
        now_local = now_utc.astimezone(zone)
        if settings.daily_report_enabled:
            scheduled_time = self._parse_time(settings.daily_report_time)
            if now_local.timetz().replace(tzinfo=None) >= scheduled_time:
                period_key = now_local.date().isoformat()
                await self._send_report(
                    bot, settings.user_id, "daily", period_key, "today"
                )
        if settings.weekly_report_enabled:
            scheduled_time = self._parse_time(settings.weekly_report_time)
            monday = now_local.date().replace(day=now_local.date().day)
            monday = monday.fromordinal(monday.toordinal() - monday.weekday())
            report_date = monday.fromordinal(
                monday.toordinal() + settings.weekly_report_day
            )
            scheduled = datetime.combine(report_date, scheduled_time, tzinfo=zone)
            if now_local >= scheduled:
                iso_year, iso_week, _ = now_local.isocalendar()
                period_key = f"{iso_year}-W{iso_week:02d}"
                await self._send_report(
                    bot, settings.user_id, "weekly", period_key, "this_week"
                )

    async def _send_report(
        self,
        bot: Bot,
        user_id: int,
        report_type: str,
        period_key: str,
        period: str,
    ) -> None:
        if not self.report_repository.claim(user_id, report_type, period_key):
            return
        try:
            text = self.report_service.format_report(user_id, period)
            await bot.send_message(chat_id=user_id, text=text)
        except Exception:
            self.report_repository.finish(user_id, report_type, period_key, False)
            raise
        self.report_repository.finish(user_id, report_type, period_key, True)

    @staticmethod
    def _parse_time(value: str) -> time:
        return time.fromisoformat(value)
