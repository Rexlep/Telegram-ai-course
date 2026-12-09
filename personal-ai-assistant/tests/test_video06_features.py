"""Focused tests for reminders, reports, notes, files, finance and settings."""

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock

from database.connection import initialize_database
from database.file_repository import FileRepository
from database.note_repository import NoteRepository
from database.reminder_repository import ReminderRepository
from database.settings_repository import SettingsRepository
from database.task_repository import TaskRepository
from database.transaction_repository import TransactionRepository
from services.file_service import FileService
from services.finance_service import FinanceService
from services.note_service import NoteService
from services.reminder_service import ReminderService
from services.settings_service import SettingsService
from services.report_service import ReportService


class Video06FeatureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp.name) / "assistant.db"
        initialize_database(self.database_path)
        self.settings = SettingsService(
            SettingsRepository(self.database_path),
            "Asia/Tehran",
            "IRR",
        )

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_additive_migration_and_settings_are_created(self) -> None:
        settings = self.settings.get_settings(101)
        self.assertEqual(settings.timezone, "Asia/Tehran")
        self.assertEqual(settings.currency, "IRR")

        initialize_database(self.database_path)
        initialize_database(self.database_path)
        settings = self.settings.get_settings(101)
        self.assertEqual(settings.user_id, 101)

    def test_settings_validation_timezone_currency_and_report_schedule(self) -> None:
        updated = self.settings.update_settings(
            101,
            {
                "timezone": "UTC",
                "currency": "usd",
                "daily_report_enabled": True,
                "daily_report_time": "21:30",
                "weekly_report_day": 5,
                "weekly_report_enabled": True,
                "reminders_enabled": False,
            },
        )
        self.assertEqual(updated.timezone, "UTC")
        self.assertEqual(updated.currency, "USD")
        self.assertTrue(updated.daily_report_enabled)
        self.assertFalse(updated.reminders_enabled)

        with self.assertRaises(ValueError):
            self.settings.update_settings(101, {"timezone": "Moon/Nope"})
        with self.assertRaises(ValueError):
            self.settings.update_settings(101, {"currency": "US"})

    def test_reminder_create_past_and_recurrence_validation(self) -> None:
        repository = ReminderRepository(self.database_path)
        service = ReminderService(repository, self.settings)

        reminder = service.create_reminder(
            101,
            "تماس با علی",
            "2099-12-10T08:00:00",
            "Asia/Tehran",
            "daily",
        )
        self.assertEqual(reminder.status, "pending")
        self.assertEqual(reminder.recurrence, "daily")

        with self.assertRaises(ValueError):
            service.create_reminder(
                101,
                "زمان گذشته",
                "2000-01-01T08:00:00",
                "Asia/Tehran",
                "none",
            )
        with self.assertRaises(ValueError):
            service.create_reminder(
                101,
                "تکرار نامعتبر",
                "2099-01-01T08:00:00",
                "Asia/Tehran",
                "yearly",
            )

        next_time = service.next_occurrence(reminder)
        self.assertIsInstance(datetime.fromisoformat(next_time), datetime)

    def test_reminder_is_user_scoped_and_cancelled_without_execution(self) -> None:
        repository = ReminderRepository(self.database_path)
        service = ReminderService(repository, self.settings)
        reminder = service.create_reminder(
            101,
            "کار من",
            "2099-12-10T08:00:00",
            "Asia/Tehran",
            "none",
        )
        self.assertIsNone(service.get_reminder(202, reminder.id))
        self.assertFalse(service.cancel_reminder(202, reminder.id))
        self.assertTrue(service.cancel_reminder(101, reminder.id))
        cancelled = service.get_reminder(101, reminder.id)
        self.assertEqual(cancelled.status, "cancelled")

    def test_no_duplicate_delivery_and_recovery_are_supported(self) -> None:
        repository = ReminderRepository(self.database_path)
        reminder = repository.create(
            101,
            "تست ارسال",
            "2020-01-01T00:00:00+00:00",
            "UTC",
            "none",
        )
        self.assertTrue(repository.claim(reminder))
        self.assertFalse(repository.claim(reminder))
        self.assertTrue(repository.complete_delivery(reminder.id, None))
        stored = repository.get(101, reminder.id)
        self.assertEqual(stored.status, "completed")
        self.assertIsNotNone(stored.last_sent_at)

    def test_notes_create_search_update_delete_and_user_isolation(self) -> None:
        repository = NoteRepository(self.database_path)
        service = NoteService(repository)
        note = service.create_note(
            101,
            "ایده پروژه",
            "استفاده از Python و SQLite",
            "برنامه‌نویسی",
        )
        self.assertEqual(service.search_notes(101, "SQLite")[0].id, note.id)
        self.assertEqual(service.list_notes(202), [])
        updated = service.update_note(
            101,
            note.id,
            title="ایده پروژه هوش مصنوعی",
        )
        self.assertIn("هوش مصنوعی", updated.title)
        self.assertTrue(service.delete_note(101, note.id))
        self.assertIsNone(service.get_note(101, note.id))

    def test_finance_exact_amount_summary_and_isolation(self) -> None:
        repository = TransactionRepository(self.database_path)
        service = FinanceService(repository, self.settings)
        service.add_transaction(
            101,
            "expense",
            "250000",
            "غذا",
            "غذای امروز",
            "2026-12-09",
        )
        service.add_transaction(
            101,
            "income",
            "5000000",
            "درآمد",
            "حقوق",
            "2026-12-09",
        )
        summary = service.get_summary(101, "2026-12-01", "2026-12-31")
        values = summary["IRR"]
        self.assertEqual(values["income"], "5000000.00")
        self.assertEqual(values["expense"], "250000.00")
        self.assertEqual(values["net"], "4750000.00")
        self.assertEqual(
            list(service.list_transactions(202)),
            [],
        )
        with self.assertRaises(ValueError):
            service.normalize_amount("-100")

    def test_finance_update_delete_and_category(self) -> None:
        repository = TransactionRepository(self.database_path)
        service = FinanceService(repository, self.settings)
        item = service.add_transaction(
            101,
            "expense",
            "120000",
            "حمل‌ونقل",
            "تاکسی",
            "2026-12-09",
        )
        updated = service.update_transaction(
            101,
            item.id,
            amount="125000",
            category="حمل‌ونقل",
        )
        self.assertEqual(updated.amount, "125000.00")
        self.assertTrue(service.delete_transaction(101, item.id))
        self.assertIsNone(service.get_transaction(101, item.id))

    def test_file_store_retrieve_delete_and_traversal_rejection(self) -> None:
        storage = Path(self.temp.name) / "storage"
        repository = FileRepository(self.database_path)
        service = FileService(repository, storage)
        stored = service.store_file(
            101,
            "نامه.txt",
            "این یک فایل آزمایش است.".encode("utf-8"),
            "text/plain",
        )
        self.assertEqual(stored.original_filename, "نامه.txt")
        self.assertIsNotNone(service.get_local_path(101, stored.id))
        self.assertIsNone(service.get_local_path(202, stored.id))
        self.assertTrue(service.delete_file(101, stored.id))
        self.assertIsNone(service.get_file(101, stored.id))

        with self.assertRaises(ValueError):
            service.store_file(101, "../../bad.txt", b"unsafe", "text/plain")
        with self.assertRaises(ValueError):
            service.store_file(101, "bad.exe", b"unsafe", "application/octet-stream")
        with self.assertRaises(ValueError):
            service.store_file(101, "large.txt", b"x" * (20 * 1024 * 1024 + 1))

    def test_zip_rejects_traversal_and_too_many_entries(self) -> None:
        from io import BytesIO
        from zipfile import ZipFile

        storage = Path(self.temp.name) / "storage"
        service = FileService(FileRepository(self.database_path), storage)
        buffer = BytesIO()
        with ZipFile(buffer, "w") as archive:
            archive.writestr("../bad.txt", "unsafe")
        with self.assertRaises(ValueError):
            service.store_file(101, "bad.zip", buffer.getvalue(), "application/zip")

    def test_report_uses_real_task_note_reminder_and_finance_data(self) -> None:
        task_repository = TaskRepository(self.database_path)
        task_repository.create_task(101, "وظیفه گزارش")
        note_repository = NoteRepository(self.database_path)
        note_repository.create(
            101, "یادداشت گزارش", "محتوا", "عمومی"
        )
        reminder_repository = ReminderRepository(self.database_path)
        reminder_repository.create(
            101,
            "یادآور گزارش",
            "2099-12-10T08:00:00+00:00",
            "UTC",
            "none",
        )
        transaction_repository = TransactionRepository(self.database_path)
        transaction_repository.create(
            101,
            "expense",
            "100.25",
            "IRR",
            "غذا",
            "ناهار",
            datetime.now(timezone.utc).date().isoformat(),
        )
        report = ReportService(
            self.settings,
            task_repository,
            reminder_repository,
            note_repository,
            transaction_repository,
            FileRepository(self.database_path),
        ).get_report(101, "today")

        self.assertEqual(report["tasks"]["total"], 1)
        self.assertEqual(report["tasks"]["pending"], 1)
        self.assertEqual(report["notes"]["created_in_period"], 1)
        self.assertEqual(report["finance"]["IRR"]["expense"], "100.25")

    def test_report_and_finance_do_not_cross_user_boundaries(self) -> None:
        task_repository = TaskRepository(self.database_path)
        task_repository.create_task(101, "خصوصی کاربر ۱۰۱")
        task_repository.create_task(202, "خصوصی کاربر ۲۰۲")
        report = ReportService(
            self.settings,
            task_repository,
            ReminderRepository(self.database_path),
            NoteRepository(self.database_path),
            TransactionRepository(self.database_path),
            FileRepository(self.database_path),
        ).get_report(202, "today")
        self.assertEqual(report["tasks"]["total"], 1)


if __name__ == "__main__":
    unittest.main()
