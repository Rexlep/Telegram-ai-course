"""Database-derived personal activity and finance reports."""

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from database.file_repository import FileRepository
from database.note_repository import NoteRepository
from database.reminder_repository import ReminderRepository
from database.task_repository import TaskRepository
from database.transaction_repository import TransactionRepository
from services.settings_service import SettingsService


_REPORT_PERIODS = {
    "today",
    "yesterday",
    "tomorrow",
    "this_week",
    "last_week",
    "this_month",
}


class ReportService:
    def __init__(
        self,
        settings_service: SettingsService,
        task_repository: TaskRepository,
        reminder_repository: ReminderRepository,
        note_repository: NoteRepository,
        transaction_repository: TransactionRepository,
        file_repository: FileRepository,
    ) -> None:
        self.settings_service = settings_service
        self.task_repository = task_repository
        self.reminder_repository = reminder_repository
        self.note_repository = note_repository
        self.transaction_repository = transaction_repository
        self.file_repository = file_repository

    @staticmethod
    def _period_bounds(period: str, today: date) -> tuple[date, date]:
        if period not in _REPORT_PERIODS:
            raise ValueError("بازه گزارش باید today، yesterday، tomorrow، this_week، last_week یا this_month باشد.")
        if period == "today":
            start = today
            end = start + timedelta(days=1)
        elif period == "yesterday":
            end = today
            start = end - timedelta(days=1)
        elif period == "tomorrow":
            start = today + timedelta(days=1)
            end = start + timedelta(days=1)
        elif period == "this_week":
            start = today - timedelta(days=today.weekday())
            end = start + timedelta(days=7)
        elif period == "last_week":
            end = today - timedelta(days=today.weekday())
            start = end - timedelta(days=7)
        else:
            start = today.replace(day=1)
            if start.month == 12:
                end = date(start.year + 1, 1, 1)
            else:
                end = date(start.year, start.month + 1, 1)
        return start, end

    def get_report(self, user_id: int, period: str = "today") -> dict:
        settings = self.settings_service.get_settings(user_id)
        zone = ZoneInfo(settings.timezone)
        now_local = datetime.now(zone)
        start_date, end_date = self._period_bounds(period, now_local.date())
        start_local = datetime.combine(start_date, time.min, tzinfo=zone)
        end_local = datetime.combine(end_date, time.min, tzinfo=zone)
        start_utc = start_local.astimezone(timezone.utc)
        end_utc = end_local.astimezone(timezone.utc)
        start_utc_text = start_utc.isoformat(timespec="seconds")
        end_utc_text = end_utc.isoformat(timespec="seconds")

        tasks = self.task_repository.list_tasks(user_id)
        pending = [task for task in tasks if task.status == "pending"]
        completed = [task for task in tasks if task.status == "completed"]
        overdue = [
            task
            for task in pending
            if task.due_date is not None and task.due_date < now_local.date().isoformat()
        ]
        completed_in_period = [
            task
            for task in completed
            if task.completed_at is not None
            and start_utc_text <= task.completed_at < end_utc_text
        ]
        task_total = len(tasks)

        reminders_today_start = datetime.combine(
            now_local.date(), time.min, tzinfo=zone
        ).astimezone(timezone.utc)
        reminders_tomorrow_start = (
            reminders_today_start.astimezone(zone).replace(tzinfo=None)
            + timedelta(days=1)
        ).replace(tzinfo=zone).astimezone(timezone.utc)
        reminders_day_after = (
            reminders_today_start.astimezone(zone).replace(tzinfo=None)
            + timedelta(days=2)
        ).replace(tzinfo=zone).astimezone(timezone.utc)
        reminders_today = self.reminder_repository.list_scheduled_between(
            user_id,
            reminders_today_start.isoformat(timespec="seconds"),
            reminders_tomorrow_start.isoformat(timespec="seconds"),
        )
        reminders_tomorrow = self.reminder_repository.list_scheduled_between(
            user_id,
            reminders_tomorrow_start.isoformat(timespec="seconds"),
            reminders_day_after.isoformat(timespec="seconds"),
        )
        completed_reminders = self.reminder_repository.list_for_user(
            user_id, "completed", 500
        )
        cancelled_reminders = self.reminder_repository.list_for_user(
            user_id, "cancelled", 500
        )

        note_count = self.note_repository.count_created_between(
            user_id, start_utc_text, end_utc_text
        )
        recent_notes = self.note_repository.list_for_user(user_id, limit=5)

        transactions = self.transaction_repository.list_for_user(
            user_id,
            start_date=start_date.isoformat(),
            end_date=(end_date - timedelta(days=1)).isoformat(),
            limit=None,
        )
        finance: dict[str, dict[str, object]] = {}
        for item in transactions:
            bucket = finance.setdefault(
                item.currency,
                {
                    "income": Decimal("0"),
                    "expense": Decimal("0"),
                    "expenses_by_category": {},
                },
            )
            amount = Decimal(item.amount)
            bucket[item.transaction_type] = Decimal(bucket[item.transaction_type]) + amount
            if item.transaction_type == "expense":
                categories = bucket["expenses_by_category"]
                assert isinstance(categories, dict)
                categories[item.category] = Decimal(
                    categories.get(item.category, Decimal("0"))
                ) + amount
        finance_output = {}
        for currency, values in finance.items():
            income = Decimal(values["income"])
            expense = Decimal(values["expense"])
            finance_output[currency] = {
                "income": format(income, "f"),
                "expense": format(expense, "f"),
                "net": format(income - expense, "f"),
                "expenses_by_category": {
                    key: format(Decimal(value), "f")
                    for key, value in values["expenses_by_category"].items()
                },
            }

        file_count = self.file_repository.count_created_between(
            user_id, start_utc_text, end_utc_text
        )
        completion_rate = (
            round(len(completed) / task_total * 100, 2) if task_total else 0
        )
        return {
            "period": period,
            "timezone": settings.timezone,
            "range_start": start_date.isoformat(),
            "range_end_exclusive": end_date.isoformat(),
            "tasks": {
                "total": task_total,
                "completed": len(completed),
                "pending": len(pending),
                "overdue": len(overdue),
                "completion_percent": completion_rate,
                "completed_in_period": len(completed_in_period),
            },
            "reminders": {
                "today": [self._reminder_data(item) for item in reminders_today],
                "tomorrow": [
                    self._reminder_data(item) for item in reminders_tomorrow
                ],
                "completed_total": len(completed_reminders),
                "cancelled_total": len(cancelled_reminders),
            },
            "notes": {
                "created_in_period": note_count,
                "latest": [
                    {
                        "id": item.id,
                        "title": item.title,
                        "category": item.category,
                        "created_at": item.created_at,
                    }
                    for item in recent_notes
                ],
            },
            "files": {"created_in_period": file_count},
            "finance": finance_output,
        }

    def format_report(self, user_id: int, period: str = "today") -> str:
        report = self.get_report(user_id, period)
        labels = {
            "today": "امروز",
            "yesterday": "دیروز",
            "tomorrow": "فردا",
            "this_week": "این هفته",
            "last_week": "هفته گذشته",
            "this_month": "این ماه",
        }
        tasks = report["tasks"]
        lines = [
            f"گزارش {labels[period]} ({report['range_start']}):",
            (
                f"وظایف: {tasks['total']} کل، {tasks['completed']} انجام‌شده، "
                f"{tasks['pending']} در انتظار، {tasks['overdue']} عقب‌افتاده؛ "
                f"درصد تکمیل {tasks['completion_percent']}٪."
            ),
            f"یادآورها: امروز {len(report['reminders']['today'])}، فردا {len(report['reminders']['tomorrow'])}؛ "
            f"{report['reminders']['completed_total']} تکمیل‌شده و "
            f"{report['reminders']['cancelled_total']} لغوشده.",
            f"یادداشت‌های ایجادشده در بازه: {report['notes']['created_in_period']}؛ "
            f"فایل‌های افزوده‌شده: {report['files']['created_in_period']}.",
        ]
        if report["finance"]:
            for currency, amounts in report["finance"].items():
                lines.append(
                    f"مالی ({currency}): درآمد {amounts['income']}، هزینه "
                    f"{amounts['expense']}، خالص {amounts['net']}."
                )
                if amounts["expenses_by_category"]:
                    categories = "، ".join(
                        f"{name}: {amount}"
                        for name, amount in amounts["expenses_by_category"].items()
                    )
                    lines.append(f"هزینه بر اساس دسته: {categories}.")
        else:
            lines.append("برای این بازه تراکنش مالی ثبت نشده است.")
        if report["notes"]["latest"]:
            lines.append(
                "آخرین یادداشت‌ها: "
                + "، ".join(note["title"] for note in report["notes"]["latest"])
                + "."
            )
        return "\n".join(lines)

    @staticmethod
    def _reminder_data(reminder) -> dict[str, object]:
        return {
            "id": reminder.id,
            "title": reminder.title,
            "scheduled_at": reminder.scheduled_at,
            "timezone": reminder.timezone,
            "recurrence": reminder.recurrence,
            "status": reminder.status,
        }
